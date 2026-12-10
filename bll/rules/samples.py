"""规则样本库：一单的原件 + 员工开的单据，草稿规则试转时拿来回归（2026-10-16「规则学习」第 ⑤ 件）。

由来：照 ALA 那一单审规则时，拿以前那一单（青岛沐鑫 09-18 的下单资料 + 人工合同）回归，才查出新规则会让模型编出
原件没有的「信义原片」。以前那些「原件 + 人工合同」只躺在开发机的文件夹里，明言AI 拿不到、也没人记得拿来回归。

**存在哪**：公司知识那张表 `knowledge_pages`，`kind = "sample"`、公司共享（`owner` 空）——同「用户记忆」的办法，
那张表已在公司库上建好并授权，零 DDL。正文是一段 JSON：`{"originals": [文件编号…], "human": 文件编号, "layout": 版式}`；
文件本身就是库里登记过、传上了云的那几份（`files` 表），换台电脑照样取得回来。**不是给模型看的字**：
挑规则与公司知识（`assemble._keys_ok`）、参考资料检索与向量（`retrieve.searchable`）、知识库那两个页签（`store.list_pages`）
一律不收它（`bll/knowledge/model.SAMPLE_KIND` 那里写着）。

权限照公司知识那一套（`bll/knowledge/store`）：存成已确认要「审核确认」，没有就存成待确认（照样能拿来回归——
样本只是试转用的输入，不进提示词）；删要「维护知识库」。
纯 bll、零 Qt。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from bll.knowledge.model import SAMPLE_KIND, Page

#: 能当样本的版式（厂里那几种单据；「不附明细的合同」也是合同）
LAYOUTS = ("contract", "contract_flat", "order", "statement", "statement_plain", "detail")
#: 样本那一行「单据」那一格的值（见 `add`：老版本按它跳过）
SAMPLE_DOC_KIND = "规则样本"


@dataclass
class Sample:
    id: int
    title: str
    layout: str
    originals: list = field(default_factory=list)
    human: int | None = None
    note: str = ""
    #: 转这一单时要和原件一起交进去的「临时信息」（2026-10-16 比对组：组1、组4 的员工是看着人手写的那几句开的，
    #: 回归时不带上它，转出来的天然对不上）
    notes: str = ""
    status: str = "confirmed"
    created_by: str = ""

    def shown(self) -> dict:
        from bll.knowledge.model import STATUS_ZH

        return {"编号": self.id, "叫什么": self.title, "版式": self.layout, "原件": [f"#{i}" for i in self.originals],
                "人工开的": f"#{self.human}" if self.human else "（没有）", "说明": self.note,
                "临时信息": self.notes or "（没有）",
                "状态": STATUS_ZH.get(self.status, self.status), "谁存的": self.created_by}


def _ids(raw) -> list[int]:
    if isinstance(raw, (int, str)):
        raw = [raw]
    out: list[int] = []
    for x in raw or []:
        try:
            n = int(str(x).strip().lstrip("#"))
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in out:
            out.append(n)
    return out


def _from_page(page: Page) -> Sample | None:
    try:
        data = json.loads(page.body or "{}")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    human = _ids(data.get("human"))
    return Sample(id=int(page.db_id or 0), title=page.title, layout=str(data.get("layout") or ""),
                  originals=_ids(data.get("originals")), human=human[0] if human else None,
                  note=str(data.get("note") or ""), notes=str(data.get("notes") or ""),
                  status=page.status, created_by=page.updated_by or "")


def add(conn, *, originals, human, layout: str, title: str = "", note: str = "",
        updated_by: str = "", notes: str = "") -> tuple[bool, str, int | None]:
    """存一份样本。回 (成没成, 说给人听的一句, 编号)。文件编号要在库里（`files` 表）真有。
    `notes`：转这一单时要一起交进去的临时信息（回归时照它转）。"""
    from bll.knowledge import store

    orig = _ids(originals)
    hum = _ids(human)
    layout = str(layout or "").strip()
    if not orig:
        return False, "没说原件是哪几份（要库里的文件编号）。", None
    if not hum:
        return False, "没说员工开的那份是哪一份（要库里的文件编号）。", None
    if layout not in LAYOUTS:
        return False, f"版式只能是 {' / '.join(LAYOUTS)}，收到的是「{layout}」。", None
    missing = [i for i in orig + hum if not _file_exists(conn, i)]
    if missing:
        return False, "库里没有这几份文件：" + "、".join(f"#{i}" for i in missing) + "。", None
    title = str(title or "").strip() or f"样本（原件 #{orig[0]}，人工 #{hum[0]}）"
    data = {"originals": orig, "human": hum[0], "layout": layout, "note": str(note or "").strip()}
    if str(notes or "").strip():
        data["notes"] = str(notes).strip()
    body = json.dumps(data, ensure_ascii=False)
    # 「单据」恒填「规则样本」：没有这个类型的老版本（2026-10-16 之前）装配公司知识时，看见这一格对不上
    # 就跳过这一页（同参考资料那个办法）——不然老版本转合同时会把这段 JSON 当一页公司知识发给模型
    page = Page(slug="", title=title, body=body, kind=SAMPLE_KIND, owner="", status="confirmed",
                feature="format", layout=layout, doc_kind=SAMPLE_DOC_KIND)
    ok, said = store.add_page(conn, page, updated_by=updated_by)
    if not ok:
        return False, said, None
    return True, said, page.db_id


def _file_exists(conn, fid: int) -> bool:
    try:
        return conn.execute("SELECT 1 FROM files WHERE id = ?", (int(fid),)).fetchone() is not None
    except Exception:  # noqa: BLE001 - 查不了就当有：真取不到时试转那一步会照实说
        return True


def list_samples(conn, *, layout: str = "") -> tuple[list[Sample], str]:
    """样本库里的样本（新的在前）。`layout` 给了就只列这一族（不附明细的合同也是合同）。待确认的也列（照样能回归）。"""
    from bll.knowledge import store
    from bll.knowledge.model import LAYOUT_ALIAS

    pages, why = store.list_pages(conn, owner="", kind=SAMPLE_KIND, limit=200)
    out = []
    want = LAYOUT_ALIAS.get(layout, layout) if layout else ""
    for p in pages:
        if p.status == "hidden":
            continue
        s = _from_page(p)
        if s is None:
            continue
        if want and LAYOUT_ALIAS.get(s.layout, s.layout) != want:
            continue
        out.append(s)
    out.sort(key=lambda s: -s.id)
    return out, why


def delete(conn, ids, *, updated_by: str = "") -> str:
    """删几份样本（只删样本那一行，原件与人工开的那份文件一份不动）。"""
    from bll.knowledge import store

    want = _ids(ids)
    if not want:
        return "没说删哪一份样本。"
    samples, why = list_samples(conn)
    if why:
        return why
    have = {s.id for s in samples}
    hit = [i for i in want if i in have]
    if not hit:
        return "样本库里没有这几份：" + "、".join(f"#{i}" for i in want) + "。"
    said = store.delete_pages(conn, hit, updated_by=updated_by)
    if said.startswith("已删除"):
        said = f"已删除 {len(hit)} 份样本（原件与员工开的那份文件没动）。"
    skipped = [i for i in want if i not in have]
    if skipped:
        said += " 样本库里没有：" + "、".join(f"#{i}" for i in skipped) + "。"
    return said
