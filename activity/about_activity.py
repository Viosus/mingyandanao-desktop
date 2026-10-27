"""关于：**只能看不能改的东西全在这**（用户反馈第 11 条）。

设置页只留可调项，剩下的信息类内容——版本、CAD 通道状态、库统计、文档入口——都放在这里。

**2026-09-28 铁律 12（界面上不写提示）起没有「数据口径」那一框了**。它原先是「必须一直显示的」
（订单内容会发给国内大模型服务，2026-08-26 用户拍板授权，照公司惯例在界面上留档）；
用户这一轮拍板「不管有没有用，全部都删掉」，那几句口径是说明、不是这台机器的状态，
所以从界面上拿掉，口径本身仍留在 CLAUDE.md「数据口径」与 `config/llm.example.yaml` 头部。
这一页现在只摆**事实**：软件名与版本、CAD 通道现状、库在哪儿与各表多少行、文档路径。
「软件」框里原先那行「定位：钢化玻璃厂运营部门的订单核对与 AI 交互工作台」也是介绍语，一并删了。

2026-09-24 并页（明言大脑电脑版改版 P5）：侧栏上没有「关于」这一项了，它成了**设置页左边
最后一组**。内容整块收进 `AboutPanel`，设置页那一组与独立的关于页**用的是同一个类**——
抄一份摆进设置页，就是给同一件事造第二份，改了一处另一处还是旧的。
- `AboutActivity`（page key "about"）**留着**：`about` 是 AI 侧的对外契约（`KNOWN_PAGES`），
  `_go("about")` 是自检遍历与旧调用的路，都不许断。它只是把一个 `AboutPanel` 包成一页。
- 人点出来的入口（侧栏右键、头像菜单、Ctrl+K）与 AI 的 open_page 都落到设置页的「关于」一组
  （`activity/ui_actions._OPEN_PAGE_ALIASES`），跟侧栏高亮说的是同一个地方。
- `refresh()` 要扫 ODA 目录、读库统计，**建的时候不跑**：设置页每次启动都建，而多数人打开设置
  从不点「关于」。谁把它摆出来，谁负责叫它 refresh（关于页在 showEvent 里，设置页在切到这一组时）。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from bll.store import dbapi
from bll.version import APP_TITLE, VENDOR_NAME, VERSION
from ui.styles.loader import mark_panel
from ui.widgets.flow_label import FlowLabel


class AboutPanel(QWidget):
    """「关于」的全部内容：四个信息框（软件 / CAD 通道 / 数据库 / 文档）。

    只有看的，没有一个按钮、输入框或下拉——这一组就是「只能看不能改」的那一半，
    有测试锁着。建好时框里只有标题，`refresh()` 之后才有内容。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("aboutPanel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        self._col = QVBoxLayout(host)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(10)
        scroll.setWidget(host)
        outer.addWidget(scroll, stretch=1)

        self._grids: dict[str, QGridLayout] = {}
        for key, caption in (
            ("app", "软件"),
            ("cad", "CAD 通道"),
            ("db", "数据库"),
            ("docs", "文档"),
        ):
            self._grids[key] = self._add_panel(caption)
        self._col.addStretch()

    def _add_panel(self, caption: str) -> QGridLayout:
        panel = QFrame()
        panel.setProperty("zjRole", "infoBox")     # 现成零调用的信息框样式
        mark_panel(panel)
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 10, 14, 12)
        v.setSpacing(6)
        cap = QLabel(caption)
        cap.setProperty("class", "formSectionTitle")
        v.addWidget(cap)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setSpacing(6)
        v.addLayout(grid)
        self._col.addWidget(panel)
        return grid

    def refresh(self) -> None:
        rows = [
            ("名称", APP_TITLE),
            ("版本", VERSION),
            # 服务器上的版本与上一次查的时间（2026-10-11 自动更新）：只是一行数据，查在头像菜单「检查更新」
            ("最新版本", self._latest_version_text()),
        ]
        # 电脑版代为更新的 ERP 助手扩展（2026-10-27）：装了哪一版、在哪个文件夹——浏览器里「加载解压缩的扩展」选的就是它。
        # 本厂没用 ERP 就不摆这一行
        ext = self._erp_extension_text()
        if ext:
            rows.append(("ERP 助手扩展", ext))
        rows.append(("出品", f"{VENDOR_NAME}公司"))
        self._fill("app", rows)
        # 「数据口径」那一框 2026-09-28 铁律 12 删了（见文件头）

        self._fill("cad", self._cad_rows())
        self._fill("db", self._db_rows())
        # 只列**安装包里真有**的三份（installer/erpf.iss 显式列的就是这三份）。
        # 2026-09-08 去掉「字段名册 CONVENTIONS.md」一行：那是工程内部文档，已不再打包，
        # 留着等于让用户去找一个装好的机器上根本不存在的文件（铁律 3）。
        self._fill("docs", [
            ("使用手册", "docs/使用手册.md"),
            ("装机与部署", "docs/装机与部署.md"),
            ("CAD 通道装机", "docs/CAD通道装机指引.md"),
        ])

    # ---- 各段内容 ----

    @staticmethod
    def _latest_version_text() -> str:
        """「最新版本」那一格：`bll/update/state` 记的上一次查到的版本与查的时间。
        从没查过写「未检查」；查过但没查到是哪一版（连不上、签名验不过）写「没查到」带时间。"""
        from bll.update import state

        record = state.read() or {}
        when = str(record.get("last_check") or "").strip()
        latest = str(record.get("latest_seen") or "").strip()
        if not when:
            return "未检查"
        return f"{latest}（{when} 查）" if latest else f"没查到（{when} 查）"

    @staticmethod
    def _erp_extension_text() -> str:
        try:
            from bll.update import erp_extension

            return erp_extension.status()
        except Exception as exc:  # noqa: BLE001 - 读不出就不摆这一行，关于页照开
            print(f"[about] 读 ERP 助手扩展失败：{exc!r}", file=sys.stderr, flush=True)
            return ""

    @staticmethod
    def _cad_rows() -> list[tuple[str, str]]:
        from bll.config import load_dwg_config
        from bll.dwg.service import channel_status

        cfg = load_dwg_config()
        channel = str(cfg.get("channel") or "oda")
        # 2026-09-08：状态按通道真实解析（含自动查找），不再只看 yaml 里填没填
        st = channel_status()
        rows: list[tuple[str, str]] = []
        if st.get("ok") and st.get("channel") == "libredwg":
            # 2026-10-22：ODA 不在、退到了随包带的 LibreDWG 读图通道（Win7）——「ODA 转换器」那一行照实说 ODA 的现状
            from bll.dwg.channels import OdaChannel

            oda_ok, oda_why = OdaChannel(cfg).available()
            oda_state = "已就绪" if oda_ok else f"未就绪：{oda_why or '未配置'}"
            rows.append(("当前通道", f"{st.get('label')}（只读）"))
            rows.append(("LibreDWG", st.get("exe") or ""))
        else:
            if st.get("ok"):
                src = {"配置": "按配置", "自动找到": "自动找到"}.get(st.get("source") or "", "")
                oda_state = f"{st.get('exe') or st.get('label')}　（已就绪{'，' + src if src else ''}）"
            else:
                oda_state = f"未就绪：{st.get('why') or '未配置'}"
            rows.append(("当前通道", {"oda": "ODA 转换器", "com": "本机 CAD（COM 自动化）",
                                      "libredwg": "LibreDWG 读图通道（只读）"}.get(channel, channel)))
        com_cfg = cfg.get("com") or {}
        return rows + [
            ("ODA 转换器", oda_state),
            ("COM 目标 CAD", {"autocad": "AutoCAD", "zwcad": "中望 CAD",
                              "gcad": "浩辰 CAD"}.get(
                                  str(com_cfg.get("vendor") or ""), "未配置")),
            ("输出 DXF 版本", str(cfg.get("dxf_version") or "未配置")),
        ]

    @staticmethod
    def _db_rows() -> list[tuple[str, str]]:
        import sqlite3

        from bll.store import db as _db

        # 库路径一律问 `db.default_db_path()`——程序真正开库用的就是它（2026-09-25 P9 审计查出）。
        # 原先这里自己照 app.yaml 的 data_root 拼路径，而自检 / 截图 / Win7 排查的
        # `_isolate_db_for_selftest` 与 pytest 的 `_isolate_real_database` 换掉的都是那个函数，
        # 于是每跑一次自检就 `sqlite3.connect` 一次真数据盘上的库（只读，但 WAL 会在数据盘上建再删
        # -wal / -shm）——验证动作绝不许碰生产数据。走同一个函数，关于页说的库也就是程序实际开的那个库。
        # **必须按模块属性取**（`_db.default_db_path`），隔离换的是这个属性。
        db_path = Path(_db.default_db_path())
        if not db_path.is_file():
            return [("数据库", f"{db_path}（尚未建库）")]
        try:
            conn = sqlite3.connect(str(db_path))
        except dbapi.Error:
            return [("数据库", f"{db_path}（读不出，文件可能被占用）")]
        try:
            bits = []
            for table, zh in (("orders", "订单"), ("contracts", "合同"),
                              ("material_lines", "料单明细"), ("task_sheets", "任务单"),
                              ("files", "文件档案"), ("customers", "客户")):
                try:
                    n = conn.execute(f"SELECT COUNT(1) FROM {table}").fetchone()[0]
                except dbapi.Error:
                    continue
                bits.append(f"{zh} {n}")
            return [
                ("数据库", str(db_path)),
                ("库内容", "　".join(bits) if bits else "空库"),
            ]
        finally:
            conn.close()

    def _fill(self, key: str, rows: list[tuple[str, str]]) -> None:
        grid = self._grids[key]
        while grid.count():
            item = grid.takeAt(0)
            w = item.widget()
            if w is not None:
                # **先藏再拆**（2026-10-04 卡顿与瘦身 W12）：刚摆进一个露着的布局的标签身上排着一个
                # 「待显示」，不藏就 setParent(None) 的话那一下照样送到——它成了一张没有主人的顶层小窗
                # （Windows 上各带一个原生窗口），直到 deleteLater 真删掉为止。重进设置页「关于」实测
                # 一次 24～48 张。光 deleteLater 不拆也不行：拆下来的那几格会在框里多留一帧
                w.hide()
                w.setParent(None)
                w.deleteLater()
        for i, (label, value) in enumerate(rows):
            lab = QLabel(label)
            lab.setProperty("class", "fieldLabel")
            lab.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            # 用 FlowLabel 而不是 QLabel：带 wordWrap 的 QLabel 在布局里按「自然
            # 换行宽」报高度，不是按实际列宽，长文本会被压成一行并互相重叠
            # （2026-08-28 截图实见，与对话页那个滚动 bug 同源，见 flow_label.py）
            val = FlowLabel(value)
            val.setProperty("class", "infoText")
            # 这一格是数据（版本、路径、通道现状、各表行数）——护栏按这个名字认它（铁律 12）
            val.setObjectName("aboutValue")
            grid.addWidget(lab, i, 0)
            grid.addWidget(val, i, 1)


class AboutActivity(PageActivity):
    """独立的关于页（page key "about"）：页标题 + 一个 `AboutPanel`。

    2026-09-24 起人点不到它了（入口都落到设置页的「关于」一组），留着是因为 `about` 是 AI 契约里的
    页面 key、`_go("about")` 是自检遍历的路。
    """

    page_key = "about"
    page_title = "关于"

    #: 老测试直接从页面类上取这一格（`AboutActivity._cad_rows()`），真身在 AboutPanel
    _cad_rows = staticmethod(AboutPanel._cad_rows)

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(10)

        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        outer.addWidget(title)

        self._panel = AboutPanel()
        outer.addWidget(self._panel, stretch=1)

    @property
    def panel(self) -> AboutPanel:
        return self._panel

    @property
    def _grids(self) -> dict[str, QGridLayout]:
        """老测试按格子取「出品」那一行（`page._grids["app"]`），真身在 AboutPanel。"""
        return self._panel._grids   # noqa: SLF001

    #: 露出来之后还没读过（W12）：`showEvent` 置上、排一拍再看；`refresh()` 读过就放下
    _show_pending = False

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # **一次进门只读一遍**（2026-10-04 卡顿与瘦身 W12）：`_go` 是先切栈（这里）再 `on_enter`（又一次
        # refresh），原先一进门读两遍、第二遍把第一遍刚摆上的标签拆下来，那批就成了满屏的小窗。
        # 这里只排一拍：紧跟着来的 on_enter 读过了，这一拍什么都不做；没有 on_enter 跟着（窗口从最小化
        # 还原这类）才在这一拍里读
        self._show_pending = True
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, self._refresh_after_show)

    def _refresh_after_show(self) -> None:
        if not self._show_pending:
            return
        self._show_pending = False
        try:
            if self.isVisible():
                self._panel.refresh()
        except RuntimeError:
            pass          # 这一页已经被 Qt 释放了

    def refresh(self) -> None:
        self._show_pending = False
        self._panel.refresh()
