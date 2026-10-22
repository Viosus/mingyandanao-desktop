"""玻璃配置的指纹匹配：认出「同一个产品的两种写法」。

2026-10-21 起判据搬进 `bll/quote_core/layers.py`（报价算法整包要带到销售服务端，读配置的判据只能有一份），
这里只转引原来的名字，调用方（核对、扫描件自检、金标准用例）一个不用改。

口径留档（2026-08-28 用真实样例实测发现）：料单与合同对**同一个产品**的写法不同，

    合同：8mm超白钢化+1.9PVB（透明）+8mm超白双银Low-E钢化+18Ar（结）+
          12mm超白Low-E钢化+18Ar（结）+12mm超白钢化【无飞边】
    料单：8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+
          12钢化夹层双中空玻璃

字面一个字都对不上，但**厚度序列一模一样**：8, 1.9, 8, 18, 12, 18, 12。指纹 = 厚度序列 + 特征词集合；
夹层按有没有胶片层判（合同不写「夹层」二字）。**歧义一律不猜**：多条候选全返回，由调用方拒绝并说清。
纯确定性，零 LLM。
"""

from __future__ import annotations

from bll.quote_core.layers import (  # noqa: F401  （转引原来的名字）
    FEATURE_WORDS,
    THICKNESS_RE as _THICKNESS_RE,
    describe_fingerprint,
    feature_words,
    fingerprint,
    is_laminated,
    match_by_fingerprint,
    same_product,
    thickness_sequence,
)
