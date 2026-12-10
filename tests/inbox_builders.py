"""AI 收件箱测试共用的建库函数（不以 test_ 开头，pytest 不收集）。

全部落在调用方给的临时 SQLite 库里（`db.connect(tmp_path / ...)`），绝不碰真数据盘。
"""

from __future__ import annotations

from pathlib import Path


def new_db(tmp_path: Path):
    from bll.store import db

    return db.connect(tmp_path / "inbox.db")


def add_order(conn, *, order_no=None, contract_no=None, customer="山东冠鲁玻璃", project="冠鲁（A地块）",
              order_date="2026-08-14") -> int:
    """建一单。2026-10-23 起一单只认订单号（`orders.order_no`）；老用例写的 `contract_no=` 照收，当订单号写进去。"""
    no = order_no if order_no is not None else contract_no
    no = "JX260814051" if no is None else no
    cur = conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                       (no, customer, project, order_date))
    conn.commit()
    return int(cur.lastrowid)


def add_file(conn, oid, name, *, doc_kind="", kind="xls", sha=None, created_at=None) -> int:
    sha = sha or (name.encode("utf-8").hex() * 4)[:64]
    cur = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                       (oid, sha, f"C:\\资料\\{name}", kind, doc_kind))
    fid = int(cur.lastrowid)
    if created_at:
        conn.execute("UPDATE files SET created_at = ? WHERE id = ?", (created_at, fid))
    conn.commit()
    return fid


def add_contract(conn, oid, fid, *, customer="山东冠鲁玻璃有限公司", order_date="2026.8.14",
                 requirements="") -> int:
    cur = conn.execute("INSERT INTO contracts(order_id, file_id, customer, order_date, requirements_text)"
                       " VALUES(?,?,?,?,?)", (oid, fid, customer, order_date, requirements))
    conn.commit()
    return int(cur.lastrowid)


def add_material(conn, oid, fid, rows, *, project="冠鲁(A地块)", notes=None) -> int:
    """rows = [(配置, 宽, 高), …]；notes = 表尾备注，**照真库的形状存成 {工作表名: [备注…]}**
    （`stores.save_material_list`；2026-09-28 复核：这里原先写列表，把一个只在真数据上出现的 bug 掩住了）。"""
    import json

    stored = json.dumps({"1-玻璃单": list(notes)}, ensure_ascii=False) if notes else ""
    ml = int(conn.execute("INSERT INTO material_lists(order_id, file_id, project_name, notes_json)"
                          " VALUES(?,?,?,?)", (oid, fid, project, stored)).lastrowid)
    for i, (cfg, w, h) in enumerate(rows):
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm,"
                     " height_mm, qty) VALUES(?,?,?,?,?,?)", (ml, f"BL-{i + 1}", cfg, w, h, 1))
    conn.commit()
    return ml


def add_task_sheet(conn, oid, fid=None, *, salesman="", packaging="", remark="", task_no="T-1") -> int:
    cur = conn.execute("INSERT INTO task_sheets(order_id, file_id, task_no, salesman, packaging, remark_raw)"
                       " VALUES(?,?,?,?,?,?)", (oid, fid, task_no, salesman, packaging, remark))
    conn.commit()
    return int(cur.lastrowid)


def legacy_checklist(monkeypatch) -> None:
    """把随程序发的收件清单换回 2026-10-14 之前那一份：加工选项（磨边、异形、钻铣、马克、均质、飞边、充气、封胶、胶深）
    都是必答、哪一项都不「重要」（`bll.inbox.config.LEGACY_ITEMS`）。

    收件规则、「这一单不算缺」那几份测试测的是**规则怎么放宽必答的项**，原型单的数（中空单缺 7 → 0……）都是照那一份
    清单量的；2026-10-14 起这几项缺省可不填，规则对它们本来就没事可做。那几份测试照旧在老清单上跑，钉住规则这台机器；
    新缺省（可不填不催、重要的标红）另在 `tests/test_inbox_levels_products.py` 里测。只换模板，数据盘那一层照旧。"""
    import copy

    import yaml

    from bll import config as _cfg
    from bll.inbox.config import LEGACY_ITEMS

    real = _cfg.load_template_yaml
    # 2026-10-21 清单照《下单信息表（新）》改了：这几份测试量的是规则机器，照旧在改之前那一份模板上跑
    # （`tests/fixtures/inbox_template_20261020.yaml` = 那一天 `config/inbox.example.yaml` 的原样）
    frozen = yaml.safe_load((Path(__file__).parent / "fixtures" / "inbox_template_20261020.yaml")
                            .read_text(encoding="utf-8"))

    def old_template(stem):
        got = real(stem)
        if stem != "inbox" or not isinstance(got, dict):
            return got
        got = copy.deepcopy(frozen)
        items = got.get("items") or {}
        for key, raw in LEGACY_ITEMS.items():
            if key in items:
                items[key] = copy.deepcopy(raw)
        return got

    monkeypatch.setattr(_cfg, "load_template_yaml", old_template)
    # 数据盘与安装目录都没有 inbox.yaml 时，`load_inbox_config` 退到模板本身——那一份也得是老的，不然它盖回新缺省
    monkeypatch.setattr(_cfg, "load_inbox_config", lambda: old_template("inbox"))


def item(result, key):
    for r in result.items:
        if r.spec.key == key:
            return r
    raise KeyError(key)
