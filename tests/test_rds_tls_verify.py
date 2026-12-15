# -*- coding: utf-8 -*-
"""连公司数据库（阿里云 RDS）要验证书、核主机名（2026-11-09 安全评估第二期 B8）。

真连两家 RDS 的那一遍在开发机上手跑过（不存在的账号走到 1045 = 证书验过了；换成 IP 连 = 主机名对不上被拒），
这里钉住选法与报错，再在本机起一个 TLS 服务真握手：签名、主机名照验，有效期不看（同日复核后加）。不联网。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import socket
import ssl
import threading

import pytest

from bll.store import dbapi, rds_ca
from tests.every_row import every_row

RDS = "rm-2zer4wo1r185lv7i3ko.mysql.rds.aliyuncs.com"
TEST_HOST = "rm-test.mysql.rds.aliyuncs.com"

#: 与 rds_ca.py 文件头那张表逐字相同（两条网络路径各取一次核过）
FINGERPRINTS = {
    "BEIJING": "C8:79:26:E0:C6:60:5B:04:76:C4:DA:97:5F:95:A6:CD:12:32:45:C7:0F:D9:A3:B0:7E:A7:4D:26:EF:24:21:9D",
    "SHANGHAI": "13:58:E1:97:9D:D9:24:25:03:05:2E:8A:36:F9:B5:0B:16:98:F1:72:9B:24:74:D8:EE:29:06:F1:4D:A4:58:21",
}


def _fingerprint(pem: str) -> str:
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


@every_row("name", sorted(FINGERPRINTS))
def test_the_pinned_region_cas_are_the_ones_we_checked(name):
    assert _fingerprint(getattr(rds_ca, name)) == FINGERPRINTS[name]
    assert getattr(rds_ca, name) in rds_ca.PINNED


def test_the_pinned_cas_are_not_about_to_expire():
    """离到期不到半年就红。有效期本身不看，可地区 CA 到期前后阿里云续实例证书多半换新的那张——
    换了还没钉进来，那天所有电脑都连不上库（换法见 rds_ca.py 文件头）。"""
    ctx = ssl.create_default_context(cadata=rds_ca.PINNED)
    soon = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=180)
    for cert in ctx.get_ca_certs():
        until = dt.datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), dt.timezone.utc)
        assert until > soon, (cert["subject"], cert["notAfter"])


def test_rds_hosts_get_a_verifying_context():
    ctx = dbapi._ssl_for({}, RDS)
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert ctx.verify_flags & dbapi._PARTIAL_CHAIN
    assert not ctx.verify_flags & dbapi._X509_STRICT        # 阿里云那几张 basicConstraints 没标 critical
    assert ctx.verify_flags & dbapi._NO_CHECK_TIME          # 实例证书漏续、本机日期不对都不断（签名主机名照验）
    assert len(ctx.get_ca_certs()) == 2
    # 新地区的写法（地域夹在中间）一样认
    assert isinstance(dbapi._ssl_for({}, "rm-x.mysql.cn-shanghai.rds.aliyuncs.com"), ssl.SSLContext)


def _make_ca():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = dt.datetime.now(dt.timezone.utc)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ApsaraDB test region CA")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - dt.timedelta(days=900)).not_valid_after(now + dt.timedelta(days=900))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=False)   # 同阿里云：没标 critical
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    return cert, key


def _pem(cert) -> str:
    from cryptography.hazmat.primitives import serialization

    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def test_an_extra_ca_from_the_delivered_db_yaml_is_added():
    pem = _pem(_make_ca()[0])
    assert len(dbapi._ssl_for({"ssl_ca_pem": pem}, RDS).get_ca_certs()) == 3
    # 写坏了的多加那一张不拖累钉住的那两张
    broken = "-----BEGIN CERTIFICATE-----\nnot a cert\n-----END CERTIFICATE-----\n"
    assert len(dbapi._ssl_for({"ssl_ca_pem": broken}, RDS).get_ca_certs()) == 2
    # 夹着中文说明、BOM、全角空格的照样取得出那一张；写坏的那一张跳过、不抛（原先非 ASCII 是 TypeError 冒出去）
    noisy = "\ufeff# 某地区 CA（从控制台下载）\u3000\n" + pem + "\n备注：别删\n" + broken
    assert len(dbapi._ssl_for({"ssl_ca_pem": noisy}, RDS).get_ca_certs()) == 3
    assert len(dbapi._ssl_for({"ssl_ca_pem": "全是中文没有证书"}, RDS).get_ca_certs()) == 2
    assert len(dbapi._ssl_for({"ssl_ca_pem": 42}, RDS).get_ca_certs()) == 2


def test_the_other_choices():
    assert dbapi._ssl_for({"ssl": False}, RDS) is None
    assert dbapi._ssl_for({"ssl_ca": r"C:\ca.pem"}, RDS) == {"ca": r"C:\ca.pem"}
    assert dbapi._ssl_for({"ssl_verify": False}, RDS) == {"check_hostname": False}     # 应急口子
    assert dbapi._ssl_for({"ssl_verify": "false"}, RDS) != {"check_hostname": False}   # 只认真的 false
    assert dbapi._ssl_for({}, "db.factory.local") == {"check_hostname": False}         # 自建库照旧只加密


def test_a_certificate_failure_says_so(monkeypatch):
    def boom(**kw):
        assert isinstance(kw["ssl"], ssl.SSLContext)
        raise OSError(2003, "Can't connect to MySQL server on 'x' ([SSL: CERTIFICATE_VERIFY_FAILED] "
                            "certificate verify failed: unable to get local issuer certificate)")
    monkeypatch.setattr(dbapi.pymysql, "connect", boom)
    with pytest.raises(dbapi.DbUnavailable) as got:
        dbapi.connect_mysql({"host": RDS, "user": "erpf_app", "password": "p", "database": "d"}, tables=())
    assert "证书验不过" in str(got.value) and RDS in str(got.value)


# ---------------------------------------------------------------- 真握手：本机起一个 TLS 服务

def _leaf(tmp_path, ca, ca_key, *, host: str, expired: bool):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = dt.datetime.now(dt.timezone.utc)
    start, end = ((now - dt.timedelta(days=400), now - dt.timedelta(days=35)) if expired
                  else (now - dt.timedelta(days=1), now + dt.timedelta(days=300)))
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
            .issuer_name(ca.subject).public_key(key.public_key()).serial_number(2)
            .not_valid_before(start).not_valid_after(end)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    cpath, kpath = tmp_path / "leaf.pem", tmp_path / "leaf.key"
    cpath.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    kpath.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
    return cpath, kpath


def _connects(cpath, kpath, client_ctx, server_hostname) -> bool:
    """服务器亮出 cpath 那张证书，客户端照 client_ctx 验：握手成了 True，证书验不过 False。"""
    srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv.load_cert_chain(str(cpath), str(kpath))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    sock.settimeout(5)

    def serve():
        try:
            conn, _ = sock.accept()
            with srv.wrap_socket(conn, server_side=True):
                pass
        except (ssl.SSLError, OSError):
            pass

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    try:
        with socket.create_connection(sock.getsockname(), timeout=5) as raw:
            with client_ctx.wrap_socket(raw, server_hostname=server_hostname):
                return True
    except ssl.SSLCertVerificationError:
        return False
    finally:
        sock.close()
        th.join(5)


def test_an_expired_but_correctly_signed_instance_certificate_still_connects(tmp_path):
    ca, ca_key = _make_ca()
    cpath, kpath = _leaf(tmp_path, ca, ca_key, host=TEST_HOST, expired=True)
    assert _connects(cpath, kpath, dbapi._ssl_for({"ssl_ca_pem": _pem(ca)}, TEST_HOST), TEST_HOST)
    # 时间那一位关掉（看有效期）就连不上：证明放过的正是有效期这一样
    looks_at_time = dbapi._ssl_for({"ssl_ca_pem": _pem(ca)}, TEST_HOST)
    looks_at_time.verify_flags = looks_at_time.verify_flags & ~dbapi._NO_CHECK_TIME
    assert not _connects(cpath, kpath, looks_at_time, TEST_HOST)


def test_wrong_hostname_and_unknown_ca_are_still_refused(tmp_path):
    ca, ca_key = _make_ca()
    cpath, kpath = _leaf(tmp_path, ca, ca_key, host=TEST_HOST, expired=False)
    trusting = dbapi._ssl_for({"ssl_ca_pem": _pem(ca)}, TEST_HOST)
    assert _connects(cpath, kpath, trusting, TEST_HOST)
    assert not _connects(cpath, kpath, dbapi._ssl_for({"ssl_ca_pem": _pem(ca)}, TEST_HOST),
                         "rm-other.mysql.rds.aliyuncs.com")
    assert not _connects(cpath, kpath, dbapi._ssl_for({}, TEST_HOST), TEST_HOST)   # 只认钉住的两张：这张 CA 不认
