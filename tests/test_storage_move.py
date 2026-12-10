"""设置页「更换存储位置」的 bll 那一半（2026-11-19 用户：「设置里做一个改变存储路径的功能」）。

锁这几件事：
1. 新位置记在 ProgramData 那一份小文件里（`bll/data_location`），`bll.config._data_root` 先看它；
   **一个进程只读一次**（换了要重新打开才生效），记着的文件夹不在也照用（不悄悄退回 app.yaml 那一个）；
2. `storage_move.plan` 按新文件夹里现在有什么定做法（拷 / 换用 / 只记），盘根与装着别的东西的文件夹另起一层；
   网络位置、程序目录里、现在的数据文件夹里面、写不进去、地方不够一律不做、一个字不写；
3. `execute` 拷数据：库走 SQLite 备份、`cache\\blobs` 不拷、原来那一份一个字节不动；要紧的文件拷不过去整个不换、
   临时文件夹删干净、不记新位置；运行记录这类拷不过去照换、说几份；
4. 换过去之后第一次打开底栏那一句只说一次；库里记着的老路径按「从哪儿搬来的」到新位置找；
5. 重新打开的脚本纯 ASCII、等老进程退出再起程序。
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import data_location, storage_move  # noqa: E402


@pytest.fixture
def pointer(tmp_path, monkeypatch):
    """ProgramData 那一份落临时目录、本进程「读过的那一份」清空。"""
    folder = tmp_path / "programdata"
    monkeypatch.setattr(data_location, "DIR_OVERRIDE", folder)
    monkeypatch.setattr(data_location, "_FROZEN", {})
    return folder


@pytest.fixture
def program_dir(tmp_path, monkeypatch):
    """程序目录换成一个和数据无关的地方（仓库根下的临时目录在这台机器上本来就落在仓库里）。"""
    where = tmp_path / "程序"
    where.mkdir()
    monkeypatch.setattr(storage_move, "_program_dir", lambda: where)
    return where


def _old_root(tmp_path: Path) -> Path:
    """一个像样的数据盘根：单机库、配置、登录、导出、缓存（含不拷的 blobs）、运行记录。"""
    root = tmp_path / "旧盘" / "明之言ERPF系统_data"
    (root / "config").mkdir(parents=True)
    (root / "config" / "ui.yaml").write_text("theme: light\n", encoding="utf-8")
    (root / "auth").mkdir()
    (root / "auth" / "credential.json").write_text("{}", encoding="utf-8")
    (root / "exports").mkdir()
    (root / "exports" / "合同.xlsx").write_bytes(b"x" * 100)
    (root / "cache" / "blobs" / "bucket").mkdir(parents=True)
    (root / "cache" / "blobs" / "bucket" / "big.bin").write_bytes(b"b" * 5000)
    (root / "cache" / "kb").mkdir(parents=True)
    (root / "cache" / "kb" / "seed.pdf").write_bytes(b"seed")
    (root / "logs").mkdir()
    (root / "logs" / "运行记录.log").write_text("line\n", encoding="utf-8")
    conn = sqlite3.connect(str(root / "erpf.db"))
    conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, name TEXT)")
    conn.executemany("INSERT INTO orders (name) VALUES (?)", [("甲",), ("乙",), ("丙",)])
    conn.commit()
    conn.close()
    return root


# ---------------------------------------------------------------- 1 记新位置

def test_the_chosen_root_is_read_once_per_process(pointer, tmp_path) -> None:
    first = tmp_path / "第一处"
    data_location.write(first)
    assert data_location.chosen_root() == first
    data_location.write(tmp_path / "第二处")
    assert data_location.chosen_root() == first, "程序开着时换掉了数据盘根"
    assert data_location.pending_root() == tmp_path / "第二处"


def test_config_reads_the_pointer_before_app_yaml(pointer, tmp_path, monkeypatch) -> None:
    import bll.config as cfg_mod
    import tests.conftest as conftest

    monkeypatch.setattr(cfg_mod, "_data_root", conftest.REAL_DATA_ROOT_FN)
    missing = tmp_path / "拔掉的移动硬盘" / "数据"
    data_location.write(missing)
    assert cfg_mod.data_root() == missing, "记着的文件夹不在就退回了 app.yaml 那一个"


def test_no_pointer_means_app_yaml_as_before(pointer, monkeypatch) -> None:
    import bll.config as cfg_mod
    import tests.conftest as conftest

    monkeypatch.setattr(cfg_mod, "_data_root", conftest.REAL_DATA_ROOT_FN)
    assert data_location.chosen_root() is None
    assert data_location.pending_root() is None
    assert cfg_mod.data_root() == conftest.REAL_DATA_ROOT_FN()


def test_a_broken_pointer_file_is_ignored(pointer) -> None:
    pointer.mkdir(parents=True)
    (pointer / data_location.FILE_NAME).write_text("{not json", encoding="utf-8")
    assert data_location.chosen_root() is None
    (pointer / data_location.FILE_NAME).write_text('{"data_root": "相对路径"}', encoding="utf-8")
    assert data_location.read() == {"data_root": "相对路径"}
    data_location._FROZEN.clear()  # noqa: SLF001
    assert data_location.chosen_root() is None, "相对路径也认了"


def test_history_keeps_where_the_data_came_from(pointer, tmp_path) -> None:
    a, b, c = tmp_path / "A", tmp_path / "B", tmp_path / "C"
    data_location.write(b, moved_from=a)
    data_location.write(c, moved_from=b)
    assert data_location.previous_roots() == [b, a]
    data_location.write(a, moved_from=c)                 # 换回原来那一个：它不再算「从那儿搬来」
    assert data_location.previous_roots() == [c, b]


def test_inside_and_same_place_ignore_case_and_separators(tmp_path) -> None:
    root = tmp_path / "Data"
    assert data_location.same_place(root, str(root).upper() + os.sep) or os.name != "nt"
    assert data_location.inside(root / "cache" / "x", root)
    assert not data_location.inside(tmp_path / "Data2", root)


# ---------------------------------------------------------------- 2 判做法

def test_an_empty_folder_gets_a_copy(pointer, program_dir, tmp_path) -> None:
    old = _old_root(tmp_path)
    new = tmp_path / "新盘" / "数据"
    new.mkdir(parents=True)
    plan = storage_move.plan(new, old)
    assert plan.problem == ""
    assert plan.mode == storage_move.COPY and plan.target == new
    assert plan.files >= 5 and plan.total > 0
    assert plan.question == f"把数据拷到「{new}」，重新打开程序？" and plan.confirm == "拷过去"
    assert sorted(p.name for p in new.iterdir()) == [], "判做法的时候往新位置里留了东西"


def test_a_folder_with_other_things_gets_a_layer_of_its_own(pointer, program_dir, tmp_path) -> None:
    old = _old_root(tmp_path)
    busy = tmp_path / "新盘" / "别人的东西"
    busy.mkdir(parents=True)
    (busy / "照片.jpg").write_bytes(b"x")
    plan = storage_move.plan(busy, old)
    assert plan.problem == "" and plan.target == busy / old.name


def test_a_folder_with_data_is_used_as_it_is(pointer, program_dir, tmp_path) -> None:
    old = _old_root(tmp_path)
    other = tmp_path / "另一份" / "数据"
    (other / "config").mkdir(parents=True)
    plan = storage_move.plan(other, old)
    assert plan.mode == storage_move.USE and plan.target == other
    assert plan.question == f"换用「{other}」里已有的数据，重新打开程序？"


def test_nothing_to_copy_just_switches(pointer, program_dir, tmp_path) -> None:
    gone = tmp_path / "没有这个盘" / "数据"
    new = tmp_path / "新盘"
    new.mkdir()
    plan = storage_move.plan(new / "数据", gone)
    assert plan.mode == storage_move.SWITCH and plan.problem == ""
    assert plan.question.startswith("以后数据存到「")


@pytest.mark.parametrize("case", ["same", "inside", "program", "network", "relative"])
def test_places_that_are_refused(pointer, program_dir, tmp_path, case) -> None:
    old = _old_root(tmp_path)
    picked = {
        "same": old,
        "inside": old / "子文件夹",
        "program": program_dir / "数据",
        "network": Path(r"\\server\share\数据"),
        "relative": Path("相对"),
    }[case]
    plan = storage_move.plan(picked, old)
    assert plan.problem, f"{case} 没拦下"
    assert plan.mode in ("", storage_move.COPY, storage_move.USE, storage_move.SWITCH)
    assert not (old / "子文件夹").exists()


def test_not_enough_room_is_refused(pointer, program_dir, tmp_path, monkeypatch) -> None:
    import shutil

    old = _old_root(tmp_path)
    new = tmp_path / "小盘"
    new.mkdir()
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: shutil._ntuple_diskusage(100, 99, 1))  # noqa: SLF001
    plan = storage_move.plan(new, old)
    assert "放不下" in plan.problem


def test_a_folder_that_cannot_be_written_is_refused(pointer, program_dir, tmp_path, monkeypatch) -> None:
    old = _old_root(tmp_path)
    monkeypatch.setattr(storage_move, "_writable", lambda _f: "没有权限")
    plan = storage_move.plan(tmp_path / "只读盘", old)
    assert plan.problem.endswith("写不进去：没有权限")


# ---------------------------------------------------------------- 3 拷

def test_copy_brings_everything_but_the_blob_cache(pointer, program_dir, tmp_path) -> None:
    old = _old_root(tmp_path)
    new = tmp_path / "新盘" / "数据"
    before = sorted(str(p.relative_to(old)) for p in old.rglob("*"))
    seen: list = []
    out = storage_move.execute(storage_move.plan(new, old),
                               progress=lambda d, t, n: seen.append((d, t)), by="张三@电脑")
    assert out.ok, out.said
    assert (new / "config" / "ui.yaml").read_text(encoding="utf-8") == "theme: light\n"
    assert (new / "auth" / "credential.json").is_file()
    assert (new / "exports" / "合同.xlsx").read_bytes() == b"x" * 100
    assert (new / "cache" / "kb" / "seed.pdf").read_bytes() == b"seed"
    assert not (new / "cache" / "blobs").exists(), "云端文件缓存也拷过去了"
    conn = sqlite3.connect(str(new / "erpf.db"))
    assert [r[0] for r in conn.execute("SELECT name FROM orders ORDER BY id")] == ["甲", "乙", "丙"]
    conn.close()
    assert not [p for p in new.iterdir() if p.name.startswith(storage_move.STAGING_PREFIX)]
    assert sorted(str(p.relative_to(old)) for p in old.rglob("*")) == before, "原来那一份动了"
    assert seen and seen[-1][0] >= seen[-1][1] > 0
    data = data_location.read()
    assert data["data_root"] == str(new) and data["moved_from"] == [str(old)]
    assert data["changed_by"] == "张三@电脑"
    assert out.said.startswith(f"数据拷到了「{new}」，重新打开程序之后用它。原来那一份（{old}）没删。")


def test_a_required_file_that_will_not_copy_stops_everything(pointer, program_dir, tmp_path, monkeypatch) -> None:
    import shutil

    old = _old_root(tmp_path)
    new = tmp_path / "新盘" / "数据"
    real = shutil.copy2

    def picky(src, dst, *a, **k):
        if Path(src).name == "credential.json":
            raise PermissionError(13, "denied")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(storage_move.shutil, "copy2", picky)
    out = storage_move.execute(storage_move.plan(new, old))
    assert not out.ok
    assert out.said.startswith("没有换存储位置：「auth") and "拷不过去" in out.said
    assert "Errno" not in out.said
    assert list(new.iterdir()) == [], "拷了一半的留在新位置里"
    assert data_location.read() == {}, "没拷成也记了新位置"


def test_a_log_that_will_not_copy_is_only_counted(pointer, program_dir, tmp_path, monkeypatch) -> None:
    import shutil

    old = _old_root(tmp_path)
    new = tmp_path / "新盘" / "数据"
    real = shutil.copy2

    def picky(src, dst, *a, **k):
        if Path(src).suffix == ".log":
            raise PermissionError(13, "denied")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(storage_move.shutil, "copy2", picky)
    out = storage_move.execute(storage_move.plan(new, old))
    assert out.ok and len(out.skipped) == 1
    assert "有 1 份运行记录、浏览器档案这类文件没拷过去。" in out.said


def test_use_and_switch_only_record_the_place(pointer, program_dir, tmp_path) -> None:
    old = _old_root(tmp_path)
    other = tmp_path / "另一份"
    (other / "auth").mkdir(parents=True)
    out = storage_move.execute(storage_move.plan(other, old))
    assert out.ok and out.said == f"重新打开程序之后数据存到「{other}」。"
    assert not (other / "erpf.db").exists(), "换用已有数据时也拷了"
    assert data_location.read()["moved_from"] == []


def test_a_plan_with_a_problem_does_nothing(pointer, program_dir, tmp_path) -> None:
    old = _old_root(tmp_path)
    out = storage_move.execute(storage_move.plan(old, old))
    assert not out.ok and out.said == "现在用的就是这个文件夹。"
    assert data_location.read() == {}


# ---------------------------------------------------------------- 4 换过去之后

def test_the_note_is_said_once_after_switching(pointer, program_dir, tmp_path) -> None:
    old = _old_root(tmp_path)
    new = tmp_path / "新盘" / "数据"
    assert data_location.chosen_root() is None          # 程序一打开就读过一次（没换过）
    assert storage_move.execute(storage_move.plan(new, old)).ok
    assert data_location.take_note() == "", "还没重新打开就说了"
    data_location._FROZEN.clear()  # noqa: SLF001 - 模拟重新打开程序
    note = data_location.take_note()
    assert note.startswith(f"存储位置换成了「{new}」。原来那一份（{old}）没删。")
    assert data_location.take_note() == "", "说了第二遍"
    assert data_location.chosen_root() == new


def test_old_paths_in_the_database_are_found_in_the_new_place(pointer, program_dir, tmp_path,
                                                               monkeypatch) -> None:
    import bll.config as cfg_mod
    from bll.store import blobs

    old = _old_root(tmp_path)
    new = tmp_path / "新盘" / "别的名字"
    assert storage_move.execute(storage_move.plan(new, old)).ok
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: new)
    gone = str(old / "cache" / "kb" / "seed.pdf")
    assert blobs._relocated(gone) == str(new / "cache" / "kb" / "seed.pdf")   # noqa: SLF001
    assert blobs._relocated(str(tmp_path / "别处" / "x.pdf")) == ""           # noqa: SLF001


# ---------------------------------------------------------------- 5 重新打开

def test_the_restart_script_waits_for_the_old_process_and_starts_the_app(tmp_path) -> None:
    from bll.update import launcher

    cmd, cwd = launcher.plan_restart(tmp_path / "重开")
    bat = Path(cmd[3])
    text = bat.read_bytes()
    text.decode("ascii")                                   # 纯 ASCII
    assert b"\r\n" in text and b"tasklist.exe" in text and b'start "" "%APP%"' in text
    assert b"/SILENT" not in text, "只重开的脚本里起了安装器"
    assert cmd[:3] == ["cmd.exe", "/d", "/c"] and cmd[4] == str(os.getpid())
    assert Path(cmd[5]) == launcher.app_exe() and cwd == tmp_path / "重开"
