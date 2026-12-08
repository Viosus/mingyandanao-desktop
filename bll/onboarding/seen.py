"""谁看过新手引导了（2026-10-11）。

用户原话：「只有初次使用的用户会看到指引，不要让老用户被这些引导打扰。」

**按这台机器 + 这个账号记**（用户 2026-10-11 拍板）：记在 ui.yaml 的 `onboarding.seen` 段，
`{账号名: [看过的 key…]}`；key 是 `app`（认门那一圈）与各页的 key，`"*"` = 全看过。
单机的厂账号名是「本机」（`bll.auth.service.STANDALONE_USERNAME`），没登录是「未登录」（`GUEST`）。
同一个人换一台新电脑会再看一遍——一分钟、可跳过，比跨机器那一套（要登录、要连库）稳。

**老机器**（`mark_existing_machine`，只在真正启动那条路上跑、`main.py` 调）：数据盘上有 ui.yaml / erpf.db /
credential.json / config/db.yaml 任一样，就是用过的机器——把凭证里的账号、「本机」「未登录」一次性标成全看过，
老用户一个泡都不冒。**全新机器也当场写一段空的 `onboarding`**：不写的话第二次启动看见刚建的 erpf.db
就把新人当成老用户。判「跑过没有」看的是**用户那份 ui.yaml 自己**有没有 `onboarding` 段——`load_ui_config()`
读不到用户文件时整份退回模板，模板从此带着这一段，照它判会在「老机器、只是没写过 ui.yaml」上漏标。

**没登录时看过了、之后登录了算看过**（`claim_guest`，拍板 2）：新机器上先装、先看一遍、再登录，不该再冒一遍。

`AUTO`：测试（conftest 会话级）与自检 / 截图（`main._isolate_db_for_selftest`）关掉——那两处 `load_ui_config()`
恒退回模板、没有看过记录，不关的话每条建主窗口的用例都会冒泡，`tests/test_no_hints_ui.py` 的运行时扫描
连藏着的标签都查。关着时气泡控件根本不建。

写 ui.yaml 走 `update_ui_config(onboarding=…)`，整段给（它只浅合并一层）。纯 bll、零 Qt。
"""

from __future__ import annotations

import sys

#: 真正启动那条路为 True；测试与自检关掉
AUTO = True
#: 代码层缺省（与 `config/ui.example.yaml` 的 `onboarding` 段逐格相等，用例钉着）
ONBOARDING_DEFAULT: dict = {"seen": {}}
#: 「全看过」
ALL = "*"
#: 认门那一圈的 key
APP = "app"
#: 没登录的人记在这个名下
GUEST = "未登录"


def current_user() -> str:
    """现在是谁：账号名；单机「本机」；没登录（或身份判不出）「未登录」。永不抛。"""
    try:
        from bll.auth.service import current_identity

        who = current_identity()
        if who.via == "cache":
            return GUEST
        return str(who.username or "").strip() or GUEST
    except Exception:  # noqa: BLE001 - 身份判不出就当没登录，引导照冒
        return GUEST


def _seen_map(cfg: dict | None = None) -> dict:
    """ui.yaml 里的 `onboarding.seen`，整理成 `{账号名: [key…]}`；写坏了（不是字典 / 不是列表）当空。"""
    if cfg is None:
        try:
            from bll.config import load_ui_config

            cfg = load_ui_config()
        except Exception:  # noqa: BLE001
            cfg = {}
    section = cfg.get("onboarding") if isinstance(cfg, dict) else None
    if not isinstance(section, dict):
        section = ONBOARDING_DEFAULT               # 升级上来的机器那份 ui.yaml 没有这一段
    seen = section.get("seen")
    out: dict = {}
    if isinstance(seen, dict):
        for user, keys in seen.items():
            if isinstance(keys, (list, tuple)):
                out[str(user)] = [str(k) for k in keys if str(k or "").strip()]
            elif isinstance(keys, str) and keys.strip():
                out[str(user)] = [keys.strip()]
    return out


def seen_keys(user: str, cfg: dict | None = None) -> set:
    return set(_seen_map(cfg).get(str(user or ""), ()))


def is_seen(user: str, key: str, cfg: dict | None = None, *, keys=None) -> bool:
    """这个人看过 `key` 没有（看过「全部」也算）。`keys` 给了就照它判、不再读配置（壳层缓存着那一份）。"""
    keys = seen_keys(user, cfg) if keys is None else keys
    return ALL in keys or str(key) in keys


def _write(seen: dict) -> bool:
    try:
        from bll.config import update_ui_config

        update_ui_config(onboarding={"seen": {u: list(k) for u, k in seen.items()}})
        return True
    except Exception as exc:  # noqa: BLE001 - 记不下只是下次再冒一遍，不许拦住界面
        print(f"[onboarding] 记不下看过的引导: {exc!r}", file=sys.stderr, flush=True)
        return False


def mark_seen(user: str, *keys: str) -> bool:
    """记下这个人看过这几样（`"*"` = 全部）。别人的记录一个不动。"""
    user = str(user or "").strip() or GUEST
    seen = _seen_map()
    have = list(seen.get(user, []))
    for k in keys:
        k = str(k or "").strip()
        if k and k not in have:
            have.append(k)
    seen[user] = have
    return _write(seen)


def clear_seen(user: str) -> bool:
    """清掉这个人的记录（设置页「重新看一遍」）。"""
    user = str(user or "").strip() or GUEST
    seen = _seen_map()
    if user not in seen:
        return True
    del seen[user]
    return _write(seen)


def claim_guest(user: str) -> bool:
    """没登录时看过的算到这个账号头上（登录那一刻调）。「未登录」名下的照留；没东西可记就不写。"""
    user = str(user or "").strip()
    if not user or user == GUEST:
        return False
    seen = _seen_map()
    guest = seen.get(GUEST, [])
    if not guest:
        return False
    have = list(seen.get(user, []))
    added = [k for k in guest if k not in have]
    if not added:
        return False
    seen[user] = have + added
    return _write(seen)


def _user_file_has_section() -> bool:
    """用户自己那份 ui.yaml 里有没有 `onboarding` 段（不看模板）。"""
    from bll import config as _cfg

    path = _cfg.user_config_dir() / "ui.yaml"
    if not path.is_file():
        return False
    try:
        data = _cfg._read_yaml_file(path)  # noqa: SLF001 - 同一份读法（含缓存），不另写一份
    except Exception:  # noqa: BLE001
        return False
    return isinstance(data, dict) and isinstance(data.get("onboarding"), dict)


def _evidence_of_use() -> list:
    """这台机器用过的证据（存在的那几样的名字）。"""
    from bll import config as _cfg

    found = []
    try:
        if (_cfg.user_config_dir() / "ui.yaml").is_file():
            found.append("ui.yaml")
        if _cfg.data_path("erpf.db").is_file():
            found.append("erpf.db")
        if _cfg.data_path("config", "db.yaml").is_file():
            found.append("db.yaml")
    except Exception:  # noqa: BLE001
        pass
    try:
        from bll.auth.service import credential_path

        if credential_path().is_file():
            found.append("credential.json")
    except Exception:  # noqa: BLE001
        pass
    return found


def used_before() -> bool:
    """这台机器用过没有（同 `mark_existing_machine` 那一份判据；更新公告 `bll/release_notes.mark_machine` 也问它）。"""
    return bool(_evidence_of_use())


def _credential_user() -> str:
    try:
        from bll.auth.service import read_credential

        return str(read_credential().get("username") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def mark_existing_machine() -> str:
    """真正启动时跑一次：老机器把老用户标成全看过，新机器写一段空的。回一句做了什么（空串 = 早就跑过）。
    永不抛——出错只进 stderr，不拦启动。"""
    try:
        if _user_file_has_section():
            return ""
        evidence = _evidence_of_use()
        if not evidence:
            ok = _write({})
            return "新机器，记了一段空的" if ok else ""
        users = {"本机", GUEST}
        cred = _credential_user()
        if cred:
            users.add(cred)
        seen = _seen_map()
        for u in users:
            seen[u] = [ALL]
        ok = _write(seen)
        return (f"老机器（有 {'、'.join(evidence)}），已把 {'、'.join(sorted(users))} 标成看过" if ok else "")
    except Exception as exc:  # noqa: BLE001
        print(f"[onboarding] 标老机器时出错: {exc!r}", file=sys.stderr, flush=True)
        return ""
