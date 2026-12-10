"""设计 Token：深/浅两套语义色 + 尺寸，是全应用配色的**唯一真值源**。

**2026-10-19 加回一支绿 ``state.minor``，只给 AI 收件箱的状态片**：用户「依然没有根据缺项的严重度区分“缺？项”的
字体颜色……应该需要黄色（需要销售或者营运自己填）、绿色（缺少一些不关键的项）、红色（需要从客户那边获取）」，
蓝字「完单」由做那一笔的人产生。绿取 Ant Design v5 的 ``green`` / ``greenDark`` 色阶（与 ``blue`` 同一份 presets，
``_ANT_GREEN`` / ``_ANT_GREEN_DARK``）：浅色 green-8 #237804（压卡片 5.3:1，同 blue-7 那条「文字用加深一档」的做法；
压 40/255 的自身淡底 4.3:1，与 ``state.warn`` 那一档一样），深色 greenDark-8 #8FD460（压卡片 8.9:1）。
它**不是强调色、不进 QSS、不给按钮与页标题**（``tests/test_single_accent.py`` 那几条照旧），2026-10-04 D15
「界面上不用绿」的口径只在这一枚状态片上放开；退休的 ``state.ok`` / ``brand.green`` 两个名字照旧不许回来。
字色怎么分见 ``ui/widgets/card_grid.CardDelegate._STATUS_COLORS`` 与 ``bll/inbox/service`` 的 ``LEVEL_*``。

**2026-10-12 换成「拂晓蓝 + Slate 灰」**——这一节压过下面 2026-09-24/25 的得到紫口径：
- 用户原话：「现在的配色方案太素，去专业的配色网站找一套配色来」。给了三个候选（拂晓蓝 / 靛蓝 / 青绿），
  用户拍板**拂晓蓝**：强调色取 Ant Design v5 的品牌蓝 ``blue`` 色阶（@ant-design/colors 7.1.0 的
  presets，10 档；深色用它的 ``blueDark`` 10 档），中性灰取 Radix Colors 3.0 的 ``slate`` 色阶
  （浅 / 深各 12 档，Radix 自己写明 slate 是配 blue / indigo 的那一支）。两套色阶原样摆在下面的
  ``_ANT_BLUE`` / ``_ANT_BLUE_DARK`` / ``_SLATE_LIGHT`` / ``_SLATE_DARK`` 里（带来源 URL），
  ``LIGHT`` / ``DARK`` 两张表**从色阶引用重建**、每一格注明是哪一档——以后要换色阶只换顶上那四行。
  不是色阶里的值只有几个：浅色 ``text.secondary`` #3E4248（slate-11 太浅、slate-12 太重，取中间）、
  ``table.rowAlt`` #F6F6F8（slate-1 与 slate-2 隔行分不开）、深色 ``text.secondary`` #CED1D5（同理）、
  ``state.*`` / ``brand.alarmRed`` / ``text.onDanger`` / ``text.onBrand``（本来就过对比度，原值不动）、
  小眼睛的瞳孔与眼白（见下）。
- **强调色仍只有一支**（2026-09-15 立的纪律）：浅色 ``accent.primary`` = blue-7 #0958D9（白字压它 6.2:1；
  原色 blue-6 #1677FF 压白字只有 4.1，过不了「≥ 4.5」那道闸，原色只给画出来的图标 ``accent.icon``）；
  深色 ``accent.primary`` = blueDark-8 #65A9F3（亮蓝配深色反白字 ``text.inverse`` = slate-1，7.7:1）。
  色相 205–222 度，``tests/test_single_accent.py`` 锁着。
- **小眼睛跟主色，「眼睛是唯一例外」那一条自此作废**（用户选拂晓蓝时已知的代价）：浅色 ``eye.body`` = 主色
  blue-7、``eye.soft`` = blue-1、``eye.speaking`` = blue-6；深色 ``eye.soft`` = blueDark-2、``eye.speaking`` =
  blueDark-9。**深色 ``eye.body`` 取 blueDark-7 #3C89E8，不是主色那一档 blueDark-8**：计划上写的是 #65A9F3，
  但眼白压上去只有 2.09:1、按下去的泡白字压它只有 2.46:1（``tests/test_theme_tokens.py`` 的配对当场红）；
  退一档到 #3C89E8 眼白 3.01:1 过线，按下去的泡的图标改用 ``text.inverse``（深色下是深字，压 #3C89E8 5.3:1；
  浅色下 ``text.inverse`` 恒白，与原先一样）——与主按钮「主色底 + ``text.inverse`` 字」同一个约定，
  ``ui/widgets/eye_bubbles.py`` 同日改。``test_single_accent`` 里「老蓝不许回到眼睛之外」「``_is_that_blue`` 窗口」
  那一族护栏删了：它守的是「眼睛是唯一例外」，现在没有例外；``eye.*`` 仍恰好五键。
- **顺带：网格底的两支线色** ``grid.line`` / ``grid.lineSoft``（第 10 条，``ui/widgets/grid_backdrop.py``，照
  mihoyo.com 的格子：线两端深一点、中段淡），纯装饰、不进对比度配对。**别叫 ``table.grid``**——那是 2026-10-04
  退休的名字，``tests/test_retired_tokens_gone.py`` 盯着。
- 对比度配对（``CONTRAST_PAIRS``）两套全过；新加三对：主色压侧栏选中项白底（侧栏选中项的字 10-12 起用主色）、
  提示字压表头、主色压卡片。弱提示 ``text.faint`` 与 ``text.hint`` 同为 slate-11（Radix 的「低对比文字」档，
  压 slate-1 ≈ 5.2:1）。

以下是 2026-09-24/25 的口径，留档（颜色已被上面取代，机制与教训照旧有效）：

**2026-09-25 小眼睛换回蓝**：用户拍板「把小眼睛换回本来的蓝配色，现在的橙色配色弃用了」。
全应用仍只留一支强调色（当时那支得到紫）；**只有小眼睛本身和它自己的泡**回到 2026-08-28
建它时的蓝（当年的 ``brand.blue``），收成 ``eye.*`` 一族——当时是「只留一支强调色」唯一写明的例外，
2026-10-12 起眼睛跟主色、例外取消。画法在 ``ui/widgets/eye_paint.py``。

**2026-09-24 改版（明言大脑电脑版，照抄「得到大脑」电脑版）**：
- 用户：界面「完全照抄得到大脑的设计」，被问到配色时拍板**「连强调色也照抄得到」**。
  于是**浅色是缺省**，强调色从橙换成得到的紫；**仍然只留一支强调色**（09-15 的纪律留着，
  颜色换了）。深色主题保留为可选（设置页「外观」），**但不止换了强调色**（2026-09-25 P9 照 DARK
  表核过，原先这里写的「底色一格没动」是错的）：
  ① 强调色和跟着它走的选中态换成紫：``accent.*`` 与 ``state.info``、``bg.active`` / ``accent.soft``
  #1f1c38、``table.sel`` / ``menu.sel`` #2c2850；
  ② 外壳换了色：``bg.chrome`` 由 #333333 灰改成冷深 #10151f，``bg.strip`` 由 #1a2231 并成同一个
  #10151f（面板之间那条缝就是外壳色，与浅色一个做法）；**2026-10-12 起两格都是 slate-1 #111113**；
  ③ 那批新增 token（侧栏、搜索框、标签、角标、``bg.disabled``、``border.card``、``shadow.base``）
  深色也各配了一份，``bg.sidebar`` 与外壳同色。
- 浅色表当时按两张参考图（docs/明言大脑电脑版ui设计/得到1.png、得到2.png）**逐像素取色**
  （侧栏 #F5F5F6、正文区 #FFFFFF、卡片 #FCFCFC、图标紫 #8277F5 与它底下那圈淡紫 #F1F2FF）。
- **两处刻意没照抄**（对比度护栏 `tests/test_theme_tokens.py` 锁着，用户反馈第 14 条的底线）：
  ① 按钮与链接的强调色用**同色相加深**的 #5E51E0——得到原色 #8277F5 上压白字只有 3.56:1，
  过不了「白字压强调色 ≥ 4.5」；原色照样用在画出来的图标上（`accent.icon`，图形只要 3:1）。
  这个「按钮用加深一档、图标用原色」的做法 2026-10-12 换色阶时照搬（blue-7 / blue-6）。
  ② 弱提示灰加深到 #6E7480：得到的日期 / 占位灰只有 2.0–3.3:1，低于 4.0 的下限。
- 当时新增的 token：侧栏 `bg.sidebar/navHover/navActive`、搜索框 `bg.search/border.search`、
  标签 `bg.chip`、角标 `bg.badge`、`bg.disabled`、卡片描边 `border.card`、
  `accent.soft`（强调色淡底）/ `accent.icon`（图标色）、`shadow.base`（QPainter 画阴影时配 alpha 用）。

以下是 2026-09-24 之前的口径，留档：
- 深色为主，底色沿用 GlassApp 正式版的工控深色（2026-08-26 拍板，不用 VI 三蓝）；
  浅色是 2026-08-27 按用户第 11 条需求新增的可切换主题。
- **强调色只有一支：橙（2026-09-15 两轮拍板）**。第一轮「整体配色从蓝色改到橙色」只换了
  ``brand.accent`` 与选中态，四维度色（订单绿 / 核对橙 / 对话暖橙 / 图纸紫）原样留着；
  用户随后报「整体美术设计非常混乱……还是有很多绿色的文字和按键」——同一屏上绿页标题、
  绿主按钮、绿页签、绿阶段线与橙输入框、琥珀「发送」并排，四套强调色就是「混乱」本身。
  第二轮起 ``accent.order / check / chat / dwg`` **全部指向 ``accent.primary`` 那一支**，
  键名留着只为 QSS 与测试兼容，不再表示四种颜色（2026-10-04 第五波连键一起删了，见文件末那一条）；
  ``brand.green`` / ``brand.headerGreen`` /
  ``state.ok`` 三支绿**从界面退休**（当时值保留；2026-10-04 三支都删了——``brand.headerGreen``
  随 W17 瘦身，``brand.green`` 与 ``state.ok`` 随用户拍板 D15「按推荐」：应用代码与 QSS 里
  一处都不引用。报表 / 导出层的绿是那边自己写的色值，不走这里），
  ``tests/test_single_accent.py``（原 ``test_orange_only.py``）锁 QSS 里不许再引用它们，
  ``tests/test_retired_tokens_gone.py`` 锁两张表里不许再有、全仓代码与 QSS 里不许再取。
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
- Python 侧取色一律走 ``T.token("bg.app")``（值随当前主题走），尺寸走 ``T.px(n)``。
- **2026-10-04 瘦身（W17）**：删了 22 个 ``T.bg_app`` 式属性别名、``header_height`` /
  ``footer_height``、``ACCENT`` / ``accent()`` / ``THEME_KEYS``，以及全仓没人引用的
  ``brand.accent`` / ``brand.headerGreen`` / ``table.grid`` 三支色。``brand.green`` 与 ``state.ok``
  当时留着，同日随 D15 删了（``tests/test_theme_tokens.py`` 锁着两套表里都不许再有）。
- **2026-10-04 第五波**：``accent.order / check / chat / dwg`` 四个维度键与 ``bg.index``（2026-09-24
  退休的索引栏那一档）也删了。四个键的值一直等于 ``accent.primary``，留着只因为 QSS 还在写——
  chat.qss / check.qss 当天先改写过，最后一处 ``menus.qss`` 的 ``@{accent.chat}`` 这一笔改成
  ``@{accent.primary}``，**界面上一个像素都没变**；``bg.index`` 的注释说「键留着给 QSS 兼容」，而全仓
  QSS 早就一处都不用它。``tests/test_retired_tokens_gone.py`` 扫全仓 Python 字符串与 QSS，不许它们回来
  （QSS 里写回一个删掉的键，`ui/styles/loader` 加载时当场抛 KeyError，整个界面没有样式）。

状态色：``state.error`` 粉红（错 / 卡住）、``state.warn`` 黄（要看一眼，**刻意与橙拉开**——
四维度并成橙之后，警示若仍是 #F19134 就和主按钮同色，警告再也跳不出来）、``state.info`` = 主色。

浅色主题的取舍（实测记录 2026-08-27）：亮色在白底上对比度普遍 2-3:1，所以浅色主题的
强调色一律用**加深版**（当年橙 ``#B4530B`` 压白底 5.0:1、今天 blue-7 压白底 6.4:1），可读性优先。
"""

from __future__ import annotations

# ── 原始色阶（2026-10-12，原样照抄、不自己调；两张表只从这里取档） ──────────────────
#: Ant Design v5 品牌蓝 blue，10 档（https://unpkg.com/@ant-design/colors@7.1.0/dist/index.js 的 presets.blue）
_ANT_BLUE = ("#E6F4FF", "#BAE0FF", "#91CAFF", "#69B1FF", "#4096FF",
             "#1677FF", "#0958D9", "#003EB3", "#002C8C", "#001D66")
#: Ant Design v5 深色主题蓝 blueDark，10 档（同一份文件的 presets.blueDark）
_ANT_BLUE_DARK = ("#111A2C", "#112545", "#15325B", "#15417E", "#1554AD",
                  "#1668DC", "#3C89E8", "#65A9F3", "#8DC5F8", "#B7DCFA")
#: Ant Design v5 绿 green / greenDark，各 10 档（同一份 presets，2026-10-19 对着
#: https://cdn.jsdelivr.net/npm/@ant-design/colors@7.1.0/es/presets.js 逐字抄的）。只给 state.minor 取档，见文件头
_ANT_GREEN = ("#F6FFED", "#D9F7BE", "#B7EB8F", "#95DE64", "#73D13D",
              "#52C41A", "#389E0D", "#237804", "#135200", "#092B00")
_ANT_GREEN_DARK = ("#162312", "#1D3712", "#274916", "#306317", "#3C8618",
                   "#49AA19", "#6ABE39", "#8FD460", "#B2E58B", "#D5F2BB")
#: Radix Colors 3.0 slate 浅色，12 档（https://unpkg.com/@radix-ui/colors@3.0.0/slate.css；
#: 1-2 页面底、3-5 组件底 / 悬停 / 选中、6-8 边框、9-10 实心填充、11-12 文字）
_SLATE_LIGHT = ("#FCFCFD", "#F9F9FB", "#F0F0F3", "#E8E8EC", "#E0E1E6", "#D9D9E0",
                "#CDCED6", "#B9BBC6", "#8B8D98", "#80838D", "#60646C", "#1C2024")
#: Radix Colors 3.0 slate 深色，12 档（https://unpkg.com/@radix-ui/colors@3.0.0/slate-dark.css）
_SLATE_DARK = ("#111113", "#18191B", "#212225", "#272A2D", "#2E3135", "#363A3F",
               "#43484E", "#5A6169", "#696E77", "#777B84", "#B0B4BA", "#EDEEF0")


def _b(step: int) -> str:
    """blue-N（1–10）。"""
    return _ANT_BLUE[step - 1]


def _bd(step: int) -> str:
    """blueDark-N（1–10）。"""
    return _ANT_BLUE_DARK[step - 1]


def _g(step: int) -> str:
    """green-N（1–10）。"""
    return _ANT_GREEN[step - 1]


def _gd(step: int) -> str:
    """greenDark-N（1–10）。"""
    return _ANT_GREEN_DARK[step - 1]


def _sl(step: int) -> str:
    """slate-N 浅色（1–12）。"""
    return _SLATE_LIGHT[step - 1]


def _sd(step: int) -> str:
    """slate-N 深色（1–12）。"""
    return _SLATE_DARK[step - 1]


# ── 深色（可选，设置页「外观」切换；拂晓蓝 blueDark + Slate 深色阶，见文件头） ──────────
DARK: dict[str, str] = {
    # 背景层次：页面 → 面板 → 卡片 → 输入框
    "bg.app": _sd(2),            # slate-2 页面底
    "bg.panel": _sd(2),          # slate-2 面板（与页面同一档，面板之间靠外壳色那条缝分开）
    "bg.card": _sd(3),           # slate-3 卡片
    "bg.input": _sd(1),          # slate-1 输入框（比页面沉一档）
    "bg.chrome": _sd(1),         # slate-1 外壳（侧栏、窗口底、面板之间的缝）
    "bg.hover": _sd(4),          # slate-4 悬停
    "bg.active": _bd(3),         # blueDark-3 选中态的底
    # 竖向分栏的底色（用户反馈第 5 条：每一栏之间底色不要一样）：三栏底色 + 分隔条。原先是四档，
    # 中间那档 bg.index 随索引栏 2026-09-24 退休、2026-10-04 第五波删了。
    "bg.rail": _sd(1),           # slate-1 最左：会话列表
    "bg.chat": _sd(2),           # slate-2 对话消息流
    "bg.work": _sd(2),           # slate-2 右侧工作区（= bg.app）
    "bg.strip": _sd(1),          # slate-1 分隔条本身（= 外壳：面板之间一条 8px 的缝）
    # 描边
    "border.main": _sd(6),       # slate-6
    "border.ctrl": _sd(7),       # slate-7
    "border.subtle": _sd(5),     # slate-5
    # 文字四级
    "text.primary": _sd(12),     # slate-12 高对比文字
    "text.secondary": "#CED1D5", # 不在色阶里：slate-11 太浅、slate-12 太重，取中间（压 bg.app 11.5:1）
    "text.hint": _sd(11),        # slate-11 低对比文字
    "text.faint": _sd(11),       # slate-11
    "text.inverse": _sd(1),      # slate-1 画在亮色块（主色底）上的字
    # 唯一强调色：主按钮、焦点框、页签、拖放高亮、链接。深色用 blueDark-8，配深色反白字 text.inverse
    "accent.primary": _bd(8),    # blueDark-8
    # 四维度键 accent.order / check / chat / dwg 2026-10-04 删了（见文件头）：别再给某一页单配一色，
    # 那正是 2026-09-15「混乱」的来源
    "accent.soft": _bd(2),       # blueDark-2 强调色的淡底（选中的切换键、图标底圈）
    "accent.icon": _bd(8),       # blueDark-8 画出来的线条图标（深色下与主色同一档）
    # 外壳（2026-09-24 得到式结构，颜色 2026-10-12 换 Slate）
    "bg.sidebar": _sd(1),        # slate-1 = 外壳
    "bg.navHover": _sd(4),       # slate-4
    "bg.navActive": _sd(5),      # slate-5
    "bg.search": _sd(3),         # slate-3
    "bg.chip": _bd(2),           # blueDark-2 = accent.soft
    "bg.badge": _bd(3),          # blueDark-3
    "bg.disabled": _sd(4),       # slate-4
    "border.card": _sd(6),       # slate-6
    "border.search": _sd(7),     # slate-7
    "shadow.base": "#000000",    # 不在色阶里：深色阴影就是黑
    # 自绘标题栏右上角那三颗窗口键（2026-09-28 真无边框，ui/widgets/window_chrome.py）的悬停 / 按下底。
    # 底下压的是 bg.chrome；关闭键悬停另用 state.errorBg 配 text.onBrand（同 Windows 的红底白叉）
    "bg.captionHover": _sd(5),   # slate-5
    "bg.captionPress": _sd(6),   # slate-6
    # 小眼睛一族（2026-10-12 起跟主色，不再是例外；口径见文件头）。
    # - eye.body 深色取 blueDark-7 不取主色那一档 blueDark-8：眼白压 #65A9F3 只有 2.09:1；
    # - 瞳孔两套都是深色：P3 那版拿 text.primary / bg.app 当眼白与瞳孔，浅色主题下两者对调，瞳孔成了白的；
    # - 按下去的泡用 text.inverse（深色下深字）压 eye.body，与主按钮同一个约定（eye_bubbles）；
    # - 状态外圈（在想 / 在忙 = state.warn 黄，出错 = state.error，说话 = eye.speaking）画在底盘**外面**、
    #   垫一道 bg.app：浅色主题的状态色是为白底调的，直接压蓝底盘只有 1.2:1，等于没画。
    "eye.body": _bd(7),          # blueDark-7 眼球底盘 / 贴边半胶囊（计划 blueDark-8，退一档，见文件头）
    "eye.soft": _bd(2),          # blueDark-2 泡悬停时的淡蓝底（= accent.soft）
    "eye.sclera": "#E8EDF4",     # 不在色阶里：眼白，也是瞳孔上那点高光（压底盘 3.01:1）
    "eye.pupil": "#05070C",      # 不在色阶里：瞳孔（两套都深）
    "eye.speaking": _bd(9),      # blueDark-9 说话时的外圈（比底盘亮一档）
    # 状态色（成功绿 state.ok 2026-10-04 随 D15 删了：界面上不用绿；2026-10-19 另起 state.minor 只给收件箱状态片，
    # 见文件头）。老的这几格 2026-10-12 原值不动
    "state.warn": "#F0C24B",        # 黄：与橙拉开，警示才跳得出来（压 bg.app ≈ 11:1）
    "state.error": "#ff6b8a",       # 文字用的亮粉（画在暗底上）
    "state.errorBg": "#c0392f",     # 危险按钮的底（配白字 ≈5.3:1；亮粉当底只有 1.9:1）
    "state.errorSoft": "#3a1f27",   # 淡红底：拖文件出框时屏幕上下「拖到这里丢掉」那两条带子（实色，不透明；
                                    # 压 text.primary ≈ 11:1，压 state.error 描边 ≈ 4.6:1）
    "text.onDanger": "#ffffff",     # 深红底上的字：两套主题都用白（text.inverse 深色底时是深色，不通用）
    "state.info": _bd(8),           # blueDark-8 = accent.primary
    "state.minor": _gd(8),          # greenDark-8 绿：收件箱状态片「只缺可不填的项」那一档的字（压卡片 8.9:1）
    # 品牌
    "text.onBrand": "#ffffff",      # 告警红底上的字：两套都用白
    "brand.alarmRed": "#d83a3a",
    # 表格
    "table.row": _sd(2),         # slate-2
    "table.rowAlt": _sd(3),      # slate-3 隔行（与 slate-2 分得开）
    "table.sel": _bd(4),         # blueDark-4
    "table.header": _bd(1),      # blueDark-1 表头带一点蓝调
    "scroll.handle": _sd(8),     # slate-8
    # 原生弹层（这三族是第 14 条对比度问题的重灾区：Qt 默认给浅色）
    "menu.bg": _sd(2),           # slate-2
    "menu.text": _sd(12),        # slate-12
    "menu.sel": _bd(4),          # blueDark-4
    "tooltip.bg": _sd(3),        # slate-3
    "tooltip.text": _sd(12),     # slate-12
    "tab.bg": _sd(1),            # slate-1
    "tab.text": _sd(11),         # slate-11
    "tab.selBg": _sd(3),         # slate-3
    "tab.selText": _sd(12),      # slate-12
    "tab.paneBg": _sd(2),        # slate-2
    # 网格底（2026-10-12 第 10 条，ui/widgets/grid_backdrop.py）：线两端那几个像素 / 中段。压 bg.work slate-2，
    # 纯装饰、不进对比度配对
    "grid.line": "#24262A",      # 不在色阶里：比 slate-2 深约 6%
    "grid.lineSoft": "#1D1E21",  # 不在色阶里：比 slate-2 深约 3%
}

# ── 浅色（2026-09-24 起为缺省；颜色 2026-10-12 换成拂晓蓝 blue + Slate 浅色阶，见文件头） ──────
LIGHT: dict[str, str] = {
    "bg.app": _sl(1),            # slate-1 页面底
    "bg.panel": _sl(1),          # slate-1
    "bg.card": _sl(2),           # slate-2 卡片（笔记卡、「你还可以」那几张）
    "bg.input": "#FFFFFF",       # 不在色阶里：输入框纯白，比页面底亮一线
    "bg.chrome": _sl(3),         # slate-3 外壳 = 侧栏同色：窗口底、面板之间那条 8px 的缝
    "bg.hover": _sl(3),          # slate-3
    "bg.active": _b(1),          # blue-1 选中态的淡蓝底
    # 分栏底色。2026-09-24 起「每栏底色不同」（用户反馈第 5 条）改成得到的做法：面板一个底色，
    # 之间隔一条外壳灰的缝——眼睛照样一扫就分得开，不必四档灰
    "bg.rail": _sl(2),           # slate-2
    "bg.chat": _sl(1),           # slate-1
    "bg.work": _sl(1),           # slate-1
    "bg.strip": _sl(3),          # slate-3 = 外壳
    "border.main": _sl(6),       # slate-6 会话框的描边
    "border.ctrl": _sl(7),       # slate-7 「你还可以」卡片的描边
    "border.subtle": _sl(5),     # slate-5
    "text.primary": _sl(12),     # slate-12 高对比文字
    "text.secondary": "#3E4248", # 不在色阶里：slate-11 太浅、slate-12 太重，取中间（压 bg.app 9.1:1）
    "text.hint": _sl(11),        # slate-11 低对比文字：列表头 / 工具栏图标灰
    "text.faint": _sl(11),       # slate-11（压 slate-1 ≈ 5.2:1，压侧栏 slate-3 ≈ 4.7:1）
    "text.inverse": "#FFFFFF",   # 不在色阶里：画在主色块上的字，恒白
    # 强调色：blue-7（原色 blue-6 压白字只有 4.1:1，见文件头）
    "accent.primary": _b(7),     # blue-7
    "accent.soft": _b(1),        # blue-1 图标底下那圈淡蓝、选中的切换键
    "accent.icon": _b(6),        # blue-6 原色，只用在画出来的图形上
    "state.warn": "#8a6200",        # 黄的加深版（压白底 ≈ 5.6:1）。2026-10-12 原值不动
    "state.error": "#c2334f",
    "state.errorBg": "#b02a44",     # 浅色主题下的危险按钮底（配白字 ≈6.3:1）
    "state.errorSoft": "#FDECEE",   # 淡红底（同深色那条：丢文件的带子；压 text.primary ≈ 14:1，压 state.error ≈ 4.7:1）
    "text.onDanger": "#ffffff",
    "state.info": _b(7),            # blue-7 = accent.primary
    "state.minor": _g(8),           # green-8 绿：收件箱状态片「只缺可不填的项」那一档的字（压卡片 5.3:1，原色 green-6 只有 2.4:1）
    "text.onBrand": "#ffffff",
    "brand.alarmRed": "#c2334f",
    "table.row": "#FFFFFF",      # 不在色阶里：表格行纯白
    "table.rowAlt": "#F6F6F8",   # 不在色阶里：slate-1 / slate-2 隔行分不开，取 slate-2 与 slate-3 之间
    "table.sel": _b(2),          # blue-2
    "table.header": _sl(2),      # slate-2
    "scroll.handle": _sl(8),     # slate-8
    "menu.bg": "#FFFFFF",        # 不在色阶里：弹层纯白
    "menu.text": _sl(12),        # slate-12
    "menu.sel": _b(1),           # blue-1
    "tooltip.bg": _sl(12),       # slate-12 浅色主题下 tooltip 反而用深底更醒目
    "tooltip.text": "#FFFFFF",   # 不在色阶里
    "tab.bg": _sl(3),            # slate-3
    "tab.text": _sl(11),         # slate-11
    "tab.selBg": "#FFFFFF",      # 不在色阶里：选中的页签纯白
    "tab.selText": _sl(12),      # slate-12
    "tab.paneBg": "#FFFFFF",     # 不在色阶里
    # 外壳（2026-09-24 得到式结构，颜色 2026-10-12 换 Slate）
    "bg.sidebar": _sl(3),        # slate-3 左侧边栏 = 外壳
    "bg.navHover": _sl(4),       # slate-4
    "bg.navActive": "#FFFFFF",   # 不在色阶里：选中那一项是白底胶囊
    "bg.search": _sl(4),         # slate-4 侧栏搜索框
    "bg.chip": _b(1),            # blue-1 = accent.soft 标签 / 快捷 chip
    "bg.badge": _b(2),           # blue-2 「笔记列表 3」那种计数角标
    "bg.disabled": _sl(4),       # slate-4 没字时的发送键
    "border.card": _sl(6),       # slate-6
    "border.search": _sl(7),     # slate-7
    "shadow.base": _sl(12),      # slate-12 QPainter 画软阴影时配 alpha 用
    # 标题栏三颗窗口键的悬停 / 按下底（口径见 DARK 那一段）。压在外壳 slate-3 上，bg.hover 同为 slate-3
    # 看不出来，所以另配两档
    "bg.captionHover": _sl(5),   # slate-5
    "bg.captionPress": _sl(6),   # slate-6
    # 小眼睛一族（2026-10-12 起跟主色：底盘就是 accent.primary，口径见 DARK 那一段与文件头）
    "eye.body": _b(7),           # blue-7 = accent.primary
    "eye.soft": _b(1),           # blue-1 = accent.soft
    "eye.sclera": "#FFFFFF",     # 不在色阶里：眼白
    "eye.pupil": "#0B1220",      # 不在色阶里：瞳孔
    "eye.speaking": _b(6),       # blue-6 说话时的外圈（原色，比底盘亮一档）
    # 网格底（2026-10-12 第 10 条）：压 bg.work slate-1 #FCFCFD，与 mihoyo 一样约 6% / 3% 深的冷灰；纯装饰
    "grid.line": "#E6E8EE",      # 不在色阶里
    "grid.lineSoft": "#F2F3F7",  # 不在色阶里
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


#: 画出来的图标相对老基数的放大倍数（2026-10-12 人性化改动第 2 条，用户「把所有的图标起码变大 1.5 倍，
#: 尤其是“你还可以”的几个按键」）。设计常量，同 `RADIUS`，不进 yaml：图标调用点把 `T.px(n)` 换成
#: `T.icon_px(n)`、基数留着好对照（16 改成 24、24 改成 36）；几何要跟着长的地方（侧栏键高、页签高、标题栏）另给显式新数。
ICON_SCALE = 1.5


def icon_px(value: int | float) -> int:
    """图标的像素：老基数 × `ICON_SCALE` 再随字号缩放（`icon_px(16)` 在 1.0 档是 24、1.3 档是 31）。"""
    return px(float(value) * ICON_SCALE)


# 尺寸：跟随字号缩放（原先是写死的常量）。2026-10-04 起只剩图标轨宽这一项：
# header_height / footer_height 与顶栏、底栏的老写法一起退休了，全仓零调用
_BASE_SIZES = {"sider_width": 72}


class _ThemeProxy:
    """取当前主题的色值（``T.token("bg.app")``）与随字号缩放的尺寸（``T.px(8)``、``T.sider_width``）。

    2026-10-04（卡顿与瘦身 W17）删掉了 22 个 ``T.bg_app`` 式的属性别名：它们是给 side_nav /
    header_bar / footer_bar 留的兼容层；side_nav 与 header_bar 早已删了，footer_bar 还在但早已改用
    ``T.token``，全仓没有一处再取别名，只剩测试在用。
    """

    def __getattr__(self, name: str):
        if name in _BASE_SIZES:
            return px(_BASE_SIZES[name])
        raise AttributeError(f"Theme 没有 {name!r} 这个令牌")

    @staticmethod
    def px(value: int | float) -> int:
        return px(value)

    @staticmethod
    def icon_px(value: int | float) -> int:
        return icon_px(value)

    def token(self, key: str) -> str:
        """按 token 全名取当前主题的色值（如 T.token("accent.primary")）。

        直接查当前那一张表，不复制整张字典——自绘卡片每画一格都要取几次色。
        """
        return _MODES.get(_mode, _MODES[DEFAULT_MODE])[key]


T = _ThemeProxy()
