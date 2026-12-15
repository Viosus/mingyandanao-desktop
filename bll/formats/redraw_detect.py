"""订单文件夹里自动认出要画的手画图，点「自动制图」就照公司的绘图标准画成 DXF、存进这个文件夹（2026-12-09）。

用户：「现在的ai画图功能根本没有使用的入口，预想的是在订单文件夹里自动识别出需要画的图然后在文件的右上角冒出“自动制图”按键，
用户点击以后就可以自动制图保存进文件夹。」

画图那一整条照旧是「手画图转绘」（`bll/formats/redraw.py`：视觉模型把图上写的数读成参数 → 人在确认窗里核过 → 程序照标准画、
自检对得上才落盘；14 号文档五之四）。这里只添两样：
1. **认图**：哪几份是要画的手画图。先零模型筛（`candidate`：只看图片与 PDF；合同、任务单、客户资料表与本系统的产物不看），
   再交给视觉模型只答一个「是 / 不是」（`check_file`）。PDF 先看内容：有文字层、矢量图纸的直接算「不是」，不问模型。
   **认过的按文件内容指纹存进公司库**（`bll/inbox/facts_store`，键 `redraw-<sha256>`，表不在退回本机缓存）——同一份文件
   哪台电脑都只认一次。模型这一次没成（连不上、限流、演示模式）不存，下次进文件夹再认。
2. **画完存进文件夹**（`save_into_folder`）：产物登记成这一单的「转格式产物」（`converted`：「文件」页签里看得到，审单、核对
   不把它当客户的单据读），上云。文件名是「草图名_转绘_时间.dxf」（`redraw.file_stem`）——**文件夹里已经有照这份画出来的 DXF，
   卡片上就不再冒那颗键**（`drawn_ids`，按名字认、不另存一份记录：删了那份 DXF，键又会冒出来）。

什么时候冒：这家公司配了绘图标准（`bll/dwg/draw/company.active`）、岗位能用「自动制图」（`orders.redraw`）、
`config/dwg.yaml` 的 `redraw.detect` 开着，三样都满足才认；一次进文件夹最多新认 `redraw.detect_max_files` 份（新的在前）。
认图那一问是只读的判断，不是写操作，也不落任何数——数照旧只由人在确认窗里核过才落地（铁律 1、2、3）。
纯 bll、零 Qt；会打网的只有 `_ask`（测试打桩它）。
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

#: 功能目录里那一格（`bll/auth/features.PAGES` 资源页底下）、卡片右上角那颗键的名字
FEATURE = "orders.redraw"
ACTION = "自动制图"
#: 认图那一问的版本：问法改了加一，老答案作废重认
CHECK_VERSION = 1
KEY_HEAD = "redraw-"
#: 交给视觉模型看的图最长边与质量（只判是不是手画图，用不着原图那么大）
_PROMPT_FILE = "prompt_redraw_detect.md"
_FALLBACK_PROMPT = (
    "看这张图，判断它是不是一张要照着画成 CAD 的玻璃草图：手画（或随手画）的一片或几片玻璃的外形，"
    "上面写着尺寸（宽、高、孔、开口、圆弧这类）。聊天截图、打印的表格、合同、营业执照、照片里的成品、"
    "已经是 CAD 打印出来的正式图纸都不算。只回一个 JSON：{\"sketch\": true} 或 {\"sketch\": false}。"
)
_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff", ".heic", ".heif")
#: 这几种单据类型不看：解析过的业务单据（合同、任务单、客户资料表）与知识库原件、已制合同、外协资料、本系统的产物
_SKIP_KINDS = ("contract", "task_sheet", "customer_list")

#: 会上屏的几句（只说结果与原因）
SAVED_SAID = "已存进这个文件夹：{name}。"
NOT_REGISTERED_SAID = "画成了，没存进文件夹：{why}"
NO_FILE_SAID = "取不回这份图：{why}"


@dataclass
class Verdict:
    """认图的结果。`sketch` 为 None = 这一次没认成（不存，下次再认）；`said` 是没认成的原因（只进日志）。"""

    sketch: bool | None = None
    said: str = ""


# ---------------------------------------------------------------- 开关与筛选

def params() -> dict:
    from bll.dwg import sketch_read

    return sketch_read.load_params()


def enabled() -> bool:
    """这家公司现在认不认：`redraw.detect` 开着、配了绘图标准。只读本机快照，永不抛。"""
    try:
        if not bool(params().get("detect", True)):
            return False
        from bll.dwg.draw import company

        return company.active() is not None
    except Exception:  # noqa: BLE001 - 判不出就不认
        log.exception("redraw_detect.enabled")
        return False


def allowed(ident=None) -> bool:
    """这个岗位能不能用「自动制图」（`features.allowed`，判不出按能）。"""
    try:
        from bll.auth import features

        return features.allowed(FEATURE, ident)
    except Exception:  # noqa: BLE001
        return True


def name_of(f: dict) -> str:
    """一份文件叫什么：`file_name`，没有就取原件路径的文件名（资源页那一份文件行只有 `src_path`）。
    画出来的产物照它起名（「草图名_转绘_时间.dxf」），认「画过没有」也照它——两头同一份，别拿取回来的缓存路径
    （那是内容指纹起的名，2026-12-14 订单助手「文件加工」那一题查出来自动制图的产物一直叫指纹名、认不回原件）。"""
    return str(f.get("file_name") or "").strip() or Path(str(f.get("src_path") or "")).name


def _parent_of(f: dict) -> str:
    return Path(str(f.get("src_path") or "").replace("\\", "/")).parent.name


def source_name(f: dict, files=()) -> str:
    """画出来的产物照它起名、认「画过没有」也照它（`name_of` 之上多一步）。同一个文件夹里另有一份同名不同内容的
    （中融的项目包：两个子目录各一份「玻璃加工图.dwg」，2026-12-14），就把上一级目录接在前面「上一级目录-名字」——
    不然画了这一份，那一份也算画过。同名同内容的是同一张图，不另起名。上一级目录也一样的，接文件编号。"""
    name = name_of(f)
    if not name:
        return name
    low, sha = name.lower(), str(f.get("sha256") or "").strip()
    clash = [g for g in (files or ()) if isinstance(g, dict) and g.get("id") != f.get("id")
             and name_of(g).lower() == low and (not sha or str(g.get("sha256") or "").strip() != sha)]
    if not clash:
        return name
    parent = _parent_of(f)
    if parent and all(_parent_of(g) != parent for g in clash):
        return f"{parent}-{name}"
    return f"{Path(name).stem}-{f.get('id')}{Path(name).suffix}"


def candidate(f: dict) -> bool:
    """零模型的那一道：图片与 PDF、不是业务单据也不是本系统的产物、有内容指纹。"""
    from bll.store import customer_overview as co

    if not isinstance(f, dict) or f.get("id") is None or not str(f.get("sha256") or "").strip():
        return False
    kind = str(f.get("doc_kind") or "")
    if kind in _SKIP_KINDS or kind in co._NOT_CUSTOMER_DOC_KINDS:              # noqa: SLF001
        return False
    suffix = Path(name_of(f)).suffix.lower()
    return suffix in _IMAGE_SUFFIXES or suffix == ".pdf"


def key_of(f: dict) -> str:
    sha = str(f.get("sha256") or "").strip()
    return f"{KEY_HEAD}{sha}" if sha else ""


def drawn_ids(files) -> set:
    """文件夹里已经照它画出 DXF 的那几份（产物叫「草图名_转绘_时间.dxf」，`redraw.file_stem`）。"""
    from bll.formats import redraw

    made = []
    for f in files or ():
        name = name_of(f)
        if name.lower().endswith(".dxf") and redraw.DRAWN_MARK in name:
            made.append(name.split(redraw.DRAWN_MARK, 1)[0])
    out = set()
    for f in files or ():
        stem = Path(source_name(f, files)).stem
        if stem and stem in made and f.get("id") is not None:
            out.add(int(f["id"]))
    return out


def known(conn: sqlite3.Connection, files) -> dict:
    """这几份认过的答案：{文件编号: True / False}。没认过的不在里面。读不出（库断了）当一份都没认过。"""
    from bll.inbox import facts_store

    keys = {key_of(f): int(f["id"]) for f in files or () if candidate(f) and key_of(f)}
    if not keys:
        return {}
    try:
        got = facts_store.get_many(conn, list(keys), CHECK_VERSION)
    except Exception:  # noqa: BLE001 - 读不出就当没认过，下次再来
        log.exception("redraw_detect.known")
        return {}
    out = {}
    for key, fid in keys.items():
        hit = got.get(key)
        if isinstance(hit, dict) and isinstance(hit.get("sketch"), bool):
            out[fid] = hit["sketch"]
    return out


def marks(files, verdicts: dict) -> set:
    """卡片上冒「自动制图」的那几份：认成手画图、文件夹里还没有照它画的 DXF。"""
    done = drawn_ids(files)
    return {int(f["id"]) for f in files or ()
            if f.get("id") is not None and verdicts.get(int(f["id"])) is True and int(f["id"]) not in done}


def pending(files, verdicts: dict, limit: int | None = None) -> list:
    """还没认过的候选，照文件编号新的在前，最多 `limit` 份（缺省 `redraw.detect_max_files`）。"""
    if limit is None:
        try:
            limit = int(params().get("detect_max_files", 20))
        except (TypeError, ValueError):
            limit = 20
    rows = [f for f in files or () if candidate(f) and int(f["id"]) not in verdicts]
    rows.sort(key=lambda f: int(f["id"]), reverse=True)
    return rows[:max(0, int(limit))]


# ---------------------------------------------------------------- 认一份

def _prompt() -> str:
    from bll.config import load_prompt_text

    try:
        rules, _where = load_prompt_text(_PROMPT_FILE)
    except Exception:  # noqa: BLE001
        rules = ""
    return rules.strip() or _FALLBACK_PROMPT


def _ask(data: bytes, *, cfg: dict, should_stop=None) -> Verdict:
    """问一次视觉模型「是不是手画图」。**会打网**——测试打桩的就是这一个。"""
    from bll.ai.llm_client import LlmError, attach_images, bytes_image_data_uri, chat, extract_json_object

    p = params()
    try:
        edge = max(256, int(p.get("detect_edge", 1024)))
    except (TypeError, ValueError):
        edge = 1024
    try:
        uri = bytes_image_data_uri(data, max_edge=edge, quality=85)
        messages = attach_images([{"role": "user", "content": _prompt()}], [uri])
        result = chat(messages, cfg=cfg, use_vision=True, json_mode=True, temperature=0.0, thinking=False,
                      should_stop=should_stop, model=str(p.get("model") or ""))
    except LlmError as exc:
        if getattr(exc, "retryable", True):
            return Verdict(None, str(exc))
        return Verdict(False, str(exc))       # 这张图模型收不下（坏图、内容审核没过）：画不了，记成不是
    if result.stopped or result.truncated:
        return Verdict(None, "没答完")
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict) or not isinstance(obj.get("sketch"), bool):
        return Verdict(None, "没按格式回答")
    return Verdict(bool(obj["sketch"]))


def check_file(conn: sqlite3.Connection, f: dict, *, cfg: dict | None = None, should_stop=None) -> Verdict:
    """认一份：取回本机、看内容、需要时问模型；认定了就存。永不抛。会打网，只在后台线程里调。"""
    from bll.dwg import sketch_read

    try:
        if not candidate(f):
            return Verdict(False)
        if cfg is None:
            from bll.ai.llm_client import load_llm_config

            cfg = load_llm_config()
        why = sketch_read._unready(cfg)                                          # noqa: SLF001
        if why:
            return Verdict(None, why)
        from bll.store import blobs

        path, note = blobs.materialize(conn, f)
        if not path:
            return Verdict(None, note or "取不回来")
        from bll.formats.sniff import sniff

        got = sniff(path)
        if got.kind not in ("image", "pdf_scan", "pdf_scan_marked"):
            verdict = Verdict(False)
            _remember(conn, f, verdict, model="")
            return verdict
        from bll.formats.content import first_page_png

        data, why = first_page_png(path)
        if not data:
            verdict = Verdict(False, why)
            _remember(conn, f, verdict, model="")
            return verdict
        verdict = _ask(data, cfg=cfg, should_stop=should_stop)
        if verdict.sketch is not None:
            seg = cfg.get("vision") or {}
            _remember(conn, f, verdict, model=str(params().get("model") or seg.get("model") or ""))
        return verdict
    except Exception as exc:  # noqa: BLE001 - 一份出错不拖垮这一轮
        log.exception("redraw_detect.check_file")
        return Verdict(None, repr(exc))


def _remember(conn: sqlite3.Connection, f: dict, verdict: Verdict, *, model: str) -> None:
    from bll.inbox import facts_store

    try:
        facts_store.put(conn, key_of(f), {"sketch": bool(verdict.sketch)}, model=model, spec_version=CHECK_VERSION)
    except Exception:  # noqa: BLE001 - 存不下只是下次再认一遍
        log.exception("redraw_detect._remember")


# ---------------------------------------------------------------- 存进文件夹

def save_into_folder(conn: sqlite3.Connection, path: str, order_id: int, *, progress=None) -> tuple:
    """画好的 DXF 登记成这一单的转格式产物并上云。回 (文件编号或 None, 那一句)。永不抛。"""
    from bll.errtext import said
    from bll.store import stores

    try:
        if progress is None:
            fid = stores.register_export(conn, path, order_id=int(order_id), doc_kind="converted")
        else:
            fid = stores.register_export(conn, path, order_id=int(order_id), doc_kind="converted", progress=progress)
    except Exception as exc:  # noqa: BLE001
        return None, NOT_REGISTERED_SAID.format(why=said(exc))
    if fid is None:
        return None, NOT_REGISTERED_SAID.format(why="登记进档案没成。")
    return int(fid), SAVED_SAID.format(name=Path(str(path)).name)
