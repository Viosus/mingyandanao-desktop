"""启动时在后台做的事（2026-09-30）：刷一次规则与知识的本机快照；2026-10-08 起先把记录库里老的「罕见情况」
挪进公司知识的案例（`kb_entries.move_notes_to_knowledge`，幂等）。

为什么要在启动时刷快照：转格式与核对那两条路**只读本机快照、不连库**（转一份文书不走 RDS 往返，
09-20 口径）。原先快照只在「对话 / 识图读库成功且快照超过 10 分钟」和「知识库页保存 / 确认」时刷新，
于是一台新装的电脑在用过对话之前，转格式与核对**带不上公司库里的规则与知识，而且不会提示**。
规则并进规则库之后这件事更要紧——原先转换规则在本机文件里，转格式永远读得到；现在厂里自己加的规则
在公司库里，没有快照就一条都带不上。

**设置页登录成功之后也跑一次**（2026-10-04，审计 s4）：原先只在启动时、换完令牌之后跑（`main._refresh_login_token`），
启动以后才登录的要再重启一次才带得上公司库里的规则（`settings_activity._warm_after_login`，守护线程）。
两条线程可能同时跑：各刷一遍快照，写是原子的（`snapshot.write` 先写 .tmp 再换名），后写的那一份赢。

2026-10-05（D14，用户「旧规则迁移代码肯定是可以删了」）：原先这里还有第二件事——把各人旧的转换规则
（数据盘上的 `prompt_doc_format.md`、公司库 `erpf_doc_rules` 里那一行）迁一次、交成待确认的提议。迁移那一整条链删了，
数据盘上留着的旧文件、迁过的标记与留底一个都不动（程序不再读它们）。

一个字都不上屏：成了不说，没成只记日志（界面上的说辞由装配那一层照实说，见 `sources.load_db`）。
"""

from __future__ import annotations

import sys


def warm() -> None:
    """连一次库，刷本机快照。永不抛。"""
    try:
        from bll.store import db

        conn = db.connect()
    except Exception as exc:  # noqa: BLE001 - 连不上库就算了，装配那一层会照实说
        print(f"[knowledge] 启动时没连上库，规则与知识的快照这一次没刷：{exc}", file=sys.stderr, flush=True)
        return
    try:
        # 记录库改成「常用功能」（2026-10-08）：老的「罕见情况」挪进公司知识的案例，幂等，挪不成下次再试
        from bll.store.kb_entries import move_notes_to_knowledge

        moved, why = move_notes_to_knowledge(conn)
        if why:
            print(f"[knowledge] 罕见情况挪进公司知识没成（挪了 {moved} 条）：{why}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 罕见情况挪进公司知识出错：{exc!r}", file=sys.stderr, flush=True)
    try:
        from bll.knowledge.sources import current_owner_name, refresh_snapshot

        ok, said = refresh_snapshot(conn, current_owner_name())
        if not ok and said:
            print(f"[knowledge] 启动时刷快照没成：{said}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 启动时的后台动作出错：{exc!r}", file=sys.stderr, flush=True)
    try:
        # 参考资料的向量（2026-10-10，`vectors.py`）：快照里缺向量的段在这条后台线程上补齐，
        # 对话那一侧检索时只读、不等它。一台新装的电脑第一次启动在这儿把本机那一份算出来
        from bll.knowledge import vectors
        from bll.knowledge.sources import load_pages

        pages, _status = load_pages(conn)
        added, why = vectors.fill_for_pages(pages)
        if why:
            print(f"[knowledge] 启动时补向量没补完（补了 {added} 段）：{why}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 启动时补向量出错：{exc!r}", file=sys.stderr, flush=True)
    try:
        # 规则效果账（2026-10-09 规则中心）：本机回执里还没补传的那几行补进公司库 `rule_usage`，补不上下次再补
        from bll.knowledge.sources import current_proposer_label
        from bll.rules import usage

        added, why = usage.sync(conn, actor=current_proposer_label())
        if why:
            print(f"[knowledge] 规则效果账没补传上去（补了 {added} 行）：{why}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 补传规则效果账出错：{exc!r}", file=sys.stderr, flush=True)
    try:
        # 出单格式（2026-12-03，`bll/formats/company_templates`）：快照刷完，把这家公司生效的那几份模板先取回本机，
        # 转格式那一刻不用等文件桶
        from bll.formats import company_templates

        company_templates.forget()
        _got, bad = company_templates.prefetch()
        if bad:
            print(f"[knowledge] 出单格式的模板有几份没取回来：{'；'.join(bad)}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 预取出单格式的模板出错：{exc!r}", file=sys.stderr, flush=True)
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
