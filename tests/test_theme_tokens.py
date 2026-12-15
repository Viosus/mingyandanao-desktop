"""主题令牌与对比度测试。

两条主线：
1. **token 完整性**——扫全部 qss，任何未定义的 `@{token}` 直接失败（不静默留字面量）；
2. **对比度锁死第 14 条**——显式列出前景/背景配对，深浅两套都按 WCAG 算，
   正文 ≥ 4.5:1、大字与边框 ≥ 3.0:1。

为什么要有第 2 条：2026-08-27 用户反馈「词典和话术库的字体颜色需要和背景区分」，
排查发现词典页 Tab 标签只有 **1.03:1**（近白字画在近白底上）。根因是没铺 QPalette，
但色值本身也有几处偏暗（如 `#4a535f` 在页面底上只有 2.5:1）。这套测试防止改回去。

本测试**不依赖 Qt 窗口**，跑得很快。但它只能锁「配对的色值够不够亮」，
锁不住「某个控件忘了写 background-color」——那个只能靠截图人工过目。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.widgets import theme
from tests.every_row import every_row

STYLES = ROOT / "ui" / "styles"
_TOKEN_RE = re.compile(r"@\{([a-zA-Z][\w.]*)(?:\|(lighten|darken):(\d{1,3}))?\}")
_HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b")


def _qss_files() -> list[Path]:
    return sorted(STYLES.rglob("*.qss"))


# ---------------------------------------------------------------- token 完整性

def test_all_tokens_defined() -> None:
    """任何 qss 里用到的 token 都必须在 DARK 与 LIGHT 里有定义。"""
    dark, light = theme.tokens("dark"), theme.tokens("light")
    missing: list[str] = []
    for path in _qss_files():
        for m in _TOKEN_RE.finditer(path.read_text(encoding="utf-8")):
            key = m.group(1)
            if key not in dark:
                missing.append(f"{path.name}: @{{{key}}} 不在 DARK 里")
            if key not in light:
                missing.append(f"{path.name}: @{{{key}}} 不在 LIGHT 里")
    assert not missing, "有未定义的样式令牌：\n" + "\n".join(missing)


def test_dark_and_light_have_same_keys() -> None:
    """两套主题的键必须一一对应，否则切过去就有控件失色。"""
    dark, light = set(theme.tokens("dark")), set(theme.tokens("light"))
    assert dark == light, f"仅深色有：{dark - light}；仅浅色有：{light - dark}"


_QSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


def test_qss_has_no_hardcoded_colors() -> None:
    """qss **规则里**不该再有硬编码色值（全部走 token，否则切主题时切不动）。

    先剥注释再扫：注释里写具体色值恰恰是该鼓励的——「浅色下 bg.card 与阶段条
    底色同为 #ffffff，所以这里不能用它」这种踩坑记录，正是下一个人最需要看到的
    东西（2026-08-28 被这条测试误伤过一次）。
    """
    offenders = []
    for path in _qss_files():
        body = _QSS_COMMENT_RE.sub("", path.read_text(encoding="utf-8"))
        found = _HEX_RE.findall(body)
        if found:
            offenders.append(f"{path.name}: {sorted(set(found))}")
    assert not offenders, "qss 规则里仍有硬编码色值：\n" + "\n".join(offenders)


def test_substitution_produces_valid_colors() -> None:
    """替换后的样式表里不该残留占位符，且色值合法。"""
    from ui.styles.loader import load_app_stylesheet

    before = theme.current_mode()
    for mode in ("dark", "light"):
        theme.set_mode(mode)
        qss = load_app_stylesheet()
        assert "@{" not in qss, f"{mode} 模式下仍有未替换的占位符"
        for color in _HEX_RE.findall(qss):
            assert len(color) == 7, f"{mode}: 非法色值 {color}"
    theme.set_mode(before)          # 还回原来那套，别让后面的用例在另一套主题里跑


def test_default_mode_is_light() -> None:
    """2026-09-24 起浅色是缺省（照抄得到大脑）；未知模式回落缺省，不回落深色。"""
    assert theme.DEFAULT_MODE == "light"
    assert theme.tokens("no-such-mode") == theme.tokens("light")


def test_unknown_token_raises_with_location() -> None:
    """未定义 token 必须报错并指明出处，不能静默留字面量。"""
    from ui.styles.loader import _sub_tokens

    with pytest.raises(KeyError) as ei:
        _sub_tokens("QWidget { color: @{no.such.token}; }", theme.tokens(), "假文件.qss")
    msg = str(ei.value)
    assert "假文件.qss" in msg and "no.such.token" in msg


# ---------------------------------------------------------------- 对比度

def _luminance(hex_color: str) -> float:
    """WCAG 相对亮度。"""
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(fg: str, bg: str) -> float:
    l1, l2 = _luminance(fg), _luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


# (前景 token, 背景 token, 最低对比度, 说明)
# 正文类 4.5:1；大字/次要文字/边框 3.0:1。
CONTRAST_PAIRS = [
    ("text.primary", "bg.app", 4.5, "正文 on 页面底"),
    ("text.primary", "state.errorSoft", 4.5, "拖丢区文字 on 淡红底"),
    ("text.primary", "bg.panel", 4.5, "正文 on 面板"),
    ("text.primary", "bg.card", 4.5, "正文 on 卡片"),
    ("text.primary", "bg.input", 4.5, "输入框文字"),
    ("text.secondary", "bg.app", 4.5, "次要文字 on 页面底"),
    ("text.secondary", "bg.panel", 4.5, "次要文字 on 面板"),
    ("text.hint", "bg.app", 4.0, "提示文字 on 页面底"),
    ("text.hint", "bg.panel", 4.0, "提示文字 on 面板"),
    ("text.faint", "bg.app", 4.0, "弱提示 on 页面底（原 #4a535f 只有 2.5:1）"),
    # 第 14 条点名的三处
    ("tab.text", "tab.bg", 4.0, "Tab 标签文字（用户点名：原 1.03:1）"),
    ("tab.selText", "tab.selBg", 4.5, "选中 Tab 文字"),
    ("text.secondary", "tab.paneBg", 4.0, "Tab 内容区上的提示文字（原 2.37:1）"),
    ("menu.text", "menu.bg", 4.5, "右键菜单（原 1.03:1）"),
    ("tooltip.text", "tooltip.bg", 4.5, "工具提示（原 1.15:1）"),
    # 表格
    ("text.primary", "table.row", 4.5, "表格正文"),
    ("text.primary", "table.rowAlt", 4.5, "表格斑马行"),
    ("text.primary", "table.sel", 4.5, "表格选中行"),
    ("text.secondary", "table.header", 4.0, "表头"),
    # 选中态三件套（2026-09-15 由蓝改橙，一起锁上）
    ("text.primary", "menu.sel", 4.5, "右键菜单选中项"),
    ("text.primary", "bg.active", 4.5, "阶段按钮/会话列表选中项"),
    ("text.secondary", "bg.active", 4.0, "选中项上的次要文字"),
    # 分栏底色（用户反馈第 5 条）：每一档上面都要能看清正文与提示文字
    ("text.primary", "bg.rail", 4.5, "会话列表栏正文"),
    ("text.primary", "bg.chat", 4.5, "对话流正文"),
    ("text.primary", "bg.work", 4.5, "工作区正文"),
    ("text.hint", "bg.rail", 4.0, "会话列表栏的提示文字"),
    ("text.hint", "bg.chat", 4.0, "对话流的提示文字"),
    # 强调色（大字/边框级，3.0 足够）。四维度键 accent.order / check / chat / dwg 原先在这里逐个列着，
    # 2026-10-04 第五波连键一起删了（不许回来：test_retired_tokens_gone），只剩下面那一支 accent.primary
    ("state.error", "bg.app", 3.0, "错误色"),
    ("state.warn", "bg.app", 3.0, "警示黄（与橙拉开，警告才跳得出来）"),
    ("state.info", "bg.app", 3.0, "信息色"),
    ("accent.primary", "bg.app", 3.0, "强调橙（主按钮底、焦点框、页签、阶段线、拖放高亮）"),
    ("accent.primary", "bg.chrome", 3.0, "壳层上的橙（底栏色块、阶段条）"),
    ("accent.primary", "bg.panel", 3.0, "面板上的强调橙描边"),
    # 反色文字（画在强调色块上）
    ("text.inverse", "accent.primary", 4.5, "橙底按钮文字（白字压亮橙只有 2.59:1，故用 inverse）"),
    ("text.onDanger", "state.errorBg", 4.5, "危险按钮白字（原亮粉底只有 1.9:1）"),
    # 底条那条满宽色带。**这一组是补上一个一直没人盯着的隐患**：原先底条写死
    # text.primary，浅色主题下就是深色字压在饱和底上，实测只有 2.46:1
    # （深色主题 3.94:1 也不达标）。2026-09-15 换色时改成恒白的 text.onBrand。
    ("text.onBrand", "brand.alarmRed", 4.5, "告警时底条变红，字用恒白的那一支"),
    # 第二轮起底条常态是壳层灰（同顶栏），不再是满宽色带——用户把 #9A4A10 看成了红
    ("text.secondary", "bg.chrome", 4.5, "底条常态文字（灰底）"),
    ("text.primary", "bg.chrome", 4.5, "底条上可点的那句连库状态"),
    # 2026-09-24 得到式外壳（明言大脑电脑版）新增的底与字，一律先过对比度再上界面
    ("text.primary", "bg.sidebar", 4.5, "侧栏导航文字"),
    ("text.faint", "bg.sidebar", 4.0, "侧栏分组小标题"),
    ("text.primary", "bg.navActive", 4.5, "侧栏选中项"),
    ("text.primary", "bg.navHover", 4.5, "侧栏悬停项"),
    ("text.faint", "bg.search", 4.0, "侧栏搜索框占位字"),
    ("text.hint", "bg.card", 4.0, "卡片上的客户 / 合同号 / 日期"),
    ("text.faint", "bg.card", 4.0, "卡片上的弱提示"),
    ("text.secondary", "bg.chip", 4.5, "标签与快捷 chip"),
    ("text.hint", "bg.badge", 4.0, "计数角标"),
    ("text.hint", "bg.chrome", 4.0, "底条与时钟"),
    ("accent.icon", "accent.soft", 3.0, "画在淡色圆底上的图标（图形 3:1 即可）"),
    ("accent.primary", "accent.soft", 4.5, "选中的切换键：主色字压淡色底"),
    ("accent.primary", "bg.sidebar", 3.0, "侧栏上的焦点框"),
    ("state.error", "bg.sidebar", 3.0, "侧栏上的卡住角标"),
    ("text.primary", "accent.soft", 4.5, "淡色底上的正文"),
    # 2026-10-12 拂晓蓝 + Slate（计划第 7 条）新加的三对：侧栏选中项的字用主色、表头上的提示字、卡片上的主色图形
    ("accent.primary", "bg.navActive", 4.5, "侧栏选中项：主色字压选中底"),
    ("text.hint", "table.header", 4.0, "表头上的提示字"),
    ("accent.primary", "bg.card", 3.0, "卡片上的主色图形 / 描边"),
    # 小眼睛那一族（2026-09-25 换回蓝；2026-10-12 起跟主色，口径见 theme.py）。按下去的泡的图标 2026-10-12 起用
    # text.inverse（深色主题的主色是亮蓝、配深字，同主按钮）——原先那条「白字压眼睛蓝」在深色 #3C89E8 上只有 3.5:1
    ("text.inverse", "eye.body", 4.5, "按下去的泡：text.inverse 压眼睛底盘（同主按钮的字）"),
    ("text.primary", "eye.soft", 4.5, "泡悬停时淡蓝底上的字"),
    ("eye.body", "eye.soft", 3.0, "淡蓝底上的蓝描边 / 蓝图形"),
    ("eye.body", "bg.app", 3.0, "眼睛底盘压页面底"),
    ("eye.sclera", "eye.body", 3.0, "眼白压底盘"),
    ("eye.pupil", "eye.sclera", 4.5, "瞳孔压眼白"),
    ("eye.speaking", "bg.app", 3.0, "说话时的外圈（外圈底下垫一道 bg.app，跟它比）"),
    # 2026-09-28 自绘标题栏右上角那三颗窗口键（ui/widgets/window_chrome.py）：图形在悬停 / 按下的底上
    # 要看得清；关闭键悬停是红底白叉
    ("text.secondary", "bg.captionHover", 4.5, "窗口键悬停：常态色图形压悬停底"),
    ("text.primary", "bg.captionHover", 4.5, "窗口键悬停：图形提一档"),
    ("text.primary", "bg.captionPress", 4.5, "窗口键按下"),
    ("text.secondary", "bg.chrome", 3.0, "窗口键常态：图形压外壳灰"),
    ("text.onBrand", "state.errorBg", 4.5, "关闭键悬停：白叉压红底"),
    # 2026-10-12 人性化改动：「详细信息」那种表（details_table.qss）扁平表头的字压在行底上、悬停行的正文；
    # 新手引导气泡自己画了（coach_mark.py）：强调色的三角与锚点上那圈描边压在卡片底 / 侧栏底上要看得清
    ("text.secondary", "table.row", 4.5, "详细信息表头：次要文字压行底（表头与行同色）"),
    ("text.primary", "bg.hover", 4.5, "详细信息悬停行上的正文"),
    ("accent.primary", "bg.card", 3.0, "引导气泡的三角与描边压卡片底"),
    # 2026-10-19 收件箱状态片按「谁来补」分四种字色（card_grid._STATUS_COLORS）：红 / 黄 / 绿字压自己的淡底与卡片。
    # 绿 state.minor 是 2026-10-04 D15 之后界面上唯一的一支绿，只给这枚状态片（theme.py 文件头）
    ("state.minor", "bg.card", 4.5, "状态片绿字压卡片（只缺可不填的项）"),
    ("state.minor", "bg.app", 3.0, "状态片绿字压页面底"),
    ("state.error", "state.errorSoft", 4.5, "状态片红字压淡红底（缺重要的项 / 有冲突）"),
    ("state.error", "bg.card", 4.5, "状态片红字压卡片"),
    ("state.warn", "bg.card", 4.5, "状态片黄字压卡片（缺必答的项 / 待确认 / 外协）"),
]


@every_row("mode", ["dark", "light"])
def test_contrast_pairs(mode: str) -> None:
    """两套主题的关键配对都要达标——这条锁死用户第 14 条的反馈。"""
    tokens = theme.tokens(mode)
    failures = []
    for fg, bg, minimum, label in CONTRAST_PAIRS:
        ratio = contrast(tokens[fg], tokens[bg])
        if ratio < minimum:
            failures.append(
                f"  {label}: {fg}({tokens[fg]}) on {bg}({tokens[bg]}) "
                f"= {ratio:.2f}:1，要求 ≥ {minimum}"
            )
    assert not failures, f"{mode} 模式对比度不达标：\n" + "\n".join(failures)


def test_contrast_helper_is_correct() -> None:
    """校验对比度算法本身（黑白极值 21:1，同色 1:1）。"""
    assert abs(contrast("#000000", "#ffffff") - 21.0) < 0.01
    assert abs(contrast("#808080", "#808080") - 1.0) < 0.01


@every_row("mode", ["dark", "light"])
def test_alternate_table_rows_are_visibly_different(mode: str) -> None:
    """斑马行要肉眼分得开（2026-10-12 第 8 条）：`table.row` 与 `table.rowAlt` 不许同色，亮度差也得够看
    （浅色原先 #FFFFFF 对 #FAFAFB 只差 1.03:1，等于没有）。两个都不许低于 1.03。"""
    tokens = theme.tokens(mode)
    assert tokens["table.row"].lower() != tokens["table.rowAlt"].lower()
    ratio = contrast(tokens["table.row"], tokens["table.rowAlt"])
    assert ratio >= 1.03, f"{mode}: table.row 对 table.rowAlt 只有 {ratio:.3f}:1，斑马行看不出来"


# ---------------------------------------------------------------- 字号缩放

def test_font_scale_clamped() -> None:
    theme.set_font_scale(5.0)
    assert theme.font_scale() == 1.6
    theme.set_font_scale(0.1)
    assert theme.font_scale() == 0.8
    theme.set_font_scale("坏值")     # 非法值忽略，保持原样
    assert theme.font_scale() == 0.8
    theme.set_font_scale(1.0)


def test_px_scales_with_font() -> None:
    theme.set_font_scale(1.0)
    assert theme.px(72) == 72
    theme.set_font_scale(1.5)
    assert theme.px(72) == 108
    theme.set_font_scale(1.0)


def test_scale_px_only_touches_heights() -> None:
    """只缩放 font-size 与 min/max-height；padding/width 不动。"""
    from ui.styles.loader import _scale_px

    src = ("QWidget { font-size: 14px; min-height: 28px; max-height: 48px; "
           "padding: 4px 10px; width: 212px; }")
    out = _scale_px(src, 1.5)
    assert "font-size: 21px" in out
    assert "min-height: 42px" in out
    assert "max-height: 72px" in out
    assert "padding: 4px 10px" in out      # 未被缩放
    assert "width: 212px" in out           # 未被缩放


def test_theme_proxy_follows_the_active_mode() -> None:
    """``T.token`` 与 ``T.sider_width`` 随当前主题 / 字号走（2026-10-04 起 token 直接查当前那张表）。"""
    before = theme.current_mode()
    theme.set_mode("dark")
    assert theme.T.token("bg.app") == "#18191B"          # slate-2 深色（2026-10-12 拂晓蓝 + Slate）
    assert theme.T.sider_width == 72
    # 切到浅色后同一个键给出浅色值
    theme.set_mode("light")
    assert theme.T.token("bg.app") == theme.tokens("light")["bg.app"]
    theme.set_mode(before)


def test_theme_proxy_token_does_not_hand_out_the_table() -> None:
    """``tokens()`` 交出去的是副本（调用方改了也不脏主题表）；``T.token`` 只读一格。"""
    copy = theme.tokens("dark")
    copy["bg.app"] = "#123456"
    assert theme.tokens("dark")["bg.app"] == "#18191B"
    with pytest.raises(KeyError):
        theme.T.token("no.such")


def test_retired_aliases_and_dead_tokens_are_gone() -> None:
    """2026-10-04 W17 删掉的兼容层不许悄悄长回来；退休绿 brand.green / state.ok 同日随 D15 删了，同样不许回来。"""
    for name in ("bg_app", "brand_green", "accent", "pass_badge", "header_height", "footer_height"):
        with pytest.raises(AttributeError):
            getattr(theme.T, name)
    for name in ("ACCENT", "accent", "THEME_KEYS"):
        assert not hasattr(theme, name), name
    for mode in ("dark", "light"):
        t = theme.tokens(mode)
        for key in ("brand.accent", "brand.headerGreen", "table.grid", "brand.green", "state.ok"):
            assert key not in t, f"{mode}: {key}"


def test_theme_proxy_rejects_unknown_attr() -> None:
    with pytest.raises(AttributeError):
        _ = theme.T.no_such_color


# ---------------------------------------------------------------- 基准字号 16px（2026-10-12 第 1 条）

def test_base_font_is_16px_at_scale_one() -> None:
    """2026-10-12 人性化改动第 1 条（用户「把所有大小的字体都调大几号，照顾老花眼」）：基准 14 → 16。
    抬的是像素不是 `font_scale`（老机器 ui.yaml 里早写着 1.0，改模板对它们无效）。QSS 全局那一条与
    `_apply_font` 给原生弹窗兜底的字号必须是同一个数。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui.styles import loader

    base = (STYLES / "base.qss").read_text(encoding="utf-8")
    block = re.search(r"\nQWidget\s*\{(.*?)\n\}", base, re.DOTALL)
    assert block is not None, "base.qss 里该有全局的 QWidget 规则"
    m = re.search(r"font-size:\s*(\d+)px", block.group(1))      # 块里的 @{token} 也带花括号，先切出块再找
    assert m is not None and int(m.group(1)) == 16, "base.qss 全局 QWidget 的字号该是 16px"
    _ = QApplication.instance() or QApplication([])
    seen: dict = {}

    class _App:
        def setFont(self, font) -> None:  # noqa: N802
            seen["px"] = font.pixelSize()

    before = theme.font_scale()
    theme.set_font_scale(1.0)
    try:
        loader._apply_font(_App())
        assert seen["px"] == theme.px(16) == 16
    finally:
        theme.set_font_scale(before)


# ---------------------------------------------------------------- 图标 × 1.5（2026-10-12 第 2 条）

def test_icon_px_is_one_and_a_half_times_px() -> None:
    """2026-10-12 人性化改动第 2 条（用户「把所有的图标起码变大 1.5 倍」）：一个旋钮 `ICON_SCALE`，
    `icon_px(n) = px(n × 1.5)`，所以设置页四档字号照样管得到图标（1.3 档 `icon_px(16)` 是 31 不是 24）。"""
    assert theme.ICON_SCALE == 1.5
    before = theme.font_scale()
    try:
        theme.set_font_scale(1.0)
        assert theme.icon_px(16) == theme.T.icon_px(16) == 24
        assert theme.icon_px(24) == 36
        theme.set_font_scale(1.3)
        assert theme.icon_px(16) == 31
    finally:
        theme.set_font_scale(before)
