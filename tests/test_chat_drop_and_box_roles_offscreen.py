"""拖进对话的文件卡片改主次；解析入库要问挂哪一单；核对框说清谁是范本（2026-09-20 用户三条）。

用户原话：「对话框中如果放进文件，高亮『让 ai 读』按键，其功能就和『只登记档案』一样，
替代了这个按键，『解析入库反而不要高亮』，而且解析入库需要让用户选择入哪个库，
现在完全不知道解析成什么样、到了哪里。核对功能里面，核对框 1 应该是正确的文件，
核对框 2 才是需要核对的文件，这个逻辑要和用户理清楚，可以在框里的描述里简短说一下。」

锁四件事：
1. ~~主次对调~~ 2026-12-13 起卡片上一颗键都没有了（用户：「往AI对话框里面放文件的逻辑要和claude code类似，放进去就默认让ai读了，
   不需要用户去确认，也不需要确认要不要存进哪一个库，后续agent来存就行。」）：放进来就照原先「让 AI 读」那件事做
   （登记、上云、拿 file_id），不解析、不写业务数据、不挂单。
2. ~~解析入库先问挂哪一单~~ 同日随卡片上「解析入库…」一起撤了（那一扇窗删了）；网页版那一扇照旧，所以下面第 3 条的判据
   （`bll/widgets/chat_text.import_said`，两边同一份）照旧钉着。
3. **结果要说去向**——`result.message` 本来就说了「解析成什么、几行」，缺的一直是
   「落到哪一单」；落到了另外一单（这份文件先前挂过别的单）时要点名，不许照「我让它挂哪」说。
   2026-10-23 起合同上的合同号不读，合同也挂到选的那一单；这一单的叫法写订单号，没号写「订单号未提供」。
4. **核对框 1 = 范本、框 2 = 被查**，写在框里；第三个框起不许说成「只跟框 1 比」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from activity.check_activity import box_role_text  # noqa: E402
from bll.widgets.chat_text import import_said  # noqa: E402
from ui.widgets.file_drop import FileDropCard  # noqa: E402

_app = QApplication.instance() or QApplication([])

_XLS = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64


def _xls(tmp_path, name="26.8.13山东冠鲁料单.xls") -> Path:
    p = tmp_path / name
    p.write_bytes(_XLS)
    return p


# ---------------------------------------------------------------- 卡片：放进来就读（2026-12-13）

def test_the_card_has_no_buttons_to_pick_from(tmp_path):
    """让 AI 读 / 解析入库… / 取消 都撤了：要人点的一颗都没有（PDF 选页、核对项那两格是数据，不在这里）。"""
    card = FileDropCard(str(_xls(tmp_path)))
    labels = [b.text() for b in card.findChildren(QPushButton)]
    assert not any(t in ("让 AI 读", "取消") or "解析入库" in t or "只登记档案" in t for t in labels), labels


def test_a_scan_card_shows_only_data(tmp_path):
    """判读那一行只剩数据（格式 · 文件名看着像什么 · 大小），2026-09-28 铁律 12 起不接「不能自动解析入库」那句。"""
    from ui.widgets.file_drop import describe_file

    png = tmp_path / "回传合同.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    FileDropCard(str(png))
    _fmt, _kind, detail = describe_file(png)
    assert "图片" in detail
    assert "只登记档案" not in detail and "点「" not in detail and "不能自动解析" not in detail


def test_a_dropped_file_is_registered_at_once_never_parsed_or_attached(tmp_path, monkeypatch):
    """放进来就登记（不用人点）：不解析、不挂单——进哪一单由明言AI 之后用工具做，或点「新建文件夹放入」。"""
    from activity.chat_activity import ChatActivity
    from bll.sources.importer import ImportResult
    from bll.store import db

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()
    src = str(_xls(tmp_path))
    seen: list = []
    monkeypatch.setattr("bll.sources.importer.import_file",
                        lambda conn, path, **kw: (seen.append((kw.get("parse"), kw.get("order_id")))
                                                  or ImportResult(True, 1, "导了。")))
    page.offer_files([src])
    assert seen == [(False, None)]


# ---------------------------------------------------------------- 结果说去向（`chat_text.import_said`，网页版的解析入库照旧用）

def test_the_card_says_where_the_data_landed(tmp_path):
    """「完全不知道……到了哪里」：结果里必须有落到哪一单。"""
    from bll.sources.importer import ImportResult
    from bll.store import db

    conn = db.connect(str(tmp_path / "c.db"))
    try:
        conn.execute("INSERT INTO orders(order_no, customer) VALUES(?,?)",
                     ("JX260920001", "山东冠鲁"))
        conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES(?,?,?)",
                     ("", "米兰之窗", "一期"))
        conn.commit()
        oid, bare = (int(r["id"]) for r in conn.execute("SELECT id FROM orders ORDER BY id"))
        said = import_said(
            conn, ImportResult(True, 5, "料单.xls：已入库料单，3 张分表共 75 行。",
                               order_id=oid, parsed=True),
            "parse", oid, "挂到当前这一单")

        assert "75 行" in said                    # 解析成了什么
        assert "已归到订单号「JX260920001」名下" in said     # 到了哪里
        assert "合同号" not in said
        # 没有订单号的单（2026-10-23 不再出 LS 临时号）：用客户与项目认，写「订单号未提供」，不摆内部编号
        said = import_said(
            conn, ImportResult(True, 5, "料单.xls：已入库料单，1 张分表共 2 行。",
                               order_id=bare, parsed=True),
            "parse", bare, "挂到当前这一单")
        assert "已归到「米兰之窗 · 一期」这一单（订单号未提供）名下" in said, said
        assert "内部编号" not in said
    finally:
        conn.close()


def test_a_file_landing_elsewhere_is_named_not_glossed_over(tmp_path):
    """落到了另外一单（这份文件先前挂过别的单，照旧挂在那一单）——照「我让它挂哪」说就是报了个假位置。
    2026-10-23 起合同上的合同号不读，「合同按自己的合同号另落一单」那种情形没了，点名的口径照旧。"""
    from bll.sources.importer import ImportResult
    from bll.store import db

    conn = db.connect(str(tmp_path / "c.db"))
    try:
        conn.execute("INSERT INTO orders(order_no, customer) VALUES(?,?)",
                     ("JX260920001", "山东冠鲁"))
        conn.execute("INSERT INTO orders(order_no, customer) VALUES(?,?)",
                     ("JX260920002", "山东冠鲁"))
        conn.commit()
        rows = [dict(r) for r in conn.execute("SELECT id, order_no FROM orders ORDER BY id")]
        asked, landed = int(rows[0]["id"]), int(rows[1]["id"])
        said = import_said(
            conn, ImportResult(True, 5, "合同.xls：已入库合同，价档 3 行。",
                               order_id=landed, parsed=True),
            "parse", asked, "挂到当前这一单")

        assert "JX260920002" in said
        assert "另外的单" in said
    finally:
        conn.close()


def test_let_ai_read_tells_you_the_file_id(tmp_path):
    """登记完要给出编号（结果）。原先还接一句「现在直接问我这份文件的内容就行」，
    2026-09-28 铁律 12 删：结果说完就停，不接下一步。"""
    from bll.sources.importer import ImportResult
    from bll.store import db

    conn = db.connect(str(tmp_path / "c.db"))
    try:
        said = import_said(
            conn, ImportResult(True, 37, "合同.pdf：已登记档案（没有解析内容）。"),
            "register", None, "")

        assert "#37" in said
        assert "问我" not in said and "就行" not in said
    finally:
        conn.close()


def test_a_file_that_did_not_reach_the_cloud_says_so(tmp_path):
    """只存在这台机器上，是「换台机器就看不见」的隐性失败，得说出来。"""
    from bll.sources.importer import ImportResult
    from bll.store import db

    conn = db.connect(str(tmp_path / "c.db"))
    try:
        said = import_said(
            conn, ImportResult(True, 37, "合同.pdf：已登记档案（没有解析内容）。",
                               cloud_note="云存储还没配好"),
            "register", None, "")

        assert "还没上云" in said and "云存储还没配好" in said
        # 2026-09-28 铁律 12：只说状态（没上云 + 原因），不接「原件先别删别搬……」那条嘱咐
        assert "先别删" not in said
    finally:
        conn.close()


def test_parsed_but_not_attached_says_so_without_pointing_anywhere(tmp_path):
    """解析入库了但没挂到任何一单：如实说「还没挂到任何一单」（结果），
    不再接「要挂就到资源页「更多」里……点「归到合同号」图标」那条下一步（铁律 12）。"""
    from bll.sources.importer import ImportResult
    from bll.store import db

    conn = db.connect(str(tmp_path / "c.db"))
    try:
        said = import_said(
            conn, ImportResult(True, 5, "料单.xls：已入库料单，3 张分表共 75 行。", parsed=True),
            "parse", None, "先不挂单")

        assert "75 行" in said and "还没挂到任何一单" in said and "先不挂单" in said
        assert "资源页" not in said and "点「" not in said
    finally:
        conn.close()


# ---------------------------------------------------------------- 核对框角色

def test_box_one_is_the_reference_and_box_two_is_the_one_being_checked():
    assert "范本" in box_role_text(1)
    assert "被查" in box_role_text(2)
    # 第三个框起**不许说成只跟框 1 比**：compare_boxes 是两两都比的。
    # （2026-09-28 铁律 12 之后这句说明可能被核对页收短，所以只钉「不许说假话」这一半）
    assert "只跟框 1" not in box_role_text(3) and "只和框 1" not in box_role_text(3)


def test_the_role_line_shows_up_in_the_check_boxes(tmp_path):
    """角色整句仍由 `role()` 交出（页面给的那句，一个字不少）；2026-09-25 用户拍板备注全砍
    之后，框上不再单独摆一行，改成折进标题——「核对框 1 · 范本」，整句进标题的 tooltip。
    `title()` 仍是框的名字：它是页面里这一框的标识（describe_boxes、按 label 找框）。"""
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    boxes = page._boxes                                              # noqa: SLF001

    assert len(boxes) >= 2
    assert "范本" in boxes[0].role()
    assert "被查" in boxes[1].role()
    assert boxes[0]._title.text() == "核对框 1 · 范本"                # noqa: SLF001
    assert boxes[1]._title.text() == "核对框 2 · 被查"                # noqa: SLF001
    assert boxes[0].title() == "核对框 1" and boxes[1].title() == "核对框 2"
    # （原先还钉着「整句进标题的 tooltip」——2026-09-28 铁律 12 之后那句说明不一定还在悬停里，
    # 由核对页那一组定，这里不再钉）
    # 整句不许再作为单独一行摆在框上
    from PySide6.QtWidgets import QLabel

    for box in boxes[:2]:
        assert not any(w.text() == box.role() for w in box.findChildren(QLabel))


def test_removing_a_box_moves_the_reference_role_along(tmp_path):
    """去掉框 1 之后，剩下的第一个框才是范本——角色跟着编号走，不留在原来那个框上。"""
    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page.add_box(quiet=True)                     # 先加到 3 个，才删得动（至少留 2 个）
    first = page._boxes[0]                       # noqa: SLF001
    page.remove_box(first)

    assert "范本" in page._boxes[0].role()        # noqa: SLF001
    assert "被查" in page._boxes[1].role()        # noqa: SLF001
    assert page._boxes[0]._title.text() == "核对框 1 · 范本"        # noqa: SLF001
    assert page._boxes[1]._title.text() == "核对框 2 · 被查"        # noqa: SLF001


def test_the_format_page_boxes_have_no_role_line():
    """范本 / 被查是核对页的事；格式页那两个框没有这回事，标题就只是名字。"""
    from ui.widgets.check_drop_box import CheckDropBox

    box = CheckDropBox("放文件", single=True)

    assert box.role() == ""
    assert box._title.text() == "放文件" and box.title() == "放文件"   # noqa: SLF001


def test_role_word_is_the_part_before_the_first_colon():
    """标题上摆的是整句里第一个「：」之前那个词；三个角色各一个词，缺了冒号就整句上标题。"""
    from ui.widgets.check_drop_box import CheckDropBox

    assert CheckDropBox.role_word(box_role_text(1)) == "范本"
    assert CheckDropBox.role_word(box_role_text(2)) == "被查"
    assert CheckDropBox.role_word(box_role_text(3)) == "也参与"
    assert CheckDropBox.role_word("") == ""
    box = CheckDropBox("核对框 9")
    box.set_role("只是一个词")
    assert box._title.text() == "核对框 9 · 只是一个词"              # noqa: SLF001
    box.set_role("")
    assert box._title.text() == "核对框 9" and box._title.toolTip() == ""   # noqa: SLF001
