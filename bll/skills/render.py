"""skill 库 → md 文件的单向生成器（用户反馈第 14 条的「按步骤分的 bug 合集文件」）。

产物长这样（`<skills_root>/`）：

    00-总则.md            目录页:每个阶段一行 {{include: NN-阶段.md}}(第 14 条
                          原话「用引用进行嵌套」)+ 全阶段通用的条目
    01-接单.md … 05-交付.md   各阶段已确认的规矩,人能直接打开看

三条口径：

1. **单向生成**：库 → 文件。手改 md 不会回流进库,下次生成就被覆盖——
   每个文件头都印着这句告示,别让下一个人白改。
2. **文件名与序号从 `bll.workflow.stages.STAGE_ORDER` 推导**,不另立阶段名册。
3. `{{include:}}` 只认 skills 目录**里面**的文件（resolve 后 is_relative_to 判定,
   不是字符串检查——`..\\` 与软链都挡得住）,嵌套深度封顶,循环引用直接报中文错。

`skills_root()` **只算路径不建目录**——建目录是 `generate()` 落盘那一刻的事,
否则设置页只是显示一下路径就会在数据盘上留下空目录。
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from bll.skills.store import SEVERITY_ZH, STAGE_ZH, confirmed_for_prompt
from bll.workflow.stages import STAGE_ORDER

#: {{include: 文件名.md}}
_INCLUDE_RE = re.compile(r"\{\{\s*include\s*:\s*([^{}]+?)\s*\}\}")

#: 嵌套深度上限。目录页 → 阶段页就一层,给到 3 已经很宽了
_MAX_DEPTH = 3

_HEADER_NOTICE = (
    "<!-- 本文件由明之言ERPF系统从 skill 库自动生成,手改会在下次生成时被覆盖。\n"
    "     要改规矩:在应用里开一个维护模式会话,或到「词典与话术库 → AI 规矩」页。 -->\n")


def skills_root() -> Path:
    """md 的落盘目录。`config/paths.yaml` 的 skills_root 可改,留空用
    `<data_root>/skills`。**不建目录**（见文件头口径）。"""
    # 延迟到函数属性查找:conftest 对 bll.config 的 monkeypatch 才拦得住
    from bll import config as _cfg

    try:
        custom = str((_cfg.load_paths_config() or {}).get("skills_root") or "").strip()
    except Exception:  # noqa: BLE001 - 配置坏了用默认
        custom = ""
    if custom:
        return Path(custom)
    root = Path(str(_cfg.load_app_config().get("data_root") or "D:/明之言ERPF系统_data"))
    return root / "skills"


def _stage_filename(index: int, stage: str) -> str:
    return f"{index:02d}-{STAGE_ZH[stage]}.md"


def _render_entries(entries: list[dict]) -> str:
    """条目 → md 正文。按类别分小节;级别用中文词不用记号。"""
    lines: list[str] = []
    by_cat: dict[str, list[dict]] = {}
    for e in entries:
        by_cat.setdefault(str(e.get("category") or "未分类"), []).append(e)
    for cat in sorted(by_cat):
        lines.append(f"## {cat}")
        lines.append("")
        for e in by_cat[cat]:
            sev = SEVERITY_ZH.get(str(e.get("severity")), str(e.get("severity")))
            lines.append(f"### [{sev}] {e.get('title')}")
            lines.append("")
            lines.append(str(e.get("body") or "").rstrip())
            ref = str(e.get("source_ref") or "")
            if ref:
                lines.append("")
                lines.append(f"（来源:{ref},出现 {e.get('seen_count') or 1} 次）")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def generate(conn: sqlite3.Connection) -> tuple[list[Path], str]:
    """把库里 confirmed 的条目生成整套 md。返回 (写出的文件, 中文人话)。

    每次全量重写:文件是产物不是数据,增量合并只会造出「半新半旧」的册子。
    生成完对总则跑一遍 `expand_includes` 自验——引用悬空当场报错,
    不留一个点开是死链的目录页。
    """
    root = skills_root()
    root.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    stage_files: dict[str, str] = {}
    n_entries = 0
    for i, stage in enumerate(STAGE_ORDER, start=1):
        entries = [e for e in confirmed_for_prompt(conn, stage)
                   if e.get("stage") == stage]
        n_entries += len(entries)
        fname = _stage_filename(i, stage)
        stage_files[stage] = fname
        body = (_render_entries(entries) if entries
                else "（这个阶段还没有确认过的规矩。）\n")
        text = (f"{_HEADER_NOTICE}\n# {STAGE_ZH[stage]}阶段的规矩\n\n{body}")
        path = root / fname
        _atomic_write(path, text)
        written.append(path)

    global_entries = [e for e in confirmed_for_prompt(conn, "all")
                      if e.get("stage") == "global"]
    n_entries += len(global_entries)
    toc = [f"{_HEADER_NOTICE}", "# 明之言ERPF系统 · AI 的规矩（总则）", ""]
    if global_entries:
        toc.append("## 全阶段通用")
        toc.append("")
        toc.append(_render_entries(global_entries))
    toc.append("## 各阶段分册")
    toc.append("")
    for stage in STAGE_ORDER:
        toc.append(f"{{{{include: {stage_files[stage]}}}}}")
    index_path = root / "00-总则.md"
    _atomic_write(index_path, "\n".join(toc) + "\n")
    written.append(index_path)

    # 自验:总则展开必须成功,否则说明引用悬空/循环,当场报出来
    expand_includes(index_path.read_text(encoding="utf-8"), root)

    return written, (f"已生成 {len(written)} 份规矩文件（共 {n_entries} 条已确认的"
                     f"规矩）,在 {root}。")


def _inside(target: Path, base: Path) -> bool:
    """`target` 是不是在 `base` 目录里面(两者都已 resolve)。

    等价于 Python 3.9 的 `Path.is_relative_to`,但 3.8 也能用——Win7 版跑在 3.8 上
    (2026-09-09)。os.path.commonpath 对大小写、分隔符的处理与 pathlib 一致。
    """
    try:
        return os.path.commonpath([str(target), str(base)]) == str(base)
    except ValueError:
        return False          # 不同盘符,commonpath 会抛;那当然不在里面


def expand_includes(text: str, base_dir: str | Path, *, _depth: int = 0,
                    _seen: frozenset = frozenset()) -> str:
    """展开 `{{include: 文件.md}}`。安全三件套见文件头口径 3。

    展开给谁用:维护模式会话的提示词要拼「全册」时用它把总则铺平
    （见 chat_service.build_system_prompt）,人要看合订本时也是它。
    """
    base = Path(base_dir).resolve()
    if _depth >= _MAX_DEPTH:
        raise ValueError(f"规矩文件的引用嵌套超过 {_MAX_DEPTH} 层——"
                         "多半是循环引用,请检查 {{include:}} 链条。")

    def _one(m: re.Match) -> str:
        name = m.group(1).strip()
        target = (base / name).resolve()
        # 路径穿越防护:resolve 之后必须还在 skills 目录里面。
        # 不做字符串检查——「..\\」和软链接字符串上看不出来,resolve 之后藏不住。
        # 用 os.path.commonpath 而不是 Path.is_relative_to:后者是 Python 3.9+,
        # Win7 版跑在 3.8 上会 AttributeError(2026-09-09 打 Win7 包时撞到)。
        # 语义一样:两条 resolve 过的绝对路径,公共前缀就是 base 才算在里面。
        if not _inside(target, base):
            raise ValueError(f"规矩文件引用了目录外的路径「{name}」,已拒绝。")
        if str(target) in _seen:
            raise ValueError(f"规矩文件循环引用了「{name}」,请检查 {{include:}} 链条。")
        if not target.is_file():
            raise ValueError(f"规矩文件引用的「{name}」不存在——重新生成一次即可。")
        inner = target.read_text(encoding="utf-8")
        return expand_includes(inner, base, _depth=_depth + 1,
                               _seen=_seen | {str(target)})

    return _INCLUDE_RE.sub(_one, text)
