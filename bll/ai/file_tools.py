"""对话里的「读任意文件 / 转格式 / 核对」三件事（2026-09-20 用户：「现在对话框的
qwen3.8 读文件读不了，也不能使用转格式和核对的功能，但这些功能都在软件中存在。
需要把它和这一切打通，并且可以在会话中给到用户加工好的文件」）。

在此之前对话那一侧只有两条读文件的路：`excel_read`（只吃 Excel）与 `read_drawing_text`
（只吃 DWG/DXF）。库里最常见的那几种——合同 PDF、Word 下单资料、扫描件、图片、txt
——**一条工具都没有**；模型照铁律二只能回「读不了」，而这句话在用户眼里就是
「这个 AI 连文件都打不开」。转格式与核对更彻底：40 个工具里一条都不沾
（`bll/ai/` 里 `any_export` / `from_files` 零命中），**能力早就有，缺的是对话这一侧的入口**
——格式页 2026-09-16 起就读得了这些格式（`bll/formats/content.read_content` 三层：
能用代码抽的绝不打模型），核对页 2026-09-11 起就能拿几份文件互相对
（`bll/check/from_files`）。

五条口径，都跟着已有的那套走，不另起一份：

1. **仍然只认 file_id，不认本机路径**（2026-09-15 用户「所有链接本地盘的接口全都弃用」）。
   取件一律走 `tools._library_file` → `blobs.materialize`，取件说明**原样回灌给模型**
   （`tests/test_ai_file_tools.py::test_no_ai_tool_accepts_a_local_path` 盯着工具面，
   这里一个 `path` 参数都不许有）。
2. **转格式与核对都不另写一份逻辑**：转走 `bll/formats/any_export` 那几条出口，核对走
   `bll/check/from_files.run_box_check` + `report_text.build`——与格式页、核对页点按钮
   走的是同一份代码。同一件事两处各写一份、修了一处另一处还错着，本仓记了好几回。
3. **产物要真的到用户手里**：`convert_file` 把产出的文件挂在 `ToolContext.outputs` 上，
   对话服务据此发 `file_ready`，对话页摆一张点得开的卡片。只在工具结果里写一句
   「已导出到 X」而人打不开，等于没交付——这正是用户那句「可以在会话中给到用户
   加工好的文件」要的东西。
4. **转格式是写操作**（`readonly=False`，过确认卡片）：它落文件、登记档案、上云，还要
   花模型的钱与几十秒。读文件与核对不写业务库，当场执行。
5. **做不到的当场说清，不静默降级**：转 DXF 这一条**有意不放进来**——矢量 PDF 转 CAD
   要先定比例，而「比例错了玻璃就切错」（CLAUDE.md 留档），格式页为此特地做成双击两步
   回显确认；对话里没有那一步，宁可指去格式页，也不拿一个没人确认过的比例出图。

知识库原件（2026-11-08，`customer_overview.KB_ORIGINAL_KIND`）：`read_file` / `check_files` 照读（只读、不登记）；
`convert_file` 不转（`_kb_convert_refusal`）——产物会登记成一份谁都找得到的业务文件，看不到知识库的人就读到了原件的内容；
`recent_files` 不列它。
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from pathlib import Path

#: read_file 一次最多回给模型多少正文 / 表格行。上下文是钱，缺省给够看清一份单据即可，
#: 模型嫌不够可以自己加大到上限，或者用 offset / start_row 接着往下读。
#: 2026-10-14 用户「可否脱离一次 30 行的更改限制，一次把用户要改的东西改完」：原先每张表缺省只给 30 行
#: （上限 200）、正文 3000 字，模型看到的就只是前 30 行，于是只改前 30 行。现在缺省 200 行 / 6000 字，
#: 上限 2000 行 / 40000 字，而且读不完的部分能接着读（`start_row` / `offset`），整张表看得全。
_TEXT_DEFAULT, _TEXT_CAP = 6000, 40000
_ROWS_DEFAULT, _ROWS_CAP = 200, 2000
#: 一次最多摆几张表（一份 Excel 十几个工作表是常事，全摆出来一轮就把上下文吃光）；要哪一张用 `table` 点名
_GRID_CAP = 10

#: 对话这一侧能转成什么。key 是给模型的 target，值是说给人听的名字。
#: **与格式页那个下拉同一批出口**，少了「转 DXF」一条（见文件头口径 5）。
TARGETS = {
    "text": "纯文字（txt）",
    "excel": "Excel（xlsx）",
    "pdf": "PDF",
    "word": "Word（docx）",
    "images": "图片（一页一张 png）",
}

#: `any_export.export_content_as` 的 fmt 名
_FMT_OF = {"excel": "xlsx", "pdf": "pdf", "word": "docx"}

#: 转出文件之后接在结果后面的那一句。**写操作的结果印在确认卡上**（对话页 `_on_tool_result` → `mark_done`），
#: 所以按上屏的口径只说结果；原先接的「用户点卡片上的「打开」就能看」是下一步，2026-10-15 删了（铁律 12 延伸）
_OFFERED = "　转出来的文件已经放进对话里了{}。"

#: 要转的是知识库原件时那一句（2026-11-08 复核，见 `_kb_convert_refusal`）
KB_NOT_CONVERTED_SAID = "这一份是知识库里的原件，不转格式。"


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


class Got:
    """取回来的那几份文件：本机路径、**库里的名字**、取件说明。

    为什么名字要单独带着：取件回来的是 `cache/blobs/<对象键>` 那条路径，而对象键是
    内容寻址的（ERPF 自己传的那批就叫 sha256，插件写的那批是 UUID）。照它的 `name`
    说话，用户听到的是「841eccaf…….xls」；照它的 stem 给产物命名，转出来的文件就叫
    「841eccaf…._文字_….txt」——既看不出是哪一单，也看不出是什么单据。
    """

    def __init__(self, paths: list[str], names: list[str], notes: list[str]) -> None:
        self.paths, self.names, self.notes = paths, names, notes

    @property
    def stem(self) -> str:
        """产物文件名用的那一截（几份时用第一份加份数，同 `any_export._src_stem`）。"""
        first = Path(self.names[0]).stem if self.names else "转换"
        return first if len(self.names) == 1 else f"{first}等{len(self.names)}份"


def without_archives(got):
    """取回来的那几份里的压缩包换成里面的文件（2026-11-18，`bll.archive.expand_paths`）：转格式要按每一份的档挑做法。
    解出来的那几份照它们自己的名字；「解开了几份」那一句接进取件说明。没有压缩包原样交回（任何带 paths / names / notes 的都行）。
    读文件不用它（整包读成一份，见 `read_file`）。"""
    from bll import archive

    paths = list(getattr(got, "paths", None) or [])
    names = list(getattr(got, "names", None) or [])
    named = dict(zip(paths, names))
    exp = archive.expand_paths(paths, names=named)
    if not exp.any_archive:
        return got
    out_names = [named.get(f) or Path(f).name for f in exp.files]
    notes = list(getattr(got, "notes", None) or [])
    return Got(list(exp.files), out_names, notes + ([exp.said] if exp.said else []))


def context_ids(ctx, *, batch_only: bool = True) -> list[int]:
    """本会话里用户放进对话的文件编号（新的在前）。拿不到 ctx 就是空。

    `batch_only`（2026-10-14 用户「不错误读取会话历史中的文件，而是正确读取用户最近发的文件」）：只要**最近那一批**
    ——对话页给每份文件标了 `batch`（最近一次放文件那一回放进来的那几份为真）。原先整个会话里放过的都算
    「刚放进来的」（最多 12 份），第 1 轮放的 A 与第 10 轮放的 B 在「核对这几份」时被一起拿去用。
    条目里没有 `batch` 这一格（老调用方、用例）时整份都算这一批，行为同原先。"""
    rows = [f for f in (getattr(ctx, "context_files", None) or [])]
    if batch_only and any(isinstance(f, dict) and "batch" in f for f in rows):
        rows = [f for f in rows if isinstance(f, dict) and f.get("batch")]
    out: list[int] = []
    for f in rows:
        try:
            fid = int(f.get("file_id") if isinstance(f, dict) else f)
        except (TypeError, ValueError):
            continue
        if fid not in out:
            out.append(fid)
    return out


def _default_ids(args: dict, key: str, ctx, *, first_only: bool = False):
    """`args[key]` 没给时退回本会话刚放进来的那几份（2026-09-23 用户「默认只读这几个」）。
    返回 (编号或编号列表, 用了缺省时的一句说明)。"""
    given = args.get(key)
    if given not in (None, "", []):
        return given, ""
    ids = context_ids(ctx)
    if not ids:
        return given, ""
    if first_only:
        return ids[0], f"没传 {key}，按用户本会话刚放进来的最近那一份（#{ids[0]}）。"
    return ids, ("没传 file_ids，按用户本会话刚放进来的这几份："
                 + "、".join(f"#{i}" for i in ids) + "。")


# ---------------------------------------------------------------- PDF 只取其中几页（2026-10-24）
#
# 用户 2026-10-24：「ai对话里需要有这个功能。」——整理页「要转的文件」那个框 10-21 起能给 PDF 选页，
# 对话里放进来的 PDF 原先只能整份读。两条来路，都落在 `_fetch` 一处（读、转、核对三个工具同一份）：
# ① 人在对话页那张文件卡片上点「页：…」选的（`context_files` 里那一份带 `pages`，从 0 数）；
# ② 人在话里说的（「只看第 3 页」），模型照着填 `pages`（从 1 数）——资源页拖进来的文件没有卡片，只有这一条。
# ② 压过 ①。抽页走整理页同一个 `pdf_rotate.pages_copy`（副本落 `<数据盘>/cache/pages/`，原件一个字节不动）。

#: `pages` 那一格（read_file / convert_file / check_files 共用）
PAGES_PROP = {"type": "string",
              "description": "PDF 只要其中几页时填（从 1 数）：「3」「2-5」「1,3,5-7」；几份页码不一样写「#37:2-5;#38:1」；"
                             "用户要整份就填「全部」。不传 = 用户在对话里那张文件卡片上选的页（没选就整份）"}

_PAGE_SEP = re.compile(r"[,、;\s]+")
_PAGE_DASH = re.compile(r"[~～—–至到]")
#: 一个区间最多跨多少页（「1-99999」这种多半是笔误，别真去抽）
_PAGE_SPAN_CAP = 5000


def parse_pages(spec) -> list[int] | None:
    """人说的页码（从 1 数）→ 从 0 数的页序号，去重、照先后排。

    认「3」「2-5」「2～5」「第 2 到 5 页」「1、3、5-7」「１，３」，也收整数列表 [2, 3]。空、「全部」「整份」→ None（= 整份）。
    有认不出的那一截就抛 ValueError（中文原因）——读错了页比读整份还糟，不猜。"""
    if spec is None or spec == "" or spec == []:
        return None
    if isinstance(spec, bool):
        raise ValueError(f"「{spec}」不是页码")
    if isinstance(spec, int):
        tokens = [str(spec)]
    elif isinstance(spec, (list, tuple)):
        tokens = [str(x).strip() for x in spec]
    else:
        text = unicodedata.normalize("NFKC", str(spec)).strip()
        if text in ("全部", "整份", "所有", "all"):
            return None
        text = _PAGE_DASH.sub("-", text.replace("第", "").replace("页", ""))
        text = re.sub(r"\s*-\s*", "-", text)          # 「2 到 3」「2 - 3」：区间两边的空白不算分隔
        tokens = [t for t in _PAGE_SEP.split(text) if t]
    nums: set[int] = set()
    for t in tokens:
        m = re.fullmatch(r"(\d+)\s*(?:-\s*(\d+))?", t)
        if not m:
            raise ValueError(f"「{t}」不是页码")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b < a or b - a > _PAGE_SPAN_CAP:
            raise ValueError(f"「{t}」不是页码")
        nums.update(range(a - 1, b))
    return sorted(nums) or None


def _ids_of(ids) -> list[int]:
    if isinstance(ids, (int, str)):
        ids = [ids]
    out: list[int] = []
    for i in ids if isinstance(ids, (list, tuple)) else ():
        try:
            out.append(int(i))
        except (TypeError, ValueError):
            continue
    return out


def _page_map(args: dict, ctx, *id_groups) -> tuple[dict[int, list[int]], str]:
    """这一次每份文件取哪几页：{file_id: [从 0 数的页]}，不在表里的整份。返回 (表, 认不出页码时那句话)。

    先放卡片上选的（`ctx.context_files` 里的 `pages`），再拿 `pages` 参数盖：不带「#编号:」的一句管这一次的每一份，
    带的只管点名的那几份；「全部」= 这一份整份（连卡片上选的也不用）。"""
    from bll.ai.session_files import clean_pages

    out: dict[int, list[int]] = {}
    for f in getattr(ctx, "context_files", None) or []:
        if not isinstance(f, dict) or not isinstance(f.get("pages"), (list, tuple)):
            continue
        try:
            fid = int(f.get("file_id"))
        except (TypeError, ValueError):
            continue
        picked = clean_pages(f.get("pages"))
        if picked:
            out[fid] = picked
    raw = args.get("pages")
    if raw in (None, "", []):
        return out, ""
    try:
        if isinstance(raw, str) and "#" in raw:
            for seg in re.split(r"[;；]", unicodedata.normalize("NFKC", raw)):
                seg = seg.strip()
                if not seg:
                    continue
                m = re.fullmatch(r"#\s*(\d+)\s*:\s*(.*)", seg)
                if not m:
                    raise ValueError(f"「{seg}」看不出是哪一份的哪几页")
                fid, want = int(m.group(1)), parse_pages(m.group(2))
                if want:
                    out[fid] = want
                else:
                    out.pop(fid, None)
        else:
            want = parse_pages(raw)
            for fid in (i for g in id_groups for i in _ids_of(g)):
                if want:
                    out[fid] = want
                else:
                    out.pop(fid, None)
    except ValueError as exc:
        return {}, (f"pages 没认出来：{exc}。从 1 数，写成「3」「2-5」「1,3,5-7」；几份页码不一样写「#37:2-5;#38:1」。")
    return out, ""


def _only_pages(path: str, want: list[int], name: str) -> tuple[str | None, str]:
    """一份文件只取这几页（从 0 数）。返回 (拿去读的那份, 说明)；路径为 None = 一页都取不到，说明就是原因。

    不是 PDF 的整份读并说一句（按页取只对 PDF 成立）；要的页超出了这份的页数，有的取、没有的点名，一页都没有就停下
    ——**说了要第 12 页、却悄悄把整份交出去，模型会把别的页当成第 12 页来答。**"""
    try:
        with open(path, "rb") as f:
            head = f.read(5)
    except OSError:
        head = b""
    if not head.startswith(b"%PDF"):
        return path, "这份不是 PDF，没有按页取，读的是整份。"
    from bll.formats import pdf_rotate
    from bll.formats.sheet_pick import pages_text

    total = pdf_rotate.page_count(path)
    keep = [p for p in want if not total or p < total]
    missing = [p for p in want if total and p >= total]
    if not keep:
        return None, f"「{name}」只有 {total} 页，没有第 {pages_text(missing, 0)} 页。"
    out, said = pdf_rotate.pages_copy(path, keep, name=name)
    if said.startswith("只转第"):
        said = "只取了第" + said[len("只转第"):]
    if missing:
        said = (said + " " if said else "") + f"这份只有 {total} 页，第 {pages_text(missing, 0)} 页没有。"
    return str(out), said


def _fetch(conn: sqlite3.Connection, ids, *, what: str = "file_ids",
           pages: dict[int, list[int]] | None = None, refuse_kb: bool = False) -> tuple[Got | None, str]:
    """一串 file_id → 本机能读的路径（需要时从云端取回）。

    返回 (Got, 出错时那句中文)。**一份取不到就整趟停下并点名**——几份一起转最凶的
    失败是「少了一份而没人发现」（同 `content.read_contents` 那条口径），悄悄按剩下的
    几份转出来的东西，人不会知道少了什么。
    `pages`（2026-10-24）：{file_id: 从 0 数的页}，PDF 只取那几页（`_page_map` 算的，见上面那一段）。
    `refuse_kb`（2026-11-08 复核）：转格式那两条传 True——里面有看得见的知识库原件就一份都不取、整趟回
    `_kb_convert_refusal` 那一句（读文件、核对不传：原件照读）。
    """
    from bll.ai.tools import _library_file, file_name

    if isinstance(ids, (int, str)):
        ids = [ids]
    if not isinstance(ids, list) or not ids:
        return None, (f"参数缺失：{what}（库里的文件编号列表）。"
                      "先用 order_files 列这一单的文件，或用 recent_files 找刚放进来的那份。")
    if refuse_kb:
        refused = _kb_convert_refusal(conn, ids)
        if refused:
            return None, refused
    paths: list[str] = []
    names: list[str] = []
    notes: list[str] = []
    for one in ids:
        path, note, fid = _library_file(conn, {"file_id": one})
        if not path:
            # 取件失败原样交给模型（提示词铁律二的那个例外：这不是「库里没有这份文件」）
            return None, note
        name = file_name(conn, fid) or Path(path).name
        bits = [note] if note else []
        try:
            want = (pages or {}).get(int(fid if fid is not None else one))
        except (TypeError, ValueError):
            want = None
        if want:
            path, said = _only_pages(path, want, name)
            if path is None:
                return None, said
            if said:
                bits.append(said)
        paths.append(path)
        names.append(name)
        if bits:
            notes.append(f"{name}：" + "；".join(bits))
    return Got(paths, names, notes), ""


def _kinds(paths: list[str]) -> list[str]:
    """每份文件是什么档。**按内容判，后缀一个字都不看**——云端取回的文件按 oss_key
    命名、天然可能没有原后缀（2026-09-17 口径，判据只此一处：`formats.sniff`）。"""
    from bll.formats.sniff import sniff

    return [sniff(Path(p)).kind for p in paths]


# ---------------------------------------------------------------- 读任意文件

def read_file(conn: sqlite3.Connection, args: dict, ctx=None) -> str:
    """读一份文件的内容（只读）：PDF / Word / txt / Excel / CSV / 图纸都认。

    走的是格式页那条「省 token」的路（`content.read_content`）：能用代码抽出来的文字
    与表格直接抽，**一个模型都不叫**。扫描件与图片没有电子文字，如实说没有并指路
    ——它们要靠视觉模型逐字抄录，那条在 `convert_file(target="text")` 上。
    """
    from bll.formats.content import read_contents

    fid, defaulted = _default_ids(args, "file_id", ctx, first_only=True)
    page_map, bad = _page_map(args, ctx, fid)
    if bad:
        return bad
    got, why = _fetch(conn, fid, what="file_id", pages=page_map)
    if got is None:
        return why
    if defaulted:
        got.notes.insert(0, defaulted)
    path = got.paths[0]
    max_chars = _clamp(args.get("max_chars"), _TEXT_DEFAULT, _TEXT_CAP)
    max_rows = _clamp(args.get("max_rows"), _ROWS_DEFAULT, _ROWS_CAP)
    offset = _clamp0(args.get("offset"))
    start_row = _clamp0(args.get("start_row"))
    table_want = str(args.get("table") or "").strip()

    # 走 read_contents（一份时与 read_content 逐字相同）：压缩包整包读成里面那几份并起来的内容，
    # 「解开了几份」那一句用库里的原名（2026-11-18）
    content = read_contents([path], drawing_dims=True, names={path: got.names[0]})
    out: dict = {"文件": got.names[0], "这份是": content.zh}
    if got.notes:
        out["取件说明"] = "；".join(got.notes)
    if content.method:
        out["读法"] = content.method
    if content.note:
        out["说明"] = content.note
    if content.flags:
        out["要注意的"] = list(content.flags)
    if not content.ok:
        out["读出来了吗"] = "没有"
        return _dump(out)

    text = content.text or ""
    if text and not table_want:
        part = text[offset:offset + max_chars]
        out["正文"] = part
        end = offset + len(part)
        if offset:
            out["正文从第几个字起"] = offset + 1
        if end < len(text):
            out["正文还没给完"] = (f"这份一共 {len(text)} 字，这次给了第 {offset + 1}～{end} 字。"
                                   f"接着看传 offset={end}（每次最多 {_TEXT_CAP} 字）。")
    if content.grids:
        grids = list(content.grids)
        if table_want:
            picked = [(n, r) for i, (n, r) in enumerate(grids)
                      if table_want == str(n) or table_want == str(i + 1)]
            if not picked:
                out["表格"] = []
                out["表名对不上"] = ("没有叫「" + table_want + "」的表。这份的表：" +
                                  "、".join(f"{i + 1}.{n}" for i, (n, _r) in enumerate(grids)))
                return _dump(out)
            grids = picked
        tables = []
        for name, rows in grids[:_GRID_CAP]:
            shown = rows[start_row:start_row + max_rows]
            one: dict = {"表名": name, "总行数": len(rows),
                         "行": [[str(c) for c in r] for r in shown]}
            if start_row:
                one["这次从第几行起"] = start_row + 1
            if start_row + len(shown) < len(rows):
                one["没给完"] = (f"这次给了第 {start_row + 1}～{start_row + len(shown)} 行；"
                               f"接着读传 table=「{name}」、start_row={start_row + len(shown)}")
            tables.append(one)
        out["表格"] = tables
        if len(grids) > _GRID_CAP:
            out["还有表没给"] = (f"这份一共 {len(grids)} 张表，上面只给了前 {_GRID_CAP} 张；"
                               "要别的表用 table 传表名或序号。")
    scan_only = not (content.text or "").strip() and (content.raw_pdf is not None or content.remote_pdf is not None)
    if content.is_visual or scan_only:
        # 有图没字 = 扫描件或照片。**别装作读出来了**（8-27 视觉实测口径不放宽）。
        # 整份直发的扫描件 PDF（`raw_pdf`，没有渲染成图）原先不算 `is_visual`，回给模型的既没有正文也没有这一句（2026-11-08 补）
        out["正文"] = ""
        # 只回给模型（工具结果）：告诉它走哪条工具。2026-10-15 去掉「恒需人工核对」那半句免责
        out["怎么办"] = ("这份没有电子文字（扫描件或照片），内容全在图里，这条工具读不出来。"
                         "要把它逐字抄出来，用 convert_file、target 填 text。")
    elif content.has_visual_pages:
        out["还要注意"] = "这份里有几页只有图、没有文字层，那几页的内容不在上面的正文里。"
    return _dump(out)


def _clamp(value, default: int, cap: int) -> int:
    try:
        got = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(got, cap))


def _clamp0(value) -> int:
    """从第几个起（0 起数）：不给、给坏了、给负数都当 0。"""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 转格式

def _order_no_of_files(conn: sqlite3.Connection, ids) -> str:
    """这几份文件挂着的那一单的订单号（判据只在 `order_ops.order_no_of_files`，整理页同一份）。"""
    from bll.store.order_ops import order_no_of_files

    return order_no_of_files(conn, ids)


def _kb_convert_refusal(conn: sqlite3.Connection, ids) -> str:
    """要转的里面有这个人看得见的知识库原件：整趟不转，回那一句；没有回空串（2026-11-08 复核）。

    转出来的那一份登记成库里一份业务文件（`converted`，`search_files` / `recent_files` 列得出、按编号读得到），
    看不到知识库的人（`hidden_file_ids` 对原件那几条）也就读得到原件的内容——同网页 Excel 页「转成 xlsx」那一道
    （`web/server/excel_work.convert`）。原件只给看（`read_file` 照读），要别的格式在知识库那一边打开、另存。
    看不见的原件交给取件那一句说（`tools._library_file`）；几份里夹着一份也整趟不转并点名（同 `_fetch`
    「少了一份而没人发现」那条：悄悄按剩下的几份转出来，人不会知道少了什么）。一条 IN 查询，不取件。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND, hidden_file_ids, kb_original_ids

    wanted = list(dict.fromkeys(_ids_of(ids)))
    kb = kb_original_ids(conn, wanted) if wanted else set()
    if not kb:
        return ""
    hidden = hidden_file_ids(conn, sorted(kb), rows=[{"id": i, "doc_kind": KB_ORIGINAL_KIND} for i in kb])
    seen = [i for i in wanted if i in kb and i not in hidden]
    if not seen:
        return ""
    if len(wanted) == 1:
        return KB_NOT_CONVERTED_SAID
    return f"其中编号 {'、'.join(str(i) for i in seen)} 是知识库里的原件，不转格式，这一次一份都没有转。"


def convert_file(conn: sqlite3.Connection, args: dict, ctx) -> str:
    """把一份 / 几份文件转成另一种格式（**写操作**：落文件、登记档案、上云）。

    出口全部是格式页那几条（`bll/formats/any_export`），一条都不重写。产物挂到
    `ctx.outputs` 上，由对话服务发给界面摆成一张点得开的卡片。

    `notes`（2026-10-06）：用户在对话里对这次转换说的更正或补充（「交期改 10 月 8 日」）。原先这个工具
    没有地方带它，对话里说过的话一个字都进不了转换。走整理页「临时信息」那一条：当最后一份原文，
    冲突时以它为准，结果里点名哪几格按它填的。确认卡片上原样回显（铁律 2）。
    """
    from bll.formats import any_export

    notes = str(args.get("notes") or "").strip() or None
    target = str(args.get("target") or "").strip().lower()
    if target not in TARGETS:
        return ("target 只能是：" + "、".join(f"{k}（{v}）" for k, v in TARGETS.items())
                + f"。收到的是「{args.get('target')}」。"
                  "转 CAD（DXF）这里做不了——那一条要先定图上的比例，比例错了玻璃就切错，"
                  "必须在整理页当面确认；用 open_page 打开 format（整理页）做。")
    layout = str(args.get("layout") or "").strip()
    from bll.ai import convert_more

    if layout in convert_more.LAYOUTS:
        # 整理页「转 Excel」里另外几条（2026-10-14 补进对话；2026-11-09 加玻璃尺寸表）：照原样排版 / 玻璃尺寸统计 /
        # 图纸清单 / 玻璃尺寸表（加工图），走 `bll/ai/convert_more` → 整理页同一份出口；不在 excel_layouts 那张版式表里，先截走
        return _convert_more(conn, args, ctx, layout, target)
    if layout:
        why = _check_layout(layout, target)
        if why:
            return why

    ids, defaulted = _default_ids(args, "file_ids", ctx)
    page_map, bad = _page_map(args, ctx, ids)
    if bad:
        return bad
    got, why = _fetch(conn, ids, pages=page_map, refuse_kb=True)     # 知识库原件不转（2026-11-08 复核）
    if got is None:
        return why
    got = without_archives(got)                                        # 压缩包换成里面的文件（2026-11-18）
    if defaulted:
        got.notes.insert(0, defaulted)
    paths, kinds = got.paths, _kinds(got.paths)
    stop = getattr(ctx, "should_stop", None)
    out_path = _product_path(got, target, layout)

    if target == "text":
        path, said = any_export.export_text_file(paths, conn=conn, out_path=out_path,
                                                 should_stop=stop)
    elif target == "images":
        path, said = _to_images(any_export, paths, kinds, conn, should_stop=stop)
    elif target == "pdf" and all(k == "drawing" for k in kinds):
        if len(paths) > 1:
            # 几份图纸转 PDF：分开转还是并成一份，要用户说（2026-10-14 用户「放几份图纸转pdf的时候就问用户是分开转
            # 还是并成一份」，与整理页那扇小窗同一个问题、同一个出口 `any_export.export_drawings_pdf`）
            return _drawings_pdf(conn, args, ctx, got, stop)
        path, said = any_export.export_drawing_pdf(paths[0], conn=conn, out_path=out_path,
                                                   should_stop=stop)
    elif layout in _stopped_formats():
        return f"《{_layout_title(layout)}》这家厂停用了，转不了。"
    elif any_export.is_doc_layout(layout):
        # 厂里那几种单据**只出得了模板那一种文件**：合同 / 订单 / 对账单的模板是 xlsx，大合同是 docx（2026-11-01）
        need = "word" if any_export.doc_format(layout) == "docx" else "excel"
        if target != need:
            return (f"《{_layout_title(layout)}》是照厂里那份真模板填出来的，模板本身就是 {TARGETS[need]}，"
                    f"出不了{TARGETS[target]}。要这一种版式就把 target 改成 {need}。")
        # 几份委外单一起转时一份委外单出一份（2026-10-16 用户拍板，`any_export.export_docs_with_layout`）。
        # 合同上「合同号」那一格由程序填这几份文件所在那一单的订单号（2026-10-23 只用订单号；几份不在同一单、
        # 没挂单、那一单还没有订单号都空着）
        docs = any_export.export_docs_with_layout(
            paths, layout_key=layout, conn=conn, out_path=out_path, should_stop=stop,
            notes=notes, order_no=_order_no_of_files(conn, ids))
        if len(docs) > 1:
            return _offer_many(conn, ctx, got, docs)
        path, said = docs[0]
    else:
        path, said = any_export.export_content_as(
            paths, fmt=_FMT_OF[target], conn=conn, layout_key=layout, out_path=out_path,
            should_stop=stop, notes=notes)

    if not path:
        return said or "这一次没转出文件来。"
    fid = _registered_id(conn, path)
    _offer(ctx, file_id=fid, name=Path(path).name, path=path, note=said)
    tail = _OFFERED.format(f"（文件 #{fid}）" if fid else "")
    if got.notes:
        tail += "　取件说明：" + "；".join(got.notes)
    return said + tail


def _convert_more(conn: sqlite3.Connection, args: dict, ctx, layout: str, target: str) -> str:
    """照原样排版 / 玻璃尺寸统计 / 图纸清单 / 玻璃尺寸表（加工图）：几条都只出 Excel。产物照常摆进对话（`ctx.outputs`）。"""
    from bll.ai import convert_more

    title = convert_more.LAYOUTS[layout]
    if target != "excel":
        return f"「{title}」只出 Excel，把 target 改成 excel。"
    ids, defaulted = _default_ids(args, "file_ids", ctx)
    page_map, bad = _page_map(args, ctx, ids)
    if bad:
        return bad
    got, why = _fetch(conn, ids, pages=page_map, refuse_kb=True)     # 知识库原件不转（2026-11-08 复核），同 convert_file
    if got is None:
        return why
    got = without_archives(got)                                        # 压缩包换成里面的文件（2026-11-18）
    if defaulted:
        got.notes.insert(0, defaulted)
    path, said, fid = convert_more.run(layout, conn, got.paths, got.names,
                                       should_stop=getattr(ctx, "should_stop", None))
    if not path:
        return said or "这一次没转出文件来。"
    _offer(ctx, file_id=fid, name=Path(path).name, path=path, note=said)
    tail = _OFFERED.format(f"（文件 #{fid}）" if fid else "")
    if got.notes:
        tail += "　取件说明：" + "；".join(got.notes)
    return said + tail


def brief_convert_file(conn: sqlite3.Connection, args: dict, ctx=None):
    """工具条上那一句（`ToolSpec.brief`，2026-12-06）：把哪几份文件转成什么、哪种版式、并不并成一份。
    没给编号 = 对话里最近放进来的那一批（同 handler 的 `_default_ids`）；看不见的那几份不摆名字（`tool_brief.file_said`）。"""
    from bll.ai import arg_labels, convert_more
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row, file_said, listed

    ids, _defaulted = _default_ids(args, "file_ids", ctx)
    names = [file_said(conn, i) for i in _ids_of(ids)]
    target = str(args.get("target") or "").strip().lower()
    to = TARGETS[target].split("（")[0] if target in TARGETS else (str(args.get("target") or "").strip() or "（没给）")
    layout = str(args.get("layout") or "").strip()
    layout_zh = (convert_more.LAYOUTS.get(layout) or arg_labels.say("convert_file", "layout", layout)[0]) if layout else ""
    merge = _merge_choice(args)
    said = "转成" + (" " if to[:1].isascii() else "") + to       # 「转成 Excel」「转成图片」
    if layout_zh:
        said += f"，版式「{layout_zh}」"
    if merge is not None and len(names) > 1:
        said += "，并成一份" if merge else "，分开转"
    if not names:
        said = f"把文件（没给是哪几份）{said}"
    elif len(names) == 1:
        said = f"把{names[0]}{said}"
    else:
        said = f"把 {len(names)} 份文件{said}：{listed(names, '份')}"
    pages = args.get("pages")
    rows = (Row("文件", "、".join(names)), Row("转成", to), Row("版式", layout_zh),
            Row(arg_labels.label("convert_file", "pages"), "" if pages in (None, "", []) else str(pages)),
            Row(arg_labels.label("convert_file", "notes"), str(args.get("notes") or "").strip()),
            Row(arg_labels.label("convert_file", "merge"), "" if merge is None else ("是" if merge else "否")))
    return Brief(said + "。", rows=rows, lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), unit="份")


#: 几份图纸转 PDF 没说分开还是并成一份时回给模型的那句（只给模型看：让它去问用户）
ASK_MERGE = ("这几份都是图纸，转 PDF 之前要先问用户：分开转（每份各出一份 PDF），还是并成一份（按顺序画进同一份 PDF，"
             "书签按每份图纸分好）？问清了再调一次 convert_file，merge 填 true（并成一份）或 false（分开转）。")


def _merge_choice(args: dict):
    """`merge` 那一格：True / False；没给或认不出返回 None（= 还没问用户）。"""
    raw = args.get("merge")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().lower() in ("true", "false", "是", "否"):
        return raw.strip().lower() in ("true", "是")
    return None


def precheck_convert_file(conn: sqlite3.Connection, args: dict) -> str:
    """弹确认卡之前看一眼（`ToolSpec.precheck`）：几份图纸转 PDF 而没说分开还是并成一份，先拦下叫模型去问用户，
    别让人确认一张参数不全的卡。只按库里的文件名认图纸（.dwg / .dxf），不取件；认不出的交给 handler 再判一次。
    点名的文件里有看得见的知识库原件（2026-11-08 复核，`_kb_convert_refusal`）：先拦下（没点名、用会话里那几份的由 handler 拦）。"""
    from bll.ai.tools import file_name

    refused = _kb_convert_refusal(conn, args.get("file_ids"))
    if refused:
        return refused
    if str(args.get("target") or "").strip().lower() != "pdf" or _merge_choice(args) is not None:
        return ""
    ids = args.get("file_ids")
    if not isinstance(ids, list) or len(ids) < 2:
        return ""
    names = [file_name(conn, i) for i in ids]
    if names and all(str(n).lower().endswith((".dwg", ".dxf")) for n in names):
        return ASK_MERGE
    return ""


def _drawings_pdf(conn: sqlite3.Connection, args: dict, ctx, got: Got, stop) -> str:
    """几份图纸转 PDF：分开转 / 并成一份（`any_export.export_drawings_pdf`，整理页那扇小窗选完走的就是它）。"""
    from bll.formats import any_export

    merge = _merge_choice(args)
    if merge is None:
        return ASK_MERGE
    paths, said = any_export.export_drawings_pdf(got.paths, merge=merge, conn=conn, should_stop=stop,
                                                 names=got.names)
    if not paths:
        return said or "这一次没转出文件来。"
    for path in paths:
        _offer(ctx, file_id=_registered_id(conn, path), name=Path(path).name, path=path, note=said)
    tail = _OFFERED.format("")
    if got.notes:
        tail += "　取件说明：" + "；".join(got.notes)
    return said + tail


#: 产物的扩展名（转图片一次出一批，名字不归我们定，所以不在表里）
_EXT_OF = {"text": "txt", "excel": "xlsx", "pdf": "pdf", "word": "docx"}


def _product_path(got: Got, target: str, layout: str) -> Path | None:
    """产物落哪儿、叫什么。返回 None = 让出口按自己那套命名。

    **按库里那份文件的名字命名，不按取件回来那条路径**（见 `Got` 的口径）：
    云端取回的缓存是内容寻址的，照它命名，用户在对话里收到的文件会叫
    「841eccaf…._文字_20260920.txt」。名字是这份产物唯一的自述——转出来一份连
    「这是谁家哪一单的什么单据」都看不出的文件，等于没转。
    """
    ext = _EXT_OF.get(target)
    if not ext:
        return None
    from bll import clock
    from bll.exports import export_root

    what = "文字" if target == "text" else (_layout_title(layout) if layout else "整理")
    try:
        return Path(export_root()) / f"{got.stem}_{what}_{clock.stamp()}.{ext}"
    except OSError:
        return None          # 导出目录建不出来：交给出口自己去报那句话，别在这里吞掉


def _to_images(any_export, paths: list[str], kinds: list[str],
               conn: sqlite3.Connection, *, should_stop=None) -> tuple[str, str]:
    """转图片：图纸走排版渲染，PDF 逐页渲。两条都**不经过模型**。"""
    if len(paths) > 1:
        return "", "转图片一次只转一份（几份要分几次转）。"
    if kinds[0] == "drawing":
        return any_export.export_drawing_images(paths[0], conn=conn, should_stop=should_stop)
    if kinds[0].startswith("pdf_"):
        return any_export.pdf_to_images(paths[0], conn=conn, should_stop=should_stop)
    return "", (f"「{Path(paths[0]).name}」是{kinds[0]}，不是 PDF 也不是 CAD 图纸，"
                "转不成一页一张的图片。")


def _check_layout(layout: str, target: str) -> str:
    """版式名对不对。对不上就把能选的逐条摆出来（认不出的版式也摆，并写明为什么）。"""
    from bll.formats.excel_layouts import available

    rows = available()
    if any(r.key == layout for r in rows):
        return ""
    return ("没有叫「{}」的导出版式。能选的是：{}。不指定版式就把 layout 留空，"
            "由模型自己看着整理。".format(
                layout, "、".join(f"{r.key}（{r.title}）" for r in rows)))


def _stopped_formats() -> set:
    """这家厂停用的出单格式（2026-12-03）：明言AI 也不拿它出单据。"""
    try:
        from bll.formats import company_templates as ct

        return ct.hidden_keys()
    except Exception:  # noqa: BLE001
        return set()


def company_formats_note() -> str:
    """`convert_file` 工具描述后面接的那一句（2026-12-03 出单格式，只给模型看）：这家厂新建的格式的键与名字、换过名字的、
    停用的。一样都没有回空串——工具表逐字不变（前缀缓存照旧命中）。"""
    try:
        from bll.formats import any_export
        from bll.formats import company_templates as ct

        recs = ct.active()
    except Exception:  # noqa: BLE001
        return ""
    new = [f"{r.key}（{r.title}）" for r in ct.new_formats() if any_export.is_doc_layout(r.key)]
    renamed = [f"{k} 叫「{r.name}」" for k, r in recs.items() if ct.is_builtin(k) and r.replaced and r.name]
    hidden = sorted(ct.hidden_keys())
    parts = []
    if new:
        parts.append("这家厂自己新建的单据版式（target 填 excel，layout 填括号前的键）：" + "、".join(new))
    if renamed:
        parts.append("这家厂换过格式的：" + "、".join(renamed))
    if hidden:
        parts.append("这家厂停用了、不能用的：" + "、".join(hidden))
    return ("".join(f"{p}。" for p in parts)) if parts else ""


def _layout_title(layout: str) -> str:
    from bll.formats.excel_layouts import available

    for row in available():
        if row.key == layout:
            return row.title
    return layout


def _offer_many(conn: sqlite3.Connection, ctx, got, docs: list[tuple[str, str]]) -> str:
    """一次转出几份（几份委外单各出一份单据）：每一份都摆进对话，回给模型的话逐份说。"""
    lines, offered = [], 0
    for i, (path, said) in enumerate(docs, 1):
        if not path:
            lines.append(f"第 {i} 份没转出来：{said or '原因不明'}")
            continue
        fid = _registered_id(conn, path)
        _offer(ctx, file_id=fid, name=Path(path).name, path=path, note=said)
        offered += 1
        lines.append(f"第 {i} 份{f'（文件 #{fid}）' if fid else ''}：{said}")
    tail = _OFFERED.format(f"（共 {offered} 份）") if offered else ""
    if got.notes:
        tail += "　取件说明：" + "；".join(got.notes)
    return "　".join(lines) + tail


def _registered_id(conn: sqlite3.Connection, path: str) -> int | None:
    """刚写出来的产物在 `files` 里的编号。

    `any_export` 那几条出口内部已经 `register_export` 过了（产物要上云，换台机器也打得开），
    但它们只返回路径。这里按 `src_path` 回查——`register_file` 存的就是 `str(path)`，
    对得上。查不着返回 None：**那时一个字都不许提「文件 #N」**，卡片照样能按路径打开。
    """
    try:
        row = conn.execute(
            "SELECT id FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1",
            (str(Path(path)),)).fetchone()
    except sqlite3.Error:
        return None
    return int(row["id"]) if row is not None else None


def _offer(ctx, *, file_id: int | None, name: str, path: str, note: str) -> None:
    """把产物挂到本轮的产出清单上（对话服务取走，发 file_ready 给界面摆卡片）。

    `ctx` 拿不到（有人直接调 handler、或旧签名）时**静默跳过**：文件本来就已经写出来了，
    卡片摆不出来不该把一次成功的转换说成失败（同 `register_export` 那条：记账失败不影响导出）。
    """
    outputs = getattr(ctx, "outputs", None)
    if outputs is None:
        return
    outputs.append({"file_id": file_id, "name": name, "path": path, "note": note})


# ---------------------------------------------------------------- 核对

def check_files(conn: sqlite3.Connection, args: dict, ctx=None) -> str:
    """拿几份文件互相核对（只读，**不落库**），出一份简单版核对报告。

    与核对页「把文件拖进核对框」走同一份代码：`read_box` 读框 → `run_box_check` 跑规则
    → `report_text.build` 出报告（2026-11-04 起的形状：「发现 N 处问题」逐条一句话 + 在哪儿，
    「其余」最多三行：对上了 / 要留意 / 没核）。
    `use_ai=true` 时改走 `ai_review.run_ai_check`——AI 先看文件理解语义，**数字仍然由
    模块算**（铁律 1），AI 的意见是报告里 rule_id 以 `ai-` 开头的那几条。

    **核对要求**（2026-11-04 用户「这一点需要在ai会话窗里面也能做到」）：`focus` 是用户的原话（按词表认，
    同核对页那一格），`aspects` / `skip` / `items` 是模型自己读成的（程序再核一遍：样子只认那几个键，编号只认
    框里真读出来的）；对话里文件卡片上「核对项」勾的（`session_files` 那一份的 `check`）也并进来。
    判据、怎么筛、上限怎么放开都在 `bll/check/focus`。
    """
    from bll.check import focus as focus_mod
    from bll.check.from_files import describe_boxes, read_box

    ids, defaulted = _default_ids(args, "file_ids", ctx)
    page_map, bad = _page_map(args, ctx, ids, args.get("compare_with"))
    if bad:
        return bad
    got, why = _fetch(conn, ids, pages=page_map)
    if got is None:
        return why
    notes = ([defaulted] if defaulted else []) + list(got.notes)
    jobs = [("核对框 1", got.paths)]
    id_paths = dict(zip(_ids_of(ids), got.paths))
    if args.get("compare_with"):
        other, why_b = _fetch(conn, args.get("compare_with"), what="compare_with", pages=page_map)
        if other is None:
            return why_b
        jobs.append(("核对框 2", other.paths))
        notes.extend(other.notes)
        id_paths.update(zip(_ids_of(args.get("compare_with")), other.paths))

    stop = getattr(ctx, "should_stop", None)
    boxes = [read_box(paths, label=label, should_stop=stop) for label, paths in jobs]
    if not any(b.has_content() for b in boxes):
        # 扫描件与照片 2026-09-23 起也读（先让视觉模型抄成文字）；走到这儿是连抄都没抄出来
        return "这几份文件里没有一份读得出可核对的内容。各框的情况：" + describe_boxes(boxes)

    vocab, vocab_note = _vocabulary(conn)
    cfg = _rules_cfg()
    focus_text = str(args.get("focus") or "").strip()
    want = focus_mod.merge(focus_mod.from_args(args, focus_mod.catalog_of(boxes), cfg),
                           _check_picks(ctx, id_paths))
    run_cfg = focus_mod.cfg_for(cfg, want, focus_text)
    ai_note = ""
    if bool(args.get("use_ai")):
        from bll.check.ai_review import run_ai_check

        got = run_ai_check(boxes, rules_cfg=run_cfg, vocab=vocab)
        report = got.report
        # 只回给模型（读的工具，结果在工具条「展开」里）：模型要知道 use_ai 这一趟成没成，好如实回答。
        # 2026-10-15 改了措辞（不再写「AI 那一步…」）
        ai_note = (f"模型 {got.model or '未提供'} 看过这几份文件。" if got.ok
                   else f"模型没看成：{got.error or '未提供原因'}；报告是按规则跑的。")
        if got.notes:
            from bll.check.ai_review import dedupe_notes

            ai_note += "　" + "；".join(dedupe_notes(got.notes)[:5])
    else:
        from bll.check.from_files import run_box_check

        report = run_box_check(boxes, run_cfg, vocab=vocab)

    from bll.check.report_text import build

    focused = focus_mod.apply(report.findings, report.tallies, want, focus_mod.catalog_of(boxes), cfg)
    text = build(focused.findings, checked_rules=focus_mod.checked_rules(focused, report.checked_rules),
                 tallies=focused.tallies, scope=describe_boxes(boxes),
                 heading="核对报告", cfg=cfg, focus_lines=focused.lines)
    tail = [text]
    if want.unread and focus_text:
        # 只回给模型：它能改用 aspects / items 再调一次
        tail.append("核对要求按词表一样都没认出来，这一趟照全部核了。要只核几样就填 aspects（键："
                    + "、".join(f"{k} {n}" for k, n in focus_mod.ASPECTS)
                    + "），只核几片就把编号照文件里的写法填进 items。")
    if ai_note:
        tail.append(ai_note)
    if vocab_note:
        tail.append(vocab_note)
    if notes:
        tail.append("取件说明：" + "；".join(notes))
    tail.append("这份报告是按规则确定性跑出来的，上面的数字一个都没有重算；"
                "如实转述给用户，别挑着说。")
    return "\n".join(tail)


def _check_picks(ctx, id_paths: dict) -> dict:
    """对话里文件卡片上「核对项」勾的（`session_files` 那一份的 `check`）：{本机路径: {"items", "aspects", "columns"}}。"""
    out: dict = {}
    for f in getattr(ctx, "context_files", None) or []:
        if not isinstance(f, dict) or not isinstance(f.get("check"), dict):
            continue
        try:
            fid = int(f.get("file_id"))
        except (TypeError, ValueError):
            continue
        pick = f["check"]
        if fid in id_paths and any(pick.get(k) for k in ("items", "aspects", "columns")):
            out[id_paths[fid]] = {k: list(pick.get(k) or []) for k in ("items", "aspects", "columns")}
    return out


def _rules_cfg() -> dict:
    try:
        from bll.config import load_check_rules

        return load_check_rules() or {}
    except Exception:  # noqa: BLE001 - 配置坏了不该让核对整个跑不起来
        return {}


def _vocabulary(conn: sqlite3.Connection):
    """语义词表（词典页那张 `normalize_dict`）。装不上就按字面比，**并且说出来**。

    口径与核对页 `_BoxCheckWorker._vocabulary` 同一份：空词表下 `semantics._plain` 会对
    每个不相等的格说「词典里也查不到这两个词的关系」——词典根本没打开却宣称查过，
    那是假话（2026-09-17 修过一次）。
    """
    from bll.check.semantics import Vocabulary

    try:
        return Vocabulary.from_db(conn), ""
    except Exception as exc:  # noqa: BLE001 - 词表是锦上添花，读不到不该拦住核对
        import sys

        print(f"[ai] 语义词表读不到，本次按字面比: {exc!r}", file=sys.stderr, flush=True)
        return Vocabulary(), f"这一次没用上知识库「归一词典」：{exc}"


# ---------------------------------------------------------------- 刚放进来的那份

def recent_files(conn: sqlite3.Connection, args: dict, ctx=None) -> str:
    """最近登记进库的文件（只读）：给模型 file_id。

    为什么要有这一条：用户把一份合同**拖进对话**、点了「解析入库 / 只登记档案」之后，
    那份文件就有了 file_id，但模型无从得知——`order_files` 要先指一单，而刚拖进来的
    文件多半还没挂到任何一单上。没有这条，用户说「把刚才那份转成订单」时模型只能猜。

    **知识库原件一份都不列**（2026-11-08，`customer_overview.KB_ORIGINAL_KIND`）：库里最近登记的不列，本会话名单里
    恰好有它的也拿掉——知识页与原件在知识库那一边找（kb_page_search / kb_page_get）。
    """
    from bll.ai.library_tools import _where_of  # noqa: PLC2701 - 「挂在哪一单」的写法只此一份
    from bll.ai.tools import name_of
    from bll.store.customer_overview import KB_ORIGINAL_KIND, doc_kind_zh, is_kb_original

    limit = _clamp(args.get("limit"), 10, 50)
    mine = context_ids(ctx)
    earlier = [i for i in context_ids(ctx, batch_only=False) if i not in mine]
    session_ids = mine + earlier
    from bll.store.customer_overview import visible_files_cond

    # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：库里最近登记的只列挂在已确认的单上的；本会话放进来的照列（他自己放的）
    seen, seen_params = visible_files_cond("f")
    rows = [dict(r) for r in conn.execute(
        "SELECT f.id, f.src_path, f.archive_path, f.oss_key, f.doc_kind, f.created_at,"
        " o.id AS oid, o.order_no FROM files f LEFT JOIN orders o ON o.id = f.order_id"
        " WHERE (f.doc_kind IS NULL OR f.doc_kind <> ?)"
        + (f" AND {seen}" if seen else "")
        + " ORDER BY f.id DESC LIMIT ?", (KB_ORIGINAL_KIND, *seen_params, limit))]
    if not rows and not session_ids:
        return "库里还没有登记任何文件。"

    def _row(r: dict) -> dict:
        name = name_of(r)
        # 单据类型码翻中文只走 `doc_kind_zh` 一处（2026-10-04 第五波 W21：原先这里另抄一份兜底判断）
        return {"file_id": int(r["id"]), "文件名": name or "（无文件名）",
                "单据类型": doc_kind_zh(r.get("doc_kind")),
                "登记时间": r.get("created_at") or "未提供",
                "挂在哪一单": _where_of(r)}

    out = [_row(r) for r in rows if int(r["id"]) not in session_ids]
    payload: dict = {"说明": f"库里最近登记的 {len(out)} 份文件，新的排在前面。"
                             "读内容用 read_file，转格式用 convert_file，核对用 check_files。"}
    if session_ids:
        # **本会话放进来的单列在前**（2026-09-23）：用户说「这几份」指的是最近那一批，
        # 别拿库里更早的历史文件顶上——那正是「时常读错文件，引用错误的历史文件」的来处。
        # 2026-10-14 再分两组：最近那一批 / 这个会话早先放进来的（后者只在用户点名时才用）
        marks = ",".join("?" for _ in session_ids)
        got = {int(r["id"]): dict(r) for r in conn.execute(
            "SELECT f.id, f.src_path, f.archive_path, f.oss_key, f.doc_kind, f.created_at,"
            f" o.id AS oid, o.order_no FROM files f LEFT JOIN orders o ON o.id = f.order_id"
            f" WHERE f.id IN ({marks})", tuple(session_ids))}
        # 会话名单里恰好有知识库原件的拿掉（不说「查不到这条记录」——它在，只是不在这里列）
        kb = {i for i, r in got.items() if is_kb_original(r)}
        if kb:
            mine = [i for i in mine if i not in kb]
            earlier = [i for i in earlier if i not in kb]

        def _listed(ids):
            return [_row(got[i]) if i in got else {"file_id": i, "文件名": "（库里查不到这条记录）"}
                    for i in ids]

        if mine:
            payload["最近那一批（用户说「这几份」「刚才的文件」指的就是它们）"] = _listed(mine)
        if earlier:
            payload["这个会话早先放进来的（用户点名才用）"] = _listed(earlier)
    payload["文件"] = out
    return _dump(payload)
