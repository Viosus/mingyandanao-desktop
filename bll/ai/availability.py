"""模型这会儿用不用得上——判据只此一处（2026-09-27）。

为什么要有这个函数
------------------
用户 2026-09-27 拍板：「核对界面右上角的按键可以砍到只有增加核对框，所有核对功能只要能有
ai 参与就默认用 ai 而非模块，模块只是辅助 ai。」于是核对页把文件拖进框那一拍要先问一句
「模型现在能叫吗」：能，就起 AI 那种工作线程（AI 先看、模块算数）；不能，就退回纯模块
并**用一句话说清为什么没用 AI**。在此之前「能不能叫模型」的判据散在两处——
`llm_client.llm_ready`（把 mock 当成可用，那是给全流程联调用的）与
`bll/check/ai_review.understand` 开头那几行早退（关掉 / mock / 读不到配置）——
两处各写一份，修一处漏一处（本仓 `pdf_scale.is_scale_pair` 那一对的教训）。
所以收成这一个函数：返回 (能不能, 不能的中文原因)，原因直接摆上提示条（铁律 6）。

四条判据，按「最像人自己关掉的」排在前
------------------------------------
1. `check_rules.yaml` 的 `ai_review.enabled` 是 false → 人关掉的（这是总开关，不另设键）；
2. `llm.yaml` 带 `mock` 旗 → 演示模式（pytest 全程如此，见 tests/conftest.py）；
3. text 段缺 base_url / model → 模型服务没配；
4. text.api_key 空或还是 `TODO` 占位 → 密钥没配。
四条都过才是 (True, "")。**这里不打网、不连库、不试探服务端**：它跑在拖文件那一拍上，
慢一秒就是「点了没反应」；真连不上要到 `ai_review.understand` 调模型时才知道，那边会
如实回 ok=False，规则照跑——所以这里说「可用」只是「配齐了」，不是「一定成」。

两条实现上的约束
----------------
- `llm_client.load_llm_config` 一律**调用时从模块取**（`llm_client.load_llm_config()`），
  不在 import 时绑定：tests/conftest.py 把那一格钉成带 mock 旗的真配置，这里要跟着它走，
  否则离屏用例会真的起一条 AI 线程去打模型。conftest 另外把本函数也钉成 (False, …)，双保险。
- `ai_review.enabled` 怎么读只认 `ai_review._params`（缺省也在那儿），别在这里再抄一份
  「读不到那一段当开着」的规矩——升级机器上 check_rules.yaml 没有这一段，两处缺省不一致
  就会出现「页面说没用 AI、线程却起了 AI」。
"""

from __future__ import annotations


def llm_available(cfg: dict | None = None, *, rules_cfg: dict | None = None) -> tuple[bool, str]:
    """(模型这会儿用不用得上, 用不上的中文原因)。用得上时原因是空串。

    `cfg` = llm.yaml 那份配置，缺省现读；`rules_cfg` = check_rules.yaml 那份，缺省现读
    （铁律 4：限值与开关每次使用现读，改完即生效）。两份都读不出来时按「用不上」说，
    原因写清是哪一份读不出，不抛——这个函数跑在界面那一拍上，抛出去就是「点了没反应」。
    """
    from bll.check.ai_review import _params as ai_review_params   # noqa: PLC0415 - 调用时取，避免循环 import

    if rules_cfg is None:
        try:
            from bll.config import load_check_rules

            rules_cfg = load_check_rules() or {}
        except Exception:       # noqa: BLE001 - 配置坏了按缺省（开着）走，下一条判据接着查
            rules_cfg = {}
    if not ai_review_params(rules_cfg).get("enabled", True):
        return False, "AI 核对在 check_rules.yaml 的 ai_review 段被关掉了"

    from bll.ai import llm_client       # noqa: PLC0415 - 模块属性要在调用时取（conftest 会钉它）

    if cfg is None:
        try:
            cfg = llm_client.load_llm_config() or {}
        except Exception as exc:       # noqa: BLE001 - 读不到配置要说「读不出」，别说成「缺字段」（铁律 6）
            import sys

            print(f"[availability] llm.yaml 读不出来: {exc!r}", file=sys.stderr, flush=True)
            # 2026-09-28 铁律 12：原因照说，「可到设置页…刷新配置」这个下一步删
            return False, "模型配置读不出来（llm.yaml 打不开或格式不对）"
    if cfg.get("mock"):
        return False, "模型是演示（mock）模式"
    base_url, model, api_key, _timeout = llm_client._pick_backend(cfg, False)   # noqa: SLF001 - 字段名只认它那一份
    if not base_url or not model:
        return False, "模型服务未配置（text 段缺 base_url / model）"
    if not api_key or api_key.startswith("TODO"):
        return False, "文本模型 API key 未配置"
    return True, ""
