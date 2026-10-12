"""界面上只留一支强调色（2026-09-15 立的纪律）；这支颜色 2026-10-12 起是拂晓蓝（Ant Design 蓝）。

**2026-10-12 换色**：用户「现在的配色方案太素，去专业的配色网站找一套配色来」，拍板拂晓蓝 + Slate 灰
（口径与色阶在 theme.py 文件头）。「只留一支」不变：色相带从得到紫的 240–250 度换成 205–222 度
（浅色 blue-7 #0958D9 约 217 度、图标 blue-6 #1677FF 约 215 度、深色 blueDark-8 #65A9F3 约 211 度）。
**小眼睛从此跟主色，「眼睛是唯一例外」那一族护栏（`_ORIGINAL_EYE_BLUE` / `_is_that_blue` /
「老蓝不许回到眼睛之外」）删了**——它守的是「眼睛之外不许有这支蓝」，现在整个应用就是这支蓝。
`eye.*` 仍恰好五键、值钉在下面第 5 节。

**2026-09-24 改名重写**（原 test_orange_only.py）：用户要明言大脑电脑版「完全照抄得到大脑」，
被问到配色时拍板「连强调色也照抄得到」——橙退休，换成得到紫。**「只留一支」这条纪律不变**，
下面锁的四件事照旧，只把「是不是橙」换成「是不是得到紫」，渲染层深浅两套都验。

以下是 2026-09-15 的原始留档：
用户先拍板「橙色是新标准」，隔壁只换了选中态；用户随后报「整体美术设计非常混乱……
还是有很多绿色的文字和按键，以及页底一直有红色的数据库链接提示」。
截图 + 像素普查取证：接单页一屏上绿页标题、绿主按钮、绿页签下划线、绿阶段线，
配橙输入框、琥珀「发送」、褐橙底栏——四维度色与两支品牌绿一个都没退。

**2026-09-25 曾写明一个例外**：用户拍板「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」——
只有小眼睛本身和它自己的泡回到 2026-08-28 建它时的蓝（``eye.*`` 一族，见 theme.py）。
例外按名单放行（文件末尾第 5 节）并锁住不外溢。**2026-10-12 起例外取消**（见上），只留
「eye.* 恰好五键、QSS 里只用在眼睛自己的规则上、Python 里只许眼睛那几个模块取它」这几条结构护栏。

这里锁四件事：
1. QSS 里不许再引用绿族 token，也不许再手抄绿的 rgba；
2. QSS 里不许再有 `QWidget[themeKey=…]` 那一族规则——它靠设置页改主题时整树重抛光才翻色，
   翻出来的是当时窗口键的颜色，正是「颜色来回跳」的机制（离屏探针实测：窗口级
   set_theme_key 对已建好的子件不生效，PySide6 与 PySide2 同）；
3. 真渲染出来的颜色是橙不是绿（探针建真控件读 palette，不看源码）；
4. 底栏：常态不是色带、报警才红、几条通道互不覆盖、连库那句不截断。

**样式表只设在测试自己那棵小控件树上，绝不 `app.setStyleSheet`**（2026-09-15 全量里挂死，
erpf-44 定位到本文件第 9 个用例）：`app.setStyleSheet` 会把进程里**所有活着的控件**重抛光
一遍，全量跑到这儿时前面上千个用例漏下的窗口都还在——实测活着 24 个 MainWindow 时铺一次
要 31 秒、随窗口数超线性涨，几百个就是几分钟一个用例，看着就像等待循环没有出口。
单跑本文件 10 秒内全过，所以不是逻辑死循环。`widget.setStyleSheet` 只抛光那一棵子树，
与进程里堆了多少窗口无关。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.widgets import theme  # noqa: E402

STYLES = ROOT / "ui" / "styles"
_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
#: 界面上退休的绿族 token。后三支 2026-10-04 已从主题表里删掉（brand.headerGreen 随 W17，
#: brand.green / state.ok 随 D15；不许再有由 test_theme_tokens 锁），这里照旧扫：QSS 里写回
#: `@{state.ok}` 不光是把绿请回来，还是一个取不到值的占位符
_RETIRED = ("accent.order", "brand.green", "brand.headerGreen", "state.ok")
#: 绿的 rgba 手抄值（39,192,107 = 老 accent.order 深色值）
_GREEN_RGBA = re.compile(r"rgba\(\s*39\s*,\s*192\s*,\s*107")


def _qss_bodies():
    for path in sorted(STYLES.rglob("*.qss")):
        yield path, _COMMENT_RE.sub("", path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 1. 源码层：绿不再被引用

def test_qss_never_references_a_retired_green_token() -> None:
    bad = []
    for path, body in _qss_bodies():
        for key in _RETIRED:
            if f"@{{{key}}}" in body or f"@{{{key}|" in body:
                bad.append(f"{path.name}: @{{{key}}}")
        if _GREEN_RGBA.search(body):
            bad.append(f"{path.name}: 手抄的绿 rgba")
    assert not bad, "QSS 里还在引用绿：\n" + "\n".join(bad)


def test_qss_has_no_theme_key_rule_families() -> None:
    """四族 `QWidget[themeKey=…]` 规则整个退休——留一条就留了一条翻色的口子。"""
    bad = [f"{path.name}: {m}" for path, body in _qss_bodies()
           for m in re.findall(r"\[themeKey=\"\w+\"\]", body)]
    assert not bad, "还有按维度分色的规则：\n" + "\n".join(bad)


def test_the_four_dimension_keys_are_gone() -> None:
    """原先锁的是「四维度键都等于 accent.primary」；2026-10-04 第五波 QSS 里最后一处（menus.qss）
    改写成 accent.primary 之后连键一起删了——没有这四个键，就再没有「给某一页单配一色」的口子。"""
    for mode in ("dark", "light"):
        t = theme.tokens(mode)
        for dim in ("order", "check", "chat", "dwg"):
            assert f"accent.{dim}" not in t, f"{mode}：accent.{dim} 又回来了"


#: 各页那一行 `theme_key = "..."` 还没删的文件。第五波把资源页、会议页那两行交给两页的作者删，
#: 2026-10-05 收尾时删掉，名单清空；它只许空着——下面那条用例照旧要求没有一页再挂 theme_key
_THEME_KEY_LEFT: tuple[str, ...] = ()


def test_pages_no_longer_carry_a_theme_key() -> None:
    """themeKey 那条属性链路（每页挂一个维度键给 QSS 认）2026-10-04 拆干净：基类不再有 `theme_key`，
    各页那一行也删了（全仓没有一处读它；资源页、会议页那两行 2026-10-05 删完）。"""
    from activity._base import PageActivity

    assert not hasattr(PageActivity, "theme_key")
    carrying = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "activity").glob("*.py")
                      if re.search(r"^\s+theme_key\s*[:=]", p.read_text(encoding="utf-8"), re.M))
    assert carrying == sorted(_THEME_KEY_LEFT), (
        f"还挂着 theme_key 的页：{carrying}；名单上的是 {sorted(_THEME_KEY_LEFT)}"
        "（新冒出来的删掉，名单上已经删了的从 _THEME_KEY_LEFT 里拿掉）")


def _hls(hex_color: str):
    import colorsys

    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, lum, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, lum, s


def test_the_accent_is_dawn_blue() -> None:
    """2026-10-12 用户拍板拂晓蓝：强调色与图标色都是 Ant Design 那支蓝（色相 205–222°），
    深浅两套都是；任何一支 accent.* / state.info 都不许再是橙（色相 15–45° 且饱和）。
    2026-09-24 到 10-12 之间这里锁的是得到紫（240–250°）。"""
    for mode in ("dark", "light"):
        t = theme.tokens(mode)
        for key in ("accent.primary", "accent.icon"):
            hue, _lum, sat = _hls(t[key])
            assert 205 <= hue <= 222 and sat > 0.5, f"{mode} {key}={t[key]} 不是拂晓蓝"
        for key in [k for k in t if k.startswith("accent.")] + ["state.info"]:
            hue, _lum, sat = _hls(t[key])
            assert not (15 <= hue <= 45 and sat > 0.5), f"{mode} {key}={t[key]} 还是橙"
        assert t["state.info"].lower() == t["accent.primary"].lower(), f"{mode}：state.info 就是主色"
    # 浅色：按钮用 blue-7（原色 blue-6 压白字只有 4.1:1），图标用原色 blue-6；深色两处同一档
    light = theme.tokens("light")
    assert light["accent.primary"].lower() == "#0958d9" and light["accent.icon"].lower() == "#1677ff"
    assert theme.tokens("dark")["accent.primary"].lower() == "#65a9f3"


def test_warn_is_not_the_accent() -> None:
    """四维度并成橙之后，警示色若仍是那支橙，警告就和主按钮同色、再也跳不出来。"""
    for mode in ("dark", "light"):
        t = theme.tokens(mode)
        assert t["state.warn"].lower() != t["accent.primary"].lower(), mode


# ---------------------------------------------------------------- 2. 渲染层：真控件真颜色

def _app():
    """只保证 QApplication 存在。**不碰 app 级样式表**（原因见文件头）。"""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _styled(widget, mode: str = "dark"):
    """把某套主题的整份样式表设在**这一个控件**上，只抛光它那棵子树。"""
    from ui.styles.loader import load_app_stylesheet

    theme.set_mode(mode)
    widget.setStyleSheet(load_app_stylesheet())
    return widget


def _is_green(hex_color: str) -> bool:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return g > 110 and g > r + 40 and g > b + 30


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("role", ["primary", "outline"])
def test_buttons_render_the_accent_even_with_no_theme_key_ancestor(role: str, mode: str) -> None:
    """阶段底栏「导入第一份单据」那枚按钮建在任何 themeKey 祖先之外，
    原先命中的是 base.qss 无前缀的缺省绿规则，12 页上都是绿——这条就是照着它写的。"""
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QPushButton, QWidget

    _app()
    host = _styled(QWidget(), mode)
    btn = QPushButton("导入第一份单据", host)
    from ui.styles.loader import set_btn_role

    set_btn_role(btn, role)
    host.show()
    role_key = QPalette.ColorRole.Button if role == "primary" else QPalette.ColorRole.ButtonText
    got = btn.palette().color(role_key).name()
    assert not _is_green(got), f"btnRole={role} 渲染出来还是绿：{got}"
    assert got.lower() == theme.tokens(mode)["accent.primary"].lower(), got
    host.close()


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_page_title_is_not_green(mode: str) -> None:
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QLabel, QWidget

    _app()
    host = _styled(QWidget(), mode)
    title = QLabel("接单", host)
    title.setProperty("class", "pageTitle")
    host.show()
    got = title.palette().color(QPalette.ColorRole.WindowText).name()
    assert not _is_green(got), f"页标题还是绿字：{got}"
    host.close()


# ---------------------------------------------------------------- 3. 底栏

def test_footer_is_grey_by_default_and_red_only_on_alarm() -> None:
    from PySide6.QtGui import QPalette

    _app()
    from ui.widgets.footer_bar import FooterBar

    bar = _styled(FooterBar())
    bar.show()
    t = theme.tokens("dark")
    assert bar.palette().color(QPalette.ColorRole.Window).name().lower() == t["bg.chrome"].lower(), \
        "常态底栏该是壳层灰，不是满宽色带"
    bar.set_alarm(True, "补传完成：成功 0 份，没传成 3 份。")
    assert bar.palette().color(QPalette.ColorRole.Window).name().lower() == t["brand.alarmRed"].lower()
    bar.set_alarm(False)
    assert bar.palette().color(QPalette.ColorRole.Window).name().lower() == t["bg.chrome"].lower(), \
        "传成了要把红清掉"
    bar.close()


def test_a_notice_does_not_clobber_an_alarm() -> None:
    """「没有可返回的上一页」那句原先走 set_alarm(False, …)，会把补传报警的文字整个盖掉。"""
    _app()
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    bar.set_alarm(True, "补传完成：成功 0 份，没传成 3 份。")
    bar.notice("没有可返回的上一页", ms=600)
    assert "没有可返回" in bar._alarm_text.text()          # noqa: SLF001 - 短暂替换
    assert bool(bar._alarm_msg), "一句话不该把报警状态清掉"
    bar._end_notice()                                       # noqa: SLF001 - 等价于计时器到点
    assert "没传成 3 份" in bar._alarm_text.text(), "过时要回到报警文字"    # noqa: SLF001


def test_legacy_set_alarm_false_with_text_is_a_notice_not_a_status() -> None:
    """老调用方 set_alarm(False, 一句话) 照旧显示那句，但几秒后回到状态句。"""
    _app()
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    bar.set_status("公司数据库未连接")
    bar.set_alarm(False, "没有可返回的上一页")
    assert "没有可返回" in bar._alarm_text.text()          # noqa: SLF001
    bar._end_notice()                                       # noqa: SLF001
    assert bar._alarm_text.text() == "公司数据库未连接"     # noqa: SLF001


def test_db_status_line_is_not_truncated_into_half_a_sentence(monkeypatch) -> None:
    """「…到设置页「账号与权…」——半句话，指路那半截正好被切掉。全文进 tooltip，条上放整句。"""
    _app()
    from activity.main_window import MainWindow
    from bll.store import db, dbapi

    long_reason = ("这台机器还没登录过公司账号。公司数据库要登录之后才能连"
                   "——到设置页「账号与权限」登录一次，连接配置与权限会一起取回。")

    def boom(*a, **k):
        raise dbapi.DbUnavailable(long_reason)

    monkeypatch.setattr(db, "connect", boom)
    win = MainWindow()
    win.refresh_footer_stats()
    shown = win._footer._stats.text()                       # noqa: SLF001
    assert "…" not in shown, f"条上那句被截了：{shown}"
    assert "这台机器还没登录过公司账号" in shown
    assert win._footer._stats.toolTip() == long_reason      # noqa: SLF001
    assert win._footer.status_text == "公司数据库未连接", "左边不能同时写着「系统运行正常」"
    win.close()


# ---------------------------------------------------------------- 5. 小眼睛那一族（2026-10-12 起跟主色）

#: 2026-09-25 用户拍板「把小眼睛换回本来的蓝配色」时这一族是「只留一支强调色」唯一写明的例外；
#: 2026-10-12 换成拂晓蓝之后眼睛跟主色、例外取消。键的名单照旧钉死：名单外冒出一个新的 eye.* 键也要红，
#: 加一个就得有人来这儿过一眼，免得「眼睛那一族」悄悄长成第二套强调色。
_EYE_FAMILY = ("eye.body", "eye.soft", "eye.sclera", "eye.pupil", "eye.speaking")
#: 2026-10-12 定下来的底盘色：浅色 = 主色 blue-7；深色退一档 blueDark-7（主色那一档 #65A9F3 上眼白只有 2.09:1、
#: 白字 2.46:1，test_theme_tokens 的配对当场红，口径见 theme.py 文件头）
_EYE_BODY = {"dark": "#3c89e8", "light": "#0958d9"}
#: 眼睛那一族只许这些 Python 文件取：主题表本身、ui/widgets/eye_*.py、activity/eye_*.py
_EYE_MODULE_RE = re.compile(r"^(bll/widgets/theme\.py|ui/widgets/eye_\w+\.py|activity/eye_\w+\.py)$")
_QSS_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def test_the_eye_family_is_exactly_five_keys_and_follows_the_accent() -> None:
    for mode in ("dark", "light"):
        t = theme.tokens(mode)
        family = {k for k in t if k.startswith("eye.")}
        assert family == set(_EYE_FAMILY), \
            f"{mode}：眼睛那一族多了或少了键：{sorted(family ^ set(_EYE_FAMILY))}"
        assert t["eye.body"].lower() == _EYE_BODY[mode], \
            f"{mode}：eye.body 该是 {_EYE_BODY[mode]}（2026-10-12 拂晓蓝）"
        hue, _lum, sat = _hls(t["eye.body"])
        assert 205 <= hue <= 222 and sat > 0.5, f"{mode}：眼睛底盘与主色同一个色相带"
        for key in _EYE_FAMILY:
            hue, _lum, sat = _hls(t[key])
            assert not (15 <= hue <= 45 and sat > 0.5), f"{mode} {key}={t[key]} 还是橙（橙已弃用）"
    assert theme.tokens("light")["eye.body"].lower() == theme.tokens("light")["accent.primary"].lower(), \
        "浅色底盘就是主色"


def test_qss_uses_the_eye_family_only_on_the_eye() -> None:
    """QSS 里 @{eye.*} 只许写在选择器带 eye 的规则里，别处一律 accent.primary——眼睛跟主色之后这条仍成立：
    别的控件要主色就写 accent.primary，不借眼睛的键（键的语义是「眼睛自己的」）。
    （2026-09-27 S6 之后 QSS 里已经没有 @{eye.*}——圆钮是画的、颜色 paint 时现取；这条留着当护栏。）"""
    bad = []
    for path, body in _qss_bodies():
        for selector, rule in _QSS_RULE_RE.findall(body):
            if "@{eye." in rule and "eye" not in selector.lower():
                bad.append(f"{path.name}: {selector.strip()[:60]}")
    assert not bad, "眼睛的蓝用到了眼睛之外的规则上：\n" + "\n".join(bad)


def test_python_takes_the_eye_family_only_in_eye_modules() -> None:
    bad = []
    for folder in ("activity", "ui", "bll"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(ROOT).as_posix()
            text = path.read_text(encoding="utf-8-sig")
            used = [k for k in _EYE_FAMILY if f'"{k}"' in text or f"'{k}'" in text]
            if used and not _EYE_MODULE_RE.match(rel):
                bad.append(f"{rel}: {used}")
    assert not bad, "眼睛之外的模块取了眼睛的蓝：\n" + "\n".join(bad)
