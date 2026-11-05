# -*- coding: utf-8 -*-
"""网页版各张表右键「问 AI」的通用那一种（2026-11-05 网页版对齐电脑版）：`chat/ask-text` 的 `kind="table"`。

钉的是：问句里叫那张表什么照电脑版那一张表的 install_row_menu label（`ASK_TABLES`），拼法是电脑版同一份
`chat_text.default_question`；行里只收标识那几格，别的格不收；不认得的表 400。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import _logged_in, app  # noqa: E402,F401


def test_a_table_question_uses_the_desktop_label_and_wording(app):
    from bll.widgets.chat_text import default_question

    client, h = _logged_in(app)
    with client:
        got = client.post("/api/chat/ask-text", json={"kind": "table", "table": "rules",
                                                       "rows": [{"title": "玻璃配置写全称", "secret": "不收"}]},
                          headers=h).json()
        plain = client.post("/api/chat/ask-text", json={"kind": "table", "table": "change_log", "rows": [{}, {}]},
                            headers=h).json()
        bad = client.post("/api/chat/ask-text", json={"kind": "table", "table": "nope", "rows": [{}]}, headers=h)
    assert got["text"] == default_question("规则", [{"title": "玻璃配置写全称"}])
    assert plain["text"] == default_question("变更", [{}, {}]) == "选中的这 2 条变更，帮我看看有没有问题？"
    assert bad.status_code == 400
