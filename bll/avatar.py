"""用户头像（2026-10-21 用户：「让用户可以自己更改头像」）。

定位
----
侧栏最底下那块头像：缺省画名字的第一个字，人自己挑一张图就换成那张图。纯 bll、零 Qt（图用 Pillow 处理），
界面只拿 `load()` 交回的 PNG 字节去画。入口在侧栏头像菜单「更换头像…」「恢复默认头像」（壳层 `MainWindow`）。

口径
----
- **存本机数据盘，按「公司 + 账号」分开**：`<data_root>/avatars/<键的摘要>.png`。它和主题、字号一样是这台电脑上的
  界面偏好：不进公司库、不上账号服务（账号服务的 profile 键集是冻结的，四个客户端按固定形状解析它）。
  换一台电脑要再换一次。单机模式一份（键 `standalone`）；没登录没有头像，那块照旧画缺省的人形。
- 文件名是键的 sha1 前 16 位：账号名里可能有文件名不许的字符，也不把账号名摆在磁盘上。
- **原图不留**：读进来按 EXIF 摆正（手机照片常是横着存、靠 EXIF 立起来的）、居中裁成正方形、缩到 `SIZE` 像素存 PNG
  （透明底留着）。原图可能几十 MB，而侧栏每次刷身份都要读一遍。
- 先写临时文件再替换，换到一半不会留下半张图。换不成只说原因（铁律 6、12），原文进运行记录。
- 太大的图（超过 `MAX_PIXELS`）不读：解开一张几亿像素的图要几秒、几个 GB，人点完「更换头像」界面就卡在那儿。
"""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

_LOG = logging.getLogger(__name__)

#: 存下来的头像边长（像素）。侧栏上画 40px（随字号放大、再乘屏幕缩放），256 够清楚
SIZE = 256
#: 读得进来的最大图（像素数）：手机原图 1 亿像素以内都过；再大的多半不是照片
MAX_PIXELS = 100_000_000
#: 单机模式那一份的键
STANDALONE_KEY = "standalone"
#: 「从电脑上选」那扇窗认的图片后缀（只是筛文件名；读的时候按内容认，改了后缀照样认得出）
IMAGE_FILTER = "图片 (*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff)"


def key_of(who) -> str:
    """这个身份的头像键：单机 `standalone`；登录了公司账号是「公司|账号」；没登录是空串（没有头像）。"""
    via = str(getattr(who, "via", "") or "")
    if via == "standalone":
        return STANDALONE_KEY
    if via != "cloud" or not getattr(who, "authenticated", False):
        return ""
    username = str(getattr(who, "username", "") or "").strip()
    if not username:
        return ""
    return f"{str(getattr(who, 'server_id', '') or '').strip()}|{username}"


def current_key() -> str:
    """现在这台电脑上的这个人的头像键（读账号配置与本机凭证，不联网）。读不出来就当没登录。"""
    try:
        from bll.auth.service import current_identity

        return key_of(current_identity())
    except Exception as exc:  # noqa: BLE001 - 身份读不出来就是没有头像
        _LOG.warning("读身份失败，按没登录处理：%r", exc)
        return ""


def path_of(key: str) -> Path | None:
    """这个键的头像文件在哪（不保证存在）。键是空串时没有位置。"""
    key = str(key or "")
    if not key:
        return None
    from bll.config import data_path

    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    return data_path("avatars", f"{digest}.png")


def has(key: str) -> bool:
    """这个人换过头像没有。"""
    path = path_of(key)
    return bool(path is not None and path.is_file())


def load(key: str) -> bytes:
    """头像的 PNG 字节；没换过、读不出来都是空字节（那块画缺省的样子）。"""
    path = path_of(key)
    if path is None:
        return b""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""
    except OSError as exc:
        _LOG.warning("头像读不出来：%s（%r）", path, exc)
        return b""


def _square(img):
    """按 EXIF 摆正、转成带透明通道的 RGBA、居中裁成正方形、缩到 `SIZE`。"""
    from PIL import Image, ImageOps

    try:
        img = ImageOps.exif_transpose(img) or img
    except Exception as exc:  # noqa: BLE001 - EXIF 坏了就照原样，不拦
        _LOG.info("头像 EXIF 读不出来，照原样：%r", exc)
    if img.mode not in ("RGBA", "RGB"):
        img = img.convert("RGBA")
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    img = img.crop((left, top, left + side, top + side))
    if side != SIZE:
        img = img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    return img


def save(src: str | os.PathLike, key: str) -> tuple[bool, str]:
    """把 `src` 那张图做成这个人的头像。返回 (换成了没有, 一句结果)。"""
    path = path_of(key)
    if path is None:
        return False, "没有登录，没有换头像。"
    try:
        from PIL import Image, UnidentifiedImageError
    except Exception as exc:  # noqa: BLE001 - 打包漏了 Pillow
        _LOG.error("Pillow 读不进来：%r", exc)
        return False, "没换成头像：读图的组件不在。"
    try:
        with Image.open(src) as img:
            w, h = img.size
            if w <= 0 or h <= 0:
                return False, "没换成头像：这张图是空的。"
            if w * h > MAX_PIXELS:
                return False, f"没换成头像：这张图太大了（{w}×{h} 像素）。"
            img.draft("RGB", (SIZE * 2, SIZE * 2))     # JPEG 按缩小的分辨率解，大照片快得多
            img.load()
            out = _square(img)
    except FileNotFoundError:
        return False, "没换成头像：文件不在了。"
    except UnidentifiedImageError:
        return False, "没换成头像：这不是能读的图片。"
    except Image.DecompressionBombError:
        return False, "没换成头像：这张图太大了。"
    except Exception as exc:  # noqa: BLE001 - 坏图、截断的图
        from bll.errtext import said

        _LOG.warning("头像图读不出来：%s（%r）", src, exc)
        return False, f"没换成头像：{said(exc, '这张图读不出来')}。".replace("。。", "。")
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        out.save(tmp, format="PNG", optimize=True)
        os.replace(tmp, path)
    except OSError as exc:
        from bll.errtext import said

        _LOG.warning("头像存不下：%s（%r）", path, exc)
        try:
            tmp.unlink()
        except OSError:
            pass
        return False, f"没换成头像：{said(exc)}。".replace("。。", "。")
    return True, "头像换好了。"


def clear(key: str) -> tuple[bool, str]:
    """恢复默认头像（删掉换过的那张）。本来就没换过也算成了。"""
    path = path_of(key)
    if path is None:
        return False, "没有登录，没有换头像。"
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        from bll.errtext import said

        _LOG.warning("头像删不掉：%s（%r）", path, exc)
        return False, f"没恢复成默认头像：{said(exc)}。".replace("。。", "。")
    return True, "已恢复默认头像。"
