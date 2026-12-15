# -*- coding: utf-8 -*-
"""头像能自己换、名字显示实际姓名（2026-10-21 用户：「让用户可以自己更改头像，并把用户名显示成实际名字，而非账号本身」）。

锁的几件事：
- `bll.avatar`：图摆正、裁方、缩到 256 存 PNG；按「公司 + 账号」分开存在数据盘；没登录没有头像；读不了的图说人话、不留半张图；
- `service.shown_name`：登录了就是账号服务记下的姓名，没记下 / 凭证是别人的才退回登录账号；
- 侧栏头像块：名字一行是姓名、悬停是登录账号；换过头像就画那张图；头像菜单「更换头像…」没登录时灰着、「恢复默认头像」换过才有；
- 壳层：菜单两项真的换得了、恢复得了，结果写底栏。

零联网：账号配置用 dict 注入、令牌本地签；数据盘是 conftest 给每条用例的空目录。
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from bll import avatar
from bll.auth import service
from bll.auth.tokens import sign_gls1
from tests import probes_shell as ps
from tests.every_row import every_row

_SECRET = "s3cret-not-real"


def _cloud(tmp_path: Path, *, username: str = "czzhy", name: str | None = "张浩雨", sid: str = "jxqc",
           cred_username: str | None = None) -> dict:
    """一份真签的登录凭证（同 `test_auth_ui_wiring._cfg`），凭证里可以带账号服务记下的姓名。"""
    token = sign_gls1(_SECRET, username, "pro", sid,
                      (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds"))
    cred = {"token": token, "saved_at": datetime.now().isoformat(timespec="seconds"),
            "username": cred_username if cred_username is not None else username}
    if name is not None:
        cred["name"] = name
    path = tmp_path / "credential.json"
    path.write_text(json.dumps(cred, ensure_ascii=False), encoding="utf-8")
    return {"enabled": True, "cloud_secret": _SECRET, "server_id": sid,
            "base_url": "http://106.15.230.133", "credential_path": str(path)}


def _image(path: Path, size=(400, 300), color=(220, 30, 30), *, exif_orientation: int = 0) -> Path:
    from PIL import Image

    img = Image.new("RGB", size, color)
    # 右半边涂成蓝色：裁方之后看得出取的是中间那一块
    for x in range(size[0] // 2, size[0]):
        for y in range(size[1]):
            img.putpixel((x, y), (30, 30, 220))
    kwargs = {}
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        kwargs["exif"] = exif.tobytes()
    img.save(path, format="JPEG" if path.suffix.lower() in (".jpg", ".jpeg") else "PNG", **kwargs)
    return path


# ================================================================ bll.avatar

def test_keys_split_by_company_and_account_and_nobody_has_none() -> None:
    cloud = service.Identity(username="czzhy", membership="pro", via="cloud", server_id="jxqc")
    other_co = service.Identity(username="czzhy", membership="pro", via="cloud", server_id="mzy")
    alone = service.Identity(username="本机", membership="admin", via="standalone")
    nobody = service.Identity(username="", membership="basic", via="cache", why_not="还没登录。")
    assert avatar.key_of(cloud) == "jxqc|czzhy"
    assert avatar.key_of(alone) == avatar.STANDALONE_KEY
    assert avatar.key_of(nobody) == ""
    assert avatar.path_of(avatar.key_of(cloud)) != avatar.path_of(avatar.key_of(other_co))
    assert avatar.path_of("") is None
    # 账号名不摆在磁盘上
    assert "czzhy" not in avatar.path_of("jxqc|czzhy").name


def test_save_makes_a_square_png_under_the_data_root(tmp_path) -> None:
    from PIL import Image

    from bll.config import data_root

    src = _image(tmp_path / "我的 照片.png", size=(400, 300))
    ok, said = avatar.save(src, "jxqc|czzhy")
    assert ok and said == "头像换好了。"
    saved = avatar.path_of("jxqc|czzhy")
    assert saved.is_file() and data_root() in saved.parents
    assert avatar.has("jxqc|czzhy")
    with Image.open(io.BytesIO(avatar.load("jxqc|czzhy"))) as img:
        assert img.format == "PNG" and img.size == (avatar.SIZE, avatar.SIZE)
        # 居中裁的：400×300 取中间 300×300，左右各一半红一半蓝
        left = img.getpixel((10, avatar.SIZE // 2))[:3]
        right = img.getpixel((avatar.SIZE - 10, avatar.SIZE // 2))[:3]
        assert left[0] > 150 and left[2] < 100 and right[2] > 150 and right[0] < 100
    assert not list(saved.parent.glob("*.tmp")), "临时文件要换掉，不留"


def test_save_turns_the_photo_upright_by_exif(tmp_path) -> None:
    """手机竖着拍的照片常是横着存、靠 EXIF 立起来的：不摆正就是一张躺着的头像。"""
    from PIL import Image

    # 存成 300 宽 200 高、EXIF 写「顺时针转 90 度看」（6）：摆正之后左边那半红色应该到了上面
    src = _image(tmp_path / "竖拍.jpg", size=(300, 200), exif_orientation=6)
    ok, _said = avatar.save(src, avatar.STANDALONE_KEY)
    assert ok
    with Image.open(io.BytesIO(avatar.load(avatar.STANDALONE_KEY))) as img:
        top = img.getpixel((avatar.SIZE // 2, 10))[:3]
        bottom = img.getpixel((avatar.SIZE // 2, avatar.SIZE - 10))[:3]
        assert top[0] > 150 and bottom[2] > 150, (top, bottom)


def test_unreadable_and_huge_images_are_refused_in_plain_words(tmp_path, monkeypatch) -> None:
    junk = tmp_path / "不是图.png"
    junk.write_text("这不是图片", encoding="utf-8")
    ok, said = avatar.save(junk, "jxqc|czzhy")
    assert not ok and said == "没换成头像：这不是能读的图片。"
    assert not avatar.has("jxqc|czzhy")

    ok, said = avatar.save(tmp_path / "不在.png", "jxqc|czzhy")
    assert not ok and said == "没换成头像：文件不在了。"

    monkeypatch.setattr(avatar, "MAX_PIXELS", 1000)
    ok, said = avatar.save(_image(tmp_path / "大.png", size=(400, 300)), "jxqc|czzhy")
    assert not ok and "太大了" in said and "400×300" in said
    assert not avatar.has("jxqc|czzhy")

    ok, said = avatar.save(_image(tmp_path / "图.png"), "")
    assert not ok and said == "没有登录，没有换头像。"


def test_a_failed_save_keeps_the_old_avatar(tmp_path) -> None:
    assert avatar.save(_image(tmp_path / "旧.png"), "jxqc|czzhy")[0]
    before = avatar.load("jxqc|czzhy")
    junk = tmp_path / "坏.png"
    junk.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)          # PNG 文件头后面是垃圾
    ok, _said = avatar.save(junk, "jxqc|czzhy")
    assert not ok
    assert avatar.load("jxqc|czzhy") == before


def test_clear_goes_back_to_the_default(tmp_path) -> None:
    assert avatar.save(_image(tmp_path / "图.png"), "jxqc|czzhy")[0]
    assert avatar.clear("jxqc|czzhy") == (True, "已恢复默认头像。")
    assert not avatar.has("jxqc|czzhy") and avatar.load("jxqc|czzhy") == b""
    assert avatar.clear("jxqc|czzhy")[0], "本来就没换过也算恢复成了"


# ================================================================ service.shown_name

def test_shown_name_is_the_real_name_not_the_login(tmp_path) -> None:
    cfg = _cloud(tmp_path)
    who = service.current_identity(cfg)
    assert who.username == "czzhy"
    assert service.shown_name(who, cfg) == "张浩雨"
    assert service.shown_name(cfg=cfg) == "张浩雨"


@every_row("kw", [{"name": None}, {"name": "  "}, {"cred_username": "别人"}])
def test_shown_name_falls_back_to_the_login_without_a_name_of_this_person(tmp_path, kw) -> None:
    """凭证里没记下姓名（老凭证、账号服务没填），或凭证上的账号不是这个人：退回登录账号，不认错人。"""
    cfg = _cloud(tmp_path, **kw)
    assert service.shown_name(cfg=cfg) == "czzhy"


def test_shown_name_standalone_and_nobody() -> None:
    assert service.shown_name(cfg={"enabled": False}) == service.STANDALONE_USERNAME
    nobody = service.Identity(username="", membership="basic", via="cache", why_not="还没登录。")
    assert service.shown_name(nobody, {"enabled": True}) == ""


# ================================================================ 侧栏头像块与菜单

@pytest.fixture()
def qapp():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _menu_items(bar) -> dict[str, bool]:
    menu = bar._build_account_menu()                                         # noqa: SLF001
    try:
        return {a.text(): a.isEnabled() for a in menu.actions() if a.text()}
    finally:
        menu.deleteLater()


def test_sidebar_shows_the_real_name_and_keeps_the_login_in_the_hover(qapp, tmp_path, monkeypatch) -> None:
    from ui.widgets.sidebar import Sidebar

    cfg = _cloud(tmp_path)
    monkeypatch.setattr(service, "load_auth_config", lambda: cfg)
    bar = Sidebar()
    try:
        bar.refresh_identity()
        assert ps.account_text(bar) == "张浩雨"
        assert "jxqc" in ps.account_detail(bar)
        assert bar._account.toolTip() == "账号：czzhy"                    # noqa: SLF001
        assert "czzhy" not in ps.account_text(bar) + ps.account_detail(bar)
        items = _menu_items(bar)
        assert items.get("更换头像…") is True and "恢复默认头像" not in items
        assert list(items)[-1] == "退出", "「退出」照旧在最后"
    finally:
        bar.deleteLater()
        qapp.processEvents()


def test_sidebar_paints_the_chosen_avatar(qapp, tmp_path, monkeypatch) -> None:
    from PySide6.QtGui import QColor

    from ui.widgets.sidebar import Sidebar

    cfg = _cloud(tmp_path)
    monkeypatch.setattr(service, "load_auth_config", lambda: cfg)
    from PIL import Image

    src = tmp_path / "绿.png"
    Image.new("RGB", (120, 120), (20, 200, 40)).save(src)
    assert avatar.save(src, "jxqc|czzhy")[0]
    bar = Sidebar()
    try:
        bar.refresh_identity()
        acc = bar._account                                                   # noqa: SLF001
        assert acc.has_avatar()
        assert "恢复默认头像" in _menu_items(bar)
        acc.resize(acc.sizeHint())
        shot = acc.grab().toImage()
        center = acc.avatar_rect().center()
        dpr = shot.devicePixelRatio() or 1.0
        px = QColor(shot.pixel(int(center.x() * dpr), int(center.y() * dpr)))
        assert px.green() > 150 and px.red() < 100, px.name()
        # 换个账号就是另一份：别人看不到这一张
        monkeypatch.setattr(service, "load_auth_config", lambda: _cloud(tmp_path, username="czlq", name="李群"))
        bar.refresh_identity()
        assert ps.account_text(bar) == "李群" and not acc.has_avatar()
    finally:
        bar.deleteLater()
        qapp.processEvents()


def test_change_avatar_is_greyed_when_nobody_is_signed_in(qapp, monkeypatch) -> None:
    from ui.widgets.sidebar import Sidebar

    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": True})
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: service.Identity(
        username="", membership="basic", via="cache", why_not="还没登录公司账号。"))
    bar = Sidebar()
    try:
        bar.refresh_identity()
        assert ps.account_text(bar) == "未登录"
        items = _menu_items(bar)
        assert items.get("更换头像…") is False and "恢复默认头像" not in items
    finally:
        bar.deleteLater()
        qapp.processEvents()


def test_standalone_machine_can_change_its_avatar_too(qapp, tmp_path, monkeypatch) -> None:
    from ui.widgets.sidebar import Sidebar

    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": False})
    assert avatar.save(_image(tmp_path / "图.png"), avatar.STANDALONE_KEY)[0]
    bar = Sidebar()
    try:
        bar.refresh_identity()
        assert ps.account_text(bar) == "本机" and bar._account.has_avatar()   # noqa: SLF001
        assert _menu_items(bar).get("更换头像…") is True
    finally:
        bar.deleteLater()
        qapp.processEvents()


# ================================================================ 壳层：菜单两项真的干活

def test_the_shell_changes_and_resets_the_avatar(qapp, tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QFileDialog

    from activity.main_window import MainWindow

    cfg = _cloud(tmp_path)
    monkeypatch.setattr(service, "load_auth_config", lambda: cfg)
    src = _image(tmp_path / "新头像.png")
    asked: list[str] = []

    def pick(parent, title, folder="", flt=""):                              # noqa: ARG001
        asked.append(title)
        return str(src), flt

    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(pick))
    win = MainWindow()
    notes: list[str] = []
    monkeypatch.setattr(win._footer, "notice", lambda text, ms=0: notes.append(text))   # noqa: SLF001
    try:
        win._sidebar.refresh_identity()                                      # noqa: SLF001
        win._on_account_action("avatar")                                     # noqa: SLF001
        assert asked == ["更换头像"]
        assert notes[-1] == "头像换好了。"
        assert avatar.has("jxqc|czzhy") and win._sidebar._account.has_avatar()   # noqa: SLF001

        win._on_account_action("avatar_reset")                               # noqa: SLF001
        assert notes[-1] == "已恢复默认头像。"
        assert not avatar.has("jxqc|czzhy") and not win._sidebar._account.has_avatar()   # noqa: SLF001

        # 选窗点了取消：什么都不做、不说话
        monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
        n = len(notes)
        win._on_account_action("avatar")                                     # noqa: SLF001
        assert len(notes) == n and not avatar.has("jxqc|czzhy")
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
