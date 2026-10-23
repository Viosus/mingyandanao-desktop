# -*- coding: utf-8 -*-
"""本厂资料（`company.yaml`）随登录按公司下发时的校验（2026-09-28）。

由来：用户「这个软件不只是给锦绣前程用的，注意写死的内容的边界，不能影响到别的公司使用」，
随后对「模板上印着锦绣前程的厂名与开户行、合同固定话术与中空默认交期写在代码里」拍板
「现在就做」——改成按公司下发，登录时与 auth / db / oss / llm 四份一起取回
（`bll/auth/provision._BUNDLE`），服务器按公司放在各家的私有目录里。用它的是 `bll/company.py`。

本模块只管**校验规则**与文案，两道闸：

1. **格式**：整份是「字段: 值」的清单；厂名（name）必须有——没有厂名的资料印不到任何一张单据上；
   账号、行号、电话这几格**必须加引号写成文字**：不加引号，YAML 会把 `0317…` 这种开头带 0 的
   当成八进制数、把 `100640161460` 当成整数，开头的 0 静默丢掉，合同上印出去的就是错的账号。
   合同话术那一段的形状也在这里查（话术是文字、结尾几句是一串文字、交期天数是 0～365 的整数）。
2. **公司**：这份资料写了 `server_id` 时，要与这台机器登录的公司对得上，对不上整份拒收
   ——把别家的收款账号印在自己的合同上，比空着严重得多（铁律 3 的反面）。没写就不查
   （老资料、单机填的那份都没有这一格）。
"""

from __future__ import annotations

import re

import yaml

TARGET_NAME = "company.yaml"
FETCH_PATH = "/erpf-private/company.yaml"

#: 一段文字的字段（印在单据上的）
_TEXT_KEYS = ("name", "short_name", "tax_id", "address", "phone", "fax", "email",
              "bank_name", "bank_account", "bank_code", "word_bank_name", "word_bank_account",
              "court", "legal_person", "default_agent", "server_id")
#: 这几格长得像数字，不加引号就会被 YAML 当成数（开头的 0 丢掉）
_NUMBERISH = ("tax_id", "phone", "fax", "bank_account", "bank_code", "word_bank_account")
_KEY_ZH = {"tax_id": "统一社会信用代码", "phone": "电话", "fax": "传真",
           "bank_account": "账号", "bank_code": "开户行行号", "word_bank_account": "Word 大合同上的账号"}


def _is_blank(value) -> bool:
    text = "" if value is None else str(value).strip()
    return not text or text.upper().startswith("TODO")


def validate_company_yaml(text: str) -> tuple[dict | None, str]:
    """校验服务器下发的本厂资料。不合规整份拒收，理由用中文说清。"""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return None, "服务器下发的本厂资料不是合法的配置格式，整份拒收。"
    if not isinstance(data, dict):
        return None, "服务器下发的本厂资料不是「字段: 值」的清单，整份拒收。"
    for key in _TEXT_KEYS:
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or isinstance(value, (dict, list)):
            return None, f"本厂资料的「{key}」应当是一段文字，整份拒收。"
        if isinstance(value, (int, float)):
            if key in _NUMBERISH:
                return None, (f"本厂资料的「{_KEY_ZH.get(key, key)}」没加引号：不加引号，开头的 0 会被吃掉、"
                              "印出去就是错的号，整份拒收。")
            return None, f"本厂资料的「{key}」应当是一段文字，整份拒收。"
    if _is_blank(data.get("name")):
        return None, "本厂资料里没有厂名（name），整份拒收——没有厂名的资料印不到任何一张单据上。"
    wording = data.get("contract_wording")
    if wording is not None:
        why = _wording_problem(wording)
        if why:
            return None, f"本厂资料的合同话术那一段（contract_wording）{why}，整份拒收。"
    statement = data.get("statement")
    if statement is not None:
        if not isinstance(statement, dict):
            return None, "本厂资料的对账单那一段（statement）不是「字段: 值」的清单，整份拒收。"
        m = statement.get("min_area_m2")
        if m is not None and (isinstance(m, bool) or not isinstance(m, (int, float)) or not 0 <= m <= 10):
            return None, ("本厂资料的最低计费面积（statement.min_area_m2）应当是 0 到 10 之间的数"
                          "（0 = 按实际面积算），整份拒收。")
    names = data.get("product_names")
    if names is not None:
        why = _product_names_problem(names)
        if why:
            return None, f"本厂资料的产品名称那一段（product_names）{why}，整份拒收。"
    return data, ""


def _product_names_problem(names) -> str:
    """产品名称里的本厂缺省（2026-10-23，`bll/company.product_name_defaults`）：空着 = 不补。"""
    from bll.company import TEMPER_DEFAULTS

    if not isinstance(names, dict):
        return "不是「字段: 值」的清单"
    temper = names.get("default_temper")
    if temper is not None and (not isinstance(temper, str) or temper.strip() not in ("",) + TEMPER_DEFAULTS):
        return "里的 default_temper 只能是空着、「钢化」或「半钢化」"
    color = names.get("film_color")
    if color is not None and (not isinstance(color, str)
                              or (color.strip() and not re.fullmatch(r"[一-鿿]{1,4}", color.strip()))):
        return "里的 film_color 应当是一到四个汉字（例：透明），空着 = 不补"
    return ""


def _wording_problem(wording) -> str:
    if not isinstance(wording, dict):
        return "不是「字段: 值」的清单"
    note = wording.get("price_note")
    if note is not None and not isinstance(note, str):
        return "里的 price_note 应当是一段文字"
    for key in ("before_price", "tail", "drop_when_ship", "insulated_marks"):
        value = wording.get(key)
        if value is None:
            continue
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            return f"里的 {key} 应当是一串文字（每行一句，用「- 」开头）"
    days = wording.get("insulated_lead_days")
    if days is not None:
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 365:
            return "里的 insulated_lead_days 应当是 0 到 365 之间的整数（0 = 不补交期）"
    today = wording.get("order_date_today")
    if today is not None and not isinstance(today, bool):
        # 写成 "true" 这种带引号的字是一段文字，不是开关：照字面认就是谁也说不清开没开
        return "里的 order_date_today 应当是 true 或 false（不加引号）"
    numbered = wording.get("order_numbered")
    if numbered is not None and not isinstance(numbered, bool):
        return "里的 order_numbered 应当是 true 或 false（不加引号）"
    percent = wording.get("deposit_percent")
    if percent is not None:
        if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not 0 <= percent <= 100:
            return "里的 deposit_percent 应当是 0 到 100 之间的数（合同缺省定金占合计的百分之几，0 = 不补）"
    unit = wording.get("deposit_round_to")
    if unit is not None:
        if isinstance(unit, bool) or not isinstance(unit, (int, float)) or not 0 < unit <= 1000000:
            return "里的 deposit_round_to 应当是大于 0、不超过 1000000 的数（缺省定金四舍五入取整到多少元）"
    return ""


def company_matches(parsed: dict, server_id: str, *, what: str = "本厂资料") -> tuple[bool, str]:
    """下发的这一份是不是这台机器登录的那一家。两边都写了公司标识才比；比不上就拒收。
    `what`：这一份叫什么（本厂资料 / 工厂能力，2026-09-29 工厂能力也按公司下发，同一道闸）。"""
    want = str((parsed or {}).get("server_id") or "").strip()
    got = str(server_id or "").strip()
    if want and got and want != got:
        return False, (f"下发的{what}写的是公司「{want}」，而这台机器登录的是「{got}」，整份拒收，"
                       "多半是服务器上放错了目录。")
    return True, ""
