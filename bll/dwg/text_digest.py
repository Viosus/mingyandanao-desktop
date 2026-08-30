"""把一张图纸读出的零散文字交给文本模型整理成结构化中文（v0.4 第 6 条后半）。

用户原话：「图内文字这个框也不要了，可以有一个"提取图内文字"的功能，
然后让 ai 去识别其中的文字，并整合格式」。

口径：
- **只整理不编造**（铁律 1/3）：提示词写死「原文里没有的一个字不许加，
  读不懂的归入其他并原样保留」；输出过 `sanitize_reply` 剥格式记号（铁律 5）。
- **超长如实截断**：真实图 01 有 1936 条文字，全部塞进上下文会超限。
  超过 `_MAX_TEXTS` 只送前面这些，并把「共 N 条只整理了前 M 条」写进说明
  ——绝不假装整理了全部。
- **整理稿是 AI 产物**，界面必须同时给「看原文」对照（调用方负责）。
- mock 模式（llm.yaml mock=true）返回演示样例，离线可测。
"""

from __future__ import annotations

#: 一次最多送多少条文字进模型（按 qwen-plus 32k 上下文估的保守值，
#: 参数放这里而不是 config——它跟着模型上下文走，不是业务限值）
_MAX_TEXTS = 800


def digest_texts(doc, *, cfg: dict | None = None) -> tuple[str, str]:
    """整理一张图的文字。返回 (整理稿, 补充说明)；失败时整理稿为空串。

    `doc` 是 `schemas.dwg.DrawingDoc`（texts 里是 TextEntity 列表）。
    """
    texts = [t.text.strip() for t in getattr(doc, "texts", []) if t.text.strip()]
    if not texts:
        return "", "这张图里没有读出任何文字，没什么可整理的。"

    clipped = texts[:_MAX_TEXTS]
    note = ""
    if len(texts) > _MAX_TEXTS:
        note = (f"这张图共有 {len(texts)} 条文字，本次只整理了前 {_MAX_TEXTS} 条"
                "（超出模型一次能读的量）。")

    drawing_nos = list(getattr(doc, "drawing_nos", []) or [])
    prompt = (
        "下面是从一张钢化玻璃加工图纸（DXF）里逐条读出的文字。"
        "请把它们整理成一份中文清单，分四类：\n"
        "一、图号与图名\n二、尺寸与标注\n三、玻璃配置与材料\n四、备注与其他\n"
        "规则：\n"
        "1. 只做归类与去重，**原文里没有的一个字不许加**；\n"
        "2. 读不懂的条目归入「四、备注与其他」并原样保留；\n"
        "3. 纯文字输出，不用任何 Markdown 记号；\n"
        "4. 同一条文字重复出现多次的，写一次并注明出现次数。\n"
        + (f"（已识别的图号供参考：{'、'.join(drawing_nos[:20])}）\n" if drawing_nos else "")
        + "\n图内文字：\n" + "\n".join(f"- {t}" for t in clipped)
    )

    from bll.ai.llm_client import LlmError, chat
    from bll.ai.sanitize import sanitize_reply

    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, temperature=0.0)
    except LlmError as exc:
        return "", str(exc)

    digest = sanitize_reply(result.content or "").strip()
    if not digest:
        return "", "模型没有返回整理结果，请重试。"
    return digest, note
