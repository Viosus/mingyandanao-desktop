"""料单识别改流式 + 进度（2026-09-16 用户报「转格式放一个文件进去几分钟最后说模型响应超时」）。

实测（40 行合成表、2560px、qwen3.8-max）：非流式 96.3 秒、流式 97.2 秒，首字 34.9 秒——
模型看图就要半分钟、之后每行约 1.5 秒；非流式时 `request.timeout_s`（120 秒）盖住整次生成，
真实料单 60～75 行必撞线。锁三件事：
① 识别一律走流式（chat 收到 stream_cb），120 秒从此只管「多久没有回音」；
② 回传途中 progress 收到（字数, 约到第几行），界面的进度条不是估的；
③ 超时那句话要说出「几秒没有回音、一共等了多久」，不再是一句没有数的「超时了」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

_ROW = ('{"glass_no": "T-%03d", "product_config": "6+12A+6", "width_mm": "1000",'
        ' "height_mm": "500", "qty": "2", "piece_area_m2": "0.5", "total_area_m2": "1.0",'
        ' "remark": null, "is_total": false}')


def _stub_vision(monkeypatch, pieces: list[str], seen: dict) -> None:
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult

    def fake_chat(messages, **kw):
        seen.update(kw)
        cb = kw.get("stream_cb")
        for p in pieces:
            if cb is not None:
                cb(p)
        return ChatResult(content="".join(pieces), finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    monkeypatch.setattr(client, "bytes_image_data_uri", lambda *a, **kw: "data:image/jpeg;base64,AA")


def test_recognize_streams_and_reports_progress(monkeypatch) -> None:
    from bll.parsers.scan_material import recognize_material_photo

    body = '{"rows": [' + ", ".join(_ROW % i for i in range(1, 4)) + '], "note": "ok"}'
    pieces = [body[i:i + 40] for i in range(0, len(body), 40)]
    seen: dict = {}
    _stub_vision(monkeypatch, pieces, seen)
    got: list[tuple[int, int]] = []

    table = recognize_material_photo(b"fake", source_file="x.jpg",
                                     progress=lambda chars, rows: got.append((chars, rows)))

    assert callable(seen.get("stream_cb")), "识别必须走流式：非流式时 120 秒盖住整次生成"
    assert seen.get("json_mode") is True and seen.get("use_vision") is True
    assert len(got) == len(pieces)
    assert [c for c, _ in got] == sorted(c for c, _ in got)      # 字数单调递增
    assert got[-1] == (len(body), 3)                             # 收完 = 全文长度、3 行
    assert len(table.detail_rows) == 3


def test_recognize_without_progress_still_streams(monkeypatch) -> None:
    from bll.parsers.scan_material import recognize_material_photo

    seen: dict = {}
    _stub_vision(monkeypatch, ['{"rows": [' + _ROW % 1 + "]}"], seen)
    table = recognize_material_photo(b"fake", source_file="x.jpg")
    assert callable(seen.get("stream_cb"))
    assert len(table.detail_rows) == 1


def test_timeout_text_says_how_long() -> None:
    from bll.ai.llm_client import _conn_error_text

    exc = httpx.ReadTimeout("timed out")
    said = _conn_error_text(exc, True, timeout_s=120, waited_s=301)
    assert "120 秒没有回音" in said and "301 秒" in said
    assert "Timeout" not in said and "httpx" not in said                 # 铁律 6
    # 非流式：等了多久 = 超时线，不再重复说一遍
    said2 = _conn_error_text(exc, False, timeout_s=120, waited_s=120.4)
    assert "120 秒没有回音" in said2 and "一共等了" not in said2
    # 没给数就不编数
    assert "秒" not in _conn_error_text(exc, False)


def test_example_config_vision_is_flash_text_is_max() -> None:
    """2026-09-16 用户拍板「可以换flash」：视觉段换 qwen3.8-flash（40 行料单 42～50 秒对 max 97 秒），
    文本段不动仍是 qwen3.8-max（分流口径 09-11 定的：长难问题 max、简单问题 flash）。"""
    import yaml

    cfg = yaml.safe_load((ROOT / "config" / "llm.example.yaml").read_text(encoding="utf-8"))
    assert cfg["vision"]["model"] == "qwen3.8-flash"
    assert cfg["text"]["model"] == "qwen3.8-max"


def test_worker_no_longer_reports_the_models_progress_on_screen() -> None:
    """原先这里锁「模型正在回传识别结果：已到第 N 行……」那句进度（最快 0.7 秒刷一次）。
    2026-10-15 用户：不讲 AI 的工作状况——整理页识别途中有转圈与「停止」，那句进度删了，
    `_RecognizeWorker._on_progress` 随之删了；2026-10-26 整理页「按料单识别」整条删了，`_RecognizeWorker` 也没了。
    bll 那一侧照旧流式、照旧能报进度（上面几条锁着，核对框那条路还在用）。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])  # noqa: F841
    import activity.format_activity as fa

    assert not hasattr(fa, "_RecognizeWorker")
