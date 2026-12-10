# -*- coding: utf-8 -*-
"""把电脑上的一段录音传到明言大脑：建场 → 上传 → 提交生成复盘，失败时把空记录收拾好（2026-09-27 第二轮 S7 / P8b）。

跑在 `BrainTask` 的线程里（不碰任何控件），顺序与手机端「导入录音」一致
（`mobile_app/lib/pages/meeting_live.dart`：create → upload seq 0 → finish）：

1. **先在本机预检，零请求**（`precheck_reason`）：文件在不在 → 是不是 0 字节 → 超没超上限
   （`upload.max_bytes`，十进制字节，文案走 `present.size_text`；**恰好等于上限的放行**，与服务器
   `written > limit` 才拒同一条边界）→ 文件头认不认得出（`audio_sniff`，与服务器同一条判据）。
   任一不过直接说原因，服务器上什么都不留；
2. `create_meeting(mode="imported", segment_kind=…)` 建一场（服务器缺 mode 会按现场实时录音建）；
   建之前已经按了停（或正在退出）就不建，一次请求都不发。建场那一步没拿到回话、而请求可能已经到了
   （`BrainError.maybe_sent`：读超时、连接被重置……；连接都没连上的不算）→ 补一句
   「服务器可能已经建了一场空的记录」（第二轮 S7 复核 #29：原先只看 kind 是不是 timeout）；
3. `on_created(mid)`：告诉页面「这一场正在上传」——**在线程里调，调用方只许发信号**；
4. `upload_audio(mid, 文件, chunk_seq=0)`：整份只发 seq 0（同 seq 重传是原子覆盖，重试安全）；
5. **上传成了、提交之前再看一次「停不停」**（第二轮 S7 复核 #6 / #7 / #31 / #32）：读文件那一层最后一次
   看停不停是在最后一块读完的时候，之后请求体还在往外发、服务器（nginx 整份收完才转给后端）还在存盘，
   进度早已是「N MB / N MB」——人最容易在这时按停或退出。原先这里直接提交，于是「已停止」的上传照样
   转写、生成复盘，退出提示说的「这次上传作废；下次打开重新上传」照做就传出第二份。现在照「停」的意思
   作废：删掉那一场（连同刚传上去的录音）、不提交，按 cancelled 报；
6. `finish_meeting(mid)`：交给服务器转写、生成复盘；轮询是页面的事。**这一次请求发出去之后就打断不了了**
   ——停 / 退出落在这一下里，会照常提交（窗口是一次普通请求的长度）。

失败怎么收拾（别改成「失败就删」）
----------------------------------
- **人按了停**（kind 仍是 `cancelled`）：不重读，直接删那一场。收拾结果那句按「录音到没到服务器」分三种说
  （`_delete_record` 的 `audio`）：
  - `empty`：停的时候请求体还没读完，服务器收不成一段录音 → 「删掉了那场空的记录」（`CLEANED_DELETED`）；
  - `maybe`：读文件那一层已经整份交出去（`maybe_sent`，在等服务器回话时被守望线程打断）→ 进度走满了，
    但**服务器收没收全说不准**（`CLEANED_DELETED_MAYBE` / `CLEANED_LEFT_MAYBE`）。交出去只是进了本机
    的发送缓冲，最后几百 KB 还卡在路上时进度早已是「N MB / N MB」，人正是这时觉得卡住了去按停
    （2026-09-27 第二轮 S7 复核二 #101，本机实测：服务器只收到 16515349 / 16777493 字节，原先照样说
    「录音已经传完了」）；
  - `arrived`：确实知道到了——`upload_audio` 回了 ok（第 5 步），或重读看见 `has_audio`（下面那一路）
    → 「停的时候录音已经传完了」（`CLEANED_DELETED_SENT` / `CLEANED_LEFT_SENT`）。
  后两种那一场都不是空的，话里不说「空的」；
- **别的错**：先重读一次这场看 `has_audio`——超时发生在请求体已经发完之后时，服务器其实已经收下了录音，
  照「失败就删」会把一段好好的录音删掉：
  - `has_audio` 为真 → 不删，改为直接提交生成复盘，成了照样返回编号（进度里说一句 `KEPT_AUDIO_ARRIVED`）；
    重读这几秒里人按了停 / 退出 → 照第 5 步作废；
  - `has_audio` 不为真 → 删空记录。服务器那句是「这场录音已超过 N 小时，已自动停止；请结束这场并生成复盘」
    （它从建场那一刻计时，上传本身花了太久就撞上）→ 换成桌面这边的那句 `UPLOAD_OVERRAN_MSG`：
    原话让人去结束一场我们接着就删掉了的记录，自相矛盾，也没说真正的毛病是上传太慢（复核 #28）；
  - **重读本身失败**（网还抖着、账号服务 502……）→ **不删**、留着并说不确定（`UNSURE_TAIL`，`unsure=True`）：
    这正是重读要分辨的那种情况，照「读不出当没有」删下去，服务器的 DELETE 会把也许已经到了的录音
    一起清掉，还说那是「空的」（复核 #27）；
  - 重读说这场**已经不在了**（404：手机上、另一台电脑上删掉了）→ 不再发删除，说「已经不在了」；
- **上传成了、提交生成复盘失败** → 不删（录音已经在服务器上），说清录音在哪一场（记录 #N）；提交那一下没拿到回话、
  而请求可能已经到了（`maybe_sent`）→ 也许已经在转写，只说「服务器可能已经收到了」（`FINISH_UNSURE_TAIL`）；
- **录音已经在服务器上（kept）、或者到没到说不准（unsure）时，原来那句里通用的「请稍后重试」「请检查网络后重试」摘掉**
  （`_no_retry`，2026-09-27 第二轮 S7 复核 fresh-eyes）：照它把文件再传一遍，服务器上就是两场同样的录音、转写与复盘
  各跑两遍，头一场还留在那儿。后面那句收拾结果只说录音在哪一场、到没到（2026-09-28 铁律 12：不再接「打开记录 #N 点「生成复盘」」这类下一步）；
- **删的时候服务器说这场已经不在了**（404）→ 算删掉了（`deleted`），说「已经不在了（可能已在别处删掉）」
  ——原先说成「服务器上留了一场空的记录 #N」，人去会话记录里找不到（复核 #30）。
- **`upload_audio` 漏出不是 BrainError 的异常**（库里没翻译的）→ 类名只进日志，按认不出的回应走上面
  那三路收拾——原先它直接冒到任务那一层，重读与删除都没跑，服务器上留一场空记录没人提（复核 #3）。
删没删成都要说清：`UploadFailed` 的 message 是「原来那句 + 一格空格 + 收拾结果那句」，
`cleanup` 记着 none（还没建场）/ deleted（删掉了，或服务器上已经没有这一场）/
left（留在服务器上：删没成，或重读不出、不敢删）/ kept（录音在、没删）；`unsure` 记着「录音到没到服务器说不准」
（重读不出那一路），`maybe_sent` 照原来那个错带过来——页面按这三样挑那句话的开头，录音其实在服务器上、
或者说不准的，不说「录音没传成」。

退出程序时正在上传：`brain_tasks.wait_all` 请求中断 → 客户端的守望线程约一秒内关掉连接（网络卡住、
在等回话时也一样），或读下一块时发现 → 同一个 job 里接着删那一场（DELETE 读最多等 `CLEANUP_TIMEOUT_S`
秒，连不上时另加连接那 `timeout.connect_s` 秒）——合起来十几秒。这是「写请求不打断」那条的有意例外：
一段上传可能要几分钟，而半截的上传服务器本来就不收。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional, Tuple

from bll.brain.audio_sniff import SNIFF_BYTES, UNKNOWN_FORMAT_MSG, sniff_container
from bll.brain.errors import CANCELLED_MSG, FILE_READ_MSG, BrainError, bad_response

#: 收拾那一场（重读 has_audio、删掉它）读最多等几秒（连接那一段另按 `timeout.connect_s`）：
#: 退出时也走这一步，不能让人干等
CLEANUP_TIMEOUT_S = 10

FILE_MISSING_MSG = "找不到这个录音文件（可能已被移动或删除）。"
FILE_EMPTY_MSG = "这个录音文件是空的（0 字节）。"

#: 收拾结果那一句（接在原来那句后面）
CLEANED_DELETED = "已把服务器上那场空的记录删掉。"
CLEANED_LEFT = "服务器上留了一场空的记录 #{mid}。"
#: 停 / 退出时录音确实已经到了服务器（`upload_audio` 回了 ok，或重读看见 has_audio）：那场记录不是空的
CLEANED_DELETED_SENT = "停的时候录音已经传完了，没有提交生成复盘，已把服务器上那场记录删掉。"
CLEANED_LEFT_SENT = ("停的时候录音已经传完了，没有提交生成复盘；服务器上那场记录 #{mid} 没删成。")
#: 停 / 退出时读文件那一层已经整份交出去、在等服务器回话（`maybe_sent`）：进度走满了，可交出去只是进了
#: 本机的发送缓冲，服务器收没收全说不准——既不说「空的」，也不说「传完了」（复核二 #101）
CLEANED_DELETED_MAYBE = ("停的时候进度已经走满，但服务器收没收全说不准；没有提交生成复盘，"
                         "已把服务器上那场记录删掉。")
CLEANED_LEFT_MAYBE = ("停的时候进度已经走满，但服务器收没收全说不准；没有提交生成复盘，"
                      "服务器上那场记录 #{mid} 没删成。")
#: 删的时候 / 重读时服务器说这场已经没有了（手机上、另一台电脑上删掉了）
CLEANED_GONE = "服务器上那场记录已经不在了（可能已在别处删掉）。"
#: 上传失败后重读那一场也没成：录音到没到说不准，不删（删了会把也许已经到了的录音一起清掉）
UNSURE_TAIL = "没能确认录音到没到服务器，所以没有删（记录 #{mid}）。"
KEPT_AUDIO_ARRIVED = "录音其实已经到了服务器（记录 #{mid}），没有删，已改为直接提交生成复盘。"
FINISH_FAILED_TAIL = "录音已经传到服务器上了、没有删（记录 #{mid}）。"
#: 提交那一下没拿到回话、而请求可能已经到了（`maybe_sent`：读超时、连接被重置）：也许已经在转写，「生成复盘」那颗键
#: 这时不在——只说「可能已经收到了」（2026-09-28 铁律 12：不再叫人刷新、点键）
FINISH_UNSURE_TAIL = "录音已经传到服务器上了、没有删；提交生成复盘那一下服务器可能已经收到了（记录 #{mid}）。"
#: 建场那一步没拿到回话、而请求可能已经到了：服务器可能已经建好了一场，不知道编号，只能照实说
CREATE_UNSURE_TAIL = "服务器可能已经建了一场「录音中」的空记录。"
#: 服务器的时长闸门从建场那一刻计时：上传本身花得太久（弱网传大文件）就被当成录音超时拒收。
#: {limit} 是「（N 小时）」或空串（服务器原话里认不出小时数就不写，不编数）
UPLOAD_OVERRAN_MSG = "上传花的时间超过了服务器单场录音的时限{limit}，服务器没收下这段录音。"
_HOURS_RE = re.compile(r"超过 ?([0-9]+(?:\.[0-9]+)?) ?小时")
#: 原来那句末尾通用的「请稍后重试」一类（`errors` 里 TIMEOUT / offline / server / CONFLICT / INVALID / FALLBACK 那几种写法）
_RETRY_RE = re.compile(r"[，,；;。]?\s*请(?:稍后|检查网络后|刷新后)?(?:重试|再试)"
                       r"(?:[；;，,]\s*反复出现请联系管理员)?[。.]?\s*$")

#: 重读时服务器说这一场已经不在了（404）
_GONE: Any = object()

#: 按了停时录音到没到服务器（`_delete_record` 的 `audio`，见文件头）：
#: 没读完 / 整份交出去了但说不准 / 确实到了
AUDIO_EMPTY = "empty"
AUDIO_MAYBE = "maybe"
AUDIO_ARRIVED = "arrived"
#: 每种情况下那句收拾结果：(删掉了, 没删成)
_CLEANED_BY_AUDIO = {
    AUDIO_EMPTY: (CLEANED_DELETED, CLEANED_LEFT),
    AUDIO_MAYBE: (CLEANED_DELETED_MAYBE, CLEANED_LEFT_MAYBE),
    AUDIO_ARRIVED: (CLEANED_DELETED_SENT, CLEANED_LEFT_SENT),
}


def _log(msg: str) -> None:
    print(f"[brain.upload] {msg}", file=sys.stderr, flush=True)


def too_large_msg(size: int, max_bytes: int) -> str:
    """超限那句话：大小走 `size_text`（1000 进位，与服务器说的「200 MB」同一种算法）。

    只超了一点点、两个数按 MB 写出来一模一样时改写字节数——「有 200 MB，超过上限 200 MB」是一句怪话。
    """
    from bll.brain.present import size_text

    have, cap = size_text(size), size_text(max_bytes)
    if have == cap:
        have, cap = f"{int(size)} 字节", f"{int(max_bytes)} 字节"
    return f"这个录音文件有 {have}，超过单次上传上限 {cap}。"


class UploadFailed(BrainError):
    """上传这一趟没成，而且服务器上那场怎么收拾的已经写进了 message。

    kind / status / detail / maybe_sent 照原来那个错（页面照旧按 kind 摆「去登录」之类）；
    `meeting_id` 是建出来的那场（还没建就失败是 None）；`cleanup` 是 none / deleted / left / kept；
    `cleanup_note` 是接在后面的那句收拾结果（没有就是空串）；`unsure`：录音到没到服务器说不准（重读不出、没敢删）。
    """

    def __init__(self, kind: str, message: str, *, status: int = 0, detail: str = "",
                 meeting_id: Optional[int] = None, cleanup: str = "none",
                 cleanup_note: str = "", unsure: bool = False,
                 maybe_sent: Optional[bool] = None) -> None:
        super().__init__(kind, message, status=status, detail=detail, maybe_sent=maybe_sent)
        self.meeting_id = meeting_id
        self.cleanup = str(cleanup or "none")
        self.cleanup_note = str(cleanup_note or "")
        self.unsure = bool(unsure)

    @classmethod
    def wrap(cls, err: BrainError, tail: str, *, meeting_id: Optional[int], cleanup: str,
             lead: Optional[str] = None, unsure: bool = False) -> "UploadFailed":
        base = lead if lead is not None else err.message
        message = f"{base} {tail}" if tail else base
        return cls(err.kind, message, status=err.status, detail=err.detail,
                   meeting_id=meeting_id, cleanup=cleanup, cleanup_note=tail, unsure=unsure,
                   maybe_sent=getattr(err, "maybe_sent", None))


def _no_retry(message: str) -> str:
    """摘掉末尾通用的「请稍后重试」一类（见文件头：录音已经在服务器上、或者到没到说不准时，照它重传就是一段录音
    传两份）。摘过了补一个句号，好接后面那句；没有这半句的（服务器原话、要重新登录的那句）原样返回。"""
    text = str(message or "").strip()
    cut = _RETRY_RE.sub("", text).strip()
    if not cut or cut == text:
        return text
    return cut + "。"


def _finish_failed(err: BrainError, mid: int) -> UploadFailed:
    """录音已经在服务器上、提交生成复盘那一下没成：不删（kept）。通用的重试那半句摘掉；提交那一下可能已经到了
    （`maybe_sent`）就换成先刷新看状态的那句。"""
    tail = FINISH_UNSURE_TAIL if getattr(err, "maybe_sent", False) else FINISH_FAILED_TAIL
    return UploadFailed.wrap(err, tail.format(mid=mid), meeting_id=mid, cleanup="kept",
                             lead=_no_retry(err.message))


def precheck_reason(path: Any, *, max_bytes: Optional[int]) -> str:
    """本机预检，**一次请求都不发**。过了返回空串，没过返回那句中文原因。

    顺序：不存在 / 不是文件 → 读不了 → 0 字节 → 超限（恰好等于上限的放行）→ 文件头认不出。
    `max_bytes` 为 None 或不是正数时不比大小（调用方没给上限）。
    """
    if not str(path or "").strip():
        return FILE_MISSING_MSG
    p = Path(str(path))
    try:
        if not p.is_file():
            return FILE_MISSING_MSG
    except (OSError, ValueError):          # 3.8 的 is_file 遇到路径里夹着空字符会抛 ValueError
        return FILE_MISSING_MSG
    try:
        size = p.stat().st_size
    except OSError:
        return FILE_READ_MSG
    early = precheck_head(size, None, max_bytes=max_bytes)
    if early:
        return early
    try:
        with open(p, "rb") as fh:
            head = fh.read(SNIFF_BYTES)
    except OSError:
        return FILE_READ_MSG
    return precheck_head(size, head, max_bytes=max_bytes)


def precheck_head(size: int, head: Optional[bytes], *, max_bytes: Optional[int]) -> str:
    """预检的后半截（大小与文件头），`precheck_reason` 与网页版共用：网页版在浏览器把文件交上来之前先拿
    大小与开头 16 字节问一次，超限、认不出格式的不必先传一遍。顺序同 `precheck_reason`：0 字节 → 超限 → 文件头。
    `head` 为 None = 还没读文件头（只看大小）。"""
    if size <= 0:
        return FILE_EMPTY_MSG
    if isinstance(max_bytes, int) and not isinstance(max_bytes, bool) and 0 < max_bytes < size:
        return too_large_msg(size, max_bytes)
    if head is not None and sniff_container(head) is None:
        return UNKNOWN_FORMAT_MSG
    return ""


def _limit(client: Any, max_bytes: Optional[int]) -> Optional[int]:
    """上限：调用方给了用给的；没给用客户端那份配置；都没有就现读 brain.yaml。"""
    if max_bytes is not None:
        return max_bytes
    settings = getattr(client, "settings", None)
    value = getattr(settings, "upload_max_bytes", None)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    from bll.brain.settings import load_settings

    return load_settings().upload_max_bytes


def _id_of(created: Any) -> Optional[int]:
    """建场回来的那一场的编号（模型对象与 dict 都认；布尔不算）。"""
    value = created.get("id") if isinstance(created, dict) else getattr(created, "id", None)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _asked_to_stop(cancel: Optional[Callable[[], bool]]) -> bool:
    return cancel is not None and bool(cancel())


def _delete_record(client: Any, mid: int, *, audio: str = AUDIO_EMPTY) -> Tuple[str, str]:
    """删那一场（读最多等 `CLEANUP_TIMEOUT_S` 秒）→ (cleanup, 收拾结果那句)。删不掉不抛：原来那个错更要紧。

    `audio`：录音到没到服务器（`AUDIO_EMPTY` / `AUDIO_MAYBE` / `AUDIO_ARRIVED`，见文件头），
    决定说「空的记录」「服务器收没收全说不准」还是「录音已经传完了」；认不出的值按「说不准」说
    （宁可少说，不说成空的，也不说成到了）。服务器回 404（这场已经不在了）算删掉了，说 `CLEANED_GONE`。
    """
    deleted, left = _CLEANED_BY_AUDIO.get(audio, _CLEANED_BY_AUDIO[AUDIO_MAYBE])
    try:
        client.delete_meeting(mid, timeout=CLEANUP_TIMEOUT_S)
    except BrainError as exc:
        if exc.kind == "not_found":
            _log(f"删记录 #{mid} 时服务器说它已经不在了")
            return "deleted", CLEANED_GONE
        _log(f"删记录 #{mid} 没成：{exc.kind}")
        return "left", left.format(mid=mid)
    except Exception as exc:  # noqa: BLE001 - 收拾这一步失败不能盖掉原来那个错
        _log(f"删记录 #{mid} 没成：{type(exc).__name__}")
        return "left", left.format(mid=mid)
    return "deleted", deleted


def _reread(client: Any, mid: int) -> Any:
    """重读一次这场（读最多等 `CLEANUP_TIMEOUT_S` 秒）→ 全量；服务器说它已经不在了（404）→ `_GONE`；
    读不出 → None（调用方照「说不准」走，不删）。"""
    try:
        return client.get_meeting(mid, timeout=CLEANUP_TIMEOUT_S)
    except BrainError as exc:
        if exc.kind == "not_found":
            return _GONE
        _log(f"上传失败后重读记录 #{mid} 没成：{exc.kind}")
        return None
    except Exception as exc:  # noqa: BLE001 - 重读失败就按「说不准」走
        _log(f"上传失败后重读记录 #{mid} 没成：{type(exc).__name__}")
        return None


def _overran_lead(err: BrainError, fresh: Any) -> Optional[str]:
    """服务器的时长闸门拒收了这次上传（400 + 这场被它置成 stopped）→ 桌面这边那句；不是就 None。"""
    if err.status != 400 or str(getattr(fresh, "status", "") or "") != "stopped":
        return None
    m = _HOURS_RE.search(err.detail or err.message or "")
    return UPLOAD_OVERRAN_MSG.format(limit=f"（{m.group(1)} 小时）" if m else "")


def _void_sent(client: Any, mid: int) -> None:
    """录音确实已经到了服务器（上传回了 ok，或重读看见 has_audio）、而人要停（或正在退出）：
    删掉那一场、不提交，按 cancelled 抛。"""
    cleanup, tail = _delete_record(client, mid, audio=AUDIO_ARRIVED)
    raise UploadFailed.wrap(BrainError("cancelled", CANCELLED_MSG), tail, meeting_id=mid,
                            cleanup=cleanup, lead=CANCELLED_MSG) from None


def import_recording(client: Any, path: Any, *, segment_kind: str = "in_person",
                     cancel: Optional[Callable[[], bool]] = None,
                     progress: Optional[Callable[[str], None]] = None,
                     on_created: Optional[Callable[[int], None]] = None,
                     max_bytes: Optional[int] = None,
                     customer_id: Optional[int] = None) -> int:
    """传一段录音，成了返回新记录的编号。顺序与失败时的收拾见文件头。

    预检没过抛 `BrainError("invalid", 原因)`（零请求）；之后的失败一律抛 `UploadFailed`。
    """
    reason = precheck_reason(path, max_bytes=_limit(client, max_bytes))
    if reason:
        raise BrainError("invalid", reason)
    if _asked_to_stop(cancel):
        # 还没建场就按了停（或正在退出）：一次请求都不发，服务器上也就没有要收拾的
        raise UploadFailed("cancelled", CANCELLED_MSG, meeting_id=None, cleanup="none")
    try:
        created = client.create_meeting(mode="imported", segment_kind=segment_kind,
                                        customer_id=customer_id)
    except BrainError as err:
        tail = CREATE_UNSURE_TAIL if getattr(err, "maybe_sent", False) else ""
        raise UploadFailed.wrap(err, tail, meeting_id=None, cleanup="none") from None
    mid = _id_of(created)
    if mid is None:
        raise UploadFailed.wrap(bad_response("新建记录回的形状不对：没有 id"), "", meeting_id=None,
                                cleanup="none")
    if on_created is not None:
        try:
            on_created(mid)
        except Exception as exc:  # noqa: BLE001 - 通知页面失败不该让一场建好的记录没人收拾
            _log(f"通知页面「记录 #{mid} 在上传」没成：{type(exc).__name__}")
    try:
        client.upload_audio(mid, path, chunk_seq=0, cancel=cancel, progress=progress)
    except BrainError as err:
        return _after_failed_upload(client, mid, err, progress, cancel)
    except Exception as exc:  # noqa: BLE001 - 库里漏出来的异常也要把那一场收拾好（文件头）
        _log(f"上传记录 #{mid} 的录音时漏出一个没翻译的异常：{type(exc).__name__}")
        err = (BrainError("cancelled", CANCELLED_MSG) if _asked_to_stop(cancel)
               else bad_response("上传录音时漏出一个没翻译的异常"))
        return _after_failed_upload(client, mid, err, progress, cancel)
    if _asked_to_stop(cancel):
        # 停 / 退出落在最后一块读完之后：录音已经整份到了服务器，照「停」的意思作废，不提交生成复盘
        _log(f"记录 #{mid} 的录音传完时人已经要停了：删掉、不提交")
        _void_sent(client, mid)
    try:
        client.finish_meeting(mid)
    except BrainError as err:
        raise _finish_failed(err, mid) from None
    return mid


def _after_failed_upload(client: Any, mid: int, err: BrainError,
                         progress: Optional[Callable[[str], None]],
                         cancel: Optional[Callable[[], bool]] = None) -> int:
    """上传那一步失败之后的收拾（见文件头）。录音其实到了就改为提交生成复盘并返回编号，其余一律抛。"""
    if err.kind == "cancelled":
        # 守望线程打断时读文件那一层已经整份交出去（maybe_sent）只说明进了本机的发送缓冲，
        # 不说明服务器收全了——说「说不准」，不说「传完了」（复核二 #101）
        audio = AUDIO_MAYBE if getattr(err, "maybe_sent", False) else AUDIO_EMPTY
        cleanup, tail = _delete_record(client, mid, audio=audio)
        raise UploadFailed.wrap(err, tail, meeting_id=mid, cleanup=cleanup,
                                lead=CANCELLED_MSG) from None
    fresh = _reread(client, mid)
    if fresh is _GONE:
        raise UploadFailed.wrap(err, CLEANED_GONE, meeting_id=mid, cleanup="deleted") from None
    if fresh is None:
        raise UploadFailed.wrap(err, UNSURE_TAIL.format(mid=mid), meeting_id=mid, cleanup="left",
                                lead=_no_retry(err.message), unsure=True) from None
    if getattr(fresh, "has_audio", False) is True:
        if _asked_to_stop(cancel):
            _log(f"记录 #{mid} 的录音其实到了，可人已经要停了：删掉、不提交")
            _void_sent(client, mid)
        _log(f"上传报了 {err.kind}，但记录 #{mid} 的录音其实已经到了服务器，不删、改为提交生成复盘")
        try:
            client.finish_meeting(mid)
        except BrainError as ferr:
            raise _finish_failed(ferr, mid) from None
        if progress is not None:
            progress(KEPT_AUDIO_ARRIVED.format(mid=mid))
        return mid
    lead = _overran_lead(err, fresh)
    cleanup, tail = _delete_record(client, mid)
    raise UploadFailed.wrap(err, tail, meeting_id=mid, cleanup=cleanup, lead=lead) from None
