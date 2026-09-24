"""画出来的箭头（侧栏提示 + 返回键），以及「什么格式都能核对」（2026-09-23 用户三条）。

用户原话：「现在会话框的会话管理栏太隐蔽了，藏在左边完全没有图标提示，来一个经典的
左侧边栏小箭头做提示。以及很多界面根本没有返回上一步的箭头，只能用返回键，这样太不方便。
最后要说核对功能，现在需要能核对所有格式的文件，以及所有的文件类型（不管是图纸、聊天记录
还是一个 json 文件等等等等）都要能核对。」

锁四件事：
1. 箭头是**画**出来的，不是打一个「←」——后者会当场踩红 `test_plain_text_ui`
   （U+2190–U+21FF 在那条护栏里），而 2026-09-15 用户拍板「界面元素放行」；
2. 侧栏那个箭头**跟着侧栏状态换方向**，且它本身就是开关（原先那条 10px 带子什么都不画）；
3. 返回键带箭头，且能不能点跟着历史走（2026-09-24 起返回键在内容区顶上那条细栏上）；
4. 两份聊天记录 / 两份 JSON 放进两个框，**真的比出差异**——在此之前这两种文件
   读是读了，却一条发现都出不来。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.check.from_files import describe_boxes, read_box, run_box_check  # noqa: E402
from ui.widgets.arrow_marks import EdgeArrowTab, arrow_icon, arrow_pixmap  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 铁律 5 扫的那两段：箭头与几何图形。这个模块里一个都不许当文字用。
_BANNED = tuple(range(0x2190, 0x2200)) + tuple(range(0x25A0, 0x2600))


def _ink(pixmap) -> int:
    """位图上真正画了东西的像素数（alpha > 0）。"""
    image = pixmap.toImage()
    return sum(1 for y in range(image.height()) for x in range(image.width())
               if image.pixelColor(x, y).alpha() > 0)


# ---------------------------------------------------------------- 箭头是画出来的

def test_the_arrow_is_painted_not_a_character():
    """画出来的才行：`setText("←")` 会被 test_plain_text_ui 当场判红。"""
    pm = arrow_pixmap("left")
    assert not pm.isNull()
    assert _ink(pm) > 0, "箭头一个像素都没画出来"

    src = (ROOT / "ui" / "widgets" / "arrow_marks.py").read_text(encoding="utf-8")
    assert not [ch for ch in src if ord(ch) in _BANNED], "这个模块里不许出现箭头字符"


def test_the_four_directions_really_differ():
    """四个方向画出来不一样——都一样的话「展开 / 收起」就成了同一个提示。"""
    shapes = {d: _ink(arrow_pixmap(d)) for d in ("left", "right", "up", "down")}
    assert all(v > 0 for v in shapes.values())
    left = arrow_pixmap("left").toImage()
    right = arrow_pixmap("right").toImage()
    assert left != right


def test_a_bad_direction_still_draws_something():
    """方向名写错不该画出一片空白（宁可给个缺省箭头，也不给一个看不见的按钮）。"""
    assert _ink(arrow_pixmap("斜着")) > 0


def test_the_icon_takes_the_theme_colour_each_time():
    """图标**每次现画**：换主题只重抛光 QSS，缓存下来的位图不会跟着变色。"""
    assert not arrow_icon("left").isNull()
    assert not arrow_icon("left", token="text.faint").isNull()


# ---------------------------------------------------------------- 侧栏那个箭头

def test_the_edge_tab_is_visible_and_clickable():
    tab = EdgeArrowTab()
    clicked: list[int] = []
    tab.toggled_by_click.connect(lambda: clicked.append(1))

    tab.click()

    assert clicked == [1], "这条边上的东西本身就该是开关"
    assert tab.width() >= 8
    assert not [ch for ch in tab.toolTip() if ord(ch) in _BANNED]


def test_the_edge_arrow_follows_the_sidebar(tmp_path):
    """侧栏开着指「收起」、收着指「展开」——指反了比不指还糟。

    **这里不 `page.show()`**：页面本来就是摆进壳层 splitter 里的，没有哪条产品路径
    会把它当顶层窗口 show，离屏用例也不该这么干；判「开着没有」一律用 `isHidden()`
    （同 `test_chat_ui_offscreen` 里记的那条：页面没 show 时 `isVisible()` 恒 False）。

    **顺带记一条查错记录，别再顺着它查一遍**：2026-09-23 写这条用例时先写成了
    `page.show()`，随后撞见 `test_chat_ui_offscreen::test_chat_mock_roundtrip` 炸
    Windows access violation（崩在 ChatTurnWorker 线程的 yaml 解析上，看着与对话无关）。
    **那不是 show 引起的**——去掉 show 之后三次里仍炸了两次，而把这份用例整个拿掉、
    只跑其余七份也炸（三次里一次）。结论：**这是本仓既有的、跟「一个进程里建了多少页」
    相关的偶发崩溃**，与本笔无关；单独跑这一份、或两三份小组合都从没复现过。
    """
    from activity.chat_activity import ChatActivity
    from bll.store import db

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()

    page._sidebar.hide()                     # noqa: SLF001
    page._place_sessions_btn()               # noqa: SLF001
    assert page._edge.direction() == "right"  # noqa: SLF001

    page._toggle_sidebar()                   # noqa: SLF001
    assert not page._sidebar.isHidden()      # noqa: SLF001
    assert page._edge.direction() == "left"  # noqa: SLF001

    # 鼠标走开、侧栏自动收回去之后，箭头要跟着指回「展开」
    page._sidebar.hide()                     # noqa: SLF001
    page._collapse_after_hover()             # noqa: SLF001
    assert page._edge.direction() == "right"  # noqa: SLF001


# ---------------------------------------------------------------- 返回键的箭头
#
# 2026-09-24 明言大脑电脑版改版：顶部阶段条（ui/widgets/stage_bar.py）退休，返回键搬到内容区顶上
# 那条细栏（ui/widgets/content_header.py 的 `ContentHeader._back_btn`）。下面三条原样搬过去，
# 换主题重画的那道闸门也跟着搬了（`ContentHeader.changeEvent`）。

def test_the_back_button_has_an_arrow_and_still_says_返回():
    from ui.widgets.content_header import ContentHeader

    head = ContentHeader()
    btn = head._back_btn                     # noqa: SLF001

    assert btn.text() == "返回"               # 字还在，箭头是加的不是换的
    assert not btn.icon().isNull(), "返回键上没有箭头"
    assert not [ch for ch in btn.text() + btn.toolTip() if ord(ch) in _BANNED]


def test_the_back_arrow_is_repainted_when_the_theme_changes():
    """换主题 / 换字号之后箭头要重画（2026-09-23 放行前审第二条与我这批相关的）。

    `arrow_marks` 那边为颜色特地写了「每次现画、不缓存」，而当年的阶段条**只在建按钮和
    `set_back_enabled` 时调过它**——设置页换主题走 `reload_app_styles`（重设 app 样式表
    + `refresh_style_tree`），那两步只重抛光 QSS，按钮上那枚**位图**不跟着变，
    于是浅色主题里留着一枚深色主题的浅灰箭头，看不见。内容区顶栏接手后同一个坑照样在，
    所以这条锁的是 `ContentHeader`。
    """
    from bll.widgets import theme
    from ui.styles.loader import apply_app_styles, reload_app_styles
    from ui.widgets.content_header import ContentHeader

    apply_app_styles(_app)
    original = theme.current_mode()
    head = ContentHeader()
    head.set_back_enabled(True)
    before = head._back_btn.icon().pixmap(16, 16).toImage()   # noqa: SLF001
    try:
        # 切到**另一套**（2026-09-24 起缺省是浅色，写死「切到浅色」就等于没切）
        theme.set_mode("dark" if original == "light" else "light")
        reload_app_styles(_app)
        after = head._back_btn.icon().pixmap(16, 16).toImage()  # noqa: SLF001
        assert before != after, "换了主题箭头还是原来那一枚，换过去的主题上就看不见了"
    finally:
        # 主题与 app 样式表**一起**还回原样：只还模式不重载样式表的话，后面的用例拿到的是
        # 另一套主题的样式表配这一套的 token
        theme.set_mode(original)
        reload_app_styles(_app)


def test_the_back_arrow_greys_out_with_the_button():
    from ui.widgets.content_header import ContentHeader

    head = ContentHeader()
    head.set_back_enabled(False)
    off = head._back_btn.icon().pixmap(16, 16).toImage()   # noqa: SLF001
    head.set_back_enabled(True)
    on = head._back_btn.icon().pixmap(16, 16).toImage()    # noqa: SLF001

    assert head._back_btn.isEnabled()                      # noqa: SLF001
    assert off != on, "能点与不能点画的是同一枚箭头，等于没告诉人现在能不能回去"


# ---------------------------------------------------------------- 什么格式都能核对

def _boxes(a_paths, b_paths):
    a = read_box([str(p) for p in a_paths], label="核对框 1")
    b = read_box([str(p) for p in b_paths], label="核对框 2")
    return a, b, run_box_check([a, b])


def _messages(report) -> str:
    return "\n".join(f.message for f in report.findings)


def test_two_chat_logs_really_get_compared(tmp_path):
    """用户点名的「聊天记录」：在此之前读是读了，一条发现都出不来。"""
    left = tmp_path / "聊天记录-范本.txt"
    right = tmp_path / "聊天记录-回传.txt"
    left.write_text("张三：改成精磨四边\n李四：好的\n张三：交期 9 月 30 日\n", encoding="utf-8")
    right.write_text("张三：改成精磨四边\n李四：好的\n张三：交期 10 月 8 日\n王五：加两片\n",
                     encoding="utf-8")

    a, b, report = _boxes([left], [right])
    said = _messages(report)

    assert "box-text-diff" in {f.rule_id for f in report.findings}
    assert "9 月 30 日" in said and "10 月 8 日" in said
    assert "box-text-diff" in report.checked_rules
    # 「比的是」那一行要认得出它们（原先写「都没读出可核对的内容」，与发现自相矛盾）
    assert "文本文件" in describe_boxes([a, b])


def test_the_differences_collapse_instead_of_flooding(tmp_path):
    """聊天记录每行带时间戳，两份之间动辄几百行不同——逐条列出来报告就废了。"""
    left = tmp_path / "a.log"
    right = tmp_path / "b.log"
    left.write_text("\n".join(f"10:{i:02d} 张三：第 {i} 句" for i in range(60)), encoding="utf-8")
    right.write_text("\n".join(f"11:{i:02d} 李四：第 {i} 句" for i in range(60)), encoding="utf-8")

    _a, _b, report = _boxes([left], [right])
    text_findings = [f for f in report.findings if f.rule_id == "box-text-diff"]

    assert len(text_findings) == 2, "一边一条，不许按行刷屏"
    assert "60 行" in _messages(report)


def test_json_is_compared_field_by_field_not_line_by_line(tmp_path):
    """JSON 走「字段 | 值」那张表：格式化换一下不该满篇飘红，真变了的那个键要点名。"""
    base = {"客户": "山东冠鲁", "片数": 194, "含税": True,
            "明细": [{"编号": "BL-503", "宽": 1773.5}]}
    other = {"客户": "山东冠鲁", "片数": 198, "含税": True,
             "明细": [{"编号": "BL-503", "宽": 1773.5}], "交期": "2026-10-08"}
    left = tmp_path / "订单-范本.json"
    right = tmp_path / "订单-回传.json"
    left.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
    right.write_text(json.dumps(other, ensure_ascii=False, indent=1), encoding="utf-8")

    _a, _b, report = _boxes([left], [right])
    said = _messages(report)
    ids = {f.rule_id for f in report.findings}

    assert "片数" in said and "194" in said and "198" in said
    assert "交期" in said
    assert "box-text-diff" not in ids, "JSON 不该再逐行比一遍"
    assert "已经按字段逐项比过" in said


def test_json_null_is_not_the_same_as_an_empty_string(tmp_path):
    """`null` 与 `""` 是两个值，都渲染成空串就会把一处真差异说成「两边一样」。"""
    left = tmp_path / "a.json"
    right = tmp_path / "b.json"
    left.write_text(json.dumps({"备注": None}, ensure_ascii=False), encoding="utf-8")
    right.write_text(json.dumps({"备注": ""}, ensure_ascii=False), encoding="utf-8")

    _a, _b, report = _boxes([left], [right])

    assert any(f.rule_id == "table-value-diff" for f in report.findings)


def test_one_sided_text_says_so_instead_of_passing_quietly(tmp_path):
    """静默跳过 = 「跑完没报问题」，而它一项都没比（本仓反复记的那族假话）。"""
    left = tmp_path / "只有这边.txt"
    left.write_text("一行字\n", encoding="utf-8")

    _a, _b, report = _boxes([left], [])

    assert "没得比" in _messages(report)
    assert "box-text-diff" not in report.checked_rules, "一趟都没比过，不许报进 checked"


def test_a_bom_does_not_make_every_line_mismatch(tmp_path):
    """记事本另存的 UTF-8 带 BOM：按 utf-8 读会给第一行留个看不见的字符。"""
    left = tmp_path / "a.txt"
    right = tmp_path / "b.txt"
    left.write_text("第一行\n第二行\n", encoding="utf-8")
    right.write_text("第一行\n第二行\n", encoding="utf-8-sig")

    _a, _b, report = _boxes([left], [right])

    assert not [f for f in report.findings if f.rule_id == "box-text-diff"]


def test_a_truncated_text_file_never_passes_quietly(tmp_path):
    """**到上限就截断，而报告照写「都对」** —— 2026-09-23 放行前审逮到的 blocker。

    复现：两份各 20001 行、只有最后一行不同（合计 622384.45 对 999999.99，是钱），
    `max_lines` 缺省 20000，于是差的那一行从头到尾没进过比对，屏幕上却是一张
    「这一次没有要核实的」的干净报告。这是本仓反复记的那一族里最糟的一种：
    前两次（2026-09-15 CheckTally、2026-09-17 compare_boxes.checked）是
    「没得比却说跑完没问题」，这次是**比了一半说全对**。

    `_doc_lines` 的 docstring 当时就写着「调用方负责说出来」，而调用方一个字都没说
    ——**写在文档里的义务不等于做到了**，所以这条用例钉的是「真说出来了」。
    """
    from bll.check.cross_box import _text_params

    cap = int(_text_params({})["max_lines"])
    head = [f"10:{i:05d} 张三：第 {i} 句" for i in range(cap)]
    left = tmp_path / "群聊-范本.txt"
    right = tmp_path / "群聊-回传.txt"
    left.write_text("\n".join([*head, "合计 622384.45"]), encoding="utf-8")
    right.write_text("\n".join([*head, "合计 999999.99"]), encoding="utf-8")

    _a, _b, report = _boxes([left], [right])
    said = _messages(report)

    assert "只比了前" in said and str(cap) in said
    assert "没有参与比对" in said
    assert f"一共 {cap + 1} 行" in said, "要把「一共多少行」摆出来，人才知道漏了多少"
    # 计数那一行也得带上，否则「比了 20000 行，都对」旁边一个字都没有
    tally = next(t for t in report.tallies if t.rule_id == "box-text-diff")
    assert "只比了前" in tally.note
    # 给用户看的话里不许有 markdown 星号（铁律 5，会原样印进报告）
    assert "**" not in said


def test_the_text_rule_has_a_chinese_name_and_a_code_level_default():
    """新规则的缺省不许只写在 YAML 里——升级上来的机器读不到新增段（那个坑的第 N 次）。"""
    from bll.check.cross_box import RULE_IDS, _text_params
    from bll.check.rules import rule_desc, rule_title

    assert "box-text-diff" in RULE_IDS
    assert rule_title("box-text-diff") != "box-text-diff"
    assert rule_desc("box-text-diff")
    assert _text_params({})["enabled"] is True        # 配置里没这一段也照样跑
    assert _text_params({"rules": {"box-text-diff": {"enabled": False}}})["enabled"] is False
