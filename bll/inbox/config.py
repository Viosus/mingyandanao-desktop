"""AI 收件箱两份配置的读法：`inbox.yaml`（清单与开关）、`plant.yaml`（工厂加工能力）。

为什么不直接 `bll.config.load_inbox_config()` 就完事（2026-09-28）：
`bll/config` 是「命中第一份就整份返回、不与模板合并」，而数据盘上那份是装机那天铺出来的、
之后覆盖安装原样保留——新版模板里新加的清单项、新加的开关，在升级上来的机器上一行都读不到
（CLAUDE.md 记过多次的坑）。所以这里**拿随程序发的模板垫底**、数据盘那份逐键盖上去；
`items` 按键合并，新版本加的项老机器上也在。模板本身也读不出时（开发树坏了），开关退回
下面这份代码缺省，清单为空——**清单为空时收件箱如实说「清单没读到」，不瞎判**。
"""

from __future__ import annotations

import copy
import sys
import threading

#: 开关的代码层缺省（清单本身只在模板里，不在这里抄第二份）
INBOX_DEFAULTS: dict = {
    "spec_version": 1,
    "items": {},
    "synonyms": {},
    "packaging_words": {},
    "text_patterns": {},
    "form_draft_keys": {},
    # 否定的命中翻成哪个选项（与模板同值；老机器数据盘上那份没有这一段时照这份）
    "negations": {"mark": "不打任何钢化标", "gas": "否", "heat_soak": "否", "rebate": "否",
                  "shape": "否", "cnc": "否", "fly_edge": "否", "temper": "不钢化",
                  # 2026-10-21 下单信息表（新）加的「否 / 是」那几项
                  "raw_glass": "否", "price": "无", "frit": "否", "laminated": "否", "insulated": "否",
                  "adhesive_frame": "否", "u_channel": "否", "packaging": "铁架裸片"},
    "infer": {"absent_heat_soak_means_no": True, "absent_coating_means_none": True},
    "ai": {"enabled": True, "model": "qwen3.8-flash", "thinking": False,
           "auto_read_days": 14, "max_chars_per_file": 12000, "max_chunks_per_file": 4,
           "max_files_per_pass": 20,
           # 图纸也交给 AI 读（2026-10-11，`ai_read.READ_DRAWINGS` 同值）：DWG / DXF 转成文字清单、矢量图纸 PDF 读文字层
           "read_drawings": True,
           # 读之前自动摆正（2026-10-14，`ai_read.AUTO_ORIENT` / `ORIENT_SCAN_PAGES` 同值，`bll/formats/auto_orient`）：
           # 有文字层的页按字的方向判（不花钱），扫描页与图片问视觉模型（一份 PDF 最多问这么多页）
           "auto_orient": True, "orient_scan_pages": 5},
    # continue_after_s / retry_after_min：2026-10-05「全查并补漏」（`activity/inbox_board`）；改了不让列着的单整批重算
    # （只管调度：`service.global_tag` 一律把这两格剔出指纹，填什么值都一样）
    "scan": {"max_orders": 30, "continue_after_s": 5, "retry_after_min": 10},
    # 订单状态按阶段重做（2026-10-24，`bll/inbox/status_sync.TOPPING_UP_BELOW` 同值）：标「信息收集完全」之前，
    # 算缺的项少于这个数就自动写「信息补充中」。进指纹（改了门槛列着的单整批重算一遍，这是要的）
    "status": {"topping_up_below": 5},
    # 工厂能不能做由 AI 照知识库判（2026-10-15，`bll/inbox/capability_ai.DEFAULTS` 同值）
    # review_rows（2026-10-19 工艺审核，`bll/inbox/process_review.DEFAULTS` 同值）：AI 把知识库读成参数表、程序逐片判
    "capability": {"enabled": True, "model": "", "max_rows_per_product": 30, "knowledge_chars": 8000,
                   "review_rows": True, "review_model": "", "review_runs": 2},
    # 客户加工标准对国标（2026-10-25，`bll/inbox/standards.DEFAULTS` 同值）
    "standards": {"enabled": True, "model": "", "max_chars": 20000, "max_clauses": 30, "top_k": 2,
                  "excerpt_chars": 500, "batch": 8},
    # 客户加工要求对内控标准（2026-11-08，`bll/inbox/internal_std.DEFAULTS` 同值）
    "internal_std": {"enabled": True, "model": "", "full_chars": 24000, "top_k": 3, "excerpt_chars": 800,
                     "max_lines": 40, "batch": 12},
    # 散件审单（2026-11-08，`bll/inbox/loose.py` 同值）：一次最多审几份、后台一批读几份（与哪一单的结论都无关，不进指纹）
    "loose": {"max_files": 20, "chunk_files": 5},
    # 收件规则（2026-10-04，`bll/inbox/policy.py`）：「以后都不算缺」窗里「条件」那一格摆哪几项（这一单已着落的值）。
    # 判不得的项（never）与依赖数上限（max_dependents）**不在这份缺省里**：写在 `policy.NEVER` /
    # `policy.MAX_DEPENDENTS`（代码常量）。数据盘那份只许往里加——never 取并集、max_dependents 只认更严的——
    # 一台机器写一行 `relax: {never: []}` 就放行「加工」的话，那台存进公司库的人工判断在别的机器上又判没用上。
    "relax": {"class_keys": ["process", "transport"]},
}

PLANT_DEFAULTS: dict = {}

#: 2026-10-14 之前随程序发的那份清单里、这一版改了缺省的那几项**原样**（2026-09-28 起 items 那一段一个字没变过，
#: 历次提交逐版比过）。
#:
#: 为什么要它：`tools/first_run_setup.py` 装机时把每份模板抄成 `_internal/config/inbox.yaml`、之后从不覆盖，
#: 数据盘上也有人整份抄过模板——那一份里这几项写的还是老缺省（加工选项 `required: true`），逐键盖到新模板上，
#: 新版「加工选项缺省可不填」在升级上来的机器上就一行都不生效（CLAUDE.md 反复记过的「升级机器读不到」那个坑的变体：
#: 这次不是读不到新的一段，是旧的一段盖住了新的值）。所以**一项写得和这里逐字一样的，当成「抄来的、没人改过」**，
#: 照新模板；人真改过（哪怕只改了一个字）的照人的来。同 `bll.config.is_legacy_eye_offset` 那条判据的路子。
LEGACY_ITEMS: dict = {
    "product_detail": {"qno": 5, "label": "产品明细", "kind": "file", "required": True},
    "sizes": {"qno": 6, "label": "尺寸", "kind": "file", "required": True},
    "process": {"qno": 8, "label": "加工", "kind": "choice",
                "options": ["普通单片", "钢化单片", "夹层", "中空", "夹层中空"], "required": True, "multi": True},
    "edge": {"qno": 10, "label": "磨边", "kind": "choice", "options": ["精磨四边", "粗磨四边", "其他"],
             "required": True},
    "shape": {"qno": 11, "label": "是否异形", "kind": "choice", "options": ["是（附图纸）", "否"], "required": True},
    "cnc": {"qno": 13, "label": "钻铣 / 加工中心", "kind": "choice", "options": ["是（附图纸）", "否"],
            "required": True},
    "mark": {"qno": 16, "label": "马克", "kind": "choice",
             "options": ["打CCC", "打CCC+代码", "打客户自带标", "不打任何钢化标"], "required": True,
             "when": {"process": ["钢化单片", "夹层", "中空", "夹层中空"]}},
    "heat_soak": {"qno": 19, "label": "是否均质", "kind": "choice", "options": ["是", "否"], "required": True,
                  "multi": True, "when": {"process": ["钢化单片", "夹层", "中空", "夹层中空"]}},
    "fly_edge": {"qno": 20, "label": "飞边", "kind": "choice", "options": ["是（附图纸）", "否"], "required": True,
                 "when": {"process": ["夹层", "中空", "夹层中空"]}},
    "gas": {"qno": 23, "label": "充气", "kind": "choice", "options": ["氩气", "否", "其他"], "required": True,
            "multi": True, "when": {"process": ["中空", "夹层中空"]}},
    "sealant": {"qno": 24, "label": "封胶", "kind": "choice", "options": ["黑色结构胶", "其他"], "required": True,
                "when": {"process": ["中空", "夹层中空"]}},
    "seal_depth": {"qno": 25, "label": "胶深（结构胶+铝隔条）", "kind": "text", "required": True,
                   "when": {"process": ["中空", "夹层中空"]}},
}


#: 照随程序发过的某一版模板原样抄来的、要认出来当没写的那几段（2026-10-21；同 `tools/make_inbox_legacy.SECTIONS`）
LEGACY_SECTIONS = ("items", "synonyms", "negations", "packaging_words", "text_patterns", "form_draft_keys")


def legacy_fingerprint(value) -> str:
    """一格的指纹（键排好序的 JSON 的 sha1 前 16 位）；与 `tools/make_inbox_legacy.fingerprint` 同一个算法。"""
    import hashlib
    import json

    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _shipped() -> dict:
    try:
        from bll.inbox.legacy_template import SHIPPED

        return SHIPPED if isinstance(SHIPPED, dict) else {}
    except Exception:  # noqa: BLE001 - 生成的那份坏了：退回只认手写的 `LEGACY_ITEMS`
        return {}


def _drop_legacy(cfg: dict) -> dict:
    """数据盘 / 安装目录那份清单里，逐字是随程序发过的某一版的那几格拿掉（当没写、照新模板）。不改 `cfg`。

    2026-10-14 起只认手写的 `LEGACY_ITEMS`（那 12 项的 09-28 原样）；2026-10-21 照下单信息表（新）改清单时，
    改的不止那 12 项（钢化不再挂在「加工」下面、胶片挂到「夹层」下面、表单的「中空铝条」归到「中空铝条颜色」……），
    同义词、表单键映射也改了——抄来的老模板逐键盖上去，新清单在升级上来的机器上就一行都不生效。现在按
    `bll/inbox/legacy_template.SHIPPED`（`tools/make_inbox_legacy.py` 从 git 里每一版模板生成的指纹）认：
    清单那几段（`LEGACY_SECTIONS`）里，哪一格和随程序发过的某一版逐字一样，就当是装机那天抄来的。
    人改过一个字的照人的来（同 `is_legacy_eye_offset` 的路子）。"""
    if not isinstance(cfg, dict):
        return cfg
    shipped = _shipped()
    out = None
    for section in LEGACY_SECTIONS:
        part = cfg.get(section)
        if not isinstance(part, dict):
            continue
        known = shipped.get(section) or {}
        kept = {}
        for key, value in part.items():
            prints = known.get(str(key)) or ()
            if prints and legacy_fingerprint(value) in prints:
                continue
            if section == "items" and key in LEGACY_ITEMS and value == LEGACY_ITEMS[key]:
                continue
            kept[key] = value
        if len(kept) != len(part):
            if out is None:
                out = dict(cfg)
            out[section] = kept
    return cfg if out is None else out


def _drop_legacy_items(cfg: dict) -> dict:
    """老名字（2026-10-14 只认 `items`）：现在转给 `_drop_legacy`，几段一起认。"""
    return _drop_legacy(cfg)


def _merge(base: dict, over: dict) -> dict:
    """逐键深合并：字典接着往里合，其余（含列表）整格替换；`None` 不盖（= 这一格没写）。"""
    out = copy.deepcopy(base)
    for key, value in (over or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        elif value is not None:
            out[key] = copy.deepcopy(value)
    return out


def _layered(stem: str, defaults: dict, cfg: dict | None) -> dict:
    from bll import config as _cfg

    try:
        template = _cfg.load_template_yaml(stem)
    except Exception:  # noqa: BLE001 - 模板读坏不该让收件箱崩
        template = {}
    if cfg is None:
        try:
            loader = _cfg.load_inbox_config if stem == "inbox" else _cfg.load_plant_config
            cfg = loader()
        except Exception:  # noqa: BLE001
            cfg = {}
    merged = _merge(defaults, template if isinstance(template, dict) else {})
    if stem == "inbox" and isinstance(cfg, dict):
        cfg = _drop_legacy(cfg)
    return _merge(merged, cfg if isinstance(cfg, dict) else {})


def inbox_settings(cfg: dict | None = None, *, company: bool = True) -> dict:
    """现在生效的 inbox 配置。`cfg` 给了就用它盖在模板上（测试用），不给就现读（铁律 4）。

    `company`（2026-10-14 收件检查项）：不给 `cfg` 时，再把这家公司在清单上改的那一层（新加的项、停用的项，
    `bll/inbox/custom_items`，`policy.load` 读库时记下的那一份）盖上去——收件箱、补答窗、不算缺小窗、「AI 规矩」页签
    看到的是同一份清单。`company=False` = 只要模板 + 数据盘那份（`policy.load` 拿它当底重建那一层）。
    给了 `cfg` 时不盖（测试按自己给的那份清单判，不沾别的用例读库时记下的那一层）。"""
    base = _layered("inbox", INBOX_DEFAULTS, cfg)
    if cfg is not None or not company:
        return base
    from bll.inbox import custom_items

    layer = custom_items.current()
    return custom_items.apply(base, layer) if layer is not None else base


def plant_settings(cfg: dict | None = None) -> dict:
    """现在生效的 plant 配置（同上）。"""
    return _layered("plant", PLANT_DEFAULTS, cfg)


# ---------------------------------------------------------------- 工厂能力：顺手去公司服务器取一次

#: 数据盘上还没有 plant.yaml 时要不要顺手去公司服务器取（测试里关掉，同 `bll/company.FETCH_ENABLED`）
PLANT_FETCH_ENABLED = True
_plant_lock = threading.Lock()
_plant_tried = False
_plant_said = ""


def ensure_plant() -> str:
    """工厂能力按公司下发（2026-09-29，`bll/auth/provision._BUNDLE` 第六份）。已经登录过、升级上来的机器
    数据盘上还没有这一份，第一次跑收件箱时在这里补上，不用人去点「刷新配置」。

    **会走网络（时限 5 秒），只许在后台线程里调**（`activity/inbox_board.InboxWorker.run`）；
    界面线程上那几处同步重算（补答之后、`put_result`）照现有的读，不等它。一个进程只试一次：
    取不到就记下原因，返回那句话（取到了 / 不用取 = 空串）。"""
    global _plant_tried, _plant_said
    if not PLANT_FETCH_ENABLED:
        return ""
    try:
        from bll import config as _cfg

        if (_cfg.user_config_dir() / "plant.yaml").is_file():
            return ""
    except Exception:  # noqa: BLE001 - 判不了在不在就当在，不去敲服务器
        return ""
    with _plant_lock:
        if _plant_tried:
            return _plant_said
        _plant_tried = True
        try:
            from bll.auth.provision import fetch_plant_profile

            ok, said = fetch_plant_profile()
        except Exception as exc:  # noqa: BLE001 - 取不到就当没有
            print(f"[inbox] 去服务器取工厂能力出错：{exc!r}", file=sys.stderr, flush=True)
            ok, said = False, "去公司服务器取工厂能力时出错了。"
        _plant_said = "" if ok else said
        return _plant_said


def plant_fetch_said() -> str:
    """这个进程里去服务器取工厂能力没取到的原因（取到了、没去取都是空串）。"""
    return _plant_said


def reset_plant_fetch() -> None:
    """让下一次 `ensure_plant` 重新去取（测试用；登录 / 刷新配置换了这一份之后也调）。"""
    global _plant_tried, _plant_said
    with _plant_lock:
        _plant_tried = False
        _plant_said = ""
