"""本厂 logo 印在 Word 合同上：按公司配，不随包带某一家的（2026-11-15）。

由来
----
用户：「所有锦绣前程的logo图在明之言这边都要扣掉」「后续会有别的公司加入明言大脑」。
原先两份 Word 合同模板（`templates/大合同.docx`、`templates/工程玻璃定作加工合同.docx`）里直接嵌着锦绣前程的
logo 图（「锦绣前程 Glorious Future」），谁转出来的 Word 合同上都印着它；查文字的护栏查不到图。
2026-10-04 记过「Word 大合同模板的锦绣前程 logo 不去（去掉会改锦绣前程自己的合同样子），卖给别家时再想办法」，
这一笔就是那个办法。

现在
----
- **模板里只有一张空白占位图**，打着记号（`wp:docPr` 的 `descr` = `LOGO_MARK`），位置、大小照原来那张；
  `neutralize_template` 把模板里每一张图片都换成它（生成模板的两个工具最后都调它，`tools/neutralize_template_logo.py`
  对现成的模板做同一件事）。
- **logo 跟着本厂资料走**：`company.yaml` 的 `logo` 一格写 PNG / JPEG 图片的 base64（可带 `data:image/…;base64,` 前缀），
  登录时随本厂资料按公司下发（`bll/auth/company_provision` 校验）。出 Word 合同时 `apply`：配了就换上、按原图比例
  缩进原来那个框（VI 禁拉伸）；没配就把那张占位图整个拿掉，合同上什么图都没有。
- 本厂资料是别家公司的（同一台电脑先后登录几家），`bll.config._for_this_company` 那道闸先把整份挡掉，logo 跟着没有。
- 不说缺 logo：logo 不是合同上要填的一格，没配就是不印（铁律 12 只说结果）。

纯 bll、零 Qt。
"""

from __future__ import annotations

import base64
import io
import re
import sys

#: 模板里那张占位图的记号（`wp:docPr` 的 `descr`）
LOGO_MARK = "company_logo"
#: logo 解出来的字节上限（再大的图印在合同角上也看不出区别，只会把本厂资料撑大）
MAX_BYTES = 1_000_000
#: 1×1 透明 PNG：模板里的占位图
PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")

_DATA_URI_RE = re.compile(r"^data:image/[a-z+.-]+;base64,", re.I)


def kind_of(data: bytes) -> str:
    """看魔数认图：png / jpeg，认不出是空串。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    return ""


def decode(value) -> tuple[bytes | None, str]:
    """本厂资料里 `logo` 那一格 → (图片字节, 不对的原因)。空着是 (None, "")。"""
    if value is None:
        return None, ""
    if not isinstance(value, str):
        return None, "不是一段 base64 文字"
    text = re.sub(r"\s+", "", _DATA_URI_RE.sub("", value.strip()))
    if not text:
        return None, ""
    try:
        data = base64.b64decode(text, validate=True)
    except (ValueError, TypeError):
        return None, "不是合法的 base64"
    if len(data) > MAX_BYTES:
        return None, f"解出来超过 {MAX_BYTES // 1000} KB"
    if not kind_of(data):
        return None, "解出来不是 PNG 或 JPEG 图片"
    return data, ""


def logo_bytes(prof: dict | None = None) -> bytes | None:
    """这家公司的 logo（没配、配坏了都是 None）。"""
    from bll import company

    prof = company.ensure_profile() if prof is None else prof
    if not company.value_of("name", prof):
        return None                      # 随包那份空白模板、别家的资料（已被挡成空）都不算
    data, _why = decode(prof.get("logo"))
    return data


# ---------------------------------------------------------------- docx

def _qn(tag: str) -> str:
    from docx.oxml.ns import qn

    return qn(tag)


def _picture_drawings(root) -> list:
    """文档里每一个带图片的 `w:drawing`（线条、文本框这些不带 `pic:pic` 的不算）。"""
    return [d for d in root.iter(_qn("w:drawing")) if next(d.iter(_qn("pic:pic")), None) is not None]


def _marked_drawings(root) -> list:
    out = []
    for d in root.iter(_qn("w:drawing")):
        pr = next(d.iter(_qn("wp:docPr")), None)
        if pr is not None and pr.get("descr") == LOGO_MARK:
            out.append(d)
    return out


def _stories(doc) -> list:
    """正文与每一节的页眉页脚：[(那一段的根元素, 它的部件)]（2026-11-28 报价单：原版的 logo 在页眉里）。
    同一个页眉页脚部件只算一次（几节共用一个时不重复换）；正文排第一，两份合同模板的行为一字不变。"""
    out = [(doc.element, doc.part)]
    seen = {id(doc.part)}
    for section in getattr(doc, "sections", []) or []:
        for name in ("header", "first_page_header", "even_page_header",
                     "footer", "first_page_footer", "even_page_footer"):
            try:
                story = getattr(section, name)
                if story.is_linked_to_previous:
                    continue
                part = story.part
            except Exception:  # noqa: BLE001 - 这一节没有这一种页眉页脚
                continue
            if id(part) in seen:
                continue
            seen.add(id(part))
            out.append((part.element, part))
    return out


def _swap_image(part, drawing, data: bytes) -> None:
    """把这张图换成 `data`（在这张图所在的部件里新加一个图片部件，旧的那个没人引用了就丢掉）。
    `part` 给的是 `Document` 也认（老调用：正文那一个部件）。"""
    part = getattr(part, "part", part)
    blip = next(drawing.iter(_qn("a:blip")), None)
    if blip is None:
        return
    old = blip.get(_qn("r:embed"))
    rid, _image = part.get_or_add_image(io.BytesIO(data))
    blip.set(_qn("r:embed"), rid)
    if old and old != rid:
        try:
            part.drop_rel(old)
        except Exception:  # noqa: BLE001 - 丢不掉只是多留一个没人引用的部件
            pass


def _fit_extent(drawing, data: bytes) -> None:
    """按图本身的比例缩进原来那个框（不拉伸）：改 `wp:extent` 与 `a:xfrm/a:ext`。"""
    extent = next(drawing.iter(_qn("wp:extent")), None)
    if extent is None:
        return
    try:
        box_w, box_h = int(extent.get("cx")), int(extent.get("cy"))
        from PIL import Image

        with Image.open(io.BytesIO(data)) as img:
            w, h = img.size
    except Exception:  # noqa: BLE001 - 量不出就照框的大小
        return
    if box_w <= 0 or box_h <= 0 or w <= 0 or h <= 0:
        return
    scale = min(box_w / w, box_h / h)
    cx, cy = str(int(w * scale)), str(int(h * scale))
    extent.set("cx", cx)
    extent.set("cy", cy)
    for ext in drawing.iter(_qn("a:ext")):
        if ext.get("cx") is not None and ext.get("cy") is not None:
            ext.set("cx", cx)
            ext.set("cy", cy)


def apply(doc, prof: dict | None = None) -> bool:
    """出 Word 合同时调：模板里打了记号的那张占位图（正文、页眉页脚里都认），配了 logo 就换成这家公司的，没配就整个拿掉。
    返回印没印上 logo。永不抛（logo 出了岔子绝不能让一份合同出不来）。"""
    try:
        marked = [(drawing, part) for root, part in _stories(doc) for drawing in _marked_drawings(root)]
        if not marked:
            return False
        data = logo_bytes(prof)
        for drawing, part in marked:
            if data is None:
                parent = drawing.getparent()
                if parent is not None:
                    parent.remove(drawing)
                continue
            _swap_image(part, drawing, data)
            _fit_extent(drawing, data)
        return data is not None
    except Exception as exc:  # noqa: BLE001
        print(f"[company_logo] logo 没摆成（合同照出）：{exc!r}", file=sys.stderr, flush=True)
        try:
            for root, _part in _stories(doc):
                for drawing in _marked_drawings(root):
                    parent = drawing.getparent()
                    if parent is not None:
                        parent.remove(drawing)
        except Exception:  # noqa: BLE001
            pass
        return False


def neutralize_template(doc) -> int:
    """生成模板时调：模板里每一张图片都换成打着记号的空白占位图（位置、框的大小不动）。返回换了几张。"""
    n = 0
    for drawing, part in [(d, part) for root, part in _stories(doc) for d in _picture_drawings(root)]:
        _swap_image(part, drawing, PLACEHOLDER_PNG)
        pr = next(drawing.iter(_qn("wp:docPr")), None)
        if pr is not None:
            pr.set("descr", LOGO_MARK)
            pr.set("name", "本厂 logo")
            if pr.get("title") is not None:
                pr.set("title", "")
        for cnv in drawing.iter(_qn("pic:cNvPr")):
            cnv.set("descr", LOGO_MARK)
            cnv.set("name", "本厂 logo")
        n += 1
    return n
