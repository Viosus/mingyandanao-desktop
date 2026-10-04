"""启动时在后台做的两件事（2026-09-30）：迁一次旧的转换规则、刷一次规则与知识的本机快照。

为什么要在启动时刷快照：转格式与核对那两条路**只读本机快照、不连库**（转一份文书不走 RDS 往返，
09-20 口径）。原先快照只在「对话 / 识图读库成功且快照超过 10 分钟」和「知识库页保存 / 确认」时刷新，
于是一台新装的电脑在用过对话之前，转格式与核对**带不上公司库里的规则与知识，而且不会提示**。
规则并进规则库之后这件事更要紧——原先转换规则在本机文件里，转格式永远读得到；现在厂里自己加的规则
在公司库里，没有快照就一条都带不上。

**设置页登录成功之后也跑一次**（2026-10-04，审计 s4）：原先只在启动时、换完令牌之后跑（`main._refresh_login_token`），
启动以后才登录的要再重启一次，另一台电脑上的旧规则就一直交不上来（`settings_activity._warm_after_login`，守护线程）。
两条线程可能同时跑：迁移那一步在 `migrate_rules.run` 里有进程内的锁，同一份文件不会交两遍。

一个字都不上屏：成了不说，没成只记日志（界面上的说辞由装配那一层照实说，见 `sources.load_db`；
本机还留着没迁的旧文件，由知识库「AI 规矩」页签的状态行照实说）。
"""

from __future__ import annotations

import sys


def warm() -> None:
    """连一次库：迁旧规则（每个人只迁一次）、刷本机快照。永不抛。"""
    try:
        from bll.store import db

        conn = db.connect()
    except Exception as exc:  # noqa: BLE001 - 连不上库就算了，装配那一层会照实说
        print(f"[knowledge] 启动时没连上库，规则与知识的快照这一次没刷：{exc}", file=sys.stderr, flush=True)
        return
    try:
        from bll.knowledge import migrate_rules
        from bll.knowledge.sources import current_owner_name, refresh_snapshot

        owner = current_owner_name()
        try:
            got = migrate_rules.run(conn, owner)
            if got.said:
                print(f"[rules-migrate] {got.said}", file=sys.stderr, flush=True)
        except Exception as exc:  # noqa: BLE001 - 迁不成下次再试，不拖垮快照那一步
            print(f"[rules-migrate] 这一次没迁成：{exc!r}", file=sys.stderr, flush=True)
        ok, said = refresh_snapshot(conn, owner)
        if not ok and said:
            print(f"[knowledge] 启动时刷快照没成：{said}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 启动时的后台动作出错：{exc!r}", file=sys.stderr, flush=True)
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
