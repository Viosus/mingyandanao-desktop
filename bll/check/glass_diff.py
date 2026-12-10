"""两份单据上同一个编号的玻璃是不是同一种（2026-12-05，规则 `box-glass-diff`）。

由来
----
用户 2026-12-05 拍板把术语库接进「核对逐片比配置」。老的那条 `box-config-diff` 是**逐字比**两边的配置写法，
一直默认关着：料单写客户的写法、任务单写厂内的全称，同一片玻璃两边本来就不是同一串字，开了就刷屏
（`cross_box._config_diff` 文件头）。逐字比治不好这件事，所以另起一条按**结构**比的：

1. 两边的配置先过术语库（`bll/terms/library.expand_config`）：认得的代号写成标准写法——膜系号写成几银、
   厚度后面的代号写成颜色。认是哪家的写法看这一框自己的文字。
2. 再交给审单那一份读法（`bll/inbox/glass_spec.read`）读成 几片玻璃 / 几层胶片 / 几个中空层。
3. 比的是读出来的东西：片数与每片厚度、胶片层数与厚度种类、中空层数与宽度、充不充氩；每片的钢化程度、
   镀膜、颜色**两边都写了才比**——一边没写不是「不一样」，是一边笼统一边具体，不报。

口径（别改松）
--------------
- **有一边读不出就不比**，记进「没比成」，不猜（铁律 3）。
- 只说读出来的事实：「第 1 片厚度 8 对 10」，不说谁对谁错。
- 写法不同、读出来一样的（「8超白钢化+12A+8超白钢化」对「8mm超白钢化+12A+8mm超白钢化」）不报——这正是它和
  `box-config-diff` 的分别。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import re

RULE_ID = "box-glass-diff"

#: 读不到配置时的缺省（`config/check_rules.example.yaml` 的 `rules.box-glass-diff` 同值，用例钉着；
#: 装机那天铺出来的 check_rules.yaml 里没有这一段，别指望 YAML）
DEFAULTS = {"enabled": True, "severity": "warning", "max_report": 60}

#: 计数单位（报告「对上了」那一行）
UNIT = "个玻璃编号的配置"

_COLOR_RE = re.compile(r"超白|白玻|普白|普通白|浮法白|绿玻|灰玻|茶玻")
_COLOR_SAME = {"普白": "白玻", "普通白": "白玻", "浮法白": "白玻"}
#: 几银说清了的才互相比（「?」= 只写了 Low-E、「镀膜」= 只写了镀膜：比对方笼统，不算不一样）
_SILVERS = ("单银", "双银", "三银")
_TEMPER_ZH = {"全钢": "钢化", "半钢": "半钢化", "不钢化": "不钢化"}


def _mm(value) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(float(value or 0), 2)


def _color_of(raw: str) -> str:
    m = _COLOR_RE.search(str(raw or ""))
    return _COLOR_SAME.get(m.group(0), m.group(0)) if m else ""


def read(config: str, context: str = ""):
    """一串配置读成 `glass_spec.GlassSpec`（代号先照术语库写成标准写法；`context` = 这一框自己的文字）。"""
    from bll.inbox import glass_spec
    from bll.terms.library import expand_config

    return glass_spec.read(expand_config(config, context))


def differences(a, b) -> list[str] | None:
    """两份读好的配置（`read` 的结果）差在哪儿。回 None = 有一边读不出（没比成）；空表 = 是同一种玻璃。"""
    if a.unreadable or b.unreadable or not a.panes or not b.panes:
        return None
    out: list[str] = []
    if len(a.panes) != len(b.panes):
        out.append(f"玻璃 {len(a.panes)} 片对 {len(b.panes)} 片")
    else:
        for i, (pa, pb) in enumerate(zip(a.panes, b.panes), start=1):
            if abs(float(pa.thickness_mm or 0) - float(pb.thickness_mm or 0)) > 0.01:
                out.append(f"第 {i} 片厚度 {_mm(pa.thickness_mm)} 对 {_mm(pb.thickness_mm)}")
            if pa.temper and pb.temper and pa.temper != pb.temper:
                out.append(f"第 {i} 片 {_TEMPER_ZH.get(pa.temper, pa.temper)} 对 {_TEMPER_ZH.get(pb.temper, pb.temper)}")
            if pa.coat in _SILVERS and pb.coat in _SILVERS and pa.coat != pb.coat:
                out.append(f"第 {i} 片 {pa.coat} 对 {pb.coat}")
            ca, cb = _color_of(pa.raw), _color_of(pb.raw)
            if ca and cb and ca != cb:
                out.append(f"第 {i} 片 {ca} 对 {cb}")
    if len(a.films) != len(b.films):
        out.append(f"胶片 {len(a.films)} 层对 {len(b.films)} 层")
    else:
        for i, (fa, fb) in enumerate(zip(a.films, b.films), start=1):
            if fa.thickness_mm is not None and fb.thickness_mm is not None                     and abs(float(fa.thickness_mm) - float(fb.thickness_mm)) > 0.01:
                out.append(f"第 {i} 层胶片厚度 {_mm(fa.thickness_mm)} 对 {_mm(fb.thickness_mm)}")
            if fa.kind and fb.kind and fa.kind != fb.kind:
                out.append(f"第 {i} 层胶片 {fa.kind} 对 {fb.kind}")
    if len(a.spacers) != len(b.spacers):
        out.append(f"中空层 {len(a.spacers)} 个对 {len(b.spacers)} 个")
    else:
        for i, (sa, sb) in enumerate(zip(a.spacers, b.spacers), start=1):
            if sa.mm is not None and sb.mm is not None and abs(float(sa.mm) - float(sb.mm)) > 0.01:
                out.append(f"第 {i} 个中空层 {_mm(sa.mm)} 对 {_mm(sb.mm)}")
            elif bool(sa.argon) != bool(sb.argon):
                out.append(f"第 {i} 个中空层 {'充氩' if sa.argon else '没写充氩'} 对 {'充氩' if sb.argon else '没写充氩'}")
    return out


__all__ = ["RULE_ID", "DEFAULTS", "UNIT", "read", "differences"]
