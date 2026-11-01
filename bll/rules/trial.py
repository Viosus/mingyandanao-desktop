"""草稿规则试转与样本回归（2026-10-16「规则学习」第 ② 件）。

用户：「现在的ai会话框里面可不可以进行我们现在的规则总结……通过发给你三份文件，然后自己总结规则」→「这些都做吧」。
照 ALA 那一单审规则时最值钱的两步：**按新规则把这一单的原件重转一遍、和员工开的那份对照**；再**拿以前的单子
（样本库，`samples.py`）按新规则转一遍**，看新规则有没有把别的单弄坏——青岛沐鑫那一单就是这么查出「信义原片」的
（规则示例里 ALA 的原话被模型抄到了另一单上）。

- `convert`：照草稿（`drafts.drafted`）走整理页同一条路（`any_export.plan_doc_with_layout` + `render_plan`；
  订货明细走 `export_content_as`），产物落 `<data_root>/cache/rule_trial/`，**不登记、不上云、不进回执**
  （`drafts.in_trial`）。缺漏确认窗那一步当人一路按「照这样出」：程序规则预填的本厂写法与「我的记忆」照填，
  别的空着，空着的那几格交回去（`asks`），说给人听「转的时候会问这几格」。
- `regress`：每份样本照现有规则转一次、照草稿转一次，各自和员工那份对照（`contract_diff`），两次的差异行一比：
  草稿之后多出来的是「新冒出来的」，少了的是「修好了的」。照现有规则那一次按规则指纹记在内存里
  （同一段对话里改了几版草稿，照现有规则那一次不用重跑）。几份样本并着跑（`rule_learn.parallel`），
  每个线程自己进 `drafted`（`ContextVar` 不跨线程）。**模型每次略有出入**：零星一两处新冒出来 / 修好了的
  可能只是这一次与上一次不一样——怎么读写在 `prompt_chat.md`「## 工具组：rule_learn」里（试转的结果印在确认卡上，
  按铁律 12 只说结果，不带怎么读）。
- 对照（`contract_diff`）2026-11-01 起不只认加工承揽合同：订单、对账单、订货明细同一套读法与对法（「优化转换规则」用户要能
  选改哪一类单据的规则）；样本回归挑同一族的样本（不附明细的合同也是合同，`samples.list_samples` 按族挑）。
- `trial_file`：`rule_trial` 试转出来的那一份按文件名找回来（`contract_diff` 的 `trial_file`），只认 `out_dir()` 里的、只认文件名。

纯 bll、零 Qt；会调模型（一次转换一到几次模型调用：填表 + 复查）。
"""

from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from bll.rules import contract_diff, drafts

#: 能试转的版式（厂里那几种单据，同 `samples.LAYOUTS`）
LAYOUTS = ("contract", "contract_flat", "order", "statement", "statement_plain", "detail")
#: 能对照的版式（2026-11-01 起与 `LAYOUTS` 相同：订单、对账单、订货明细也逐格对照，见文件头）
DIFF_LAYOUTS = LAYOUTS


def family(layout: str) -> str:
    """一族单据的写法（不附明细的合同也是合同、不带序号的对账单也是对账单），同 `model.LAYOUT_ALIAS`。"""
    from bll.knowledge.model import LAYOUT_ALIAS

    return LAYOUT_ALIAS.get(layout, layout)


@dataclass
class Converted:
    ok: bool = False
    path: str = ""
    note: str = ""                                    # 没转成时那一句；转成了是出口说的那一句
    flags: list = field(default_factory=list)         # 程序说的话（合计对不上、几格空着这类）
    asks: list = field(default_factory=list)          # 缺漏确认窗会问人、试转时空着的那几格（标签）
    rules: list = field(default_factory=list)         # 这一次带了哪几条规则（标题）


def _settings(cfg: dict | None = None) -> dict:
    from bll.knowledge.config import settings

    return settings(cfg).get("rule_learn") or {}


def _int(conf: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(conf.get(key) if conf.get(key) is not None else default)
    except (TypeError, ValueError):
        value = default
    return max(lo, min(hi, value))


def trial_file(name: str) -> str:
    """试转出来的那一份（`rule_trial` 结果里「」里那个文件名）→ 本机路径；不是 `out_dir()` 里的文件、带着路径、不是 .xlsx 都回空串。"""
    name = str(name or "").strip().strip("「」")
    if not name or name != Path(name).name or "/" in name or "\\" in name or not name.lower().endswith(".xlsx"):
        return ""
    path = out_dir() / name
    return str(path) if path.is_file() else ""


def out_dir() -> Path:
    """试转的产物落哪儿：`<data_root>/cache/rule_trial/`（不在 exports 里——那是交付件，交付页数它）。"""
    from bll.config import data_path

    path = Path(data_path("cache", "rule_trial"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def convert(paths, layout_key: str, edits=(), *, out_path: str | Path | None = None,
            should_stop=None, notes: str | None = None) -> Converted:
    """按草稿（`edits` 空着 = 照现有规则）把几份原件转成 `layout_key` 那种单据。永不抛。"""
    from bll import errtext
    from bll.formats import any_export

    if layout_key not in LAYOUTS:
        return Converted(note=f"版式只能是 {' / '.join(LAYOUTS)}，收到的是「{layout_key}」。")
    paths = [str(p) for p in paths or []]
    if not paths:
        return Converted(note="没有原件。")
    if out_path is None:
        # 不给就落 cache/rule_trial/（出口自己的缺省是 exports/，那是交付件）
        import uuid

        from bll import clock

        out_path = out_dir() / f"试转_{clock.stamp()}_{uuid.uuid4().hex[:6]}.xlsx"
    with drafts.drafted(edits):
        try:
            if layout_key in any_export.DOC_LAYOUTS:
                plan = any_export.plan_doc_with_layout(paths, layout_key=layout_key, should_stop=should_stop,
                                                       notes=notes or None, bubbles=False)
                if not plan.ok:
                    return Converted(note=plan.note or "没填出这份单据。")
                # 缺漏确认窗当人一路按「照这样出」：程序规则预填的本厂写法、「我的记忆」照填，别的空着
                filled = {**dict(plan.factory or {}), **dict(plan.remembered or {})}
                path, said = any_export.render_plan(plan, conn=None, out_path=out_path, filled=filled or None)
                form = plan.form
                got = Converted(ok=bool(path), path=path, note=said, flags=list(plan.flags or []),
                                rules=list(getattr(form, "rule_titles", []) or []))
                got.asks = [label for key, label, value in plan.asks
                            if not str(filled.get(key) or value or "").strip()]
                return got
            path, said = any_export.export_content_as(paths, fmt="xlsx", conn=None, layout_key=layout_key,
                                                      out_path=out_path, should_stop=should_stop,
                                                      notes=notes or None)
            return Converted(ok=bool(path), path=path, note=said)
        except Exception as exc:  # noqa: BLE001 - 一份转不出不该拖垮别的样本
            import sys

            print(f"[rule_trial] 试转出错: {exc!r}", file=sys.stderr, flush=True)
            return Converted(note=f"这一次没转出来（{errtext.said(exc)}）。")


# ---------------------------------------------------------------- 照现有规则那一次的记账

#: (样本, 版式, 规则指纹) → (记下的时刻, 差异行, 没转成时那一句)。同一段对话里改几版草稿，照现有规则那一次不用重跑
_BASELINE: dict[tuple, tuple[float, list, str]] = {}
_BASELINE_TTL_S = 6 * 3600
_BASELINE_MAX = 32


def rules_fingerprint() -> str:
    """现在生效的规则（本机快照 + 随程序发的，同转格式读的那一份）的指纹：规则没变，照现有规则转的那一次就不用重跑。"""
    from bll.knowledge.model import is_rule
    from bll.knowledge.sources import load_pages

    try:
        pages, _status = load_pages(None)
    except Exception:  # noqa: BLE001 - 取不到就当每次都不一样（多转一次，不会错）
        return f"x{time.time()}"
    rows = sorted((p.id, p.status, p.title, p.body, p.feature, p.layout, p.stage, int(p.priority or 0),
                   json.dumps(p.extra or {}, ensure_ascii=False, sort_keys=True))
                  for p in pages if is_rule(p))
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _baseline_get(key: tuple):
    hit = _BASELINE.get(key)
    if hit is None or time.monotonic() - hit[0] > _BASELINE_TTL_S:
        return None
    return hit


def _baseline_put(key: tuple, lines: list, note: str) -> None:
    if len(_BASELINE) >= _BASELINE_MAX:
        for old in sorted(_BASELINE, key=lambda k: _BASELINE[k][0])[: len(_BASELINE) - _BASELINE_MAX + 1]:
            _BASELINE.pop(old, None)
    _BASELINE[key] = (time.monotonic(), list(lines), note)


def forget_baselines() -> None:
    _BASELINE.clear()


# ---------------------------------------------------------------- 对照与回归

def readable_human(path: str, *, should_stop=None) -> str:
    """员工那份是扫描件（没有文字层的 PDF）时，按「照原样排版」抄成一份 Excel 再拿来对照，抄过的按文件内容记着
    （2026-10-16 比对组：四组里两组的员工合同是扫描件，`contract_diff` 只读得了有文字层的，回归时这两组一直「对照不了」）。
    抄出来的字是视觉模型认的，只拿来对照、不进任何业务数据。不是扫描件、或抄不成，照旧交回原来那份。"""
    import hashlib
    import shutil

    p = Path(str(path))
    try:
        from bll.parsers.pdf_contract import is_contract_pdf

        if not contract_diff._is_pdf(str(p)) or is_contract_pdf(str(p)):
            return str(p)
        digest = hashlib.sha256(p.read_bytes()).hexdigest()[:24]
        cached = out_dir() / "human_copies" / f"{digest}.xlsx"
        if cached.is_file():
            return str(cached)
        from bll.formats.pdf_excel import export_pdf_same_xlsx

        made, _said = export_pdf_same_xlsx(str(p), conn=None, should_stop=should_stop)
        if not made or not Path(made).is_file():
            return str(p)
        cached.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(made, cached)
        return str(cached)
    except Exception as exc:  # noqa: BLE001 - 抄不成就照旧（对照那一步会照实说读不出）
        import sys

        print(f"[rule_trial] 员工那份没抄成 Excel: {exc!r}", file=sys.stderr, flush=True)
        return str(p)


def compare(human_path: str, made_path: str, *, human_name: str = "", made_name: str = "",
            names: tuple[str, str] = contract_diff.NAMES, cap: int | None = None,
            cfg: dict | None = None) -> dict:
    human_path = readable_human(human_path)
    return contract_diff.diff_files(human_path, made_path, human_name=human_name, machine_name=made_name,
                                    names=names, cap=cap, cfg=cfg)


@dataclass
class Case:
    """一份回归用的样本：几份原件、员工开的那份、版式。`key` 是样本编号（照现有规则那一次按它记账）。"""

    key: str
    title: str
    layout: str
    originals: list
    human: str
    human_name: str = ""
    #: 转这一单时一起交进去的临时信息（样本里存着的，2026-10-16）
    notes: str = ""


def _diff_lines(case: Case, made: Converted, cfg: dict | None) -> tuple[list, str]:
    if not made.ok:
        return [], made.note or "这一次没转出来。"
    result = compare(case.human, made.path, human_name=case.human_name, cap=0, cfg=cfg)
    if "抬头不一样的" not in result:
        return [], "；".join(result.get("说明") or []) or "对照没比成。"
    return contract_diff.difference_lines(result), ""


def _one(case: Case, edits, fingerprint: str, should_stop, cfg: dict | None) -> dict:
    """一份样本：照现有规则（记过账就不重跑）与照草稿各转一次，各自对照员工那份，两次的差异一比。"""
    if callable(should_stop) and should_stop():
        return {"样本": case.title, "没跑成": "已停下来了。"}
    from bll import clock

    stamp = clock.stamp()
    key = (case.key, case.layout, fingerprint)
    hit = _baseline_get(key)
    if hit is None:
        base = convert(case.originals, case.layout, (), should_stop=should_stop,
                       out_path=out_dir() / f"样本{case.key}_照现有规则_{stamp}.xlsx", notes=case.notes)
        base_lines, base_note = _diff_lines(case, base, cfg)
        if not base_note:
            _baseline_put(key, base_lines, base_note)
    else:
        _at, base_lines, base_note = hit
    if base_note:
        return {"样本": case.title, "没跑成": f"照现有规则那一次：{base_note}"}
    if callable(should_stop) and should_stop():
        return {"样本": case.title, "没跑成": "已停下来了。"}
    made = convert(case.originals, case.layout, edits, should_stop=should_stop,
                   out_path=out_dir() / f"样本{case.key}_照草稿_{stamp}.xlsx", notes=case.notes)
    draft_lines, draft_note = _diff_lines(case, made, cfg)
    if draft_note:
        return {"样本": case.title, "没跑成": f"照草稿那一次：{draft_note}"}
    before = {contract_diff.line_fold(x) for x in base_lines}
    after = {contract_diff.line_fold(x) for x in draft_lines}
    new = [x for x in draft_lines if contract_diff.line_fold(x) not in before]
    fixed = [x for x in base_lines if contract_diff.line_fold(x) not in after]
    cap = _int(_settings(cfg), "list_cap", 30, 1, 500)
    out: dict = {"样本": case.title, "照现有规则和员工那份差几处": len(base_lines),
                 "照草稿和员工那份差几处": len(draft_lines)}
    out["新冒出来的"] = new[:cap] or "没有"
    out["修好了的"] = fixed[:cap] or "没有"
    if len(new) > cap or len(fixed) > cap:
        out["截了"] = f"新冒出来的一共 {len(new)} 处、修好了的一共 {len(fixed)} 处，只摆了前 {cap} 处"
    if hit is not None:
        out["照现有规则那一次"] = "用的是这段对话里先前跑过的那一次（规则没变）"
    return out


def regress(cases: list[Case], edits, *, should_stop=None, cfg: dict | None = None) -> list[dict]:
    """几份样本并着跑（`rule_learn.parallel`）。回每份一段说明（给模型看的）。"""
    if not cases:
        return []
    fingerprint = rules_fingerprint()
    workers = _int(_settings(cfg), "parallel", 3, 1, 8)
    if workers <= 1 or len(cases) == 1:
        return [_one(c, edits, fingerprint, should_stop, cfg) for c in cases]
    with ThreadPoolExecutor(max_workers=min(workers, len(cases)), thread_name_prefix="rule-trial") as pool:
        # 每个线程在 `convert` 里自己进 `drafted`（ContextVar 不跨线程）
        return list(pool.map(lambda c: _one(c, edits, fingerprint, should_stop, cfg), cases))


def regress_count(cfg: dict | None = None) -> int:
    """缺省拿几份样本回归。2026-10-16 用户拍板「试规则时自动拿全部组回归」：`rule_learn.regress_all`（缺省开）
    时是样本库里全部的（最多 `regress_max` 份）；关了才看 `regress_samples`。新加一格而不改 `regress_samples` 的缺省：
    装过 1.0.0 的机器上那份 knowledge.yaml 里已经写着 `regress_samples: 2`，改缺省到不了它们。"""
    conf = _settings(cfg)
    if conf.get("regress_all", True) not in (False, "false", "no", "off", 0, "0"):
        return _int(conf, "regress_max", 20, 1, 50)
    return _int(conf, "regress_samples", 2, 0, 10)
