"""一次转换里「已经定下来的事」，给每一步模型调用共用（2026-10-06，整理链路上下文遗忘整改第 2 段）。

由来：用户「担心整理功能由于是程序，会存在架构不足，以至于经常性发生上下文遗忘的问题」。逐段查下来，
一次转换（合同 / 订单 / 对账单）最多 6 次模型调用：抄录 → 图纸先整理 → 填表 → 复查 → 改 → 再查。
**病根是同一个：每一步都从缓存的原文各自重拼提示词，各挑各的规则、各截各的字数。**
最凶的一处：填表那一步被告知「临时信息与文件冲突时以临时信息为准」，复查那一步却只拿到规则库的条目——
于是按临时信息填的格被复查判成「没守住」，改那一步改回原件的值，而核改法的那道闸门看到「原件里逐字有」就放行了。
人这一次明确写下的更正，就这样被链路自己抹掉，而且一句话都不说。

这里收的是**跨步骤必须一致的那几样**，由填表那一步建一次、往后传：
- `precedence_lines()`：程序定的先后（图纸那几条、混合时以料单为准、以临时信息为准），**与填表提示词同源渲染**
  （直接取 `ai_form` 里那几个规则块，不另写一份——两处各写一份的下场是改了一处另一处还旧着）；
- `notes_cells(obj)`：模型交回的结果里，哪几格能证明是按临时信息填的（判据 `content._notes_judge`，确定性，不问模型）
  ——复查改不回这几格；
- `probe()`：按客户挑规则时拿去找客户名的那段字：临时信息排最前、每份文件各取开头一段。原先只看全文前 2 万字，
  客户名只写在临时信息或第 2、3 份文件里时，那家的规则带不上。单份、没有临时信息时**逐字等于原文**（老行为不变）。

纯 bll、零 Qt、不联网、不落库；只在这一次转换的内存里活着（`test_notes_are_never_stored` 那条口径不变）。
"""

from __future__ import annotations

from dataclasses import dataclass

from bll.formats.content import Content, _notes_judge, split_notes

#: 拿去找客户名时，每份文件的开头取多少字（客户名、抬头几乎都在开头）
PROBE_HEAD_CHARS = 4000


@dataclass
class ConversionContext:
    content: Content
    layout_key: str = ""
    #: 临时信息旁边有文件的字（`content.notes_beside_files`）
    beside_notes: bool = False
    #: 原文来自 CAD 图纸（且没有走「图纸先单独过一层」）
    drawing: bool = False
    #: 图纸先单独过了一层，这一层拿到的是「料单 + 图纸信息」
    mixed: bool = False
    #: 逐片明细由程序直接从 Excel 读
    by_program: bool = False
    #: 这个人对这种单据的「我的记忆」（`bll/knowledge/memory.Picked`，2026-10-06）；没登录 / 没有 = None
    memory: object = None
    #: 临时信息里另有「审单详情里人定的」那一段（2026-12-12，`content.notes_decided`）：先后里多那一条 `ai_form._DECIDED_RULE`
    decided: bool = False

    def memory_text(self) -> str:
        """偏好那几条摆成的一段（进提示词）。常用值不在这里——它们从不发给模型，只用来预填空格。"""
        if self.memory is None or not getattr(self.memory, "prefs", None):
            return ""
        from bll.knowledge.memory import FORMAT_HEAD, render

        return render(self.memory.prefs, FORMAT_HEAD)

    def memory_values(self) -> dict:
        return dict(getattr(self.memory, "values", {}) or {}) if self.memory is not None else {}

    def precedence_lines(self) -> str:
        """程序定的先后（与填表那一步给的同一份规则块）。没有临时信息、不是图纸、不是混合时为空串。"""
        from bll.formats import ai_form

        blocks = []
        if self.drawing:
            blocks.append(ai_form._DRAWING_RULES)
        if self.mixed:
            blocks.append(ai_form._MIXED_RULES)
        if self.beside_notes:
            blocks.append(ai_form.notes_rules(by_program=self.by_program, decided=self.decided))
        return ai_form._numbered(*blocks).strip() if blocks else ""

    def notes_cells(self, obj: dict) -> set[str]:
        """结果里能证明是按临时信息填的那几格：顶层键名，逐片的写成 `items[行].键`。

        「证明」= 值在临时信息里找得到、在文件那几份里找不到（`content._notes_judge` 的判据）。
        两边都有、两边都没有的一律不算——认不准宁可不护。"""
        if not self.beside_notes or not isinstance(obj, dict):
            return set()
        files, notes = split_notes(self.content)
        if not files.strip() or not notes.strip():
            return set()
        judge = _notes_judge(files, notes)
        out: set[str] = set()
        for key, value in obj.items():
            if key == "items":
                continue
            if isinstance(value, (str, int, float)) and not isinstance(value, bool) and judge(value):
                out.add(key)
        for r, row in enumerate(obj.get("items") or []):
            if not isinstance(row, dict):
                continue
            for key, value in row.items():
                if isinstance(value, (str, int, float)) and not isinstance(value, bool) and judge(value):
                    out.add(f"items[{r}].{key}")
        return out

    def probe(self) -> str:
        return probe_text(self.content)


def probe_text(content: Content, head_chars: int = PROBE_HEAD_CHARS) -> str:
    """按客户挑规则时找客户名的那段字。单份、没有临时信息时就是原文本身（老行为一个字不变）。

    几份并在一起或带临时信息时：临时信息整段排最前，再接每一份文件开头的 `head_chars` 字，
    最后接上原文——`assemble` 只看前 `probe_chars`（缺省 2 万）字，这样排，客户名写在临时信息里、
    或写在第 3 份文件抬头上的，都落在它看得到的那一截里。"""
    text = content.text or ""
    parts = list(getattr(content, "parts", None) or [])
    _files, notes = split_notes(content)
    if len(parts) <= 1 and not notes.strip():
        return text
    heads = []
    from bll.formats.content import NOTES_METHOD

    for p in parts:
        if getattr(p, "method", "") == NOTES_METHOD:
            continue
        if (p.text or "").strip():
            heads.append(p.text[:head_chars])
    return "\n\n".join(x for x in ([notes] + heads + [text]) if x.strip())
