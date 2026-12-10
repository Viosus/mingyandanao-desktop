# -*- coding: utf-8 -*-
"""压缩包（2026-11-18 用户「现在需要可以在所有功能里面读压缩包」，`bll/archive.py`）。

锁的是：
- 认：只看内容（魔数），zip 里装的是 Office / OpenDocument 的不算压缩包；
- 解：中文名（GBK 存的 zip、标了 UTF-8 的 zip）、包里套包、tar / gz / bz2 / xz、`..` 路径不解、加了密码的不解、
  `__MACOSX` 这类垃圾不收、份数与大小的上限、同一份内容只解一次；
- rar / 7z 交给随包的 7-Zip（先于这台电脑上别的解压程序），钉死格式；一个都没有时照实说；
- 各个入口：读文件（`content`）、文件框（`from_files.expand_paths`）、核对（`read_box`）、导入（`importer`）、
  报价（`quote.inputs`）、明言AI 取库里的文件（`file_tools.without_archives`）、知识库导入（`maintain`）。

零联网：数据盘根由 conftest 换成每条用例自己的空目录，解出来的缓存落在那里。
"""

from __future__ import annotations

import bz2
import gzip
import io
import lzma
import os
import shutil
import struct
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import archive  # noqa: E402
from bll.formats import content, sniff  # noqa: E402


# ---------------------------------------------------------------- 造样本

class _GbkInfo(zipfile.ZipInfo):
    """名字按 GBK 存、不标 UTF-8 的那种 zip（中文 Windows 自带的压缩、老 WinRAR 存的）。"""

    __slots__ = ()

    def _encodeFilenameFlags(self):  # noqa: N802 - 盖 zipfile 的私有方法
        return self.filename.encode("gbk"), self.flag_bits & ~0x800


def _zip(path: Path, members: dict, *, gbk: bool = False) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            info = _GbkInfo(name) if gbk else zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return path


def _lock_member(path: Path, name: str) -> None:
    """把 zip 里某一份的「加了密」位打上（本地头与中央目录两处都打）。"""
    data = bytearray(path.read_bytes())
    raw = name.encode("utf-8")
    for sig, flag_at, name_len_at, name_at in ((b"PK\x03\x04", 6, 26, 30), (b"PK\x01\x02", 8, 28, 46)):
        i = 0
        while True:
            i = data.find(sig, i)
            if i < 0:
                break
            n = struct.unpack_from("<H", data, i + name_len_at)[0]
            if bytes(data[i + name_at:i + name_at + n]) == raw:
                struct.pack_into("<H", data, i + flag_at, struct.unpack_from("<H", data, i + flag_at)[0] | 1)
            i += 4
    path.write_bytes(bytes(data))


def _tar(path: Path, members: dict, mode: str = "w:gz") -> Path:
    with tarfile.open(path, mode) as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


def _rel(files) -> list[str]:
    root = archive.cache_root()
    return [Path(f).relative_to(root).as_posix().split("/", 1)[1] for f in files]


# ---------------------------------------------------------------- 认

def test_kind_is_judged_by_content_not_by_name(tmp_path):
    z = _zip(tmp_path / "表.xlsx", {"a.txt": b"x"})                  # 叫 xlsx，其实是压缩包
    office = _zip(tmp_path / "资料.zip", {"[Content_Types].xml": b"<x/>", "word/document.xml": b"<w/>"})
    (tmp_path / "rar.bin").write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 40)
    (tmp_path / "7z.bin").write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 40)
    gz = tmp_path / "a.gz"
    gz.write_bytes(gzip.compress(b"hello"))
    t = _tar(tmp_path / "x.tar", {"a.txt": b"x"}, mode="w")
    (tmp_path / "说明.txt").write_text("BZh 不是 bz2", encoding="utf-8")
    assert archive.kind_of(z) == "zip"
    assert archive.kind_of(office) == ""
    assert archive.kind_of(tmp_path / "rar.bin") == "rar"
    assert archive.kind_of(tmp_path / "7z.bin") == "7z"
    assert archive.kind_of(gz) == "gz"
    assert archive.kind_of(t) == "tar"
    assert archive.kind_of(tmp_path / "说明.txt") == ""
    assert sniff.sniff(z).kind == "archive"
    assert sniff.sniff(z).zh == "压缩包"
    assert sniff.sniff(office).kind == "docx"
    assert sniff.sniff(tmp_path / "rar.bin").kind == "archive"


def test_opendocument_is_not_unpacked_as_an_archive(tmp_path):
    ods = _zip(tmp_path / "表.ods", {"mimetype": b"application/vnd.oasis.opendocument.spreadsheet",
                                     "content.xml": b"<x/>", "META-INF/manifest.xml": b"<m/>"})
    got = sniff.sniff(ods)
    assert archive.kind_of(ods) == ""
    assert got.kind == "unknown" and "OpenDocument" in got.why


# ---------------------------------------------------------------- 解 zip

def test_gbk_and_utf8_names_come_out_right(tmp_path):
    a = _zip(tmp_path / "a.zip", {"合同/料单.txt": b"1"}, gbk=True)
    b = _zip(tmp_path / "b.zip", {"图纸/编号图.txt": b"2"})
    exp = archive.expand_paths([a, b])
    assert _rel(exp.files) == ["合同/料单.txt", "图纸/编号图.txt"]
    assert exp.said == "压缩包「a.zip」解开了 1 份；压缩包「b.zip」解开了 1 份。"


def test_unsafe_locked_and_junk_members_are_left_out_and_said(tmp_path):
    z = _zip(tmp_path / "资料.zip", {
        "合同.txt": b"ok",
        "../越界.txt": b"no",
        "__MACOSX/._合同.txt": b"junk",
        "Thumbs.db": b"junk",
        "~$合同.docx": b"lock",
        "密.pdf": b"secret",
    })
    _lock_member(z, "密.pdf")
    exp = archive.expand_paths([z])
    assert _rel(exp.files) == ["合同.txt"]
    assert "1 份加了密码，没解：密.pdf" in exp.said
    assert "1 份路径不安全" in exp.said and "越界.txt" in exp.said
    assert not (archive.cache_root().parent / "越界.txt").exists()


def test_an_archive_where_everything_is_locked_is_reported_as_locked(tmp_path):
    z = _zip(tmp_path / "全锁.zip", {"a.pdf": b"x", "b.pdf": b"y"})
    _lock_member(z, "a.pdf")
    _lock_member(z, "b.pdf")
    got = archive.unpack(z)
    assert not got.ok
    assert "加了密码" in got.error
    exp = archive.expand_paths([z])
    assert exp.files == [str(z)]                              # 解不开的照原样留在清单里
    assert str(z) in exp.failed


def test_absolute_and_drive_paths_land_inside_the_cache(tmp_path):
    z = _zip(tmp_path / "abs.zip", {"/etc/passwd.txt": b"x", "C:/Windows/a.txt": b"y"})
    exp = archive.expand_paths([z])
    root = archive.cache_root().resolve()
    assert len(exp.files) == 2
    for f in exp.files:
        assert root in Path(f).resolve().parents


def test_nested_archives_are_unpacked_up_to_the_depth_limit(tmp_path, monkeypatch):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("里层.txt", "x")
    outer = _zip(tmp_path / "外层.zip", {"包.zip": inner.getvalue(), "说明.txt": b"y"})
    exp = archive.expand_paths([outer])
    assert sorted(Path(f).name for f in exp.files) == ["说明.txt", "里层.txt"]
    assert exp.said.startswith("压缩包「外层.zip」解开了 1 份；里面套的压缩包「包.zip」解开了 1 份")
    shallow = dict(archive.DEFAULTS, max_depth=1)
    exp1 = archive.expand_paths([outer], cfg=shallow)
    assert sorted(Path(f).name for f in exp1.files) == ["包.zip", "说明.txt"]
    assert "超过 1 层，没再解：包.zip" in exp1.said


def test_limits_on_count_and_size_are_said_not_silent(tmp_path):
    z = _zip(tmp_path / "多.zip", {f"{i}.txt": b"x" for i in range(5)})
    exp = archive.expand_paths([z], cfg=dict(archive.DEFAULTS, max_files=3))
    assert len(exp.files) == 3
    assert "超过 3 份，后面的没解" in exp.said
    big = _zip(tmp_path / "大.zip", {"a.bin": b"0" * (2 * 1024 * 1024)})
    got = archive.unpack(big, cfg=dict(archive.DEFAULTS, max_file_mb=1))
    assert got.ok and not got.files
    assert any("太大" in s for s in got.skipped)


def test_the_same_archive_is_unpacked_once(tmp_path):
    z = _zip(tmp_path / "a.zip", {"x.txt": b"1"})
    copy = tmp_path / "另一个名字.zip"
    shutil.copy2(z, copy)
    first = archive.unpack(z)
    stamp = os.stat(first.files[0]).st_mtime_ns
    again = archive.unpack(copy)
    assert again.files == first.files
    assert os.stat(again.files[0]).st_mtime_ns == stamp
    Path(first.files[0]).unlink()                             # 有人动过缓存：重解
    third = archive.unpack(z)
    assert Path(third.files[0]).read_bytes() == b"1"


# ---------------------------------------------------------------- tar / 单份压缩

def test_tar_gz_and_single_compressed_files(tmp_path):
    tgz = _tar(tmp_path / "t.tar.gz", {"文件夹/图.txt": b"tar"})
    txz = _tar(tmp_path / "t.tar.xz", {"b.txt": b"xz"}, mode="w:xz")
    one = tmp_path / "下单.pdf.gz"
    with gzip.GzipFile(filename="下单.pdf", mode="wb", fileobj=one.open("wb")) as gzf:
        gzf.write(b"%PDF-x")
    bz = tmp_path / "说明.txt.bz2"
    bz.write_bytes(bz2.compress(b"bz"))
    xz = tmp_path / "备注.txt.xz"
    xz.write_bytes(lzma.compress(b"lz"))
    exp = archive.expand_paths([tgz, txz, one, bz, xz])
    assert [Path(f).name for f in exp.files] == ["图.txt", "b.txt", "下单.pdf", "说明.txt", "备注.txt"]
    assert Path(exp.files[2]).read_bytes() == b"%PDF-x"


def test_tar_links_are_not_extracted(tmp_path):
    t = tmp_path / "links.tar"
    with tarfile.open(t, "w") as tf:
        info = tarfile.TarInfo("a.txt")
        info.size = 1
        tf.addfile(info, io.BytesIO(b"a"))
        link = tarfile.TarInfo("evil")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        tf.addfile(link)
    got = archive.unpack(t)
    assert [Path(f).name for f in got.files] == ["a.txt"]
    assert any("链接" in s for s in got.skipped)


# ---------------------------------------------------------------- rar / 7z 交给外部程序

def test_rar_without_any_tool_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "EXTERNAL_TOOLS", False)
    (tmp_path / "a.rar").write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 40)
    (tmp_path / "a.7z").write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 40)
    exp = archive.expand_paths([tmp_path / "a.rar", tmp_path / "a.7z"])
    assert "压缩包「a.rar」解不开：这台电脑上没有能解 rar 的程序" in exp.said
    assert "这台电脑上没有能解 7z 的程序" in exp.said
    assert set(exp.failed) == {str(tmp_path / "a.rar"), str(tmp_path / "a.7z")}


def test_only_fixed_system_places_are_trusted_for_tools(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))                 # PATH 里放什么都不认
    for style, exe in archive._tool_candidates():           # noqa: SLF001
        text = str(exe).casefold()
        assert str(tmp_path).casefold() not in text
        from bll.config import data_root

        assert str(data_root()).casefold() not in text


def _rar5(files: list) -> bytes:
    """现造一份 rar5（只用「存储」不压缩那一种，照 RARLAB 公开的格式说明）：没有 WinRAR 也造得出来。"""
    import zlib

    def vint(n: int) -> bytes:
        out = bytearray()
        while True:
            b, n = n & 0x7F, n >> 7
            out.append(b | 0x80 if n else b)
            if not n:
                return bytes(out)

    def header(body: bytes) -> bytes:
        size = vint(len(body))
        return struct.pack("<I", zlib.crc32(size + body) & 0xFFFFFFFF) + size + body

    out = bytearray(b"Rar!\x1a\x07\x01\x00") + header(vint(1) + vint(0) + vint(0))
    for name, data in files:
        nb = name.encode("utf-8")
        body = (vint(2) + vint(0x0002) + vint(len(data)) + vint(0x0004) + vint(len(data)) + vint(0x20)
                + struct.pack("<I", zlib.crc32(data) & 0xFFFFFFFF) + vint(0) + vint(0) + vint(len(nb)) + nb)
        out += header(body) + data
    return bytes(out + header(vint(5) + vint(0) + vint(0)))


def test_the_bundled_7zip_is_tried_first(monkeypatch, tmp_path):
    fake = tmp_path / "toolchain" / "7zip" / "7z.exe"
    fake.parent.mkdir(parents=True)
    fake.write_bytes(b"MZ")
    monkeypatch.setattr(archive, "_bundled_7z", lambda: [fake])
    for kind in ("rar", "7z", "zip"):
        assert archive.tools_for(kind)[0] == ("7z", fake)


def test_the_bundled_7zip_lives_in_the_install_dir_or_the_repo_never_the_data_disk():
    from bll.config import data_root

    for exe in archive._bundled_7z():                       # noqa: SLF001
        text = str(exe).casefold()
        assert str(data_root()).casefold() not in text
        assert "toolchain" in text or str(ROOT / "packaging" / "7zip").casefold() in text


def test_7zip_is_pinned_to_the_format_we_recognised(tmp_path):
    rar5 = tmp_path / "a.rar"
    rar5.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 20)
    rar4 = tmp_path / "b.rar"
    rar4.write_bytes(b"Rar!\x1a\x07\x00" + b"\x00" * 20)
    seven = tmp_path / "c.7z"
    seven.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 20)
    exe, dest = Path("7z.exe"), tmp_path / "out"
    cmd = archive._command("7z", exe, rar5, dest, "rar")     # noqa: SLF001
    assert "-trar5" in cmd and "-smemx1g" in cmd
    assert "-trar" in archive._command("7z", exe, rar4, dest, "rar")       # noqa: SLF001
    cmd7 = archive._command("7z", exe, seven, dest, "7z")    # noqa: SLF001
    assert "-t7z" in cmd7 and not any(a.startswith("-smemx") for a in cmd7)
    assert "-tzip" in archive._command("7z", exe, seven, dest, "zip")      # noqa: SLF001
    # 「--」之后才是压缩包本身：文件名以「-」开头也不会被当成开关
    assert cmd[-2:] == ["--", str(rar5)]


_BUNDLED_7Z = ROOT / "packaging" / "7zip" / "7z.exe"


@pytest.mark.skipif(os.name != "nt" or not _BUNDLED_7Z.is_file(),
                    reason="要随包的 7-Zip（python tools/fetch_7zip.py 取回）")
def test_a_rar5_is_unpacked_by_the_bundled_7zip(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "_tool_candidates", lambda: [("7z", _BUNDLED_7Z)])
    rar = tmp_path / "图纸.rar"
    rar.write_bytes(_rar5([("合同.txt", "交期 10 天".encode("utf-8")), ("子/编号.txt", b"BL-1")]))
    assert archive.kind_of(rar) == "rar"
    got = archive.unpack(rar)
    assert got.ok, got.error
    top = Path(os.path.commonpath(got.files))
    by_name = {Path(f).relative_to(top).as_posix(): Path(f).read_bytes() for f in got.files}
    assert by_name == {"合同.txt": "交期 10 天".encode("utf-8"), "子/编号.txt": b"BL-1"}


@pytest.mark.skipif(os.name != "nt" or not _BUNDLED_7Z.is_file(),
                    reason="要随包的 7-Zip（python tools/fetch_7zip.py 取回）")
def test_a_locked_7z_is_reported_by_the_bundled_7zip(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setattr(archive, "_tool_candidates", lambda: [("7z", _BUNDLED_7Z)])
    src = tmp_path / "a.txt"
    src.write_text("x", encoding="utf-8")
    locked = tmp_path / "锁着的.7z"
    subprocess.run([str(_BUNDLED_7Z), "a", "-bd", "-t7z", "-psecret", "-mhe=on", str(locked), str(src)],
                   check=True, stdout=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    got = archive.unpack(locked)
    assert not got.ok and got.error == "加了密码，没有解。"


def test_fetch_7zip_check_names_what_is_missing(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("_fetch_7zip", str(ROOT / "tools" / "fetch_7zip.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    problems = mod.check(tmp_path)
    assert any("README.txt" in p for p in problems)
    assert any("7z.exe" in p for p in problems) and any("7z.dll" in p for p in problems)
    assert any("source/7z2606-src.7z" in p for p in problems)
    assert any("linux/7zzs" in p for p in mod.check_linux(tmp_path))
    # 官方那份 readme.txt 不取：Windows 上它会盖掉进 git 的 README.txt
    assert not any(n.lower() == "readme.txt" for n in mod.MEMBERS)
    assert (ROOT / "packaging" / "7zip" / "README.txt").is_file()


def test_the_build_chain_carries_the_bundled_7zip():
    spec = (ROOT / "ERPF.spec").read_text(encoding="utf-8")
    assert "_fetch_7zip.check(_SEVENZIP)" in spec and '"toolchain/7zip"' in spec
    assert "datas=_SEVENZIP_DATAS +" in spec
    bat = (ROOT / "build_installer.bat").read_text(encoding="utf-8")
    assert bat.index("tools\\fetch_7zip.py") < bat.index("build_windows.bat\"")
    verify = (ROOT / "tools" / "verify_dist.py").read_text(encoding="utf-8")
    assert "def sevenzip_problems" in verify and 'record("sevenzip"' in verify
    web = (ROOT / "web" / "deploy" / "publish_web.sh").read_text(encoding="utf-8")
    assert "fetch_7zip.py\" --linux" in web and "packaging/7zip/linux/7zzs" in web


_WIN_TAR = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "tar.exe"


@pytest.mark.skipif(os.name != "nt" or not _WIN_TAR.is_file(), reason="要 Windows 自带的 tar.exe")
def test_7z_made_by_windows_tar_is_unpacked_with_chinese_names(tmp_path):
    import subprocess

    src = tmp_path / "src"
    (src / "图纸").mkdir(parents=True)
    (src / "合同.txt").write_text("hello", encoding="utf-8")
    (src / "图纸" / "编号.txt").write_text("x", encoding="utf-8")
    out = tmp_path / "t.7z"
    # 写 7z 时 tar.exe 要一个临时文件：沙箱里的 %TEMP% 不一定写得进，指到这条用例自己的目录
    env = dict(os.environ, TEMP=str(tmp_path), TMP=str(tmp_path))
    made = subprocess.run([str(_WIN_TAR), "--format", "7zip", "-cf", str(out), "合同.txt", "图纸"], cwd=str(src),
                          capture_output=True, env=env)
    if made.returncode != 0 or not out.is_file():
        pytest.skip("这台电脑的 tar.exe 写不了 7z")
    exp = archive.expand_paths([out])
    if exp.failed:
        pytest.skip("这台电脑的 tar.exe 解不了 7z（Windows 10 那一版没带 lzma）：" + exp.said)
    assert sorted(_rel(exp.files)) == ["合同.txt", "图纸/编号.txt"]


# ---------------------------------------------------------------- 读文件

def test_read_content_reads_every_member_and_says_how_many(tmp_path):
    z = _zip(tmp_path / "资料.zip", {"a.txt": "交期 10 天".encode("utf-8"), "b.txt": "单价 380".encode("utf-8")})
    got = content.read_content(z)
    assert got.ok and got.kind == "multi"
    assert "【第 1 份 / 共 2 份：a.txt】" in got.text and "单价 380" in got.text
    assert got.flags[0] == "压缩包「资料.zip」解开了 2 份。"
    assert len(got.parts) == 2


def test_a_single_member_reads_like_that_file(tmp_path):
    z = _zip(tmp_path / "一份.zip", {"说明.txt": "只有这一份".encode("utf-8")})
    got = content.read_content(z)
    assert got.ok and got.kind == "text"
    assert got.text == "只有这一份"
    assert got.flags[0] == "压缩包「一份.zip」解开了 1 份。"


def test_names_from_the_library_are_used_in_what_is_said(tmp_path):
    z = _zip(tmp_path / "3f9a0c.bin", {"a.txt": b"x"})       # 云端取回的件本机叫哈希名
    got = content.read_contents([z], names={str(z): "客户资料.zip"})
    assert got.flags[0] == "压缩包「客户资料.zip」解开了 1 份。"


def test_an_archive_that_cannot_be_opened_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "EXTERNAL_TOOLS", False)
    bad = tmp_path / "x.rar"
    bad.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 40)
    got = content.read_content(bad)
    assert not got.ok
    assert "解不开" in got.note
    mixed = content.read_contents([bad, _zip(tmp_path / "好.zip", {"a.txt": b"ok"})])
    assert mixed.ok
    assert "压缩包「x.rar」解不开" in mixed.flags[0]


def test_nested_too_deep_does_not_recurse_forever(tmp_path, monkeypatch):
    """包里套包、一层套一层：超过上限的那一层照原样读成「层数太多」，不会一层层读下去。"""
    data = b"x"
    for i in range(6):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(f"层{i}.zip" if i else "底.txt", data)
        data = buf.getvalue()
    top = tmp_path / "套娃.zip"
    top.write_bytes(data)
    got = content.read_content(top)
    assert "没再解" in got.flags[0]


# ---------------------------------------------------------------- 入口

def test_file_boxes_get_the_members(tmp_path):
    from bll.check.from_files import expand_paths

    folder = tmp_path / "订单文件夹"
    folder.mkdir()
    _zip(folder / "打包.zip", {"料单.xls": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600})
    direct = _zip(tmp_path / "直接.zip", {"图.txt": b"x"})
    files, note = expand_paths([folder, direct])
    assert sorted(Path(f).name for f in files) == ["图.txt", "料单.xls"]
    assert "压缩包「打包.zip」解开了 1 份" in note and "压缩包「直接.zip」解开了 1 份" in note


def test_read_box_unpacks_library_archives(tmp_path):
    from bll.check.from_files import read_box

    z = _zip(tmp_path / "资料.zip", {"a.txt": b"line1\nline2"})
    box = read_box([z], label="核对框 1")
    assert [f.name for f in box.files] == ["a.txt"]


def test_ai_tools_get_the_members(tmp_path):
    from types import SimpleNamespace

    from bll.ai.file_tools import without_archives

    z = _zip(tmp_path / "h1.bin", {"合同.txt": b"x", "料单.txt": b"y"})
    got = without_archives(SimpleNamespace(paths=[str(z), str(tmp_path / "别的.pdf")], names=["客户资料.zip", "别的.pdf"],
                                           notes=[]))
    assert [Path(p).name for p in got.paths[:2]] == ["合同.txt", "料单.txt"]
    assert got.names == ["合同.txt", "料单.txt", "别的.pdf"]
    assert got.notes == ["压缩包「客户资料.zip」解开了 2 份。"]


def test_quote_reads_the_members_and_counts_them_on_the_archive(tmp_path):
    from bll.quote import inputs

    z = _zip(tmp_path / "规格.zip", {"规格.txt": "A1 2000*1000 2片 6mm钢化".encode("utf-8")})
    counts: dict = {}
    items, problems = inputs.items_from_sources([str(z)], counts=counts)
    assert problems[0] == "压缩包「规格.zip」解开了 1 份。"
    assert counts.get(str(z)) == len(items)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.sources import importer
    from bll.store import db as db_mod

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _file_names(conn) -> list[str]:
    return sorted(Path(str(r["src_path"])).name for r in conn.execute("SELECT src_path FROM files").fetchall())


def test_import_paths_registers_the_members_not_the_archive(conn, tmp_path):
    from bll.sources import importer

    z = _zip(tmp_path / "客户发的.zip", {"说明.txt": b"x", "图/照片.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 64})
    results, said, _parsed = importer.import_paths(conn, [str(z)])
    assert _file_names(conn) == ["照片.png", "说明.txt"]
    assert "压缩包「客户发的.zip」解开了 2 份" in said
    assert len(results) == 2


def test_import_file_parse_unpacks_and_reports_every_id(conn, tmp_path):
    from bll.sources import importer

    z = _zip(tmp_path / "资料.zip", {"a.txt": b"x", "b.txt": b"y"})
    res = importer.import_file(conn, z, parse=True)
    assert res.ok and res.fmt == "archive"
    assert len(res.file_ids) == 2 and res.file_id == res.file_ids[0]
    assert res.file_names == ["a.txt", "b.txt"]
    assert _file_names(conn) == ["a.txt", "b.txt"]


def test_import_file_register_only_keeps_the_archive_whole(conn, tmp_path):
    from bll.sources import importer

    z = _zip(tmp_path / "资料.zip", {"a.txt": b"x"})
    res = importer.import_file(conn, z, parse=False)
    assert res.ok and res.fmt == "archive"
    row = conn.execute("SELECT kind FROM files WHERE id = ?", (res.file_id,)).fetchone()
    assert row["kind"] == "archive"
    assert _file_names(conn) == ["资料.zip"]


def test_an_archive_that_cannot_be_opened_is_registered_whole(conn, tmp_path, monkeypatch):
    from bll.sources import importer

    monkeypatch.setattr(archive, "EXTERNAL_TOOLS", False)
    bad = tmp_path / "资料.rar"
    bad.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 40)
    _results, said, _parsed = importer.import_paths(conn, [str(bad)])
    assert _file_names(conn) == ["资料.rar"]
    assert "压缩包「资料.rar」解不开" in said


def test_chat_card_can_parse_an_archive(tmp_path):
    from bll.widgets import chat_text

    z = _zip(tmp_path / "资料.zip", {"a.txt": b"x"})
    fmt, _kind, line = chat_text.describe_file(z)
    assert fmt == "archive" and line.startswith("压缩包")
    assert chat_text.can_parse(fmt)


def test_knowledge_import_file_imports_each_member(conn, tmp_path, monkeypatch):
    from bll.knowledge import maintain

    seen: list[str] = []
    real = maintain.import_file

    def fake_document(conn_, path, **_kw):
        seen.append(Path(path).name)
        return f"导入了 {Path(path).name}"

    monkeypatch.setattr(maintain, "import_document", fake_document)
    pdf_like = b"%PDF-1.4\n%%EOF\n"
    z = _zip(tmp_path / "国标.zip", {"中空.pdf": pdf_like, "夹层.pdf": pdf_like})
    said = real(conn, z, rules=False, who="测试")
    assert seen == ["中空.pdf", "夹层.pdf"]
    assert said.startswith("压缩包「国标.zip」解开了 2 份。")
    assert maintain.import_precheck(z) == ""


# ---------------------------------------------------------------- 配置

def test_template_matches_code_defaults():
    data = yaml.safe_load((ROOT / "config" / "sources.example.yaml").read_text(encoding="utf-8"))
    assert data["archive"] == archive.DEFAULTS


def test_inbox_rereads_archives_it_once_could_not_read():
    """原先收件箱把压缩包记成「读不成」（读后记录公司共享，之后哪台都不再读）：这一版对那种记录再读一次。"""
    from bll.inbox import ai_read

    old = {"ok": False, "note": "这是一个压缩包，不是单独的文件。", "rev": 8}
    assert ai_read.stale(old, {"src_path": "资料.zip"}, {}) == ai_read.STALE_REV
    assert ai_read.stale(dict(old, rev=ai_read.READER_REV), {"src_path": "资料.zip"}, {}) == ""
    assert ai_read.stale({"ok": False, "note": "文件取不回来", "rev": 8}, {"src_path": "资料.zip"}, {}) == ""


def test_nested_archives_share_one_overall_limit(tmp_path):
    """包里套包时每一层各有上限，乘起来还是能炸：这一趟另有一道总的上限，超了后面的不再解。"""
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        for i in range(3):
            zf.writestr(f"{i}.txt", "x")
    outer = _zip(tmp_path / "外.zip", {f"包{i}.zip": inner.getvalue() for i in range(3)})
    exp = archive.expand_paths([outer], cfg=dict(archive.DEFAULTS, max_files=4))
    assert exp.spent_files <= 4 + 3
    assert "没再解：这一次解出来的已经超过上限" in exp.said


def test_web_format_box_gets_the_members_of_an_uploaded_archive(tmp_path):
    """网页版整理页（2026-11-18）：放进框的压缩包由服务器拆开，成员各挂一个暂存号交回浏览器，服务器上的路径不上屏。"""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from web.server import testing

    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三")})
    app, _fake = testing.make_app(fake)
    client = TestClient(app, base_url="https://testserver")
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    h = {"X-CSRF-Token": resp.json()["csrf"]}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("说明.txt", "交期 10 天")
        zf.writestr("备注.txt", "单价 380")
    with client:
        up = client.post("/api/uploads", params={"name": "客户资料.zip"}, content=buf.getvalue(), headers=h)
        assert up.status_code == 200, up.text
        got = client.post("/api/format/add", json={"sources": [{"src": f"staged-{up.json()['token']}"}]},
                          headers=h).json()
    entries = got["entries"]
    assert [e["name"] for e in entries] == ["说明.txt", "备注.txt"]
    assert all(e["src"].startswith("staged-") and e["kind"] == "text" for e in entries)
    assert "压缩包「客户资料.zip」解开了 2 份" in got["said"]
    assert "cache" not in str(got) and str(tmp_path) not in str(got)


# ---------------------------------------------------------------- 核对框（2026-11-24 用户：「核对功能里目前不知是否可以放进压缩文件进行读取」）

def _nested(tmp_path, depth: int) -> Path:
    """一层套一层的压缩包，最里面是一份 txt；`depth` = 一共几层压缩包。"""
    data = b"x"
    for i in range(depth):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(f"层{i}.zip" if i else "底.txt", data)
        data = buf.getvalue()
    top = tmp_path / "套娃.zip"
    top.write_bytes(data)
    return top


def test_a_too_deep_member_stays_a_row_after_the_check(tmp_path):
    """框里放进来时套得比 max_depth 还深、没再解的那一个：跑核对时不在 `read_box` 里再解一层（再解的话读的是它里面的文件，
    框里那一行对不上任何一份、跑完就从框里消失了），照原样读成一行、说没再解。"""
    from bll.check.from_files import expand_paths, read_box

    files, note = expand_paths([_nested(tmp_path, archive.DEFAULTS["max_depth"] + 1)])
    assert len(files) == 1 and archive.kind_of(files[0]) and archive.is_member(files[0])
    assert "没再解" in note
    box = read_box(files, label="核对框 1")
    assert [f.path for f in box.files] == files
    assert "没再解" in box.files[0].note


def test_the_file_pickers_list_archives():
    from bll.widgets import folder_text

    for suffix in archive.SUFFIXES:
        assert f"*.{suffix}" in folder_text.IMPORT_FILTER
    for suffix in ("doc", "wps", "csv", "txt"):
        assert f"*.{suffix}" in folder_text.IMPORT_FILTER
    assert folder_text.IMPORT_FILTER.endswith(";;所有文件 (*.*)")
    import activity.check_activity as ca
    import activity.orders_activity as oa

    assert ca._IMPORT_FILTER == oa._IMPORT_FILTER == folder_text.IMPORT_FILTER
