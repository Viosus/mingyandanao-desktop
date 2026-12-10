# -*- coding: utf-8 -*-
"""Word 合同上的本厂 logo 按公司配（2026-11-15，`bll/company_logo.py`）。

用户：「所有锦绣前程的logo图在明之言这边都要扣掉」「后续会有别的公司加入明言大脑」。钉住的口径：
- 随包的模板里没有任何一家的 logo：每一张图片都是那张打着记号的空白占位图；
- 出 Word 合同时，本厂资料配了 `logo` 就换上（按原图比例缩进原来那个框，不拉伸），没配就整个拿掉；
- 本厂资料是别家公司的（同一台电脑先后登录几家）：整份挡掉，logo 跟着没有；
- 下发的本厂资料里 logo 不是 PNG / JPEG 的 base64：整份拒收并说清。
"""

from __future__ import annotations

import base64
import copy
import io
import zipfile
from pathlib import Path

import pytest

from bll import company_logo

ROOT = Path(__file__).resolve().parents[1]
WORD_TEMPLATES = ("大合同.docx", "工程玻璃定作加工合同.docx")


def _png(w: int, h: int) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _pictures(path_or_doc):
    from docx import Document

    doc = Document(str(path_or_doc)) if isinstance(path_or_doc, (str, Path)) else path_or_doc
    return doc, company_logo._picture_drawings(doc.element)


def _image_of(doc, drawing) -> bytes:
    from docx.oxml.ns import qn

    blip = next(drawing.iter(qn("a:blip")))
    return doc.part.related_parts[blip.get(qn("r:embed"))].blob


@pytest.mark.parametrize("name", WORD_TEMPLATES)
def test_shipped_word_templates_carry_only_the_blank_placeholder(name):
    doc, pics = _pictures(ROOT / "templates" / name)
    assert pics, "logo 的位置还在（换成占位图，不是删掉框）"
    for d in pics:
        assert _image_of(doc, d) == company_logo.PLACEHOLDER_PNG
    assert company_logo._marked_drawings(doc.element) == pics
    with zipfile.ZipFile(ROOT / "templates" / name) as z:
        big = [n for n in z.namelist() if n.startswith("word/media/") and not n.endswith(".wmf")
               and z.getinfo(n).file_size > 1000]
    assert big == [], f"模板里不许再有厂家的图：{big}"


@pytest.mark.parametrize("name", WORD_TEMPLATES)
def test_without_a_logo_the_picture_is_removed(name):
    doc, _pics = _pictures(ROOT / "templates" / name)
    assert company_logo.apply(doc, {"name": "某某玻璃有限公司"}) is False
    assert company_logo._picture_drawings(doc.element) == []


@pytest.mark.parametrize("name", WORD_TEMPLATES)
def test_with_a_logo_it_is_placed_and_keeps_its_aspect(name):
    from docx.oxml.ns import qn

    logo = _png(400, 100)
    doc, pics = _pictures(ROOT / "templates" / name)
    box = next(pics[0].iter(qn("wp:extent")))
    box_w, box_h = int(box.get("cx")), int(box.get("cy"))
    prof = {"name": "某某玻璃有限公司", "logo": base64.b64encode(logo).decode()}
    assert company_logo.apply(doc, prof) is True
    pics = company_logo._picture_drawings(doc.element)
    assert len(pics) == 1 and _image_of(doc, pics[0]) == logo
    ext = next(pics[0].iter(qn("wp:extent")))
    cx, cy = int(ext.get("cx")), int(ext.get("cy"))
    assert cx <= box_w and cy <= box_h, "缩进原来那个框里"
    assert abs(cx / cy - 4.0) < 0.01, "按图本身的比例，不拉伸"


def test_a_data_uri_logo_is_accepted_and_junk_is_refused():
    logo = _png(10, 10)
    got, why = company_logo.decode("data:image/png;base64," + base64.b64encode(logo).decode())
    assert got == logo and why == ""
    assert company_logo.decode("不是 base64")[0] is None
    assert company_logo.decode(base64.b64encode(b"GIF89a....").decode())[1] == "解出来不是 PNG 或 JPEG 图片"
    assert company_logo.decode("") == (None, "")


def test_a_profile_without_a_name_never_prints_a_logo():
    logo = base64.b64encode(_png(10, 10)).decode()
    assert company_logo.logo_bytes({"logo": logo}) is None
    assert company_logo.logo_bytes({"name": "某某玻璃有限公司", "logo": logo}) is not None


def test_provisioning_refuses_a_broken_logo():
    from bll.auth.company_provision import validate_company_yaml

    ok, why = validate_company_yaml('name: "某某玻璃有限公司"\nlogo: "abc###"\n')
    assert ok is None and "logo" in why and "拒收" in why
    good = base64.b64encode(_png(8, 8)).decode()
    ok, why = validate_company_yaml(f'name: "某某玻璃有限公司"\nlogo: "{good}"\n')
    assert ok is not None and why == ""


def test_big_contract_render_prints_the_factory_logo_or_nothing(tmp_path, monkeypatch):
    """接线：大合同真出一份，配了 logo 印上，没配一张图都没有。"""
    from bll import company
    from bll import exports_big_contract as big
    from tests.test_big_contract import _data_values

    prof = {"name": "某某玻璃有限公司", "address": "某地", "phone": "0000"}
    monkeypatch.setattr(company, "load_company_config", lambda: copy.deepcopy(prof))
    data, values = _data_values()
    out, _missing, _note = big.render_big_contract(data, values, out_path=tmp_path / "a.docx")
    assert _pictures(out)[1] == []
    prof["logo"] = base64.b64encode(_png(300, 100)).decode()
    out, _missing, _note = big.render_big_contract(data, values, out_path=tmp_path / "b.docx")
    doc, pics = _pictures(out)
    assert len(pics) == 1 and _image_of(doc, pics[0]) == base64.b64decode(prof["logo"])


def test_a_foreign_profile_prints_no_logo(tmp_path, monkeypatch):
    """同一台电脑先后登录几家：本厂资料写着别家公司标识，整份挡掉，logo 跟着没有。"""
    import bll.auth.service as service
    import bll.config as config

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    monkeypatch.setattr(config, "user_config_dir", lambda: cfg_dir)
    logo = base64.b64encode(_png(20, 10)).decode()
    (cfg_dir / "company.yaml").write_text(f'server_id: "jxqc"\nname: "甲方玻璃有限公司"\nlogo: "{logo}"\n',
                                          encoding="utf-8")
    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": True, "server_id": "jxqc"})
    assert company_logo.logo_bytes() is not None
    monkeypatch.setattr(service, "load_auth_config", lambda: {"enabled": True, "server_id": "mzy"})
    assert company_logo.logo_bytes() is None
