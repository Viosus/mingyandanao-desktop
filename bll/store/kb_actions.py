"""「常用功能」：`kb_entries` 里 kind='action' 的那几条（2026-09-24 收成一份）。

这是全仓「插件」的可维护形态：不做真正的脚本插件（与「规则 > AI、人在环」冲突且维护成本高），
退化成「记下来的常用操作」——一条记录绑一个页面与参数，点了就跳过去；没绑页面的那条，
它的正文当一句话交给 AI。**写 `action_json`（给条目绑页面）的 SQL 只在 `bll/store/kb_entries`**
（2026-09-29 收拢：维护权限的闸门要落在一处），调它的有两处：
① 知识库页的保存（`activity/kb_activity.py`，新建走 `kb_entries.add`、改走 `kb_entries.update`）；
② AI 工具 `kb_add`（`bll/ai/tools._kb_add`，写操作过确认卡片，能绑的页面在 `_ACTION_PAGES`）。
没有「维护知识库」权限的人新增的条目是**待确认**的提议，读的地方一律跳过（`kb_entries.LIVE`）。
（doc 21 §六-12：这一对关系断了不会报错，只是读的地方从此永远是空的。）
`bll/store/sync._local_add_kb_entry`（断网先落本机）也能写 kind='action'，但它不写 `action_json`，
而且生产代码里没人调 `sync.local_apply`，不算一个入口。

读的一侧**以代码为准**（原先写的「三处读同一份」不成立）：
- 本模块的 `list_actions` 眼下只有 Ctrl+K 快速跳转一个调用方（`bll/search/quick._actions`）；
- 对话功能栏 `ui/widgets/chat_side_panel._fill_actions` **仍自己查**一份同样的 SQL（LIMIT 8），
  没收到这里来；
- 对话输入框上方那几颗示例 chip（`ui/widgets/chat_bubbles.EmptyHint`）读的是写死的
  `EXAMPLE_QUESTIONS`，不读常用功能。
来历：同一条 SQL 原先抄在两处（`ui/widgets/index_panel._fill_actions`、`chat_side_panel._fill_actions`）；
2026-09-24 改版索引栏退休、`index_panel.py` 删掉，Ctrl+K 那一处改走这里，对话功能栏那一处至今没跟上。

纯 bll、零 Qt。`action_json` 解析不了的条目当作「没绑页面」，不抛。
"""

from __future__ import annotations

import json


def list_actions(conn, *, limit: int = 10) -> list[dict]:
    """最近改过的常用功能：[{title, body, page, params}]，`page` 为空 = 没绑页面（交给 AI）。

    表不存在、列不对这类读不出来的情况照实抛给调用方（「列不出」不等于「没有」）。
    """
    from bll.store.kb_entries import LIVE     # 待确认的提议不算数（2026-09-29 维护权限）

    rows = conn.execute(
        "SELECT title, body, action_json FROM kb_entries"
        f" WHERE kind = 'action' AND {LIVE} ORDER BY updated_at DESC LIMIT ?", (int(limit),)).fetchall()
    out = []
    for r in rows:
        try:
            action = json.loads(r["action_json"] or "{}")
        except (TypeError, ValueError):
            action = {}
        if not isinstance(action, dict):
            action = {}
        params = action.get("params") or {}
        out.append({
            "title": str(r["title"] or ""),
            "body": str(r["body"] or ""),
            "page": str(action.get("page") or ""),
            "params": dict(params) if isinstance(params, dict) else {},
        })
    return out
