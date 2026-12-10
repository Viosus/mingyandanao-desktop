"""车间草稿本会上屏的话：电脑版、网页版服务端、手机 App 说同一句（2026-12-02）。

铁律 12：只说结果与原因，一句说完就停；不接下一步、不指路、不说程序怎么干的活。新加一句先加在这里，别在界面层现拼。
"""

from __future__ import annotations

PAGE_NAME = "车间"

# ---- 表没建 / 没权限 / 用不了 ----
MISSING = ("公司库里还没有车间那四张表（erpf_shop_sheets、erpf_shop_revs、erpf_shop_crew、erpf_shop_marks），"
           "车间的任务单存不进去。")
DENIED = "应用账号没有车间那四张表（erpf_shop_sheets、erpf_shop_revs、erpf_shop_crew、erpf_shop_marks）的权限。"
BROKEN = "读不出车间的数据。"
NO_LOGIN = "没有登录，车间用不了。"
OUTSOURCER = "外协账号用不了车间。"
NO_FEATURE = "这个岗位用不了「车间」。"
NOT_PLANNER = "只有排单的人能做这件事。"
NOT_ADMIN = "只有管理员能定谁是排单的人。"

# ---- 任务单 ----
NO_SHEET = "没有这张任务单。"
NOT_RELEASED = "这张任务单还没下发。"
WITHDRAWN = "这张任务单撤回了。"
DONE = "这张任务单在 ERP 里已经走完流程。"
GONE = "这张任务单在 ERP 里撤了。"
CHANGED = "任务单改过。"
SYNCED_AT = "同步于 {at}"

RELEASED_OK = "已下发 {task_no}，{people} 个账号看得到。"
RELEASED_SAME = "{task_no} 本来就是已下发。"
RELEASE_NO_PAGES = "没下发 {task_no}：还没有排好的页。"
RELEASE_GONE = "没下发 {task_no}：它在 ERP 里撤了。"
WITHDRAWN_OK = "已撤回 {task_no}，{ticks} 个勾留着。"
WITHDRAWN_SAME = "{task_no} 本来就没下发。"
DONE_OK = "{task_no} 标成完工了。"
REOPENED_OK = "{task_no} 回到已下发。"
MOVED_OK = "{task_no} 排到第 {pos}。"
ONLY_OK = "{task_no} 只给 {people}。"
ONLY_CLEARED = "{task_no} 回到按工序分。"
RACE = "别的电脑刚动过这张任务单，这一次没改。"

# ---- 同步（排单人的电脑从 ERP / 已导入的任务单读进来） ----
SYNC_ERR = "没同步 {order_no}：{why}"
SYNC_MISSING = "{order_no} 在 ERP 里没有。"
SYNC_NOT_PLACED = "{order_no} 在 ERP 里还没有生产任务单。"
SYNC_NO_TASKS = "{order_no} 没有读到生产任务单。"
SYNC_NEW = "新读入 {n} 张"
SYNC_REVISED = "换新版 {n} 张"
SYNC_SAME = "{n} 张没有变化"
SYNC_GONE = "{n} 张在 ERP 里撤了"
SYNC_BACK = "{n} 张在 ERP 里又有了"
SYNC_DONE = "{n} 张走完流程"
SYNC_UNDONE = "{n} 张退回没走完"
SYNC_FAILED = "{n} 张没排成"
SYNC_LINE = "{order_no}：{parts}。"
SYNC_STOPPED = "已停下，{order_no} 没同步完。"
SYNC_RUN = "同步了 {orders} 张订单：{parts}。"
SYNC_RUN_NONE = "没有要同步的订单。"
SYNC_NOT_RUN = "没有同步：{why}"
PAGE_UPLOAD_FAILED = "页图没传上去：{why}"
DRAWING_NOT_HERE = "图纸「{name}」取不回来，没有出页。"
DRAWING_FAILED = "图纸「{name}」没出成页：{why}"
DRAWING_NO_PAGES = "图纸「{name}」有几页没出成。"
SCAN_NOT_READ = "扫描图纸「{name}」上的图号这一次没认全：{why}"
PINS_SAVED = "{order_no} 的图纸对应改了，{n} 张任务单换了新版。"
PINS_SAME = "{order_no} 的图纸对应没有变化。"
PINS_KEPT = "{order_no} 的图纸对应记下了。"
PINS_NO_DRAWINGS = "{order_no} 的文件夹里没有读得出的图纸。"

# ---- 车间名单 ----
CREW_NO_USER = "名单里没有这个账号。"
CREW_BAD_USER = "账号名不对。"
CREW_BAD_STEP = "「{step}」不是工序名。"
CREW_SAVED = "{name}：{said}。"
CREW_NO_STEPS = "没有工序"
CREW_STOPPED = "已停用"
CREW_PLANNER = "排单"
#: 车间名单那张表的列名（车间页「车间名单」窗与权限管理「车间」那一段同一份，网页版也照它摆；2026-12-09）
CREW_COL_USER = "账号"
CREW_COL_NAME = "姓名"
CREW_COL_POST = "岗位"
CREW_COL_PLANNER = "排单"
CREW_COL_STOPPED = "停用"
CREW_STEPS_CAPTION = "工序"
CREW_ADD = "加一个账号"
CREW_SAVE = "保存"
#: 权限管理「车间」那一段读回来几个人（数据）
CREW_NOTE = "{n} 个账号，{listed} 个在车间名单里，{planners} 个排单的人。"

# ---- 勾与手写 ----
MARK_DUP = "这一条已经记过了。"
MARK_NOOP_TICKED = "这一行这道工序已经勾过了。"
MARK_NOOP_UNTICKED = "这一行这道工序本来就没勾。"
MARK_LAYER = "只能写「{layers}」这一层。"
MARK_NO_LAYER = "这个账号在这张任务单上没有能写的工序。"
MARK_BAD_LAYER = "这张任务单没有「{layer}」这道工序。"
MARK_NO_ROW = "这张任务单现在没有这一行。"
MARK_NO_PAGE = "这张任务单现在没有这一页。"
MARK_NO_STROKE = "没有这一笔。"
MARK_OTHER_LAYER = "这一笔不在「{layer}」这一层。"
MARK_PAGE_FULL = "这一页的手写太多了，没有记。"
MARK_TOO_MANY = "一次交来的标注太多（最多 {limit} 条），没有记。"
MARK_STATE = "这张任务单现在不能勾也不能写：{why}"
MARK_NO_FEATURE = "这个岗位不能勾单和标注。"

TICKED = "第 {seq} 行 {layer} 已勾。"
UNTICKED = "第 {seq} 行 {layer} 取消了勾。"

# ---- 流程卡 ----
CARD_FOUND = "{card} 在 {task_no} 第 {seq} 行。"
CARD_NOT_FOUND = "没找到流程卡 {card}。"
CARD_BAD = "「{text}」不是订单号、任务单号或流程卡号。"

# ---- 电脑版车间页上摆的数据（2026-12-02 `activity/shop_activity.py`）----
NOT_GIVEN = "未提供"
SHEET_COUNT = "{n} 张任务单"
SHEET_NONE = "没有任务单。"
#: 进度那一格：这道工序车间勾了几行 / 共几行（列表摆成「切割 3/5  钢化 1/5」）
STEP_TICKS = "{step} {done}/{rows}"
TICKS_OF = "{done}/{rows}"
#: ERP 报的进度按片数算（车间勾的是行）
ERP_TICKS = "{done}/{total} 片"
LAST_TICK = "{name} {at}"
#: 图纸对应表「给不给工人」那一格
DRAWING_PENDING = "等核过"
DRAWING_GIVEN = "给"
#: 指定图纸窗里那一页现在哪张任务单都没用上（数据）
DRAWING_UNUSED = "没对上"
DRAWING_PAGE = "{file} 第 {page} 页"
#: 同一个项目另一单文件夹里的图纸：名字后面带上那一单的订单号（数据）
FROM_ORDER = "{name}（订单 {order_no}）"
WHOLE_SHEET = "整张任务单"
ROW_LINE = "{seq} {glass_no} {w}×{h}"
CREW_SAME = "名单没有改动。"


def state_why(state: str) -> str:
    """一张任务单为什么现在不能勾不能写（state 不是已下发时）。"""
    from bll.shop import model

    return {model.DRAFT: NOT_RELEASED, model.WITHDRAWN: WITHDRAWN, model.DONE: DONE,
            model.GONE: GONE}.get(str(state or ""), NOT_RELEASED)
