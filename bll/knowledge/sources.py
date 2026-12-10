"""把几个来源的知识页合成一份：文件里的页（随程序发的 + 本机数据盘上的）+ 公司库 `knowledge_pages`。

两种维护方式在这里汇合（2026-09-26 用户「两者都要」）：
- **开发者**写随包的 md（装机即有、只读；文件名必须 `prompt_` 开头才进安装包，
  `tests/test_packaging.py` 锁着）；
- **内勤**在「知识库 · 公司知识」里增删改，写进公司库。
库里同 `(owner, slug)` 的页**覆盖**文件里那页（同「用户配置目录覆盖仓库 config」的优先级）；
状态 `hidden` 的库行把同 slug 的文件页**关掉**——文件在应用里删不了，这是唯一的例外。

**随程序发的只放每家厂都适用的东西**（2026-09-28 用户：「这个软件不只是给锦绣前程用的，注意写死的
内容的边界，不能影响到别的公司使用」）。某一家厂自己的客户、红章、习惯写在公司库里；公司库那张表
还没建的时候，先写在本机数据盘的 `<data_root>/config/prompt_knowledge_*.md`——这种页的来源是
`local`（界面上叫「本机文件」），**只在这一台机器上**，不随安装包走、别的机器看不见，
所以不许标成「随程序发」。同名文件以数据盘那份为准（那一份才是这台机器真在用的）。

库读不到（没连接 / 表没建 / 网断）就读本机快照（`snapshot.py`），并把原因说出来；
有连接、读成了，快照比 `refresh_minutes` 旧就顺手刷一次。

既有的两个注入点（转换规矩 md、skill_entries；read_hints 2026-09-28 已删）**不在这里**——它们各自的
渲染逐字不变、一条不裁（见包的 `__init__`）。
"""

from __future__ import annotations

import sys
from pathlib import Path

from bll.knowledge import snapshot
from bll.knowledge.model import Page, is_hard_rule, is_rule

SHIPPED_GLOB = "prompt_knowledge_*.md"


def current_owner_name() -> str:
    """现在登录的是谁（个人页归他）。单机 / 没登录 = 空串 = 只看公司共享的页。"""
    try:
        from bll.auth.service import current_identity

        who = current_identity()
    except Exception:  # noqa: BLE001 - 账号模块取不到就当没登录
        return ""
    if getattr(who, "via", "") == "standalone" or not getattr(who, "authenticated", False):
        return ""
    return str(getattr(who, "username", "") or "")


def current_proposer_label() -> str:
    """记在「是谁交的 / 谁改的」那一格里的名字：「姓名（账号）」；没有中文姓名就账号名；单机 = 本机。

    2026-09-30 用户：审核的人要分得清哪条规则是谁交的（营运部各人写了不少转换规则，升级时一起交上来）。"""
    who = current_owner_name()
    if not who:
        return "本机"
    try:
        from bll.auth.service import display_name

        name = display_name()
    except Exception:  # noqa: BLE001
        name = ""
    return f"{name}（{who}）" if name and name != who else who


def _same_dir(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b


def knowledge_files() -> list[tuple[Path, str]]:
    """知识文件与它的来源：仓库 config 下的是 `shipped`，数据盘 config 下的是 `local`。

    同名的以数据盘那份为准。数据盘 config 恰好就是仓库 config（开发机配错时会这样）时，
    那几份仍算随程序发的——判的是文件在哪儿，不是从哪条路找到的。"""
    from bll import config as _cfg

    repo_dir = _cfg._CONFIG_DIR                                    # noqa: SLF001 - 同包内的路径
    seen: dict[str, tuple[Path, str]] = {}
    try:
        for p in sorted(repo_dir.glob(SHIPPED_GLOB)):
            seen[p.name] = (p, "shipped")
    except OSError:
        pass
    try:
        user_dir = _cfg.user_config_dir()
        source = "shipped" if _same_dir(user_dir, repo_dir) else "local"
        for p in sorted(user_dir.glob(SHIPPED_GLOB)):
            seen[p.name] = (p, source)
    except Exception:  # noqa: BLE001 - data_root 读不到就只用仓库那几份
        pass
    return [seen[k] for k in sorted(seen)]


def load_shipped() -> tuple[list[Page], list[str]]:
    """文件里的页（随程序发的 + 本机数据盘上的）。返回 (页, 问题)。文件坏了跳过那一份并点名。

    名字沿用 `load_shipped`：知识库页签按这个名字调它。每一页的 `source` 说清它是哪一种。"""
    from bll.knowledge import pagefile

    pages: list[Page] = []
    problems: list[str] = []
    for path, source in knowledge_files():
        where = "本机数据盘上的 " if source == "local" else ""
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            # 异常类名只进日志（铁律 6），给人看的只说哪一份、没接进去
            print(f"[knowledge] 读不出 {path}：{exc!r}", file=sys.stderr, flush=True)
            problems.append(f"{where}{path.name} 读不出来，这一份没接进去")
            continue
        label = path.name.replace("prompt_knowledge_", "").replace(".md", "")
        got, bad = pagefile.parse(text, source=source, file_label=label)
        pages.extend(got)
        problems.extend(where + b for b in bad)
    return pages, problems


def _load_from_db(conn, owner: str) -> tuple[list[Page], str]:
    """库里的页：公司知识（`knowledge_pages`）+ AI 规则（规则中心，2026-10-09 起）。两边任一边读不出就说那一边的原因。"""
    from bll.knowledge import store
    from bll.rules import store as rules_store

    pages, why = store.load_for_prompt(conn, owner)
    rules, rules_why = rules_store.live_pages(conn, owner)
    return pages + rules, " ".join(s for s in (why, rules_why) if s)


def load_db(conn, owner: str, *, cfg: dict | None = None) -> tuple[list[Page], str, str]:
    """库里的页。返回 (页, 要说给人听的原因, 走的是哪条路：db / snapshot / none)。"""
    from bll.knowledge.config import settings

    if conn is not None:
        pages, why = _load_from_db(conn, owner)
        if not why:
            _maybe_refresh_snapshot(pages, settings(cfg))
            return pages, "", "db"
        pages, taken = snapshot.read()
        pages = [p for p in pages if p.owner in ("", owner)]
        if pages:
            return pages, f"{why} 这一次用的是本机 {taken or '（时间不明）'} 的快照。", "snapshot"
        return [], why, "none"
    pages, taken = snapshot.read()
    pages = [p for p in pages if p.owner in ("", owner)]
    if not taken:
        # 一份快照都没有：这台电脑还没连上过公司库（启动时连上会刷一份，`startup.warm`）。
        # 公司库里厂里自己加的规则这一次带不上——**要说出来**，不许静默少一段（2026-09-30）
        return [], ("这台电脑上还没有公司库里规则与知识的本机副本，这一次只用了随程序发的规则"
                    "（连上公司库之后会自动补上）。"), "none"
    if not pages:
        return [], "", "none"
    stale_h = float((settings(cfg).get("stale_hours") or 24))
    age = snapshot.age_minutes(taken)
    why = ""
    if age is not None and age > stale_h * 60:
        why = f"公司知识用的是本机 {taken} 的快照（已 {age / 60:.0f} 小时没刷）。"
    return pages, why, "snapshot"


def freshen(owner: str = "", *, cfg: dict | None = None) -> None:
    """只读快照的那几条路（转格式、AI 核对）开跑之前叫一下：快照没有或过了 `refresh_minutes` 就连库刷这个人那一份。

    给网页版用（2026-11-01）：电脑版启动时 `startup.warm` 刷一次，网页版没有「启动」这一下，登录之后快照一直是空的，
    转格式就只带得上随程序发的规则。新鲜的不连库；连不上库什么都不做（照旧读快照、照旧说原因），绝不抛。"""
    from bll.knowledge.config import settings

    _old, taken = snapshot.read()
    age = snapshot.age_minutes(taken)
    try:
        every = float(settings(cfg).get("refresh_minutes") or 10)
    except (TypeError, ValueError):
        every = 10.0
    if taken and age is not None and age < every:
        return
    try:
        from bll.store import db

        conn = db.connect()
    except Exception:  # noqa: BLE001 - 连不上照旧读快照
        return
    try:
        load_db(conn, owner, cfg=cfg)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 刷快照没成（不影响本次）：{exc!r}", file=sys.stderr, flush=True)
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _maybe_refresh_snapshot(pages: list[Page], cfg: dict) -> None:
    _old, taken = snapshot.read()
    age = snapshot.age_minutes(taken)
    try:
        every = float(cfg.get("refresh_minutes") or 10)
    except (TypeError, ValueError):
        every = 10.0
    if not taken or age is None or age >= every:
        snapshot.write(pages)


def refresh_snapshot(conn, owner: str = "") -> tuple[bool, str]:
    """知识库页保存 / 确认之后、登录之后调：把库里的页立刻写成快照。返回 (成没成, 一句话)。"""
    pages, why = _load_from_db(conn, owner)
    if why:
        return False, why
    path = snapshot.write(pages)
    if path is None:
        return False, "快照没写成（取不到数据盘）。"
    try:
        # 归一词典（术语库的公司那一层，2026-12-05）跟着刷：转格式、审单读文件只读它的本机快照
        from bll.terms import library as terms

        terms.refresh(conn)
    except Exception as exc:  # noqa: BLE001 - 术语快照刷不成不拦知识快照
        print(f"[knowledge] 刷快照之后刷术语快照出错：{exc!r}", file=sys.stderr, flush=True)
    try:
        # 刚存 / 确认的参考资料缺向量的段在后台补一次（2026-10-10，`vectors.py`）；补不上检索退回字面并说原因
        from bll.knowledge import vectors

        vectors.fill_in_background(pages, pages=True)
    except Exception as exc:  # noqa: BLE001 - 补向量绝不能拖垮刷快照
        print(f"[knowledge] 刷快照之后起后台补向量出错：{exc!r}", file=sys.stderr, flush=True)
    return True, f"已把 {len(pages)} 页写成本机快照。"


def merge(shipped: list[Page], db_pages: list[Page]) -> list[Page]:
    """库里的页按 (owner, slug) 覆盖文件里的；hidden 的库行把同 slug 的文件页关掉、自己也不出场。

    **程序规则（随程序发的 AI 规则，`model.is_hard_rule`）关不掉**（2026-10-12）：同 slug 的库行关掉的只是那一份改法，
    程序规则照常在。库里已确认的改法照旧代替它（同日拍板「照旧代替默认那条」），**必守的那几条除外**——
    推不翻的不许被代替，库里那一份当一条另加的规则一起留着。"""
    by_key: dict[tuple, Page] = {(p.owner, p.slug): p for p in shipped}
    hard = {p.slug: p for p in shipped if is_hard_rule(p)}
    for p in db_pages:
        key = (p.owner, p.slug)
        kept = hard.get(p.slug) if is_rule(p) else None
        if p.status == "hidden":
            if kept is not None:
                # 关掉的是改法（公司那一份、或这个人对他自己关掉公司那一份），程序规则回到原位、照常生效。
                # 原位那个键还在就直接换回去——先删再加会把它挪到最后，规则的先后就变了
                if p.owner:
                    by_key.pop(key, None)
                by_key.pop(("", p.slug, "db"), None)
                by_key[("", p.slug)] = kept
                continue
            by_key.pop(key, None)
            # 个人 hidden 也能关掉公司共享 / 随包那页（对他自己而言）
            by_key.pop(("", p.slug), None)
            continue
        if kept is not None and int(kept.priority or 0) >= 3:
            by_key[(p.owner, p.slug, "db")] = p
            continue
        by_key[key] = p
    return list(by_key.values())


def load_pages(conn=None, *, owner: str | None = None,
               cfg: dict | None = None) -> tuple[list[Page], dict[str, str]]:
    """文件里的页 + 库里的页合成一份。返回 (页, {"shipped": 说明, "db": 说明, "how": db/snapshot/none})。
    `shipped` 这个键装的是所有文件页的问题（随程序发的与本机的都在，每条自己点名是哪一份）。"""
    who = current_owner_name() if owner is None else owner
    status: dict[str, str] = {}
    shipped, problems = load_shipped()
    if problems:
        status["shipped"] = "知识文件里有几页没接进去：" + "；".join(problems)
        print(f"[knowledge] {status['shipped']}", file=sys.stderr, flush=True)
    db_pages, why, how = load_db(conn, who, cfg=cfg)
    status["how"] = how
    if why:
        status["db"] = why
    # 草稿规则试转（2026-10-16「规则学习」）：`with bll.rules.drafts.drafted(...)` 这一段里，合好的页照草稿改一遍；
    # 没有草稿时原样交回。库里、快照里一个字节都不动
    from bll.rules import drafts

    return drafts.apply(merge(shipped, db_pages)), status
