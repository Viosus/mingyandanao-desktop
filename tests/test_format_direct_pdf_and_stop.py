"""扫描件整份直发给模型 + 转换能中途停下来（2026-09-16 最后两件）。

来由：那天查 qwen3.8 能力时 11 次真实百炼调用查实两件事——
① **qwen3.8 能直接收整份 PDF 并自己 OCR**，而且比我们「渲染成图 + 视觉模型」更准：
   同一份扫描合同，直发读对了合同号 20260814051-1，渲染那条把年份抄成 2025（差一年）。
   视觉模型**不收 PDF**（HTTP 400），所以这条只能走 text 段；平台一次最多 256 页。
② 打一次模型要几十秒到几分钟，而 `llm_client` 早就支持 `should_stop`，
   **两个调用点一个都没传**——人只能干等。

锁四件事：
- 真扫描件走 `raw_pdf`（整份直发），不再渲染成图；页数超上限才回落；
- `attach_pdf` 拼的是 file 段、放在文字前面；落库快照里那一大坨 base64 要被换掉；
- 停下来时**不写半截文件**，并说清「这一次没有出文件」；
- 停止只在真有活在跑时露出来。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.probes_pages import wait_workers  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SAMPLES = ROOT / "samples"
SCAN = "26.8.17山东冠鲁回传合同.pdf"


def _scan() -> Path:
    p = SAMPLES / SCAN
    if not p.is_file():
        pytest.skip("samples/ 不在（真实客户数据，不进 git）")
    return p


# ---------------------------------------------------------------- ① 整份直发

def test_scanned_pdf_is_sent_whole_instead_of_rendered() -> None:
    from bll.formats.content import read_content

    c = read_content(_scan())
    assert c.ok and c.raw_pdf is not None, "真扫描件要整份交给模型，别再渲染成图"
    name, data = c.raw_pdf
    assert name.endswith(".pdf") and data[:4] == b"%PDF"
    assert not c.images, "走了直发就不该再渲染一份图（白花一倍 token）"
    # 2026-10-15：note 只说事实（没有文字层），不讲交给谁认
    assert "没有文字层" in c.note and "qwen" not in c.note and "模型" not in c.note


def test_too_many_pages_falls_back_to_rendering(monkeypatch) -> None:
    """平台一次最多 256 页（380 页那份实测直接 400）。超了要回落，并如实说只处理了哪几页。"""
    import bll.formats.content as content_mod

    monkeypatch.setattr(content_mod, "_direct_cap", lambda cfg: 0)
    c = content_mod.read_content(_scan())
    assert c.ok and c.raw_pdf is None
    assert c.images, "回落到逐页渲染"
    assert "渲染成图" in c.note


def test_direct_can_be_turned_off_in_config(monkeypatch) -> None:
    import bll.formats.content as content_mod

    monkeypatch.setattr(content_mod, "_wants_direct", lambda cfg: False)
    c = content_mod.read_content(_scan())
    assert c.raw_pdf is None and c.images


def test_attach_pdf_builds_a_file_part_and_snapshot_strips_it() -> None:
    from bll.ai.llm_client import attach_pdf, snapshot_messages
    from bll.formats.content import PDF_DIRECT_MAX_PAGES

    assert PDF_DIRECT_MAX_PAGES == 256
    msgs = attach_pdf([{"role": "user", "content": "请读这份"}], "合同.pdf", b"%PDF-1.4 fake")
    parts = msgs[0]["content"]
    assert parts[0]["type"] == "file", "file 段要放在文字前面"
    assert parts[0]["file"]["filename"] == "合同.pdf"
    assert parts[0]["file"]["file_data"].startswith("data:application/pdf;base64,")
    assert parts[1]["type"] == "text"
    # 落库快照里不许留那一大坨 base64（一份合同就是几 MB）
    snap = snapshot_messages(msgs)
    dumped = str(snap)
    assert "base64," not in dumped and "合同.pdf" in dumped


def test_the_direct_path_is_actually_used(monkeypatch) -> None:
    """extract_text 拿到 raw_pdf 时要走文本段 + file 段，**不能**走视觉段（vision 拒收 PDF）。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats.ai_convert import extract_text
    from bll.formats.content import read_content

    seen: dict = {}

    def fake_chat(messages, **kw):
        seen["messages"] = messages
        seen.update(kw)
        return ChatResult(content='{"text": "认出来的字"}', finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    got = extract_text(read_content(_scan()))
    assert got.ok and got.text == "认出来的字"
    assert got.needs_review and got.method == "整份读 PDF"       # 2026-10-15 读法里不写 qwen
    assert seen.get("use_vision") is not True, "vision 段实测拒收 PDF"
    parts = seen["messages"][0]["content"]
    assert any(p.get("type") == "file" for p in parts)


# ---------------------------------------------------------------- ② 停得下来

def _slow_chat(monkeypatch, rounds: int = 60):
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult

    def slow(messages, **kw):
        cb, stop = kw.get("stream_cb"), kw.get("should_stop")
        for _ in range(rounds):
            if stop is not None and stop():
                return ChatResult(content="半截", finish_reason="stopped")
            if cb:
                cb("x" * 20)
            time.sleep(0.05)
        return ChatResult(content='{"text": "全"}', finish_reason="stop")

    monkeypatch.setattr(client, "chat", slow)


def test_a_running_conversion_can_be_stopped_and_writes_nothing(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from bll.store import db as db_mod
    import bll.exports as ex
    from activity.format_activity import FormatActivity

    db_path = str(tmp_path / "t.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    (tmp_path / "exports").mkdir()
    monkeypatch.setattr(ex, "export_root", lambda: tmp_path / "exports")
    _slow_chat(monkeypatch)

    page = FormatActivity()
    page._exec_dialogs = False                                  # noqa: SLF001
    page.refresh()
    page.open_path(str(_scan()))
    app.processEvents()
    assert page._stop_btn.isHidden(), "没活在跑的时候不该摆一颗停止键"   # noqa: SLF001

    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("text"))   # noqa: SLF001
    page._on_confirm()                                          # noqa: SLF001
    for _ in range(10):
        app.processEvents()
        time.sleep(0.02)
    assert not page._stop_btn.isHidden()                        # noqa: SLF001

    page._on_stop_clicked()                                     # noqa: SLF001
    assert "正在停" in page._hint.text()                         # noqa: SLF001
    wait_workers(page, 20000)
    for _ in range(6):
        app.processEvents()
        time.sleep(0.02)
    assert "没有出文件" in page._hint.text(), page._hint.text()   # noqa: SLF001
    assert page._product_rows == [], "半截结果不许写成文件"        # noqa: SLF001
    assert page._stop_btn.isHidden()                            # noqa: SLF001


def test_stopping_the_recognizer_says_so(monkeypatch) -> None:
    """按料单识别那条（bll 的 `recognize_material_photo`，2026-10-26 起只剩核对框那条路在用）也要停得下来，且不留半截表。"""
    from bll.ai.llm_client import ChatResult
    import bll.ai.llm_client as client
    from bll.parsers.scan_material import recognize_material_photo

    monkeypatch.setattr(client, "bytes_image_data_uri", lambda *a, **kw: "data:image/jpeg;base64,AA")
    monkeypatch.setattr(client, "chat",
                        lambda messages, **kw: ChatResult(content="半截", finish_reason="stopped"))
    table = recognize_material_photo(b"fake", should_stop=lambda: True)
    assert not table.rows and "已停下来" in table.note
