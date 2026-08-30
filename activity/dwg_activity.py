"""图纸页：打开 DWG/DXF → 缩略图预览 + 图内文字 + 图号关联单据；生成玻璃编号图。

口径：
- DWG 需经 CAD 通道转 DXF 才能读到文字；通道没配好时**照样显示缩略图与版本号**，
  并把「去设置页配 CAD 通道」的中文提示放在提示栏（铁律 3/6：如实说读不到，不猜内容）。
- 图号是图纸↔单据的唯一连接键：读出的图号会去库里找对应的料单行/任务单行。
- 编号图生成从料单明细取数，尺寸缺失的行如实列出被跳过的原因，绝不用 0 顶替。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from ui.widgets.hint_bar import HintBar
from ui.widgets.table_menu import install_row_menu
from ui.styles.loader import (
    apply_message_box_style,
    mark_panel,
    mark_table,
    set_btn_role,
    wire_button_cursors,
)

#: 一张编号图上最多画多少片。再多排版会挤成一团、DXF 也大到打不开。
#: 超出的部分**如实告诉用户**，不静默截断（2026-08-29：原先是写死的 LIMIT 200，
#: 用户看不到自己少了几片）。
_NUMBERING_MAX = 200


class _OpenDrawingWorker(QThread):
    """读图跑在工作线程：DWG 要调外部转换器，几秒起步，不能卡界面。"""

    done = Signal(object, str)      # (DrawingDoc | None, 中文错误)

    def __init__(self, path: str, thumb_dir: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path
        self._thumb_dir = thumb_dir

    def run(self) -> None:  # noqa: D102
        try:
            from bll.drawings import open_any_drawing

            # 统一入口：DWG/DXF/PDF/手绘照片按格式分派，认不出如实说
            doc = open_any_drawing(self._path, thumbnail_dir=self._thumb_dir)
            self.done.emit(doc, "")
        except ValueError as e:
            self.done.emit(None, str(e))
        except OSError as e:
            self.done.emit(None, f"读取图纸文件出错：{e}")
        except Exception as e:  # noqa: BLE001 - 兜底：细节进日志，界面给人话
            import sys

            print(f"[dwg] 读图异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit(None, "读取图纸时出错了，请重试；若反复出现请联系管理员")


class _DigestWorker(QThread):
    """AI 整理图内文字：模型调用跑线程里，不碰控件。"""

    done = Signal(str, str)      # (整理稿, 补充说明)

    def __init__(self, doc, parent=None) -> None:
        super().__init__(parent)
        self._doc = doc

    def run(self) -> None:  # noqa: D102
        try:
            from bll.dwg.text_digest import digest_texts

            digest, note = digest_texts(self._doc)
            self.done.emit(digest, note)
        except Exception as e:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[dwg] 文字整理异常: {e!r}", file=sys.stderr, flush=True)
            self.done.emit("", "整理时出错了，请重试；若反复出现请联系管理员")


class DwgActivity(PageActivity):
    page_key = "dwg"
    theme_key = "dwg"
    page_title = "图纸"

    def _build(self) -> None:
        self._doc = None
        self._worker: _OpenDrawingWorker | None = None
        self._digest_worker: _DigestWorker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        head.addStretch()
        self._channel_state = QLabel("")
        self._channel_state.setProperty("class", "infoText")
        head.addWidget(self._channel_state)
        open_btn = QPushButton("打开图纸")
        set_btn_role(open_btn, "primary")
        open_btn.clicked.connect(self._pick_file)
        head.addWidget(open_btn)
        # 用 CAD 打开当前这张图（用户反馈第 12 条）。没开图时禁用并说明原因，
        # 不给一个点了没反应的按钮。
        self._cad_btn = QPushButton("用 CAD 打开")
        set_btn_role(self._cad_btn, "ghost")
        self._cad_btn.setEnabled(False)
        self._cad_btn.setToolTip("先打开一张 DWG 或 DXF 图纸")
        self._cad_btn.clicked.connect(self._open_in_cad)
        head.addWidget(self._cad_btn)

        gen_btn = QPushButton("生成编号图")
        set_btn_role(gen_btn, "ghost")
        gen_btn.clicked.connect(self._generate_numbering)
        head.addWidget(gen_btn)
        layout.addLayout(head)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QFrame()
        mark_panel(left)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(12, 10, 12, 12)
        lv.setSpacing(8)
        self._info = QLabel("尚未打开图纸。")
        self._info.setProperty("class", "infoText")
        self._info.setWordWrap(True)
        lv.addWidget(self._info)
        # 可缩放的查看器（v0.4 第 6 条：原来的 QLabel 缩略图视野太局限）
        from ui.widgets.image_viewer import ImageViewer

        self._viewer = ImageViewer()
        self._viewer.setMinimumHeight(220)
        lv.addWidget(self._viewer, stretch=1)

        # 「提取图内文字」（v0.4 第 6 条后半：常驻的原文框去掉，改按需 AI 整理）。
        # 整理稿是 AI 产物，恒给「看原文」对照（铁律 3 精神）。
        extract_row = QHBoxLayout()
        self._extract_btn = QPushButton("提取图内文字")
        set_btn_role(self._extract_btn, "ghost")
        self._extract_btn.setEnabled(False)
        self._extract_btn.setToolTip("先打开一张能读出文字的图纸")
        self._extract_btn.clicked.connect(self._extract_texts)
        extract_row.addWidget(self._extract_btn)
        self._raw_btn = QPushButton("看原文")
        set_btn_role(self._raw_btn, "muted")
        self._raw_btn.hide()
        self._raw_btn.clicked.connect(self._toggle_raw)
        extract_row.addWidget(self._raw_btn)
        extract_row.addStretch()
        lv.addLayout(extract_row)

        self._digest_box = QPlainTextEdit()
        self._digest_box.setReadOnly(True)
        self._digest_box.hide()
        lv.addWidget(self._digest_box, stretch=1)
        #: (整理稿, 原文)；_showing_raw 记当前显示哪份
        self._digest_text = ""
        self._raw_text = ""
        self._showing_raw = False
        splitter.addWidget(left)

        right = QFrame()
        mark_panel(right)
        rv = QVBoxLayout(right)
        rv.setContentsMargins(12, 10, 12, 12)
        rv.setSpacing(8)
        rv.addWidget(QLabel("图号关联的单据"))
        self._link_table = QTableWidget(0, 6)
        self._link_table.setHorizontalHeaderLabels(
            ("图号", "来源", "玻璃编号", "宽", "高", "出处"))
        self._link_table.verticalHeader().setVisible(False)
        self._link_table.setAlternatingRowColors(True)
        self._link_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._link_table.horizontalHeader().setStretchLastSection(True)
        mark_table(self._link_table)
        # 右键：打开这一行所属的单据文件（用户反馈第 7 条）
        self._link_rows: list[dict] = []
        self._link_menu = install_row_menu(
            self._link_table, kind="material_line", label="关联单据行",
            row_getter=self._link_row,
            on_result=lambda s: self._link_hint.setText(s))
        self._link_menu.ask_ai.connect(self.ask_ai)
        rv.addWidget(self._link_table, stretch=1)
        self._link_hint = QLabel("")
        self._link_hint.setProperty("class", "infoText")
        self._link_hint.setWordWrap(True)
        rv.addWidget(self._link_hint)
        splitter.addWidget(right)
        splitter.setSizes([520, 560])
        layout.addWidget(splitter, stretch=1)

        self._bar = HintBar()
        self._bar.navigate.connect(self.navigate)
        layout.addWidget(self._bar)

        self._hint = QLabel("")
        self._hint.setProperty("class", "infoText")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)
        wire_button_cursors(self)
        self.setAcceptDrops(True)      # 图纸可以直接拖进这一页（用户反馈第 7 条）

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls()
                 if u.isLocalFile() and u.toLocalFile()]
        if not paths:
            return
        event.acceptProposedAction()
        if len(paths) > 1:
            self._hint.setText(f"一次只能看一张图，先打开第一张（另外 {len(paths) - 1} 张请稍后再拖）。")
        self.open_path(paths[0])

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh_channel_state()

    def _refresh_channel_state(self) -> None:
        try:
            from bll.dwg.channels import get_channel

            channel = get_channel()
            ok, reason = channel.available()
        except Exception:  # noqa: BLE001 - 状态查询不该拖垮页面
            self._channel_state.setText("CAD 通道：状态未知")
            return
        self._channel_state.setText(
            f"CAD 通道：{channel.label}（可用）" if ok
            else f"CAD 通道：{channel.label}（不可用——{reason}）")

    # ---- 打开图纸 ----

    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择图纸", "",
            "图纸 (*.dwg *.dxf *.pdf *.png *.jpg *.jpeg);;"
            "CAD 图纸 (*.dwg *.dxf);;PDF (*.pdf);;"
            "手绘图或拍照件 (*.png *.jpg *.jpeg);;所有文件 (*)")
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        if self._worker is not None:
            return
        self._hint.setText("正在读取图纸……DWG 需要调用转换器，可能要等几秒。")
        thumb_dir = str(self._thumb_dir())
        self._worker = _OpenDrawingWorker(path, thumb_dir, self)
        self._worker.done.connect(self._on_opened)
        self._worker.finished.connect(self._clear_worker)
        self._worker.start()

    @staticmethod
    def _thumb_dir() -> Path:
        from bll.config import load_app_config

        root = Path(str(load_app_config().get("data_root") or "D:/明之言ERPF系统_data"))
        d = root / "cache" / "thumbs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _clear_worker(self) -> None:
        self._worker = None

    #: 格式的中文名（说清这份文件能干什么，不能干什么）
    _FMT_ZH = {
        "dxf": "DXF 图纸", "dwg": "DWG 图纸", "pdf_text": "PDF（有文字层）",
        "pdf_scan": "PDF（扫描件）", "image": "图片（手绘或拍照）",
    }

    def _on_opened(self, doc, error: str) -> None:
        """渲染任意格式的图纸（AnyDrawing）。

        **读不出内容的格式不许假装读出来**：手绘图与扫描件只出预览与一句实话，
        文字区写清为什么读不了、要录内容该走哪条路（铁律 3）。
        """
        if doc is None:
            self._hint.setText(error or "读取失败")
            return
        self._doc = doc
        self._sync_cad_btn()

        bits = [f"文件：{Path(doc.path).name}",
                self._FMT_ZH.get(doc.fmt, doc.fmt)]
        if doc.page_count:
            bits.append(f"{doc.page_count} 页")
        if doc.texts:
            bits.append(f"文字 {len(doc.texts)} 条")
        if doc.drawing_nos:
            bits.append(f"图号 {len(doc.drawing_nos)} 个")
        self._info.setText("　".join(bits))

        if doc.thumbnail_path and Path(doc.thumbnail_path).is_file():
            pix = QPixmap(doc.thumbnail_path)
            self._viewer.set_pixmap(pix)      # 原图给查看器，缩放它自己管
        else:
            self._viewer.clear()

        # 文字改按需提取：这里只更新按钮状态与原文缓存，不再常驻铺一大框
        self._raw_text = chr(10).join(doc.texts) if doc.texts else ""
        self._digest_text = ""
        self._digest_box.hide()
        self._raw_btn.hide()
        can = bool(doc.texts)
        self._extract_btn.setEnabled(can)
        self._extract_btn.setToolTip(
            f"把这 {len(doc.texts)} 条图内文字交给 AI 分类整理" if can
            else (doc.note or "这份文件没有读出文字"))

        self._fill_links(doc)
        tail = "　".join(doc.warnings) if doc.warnings else ""
        self._hint.setText(f"{doc.note}　{tail}".strip() if doc.note else (tail or "读取完成。"))

    def _extract_texts(self) -> None:
        """把图内文字交给 AI 整理（跑在线程里，模型要几秒）。"""
        if self._doc is None or self._digest_worker is not None:
            return
        self._extract_btn.setEnabled(False)
        self._extract_btn.setText("正在整理…")
        self._digest_worker = _DigestWorker(self._doc, self)
        self._digest_worker.done.connect(self._on_digested)
        self._digest_worker.finished.connect(self._clear_digest_worker)
        self._digest_worker.start()

    def _clear_digest_worker(self) -> None:
        self._digest_worker = None
        self._extract_btn.setEnabled(self._doc is not None
                                     and bool(getattr(self._doc, "texts", None)))
        self._extract_btn.setText("提取图内文字")

    def _on_digested(self, digest: str, note: str) -> None:
        if not digest:
            self._hint.setText(note or "整理失败")
            return
        self._digest_text = digest
        self._showing_raw = False
        self._digest_box.setPlainText(digest)
        self._digest_box.show()
        self._raw_btn.setText("看原文")
        self._raw_btn.show()
        self._hint.setText(("整理完成。整理稿是 AI 产物，拿不准的以原文为准。　" + note).strip())

    def _toggle_raw(self) -> None:
        """整理稿与原文互切——AI 产物必须能对照原文核对。"""
        self._showing_raw = not self._showing_raw
        if self._showing_raw:
            self._digest_box.setPlainText(self._raw_text or "（没有读到图内文字）")
            self._raw_btn.setText("看整理稿")
        else:
            self._digest_box.setPlainText(self._digest_text)
            self._raw_btn.setText("看原文")

    def _fill_links(self, doc) -> None:
        if not doc.drawing_nos:
            self._link_table.setRowCount(0)
            self._link_hint.setText("图里没有识别出图号。")
            return
        try:
            from bll.dwg.service import link_drawing_nos, summarize_links
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._link_hint.setText(f"打不开数据库：{exc}")
            return
        try:
            links = link_drawing_nos(conn, doc.drawing_nos)
        finally:
            conn.close()

        rows: list[tuple] = []
        # 行缓存：右键菜单要靠它回查所属文件（料单行与任务单行来自不同的表，
        # 所以每行记下自己的 kind）
        self._link_rows: list[dict] = []
        for link in links:
            for m in link.material_lines:
                rows.append((link.drawing_no, "料单", m["glass_no"],
                             _fmt(m["width_mm"]), _fmt(m["height_mm"]), m["sheet_name"]))
                self._link_rows.append({**m, "_kind": "material_line",
                                        "drawing_no": link.drawing_no})
            for t in link.task_lines:
                rows.append((link.drawing_no, "任务单", t["glass_no"],
                             _fmt(t["width_mm"]), _fmt(t["height_mm"]), t["task_no"]))
                self._link_rows.append({**t, "id": t.get("task_sheet_id"),
                                        "_kind": "task_sheet",
                                        "drawing_no": link.drawing_no})
        self._link_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for c, value in enumerate(row):
                self._link_table.setItem(i, c, QTableWidgetItem(str(value)))
        self._link_table.resizeColumnsToContents()
        self._link_hint.setText(summarize_links(links))

    def _link_row(self, i: int) -> dict | None:
        """关联表的行缓存。同一张表里混着料单行与任务单行，各自的 kind 不同，
        所以顺手把 kind 写回菜单——不然料单行会被当成任务单去回查。"""
        if not (0 <= i < len(self._link_rows)):
            return None
        row = self._link_rows[i]
        self._link_menu._kind = row.get("_kind", "material_line")   # noqa: SLF001
        return row

    # ---- 用 CAD 打开（用户反馈第 12 条） ----

    def _sync_cad_btn(self) -> None:
        from bll.files_open import CAD_SUFFIXES

        path = Path(getattr(self._doc, "path", "") or "")
        can = bool(str(path)) and path.suffix.lower() in CAD_SUFFIXES
        self._cad_btn.setEnabled(can)
        self._cad_btn.setToolTip(
            f"在 CAD 里打开 {path.name}" if can
            else (f"{path.suffix} 不是 CAD 图纸，用不了 CAD 打开"
                  if str(path) else "先打开一张 DWG 或 DXF 图纸"))

    def _open_in_cad(self) -> None:
        """把当前这张图交给 CAD。三级降级见 `bll/files_open.open_in_cad`。"""
        from bll.files_open import open_in_cad

        path = str(getattr(self._doc, "path", "") or "")
        if not path:
            self._hint.setText("还没有打开图纸。")
            return
        _ok, said = open_in_cad(path)
        self._hint.setText(said)

    # ---- 生成编号图 ----

    def _generate_numbering(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        try:
            from bll.store import db

            conn = db.connect()
        except OSError as exc:
            self._hint.setText(f"打不开数据库：{exc}")
            return
        try:
            # **只取一份料单**（2026-08-29 修）：库里同时有「带价料单」与「提料分单」，
            # 那是同一批玻璃的两个视图。原先不过滤直接扫全表，编号图上每片玻璃
            # 画了两遍——实测图上写着「共 150 种编号」，真实只有 73 种。
            # 与报价翻倍是同一族根因，复用同一个挑选函数。
            from bll.pricing.engine import pick_material_list

            list_id = pick_material_list(conn)
            if list_id is None:
                rows = []
                truncated = 0
            else:
                rows = conn.execute(
                    "SELECT seq, glass_no, width_mm, height_mm, qty, product_config,"
                    " remark FROM material_lines WHERE material_list_id = ?"
                    " ORDER BY id LIMIT ?", (list_id, _NUMBERING_MAX + 1)).fetchall()
                # 截断要**如实报告**，不能默默少画几片（铁律 3）
                truncated = max(0, len(rows) - _NUMBERING_MAX)
                rows = rows[:_NUMBERING_MAX]
        finally:
            conn.close()
        if not rows:
            self._hint.setText("")
            self._bar.show_hint(
                "库里还没有料单明细，生成编号图需要先有每片玻璃的编号与尺寸。",
                action="去导入料单", page="chat", params={"focus": "import"},
                kind="warn")
            return

        from schemas.order import MaterialLine

        lines = [
            MaterialLine(seq=r["seq"], glass_no=r["glass_no"], width_mm=r["width_mm"],
                         height_mm=r["height_mm"], qty=r["qty"],
                         product_config=r["product_config"] or "", remark=r["remark"] or "")
            for r in rows
        ]
        path, _ = QFileDialog.getSaveFileName(
            self, "保存编号图", "玻璃编号图.dxf", "DXF 图纸 (*.dxf)")
        if not path:
            return
        try:
            from datetime import datetime

            from bll.dwg.numbering_plan import (
                format_skipped,
                spec_from_material_lines,
                write_numbering_dxf,
            )

            spec, skipped = spec_from_material_lines(
                lines, title="玻璃编号图", drawing_no="")
            if not spec.pieces:
                self._hint.setText("料单里没有尺寸完整的行，生成不了编号图。" + format_skipped(skipped))
                return
            out = write_numbering_dxf(
                spec, path, generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
        except (ValueError, OSError) as e:
            self._hint.setText(f"生成编号图失败：{e}")
            return

        msg = f"已生成编号图：{out}（共 {len(spec.pieces)} 片）"
        if truncated:
            msg += f"　注意：这份料单还有 {truncated} 片没画进去（单张图上限 {_NUMBERING_MAX} 片）。"
        if skipped:
            msg += "　" + format_skipped(skipped)
        self._hint.setText(msg)
        box = QMessageBox(self)
        box.setWindowTitle("生成完成")
        box.setText(msg)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.button(QMessageBox.StandardButton.Ok).setText("知道了")
        apply_message_box_style(box)
        box.exec()


def _fmt(value) -> str:
    if value is None:
        return "未提供"
    return f"{value:g}"
