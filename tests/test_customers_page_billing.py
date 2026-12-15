# -*- coding: utf-8 -*-
"""客户页的营业执照与开票申请（明言大脑手机版服务器契约 v0.31）。

锁的事：
- 编辑区：开票信息三格回填、保存只发改了的那一格；新建页没有营业执照那一组、也没有「出开票申请」；
- 传执照：选了文件才传，传完摆那一行数据、换成「换一张」；开票信息三格有空的接着读一遍，核对窗勾上的才填进框里
  （还没保存，是没保存的改动）；手里那份客户的改动时间跟着换（自己这一下不算「别处改过」）；
- 删执照：问一句，答「取消」不发请求；
- 打开：下到本机交给 `open_path`；没打开说那一句；
- 出开票申请：有没保存的改动先不出；取预检 → 明细 → 出 Excel → 存到人选的路径 → 打开；出 Excel 的 400 原句照说；
- 两扇窗：核对窗缺省不勾校验位对不上的信用代码、一样的不给勾；明细窗认不出的格说是哪一格、窗不关。
全程假服务器，不联网。
"""

from __future__ import annotations

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import brain_tasks  # noqa: E402
from activity import customers_activity as ca  # noqa: E402
from bll.brain import invoice_form as IF  # noqa: E402
from bll.brain.errors import BrainError  # noqa: E402
from bll.brain.models import Customer  # noqa: E402
from tests import probes_brain as pb  # noqa: E402
from tests.test_customers_page_offscreen import FakeBrain, _enter, _open, _page  # noqa: E402
from ui.widgets.brain.invoice_dialogs import InvoiceRequestDialog, LicenseReadDialog  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])
LICENSE = {"file_name": "执照.jpg", "content_type": "image/jpeg", "size_bytes": 10,
           "uploaded_at": "2026-11-18 09:00:00", "uploaded_by": "sales01"}


@pytest.fixture(autouse=True)
def _settle_threads():
    yield
    brain_tasks.wait_all(3000)
    _app.processEvents()


@pytest.fixture(autouse=True)
def _no_slot_errors(monkeypatch):
    caught = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: caught.append(exc))
    yield caught
    brain_tasks.wait_all(3000)
    _app.processEvents()
    assert not caught, "槽里抛了异常：" + "; ".join(f"{t.__name__}: {v}" for t, v, _tb in caught)


def _spin(cond, timeout_s: float = 5.0) -> bool:
    end = time.time() + timeout_s
    while time.time() < end:
        _app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


class BillingBrain(FakeBrain):
    """再加营业执照与开票申请那几个方法。"""

    def __init__(self) -> None:
        super().__init__()
        self.customers[1].update({"invoice_title": "山东冠鲁门窗有限公司", "invoice_address": None,
                                  "invoice_phone": "0531-1", "tax_no": None, "license": None})
        self.read_result = {"fields": {"invoice_title": "山东冠鲁门窗有限公司", "tax_no": "91350100M000100Y44",
                                       "invoice_address": "济南市某路 1 号"},
                            "tax_no_check": "bad", "source": "image", "warnings": ["统一社会信用代码的校验位对不上"]}
        self.xlsx_error = None

    def upload_license(self, cid, path):
        self._rec("upload_license", cid, str(path))
        self.customers[cid].update(license=dict(LICENSE), updated_at="2026-11-18 09:00:01")
        return Customer.from_api(self.customers[cid])

    def delete_license(self, cid):
        self._rec("delete_license", cid)
        self.customers[cid].update(license=None, updated_at="2026-11-18 09:00:02")
        return Customer.from_api(self.customers[cid])

    def read_license(self, cid):
        self._rec("read_license", cid)
        return dict(self.read_result)

    def download_license(self, cid, username="", *, file_name="", cancel=None, progress=None):
        self._rec("download_license", cid, file_name)
        return f"C:/cache/license_{cid}.jpg"

    def invoice_request_draft(self, cid):
        self._rec("invoice_request_draft", cid)
        return {"customer_id": cid, "customer_name": "山东冠鲁", "buyer": {"title": "山东冠鲁门窗有限公司"},
                "missing": ["纳税人识别号"], "warnings": [], "applicant": "测试", "date": "2026.11.18",
                "tax_rate_default": 0.13, "units": ["平方米"], "max_items": 20}

    def invoice_request_xlsx(self, cid, body):
        self._rec("invoice_request_xlsx", cid, body)
        if self.xlsx_error is not None:
            raise self.xlsx_error
        return b"PK\x03\x04", "261118山东冠鲁门窗有限公司开票申请.xlsx"


def _opened(fake):
    page = _page(fake)
    _enter(page)
    _open(page, 1)
    return page


def test_开票三格回填_保存只发改了的() -> None:
    fake = BillingBrain()
    page = _opened(fake)
    ed = page.editor()
    assert ed._edits["invoice_title"].text() == "山东冠鲁门窗有限公司"            # noqa: SLF001
    assert ed._license_group.isVisibleTo(ed) and ed._invoice_btn.isVisibleTo(ed)  # noqa: SLF001
    assert ed._license_line.text() == IF.LICENSE_NONE                          # noqa: SLF001
    assert ed._license_btns["upload"].text() == IF.LICENSE_UPLOAD                # noqa: SLF001
    assert not ed._license_btns["read"].isVisibleTo(ed)                          # noqa: SLF001
    ed._edits["invoice_address"].setText("济南市某路 1 号")                      # noqa: SLF001
    page.save()
    assert pb.wait_idle(page, 5000)
    assert fake.called("update_customer")[-1][2] == {"invoice_address": "济南市某路 1 号"}


def test_新建页没有营业执照一组() -> None:
    page = _page(BillingBrain())
    _enter(page)
    page.new_customer()
    ed = page.editor()
    assert not ed._license_group.isVisibleTo(ed) and not ed._invoice_btn.isVisibleTo(ed)  # noqa: SLF001


def test_传执照_接着读_勾上的才填进框里_改动时间跟着换() -> None:
    fake = BillingBrain()
    page = _opened(fake)
    seen = {}
    page.pick_license_file = lambda: "C:/相册/执照.jpg"

    def ask(result, current):
        seen["current"] = current
        dlg = LicenseReadDialog(None, result, current)
        seen["checked"] = {k: b.isChecked() for k, b in dlg._boxes.items()}   # noqa: SLF001
        return dlg.chosen()

    page.ask_license_fields = ask
    page.upload_license()
    assert _spin(lambda: fake.called("read_license") and pb.wait_idle(page, 50))
    assert pb.wait_idle(page, 5000)
    assert fake.called("upload_license") == [("upload_license", 1, "C:/相册/执照.jpg")]
    ed = page.editor()
    assert ed._license_btns["upload"].text() == IF.LICENSE_REPLACE                 # noqa: SLF001
    assert "执照.jpg" in ed._license_line.text()                                  # noqa: SLF001
    assert page._original.updated_at == "2026-11-18 09:00:01"                     # noqa: SLF001
    # 校验位对不上的信用代码缺省不勾；名称和表单一样，不勾
    assert seen["checked"] == {"invoice_title": False, "tax_no": False, "invoice_address": True}
    assert ed._edits["invoice_address"].text() == "济南市某路 1 号"               # noqa: SLF001
    assert ed._edits["tax_no"].text() == ""                                       # noqa: SLF001
    assert page._is_dirty(), "填进框里还没保存"                                   # noqa: SLF001
    assert pb.detail_state(page).message() == ca.LICENSE_FILLED


def test_没选文件不传_删执照答取消不发请求() -> None:
    fake = BillingBrain()
    fake.customers[1]["license"] = dict(LICENSE)
    page = _opened(fake)
    page.pick_license_file = lambda: ""
    page.upload_license()
    assert not fake.called("upload_license")
    page.confirm_answers = {"license_delete": False}
    page.delete_license()
    assert not fake.called("delete_license")
    assert page.last_confirm[0] == "license_delete"
    page.confirm_answers = {"license_delete": True}
    page.delete_license()
    assert pb.wait_idle(page, 5000)
    assert fake.called("delete_license")
    assert page.editor().license_meta() is None
    assert pb.detail_state(page).message() == ca.LICENSE_DELETED


def test_打开执照交给系统程序() -> None:
    fake = BillingBrain()
    fake.customers[1]["license"] = dict(LICENSE)
    page = _opened(fake)
    opened = []
    page.open_path = lambda p: (opened.append(str(p)) or False, "打不开这个文件")
    page.open_license()
    assert pb.wait_idle(page, 5000) and _spin(lambda: opened)
    assert fake.called("download_license") == [("download_license", 1, "执照.jpg")]
    assert pb.detail_state(page).message() == "打不开这个文件"


def test_出开票申请_有改动先不出_存到人选的地方(tmp_path) -> None:
    fake = BillingBrain()
    page = _opened(fake)
    page.editor()._edits["invoice_phone"].setText("0531-2")                       # noqa: SLF001
    page.invoice_request()
    assert not fake.called("invoice_request_draft")
    assert "改动还没保存" in pb.detail_state(page).message()
    page.editor()._edits["invoice_phone"].setText("0531-1")                       # noqa: SLF001
    body = {"project_name": None, "remark": None, "items": [], "processing_fee_yuan": None}
    page.ask_invoice_body = lambda draft: body if draft["missing"] == ["纳税人识别号"] else None
    target = tmp_path / "申请.xlsx"
    names, opened = [], []
    page.ask_save_path = lambda name: (names.append(name), str(target))[1]
    page.open_path = lambda p: (opened.append(str(p)), (True, ""))[1]
    page.invoice_request()
    assert _spin(lambda: opened)
    assert fake.called("invoice_request_xlsx") == [("invoice_request_xlsx", 1, body)]
    assert names == ["261118山东冠鲁门窗有限公司开票申请.xlsx"]
    assert target.read_bytes() == b"PK\x03\x04"
    assert pb.detail_state(page).message() == f"已存为：{target}"
    fake.xlsx_error = BrainError("invalid", "第 1 行的数量须为数字", status=400)
    page.invoice_request()
    assert _spin(lambda: len(fake.called("invoice_request_xlsx")) == 2 and pb.wait_idle(page, 50))
    assert pb.wait_idle(page, 5000)
    msg = pb.detail_state(page).message()
    assert msg.startswith(ca.INVOICE_FAILED) and "第 1 行的数量须为数字" in msg


def test_明细窗_认不出的格说是哪一格_一行不填也能出() -> None:
    draft = {"customer_name": "甲", "buyer": {"title": "甲", "tax_no": None}, "missing": ["纳税人识别号"],
             "tax_rate_default": 0.13, "max_items": 2, "applicant": "测试", "date": "2026.11.18"}
    dlg = InvoiceRequestDialog(None, draft)
    dlg.make()
    assert dlg.body() == {"project_name": None, "remark": None, "items": [], "processing_fee_yuan": None}
    dlg = InvoiceRequestDialog(None, draft)
    dlg.set_cell(0, "name", "钢化玻璃")
    dlg.set_cell(0, "qty", "两百")
    dlg.make()
    assert dlg.body() is None and dlg._error.text() == "第 1 行的数量不是数字"            # noqa: SLF001
    dlg.set_cell(0, "qty", "1,233.5")
    dlg.set_cell(0, "tax_rate", "9%")
    dlg._project.setText("某项目")                                                # noqa: SLF001
    dlg._fee.setText("400")                                                       # noqa: SLF001
    dlg.make()
    assert dlg.body()["items"][0]["qty"] == 1233.5 and dlg.body()["items"][0]["tax_rate"] == 0.09
    assert dlg.body()["processing_fee_yuan"] == 400 and dlg.body()["project_name"] == "某项目"
    assert dlg.add_row() == 1 and dlg.add_row() == -1, "到上限不再加"


@every_row("raw,want", [("13", 0.13), ("13%", 0.13), ("0.13", 0.13), ("", None), ("0", 0.0)])
def test_税率认法(raw, want) -> None:
    assert IF.parse_tax_rate(raw) == want


@every_row("raw", ["abc", "-1", "100", "1e999"])
def test_税率认不出(raw) -> None:
    with pytest.raises(ValueError):
        IF.parse_tax_rate(raw)


def test_执照那一行与百分数() -> None:
    assert IF.license_meta_line(LICENSE) == "执照.jpg · 2026-11-18 09:00 · sales01"
    assert IF.license_meta_line(None) == IF.LICENSE_NONE
    assert IF.percent_text(0.13) == "13" and IF.percent_text(0.065) == "6.5" and IF.percent_text("x") == ""
