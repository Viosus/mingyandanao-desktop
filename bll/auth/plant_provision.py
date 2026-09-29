# -*- coding: utf-8 -*-
"""工厂能力（`plant.yaml`）随登录按公司下发时的校验（2026-09-29）。

由来：AI 收件箱判「这一单工厂能做还是要外协」吃 `plant.yaml`（`bll/inbox/capability.py`）。
随程序发的 `config/plant.example.yaml` 只有通用的骨架，设备尺寸一律 `TODO(plant)`——每家厂的
设备不一样，写死哪一家的数都会让别的厂按它的炉子判外协（2026-09-28 用户：「这个软件不只是给锦绣前程用的」）。
2026-09-29 用户把一家厂的《标准加工工艺》与各工序作业指导书放进来，并拍板这份数「按公司下发」：
与本厂资料同一条路（`bll/auth/provision._BUNDLE` 第六份），服务器按公司放在各家的私有目录里。

两道闸，都是整份拒收（对象为 None 就一个字不落盘）：

1. **形状**：整份是「字段: 值」的清单，**必须有 `equipment` 那一段**（这份就是用来写设备的）；
   每台设备的 `present` 与每个参数的 `value` 只认这几种写法——数字（不许负）、能 / 不能（是否类）、
   `TODO(plant)`（还没填）、`不限`（这台设备不单独限这一项）。写成「22米」「2.2万」这种，收件箱读不出数，
   只会一路判「判断不了」而说不清为什么——在服务器上放文件那一刻就拦下。厚度 / 胶片 / 中空层这几张表必须是一串数。
2. **公司**：写了 `server_id` 就要与这台机器登录的公司对得上（`company_provision.company_matches`，
   由 `provision._company_ok` 统一调）——按别家的炉子判自己的单，比判断不了严重得多。
"""

from __future__ import annotations

import yaml

TARGET_NAME = "plant.yaml"
FETCH_PATH = "/erpf-private/plant.yaml"

#: 是否类的写法（与 `bll/inbox/capability._yes` 同一张词表）
_YES_NO = {"能", "是", "有", "不能", "否", "没有", "无", "yes", "no", "true", "false", "y", "n"}
#: 「这台设备不单独限这一项」（与 `capability.is_unlimited` 同一张词表）
UNLIMITED_WORDS = ("不限", "不限制", "无限制")
#: 必须是一串数的表：(段, 键)
_NUMBER_LISTS = (("raw_glass", "thicknesses_mm"), ("interlayer", "pvb_mm"), ("interlayer", "sgp_mm"),
                 ("insulating", "spacer_mm"))


def _value_ok(value) -> bool:
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return value >= 0
    if isinstance(value, str):
        text = value.strip()
        return (not text or text.upper().startswith("TODO") or text in UNLIMITED_WORDS
                or text.lower() in _YES_NO)
    return False


def validate_plant_yaml(text: str) -> tuple[dict | None, str]:
    """校验服务器下发的工厂能力。不合规整份拒收，理由用中文说清。"""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return None, "服务器下发的工厂能力不是合法的配置格式，整份拒收。"
    if not isinstance(data, dict):
        return None, "服务器下发的工厂能力不是「字段: 值」的清单，整份拒收。"
    sid = data.get("server_id")
    if sid is not None and not isinstance(sid, str):
        return None, "工厂能力的公司标识（server_id）应当是一段文字，整份拒收。"
    equipment = data.get("equipment")
    if not isinstance(equipment, dict) or not equipment:
        return None, "工厂能力里没有设备那一段（equipment），整份拒收。"
    for eq_key, eq in equipment.items():
        if not isinstance(eq, dict):
            return None, f"工厂能力里设备「{eq_key}」不是「字段: 值」的清单，整份拒收。"
        name = str(eq.get("name") or eq_key)
        if not _value_ok(eq.get("present")):
            return None, (f"工厂能力里「{name}」有没有这台设备（present）只能写 有 / 没有 / TODO(plant)，"
                          "整份拒收。")
        params = eq.get("params")
        if params is None:
            continue
        if not isinstance(params, dict):
            return None, f"工厂能力里「{name}」的参数（params）不是「字段: 值」的清单，整份拒收。"
        for key, raw in params.items():
            value = raw.get("value") if isinstance(raw, dict) else raw
            if not _value_ok(value):
                label = str(raw.get("label") or key) if isinstance(raw, dict) else str(key)
                return None, (f"工厂能力里「{name}」的「{label}」写成了「{value}」：只认数字、能 / 不能、"
                              "不限、TODO(plant) 这几种写法，整份拒收。")
    for section, key in _NUMBER_LISTS:
        part = data.get(section)
        if part is None:
            continue
        if not isinstance(part, dict):
            return None, f"工厂能力的「{section}」不是「字段: 值」的清单，整份拒收。"
        got = part.get(key)
        if got is None:
            continue
        if not isinstance(got, list) or not all(
                isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 for x in got):
            return None, f"工厂能力的「{section}.{key}」应当是一串正数，整份拒收。"
    return data, ""
