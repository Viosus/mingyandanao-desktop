"""`tools/erp_dict_probe.py`（2026-12-04）：维护 ERP 数据字典的那个窗走哪个接口、交哪几格的只读探查。假 ERP，零联网；
只验它读得出菜单、脚本、字典的形状，**一次写都不发**、不印字典里的值。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.erp_api.session import ErpSession  # noqa: E402
from tests.erp_fake import URL, FakeErp  # noqa: E402
from tools import erp_dict_probe  # noqa: E402


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def test_the_probe_reads_menus_scripts_and_dictionary_shapes_without_writing(tmp_path, capsys):
    fake = FakeErp()
    with _session(fake) as s:
        got = erp_dict_probe.run(s)
    names = [m["name"] for m in got["menus"]["items"]]
    assert names == ["数据字典", "附加费用"]                          # 「客户资料」不相干，不看
    files = {f["file"]: f for f in got["scripts"]["found"]}
    assert set(files) == {"/app/controller/FakeDicts.js", "/app/model/FakeDict.js", "/app/view/fakedict/Edit.js"}
    assert files["/app/model/FakeDict.js"]["api"] == {"read": "/FakeDict/List", "create": "/FakeDict/Add"}
    assert files["/app/model/FakeDict.js"]["fields"] == ["DictType", "FID", "Name"]
    assert "/FakeDict/Placed" in files["/app/controller/FakeDicts.js"]["urls"]
    assert "/app/view/fakedict/List.js" in got["scripts"]["missing"]
    assert not any("evil" in p for p in got["scripts"]["missing"] + got["scripts"]["scanned"])   # 菜单交回的怪名字不拼进路径
    pack = next(d for d in got["dicts"] if d["dict"] == "sdPackType" and d["path"] == "/DataDict/List")
    assert pack["count"] == 5 and pack["keys"] == {"Name": "str", "Placed": "str"}
    assert got["baseinfo"]["items"] == [{"SortType": "20211", "SortName": "包装方式"}]
    assert all(method == "GET" for method, _path in fake.calls if _path != "/Index/doLogin")
    assert "标准木箱" not in json.dumps(got, ensure_ascii=False)       # 字典里的值不印

    out = tmp_path / "probe.json"
    assert erp_dict_probe.main(["--out", str(out)], open_session=lambda: _session(fake)) == 0
    said = capsys.readouterr().out
    assert "proxy create: /FakeDict/Add" in said and "sdPackType　/DataDict/List　5 条" in said
    assert "包装方式（20211）" in said and "标准木箱" not in said
    assert json.loads(out.read_text(encoding="utf-8"))["menus"]["items"][0]["ctrl"] == "FakeDicts"
