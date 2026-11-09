# -*- coding: utf-8 -*-
"""连公司数据库（阿里云 RDS）要验证书、核主机名（2026-11-09 安全评估第二期 B8）。

真连两家 RDS 的那一遍在开发机上手跑过（不存在的账号走到 1045 = 证书验过了；换成 IP 连 = 主机名对不上被拒），
这里只钉住选法与报错，不联网。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import ssl

import pytest

from bll.store import dbapi, rds_ca

RDS = "rm-2zer4wo1r185lv7i3ko.mysql.rds.aliyuncs.com"

#: 与 rds_ca.py 文件头那张表逐字相同（两条网络路径各取一次核过）
FINGERPRINTS = {
    "BEIJING": "C8:79:26:E0:C6:60:5B:04:76:C4:DA:97:5F:95:A6:CD:12:32:45:C7:0F:D9:A3:B0:7E:A7:4D:26:EF:24:21:9D",
    "SHANGHAI": "13:58:E1:97:9D:D9:24:25:03:05:2E:8A:36:F9:B5:0B:16:98:F1:72:9B:24:74:D8:EE:29:06:F1:4D:A4:58:21",
}


def _fingerprint(pem: str) -> str:
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


@pytest.mark.parametrize("name", sorted(FINGERPRINTS))
def test_the_pinned_region_cas_are_the_ones_we_checked(name):
    assert _fingerprint(getattr(rds_ca, name)) == FINGERPRINTS[name]
    assert getattr(rds_ca, name) in rds_ca.PINNED


def test_the_pinned_cas_are_not_about_to_expire():
    """离到期不到半年就红：地区 CA 要换（换法见 rds_ca.py 文件头），不然到那天所有电脑都连不上库。"""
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
    assert len(ctx.get_ca_certs()) == 2
    # 新地区的写法（地域夹在中间）一样认
    assert isinstance(dbapi._ssl_for({}, "rm-x.mysql.cn-shanghai.rds.aliyuncs.com"), ssl.SSLContext)


def test_an_extra_ca_from_the_delivered_db_yaml_is_added():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ApsaraDB test region CA")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + dt.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(key, hashes.SHA256()))
    pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    assert len(dbapi._ssl_for({"ssl_ca_pem": pem}, RDS).get_ca_certs()) == 3
    # 写坏了的多加那一张不拖累钉住的那两张
    broken = "-----BEGIN CERTIFICATE-----\nnot a cert\n-----END CERTIFICATE-----\n"
    assert len(dbapi._ssl_for({"ssl_ca_pem": broken}, RDS).get_ca_certs()) == 2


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
