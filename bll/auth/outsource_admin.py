"""外协那几样要问账号服务的请求（2026-11-02）：管理员帮新员工注册账号、能外发的人取本公司的外协名单。

由来
----
用户 2026-11-02：「管理员需要能自行判断那些人是外协人员，哪些是员工。因此，管理员能看到的人员名单也是分公司隔离的，
管理员也有权限可以帮新员工注册账号。」谁是外协人员 = 岗位是「外协人员」（岗位那一笔，`bll/auth/features.py`；
账号服务 `server/roles.py` 的 `outsourcer` 那一位，派生进令牌 `l` 的 `files.shared_only`）；谁能外发 = 能力 `files.share_out`
（`bll/auth/caps.SHARE_OUT`，权限管理页人员那一张里的一格）。

- `register_account`：`POST /api/auth/access/register`（只认 admin；只建 basic / pro；建进这次登录连着的那家；可以顺手分一个岗位）。
  密码账号服务只回这一次，摆在结果那一行里（数据），之后谁都看不到。
- `list_outsourcers`：`GET /api/auth/access/outsourcers`（admin 或有「外发给外协」的人）：本公司的外协人员，只有账号与姓名，
  「外协管理」页挑人用。
- 会话令牌与地址白名单同 `caps_admin._session`；**判不判权限不在这里**（服务器说了算）。页上的字在这里，界面只摆。
不进 `bll/auth/access_admin.py`：那一份归岗位那一笔（2026-11-02 两边商定）。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from bll.auth import caps_admin

_REGISTER_PATH = "/api/auth/access/register"
_OUTSOURCERS_PATH = "/api/auth/access/outsourcers"

#: 新建账号那扇小窗上的字与结果
REGISTER_TITLE = "新建账号"
REGISTER_FIELDS = (("username", "账号"), ("name", "姓名"), ("membership", "等级"), ("role", "岗位"), ("password", "密码"))
REGISTER_MEMBERSHIPS = (("basic", "普通"), ("pro", "高级"))
REGISTERED_SAID = "已建账号 {username}，初始密码 {password}。"
NOT_SUPPORTED = "账号服务还没有新建账号这一项。"
NO_OUTSOURCERS = "这家公司还没有外协人员。"
#: 「外协管理」页上的字
PAGE_TITLE = "外协管理"
SHARE_BTN = "外协可见…"
SHARE_TITLE = "「{name}」给哪几个外协看"
FILE_COLUMNS = ("文件名", "单据类型", "登记时间", "外协可见")
FOLDER_COLUMNS = ("订单号", "客户", "项目名称", "发出去的文件")
NO_FOLDER = "没有选中订单文件夹。"
NO_FILES_PICKED = "没有选中文件。"


@dataclass
class Outsourcer:
    username: str
    name: str

    @property
    def label(self) -> str:
        """摆出来的名字：姓名，没有姓名摆账号。"""
        return self.name or self.username


def register_account(username: str, name: str, membership: str = "basic", role_id=None, password: str = "", *,
                     transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
                     base_url: str | None = None) -> tuple[bool, str, str]:
    """管理员帮本公司建一个账号。返回 (成了没有, 那一句, 初始密码)。"""
    base, session, why = caps_admin._session(base_url)
    if why:
        return False, why, ""
    body: dict = {"username": str(username or "").strip(), "name": str(name or "").strip(),
                  "membership": str(membership or "basic")}
    if role_id is not None:
        body["role_id"] = int(role_id)
    if password:
        body["password"] = str(password)
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.post(base + _REGISTER_PATH, headers={"X-Token": session}, json=body)
    except httpx.HTTPError:
        return False, "连不上账号服务。", ""
    if resp.status_code == 404:
        return False, NOT_SUPPORTED, ""
    if resp.status_code != 200:
        return False, caps_admin._failed(resp), ""
    try:
        data = resp.json()
    except ValueError:
        return False, "账号服务回的不是能读的内容。", ""
    pw = str((data or {}).get("password") or "")
    user = str(((data or {}).get("member") or {}).get("username") or body["username"])
    return True, REGISTERED_SAID.format(username=user, password=pw), pw


def list_outsourcers(*, transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
                     base_url: str | None = None) -> tuple[list[Outsourcer] | None, str]:
    """本公司的外协人员。失败返回 (None, 那一句)；一个都没有返回 ([], NO_OUTSOURCERS)。"""
    base, session, why = caps_admin._session(base_url)
    if why:
        return None, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.get(base + _OUTSOURCERS_PATH, headers={"X-Token": session})
    except httpx.HTTPError:
        return None, "连不上账号服务。"
    if resp.status_code == 404:
        return None, "账号服务还没有外协这一项。"
    if resp.status_code != 200:
        return None, caps_admin._failed(resp)
    try:
        rows = resp.json().get("outsourcers") or []
    except ValueError:
        return None, "账号服务回的不是能读的内容。"
    out = [Outsourcer(username=str(r.get("username") or ""), name=str(r.get("name") or ""))
           for r in rows if isinstance(r, dict) and r.get("username")]
    return out, ("" if out else NO_OUTSOURCERS)


def labels_of(usernames, people: list[Outsourcer]) -> list[str]:
    """一串账号 → 摆出来的名字（名单里没有的照账号写）。"""
    by = {p.username: p.label for p in people or ()}
    return [by.get(u, u) for u in usernames or ()]
