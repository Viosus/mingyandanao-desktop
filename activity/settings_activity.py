"""设置页：数据盘路径 / 模型配置 / CAD 通道 的当前状态与自检。

口径（铁律 4）：真配置是 config/*.yaml，本页**只读展示 + 连通自检**，不在界面里存 key——
改配置请直接编辑 config/*.yaml（改完即生效，无需重启）。这样配置只有一处真值源，
也避免把 API key 写进界面状态或日志。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from ui.styles.loader import mark_panel, set_btn_role, wire_button_cursors


def _mask_key(key: str) -> str:
    """key 只显示可辨识度：前 4 后 2，中间打码；未配置如实说。"""
    key = (key or "").strip()
    if not key or key.startswith("TODO"):
        return "未配置"
    if len(key) <= 8:
        return "已配置（••••）"
    return f"已配置（{key[:4]}••••{key[-2:]}）"


class SettingsActivity(PageActivity):
    page_key = "settings"
    theme_key = "order"
    page_title = "设置"

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        refresh = QPushButton("重新读取配置")
        set_btn_role(refresh, "ghost")
        refresh.clicked.connect(self.refresh)
        head.addWidget(refresh)
        layout.addLayout(head)

        self._grid_host = QVBoxLayout()
        layout.addLayout(self._grid_host)

        self._panels: dict[str, QGridLayout] = {}
        for key, caption in (
            ("account", "账号与权限"),
            ("data", "数据存放"),
            ("llm", "大模型"),
            ("dwg", "CAD 通道"),
        ):
            panel = QFrame()
            mark_panel(panel)
            pv = QVBoxLayout(panel)
            pv.setContentsMargins(14, 10, 14, 12)
            pv.setSpacing(6)
            cap = QLabel(caption)
            cap.setProperty("class", "formSectionTitle")
            pv.addWidget(cap)
            grid = QGridLayout()
            grid.setColumnStretch(1, 1)
            grid.setSpacing(6)
            pv.addLayout(grid)
            self._panels[key] = grid
            self._grid_host.addWidget(panel)

        self._hint = QLabel(
            "配置文件在仓库的 config 目录：app.yaml（数据盘）、llm.yaml（模型与 key）、"
            "dwg.yaml（CAD 通道）。缺真配置时按同名 *.example.yaml 的缺省值运行；"
            "改完保存即生效，不用重启。")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        layout.addStretch()
        wire_button_cursors(self)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()

    def _fill(self, key: str, rows: list[tuple[str, str]]) -> None:
        grid = self._panels[key]
        while grid.count():
            item = grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for i, (label, value) in enumerate(rows):
            lab = QLabel(label)
            lab.setProperty("class", "fieldLabel")
            val = QLabel(value)
            val.setProperty("class", "infoText")
            val.setWordWrap(True)
            grid.addWidget(lab, i, 0)
            grid.addWidget(val, i, 1)

    def refresh(self) -> None:
        from bll.config import load_app_config, load_dwg_config, load_llm_config

        self._fill("account", self._account_rows())

        app_cfg = load_app_config()
        data_root = Path(str(app_cfg.get("data_root") or ""))
        db_path = data_root / "erpf.db"
        exists = "已就绪" if data_root.is_dir() else "尚未创建（首次写入时自动建）"
        db_state = "已建库" if db_path.is_file() else "尚未建库"
        counts = self._db_counts(db_path) if db_path.is_file() else ""
        self._fill("data", [
            ("数据根目录", f"{data_root}　（{exists}）"),
            ("数据库", f"{db_path}　（{db_state}）"),
            ("库内容", counts or "—"),
            ("公司抬头", str(app_cfg.get("company_name") or "未配置")),
        ])

        llm_cfg = load_llm_config()
        mock = bool(llm_cfg.get("mock"))
        text_cfg = llm_cfg.get("text") or {}
        vision_cfg = llm_cfg.get("vision") or {}
        self._fill("llm", [
            ("运行模式", "演示模式（mock：不联网、不出真实数据）" if mock else "联网调用真实模型"),
            ("文本模型", f"{text_cfg.get('model') or '未配置'}　@　{text_cfg.get('base_url') or '—'}"),
            ("文本 key", _mask_key(str(text_cfg.get("api_key") or ""))),
            ("视觉模型", f"{vision_cfg.get('model') or '未配置'}　@　{vision_cfg.get('base_url') or '—'}"),
            ("视觉 key", _mask_key(str(vision_cfg.get("api_key") or ""))),
            ("数据口径", "订单内容（含客户名/单价）会发送给上述国内模型服务——2026-08-26 已拍板授权"),
        ])

        dwg_cfg = load_dwg_config()
        channel = str(dwg_cfg.get("channel") or "oda")
        oda_path = str(dwg_cfg.get("oda_converter_path") or "")
        oda_state = self._oda_state(oda_path)
        com_cfg = dwg_cfg.get("com") or {}
        self._fill("dwg", [
            ("当前通道", {"oda": "ODA 转换器（无需装 CAD）",
                          "com": "本机 CAD（COM 自动化）"}.get(channel, channel)),
            ("ODA 转换器", oda_state),
            ("COM 目标 CAD", {"autocad": "AutoCAD", "zwcad": "中望 CAD",
                              "gcad": "浩辰 CAD"}.get(str(com_cfg.get("vendor") or ""), "未配置")),
            ("输出 DXF 版本", str(dwg_cfg.get("dxf_version") or "未配置")),
        ])

    @staticmethod
    def _account_rows() -> list[tuple[str, str]]:
        """账号与权限现状。单机模式如实标注「全功能可用」，不含糊其辞。"""
        try:
            from bll.auth.service import can_see_price, current_identity, load_auth_config

            cfg = load_auth_config()
            identity = current_identity(cfg)
            price = can_see_price(cfg)
        except ImportError:
            return [("状态", "账号模块未就绪，按单机模式运行（全功能可用）")]
        except OSError as exc:
            return [("状态", f"账号配置读取失败：{exc}")]

        mode = {
            "standalone": "单机模式（未启用账号，全功能可用）",
            "cloud": "已登录（云端账号，本机离线验签）",
            "cache": "未登录 / 凭证已失效",
        }.get(identity.via, identity.via)
        rows = [
            ("运行模式", mode),
            ("当前身份", identity.label),
            ("单价与金额", "可查看" if price else "不可查看（需专业及以上权限）"),
        ]
        if identity.via != "standalone":
            rows.append(("账号服务", str(cfg.get("base_url") or "未配置")))
        rows.append(
            ("下车间视图", "提料分单等下车间单据一律不含价格——与账号权限无关，是单据本身的口径"))
        return rows

    @staticmethod
    def _oda_state(path: str) -> str:
        if not path or path.startswith("TODO"):
            return "未配置（读写 DWG 需要它；装机指引见 docs 目录）"
        return f"{path}　（{'已就绪' if Path(path).is_file() else '路径不存在，请检查'}）"

    @staticmethod
    def _db_counts(db_path: Path) -> str:
        import sqlite3

        try:
            conn = sqlite3.connect(str(db_path))
        except sqlite3.Error:
            return "读不出（库文件可能被占用）"
        try:
            bits = []
            for table, zh in (("orders", "订单"), ("task_sheets", "任务单"),
                              ("remark_templates", "话术"), ("kb_entries", "记录")):
                try:
                    n = conn.execute(f"SELECT COUNT(1) FROM {table}").fetchone()[0]
                except sqlite3.Error:
                    continue
                bits.append(f"{zh} {n}")
            return "　".join(bits) if bits else "空库"
        finally:
            conn.close()
