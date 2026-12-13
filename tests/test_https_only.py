# -*- coding: utf-8 -*-
"""账号服务与明言大脑服务器一律走加密连接（2026-11-09 安全评估第二期）。

老电脑数据盘上的 auth.yaml / brain.yaml 是 http 的，程序读的时候照代码里的名单换成 https；
证书验不过时说「这台电脑的日期和时间可能不对」，不说泛泛的「连不上」。
本机起一个自签证书的 TLS 服务，只连 127.0.0.1。
"""
from __future__ import annotations

import datetime as dt
import socket
import ssl
import threading

import httpx
import pytest
import yaml

from bll import errtext
from bll.auth import service
from bll.auth.auth_provision import base_url_allowed, secure_url
from bll.brain.settings import settings_from

HOST = "106.15.230.133"


@pytest.mark.parametrize("given,want", [
    (f"http://{HOST}", f"https://{HOST}"),
    (f"http://{HOST}/", f"https://{HOST}/"),
    (f"http://{HOST}:80/sales", f"https://{HOST}/sales"),
    (f"HTTP://{HOST}/sales?x=1", f"https://{HOST}/sales?x=1"),
    (f"https://{HOST}/sales", f"https://{HOST}/sales"),
    (f"http://{HOST}:8630", f"http://{HOST}:8630"),           # 写了别的端口：另一套服务，照原样
    ("http://127.0.0.1:8630", "http://127.0.0.1:8630"),       # 回环：开发机、网页版服务端连本机
    ("http://elsewhere.test/x", "http://elsewhere.test/x"),   # 名单外的主机不碰（白名单另有一道）
    (f"http://user@{HOST}/", f"http://user@{HOST}/"),         # 带用户名的不碰，白名单拒它
    ("http://[::1", "http://[::1"),                           # 解析不了的原样交回，不抛
    ("", ""),
])
def test_secure_url(given, want):
    assert secure_url(given) == want


def test_the_upgraded_address_still_passes_the_whitelist():
    assert base_url_allowed(secure_url(f"http://{HOST}"))


@pytest.mark.parametrize("host", ["mingyandanao.com", "www.mingyandanao.com"])
def test_the_brain_domain_is_https_and_allowed(host):
    """2026-12-12：明言大脑的备案域名先进白名单、发一版，备案号下来再切服务器配置。"""
    assert secure_url(f"http://{host}/sales") == f"https://{host}/sales"
    assert base_url_allowed(f"https://{host}")


@pytest.mark.parametrize("url", [
    "https://api.mingyandanao.com",          # 子域名不认：App 备案只报了光秃秃的域名
    "https://mingyandanao.com.evil.test",    # 冒充：域名后面再接一截
    "https://evilmingyandanao.com",          # 冒充：前面粘一截
    "https://mingyandanao.cn",               # .cn / .net 只跳转到 .com，不当账号服务地址
    "https://mingzhiyan.com",                # 官网的域名，不是账号服务
])
def test_lookalikes_of_the_brain_domain_are_refused(url):
    assert not base_url_allowed(url)


def test_an_old_http_auth_yaml_on_the_data_disk_is_read_as_https():
    from bll.config import user_config_dir

    path = user_config_dir() / "auth.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"enabled": True, "base_url": f"http://{HOST}", "server_id": "jx",
                                    "cloud_secret": "s" * 16}), encoding="utf-8")
    assert service.load_auth_config()["base_url"] == f"https://{HOST}"
    # 文件本身一个字不改：只在读的时候换
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["base_url"] == f"http://{HOST}"


def test_the_shipped_templates_already_say_https():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "config"
    assert yaml.safe_load((root / "auth.example.yaml").read_text(encoding="utf-8"))["base_url"] \
        == f"https://{HOST}"
    assert yaml.safe_load((root / "brain.example.yaml").read_text(encoding="utf-8"))["base_url"] \
        == f"https://{HOST}/sales"


def test_an_old_http_brain_address_is_read_as_https():
    assert settings_from({"base_url": f"http://{HOST}/sales/"}).base_url == f"https://{HOST}/sales"
    assert settings_from({"base_url": f"http://{HOST}:8650/sales"}).base_url == f"http://{HOST}:8650/sales"
    assert settings_from({"base_url": ""}).base_url == ""


def test_cert_failed_walks_the_exception_chain():
    inner = ssl.SSLCertVerificationError("certificate verify failed")
    try:
        try:
            raise inner
        except ssl.SSLError as exc:
            raise httpx.ConnectError("x") from exc
    except httpx.ConnectError as outer:
        assert errtext.cert_failed(outer)
    assert errtext.cert_failed(httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"))
    assert not errtext.cert_failed(httpx.ConnectError("[WinError 10061] 由于目标计算机积极拒绝"))
    assert not errtext.cert_failed(httpx.ReadTimeout("timed out"))


def _self_signed(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = dt.datetime.now(dt.timezone.utc)
    import ipaddress

    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
                           critical=False)
            .sign(key, hashes.SHA256()))
    cpath, kpath = tmp_path / "c.pem", tmp_path / "k.pem"
    cpath.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    kpath.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()))
    return cpath, kpath


@pytest.fixture
def untrusted_tls(tmp_path):
    """本机一个证书不受信任的 TLS 服务：握手时客户端就该拒。"""
    cpath, kpath = _self_signed(tmp_path)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(str(cpath), str(kpath))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(4)
    sock.settimeout(5)
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except OSError:
                continue
            try:
                with ctx.wrap_socket(conn, server_side=True):
                    pass
            except (ssl.SSLError, OSError):
                pass

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    yield f"https://127.0.0.1:{sock.getsockname()[1]}"
    stop.set()
    sock.close()


def test_login_says_the_clock_may_be_wrong_when_the_certificate_fails(untrusted_tls):
    cfg = {"enabled": True, "base_url": untrusted_tls, "server_id": "jx", "cloud_secret": "s" * 16,
           "timeout_s": 5}
    with pytest.raises(service.AuthError) as got:
        service.login("someone", "pw", cfg=cfg)
    assert str(got.value) == errtext.CERT_SAID


def test_the_brain_client_says_the_same_when_the_certificate_fails(untrusted_tls):
    from bll.brain.errors import from_transport

    try:
        with httpx.Client(trust_env=False, timeout=5) as c:
            c.get(untrusted_tls + "/api/me")
    except httpx.TransportError as exc:
        err = from_transport(exc, "127.0.0.1")
    assert str(err) == errtext.CERT_SAID + "。"
    assert err.maybe_sent is False
