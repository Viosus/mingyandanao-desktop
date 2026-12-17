"""随包发的配置模板里，每一格都得有程序读（2026-10-04 卡顿与瘦身 D13，用户「全部按建议删」）。

为什么要有这道闸门：`tools/first_run_setup.py` 装机时把 `config/*.example.yaml` 整份铺成真配置，
`update_ui_config` 第一次写的时候又把整份 ui 模板抄进用户的 ui.yaml——模板里一格没人读的旋钮，
会被抄到每一台工厂机器上，人去改它什么都不会发生（`pricing.enabled` 写着「报价功能总开关」，
关了照样报价）。铁律 4 的反面：**转了没反应的旋钮比没有旋钮糟**。这一轮删掉了 13 格，这条测试
不让下一格再混进来。

判据（静态的，宁可放过不可误报）：
- 一格的键名（叶子）要在程序代码（`activity/ bll/ ui/ main.py`）里以字符串字面量出现过，
  **而且不能只出现在字典字面量的键位置**（`"x": 值`）——只写在一份缺省字典里、没有任何
  `.get("x")` / `["x"]` / 键名元组去取它，等于没人读；
- 只往下走「键全是标识符」的那一层；键是数据的映射（设备清单、规则名 → 正则）不往下走，
  它们是被循环读的，不是一格一格取的；
- 叶子名在别处被读过就算过——它管不住「同名的键在 A 段有人读、在 B 段没人读」。那一类由下面的
  `GONE` 墓碑名单逐格钉死，这一轮删的那几格都在里面（`enabled` / `width` 这种名字全仓到处都是）。

`tools/` 不算程序代码：工厂机器上不跑它们，只靠 `tools/` 才有人读的键（`paths.yaml` 的 `web_release`）
单列在放行名单里，写明为什么。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
_IDENT = re.compile(r"[A-Za-z_][\w-]*\Z")

#: 这几条路径以下的键是**数据**（被循环读），不是一格一格的旋钮，不往下查。
DATA_MAPS = {
    ("inbox", "text_patterns"): "规则名 → 正则，bll/inbox/evidence.py 整张循环",
    ("plant", "equipment"): "设备 → 参数清单，bll/inbox/capability.missing_params 整张循环",
    ("formats", "pdf_excel", "font_map"): "PDF 字体名 → Excel 字体名，bll/formats/pdf_excel.load_params 整张并进去",
}

#: 放行名单：模板里有、程序代码里没人读，但有理由留着的格子。每一条都写明为什么。
ALLOWED_UNREAD = {
    ("llm",): "llm.yaml 由服务器整份下发覆盖，改模板到不了现场；text/vision.provider 是给人看的标签"
              "（模板自己的「换回 DeepSeek」那段说明要用）",
    ("paths", "web_release"): "只给开发机上的 tools/publish_release.py / publish_resume.py 读；"
                              "2026-09-15 发版前审定为随包发（空值写 TODO），test_publish_web 锁着",
    ("plant", "insulating", "spacer_types"): "plant.yaml 按公司由服务器下发，归 AI 收件箱（erpf-24）；"
                                             "间隔条种类是给以后「AI 引导内勤回答」的框架数据，留给那边定",
    ("knowledge", "search", "excerpt_chars"): "knowledge.yaml 归 erpf-24（search 整段不许删，2026-10-04 交代）",
    ("knowledge", "search", "python_scan_max_rows"): "同上，归 erpf-24",
}

#: 墓碑：这些格子 2026-10-04 起不许再出现在模板里（叶子名太常见，上面那道判据管不住它们）。
GONE = (
    # 2026-12-17 第四笔 B4b：「不做了」交模型判（填表那一问交回 not_made），按词认的那几张词表没人读了
    ("formats", "cancelled_pieces", "cancel_words"),
    ("formats", "cancelled_pieces", "process_words"),
    ("formats", "cancelled_pieces", "notch_words"),
    ("formats", "cancelled_pieces", "irregular_words"),
    ("formats", "cancelled_pieces", "hole_words"),
    ("formats", "cancelled_pieces", "clamp_words"),
    ("formats", "cancelled_pieces", "curve_words"),
    ("formats", "cancelled_pieces", "round_words"),
    # 2026-12-15 第三笔：Excel 表里哪一行是没写宽高的玻璃交给模型认（`bll/formats/table_rows`），这一整段词表没人读了
    ("check_rules", "unsized_rows"),
    # 2026-11-24 需方昵称那道闸收紧：词表换成只认单位名的 entity_words（老词表里的行业字让昵称漏过去）
    ("formats", "verify", "company_words"),
    # 2026-11-05 待办三端互通：会后待办不再逐家客户翻回看，一次 GET /api/todos 取全部
    ("brain", "todos", "max_customers"),
    ("brain", "todos", "refresh_minutes"),
    ("pricing", "enabled"),
    ("pricing", "auto_quote"),
    ("pricing", "rule_kinds"),
    ("ui", "chat", "dock_width"),
    ("ui", "chat", "right_panel"),
    ("ui", "window"),
    ("app", "company_name"),
    ("app", "font_scale"),
    ("remark_slots", "flow_steps"),
    ("sources", "scan", "hash_limit_mb"),
    ("check_rules", "locate", "pdf"),
    ("check_rules", "presentation", "verdict"),
    ("check_rules", "presentation", "digest"),
    # 2026-10-04 第五波：「沟通记录」页签随 D2 删了，customer_overview.chat_limit 跟着删，这一格没人读了
    ("app", "workbench", "chat_limit"),
    # 2026-10-04 第五波：「导入聊天记录」整条删了，读标记词表的 chat_records.type_markers 跟着删
    ("app", "workbench", "chat_import"),
    # 2026-10-10 参考资料的段改按 token 估（search.chunk_tokens）；import.max_chunk_chars 从没人读过；
    # embedding.enable_over_pages 是「第三期按触发条件再开」的占位，向量接上之后没有这个条件了
    ("knowledge", "search", "chunk_chars"),
    ("knowledge", "import", "max_chunk_chars"),
    ("knowledge", "embedding", "enable_over_pages"),
    # 2026-10-23 只用订单号：不再出 LS 临时号，出号那几格没人读了
    ("app", "order_no", "prefix"),
    ("app", "order_no", "date_format"),
    ("app", "order_no", "seq_digits"),
    ("app", "order_no", "separator"),
    ("app", "order_no", "lock_timeout_s"),
    # 2026-11-28 像不像玻璃编号收成一份（bll/dwg/glass_no.py，读 pieces 段那几格）：features 段自己那一条没人读了
    ("dwg", "features", "label_pattern"),
    # 2026-12-17 写法整理不再按关键词挑行、整份原件交给模型（给多少跟填表那一步一样），摘句的行数字数上限没人读了
    ("formats", "wording", "source_lines"),
    ("formats", "wording", "source_chars"),
)


def _app_code() -> str:
    files = [ROOT / "main.py"]
    for d in ("activity", "bll", "ui"):
        files += sorted((ROOT / d).rglob("*.py"))
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files)


def _templates() -> dict:
    out = {}
    for f in sorted(CONFIG.glob("*.example.yaml")):
        out[f.name.split(".")[0]] = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    return out


def _walk(node, path):
    """(路径, 值)：只往下走键全是标识符的那一层，数据映射不往下走。"""
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        here = path + (str(key),)
        yield here, value
        if here in DATA_MAPS:
            continue
        if isinstance(value, dict) and all(_IDENT.match(str(k)) for k in value):
            yield from _walk(value, here)


def _is_read(leaf: str, code: str) -> bool:
    """叶子名以字符串字面量出现过，而且至少有一处不是字典字面量的键（`"x":`）。"""
    pat = re.compile(r"""(["'])""" + re.escape(leaf) + r"""\1(?!\s*:)""")
    return bool(pat.search(code))


def _allowed(path) -> bool:
    return any(path[:len(p)] == p for p in ALLOWED_UNREAD)


def unread_keys(templates: dict, code: str) -> list:
    out = []
    for stem, data in templates.items():
        for path, _value in _walk(data, (stem,)):
            leaf = path[-1]
            if not _IDENT.match(leaf) or _allowed(path):
                continue
            if not _is_read(leaf, code):
                out.append(".".join(path))
    return out


def _has(templates: dict, path) -> bool:
    node = templates
    for part in path:
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def test_every_template_key_is_read_by_the_app() -> None:
    dead = unread_keys(_templates(), _app_code())
    assert not dead, ("模板里这几格程序代码里没人读（转了没反应的旋钮比没有旋钮糟）："
                      f"{dead}——要么接上，要么删掉；确有理由留着就写进 ALLOWED_UNREAD 并写明为什么")


def test_the_checker_catches_a_planted_dead_knob() -> None:
    """闸门自己得会响：造一格谁都不读的键，它必须点名；只写在缺省字典键位上的也算没人读。"""
    templates = {"demo": {"zz_nobody_reads_this": 1, "nested": {"zz_deep_dead": 2}}}
    code = 'DEFAULTS = {"zz_nobody_reads_this": 1}\nx = cfg.get("nested")\n'
    assert unread_keys(templates, code) == ["demo.zz_nobody_reads_this", "demo.nested.zz_deep_dead"]
    code += 'y = cfg.get("zz_nobody_reads_this")\nz = sec["zz_deep_dead"]\n'
    assert unread_keys(templates, code) == []


def test_the_retired_knobs_stay_out_of_the_templates() -> None:
    templates = _templates()
    back = [".".join(p) for p in GONE if _has(templates, p)]
    assert not back, f"这几格 2026-10-04 删过（D13：程序从不读），又回到模板里了：{back}"


def test_allow_and_data_lists_do_not_rot() -> None:
    """放行名单与数据映射名单里的每一条都还在模板里——删了格子就把名单上那条一起删。"""
    templates = _templates()
    stale = [".".join(p) for p in list(ALLOWED_UNREAD) + list(DATA_MAPS) if not _has(templates, p)]
    assert not stale, f"名单里这几条模板里已经没有了：{stale}"


def test_paths_config_is_read_only_and_keeps_web_release() -> None:
    """`paths` 退出可写白名单：两个写函数 2026-09-15 起就没人调（导出目录固定 <data_root>/exports）。
    读函数留着——发版脚本读 web_release。"""
    from bll import config as cfg

    assert "paths" not in cfg._WRITABLE  # noqa: SLF001
    assert not hasattr(cfg, "save_paths_config") and not hasattr(cfg, "update_paths_config")
    assert callable(cfg.load_paths_config)
    template = _templates()["paths"]
    assert set(template) == {"web_release"}


def test_pdf_font_has_no_config_knob_but_keeps_its_fallbacks() -> None:
    """`pdf_font_path` 删了（指向本机文件的配置项，2026-09-15 用户「指向本地目录的配置全不留」）；
    Windows 自带的三种字体与 reportlab 内置宋体两级兜底还在。"""
    from bll.formats import pdf_cn

    src = (ROOT / "bll" / "formats" / "pdf_cn.py").read_text(encoding="utf-8")
    assert "load_paths_config" not in src and not hasattr(pdf_cn, "_configured_font")
    # 图纸转 PDF 那边同一个判据（2026-10-04 收尾）：整个 bll 里不许再有人读这一格
    readers = [str(p.relative_to(ROOT)) for p in (ROOT / "bll").rglob("*.py")
               if '"pdf_font_path"' in p.read_text(encoding="utf-8")
               or "'pdf_font_path'" in p.read_text(encoding="utf-8")]
    assert not readers, readers
    from bll import fonts

    names = [name for name, _said in fonts.WINDOWS_FONTS]       # 2026-10-26 起候选收在 bll/fonts.py，pdf_cn 转调
    assert names == ["simhei.ttf", "msyh.ttc", "simsun.ttc"] and "fonts.cjk_font_files()" in src
    assert "STSong-Light" in src
