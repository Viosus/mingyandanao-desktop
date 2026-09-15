"""设计 Token：深/浅两套语义色 + 尺寸，是全应用配色的**唯一真值源**。

口径：
- 深色为主，底色沿用 GlassApp 正式版"工控绿黑"（2026-08-26 拍板，不用 VI 三蓝）；
  浅色是 2026-08-27 按用户第 11 条需求新增的可切换主题。
- **强调色 2026-09-15 由蓝改橙**（用户："整体配色从蓝色改到橙色"，并拍板"改规矩，
  橙色是新标准"，范围限"只换强调色"）。改的是 ``brand.accent``（原 ``brand.blue``）、
  ``table.sel`` / ``menu.sel`` / ``bg.active`` 三个选中态、``accent.chat`` 与 ``state.info``；
  **底色 / 文字 / 描边 / 四维度里的另外三支 一格没动**。
  顺手修掉一个一直没人盯着的隐患：底条原先写 ``text.primary``，浅色主题下是深色字压在
  饱和底上，实测只有 **2.46:1**；现在底条的字一律走 ``text.onBrand``（恒白），两套都 6.25:1。
  新旧配对都进了 ``tests/test_theme_tokens.py`` 的 ``CONTRAST_PAIRS``，别再退回去。
- 落在 ``bll.widgets`` 而非 ``ui``：bll 层（导出、报告渲染）也要取色，
  Token 留在 ``ui`` 会形成 ``bll → ui`` 的反向依赖（铁律 9）。
- QSS 里写 ``@{token}`` 占位符，由 ui/styles/loader.py 在加载时替换成当前主题的值。
  Qt QSS 不支持 CSS 变量，这是业界通行的替代法。
- Python 侧取色一律走 ``T.xxx``（属性名保持不变，值随当前主题走）。

维度色（themeKey 四维度）：order(订单)绿 / check(核对)橙 / chat(对话)**暖橙** / dwg(图纸)紫。
chat 与 check 转橙后同族，靠深浅分（check 更红、chat 更黄），区分度不如原先的青蓝；
这是"整体转橙"的代价，改回去只需动 ``accent.chat`` 一行。

浅色主题的取舍（实测记录 2026-08-27）：
工控绿 ``#27c06b`` 在白底上对比度只有 2.2:1，远不达标。所以浅色主题的强调色
一律用**加深版**（如 order 用 ``#1a8f4d``），视觉上不如深色精致，但可读性优先。
"""

from __future__ import annotations

# ── 深色（默认，工控绿黑） ──────────────────────────────────────────────
DARK: dict[str, str] = {
    # 背景层次：页面 → 面板 → 卡片 → 输入框
    "bg.app": "#05070c",
    "bg.panel": "#0e131d",
    "bg.card": "#111726",
    "bg.input": "#0a0f18",
    "bg.chrome": "#333333",      # 顶栏/侧栏这类"外壳"灰
    "bg.hover": "#111726",
    "bg.active": "#2a1f0e",      # 选中态的暖底（2026-09-15 由 #12202e 蓝改橙）
    # 竖向分栏的四档底色（用户反馈第 5 条：每一栏之间底色不要一样）。
    # 从左到右**逐档变亮**，眼睛一扫就知道自己在第几栏；差值要够大能看出来，
    # 又不能大到像四个不同的应用。深色下每档差 3~5 个亮度点。
    "bg.rail": "#080b12",        # 最左：会话列表
    "bg.chat": "#0b1018",        # 对话消息流
    "bg.index": "#0d131d",       # 中间：常用功能与索引栏
    "bg.work": "#05070c",        # 右侧工作区（= bg.app，主角保持最沉）
    "bg.strip": "#1a2231",       # 分隔条本身，要看得见但不抢眼
    # 描边
    "border.main": "#232c3c",
    "border.ctrl": "#2a3344",
    "border.subtle": "#161d2a",
    # 文字四级
    "text.primary": "#e8edf4",
    "text.secondary": "#aab4c5",
    "text.hint": "#8b94a6",
    "text.faint": "#7b8598",     # 原 #5b6577 只有 3.4:1，调亮到 ≈5.4:1
    "text.inverse": "#05070c",   # 画在亮色块上的字
    # 四维度强调色
    "accent.order": "#27c06b",
    "accent.check": "#F19134",
    "accent.chat": "#E0A458",    # 原青蓝 #53B2CF（2026-09-15 整体转橙，见文件头）
    "accent.dwg": "#9d7bf2",     # 原 #845EED 压在侧栏灰上只有 2.37:1，提亮到 ≈4.6:1
    # 与业务维度无关的强调色：主按钮、焦点框、拖放高亮、链接
    "accent.primary": "#F5822B",
    # 状态色
    "state.ok": "#34c98a",
    "state.warn": "#F19134",
    "state.error": "#ff6b8a",       # 文字用的亮粉（画在暗底上）
    "state.errorBg": "#c0392f",     # 危险按钮的底（配白字 ≈5.3:1；亮粉当底只有 1.9:1）
    "text.onDanger": "#ffffff",     # 深红底上的字：两套主题都用白（text.inverse 深色底时是深色，不通用）
    "state.info": "#E0A458",
    # 品牌
    "brand.green": "#27c06b",
    "brand.accent": "#9A4A10",      # 底条那条满宽色带（原 brand.blue #1f6feb）
    "text.onBrand": "#ffffff",      # 画在 brand.accent 上的字：两套都用白，见文件头
    "brand.headerGreen": "#53E7A6",
    "brand.alarmRed": "#d83a3a",
    # 表格
    "table.row": "#080c14",
    "table.rowAlt": "#0e131d",
    "table.grid": "#1c2433",
    "table.sel": "#3a2a15",
    "table.header": "#0c1422",
    "scroll.handle": "#2a3344",
    # 原生弹层（这三族是第 14 条对比度问题的重灾区：Qt 默认给浅色）
    "menu.bg": "#0e131d",
    "menu.text": "#e8edf4",
    "menu.sel": "#3a2a15",
    "tooltip.bg": "#111726",
    "tooltip.text": "#e8edf4",
    "tab.bg": "#0a0f18",
    "tab.text": "#aab4c5",
    "tab.selBg": "#111726",
    "tab.selText": "#e8edf4",
    "tab.paneBg": "#0e131d",
}

# ── 浅色 ────────────────────────────────────────────────────────────
LIGHT: dict[str, str] = {
    "bg.app": "#f4f6f9",
    "bg.panel": "#ffffff",
    "bg.card": "#ffffff",
    "bg.input": "#ffffff",
    "bg.chrome": "#e4e8ee",
    "bg.hover": "#eef1f6",
    "bg.active": "#fdf0e2",
    # 分栏底色（与深色一一对应）。浅色下反过来：**从左到右逐档变白**，
    # 工作区最白（主角最亮），左侧辅助栏压灰一点。
    "bg.rail": "#e8ecf2",
    "bg.chat": "#eef1f6",
    "bg.index": "#f4f6f9",
    "bg.work": "#fbfcfd",
    "bg.strip": "#d3d9e2",
    "border.main": "#d3d9e2",
    "border.ctrl": "#c2cad6",
    "border.subtle": "#e6eaf0",
    "text.primary": "#1b2129",
    "text.secondary": "#4a5462",
    "text.hint": "#5f6a78",
    "text.faint": "#6b7684",     # 再暗一点才够 4:1（#727d8b 实测 3.86:1）
    "text.inverse": "#ffffff",
    # 加深版强调色：原色在白底上普遍 2-3:1，不可读
    "accent.order": "#1a8f4d",
    "accent.check": "#a35a09",
    "accent.chat": "#9a5b12",
    "accent.dwg": "#5b3bb5",
    "accent.primary": "#B4530B",
    "state.ok": "#1a8f4d",
    "state.warn": "#a35a09",
    "state.error": "#c2334f",
    "state.errorBg": "#b02a44",     # 浅色主题下的危险按钮底（配白字 ≈6.3:1）
    "text.onDanger": "#ffffff",
    "state.info": "#9a5b12",
    "brand.green": "#1a8f4d",
    "brand.accent": "#9A4A10",      # 两套主题同一支：底条是满宽色带，浅色下也得压得住白字
    "text.onBrand": "#ffffff",
    "brand.headerGreen": "#127a4a",
    "brand.alarmRed": "#c2334f",
    "table.row": "#ffffff",
    "table.rowAlt": "#f5f7fa",
    "table.grid": "#e2e7ee",
    "table.sel": "#fbe3c8",
    "table.header": "#eef1f6",
    "scroll.handle": "#c2cad6",
    "menu.bg": "#ffffff",
    "menu.text": "#1b2129",
    "menu.sel": "#fbe3c8",
    "tooltip.bg": "#2b323c",     # 浅色主题下 tooltip 反而用深底更醒目
    "tooltip.text": "#f4f6f9",
    "tab.bg": "#e9edf3",
    "tab.text": "#4a5462",
    "tab.selBg": "#ffffff",
    "tab.selText": "#1b2129",
    "tab.paneBg": "#ffffff",
}

_MODES = {"dark": DARK, "light": LIGHT}
_mode = "dark"
_font_scale = 1.0


def tokens(mode: str | None = None) -> dict[str, str]:
    """取某套主题的 token 字典（缺省=当前主题）。未知模式回落深色。"""
    return dict(_MODES.get(mode or _mode, DARK))


def current_mode() -> str:
    return _mode


def set_mode(mode: str) -> None:
    """切换当前主题。未知值忽略（保持原样，不抛异常搅乱界面）。"""
    global _mode
    if mode in _MODES:
        _mode = mode


def font_scale() -> float:
    return _font_scale


def set_font_scale(scale: float) -> None:
    """设置字号缩放（0.8–1.6 之间，超出夹紧；非法值忽略）。"""
    global _font_scale
    try:
        value = float(scale)
    except (TypeError, ValueError):
        return
    _font_scale = max(0.8, min(1.6, value))


def px(value: int | float) -> int:
    """像素随字号缩放——QSS 正则够不到的 Python 侧写死尺寸走这里。

    用于侧栏宽、顶栏高、输入框高、内容列宽等；字大了这些也该跟着变大。
    """
    return max(1, round(float(value) * _font_scale))


# ── 兼容层：保持 `T.bg_app` 这类既有调用不变，值随当前主题走 ──────────
_ATTR_TO_TOKEN = {
    "bg_app": "bg.app", "bg_panel": "bg.panel", "bg_card": "bg.card",
    "bg_input": "bg.input", "bg_chrome": "bg.chrome",
    "border_main": "border.main", "border_ctrl": "border.ctrl",
    "text_primary": "text.primary", "text_secondary": "text.secondary",
    "text_hint": "text.hint", "text_faint": "text.faint",
    "brand_green": "brand.green", "header_green": "brand.headerGreen",
    "accent": "brand.accent", "alarm_red": "brand.alarmRed",
    "theme_order": "accent.order", "theme_check": "accent.check",
    "theme_chat": "accent.chat", "theme_dwg": "accent.dwg",
    "pass_list": "state.info", "fail_list": "state.error",
    "pass_badge": "state.ok",
}

# 尺寸：跟随字号缩放（原先是写死的常量）
_BASE_SIZES = {"sider_width": 72, "header_height": 48, "footer_height": 36}


class _ThemeProxy:
    """按属性名取当前主题的色值/尺寸。

    存在的理由：`T.bg_app` 这类调用散落在 side_nav/header_bar/footer_bar 等处，
    改成 dict 取值要动很多地方；用代理保持写法不变，值却能随主题切换。
    """

    def __getattr__(self, name: str):
        token = _ATTR_TO_TOKEN.get(name)
        if token is not None:
            return tokens()[token]
        if name in _BASE_SIZES:
            return px(_BASE_SIZES[name])
        raise AttributeError(f"Theme 没有 {name!r} 这个令牌")

    @staticmethod
    def px(value: int | float) -> int:
        return px(value)

    def token(self, key: str) -> str:
        """按 token 全名取色（如 T.token("accent.dwg")）。"""
        return tokens()[key]


T = _ThemeProxy()

# 四维度强调色（值随主题走；THEME_KEYS 供需要遍历维度的地方用）
ACCENT = {
    "order": DARK["accent.order"],
    "check": DARK["accent.check"],
    "chat": DARK["accent.chat"],
    "dwg": DARK["accent.dwg"],
}


def accent(mode: str | None = None) -> dict[str, str]:
    """四维度强调色（随主题）。"""
    t = tokens(mode)
    return {k: t[f"accent.{k}"] for k in ("order", "check", "chat", "dwg")}


THEME_KEYS = dict(ACCENT)
