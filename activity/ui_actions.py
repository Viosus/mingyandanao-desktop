"""AI 界面动作的落地表：动作名 → (页面, 参数)。

定位（2026-08-28 用户反馈第 1 条「没法通过会话直接操作其他模块」、第 5 条「切到
词典页时要有指引」）：AI 说完「这 8 条错误在核对页」还得用户自己去找，等于没说。
这张表让它能真的把界面带过去——「已帮你打开核对页并定位到这 8 条错误」。

**线程约束（绕不过的一条）**：AI 的工具处理器跑在 QThread 工作线程里，Qt 禁止
非 GUI 线程碰控件。所以路径是：

    工作线程   chat_service 见 surface="ui" → 抛 ui_action 事件（不执行 handler）
       ↓       Qt 跨线程信号自动排队，天然线程安全
    主线程     ChatActivity._on_ui_action → resolve() → navigate 信号
       ↓
    主线程     MainWindow._go(page, params) → page.apply_params() → 中文结果
       ↓
    工作线程   ChatResumeWorker(result=那句中文) → 回灌给模型

**权限口径**：本表只做「切页/定位/聚焦」这类纯导航。会改数据或产文件的界面动作
必须在 chat_service 那层先过确认卡片（见 `_process_queue` 的二维分级表），
否则 AI 只要把写操作包装成界面动作就能绕过铁律 2 的确认闸门。

**AI 不能自主推进阶段**：这里没有「标记某阶段完成」的动作，将来也不加。阶段状态
恒由 `bll.workflow.stages` 从库里算（拍板留档见该模块头部）。
"""

from __future__ import annotations

#: 合法的页面 key（与 MainWindow._pages 对齐）。不在表里的一律拒绝，不猜。
#: **旧的 12 个一个都不许删**（AI 侧的对外契约）；2026-09-24 改版新加的页面追加在后面，
#: 每加一个要在**同一次提交**里同步 `PAGE_TITLES`（`bll/ai/tools._ACTION_PAGES` 2026-10-08 随 kb_add 删了）
#: （`tests/test_kb_actions_and_roster.py` 锁着两份名册一致）。
KNOWN_PAGES = ("chat", "orders", "format", "check", "pricing",
               "deliver", "excel", "form", "dict", "kb", "settings", "about",
               "home", "customers", "meetings", "todos",
               # 2026-11-08「AI审单」（各云文件夹缺什么、几份散文件先审）
               "audit",
               # 2026-12-02「车间」（车间草稿本：排单的人下发生产任务单，工人勾单与手写标注）
               "shop")

#: 能在会话里打开的表单（与 config/forms.yaml 的键对齐）
KNOWN_FORMS = {"contract": "工程玻璃定作加工合同（订单）"}

#: 页面的中文名，用于回灌给模型的结果文案。2026-09-24 改版起用侧栏上的新名字：
#: 对话 → 明言AI、订单（接单）→ 资源、格式 → 整理、信息核对 → 核对、记录库 → 知识库（2026-10-08 起 kb 与 dict 都叫知识库，kb 落到 dict）
PAGE_TITLES = {
    "chat": "明言AI", "orders": "资源", "format": "整理", "check": "核对",
    "pricing": "报价", "deliver": "交付", "excel": "Excel 编辑",
    "form": "表单",
    "dict": "知识库", "kb": "知识库", "settings": "设置", "about": "关于",
    "home": "首页", "customers": "客户", "meetings": "会话记录",
    "todos": "待办", "audit": "AI审单", "shop": "车间",
}

#: 并进别处的页面：「打开它」实际落到哪一页、带什么参数（2026-09-24 并页，改版 P5）。
#: 关于成了设置页左边的一组，侧栏高亮也亮在「设置」上（`activity/nav_map.FOLDED_OWNER`）——
#: AI 说「打开关于」却摆出一张侧栏上找不到入口的独立页，人下回就不知道去哪儿找它。
#: `about` 仍留在 `KNOWN_PAGES`（AI 契约），`MainWindow._go("about")` 也照旧摆独立的关于页
#: （自检遍历、旧调用不破）；这张表只管「人或 AI 说要打开它」的那条路，壳层的人点入口
#: （侧栏右键、头像菜单、Ctrl+K）走同一份（`open_page_target`），判据只此一处。
#: 知识库的那几个页签（dict 页）**不在**这里：它是知识库里一张真页面（顶上那排页签），不是别处的一组。
#: 2026-10-08：「常用功能」（原记录库，kb 页）整个删了（用户「常用功能这个库直接删掉」）。`kb` 仍在 `KNOWN_PAGES`
#: （AI 契约、侧栏「知识库」那一项的 key），打开它落到知识库那一页（dict）——壳层 `_go("kb")` 也照这张表改道。
_OPEN_PAGE_ALIASES = {"about": ("settings", {"focus": "about"}), "kb": ("dict", {})}


def open_page_target(page: str) -> tuple[str, dict]:
    """「打开 `page`」实际去哪儿：(页面 key, 参数)。不在别名表里的原样返回、参数为空。

    参数每次给一份新的 dict——调用方往里加东西不许改到表里那一份。
    """
    target = _OPEN_PAGE_ALIASES.get(page)
    if target is None:
        return (page, {})
    return (target[0], dict(target[1]))


def resolve(action: str, args: dict) -> tuple[str, dict, str]:
    """把一条界面动作翻成 (页面 key, 参数, 出错时的中文说明)。

    第三个返回值非空就表示**这条动作干不了**，该原样回灌给模型让它知道，
    而不是静默跳到一个别的页面装作成功了（铁律 3）。
    """
    args = args if isinstance(args, dict) else {}

    if action == "open_page":
        page = str(args.get("page") or "").strip()
        if page not in KNOWN_PAGES:
            return ("", {}, f"没有叫「{page or '未提供'}」的页面，可用的是："
                            + "、".join(f"{k}（{PAGE_TITLES[k]}）" for k in KNOWN_PAGES))
        target, params = open_page_target(page)
        return (target, params, "")

    if action == "show_check_errors":
        severity = str(args.get("severity") or "").strip()
        if severity and severity not in ("error", "warning", "info"):
            return ("", {}, f"级别只能是 error、warning 或 info，收到的是「{severity}」")
        # focus 必须写 "errors"：核对页只认这个词（`check_activity.apply_params`）。
        # 之前写的是 "findings"，于是「带我看错误」跳过去却什么都没筛（2026-08-29 修）。
        return ("check", {"focus": "errors", "severity": severity}, "")

    if action == "open_order":
        # 按编号点名（2026-10-23 放行审）：没号的单只能这样点名——按关键词同一客户名下几张没号的单分不开，
        # 原先打开的是第一张、回话也不说是哪张。编号给了就只认编号
        raw_id = args.get("order_id")
        if raw_id not in (None, "") and not isinstance(raw_id, bool):
            try:
                return ("orders", {"order_id": int(raw_id)}, "")
            except (TypeError, ValueError):
                return ("", {}, f"订单编号「{raw_id}」不是一个数")
        keyword = str(args.get("keyword") or "").strip()
        if not keyword:
            return ("", {}, "没给要找的订单编号、订单号或客户名，无法定位")
        return ("orders", {"focus": "row", "keyword": keyword}, "")

    if action == "erp_push":
        # 录进 ERP（2026-11-18）：进那一单的文件夹、弹「录进 ERP」那一窗（人点了才录）
        raw_id = args.get("order_id")
        try:
            oid = int(raw_id)
        except (TypeError, ValueError):
            return ("", {}, f"订单编号「{raw_id if raw_id not in (None, '') else '未提供'}」不是一个数")
        params = {"order_id": oid, "focus": "erp_push"}
        raw_file = args.get("file_id")
        if raw_file not in (None, "") and not isinstance(raw_file, bool):
            try:
                params["file_id"] = int(raw_file)
            except (TypeError, ValueError):
                return ("", {}, f"文件编号「{raw_file}」不是一个数")
        # 几份一起录（2026-12-14）：合成一张还是各录一张由 merge 说，没说的交给那一页照实回
        raw_many = args.get("file_ids")
        if isinstance(raw_many, (list, tuple)) and raw_many:
            many = []
            for raw in raw_many:
                try:
                    many.append(int(raw))
                except (TypeError, ValueError):
                    return ("", {}, f"文件编号「{raw}」不是一个数")
            params["file_ids"] = many
            if isinstance(args.get("merge"), bool):
                params["merge"] = args["merge"]
        return ("orders", params, "")

    if action in ("contract_fill", "contract_finalize"):
        # 订单助手（2026-12-09）：进那一单的文件夹，让整理功能填合同预览 / 把合同预览放进已制合同（后者已过确认卡）
        raw_id = args.get("order_id")
        try:
            oid = int(raw_id)
        except (TypeError, ValueError):
            return ("", {}, f"订单编号「{raw_id if raw_id not in (None, '') else '未提供'}」不是一个数")
        return ("orders", {"order_id": oid, "focus": "fill_preview" if action == "contract_fill" else "finalize"}, "")

    if action == "open_form":
        form = str(args.get("form") or "contract").strip()
        if form not in KNOWN_FORMS:
            return ("", {}, f"没有叫「{form}」的表单，目前只有："
                            + "、".join(f"{k}（{v}）" for k, v in KNOWN_FORMS.items()))
        # v0.4.1 起表单开在**工作区**的表单页——会话优先级最高，不被表单占用
        return ("form", {"form": form}, "")

    if action == "focus_dict":
        tab = str(args.get("tab") or "").strip()
        # remarks（话术库）2026-10-08 撤了：老名字照收，知识库那一页落到「AI 规矩」并说一句（AI 契约不破）
        # industry（行业通识）2026-10-26 加的页签，工具描述里早写着，这里原先漏了（2026-10-27 网页版第 4 期补）
        # originals（原件）2026-12-11 加：知识库全部原件的管理页签（没有文件夹）
        if tab and tab not in ("remarks", "normalize", "skills", "pages", "industry", "memory", "originals"):
            return ("", {}, f"知识库里只有 normalize（归一词典）、skills（AI 规矩）、pages（公司知识）、"
                            f"industry（行业通识）、memory（用户记忆）和 originals（原件）六个页签能用"
                            f" focus_dict 打开，收到的是「{tab}」")
        # folder（2026-11-08 知识库文件夹）：公司知识 / 行业通识树上那一格（「工艺 / 钢化」「未分类」「全部」）。
        # 没说哪个页签时落到公司知识；别的页签没有文件夹，带了也不认。这个文件夹在不在由知识库那一页判，
        # 没有就把「没有「X」这个文件夹」那一句回给模型（`DictActivity._apply_tab`）
        folder = str(args.get("folder") or "").strip()
        if folder and tab not in ("", "pages", "industry"):
            return ("", {}, f"只有 pages（公司知识）和 industry（行业通识）两个页签有文件夹，收到的是「{tab}」")
        params: dict = {"focus": tab or ("pages" if folder else "skills")}
        keyword = str(args.get("keyword") or "").strip()
        if keyword:
            params["keyword"] = keyword
        if folder:
            params["folder"] = folder
        return ("dict", params, "")

    return ("", {}, f"界面还不支持「{action}」这个动作")
