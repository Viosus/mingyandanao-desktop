"""公司知识层（prompt wiki）：让 AI 在所有功能里按键取到「这一次相关的那几页」公司内容。

由来（2026-09-26 用户：「为了让 ai 在所有的功能里记住更多公司相关的内容，简单的 prompt 已经
不够用了，现在需要的是一个 prompt wiki 的结构，甚至要上 RAG，现在评估一下哪种路子更好」）。
评估结论与拍板见 CLAUDE.md 当天那条：**不是二选一，是分层**——按键就能定的内容（写法规矩、
客户档案）走这里的确定性挑选；按内容才能定的（历史案例、制度文档）第二期接词法检索
（`retrieval.py`，未落）；向量作第三层、按触发条件上。

这一包只管**新的那一层**：随包发的 `config/prompt_knowledge_*.md`（开发者写）+ 公司库表
`knowledge_pages`（内勤在「知识库 · 公司知识」里改）+ 本机数据盘 `<data_root>/config/` 下的同类文件
（来源 `local`，只在这台机器上；公司库那张表没建时，某一家厂自己的内容先放这儿）。
**随包发的只放每家厂都适用的东西**（2026-09-28 用户：软件不只给一家厂用）。

**AI 规则也在这一层**（2026-09-30 用户：「我本意是想把 ai 规则做进 RAG 里面，这样就可以避免 ai 规则
没读全的问题」「个人转换规则……不应该独立于 ai 规则存在」）：原先不经过这里的两个注入点——转换规矩
`prompt_doc_format.md`（每人一份）与对话的 `skill_entries`——并进来了，「类型 = 规矩」的页就是规则，
同一套键挑，**一条不裁**；随包的转换规则在 `config/prompt_knowledge_rules.md`。各人旧的那一份原先升级时
由迁移那一步交成待确认的提议，2026-10-05 用户「旧规则迁移代码肯定是可以删了」（D14），迁移整条链删了。
（原先还有第三个：识图的 `read_hints`，2026-09-28 随读图纠错整个删掉，识图提示词里
那一段没了，厂里单据的私有约定改在这一层的 feature=scan 页里写。）

模块
----
- `model.py`      页的数据类与键的词表
- `pagefile.py`   `prompt_knowledge_*.md` 的解析 / 重建；导出导入
- `sources.py`    文件里的页（随包的 + 本机的）+ 库里的页（连不上库读本机快照）合成一份
- `snapshot.py`   `<data_root>/knowledge/pages.json`
- `store.py`      `knowledge_pages` 表的唯一写入口
- `assemble.py`   唯一装配函数：按键挑、按优先级排、按预算裁、逐页记账
- `lint.py`       保存时的提醒（只提醒不拦）
- `chunking.py`   参考资料怎么切段：按条款 / 按段落 / 按意思，大小按估算 token（2026-10-10）
- `retrieve.py`   参考资料按问题检索：BM25 + 向量两路 RRF 融合（2026-09-30 词法、2026-10-10 接上向量）
- `vectors.py`    参考资料的向量：百炼 text-embedding-v4，只存本机 `<data_root>/knowledge/vectors/`
- `doc_import.py` 国标 PDF / 作业指导书 Word 读成一页「参考资料」
- `startup.py`    启动时与登录之后在后台：刷一次本机快照、补齐参考资料缺的向量
- `knowledge_log.py`  `<data_root>/知识引用记录.log`
- `config.py`     `config/knowledge.yaml` 的读取与代码层缺省

纯 bll、零 Qt。
"""
