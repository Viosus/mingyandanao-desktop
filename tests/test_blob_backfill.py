"""文件本体补传上云（2026-09-12 用户「所有的文件没有都上传到 oss，导致 AI 读不了」）。

查真库查出来的实情：85 份文件里 75 份有 `oss_key`，ERPF 自己导入那条路
（`importer._upload_to_cloud`）一直是通的。**漏的是两类**：

1. **插件 erp-assistant 直连写库的行**（8 份图纸）：它把文件放在若依那个公共读桶上，
   `files.src_path` 记的是一条 URL 而不是本机路径。ERPF 既没有本体也没有 `oss_key`，
   `ensure_local` 只能回答「本机没有、云端也没有备份」——AI 就是这么读不到的。
2. **数据盘搬过家的行**（2 份导出文书）：路径还记着 `D:\\明之言ERPF系统_data\\…`，
   而出差包早搬到 E 盘了（同 CLAUDE.md「data_root 写错」那条事故的一家人）。

所以 `upload_file` 取内容有三个来源：本机实体 → 数据盘重定位 → 白名单内的取件网址。

这里锁五条：
- 三个来源都要能取到，且**取件网址必须过白名单**（`erpf_files` 谁都能写，
  不设名单等于让库里的一行字指挥客户端去访问任意地址）；
- 重定位**只按 data_root 之后的相对位置找，绝不满盘搜同名文件**（猜错就传错内容）；
- 一份都取不到时**如实说是哪一种情况**，不空传、不假装成功；
- 补传汇总要把「没传成的原因」带出来，只给个数字等于没说（铁律 3 / 6）；
- `upload_pending` 必须真的**有人调**——它早就写好却全仓零调用，等于功能不存在。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import blobs  # noqa: E402

_URL = "https://oceanjacy-big-event.oss-cn-beijing.aliyuncs.com/jxqcsystem/2026/07/25/a.pdf"


# ---------------------------------------------------------------- 本机实体

def test_local_file_is_the_first_choice(tmp_path) -> None:
    """数据盘以外的本机文件要内容对得上登记的 sha256 才认（2026-11-04 安全评估 A7）。"""
    f = tmp_path / "料单.xls"
    f.write_bytes(b"hello")
    data, name, why = blobs.content_for_upload({"archive_path": str(f),
                                                "sha256": blobs.content_sha256(f)})
    assert data == b"hello" and name == "料单.xls" and not why


def test_archive_wins_over_src(tmp_path, monkeypatch) -> None:
    """归档副本优先——原件可能被客户挪走或改过。两份都放在数据盘里本程序自己的地方，都可信，比的只是先后。"""
    monkeypatch.setattr("bll.config._data_root", lambda: tmp_path)
    (tmp_path / "archive").mkdir()
    (tmp_path / "exports").mkdir()
    a, s = tmp_path / "archive" / "归档.xls", tmp_path / "exports" / "原件.xls"
    a.write_bytes(b"A")
    s.write_bytes(b"S")
    data, _n, _w = blobs.content_for_upload({"archive_path": str(a), "src_path": str(s)})
    assert data == b"A"


# ---------------------------------------------------------------- 数据盘搬家

def test_path_on_an_old_data_disk_is_relocated(tmp_path, monkeypatch) -> None:
    """路径记的是旧数据盘时，按同样的相对位置在当前 data_root 下找。"""
    root = tmp_path / "明之言ERPF系统_data"
    (root / "exports").mkdir(parents=True)
    (root / "exports" / "提料单.xlsx").write_bytes(b"X")
    monkeypatch.setattr("bll.config._data_root", lambda: root)      # 数据盘只认这一处（2026-10-04）

    stale = r"D:\明之言ERPF系统_data\exports\提料单.xlsx"
    data, name, _why = blobs.content_for_upload({"src_path": stale})
    assert data == b"X" and name == "提料单.xlsx"


def test_relocation_never_guesses_a_same_named_file(tmp_path, monkeypatch) -> None:
    """**只按 data_root 之后的相对位置找**：同名但位置不同的不许当成它。

    猜错的代价不是「没传」，是**传了另一份文件的内容上去**，而且从此以假乱真（铁律 3）。
    """
    root = tmp_path / "明之言ERPF系统_data"
    (root / "别处").mkdir(parents=True)
    (root / "别处" / "提料单.xlsx").write_bytes(b"NOT THE SAME FILE")
    monkeypatch.setattr("bll.config._data_root", lambda: root)      # 数据盘只认这一处（2026-10-04）

    stale = r"D:\明之言ERPF系统_data\exports\提料单.xlsx"
    data, _n, why = blobs.content_for_upload({"src_path": stale})
    assert data is None and "没有可上传的内容" in why


# ---------------------------------------------------------------- 取件网址

def test_url_outside_the_allowlist_is_refused(monkeypatch) -> None:
    """名单之外一律不取。`erpf_files` 谁都能写，这条是安全边界不是优化。"""
    monkeypatch.setattr(blobs, "fetch_hosts", lambda: ["good.example.com"])
    data, _n, why = blobs.content_for_upload({"src_path": "https://evil.example.com/x.pdf"})
    assert data is None and "不在允许的取件主机名单里" in why


def test_empty_allowlist_takes_nothing(monkeypatch) -> None:
    monkeypatch.setattr(blobs, "fetch_hosts", lambda: [])
    data, _n, why = blobs.content_for_upload({"src_path": _URL})
    assert data is None and "名单" in why


def test_url_on_the_allowlist_is_fetched(monkeypatch) -> None:
    monkeypatch.setattr(blobs, "fetch_hosts",
                        lambda: ["oceanjacy-big-event.oss-cn-beijing.aliyuncs.com"])

    class _Resp:
        content = b"%PDF-1.4 fake"

        def raise_for_status(self):
            return None

    import httpx

    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp())
    data, name, why = blobs.content_for_upload({"src_path": _URL})
    assert data == b"%PDF-1.4 fake" and name == "a.pdf" and not why


def test_a_dead_url_says_so_instead_of_pretending(monkeypatch) -> None:
    monkeypatch.setattr(blobs, "fetch_hosts",
                        lambda: ["oceanjacy-big-event.oss-cn-beijing.aliyuncs.com"])
    import httpx

    def _boom(*a, **k):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(httpx, "get", _boom)
    data, _n, why = blobs.content_for_upload({"src_path": _URL})
    assert data is None and "没取到" in why


def test_allowlist_comes_from_config(monkeypatch) -> None:
    """铁律 4：名单在 config/oss.yaml，不写死在 Python 里。"""
    monkeypatch.setattr("bll.config.load_oss_config",
                        lambda: {"fetch_hosts": ["A.Example.COM ", ""]})
    assert blobs.fetch_hosts() == ["a.example.com"]


def test_config_template_ships_the_allowlist() -> None:
    import yaml

    cfg = yaml.safe_load((ROOT / "config" / "oss.example.yaml").read_text(encoding="utf-8"))
    assert "fetch_hosts" in cfg, "模板里没有 fetch_hosts，现场装完取不了插件的件"


# ---------------------------------------------------------------- 取不到时

def test_nothing_to_upload_is_reported_honestly() -> None:
    data, _n, why = blobs.content_for_upload({"src_path": "", "archive_path": ""})
    assert data is None and "没有可上传的内容" in why


# ---------------------------------------------------------------- 汇总话术

def test_failures_explain_why_not_just_a_count(tmp_path, monkeypatch) -> None:
    """「没传成 2 份」而不说为什么，等于让人去猜是网络、是名单还是文件没了。

    这两份的本体就在这台电脑上（内容对得上登记的），是这台电脑本来能传、传不上去的那一种——
    本体不在这台电脑上的不算没传成，见下一条。"""
    from bll.store import db as db_mod
    from bll.store import oss

    conn = db_mod.connect(str(tmp_path / "b.db"))
    for i in range(2):
        f = tmp_path / f"料单{i}.xls"
        f.write_bytes(f"body-{i}".encode())
        conn.execute("INSERT INTO files(sha256, src_path, kind, oss_key)"
                     " VALUES(?, ?, 'xls', '')", (blobs.content_sha256(f), str(f)))
    conn.commit()

    class _Down:
        cfg = oss.OssConfig.from_dict({"key_prefix": "erpf/blobs/"})

        def object_exists(self, _key):
            raise oss.OssUnavailable("云存储那边没响应")

    monkeypatch.setattr(oss, "load_client", lambda: _Down())
    ok, bad, said = blobs.upload_pending(conn)
    conn.close()
    assert (ok, bad) == (0, 2)
    assert "没传成的原因" in said and "2 份" in said


def test_bodies_on_other_machines_are_not_this_machines_failure(tmp_path, monkeypatch) -> None:
    """2026-11-23 用户「要解决客户端底部一直标红的问题」：补传那一轮每台电脑都跑、看的是整个公司库，
    别的电脑登记、本体只在那台电脑上的那几份，这台电脑每一轮都撞「本机没有这份文件」——
    原先全算成没传成，底栏红着清不掉。现在只数个数、不算没传成（`bad` 是 0，底栏就不红）。"""
    from bll.store import db as db_mod
    from bll.store import oss

    conn = db_mod.connect(str(tmp_path / "e.db"))
    for name in ("江辰合同.xlsx", "另一份.xlsx"):
        conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind, oss_key)"
                     " VALUES(?, ?, 'export', 'converted', '')",
                     ("ab" * 32, rf"Q:\别的电脑的数据盘\exports\{name}"))
    # 名单外主机的取件网址：每台电脑都一样取不了，也不算这台的失败
    conn.execute("INSERT INTO files(sha256, src_path, kind, oss_key) VALUES('u1', ?, 'url', '')",
                 ("https://not-allowed.example.com/a.pdf",))
    conn.commit()
    monkeypatch.setattr(oss, "load_client", lambda: object())
    ok, bad, said = blobs.upload_pending(conn)
    conn.close()
    assert (ok, bad) == (0, 0), "本体不在这台电脑上的不该算成这台电脑没传成"
    assert "3 份" in said and "不在这台电脑上" in said


def test_nothing_pending_says_so(tmp_path, monkeypatch) -> None:
    from bll.store import db as db_mod
    from bll.store import oss

    conn = db_mod.connect(str(tmp_path / "c.db"))
    monkeypatch.setattr(oss, "load_client", lambda: object())
    ok, bad, said = blobs.upload_pending(conn)
    conn.close()
    assert (ok, bad) == (0, 0) and "全都在云端" in said


def test_blank_key_is_the_only_shape_of_not_uploaded(tmp_path) -> None:
    """「没上云」只有空串一种写法——`oss_key` 在两个引擎上都是 NOT NULL DEFAULT ''。

    本来想照「contract_no = '' 漏掉 NULL」那一类去防 NULL，实查之后发现防不着：
    SQLite 的 DDL 与真库 `erpf_files.oss_key` 都是 NOT NULL，插件直连也写不进 NULL。
    所以这条锁的是**那个前提本身**——哪天有人把列改成可空，`upload_pending` 的筛选
    就得跟着改，这条会先红。
    """
    from bll.store import db as db_mod

    conn = db_mod.connect(str(tmp_path / "d.db"))
    conn.execute("INSERT INTO files(sha256, src_path, kind) VALUES('s1','','pdf')")
    conn.commit()
    row = conn.execute("SELECT oss_key FROM files WHERE sha256='s1'").fetchone()
    assert row["oss_key"] == "", "新行的 oss_key 不是空串，补传的筛选条件要跟着改"
    with pytest.raises(Exception):
        conn.execute("UPDATE files SET oss_key = NULL WHERE sha256 = 's1'")
    conn.close()


# ---------------------------------------------------------------- 真的有人调

def test_the_sweep_is_actually_wired_up() -> None:
    """`upload_pending` 早就写好却全仓零调用——函数在、没人调，功能就等于不存在
    （同 CLAUDE.md 记的 run_checks 那次）。这条盯着它的调用点还在。"""
    window = (ROOT / "activity" / "main_window.py").read_text(encoding="utf-8")
    assert "blobs.upload_pending" in window, "没有任何地方会自动补传，插件送来的文件永远上不了云"
    assert "class _BlobSweepWorker(QThread)" in window, "补传必须在工作线程里跑"

    # 发起时机在 main.py 的真启动那条路上，**不在窗口构造里**：埋在 __init__ 的话，
    # 离屏测试建完窗口就析构，几秒后回调打在死对象上，整个 pytest 进程崩（当天实测）。
    entry = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "window.start_blob_sweep" in entry, "没人发起补传"

    import inspect

    from activity.main_window import MainWindow

    # 只看真代码，注释里提一句「见 start_blob_sweep」是允许的
    code = [ln for ln in inspect.getsource(MainWindow.__init__).splitlines()
            if not ln.lstrip().startswith("#")]
    init = chr(10).join(code)
    assert "start_blob_sweep" not in init, "补传不该由建窗口这件事本身触发"


def test_sweep_is_quiet_unless_something_failed() -> None:
    """没待传的就别吭声；只有传不上去才在底栏报警——每次开机弹一句是噪声。"""
    import inspect

    from activity.main_window import MainWindow

    src = inspect.getsource(MainWindow._on_blob_sweep_done)   # noqa: SLF001
    assert "if bad:" in src and "set_alarm" in src
    assert "elif ok:" in src, "传成了也弹窗的话，天天开机天天弹"
