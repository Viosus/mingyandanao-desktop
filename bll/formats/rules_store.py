"""转换规则跟着**人**走，不只存在这台机器上（2026-09-20 用户拍板）。

用户原话：「把转换规则绑定用户，每个用户都有自己的规则，且此规则可以导出给别的用户，
所以导出导入功能也要做。所以只是本地保存规则不可取。」

三处存放，各管各的
------------------
1. **公司库 `erpf_doc_rules`（一人一行）= 这个人的规则本身**。换一台机器登同一个账号，
   规则跟过去。`owner` 就是登录账号，`server_id` 不进表——RDS 本来就是一家公司一套。
2. **本机 `<data_root>/config/prompt_doc_format.md` = 工作副本**。转换那条路
   （`ai_form._rules_text` → `bll/config.load_prompt_text`）读的是它，**不碰数据库**：
   转一份文书要读规则，走一次 RDS 往返会把「模型慢」变成「连库慢也算进去」，
   而网断了就该还能照上一次的规矩转。
3. **导出文件 `.erpfrules.md` = 给别人的那一份**。带一段 front matter（谁、什么时候、
   哪一份），正文逐字就是规则原文——**别人拿去用记事本也读得懂**，这是它的用途。

三条别退回去的
--------------
**指路只指《装机与部署》，不指脚本**（2026-09-23 放行前审逮到的）：`tools/db_migrate_to_mysql.py`
**不在安装包里**（两份 iss 的 [Files] 段只装 `toolsirst_run_setup.py` 一个），
内勤照着那句话去工厂机器上找，找不到。现场机器上有的是 docs 那三份。

· **`doc_rules` 不进 `verify_schema` 的必需名单**（`db._OPTIONAL_TABLES`）：共库上
  `erpf_app` 没有建表权，加进必需名单就是「管理员执行 DDL 之前谁都连不上库」。
  表还没建的时候这里**如实说一句、退回只存本机**，不假装同步过。
· **推不上去不许吞掉**：存本机成功而云端失败，人下次换机器就会发现规则没跟过来，
  而当时一个字都没说。两件事分开报。
· **拉下来不覆盖人正在编辑的东西**：拉取只在打开规则窗那一刻做一次，
  窗开着的时候不后台改它。

零 Qt。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from bll import clock
from bll.config import load_prompt_text, save_prompt_text

#: 现在只有这一份提示词允许按人存（与 `bll/config._WRITABLE_PROMPTS` 同一条口径：
#: `prompt_chat.md` / `prompt_check_ai.md` 里写着铁律，界面上不给改，也就不该跟着人走）。
RULES_NAME = "prompt_doc_format.md"

#: 导出文件的后缀。用 `.md` 结尾是有意的——别人直接打开就能读
EXPORT_SUFFIX = ".erpfrules.md"

_FRONT_RE = re.compile(r"\A<!--\s*erpf-rules\s*(\{.*?\})\s*-->\s*\n", re.S)


@dataclass
class Owner:
    """这份规则是谁的。`username` 空 = 单机模式（那台机器上只有一个人）。"""

    username: str = ""
    server_id: str = ""
    standalone: bool = False
    why_not: str = ""

    @property
    def label(self) -> str:
        if self.standalone:
            return "本机（没有登录公司账号）"
        return self.username or "未登录"


@dataclass
class SyncResult:
    """一次拉 / 推的结果。`ok` 只说「这一步成没成」，话都在 `said` 里。"""

    ok: bool = False
    changed: bool = False
    said: str = ""


def current_owner() -> Owner:
    """现在这份规则算谁的。取不到账号模块时按单机算（与别处同一条口径）。"""
    try:
        from bll.auth.service import current_identity
    except Exception:  # noqa: BLE001 - 账号模块不在 = 单机形态，不是错误
        return Owner(standalone=True)
    try:
        who = current_identity()
    except Exception as exc:  # noqa: BLE001 - 取身份不该把规则窗打不开
        _LOG.warning("转换规则：取不到当前身份：%s: %s", type(exc).__name__, exc)
        return Owner(standalone=True, why_not="取不到当前身份")
    if getattr(who, "via", "") == "standalone":
        return Owner(standalone=True)
    if not getattr(who, "authenticated", False):
        return Owner(why_not=getattr(who, "why_not", "") or "还没登录公司账号")
    return Owner(username=str(getattr(who, "username", "") or ""),
                 server_id=str(getattr(who, "server_id", "") or ""))


_LOG = logging.getLogger(__name__)

#: 应用账号没有那张表的权限（1142）时说的那句。**不说「表已经建了」**：MySQL 先查权限再开表，
#: 表不存在而又没授过权时回的同样是 1142（0.9.0 放行审的复核实测口径）
_DENIED_SAID = ("应用账号没有公司库里存规则的那张表（erpf_doc_rules）的权限——可能是表还没建，"
                "也可能是建了没授权。请管理员照《装机与部署》里「公司库上要建的可选表」那一节把建表、"
                "授权两步都做完。")


def _missing_table(exc: Exception) -> bool:
    """这个错是不是「那张表还没建」。**只认这一种**——别的错要原样报出去。"""
    said = str(exc).lower()
    return ("doc_rules" in said
            and ("no such table" in said or "doesn't exist" in said or "1146" in said))


def _denied(exc: Exception) -> bool:
    """应用账号没有 doc_rules 的权限（MySQL 1142）。表在不在都可能——见 `_DENIED_SAID` 上面那段。
    整库授了 SELECT 的共库上读得到、写被拒；逐表授权又没授这张的库上读也被拒（0.9.0 放行审）。"""
    said = str(exc).lower()
    return "doc_rules" in said and ("1142" in said or "command denied" in said)


def fetch(conn, owner: Owner) -> tuple[str, str, str]:
    """取这个人存在公司库里的那一份。返回 (正文, 存的时间, 为什么取不到)。"""
    if conn is None:
        return "", "", "没连上数据库，这一次只看本机那一份。"
    try:
        row = conn.execute(
            "SELECT body, updated_at FROM doc_rules WHERE owner = ? AND name = ?"
            " ORDER BY id DESC LIMIT 1", (owner.username, RULES_NAME)).fetchone()
    except Exception as exc:  # noqa: BLE001 - 表没建 / 库不通都不该让规则窗打不开
        if _missing_table(exc):
            return "", "", ("公司库里还没有存规则的那张表（erpf_doc_rules），"
                            "所以规则现在只存在这台机器上。请管理员照《装机与部署》里"
                            "「公司库上要建的可选表」那一节做（要建表并且授权，缺一不可）。")
        if _denied(exc):
            return "", "", f"从公司库读规则没成，这一次只看本机那一份：{_DENIED_SAID}"
        _LOG.warning("转换规则：从公司库读没成：%s: %s", type(exc).__name__, exc)
        return "", "", "从公司库读规则没成，这一次只看本机那一份；稍后再点「与公司库同步」试试。"
    if row is None:
        return "", "", ""
    return str(row["body"] or ""), str(row["updated_at"] or ""), ""


def pull(conn, *, owner: Owner | None = None) -> SyncResult:
    """把这个人在公司库里的那一份取回本机工作副本。

    **云端有就以云端为准**：那是「这个人的规则」的真身，本机只是工作副本。
    云端没有（第一次用、或者表还没建）就保持本机不动——**不要反过来把本机那份当权威
    去覆盖云端**，那会在「换机器登录、本机还是出厂那份」时把人攒的规矩冲掉。
    """
    who = owner or current_owner()
    body, when, why = fetch(conn, who)
    if why:
        return SyncResult(ok=False, said=why)
    if not body:
        return SyncResult(ok=True, said="公司库里还没有你的规则，先用本机这一份；"
                                        "在这儿改完保存就会存上去。")
    here, _path = load_prompt_text(RULES_NAME)
    if here == body:
        return SyncResult(ok=True, said=f"规则与公司库一致（云端存于 {when or '未知时间'}）。")
    save_prompt_text(RULES_NAME, body)
    return SyncResult(ok=True, changed=True,
                      said=f"已从公司库取回你的规则（存于 {when or '未知时间'}）。")


def push(conn, text: str, *, owner: Owner | None = None) -> SyncResult:
    """把这一份存到公司库这个人名下。**调用方要先存本机**——两件事分开报。"""
    who = owner or current_owner()
    if conn is None:
        return SyncResult(ok=False, said="没连上数据库，这一次只存在这台机器上。")
    now = clock.now_str()
    try:
        row = conn.execute("SELECT id FROM doc_rules WHERE owner = ? AND name = ?",
                           (who.username, RULES_NAME)).fetchone()
        if row is None:
            conn.execute("INSERT INTO doc_rules(owner, name, body, updated_at, updated_by)"
                         " VALUES(?,?,?,?,?)",
                         (who.username, RULES_NAME, text, now, who.label))
        else:
            conn.execute("UPDATE doc_rules SET body = ?, updated_at = ?, updated_by = ?"
                         " WHERE id = ?", (text, now, who.label, int(row["id"])))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        if _missing_table(exc):
            return SyncResult(ok=False, said=(
                "已存在这台机器上，但**没能**存进公司库：那张表还没建（erpf_doc_rules）。"
                "换一台机器登录就看不到这次的改动。"
                "请管理员照《装机与部署》里「公司库上要建的可选表」那一节做"
                "（要建表**并且**授权，缺一不可）。"
            ).replace("**", ""))
        if _denied(exc):
            return SyncResult(ok=False, said=(
                "已存在这台机器上，但没能存进公司库，换一台机器登录就看不到这次的改动。" + _DENIED_SAID))
        _LOG.warning("转换规则：存进公司库没成：%s: %s", type(exc).__name__, exc)
        return SyncResult(ok=False, said="已存在这台机器上，但没能存进公司库——换机器就看不到这次的改动；"
                                         "稍后再点「与公司库同步」试试。")
    return SyncResult(ok=True, changed=True,
                      said=f"已存到公司库「{who.label}」名下，换台机器登录也是这一份。")


# ---------------------------------------------------------------- 导出 / 导入

def export_text(text: str, *, owner: Owner | None = None) -> str:
    """要写进导出文件的整份内容 = 一行来历注释 + 规则原文（**正文一个字不动**）。

    来历写成 HTML 注释：Markdown 里它不显示，而规则本身就是 Markdown——
    别人把这份文件直接当规则用也不会多出一段奇怪的话。
    """
    import json

    who = owner or current_owner()
    head = json.dumps({"from": who.label, "at": clock.now_str(), "name": RULES_NAME},
                      ensure_ascii=False)
    return f"<!-- erpf-rules {head} -->\n{text}"


def parse_export(raw: str) -> tuple[str, dict]:
    """导出文件 → (规则正文, 来历)。没有来历那一行也收——**别人可能直接给一份 md**。"""
    import json

    got = _FRONT_RE.match(raw or "")
    if got is None:
        return raw or "", {}
    try:
        meta = json.loads(got.group(1))
    except ValueError:
        meta = {}
    return raw[got.end():], meta if isinstance(meta, dict) else {}


def export_to(path: str | Path, text: str, *, owner: Owner | None = None) -> Path:
    """写一份给别人。"""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(export_text(text, owner=owner), encoding="utf-8")
    return out


def import_from(path: str | Path) -> tuple[str, str]:
    """读别人给的那一份。返回 (规则正文, 中文说明)；读不了时正文为空。

    **只读出来交给调用方**——存不存、覆不覆盖自己那一份，由人在窗里按保存决定
    （同「恢复出厂那一份」那条：只放回编辑框、不落盘）。
    """
    p = Path(path)
    try:
        # `utf-8-sig`：记事本另存的 UTF-8 带 BOM，带着它来历那一行认不出、第一行也不再顶格
        raw = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        # 别人用记事本另存过：Windows 记事本的「ANSI」就是本机代码页
        try:
            raw = p.read_text(encoding="gbk")
        except (OSError, UnicodeDecodeError):
            return "", f"「{p.name}」不是一份能读的文字文件。"
    except OSError as exc:
        return "", f"打不开「{p.name}」：{exc}"
    body, meta = parse_export(raw)
    if not body.strip():
        return "", f"「{p.name}」里一个字都没有。"
    who = str(meta.get("from") or "")
    when = str(meta.get("at") or "")
    if who or when:
        said = f"已读入「{p.name}」（来自 {who or '未写'}，{when or '未写时间'}）。"
    else:
        said = f"已读入「{p.name}」（这份文件里没写来历，当成一份规则原文收下）。"
    return body, said + "还没保存——看一眼没问题再按保存。"


def outline(text: str) -> str:
    """这份规矩里有几节、每节几条——一句人话，导出 / 导入时说给人听。

    2026-09-23 用户报「导出规则的功能现在只能错误的导出一部分规则」：导出本来就是整份
    （`export_text` 正文逐字），但人拿到一份文件看不出「全不全」。现在导出与导入都把
    节数与条数报出来，少了一节当场看得见。
    """
    from bll.formats import rules_doc

    doc = rules_doc.parse(text or "")
    if not doc.sections:
        return "里面一节都没有"
    bits = []
    for sec in doc.sections:
        n = len(sec.entries)
        lead = 1 if any(ln.strip() for ln in sec.lead) else 0
        bits.append(f"{sec.key} {n} 条" + ("（另有开头的说明）" if lead else ""))
    total = sum(len(s.entries) for s in doc.sections)
    return f"共 {len(doc.sections)} 节 {total} 条：" + "、".join(bits)


def backup_local() -> Path | None:
    """把本机工作副本另存一份再动它。返回备份路径；本机没有那一份就返回 None。"""
    here, path = load_prompt_text(RULES_NAME)
    if path is None or not here:
        return None
    from bll.config import user_config_dir

    out = user_config_dir() / f"{RULES_NAME}.{clock.stamp()}.bak"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(here, encoding="utf-8")
    except OSError:
        return None
    return out


@dataclass
class SyncOutcome:
    """「与公司库同步」按下去之后发生了什么。`body` 非空 = 公司库那一份要换进窗里。"""

    ok: bool = False
    said: str = ""
    body: str = ""
    backup: str = ""
    #: 公司库原来没有、这一次把眼前这份推上去了（调用方据此把本机那份也落盘）
    pushed: bool = False


def sync(conn, text: str, *, owner: Owner | None = None) -> SyncOutcome:
    """同一个账号在几台机器上用同一份规则（2026-09-23 用户：「账号内要云同步，
    需要有一个云同步的按键」）。

    判据只有一条：**公司库那一份是这个人的规则的真身**（2026-09-20「拉下来才是权威」）。
    - 公司库有、且与眼前这份不一样 → 取回公司库那一份（先把本机那份备份，`backup` 里说在哪）；
    - 公司库有、与眼前这份一样 → 什么都不动，说一句一致；
    - 公司库没有（第一次用） → 把眼前这份存上去（存本机由调用方按保存那条路做）；
    - 表还没建 / 连不上 → 如实说，一个字都不动。
    **不做「比时间戳挑新的」**：本机文件的改动时间在换机器、复制、恢复之后都不可信，
    按它挑会把人刚在另一台机器上存的规矩冲掉。要以本机为准，改完按保存就推上去了。
    """
    who = owner or current_owner()
    if not who.username:
        return SyncOutcome(said="这台机器没有登录公司账号，公司库里没有「这个人」的那一份，同步不了。"
                                "登录之后再点。")
    body, when, why = fetch(conn, who)
    if why:
        return SyncOutcome(said=why)
    if not body:
        got = push(conn, text, owner=who)
        return SyncOutcome(ok=got.ok, pushed=got.ok,
                           said=("公司库里原来没有你的规则，已把眼前这一份存上去。" + got.said)
                           if got.ok else got.said)
    if body == (text or ""):
        return SyncOutcome(ok=True, said=f"与公司库一致（云端存于 {when or '未知时间'}），不用动。")
    kept = backup_local()
    return SyncOutcome(ok=True, body=body, backup=str(kept or ""),
                       said=(f"公司库里那一份（存于 {when or '未知时间'}）与这台机器上的不一样，"
                             "已按公司库那一份为准换进来并存到本机"
                             + (f"；本机原来那一份备份在 {kept}" if kept else "")
                             + "。要是本机这份才是你要的，改回去按「保存」就会推上去。"))
