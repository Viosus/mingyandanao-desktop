"""明言大脑电脑版（原名 ERPF）显示端入口。

用法：
    python main.py                  正常启动
    python main.py --selftest       离屏自检（不显示窗口，建全部页面后退出；CI/装机验证用）
    python main.py --shots <目录>   逐页截图（深浅两套各一份），人工过目

`--shots` 是对比度与排版的**最终验收手段**：自动化测试能锁住 token 配对，锁不住
「某个控件忘了写 background-color」——那种问题只有眼睛看得出来（2026-08-27 浅色
主题没生效就是截图发现的，测试全绿）。
"""

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _shots_dir() -> str:
    """取 --shots 后面那个目录（没给就用默认）。"""
    if "--shots" not in sys.argv:
        return ""
    i = sys.argv.index("--shots")
    if i + 1 < len(sys.argv) and not sys.argv[i + 1].startswith("-"):
        return sys.argv[i + 1]
    return "shots"


def _take_shots(window, out_dir: str) -> None:
    """逐页截图，深浅两套各一份。"""
    from pathlib import Path

    from PySide6.QtWidgets import QApplication

    from ui.styles.loader import reload_app_styles

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()

    def settle() -> None:
        # 跑够几轮事件循环再抓：自动换行的标签要靠 heightForWidth 迭代收敛，
        # 只跑一轮会拍到「文字没换行、行高塌陷互相重叠」的**假象**
        # （2026-08-28 差点照着这个假象去改本来没问题的布局）
        for _ in range(4):
            app.processEvents()

    def shoot(name: str) -> None:
        settle()
        path = out / f"{name}.png"
        # grab() 抓的是控件自身的渲染，离屏平台下同样有效
        window.grab().save(str(path))
        print(f"  {path}")

    # 资源页的卡片要有东西才看得出样子：往**自检沙盒库**里放几单演示数据（真库一行不碰）
    _seed_shot_demo()

    # 浅色在前：2026-09-24 起浅色是缺省（照抄得到大脑），截图先对着得到1/2 看这一套
    for mode in ("light", "dark"):
        from bll.widgets import theme

        theme.set_mode(mode)
        reload_app_styles(app)
        window.refresh_theme()      # QSS 管不着画出来的东西：侧栏 logo、头像要重画
        # 侧栏 2026-09-27 起鼠标挪进去就展开：离屏平台的光标停在 (10, 10)、正好压在图标轨上，
        # 窗口一露面它就会自己展开——每一页的截图要的是缺省的图标轨，这里显式收一次（不走动画、停掉计时器）
        window._sidebar.set_collapsed(True)  # noqa: SLF001
        for key in window._pages:  # noqa: SLF001
            window._go(key)  # noqa: SLF001
            shoot(f"{mode}_{key}")
        # 资源页另外两个样子：详细信息（一行一条）、进了一单的文件夹（文件卡片）
        orders = window._pages.get("orders")  # noqa: SLF001
        if orders is not None:
            window._go("orders")  # noqa: SLF001
            orders.set_view_mode("rows", remember=False)
            shoot(f"{mode}_orders_rows")
            orders.set_view_mode("cards", remember=False)
            rows = list(getattr(orders, "_order_rows", []))
            if rows:
                orders.enter_folder(rows[0].get("id"))
                shoot(f"{mode}_orders_folder")
                orders.leave_folder()
        # 三个得到式的形态也拍下来：首页 + 右半边 AI 栏（对着得到2 看）、侧栏收成图标轨（缺省，
        # 上面每一页拍的都是它，这里显式设一次）、鼠标挪进去展开之后盖在内容列上的样子
        # （2026-09-27 起展开是浮层，内容列不动——这一张就是拿来看它有没有把内容推走的）
        window._go(window._start_page)  # noqa: SLF001
        window.open_ai_panel(focus=False)
        shoot(f"{mode}_home_ai")
        window.hide_ai_panel()
        window._sidebar.set_collapsed(True)  # noqa: SLF001
        shoot(f"{mode}_rail")
        window._sidebar.set_collapsed(False)  # noqa: SLF001
        shoot(f"{mode}_sidebar_expanded")
        window._sidebar.set_collapsed(True)  # noqa: SLF001
        _shoot_eye(window, mode, out, settle)
    print(f"截图完成：{out.resolve()}")


def _shoot_eye(window, mode: str, out, settle) -> None:
    """小眼睛那三样单独拍（2026-09-25 P7）：它们浮在桌面上、不是主窗口的子控件了，
    主窗口那一张拍不到它们。眼睛本身、点它冒出来的四个泡、双击开的半屏对话各一张。"""
    ctl = getattr(window, "_eye_ctl", None)
    if ctl is None:
        return

    def grab(name: str, widget) -> None:
        settle()
        path = out / f"{name}.png"
        widget.grab().save(str(path))
        print(f"  {path}")

    ctl.refresh_theme()
    grab(f"{mode}_eye", ctl.eye)
    ctl.on_eye_clicked()
    # 四个泡是冒出来的（2026-09-27 S6：180ms 的弹出动画），不跳到头拍到的是一颗都还没露的空窗
    finish = getattr(ctl.bubbles, "_finish_now", None)
    if callable(finish):
        finish()
    grab(f"{mode}_eye_bubbles", ctl.bubbles)
    ctl.bubbles.hide()
    # 半屏对话：主窗口最小化时双击眼睛开的那一扇。截图时主窗口开着，直接叫小窗换成半屏那一种
    mode_before = window.chat_mode()
    ctl.dock.open_for("chat", ctl.eye, mode="half")
    if ctl.dock.current_key() == "chat":
        window._park_chat_column(mode_before)  # noqa: SLF001
        grab(f"{mode}_eye_dock_half", ctl.dock)
    ctl.dock.close_dock()


def _seed_shot_demo() -> bool:
    """截图用的几单演示数据，**只写进自检沙盒库**（`_isolate_db_for_selftest` 指的那个临时目录）。

    2026-09-24 资源页改版：卡片网格空着拍不出样子，而截图是对着得到1 / 得到2 验收视觉的唯一手段。
    库路径不在 `erpf-selftest-` 临时目录里就一行不写（验证动作绝不许改生产数据，2026-09-11 那条）；
    沙盒里已经有订单也不写。返回写了没有。演示文字全是编的，一眼看得出不是真客户。
    """
    try:
        from bll.store import db as _db

        if "erpf-selftest-" not in str(_db.default_db_path()):
            return False
        conn = _db.connect()
    except Exception:  # noqa: BLE001 - 放不进演示数据就照空库拍，不拦截图
        return False
    try:
        if conn.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"]:
            return False
        # 2026-10-23 只用订单号：演示单写在 order_no（ERP 的 JX 号形态），丙那一单还没有号（界面写「未提供」）
        demo = (("JX260920001", "演示客户甲", "演示项目一期（A地块）", "2026-09-20", "quoted"),
                ("JX260918002", "演示客户乙", "演示幕墙工程", "2026-09-18", "confirmed"),
                ("", "演示客户丙", "", "2026-09-15", "draft"),
                ("JX260828004", "演示客户丁", "演示广场玻璃改造工程", "2026-08-28", "delivered"),
                ("JX260810005", "演示客户戊", "演示大厦", "2026-08-10", "closed"))
        for no, customer, project, order_date, status in demo:
            conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                         " VALUES(?,?,?,?,?)", (no, customer, project, order_date, status))
        oid = conn.execute("SELECT id FROM orders WHERE order_no = 'JX260920001'").fetchone()["id"]
        for name, kind, mtime in (("演示合同.pdf", "contract", 1790000000.0),
                                  ("演示料单.xls", "material_list", 1789000000.0),
                                  ("演示编号图.dwg", "drawing", None)):
            conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind, mtime, size_bytes)"
                         " VALUES(?,?,?,?,?,?)", (oid, name, f"D:/演示/{name}", kind, mtime, 123456))
        conn.commit()
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        conn.close()


def _selftest_menus(window, QTimer) -> int:
    """自检时**真的**把几个弹出菜单 exec 一遍，用定时器关掉。返回弹了几个。

    2026-09-09 补。起因：Win7 版发出去之后用户报「点『更多』程序未响应、设置根本
    打不开」，而当时两个版本的测试都全绿——因为离屏用例一律 `_exec_dialogs = False`，
    **模态菜单这条路一次都没被真正调用过**。根因是 PySide2 上 `QMenu.exec` 别名丢了
    self（详见 packaging/win7/PySide6/_qt5_compat.py 文件头），一点就 0xC0000005。

    菜单是最容易被绑定差异咬到的地方（`QMenu.exec_` 在 PySide2 里是 staticmethod），
    所以把它放进自检：`tools/build_win7.ps1` 的冒烟闸门跑的就是 `--selftest`，
    这样同类问题在**出包那一刻**就被拦住，不会再等用户去发现。

    任何一个菜单弹不出来都直接抛，让自检失败——**别拿一个点不开菜单的包去发版**。
    名单见 `selftest_menu_targets`，`tools/win7_click_sweep.py` 用的是同一份。
    """
    from PySide6.QtWidgets import QApplication

    def close_popup() -> None:
        for _ in range(6):
            w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
            if w is None:
                break
            w.close()

    def exercise(fn) -> None:
        for ms in (120, 350, 800):
            QTimer.singleShot(ms, close_popup)
        fn()

    n = 0
    for _label, fn in selftest_menu_targets(window):
        exercise(fn)
        n += 1
    return n


def selftest_menu_targets(window) -> list:
    """要真 exec 一遍的弹出菜单名单：[(说明, 可调用对象)]。**取不到就抛**，不静默跳过。

    自检（`_selftest_menus`）与 Win7 排查（`tools/win7_click_sweep.py`）共用这一份
    （2026-09-24 收成一份：以前那边手抄四条、这边五条，改版时两边各改各的必然漏）。
    属性名写错就等于没测——第一版把 `_stage_bar` 写成了 `_stage`，结果用户报的那个菜单
    恰恰没被测到，所以缺一条就让自检失败。
    """
    # 2026-09-24 改版：阶段条（连同它的「更多」菜单）退休，换成侧栏的两个菜单——
    # 导航项右键（「在单独窗口打开」，双开窗口的入口搬到了这里）与头像菜单（关于 / 退出）
    sidebar = getattr(window, "_sidebar", None)
    targets = [
        ("侧栏『导航项右键』", sidebar, "show_nav_menu"),
        ("侧栏『头像菜单』", sidebar, "show_account_menu"),
        ("资源页『导入资料』", getattr(window, "_pages", {}).get("orders"),
         "_show_import_menu"),
        # 资源页改版（2026-09-24）新加的三个：「更多」（价目表、交付、台账、范围视图、客户资料）、
        # 「排序」（逐项可勾选，没用 QActionGroup——Win7 垫片的 QtGui 没转发它）、订单卡片的右键
        # （卡片右键、「···」、菜单键走的是同一份，这里从当前那张卡片弹一次）
        ("资源页『更多』", getattr(window, "_pages", {}).get("orders"), "_show_more_menu"),
        ("资源页『排序』", getattr(window, "_pages", {}).get("orders"), "_show_sort_menu"),
        ("资源页『卡片右键』", getattr(window, "_pages", {}).get("orders"), "show_card_menu"),
        # 资源页文件夹「AI收件箱」页签一行的右键（2026-09-28）：填写… / 确认 / 撤回 / 打开出处文件
        ("资源页『AI收件箱行右键』", getattr(window, "_pages", {}).get("orders"), "show_inbox_row_menu"),
        # 首页订单文件夹那一行的「排序」（与资源页同一份排法，首页自己弹菜单）
        ("首页『排序』", getattr(window, "_pages", {}).get("home"), "_show_sort_menu"),
        # 首页「你还可以」一张卡的右键（2026-10-26）：不显示这一张 / 管理…（不点任何一项）
        ("首页『你还可以』卡片右键", getattr(window, "_pages", {}).get("home"), "show_quick_menu"),
        # 首页会话框「收入文件夹」（2026-11-04）：追加进已有 / 新建文件夹；自检时框里没有附件，不点任何一项
        ("首页『收入文件夹』", getattr(window, "_pages", {}).get("home"), "show_into_folder_menu"),
        # 首页待办一行的右键（2026-12-12 用户第 7 条）：修改… / 完成 / 清掉提醒时间 / 去会话记录 / 删除；
        # 自检时没有条目，几项全灰也要真 exec 过
        ("首页『待办一行右键』", getattr(window, "_pages", {}).get("home"), "show_todo_menu"),
        # 核对页点核对框弹的「从哪儿选文件」（2026-09-11 新加的菜单，同样进闸门）
        ("核对页『点核对框』", getattr(window, "_pages", {}).get("check"),
         "show_box_menu"),
        # 核对页右上角「···」（2026-09-27 把「刷新 / 订单云文件夹 / 看已忽略 / AI 核对」四颗键
        # 收进一个菜单，右上角只剩「增加核对框」）：导入文件到这一单 / 刷新库里的核对结果 / 看已忽略的发现
        ("核对页『···』", getattr(window, "_pages", {}).get("check"), "show_page_menu"),
        # 整理页点左边那个「要转的文件」框弹的菜单（2026-09-15 转格式界面重做时新加）
        ("整理页『点要转的文件框』", getattr(window, "_pages", {}).get("format"),
         "_show_source_menu"),
        # 整理页转换队列一条的右键（2026-10-21）：对照 / 停止 / 拿掉；自检时队是空的，几项全灰也要真 exec 过
        ("整理页『队列右键』", getattr(window, "_pages", {}).get("format"), "show_queue_menu"),
        # 整理页「转出来的文件」下面「存进文件夹」（2026-11-23：中间「放进云文件夹」与右栏「存进云文件夹」并成这一颗，
        # 框里的文件与转出来的文件一起存）：存进本单 / 存进已有文件夹 / 新建文件夹；自检时页面上没有文件、没有当前单，不点任何一项
        ("整理页『存进文件夹』", getattr(window, "_pages", {}).get("format"), "show_folder_menu"),
        # 文件框里一份文件的右键「另存为…」（2026-10-26 用户「右键任何文件都可以跳出另存为功能」）：整理 / 核对 /
        # 报价页的文件框、眼睛新建文件夹那个框、明言AI 的文件卡片与首页附件弹的都是 `activity/save_as.popup` 这一份；
        # 自检时框是空的，那一项灰着也要真 exec 过
        ("整理页『文件框里一份文件的右键』",
         getattr(getattr(window, "_pages", {}).get("format"), "_src_box", None), "show_file_menu"),
        # 文件框空白处的右键「粘贴」（2026-11-24 用户「在所有可以放文件的框里加上黏贴功能」，`CheckDropBox.show_box_menu`）：
        # 设了 `paste_handler` 的框都是这一份；自检时剪贴板上没有文件，那一项灰着也要真 exec 过。AI审单那个框原先点一下直接开选文件窗、
        # 一个菜单都没有，所以拿它
        ("AI审单『文件框右键』",
         getattr(getattr(window, "_pages", {}).get("audit"), "_box", None), "show_box_menu"),
        # 眼睛的右键菜单（2026-09-23 补进闸门）：它从 2026-08-28 建起来那天起就没被
        # 任何一关真正 exec 过——`contextMenuEvent` 要一个事件对象，喂不进这份名单，
        # 所以另拆了 `show_menu()`。Win7 那次事故栽的正是「菜单从没被真正 exec 过」。
        # 2026-09-25 眼睛浮到桌面上（没有父控件的顶层窗），`window._eye` 这个名字照旧留着指它。
        ("眼睛的右键菜单", getattr(window, "_eye", None), "show_menu"),
        # 客户 / 会话记录两页的卡片「···」（2026-09-25 P8a）：自检时断网，列表是空的，
        # 两个菜单走的是「一张卡片都没有」那条路——全置灰、每项带理由，同样要真 exec 过
        ("客户页『卡片···』", getattr(window, "_pages", {}).get("customers"), "show_card_menu"),
        ("会话记录『卡片···』", getattr(window, "_pages", {}).get("meetings"), "show_card_menu"),
        # 页签右键（2026-09-28 第三轮第 1 条「拖页签分屏 / 多开」）：在左边分屏 / 在右边分屏 / 取消分屏 /
        # 开到单独的窗口 / 关掉这个页签。缺省从「首页」那一签弹（启动就有它；只有一签时分屏那两项是灰的，
        # 灰着也要真 exec 过）。单独窗口标题栏上那一枚签的右键是同一份菜单
        ("页签右键", window, "show_tab_menu"),
        # 侧栏「待办」页那棵树的右键（2026-10-12）：改… / 清掉提醒时间 / 去会话记录 / 删除；空清单时几项都灰着
        ("待办页『右键』", getattr(window, "_pages", {}).get("todos"), "show_tree_menu"),
        # 明言AI 输入框那一排的「模式切换」（2026-10-16 工作模式）：普通对话 / 总结规则 / 维护模式 / 人建的，
        # 下面「创建助手…」（2026-12-15 起由明言AI 带着建）与「改助手」「删除助手」两个子菜单
        ("明言AI『模式切换』", getattr(window, "_pages", {}).get("chat"), "show_mode_menu"),
        # 明言AI 做出来的那份文件卡片上「存进文件夹」（2026-12-03）：存进本单 / 存进已有文件夹 / 新建文件夹；
        # 自检时没有卡片、没有当前单，不点任何一项
        ("明言AI『文件卡片存进文件夹』", getattr(window, "_pages", {}).get("chat"), "show_card_folder_menu"),
        # 明言AI 输入框上面那一格「收入文件夹」（2026-12-14）：追加进已有 / 新建文件夹；自检时格里没有文件，不点任何一项
        ("明言AI『收入文件夹』", getattr(window, "_pages", {}).get("chat"), "show_tray_folder_menu"),
        # 报价页「要报价的文件」框（2026-10-22 报价页收成两块）：从电脑上选… / 清空；框空着时「清空」灰着
        ("报价页『要报价的文件』", getattr(getattr(window, "_pages", {}).get("pricing"), "_workbench", None),
         "_show_box_menu"),
        # 知识库「公司知识」的文件夹与标签（2026-11-08）：左边文件夹树一格的右键（新建文件夹 / 整理分类，或新建子文件夹 /
        # 改名 / 删除文件夹）、标签下拉的右键（改名 / 从所有页去掉）、列表一行的右键（多出「放进文件夹 / 加标签… /
        # 去掉标签 / 整理分类」）。自检时没有分类表里的东西，几项全灰也要真 exec 过
        ("知识库『文件夹树右键』", getattr(getattr(getattr(window, "_pages", {}).get("dict"), "_pages", None),
                                     "classify_pane", None), "show_tree_menu"),
        ("知识库『标签下拉右键』", getattr(getattr(getattr(window, "_pages", {}).get("dict"), "_pages", None),
                                     "classify_pane", None), "show_tag_menu"),
        ("知识库『公司知识行右键』", getattr(getattr(window, "_pages", {}).get("dict"), "_pages", None),
         "show_row_menu"),
    ]
    out = []
    for label, owner, attr in targets:
        if owner is None or not hasattr(owner, attr):
            raise RuntimeError(
                f"自检找不到「{label}」的入口（{attr}）——接口改名了？"
                "菜单没被真正点过，等于这道闸门是空的，先修这里。")
        out.append((label, getattr(owner, attr)))
    return out


def selftest_caption_pass(window) -> int:
    """把自绘标题栏三颗窗口键里**不关窗的那两颗**真点一遍（2026-09-28 真无边框）。返回点了几下。

    自检（`main()` 的 `--selftest`）与 Win7 排查（`tools/win7_click_sweep.py`）共用这一份，
    同 `selftest_menu_targets` 那条：两边各抄一份，改版时必有一边漏。
    离屏平台上窗框走的是 Qt 的退路（showMaximized / showNormal / showMinimized）——真 Windows 那条
    （WM_SYSCOMMAND、贴靠、最小化动画）只有 `tests/test_window_chrome_native.py` 在一扇从不显示的
    真窗上验得到。**关闭键不点**：这一关不许把窗关掉（关窗那道「有草稿才问」的闸门由用例与
    `win7_dialog_sweep.py` 的「壳层 标题栏关闭（有草稿）」管）。
    点完把窗口摆回原样（原先没显示就藏回去）。任何一步不对都抛——让自检失败，别拿一个点不动窗口键的包去发版。
    """
    bar = getattr(window, "_title_bar", None)
    caption = getattr(bar, "caption", None)
    if caption is None:
        raise RuntimeError("自检找不到自绘标题栏的窗口键（_title_bar.caption）——接口改名了？")
    was_hidden = window.isHidden()

    def expect(ok: bool, what: str) -> None:
        if not ok:
            raise RuntimeError(f"自绘标题栏：{what}")

    clicks = 0
    try:
        caption.max_button.click()
        clicks += 1
        expect(window.isMaximized() and caption.is_maximized(), "点了最大化键，窗口没最大化或者键没换成还原的样子")
        caption.max_button.click()
        clicks += 1
        expect(not window.isMaximized() and not caption.is_maximized(), "点了还原键，窗口没还原")
        caption.min_button.click()
        clicks += 1
        expect(window.isMinimized(), "点了最小化键，窗口没最小化")
    finally:
        window.showNormal()
        if was_hidden:
            window.hide()
    return clicks


def selftest_split_pass(window) -> int:
    """工作区左右分屏、开到单独的窗口、从单独的窗口收回半边、打开 AI 栏自动取消分屏——在壳层上真走一遍
    （2026-09-28 第三轮第 1 条）。返回走了几步。

    自检与 Win7 排查（`tools/win7_click_sweep.py`）共用这一份，同 `selftest_caption_pass` 那条。
    走的是拖放与页签右键背后**同一套动作**（`split_with` / `open_in_window` / `redock` / `unsplit`），
    不靠鼠标：自检的窗口没显示过，几何那一半（落在哪儿算什么）由 `tests/test_split_view_offscreen.py` 管。
    走完摆回原样（分屏取消、单独窗口收回、主格回到开始那一页）。任何一步不对都抛。
    """
    if getattr(window, "_split_ctl", None) is None:
        raise RuntimeError("自检找不到分屏（_split_ctl）——接口改名了？")

    def expect(ok: bool, what: str) -> None:
        if not ok:
            raise RuntimeError(f"分屏：{what}")

    start = window.current_page_key()
    steps = 0
    try:
        window._go("home")                                        # noqa: SLF001
        window._go("orders")                                      # noqa: SLF001
        expect(window.split_with("home", "left"), "首页摆不进左半")
        expect(window.visible_page_keys() == ["home", "orders"] and window.split_side() == "left",
               f"左右两格不对：{window.visible_page_keys()}")
        steps += 1
        window.open_ai_panel(focus=False)
        expect(not window.is_split(), "打开 AI 栏放不下两格，分屏却没取消")
        window.hide_ai_panel()
        steps += 1
        expect(window.split_with("format", "right"), "整理页摆不进右半")
        window.open_in_window("format")
        expect(window.windowed_pages() == ["format"] and not window.is_split(),
               "副格那一页开到单独的窗口之后，分屏没收掉")
        steps += 1
        expect(window.redock("format", "right"), "单独窗口里的那一页收不回右半")
        expect(window.split_page_key() == "format" and not window.windowed_pages(),
               "收回右半之后那扇窗还在，或者副格里不是它")
        steps += 1
        expect(window.unsplit("primary") and not window.is_split(), "取消分屏没成")
        steps += 1
    finally:
        if window.is_split():
            window.unsplit("primary")
        for key in list(window.windowed_pages()):
            window._windows[key].close()                          # noqa: SLF001
        if start:
            window._go(start)                                     # noqa: SLF001
    return steps


def selftest_tour_pass(window) -> int:
    """新手引导的气泡在壳层上真摆一遍（2026-10-11）：认门第一步指着侧栏「首页」、资源页第一步指着「导入资料」，
    「下一步」「知道了」真点、Esc 真按，走完气泡要收起、一个字都不记（自检关着 `seen.AUTO`，气泡平时根本不建，
    这一关就是它在 PySide2 上唯一会被建出来的地方）。返回走了几步。

    自检与 Win7 排查（`tools/win7_click_sweep.py`）共用这一份，同 `selftest_caption_pass` 那条。
    任何一步不对都抛——让自检失败，别拿一个气泡点不动的包去发版。
    """
    ctl = getattr(window, "_tour_ctl", None)
    if ctl is None:
        raise RuntimeError("自检找不到新手引导（_tour_ctl）——接口改名了？")
    return ctl.rehearse()


def _isolate_db_for_selftest() -> str:
    """自检与截图**绝不许碰生产库**：把缺省库指到临时目录并强制 engine=sqlite。返回那个目录。

    2026-09-11 的事故（必须留档，别再犯）：`--selftest` 会把每一页都建一遍，而接单页
    `refresh()` 里有「没有合同号的单自动补 LS 号」这条写操作——于是**一次自检把公司云库里
    84 张单的合同号改了**，改动本身是对的（用户要的就是这个），但它发生在一个「验证动作」里，
    在改动还没提交、没人复核的时候，而且当时三个会话都在跑自检，谁干的都分不出来。
    一个验证动作绝不该改生产数据。

    口径照 `tests/conftest.py::_isolate_real_database`（那条注释记的是同类事故：测试把
    24 条记录写进了开发机真库）。自检要验的是「每一页建得起来、QSS 加载得上、菜单弹得出来」，
    这些在空库上一样验得到，不需要真数据。
    （2026-10-23 只用订单号之后资源页刷新那条补号的写操作删了；隔离照旧——别的页面与将来的改动照样可能写库。）
    """
    import shutil
    import tempfile
    from pathlib import Path as _Path

    import bll.config as _cfg
    from bll.store import db as _db

    # 沙箱有意不在退出时删（出了事要能看），由下一次建沙箱之前收拾 6 小时以前的（2026-11-09：
    # 一个月攒了 3700 个、4 GB）。6 小时：别的会话一次跑几个小时的探针还在用它的那一份
    from bll import tempdirs as _tempdirs

    _tempdirs.prune("erpf-selftest-", 6 * 3600)
    sandbox = _Path(tempfile.mkdtemp(prefix="erpf-selftest-"))
    _db.default_db_path = lambda: sandbox / "erpf.db"
    _db.load_db_config = lambda: {"engine": "sqlite"}
    # 新手引导不冒（2026-10-11）：自检 / 截图读的 ui.yaml 退回模板、没有看过记录，不关的话每一页都会冒泡；
    # 气泡控件也跟着不建（`selftest_tour_pass` 自己 `rehearse()` 一遍）
    from bll.onboarding import seen as _seen

    _seen.AUTO = False
    # 更新公告（2026-12-07）：自检 / 截图不弹、不挂红点、不写 ui.yaml
    from bll import release_notes as _release_notes

    _release_notes.AUTO = False
    # 收件齐了后台先转合同草稿（2026-10-21）：自检 / 截图不排、不问模型
    from bll.formats import contract_draft as _contract_draft

    _contract_draft.AUTO = False
    # 小眼睛不自己眨（2026-11-02）：截图要可比，自检收尾时晚到的眨眼计时器不许再画
    from ui.widgets import eye_assistant as _eye_assistant

    _eye_assistant.EyeAssistant.BLINK_AUTO = False

    # **用户的界面配置也隔离**（2026-09-25 事故：只隔离了库，自检 / --shots / 探针脚本里切视图、存眼睛位置
    # 都直接写进了数据盘上真的 ui.yaml——P6 时真配置里凭空多了 `cards.view: rows`，P7 复核时一个探针把它
    # 覆盖成了 `eye: offset: [.inf, 0]`，用户的深色主题、字号、窗口大小全没了，程序也起不来）。
    # 读的还是用户那份（复制一份进沙箱：自检要能照见真配置上的毛病，这次正是靠它发现的），写只写沙箱。
    # 只复制 ui.yaml：账号、库口令、模型密钥那几份不往临时目录里留副本，缺了就退回仓库模板。
    cfg_box = sandbox / "config"
    cfg_box.mkdir(parents=True, exist_ok=True)
    try:
        real_ui = _cfg.user_config_dir() / "ui.yaml"
        if real_ui.is_file():
            shutil.copy2(real_ui, cfg_box / "ui.yaml")
    except OSError:
        pass
    # **数据盘根本身也换成沙箱**（2026-10-04「data_root 只认一处」）：凡是 `<data_root>/…` 的路径
    # 都从 `bll.config.data_root()` / `data_path()` 出，它们按模块属性现查 `_data_root`——换这一个，
    # 库、图纸缓存、取件缓存、归档目录、回执日志、凭据位置一并落沙箱。必须排在上面复制 ui.yaml
    # 之后（那一步读的是真配置）。下面几条逐个换的照旧留着：库还要钉死 sqlite（不连公司云库），
    # 断网与 mock 不是路径的事；`user_config_dir` 换成的 cfg_box 正是 `<沙箱>/config`，与这里一致。
    _cfg._data_root = lambda: sandbox
    _cfg.user_config_dir = lambda: cfg_box
    # 设置页「更换存储位置」记新位置的那一份小文件（2026-11-19，`%ProgramData%\\明言大脑电脑版`）：整台电脑共用，
    # 自检 / 截图里哪一下点到了也只写沙箱；读过的那一份忘掉（上面复制 ui.yaml 时照真的那一份读过一次）
    from bll import data_location as _data_location

    _data_location.DIR_OVERRIDE = sandbox / "programdata"
    _data_location._FROZEN.clear()  # noqa: SLF001
    # 首页待办栏的手写待办文件（2026-09-27 S5）：绑上 feed 那一下会读一次 `<data_root>/todos.json`，
    # 自检 / 截图一律读写沙盒里那一份，生产数据盘上的一个字节不碰
    from bll.todos import local_store as _todos

    _todos.path = lambda: sandbox / "todos.json"
    # AI 收件箱的本机缓存（2026-09-28）：资源页 / 首页一摆卡片就把各单的角标算好写进
    # `<data_root>/cache/inbox/orders.json`。当晚一次 `--shots` 真在生产数据盘上建出了这个目录
    # （里面是截图用的演示单 1～5）——它只认 `facts_store.cache_dir()` 这一个出口，换这里就全换了
    from bll.inbox import facts_store as _inbox_facts

    _inbox_facts.cache_dir = lambda: sandbox / "inbox_cache"

    # **导出目录与用户模板目录也落沙箱**（2026-09-25 P9 验收查出）：`bll.exports.export_root()` 与
    # `bll.exports_docx.templates_dir()` 一被调就在 `<data_root>` 下 mkdir——建窗口时设置页、交付页
    # 调前者，整理页摆「导出格式」下拉时经 `excel_layouts.load_layout` → `exports_contract.find_template`
    # 调后者。这台开发机上两个目录早就在、是空操作，换一台新机器跑自检就会在真数据盘上凭空建出
    # 空目录：验证动作不许在生产数据盘上留任何东西。必须在建窗口之前换（那几页 `from … import` 时
    # 拿到的就是这里换上的那一个）；用户自己放的合同模板读不到时渲染会退回随包那份，自检不渲染合同。
    import bll.exports as _exports
    import bll.exports_docx as _exports_docx

    def _sandbox_dir(name):
        def _get():
            path = sandbox / name
            path.mkdir(parents=True, exist_ok=True)
            return path
        return _get

    _exports.export_root = _sandbox_dir("exports")
    _exports_docx.templates_dir = _sandbox_dir("templates")

    # **明言大脑服务器也不去**（2026-09-25 P8a）：客户、会话记录两页一进页就去服务器取数，
    # 而自检 / 截图 / 两个 Win7 排查脚本都会把每一页 `_go` 一遍——验证动作不联网，更不许借着它
    # 往服务器上写。挡的是「拿登录凭证建 client」那一条路（`BrainClient.from_login`），
    # 两页于是如实显示屏蔽的原因。**不吞异常**：import 不进来就是真出错了，吞掉等于放行联网。
    from bll.brain.client import block_network

    block_network("自检与截图不联网，这里不去取明言大脑的数据。")
    # **下载服务器也不去**（2026-10-11 自动更新）：自检 / 截图不查有没有新版本（`service.AUTO` 关着，
    # `UpdateController.start()` 什么都不排），头像菜单「检查更新」那一条真 exec 时也挡在网络之前。同上不吞异常
    from bll.update import client as _update_client
    from bll.update import service as _update_service

    _update_service.AUTO = False
    _update_client.block_network("自检与截图不联网，这里不去看有没有新版本。")
    # 待办到点提醒（2026-10-12）：自检 / 截图不起计时器、不弹提醒小窗（`MainWindow.start_todo_reminders` 本来也只在
    # 真正启动那条路上调，这里再关一道：哪条用例顺手调了它也不弹）
    from activity import todo_reminder as _todo_reminder

    _todo_reminder.AUTO = False
    # 每天后台拿「已制合同」改规则（2026-10-19）：自检 / 截图不起定时器、不问模型、不交规则
    from bll.rules import contract_learn as _contract_learn

    _contract_learn.AUTO = False
    # 助手自己跑（2026-12-15）：自检 / 截图不起定时器、不开对话、不问模型
    from activity import agent_autorun as _agent_autorun

    _agent_autorun.AUTO = False
    # 订单助手（2026-12-09）：自检 / 截图不自动打开 AI 栏、不问模型要推荐
    from bll.order_assist import advise as _assist_advise
    from bll.order_assist import settings as _assist_settings

    _assist_settings.AUTO = False
    _assist_advise.ENABLED = False
    # 车间草稿本的同步（2026-12-02）：自检 / 截图不起定时器、不连 ERP、不往公司库写任务单
    from activity import shop_board as _shop_board

    _shop_board.AUTO = False
    # 进订单文件夹时后台核 ERP 里那几张单还在不在（2026-12-13）：自检 / 截图不起、不连 ERP、不改公司库
    from activity import erp_gone_check as _erp_gone_check

    _erp_gone_check.AUTO = False
    # ODA 官网也不去（2026-10-12 设置页「下载安装转换器」）：自检真点那颗键也挡在网络之前
    from bll.dwg import oda_install as _oda_install

    _oda_install.block_network("自检与截图不联网，这里不去 ODA 官网。")
    # 文档解析服务兜底也不交（2026-11-08，`bll/formats/parsex.py`）：模型钉成 mock 本来就挡住了，这里再断一道
    from bll.formats import parsex as _parsex

    _parsex.block_network("自检与截图不联网，这里不交文档解析服务。")
    # 直连 ERP 录订单也不连（2026-11-18，`bll/erp_api`）：哪一关真点了「录进 ERP…」，就会拿这台电脑存的 ERP 账号登真 ERP
    from bll.erp_api import session as _erp_session

    _erp_session.block_network("自检与截图不联网，这里不连 ERP。")
    # 侧栏「ERP」也不起（2026-10-15）：哪一关真点了它，开发机桌面上就弹出一个 Edge 窗口
    from bll import erp_web as _erp_web

    _erp_web.LAUNCH_ENABLED = False
    # 设置页「在文件管理器中显示」同理（2026-11-23）：自检、截图不往开发机桌面上弹资源管理器
    from bll import storage_move as _storage_move

    _storage_move.REVEAL_ENABLED = False
    # **模型也钉成 mock**（2026-10-12 发 0.17.0 前跑 Win7 弹窗关查出）：沙箱里没有 llm.yaml、退回仓库模板，模板里
    # mock 是关的——知识库「AI 规矩」页签一刷新就起规则体检线程，拿模板里的占位 key 真往模型服务发了一次请求
    # （窗口关得快，0.1 秒就断开）。同 conftest 会话级那一道：配置照读，只把 mock 旗钉上，`llm_client.chat` 见旗不打网。
    # 全仓取模型配置都走 `llm_client.load_llm_config`（`ai_review` 那条 2026-09-27 起也是），换这一处就全换了
    from bll.ai import llm_client as _llm_client

    _real_llm_cfg = _llm_client.load_llm_config

    def _mock_llm_cfg():
        try:
            cfg = dict(_real_llm_cfg() or {})
        except Exception:  # noqa: BLE001 - 配置读不出也照样 mock
            cfg = {}
        cfg["mock"] = True
        return cfg

    _mock_llm_cfg._selftest_mock = True
    if not getattr(_real_llm_cfg, "_selftest_mock", False):     # 用例里一条条调它，别一层层套下去
        _llm_client.load_llm_config = _mock_llm_cfg
    return str(sandbox)


def _tune_process() -> None:
    """两个进程级旋钮，必须在任何应用模块与 numpy 之前设（2026-10-04 卡顿排查，两套绑定都实测过）。

    - **GIL 让出间隔 5 毫秒 → 0.5 毫秒**：后台线程跑纯 Python 的解析（ezdxf 读图、pdfplumber 读 PDF、
      图纸转 PDF）时，界面线程每次从 Qt 回到 Python（卡片的 paint / data / sizeHint）都要等到下一次让出——
      卡片网格一次重绘从约 2 毫秒涨到 p95 46～95 毫秒、最长 185～381 毫秒，导入、拖进核对框、
      收件箱后台读文件那几十秒里滚动和悬停一卡一卡。设成 0.5 毫秒后 p95 3.7 毫秒（Win7 那套 6.1 毫秒），
      解析本身快慢在 -3%～+5% 之间。**不写进 tests / tools**：只管这个程序自己。
    - **OpenBLAS 只开一条线程**：一 import numpy（ezdxf、openpyxl、手画图描线都会带进来）它就按逻辑核数
      各起一条线程、每条先占约 32 MB 的提交内存（4 核约 110 MB、16 线程约 0.5 GB），而本程序一次
      矩阵运算都不做。`setdefault`：人自己设过环境变量就照他的。
    """
    import os

    try:
        sys.setswitchinterval(0.0005)
    except (AttributeError, ValueError):
        pass
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OMP_NUM_THREADS", "1")


def _set_app_icon(app) -> bool:
    """应用图标（2026-11-23，`tools/make_app_icon.py`）：设在 QApplication 上，之后建的每一扇窗（主窗口、单独的页面窗、
    对话框）与任务栏都取它。**必须在任何窗口显示之前设**（`window_chrome` 文件头：显示之后再设图标，没开合成时会把
    经典标题栏重画一遍）。图标文件不在（源码树里被删了）就照旧用 Qt 缺省的、不拦启动。返回设上了没有。"""
    try:
        from PySide6.QtGui import QIcon

        from ui.assets import APP_ICON_PATH

        if not APP_ICON_PATH.is_file():
            return False
        icon = QIcon(str(APP_ICON_PATH))
        if icon.isNull():
            return False
        app.setWindowIcon(icon)
        return True
    except Exception as exc:  # noqa: BLE001 - 图标设不上不许让程序起不来
        print(f"[main] 应用图标没设上：{exc!r}", file=sys.stderr, flush=True)
        return False


def main() -> None:
    _tune_process()
    selftest = "--selftest" in sys.argv
    shots = _shots_dir()
    if selftest or shots:
        # 离屏平台必须在 QApplication 创建前设置
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if selftest or shots:
        # **截图跑的是同一条路**：`_take_shots` 也把每一页 `_go` 一遍（深浅两套各一遍），
        # 接单页 refresh() 里那条「无号单自动补 LS 号」照样会写库。2026-09-11 只堵了
        # `--selftest`，截图这条一直开着——两者都是「验证动作」，都不许改生产数据。
        _isolate_db_for_selftest()      # 必须在建窗口之前——建页就会连库
    else:
        # 运行记录（2026-10-14，1.0 实战测试版前查缺补漏）：装出来的 exe 没有控制台，「只进日志」的那些话原先
        # 哪儿都没进。**只在真正启动这条路上接**——自检、截图是验证动作，不许往真数据盘写；接不上不拦启动
        try:
            from bll import runlog

            runlog.install()
        except Exception:  # noqa: BLE001 - 记日志这一步绝不能成为第二个故障点
            pass
        # 老机器的 ui.yaml 迁一次（2026-09-24 改版：浅色为缺省、老的眼睛缺省位置与旧引导文案交还）。
        # **只在真正启动这条路上迁**：自检与截图是验证动作，不许改用户配置——它们读的时候
        # 走 ui_theme() 照样按浅色显示，不需要先写文件。必须在 apply_app_styles 之前（它要读主题）。
        try:
            from bll.config import migrate_ui_config

            migrate_ui_config()
        except Exception:  # noqa: BLE001 - 迁不动就按老样子起，不拦启动
            pass
        # 更新公告从哪一版起记（2026-12-07，`bll/release_notes.py`）：升级上来的机器这一版的公告弹一次，新装的不弹。
        # **排在新手引导那一下之前**：那一下会给全新机器写 ui.yaml，排在后面的话全新机器就像用过的机器
        try:
            from bll.release_notes import mark_machine

            said = mark_machine()
            if said:
                print(f"[release_notes] {said}", file=sys.stderr, flush=True)
        except Exception:  # noqa: BLE001 - 记不下只是公告多弹或少弹一次，不拦启动
            pass
        # 老机器升级那一次把老用户标成「新手引导全看过」、新机器写一段空的（2026-10-11，`bll/onboarding/seen.py`）。
        # 同上，只在真正启动这条路上；它自己永不抛，回的那一句只进 stderr
        try:
            from bll.onboarding.seen import mark_existing_machine

            said = mark_existing_machine()
            if said:
                print(f"[onboarding] {said}", file=sys.stderr, flush=True)
        except Exception:  # noqa: BLE001 - 标不上只是老用户多看一遍引导，不拦启动
            pass

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from activity.main_window import MainWindow
    from bll.version import APP_NAME
    from ui.styles.loader import apply_app_styles

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    # Fusion 之后必须铺 QPalette（apply_app_styles 内部会做）：否则 QSS 没显式
    # 给背景的控件会掉进系统浅色，白字画在白底上（详见 ui/styles/palette.py）
    app.setStyle("Fusion")
    apply_app_styles(app)
    _set_app_icon(app)
    window = MainWindow()

    if shots:
        window.resize(1440, 900)
        window.show()
        app.processEvents()
        _take_shots(window, shots)
        QTimer.singleShot(0, app.quit)
        # 同真正启动那条路一样等后台线程停（2026-12-02）：逐页进门起的后台读（车间页那一趟就是）没跑完就退，
        # 进程析构还在跑的 QThread → 0xC0000409（全套测试八进程并行时自检子进程撞到过一次）
        _run_event_loop(app)
        return

    if selftest:
        # 逐页切换一遍，验证全部页面可建、QSS 可加载
        for key in window._pages:  # noqa: SLF001 - 自检允许触达内部页表
            window._go(key)  # noqa: SLF001
        n_menus = _selftest_menus(window, QTimer)
        # 自绘标题栏的最小化 / 最大化-还原（2026-09-28 真无边框）：走离屏退路真点一遍，关闭键不点
        n_caption = selftest_caption_pass(window)
        # 工作区左右分屏 / 开到单独的窗口 / 收回半边 / 打开 AI 栏自动取消分屏（2026-09-28 第三轮第 1 条）
        n_split = selftest_split_pass(window)
        # 新手引导的气泡真摆一遍、两颗键真点一遍（2026-10-11；AUTO 关着，什么都不记）
        n_tour = selftest_tour_pass(window)
        # 这一行保持**纯 ASCII**：它会被 tests/test_smoke.py 和 CI 当子进程输出读，
        # 掺中文就得看控制台代码页脸色（2026-09-09 加「弹出菜单」时把冒烟测试撑爆过）
        print("selftest ok:", ", ".join(window._pages),  # noqa: SLF001
              f"| menus ok: {n_menus}", f"| caption ok: {n_caption}", f"| split ok: {n_split}",
              f"| tour ok: {n_tour}")
        QTimer.singleShot(0, app.quit)
        _run_event_loop(app)    # 同上：等后台线程停了才退
        return

    window.show()

    def _first_enter() -> None:
        # 首页（启动页）的 on_enter 在 show 之后才发起（2026-09-24 改版）：建窗口不碰库，
        # 离屏测试与自检建窗口不许触发任何一页的 refresh（资源页那里有补 LS 号的写库）。
        # 阶段角标的第一次计算跟在首页进门**之后**（2026-09-25 切页卡顿那一轮：原先建窗口就连库算一次，
        # 窗口要等那次连库才画得出来）；自检与截图上面已经 return 了，碰不到这里
        window._go(window._start_page)  # noqa: SLF001
        # 阶段角标、待办栏阶段那几条、底栏统计：**一趟后台**、一条连接一起算（2026-10-04 卡顿与瘦身 W04：
        # 原先这里 `_refresh_stages()` 在界面线程上再连一次库，300 毫秒后底栏统计又连第三次、
        # 把同样三条 COUNT 再跑一遍——窗口一出来就僵 2.3 秒）
        # 不标首页文件夹为脏：它刚列过，库里没变（标了的话第一次回首页又在界面线程上重列一遍）
        window._request_stage_refresh(mark_dirty=False)  # noqa: SLF001
        # 换过存储位置之后第一次打开（2026-11-19 设置页「更换存储位置」）：底栏说一句换成了哪儿，只说一次
        window.say_storage_moved()
        # 第一次用的人：首页摆出来之后再认一圈门（2026-10-11 新手引导；看过的人这一句什么都不做）
        QTimer.singleShot(400, window._tour_ctl.start_if_first_run)  # noqa: SLF001
        # 更新之后第一次打开：弹一次这一版的公告（2026-12-07；看过的、新装的、引导正在冒的这一句什么都不做，红点照挂）
        QTimer.singleShot(1500, window.show_release_notes_if_new)

    QTimer.singleShot(0, _first_enter)
    # 没上云的文件本体补传（2026-09-12）：只在真正启动这条路上发起。自检与截图都在上面
    # 提前 return 了，碰不到它——**验证动作不许改生产数据**（2026-09-11 那次事故的口径）。
    QTimer.singleShot(window._SWEEP_DELAY_MS, window.start_blob_sweep)  # noqa: SLF001
    # 后台按本机使用记录总结「使用画像」进用户记忆（2026-10-08，`activity/profile_task.py`）：同上，只在真正启动这条路上
    # 起定时器——自检与截图上面已经 return 了；一天最多一次、到点了才起一条最低优先级的线程
    from activity.profile_task import ProfileScheduler

    window._profile_sched = ProfileScheduler(window)  # noqa: SLF001
    window._profile_sched.start()  # noqa: SLF001
    # 每天后台拿「已制合同」改转合同的规则（2026-10-19，`activity/contract_learn_task.py`）：同上，只在真正启动这条路上
    # 起定时器；一天最多一次、到点了才起一条最低优先级的线程，交上去的规则一律待确认
    from activity.contract_learn_task import ContractLearnScheduler

    window._learn_sched = ContractLearnScheduler(window)  # noqa: SLF001
    window._learn_sched.start()  # noqa: SLF001
    # 助手自己跑（2026-12-15，`activity/agent_autorun.py`）：同上，只在真正启动这条路上起定时器；到点的定时、
    # 进了新文件才起一条线程，开一个那个助手的对话照它的做法跑，要人确认的停下来等人回来
    from activity.agent_autorun import AutorunScheduler

    window._autorun_sched = AutorunScheduler(window)  # noqa: SLF001
    window._autorun_sched.start()  # noqa: SLF001
    # 车间草稿本（2026-12-02，`activity/shop_board.py`）：排单的人开着程序时，定时用他本人的 ERP 账号把生产任务单同步进公司库。
    # 同上，只在真正启动这条路上起定时器；不是排单的人、这台电脑没存 ERP 账号时一条线程都不起
    window.shop_board().start()
    # 待办到点提醒（2026-10-12，`activity/todo_reminder.py`）：同上，只在真正启动这条路上起——先把程序关着时
    # 过了点的弹出来，再对准下一个；自检与截图把 `todo_reminder.AUTO` 关着
    window.start_todo_reminders()
    # 应用内自动更新（2026-10-11，`activity/update_controller.py`）：同上，只在真正启动这条路上起——
    # 30 秒后在后台查一次，有新版本才问人；自检与截图把 `bll.update.service.AUTO` 关着
    window._update_ctl.start()  # noqa: SLF001
    # 换一张新的登录令牌（2026-09-29 知识库维护权限按人按公司分发）：管理员改了谁的权限，那人下次启动就生效。
    # 同上，只在真正启动这条路上发起；走网络，放守护线程，失败只记日志（旧令牌照用）
    import threading

    from PySide6.QtCore import QObject, Signal

    class _TokenRefreshed(QObject):
        """守护线程换完令牌之后通知界面线程（跨线程 emit 自动排队）。"""

        done = Signal()

    token_refreshed = _TokenRefreshed(window)
    # 新令牌里岗位（`f`）、能力、限制都可能变了：壳层按新身份重新开门关门（2026-11-02，`MainWindow.refresh_identity`
    # 逐页转调 `on_identity_changed`）。换没换成都刷一遍：刷的是本机凭证里现在这一份，没换成就是原样
    token_refreshed.done.connect(window.refresh_identity)

    def _refresh_then_tell() -> None:
        _refresh_login_token()
        try:
            token_refreshed.done.emit()
        except RuntimeError:
            pass                                  # 主窗口已经关了

    threading.Thread(target=_refresh_then_tell, daemon=True, name="refresh-login-token").start()
    # 底栏统计开机就刷一次（2026-09-15）：已并进上面 `_first_enter` 那一趟后台（2026-10-04 W04），
    # 不再另起 `QTimer.singleShot(300, refresh_footer_stats)`。不刷的话底栏会一直挂着「正在读取统计…」
    # ——那一趟连不上库时照样把原因写到底栏上。
    sys.exit(_run_event_loop(app))


def _run_event_loop(app) -> int:
    """跑事件循环；循环停了之后**再等一次明言大脑的后台任务全停**，返回退出码。

    2026-09-25 P8a 第二轮复核 C32：closeEvent 里的 `wait_all(None)` 只盖得住「关窗那一刻已经在跑的」
    任务。任务的 done 是排队送到主线程的，closeEvent 返回之后事件循环还会把它交给页面，页面照常收尾、
    又起一个新任务；紧接着循环停了、`sys.exit` 退出进程，那条 QThread 还在跑 → qFatal（0xC0000409）。
    壳层那边另有「正在退出」开关（`brain_tasks.begin_quit`）挡住新任务，这里兜住开关打开之前漏进来的。
    不设时限：上限由请求自己的超时兜着（同 closeEvent 那一处）。
    """
    rc = app.exec()
    from activity import brain_tasks, upload_tasks

    brain_tasks.wait_all(None)
    # 上传 / 导入任务同一条理由（2026-09-27 #13b）：页面 on_done 里起的新任务可能漏过 closeEvent 那一次等
    upload_tasks.wait_all(None)
    # 页面自己起的 QThread 同一条理由（2026-10-04 卡顿排查实锤的闪退）：closeEvent 已经等过一遍，
    # 关窗之后排队送到的 done 里可能又起了一条，进程退出时它还在跑就是 0xC0000409
    try:
        from activity.main_window import stop_child_threads

        for widget in list(app.topLevelWidgets()):
            stop_child_threads(widget)
    except Exception as exc:  # noqa: BLE001 - 收尾这一步不许再抛
        print(f"[main] 退出前等后台线程出错：{exc!r}", file=sys.stderr, flush=True)
    # 装新版本（2026-10-11 自动更新）：人在「安装新版本」上点了「安装」，主窗口把命令留在 `_pending_update` 上、
    # 自己关掉；**到这里线程都等完了才起安装器**（`launcher.spawn` 是全仓唯一起子进程的地方），
    # 早一步起的话安装器会撞上还在跑的下载线程与还没放开的文件
    try:
        pending = None
        for widget in list(app.topLevelWidgets()):
            take = getattr(widget, "take_pending_update", None)
            if callable(take):
                pending = take() or pending
        if pending:
            from bll.update import launcher

            launcher.spawn(*pending)
    except Exception as exc:  # noqa: BLE001 - 同上，收尾这一步不许再抛
        print(f"[main] 起安装程序出错：{exc!r}", file=sys.stderr, flush=True)
    return rc


def _crash_log_path() -> Path:
    """启动出错时详情写到哪儿。

    首选数据盘（`<data_root>/启动出错.log`），读不出来就退到程序目录——
    **这条路上不许再抛第二个异常**，第二个异常会把第一个吃掉，
    而第一个才是人要看的那个。

    **自检与截图（`--selftest` / `--shots`）一律写系统临时目录**（2026-09-25）：那两条是验证动作，
    验证动作不许碰真数据盘（P9 已经查出过第四回）。当天一次自检因为 PYTHONPATH 串进了 Win7 的
    PySide2 垫片而起不来，这一段就往真数据盘的 `启动出错.log` 里追加了一条——而那份日志是厂里
    机器真起不来时给人看的，混进一条开发机上的假事故，下次就不知道哪条是真的。
    路径照样印在屏幕上（`_say_startup_failed`），找得到。
    """
    if "--selftest" in sys.argv or "--shots" in sys.argv:
        import tempfile

        return Path(tempfile.gettempdir()) / "明言大脑电脑版-自检出错.log"
    try:
        from bll.config import data_root

        root = data_root()
        if root.is_dir():
            return root / "启动出错.log"
    except Exception:      # noqa: BLE001 - 配置本身坏了也要留下日志
        pass
    return SRC / "启动出错.log"


def _write_crash_log(exc: BaseException) -> str:
    """把堆栈与环境写进日志，返回日志路径（写不下去就返回空串）。

    堆栈只进日志，不给用户看（铁律 6）。
    """
    import platform
    import traceback

    path = _crash_log_path()
    try:
        # **这个 import 必须在 try 里**：坏掉的很可能正是 bll 那一层（缺依赖、装坏了），
        # 放外面的话记日志这一步自己先抛，就又回到「一个字都不留」——
        # 那正是这段代码要治的病。取不到就退回本机时间并标明。
        try:
            from bll.clock import now_str        # 业务时间一律北京时间
            when = now_str()
        except Exception:      # noqa: BLE001
            import datetime
            when = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + "（本机时间）"
        lines = [
            "=" * 60,
            f"启动失败 {when}",
            f"python  {sys.version}",
            f"系统    {platform.platform()}",
            f"入口    {sys.executable}",
            f"参数    {' '.join(sys.argv[1:]) or '（无）'}",
            f"工作目录 {Path.cwd()}",
            "-" * 60,
            "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
        ]
        with open(path, "a", encoding="utf-8") as fh:      # 铁律 7：显式 utf-8
            fh.write("\n".join(lines) + "\n")
        return str(path)
    except Exception:      # noqa: BLE001
        return ""


def _say_startup_failed(log_path: str) -> None:
    """告诉用户「没起来，原因写在这儿」。

    **不用 QMessageBox**：启动失败时坏掉的很可能正是 Qt 那一层，再去构造一个
    Qt 弹窗要么第二次崩、要么直接挂住（PySide2 + offscreen 上 `exec()` 必段错误，
    CLAUDE.md 有留档）。这里走 Win32 原生弹窗，不依赖任何已加载的库。
    `启动.bat` 用的是 pythonw，没有控制台——不弹这一下，用户那边就真的是
    「双击了，什么都没发生」。
    """
    # 只说没起来、详情写在哪儿（结果 + 数据）。2026-09-28 铁律 12：原先后面接「可以先试：把这份日志发给
    # 管理员，或者双击「启动（看报错）.bat」再起一次…」，是下一步，删了（那个 bat 照旧在源码目录里）
    where = f"\n\n详情已经写到：\n{log_path}" if log_path else ""
    # 名字**写字面量**、不从 bll.version 取：走到这儿时坏掉的很可能正是 bll 那一层
    # （tests/test_rename.py 锁着它与 APP_NAME 一致）
    said = "明言大脑电脑版 没能启动。" + where
    print(said, file=sys.stderr)
    if _has_console():
        return            # 看得见就够了，不必再弹一下
    try:
        import ctypes
        import threading

        def _pop() -> None:
            # 0x10 = 错误图标，0x1000 = 置顶（pythonw 起的进程没有前台窗口）
            ctypes.windll.user32.MessageBoxW(0, said, "明言大脑电脑版", 0x10 | 0x1000)

        # **跑在守护线程上、等一阵就放行**：MessageBoxW 是阻塞的，而
        # `_has_console()` 在自动化壳里起的 python.exe 上同样返回 False（实测），
        # 真让它无限等下去，一次无人值守的跑批就被这个弹窗焊死了
        # ——本仓最不想再有的就是「点了没反应」。人看得见就够久，看不见也不许卡住。
        t = threading.Thread(target=_pop, daemon=True)
        t.start()
        t.join(600)
    except Exception:      # noqa: BLE001 - 非 Windows 或 user32 取不到
        pass


def _refresh_login_token() -> None:
    """启动时在后台换一张新的 gls1 令牌（`bll.auth.service.refresh_token`）。一个字都不上屏。

    换完接着刷一次规则与知识的本机快照（`bll.knowledge.startup.warm`，2026-09-30；原先还迁一次旧的转换规则，
    2026-10-05 随迁移整条链删了）——放在换令牌**之后**，是因为连公司库要过登录闸门，新令牌才作数。"""
    try:
        from bll.auth.service import refresh_token

        ok, said = refresh_token()
        if not ok and said:
            print(f"[auth] 启动时换令牌没成：{said}", file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001 - 换不成旧令牌照用，绝不拖垮启动
        print(f"[auth] 启动时换令牌出错：{exc!r}", file=sys.stderr, flush=True)
    try:
        from bll.knowledge.startup import warm

        warm()
    except Exception as exc:  # noqa: BLE001 - 规则与知识的后台动作绝不拖垮启动
        print(f"[knowledge] 启动时的后台动作出错：{exc!r}", file=sys.stderr, flush=True)


def _has_console() -> bool:
    """这个进程有没有控制台。

    **弹不弹窗就看它**：pythonw / 打包出来的 exe 没有控制台，stderr 整个丢掉，
    不弹就是「双击了什么都没发生」；有控制台时话已经印在那儿了，不必再弹。

    **它不是「是不是人在看」的可靠判据**（2026-09-17 实测）：从自动化壳里起的
    `python.exe` 同样没有控制台窗口，这里一样返回 False。所以弹窗那一侧另外
    做了「守护线程 + 等一阵就放行」的兜底，别指望这个函数把自动化全挡掉。
    """
    if "--selftest" in sys.argv or "pytest" in sys.modules:
        return True       # 验证动作一律当成看得见，绝不弹窗
    try:
        import ctypes

        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except Exception:      # noqa: BLE001 - 非 Windows
        return True


if __name__ == "__main__":
    # 2026-09-17 用户报「应用重启不出来了」时查实：这里原先一个 except 都没有、
    # 一行日志都不写，而 `启动.bat` 用的 pythonw 没有控制台、stderr 直接丢掉
    # ——启动路上出任何错，进程就这么没了，**不留一个字**。那种形态下
    # 「为什么起不来」在设计上就问不出来，同 data_root 那条「全程没有一句话
    # 说过这不是云库」是一族（铁律 6）。
    try:
        main()
    except (SystemExit, KeyboardInterrupt):
        raise              # 这两个是正常退出（sys.exit / Ctrl+C），不是崩溃，别记成事故
    except BaseException as exc:               # noqa: BLE001 - 其余一切都要留下痕迹
        _say_startup_failed(_write_crash_log(exc))
        sys.exit(1)
