"""设计 Token：深/浅两套语义色 + 尺寸，是全应用配色的**唯一真值源**。

**2026-09-25 小眼睛换回蓝**：用户拍板「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」。
全应用仍只留一支强调色（下面那支得到紫）；**只有小眼睛本身和它自己的泡**回到 2026-08-28
建它时的蓝（当年的 ``brand.blue``），收成 ``eye.*`` 一族。这是「只留一支强调色」唯一写明的例外，
``tests/test_single_accent.py`` 按名单放行、并锁住这一族不许外溢到别处。画法在
``ui/widgets/eye_paint.py``。

**2026-09-24 改版（明言大脑电脑版，照抄「得到大脑」电脑版）**——这一节压过下面的旧口径：
- 用户：界面「完全照抄得到大脑的设计」，被问到配色时拍板**「连强调色也照抄得到」**。
  于是**浅色是缺省**，强调色从橙换成得到的紫；**仍然只留一支强调色**（09-15 的纪律留着，
  颜色换了）。深色主题保留为可选（设置页「外观」），**但不止换了强调色**（2026-09-25 P9 照 DARK
  表核过，原先这里写的「底色一格没动」是错的）：
  ① 强调色和跟着它走的选中态换成紫：``accent.*`` 与 ``state.info``、``bg.active`` / ``accent.soft``
  #1f1c38、``table.sel`` / ``menu.sel`` #2c2850；
  ② 外壳换了色：``bg.chrome`` 由 #333333 灰改成冷深 #10151f，``bg.strip`` 由 #1a2231 并成同一个
  #10151f（面板之间那条缝就是外壳色，与浅色一个做法）；
  ③ 下面那批新增 token（侧栏、搜索框、标签、角标、``bg.disabled``、``border.card``、``shadow.base``）
  深色也各配了一份，``bg.sidebar`` 与外壳同为 #10151f。
  真没动的是页面 / 面板 / 卡片 / 输入框 / 悬停与四档分栏的底色、三级描边、文字四级。
- 浅色表按两张参考图（docs/明言大脑电脑版ui设计/得到1.png、得到2.png）**逐像素取色**
  （Pillow 只读取样）：侧栏 #F5F5F6、正文区 #FFFFFF、选中项白底胶囊、搜索框 #EEEEEF / 描边
  #DEDEE1、卡片 #FCFCFC / 描边 #ECECEE、图标紫 #8277F5 与它底下那圈淡紫 #F1F2FF。
- **两处刻意没照抄**（对比度护栏 `tests/test_theme_tokens.py` 锁着，用户反馈第 14 条的底线）：
  ① 按钮与链接的强调色用**同色相加深**的 #5E51E0——得到原色 #8277F5 上压白字只有 3.56:1，
  过不了「白字压强调色 ≥ 4.5」；原色照样用在画出来的图标上（`accent.icon`，图形只要 3:1）。
  得到截图里紫色也只出现在图标上，没有一颗紫底按钮可以对照。
  ② 弱提示灰加深到 #6E7480：得到的日期 / 占位灰只有 2.0–3.3:1，低于 4.0 的下限。
- 新增 token：侧栏 `bg.sidebar/navHover/navActive`、搜索框 `bg.search/border.search`、
  标签 `bg.chip`、角标 `bg.badge`、`bg.disabled`、卡片描边 `border.card`、
  `accent.soft`（淡紫底）/ `accent.icon`（图标紫）、`shadow.base`（QPainter 画阴影时配 alpha 用）。

以下是 2026-09-24 之前的口径，留档：
- 深色为主，底色沿用 GlassApp 正式版的工控深色（2026-08-26 拍板，不用 VI 三蓝）；
  浅色是 2026-08-27 按用户第 11 条需求新增的可切换主题。
- **强调色只有一支：橙（2026-09-15 两轮拍板）**。第一轮「整体配色从蓝色改到橙色」只换了
  ``brand.accent`` 与选中态，四维度色（订单绿 / 核对橙 / 对话暖橙 / 图纸紫）原样留着；
  用户随后报「整体美术设计非常混乱……还是有很多绿色的文字和按键」——同一屏上绿页标题、
  绿主按钮、绿页签、绿阶段线与橙输入框、琥珀「发送」并排，四套强调色就是「混乱」本身。
  第二轮起 ``accent.order / check / chat / dwg`` **全部指向 ``accent.primary`` 那一支**，
  键名留着只为 QSS 与测试兼容，不再表示四种颜色；``brand.green`` / ``brand.headerGreen`` /
  ``state.ok`` 三支绿**从界面退休**（值保留：``brand.green`` 有测试锁着，``state.ok`` 是
  语义成功色，留给报表 / 导出层），``tests/test_orange_only.py`` 锁 QSS 里不许再引用它们。
  **底色 / 文字 / 描边一格没动**。
- 两条实测结论，决定了「为什么不是只改四个色值」（2026-09-15 离屏探针，PySide6 与
  C:/erpf7 的 PySide2 逐行同值）：① 窗口级 ``set_theme_key(win)`` 只 ``refresh_style(win)``，
  **对已建好的子件不生效**——界面上的绿从来不是 ``_STAGE_THEME`` 给的，是每页页根
  ``theme_key="order"`` 加 base.qss 里无前缀的缺省规则；② 设置页改主题 / 字号那一刻
  ``refresh_style_tree`` 整树重抛光，这时窗口键是当前页的 ``theme_for``（设置页 → chat），
  **全应用一次性翻成琥珀**——用户看到的「颜色来回跳」就是它。所以 QSS 里四族
  ``QWidget[themeKey=…]`` 规则一并收成无前缀单条，机制拆掉，颜色才稳得住。
  顺带：收成单条后 ``QPushButton[btnRole="primary"]:hover`` 第一次真正生效
  （原先被后代双属性规则压住），主按钮悬停会提亮，这是预期内的新反馈不是回归。
- 顺手修掉一个一直没人盯着的隐患：底条原先写 ``text.primary``，浅色主题下是深色字压在
  饱和底上，实测只有 **2.46:1**。底条现在常态是壳层灰（同顶栏），字走 ``text.secondary``；
  只有真报警才变 ``brand.alarmRed`` 配 ``text.onBrand`` 白字。
- 落在 ``bll.widgets`` 而非 ``ui``：bll 层（导出、报告渲染）也要取色，
  Token 留在 ``ui`` 会形成 ``bll → ui`` 的反向依赖（铁律 9）。
- QSS 里写 ``@{token}`` 占位符，由 ui/styles/loader.py 在加载时替换成当前主题的值。
  Qt QSS 不支持 CSS 变量，这是业界通行的替代法。
- Python 侧取色一律走 ``T.xxx``（属性名保持不变，值随当前主题走）。

状态色：``state.error`` 粉红（错 / 卡住）、``state.warn`` 黄（要看一眼，**刻意与橙拉开**——
四维度并成橙之后，警示若仍是 #F19134 就和主按钮同色，警告再也跳不出来）、``state.info`` = 橙。

浅色主题的取舍（实测记录 2026-08-27）：亮色在白底上对比度普遍 2-3:1，所以浅色主题的
强调色一律用**加深版**（橙 ``#B4530B`` 压白底 5.0:1），视觉上不如深色精致，但可读性优先。
"""

from __future__ import annotations

# ── 深色（可选，设置页「外观」切换；强调色紫，外壳 #10151f，见文件头） ─────────────
DARK: dict[str, str] = {
    # 背景层次：页面 → 面板 → 卡片 → 输入框
    "bg.app": "#05070c",
    "bg.panel": "#0e131d",
    "bg.card": "#111726",
    "bg.input": "#0a0f18",
    "bg.chrome": "#10151f",      # 外壳（侧栏、窗口底、面板之间的缝）。2026-09-24 由 #333333 灰改冷深
    "bg.hover": "#111726",
    "bg.active": "#1f1c38",      # 选中态的底（2026-09-24 随强调色由暖橙改紫）
    # 竖向分栏的四档底色（用户反馈第 5 条：每一栏之间底色不要一样）。
    # 从左到右**逐档变亮**，眼睛一扫就知道自己在第几栏；差值要够大能看出来，
    # 又不能大到像四个不同的应用。深色下每档差 3~5 个亮度点。
    "bg.rail": "#080b12",        # 最左：会话列表
    "bg.chat": "#0b1018",        # 对话消息流
    "bg.index": "#0d131d",       # 中间：常用功能与索引栏
    "bg.work": "#05070c",        # 右侧工作区（= bg.app，主角保持最沉）
    "bg.strip": "#10151f",       # 分隔条本身（2026-09-24 起就是外壳底色：面板之间一条 8px 的缝）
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
    # 唯一强调色：主按钮、焦点框、页签、拖放高亮、链接。2026-09-24 由橙 #F5822B 换成得到紫
    # （深底上原色 #8277F5 压深色字 5.66:1，够用，不必加深）
    "accent.primary": "#8277F5",
    # 四维度键**全部 = accent.primary**（2026-09-15 第二轮，见文件头）。键名留着只为
    # chat.qss / check.qss 与测试兼容；别再给它们各配一色，那正是「混乱」的来源。
    "accent.order": "#8277F5",
    "accent.check": "#8277F5",
    "accent.chat": "#8277F5",
    "accent.dwg": "#8277F5",
    "accent.soft": "#1f1c38",       # 强调色的淡底（选中的切换键、图标底圈）；#221f3d 压紫只有 4.44
    "accent.icon": "#8277F5",       # 画出来的线条图标
    # 得到式外壳（2026-09-24）
    "bg.sidebar": "#10151f",
    "bg.navHover": "#171e2b",
    "bg.navActive": "#1d2535",
    "bg.search": "#0a0f18",
    "bg.chip": "#141b29",
    "bg.badge": "#1d2535",
    "bg.disabled": "#1a2130",
    "border.card": "#1c2433",
    "border.search": "#2a3344",
    "shadow.base": "#000000",
    # 自绘标题栏右上角那三颗窗口键（2026-09-28 真无边框，ui/widgets/window_chrome.py）的悬停 / 按下底。
    # 底下压的是 bg.chrome；关闭键悬停另用 state.errorBg 配 text.onBrand（同 Windows 的红底白叉）
    "bg.captionHover": "#202838",
    "bg.captionPress": "#2b3446",
    # 小眼睛自己的一族（2026-09-25 用户拍板「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」）。
    # 只给眼睛本身和它自己的泡用，别处一律还是 accent.primary（test_single_accent 锁着）。
    # - eye.body 就是 2026-08-28 建眼睛时的 brand.blue（那个键 09-15 退休了，值在这里）；
    # - 瞳孔两套都是深色：P3 那版拿 text.primary / bg.app 当眼白与瞳孔，浅色主题下两者对调，
    #   瞳孔成了白的；
    # - 按下去的泡用 text.onBrand（恒白）压 eye.body——text.inverse 在深色下是深字，压这支蓝只有 4.4:1；
    # - 状态外圈（在想 / 在忙 = state.warn 黄，出错 = state.error，说话 = eye.speaking）画在底盘**外面**、
    #   垫一道 bg.app：浅色主题的状态色是为白底调的，直接压蓝底盘只有 1.2:1，等于没画。
    "eye.body": "#1f6feb",          # 眼球底盘 / 贴边半胶囊
    "eye.soft": "#10203d",          # 泡悬停时的淡蓝底
    "eye.sclera": "#e8edf4",        # 眼白，也是瞳孔上那点高光
    "eye.pupil": "#05070c",         # 瞳孔（两套都深）
    "eye.speaking": "#53B2CF",      # 说话时的外圈（当年的 accent.chat 青）
    # 状态色。state.ok 是语义成功色，**界面上不用**（test_orange_only 锁着），留给报表层
    "state.ok": "#34c98a",
    "state.warn": "#F0C24B",        # 黄：与橙拉开，警示才跳得出来（压 bg.app ≈ 12:1）
    "state.error": "#ff6b8a",       # 文字用的亮粉（画在暗底上）
    "state.errorBg": "#c0392f",     # 危险按钮的底（配白字 ≈5.3:1；亮粉当底只有 1.9:1）
    "state.errorSoft": "#3a1f27",   # 淡红底：拖文件出框时屏幕上下「拖到这里丢掉」那两条带子（实色，不透明；
                                    # 压 text.primary ≈ 11:1，压 state.error 描边 ≈ 4.6:1）
    "text.onDanger": "#ffffff",     # 深红底上的字：两套主题都用白（text.inverse 深色底时是深色，不通用）
    "state.info": "#8277F5",
    # 品牌
    "brand.green": "#27c06b",       # 界面已退休（tests/test_smoke.py 锁值），仅 T.brand_green 兼容
    "brand.accent": "#9A4A10",      # 界面已退休：底条不再是满宽色带
    "text.onBrand": "#ffffff",      # 告警红底上的字：两套都用白
    "brand.headerGreen": "#53E7A6", # 界面已退休：页标题改 text.primary
    "brand.alarmRed": "#d83a3a",
    # 表格
    "table.row": "#080c14",
    "table.rowAlt": "#0e131d",
    "table.grid": "#1c2433",
    "table.sel": "#2c2850",
    "table.header": "#0c1422",
    "scroll.handle": "#2a3344",
    # 原生弹层（这三族是第 14 条对比度问题的重灾区：Qt 默认给浅色）
    "menu.bg": "#0e131d",
    "menu.text": "#e8edf4",
    "menu.sel": "#2c2850",
    "tooltip.bg": "#111726",
    "tooltip.text": "#e8edf4",
    "tab.bg": "#0a0f18",
    "tab.text": "#aab4c5",
    "tab.selBg": "#111726",
    "tab.selText": "#e8edf4",
    "tab.paneBg": "#0e131d",
}

# ── 浅色（2026-09-24 起为缺省，照得到大脑逐像素取色，见文件头） ─────────────────
LIGHT: dict[str, str] = {
    "bg.app": "#FFFFFF",         # 得到的正文区是纯白
    "bg.panel": "#FFFFFF",
    "bg.card": "#FCFCFC",        # 得到的卡片底（笔记卡、「你还可以」那五张）
    "bg.input": "#FFFFFF",
    "bg.chrome": "#F5F5F6",      # 外壳 = 侧栏同色：窗口底、面板之间那条 8px 的缝
    "bg.hover": "#F2F3F5",
    "bg.active": "#F1F2FF",      # 选中态的淡紫底
    # 分栏底色。2026-09-24 起「每栏底色不同」（用户反馈第 5 条）改成得到的做法：面板都是白的，
    # 之间隔一条外壳灰的缝——眼睛照样一扫就分得开，不必四档灰
    "bg.rail": "#F7F7F8",
    "bg.chat": "#FFFFFF",
    "bg.index": "#FAFAFB",       # 索引栏 2026-09-24 退休，键留着给 QSS 兼容
    "bg.work": "#FFFFFF",
    "bg.strip": "#F5F5F6",
    "border.main": "#E2E4EA",    # 得到会话框的描边
    "border.ctrl": "#DADCE2",    # 「你还可以」卡片的描边
    "border.subtle": "#E5E6EA",
    "text.primary": "#1D2129",
    "text.secondary": "#4A5565",
    "text.hint": "#677084",      # 得到的列表头 / 工具栏图标灰
    "text.faint": "#6E7480",     # 得到原图的日期灰只有 2–3:1，加深到压白 4.69、压侧栏 4.31
    "text.inverse": "#FFFFFF",
    # 强调色：得到紫的**加深版**（原色 #8277F5 上压白字只有 3.56:1，见文件头）
    "accent.primary": "#5E51E0",
    "accent.order": "#5E51E0",      # 四维度键全部 = accent.primary（同深色，见文件头）
    "accent.check": "#5E51E0",
    "accent.chat": "#5E51E0",
    "accent.dwg": "#5E51E0",
    "accent.soft": "#F1F2FF",       # 得到图标底下那圈淡紫
    "accent.icon": "#8277F5",       # 得到的图标紫（原色，只用在画出来的图形上）
    "state.ok": "#1a8f4d",          # 语义成功色，界面上不用
    "state.warn": "#8a6200",        # 黄的加深版（压白底 ≈ 5.6:1）
    "state.error": "#c2334f",
    "state.errorBg": "#b02a44",     # 浅色主题下的危险按钮底（配白字 ≈6.3:1）
    "state.errorSoft": "#FDECEE",   # 淡红底（同深色那条：丢文件的带子；压 text.primary ≈ 14:1，压 state.error ≈ 4.7:1）
    "text.onDanger": "#ffffff",
    "state.info": "#5E51E0",
    "brand.green": "#1a8f4d",       # 界面已退休
    "brand.accent": "#9A4A10",      # 界面已退休
    "text.onBrand": "#ffffff",
    "brand.headerGreen": "#127a4a", # 界面已退休
    "brand.alarmRed": "#c2334f",
    "table.row": "#FFFFFF",
    "table.rowAlt": "#FAFAFB",
    "table.grid": "#ECECEE",
    "table.sel": "#E6E4FD",
    "table.header": "#F7F7F8",
    "scroll.handle": "#D5D7DD",
    "menu.bg": "#FFFFFF",
    "menu.text": "#1D2129",
    "menu.sel": "#EEEDFE",
    "tooltip.bg": "#2B2F36",     # 浅色主题下 tooltip 反而用深底更醒目
    "tooltip.text": "#FFFFFF",
    "tab.bg": "#F5F5F6",
    "tab.text": "#4A5565",
    "tab.selBg": "#FFFFFF",
    "tab.selText": "#1D2129",
    "tab.paneBg": "#FFFFFF",
    # 得到式外壳（2026-09-24，取色见文件头）
    "bg.sidebar": "#F5F5F6",     # 左侧边栏
    "bg.navHover": "#EBEBEC",
    "bg.navActive": "#FFFFFF",   # 选中那一项是白底胶囊
    "bg.search": "#EEEEEF",      # 侧栏搜索框
    "bg.chip": "#F5F6F7",        # 标签 / 快捷 chip
    "bg.badge": "#EBEFF5",       # 「笔记列表 3」那种计数角标
    "bg.disabled": "#F4F4F4",    # 没字时的发送键
    "border.card": "#ECECEE",
    "border.search": "#DEDEE1",
    "shadow.base": "#1D2129",    # QPainter 画软阴影时配 alpha 用
    # 标题栏三颗窗口键的悬停 / 按下底（口径见 DARK 那一段）。压在外壳灰 #F5F5F6 上：
    # bg.hover #F2F3F5 在这上面几乎看不出来，所以另配两档
    "bg.captionHover": "#E6E6E8",
    "bg.captionPress": "#D6D6D9",
    # 小眼睛自己的一族（2026-09-25 用户拍板「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」，
    # 口径见 DARK 那一段）。浅色值是当年 brand.blue / accent.chat 的浅色版
    "eye.body": "#1257c4",
    "eye.soft": "#EAF2FF",
    "eye.sclera": "#ffffff",
    "eye.pupil": "#0b1220",
    "eye.speaking": "#1c6f8a",
}

_MODES = {"dark": DARK, "light": LIGHT}
#: 缺省主题。2026-09-24 起为浅色（照抄得到大脑），深色是可选项
DEFAULT_MODE = "light"
_mode = DEFAULT_MODE
_font_scale = 1.0

#: QPainter 自绘控件用的圆角（像素，随字号缩放前的基准）。QSS 里照旧写字面量——
#: 按钮 6、面板与卡片 8 那两条有 tests/test_ui_feedback_offscreen.py 锁着
RADIUS = {"button": 6, "card": 8, "panel": 8, "prompt": 12, "chip": 6, "pill": 8}


def tokens(mode: str | None = None) -> dict[str, str]:
    """取某套主题的 token 字典（缺省=当前主题）。未知模式回落缺省主题。"""
    return dict(_MODES.get(mode or _mode, _MODES[DEFAULT_MODE]))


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

# 四维度键（2026-09-15 起四个值相同，都是 accent.primary；THEME_KEYS 供遍历维度的地方用，
# 只剩 loader.set_theme_key 那条对颜色已无作用的属性链路在用；阶段条 2026-09-24 随改版退休）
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
