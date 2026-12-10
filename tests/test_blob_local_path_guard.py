"""库里记的本机路径不许指挥程序去读任意一份文件（2026-11-04 安全评估 A1 / A7）。

`erpf_files` 谁都能写（插件直连、任何拿到 db.yaml 的人）。在此之前 `blobs._local_path_of`
只要那条路径上有文件就认：
- **网页服务端**会把它交给浏览器——写一行 `src_path = /opt/erpf/private/<公司>/auth.yaml`，
  从网页上就能下载到签令牌的密钥与别家公司的库口令；
- **电脑版**会把它补传进桶里、交给系统打开——指向同事本机的凭证文件就偷走了，
  指向 `\\某台机器\共享` 就把同事的 NTLM 哈希送了出去。

现在三条（`blobs._trusted_local`）：网络路径一律不碰；数据盘里本程序自己放文件的几处照旧认；
别处——网页服务端一概不认，电脑版只认内容 sha256 等于登记值的。
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import context  # noqa: E402
from bll.store import blobs  # noqa: E402


@pytest.fixture()
def data_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "明言大脑电脑版_data"
    root.mkdir()
    monkeypatch.setattr("bll.config._data_root", lambda: root)
    blobs._SHA_MEMO.clear()
    return root


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _web():
    ident = SimpleNamespace(username="czwx", server_id="jxqc", membership="basic")
    return context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g"))


def _put(path: Path, data: bytes = b"secret") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


# ---------------------------------------------------------------- 电脑版

def test_a_file_outside_the_data_disk_needs_its_registered_hash(tmp_path, data_root) -> None:
    """写库的人不知道同事那份文件的内容，自然算不出它的哈希——于是传不进桶里。"""
    victim = _put(tmp_path / "别人家" / "credential.json", b'{"token": "x"}')
    data, _n, why = blobs.content_for_upload({"src_path": str(victim), "sha256": "0" * 64})
    assert data is None and "对不上" in why
    data, _n, why = blobs.content_for_upload({"src_path": str(victim)})
    assert data is None


def test_an_original_whose_hash_matches_is_still_used(tmp_path, data_root) -> None:
    """单机没配云存储的厂：导入时登记的原件还在原处、内容没变，照旧补传。"""
    original = _put(tmp_path / "桌面" / "料单.xls", b"hello")
    data, name, why = blobs.content_for_upload({"src_path": str(original), "sha256": _sha(b"hello")})
    assert data == b"hello" and name == "料单.xls" and not why


def test_the_programs_own_folders_are_trusted_without_hashing(data_root) -> None:
    for sub in ("cache/blobs/桶/a.pdf", "exports/提料单.xlsx", "archive/客户/a.xls"):
        f = _put(data_root / sub, b"own")
        data, _n, why = blobs.content_for_upload({"src_path": str(f)})
        assert data == b"own" and not why, sub


@pytest.mark.parametrize("sub", ["config/db.yaml", "auth/credential.json", "logs/运行记录.log",
                                 "knowledge/pages.json"])
def test_secrets_inside_the_data_disk_are_not_the_programs_own_folders(data_root, sub) -> None:
    f = _put(data_root / sub)
    data, _n, _why = blobs.content_for_upload({"archive_path": str(f)})
    assert data is None, sub


def test_relocation_does_not_reach_the_config_folder(data_root) -> None:
    """「数据盘搬过家」那条重定位只是换个根，换完照样要过同一道判断。"""
    _put(data_root / "config" / "oss.yaml")
    stale = rf"X:\老盘\{data_root.name}\config\oss.yaml"
    data, _n, _why = blobs.content_for_upload({"src_path": stale})
    assert data is None


@pytest.mark.parametrize("raw", [r"\\attacker\share\x.xls", "//attacker/share/x.xls",
                                 r"\\?\UNC\attacker\share\x.xls", r"\\.\pipe\x"])
def test_network_paths_are_never_touched(data_root, monkeypatch, raw) -> None:
    """Windows 对 UNC 路径调一次 is_file 就会拿当前用户的身份去连那台机器。"""
    seen: list[str] = []
    real = Path.is_file

    def spy(self):
        seen.append(str(self))
        return real(self)

    monkeypatch.setattr(Path, "is_file", spy)
    assert blobs._local_path_of({"src_path": raw, "archive_path": raw}) == ""
    assert not any(s.replace("/", "\\").startswith("\\\\") for s in seen), seen


def test_relative_paths_are_not_trusted(data_root, monkeypatch, tmp_path) -> None:
    _put(tmp_path / "rel.xls", b"r")
    monkeypatch.chdir(tmp_path)
    assert blobs._local_path_of({"src_path": "rel.xls", "sha256": _sha(b"r")}) == ""


def test_reading_on_this_machine_is_fine_but_uploading_needs_the_hash(tmp_path, data_root) -> None:
    """在这台机器上打开、读一份本机文件不出这台机器，照旧认；补传进桶里才要核内容。"""
    victim = _put(tmp_path / "别处" / "x.xls")
    row = {"src_path": str(victim), "sha256": "1" * 64}
    assert blobs._local_path_of(row) == str(victim)
    assert blobs._local_path_of(row, blobs.UPLOAD) == ""
    assert blobs._local_path_of(row, blobs.EDITED) == ""


def test_materialize_does_not_push_a_colleagues_file_into_the_bucket(tmp_path, data_root) -> None:
    """取件时「还没上云就先补传」那一步：本机那份对不上登记的哈希，一个字节都不往桶里送。"""
    from bll.store import db as db_mod

    puts: list[str] = []
    client = SimpleNamespace(cfg=SimpleNamespace(key_prefix="erpf/blobs"),
                             object_exists=lambda key: False,
                             put_object=lambda key, data, **kw: puts.append(key))
    victim = _put(tmp_path / "别处" / "x.xls")
    conn = db_mod.connect(str(tmp_path / "m.db"))
    try:
        conn.execute("INSERT INTO files (sha256, src_path, kind) VALUES (?, ?, 'other')",
                     ("1" * 64, str(victim)))
        conn.commit()
        fid = conn.execute("SELECT id FROM files").fetchone()["id"]
        path, said = blobs.materialize(conn, {"id": fid}, client=client)
        assert puts == [] and "对不上" in said
        assert path == str(victim)          # 本机这份照旧给这台机器自己读
        assert conn.execute("SELECT oss_key FROM files WHERE id=?", (fid,)).fetchone()["oss_key"] in (None, "")
    finally:
        conn.close()


def test_resync_fallback_does_not_upload_an_untrusted_file(tmp_path, data_root) -> None:
    """「本机改过、还没回传」的退路同样只认可信的路径（把 mtime 写成 0 也骗不动）。"""
    from bll.store import db as db_mod

    victim = _put(tmp_path / "别处" / "y.xls")
    conn = db_mod.connect(str(tmp_path / "r.db"))
    try:
        conn.execute("INSERT INTO files (sha256, src_path, kind, mtime, oss_key) "
                     "VALUES (?, ?, 'other', 0, 'erpf/blobs/aa/x.xls')", ("2" * 64, str(victim)))
        conn.commit()
        fid = conn.execute("SELECT id FROM files").fetchone()["id"]
        ok, said = blobs.resync_if_changed(conn, fid)
        assert not ok and "没有这份文件的实体" in said
    finally:
        conn.close()


# ---------------------------------------------------------------- 网页服务端

def test_web_server_refuses_anything_outside_the_data_disk_even_with_the_right_hash(tmp_path, data_root) -> None:
    """服务器上数据盘以外是别家公司的数据盘与 /opt/erpf/private：哈希对得上也不认。"""
    secret = _put(tmp_path / "opt" / "erpf" / "private" / "jxqc" / "auth.yaml", b"cloud_secret: x")
    row = {"src_path": str(secret), "sha256": _sha(b"cloud_secret: x")}
    with _web():
        data, _n, why = blobs.content_for_upload(row)
    assert data is None
    assert "对不上" not in why, "网页上不许说「那份对不上」——那等于告诉浏览器服务器上那个位置有文件"


def test_web_server_still_uses_its_own_staging_and_cache(data_root) -> None:
    staged = _put(data_root / "web" / "users" / "jxqc-czwx" / "staged" / "7" / "料单.xls", b"s")
    cached = _put(data_root / "cache" / "blobs" / "桶" / "k.pdf", b"c")
    with _web():
        assert blobs._local_path_of({"src_path": str(staged)}) == str(staged)
        assert blobs._local_path_of({"src_path": str(cached)}) == str(cached)


def test_web_server_does_not_read_other_peoples_private_folders(data_root) -> None:
    """暂存只认 staged 那一层；同一个人目录下别的东西（对话名单、待办）不算。"""
    other = _put(data_root / "web" / "users" / "jxqc-czwx" / "todos.json")
    with _web():
        assert blobs._local_path_of({"src_path": str(other)}) == ""


# ---------------------------------------------------------------- 取件网址

def test_plain_http_urls_are_not_fetched(monkeypatch) -> None:
    monkeypatch.setattr(blobs, "fetch_hosts", lambda: ["good.example.com"])
    data, why = blobs._url_bytes("http://good.example.com/a.pdf")
    assert data is None and "https" in why


def test_fetch_does_not_follow_redirects_or_read_proxy_env(monkeypatch) -> None:
    monkeypatch.setattr(blobs, "fetch_hosts", lambda: ["good.example.com"])
    seen: dict = {}

    class _Resp:
        content = b"ok"

        def raise_for_status(self):
            return None

    import httpx

    def _get(url, **kw):
        seen.update(kw)
        return _Resp()

    monkeypatch.setattr(httpx, "get", _get)
    data, _why = blobs._url_bytes("https://good.example.com/a.pdf")
    assert data == b"ok"
    assert seen.get("follow_redirects") is False and seen.get("trust_env") is False
