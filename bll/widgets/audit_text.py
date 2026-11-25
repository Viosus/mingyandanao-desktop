"""「AI审单」页上的字（2026-11-08 用户「AI审单没有一个单独的界面，也没有在侧边栏里显而易见……随便放进去几个文件也应该能审」）。

电脑版 `activity/audit_activity.py`、网页版 `web/client/src/pages/AuditPage.vue`（经 `zh-CN.ts` 同名）照用。
铁律 12：只写名字、数据、结果；不写「AI 正在读」这类讲干活过程的话，不写指路的提示行（说明在使用手册与新手引导里）。
放进云文件夹那几句照整理页 / 首页「收入文件夹」那一份（`format_text`），不另写。
"""

from __future__ import annotations

#: 页名（侧栏、Ctrl+K、页标题同一个）
PAGE_TITLE = "AI审单"
#: 两个页签
SEG_FOLDERS = "云文件夹"
SEG_FILES = "审几个文件"
SEGMENTS = (("folders", SEG_FOLDERS), ("files", SEG_FILES))
#: 「云文件夹」页签：全部那一颗
ALL = "全部"
#: 「审几个文件」页签：放文件的那个框、几颗键
FILES_BOX = "要审的文件"
PICK_FILES = "选文件"
CLEAR = "清空"
INTO_FOLDER = "放进云文件夹"
OPEN_FOLDER = "打开文件夹"


#: 「审几个文件」的三步工作流程（2026-11-24 用户：「把ai审单界面做成用户可以看到过程的工作流程，先用核对功能确认文件之间信息对称，
#: 然后提取信息找出缺少的项，最后工艺审核」；判据在 `bll/inbox/audit_flow.py`）。只给电脑版用，网页版还是原来那样
STEP_CHECK, STEP_ITEMS, STEP_REVIEW = "check", "items", "review"
STEPS = ((STEP_CHECK, "核对文件"), (STEP_ITEMS, "找缺项"), (STEP_REVIEW, "工艺审核"))
#: 第 1 步发现对不上、停在那儿等人时那一颗；工作流程头上从第 1 步重来的那一颗
CONTINUE = "接着审"
RESTART = "从头再审"
#: 各步那一句结果（只写结果与数，不写 AI 在干什么）
CHECK_CHECKING = "正在核对"
CHECK_SINGLE = "只有一份文件，没得比"
CHECK_CLEAN = "没发现对不上的"
ITEMS_READING = "正在提取信息"
REVIEW_JUDGING = "正在审"
ALL_THERE = "齐了"
REVIEW_FINE = "都能做"


def check_problems(n: int) -> str:
    """第 1 步发现对不上（结果）。"""
    return f"发现 {int(n)} 处对不上"


def check_failed(why: str) -> str:
    """第 1 步没核成（原因照 `orchestrate` 那一句，不带句号）。"""
    why = str(why or "").strip().rstrip("。")
    return f"没核成：{why}" if why else "没核成"


#: 库里的文件放进「要审的文件」（资源页复制 / 拖来的，2026-11-24）：没带编号、一份都没取回来（结果）
NO_LIBRARY_ID = "交过来的文件没有库里的编号，没有放进要审的文件。"
NOT_FETCHED = "选中的文件一份都没取回来。"


def not_fetched(failed) -> str:
    """有几份没取回来：点名（结果）。"""
    return "没取回来：" + "；".join(str(x) for x in failed or ())


def group_label(name: str, count: int) -> str:
    """组那一颗键上的字：「要向客户要的（3）」。"""
    return f"{name}（{int(count)}）"


def opened(counts, total: int) -> str:
    """打开这一页（AI 点名开、壳层跳过来）时交回的那一句：各组几单（`card_text.inbox_group_counts` 的结果）。"""
    bits = [f"{name} {n}" for _key, name, _level, n in counts or () if n]
    head = f"已打开「{PAGE_TITLE}」，列着的 {int(total)} 个订单文件夹"
    return f"{head}：{'、'.join(bits)}" if bits else head


def registered(count: int) -> str:
    """散件登记好了（结果）。"""
    return f"{int(count)} 份文件已登记，没有放进任何订单文件夹"


def not_taken(reasons: dict, names: dict | None = None) -> str:
    """有几份没收（`loose.LooseData.dropped`）：照原因说几份（结果，不指路）。"""
    from bll.inbox import loose

    words = {loose.DROP_TOO_MANY: "超过一次能审的份数", loose.DROP_MISSING: "库里没有",
             loose.DROP_NOT_MATERIAL: "不是客户资料", loose.DROP_HIDDEN: "不在你能看的范围里"}
    bits = [f"{len(ids)} 份{words.get(why, why)}" for why, ids in (reasons or {}).items() if ids]
    return f"没有审：{'；'.join(bits)}" if bits else ""


__all__ = ["PAGE_TITLE", "SEG_FOLDERS", "SEG_FILES", "SEGMENTS", "ALL", "FILES_BOX", "PICK_FILES", "CLEAR",
           "INTO_FOLDER", "OPEN_FOLDER", "NO_LIBRARY_ID", "NOT_FETCHED", "group_label", "opened", "registered",
           "not_fetched", "not_taken", "STEP_CHECK", "STEP_ITEMS", "STEP_REVIEW", "STEPS", "CONTINUE", "RESTART",
           "CHECK_CHECKING", "CHECK_SINGLE", "CHECK_CLEAN", "ITEMS_READING", "REVIEW_JUDGING", "ALL_THERE", "REVIEW_FINE",
           "check_problems", "check_failed"]
