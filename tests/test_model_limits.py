# -*- coding: utf-8 -*-
"""模型服务一次能收多少（2026-10-22 调查，`bll/model_limits.py` + `config/model_limits.example.yaml`）。

用户 2026-10-22：「我现在比较担心 qwen3.8-max 对于 prompt 接收的物理限制……你做一个调查把结果写进配置文件里，
这样以后的会话就不会越过界限。」这里钉住：配置与代码缺省逐项相等、budget 不超过 service、估算往大里估、
四处守着的地方都真的守着（发之前的闸、整份直发 PDF 的大小、看图抄字分批、对话里收起早的工具结果），
以及各处已有的字数旋钮都落在预算以内。全程零联网。
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx  # noqa: E402
import pytest  # noqa: E402
import yaml  # noqa: E402

from bll.ai import llm_client  # noqa: E402
from bll import model_limits as ml  # noqa: E402
from tests.every_row import every_row

TEMPLATE = ROOT / "config" / "model_limits.example.yaml"
_REAL_CFG = {"text": {"base_url": "https://example.invalid/v1", "model": "qwen3.8-max", "api_key": "k"},
             "vision": {"base_url": "https://example.invalid/v1", "model": "qwen3.8-flash", "api_key": "k"},
             "request": {"timeout_s": 120}}


# ---------------------------------------------------------------- 配置

def test_the_template_and_the_code_defaults_agree() -> None:
    """装机那天铺出去的那份以后不更新：代码缺省与模板逐项相等，新加的格子才有兜底。"""
    tpl = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
    assert tpl["service"] == ml.SERVICE
    assert tpl["budget"] == ml.BUDGET


def test_the_budget_never_exceeds_the_service() -> None:
    for key, cap in ml._CAPPED_BY.items():      # noqa: SLF001
        assert ml.BUDGET[key] <= ml.SERVICE[cap], key


def test_a_budget_written_above_the_service_is_held_at_the_service(monkeypatch) -> None:
    from bll import config
    monkeypatch.setattr(config, "load_model_limits_config",
                        lambda: {"budget": {"max_input_tokens": 5000000, "data_uris": 999, "chars_per_token": ".nan"},
                                 "service": {"data_uris": "坏的"}})
    got = ml.load()
    assert got["budget"]["max_input_tokens"] == ml.SERVICE["max_input_tokens_thinking"]
    assert got["budget"]["data_uris"] == ml.SERVICE["data_uris"]
    assert got["budget"]["chars_per_token"] == ml.BUDGET["chars_per_token"]     # NaN 退回缺省
    assert got["service"]["data_uris"] == ml.SERVICE["data_uris"]


def test_an_older_data_disk_copy_still_gets_the_new_keys(monkeypatch) -> None:
    """数据盘那份是老的（没有新加的格子）：按格并上代码缺省与模板，不是整份顶掉。"""
    from bll import config
    monkeypatch.setattr(config, "load_model_limits_config", lambda: {"budget": {"data_uris": 100}})
    got = ml.load()["budget"]
    assert got["data_uris"] == 100 and got["max_input_tokens"] == ml.BUDGET["max_input_tokens"]


# ---------------------------------------------------------------- 估算

def _pdf_uri(pages: int = 1, pad: int = 0) -> str:
    raw = b"%PDF-1.4\n" + b"".join(b"1 0 obj << /Type /Page >> endobj\n" for _ in range(pages)) + b"x" * pad
    raw += b"2 0 obj << /Type /Pages /Count 1 >> endobj\n"
    return "data:application/pdf;base64," + base64.b64encode(raw).decode("ascii")


def test_the_estimate_counts_like_httpx_and_leaves_data_uris_out_of_the_body() -> None:
    img = "data:image/jpeg;base64," + "A" * 1000
    payload = {"model": "m", "messages": [{"role": "user", "content": [
        {"type": "text", "text": "中文" * 100},
        {"type": "image_url", "image_url": {"url": img}},
        {"type": "file", "file": {"filename": "a.pdf", "file_data": _pdf_uri(pages=3)}}]}]}
    est = ml.estimate(payload)
    whole = len(httpx.Request("POST", "http://x/", json=payload).content)
    assert est.body_bytes == whole - sum(est.uris)              # 与 httpx 同一种写法，data URI 不算在里面
    assert est.images == 1 and est.pdf_pages == 3 and len(est.uris) == 2
    b = ml.BUDGET
    assert est.tokens >= int(200 / b["chars_per_token"]) + b["image_tokens"] + 3 * b["pdf_page_tokens"]


def test_the_estimate_errs_on_the_large_side() -> None:
    """实测：中文单据约 1.17 字一个 token、成段中文约 1.53、英文约 2.1——估算用的比例不许比实测里最小的那个大。"""
    assert ml.BUDGET["chars_per_token"] <= 1.17
    assert ml.BUDGET["image_tokens"] >= 2502 and ml.BUDGET["pdf_page_tokens"] >= 2170


# ---------------------------------------------------------------- 超了不发

def _payload(text="好", **extra):
    return dict({"model": "m", "messages": [{"role": "user", "content": text}]}, **extra)


def test_a_normal_request_passes() -> None:
    assert ml.problem(_payload("中文" * 30000)) == ""


@every_row("payload, said", [
    (_payload("中" * 1100000), "内容太长"),
    (_payload(max_tokens=131073), "超过模型一次能写的 131072 个"),
    ({"model": "m", "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}} for _ in range(241)]}]}, "241 张图"),
    ({"model": "m", "messages": [{"role": "user", "content": [
        {"type": "file", "file": {"filename": "a.pdf", "file_data": _pdf_uri(pad=15200000)}}]}]}, "有一份文件太大"),
    (_payload("好", x_pad="x" * 16100000), "文字太多"),
])
def test_each_limit_is_said_in_plain_words(payload, said) -> None:
    got = ml.problem(payload)
    assert said in got
    for word in ("Exceeded", "invalid", "error", "token limit"):
        assert word not in got


def test_chat_refuses_before_sending(monkeypatch) -> None:
    def never(*a, **k):
        pytest.fail("超了预算还发了请求")
    monkeypatch.setattr(llm_client, "_call_once", never)
    with pytest.raises(llm_client.LlmError) as exc:
        llm_client.chat([{"role": "user", "content": "中" * 1100000}], cfg=_REAL_CFG)
    assert not exc.value.retryable and "内容太长" in str(exc.value)


def test_chat_waits_longer_for_big_inputs_and_whole_pdfs(monkeypatch) -> None:
    seen: list[float] = []

    def fake(base_url, api_key, payload, timeout_s, *a):
        seen.append(timeout_s)
        return llm_client.ChatResult(content="好", finish_reason="stop")
    monkeypatch.setattr(llm_client, "_call_once", fake)
    llm_client.chat([{"role": "user", "content": "好"}], cfg=_REAL_CFG)
    llm_client.chat([{"role": "user", "content": "中" * 900000}], cfg=_REAL_CFG)
    llm_client.chat(llm_client.attach_pdf([{"role": "user", "content": "抄"}], "a.pdf",
                                          base64.b64decode(_pdf_uri(pages=2).split(",", 1)[1])), cfg=_REAL_CFG)
    assert seen[0] == 120                                    # 小的照配置
    assert seen[1] > 120                                     # 实测 65 万 token 45 秒才出第一个字，再大更久
    assert seen[2] >= ml.BUDGET["pdf_first_byte_s"]          # 实测 380 页 229 秒才出第一个字
    many = ml.estimate({"messages": [{"role": "user", "content": [
        {"type": "file", "file": {"filename": "a.pdf", "file_data": _pdf_uri(pages=400)}}]}]})
    assert many.pdf_pages == 400 and ml.read_timeout(many, 120) >= 400 * 0.6 + 60   # 页多的按页再加


# ---------------------------------------------------------------- 四处守着的地方

def _scan_pdf(path: Path) -> Path:
    from io import BytesIO

    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    Image.new("RGB", (600, 850), (235, 235, 235)).save(buf, format="PNG")
    buf.seek(0)
    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(ImageReader(buf), 0, 0, width=A4[0], height=A4[1])
    c.showPage()
    c.save()
    return path


def test_a_whole_pdf_too_big_for_one_data_uri_is_rendered_page_by_page(tmp_path, monkeypatch) -> None:
    from bll.formats import content
    pdf = _scan_pdf(tmp_path / "扫描件.pdf")
    assert content.read_content(pdf).raw_pdf is not None             # 放得下：整份直发
    monkeypatch.setattr(ml, "pdf_direct_max_bytes", lambda b=None: 100)
    got = content.read_content(pdf)
    assert got.raw_pdf is None and got.images                        # 放不下：逐页渲染成图


def test_the_direct_page_cap_never_exceeds_the_service(monkeypatch) -> None:
    from bll.formats import content
    assert content._direct_cap({"pdf": {"max_direct_pages": 5000}}) == ml.SERVICE["pdf_pages"]   # noqa: SLF001
    assert content._direct_cap({"pdf": {"max_direct_pages": 10}}) == 10                          # noqa: SLF001


def test_reading_many_images_asks_in_batches(monkeypatch) -> None:
    from bll.formats import ai_convert
    from bll.formats.content import Content
    monkeypatch.setattr(ml, "max_data_uris", lambda b=None: 2)
    asked: list[tuple[int, str]] = []

    def fake(prompt, images, **kw):
        asked.append((len(images), prompt))
        return {"text": f"第{len(asked)}批"}, "", False
    monkeypatch.setattr(ai_convert, "_ask_vision_x", fake)
    c = Content(path="x", ok=True, images=[b"1", b"2", b"3", b"4", b"5"])
    got = ai_convert.extract_text(c)
    assert [n for n, _ in asked] == [2, 2, 1]
    assert "第 3～4 页" in asked[1][1] and "N 从 3 起" in asked[1][1]
    assert got.ok and got.text == "第1批\n第2批\n第3批"
    # 一次放得下：提示词与改之前逐字一样
    asked.clear()
    monkeypatch.setattr(ml, "max_data_uris", lambda b=None: 240)
    ai_convert.extract_text(Content(path="x", ok=True, images=[b"1", b"2"]))
    assert len(asked) == 1 and asked[0][1].endswith("每页开头写「【第 N 页】」。")


def test_a_failed_batch_fails_the_whole_read(monkeypatch) -> None:
    from bll.formats import ai_convert
    from bll.formats.content import Content
    monkeypatch.setattr(ml, "max_data_uris", lambda b=None: 1)
    calls = iter([({"text": "a"}, "", False), (None, "连不上模型服务", True)])
    monkeypatch.setattr(ai_convert, "_ask_vision_x", lambda *a, **k: next(calls))
    got = ai_convert.extract_text(Content(path="x", ok=True, images=[b"1", b"2", b"3"]))
    assert not got.ok and got.note == "连不上模型服务" and got.transient


def test_old_tool_results_are_folded_when_a_turn_grows_too_long() -> None:
    big = "表" * 300000
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "q"}]
    for i in range(6):
        msgs.append({"role": "assistant", "content": "", "tool_calls": [{"id": str(i)}]})
        msgs.append({"role": "tool", "tool_call_id": str(i), "content": big})
    folded = ml.fit_messages(msgs)
    tools = [m for m in msgs if m["role"] == "tool"]
    assert folded >= 1
    assert all(m["content"] == ml.COLLAPSED_TOOL_RESULT for m in tools[:folded])
    assert tools[-1]["content"] == big                         # 最后一条（模型正要看的）永远留着
    assert folded < len(tools)
    assert ml.estimate({"messages": msgs}).tokens <= ml.BUDGET["max_input_tokens"]
    assert ml.fit_messages(msgs) == 0                        # 收完了：下一次不再动


def test_recent_tool_results_are_kept_when_folding_older_ones_is_enough() -> None:
    small, big = "行" * 50000, "表" * 450000
    msgs = [{"role": "user", "content": "q"}] + [
        {"role": "tool", "tool_call_id": str(i), "content": big if i < 3 else small} for i in range(7)]
    ml.fit_messages(msgs)
    tools = [m for m in msgs if m["role"] == "tool"]
    assert [m["content"] == ml.COLLAPSED_TOOL_RESULT for m in tools] == [True, True, False, False, False, False, False]


def test_a_short_turn_is_not_touched() -> None:
    msgs = [{"role": "user", "content": "q"}, {"role": "tool", "tool_call_id": "1", "content": "结果"}]
    before = json.dumps(msgs, ensure_ascii=False)
    assert ml.fit_messages(msgs) == 0 and json.dumps(msgs, ensure_ascii=False) == before


# ---------------------------------------------------------------- 已有的旋钮都在预算以内

def test_existing_text_knobs_stay_inside_the_budget() -> None:
    """各处交给模型的字数旋钮（模板里的值）按估算的比例换成 token，都不许碰到预算。"""
    cfg = ROOT / "config"
    formats = yaml.safe_load((cfg / "formats.example.yaml").read_text(encoding="utf-8"))
    inbox = yaml.safe_load((cfg / "inbox.example.yaml").read_text(encoding="utf-8"))
    checks = yaml.safe_load((cfg / "check_rules.example.yaml").read_text(encoding="utf-8"))
    routing = yaml.safe_load((cfg / "ai_routing.example.yaml").read_text(encoding="utf-8"))
    from bll.ai import file_tools

    per = 1.0 / ml.BUDGET["chars_per_token"]
    limit = ml.BUDGET["max_input_tokens"]
    assert formats["text"]["max_chars"] * per < limit / 4
    assert inbox["ai"]["max_chars_per_file"] * per < limit / 4
    assert checks["ai_review"]["max_chars_per_file"] * per < limit / 4
    # 对话一轮里读文件攒到头（每次最多 _TEXT_CAP 字 × 一句话最多几次模型调用）：超了由 fit_messages 收起早的
    rounds = int(routing.get("max_tool_rounds") or 20)
    assert file_tools._TEXT_CAP * per < limit                # noqa: SLF001 - 一次就超的话收起也救不了
    assert rounds >= 1
    # 整份直发的页数旋钮不超过平台写明的上限；原件大小放得进一个 data URI
    assert formats["pdf"]["max_direct_pages"] <= ml.SERVICE["pdf_pages"]
    assert 0 < ml.pdf_direct_max_bytes() * 4 // 3 + 64 <= ml.SERVICE["data_uri_bytes"]
