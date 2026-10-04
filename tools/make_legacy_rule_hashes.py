"""生成 `bll/knowledge/legacy_rule_hashes.py`：随程序发过的每一版转换规则里，每一条的指纹。

用法（仓库根目录，要有 git 历史）：
    .venv\\Scripts\\python.exe tools\\make_legacy_rule_hashes.py

为什么要它（2026-09-30 转换规则并进规则库，`bll/knowledge/migrate_rules.py` 文件头第 2 步）：
升级上来的机器上那份 `prompt_doc_format.md` 里，大多数条目是**装机那天随程序铺出来、从没改过的**。
这些不能交成提议（几十台机器各交一遍同样的出厂内容，审核的人要逐条点掉），而且它们已经被新版随包的
规则替了。认「出厂原样」只能靠指纹：git 里这份文件的每一个版本逐条算一遍，并起来就是全部出厂过的样子。

2026-10-04 顺带生成两份（`migrate_rules` 文件头 2026-10-04 第一条，用户拍板）：每个「节 + 序号」在出厂过的
各版里的**标题**（`LEGACY_TITLES`）与**正文**（`LEGACY_BODIES`）——旧文件里按位置认出厂那一条之前，
先看标题对不对得上、正文像不像，免得序号撞号把一条新写的规则挂到不相干的随包规则上。
**都只存指纹不存原文**：出厂过的旧版本里写着某一家厂的客户名与红章对照，生成的模块随程序发给每一家厂。

`config/prompt_doc_format.md` 在 2026-09-30 从仓库删掉了，所以这个脚本读的是 git 历史，不是工作树。
历史版本不会再变，生成一次就够；**重跑结果逐字不变**（`render` 只依赖 git 历史，键与值一律排好序，
`tests/test_rules_migration.py` 钉着：跑两遍相同、与仓库里那一份相同）。
`SHIPPED` 的算法（`migrate_rules.normalize_text` / `fingerprint`）一个字都不许动——已经装出去的
0.11～0.12 拿它认过出厂原样，动了就对不上了。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT = ROOT / "bll" / "knowledge" / "legacy_rule_hashes.py"
PATH = "config/prompt_doc_format.md"
#: 正文指纹串每行多长（4 位一个字，一行 25 个字）
_WRAP = 100


def _versions() -> list[tuple[str, str]]:
    shas = subprocess.run(["git", "log", "--format=%h", "--all", "--", PATH], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout.split()
    out = []
    for sha in shas:
        # 删掉这份文件的那一笔里读不到它：跳过
        got = subprocess.run(["git", "show", f"{sha}:{PATH}"], cwd=ROOT, capture_output=True)
        if got.returncode == 0:
            out.append((sha, got.stdout.decode("utf-8")))
    return out


def _key_text(key: tuple[str, str]) -> str:
    return f'("{key[0]}", "{key[1]}")'


def render(versions: list[tuple[str, str]] | None = None) -> str:
    """生成的模块全文。只依赖 git 历史（或传进来的版本），同样的输入逐字同样的输出。"""
    from bll.knowledge.migrate_rules import body_tokens, entries_of, fingerprint, title_fingerprint

    versions = _versions() if versions is None else versions
    hashes: set[str] = set()
    titles: dict[tuple[str, str], set[str]] = {}
    bodies: dict[tuple[str, str], set[str]] = {}
    for _sha, text in versions:
        for entry in entries_of(text):
            hashes.add(fingerprint(entry.section, entry.text))
            titles.setdefault(entry.key, set()).add(title_fingerprint(entry.title))
            bodies.setdefault(entry.key, set()).add(body_tokens(entry.text))
    lines = [
        '"""随程序发过的每一版转换规则里每一条的指纹（`tools/make_legacy_rule_hashes.py` 生成，别手改）。',
        "",
        f"来自 git 里 `{PATH}` 的 {len(versions)} 个版本（{'、'.join(s for s, _t in versions)}），",
        f"共 {len(hashes)} 个指纹。迁移时对得上的条目算「出厂原样」，不交成提议（`migrate_rules.py`）。",
        "",
        "`LEGACY_TITLES` / `LEGACY_BODIES`：每个「节 + 序号」在出厂过的各版里的标题指纹与正文逐字的短指纹",
        "（2026-10-04）。旧文件里按位置认出厂那一条之前，先看标题逐字对不对得上、正文像不像（相似度过半），",
        "免得序号撞号把一条新写的规则挂到不相干的随包规则上（`migrate_rules.legacy_slug`）。",
        "只存指纹不存原文：出厂过的旧版本里写着某一家厂的客户名与红章对照，这份模块随程序发给每一家厂。",
        '"""',
        "",
        "SHIPPED = frozenset({",
    ]
    lines += [f'    "{h}",' for h in sorted(hashes)]
    lines.append("})")
    lines += ["", "#: (节, 序号) → 出厂过的各版里这一条标题的指纹（`migrate_rules.title_fingerprint`）",
              "LEGACY_TITLES = {"]
    for key in sorted(titles):
        lines.append(f"    {_key_text(key)}: frozenset({{")
        lines += [f'        "{h}",' for h in sorted(titles[key])]
        lines.append("    }),")
    lines.append("}")
    lines += ["", "#: (节, 序号) → 出厂过的各版里这一条正文（归一之后）逐字的短指纹串（`migrate_rules.body_tokens`）",
              "LEGACY_BODIES = {"]
    for key in sorted(bodies):
        lines.append(f"    {_key_text(key)}: (")
        for tokens in sorted(bodies[key]):
            parts = [tokens[i:i + _WRAP] for i in range(0, len(tokens), _WRAP)] or [""]
            lines.append(f'        ("{parts[0]}"')
            lines += [f'         "{p}"' for p in parts[1:]]
            lines[-1] += "),"
        lines.append("    ),")
    lines.append("}")
    return "\n".join(lines) + "\n"


def main() -> int:
    # 按字节写、一律 LF：文本模式在 Windows 上会把换行写成 CRLF，跑两遍虽然相同，和仓库里那一份就差在行尾上
    OUT.write_bytes(render().encode("utf-8"))
    print(f"写好了：{OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
