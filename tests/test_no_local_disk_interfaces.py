# -*- coding: utf-8 -*-
"""「把整个应用里面所有链接本地盘的接口全都弃用」（2026-09-15 用户原话）——锁住别长回来。

背景：2026-09-12 去本地化之后云端为真，但留了不少「退回看本机盘」的路：不带 id 的行看
src_path/archive_path、连不上库就打开本机那份、云取不到就打开本机那份、「打开订单文件夹」
一族五个界面入口按 archive_path 在本机找目录、「已链接的客户文件夹」整套让系统去翻本机目录、
交付页双击直接 open_file(src_path)、Excel 页从本机选一份直接改（不登记不回传）……
真库里绝大多数文件本机根本没有实体，这些路要么给出假话（「文件已经不在了」），要么把人的
改动只留在一台机器上。清查（六个区域 + 逐条复核）列了 22 条，全部收掉；这份测试逐条锁。

零联网、零真库：临时 sqlite + 打桩的 OSS。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import files_open  # noqa: E402
from bll.store import blobs, db, dbapi  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _row(conn, *, src="", archive="", key="", sha="abc") -> int:
    return conn.execute(
        "INSERT INTO files(sha256, src_path, archive_path, oss_key, kind, doc_kind)"
        " VALUES(?,?,?,?,'xls','material_list')", (sha, src, archive, key)).lastrowid


# ================================================================ files_open：没有退回本机的路

def test_files_open_has_no_local_folder_family():
    """「打开所在订单文件夹」那一族与两条本机退路整个没了。"""
    for name in ("open_folder", "reveal_in_explorer", "order_folder_of", "open_order_folder",
                 "_local_only_path", "file_paths"):
        assert not hasattr(files_open, name), f"{name} 又长回来了"


def test_a_row_without_an_id_cannot_be_opened_and_says_so(tmp_path):
    """不带 id 的行原先退回看 src_path/archive_path——那就是「本机为真」。现在如实说没法定位。"""
    real = tmp_path / "在本机的.xls"
    real.write_bytes(b"x")
    path, note = files_open.local_path_for({"src_path": str(real), "archive_path": ""})
    assert path == "" and "没法按云端取件" in note, "不带 id 的行又去看本机路径了"


def test_a_url_row_without_an_id_explains_cloud_files():
    """不带 id 的取件网址行（插件 erp-assistant 写的那种；2026-10-14 前若依同步也写过）：如实说没法按云端取件。
    原在 tests/test_erp_link.py，2026-10-14 那份随若依弃用删了，这一条与若依无关、挪到这里。"""
    url = "https://example.invalid/a.dwg"
    path, note = files_open.local_path_for({"src_path": url, "archive_path": ""})
    # 2026-09-15 起不带 id 的行不再退回看 src_path（本机盘接口全部弃用）：如实说没法按云端取件；
    # 2026-09-28 铁律 12 起只说原因，不再指去「文件」页签
    assert path == "" and "云端" in note and "文件」页签" not in note
    assert "取到本机" not in note                       # 没有 id 就没有云端记录可取，别说成「已取到」


def test_db_unavailable_is_relayed_not_papered_over_with_a_local_copy(tmp_path, monkeypatch):
    """连不上库（没登录）时原先「打开的是本机那份，可能不是最新的」——现在把原因原样交出去。"""
    real = tmp_path / "备份.xls"
    real.write_bytes(b"x")
    monkeypatch.setattr(db, "connect", lambda *a, **k: (_ for _ in ()).throw(
        dbapi.DbUnavailable("这台机器还没登录过公司账号。")))
    path, note = files_open.local_path_for({"id": 7, "src_path": str(real)})
    assert path == "" and "还没登录" in note
    assert "本机那份" not in note


# ================================================================ materialize：本机不再是真值

def test_materialize_uploads_a_local_only_file_first_then_serves_the_cache(conn, tmp_path, monkeypatch):
    """没上云但本机有本体：**先补传**，成了就按云端走（缓存），而不是直接把本机那份交出去。"""
    src = tmp_path / "还没传.xls"
    src.write_bytes(b"local-body")
    fid = _row(conn, src=str(src), sha=blobs.content_sha256(src))

    def fake_upload(c, file_id, *, client=None):
        c.execute("UPDATE files SET oss_key = ? WHERE id = ?", ("erpf/blobs/ab/abc.xls", file_id))
        c.commit()
        return True, "已上传"

    monkeypatch.setattr(blobs, "upload_file", fake_upload)
    monkeypatch.setattr(blobs, "expected_sha", lambda cfg, row: "")   # 传完不核哈希，直接看走到哪
    # 缓存尚不存在、本机备份哈希核不了（want 为空）→ 会走到第 5 步下载；打桩一个能给字节的客户端
    class _Cli:
        cfg = blobs._oss_cfg()

        def get_object(self, key):
            return b"local-body"

    monkeypatch.setattr(blobs.oss, "load_client", lambda *a, **k: _Cli())
    path, note = blobs.materialize(conn, {"id": fid})
    assert path and path != str(src), "传上去之后还在读本机原件——本机仍被当成真值"
    assert conn.execute("SELECT oss_key FROM files WHERE id=?", (fid,)).fetchone()[0]


def test_materialize_says_why_when_upload_fails_and_still_seeds_from_local(conn, tmp_path, monkeypatch):
    """传不上去（云存储没配好）时本机那份只是暂时的种子：交出去，但把「还没上云 + 为什么」说全。"""
    src = tmp_path / "还没传.xls"
    src.write_bytes(b"x")
    fid = _row(conn, src=str(src))
    monkeypatch.setattr(blobs, "upload_file", lambda c, f, *, client=None: (False, "云存储没配好"))
    path, note = blobs.materialize(conn, {"id": fid})
    assert path == str(src)
    assert "还没上云" in note and "云存储没配好" in note and "暂时" in note


def test_materialize_never_falls_back_to_an_unverified_local_copy(conn, tmp_path, monkeypatch):
    """云端有键、下载失败：原先「打开的是本机那份，可能不是最新的」——那份没过哈希核对，不给。"""
    src = tmp_path / "旧备份.xls"
    src.write_bytes(b"stale")
    fid = _row(conn, src=str(src), key="erpf/blobs/ab/abcdef.xls", sha="abcdef")

    class _Cli:
        cfg = blobs._oss_cfg()

        def get_object(self, key):
            raise blobs.oss.OssUnavailable("网断了")

    monkeypatch.setattr(blobs.oss, "load_client", lambda *a, **k: _Cli())
    path, note = blobs.materialize(conn, {"id": fid})
    assert path == "" and "云端没取回来" in note and "网断了" in note
    assert "本机那份" not in note


def test_materialize_without_any_body_says_why_not_where_to_go(conn):
    """本机没有、云端没有：只说原因（没上云、本机也找不到、记录里写的路径），不接下一步（铁律 12）；
    原先指向一个不存在的设置页控件。"""
    fid = _row(conn, src="D:/别的机器/没了.xls")
    path, note = blobs.materialize(conn, {"id": fid})
    assert path == "" and "还没上云" in note and "本机也找不到" in note
    assert "D:/别的机器/没了.xls" in note
    assert "重新导入" not in note and "文件来源目录" not in note


# ================================================================ 各页：入口与读取都不再走本机盘

def test_no_page_offers_a_local_folder_entry_any_more():
    """五个「打开本机目录」入口 + SourcePicker 整套：源码里一处不留。"""
    for rel in ("activity/orders_activity.py", "activity/check_activity.py",
                "activity/deliver_activity.py", "activity/chat_activity.py",
                "activity/settings_activity.py", "ui/widgets/table_menu.py", "ui/widgets/file_drop.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        for sym in ("open_order_folder(", "order_folder_of(", "reveal_in_explorer(", "open_folder(",
                    "SourcePicker(", "_local_only_path("):
            assert sym not in src, f"{rel} 又调了 {sym}"


def test_deliver_page_opens_exports_by_file_id(monkeypatch, tmp_path):
    """交付页双击原先 open_file(src_path)——行里明明带 id，改走按 id 取件。
    2026-10-04 起取件挪到后台线程里、直接走 `blobs.materialize`（不再经 `files_open.local_path_for`
    在界面线程上连库），口径不变：按 file_id 取，不按 src_path。
    2026-12-16 起取回来进右半屏那扇预览窗（「双击任何文件以后默认半屏预览」）：看的是取回来的那份，不是 src_path。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")      # 进程里头一个建 QApplication 的话别落在真桌面上
    pytest.importorskip("PySide6")
    from openpyxl import Workbook
    from PySide6.QtWidgets import QApplication, QTableWidgetItem

    from activity.deliver_activity import DeliverActivity
    from ui.widgets import half_preview

    _ = QApplication.instance() or QApplication([])
    fetched = tmp_path / "x.xlsx"
    wb = Workbook()
    wb.active["A1"] = "编号"
    wb.save(str(fetched))
    page = DeliverActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    page._rows = [{"id": 42, "src_path": "D:/别的机器/分单.xlsx"}]      # noqa: SLF001
    got: list[int] = []
    monkeypatch.setattr("bll.store.blobs.materialize",
                        lambda conn, row, **kw: (got.append(int(row["id"])) or (str(fetched), "已从云端取回")))
    opened: list[str] = []
    monkeypatch.setattr("bll.files_open.open_file", lambda p: (opened.append(str(p)) or (True, "已打开")))
    item = QTableWidgetItem("x")
    page._table.setRowCount(1)                                          # noqa: SLF001
    page._table.setItem(0, 0, item)                                     # noqa: SLF001
    try:
        page._open_row(item)                                            # noqa: SLF001
        win = half_preview.current()
        assert got == [42] and opened == []
        assert win is not None and win.kind() == "table" and win.path() == str(fetched)
        assert "已从云端取回" in page._hint.text()                       # noqa: SLF001
    finally:
        half_preview.close_all()


def test_excel_page_registers_a_picked_file_before_editing_it(monkeypatch, tmp_path):
    """Excel 页从本机选 / 拖进来的表：先登记上云、再按 file_id 打开——改完才回传得了。"""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from activity.excel_activity import ExcelActivity
    from bll.sources import importer

    _ = QApplication.instance() or QApplication([])
    page = ExcelActivity()
    page._exec_dialogs = False                                          # noqa: SLF001
    f = tmp_path / "本机的.xlsx"
    from openpyxl import Workbook

    wb = Workbook(); wb.active["A1"] = "编号"; wb.save(str(f))
    registered: list[str] = []
    real_connect = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real_connect(str(tmp_path / "e.db")))
    monkeypatch.setattr(importer, "import_file",
                        lambda c, p, **kw: (registered.append(str(p)) or importer.ImportResult(
                            True, 9, "已登记档案", cloud_note="")))
    monkeypatch.setattr("bll.files_open.local_path_for", lambda fid: (str(f), ""))
    page.on_files_dropped([str(f)])
    assert registered == [str(f)], "拖进来的表没先登记就开始改了"
    assert page._file_id == 9                                           # noqa: SLF001 - 保存后按它回传


def test_source_reviewed_is_marked_by_file_id_when_known(conn):
    """识别件从云端取回时路径是 cache/ 那份，按路径回标必然落空——有 id 按 id。"""
    from bll.formats.to_order import _mark_source_reviewed

    fid = _row(conn, src="D:/别的机器/识别件.png", key="erpf/blobs/aa/aa.png")
    _mark_source_reviewed(conn, str(Path("C:/cache/blobs/aa.png")), 1, source_file_id=fid)
    row = conn.execute("SELECT review_status, order_id FROM files WHERE id=?", (fid,)).fetchone()
    assert row[0] == "done" and row[1] == 1


# ================================================================ 没登录时不许静默（erpf-21 复现的两处）

def test_check_worker_says_when_the_vocabulary_could_not_be_loaded(monkeypatch):
    """词典打不开（没登录）时不许静默按字面比——语义规则的措辞会像查过词典一样。"""
    pytest.importorskip("PySide6")
    from activity.check_activity import _BoxCheckWorker

    monkeypatch.setattr(db, "connect", lambda *a, **k: (_ for _ in ()).throw(
        dbapi.DbUnavailable("这台机器还没登录过公司账号。")))
    vocab, note = _BoxCheckWorker._vocabulary()                          # noqa: SLF001
    assert vocab is not None
    # 2026-09-24 改版：词典页收进知识库，那句话改说「知识库「归一词典」」
    assert "没用上知识库「归一词典」" in note and "还没登录" in note


def test_chat_send_survives_a_failed_session_rename(monkeypatch):
    """rename_session 抛 DbUnavailable 时用户那条消息已经上屏——不能就此没了回复、也没有错误行。"""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from activity.chat_activity import ChatActivity

    _ = QApplication.instance() or QApplication([])
    page = ChatActivity()

    class _Svc:
        def rename_session(self, *a, **k):
            raise dbapi.DbUnavailable("这台机器还没登录过公司账号。")

    started: list[int] = []

    class _Worker:
        def __init__(self, *a, **k):
            pass

        def start(self):
            started.append(1)

    page._service = _Svc()                                              # noqa: SLF001
    page._session_id = 1                                                # noqa: SLF001
    page._session_titled = False                                        # noqa: SLF001
    page._worker = None                                                 # noqa: SLF001
    monkeypatch.setattr("activity.chat_activity.ChatTurnWorker", _Worker)
    monkeypatch.setattr(page, "_wire_worker", lambda w: None)
    page._input.setPlainText("你好")                                    # noqa: SLF001
    page._send()                                                        # noqa: SLF001
    assert started == [1], "起名失败把发送整个拦住了——用户看到的是永远没有回复"
    assert page._session_titled is False                                # noqa: SLF001 - 下次再起名


def test_chat_open_session_explains_when_history_cannot_be_read(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from activity.chat_activity import ChatActivity
    from ui.widgets.chat_bubbles import NoticeLine

    _ = QApplication.instance() or QApplication([])
    page = ChatActivity()

    class _Svc:
        def load_history(self, sid):
            raise dbapi.DbUnavailable("这台机器还没登录过公司账号。")

    page._service = _Svc()                                              # noqa: SLF001
    page._open_session(3)                                               # noqa: SLF001
    notices = [w for w in page.findChildren(NoticeLine)]
    assert notices and "还没登录" in notices[-1].text(), "消息区清空了却一个字不说"


# ================================================================ 写入侧：本机备份目录与指向本机目录的配置（当晚拍板）

def test_no_module_writes_a_local_backup_any_more():
    """用户「本机备份目录去掉」：复制进 archive/ 的函数、开关、把云端图纸下到 archive/ 的函数全没了。
    （把云端图纸下到 archive/ 的 `bll/erp_link/drawings.ensure_local` 所在的整个包 2026-10-14 随若依弃用删了，
    由 tests/test_wave5_dead_code_gone.py 的 GONE_MODULES 钉着。）"""
    import importlib.util

    from bll.sources import importer

    for name in ("archive_file", "_archive_enabled", "_archive"):
        assert not hasattr(importer, name), f"{importer.__name__}.{name} 又长回来了"
    assert importlib.util.find_spec("bll.erp_link") is None
    src = (ROOT / "tools" / "first_run_setup.py").read_text(encoding="utf-8")
    assert 'data_root / "archive"' not in src, "装机脚本又去建 archive/ 了"


def test_no_config_key_points_at_a_local_directory():
    """用户「指向本地目录的配置全不留」：paths.example.yaml 只剩发版那一段；四个键与其读取函数全没了。"""
    import yaml

    from bll.store import blobs

    cfg = yaml.safe_load((ROOT / "config" / "paths.example.yaml").read_text(encoding="utf-8")) or {}
    for key in ("export_root", "skills_root", "release_dir", "blob_source_dirs"):
        assert key not in cfg, f"paths.example.yaml 又出现了 {key}"
    src_cfg = yaml.safe_load((ROOT / "config" / "sources.example.yaml").read_text(encoding="utf-8")) or {}
    assert "archive_on_import" not in src_cfg
    assert not hasattr(blobs, "blob_source_dirs") and not hasattr(blobs, "_from_source_dirs")


def test_export_root_ignores_paths_yaml(tmp_path, monkeypatch):
    """（原先还查 AI 规矩 md 册子的目录；2026-09-30 规则并进规则库，册子不再生成）"""
    from bll import exports

    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path / "d")   # 数据盘只认这一处（2026-10-04）
    monkeypatch.setattr("bll.config.load_paths_config",
                        lambda: {"export_root": str(tmp_path / "x"), "skills_root": str(tmp_path / "y")})
    assert exports.export_root() == tmp_path / "d" / "exports"
    assert not (tmp_path / "x").exists() and not (tmp_path / "y").exists()
