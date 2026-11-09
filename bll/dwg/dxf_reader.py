"""DXF 图纸读取：用 ezdxf 把 DXF 抽成 schemas.dwg.DrawingDoc（文字/块/图层/图号）。

定位：
- 图纸侧的「只读」入口。上层（图号关联、AI 工具、图纸预览页）只认 DrawingDoc 一种结构，
  不关心源文件是 DXF 直读还是 ODA 转出来的（见 schemas/dwg.py 头部口径）。
- 本模块**不做 DWG→DXF 转换**（那是 CAD 通道模块的事）。read_drawing() 碰到 DWG 时
  如实返回一份只带版本号/缩略图的 DrawingDoc + 一条 warnings，绝不猜图里有什么（铁律 3）。

口径：
- 坐标取图纸单位原值，不换算（玻璃加工图惯例是 mm）。
- MTEXT 用 ezdxf 的 plain_text() 取纯文本，`\\H2.5x;` `\\C1;` `{}` 这类格式码全部剥掉；
  换行统一成 \\n（原始 `\\P` 由 ezdxf 转换）。
- DIMENSION 只在**有覆盖文本**时记一条 TextEntity；没有覆盖文本说明数字由 CAD 按几何量算，
  我们既读不到也不许编（铁律 3）——直接跳过。
- ATTRIB（块属性）一鸭两吃：既进所属 BlockRef.attributes（tag→value），
  也各自作为一条 TextEntity(kind='ATTRIB') 进 texts，这样"找图号"只扫 texts 一处就够。
- **遍历 Model 加全部图纸空间布局（2026-09-21 起）**。此前只看 modelspace，而真实
  `02-玻璃编号图.dwg` 的 194 片玻璃（带 BH/BZ/JGTH 属性的块）**全在图纸空间布局「玻璃编号」里**
  ——老写法对那张 20MB 的图读出 0 片玻璃、0 个真图号，AI 的 read_drawing_text 与格式页的
  「提取文字」跟着一起瞎（CLAUDE.md 2026-09-14 记的「当前读图链路最大的一个洞」）。
  每条 TextEntity / BlockRef 带 `space`，调用方分得清哪条在哪个布局。
- entity_counts 统计的是各布局顶层实体的 dxftype()；ATTRIB 挂在 INSERT 下面不是顶层实体，
  所以计数里只会看到 INSERT，不会看到 ATTRIB —— 这是有意的，别改成两头都算。
- **坐标是 WCS**：extrusion 的 Z 为负（OCS 镜像）的实体存的 x 是反号的，`_point()` 纠正回来
  （2026-09-14 留档「7.6% 的文字受影响、整图包围盒虚胖 99.1%」那个 bug，2026-09-21 修）。
- 天正 / 代理实体（`TCH_*`、`ACAD_PROXY_ENTITY`）读不出文字，**要报数**进 warnings。
- 抽不到的字段留 schema 默认值（空串 / None），不填占位数字。
- **`\\U+XXXX` / `\\M+cXXXX` 解回汉字**（2026-11-09 复核 critic-2）：LibreDWG 转 AutoCAD 2004 格式的图纸，MTEXT 里的中文
  写成这种码，ezdxf 的 `plain_text` 不解。`decode_cad_escapes` 一处判，`strip_text_codes`（单行文字、块属性）与
  `mtext_plain`（MTEXT）都先过它——别的模块读 MTEXT 也请用 `mtext_plain(e)`，别直接 `e.plain_text()`。

踩坑（2026-08-27）：
1. ezdxf 的 `entity.dxf.get(key, default)` 对**该实体类型不支持的属性名**会直接抛
   DXFAttributeError（不是返回 default），所以取值一律走 _attr() 包一层 try。
2. add_linear_dim 造出来的 DIMENSION，`dxf.text` 实测就是字面量 `'<>'`（hasattr 也是 True），
   `'<>'` 是"用测量值"的占位符不是真文本，必须排除；单个空格 `' '` 在 CAD 里是"隐藏标注文字"，
   同样不是内容，也排除。
3. 中文路径：ezdxf.readfile 内部用 stdlib open，路径本身没问题；但 DXF 里的中文编码
   要靠文件头 $DWGCODEPAGE，交给 ezdxf 处理，我们不自己解码。
4. DWG 是二进制、魔数 AC10xx，喂给 ezdxf 会报一堆结构错；这里提前拦掉给中文人话（铁律 6）。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from bll.dwg.thumbnails import extract_dwg_thumbnail
from bll.parsers.registry import detect_format, dwg_version
from schemas.dwg import BlockRef, DrawingDoc, TextEntity

log = logging.getLogger(__name__)

# ── 图号识别 ──────────────────────────────────────────────────────────────
# 真实样例：BLJG-201 / FKJG-108J / TBLJG-18 / JG-YBBL-NQ-05 / GL01a-01 / BL-JG-01。
# 共性提炼（宽松但不误收纯尺寸数字）：
#   ① 字母打头，首段长度 ≥2（挡掉剖切符 C-C、轴号 A-1）；
#   ② 至少含一个 '-' 分段；
#   ③ 整串至少有一位数字（挡掉 Low-E、TYPE-A 这类非图号词）；
#   ④ 两端不能紧邻字母数字；右边不能跟 ".数字"（挡掉 SGP-1.52 这种配置里的小数）。
DRAWING_NO_RE = re.compile(
    r"(?<![0-9A-Za-z])"
    r"(?=[0-9A-Za-z-]*[0-9])"
    r"[A-Za-z][0-9A-Za-z]+"
    r"(?:-[0-9A-Za-z]+)+"
    r"(?![0-9A-Za-z])(?!\.[0-9])"
)

# "图号：XXX" 明写法（任务单加工要求列的写法）。有标签兜底，token 规则可以放宽到单段，
# 但仍要求含字母——纯数字是尺寸不是图号。
LABELED_DRAWING_NO_RE = re.compile(
    r"图\s*号\s*[:：]?\s*([0-9A-Za-z][0-9A-Za-z_/\-]*)"
)

# DIMENSION 的 dxf.text 取这些值时代表"没有覆盖文本"
_DIM_NO_OVERRIDE = frozenset({"", "<>", " "})

#: 2026-09-28 铁律 12：只说原因，括号里的「见设置页 CAD 通道」指路删了；「需先转 DXF」这几个字
#: `service.open_drawing` 转成功后按它把这条降级说明滤掉，别改
_DWG_NEEDS_CONVERT = "DWG 需先转 DXF，本次未读取图内文字"


def read_dxf(path: str | Path, *, doc=None) -> DrawingDoc:
    """读一个 DXF 文件，返回 DrawingDoc。

    文件不存在 / 不是 DXF / 结构损坏 一律抛 ValueError，message 是中文人话（铁律 6）。
    `doc` 传已经 `ezdxf.readfile` 好的 Drawing 可以省一次解析（真实 20MB 编号图光
    readfile 就要 15 秒；`service.open_drawing_full` 一次解析喂三个读法）。
    """
    p = Path(path)
    _assert_readable_dxf(p)

    import ezdxf
    from ezdxf.lldxf.const import DXFError

    if doc is None:
        try:
            doc = ezdxf.readfile(str(p))
        except (DXFError, UnicodeDecodeError, OSError) as exc:
            log.exception("ezdxf 打开 DXF 失败：%s", p)
            raise ValueError("这个文件不是有效的 DXF 图纸") from exc

    out = DrawingDoc(
        source_file=str(p),
        source_format="dxf",
        dxf_version=str(getattr(doc, "dxfversion", "") or ""),
        channel="dxf",
        layers=[layer.dxf.name for layer in doc.layers],
    )

    # Model + 全部图纸空间布局：真实编号图的整份载荷在图纸空间里（见文件头口径）
    spaces: list[tuple[str, object]] = [("Model", doc.modelspace())]
    try:
        for name in doc.layout_names():
            if name != "Model":
                spaces.append((str(name), doc.layout(name)))
    except Exception:  # noqa: BLE001 - 布局表坏了就只读 Model，别整份读不了
        log.exception("列布局失败：%s", p)
    out.layouts = [n for n, _ in spaces]

    proxy = 0
    for space_name, space in spaces:
        for entity in space:
            dxftype = entity.dxftype()
            out.entity_counts[dxftype] = out.entity_counts.get(dxftype, 0) + 1
            if dxftype.startswith("ACAD_PROXY") or dxftype.startswith("TCH_"):
                proxy += 1
            elif dxftype == "TEXT":
                te = _text_entity(entity)
                te.space = space_name
                out.texts.append(te)
            elif dxftype == "MTEXT":
                te = _mtext_entity(entity)
                te.space = space_name
                out.texts.append(te)
            elif dxftype == "INSERT":
                block, attrib_texts = _block_ref(entity)
                block.space = space_name
                for te in attrib_texts:
                    te.space = space_name
                out.blocks.append(block)
                out.texts.extend(attrib_texts)
            elif dxftype == "DIMENSION":
                dim_text = _dimension_entity(entity)
                if dim_text is not None:
                    dim_text.space = space_name
                    out.texts.append(dim_text)

    from bll.dwg.geom import dropped_tch       # 局部 import：geom 的 tags_of 反过来 import 本模块

    proxy += dropped_tch(doc)                   # LibreDWG 转的图里天正实体不输出，数在类表上（2026-10-22）
    if proxy:
        out.warnings.append(
            f"图里有 {proxy} 个天正/代理实体（TCH_* 之类），它们的文字读不出来——"
            "读出来的文字里没有它们，不是图上没有")
    out.drawing_nos = extract_drawing_nos(t.text for t in out.texts)
    return out


def read_drawing(path: str | Path, thumbnail_dir: str | Path | None = None) -> DrawingDoc:
    """按格式分发：DXF 走 read_dxf；DWG 不转换，只返回版本号/缩略图 + 一条 warnings。

    thumbnail_dir 给了才抽 DWG 内嵌缩略图落盘（避免在调用方没要求时乱写文件）；
    抽不到就留空 thumbnail_path，不报错。
    """
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"找不到这个图纸文件：{p}")

    if detect_format(p) != "dwg":
        return read_dxf(p)

    out = DrawingDoc(
        source_file=str(p),
        source_format="dwg",
        dwg_version=dwg_version(p),
        warnings=[_DWG_NEEDS_CONVERT],
    )
    if thumbnail_dir is not None:
        saved = extract_dwg_thumbnail(p, Path(thumbnail_dir) / f"{p.stem}.png")
        if saved:
            out.thumbnail_path = saved
        else:
            out.warnings.append("这张 DWG 里没有可用的内嵌缩略图")
    return out


def extract_drawing_nos(texts) -> list[str]:
    """从一堆文字里识别图号，去重保序（同一条文字内按出现位置先后）。"""
    seen: set[str] = set()
    result: list[str] = []
    for raw in texts:
        if not raw:
            continue
        # 全角连字符/冒号归一，否则"图号－BLJG-201"这类写法漏识
        line = str(raw).replace("－", "-").replace("—", "-").replace("–", "-")
        hits: list[tuple[int, str]] = []
        for m in LABELED_DRAWING_NO_RE.finditer(line):
            value = m.group(1).strip("-_/")
            if value and re.search(r"[A-Za-z]", value):   # 纯数字是尺寸，不是图号
                hits.append((m.start(1), value))
        for m in DRAWING_NO_RE.finditer(line):
            hits.append((m.start(), m.group(0)))
        for _pos, value in sorted(hits, key=lambda h: h[0]):
            if value not in seen:
                seen.add(value)
                result.append(value)
    return result


# ── 内部：实体 → schema ───────────────────────────────────────────────────


#: 单行文字里的 AutoCAD 格式码正则。`%%` 后面跟一个字母，或再一个 `%`（转义的百分号）。
_TEXT_CODE_RE = re.compile(r"%%([A-Za-z%])")

#: 排版开关：下划线 / 上划线 / 删除线。只是画法，没有文字含义 → 去掉。
_TEXT_TOGGLES = frozenset("uokUOK")

#: `\U+XXXX`（Unicode 码位）与 `\M+cXXXX`（MIF 写法：c 是代码页号、XXXX 是那个代码页里的两个字节）——
#: 前面那个 `\\\\`（转义的反斜杠）一并认出来、原样留着，别把「\\U+793A」这种字面的反斜杠也解了
_CAD_ESCAPE_RE = re.compile(r"\\\\|\\[Uu]\+([0-9A-Fa-f]{4})|\\[Mm]\+([1-5])([0-9A-Fa-f]{4})")

#: MIF 写法的代码页号（同 ezdxf `MIF_CODE_PAGE`，ODA 的字体文档里那张表）
_MIF_CODE_PAGE = {"1": "cp932", "2": "cp950", "3": "cp949", "4": "johab", "5": "cp936"}


def decode_cad_escapes(text: str) -> str:
    """把 DXF 文字里的 `\\U+XXXX` / `\\M+cXXXX` 解回汉字（2026-11-09 复核 critic-2）。

    为什么要有这个：LibreDWG 转 AutoCAD 2004 格式（AC1018）的图纸，MTEXT 里的中文写成「\\U+793A\\U+8303…」
    （ODA 转的照常是汉字），ezdxf 的 `plain_text` / `plain_mtext` 都不解这种写法——武清 1103 与第一批东立面两份插件加工图
    那 39 / 72 片详图一片都认不出（「铝板编号」成了一串 \\U+），也不说为什么。网页版只能走 LibreDWG，Win7 那条通道也是它。
    MIF 写法（`\\M+5B5BA`：代码页 5 = GB2312，两个字节 B5BA）老版本 AutoCAD 存的中文图纸里有，一并解。
    认不出的（代码页不认得、字节解不开）原样留着，不吞字。不抛。"""
    text = str(text or "")
    if "\\" not in text:
        return text

    def one(m: re.Match) -> str:
        if m.group(0) == "\\\\":
            return m.group(0)
        if m.group(1):
            try:
                return chr(int(m.group(1), 16))
            except ValueError:
                return m.group(0)
        try:
            return bytes.fromhex(m.group(3)).decode(_MIF_CODE_PAGE[m.group(2)])
        except (KeyError, ValueError, LookupError, UnicodeDecodeError):
            return m.group(0)

    return _CAD_ESCAPE_RE.sub(one, text)


def plain_mtext_text(raw: str) -> str:
    """MTEXT 的原文（带 `\\H` `\\C` `{}` 格式码的那一串）→ 纯文字：先解 `\\U+` / `\\M+`，再交给 ezdxf 剥格式码
    （同 `MText.plain_text()` 的缺省「快」模式）。ezdxf 出错就退回解过码的原文，总比丢内容强。"""
    raw = decode_cad_escapes(raw)
    try:
        from ezdxf.tools.text import fast_plain_mtext

        return fast_plain_mtext(raw)
    except Exception:  # noqa: BLE001 - 畸形格式码退回原文
        try:
            from ezdxf.tools.text import plain_mtext

            return plain_mtext(raw)
        except Exception:  # noqa: BLE001
            return raw


def mtext_plain(entity) -> str:
    """一条 MTEXT 实体的纯文字（`plain_mtext_text`）；读图取字的几处都走它，别直接调 `entity.plain_text()`
    ——那一条不解 LibreDWG 写的 `\\U+XXXX`（2026-11-09 复核 critic-2）。"""
    try:
        raw = str(entity.text or "")
    except Exception:  # noqa: BLE001 - 取不到原文就退回 ezdxf 自己的
        try:
            return str(entity.plain_text() or "")
        except Exception:  # noqa: BLE001
            return ""
    return plain_mtext_text(raw)


def strip_text_codes(text: str) -> str:
    """剥掉单行 TEXT / ATTRIB 里的 AutoCAD 格式码。

    为什么要有这个（2026-08-29 补）：MTEXT 走 ezdxf 的 `plain_text()` 会自动
    剥掉格式码，**单行文字没有那个方法**，于是这些码原样进了 `texts`——
    实测一张真实客户图纸的 1936 条文字里有 132 条带 `%%u`，混进配置文字会污染
    厚度指纹匹配（`bll/pricing/config_match.py`）与话术抽取。

    符号表**直接取 ezdxf 的 `SPECIAL_CHAR_ENCODING`**（%%c→Ø、%%d→°、%%p→±），
    不自己抄一份——抄了就有第二个真值源，两条链路迟早给出不同的字。
    整串一次扫完，`%%%c` 这种（转义百分号后面正好跟着 c）不会被误当成 `%%c`。
    **先解 `\\U+XXXX` / `\\M+cXXXX`**（`decode_cad_escapes`，2026-11-09 复核 critic-2：LibreDWG 转出来的单行文字也可能这么写）。
    """
    text = decode_cad_escapes(text)
    if "%%" not in text:
        return text
    try:
        from ezdxf.lldxf.const import SPECIAL_CHAR_ENCODING as table
    except ImportError:                      # pragma: no cover - ezdxf 是硬依赖
        table = {"c": "Ø", "d": "°", "p": "±"}

    def _one(m: re.Match) -> str:
        code = m.group(1)
        if code == "%":
            return "%"                       # `%%%` 是转义出来的百分号
        if code in _TEXT_TOGGLES:
            return ""
        letter = table.get(code.lower())
        # 认不出的码原样留着——宁可留个记号让人看见，也不悄悄吞掉可能是内容的字
        return letter if letter else m.group(0)

    return _TEXT_CODE_RE.sub(_one, text)


def _text_entity(entity) -> TextEntity:
    x, y = _point(entity, "insert")
    return TextEntity(
        text=strip_text_codes(str(_attr(entity, "text", "") or "")),
        layer=str(_attr(entity, "layer", "") or ""),
        x=x,
        y=y,
        height=_number(entity, "height"),
        kind="TEXT",
    )


def _mtext_entity(entity) -> TextEntity:
    try:
        text = mtext_plain(entity)          # 先解 \U+XXXX（LibreDWG），再剥掉 \H \C {} 等格式码
    except Exception:  # noqa: BLE001 - 畸形 MTEXT 退回原文，总比丢内容强
        log.exception("MTEXT plain_text() 失败，退回原始 .text")
        text = decode_cad_escapes(str(getattr(entity, "text", "") or ""))
    x, y = _point(entity, "insert")
    return TextEntity(
        text=text,
        layer=str(_attr(entity, "layer", "") or ""),
        x=x,
        y=y,
        height=_number(entity, "char_height"),
        kind="MTEXT",
    )


def _block_ref(entity) -> tuple[BlockRef, list[TextEntity]]:
    """INSERT → (BlockRef, 该块所有 ATTRIB 对应的 TextEntity 列表)。"""
    name = str(_attr(entity, "name", "") or "")
    x, y = _point(entity, "insert")
    block = BlockRef(name=name, layer=str(_attr(entity, "layer", "") or ""), x=x, y=y)

    texts: list[TextEntity] = []
    for attrib in getattr(entity, "attribs", ()) or ():
        tag = str(_attr(attrib, "tag", "") or "")
        # ATTRIB 也是单行文字，同样带 %%u 之类的码
        value = strip_text_codes(str(_attr(attrib, "text", "") or ""))
        if tag:
            block.attributes[tag] = value
        ax, ay = _point(attrib, "insert")
        texts.append(
            TextEntity(
                text=value,
                layer=str(_attr(attrib, "layer", "") or ""),
                x=ax,
                y=ay,
                height=_number(attrib, "height"),
                kind="ATTRIB",
                block_name=name,
                tag=tag,
            )
        )
    return block, texts


def _dimension_entity(entity) -> TextEntity | None:
    """只收有覆盖文本的标注；'<>'（用测量值）和 ' '（隐藏）都不算内容 → 返回 None。"""
    text = str(_attr(entity, "text", "") or "")
    if text in _DIM_NO_OVERRIDE:
        return None
    text = decode_cad_escapes(text)          # LibreDWG 写的 \U+XXXX（2026-11-09 复核 critic-2）
    x, y = _point(entity, "text_midpoint")
    if x is None:
        x, y = _point(entity, "defpoint")
    return TextEntity(
        text=text,
        layer=str(_attr(entity, "layer", "") or ""),
        x=x,
        y=y,
        kind="DIMENSION",
    )


# ── 内部：ezdxf 取值兜底 ──────────────────────────────────────────────────


def _attr(entity, key: str, default=None):
    """安全取 DXF 属性：属性名对该实体不合法时 ezdxf 会抛异常（踩坑 1），这里统一吞掉。"""
    try:
        value = entity.dxf.get(key, default)
    except Exception:  # noqa: BLE001 - ezdxf 抛 DXFAttributeError/DXFValueError 等多种
        return default
    return default if value is None else value


def _number(entity, key: str) -> float | None:
    value = _attr(entity, key)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _point(entity, key: str) -> tuple[float | None, float | None]:
    """实体上的一个点 → WCS 的 (x, y)。

    **OCS 反向（extrusion 的 Z 为负）时 x 取负**：那种实体存的 x 是镜像坐标，原样取出来
    就会落到图的另一头（真实加工图里一条文字偏了 35.4 米）。与 `bll/dwg/sheets._xy` 同一判据。
    """
    value = _attr(entity, key)
    if value is None:
        return None, None
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError):
        return None, None
    ext = _attr(entity, "extrusion")
    try:
        if ext is not None and float(ext[2]) < 0:
            x = -x
    except (TypeError, ValueError, IndexError):
        pass
    return x, y


def _assert_readable_dxf(p: Path) -> None:
    """DXF 前置校验，不合格抛中文人话的 ValueError。"""
    if not p.is_file():
        raise ValueError(f"找不到这个图纸文件：{p}")
    try:
        with p.open("rb") as f:
            head = f.read(512)
    except OSError as exc:
        log.exception("读图纸文件失败：%s", p)
        raise ValueError("这个图纸文件打不开（可能被占用或已损坏）") from exc
    if head.startswith(b"AC10"):
        raise ValueError("这是 DWG 图纸，不能直接当 DXF 读。")
    if not head.strip():
        raise ValueError("这个文件是空的，不是有效的 DXF 图纸")
