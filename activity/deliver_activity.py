"""交付页：把要给车间/客户的东西**导出到指定文件夹**（用户反馈 v0.4 第 5 条）。

原话：「接单和交付页面不该是同一个，接单是从链接的文件夹中拉取，交付是输出到
指定文件夹」。此前交付阶段落在订单页上（STAGE_PAGES["deliver"]="orders"），
导出按钮也挤在台账头部——职责混在一起。现在分家：

- **接单**（订单页）：台账 + 从客户资料源拉取导入；
- **交付**（本页）：四条导出出口 + 导出历史 + 导出目录管理。

价格口径照抄订单页的两道闸（别混）：提料分单是「下车间版」按定义无价格；
带价版才查账号权限 `can_see_price`，无权限**不藏按钮**、标注说明（公司文案惯例）。
导出历史读 `files` 里 doc_kind='export' 的登记（`register_export` 落的），
交付阶段的完成判定（`bll/workflow/stages._stage_deliver`）数的就是它。

2026-09-24 并页（P5）：交付不在侧栏上了，收在「资源」下面（`activity/nav_map.FOLDED_OWNER`）。
这里的三条导出都是**全库导出**，不按单分（`bll/exports.py` 取数不带 material_list_id），
所以不许把它说成「这一单的交付物」。同一笔顺手补的三处：
- 「导出带价料单」灰着时**悬停说为什么**（没登录 / 等级不够 / 判不出），原先理由只写在按钮
  文字后缀「（无权限）」里（改版前留档 §3.5、§五-1 点名的缺口）；
- 「生成合同文书」带上资源里当前那一单的 `order_id`——原先不带，表单那边就按
  「库里最新建的那一单」预填，人正对着哪一单它不管，也不说；
- 原先那颗「改导出目录」：设置页「高级」里的导出目录选择器 2026-09-15 就删了
  （导出固定落 <数据盘>/exports 并登记上云），按钮字面与悬停说的都是做不到的事，改成照实说。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from activity._base import PageActivity
from ui.styles.loader import mark_table, set_btn_role, wire_button_cursors
from ui.widgets.table_menu import install_row_menu

#: 导出记录 kind → 中文（登记时 register_export 写的 kind）
_EXPORT_KIND_ZH = {
    "export_xlsx": "表格", "export_csv": "表格(CSV)", "export_docx": "文书",
    "export_pdf": "PDF", "export_dxf": "图纸",
}


class DeliverActivity(PageActivity):
    page_key = "deliver"
    theme_key = "order"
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
        self._dir_label = QLabel("")
        self._dir_label.setProperty("class", "infoText")
        head.addWidget(self._dir_label)
        # 「打开导出目录」2026-09-15 删（用户「所有链接本地盘的接口全都弃用」）：导出产物登记进
        # files 并上云，从下面的历史表双击就能打开，本机目录不再是入口。
        # 这一颗原先叫「改导出目录」、悬停写「在设置页的「高级」组里选」——那个选择器同日也删了，
        # 设置页「高级」里现在只**列着**导出落点。字面照实改（2026-09-24），去处不变
        change_dir = QPushButton("看导出落点")
        set_btn_role(change_dir, "ghost")
        change_dir.setToolTip("导出固定落在数据盘的 exports 目录，不能改；导出的文件同时登记上云，"
                              "从导出历史双击就能打开。设置页「高级」里列着它在哪儿。")
        change_dir.clicked.connect(
            lambda: self.go("settings", {"focus": "advanced"}))
        head.addWidget(change_dir)
        layout.addLayout(head)

        # 四条导出出口
        bar = QHBoxLayout()
        plain = QPushButton("导出提料分单")
        set_btn_role(plain, "primary")
        plain.setToolTip("下车间版：不含单价与金额")
        plain.clicked.connect(lambda: self._export_material(with_price=False))
        bar.addWidget(plain)
        self._priced_btn = QPushButton("导出带价料单")
        set_btn_role(self._priced_btn, "ghost")
        self._priced_btn.clicked.connect(lambda: self._export_material(with_price=True))
        bar.addWidget(self._priced_btn)
        sheets = QPushButton("导出生产任务单")
        set_btn_role(sheets, "ghost")
        sheets.clicked.connect(self._export_task_sheets)
        bar.addWidget(sheets)
        self._contract_btn = QPushButton("生成合同文书")
        set_btn_role(self._contract_btn, "ghost")
        # 悬停说这一次会按哪一单预填，refresh 时按当前单重算（_sync_contract_target）
        self._contract_btn.setToolTip("在工作区打开合同表单，预填后确认生成 Word")
        self._contract_btn.clicked.connect(self._open_contract_form)
        bar.addWidget(self._contract_btn)
        bar.addStretch()
        layout.addLayout(bar)

        cap = QLabel("导出历史")
        cap.setProperty("class", "panelCaption")
        layout.addWidget(cap)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(("时间", "类型", "文件"))
        # 这是什么、怎么用进 tooltip（2026-09-25 用户拍板：常驻的备注全砍）；
        # 底下那条提示只写动作的结果
        self._table.setToolTip("登记在文件档案里的交付产物。"
                               "双击一条记录直接打开文件（本体在云端，会自动取回本机）")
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
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)

    # ------------------------------------------------------------ 数据

    def refresh(self) -> None:
        from bll.exports import export_root
        from bll.store import db

        try:
            self._dir_label.setText(f"导出到:{export_root()}")
        except OSError:
            self._dir_label.setText("导出目录建不出来，去设置页检查")
        # 这两样不看库：放在连库之前，库打不开时按钮也照样说得清（原先权限只在列完历史之后才同步，
        # 库一打不开，带价那颗就一直亮着、也不说为什么）
        self._sync_price_permission()
        self._sync_contract_target()
        try:
            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库:{exc}")
            self._db_why = str(exc)
            return
        self._db_why = ""
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, src_path, archive_path, oss_key, kind, created_at FROM files"
                " WHERE doc_kind = 'export' ORDER BY id DESC LIMIT 200")]
        finally:
            conn.close()
        self._rows = rows
        self._table.setRowCount(len(rows))
        from pathlib import Path

        for i, r in enumerate(rows):
            values = (str(r.get("created_at") or ""),
                      _EXPORT_KIND_ZH.get(str(r.get("kind") or ""), r.get("kind") or ""),
                      Path(str(r.get("src_path") or "")).name)
            for c, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if c == 2:
                    # 悬停说的是云端状态，不再显示导出那一刻的本机路径（2026-09-15）
                    key = str(r.get("oss_key") or "").strip()
                    item.setToolTip(f"云端：{key}" if key else "还没上云（等补传）")
                self._table.setItem(i, c, item)
        self._table.resizeColumnsToContents()
        if not rows:
            self._hint.setText("还没有导出过任何交付文件。上面四枚按钮就是出口。")

    def apply_params(self, params: dict) -> str:
        why = getattr(self, "_db_why", "")
        if why:
            # 这句会回给 AI 转述给用户：库没打开就不能说「还没有导出记录」（2026-09-15）
            return f"已打开交付页，但列不出导出历史：打不开数据库——{why}"
        n = self._table.rowCount()
        return (f"已打开交付页，导出历史共 {n} 条。" if n
                else "已打开交付页，还没有导出记录——四枚导出按钮在页面上方。")

    # ------------------------------------------------------------ 动作

    def _sync_price_permission(self) -> None:
        """带价版按权限标注（不藏入口，公司文案惯例；口径与原订单页一致）。

        灰着一定要说为什么（铁律 6，2026-09-24 补）：原先理由只有按钮文字后缀「（无权限）」，
        而没登录与等级不够是两条不同的路（去登录 / 找管理员），只说「无权限」人不知道下一步。
        文字后缀留着（改版若把按钮换成短文案，理由至少还在悬停里）。
        """
        broken = ""
        try:
            from bll.auth.service import can_see_price

            allowed = can_see_price()
        except Exception as exc:  # noqa: BLE001 - 鉴权模块出问题时按保守处理
            allowed = False
            print(f"[deliver] 看价权限判定失败，按无权限处理: {exc!r}", file=sys.stderr, flush=True)
            # 判不出 ≠ 没有权限：这时不说「没有看价权限」，照实说判不出（铁律 3）
            broken = "判不出当前账号有没有看价权限：账号模块没加载起来，带单价的料单先不导。"
        self._priced_btn.setEnabled(allowed)
        self._priced_btn.setText("导出带价料单" if allowed else "导出带价料单（无权限）")
        if allowed:
            tip = "带单价与金额的料单，只给有看价权限的账号"
        elif broken:
            tip = broken
        else:
            tip = f"没有看价权限（{self._price_denied_reason()}）"
        self._priced_btn.setToolTip(tip)

    @staticmethod
    def _price_denied_reason() -> str:
        """看不到价的**真原因**，一句中文。来源与报价页 `_price_denied_text` 同一份：
        没登录 → `current_identity().why_not`（令牌过期 / 配错公司 / 根本没登录过，各有各的话）；
        登录了 → 等级不够，说清现在是哪一级、要哪一级。判不出就照实说判不出，不猜。"""
        try:
            from bll.auth.service import PRICE_LEVEL, current_identity
            from bll.auth.tokens import membership_label

            who = current_identity()
        except Exception as exc:  # noqa: BLE001 - 取不到身份：说判不出，不编一个原因
            print(f"[deliver] 取当前身份失败: {exc!r}", file=sys.stderr, flush=True)
            return "判不出当前账号是谁：账号模块没加载起来"
        if not who.authenticated:
            return who.why_not or "还没登录公司账号。到设置页「账号与权限」登录。"
        return (f"当前账号是「{membership_label(who.membership)}」，"
                f"看价要「{membership_label(PRICE_LEVEL)}」及以上，需要看价请联系管理员提升权限。")

    def _contract_target(self) -> tuple[int | None, str]:
        """「生成合同文书」这一次按哪一单预填：(order_id 或 None, 一句中文)。

        交付页自己不记当前单（页面之间不互相引用），经壳层 `order_context()` 取资源里当前那一单
        ——与整理页「存为本单料单」、核对页「从这一单的文件里选」同一份判据。
        没有当前单时表单那边会按库里最新建的那一单预填（`form_flow.open_form`），这里把它说出来。
        """
        ctx = self.order_context()
        oid = ctx.get("order_id")
        if isinstance(oid, int) and not isinstance(oid, bool):
            no = str(ctx.get("order_no") or "").strip() or "未提供"
            return oid, f"合同表单按资源里当前那一单（合同号 {no}）预填。"
        return None, ("资源里没有点中哪一单，合同表单会按库里最新建的那一单预填；"
                      "要换一单，先到资源里点中它再来。")

    def _sync_contract_target(self) -> None:
        _oid, said = self._contract_target()
        self._contract_btn.setToolTip("在工作区打开合同表单，预填后确认生成 Word。" + said)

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
        """
        from bll.files_open import local_path_for, open_file

        i = item.row()
        if not (0 <= i < len(self._rows)):
            return
        fid = self._rows[i].get("id")
        if fid is None:
            self._hint.setText("这一条没有带库里的编号，没法取件。")
            return
        path, note = local_path_for(int(fid))
        if not path:
            self._hint.setText(note or "这份文件取不回来。")
            return
        _ok, said = open_file(path)
        self._hint.setText(f"{note} {said}".strip() if note else said)

    def _export_material(self, *, with_price: bool) -> None:
        try:
            from bll.exports import export_material_list
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库:{exc}")
            return
        try:
            # export_material_list 内部已 register_export（W4·A5），这里不再重复登记
            path = export_material_list(conn, with_price=with_price)
        except ValueError as exc:
            self._hint.setText(str(exc))
            return
        except OSError as exc:
            self._hint.setText(f"导出文件写不出去:{exc}")
            return
        finally:
            conn.close()
        kind = "带单价料单" if with_price else "提料分单（下车间版，不含价格）"
        self._after_export(f"已导出{kind}:{path}")

    def _export_task_sheets(self) -> None:
        try:
            from bll.exports import export_task_sheets
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库:{exc}")
            return
        try:
            path = export_task_sheets(conn)      # 内部已 register_export
        except ValueError as exc:
            self._hint.setText(str(exc))
            return
        except OSError as exc:
            self._hint.setText(f"导出文件写不出去:{exc}")
            return
        finally:
            conn.close()
        self._after_export(f"已导出生产任务单:{path}")

    def _after_export(self, msg: str) -> None:
        self.refresh()
        self._hint.setText(msg)
        self.notify_stage_changed()
