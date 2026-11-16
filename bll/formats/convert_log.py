"""每转一份单据留一条回执：这一次给了模型多少规矩、它交回什么、哪几格没通过。

由来（2026-09-23 用户「转格式会存在规则太多，qwen3.8 忘记规则的情况」）。查这件事时
发现一个更基础的问题：**「模型忘了哪条」今天是量不出来的**。模型原样回的那份 JSON 存在
`ai_form.FormResult.raw` 里，而全仓没有一处读它；也没有任何地方记过「这一次哪几条没守住」。
于是所有改动的收益都只能凭感觉——人眼看一眼产物，说一句「好像还是忘」。

这份日志不做判断，只记事实：什么时候、哪种单据、哪个模型、提示词多长、带了哪几节规矩、
原文多长、交回多少字、哪几个字段回的是空、落地前那道闸门清了几格、说了哪几句。
攒上十几次，「忘的是哪几条」就从印象变成能数的东西。

四条口径
--------
① **写文件不许把转换弄失败**：整段包在 try 里，写不下去就算了（同 `main._write_crash_log`
   那条成例——记日志这一步自己绝不能成为第二个故障点）。
② **不记原文、不记模型回的正文**：原件是客户的单据，日志会留在磁盘上很久。只记**长度**
   与**字段名**，不记值；唯一记值的是我们自己清掉的那几格的说明（那几句本来就要给人看）。
③ **落在数据盘**（`<data_root>/转格式记录.log`），取不到 data_root 就不记。
   仓库目录内不落业务数据（本仓成文口径）。
④ **一行一条 JSON**（jsonl），带 BOM 的 utf-8-sig 追加——厂里的人可能拿 Excel 打开看。
   超过上限就换一份（`_rotate`），不让它涨到几百 MB。

纯 bll、零 Qt、不联网、不落库。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

#: 日志文件名与大小上限（超了就把老的改名留一份）
LOG_NAME = "转格式记录.log"
MAX_BYTES = 4_000_000


def log_path() -> Path | None:
    """日志写到哪儿。取不到数据盘就返回 None（不记，也不报错）。"""
    try:
        from bll.config import data_root

        root = data_root()
        return root / LOG_NAME if root.is_dir() else None
    except Exception:  # noqa: BLE001 - 配置坏了就不记
        return None


def _db_key() -> str:
    try:
        from bll.store.db_identity import db_key

        return db_key()
    except Exception:  # noqa: BLE001 - 认不出是哪个库就空着，补传时这一行不归任何一家
        return ""


def _rotate(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            old = path.with_name(path.stem + ".上一份" + path.suffix)
            old.unlink(missing_ok=True)
            path.rename(old)
    except OSError:
        pass


def _empty_keys(obj: dict) -> list[str]:
    """模型回的那份 JSON 里，哪几个字段是空的 / 占位话。**只记字段名，不记值。**"""
    from bll.formats.ai_convert import is_placeholder

    out: list[str] = []
    for key, value in (obj or {}).items():
        if key in ("items", "extras", "texts"):
            continue
        if value is None or (isinstance(value, str) and
                             (not value.strip() or is_placeholder(value))):
            out.append(key)
    return sorted(out)


def record(*, layout_key: str, model: str, prompt_chars: int, source_chars: int,
           reply_chars: int, obj: dict | None, rules: list[str],
           verify=None, note: str = "", pages: list[str] | None = None,
           omitted: list[str] | None = None, rule_versions: dict | None = None,
           review: dict | None = None, wording: dict | None = None,
           twice: dict | None = None) -> Path | None:
    """记一条。返回写到哪儿；没记成返回 None（**绝不抛**）。

    `twice`：跑两遍比一比（`bll/formats/twice.py`，2026-10-23）——比了几格、哪几格不一样、最后问了人哪几格。传了才记。

    `wording`：写法整理那一步（`bll/formats/wording_pass.py`，2026-10-19）做了什么——改了几种配置、加工要求改没改、
    程序拿掉了哪几截。传了才记。

    `rules`：这一次带了哪几条规则（规则的 id，2026-09-30 起规则一条一条挑，不再按节）。
    `pages` / `omitted`：这一次带了哪几页公司知识、为省篇幅略去了哪几页（2026-09-26 知识层）。
    传了才记。
    `rule_versions`：{规则 id: 这一版的指纹}；`review`：复查结果按规则 id 记的那一小段
    （2026-10-07，`bll/knowledge/rule_stats.py` 读回来按规则数「带了几次、没守住几次」）。传了才记。
    """
    try:
        from bll.rules.drafts import in_trial

        if in_trial():
            # 规则学习的试转（2026-10-16，`bll/rules/drafts.py`）不记：这份回执是规则效果账的真身
            return None
        path = log_path()
        if path is None:
            return None
        from bll import clock

        items = [r for r in ((obj or {}).get("items") or []) if isinstance(r, dict)]
        row = {
            "时间": clock.now_str(),
            "单据": layout_key,
            "模型": model or "（按 llm.yaml 的 text 段）",
            "提示词字数": int(prompt_chars),
            "原文字数": int(source_chars),
            "交回字数": int(reply_chars),
            "带了哪几条规则": list(rules),
            "逐片行数": len(items),
            "回空的字段": _empty_keys(obj or {}),
            # 这一次转换用的是哪个库的规则（2026-11-15）：同一台电脑先后登录几家公司时，补传规则效果账
            # 只把这一家的回执补进这一家的库（`bll/rules/usage.sync`），别家的规则编号不许混进来
            "库": _db_key(),
        }
        if verify is not None:
            row["落地前核对"] = {
                "查了吗": bool(getattr(verify, "checked", False)),
                "没查的原因": str(getattr(verify, "why_not", "") or ""),
                "比了几格": int(getattr(verify, "compared", 0)),
                "清了几格": int(getattr(verify, "cleared", 0)),
                "说了什么": list(getattr(verify, "flags", []) or [])[:12],
            }
        if rule_versions:
            row["规则版本"] = {str(k): str(v) for k, v in rule_versions.items()}
        if review is not None:
            row["复查"] = review
        if wording is not None:
            row["写法整理"] = wording
        if twice is not None:
            row["跑两遍"] = twice
        if pages is not None:
            row["带了哪几页知识"] = list(pages)
            row["为省篇幅略去"] = list(omitted or [])
        if note:
            row["说明"] = note
        _rotate(path)
        with open(path, "a", encoding="utf-8-sig", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return path
    except Exception as exc:  # noqa: BLE001 - 记日志绝不能把一次成功的转换弄失败
        print(f"[convert_log] 记不下来（不影响转换）: {exc!r}", file=sys.stderr, flush=True)
        return None
