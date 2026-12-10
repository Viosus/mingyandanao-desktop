"""DWG 内嵌缩略图提取：把 CAD 存在 DWG 文件头里的 preview 图落盘成 PNG。

定位：
- 用途是「不转 DXF、不装 CAD 也能给用户看一眼这张图长啥样」——图纸列表页的预览缩略图；
- 只读不写原文件；解析失败一律返回 None，不抛异常（缩略图是锦上添花，不能因为它挡住导入流程）。

口径（2026-08-27 对两个真实样例 dump 字节实测确认，见文末「踩坑」）：
- DWG 文件偏移 0x0D 处是 4 字节小端整数 = preview 段地址；
- preview 段开头是 16 字节哨兵 1F 25 6D 07 D4 36 28 28 9D 57 CA 3F 9D 44 10 2B；
- 哨兵后 4 字节 = 该段总长，再 1 字节 = 条目数；
- 每个条目 9 字节：1 字节 code + 4 字节 start(文件绝对偏移) + 4 字节 size。

踩坑（2026-08-27）：
1. **code 值不可信**。资料里流传的映射（1=BMP/2=WMF/3=PNG）与实测对不上：
   实测 01-玻璃加工图_t3.dwg(AC1032) 的图片条目 code=6 且数据是 PNG，
   02-玻璃编号图.dwg(AC1024) 的图片条目 code=2 且数据是 BMP。
   两个文件都还有一条 code=1 / size=80 的全零条目（那是 header data，不是图片）。
   → 本模块**按数据首字节嗅探真实格式**，code 只当参考不做判据。
2. BMP 条目里存的是**裸 BITMAPINFOHEADER**（首 4 字节 = 头长 40），没有 14 字节
   BITMAPFILEHEADER，直接喂 pillow 会报「cannot identify image file」，必须自己补文件头；
   补头时 bfOffBits 要算上调色板长度（实测 8bit 图 biClrUsed=256 → 1024 字节调色板）。
3. WMF 条目 pillow 解不了，遇到只有 WMF 的图纸如实返回 None，不硬转。
4. 中文路径：本模块只用 stdlib open / Path.write_bytes / PIL.Image.open(BytesIO)，
   不碰 cv2，因此不受铁律 7 的 imread 坑影响。
"""

from __future__ import annotations

import io
import logging
import struct
from pathlib import Path

log = logging.getLogger(__name__)

# preview 段地址在文件头里的偏移（4 字节小端）
PREVIEW_ADDR_OFFSET = 0x0D

# preview 段起始哨兵
PREVIEW_SENTINEL = bytes(
    [0x1F, 0x25, 0x6D, 0x07, 0xD4, 0x36, 0x28, 0x28,
     0x9D, 0x57, 0xCA, 0x3F, 0x9D, 0x44, 0x10, 0x2B]
)

_DWG_MAGIC_PREFIX = b"AC10"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
# 合法的 DIB 头长度：12=BITMAPCOREHEADER 40=BITMAPINFOHEADER 52/56=V2/V3 108=V4 124=V5
_DIB_HEADER_SIZES = frozenset({12, 40, 52, 56, 108, 124})
# 条目表长度的防御上限（实测 2 条；异常文件不该让我们读出几十兆表）
_MAX_PREVIEW_ENTRIES = 16


def extract_dwg_thumbnail(dwg_path: str | Path, out_path: str | Path) -> str | None:
    """抽 DWG 内嵌缩略图并落盘为 PNG，返回落盘路径；没有缩略图或解析失败返回 None。

    out_path 的父目录会自动创建。函数不抛异常。
    """
    src = Path(dwg_path)
    dst = Path(out_path)
    try:
        png = dwg_thumbnail_png_bytes(src)
    except Exception:  # noqa: BLE001 - 缩略图是可选功能，任何异常都降级为「没有」
        log.exception("提取 DWG 缩略图失败：%s", src)
        return None
    if not png:
        return None
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(png)
    except OSError:
        log.exception("缩略图写盘失败：%s", dst)
        return None
    return str(dst)


def dwg_thumbnail_png_bytes(dwg_path: str | Path) -> bytes | None:
    """返回 DWG 内嵌缩略图的 PNG 字节；没有/解不了返回 None（不落盘）。"""
    path = Path(dwg_path)
    try:
        with open(path, "rb") as f:
            entries = _read_preview_entries(f)
            if not entries:
                return None
            file_size = path.stat().st_size
            best_png: bytes | None = None
            best_bmp: bytes | None = None        # 已补好文件头的完整 BMP 字节
            for _code, start, size in entries:
                if size <= 0 or start <= 0 or start + size > file_size:
                    continue
                f.seek(start)
                data = f.read(size)
                if len(data) != size:
                    continue
                kind = _sniff(data)
                if kind == "png" and best_png is None:
                    best_png = data
                elif kind == "bmp" and best_bmp is None:
                    best_bmp = _with_bmp_file_header(data)
                elif kind == "bmp_full" and best_bmp is None:
                    best_bmp = data
    except (OSError, struct.error, ValueError, IndexError):
        log.exception("解析 DWG 缩略图段失败：%s", path)
        return None

    if best_png is not None:            # PNG 优先：本来就是目标格式，零转码
        return best_png if _png_is_readable(best_png) else None
    if best_bmp is not None:
        return _bmp_to_png_bytes(best_bmp)
    return None                          # 只有 WMF 或啥都没有 —— 如实说没有


def _read_preview_entries(f) -> list[tuple[int, int, int]]:
    """解析 preview 段条目表，返回 [(code, start, size), ...]；不是 DWG/无 preview 返回 []。"""
    f.seek(0)
    head = f.read(PREVIEW_ADDR_OFFSET + 4)
    if len(head) < PREVIEW_ADDR_OFFSET + 4 or not head.startswith(_DWG_MAGIC_PREFIX):
        return []
    addr = int.from_bytes(head[PREVIEW_ADDR_OFFSET:PREVIEW_ADDR_OFFSET + 4], "little")
    if addr <= 0:
        return []                        # 地址 0 = 这张图没存缩略图

    f.seek(addr)
    blob = f.read(len(PREVIEW_SENTINEL) + 5)
    if len(blob) < len(PREVIEW_SENTINEL) + 5:
        return []
    if blob[:len(PREVIEW_SENTINEL)] != PREVIEW_SENTINEL:
        return []                        # 哨兵对不上：结构不认识，不猜
    count = blob[len(PREVIEW_SENTINEL) + 4]
    if not 0 < count <= _MAX_PREVIEW_ENTRIES:
        return []

    table = f.read(9 * count)
    if len(table) < 9 * count:
        return []
    entries: list[tuple[int, int, int]] = []
    for i in range(count):
        code, start, size = struct.unpack_from("<BII", table, 9 * i)
        entries.append((code, start, size))
    return entries


def _sniff(data: bytes) -> str:
    """按首字节判真实格式：'png' / 'bmp'(裸 DIB) / 'wmf' / ''（认不出）。"""
    if data.startswith(_PNG_MAGIC):
        return "png"
    if data.startswith(b"BM"):
        return "bmp_full"                # 已带文件头的完整 BMP（未在样例中出现，兜底）
    if len(data) >= 4 and int.from_bytes(data[:4], "little") in _DIB_HEADER_SIZES:
        return "bmp"
    if data.startswith(b"\xd7\xcd\xc6\x9a") or data.startswith(b"\x01\x00\x09\x00"):
        return "wmf"
    return ""


def _bmp_to_png_bytes(blob: bytes) -> bytes | None:
    """完整 BMP 字节 → PNG 字节（pillow 转码）；解不了返回 None。"""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(blob)) as im:
            im.load()
            buf = io.BytesIO()
            # 调色板图直接存 PNG 会保留索引色，尺寸更小；带透明的转 RGBA 兜底
            im.convert("RGBA" if im.mode in ("RGBA", "LA") else "RGB").save(buf, format="PNG")
            return buf.getvalue()
    except Exception:  # noqa: BLE001 - pillow 对畸形 BMP 的异常类型不固定
        log.exception("BMP 转 PNG 失败")
        return None


def _with_bmp_file_header(dib: bytes) -> bytes:
    """裸 DIB → 完整 BMP 字节。bfOffBits 必须算上调色板/位域掩码，否则像素全错位。"""
    header_size = int.from_bytes(dib[:4], "little")
    if header_size == 12:                # BITMAPCOREHEADER：调色板每项 3 字节
        bit_count = int.from_bytes(dib[10:12], "little")
        clr_used, compression, entry_bytes = 0, 0, 3
    else:
        bit_count = int.from_bytes(dib[14:16], "little")
        compression = int.from_bytes(dib[16:20], "little")
        clr_used = int.from_bytes(dib[32:36], "little")
        entry_bytes = 4
    n_colors = clr_used or ((1 << bit_count) if 0 < bit_count <= 8 else 0)
    palette = n_colors * entry_bytes
    if compression == 3 and header_size == 40:   # BI_BITFIELDS：头后跟 3 个 4 字节掩码
        palette += 12
    off_bits = 14 + header_size + palette
    return b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, off_bits) + dib


def _png_is_readable(data: bytes) -> bool:
    """校验抠出来的 PNG 真能解码——宁可返回「没有缩略图」也不给上层一个坏文件。"""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            im.load()
            return im.width > 0 and im.height > 0
    except Exception:  # noqa: BLE001
        log.exception("内嵌 PNG 缩略图解码失败")
        return False
