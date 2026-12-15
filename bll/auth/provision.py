# -*- coding: utf-8 -*-
"""登录公司账号 → 从服务器私有目录取回受控配置 → 整份校验 → 备份 → 原子落盘（通用通道）。

来历
----
2026-08-31 为模型密钥（llm.yaml）建的通道（见 bll/auth/llm_provision.py 文件头的拍板原话）；
2026-09-05 共库后，公司数据库的连接配置（db.yaml）也要走同一条路——于是把「登录 / 取 / 校验 /
落盘」抽到这里，各份配置只在自己的模块里写校验规则。2026-09-13 登录合一：一次登录取回
`_BUNDLE` 里那几份（`login_and_provision`），之后用留着的会话重拉（`refresh_provision`）。
2026-10-04 删掉单份取配置的老路 `fetch_private_file`（与它的三个包装
`connect_company_database` / `connect_model_service` / `connect_object_storage`）：生产代码自
2026-09-13 起零调用，而且它不查 base_url 白名单、不做 `_accept_auth` 与公司校验——留着就是一个
「谁接上它，人属 A 公司、库属 B 公司的事就回来了」的口子。它唯一锁着的真实行为（备份、逐字节
落盘）已搬到 tests/test_install_private_file.py 直接锁 `install_private_file`。

口径
----
- 服务器侧：`/erpf-private/<文件>` 由 nginx `auth_request` 经 glassauth 校验登录 token（X-Token）。
- 客户端：httpx 一律 `trust_env=False`（防 Windows 系统代理劫持，bll/auth/service.py 踩坑留档）；
  `transport` 参数只给测试注入 MockTransport。
- **整份拒收**：校验器（validator）返回 (对象, 中文原因)，对象为 None 就一个字不落盘。
- 落盘 `<data_root>/config/<文件>`：先备份旧文件为 `<文件>.<时间戳>.bak`，再 `newline=""` 原子写
  （服务器给什么字节落什么字节；Windows 的换行翻译会把 CRLF 写成 CRCRLF，2026-08-31 真机抓到）。
- 这条通道在 `bll/config._WRITABLE` 白名单之外：只有设置页那颗按钮（人工输入账号密码）能走到，
  AI 工具够不着；全程不打印、不记录任何密钥内容。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

import httpx

from bll.errtext import CERT_SAID, cert_failed


def _net_said(exc: BaseException) -> str:
    """取配置时网络那一层没成说的那一句：证书没验过单说（多半是本机日期不对），别的都是连不上。"""
    return (CERT_SAID + "。") if cert_failed(exc) else "连不上公司服务器。"


_LOGIN_PATH = "/api/auth/login"

#: 校验器：原文 → (解析后的对象 | None, 中文原因)
# 写成字符串(前向引用):**类型别名是普通赋值,`from __future__ import annotations`
# 管不到它**,`object | None` 会在导入时就求值,Python 3.9 以前直接 TypeError。
# Win7 版跑在 3.8 上,2026-09-09 打包时撞到。类型检查器照样读得懂字符串形式。
Validator = Callable[[str], "tuple[object | None, str]"]


#: 下发的配置每换一次留一份备份（里面是库口令、云存储密钥、验签密钥）。只留最近这几份（2026-11-09 安全评估 B7：
#: 原先从不清，开发机一个配置目录攒了 62 份，换过几次的口令全躺在里面）。手工起名的备份（名字里时间后面还带字的）不碰。
KEEP_BACKUPS = 1


def _prune_backups(target: Path, keep: Path) -> None:
    """删掉 target 的旧备份，只留刚写的那一份 `keep`（再加最新的 KEEP_BACKUPS-1 份别的）。

    **刚写的那一份永远不删**（同日复核）：按名字排的是本机时间，数据盘从别的时区的电脑搬来、本机时钟拨回过、
    夏令时退回那一小时，都会让旧备份的名字排在刚写的后面——原先按名字只留最后一份，删掉的正是刚写的那份，
    界面上却说「原配置已备份为 X」。
    """
    import re

    pat = re.compile(re.escape(target.name) + r"\.\d{8}-\d{6}\.bak")
    others = sorted(p for p in target.parent.glob(target.name + ".*.bak") if pat.fullmatch(p.name) and p != keep)
    spare = max(0, KEEP_BACKUPS - 1)
    for old in others[:len(others) - spare] if spare else others:
        try:
            old.unlink()
        except OSError:
            pass


def install_private_file(raw_text: str, target_name: str) -> tuple[Path, str]:
    """落到 <data_root>/config/<target_name>（查找顺序里的最高优先级）。先备份后原子写。"""
    from bll.config import user_config_dir

    target = user_config_dir() / target_name
    target.parent.mkdir(parents=True, exist_ok=True)
    backed = ""
    if target.is_file() and target.read_bytes() == raw_text.encode("utf-8"):
        # 下发的与本机这份一字不差（多数「刷新配置」都是）：不备份、不重写——原先照样留一份备份再删旧的，
        # 一次例行刷新就把唯一那份「上一版」换成了现在这份的复制品（同日复核）
        return target, ""
    if target.is_file():
        bak = target.with_name(f"{target_name}.{datetime.now():%Y%m%d-%H%M%S}.bak")
        bak.write_bytes(target.read_bytes())
        try:
            os.chmod(bak, 0o600)        # 备份里是密钥/口令，权限跟正本一样收紧（Windows 上尽力而为）
        except OSError:
            pass
        backed = f"（原配置已备份为 {bak.name}）"
        _prune_backups(target, keep=bak)
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(raw_text)
    _replace(tmp, target)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target, backed


#: 换上新配置那一下碰上「没权限」时再试几次（2026-11-17）：杀毒软件、同步盘会占着刚写出来的临时文件扫一两秒，
#: 这时改名必定撞上；本机那份被标成了只读的先放开再换。还是不成就照实报（`_write_failed`），临时文件不留。
_REPLACE_TRIES = 10
_REPLACE_WAIT_S = 0.3


def _replace(tmp: Path, target: Path) -> None:
    import stat
    import time

    last: OSError | None = None
    for _ in range(_REPLACE_TRIES):
        try:
            os.replace(tmp, target)
            return
        except PermissionError as exc:
            last = exc
            try:
                if target.is_file() and not target.stat().st_mode & stat.S_IWRITE:
                    os.chmod(target, stat.S_IREAD | stat.S_IWRITE)
                    continue
            except OSError:
                pass
            time.sleep(_REPLACE_WAIT_S)
    try:
        tmp.unlink()
    except OSError:
        pass
    raise last if last is not None else PermissionError(str(target))


def _write_failed(what: str, exc: BaseException) -> str:
    """某一份配置存不进本机时说的那一句：哪一份、存在哪个文件夹、为什么（2026-11-17 用户：「不管怎么样都显示
    取配置时出错了」——原先这一句不说是哪一份、也不说原因，原因只在运行记录里）。"""
    from bll.errtext import missing_drive, said

    try:
        from bll.config import user_config_dir

        folder = user_config_dir()
        where = f"（{folder}）"
    except Exception:  # noqa: BLE001 - 说不出在哪就不说
        folder, where = None, ""
    # 整个盘不在（没配过数据盘根的老版本在没有 D 盘的电脑上就是这样）：说没有那个盘，别说成「文件或文件夹不在了」
    why = (missing_drive(folder) if folder is not None and isinstance(exc, FileNotFoundError) else "") or said(exc)
    return f"{what}：存不进这台电脑的数据目录{where}：{why}。"


# ---------------------------------------------------------------- 一次登录，几份配置一起取

_BAD_HOST = ("本机配置的账号服务地址（config/auth.yaml 的 base_url）不在授权名单里，"
             "为安全起见不会把账号口令发过去。")


def _still_using_old(target_name: str) -> str:
    """某一份没取回来时，本机数据盘上若还有旧的那份，得说出来（复核 2026-09-13 审出）。

    典型情形：账号已经按新公司登录了，可 db.yaml 在服务器上还没放——本机继续用的是
    上一家公司的库口令。只说「服务器上还没有」等于把「你现在连的还是旧库」这件事藏起来。
    """
    try:
        from bll.config import user_config_dir

        path = user_config_dir() / target_name
        if path.is_file():
            if target_name in _PER_COMPANY and _is_foreign(path):
                # 写着别家公司标识的那份读的时候就不用（`bll.config._for_this_company`，2026-11-15），别说成「还在用」
                return "本机那份是另一家公司的，没有用。"
            return "本机仍在用之前取回的那一份。"
    except Exception:  # noqa: BLE001 - 说不了就不说
        pass
    return ""


def _is_foreign(path: Path) -> bool:
    try:
        import yaml

        from bll.config import foreign_company

        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        return bool(foreign_company(data if isinstance(data, dict) else {}))
    except Exception:  # noqa: BLE001
        return False

def _company_on_disk() -> str:
    """数据盘上现在那份 auth.yaml 写的公司标识（没有、读不出就是空串）。登录 / 刷新配置开头先记下，
    用来认「这一次是不是换了一家公司」。"""
    try:
        import yaml

        from bll.config import user_config_dir

        path = user_config_dir() / "auth.yaml"
        if not path.is_file():
            return ""
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        return str(data.get("server_id") or "").strip() if isinstance(data, dict) else ""
    except Exception:  # noqa: BLE001 - 认不出就当没换
        return ""


def _retire_old(target_name: str) -> str:
    """换了一家公司、新公司在服务器上又没给这一份：上一家的那份收起来（改名成备份），不再用。

    2026-11-15 用户：「同一台电脑先后登录不同公司不能通用本厂资料」「后续会有别的公司加入明言大脑」。
    原先这种时候只说一句「本机仍在用之前取回的那一份」，于是明之言的合同上印着锦绣前程的厂名与收款账号
    （本厂资料），换一家公司时连库口令、云存储、模型密钥也可能接着用上一家的。"""
    try:
        from bll.config import _forget_yaml, user_config_dir

        target = user_config_dir() / target_name
        if not target.is_file():
            return ""
        bak = target.with_name(f"{target_name}.{datetime.now():%Y%m%d-%H%M%S}.bak")
        os.replace(target, bak)
        _forget_yaml(target)
    except Exception as exc:  # noqa: BLE001
        print(f"[provision] 上一家公司的 {target_name} 没能收起来: {exc!r}", file=sys.stderr, flush=True)
        return "本机那份是上一家公司的，没能收起来，还在用。"
    _prune_backups(target, keep=bak)
    _after_install(target_name)
    return "本机那份是上一家公司的，已收起来不再用。"


def _old_copy(target_name: str, switched: bool) -> str:
    """某一份没换成时说什么：换了公司就把上一家的那份收起来，没换公司照旧说本机还在用之前那份。"""
    if switched and target_name != "auth.yaml":
        return _retire_old(target_name)
    return _still_using_old(target_name)


#: 取配置的顺序。**auth.yaml 必须第一个**：它带着 `cloud_secret` 与 `server_id`，
#: 后面几份「取回来的是不是本公司那一份」全靠它验；它自己取不回来就别往下走。
#: 本厂资料（company.yaml，2026-09-28）：印在单据上的厂名、地址、开户行账号与合同话术，
#: 每家公司一份（见 `bll/company.py`）。服务器上还没放这一份的公司照常登录，只多一行「还没有」。
_BUNDLE = (
    ("账号配置", "/erpf-private/auth.yaml", "auth.yaml"),
    ("公司数据库", "/erpf-private/db.yaml", "db.yaml"),
    ("云存储", "/erpf-private/oss.yaml", "oss.yaml"),
    ("模型服务", "/erpf-private/llm.yaml", "llm.yaml"),
    ("本厂资料", "/erpf-private/company.yaml", "company.yaml"),
    # 工厂加工能力（2026-09-29）：AI 收件箱判「能做还是外协」用，每家厂的设备不一样，按公司放
    ("工厂能力", "/erpf-private/plant.yaml", "plant.yaml"),
)

#: 这几份写了公司标识（server_id）就要与这次登录的公司对得上 → 缺了它时怎么称呼
_PER_COMPANY = {"company.yaml": "本厂资料", "plant.yaml": "工厂能力"}


def _validators() -> dict:
    """每份配置的校验器（两个入口共用一份，别各写各的）。"""
    from bll.auth.auth_provision import validate_auth_yaml
    from bll.auth.company_provision import validate_company_yaml
    from bll.auth.db_provision import validate_db_yaml
    from bll.auth.llm_provision import validate_llm_yaml
    from bll.auth.oss_provision import validate_oss_yaml
    from bll.auth.plant_provision import validate_plant_yaml

    return {"auth.yaml": validate_auth_yaml, "db.yaml": validate_db_yaml,
            "oss.yaml": validate_oss_yaml, "llm.yaml": validate_llm_yaml,
            "company.yaml": validate_company_yaml, "plant.yaml": validate_plant_yaml}


def _company_ok(target: str, parsed, server_id: str) -> tuple[bool, str]:
    """本厂资料 / 工厂能力写了公司标识时，要与这次登录的公司对得上（别把别家的收款账号、
    别家的设备尺寸取回来）。"""
    what = _PER_COMPANY.get(target)
    if not what:
        return True, ""
    from bll.auth.company_provision import company_matches

    return company_matches(parsed if isinstance(parsed, dict) else {}, server_id, what=what)


def _after_install(target: str) -> None:
    """本厂资料换了：这个进程里之前「没取到」的那句话作废（下一次用新的）。"""
    if target == "company.yaml":
        try:
            from bll import company

            company.reset_fetch_state()
        except Exception:  # noqa: BLE001 - 作废不了只影响一句提示
            pass


def login_and_provision(username: str, password: str, *,
                        transport: httpx.BaseTransport | None = None
                        ) -> tuple[bool, list[str], str]:
    r"""**一次登录，把这台机器需要的几份配置一起取回来**（`_BUNDLE`）。返回 (有没有成功过, 逐行结果, 公司标识)。

    为什么合成一个（2026-09-12「上线账号系统」）
    -------------------------------------------
    在此之前设置页有两处要输账号密码：「登录」（拿身份）与「登录并连接」（拿 llm/db/oss）。
    同一套账号密码输两遍，而且第一处不下发配置、第二处不留身份——人做完一半就以为做完了。
    现在一次做完：登录 → 取 auth.yaml（**先用下发的密钥当场验一次刚拿到的 gls1 令牌**）→
    取 db / oss / llm → 把会话令牌留在 `credential.json` 里。

    **下发的密钥验不过就一个字都不落盘**：那说明服务器上的名册与这个账号对不上
    （典型情形：管理员把 A 公司的 `auth.yaml` 放进了 B 公司的目录）。落了盘只会让人下次启动
    发现自己登不进去，而且看不出为什么——不如当场拒收并说清（铁律 3 / 6）。

    **不登出**：会话令牌留在凭证文件里，设置页的「刷新配置」据它重拉，不必再输密码。
    这与 2026-10-04 删掉的老路 `fetch_private_file` 每次用完就登出的口径不同，是有意的——
    那条是「一次性取一份」，这条是「这台机器从此归这个账号」。

    **本机 `auth.yaml` 坏掉时这条路仍然走得通**（erpf-49 2026-09-13 核过，写在这儿免得以后有人
    以为是死锁）：坏配置让 `load_auth_config` 打上 `BROKEN_KEY`、`cloud_secret` 退回安装目录那份
    占位——但本函数**验签用的是刚下发的那把密钥**（`_accept_auth`），不是本机那把；从本机配置
    只取 `base_url`，而它在安装目录那份里就有。所以「配置坏了 → 重新登录 → 取回一份好的」这条
    恢复路径不会被坏配置自己堵死。这是坏配置**唯一的出口**，改这个函数时别把它改成先验本机密钥。
    """
    from bll.auth import service
    from bll.auth.auth_provision import base_url_allowed

    validators = _validators()

    cfg = service.load_auth_config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base or base.startswith("TODO"):
        return False, ["还没有配置账号服务地址（config/auth.yaml 的 base_url）。"], ""
    if not base_url_allowed(base):
        return False, [_BAD_HOST], ""
    username = (username or "").strip()
    if not username or not password:
        return False, ["账号和密码没填全。"], ""

    timeout = float(cfg.get("timeout_s") or 10)
    lines: list[str] = []
    any_ok = False
    server_id = ""
    old_sid = _company_on_disk()        # 换没换公司，按登录之前数据盘上那份 auth.yaml 认（2026-11-15）
    switched = False
    try:
        with httpx.Client(trust_env=False, timeout=timeout, transport=transport) as client:
            r = client.post(base + _LOGIN_PATH, json=service.login_payload(username, password))
            if r.status_code in (400, 401, 403, 429):
                # 服务器给了中文原因就照说（glassauth 的 403 是「账号已停用」，不是密码错；
                # 429 是失败次数太多、账号锁着——原先这里漏了它，说成了「登录失败（服务器返回 429）」）
                return False, [service._rejection_detail(r) or "账号或密码不对。"], ""
            if r.status_code != 200:
                return False, [f"登录失败（服务器返回 {r.status_code}）。"], ""
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if not isinstance(data, dict):
                data = {}
            session = str(data.get("token") or "")
            if not session:
                return False, ["登录成功但服务器没有给出会话令牌。"], ""
            profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
            gls1 = str(profile.get("server_token") or "")
            if not gls1 and session.startswith("gls1."):
                gls1 = session
            # 现在的密码是不是统一的初始密码（2026-11-26，`bll/auth/password.py`）：账号服务只在是的时候才写这一格
            initial = data.get("password_initial") is True

            for what, remote, target in _BUNDLE:
                fr = client.get(base + remote, headers=service.session_headers(session))
                if fr.status_code == 404:
                    if target == "auth.yaml":
                        # 404 在这里最常见的含义是「账号没绑定公司」（nginx 找不到 <sid>/ 目录）
                        lines.append(f"{what}：这个账号还没有绑定公司，或服务器上还没放这家公司的"
                                     "账号配置。")
                        return False, lines, ""     # 没有它，后面三份没法确认是不是本公司的
                    lines.append(f"{what}：服务器上还没有这一份。{_old_copy(target, switched)}")
                    continue
                if fr.status_code != 200:
                    lines.append(f"{what}：取不回来（服务器返回 {fr.status_code}）。{_old_copy(target, switched)}")
                    if target == "auth.yaml":
                        return False, lines, ""
                    continue
                parsed, why = validators[target](fr.text)
                if parsed is None:
                    lines.append(f"{what}：{why}{_old_copy(target, switched)}")
                    if target == "auth.yaml":
                        return False, lines, ""
                    continue
                if target == "auth.yaml":
                    ok, why = _accept_auth(parsed, gls1)
                    if not ok:
                        lines.append(f"{what}：{why}")
                        return False, lines, ""
                    server_id = str(parsed.get("server_id") or "")
                    switched = bool(old_sid and server_id and old_sid != server_id)
                ok, why = _company_ok(target, parsed, server_id)
                if not ok:
                    lines.append(f"{what}：{why}{_old_copy(target, switched)}")
                    continue
                try:
                    _target, backed = install_private_file(fr.text, target)
                except OSError as exc:
                    print(f"[provision] {target} 存不进本机: {exc!r}", file=sys.stderr, flush=True)
                    return False, lines + [_write_failed(what, exc)], server_id
                _after_install(target)
                lines.append(f"{what}：已取回并存到本机{backed}。")
                any_ok = True
    except httpx.HTTPError as exc:
        print(f"[provision] 网络异常: {exc!r}", file=sys.stderr, flush=True)
        return False, lines + [_net_said(exc)], server_id
    except (OSError, ValueError) as exc:
        from bll.errtext import said

        print(f"[provision] 取配置失败: {exc!r}", file=sys.stderr, flush=True)
        return False, lines + [f"取配置时出错了：{said(exc)}。"], server_id

    # 配置就位了才存凭证：顺序反过来的话，一份取不回来就留下一个「登录了但没配置」的半成品
    try:
        who = service.save_session(username=username, token=gls1, session_token=session,
                                   server_id=server_id,
                                   display_name=str((profile or {}).get("name") or ""),
                                   password_initial=initial)
        lines.insert(0, f"账号：{who.label}" + (f" · 公司 {server_id}" if server_id else ""))
        if initial:
            from bll.auth.password import INITIAL_SAID

            lines.insert(1, INITIAL_SAID)     # 用户 2026-11-26：「告诉用户现在的密码是所有账号初始时一致的」
    except service.AuthError as exc:
        lines.insert(0, f"账号：{exc}")
        return False, lines, server_id
    return any_ok, lines, server_id


def refresh_provision(*, transport: httpx.BaseTransport | None = None
                      ) -> tuple[bool, list[str]]:
    """用凭证里留着的会话令牌重拉四份配置，**不要账号密码**。返回 (有没有成功过, 逐行结果)。

    管理员在服务器上换了口令 / 换了桶 / 换了模型密钥之后，现场只要点一下「刷新配置」。
    会话过期（401/403）时如实说去账号栏重登——别让人对着一句「失败了」猜是网络还是权限。
    """
    from bll.auth import service
    from bll.auth.auth_provision import base_url_allowed

    cfg = service.load_auth_config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base or base.startswith("TODO"):
        return False, ["还没有配置账号服务地址（config/auth.yaml 的 base_url）。"]
    if not base_url_allowed(base):
        return False, [_BAD_HOST]
    cred = service.read_credential(cfg)
    session = str(cred.get("session_token") or "")
    if not session:
        return False, ["这台机器还没有登录过公司账号。"]

    validators = _validators()
    lines: list[str] = []
    any_ok = False
    server_id = str(cred.get("server_id") or "")
    old_sid = _company_on_disk() or server_id    # 换没换公司（2026-11-15，同 login_and_provision）
    switched = False
    timeout = float(cfg.get("timeout_s") or 10)
    try:
        with httpx.Client(trust_env=False, timeout=timeout, transport=transport) as client:
            for what, remote, target in _BUNDLE:
                fr = client.get(base + remote, headers=service.session_headers(session))
                if fr.status_code in (401, 403):
                    return False, ["公司账号的登录已经过期了。"]
                # **auth.yaml 取不到 / 验不过就停**，与 login_and_provision 同一条口径（复核 2026-09-13
                # 审出原先这里只 continue）：拒了 auth.yaml 还把 db/oss/llm 换掉，结果正是这轮要防的
                # 「人属 A 公司、库和桶属 B 公司」。
                if fr.status_code == 404:
                    if target == "auth.yaml":
                        lines.append(f"{what}：这个账号还没有绑定公司，或服务器上还没放这家公司的"
                                     "账号配置。")
                        return False, lines
                    lines.append(f"{what}：服务器上还没有这一份。{_old_copy(target, switched)}")
                    continue
                if fr.status_code != 200:
                    lines.append(f"{what}：取不回来（服务器返回 {fr.status_code}）。{_old_copy(target, switched)}")
                    if target == "auth.yaml":
                        return False, lines
                    continue
                parsed, why = validators[target](fr.text)
                if parsed is None:
                    lines.append(f"{what}：{why}{_old_copy(target, switched)}")
                    if target == "auth.yaml":
                        return False, lines
                    continue
                if target == "auth.yaml":
                    # 刷新时**也要验公司**：管理员一旦把这台机器挪到另一家的目录下，
                    # 「刷新配置」会是它第一个发现的地方，别让它闷声把配置换掉。
                    ok, why = _accept_auth(parsed, str(cred.get("token") or ""))
                    if not ok:
                        lines.append(f"{what}：{why}")
                        return False, lines
                    server_id = str(parsed.get("server_id") or "") or server_id
                    switched = bool(old_sid and server_id and old_sid != server_id)
                ok, why = _company_ok(target, parsed, server_id)
                if not ok:
                    lines.append(f"{what}：{why}{_old_copy(target, switched)}")
                    continue
                try:
                    _target, backed = install_private_file(fr.text, target)
                except OSError as exc:
                    print(f"[provision] 刷新配置 {target} 存不进本机: {exc!r}", file=sys.stderr, flush=True)
                    return False, lines + [_write_failed(what, exc)]
                _after_install(target)
                lines.append(f"{what}：已取回并存到本机{backed}。")
                any_ok = True
    except httpx.HTTPError as exc:
        print(f"[provision] 刷新配置网络异常: {exc!r}", file=sys.stderr, flush=True)
        return False, lines + [_net_said(exc)]
    except OSError as exc:
        from bll.errtext import said

        print(f"[provision] 刷新配置落盘失败: {exc!r}", file=sys.stderr, flush=True)
        return False, lines + [f"配置写不进本机数据盘：{said(exc)}。"]
    if any_ok:
        # 能走到这里 = auth.yaml 已按新密钥验过、会话有效：这就是一次「回连账号服务」，
        # cache_ttl_s 那道闸门要记的正是这个时刻。
        service.touch_credential(cfg)
        # 顺手换一张新令牌（2026-09-29）：管理员改了谁的知识库维护权限，那人点一下「刷新配置」就生效
        ok_t, said_t = service.refresh_token(transport=transport)
        lines.append("登录凭证：已更新。" if ok_t else f"登录凭证：{said_t or '没有更新'}")
    return any_ok, lines


def fetch_company_profile(*, transport: httpx.BaseTransport | None = None,
                          timeout_s: float = 5.0) -> tuple[bool, str]:
    """**只取本厂资料那一份**。返回 (取到没有, 没取到时说给人听的一句话)。

    给 `bll/company.ensure_profile` 用：已经登录过、升级上来的机器，数据盘上还没有
    `company.yaml`，第一次出单据时顺手补上（不用人去点「刷新配置」）。
    只在**这台机器正用公司账号登录着**（`current_identity().via == "cloud"`）时去取；
    取回来的那份写了公司标识就要与登录的公司对得上（`company_matches`），对不上一个字不落盘。
    时限比登录短（缺省 5 秒）：这一步跑在出单据的路上，网断了不该让人干等。
    """
    from bll.auth.company_provision import FETCH_PATH, TARGET_NAME, validate_company_yaml

    return _fetch_one(TARGET_NAME, FETCH_PATH, validate_company_yaml, "本厂资料",
                      transport=transport, timeout_s=timeout_s)


def _fetch_one(target_name: str, fetch_path: str, validator: Validator, what: str, *,
               transport: httpx.BaseTransport | None, timeout_s: float) -> tuple[bool, str]:
    """用留着的登录会话取回一份按公司放的配置（`fetch_company_profile` 取本厂资料走它）。"""
    from bll.auth import service
    from bll.auth.auth_provision import base_url_allowed

    try:
        who = service.current_identity()
    except Exception as exc:  # noqa: BLE001 - 判不出身份就不去取
        print(f"[provision] 取{what}前判身份失败: {exc!r}", file=sys.stderr, flush=True)
        return False, f"判不出这台机器登录的是哪家公司，{what}没去取。"
    if who.via != "cloud":
        return False, f"这台机器没在用公司账号登录，{what}没法从公司服务器取。"
    cfg = service.load_auth_config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base or base.startswith("TODO") or not base_url_allowed(base):
        return False, f"本机配置的账号服务地址不能用，{what}没去取。"
    session = str(service.read_credential(cfg).get("session_token") or "")
    if not session:
        return False, f"这台机器没有留着登录会话，{what}没去取。"
    try:
        timeout = min(float(cfg.get("timeout_s") or timeout_s), float(timeout_s))
    except (TypeError, ValueError):
        timeout = float(timeout_s)
    try:
        with httpx.Client(trust_env=False, timeout=timeout, transport=transport) as client:
            fr = client.get(base + fetch_path, headers=service.session_headers(session))
    except httpx.HTTPError as exc:
        print(f"[provision] 取{what}网络异常: {exc!r}", file=sys.stderr, flush=True)
        return False, f"{_net_said(exc).rstrip('。')}，{what}这次没取到。"
    if fr.status_code in (401, 403):
        return False, f"公司账号的登录已经过期了，{what}没取到。"
    if fr.status_code == 404:
        return False, f"公司服务器上还没有放{what}。"
    if fr.status_code != 200:
        return False, f"取{what}失败（服务器返回 {fr.status_code}）。"
    parsed, why = validator(fr.text)
    if parsed is None:
        return False, why
    ok, why = _company_ok(target_name, parsed, who.server_id)
    if not ok:
        return False, why
    try:
        install_private_file(fr.text, target_name)
    except OSError as exc:
        print(f"[provision] {what}落盘失败: {exc!r}", file=sys.stderr, flush=True)
        return False, f"{what}写不进本机数据盘。"
    return True, ""


def _accept_auth(parsed: dict, gls1: str) -> tuple[bool, str]:
    """下发的 `cloud_secret` 得能验过刚登录拿到的那个令牌，且公司要对得上。"""
    from bll.auth.tokens import verify_gls1

    if not gls1:
        return False, "这个账号没有本系统的使用权限（服务器没有下发离线令牌）。"
    claims = verify_gls1(str(parsed.get("cloud_secret") or ""), gls1)
    if claims is None:
        return False, ("下发的验签密钥与这个账号的令牌对不上，整份配置已拒收，"
                       "多半是服务器上把别家公司的账号配置放错了目录。")
    want = str(parsed.get("server_id") or "").strip()
    got = str(claims.get("server_id") or "").strip()
    # 判据与 save_session / login / current_identity 逐字相同（`want and want != got`）：
    # 令牌里没有 s 而配置写了公司，这里就得拒——否则 auth.yaml 已经落盘了，save_session 才抛
    if want and want != got:
        return False, (f"下发的配置写的是公司「{want}」，而这个账号属于「{got or '未提供'}」，"
                       "整份配置已拒收。")
    return True, ""
