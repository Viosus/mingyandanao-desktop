"""文档解析服务（阿里百炼 ParseX）兜底：千问这一次读不成时，把文件交给它抄成字（2026-11-08）。

由来：用户先让调研 ParseX「能不能代替或者改善现在的项目」，再让拿锦绣前程桶里 10 份真文件真跑，问「能否在 qwen 不力的时候
让 parseX 协助工作？」，看完对比之后说「其他你放心干吧」。两轮真跑的结论（细节在 CLAUDE.md 那一条与
`docs/claude/阶段/02-格式.md`）：它**替代不了**千问——糊的扫描件它会编内容（冠鲁回传合同凭空写了一段条款重复十几遍）、
手写和聊天截图它几乎读不出、手写记号（勾、三角）一个不抄；它比我们强的那几份全是我们自己读漏了（已在 `content.py` 补上）。
所以它只当**兜底**，三种情形、先后由 `ai_convert` 定：
1. 千问抄出来的字太短：先换强一档的千问重抄，还短才交给它；
2. 千问这一次没成（报错、截断、没按格式回答）：把同一份图 / PDF 交给它；
3. 扫描 PDF 大到整份直发不了（约 15 MB / 256 页）、页数又多过这一次渲染的上限：整份交给它（它收得下 1 GB），
   读不成才用渲好的那几页（`content.Content.remote_pdf`）。
交回来的字照扫描件那样恒要人核（`needs_review`）、数字照旧过回查闸门；**只用「解析」不用「抽取」**——抽取会自己算数还标成
「找到」（ALA 那份合计就是它加出来、还加错了的）。用了哪种读法只进日志与用量记录，界面上不说（2026-10-15 不说 AI 怎么干的活）。

**数据口径**（用户 2026-11-08：「这个数据暴露的风险需要记下来，以后有一刻需要告诉在意这件事的公司」）：
交给它的文件经 DashScope 文件服务上传到阿里那边（用完即删），它的处理结果存在阿里文档智能的 OSS 上，按它的文档留 7～30 天
（常见问题页写 7 天、错误码写 30 天，两处对不上）；去向仍是阿里百炼这一家、同一把 key，不加新服务商。风险与怎么关写在
`docs/数据去向与风险.md` 与 `config/llm.example.yaml` 头部。**关法两层**：本机 `config/formats.yaml` 的 `parsex.enabled`，
本厂 `config/company.yaml` 的 `data_flows.parsex`（按公司下发，在意的公司写 false，那家所有机器都不交）。

接法（2026-11-08 实测）：主机就是 llm.yaml text 段的 `dashscope.aliyuncs.com`（不要工作空间 ID），百炼 key 做 Bearer；
本地字节先 POST `compatible-mode/v1/files`（purpose=data，头 `X-DashScope-Inner-Include-Url: true`）拿到 id，
交 `file_url = oss://bailian/<id>`（头 `X-DashScope-OssResourceResolve: enable`）；异步，轮询 `/parse/result` 取版面结果
（`layouts`，按页、带表格的 HTML），拼成和千问抄字一样的样子（表格一行一行、格之间用「|」）。表格要 HTML 不要 Markdown：
Markdown 那种会把合并格里的字在每一格重复一遍（「客户名称：沧州魏俊峰」连写 4 次）。

纯 bll、零 Qt、只用 httpx（不跟随跳转、不读系统代理）。测试与自检一律断网（`block_network`，conftest 与
`main._isolate_db_for_selftest`）；演示模式（llm.yaml `mock: true`）也不联网。
"""

from __future__ import annotations

import copy
import hashlib
import io
import re
import sys
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit

#: 接口路径（DashScope 网关上）
API_PATH = "/api/v2/apps/parse-x"
#: 只认这个主机：同 `bll/ai/web_tools`，DeepSeek 直连没有这个服务
_HOST = "dashscope.aliyuncs.com"
#: 缺省（`config/formats.yaml` 的 `parsex` 段，代码层同值——升级上来的机器读不到新增的配置段）
DEFAULTS: dict = {
    "enabled": True,      # 本机开不开（本厂那一层另在 company.yaml 的 data_flows.parsex）
    "max_wait_s": 600,    # 一次最多等多久（它是异步的：ALA 8 页 22 秒、25 页扫描件 130 秒）
    "poll_s": 2.0,        # 隔几秒问一次
    "max_mb": 200,        # 一份最大交多少 MB（它收文档到 1 GB；再大也不该在一次转换里交）
}
#: 按了停止（同 `ai_convert._STOPPED` 那句）
STOPPED = "已停下来了，这一次没有出文件。"

_BLOCKED = ""

#: 同一份字节这次运行里只交一次（2026-11-08）：「跑两遍比一比」的两遍、填表没成又重来时都会再抄一次字，
#: 同一份文件交两次就是花两次钱、阿里那边多留一份记录。只记读成了的、只在内存里（不落盘）、最多几份
_MEMO: OrderedDict = OrderedDict()
_MEMO_MAX = 8
_MEMO_LOCK = threading.Lock()


def forget() -> None:
    """清掉记下的读成了的那几份（测试用；运行中没人调）。"""
    with _MEMO_LOCK:
        _MEMO.clear()


def _remembered(key: str) -> ParseText | None:
    with _MEMO_LOCK:
        got = _MEMO.get(key)
        if got is None:
            return None
        _MEMO.move_to_end(key)
        return copy.copy(got)


def _remember(key: str, got: ParseText) -> None:
    if not got.ok:
        return
    with _MEMO_LOCK:
        _MEMO[key] = copy.copy(got)
        _MEMO.move_to_end(key)
        while len(_MEMO) > _MEMO_MAX:
            _MEMO.popitem(last=False)


def block_network(reason: str) -> None:
    """本进程不许再交文档解析服务（测试、自检、截图）。"""
    global _BLOCKED
    _BLOCKED = str(reason or "").strip() or "这里不交文档解析服务。"


def unblock_network() -> None:
    global _BLOCKED
    _BLOCKED = ""


def network_blocked() -> str:
    """断网的原因；没断返回空串。"""
    return _BLOCKED


@dataclass
class ParseText:
    """它读出来的字。`transient`：没成是一时的（网断了、它忙、欠费、按了停止）——收件箱据此不记进公司共享的读后记录。"""

    text: str = ""
    pages: int = 0
    ok: bool = False
    note: str = ""
    transient: bool = False
    seconds: float = 0.0
    #: 只认出是图、没交回字的那几页（从 1 数，`picture_only_pages`）：图纸页、照片页它只交一张图的链接，
    #: 图上的字不在 `text` 里（2026-11-08 真跑 25 页外协订单：后 16 页加工图全是这样）
    picture_pages: tuple = ()


def settings() -> dict:
    """`config/formats.yaml` 的 `parsex` 段盖在 `DEFAULTS` 上（写坏的格照缺省）。"""
    out = dict(DEFAULTS)
    try:
        from bll.config import load_formats_config

        got = (load_formats_config() or {}).get("parsex") or {}
    except Exception:  # noqa: BLE001 - 配置读不了就用缺省
        got = {}
    if not isinstance(got, dict):
        return out
    for key, default in DEFAULTS.items():
        if key not in got:
            continue
        value = got[key]
        if isinstance(default, bool):
            out[key] = _flag(value, default)
            continue
        try:
            out[key] = type(default)(value)
        except (TypeError, ValueError):
            continue
    out["max_wait_s"] = min(max(float(out["max_wait_s"]), 10.0), 3600.0)
    out["poll_s"] = min(max(float(out["poll_s"]), 0.5), 30.0)
    out["max_mb"] = min(max(float(out["max_mb"]), 1.0), 1000.0)
    return out


def _flag(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in ("false", "no", "off", "0", "关", "否", "不"):
        return False
    if text in ("true", "yes", "on", "1", "开", "是"):
        return True
    return default


def max_bytes() -> int:
    """一份最大交多少字节（`parsex.max_mb`）。"""
    return int(float(settings()["max_mb"]) * 1024 * 1024)


def company_allows() -> tuple[bool, str]:
    """本厂资料（`company.yaml` 的 `data_flows.parsex`，按公司下发）准不准交。没写 = 准（2026-11-08 锦绣前程同意了）；
    在意数据外流的公司在它那份里写 false。读不出本厂资料也当准（同本机缺省）——要关就写明。"""
    try:
        from bll.company import profile

        flows = (profile() or {}).get("data_flows") or {}
    except Exception:  # noqa: BLE001 - 读不出就照缺省
        return True, ""
    if isinstance(flows, dict) and "parsex" in flows and not _flag(flows.get("parsex"), True):
        return False, "本厂资料里关掉了文档解析服务"
    return True, ""


def available(cfg: dict | None = None) -> tuple[bool, str]:
    """现在能不能交（只看配置，不联网）。不能交回 (False, 原因)——原因只进日志。"""
    if _BLOCKED:
        return False, _BLOCKED
    if not settings()["enabled"]:
        return False, "本机关掉了文档解析服务"
    ok, why = company_allows()
    if not ok:
        return False, why
    try:
        if cfg is None:
            from bll.ai.llm_client import load_llm_config

            cfg = load_llm_config() or {}
    except Exception:  # noqa: BLE001 - 模型配置读不出就是不能交
        return False, "模型配置读不出来"
    if cfg.get("mock"):
        return False, "演示模式不联网"
    text = cfg.get("text") or {}
    if (urlsplit(str(text.get("base_url") or "")).hostname or "").lower() != _HOST:
        return False, "这台机器配的模型服务没有文档解析服务"
    key = str(text.get("api_key") or "").strip()
    if not key or key.upper().startswith("TODO"):
        return False, "没有模型服务的密钥"
    return True, ""


# ---------------------------------------------------------------- 交出去

def transcribe_images(images: list[bytes], *, should_stop=None, cfg: dict | None = None, why: str = "",
                      transport=None) -> ParseText:
    """几张图（扫描页渲出来的、照片、Word 里贴的）拼成一份 PDF 交过去，一页一张，交回按页的字。
    「交没交过」按这几张图本身认（拼出来的 PDF 里带着拼的时刻，每次都不一样）。"""
    digest = hashlib.sha256()
    for data in images or []:
        digest.update(hashlib.sha256(bytes(data)).digest())
    memo_key = "images:" + digest.hexdigest()
    if available(cfg)[0]:
        got = _remembered(memo_key)
        if got is not None:
            print(f"[parsex] 这几张图这次运行里读过了，用上一次的（{got.pages} 页）", file=sys.stderr, flush=True)
            return got
    try:
        from PIL import Image, ImageOps

        frames = []
        for data in images or []:
            with Image.open(io.BytesIO(data)) as im:
                frames.append(ImageOps.exif_transpose(im).convert("RGB"))
        if not frames:
            return ParseText(note="没有图可交")
        buf = io.BytesIO()
        frames[0].save(buf, format="PDF", save_all=True, append_images=frames[1:], resolution=150)
    except Exception as exc:  # noqa: BLE001 - 拼不成就不交（细节进日志）
        print(f"[parsex] 图拼不成 PDF: {exc!r}", file=sys.stderr, flush=True)
        return ParseText(note="图拼不成一份文件")
    return transcribe("图片.pdf", buf.getvalue(), should_stop=should_stop, cfg=cfg, why=why, transport=transport,
                      memo_key=memo_key)


def transcribe(name: str, data: bytes, *, should_stop=None, cfg: dict | None = None, why: str = "",
               transport=None, memo_key: str = "") -> ParseText:
    """把一份文件交给文档解析服务抄成字。永不抛；没成在 `note` 里说清（只进日志与回执，界面照旧说千问那边的原因）。
    `why`：为什么要它兜底（进日志与用量记录）。`transport`：测试注 `httpx.MockTransport`。
    同一份字节这次运行里读成过就不再交（`_MEMO`）；`memo_key` 给了就按它认（`transcribe_images` 用），不给按字节的指纹。"""
    ok, said = available(cfg)
    if not ok:
        return ParseText(note=said)
    if not data:
        return ParseText(note="文件是空的")
    if len(data) > max_bytes():
        return ParseText(note="文件超过了交给文档解析服务的上限")
    key = memo_key or ("bytes:" + hashlib.sha256(bytes(data)).hexdigest())
    seen = _remembered(key)
    if seen is not None:
        print(f"[parsex] {name} 这次运行里读过了，用上一次的（{seen.pages} 页）", file=sys.stderr, flush=True)
        return seen
    got = _transcribe(name, data, should_stop=should_stop, cfg=cfg, why=why, transport=transport)
    _remember(key, got)
    return got


def _transcribe(name: str, data: bytes, *, should_stop, cfg: dict | None, why: str, transport) -> ParseText:
    """真交出去那一趟（`transcribe` 已经判过能交、没读过）。"""
    if should_stop is not None and should_stop():
        return ParseText(note=STOPPED, transient=True)      # 已经按了停止就不传上去（传上去就是在阿里那边多一份）
    if cfg is None:
        from bll.ai.llm_client import load_llm_config

        cfg = load_llm_config() or {}
    import httpx

    text_cfg = cfg.get("text") or {}
    # 主机 `available` 已经核过是 `_HOST`；一律走 https（手改成 http 的配置也不把 key 明文发出去）
    origin = f"https://{_HOST}"
    key = str(text_cfg.get("api_key") or "").strip()
    opts = settings()
    started = time.monotonic()
    file_id = ""
    client = httpx.Client(timeout=60, trust_env=False, follow_redirects=False, transport=transport)
    try:
        file_id, err, transient = _upload(client, origin, key, name, data)
        if err:
            return _done(ParseText(note=err, transient=transient), started, name, why)
        biz, err, transient = _submit(client, origin, key, file_id, name)
        if err:
            return _done(ParseText(note=err, transient=transient), started, name, why)
        layouts, err, transient = _poll(client, origin, key, biz, opts, should_stop)
        if err:
            return _done(ParseText(note=err, transient=transient), started, name, why)
        text, pages = layouts_text(layouts)
        if not text.strip():
            return _done(ParseText(note="文档解析服务没读出字", pages=pages), started, name, why)
        return _done(ParseText(text=text, pages=pages, ok=True, picture_pages=picture_only_pages(layouts)),
                     started, name, why)
    except Exception as exc:  # noqa: BLE001 - 各种网络 / 回包的意外都归这一句，细节进日志
        print(f"[parsex] {name}: {exc!r}", file=sys.stderr, flush=True)
        return _done(ParseText(note="文档解析服务这一次没读成", transient=True), started, name, why)
    finally:
        if file_id:
            try:
                client.delete(f"{origin}/compatible-mode/v1/files/{file_id}",
                              headers={"Authorization": f"Bearer {key}"}, timeout=20)
            except Exception as exc:  # noqa: BLE001 - 删不掉也不拦（它那边自己会过期）
                print(f"[parsex] 上传的那份没删掉: {exc!r}", file=sys.stderr, flush=True)
        client.close()


def _done(got: ParseText, started: float, name: str, why: str) -> ParseText:
    """记日志与用量（只记名字、页数、秒数与原因，不记内容），交回。"""
    got.seconds = round(time.monotonic() - started, 1)
    state = f"{got.pages} 页" if got.ok else f"没成：{got.note}"
    print(f"[parsex] {name} {state}，{got.seconds} 秒" + (f"（兜底：{why}）" if why else ""),
          file=sys.stderr, flush=True)
    if got.note == STOPPED:
        return got
    try:
        from bll.ai import llm_client

        # 沙箱真跑逐次记账（2026-11-15，`llm_client` 的用量回调；生产里没人接）
        llm_client.report_usage(kind="parsex", model="parsex", seconds=got.seconds,
                                usage={"pages": got.pages} if got.ok else {}, finish="stop" if got.ok else "error")
    except Exception as exc:  # noqa: BLE001 - 记账不能拦住读文件
        print(f"[parsex] 用量回调: {exc!r}", file=sys.stderr, flush=True)
    try:
        from bll.ai import usage_log

        usage_log.record(session_id=0, round_no=0, model="parsex", profile="parsex", usage={},
                         system_chars=0, tools_sent=0, tool_chars=0, groups=[], called=["parsex"],
                         finish=(f"{got.pages} 页" if got.ok else "没成") + (f"；{why}" if why else ""))
    except Exception as exc:  # noqa: BLE001 - 记账不能拦住读文件
        print(f"[usage_log] {exc!r}", file=sys.stderr, flush=True)
    return got


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "X-DashScope-OssResourceResolve": "enable"}


def _fail_of(resp) -> tuple[str, bool]:
    """一个没成的回应 → (原因, 是不是一时的)。401 / 403 多半是这把 key 没开通这个服务（开通了才会好，不算一时的）；
    429 / 5xx / 欠费 / 配额用完算一时的。"""
    code = message = ""
    try:
        body = resp.json()
        if isinstance(body, dict):
            code = str(body.get("code") or (body.get("error") or {}).get("code") or "")
            message = str(body.get("message") or (body.get("error") or {}).get("message") or "")
    except Exception:  # noqa: BLE001 - 回包不是 JSON
        pass
    print(f"[parsex] HTTP {resp.status_code} {code} {message[:200]}", file=sys.stderr, flush=True)
    if code in ("AccountOverdue", "ServiceQuotaExhausted") or resp.status_code in (429,) or resp.status_code >= 500:
        return "文档解析服务这一次没读成", True
    if resp.status_code in (401, 403):
        return "文档解析服务不收这把密钥（可能没开通）", False
    return "文档解析服务不收这份文件", False


def _upload(client, origin: str, key: str, name: str, data: bytes) -> tuple[str, str, bool]:
    resp = client.post(f"{origin}/compatible-mode/v1/files",
                       headers={"Authorization": f"Bearer {key}", "X-DashScope-Inner-Include-Url": "true"},
                       data={"purpose": "data"}, files={"file": (name or "file", data)}, timeout=300)
    if resp.status_code != 200:
        err, transient = _fail_of(resp)
        return "", err, transient
    body = resp.json()
    file_id = str((body or {}).get("id") or "") if isinstance(body, dict) else ""
    if not file_id:
        return "", "文档解析服务没收下这份文件", True
    return file_id, "", False


def _submit(client, origin: str, key: str, file_id: str, name: str) -> tuple[str, str, bool]:
    payload = {
        "file_url": f"oss://bailian/{file_id}",
        "file_name": name or "file",
        "processing": {"doc_processing_config": {"layout_position": False, "image_caption": False,
                                                 "head_foot": True}},
        "output": {"output_file_format": ["markdown"], "layout_table_format": "html"},
    }
    resp = client.post(f"{origin}{API_PATH}/parse/submit", headers=_headers(key), json=payload)
    if resp.status_code != 200:
        err, transient = _fail_of(resp)
        return "", err, transient
    body = resp.json()
    biz = str(((body or {}).get("data") or {}).get("biz_id") or "") if isinstance(body, dict) else ""
    if not biz:
        err, transient = _fail_of(resp)
        return "", err, transient
    return biz, "", False


def _poll(client, origin: str, key: str, biz: str, opts: dict, should_stop) -> tuple[list, str, bool]:
    """轮询到成或败，交回全部版面块（一次 100 块地翻）。"""
    deadline = time.monotonic() + float(opts["max_wait_s"])
    layouts: list = []
    step = 0
    while True:
        if should_stop is not None and should_stop():
            return [], STOPPED, True
        if time.monotonic() > deadline:
            return [], "文档解析服务等了太久没读完", True
        resp = client.post(f"{origin}{API_PATH}/parse/result", headers=_headers(key),
                           json={"biz_id": biz, "step_start": step, "step_size": 100})
        if resp.status_code == 409:
            _nap(float(opts["poll_s"]), should_stop)
            continue
        if resp.status_code != 200:
            err, transient = _fail_of(resp)
            return [], err, transient
        body = resp.json() if resp.content else {}
        data = (body or {}).get("data") or {}
        if str((body or {}).get("code") or "") == "ResultNotReady":
            _nap(float(opts["poll_s"]), should_stop)
            continue
        status = str(data.get("status") or "").lower()
        if status == "failed":
            print(f"[parsex] 任务失败：{str(body)[:300]}", file=sys.stderr, flush=True)
            return [], "文档解析服务没读成这份文件", False
        if status == "success":
            got = list(data.get("layouts") or [])
            layouts.extend(got)
            if len(got) >= 100:
                step += len(got)
                continue
            return layouts, "", False
        _nap(float(opts["poll_s"]), should_stop)


def _nap(seconds: float, should_stop) -> None:
    """等一会儿，每 0.2 秒看一眼停止。"""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if should_stop is not None and should_stop():
            return
        time.sleep(0.2)


# ---------------------------------------------------------------- 拼成字（纯函数，测试直接调）

#: 不是字的版面块：图、印章（它们的 markdownContent 是一张图的链接）
_PICTURE_TYPES = {"figure", "stamp", "image", "picture"}
_IMAGE_LINK_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_DOLLAR_RE = re.compile(r"\$([^$\n]{1,200})\$")


def layouts_text(layouts: list) -> tuple[str, int]:
    """版面块 → (和千问抄字一样样子的全文, 几页)。几页时每页开头一行「【第 N 页】」（N 照原件页码）；
    表格一行一行、格之间用「|」，合并格的字只写在第一格（`html_table_rows`）；图与印章不写；
    它偶尔漏出来的内部 JSON（`rotate_rect` 那种）、标题记号、引用记号、公式的 `$` 都去掉。"""
    by_page: dict[int, list[str]] = {}
    for lay in layouts or []:
        if not isinstance(lay, dict):
            continue
        kind = str(lay.get("type") or "").lower()
        if kind in _PICTURE_TYPES:
            continue
        page = _page_of(lay)
        body = str(lay.get("markdownContent") or "")
        if kind == "table" or "<table" in body:
            html = str(lay.get("llmResult") or "") if "<table" in str(lay.get("llmResult") or "") else body
            lines = html_table_rows(html) if "<table" in html else _clean_lines(body or str(lay.get("text") or ""))
        else:
            lines = _clean_lines(body or str(lay.get("text") or ""))
        if lines:
            by_page.setdefault(page, []).extend(lines)
    pages = sorted(by_page)
    if len(pages) <= 1:
        return ("\n".join(by_page[pages[0]]) if pages else ""), len(pages)
    chunks = [f"【第 {p + 1} 页】\n" + "\n".join(by_page[p]) for p in pages]
    return "\n".join(chunks), len(pages)


def _page_of(lay: dict) -> int:
    page = lay.get("pageNum")
    if isinstance(page, list):
        page = page[0] if page else 0
    try:
        return int(page or 0)
    except (TypeError, ValueError):
        return 0


def picture_only_pages(layouts: list) -> tuple:
    """只认出是图（图、印章、页眉页脚的图）、一个字都没交回的那几页，从 1 数。图纸页、照片页它是这样交的：
    整页一张图的链接，图上的字不在正文里——调用方据此照实说「这几页上的字没有进来」，别当成整份都读全了。"""
    with_text: set[int] = set()
    pictured: set[int] = set()
    for lay in layouts or []:
        if not isinstance(lay, dict):
            continue
        page = _page_of(lay)
        kind = str(lay.get("type") or "").lower()
        if kind in _PICTURE_TYPES or kind.endswith("image"):
            pictured.add(page)
            continue
        if kind.startswith(("head", "foot")):
            continue                     # 页眉页脚（页码「1/4」那种）不算这一页交回了字
        if layouts_text([lay])[0].strip():
            with_text.add(page)
    return tuple(p + 1 for p in sorted(pictured - with_text))


def _clean_lines(body: str) -> list[str]:
    body = _IMAGE_LINK_RE.sub("", body)
    body = _DOLLAR_RE.sub(lambda m: m.group(1).replace("\\times", "×").replace("\\cdot", "·").strip(), body)
    out: list[str] = []
    for raw in body.splitlines():
        line = raw.strip()
        if not line or "rotate_rect" in line or line in ("json [", "json", "[", "]", "```", "```json"):
            continue
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^>\s*", "", line)
        line = line.strip()
        if line:
            out.append(line)
    return out


class _TableParser(HTMLParser):
    """`<table><tr><td colspan=N rowspan=M>…` → 一行一行的格（合并格只记在第一格，被它盖住的格记空）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._span = (1, 1)
        self._carry: dict[int, int] = {}      # 列 → 还要往下盖几行（rowspan）

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            a = dict(attrs)
            try:
                self._span = (max(1, int(a.get("colspan") or 1)), max(1, int(a.get("rowspan") or 1)))
            except ValueError:
                self._span = (1, 1)
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._skip_carried()
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            cols, rows = self._span
            start = len(self._row)
            self._row.append(text)
            self._row.extend([""] * (cols - 1))
            if rows > 1:
                for c in range(start, start + cols):
                    self._carry[c] = rows - 1
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self._skip_carried()
            self.rows.append(self._row)
            self._row = None

    def _skip_carried(self) -> None:
        """上面几行的 rowspan 盖到这一行的格：先占上空格。"""
        while self._row is not None and self._carry.get(len(self._row), 0) > 0:
            self._carry[len(self._row)] -= 1
            self._row.append("")

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def html_table_rows(html: str, *, keep_width: bool = False) -> list[str]:
    """一张 HTML 表 → 一行一行（格之间「|」，行尾空格去掉，全空的行不要）。`keep_width`：行尾空格留着、每行一样宽
    （千问抄字那一路，`ai_convert._tables_as_rows`：备注一格跨几行时下面那几行只剩序号，去掉行尾空格就成了不带竖线的一行、
    把表切断，2026-12-16 订单组1 员工那张）。"""
    parser = _TableParser()
    try:
        parser.feed(str(html or ""))
        parser.close()
    except Exception as exc:  # noqa: BLE001 - 解不了就当没有这张表（细节进日志）
        print(f"[parsex] 表格解不开: {exc!r}", file=sys.stderr, flush=True)
        return []
    out: list[str] = []
    width = max((len(r) for r in parser.rows), default=0)
    for row in parser.rows:
        cells = list(row)
        if keep_width:
            cells += [""] * (width - len(cells))
        else:
            while cells and not cells[-1]:
                cells.pop()
        if any(c for c in cells):
            out.append("|".join(cells))
    return out
