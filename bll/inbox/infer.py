"""AI 收件箱的推断规则（2026-09-28）。**只由代码按写明的规则推**（铁律 1），模型不推。

每条推断都带 `rule`（界面悬停里写的依据），状态恒为「可推断」、要人点确认。两类：
- **按工艺标准推**（`fallback=False`）：与原文对不上就是真冲突，要营运去问——
  · `12A` 不带 R → 不充气：工艺文档原话「R 代表充氩气，不充则不写」；
  · 写了 Low-E 没写几银 → 单银：工艺文档原话「括号中没有写，默认单银 low-e」（缺省值读 plant.yaml）。
- **兜底**（`fallback=True`）：只在没有更硬的来源时才用，不与别的来源比冲突——
  · 客户资料里的电话 / 地址 / 业务员 → 联系人电话 / 送货地址 / 业务员（那是公司的，未必是这一单的）；
  · 配置与加工要求里都没提均质 → 不均质（「是否均质」必答时才推，2026-10-14 起它缺省可不填）；
    配置里没有 Low-E / 镀膜 → 无镀膜（开关在 inbox.yaml 的 `infer`）；
  · 这一单名下有图纸文件 → 各「附图纸」项（是不是那一种图要人看）。
"""

from __future__ import annotations

from bll.inbox import glass_spec
from bll.inbox.checklist import INFERRED, Evidence
from bll.inbox.evidence import OrderData, config_groups, drawing_files

_DRAWING_ITEMS = ("shape_drawing", "cnc_drawing", "fly_edge_drawing", "mark_drawing",
                  # 2026-10-21 下单信息表（新）：彩釉图案「其他」、粘附框、装U槽也要附图纸
                  "frit_drawing", "adhesive_frame_drawing", "u_channel_drawing")


def _required(settings: dict, key: str) -> bool:
    """这一项在这份清单上是不是必答（停用了 = 不在清单上 = 否）。"""
    raw = ((settings or {}).get("items") or {}).get(key)
    return isinstance(raw, dict) and bool(raw.get("required", True))


def infer(data: OrderData, found: list[Evidence], settings: dict, plant: dict,
          configs: list | None = None) -> list[Evidence]:
    """按规则推出来的证据。`found` = 已经收到的（零模型 + 模型读的 + 人填的都算）。

    `configs`：没有料单时 AI 读到的产品配置（`ai_read.product_configs`，2026-10-15）——按配置推的那几条
    （不带 R 不充气、Low-E 没写几银按单银、没镀膜）照料单那样也在它们上面推，出处写读的是哪份文件。"""
    have = {e.key for e in found}
    switches = settings.get("infer") or {}
    out: list[Evidence] = []

    lowe_default = str(((plant or {}).get("raw_glass") or {}).get("lowe_default_coat") or "单银")
    groups = config_groups(data.lines or [])
    per_config = [(config, dict(kind=INFERRED, source="料单 · 玻璃配置", quote=config, scope=config, lines=len(group)))
                  for config, group in groups]
    if not data.lines:
        for c in configs or []:
            per_config.append((c["config"], dict(kind=INFERRED, source=c["source"], quote=c["config"],
                                                 scope=c["config"], lines=int(c["lines"] or 0), file_id=c["file_id"],
                                                 by_model=bool(c["by_model"]))))
    for config, base in per_config:
        spec = glass_spec.read(config)
        if spec.unreadable:
            continue
        if spec.spacers and not any(s.argon for s in spec.spacers):
            shown = "、".join(s.raw for s in spec.spacers)
            out.append(Evidence("gas", "否", rule=f"配置写「{shown}」不带 R；工艺标准：R 代表充氩气，不充则不写",
                                **base))
        if any(p.coat == "?" for p in spec.panes):
            out.append(Evidence("coating", f"{lowe_default}Low-E", aspect="silver",
                                rule=f"配置写了 Low-E 没写几银；工艺标准：没写默认{lowe_default}", **base))
        if not spec.has_coating and switches.get("absent_coating_means_none", True):
            out.append(Evidence("coating", "无镀膜", fallback=True,
                                rule="这种配置里没有 Low-E / 镀膜", **base))

    # 「是否均质」可不填时（2026-10-14 起缺省）不推：没提就是没提，推一个「否」挂在可推断里等人确认，正是用户说的
    # 「默认不会提醒」的反面。改成必答 / 重要的厂照旧推
    if per_config and "heat_soak" not in have and switches.get("absent_heat_soak_means_no", True) \
            and _required(settings, "heat_soak"):
        out.append(Evidence("heat_soak", "否", kind=INFERRED, fallback=True,
                            source="料单 · 玻璃配置" if groups else "产品配置",
                            rule="配置与加工要求里都没提均质"))

    cu = data.customer or {}
    phone = "、".join(dict.fromkeys(str(cu[k]).strip() for k in ("mobile", "phone") if str(cu.get(k) or "").strip()))
    if phone:
        who = str(cu.get("contact") or "").strip()
        out.append(Evidence("contact_phone", f"{who} {phone}".strip(), kind=INFERRED, fallback=True,
                            source="客户资料", rule="客户资料里的电话，未必是这一单的联系人"))
    if str(cu.get("address") or "").strip():
        out.append(Evidence("delivery_address", str(cu["address"]).strip(), kind=INFERRED, fallback=True,
                            source="客户资料", rule="客户资料里的地址，未必是这一单的送货地"))
    if str(cu.get("salesman") or "").strip():
        out.append(Evidence("salesman", str(cu["salesman"]).strip(), kind=INFERRED, fallback=True,
                            source="客户资料", rule="客户资料里登记的业务员，未必是这一单的"))

    drawings = drawing_files(data)
    if drawings:
        names = "、".join(data.file_name(f.get("id")) for f in drawings[:3])
        more = f" 等 {len(drawings)} 份" if len(drawings) > 3 else ""
        for key in _DRAWING_ITEMS:
            out.append(Evidence(key, f"{names}{more}", kind=INFERRED, fallback=True, source="这一单的图纸",
                                file_id=drawings[0].get("id"),
                                rule=f"这一单名下有 {len(drawings)} 份图纸，是不是这一种图要人看"))
    return out
