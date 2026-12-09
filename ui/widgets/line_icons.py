"""线条图标：侧栏导航、首页「你还可以」、工具栏、AI 面板头用的那一套（2026-09-24 改版）。

用户要求界面「完全照抄得到大脑的设计」，得到那一套是细线条图标（首页 / 小步AI / 知识库 /
标签……），我们这边要一套意思对得上的：首页、资源（文件夹）、明言AI（眼睛）、整理、核对、
知识库、客户、会话记录、设置，外加搜索、网格 / 列表切换、筛选、排序、刷新、更多、
展开、发送、附件、导出合同、图纸、加客户、加知识库、新建对话、对话历史……
（「收起侧栏」那枚 2026-09-27 随侧栏改成鼠标展开、收起键退休一起删了：全仓没有第二个用它的地方。
带淡色圆底的那种 `IconBadge` 2026-10-04 卡顿与瘦身第五波删了：写下之后一次都没被用过，首页卡片用的是 `IconButton`。）
2026-09-26 文字键换图标键（用户「系统性的查找可以替换成图标的按键，减少所谓的文字按键」）
又补了删除、复制、改、存、下载、上传、外部程序打开、归到（链环）、放大缩小、左右转、
右侧功能栏、原始大小这一批；换过去的键用 `IconButton(..., label=原来的字)`，读屏名就是那几个字。

**为什么是画出来的、不是打字符、也不是 SVG**
- 铁律 5：界面**文字**里禁 emoji 与象形字符（`tests/test_plain_text_ui.py` 扫文字），
  界面元素走 QPainter 不在此限——同 `arrow_marks.py`、`busy_spinner.py` 的判例。
  所以本模块里一个图形字符都不许出现，图标只存「怎么画」的数据。
- 不用 QtSvg：Win7 版的垫片（`packaging/win7/PySide6/`）只转发 QtCore / QtGui /
  QtWidgets / QtTest，`ERPF_win7.spec` 也只收这几个；上 SVG 要另加垫片、改 spec、多打一个 DLL。
  QPainterPath 在 Qt5.15 与 Qt6 上一模一样，零打包改动。

**图标怎么存**：24×24 的格子上的几笔，每笔一个元组：
- ``("P", "M4 10 L12 4 ...")``   描边路径（只认绝对坐标的 M L H V C Q Z）
- ``("F", "M...Z")``             填充路径
- ``("C", cx, cy, r)``           描边圆；``("D", cx, cy, r)`` 实心点
- ``("R", x, y, w, h, r)``       描边圆角矩形；``("RF", ...)`` 实心圆角矩形
- ``("A", x, y, w, h, 起角, 扫角)`` 弧（`arcMoveTo` + `arcTo`，角度同 Qt：逆时针为正）
- ``("G", cx, cy, 外径, 内径, 齿数)`` 齿轮外廓
- ``("V", 方向)``                 折线箭头，交给 `arrow_marks.paint_chevron`（同一套口径）

**颜色每次画的时候现取主题**（`T.token`），不缓存——同 `arrow_marks` 那条：换主题时
`refresh_style_tree` 只重抛光 QSS，缓存下来的位图不会跟着变色。按钮上的图标用 `bind_icon`
挂一个事件过滤器，风格一变（换主题 / 换字号）就重画一枚。

认不得的名字**什么都不画、只记一行日志**，绝不抛——一枚图标画不出来不该拖垮整个页面。
"""

from __future__ import annotations

import re
import sys

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
from PySide6.QtWidgets import QPushButton, QWidget

from bll.widgets.theme import T
from ui.widgets.arrow_marks import paint_chevron
from ui.widgets.press_feedback import press_offset
from ui.widgets.tips import name_tip

#: 格子边长。所有坐标都写在 24×24 上，画的时候按目标矩形等比缩放、居中。
_GRID = 24.0

#: 图标名对应的几笔。改这里时用 `main.py --shots` 截图对着得到1/2 调，别凭想象。
_ICONS: dict = {
    "home": (("P", "M4 10.5 L12 4 L20 10.5 V19 Q20 20 19 20 H5 Q4 20 4 19 Z"),
             ("P", "M9.5 20 V14.5 H14.5 V20")),
    "folder": (("P", "M3.5 7 Q3.5 5.5 5 5.5 H9.5 L11.5 7.5 H19 Q20.5 7.5 20.5 9 V17.5 "
                     "Q20.5 19 19 19 H5 Q3.5 19 3.5 17.5 Z"),),
    "eye": (("P", "M2.5 12 Q7 5.5 12 5.5 Q17 5.5 21.5 12 Q17 18.5 12 18.5 Q7 18.5 2.5 12 Z"),
            ("C", 12, 12, 3), ("D", 12, 12, 1.1)),
    "convert": (("P", "M4 8 H18"), ("P", "M15 5 L18 8 L15 11"),
                ("P", "M20 16 H6"), ("P", "M9 13 L6 16 L9 19")),
    "check": (("R", 5, 4.5, 14, 16, 2), ("P", "M9 3.5 H15 V6 H9 Z"),
              ("P", "M8.5 13 L11 15.5 L15.5 10.5")),
    "book": (("P", "M12 6.5 Q10 4.5 4 4.5 V18.5 Q10 18.5 12 20 Q14 18.5 20 18.5 V4.5 "
                   "Q14 4.5 12 6.5 Z"), ("P", "M12 6.5 V20")),
    "users": (("C", 9, 8.5, 3.2), ("P", "M3.5 19.5 Q3.5 14.5 9 14.5 Q14.5 14.5 14.5 19.5"),
              ("P", "M15.5 5.6 Q18 6.2 18 8.5 Q18 10.8 15.5 11.4"),
              ("P", "M17 14.7 Q20.5 15.4 20.5 19.5")),
    "chat": (("P", "M4 6 Q4 4.5 5.5 4.5 H18.5 Q20 4.5 20 6 V15 Q20 16.5 18.5 16.5 H10 "
                   "L6 19.5 V16.5 H5.5 Q4 16.5 4 15 Z"),
             ("P", "M8 9 H16"), ("P", "M8 12.5 H13")),
    "gear": (("G", 12, 12, 8.6, 6.6, 8), ("C", 12, 12, 2.8)),
    "search": (("C", 11, 11, 6.2), ("P", "M15.6 15.6 L20 20")),
    "grid": (("R", 4, 4, 7, 7, 1.5), ("R", 13, 4, 7, 7, 1.5),
             ("R", 4, 13, 7, 7, 1.5), ("R", 13, 13, 7, 7, 1.5)),
    "list": (("P", "M9 6.5 H20"), ("P", "M9 12 H20"), ("P", "M9 17.5 H20"),
             ("D", 5, 6.5, 1.1), ("D", 5, 12, 1.1), ("D", 5, 17.5, 1.1)),
    "filter": (("P", "M4 5 H20 L14 12.5 V18.5 L10 20 V12.5 Z"),),
    "sort": (("P", "M8 4.5 V19.5"), ("P", "M4.5 8 L8 4.5 L11.5 8"),
             ("P", "M16 19.5 V4.5"), ("P", "M12.5 16 L16 19.5 L19.5 16")),
    "refresh": (("A", 5, 5, 14, 14, 60, 290), ("P", "M15.8 2.8 L15.5 5.9 L18.6 6.4")),
    # 双端同步（客户页，2026-10-03）：上下两段弧各带一个箭头，转着对一遍
    "sync": (("A", 5, 5, 14, 14, 20, 140), ("P", "M7.9 7.9 L5.4 9.6 L4.6 6.7"),
             ("A", 5, 5, 14, 14, 200, 140), ("P", "M16.1 16.1 L18.6 14.4 L19.4 17.3")),
    "more": (("D", 6, 12, 1.4), ("D", 12, 12, 1.4), ("D", 18, 12, 1.4)),
    "expand": (("P", "M14 4 H20 V10"), ("P", "M20 4 L13.5 10.5"),
               ("P", "M10 20 H4 V14"), ("P", "M4 20 L10.5 13.5")),
    "collapse": (("P", "M20 4 L14 10"), ("P", "M14 5.5 V10 H18.5"),
                 ("P", "M4 20 L10 14"), ("P", "M10 18.5 V14 H5.5")),
    "send": (("F", "M5 4.5 L20 12 L5 19.5 L7.5 12 Z"),),
    "plus": (("P", "M12 5 V19"), ("P", "M5 12 H19")),
    # 报价（2026-10-21 侧栏「报价」）：一枚价签
    "tag": (("P", "M4 12.5 L11.5 5 H19 V12.5 L11.5 20 Z"), ("D", 15.2, 8.8, 1.3)),
    "paperclip": (("P", "M15.5 7.5 L9 14 Q7.6 15.4 9 16.8 Q10.4 18.2 11.8 16.8 L18 10.6 "
                        "Q20.6 8 18 5.4 Q15.4 2.8 12.8 5.4 L6.4 11.8 Q2.8 15.4 6.4 19 "
                        "Q10 22.6 13.6 19 L19 13.6"),),
    "contract": (("P", "M14 3.5 H7 Q5.5 3.5 5.5 5 V19 Q5.5 20.5 7 20.5 H17 Q18.5 20.5 18.5 19 "
                       "V8 Z"), ("P", "M14 3.5 V8 H18.5"), ("P", "M8.5 12 H15.5"),
                 ("P", "M8.5 17 Q10 14.8 11.2 16.8 Q12.2 18.2 13.6 16.2 L15.5 16.8")),
    "drawing": (("R", 4, 4, 16, 16, 2), ("P", "M7.5 16.5 L16.5 7.5"),
                ("P", "M7.5 12.5 V16.5 H11.5"), ("P", "M12.5 7.5 H16.5 V11.5")),
    # 两张错开的纸（后面那张只画露出来的三边）：资源页「所有文件」
    "files": (("P", "M9 6.5 V5 Q9 3.5 10.5 3.5 H15.5 L19.5 7.5 V15 Q19.5 16.5 18 16.5 H16.5"),
              ("P", "M5 9 Q5 7.5 6.5 7.5 H11.5 L15.5 11.5 V19 Q15.5 20.5 14 20.5 H6.5 "
                    "Q5 20.5 5 19 Z"), ("P", "M11.5 7.5 V11.5 H15.5")),
    # 新建订单文件夹（首页「你还可以」，2026-10-08）：文件夹外框里一个加号
    "folder-plus": (("P", "M3.5 7 Q3.5 5.5 5 5.5 H9.5 L11.5 7.5 H19 Q20.5 7.5 20.5 9 V17.5 "
                          "Q20.5 19 19 19 H5 Q3.5 19 3.5 17.5 Z"),
                    ("P", "M12 10.3 V16.3"), ("P", "M9 13.3 H15")),
    "user-plus": (("C", 10, 8.5, 3.2),
                  ("P", "M4 19.5 Q4 14.5 10 14.5 Q12.8 14.5 14.3 15.6"),
                  ("P", "M18 13 V19"), ("P", "M15 16 H21")),
    "book-plus": (("P", "M5 5.5 Q5 4 6.5 4 H17.5 V15.5 H6.5 Q5 15.5 5 17 Q5 18.5 6.5 18.5 H11"),
                  ("P", "M5 5.5 V17"), ("P", "M17.5 14.5 V20.5"), ("P", "M14.5 17.5 H20.5")),
    "new-chat": (("P", "M4 6 Q4 4.5 5.5 4.5 H18.5 Q20 4.5 20 6 V15 Q20 16.5 18.5 16.5 H10 "
                       "L6 19.5 V16.5 H5.5 Q4 16.5 4 15 Z"),
                 ("P", "M12 7.5 V13.5"), ("P", "M9 10.5 H15")),
    "history": (("C", 12, 12, 8), ("P", "M12 7.5 V12 L15 14")),
    "window": (("R", 4, 7, 12, 13, 2), ("P", "M11 4 H20 V13"), ("P", "M20 4 L12.5 11.5")),
    "logout": (("P", "M10 4.5 H6 Q4.5 4.5 4.5 6 V18 Q4.5 19.5 6 19.5 H10"),
               ("P", "M15 8 L19 12 L15 16"), ("P", "M19 12 H9.5")),
    "user": (("C", 12, 9, 3.6), ("P", "M5 20 Q5 14.5 12 14.5 Q19 14.5 19 20")),
    "stop": (("RF", 7, 7, 10, 10, 2),),
    "close": (("P", "M6 6 L18 18"), ("P", "M18 6 L6 18")),
    "play": (("F", "M8 5.5 L18.5 12 L8 18.5 Z"),),
    "workbench": (("R", 3.5, 4.5, 17, 11.5, 2), ("P", "M9 20 H15"), ("P", "M12 16 V20")),
    "chevron-left": (("V", "left"),),
    "chevron-right": (("V", "right"),),
    "chevron-up": (("V", "up"),),
    "chevron-down": (("V", "down"),),
    # 2026-09-26 文字键换图标键（用户「系统性的查找可以替换成图标的按键」）那一批：
    # 删除 / 复制 / 改 / 存 / 下载 / 上传 / 用外面的程序打开 / 归到（链环）/ 放大缩小 /
    # 左右转 / 右侧功能栏 / 原始大小。每一枚都配 tooltip 与读屏名，键上不写字。
    "trash": (("P", "M5 7 H19"), ("P", "M9.5 7 V4.5 H14.5 V7"),
              ("P", "M6.5 7 L7.4 19.3 Q7.5 20.5 8.7 20.5 H15.3 Q16.5 20.5 16.6 19.3 L17.5 7"),
              ("P", "M10 10.5 V17"), ("P", "M14 10.5 V17")),
    "copy": (("R", 8.5, 8.5, 11, 11, 2),
             ("P", "M15.5 8.5 V6 Q15.5 4.5 14 4.5 H6 Q4.5 4.5 4.5 6 V14 Q4.5 15.5 6 15.5 H8.5")),
    "edit": (("P", "M4 20 L4.6 16 L15.5 5.1 L18.9 8.5 L8 19.4 Z"), ("P", "M13.6 7 L17 10.4")),
    "save": (("P", "M4.5 6 Q4.5 4.5 6 4.5 H15.5 L19.5 8.5 V18 Q19.5 19.5 18 19.5 H6 "
                   "Q4.5 19.5 4.5 18 Z"),
             ("P", "M8 4.5 V9.5 H14.5 V4.5"), ("P", "M7.5 19.5 V14 H16.5 V19.5")),
    "download": (("P", "M12 4 V15"), ("P", "M7.5 10.5 L12 15 L16.5 10.5"),
                 ("P", "M4.5 16.5 V18.5 Q4.5 20 6 20 H18 Q19.5 20 19.5 18.5 V16.5")),
    "upload": (("P", "M12 15 V4"), ("P", "M7.5 8.5 L12 4 L16.5 8.5"),
               ("P", "M4.5 16.5 V18.5 Q4.5 20 6 20 H18 Q19.5 20 19.5 18.5 V16.5")),
    "open-external": (("P", "M10 5 H6 Q4.5 5 4.5 6.5 V18 Q4.5 19.5 6 19.5 H17.5 "
                            "Q19 19.5 19 18 V14"),
                      ("P", "M13.5 4.5 H19.5 V10.5"), ("P", "M19.5 4.5 L11 13")),
    "link": (("P", "M13 7 L15 5 Q17.25 2.75 19.5 5 Q21.75 7.25 19.5 9.5 L17.5 11.5"),
             ("P", "M11 17 L9 19 Q6.75 21.25 4.5 19 Q2.25 16.75 4.5 14.5 L6.5 12.5"),
             ("P", "M9 15 L15 9")),
    "zoom-in": (("C", 11, 11, 6.2), ("P", "M15.6 15.6 L20 20"),
                ("P", "M11 8 V14"), ("P", "M8 11 H14")),
    "zoom-out": (("C", 11, 11, 6.2), ("P", "M15.6 15.6 L20 20"), ("P", "M8 11 H14")),
    # 转：四分之三个圈，缺口朝上，箭头在缺口这一侧指向转的方向
    "rotate-left": (("A", 5.5, 5.5, 13, 13, 135, 270), ("P", "M20.4 7.4 H16.6 V11.2")),
    "rotate-right": (("A", 5.5, 5.5, 13, 13, 45, -270), ("P", "M3.6 7.4 H7.4 V11.2")),
    "panel-right": (("R", 3.5, 4.5, 17, 15, 2.5), ("P", "M14.5 4.5 V19.5")),
    # 原始大小：外框里一块实心的「像素」——图按 1:1 摆
    "actual-size": (("R", 3.5, 5.5, 17, 13, 2), ("RF", 9.5, 9.5, 5, 5, 1)),
    # 左右分屏（2026-09-28 页签拖到工作区左半 / 右半）：并排两格，中间留一道缝。
    # 页签上「这一页在分屏的另一格里」那枚小标就是它（同「开在单独窗口」那枚 window）
    "split": (("R", 3.5, 5, 7.5, 14, 1.5), ("R", 13, 5, 7.5, 14, 1.5)),
    # 日历（2026-10-12 日期一律点选）：一页台历，顶上两枚挂环、一道横线，下面几个日格
    "calendar": (("R", 4, 5.5, 16, 14.5, 2), ("P", "M4 10 H20"), ("P", "M8.5 3.5 V7.5"),
                 ("P", "M15.5 3.5 V7.5"), ("D", 8.5, 13.5, 1), ("D", 12, 13.5, 1),
                 ("D", 15.5, 13.5, 1), ("D", 8.5, 16.8, 1), ("D", 12, 16.8, 1)),
    # 待办（2026-10-12 侧栏「待办」）：两行勾选框，上面那一格打了勾
    "todo": (("R", 4, 4.5, 6, 6, 1.5), ("P", "M5.4 7.5 L6.7 8.8 L8.8 6.3"), ("P", "M13 7.5 H20"),
             ("R", 4, 13.5, 6, 6, 1.5), ("P", "M13 16.5 H20")),
    # 常用工具（2026-11-01 明言AI 输入框那一排，收起时就是这一枚）：一只工具箱，提手、箱身、中间一道箱缝与搭扣
    "toolbox": (("R", 3.5, 8.5, 17, 11.5, 2), ("P", "M9 8.5 V6.5 Q9 5 10.5 5 H13.5 Q15 5 15 6.5 V8.5"),
                ("P", "M3.5 13.5 H10.5"), ("P", "M13.5 13.5 H20.5"), ("R", 10.5, 12, 3, 3, 0.8)),
    # 优化转换规则（2026-11-01 常用工具栏的第一样）：三道调校滑杆
    "tune": (("P", "M4 7 H7"), ("C", 9.5, 7, 2.2), ("P", "M12 7 H20"),
             ("P", "M4 12 H13"), ("C", 15.5, 12, 2.2), ("P", "M18 12 H20"),
             ("P", "M4 17 H5"), ("C", 7.5, 17, 2.2), ("P", "M10 17 H20")),
    # 权限管理（2026-11-01 侧栏，只给本厂管理员摆）：一面盾牌，里面一个勾
    "shield": (("P", "M12 3.5 L19 6.5 V11.5 Q19 17 12 20.5 Q5 17 5 11.5 V6.5 Z"),
               ("P", "M8.8 12 L11 14.2 L15.4 9.6")),
    # AI审单（2026-11-08 侧栏「资源」下面那一项）：一张单据上压一只放大镜——单据左边两行字、右下角镜片与手柄
    "audit": (("P", "M12.5 20.5 H7 Q5.5 20.5 5.5 19 V5 Q5.5 3.5 7 3.5 H13.5 L18 8 V10"),
              ("P", "M13.5 3.5 V8 H18"), ("P", "M8.5 10 H12.5"), ("P", "M8.5 13.5 H11"),
              ("C", 15.5, 15.5, 3.2), ("P", "M17.8 17.8 L20.2 20.2")),
    # 车间草稿本（2026-12-02）：侧栏「车间」那一项与任务单标注窗工具条上的几枚
    # 车间：一座厂房——锯齿屋顶、右边一根烟囱、一扇门、一扇窗
    "shop": (("P", "M3.5 20 V10.5 L8.5 7 V10.5 L13.5 7 V10.5 H16 V4 H20.5 V20 Z"),
             ("P", "M7 20 V15.5 H10.5 V20"), ("R", 13, 14, 4, 3, 0.5)),
    # 勾（勾单那一颗）：就是一个勾，不带外框（带夹板的那枚 check 是「核对」）
    "tick": (("P", "M5 12.5 L10 17.5 L19.5 7"),),
    # 橡皮：斜放的一块，中间一道套箍，底下一条擦过的线
    "eraser": (("P", "M3.8 13.5 L13.2 4.1 L19.2 10.1 L9.8 19.5 Z"), ("P", "M7.75 9.55 L13.75 15.55"),
               ("P", "M9.8 19.5 H20.2")),
    # 撤销：往回拐的一道弯，箭头朝左
    "undo": (("P", "M8.5 5.5 L4.5 9.5 L8.5 13.5"), ("P", "M4.5 9.5 H14 Q19.5 9.5 19.5 14.5 Q19.5 19 14 19 H8")),
    # 图层：叠着的三张，最上面一张画全
    "layers": (("P", "M12 4 L20.5 8.5 L12 13 L3.5 8.5 Z"), ("P", "M3.5 12.5 L12 17 L20.5 12.5"),
               ("P", "M3.5 16.5 L12 21 L20.5 16.5")),
    # 适应宽度：两道竖线之间一根两头带箭头的横线
    "fit-width": (("P", "M4 5 V19"), ("P", "M20 5 V19"), ("P", "M7.5 12 H16.5"),
                  ("P", "M10 9 L7 12 L10 15"), ("P", "M14 9 L17 12 L14 15")),
}

#: 别名：同一个意思的几种叫法指到同一枚（整理 = 转换）
_ALIASES = {"format": "convert", "organize": "convert", "resources": "folder",
            "settings": "gear", "attach": "paperclip", "customers": "users",
            "meetings": "chat", "knowledge": "book"}

_TOKEN_RE = re.compile(r"[MLHVCQZ]|-?\d+(?:\.\d+)?")
_WARNED: set = set()


def _parse_path(d: str) -> QPainterPath:
    """把一段只含绝对坐标的 M L H V C Q Z 解析成 QPainterPath（格子坐标）。"""
    path = QPainterPath()
    toks = _TOKEN_RE.findall(d)
    i, cmd = 0, ""
    x = y = 0.0

    def num() -> float:
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd == "Z":
                path.closeSubpath()
                continue
        if cmd == "M":
            x, y = num(), num()
            path.moveTo(x, y)
            cmd = "L"                       # 同 SVG：M 后面跟的数对当作 L
        elif cmd == "L":
            x, y = num(), num()
            path.lineTo(x, y)
        elif cmd == "H":
            x = num()
            path.lineTo(x, y)
        elif cmd == "V":
            y = num()
            path.lineTo(x, y)
        elif cmd == "C":
            c1x, c1y, c2x, c2y, x, y = (num() for _ in range(6))
            path.cubicTo(c1x, c1y, c2x, c2y, x, y)
        elif cmd == "Q":
            cx, cy, x, y = (num() for _ in range(4))
            path.quadTo(cx, cy, x, y)
        else:                               # 没有命令的裸数字：跳过，别死循环
            i += 1
    return path


def _gear_path(cx: float, cy: float, ro: float, ri: float, n: int) -> QPainterPath:
    """齿轮外廓：n 个梯形齿，齿顶占每格的四成。"""
    import math

    path = QPainterPath()
    step = 2 * math.pi / max(3, int(n))
    pts = []
    for k in range(max(3, int(n))):
        a0 = k * step
        for frac, r in ((0.0, ri), (0.18, ro), (0.58, ro), (0.76, ri)):
            a = a0 + frac * step
            pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
    path.moveTo(pts[0])
    for p in pts[1:]:
        path.lineTo(p)
    path.closeSubpath()
    return path


def _resolve(name: str):
    return _ICONS.get(_ALIASES.get(name, name))


def paint_icon(painter: QPainter, rect: QRectF, name: str, color: QColor, *,
               stroke: float | None = None) -> None:
    """把名叫 `name` 的图标画进 `rect`（等比、居中）。调用方负责 save/restore。

    认不得的名字只记一行日志、什么都不画——一枚图标画不出来不该拖垮页面。
    """
    spec = _resolve(name)
    if spec is None:
        if name not in _WARNED:
            _WARNED.add(name)
            print(f"[line_icons] 没有叫 {name!r} 的图标，跳过", file=sys.stderr, flush=True)
        return
    rect = QRectF(rect)
    side = min(rect.width(), rect.height())
    if side <= 0:
        return
    scale = side / _GRID
    ox = rect.x() + (rect.width() - side) / 2.0
    oy = rect.y() + (rect.height() - side) / 2.0
    xf = QTransform(scale, 0, 0, scale, ox, oy)
    width = float(stroke) if stroke else max(1.0, side * 0.083)

    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    for part in spec:
        kind = part[0]
        filled = kind in ("F", "D", "RF")
        if kind in ("P", "F"):
            path = _parse_path(part[1])
        elif kind in ("C", "D"):
            path = QPainterPath()
            path.addEllipse(QPointF(part[1], part[2]), part[3], part[3])
        elif kind in ("R", "RF"):
            path = QPainterPath()
            path.addRoundedRect(QRectF(part[1], part[2], part[3], part[4]), part[5], part[5])
        elif kind == "A":
            box = QRectF(part[1], part[2], part[3], part[4])
            path = QPainterPath()
            path.arcMoveTo(box, part[5])
            path.arcTo(box, part[5], part[6])
        elif kind == "G":
            path = _gear_path(*part[1:6])
        elif kind == "V":
            inset = side * 0.28
            box = QRectF(ox + inset, oy + inset * 0.8, side - inset * 2, side - inset * 1.6)
            paint_chevron(painter, box, part[1], QColor(color), width)
            continue
        else:
            continue
        mapped = xf.map(path)
        if filled:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
        else:
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(mapped)


def token_color(token: str) -> QColor:
    """按 token 取当前主题色；配错 token 退一个中性灰，不抛（同 arrow_marks._color）。"""
    try:
        return QColor(T.token(token))
    except (KeyError, AttributeError):
        return QColor("#8b94a6")


def _ratio(widget: QWidget | None = None) -> float:
    if widget is not None:
        try:
            return max(1.0, float(widget.devicePixelRatioF()))
        except (AttributeError, RuntimeError):
            pass
    app = QGuiApplication.instance()
    try:
        return max(1.0, float(app.devicePixelRatio())) if app is not None else 1.0
    except AttributeError:
        return 1.0


def icon_pixmap(name: str, *, size: int = 0, token: str = "text.secondary",
                color: QColor | None = None, ratio: float | None = None) -> QPixmap:
    """一枚图标位图。`size` 留 0 = 跟着字号走（`T.icon_px(16)`，1.0 档 24）。"""
    side = max(8, int(size or T.icon_px(16)))
    r = float(ratio or _ratio())
    pm = QPixmap(int(round(side * r)), int(round(side * r)))
    pm.setDevicePixelRatio(r)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    try:
        paint_icon(painter, QRectF(0, 0, side, side), name,
                   QColor(color) if color is not None else token_color(token))
    finally:
        painter.end()
    return pm


def line_icon(name: str, *, size: int = 0, token: str = "text.secondary",
              disabled_token: str = "text.faint") -> QIcon:
    """给按钮配的图标：常态一枚、置灰一枚（置灰时 Qt 自动换那一枚）。"""
    icon = QIcon()
    icon.addPixmap(icon_pixmap(name, size=size, token=token), QIcon.Mode.Normal)
    icon.addPixmap(icon_pixmap(name, size=size, token=disabled_token), QIcon.Mode.Disabled)
    return icon


class _IconRefresher(QObject):
    """风格一变（换主题 / 换字号）就给挂了图标的按钮重画一枚。全模块共用一个。"""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            spec = getattr(obj, "_line_icon_spec", None)
            if spec is not None:
                name, token, size = spec
                # 颜色、边长、像素比都没变就不重画（2026-10-04）：侧栏展开 / 收起一次，QSS 换字号的
                # 那一下给 11 颗导航键各发一遍，原先每次都重建两枚位图（实测一来一回 36 次、7.4 ms）
                built = _icon_build_key(token, size)
                if built != getattr(obj, "_line_icon_built", None):
                    obj.setIcon(line_icon(name, size=size, token=token))
                    obj._line_icon_built = built          # noqa: SLF001
        return False


def _icon_build_key(token: str, size: int) -> tuple:
    """一枚图标长什么样只看这几样：常态与置灰两种颜色、边长（0 = 跟字号走）、屏幕像素比。
    颜色每次现取（换主题跟着变），所以这把钥匙本身就跟着主题走。"""
    return (token_color(token).rgba(), token_color("text.faint").rgba(),
            int(size or T.icon_px(16)), _ratio())


_REFRESHER: _IconRefresher | None = None


def bind_icon(button, name: str, *, token: str = "text.secondary", size: int = 0) -> None:
    """给按钮挂一枚图标，并在换主题 / 换字号时自动重画（颜色跟着主题走）。"""
    global _REFRESHER
    button._line_icon_spec = (name, token, size)       # noqa: SLF001
    button.setIcon(line_icon(name, size=size, token=token))
    button._line_icon_built = _icon_build_key(token, size)   # noqa: SLF001
    side = int(size or T.icon_px(16))
    button.setIconSize(QSize(side, side))
    if _REFRESHER is None:
        _REFRESHER = _IconRefresher()
    button.installEventFilter(_REFRESHER)


def _in_title_band(widget: QWidget) -> bool:
    """这颗键此刻摆在自绘标题栏（外壳灰那一条，objectName `titleBar`）里没有。

    每次画的时候现问（借来借去的控件会换爹：眼睛的小窗、单独窗口）。几层父控件而已，不缓存。"""
    w = widget.parentWidget()
    while w is not None:
        if w.objectName() == "titleBar":
            return True
        if w.isWindow():
            return False
        w = w.parentWidget()
    return False


class IconButton(QPushButton):
    """只有图标的扁平按钮（得到的工具栏那种）：悬停一块浅灰圆角底、图标提一档颜色。

    **名字在 tooltip 与 accessibleName 里，两处是同一个名字**——按钮上不写字，读屏与悬停都说得出
    它叫什么，**不接「：一句说明」**（2026-09-28 铁律 12，`ui/widgets/tips.name_tip`）。
    可以设成可勾选（`setCheckable(True)`），勾上时底色换成浅强调色、图标用强调色
    （网格 / 列表那一对切换键就是这么用的）。颜色全在画的时候现取，换主题不用重建。

    `label`（2026-09-26 文字键换图标键时加的）：这颗键**原来写的那两三个字**，就是它的名字。
    给了 `label` 时第二个参数不再用（2026-09-28 起它原先装的「一句说明」一律不上屏）；
    没给 `label` 时第二个参数就是名字（老调用方传的本来就是名字）。

    摆在自绘标题栏里时（外壳灰的底上）悬停与按下换成那条灰上看得见的两档
    （`bg.navHover` / `bg.captionPress`，同页签排与三颗窗口键）：`bg.hover` 在外壳灰上几乎看不出来。
    """

    def __init__(self, name: str, tooltip: str = "", parent: QWidget | None = None, *,
                 size: int = 0, icon_size: int = 0, label: str = "") -> None:
        super().__init__(parent)
        self._name = name
        self._icon_side = int(icon_size or T.icon_px(16))
        side = int(size or T.icon_px(24))
        self._side = side
        self.setFixedSize(side, side)
        self.setFlat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("iconButton")
        name_tip(self, label or tooltip)
        self._dot = False

    def set_dot(self, on: bool) -> None:
        """右上角挂不挂一个小红点（2026-12-09 订单助手：这一单有事要办而 AI 栏没打开）。画出来的界面元素，不是字。"""
        on = bool(on)
        if on != self._dot:
            self._dot = on
            self.update()

    def set_icon_name(self, name: str) -> None:
        self._name = name
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        """就是那个固定的方块。QPushButton 缺省按「字 + QSS 内边距」算（一枚 28 的键报 62 宽），
        「按钮没被压窄」那类用例拿 sizeHint 当基准，图标键会被误判成裁掉了一半。"""
        return QSize(self._side, self._side)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def paintEvent(self, event) -> None:  # noqa: N802, ARG002
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            radius = float(T.px(8))
            if self.isChecked():
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("accent.soft"))
                painter.drawRoundedRect(r, radius, radius)
            elif self.isEnabled() and (self.underMouse() or self.isDown()):
                if _in_title_band(self):
                    fill = "bg.captionPress" if self.isDown() else "bg.navHover"
                else:
                    fill = "bg.active" if self.isDown() else "bg.hover"
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color(fill))
                painter.drawRoundedRect(r, radius, radius)
            if not self.isEnabled():
                token = "text.faint"
            elif self.isChecked():
                token = "accent.primary"
            elif self.underMouse():
                token = "text.primary"
            else:
                token = "text.secondary"
            s = float(self._icon_side)
            box = QRectF((self.width() - s) / 2.0, (self.height() - s) / 2.0, s, s)
            # 按下去图标往下挪一格、底不动（2026-09-26「按键会往里凹」，口径在 press_feedback）
            painter.save()
            painter.translate(0, press_offset(self))
            paint_icon(painter, box, self._name, token_color(token))
            painter.restore()
            if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
                pen = QPen(token_color("accent.primary"))
                pen.setWidthF(1.0)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(r, radius, radius)
            if getattr(self, "_dot", False):
                d = float(max(T.px(7), 6))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(token_color("state.error"))
                painter.drawEllipse(QRectF(self.width() - d - 2.0, 2.0, d, d))
        finally:
            painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()                       # 画出来的东西，悬停要自己重画
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)
