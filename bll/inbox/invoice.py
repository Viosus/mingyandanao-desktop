"""客户开票信息由程序认（2026-12-03）。零 Qt、零模型、纯函数。

由来
----
用户 2026-12-03：「ai审单……经常性读不出公司的账户信息」「读出来客户以后并没有和客户管理功能做关联，理论上地址、银行账号
这些应该都能对应上才对」。真模型（qwen4-max，沙箱、测试那把 key）读比对组里两张开票资料截图：抄出来的字一字不差，
模型一张一项都不交（截图上没写「需方」，它当不是这一单的），另一张交了整块、片段只抄一行（提示词说片段不超过 60 字），
闸门判「值不在片段里」整条丢。开票资料本来就是带标签的原文（税号、开户银行、银行账户……），**由程序照标签认，不交给模型**（铁律 1）。

认法
----
- **标签**（`_LABELS`，长的在前）：单位名称 / 名称 / 发票抬头 / 户名 / 需方 / 甲方……→ 单位名称；税号 / 纳税人识别号 /
  统一社会信用代码…… → 税号；地址；电话（「地址电话」写在一起的拆开）；开户银行 / 开户行 → 开户行；银行账户 / 账号…… → 账号；
  行号（只用来分段，不交）。标签前面贴着汉字的不算（「产品名称」「复制发票抬头」），「需方开户行」这种前面是「方」的算。
- **值**：税号 15～20 位字母数字（至少 6 位数字），账号 8～30 位数字（空格、横线去掉），开户行要带「银行 / 信用社 / 支行……」，
  地址要有汉字。认不出的那一格不要。标签那一行后面没写值、下一行没有标签的，值在下一行。
  单位名称、地址、开户行折到下一行的（截图上常见：「……建筑工程有限」/「公司」），下一行没有标签、不长、不是一长串数字就接上。
- **没写标签的单位名称**：第一个标签上面三行内带「公司 / 厂 / 集团……」的那一行（或接上上一行之后带）；一行里第一个标签前面
  写着公司名的也算（「某某有限公司 税号 …」）。
- **分家**：一行里同一个标签出现两次（合同落款两栏：需方 | 供方）各进各的那一栏；同一栏里某一格第二次出现就是下一家
  （需方那一段接着供方那一段）。每一家各自成一份。
- **本厂自己的不要**（`own`：本厂资料里的厂名、简称、税号、账号、电话、地址，`ai_read.own_values()` 那一份）：
  哪一家的税号 / 账号 / 单位名称是本厂的，那一家整份不要（开户行、地址跟着走，同一家支行的客户照样认得出）。
- **几家分不清的不交**：剩下的几家里某一格写法不止一种（两家的开票资料写在一起），那一格不交；税号、账号都没剩下就整份不交。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

#: 交出去的几格（`customers` 表里同名的列；单位名称是 `name`）
FIELDS = ("name", "tax_no", "address", "phone", "bank", "bank_account")
FIELD_ZH = {"name": "单位名称", "tax_no": "税号", "address": "地址", "phone": "电话", "bank": "开户行",
            "bank_account": "账号"}
#: 拼成一句时每一格前面写的字（单位名称不写）
_SHOW_LABEL = {"tax_no": "税号", "address": "地址", "phone": "电话", "bank": "开户行", "bank_account": "账号"}
#: 只用来分段、不交的
_BANK_CODE = "bank_code"
_ADDRESS_PHONE = "address_phone"

# (标签, 哪一格)：同一处长的标签排在前面（「开户行行号」先于「开户行」，「地址电话」先于「地址」）
_LABELS: tuple[tuple[str, str], ...] = (
    ("开户行行号", _BANK_CODE), ("开户行号", _BANK_CODE), ("联行号", _BANK_CODE), ("行号", _BANK_CODE),
    ("开户银行名称", "bank"), ("开户行名称", "bank"), ("开户银行", "bank"), ("开户行", "bank"), ("银行名称", "bank"),
    ("账户名称", "name"), ("开户名称", "name"), ("开户名", "name"), ("户名", "name"),
    ("银行账户", "bank_account"), ("银行账号", "bank_account"), ("银行帐号", "bank_account"), ("银行帐户", "bank_account"),
    ("开户账号", "bank_account"), ("账户号码", "bank_account"), ("帐户", "bank_account"), ("账户", "bank_account"),
    ("账号", "bank_account"), ("帐号", "bank_account"), ("卡号", "bank_account"),
    ("纳税人识别号", "tax_no"), ("统一社会信用代码", "tax_no"), ("社会信用代码", "tax_no"), ("纳税识别号", "tax_no"),
    ("信用代码", "tax_no"), ("识别号", "tax_no"), ("税务登记号", "tax_no"), ("税号", "tax_no"),
    ("地址、电话", _ADDRESS_PHONE), ("地址及电话", _ADDRESS_PHONE), ("地址和电话", _ADDRESS_PHONE),
    ("地址电话", _ADDRESS_PHONE),
    ("单位地址", "address"), ("注册地址", "address"), ("开票地址", "address"), ("公司地址", "address"),
    ("企业地址", "address"), ("通讯地址", "address"), ("地址", "address"),
    ("单位电话", "phone"), ("公司电话", "phone"), ("开票电话", "phone"), ("联系电话", "phone"),
    ("电话号码", "phone"), ("电话", "phone"),
    ("单位名称", "name"), ("公司名称", "name"), ("企业名称", "name"), ("开票名称", "name"), ("客户名称", "name"),
    ("购买方名称", "name"), ("购方名称", "name"), ("发票抬头", "name"), ("开票抬头", "name"),
    ("订货单位", "name"), ("购货单位", "name"), ("收货单位", "name"), ("购货方", "name"), ("购买方", "name"),
    ("承揽方", "name"), ("定作方", "name"), ("供货方", "name"), ("销售方", "name"),
    ("需方", "name"), ("供方", "name"), ("甲方", "name"), ("乙方", "name"), ("买方", "name"), ("卖方", "name"),
    ("名称", "name"), ("抬头", "name"),
)
_FIELD_OF = dict(_LABELS)


def _label_pattern(label: str) -> str:
    # 表格里常把两个字的标签拉开写（「税  号」「地  址」）
    return r"\s*".join(re.escape(ch) for ch in label)


#: 标签：前面不贴着汉字 / 字母（「产品名称」「复制发票抬头」不算），前面是「方」的算（「需方开户行」）；
#: 后面跟冒号、空白、竖线或直接是值
_LABEL_RE = re.compile(
    r"(?:(?<=方)|(?<![一-鿿A-Za-z]))(" + "|".join(_label_pattern(lb) for lb, _ in _LABELS) + r")\s*[:：]?")
_SEP = " \t　|｜:：;；,，、/"
_HAN = re.compile(r"[一-鿿]")
_ENTITY_RE = re.compile(r"(公司|厂|集团|商行|合作社|经营部|工作室|中心|店|门市部|研究院|研究所|事务所)$")
_BANK_WORD = re.compile(r"银行|信用社|农商|农信|支行|分行|储蓄|邮政|信用联社|分理处")
_TAX_RUN = re.compile(r"[0-9A-Za-z][0-9A-Za-z \-]{12,40}[0-9A-Za-z]")
_ACCOUNT_RUN = re.compile(r"\d[\d \-]{6,45}\d")
_PHONE_RUN = re.compile(r"(?:\+?86[\s\-]?)?(?:\(?0\d{2,3}\)?[\s\-]?)?\d{3,4}[\s\-]?\d{3,4}(?:[\s\-]?\d{1,4})?")
_LONG_DIGITS = re.compile(r"\d{8,}")
_DIGITS = re.compile(r"\d")


def _nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def bare(text: str) -> str:
    """比是不是同一个号 / 是不是本厂的用：去空白与分隔符（同 `ai_read._bare`）。"""
    return re.sub(r"[\s\-－—_/·.]", "", _nfkc(text))


def _strip(value: str) -> str:
    return str(value or "").strip(_SEP).strip()


# ---------------------------------------------------------------- 一格的值

def tax_no_of(value: str) -> str:
    """税号：15～20 位字母数字、至少 6 位数字（大写、去空格）。认不出回空。"""
    for m in _TAX_RUN.finditer(_nfkc(value)):
        got = re.sub(r"[\s\-]", "", m.group(0)).upper()
        if 15 <= len(got) <= 20 and len(_DIGITS.findall(got)) >= 6 and re.fullmatch(r"[0-9A-Z]+", got):
            return got
    return ""


def account_of(value: str) -> str:
    """账号：8～30 位数字（去空格、横线）。认不出回空。"""
    for m in _ACCOUNT_RUN.finditer(_nfkc(value)):
        got = re.sub(r"[\s\-]", "", m.group(0))
        if 8 <= len(got) <= 30:
            return got
    return ""


def phone_of(value: str) -> str:
    """电话：至少 7 位数字的那一串（照原样留横线，去掉空格）。认不出回空。"""
    for m in _PHONE_RUN.finditer(_nfkc(value)):
        got = re.sub(r"\s", "", m.group(0)).strip("-")
        if 7 <= len(_DIGITS.findall(got)) <= 15:
            return got
    return ""


def _bank_of(value: str) -> str:
    text = re.sub(r"\s+", "", _strip(value))
    text = _LONG_DIGITS.split(text)[0].strip(_SEP).strip()        # 开户行后面接着写的账号不算开户行
    return text if _BANK_WORD.search(text) and len(_HAN.findall(text)) >= 4 else ""


def _address_of(value: str) -> str:
    text = re.sub(r"\s+", "", _strip(value))
    ph = phone_of(text)
    if ph and text.endswith(ph[-4:]):
        cut = text.rfind(ph[:3]) if ph[:3] in text else -1
        if cut > 0:
            text = text[:cut].strip(_SEP).strip()
    return text if len(_HAN.findall(text)) >= 3 else ""


def name_of(value: str) -> str:
    """单位名称：至少 4 个汉字（接上折行之后）；纯数字、标签本身不算。"""
    text = re.sub(r"\s+", "", _strip(value))
    if len(_HAN.findall(text)) < 4 or text in _FIELD_OF:
        return ""
    return text


def _entity_name(value: str) -> str:
    """没写标签的那一行像不像单位名称：带「公司 / 厂 / 集团……」结尾、至少 4 个汉字。"""
    got = name_of(value)
    return got if got and _ENTITY_RE.search(got) else ""


_CLEAN = {"tax_no": tax_no_of, "bank_account": account_of, "phone": phone_of, "bank": _bank_of,
          "address": _address_of, "name": name_of}


# ---------------------------------------------------------------- 认一段原文

@dataclass
class _Cand:
    field: str
    value: str
    col: int
    lines: tuple            # (起, 止) 原文行号，含折行


@dataclass
class Record:
    """一家的开票资料：{格: 值}，外加它在原文里占的那几行。"""

    fields: dict = field(default_factory=dict)
    first: int = -1
    last: int = -1

    def add(self, cand: _Cand) -> None:
        self.fields[cand.field] = cand.value
        a, b = cand.lines
        self.first = a if self.first < 0 else min(self.first, a)
        self.last = max(self.last, b)

    @property
    def identified(self) -> bool:
        return bool(self.fields.get("tax_no") or self.fields.get("bank_account"))


@dataclass
class Found:
    """一段原文里认出来的那一家（本厂的已去掉、分不清的格已去掉）。"""

    fields: dict
    quote: str              # 原文里占的那几行（原样，用来回原文找）
    name_quote: str = ""    # 单位名称那一行（原样；折成两行的两行都在）

    @property
    def value(self) -> str:
        return compose(self.fields)


def _cands(lines: list[str]) -> list[_Cand]:
    out: list[_Cand] = []
    used: set[int] = set()
    for i, raw in enumerate(lines):
        if i in used:
            continue
        line = str(raw)             # 不做 NFKC：单位名称、地址照原文的全角括号写（客户资料里存的就是原文）
        hits = list(_LABEL_RE.finditer(line))
        if not hits:
            continue
        seen_in_line: dict[str, int] = {}
        # 一行里第一个标签前面写着公司名（「某某有限公司 税号 …」）
        head = _entity_name(line[:hits[0].start()])
        if head:
            out.append(_Cand("name", head, 0, (i, i)))
            seen_in_line["name"] = 1
        for n, m in enumerate(hits):
            label = re.sub(r"\s+", "", m.group(1))
            fld = _FIELD_OF.get(label, "")
            end = hits[n + 1].start() if n + 1 < len(hits) else len(line)
            value = _strip(line[m.end():end])
            span = (i, i)
            if not value and n + 1 == len(hits) and i + 1 < len(lines) and not _LABEL_RE.search(lines[i + 1]):
                value = _strip(lines[i + 1])                 # 标签独占一行，值在下一行
                span = (i, i + 1)
                used.add(i + 1)
            col = seen_in_line.get(fld, 0)
            seen_in_line[fld] = col + 1
            # 折到下一行的单位名称 / 地址 / 开户行：一行只有这一个标签、下一行没有标签、不长、不是一长串数字
            if fld in ("name", "address", "bank") and len(hits) == 1 and value and span[1] + 1 < len(lines):
                nxt = _strip(lines[span[1] + 1])
                if (nxt and not _LABEL_RE.search(nxt) and len(nxt) <= 20 and _HAN.search(nxt)
                        and not _LONG_DIGITS.search(nxt) and not (fld == "name" and _ENTITY_RE.search(value))):
                    value += nxt
                    span = (span[0], span[1] + 1)
                    used.add(span[1])
            out.extend(_clean(fld, value, col, span))
    return out


def _clean(fld: str, value: str, col: int, span: tuple) -> list[_Cand]:
    if fld == _BANK_CODE:
        return [_Cand(_BANK_CODE, bare(value), col, span)] if _LONG_DIGITS.search(bare(value)) else []
    if fld == _ADDRESS_PHONE:
        out = []
        ph = phone_of(value)
        addr = _address_of(value)
        if addr:
            out.append(_Cand("address", addr, col, span))
        if ph:
            out.append(_Cand("phone", ph, col, span))
        return out
    out = []
    got = _CLEAN.get(fld, lambda _v: "")(value)
    if got:
        out.append(_Cand(fld, got, col, span))
    if fld == "bank_account" and not got:
        return out
    if fld == "bank":
        acct = account_of(value)                     # 开户行后面接着写的账号
        if acct and _LONG_DIGITS.search(value):
            out.append(_Cand("bank_account", acct, col, span))
    if fld == "bank_account":
        bank = _bank_of(re.sub(r"[\d\s\-]{8,}", " ", _nfkc(value)))   # 账号前面写着开户行
        if bank:
            out.append(_Cand("bank", bank, col, span))
    return out


def _records(lines: list[str], cands: list[_Cand]) -> list[Record]:
    """候选按栏、按先后分成一家一家：同一栏里某一格第二次出现就是下一家；隔得远（中间空出 4 行以上）的另起一家。"""
    records: list[Record] = []
    current: dict[int, Record] = {}
    last_line: dict[int, int] = {}
    for c in sorted(cands, key=lambda x: (x.lines[0], x.col)):
        rec = current.get(c.col)
        if rec is not None and (c.field in rec.fields or c.lines[0] - last_line.get(c.col, c.lines[0]) > 4):
            rec = None
        if rec is None:
            rec = Record()
            records.append(rec)
            current[c.col] = rec
        rec.add(c)
        last_line[c.col] = c.lines[1]
    # 没写标签的单位名称：只有一栏、第一家的第一行上面三行内带「公司 / 厂……」的那一行（或接上上一行之后带）
    single = not any(c.col for c in cands)
    if single:
        for rec in records:
            if rec.fields.get("name") or not rec.identified or rec.first < 0:
                continue
            got = _name_above(lines, rec.first)
            if got:
                name, a, b = got
                rec.fields["name"] = name
                rec.first = min(rec.first, a)
    return records


def _name_above(lines: list[str], first: int):
    rows = [(k, _strip(lines[k])) for k in range(max(0, first - 3), first)]
    rows = [(k, t) for k, t in rows if t and not _LABEL_RE.search(t)]
    if not rows:
        return None
    k_last, last = rows[-1]
    if len(rows) >= 2:
        k_prev, prev = rows[-2]
        joined = _entity_name(prev + last)
        if joined and not _entity_name(last):
            return joined, k_prev, k_last
    got = _entity_name(last)
    return (got, k_last, k_last) if got else None


def _is_own(rec: Record, own: list[str]) -> bool:
    if not own:
        return False
    for fld in ("tax_no", "bank_account", "phone"):
        v = bare(rec.fields.get(fld, ""))
        if v and v in own:
            return True
    name = bare(rec.fields.get("name", ""))
    if name and any(o and len(o) >= 4 and not o.isdigit() and o in name for o in own):
        return True
    addr = bare(rec.fields.get("address", ""))
    return bool(addr) and any(len(o) >= 10 and not o.isdigit() and (o in addr or addr in o) for o in own
                              if _HAN.search(o))


def _key(fld: str, value: str) -> str:
    if fld in ("tax_no", "bank_account", "phone"):
        return bare(value).upper()
    return re.sub(r"\s+", "", _nfkc(value)).casefold()


def records(text: str) -> list[Record]:
    """一段原文里的每一家（不去本厂、不合并）。"""
    lines = str(text or "").splitlines()
    return _records(lines, _cands(lines))


def find(text: str, *, own=()) -> Found | None:
    """一段原文里客户那一家的开票资料。认不出、只有本厂的、几家分不清的回 None（见文件头）。"""
    lines = str(text or "").splitlines()
    if not lines:
        return None
    own_bare = [bare(o) for o in own if bare(o)]
    recs = [r for r in _records(lines, _cands(lines)) if r.fields and not _is_own(r, own_bare)]
    recs = [r for r in recs if r.identified or r.fields.get("bank")]
    if not recs:
        return None
    merged: dict = {}
    for fld in FIELDS:
        vals: dict[str, str] = {}
        for r in recs:
            v = r.fields.get(fld)
            if v:
                vals.setdefault(_key(fld, v), v)
        if len(vals) == 1:
            merged[fld] = next(iter(vals.values()))
    if not (merged.get("tax_no") or merged.get("bank_account")):
        return None
    used = [r for r in recs if all(r.fields.get(f) in (None, merged.get(f)) or _key(f, r.fields.get(f, ""))
                                   == _key(f, merged.get(f, "")) for f in FIELDS if f in merged)]
    used = used or recs
    first = min(r.first for r in used)
    last = max(r.last for r in used)
    quote = "\n".join(lines[first:last + 1]).strip()
    name_quote = ""
    if merged.get("name"):
        # 单位名称那一句：原文里一行写全的就是名字本身（两栏的行不把供方那一半带进来）；折成两行的两行都带
        for k in range(first, last + 1):
            if merged["name"] in re.sub(r"\s+", "", lines[k]):
                name_quote = merged["name"] if merged["name"] in lines[k] else lines[k].strip()
                break
        else:
            for k in range(first, last):
                if merged["name"] in re.sub(r"\s+", "", lines[k] + lines[k + 1]):
                    name_quote = lines[k].strip() + "\n" + lines[k + 1].strip()
                    break
    return Found(fields=merged, quote=quote, name_quote=name_quote)


# ---------------------------------------------------------------- 拼、拆、比

def compose(fields: dict) -> str:
    """几格拼成一句（页签上那一格、证据的值）：「某某有限公司；税号 …；地址 …；开户行 …；账号 …」。"""
    bits = []
    if fields.get("name"):
        bits.append(str(fields["name"]))
    for fld in ("tax_no", "address", "phone", "bank", "bank_account"):
        if fields.get(fld):
            bits.append(f"{_SHOW_LABEL[fld]} {fields[fld]}")
    return "；".join(bits)


def parse(text: str) -> dict:
    """一句开票信息（模型交的、拼好的、人填的、客户资料里的）拆回几格。只取每一格第一次出现的值，不去本厂。"""
    out: dict = {}
    for rec in records(text):
        for fld in FIELDS:
            if rec.fields.get(fld) and fld not in out:
                out[fld] = rec.fields[fld]
    return out


def same(a: str, b: str) -> bool | None:
    """两句开票信息是不是同一家：都写了税号比税号，都写了账号比账号；比不出（没有同一种号）回 None。"""
    pa, pb = parse(a), parse(b)
    for fld in ("tax_no", "bank_account"):
        if pa.get(fld) and pb.get(fld):
            return _key(fld, pa[fld]) == _key(fld, pb[fld])
    return None


def from_customer(row: dict | None) -> str:
    """客户资料那一行拼成一句开票信息（没有税号、账号、开户行就回空）。"""
    row = row or {}
    fields = {"name": str(row.get("name") or "").strip()}
    for fld in ("tax_no", "address", "phone", "bank", "bank_account"):
        v = str(row.get(fld) or "").strip()
        if v:
            fields[fld] = v
    if not (fields.get("tax_no") or fields.get("bank_account") or fields.get("bank")):
        return ""
    return compose({k: v for k, v in fields.items() if v})


__all__ = ["FIELDS", "FIELD_ZH", "Record", "Found", "bare", "tax_no_of", "account_of", "phone_of", "name_of",
           "records", "find", "compose", "parse", "same", "from_customer"]
