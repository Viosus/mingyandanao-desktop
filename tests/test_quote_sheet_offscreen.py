"""电脑版整理页「报价单」（2026-11-28）：「转 Excel」「转 Word」下面都摆着、照合同填好之后问缺漏、落成那一种文件。

填表那一步打桩（`any_export.plan_docs_with_layout` 交一份照合同填好的单据），确认窗离屏不弹（`_exec_dialogs=False`，
照记忆与程序规则预填的出）。零模型、临时目录。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QThread  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.formats import convert_queue as fq  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])
FLAT = "6mm超白钢化+12A+6mm超白钢化"
_MADE: list = []


@pytest.fixture(autouse=True)
def _release_widgets():
    yield
    for w in _MADE:
        try:
            for t in w.findChildren(QThread):
                t.wait(30000)
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _page(monkeypatch, tmp_path):
    from activity.format_activity import FormatActivity
    from bll import company, exports
    from bll.formats import any_export
    from bll.formats.ai_form import FormResult

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    monkeypatch.setattr(company, "load_company_config", lambda: {"name": "某某玻璃有限公司"})
    seen: list = []

    def plan_docs_with_layout(src, *, layout_key, progress=None, should_stop=None, **kw):
        seen.append(layout_key)
        form = FormResult(ok=True, values={"customer": "甲玻璃科技有限公司", "requirements": "裸片，自提。"},
                          data={"items": [{"glass_no": "C-1", "product_config": FLAT, "height_mm": 1500,
                                           "width_mm": 1200, "qty": 4, "area_m2": 7.2, "unit_price": 260}]})
        plan = any_export.DocPlan(kind="quote", layout_key=layout_key, title="报价单", form=form, ok=True)
        plan.asks = [("salesman", "联系人", ""), ("valid_days", "有效期（天）", "7")]
        plan.defaults = {"valid_days": "7"}
        return [plan]

    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan_docs_with_layout)
    page = FormatActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    page.planned = seen
    _MADE.append(page)
    src = tmp_path / "下单资料.txt"
    src.write_text("6超白钢+12A+6超白钢 1200×1500 4片 260元", encoding="utf-8")
    page.open_path(str(src))
    return page


def _drain(page, timeout: float = 20.0) -> None:
    t0 = time.monotonic()
    while (any(j.state in (fq.QUEUED, fq.RUNNING) for j in page._jobs)     # noqa: SLF001
           and time.monotonic() - t0 < timeout):
        _app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        _app.processEvents()


def _options(page) -> list:
    combo = page._layout_combo                                       # noqa: SLF001
    return [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())]


@every_row("target,key,suffix,label", [("xlsx", "quote", ".xlsx", "Excel（报价单）"),
                                                     ("docx", "quote_word", ".docx", "Word（报价单）")])
def test_the_format_page_turns_a_file_into_a_quote(monkeypatch, tmp_path, target, key, suffix, label) -> None:
    page = _page(monkeypatch, tmp_path)
    assert page.choose_target(target, key) == ""
    assert (key, "报价单") in _options(page)
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    job = page._jobs[0]                                              # noqa: SLF001
    assert page.planned == [key] and job.label == label
    assert job.state == fq.DONE and len(job.products) == 1, job.said
    out = Path(job.products[0])
    assert out.suffix == suffix and out.name.endswith("甲玻璃科技有限公司报价单" + suffix)
    from tests.test_quote_sheet import _all_text

    text = _all_text(out)
    assert "TO：甲玻璃科技有限公司" in text and FLAT in text and "有效期为7天" in text, text
    assert "以上单价为裸片、出厂价。" in text
