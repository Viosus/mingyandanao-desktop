"""客户资料源：扫描、分类、增量、链接管理（纯 bll，零 Qt）。

重点锁四条：
- 系统对客户目录**只读**——扫完之后目录里一个文件都不许多、不许少、不许改；
- 判不出类别就是 unknown，**不猜**（把合同当料单解析会产出一堆假数据）；
- 视觉识别件（扫描件/图片）**永远不许自动解析入库**（CLAUDE.md 明令）；
- 截断了要**如实说**，不能让人以为扫全了。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.sources import store as src_store  # noqa: E402
from bll.sources.scanner import (  # noqa: E402
    can_auto_parse,
    classify_doc_kind,
    scan_folder,
)
from bll.store import db as db_mod  # noqa: E402

_XLS_HEAD = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
_PDF_HEAD = b"%PDF-1.4\n" + b"\x00" * 64
_DWG_HEAD = b"AC1032" + b"\x00" * 64
_PNG_HEAD = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _make_tree(root: Path) -> None:
    """造一个像真实客户文件夹的目录（含中文名、临时文件、嵌套）。"""
    (root / "山东冠鲁").mkdir(parents=True)
    (root / "山东冠鲁" / "26.8.13歇甲庄村料单.xls").write_bytes(_XLS_HEAD)
    (root / "山东冠鲁" / "26.8.17回传合同.pdf").write_bytes(_PDF_HEAD)
    (root / "山东冠鲁" / "~$歇甲庄村料单.xls").write_bytes(_XLS_HEAD)   # WPS 锁文件
    (root / "山东冠鲁" / "说明.txt").write_text("随手记", encoding="utf-8")

    (root / "山东冠鲁" / "图纸").mkdir()
    (root / "山东冠鲁" / "图纸" / "01-玻璃加工图.dwg").write_bytes(_DWG_HEAD)
    (root / "山东冠鲁" / "图纸" / "手绘草图.png").write_bytes(_PNG_HEAD)

    (root / ".git").mkdir()
    (root / ".git" / "config").write_bytes(_XLS_HEAD)


# ---------------------------------------------------------------- 分类

def test_classify_by_filename():
    assert classify_doc_kind("26.8.13歇甲庄村料单.xls") == "material_list"
    assert classify_doc_kind("26.8.17回传合同.pdf") == "contract"
    assert classify_doc_kind("T6-01 玻璃提料单-分单-0804.xls") == "material_list"
    assert classify_doc_kind("01-玻璃加工图.dwg") == "drawing"


def test_classify_returns_unknown_not_a_guess():
    """判不出就 unknown——分错类比不分类糟得多（铁律 3）。"""
    assert classify_doc_kind("随便什么文件.xls") == "unknown"
    assert classify_doc_kind("") == "unknown"


def test_scanned_images_never_auto_parse():
    """视觉识别件永远不许自动解析入库（qwen-vl 会编造公司名，见 CLAUDE.md）。"""
    assert can_auto_parse("pdf_scan") is False
    assert can_auto_parse("image") is False
    # 电子原件可以
    assert can_auto_parse("xls") is True
    assert can_auto_parse("xlsx") is True
    # 认不出格式的一律不许
    assert can_auto_parse("unknown") is False


# ---------------------------------------------------------------- 扫描

def test_scan_finds_documents_and_skips_junk(tmp_path):
    _make_tree(tmp_path)
    result = scan_folder(tmp_path)
    names = {Path(i.path).name for i in result.items}

    assert "26.8.13歇甲庄村料单.xls" in names
    assert "26.8.17回传合同.pdf" in names
    assert "01-玻璃加工图.dwg" in names
    assert "手绘草图.png" in names

    assert "~$歇甲庄村料单.xls" not in names     # WPS 锁文件
    assert "说明.txt" not in names               # 认不出格式的不收
    assert not any(".git" in i.path for i in result.items)


def test_scan_is_read_only(tmp_path):
    """**系统绝不动客户目录**：扫完前后目录内容必须一模一样。"""
    _make_tree(tmp_path)

    def snapshot():
        return sorted(
            (str(p.relative_to(tmp_path)), p.stat().st_size if p.is_file() else -1)
            for p in tmp_path.rglob("*"))

    before = snapshot()
    scan_folder(tmp_path)
    assert snapshot() == before


def test_scan_handles_chinese_paths(tmp_path):
    """铁律 7：全中文路径是常态，不是边界情况。"""
    deep = tmp_path / "客户资料" / "山东冠鲁玻璃" / "昌平区北七家镇歇甲庄村"
    deep.mkdir(parents=True)
    (deep / "带单价料单.xls").write_bytes(_XLS_HEAD)
    result = scan_folder(tmp_path)
    assert len(result.items) == 1
    assert result.items[0].doc_kind == "material_list"
    assert "歇甲庄村" in result.items[0].rel_path


def test_scan_reports_truncation_instead_of_lying(tmp_path, monkeypatch):
    """截断要如实说——静默截断会让人以为扫全了。"""
    from bll.sources import scanner

    folder = tmp_path / "多文件"
    folder.mkdir()
    for i in range(12):
        (folder / f"料单{i}.xls").write_bytes(_XLS_HEAD)

    monkeypatch.setattr(
        scanner, "_cfg", lambda: {"scan": {"max_files": 5, "max_depth": 6,
                                           "skip_dirs": [], "skip_patterns": []}})
    result = scan_folder(tmp_path)
    assert len(result.items) == 5
    assert "上限" in result.truncated and "5" in result.truncated
    assert "上限" in result.summary_text()


def test_scan_respects_stop(tmp_path):
    """界面点「停止」时中止，并如实说结果不完整。"""
    _make_tree(tmp_path)
    result = scan_folder(tmp_path, should_stop=lambda: True)
    assert "中止" in result.truncated and "不完整" in result.truncated


def test_scan_missing_folder_says_so(tmp_path):
    result = scan_folder(tmp_path / "根本不存在")
    assert result.items == []
    assert "不是一个能打开的文件夹" in result.truncated


def test_incremental_skips_unchanged(tmp_path):
    """增量：库里登记过且没改动的文件标 unchanged（共享盘上省掉算哈希）。"""
    _make_tree(tmp_path)
    conn = db_mod.connect(str(tmp_path / "t.db"))

    first = scan_folder(tmp_path, conn=conn)
    assert len(first.new_items) == len(first.items)

    # 把其中一个登记进库（含 mtime/size）
    item = [i for i in first.items if i.path.endswith(".xls")][0]
    conn.execute(
        "INSERT INTO files(src_path, kind, doc_kind, mtime, size_bytes)"
        " VALUES(?,?,?,?,?)",
        (item.path, item.fmt, item.doc_kind, item.mtime, item.size_bytes))
    conn.commit()

    second = scan_folder(tmp_path, conn=conn)
    same = [i for i in second.items if i.path == item.path][0]
    assert same.unchanged is True
    assert len(second.new_items) == len(second.items) - 1

    # 文件改了 → 又算新的
    Path(item.path).write_bytes(_XLS_HEAD + b"\x01" * 32)
    third = scan_folder(tmp_path, conn=conn)
    changed = [i for i in third.items if i.path == item.path][0]
    assert changed.unchanged is False
    conn.close()


def test_summary_is_chinese_and_counts(tmp_path):
    _make_tree(tmp_path)
    text = scan_folder(tmp_path).summary_text()
    assert "扫到" in text and "料单" in text and "合同" in text
    assert "None" not in text


# ---------------------------------------------------------------- 链接管理

def test_add_and_load_sources(tmp_path):
    conn = db_mod.connect(str(tmp_path / "t.db"))
    folder = tmp_path / "山东冠鲁"
    folder.mkdir()

    sid = src_store.add_data_source(conn, folder, customer_name="山东冠鲁玻璃")
    assert src_store.add_data_source(conn, folder) == sid      # 幂等

    sources = src_store.load_data_sources(conn)
    assert len(sources) == 1
    assert sources[0].label == "山东冠鲁"
    assert sources[0].customer_name == "山东冠鲁玻璃"
    assert sources[0].exists is True
    conn.close()


def test_source_status_says_when_unreachable(tmp_path):
    """共享盘断了要如实说，不装作正常。"""
    conn = db_mod.connect(str(tmp_path / "t.db"))
    src_store.add_data_source(conn, tmp_path / "断掉的盘")
    s = src_store.load_data_sources(conn)[0]
    assert s.exists is False
    assert "连不上" in s.status_text()
    conn.close()


def test_remove_source_keeps_files_and_data(tmp_path):
    """取消链接**只解除关系**：不删文件、不删已入库的单据。"""
    conn = db_mod.connect(str(tmp_path / "t.db"))
    folder = tmp_path / "客户"
    folder.mkdir()
    (folder / "料单.xls").write_bytes(_XLS_HEAD)
    sid = src_store.add_data_source(conn, folder)
    conn.execute(
        "INSERT INTO files(src_path, kind, source_id) VALUES(?, 'xls', ?)",
        (str(folder / "料单.xls"), sid))
    conn.commit()

    said = src_store.remove_data_source(conn, sid)
    assert "一个字没动" in said and "1 份单据仍在库里" in said
    assert (folder / "料单.xls").is_file()                 # 文件还在
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1  # 登记还在
    assert src_store.load_data_sources(conn) == []
    conn.close()


def test_banner_tells_user_to_link_a_folder(tmp_path):
    """用户反馈第 10 条：没链接时对话页要一直有行小字。"""
    conn = db_mod.connect(str(tmp_path / "t.db"))
    assert "还没有链接" in src_store.sources_banner_text(conn)

    folder = tmp_path / "客户"
    folder.mkdir()
    src_store.add_data_source(conn, folder)
    assert src_store.sources_banner_text(conn) == ""       # 好了就不啰嗦

    src_store.add_data_source(conn, tmp_path / "断掉的")
    assert "连不上" in src_store.sources_banner_text(conn)
    conn.close()


def test_customer_alias_lookup(tmp_path):
    conn = db_mod.connect(str(tmp_path / "t.db"))
    src_store.upsert_customer(conn, "山东冠鲁建设集团有限公司",
                              short_name="山东冠鲁", aliases=["冠鲁", "歇甲城"])
    assert src_store.find_customer(conn, "冠鲁").short_name == "山东冠鲁"
    assert src_store.find_customer(conn, "歇甲城") is not None
    assert src_store.find_customer(conn, "完全不相干的名字") is None

    # 重复建档不产生第二条，别名合并
    src_store.upsert_customer(conn, "山东冠鲁建设集团有限公司", aliases=["冠鲁玻璃"])
    assert len(src_store.load_customers(conn)) == 1
    assert "冠鲁玻璃" in src_store.load_customers(conn)[0].aliases
    conn.close()
