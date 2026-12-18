"""模型答案的共用存放处（2026-12-18 用户定「结果跨功能共用」，省模型钱的第 1 件）。

存什么：**同一份输入问出来的那一份回答**。看图 / 整份 PDF 抄字（`bll/formats/ai_convert`，整理、核对框、审单、知识库都走它）
和认表、认行两问（`bll/formats/column_map.ask_once`）。存在公司库 `form_drafts`（`form_key` = `ans<kind>:<key>`，零 DDL），
所以跨功能、跨电脑共用；`kind` 目前有 `ocr`（抄字）与 `ask`（认表 / 认行），**不许带下划线**（MySQL 的 LIKE）。

键怎么算：调用方按「交给模型的那一份」算——提示词全文 + 实际用的模型名 + 每张图（或整份 PDF）字节的 sha256，再取
sha256 十六进制前 40 位（`digest`）。一个字节不同就是另一个键。键里有模型名：「跑两遍」第二遍换模型是另一个键，
不会拿第一遍的答案当第二遍。

什么时候不用：`fresh()` 里（人点了「重读」「重新转」那几处）一律当没有、问成了照写；读写库出错当没有；
调用方只存**问成了、没截断、不是空**的回答，没过自检的认表 / 认行回答不存（见 `column_map` 的「待记」）。

为什么不伤质量：命中的前提是输入一字不差（含模型名）。同一份输入再问一次，模型温度本来就是 0，答的本就该一样；
用上次的答案只是省了那一次钱与时间，不是换一种读法。模型换了、提示词改了、图变了，键就变，照问。

读写库的写法照 `column_map._remember`：自己开一条连接、自己提交；**绝不抛**，出错只进日志。
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import sys
import threading

PREFIX = "ans"
_LOCAL = threading.local()
#: form_key 在 MySQL 上是 VARCHAR(100)
_KEY_MAX = 100


def digest(*parts) -> str:
    """把几段内容（字串或字节）并成一个键：sha256 十六进制前 40 位。每段前面带长度，拼法不会撞。"""
    h = hashlib.sha256()
    salt = getattr(_LOCAL, "salt", "")
    if salt:
        # 「跑两遍」的第二遍（`salted`）：键跟第一遍的永远不一样，第二遍不会拿到第一遍刚存的那一份（两遍要各读各的）
        parts = (*parts, f"#遍:{salt}")
    for part in parts:
        raw = part if isinstance(part, (bytes, bytearray)) else str(part).encode("utf-8")
        h.update(str(len(raw)).encode("ascii") + b":")
        h.update(raw)
    return h.hexdigest()[:40]


def _form_key(kind: str, key: str) -> str | None:
    kind, key = str(kind or "").strip(), str(key or "").strip()
    if not kind or "_" in kind or not key:
        return None
    out = f"{PREFIX}{kind}:{key}"
    return out if len(out) <= _KEY_MAX else None


@contextlib.contextmanager
def fresh():
    """这一段里（这一个线程上）`get` 一律当没有、`put` 照写：人点了「重读」那几处用，读完新答案盖住旧的。"""
    before = getattr(_LOCAL, "fresh", False)
    _LOCAL.fresh = True
    try:
        yield
    finally:
        _LOCAL.fresh = before


@contextlib.contextmanager
def salted(tag: str):
    """这一段里（这一个线程上）算出来的键都带上 `tag`：「跑两遍」第二遍抄字用（`ai_form._transcribe_second`）——整份 PDF 直发那一支
    第二遍还是同一个模型，不带它就会命中第一遍刚存的那份、两遍一字不差，「跑两遍」白跑（2026-12-18 主会话审出）。
    第二遍自己存的那份下次照样用得上。"""
    before = getattr(_LOCAL, "salt", "")
    _LOCAL.salt = str(tag or "")
    try:
        yield
    finally:
        _LOCAL.salt = before


def _mock() -> bool:
    """模型配置是演示用的假模型（`mock`）：缓存不读不存（假答案不许进公司库给真读法用）。读不出配置当不是。"""
    try:
        from bll.config import load_llm_config

        return bool((load_llm_config() or {}).get("mock"))
    except Exception:  # noqa: BLE001
        return False


def _log(what: str, exc: Exception) -> None:
    print(f"[answer_cache] {what}: {exc!r}", file=sys.stderr, flush=True)


def get(kind: str, key: str) -> dict | None:
    """取存下的回答；没有、`fresh()` 里、读不出都回 None。永不抛。"""
    if getattr(_LOCAL, "fresh", False) or _mock():
        return None
    form_key = _form_key(kind, key)
    if form_key is None:
        return None
    try:
        from bll.store import db

        conn = db.connect()
        try:
            row = conn.execute("SELECT values_json FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                               (form_key,)).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        got = json.loads(row["values_json"] or "{}")
        return got if isinstance(got, dict) and got else None
    except Exception as exc:  # noqa: BLE001 - 读不出就当没有
        _log("读不出", exc)
        return None


def put(kind: str, key: str, value: dict) -> bool:
    """存一份回答（同一个键再存就改那一行）；存不下只进日志，回 False。永不抛。"""
    form_key = _form_key(kind, key)
    if form_key is None or not isinstance(value, dict) or not value or _mock():
        return False
    try:
        from bll import clock
        from bll.store import db

        values = json.dumps(value, ensure_ascii=False)
        now = clock.now_str()
        conn = db.connect()
        try:
            hit = conn.execute("SELECT id FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                               (form_key,)).fetchone()
            if hit is None:
                conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at)"
                             " VALUES(?,?,?,?,?)", (form_key, None, str(kind), values, now))
            else:
                conn.execute("UPDATE form_drafts SET values_json = ?, updated_at = ? WHERE id = ?",
                             (values, now, int(hit["id"])))
            conn.commit()
        except Exception:
            with contextlib.suppress(Exception):
                conn.rollback()
            raise
        finally:
            conn.close()
        return True
    except Exception as exc:  # noqa: BLE001 - 存不下不拖垮读文件
        _log("没存下", exc)
        return False
