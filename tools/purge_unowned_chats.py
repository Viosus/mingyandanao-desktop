"""删掉没记主人的明言AI 对话（2026-12-08，对话按人分那一笔的配套）。

用户 2026-12-08：「现在ai会话历史、录音记录、待办事项没有做到用户之间隔离，需要马上做」；问升级之前的老对话怎么办，
拍板「老会话全删了吧，所有的都重新开始记」。新版起每个对话在公司库 `form_drafts` 里记一行主人（`bll/ai/chat_owner.py`），
没记主人的谁都看不见；这个脚本把它们连同对话记录从库里删掉。

删什么（只碰 `erpf_` 这几张表：`chat_sessions`、`chat_turns`、`form_drafts`）：
- 没有主人那一行的对话，连同它的全部对话记录、它的任务（`agent-task:s<编号>`）；
- 对话已经不在、还留着的对话记录（孤儿记录）；
- 对话已经不在、还留着的主人那一行。
**只删开跑那一刻已经有的**：先记下最大的对话编号，比它新的（跑的时候别人刚建的）一行不碰。

什么时候跑
----------
- 发新版之前跑一次：老对话全删，库里那批谁都列得出的内容当场没了（还没升级的电脑也看不见了）；
- 每台电脑都升到新版之后再跑一次：中间那几天还没升级的电脑建的对话没记主人，新版里谁都看不见，这一次把它们删掉。
  **别在还有电脑没升级时当作例行去跑**：那几台正在用的对话也没记主人，会被一起删掉。

用法
----
    python tools/purge_unowned_chats.py                       # 只列要删多少，一个字不写
    python tools/purge_unowned_chats.py --apply               # 真删
    python tools/purge_unowned_chats.py --data-root D:\\某个数据盘根 [--apply]   # 用另一个数据盘根上的库与登录

只打印个数，不打印对话的名字与内容（那正是要藏起来的东西）。连库走 `bll.store.db.connect()`（同程序本身：要那个数据盘根上
有能用的登录，不然公司库那道登录闸门不放行）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 一次 IN 最多几个编号（Win7 那套 SQLite 上限 999）
CHUNK = 900


def _chunks(ids: list[int]):
    for start in range(0, len(ids), CHUNK):
        yield ids[start:start + CHUNK]


def plan(conn) -> dict:
    """算要删什么（一个字不写）。"""
    from bll.agent import tasks as agent_tasks
    from bll.ai import chat_owner

    row = conn.execute("SELECT MAX(id) FROM chat_sessions").fetchone()
    top = int(row[0]) if row and row[0] is not None else 0
    sessions = [int(r["id"]) for r in conn.execute("SELECT id FROM chat_sessions WHERE id <= ?", (top,)).fetchall()]
    owned: set[int] = set()
    owner_rows: list[int] = []
    for r in conn.execute("SELECT form_key FROM form_drafts WHERE form_key LIKE ? AND order_id IS NULL",
                          (chat_owner.FORM_PREFIX + "%",)).fetchall():
        sid = chat_owner._sid_of(r["form_key"])          # noqa: SLF001 - 同一份认法
        if sid is not None:
            owned.add(sid)
            owner_rows.append(sid)
    alive = set(sessions)
    doomed = sorted(s for s in sessions if s not in owned)
    turns = 0
    for part in _chunks(doomed):
        marks = ",".join("?" * len(part))
        turns += int(conn.execute(f"SELECT COUNT(*) FROM chat_turns WHERE session_id IN ({marks})",
                                  tuple(part)).fetchone()[0])
    orphan_turns = int(conn.execute(
        "SELECT COUNT(*) FROM chat_turns WHERE session_id <= ? AND session_id NOT IN (SELECT id FROM chat_sessions)",
        (top,)).fetchone()[0]) if top else 0
    tasks = 0
    keys = [agent_tasks.form_key(s) for s in doomed]
    for part in _chunks(keys):
        marks = ",".join("?" * len(part))
        tasks += int(conn.execute(f"SELECT COUNT(*) FROM form_drafts WHERE form_key IN ({marks}) AND order_id IS NULL",
                                  tuple(part)).fetchone()[0])
    stale_owners = sorted(s for s in owner_rows if s <= top and s not in alive)
    return {"top": top, "sessions": len(sessions), "owned": len(alive & owned), "doomed": doomed,
            "turns": turns, "orphan_turns": orphan_turns, "tasks": tasks, "stale_owners": stale_owners}


def apply(conn, got: dict) -> None:
    """照 `plan` 算出来的删（一个事务）。"""
    from bll.agent import tasks as agent_tasks
    from bll.ai import chat_owner

    doomed = list(got["doomed"])
    top = int(got["top"])
    try:
        for part in _chunks(doomed):
            marks = ",".join("?" * len(part))
            conn.execute(f"DELETE FROM chat_turns WHERE session_id IN ({marks})", tuple(part))
            conn.execute(f"DELETE FROM chat_sessions WHERE id IN ({marks})", tuple(part))
        for part in _chunks([agent_tasks.form_key(s) for s in doomed]):
            marks = ",".join("?" * len(part))
            conn.execute(f"DELETE FROM form_drafts WHERE form_key IN ({marks}) AND order_id IS NULL", tuple(part))
        if top:
            conn.execute("DELETE FROM chat_turns WHERE session_id <= ? AND session_id NOT IN (SELECT id FROM chat_sessions)",
                         (top,))
        for part in _chunks([f"{chat_owner.FORM_PREFIX}{s}" for s in got["stale_owners"]]):
            marks = ",".join("?" * len(part))
            conn.execute(f"DELETE FROM form_drafts WHERE form_key IN ({marks}) AND order_id IS NULL", tuple(part))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _say(got: dict) -> str:
    return (f"对话一共 {got['sessions']} 个（编号到 {got['top']}），记了主人的 {got['owned']} 个；"
            f"要删：没记主人的对话 {len(got['doomed'])} 个、它们的对话记录 {got['turns']} 条、任务 {got['tasks']} 件、"
            f"孤儿记录 {got['orphan_turns']} 条、对话已不在的主人记录 {len(got['stale_owners'])} 行。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="删掉没记主人的明言AI 对话（缺省只列个数）", allow_abbrev=False)
    parser.add_argument("--apply", action="store_true", help="真删")
    parser.add_argument("--data-root", default="", help="用这个数据盘根上的库与登录")
    args = parser.parse_args(argv)
    if args.data_root:
        import bll.config as config

        root = Path(args.data_root)
        if not root.is_dir():
            print(f"数据盘根 {root} 不在。", file=sys.stderr)
            return 2
        config._data_root = lambda: root                 # noqa: SLF001 - 同自检隔离的换法，只换这一处
    from bll.store import db

    status = db.connection_status()
    where = f"{status.get('engine') or '?'} / {status.get('database') or status.get('path') or '?'}"
    conn = db.connect()
    try:
        got = plan(conn)
        print(f"库：{where}")
        print(_say(got))
        if not args.apply:
            print("只列了个数，没删（加 --apply 才删）。")
            return 0
        if not got["doomed"] and not got["orphan_turns"] and not got["stale_owners"]:
            print("没有要删的。")
            return 0
        apply(conn, got)
        after = plan(conn)
        print("删完了。现在：" + _say(after))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
