"""交付页：把要给车间/客户的东西**导出到指定文件夹**（用户反馈 v0.4 第 5 条）。

原话：「接单和交付页面不该是同一个，接单是从链接的文件夹中拉取，交付是输出到
指定文件夹」。此前交付阶段落在订单页上（STAGE_PAGES["deliver"]="orders"），
导出按钮也挤在台账头部——职责混在一起。现在分家：

- **接单**（订单页）：台账 + 从客户资料源拉取导入；
- **交付**（本页）：四条导出出口 + 导出历史 + 导出目录管理。

价格口径照抄订单页的两道闸（别混）：提料分单是「下车间版」按定义无价格；
带价版才查账号权限 `can_see_price`，无权限**不藏按钮、只灰着**（2026-09-28 铁律 12 起
灰着不说为什么——原先的文字后缀「（无权限）」与悬停里的原因一并删了）。
导出历史读 `files` 里 doc_kind='export' 的登记（`register_export` 落的），
交付阶段的完成判定（`bll/workflow/stages._stage_deliver`）数的就是它。

2026-09-24 并页（P5）：交付不在侧栏上了，收在「资源」下面（`activity/nav_map.FOLDED_OWNER`）。
这里的三条导出都是**全库导出**，不按单分（`bll/exports.py` 取数不带 material_list_id），
所以不许把它说成「这一单的交付物」。同一笔顺手补的三处：
- 「导出带价料单」灰着时悬停说为什么——**2026-09-28 铁律 12 推翻**：灰着就是灰着，不说为什么；
- 「生成合同文书」带上资源里当前那一单的 `order_id`——原先不带，表单那边就按
  「库里最新建的那一单」预填，人正对着哪一单它不管，也不说（点了之后提示条上照实说按哪一单预填，
  那是这一下的结果）；
- 原先那颗「改导出目录」改成「看导出落点」——**2026-09-28 铁律 12 整颗删了**：它只是跳到设置页
  「高级」，是一颗只为指路的键。
"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from activity._base import PageActivity
from bll import errtext
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.note_line import NoteLine
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import item_data_tip
from ui.widgets.wrap_row import WrapRow

#: 导出记录的类型名、空着那一句、表头、那三条导出与「生成合同文书」的说法只此一处：`bll/exports_flow.py`
#: （2026-10-26 网页版第 2 期挪过去，网页版交付页同一份），这里转引。「类型」那一格从此按文件后缀说
#: （登记时 kind 一律是 export，原先照原样把英文码摆在那一列上）
from bll.exports_flow import HISTORY_COLUMNS as _HISTORY_COLUMNS  # noqa: E402
from bll.exports_flow import NO_EXPORTS as _NO_EXPORTS  # noqa: E402


class DeliverActivity(PageActivity):
    page_key = "deliver"
    page_title = "交付"

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._dir_label = NoteLine("")
        self._dir_label.setObjectName("deliverDir")          # 导出落点（数据）
        head.addWidget(self._dir_label)
        # 「打开导出目录」2026-09-15 删（用户「所有链接本地盘的接口全都弃用」）：导出产物登记进
        # files 并上云，从下面的历史表双击就能打开，本机目录不再是入口。
        # 之后那颗「改导出目录 / 看导出落点」只是跳到设置页「高级」，2026-09-28 铁律 12
        # （只为指路的键删掉）整颗删了；导出落点就写在左边这一格里（数据）
        layout.addLayout(head)

        # 四条导出出口（按钮只写名字，悬停说明 2026-09-28 铁律 12 删了）；放不下就折行（2026-12-02：排成一行加上页边要 620，
        # 超过工作区下限 600）
        bar = WrapRow(spacing=10)
        plain = QPushButton("导出提料分单")
        set_btn_role(plain, "primary")
        plain.clicked.connect(lambda: self._export_material(with_price=False))
        bar.addWidget(plain)
        self._plain_btn = plain              # 后台导出跑着时灰着（2026-10-04 W05）
        self._priced_btn = QPushButton("导出带价料单")
        set_btn_role(self._priced_btn, "ghost")
        self._priced_btn.clicked.connect(lambda: self._export_material(with_price=True))
        bar.addWidget(self._priced_btn)
        sheets = QPushButton("导出生产任务单")
        set_btn_role(sheets, "ghost")
        sheets.clicked.connect(self._export_task_sheets)
        bar.addWidget(sheets)
        self._sheets_btn = sheets
        self._contract_btn = QPushButton("生成合同文书")
        set_btn_role(self._contract_btn, "ghost")
        self._contract_btn.clicked.connect(self._open_contract_form)
        bar.addWidget(self._contract_btn)
        layout.addLayout(bar)

        cap = QLabel("导出历史")
        cap.setProperty("class", "panelCaption")
        layout.addWidget(cap)

        self._table = QTableWidget(0, len(_HISTORY_COLUMNS))
        self._table.setHorizontalHeaderLabels(_HISTORY_COLUMNS)
        # 这是什么、怎么用：2026-09-25 从常驻备注挪进表的 tooltip，2026-09-28 铁律 12 连 tooltip 也删了；
        # 底下那条提示只写动作的结果
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._table)
        self._rows: list[dict] = []
        menu = install_row_menu(
            self._table, kind="file", label="导出记录",
            row_getter=lambda i: self._rows[i] if 0 <= i < len(self._rows) else None,
            on_result=lambda t: self._hint.setText(t))
        menu.ask_ai.connect(self.ask_ai)
        self._table.itemDoubleClicked.connect(self._open_row)
        layout.addWidget(self._table, stretch=1)

        self._hint = QLabel("")
        self._hint.setObjectName("deliverHint")              # 动作的结果与「没有导出记录」（铁律 12）
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        #: 上一回 refresh 写在提示行上的状态（「没有导出记录」/ 开库失败）；不再成立时由下一回 refresh 收回
        self._state_said = ""
        self._db_why = ""
        wire_button_cursors(self)

    # ------------------------------------------------------------ 数据

    def on_leave(self) -> None:
        """离开本页：还在后台取的导出记录取回来不再打开（`file_fetch.supersede`，2026-10-04 复核）。"""
        from activity.file_fetch import supersede

        supersede(self)

    def refresh(self) -> None:
        from bll.exports import export_root
        from bll.store import db

        try:
            self._dir_label.setText(f"导出到:{export_root()}")
        except OSError:
            self._dir_label.setText("导出目录建不出来")
        # 权限不看库：放在连库之前，库打不开时带价那颗也照样灰着（原先权限只在列完历史之后才同步，
        # 库一打不开，带价那颗就一直亮着）
        self._sync_price_permission()
        try:
            conn = db.connect()
        except OSError as exc:
            self._state_said = f"打不开数据库:{errtext.said(exc)}"
            self._hint.setText(self._state_said)
            self._db_why = errtext.said(exc)
            return
        self._db_why = ""
        try:
            from bll.exports_flow import export_history

            # 只看标过「信息收集完全」的文件夹的账号（2026-10-20）：只列挂在已确认的单上的导出文书
            # （`bll/exports_flow.export_history`，网页版交付页同一份）
            rows = export_history(conn)
        finally:
            conn.close()
        self._rows = rows
        self._table.setRowCount(len(rows))
        # files 行显示成什么名字只此一份：`bll.ai.tools.name_of`（归档名 → 原始路径名 → 云端对象键最后一截；
        # 2026-10-04 第五波合并）。原先这里只看 src_path，与资源页、AI 不是同一个取法——src_path 空着、
        # 只有云端对象键的行，名字那一栏就是空的
        from bll.exports_flow import history_cloud, history_values

        for i, r in enumerate(rows):
            for c, value in enumerate(history_values(r)):
                item = QTableWidgetItem(str(value))
                if c == 2:
                    # 悬停是这份文件的云端状态（数据：对象键，或还没上云），
                    # 不再显示导出那一刻的本机路径（2026-09-15）
                    item_data_tip(item, history_cloud(r))
                self._table.setItem(i, c, item)
        self._table.resizeColumnsToContents()
        if not rows:
            # 空着只说事实（2026-09-28 铁律 12）
            self._state_said = _NO_EXPORTS
            self._hint.setText(_NO_EXPORTS)
            return
        if self._state_said and self._hint.text() == self._state_said:
            # 那句（没有导出记录 / 打不开数据库）已经不成立了，别挂着（同报价页 `_NO_ORDERS`）；
            # 那一行上是动作的结果时不碰它
            self._hint.setText("")
        self._state_said = ""

    def apply_params(self, params: dict) -> str:
        why = getattr(self, "_db_why", "")
        if why:
            # 这句会回给 AI 转述给用户：库没打开就不能说「还没有导出记录」（2026-09-15）
            return f"已打开交付页，但列不出导出历史：打不开数据库——{why}"
        n = self._table.rowCount()
        return (f"已打开交付页，导出历史共 {n} 条。" if n
                else "已打开交付页，还没有导出记录。")

    # ------------------------------------------------------------ 动作

    def _sync_price_permission(self) -> None:
        """带价版按权限灰着（不藏入口；口径与原订单页一致）。

        **灰着不说为什么**（2026-09-28 铁律 12 推翻 2026-09-24 那条「灰着一定要说为什么」）：
        原先按钮文字后缀「（无权限）」与悬停里的原因（没登录 / 等级不够 / 判不出）一并删了。
        闸门本身一个字没松：判不出权限照旧按无权限处理（fail closed，铁律 3），原因进日志。
        """
        try:
            from bll.auth.service import can_see_price

            allowed = can_see_price()
        except Exception as exc:  # noqa: BLE001 - 鉴权模块出问题时按保守处理
            allowed = False
            print(f"[deliver] 看价权限判定失败，按无权限处理: {exc!r}", file=sys.stderr, flush=True)
        self._priced_btn.setEnabled(allowed)

    def _contract_target(self) -> tuple[int | None, str]:
        """「生成合同文书」这一次按哪一单预填：(order_id 或 None, 一句中文)。

        交付页自己不记当前单（页面之间不互相引用），经壳层 `order_context()` 取资源里当前那一单
        ——与整理页「存为本单料单」、核对页「从这一单的文件里选」同一份判据。
        没有当前单时表单那边会按库里最新建的那一单预填（`form_flow.open_form`），点了之后把它说出来
        （那是这一下的结果；2026-09-28 起不再写进按钮的悬停，也不接「要换一单先到资源里点中」的下一步）。
        """
        from bll.exports_flow import contract_target_said

        ctx = self.order_context()
        oid = ctx.get("order_id")
        if isinstance(oid, int) and not isinstance(oid, bool):
            return oid, contract_target_said(oid, str(ctx.get("order_no") or ""))
        # 「当前单」2026-09-28 起是资源里**点进去**的那个文件夹（单击只是选中），措辞跟着说「打开」
        return None, contract_target_said(None)

    def _open_contract_form(self) -> None:
        """带上当前单的 id 开合同表单（2026-09-24）。原先只发 {"form": "contract"}，表单那边拿不到
        单就取库里最新的一单，人正对着哪一单它不管、也一句不说。"""
        oid, said = self._contract_target()
        params: dict = {"form": "contract"}
        if oid is not None:
            params["order_id"] = oid
        self._hint.setText(said)
        self.go("form", params)

    def _open_row(self, item: QTableWidgetItem) -> None:
        """双击一条导出记录：**按 file_id 取件**再打开（2026-09-15）。

        原先直接 `open_file(src_path)`——那是导出那一刻写文件的本机路径，换台机器、
        改过导出目录、数据盘搬过家就是「文件已经不在了」，而这一行明明带着 id、本体在云端。

        2026-10-04 卡顿与瘦身 W05：取件挪到后台线程（`activity/file_fetch.fetch_then`，与资源页
        双击、表格右键同一份），取回来再交给系统程序。
        2026-12-16 起取回来进右半屏那扇预览窗（用户「双击任何文件以后默认半屏预览」，`activity/file_preview`）：
        表格与文字在取件那条后台线程里就读好；CAD 与认不出的照旧交给 CAD 程序 / 系统程序。
        """
        from activity.file_fetch import fetch_then
        from activity.file_preview import prepare

        i = item.row()
        if not (0 <= i < len(self._rows)):
            return
        row = dict(self._rows[i])
        if row.get("id") is None:
            self._hint.setText("这一条没有带库里的编号，没法取件。")
            return
        from bll.ai.tools import name_of            # 一条 files 行显示成什么名字只此一份（同上面填表那一格）

        name = str(name_of(row) or "")

        def ready(path: str, note: str, extra) -> str:
            from activity.file_preview import show_preview

            said = show_preview(self.dialog_parent(), path, name=name,
                                exec_=bool(getattr(self, "_exec_dialogs", True)),
                                prepared=extra if isinstance(extra, tuple) else None)
            return f"{note} {said}".strip() if note else said

        fetch_then(self, row, ready, say=self._hint.setText, prepare=prepare)

    def _export_material(self, *, with_price: bool) -> str:
        from bll.exports_flow import material_said

        def write(conn):
            from bll.exports import export_material_list

            # export_material_list 内部已 register_export（W4·A5），这里不再重复登记
            return export_material_list(conn, with_price=with_price)

        return self._run_export(write, lambda path: material_said(with_price, path))

    def _export_task_sheets(self) -> str:
        from bll.exports_flow import sheets_said

        def write(conn):
            from bll.exports import export_task_sheets

            return export_task_sheets(conn)      # 内部已 register_export

        return self._run_export(write, sheets_said)

    def _run_export(self, write, said_of) -> str:
        """三条导出共用：取数、写文件、登记上云整趟在 `upload_tasks.run_task` 里（2026-10-04 卡顿与瘦身
        W05：原先界面线程上 2.3～2.6 秒 + 上云时间）。跑着时三颗导出键都灰着，跑完按权限复原；
        每一句结果与原先逐字相同，后面如实接一句上没上成云（在任务里按登记的那一行查）。
        `upload_tasks.SYNC` 时当场跑完、返回结果那句话。"""
        from activity import upload_tasks
        from activity.file_fetch import export_in_cloud, plain_failure, quitting
        from bll.exports_flow import cloud_suffix, export_db_failure, export_failure

        if getattr(self, "_export_running", False):
            return ""
        label = "正在导出"

        def job(conn, _report):
            try:
                path = write(conn)
            except (ValueError, OSError) as exc:
                # 没导成那一句只此一处：`bll/exports_flow.export_failure`（网页版交付页同一份）
                return None, export_failure(exc), False
            return (str(path), export_in_cloud(conn, path)), "", True

        outcome: list = []

        def on_done(payload, note, _ok):
            self._set_export_busy(False)
            if quitting():
                return                               # 程序正在退出：不再连库刷新（2026-10-04 复核）
            if not isinstance(payload, tuple):
                if isinstance(payload, list):       # 没跑成：连不上库（DbUnavailable 的中文原因）/ 出错
                    said = plain_failure(note, label, "导出")
                    head = "导出没做成："
                    if said.startswith(head):
                        why = said[len(head):]
                        # 原因本身就是「打不开数据库」（UploadTask 连库抛了非 OSError）时不再叠一遍
                        # （`bll/exports_flow.export_db_failure`，网页版交付页同一句）
                        said = export_db_failure(why)
                else:
                    said = note
                said = said or "没有导出。"
                self._hint.setText(said)
                outcome.append(said)
                return
            path, in_cloud = payload
            said = said_of(path) + cloud_suffix(in_cloud)
            self._after_export(said)
            outcome.append(said)

        self._set_export_busy(True)
        try:
            upload_tasks.run_task(self, job, label=label, on_done=on_done)
        except Exception as exc:  # noqa: BLE001 - 起不了任务也不能让三颗键永远灰着
            print(f"[deliver] 导出起不了后台任务: {exc!r}", file=sys.stderr, flush=True)
            on_done([], f"{label}时出错了。", False)
        if outcome:                                  # 当场跑完了（SYNC）
            return outcome[0]
        said = "正在导出……"
        self._hint.setText(said)
        return said

    def _set_export_busy(self, busy: bool) -> None:
        self._export_running = bool(busy)
        for name in ("_plain_btn", "_sheets_btn"):
            btn = getattr(self, name, None)
            if btn is not None:
                btn.setEnabled(not busy)
        if busy:
            self._priced_btn.setEnabled(False)
        else:
            self._sync_price_permission()          # 带价那颗按权限复原，不一律点亮

    def _after_export(self, msg: str) -> None:
        self.refresh()
        self._hint.setText(msg)
        self.notify_stage_changed()
