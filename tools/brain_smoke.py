# -*- coding: utf-8 -*-
"""明言大脑服务器只读探针：桌面端存着的登录凭证，手机版服务器认不认。

定位（2026-09-25，改版 P8a 第 0 步，用户同意后才跑）
--------------------------------------------------
「客户」「会话记录」两页的数据在明言大脑手机版服务器上（`/sales`），桌面端**不另存一份**。
要走这条路，前提是桌面端登录时存下的 `session_token`（glassauth 会话令牌，48 位十六进制）
拿到 `/sales/api/*` 那边也认——这件事**只能联网问**，代码里读不出来。

这个脚本只做三件事，全是 GET：
    GET /api/me
    GET /api/customers?limit=1
    GET /api/meetings?limit=1
打印状态码、返回的是不是 JSON、顶层有哪些键、列表有几条（以及 total）。
**不打印令牌、不打印客户名 / 电话 / 录音内容**——那是真客户数据，探针只需要知道「认不认」。

不写任何东西：不写库、不写凭证（`read_credential` 是纯读）、不写服务器。
**不是 pytest 的一部分**——测试全程不联网（conftest 挡着）。

跑法：
    .venv\\Scripts\\python.exe tools\\brain_smoke.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: 手机版服务器的地址（与 config/brain.example.yaml 的缺省一致）
DEFAULT_BASE_URL = "http://106.15.230.133/sales"

_PROBES = (
    ("/api/me", {}),
    ("/api/customers", {"limit": 1}),
    ("/api/meetings", {"limit": 1}),
)


def _base_url() -> str:
    try:
        from bll import config as _cfg

        loader = getattr(_cfg, "load_brain_config", None)
        if loader is not None:
            url = str((loader() or {}).get("base_url") or "").strip()
            if url:
                return url.rstrip("/")
    except Exception:                                   # noqa: BLE001
        pass
    return DEFAULT_BASE_URL


def _shape(resp) -> str:
    ctype = resp.headers.get("content-type", "")
    if "json" not in ctype:
        return f"不是 JSON（content-type: {ctype or '未提供'}，{len(resp.content)} 字节）"
    try:
        data = resp.json()
    except ValueError:
        return "声称是 JSON 但解析不了"
    if isinstance(data, dict):
        keys = sorted(data)
        bits = [f"顶层键：{', '.join(keys)}"]
        for k in ("items", "customers", "meetings"):
            if isinstance(data.get(k), list):
                bits.append(f"{k} 有 {len(data[k])} 条")
        if "total" in data:
            bits.append(f"total = {data['total']!r}")
        # 只看 me 里跟权限有关的那一格，不看名字
        for k in ("role", "membership", "is_admin"):
            if k in data and not isinstance(data[k], (dict, list)):
                bits.append(f"{k} = {data[k]!r}")
        return "；".join(bits)
    if isinstance(data, list):
        return f"是一个列表，{len(data)} 条"
    return f"是 {type(data).__name__}"


def main() -> int:
    import httpx

    from bll.auth import auth_provision, service

    base = _base_url()
    print("服务器：", base)
    if not auth_provision.base_url_allowed(base):
        print("这个地址不在授权名单里，不发凭证。")
        return 2

    who = service.current_identity()
    print("本机身份：", getattr(who, "username", "") or "（无）",
          "｜档位：", getattr(who, "role", "") or getattr(who, "membership", "") or "未提供",
          "｜单机模式：", bool(getattr(who, "standalone", False)))
    why = getattr(who, "why_not", "")
    if why:
        print("身份说明：", why)

    cred = service.read_credential()
    token = str(cred.get("session_token") or "")
    if not token:
        print("凭证里没有 session_token：这台机器没登录过公司账号，或登录时没取回会话令牌。")
        return 3
    print(f"会话令牌：{len(token)} 位（不打印内容）")

    failed = 0
    with httpx.Client(base_url=base, trust_env=False, follow_redirects=False,
                      timeout=httpx.Timeout(20.0, connect=5.0),
                      headers={"X-Token": token,
                               "User-Agent": "MingYanBrainDesktop/smoke"}) as client:
        for path, params in _PROBES:
            try:
                resp = client.get(path, params=params)
            except httpx.TimeoutException:
                print(f"GET {path}: 超时")
                failed += 1
                continue
            except httpx.TransportError as exc:
                print(f"GET {path}: 连不上（{type(exc).__name__}）")
                failed += 1
                continue
            line = f"GET {path}: {resp.status_code}"
            if resp.is_redirect:
                line += f"（重定向到 {resp.headers.get('location', '未提供')}，没跟）"
            elif resp.status_code == 200:
                line += "｜" + _shape(resp)
            else:
                try:
                    detail = resp.json().get("detail")
                except Exception:                       # noqa: BLE001
                    detail = None
                if isinstance(detail, str) and detail:
                    line += f"｜detail：{detail}"
                failed += 1
            print(line)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
