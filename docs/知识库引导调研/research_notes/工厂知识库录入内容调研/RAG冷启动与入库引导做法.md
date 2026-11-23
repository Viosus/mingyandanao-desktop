# RAG 冷启动与入库引导做法

> 阅读约定：时间点以 2026 年 11 月为准；每条事实后带出处。标「厂商自述」的是产品方自己的说法，没有第三方验证；标「检索摘要」的是只在搜索结果摘要里读到、没能打开原页逐字核实的内容。前五节对应任务书的五个关键问题，后三节补任务目标里另外三块（对话式引导、知识治理、常见失败）。

## 1. 主流产品官方文档对「该放什么内容 / 内容准备」的建议原文是什么？

### Takeaway
各家口径高度一致：内容要「准确且现行、只有一份权威版本、按用户会问的问题组织、每一节单独拿出来也读得懂、带元数据、有人负责」。官方文档很少直接列「不要放什么」，而是以「先清重复 / 过期 / 矛盾、草稿不发布、敏感内容靠权限与标签挡、易变数据接实时数据而不是抓文档、扫描质量差的抽不出字」的形式出现。国内平台（百炼、Dify）的官方文档偏格式与参数；飞书、腾讯乐享的治理建议出现在官网文章与媒体报道里。

### Cited Findings

#### Intercom Fin（官方帮助中心）
- 新内容从哪来：看客户对话里的规律；上线后用 Topics Explorer 与 Optimize 面板找缺口；把团队现成的宏 / 快捷回复（macros、saved replies）改成文章或 snippet；零碎、没有明显归属的小信息用 snippet 存。— [Intercom: Fin AI Agent content best practices](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 写法：用客户提问的说法写；不要只写「是 / 否」，原文 "use full sentences to disambiguate the answer for AI"；用标题、表格、列表让内容可扫读；写明这段内容给哪类用户（并用 audience 规则分人群）；缩写和专有名词第一次出现要写全称。— [同上](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 准确性审计按负责人分：给内容指定 owner，由各领域专家（SME）复核自己那一块。— [同上](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 更新先后：按「最后更新时间」排序找可能过期的；先改访问量高的；先改对话量大而 CX 分低的主题；功能性大改优先于外观小改。— [同上](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 「14 项内容就绪框架」（14-factor content readiness framework）逐项：Jobs to be done（开头说清读者能办成什么）、Disambiguation、Self-contained sections、Semantic chunk boundaries、Query-answer symmetry、Structured enumeration、Instruction completeness、Numerical clarity、Defined terms、Audience specification、Limitations and workarounds、Entity distribution、Context in tables、Visual content and alt text。— [同上](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 具体做法举例：每节重述主语（不写 "It's easier when…"，写 "Collaborating on projects is easier when…"）；答案里重述问题，让它被单独检索出来时仍读得懂；一节只讲一个主题；多步流程用编号列表；把「几分钟」「稍后」换成确切数字；电话 / 邮箱要标明属于哪个团队；小而高频的问题做成 FAQ 列表或 snippet；每张表前加一句说明这张表讲什么；写明限制与替代办法。— [同上](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 图片：每张图都配文字步骤，因为 Fin 一次回答最多带 3 张图；同一张图只用在一节里。— [同上](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 不该给 AI 的：标题里带内部团队名 / 组织结构的文章，Fin 可能照着说出来；改名，改不了就关掉这篇对 Fin 的可用性。— [同上](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)

#### Zendesk（官方博客与帮助中心）
- 核心一句："Your AI is only ever as good as what it has to work with."；「AI 就绪的知识」四个特征：准确且现行（Accurate and current）、连通且一致（一份经审计的 single source of truth，避免重复与互相矛盾）、有结构可检索（按客户意图组织，"Make your knowledge retrievable and you make your AI reliable."）、受治理可度量（明确负责人、复审节奏、下线规则、分析指标）。— [Zendesk: Getting AI right starts with knowledge](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)
- 四阶段：Plan（定服务对象与 KPI、盘点内容健康度、找最高频的客户主题、找重复与缺口、尽早定负责人与治理规则）→ Build and Connect（把各处知识并到一起、按客户意图组织、「每一篇回答一个明确的问题」、用模板 / 清晰标题 / 标签统一）→ Launch and Activate（把知识接到 AI agent 上，先在最高频的意图上试点，有把握再扩）→ Optimize and Improve（按使用信号更新过期或缺失内容）。— [同上](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)
- （检索摘要，未逐页核实）Zendesk 另有文章建议「每个具体问题单独一篇文章、单篇只讲一个主题」「关键概念放在页面前 75 个词里」「先给高频问题写内容」「定期分析搜索关键词，找出客户在找却找不到的东西」，并称知识管理不是 "set it and forget it"。— [Zendesk blog: knowledge base key](https://www.zendesk.com/blog/zendesk-insights/expertise/knowledge-base-key/)

#### Microsoft（Learn 官方文档）
- Copilot Studio 的 Employee Self-Service 文档（2026-10-28 版）按三类人写建议：SharePoint 管理员「Enforce least privilege access, versioning, and retention, returning only current, appropriate content」；知识管理者「Centralize official content and label it consistently so Copilot Studio can ground answers in a single source of truth」；内容负责人「Write scannable, topic-focused pages with clear headings」。— [Microsoft Learn: Optimizing SharePoint content for Employee Self-Service agents](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 内容类型要统一并带标准字段：「defaulting to reusable content types (for example, policy, procedures, troubleshooting steps, FAQ) to standardize fields like owner, effective date, and region」。— [同上](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 元数据原文：「Using SharePoint metadata is a proven best practice for improving both the accuracy and completeness of LLM responses」；给内容打上国家 / 地区、文档类型、负责人、复审日期后，agent 能更准地筛选并落到最新的信息，「reduces the risk of surfacing outdated or off-topic content」。例子：HR 政策库加「Country/Region」列，才能答对「德国的育儿假政策」。— [同上](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 每篇开头写摘要（主题、目的、给谁看），模型更容易选对引用段落；统一用 H1 / H2 标题层级，「Without clear headers, LLMs may pull information from the wrong section or miss important context」；用列表不用密集段落；「Use tables sparingly」——确需表格就保持简单；链接文字要写明去哪（"Download Company Portal app"）。— [同上](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- Copilot Studio 用 SharePoint 做生成式回答时只取搜索结果前三条来生成回答，没有结果就不回答；文件大小上限一处写 3 MB、排障文档另写 7 MB（两处不一致，以租户当前文档为准）。— [Microsoft Learn: Use SharePoint content for generative answers](https://learn.microsoft.com/en-us/microsoft-copilot-studio/nlu-generative-answers-sharepoint-onedrive)；[排障文档](https://learn.microsoft.com/en-us/troubleshoot/power-platform/copilot-studio/knowledge/sharepoint-no-response)
- Azure Architecture Center 的 RAG 准备阶段指南（2025-10-10 版）对测试内容提四条标准：Pertinence（内容必须回答得了收集到的问题，「If the content doesn't have information that's relevant to the questions, your solution can't produce a valid response」）、Representation（每种内容变体与格式至少两份）、Physical content quality（「Scanned images might not let you extract usable information」）、Content quality（不能有错别字与语法错误，「Language models and other AI services don't produce good results if you provide them with poor-quality content」）。— [Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- 同一指南列出切分前要问的「可以忽略什么」：目录、页眉页脚、版权与免责声明、脚注尾注、水印、批注；并问：多栏排版、段落长短、数字格式是否一致、有没有可提取语义的标题结构；图片分辨率够不够、图里有没有字、图标这类抽象图不加描述（「Adding a description for icons might be detrimental」）；表格是否嵌套、有没有表题、长表要在每个切片里重复表头。— [同上](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)

#### AWS（官方文档）
- Amazon Q Business 连接器最佳实践：索引里每份文档必须唯一，接入前检查一个数据源内、以及多个数据源之间有没有重复文档。— [AWS: Best practices for data source connector configuration](https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/connector-best-practices.html)
- AWS 在负责任 AI 说明里写：作为 RAG 应用，输出的真实性取决于源数据的真实性。— [AWS: Amazon Q Business for RAG Applications](https://docs.aws.amazon.com/ai/responsible-ai/q-business-for-rag-apps/overview.html)
- Document enrichment 可在入库时抽取 / 改写文档属性（标题、类型、日期、分类），用于检索时加权。— [AWS: Document enrichment in Amazon Q Business](https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/custom-document-enrichment.html)
- 第三方实践（Devoteam、DEV Community 个人帖，非官方）：过期信息应在源头归档或删除；用版本号与 updated_at 字段，源一改就重建索引。— [Devoteam](https://uk.devoteam.com/?p=10034)；[DEV Community](https://dev.to/mahakfaheem/the-problem-my-aws-q-business-bot-didnt-understand-my-data-1ob6)

#### Google（Vertex AI Search，现归入 Gemini Enterprise 文档）
- 官方「Prepare data」页只讲格式与限额：支持 TXT、PDF、HTML、DOCX、PPTX、XLSX、XLSM，单文件上限 200 MB，一次最多导入 100,000 个文件；元数据文件用 JSON Lines / NDJSON；要做 RAG 需在建数据存储时打开文档切分（chunking）。旧版页面写的格式范围更窄（HTML、带内嵌文字的 PDF、TXT，PPTX / DOCX 为预览），两版不一致。— [Google Cloud: Prepare data for ingesting](https://docs.cloud.google.com/generative-ai-app-builder/docs/prepare-data)

#### Glean / Guru / Notion / Atlassian Rovo
- Glean（厂商文章）：没有维护时，更强的搜索只会更快把过期材料暴露出来；检索时会找出重复与近似重复文档，并用互动与归属信号判断哪份是正本。— [Glean perspectives](https://www.glean.com/perspectives/how-should-i-evaluate-enterprise-ai-knowledge-management-software-for-content)
- Glean 社区帖：清理源数据（归档废弃页、合并重复页）之后结果变好，针对性的清理能带来超出比例的收益。— [Glean community](https://community.glean.com/discussion/884/why-do-results-improve-after-we-clean-up-source-data)
- Notion：验证过的页面在搜索与 Notion AI 问答里优先（"it will be prioritized in search results and Q&A responses"）；建议先验证高影响、常被引用的内容（品牌规范、产品规格、路线图）。— [Notion help: page verification](https://www.notion.com/help/guides/verify-knowledge-your-teammates-can-trust-with-page-verification)
- Atlassian Rovo：未查到官方的内容准备指南；社区帖的共同说法是 Rovo 回答可不可信完全取决于内容卫生，建议归档过期页、把自定义 agent 限定在审核过的空间；ROVO-730 是一条「知识源新鲜度监控」的功能请求（把超过陈旧阈值的页面排除出检索，缺省关），是否上线未核实。— [Atlassian community](https://community.atlassian.com/forums/App-Central-articles/Your-Rovo-Rollout-Might-Have-a-Knowledge-Problem/bc-p/3255028)；[ROVO-730](https://jira.atlassian.com/browse/ROVO-730)

#### 阿里云百炼（官方帮助文档）
- RAG 效果优化文档对文档本身的要求：「确保标题层次分明，内容结构清晰」「移除页面水印」「避免使用包含合并或跨页单元格的复杂表格」「优先使用 Markdown 格式；PDF/DOCX 等格式建议先转换为 Markdown 再导入」；用户用什么语言问，源内容就用什么语言；统一实体叫法（例：把「ML」「Machine Learning」统一成「机器学习」）。— [阿里云百炼: RAG 效果优化](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- 导入后要抽查切片（自动切分仍可能「意外截断或解析错误」）；可删掉含「错误信息或重复内容」的切片、可手工新增切片（单片最多 6000 字符）；「修正仅影响索引中的切片，不会修改源文档」。— [同上](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- 「为文档添加标签，检索时通过标签筛选缩小范围」；元数据抽取要在建库时开，「知识库创建后无法再补配 Metadata 抽取，需要新建知识库并重新导入文档」。— [同上](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- 常见问题对照表（官方）：召回不到 → 知识缺失 / 源格式差 / 语言不一致 / 术语不统一；召回了不相关的 → 类别混放、文档相似 → 用标签与元数据过滤；切片残缺 → 智能切分或手工修；多个知识库互相干扰 → 设优先级 / 权重或开知识库路由。— [同上](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- （检索摘要）建库时可选解析方式，电子文档解析最快但不解析文件里的插图与图表；建议开「多轮对话改写」。— [阿里云百炼: 知识库](https://help.aliyun.com/zh/model-studio/rag-knowledge-base)

#### Dify / Coze / 华为云
- Dify 官方文档（检索摘要）：可给文档加元数据并按文档筛选检索；提供「测试召回效果」模拟用户提问；发布前建议检查已索引文档的章节、摘要、分段是否处理得当，再反复测试检索。— [Dify 文档: 知识库](https://docs.dify.ai/zh/cloud/use-dify/knowledge/readme)
- Coze（扣子）：未查到官方的内容准备 / 文档质量建议原文，检索到的都是第三方经验帖。— 例：[掘金](https://juejin.cn/post/7339478055291437083)
- 华为云 AgentArts 最佳实践：按标题层级切分的内容更完整、主题更独立；没有标题的长段落会被按字符数硬截断，切片语义割裂。— [华为云](https://support.huaweicloud.com/bestpractice-agentarts/agentarts_06_0121.html)

#### 飞书 / 腾讯乐享 / 钉钉
- 飞书官网文章（检索摘要）：给关键资料补「负责人、生效日期、适用范围、口径说明」；重复文档标明主版本，过期内容要有状态标记；企业知识问答按提问者本人的身份与文档权限检索，「权限正确不等于答案正确」。— [飞书官网: 企业知识库 AI 问答为什么会答不准](https://www.feishu.cn/content/article/7667878414023396328)；[飞书官网: 权限继承、检索与结果核对](https://www.feishu.cn/content/article/7667878406574328795)
- 腾讯乐享（媒体报道）：用 AI 巡检辅助发现重复、冲突、过期等知识质量问题，并结合责任人、版本、有效期、审核与权限管理；涉及业务口径冲突或高风险内容由责任人确认，不由 AI 自行决定。— [中国日报网 2026-11-02](https://cn.chinadaily.com.cn/a/202611/02/WS6ae801f8e4b09a165c792dd8.html)
- 钉钉 AI 助理：未查到官方的内容准备建议原文。阿里云另一份面向管理员的知识库指南（Qoder）写：要提供「AI 友好的、高质量的知识数据」，陈旧或不准确的信息不仅无增益还会误导模型；知识库可见范围要分好权限。— [阿里云: 知识库建设与管理指南](https://help.aliyun.com/zh/lingma/qoder-cn/use-cases/knowledge-base-chat-enhancement-a-guide-to-building-and-managing-knowledge-bases)

#### 归纳一：什么适合进库、什么不适合（逐条带出处）
- 适合：会被反复问到的高频问题的答案（按意图 / 问题组织，一篇一个问题）。— [Zendesk](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)；[Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 适合：只有一份权威版本的正式内容（政策、流程、排障步骤、FAQ 这几种内容类型）。— [Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 适合：团队已经在用、被验证过的现成回答（宏、快捷回复、已解决工单里的做法）。— [Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Zendesk](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)
- 不适合 / 要先处理——重复文件：索引里每份文档必须唯一；只留一份权威副本，其余归档或删除。— [AWS](https://docs.aws.amazon.com/amazonq/latest/qbusiness-ug/connector-best-practices.html)；[Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 不适合——过期版本：用元数据标「current / archived / superseded」，过期自动到期或送审。— [Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 不适合——草稿：开版本控制并要求审批，「Drafts remain hidden until approved」；KCS 里未经复用验证的文章停在 Draft / Not Validated 状态、对客户不可见。— [Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)；[KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)
- 不适合——易变数据：不要抓产品目录，接实时库存数据（"Don't crawl product catalogs. Connect live stock data instead"）；事实不要写进指令层。— [Crisp playbook（厂商博客）](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- 不适合——扫描质量差的文件：扫描图可能抽不出可用信息。— [Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- 要改造——复杂 / 超大表格：避免合并单元格与跨页表；表格少用、保持简单；长表要在切片里重复表头；表前加一句说明。— [阿里云百炼](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)；[Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)；[Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)；[Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)
- 要改造——只有图没有字的内容：每张图配文字步骤；图标类抽象图不值得加描述。— [Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- 要挡住——敏感内容：靠最小权限、敏感度标签与加密，「Loose permissions lead to irrelevant or sensitive content appearing in responses」；真实内容入测试集前要清掉个人数据；给 agent 写明绝不能说的东西（价格例外、个人数据、法律意见）。— [Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)；[Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)；[Crisp](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- 不适合——「预判会有人问」而写的内容、由研发从「怎么造的」角度写的内容：KCS 原文 "KCS is a demand-driven system; this means we should not add content in the absence of demand."、"Perhaps the worst thing we can do is have development or engineering write articles about the new product or process."— [KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)

#### 归纳二：入库前的整理建议（逐条带出处）
- 一份文档 / 一节只讲一个主题，每节能单独读懂（重述主语、重述问题）。— [Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Zendesk](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)
- 标题层级分明；开头写摘要。— [阿里云百炼](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)；[Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 去水印、页眉页脚、目录、版权声明这类不带语义的元素。— [阿里云百炼](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)；[Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- 问答对（FAQ）形式：小而高频的问题做成 FAQ 列表或 snippet；网站做底、Q&A 对做细化、文件做深度，Q&A 用客户的说法写、答案要完整（"Write answers that end the conversation"）。— [Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Crisp](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- KCS 文章的固定结构：问题（用提问人自己的话）、环境、解决办法，原因可选；提问人的措辞不必改得「技术上准确」，但环境、解决办法、原因三栏必须准确。— [KCS Practice 1: Capture](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/030/010)
- 元数据：负责人、生效日期、适用地区、文档类型、复审日期；另一种列法是「来源、最后更新日期、负责人、适用范围、地区」。— [Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)；[Shelf（厂商博客）](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)
- 命名：导航、页面标题、元数据用清晰、面向动作的叫法；标题别带内部团队名；统一实体叫法。— [Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)；[Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[阿里云百炼](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- 切片缺上下文会检索不到或用不了（例：一句「营收增长 3%」的切片不带公司名与期间）；给每个切片补上所在文档的上下文后，前 20 条检索失败率从 5.7% 降到 3.7%（降 35%），叠加 BM25 降到 2.9%（降 49%），再加重排降到 1.9%（降 67%）。— [Anthropic: Contextual Retrieval（2024）](https://www.anthropic.com/news/contextual-retrieval)

### Inferences
- 「该放什么」各家说法可以压成四个问句：有没有人反复问它？有没有一份说了算的版本？是不是成文且读得懂（单独一节拿出来也懂）？有没有人负责、知道它什么时候过期？四个都答「是」才直接入库；答不上来的各有去处（没人问 → 先不放；多版本 → 先定正本；不成文 → 访谈记下来；没人负责 → 先指定人）。
- 「不放」在官方文档里几乎都落成机制而不是清单：草稿靠状态挡、敏感靠权限与标签挡、过期靠有效期挡、重复靠去重挡、易变数据靠接工具挡。引导流程里与其让用户背一张「不要放」的单子，不如每拖进一份文件就由程序按这几道闸各判一次并说出结果。
- 工厂场景常见的「纯图纸」「超大价格表」在这些官方建议里对应的是「只有图没有字的要配文字」「复杂表格要拆、要带表头与说明」「易变数据接实时数据」，都不是「原样放进去」。

### Gaps
- 未查到任何一家官方文档明确写「会议纪要、聊天记录不宜直接入库」的原文。能找到的只有侧面说法：KCS 主张在处理请求的当下把知识写成结构化文章；飞书知识问答的做法相反，是直接读取用户有权限的群聊、会议、文档（见第 6 节）。
- 未查到针对「工程图纸 / CAD 文件」是否入 RAG 的官方建议。
- Coze（扣子）、钉钉 AI 助理、Atlassian Rovo、Google Agentspace 的官方「内容质量 / 内容准备」建议未查到；Google 只查到格式与限额页。
- Zendesk「一问一篇、前 75 个词」只在检索摘要里读到，没有打开原页核实是哪一篇、原话如何。
- Dify 的 Q&A 分段模式与「标注回复」官方说明未查到（搜索未命中）。
- 飞书的两篇是官网内容文章，不是帮助中心操作文档；内容只通过检索摘要读到。

## 2. 哪些产品有 content gap / 未答问题报告，并据此建议补充内容？怎么呈现？

### Takeaway
做得最完整的是 Intercom Fin（拿 AI 没答好的对话去比人工答好的同类对话，直接给出「新增 / 修改 / 矛盾 / 重复」四类建议，附证据对话与红绿对比，点接受即生效）。其余产品分三档：只列未答问题（Copilot Studio、Adobe）、聚类成主题并给建议（Kapa、Copilot Studio Themes、GitBook）、从工单反推该写什么（Zendesk Knowledge Builder）。共同点是「建议由 AI 出、采纳由人定」。

### Cited Findings
- Intercom Fin · 建议从哪来：看 Fin 没答好的回复（转人工、低质量回答），与人工对同类问题的成功回复对比；也看人工处理的对话，判断知识库有没有缺口。不设固定对话量门槛，找的是「清晰、重复出现的缺口规律」。— [Intercom: Use AI-powered suggestions to improve Fin](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)
- Intercom Fin · 四类建议：Add new content、Edit existing content、Review contradictory content、Review duplicate content。— [同上](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)
- Intercom Fin · 怎么呈现与确认：每条建议带出触发它的那几段对话作证据；修改类建议用红字（建议删）、绿字（建议加）对比；接受一条 snippet 后「immediately added to Knowledge and made available to Fin」；没处理的建议 4 周后自动过期；只有带 "Can create and manage content in Knowledge" 权限的人能接受或拒绝。— [同上](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)
- Intercom Fin · 入口与套餐：不同版本的帮助文章写的入口不一样（Fin AI Agent > Analyze > Recommendations 按 "Reason is Content gaps" 筛，或 Optimize 面板），日文版写 Recommendations 需要 Pro 附加包。— [同上](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)
- Intercom · 节奏（厂商自述）：建议每周审一次，一次大约 10～15 条，多数是小改，一小时内做完；另让一线同事通过工单表单上报「答错了 / 客户自助不了 / 内容过期」，每周约 15～20 条、每条约 15 分钟。— [Intercom: Mastering knowledge management](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)
- Intercom · 覆盖度怎么看：只看「Fin 参与率前 20% 的内容」，其中解决率低于 90% 的标出来优化；原话：浏览量与点击率「show whether an article was popular — not whether it worked」；对高参与、低解决的文章查三种原因：内容不准、内容不全、适用范围不清。— [同上](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)
- Microsoft Copilot Studio · 问题级分析：每条生成式回答标 Answered / Unanswered，抽样的回答另有质量评级（Good / Poor）；可在 "Generated answer rate and quality" 面板点「Unanswered」百分比钻取。— [Microsoft Learn: analytics questions sessions](https://learn.microsoft.com/en-us/microsoft-copilot-studio/analytics-questions-sessions)
- Microsoft Copilot Studio · Themes（预览）：把触发生成式回答的相关问题聚类成主题，每个主题显示问题总数与已答 / 未答占比；过去 7 天至少要有 50 条带生成式回答的问题才会生成主题建议；文档提醒「Triggering a call to generative answers isn't the same as having an answer to a user query」。— [Microsoft Learn: analytics themes](https://learn.microsoft.com/en-us/microsoft-copilot-studio/analytics-themes)
- Kapa（文档问答产品）· Coverage Gaps：只看被标为 uncertain（没把握）的回答；在选定周期内把反复导致 uncertain 的话题聚成簇，每簇给一段 Finding（用户问了什么、为什么没答好）加一段 Recommendation（补文档 / 标明不支持 / 指出缺的文档）；按周、月、季三种周期算，量少的项目可能只有季度视图出簇；原文「These suggestions require human review to determine the actual problem and appropriate resolution」；可导出 CSV。— [Kapa docs: Coverage Gaps](https://docs.kapa.ai/analytics/coverage-gaps)
- Kapa · 处理后不重复提：配套的 Improve documentation 技能逐个话题对照文档，给出「改」或「不改」（有些缺口是有意的、是噪声或超范围），「Decisions are recorded in your repository, so later runs do not raise the same topics again」。— [同上](https://docs.kapa.ai/analytics/coverage-gaps)
- GitBook · Content gaps：每天把记录下来的用户问题与文档比一次，把文档没回答的问题按严重程度排序。— [GitBook docs: Content gaps](https://gitbook.com/docs/analytics/content-gaps)
- Adobe Knowledge AI · Unanswered questions 页签：把近似重复的未答问题合并成组；反复出现的问题是新增内容的首选。— [Adobe guides: Unanswered questions](https://guides.adobe.com/knowledge-ai/analytics/unanswered-questions.html)
- Zendesk Knowledge Builder：分析最近 30 天的工单找出最常见的客户问题（早期体验版公告写的是同一品牌下过去 90 天，两处不一致），再结合用户填的业务与客户信息、以及从网站读到的产品信息，先出一份帮助中心结构预览；可改业务 / 客户信息字段后重新生成预览，最多 10 次；认可后生成文章，最多 40 篇，存为草稿，由管理员与有权限的坐席审改后发布。官方同时说明：已有维护良好的帮助中心时这个功能多半没用，因为它不对现有结构提改进建议。— [Zendesk: GA 公告](https://support.zendesk.com/hc/en-us/articles/9966092609050-Announcing-the-general-availability-of-the-Knowledge-builder)；[Zendesk: Creating help center content using ticket data and generative AI](https://support.zendesk.com/hc/en-us/articles/9409324793498-Creating-help-center-content-using-ticket-data-and-generative-AI)；[EAP 公告](https://support.zendesk.com/hc/en-us/articles/9370896311962-Announcing-the-Knowledge-Builder-EAP)
- Guru：未答问题会出现在验证人的通知队列里（与待验证卡片、@提及并列）；官网称未答问题与真实使用信号会自动变成知识更新的机会（营销表述，机制未公开）；「Ask an Expert」流程已于 2025 年 9 月下线，由 Answers 与 Knowledge Agents 取代。— [Guru blog: verification](https://www.getguru.com/blog/introducing-verification)；[Guru: KM automation](https://www.getguru.com/solutions/km-automation)；[Guru help: Asking an Expert Workflow](https://help.getguru.com/docs/asking-an-expert-workflow)
- Amazon Q Business Insights：官方博客称它能指出元数据加权不足、数据源配置不当这类问题。— [AWS blog: Amazon Q Business Insights](https://aws.amazon.com/blogs/machine-learning/boost-team-productivity-with-amazon-q-business-insights/)
- Crisp（厂商博客）：每天读每一条转人工的对话，「每一条都指向一篇缺的文章或一条要改的指令」；用 AI Suggestions 往知识库里补，而不是人工通盘审计；每周或隔周看一次话题分析。— [Crisp playbook](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- KCS 的对应原则「searching is creating」：把用户的搜索记录与文章查看记录当作新建或改进文章的输入。— [NiCE: KCS Practice 1 Capture](https://expert-help.nice.com/Success_Driven_Content_Strategies/Self-Service_Strategy/KCS_Methodology/KCS_Practice_1_Capture)
- 一篇 2026 年的厂商对比文认为：只会导出未答问题的工具不算真正的缺口检测，完整的能力要有聚类、排序、以及冲突 / 陈旧检测。— [My AskAI 对比文](https://myaskai.com/blog/best-ai-customer-service-knowledge-gap-detection-2026.md)

### Inferences
- 缺口提示的通用形状是四步：收集「没答好」的信号（未答、没把握、转人工、差评）→ 合并同类 → 排序（按出现次数或影响）→ 给出具体动作并附证据，由有权限的人点接受。聚类之前要有最低样本量（Copilot Studio 写明 7 天 50 条，Kapa 说量少只出季度簇），小团队的知识库一开始只能逐条列未答问题。
- 「处理过的缺口不再提」是 Kapa 明写的一条，Intercom 用「4 周过期」达到类似效果；引导流程里用户明确说「这个我们没有 / 不需要」的项也该记下来，下次不再问。
- 四类建议里「矛盾」「重复」两类与「新增」「修改」并列，说明缺口面板同时也是内容健康度面板，不必做成两套。

### Gaps
- ServiceNow（Knowledge Demand Insights）、Salesforce Agentforce 的缺口检测文档未检索到（搜索未命中），不写。
- 腾讯乐享、飞书、钉钉、Dify、Coze 是否有「未答问题 → 建议补内容」的报告，未查到公开资料；腾讯乐享查到的是质量巡检（重复 / 冲突 / 过期），不是缺口检测。
- 各产品缺口建议的采纳率、采纳后解决率提升多少，未查到公开数据（Intercom 只给了每周条数与耗时）。
- Glean 的 Insights 面板具体呈现未查到。

## 3. 有没有产品或公开案例做了「AI 主动向用户提问来建知识库」？流程、问题设计、效果数据是什么？

### Takeaway
有，但都很新：商业产品（Colossyan、Galorath SEERai、KNOA）多在早期体验阶段，官网不公开问题清单与效果数据；公开数据最完整的是 2026 年一篇会议论文（ASK 框架，12 人试点）：访谈式填写把一份经验文档的耗时从 4～5 小时降到平均 94 分钟、质量评分高于人工写的高质量文档，但仍有幻觉、问题重复、卡在某一节的情况。共同的设计是「先读已有材料只问没写下来的 → 按文档要求逐项追问 → 写成草稿 → 专家确认才算数 → 分歧标出来不替人选」。

### Cited Findings

#### 商业产品
- Colossyan Knowledge Transfer / Capture（早期体验，免费 beta，邀请制）四步：Talk（把私有链接发给专家，专家与 AI 访谈员 "Emil" 谈约 25 分钟，时间自定）→ Capture（把谈话写成结构化的 knowledge pack，用专家自己的措辞）→ Collaborate（专家在草稿上直接改、确认对的部分，「几分钟，不用再开一次会」）→ Assemble（选输出：视频、完整课程，或只要文字稿）。— [Colossyan: Knowledge Capture](https://www.colossyan.com/features/knowledge-capture/)
- Colossyan · 问什么：访谈前先读已有材料（流程文档、旧幻灯片、笔记），"Emil has read your material already, so it asks about what is not written down."；没有任何材料时从工作本身问起。官网没有列出具体问题。— [同上](https://www.colossyan.com/features/knowledge-capture/)
- Colossyan · 降低门槛的做法：专家不用账号、不用安装、不用准备；可以说也可以打字；可以中途暂停、之后回来接着谈；开始时征得同意才记录，随时可停。— [同上](https://www.colossyan.com/features/knowledge-capture/)
- Colossyan · 确认与分歧：产物是草稿，标出专家自己没把握的地方与专家之间说法不一的地方，"Where two experts disagree, it flags the point instead of quietly picking one."；一切要发起人签字才会变成视频或课程，专家也可确认自己那部分；流程变了可以只就那一段再做一次短访谈。示例 pack：6 节、14 步、3 处标记。— [同上](https://www.colossyan.com/features/knowledge-capture/)
- Galorath SEERai Knowledge Capture Agent：面向即将退休 / 离职 / 转岗的专家，做结构化的访谈式会话，用「自适应追问」深入专家的领域；把会话转写变成可复用的产物（估算驱动因素、决策理由、带注释的知识），存成结构化、可审计的形式，新员工之后可向 agent 问「当时为什么这么定」。官网不列问题清单、不说明谁来审核产物；唯一数字是「入职最多快 80%」（厂商自述，无方法说明）。— [Galorath: Knowledge Capture Agent](https://galorath.com/seerai/agents/knowledge-capture/)
- KNOA（检索摘要）：通过聊天或语音访谈团队里的专家，会追问以澄清含糊之处。— [Product Hunt: KNOA](https://www.producthunt.com/products/knoa)
- Zendesk Knowledge Builder 属于「引导式建库」而非访谈：让用户填业务信息与客户信息两栏、读工单与网站，出结构预览让人确认，再生成草稿（细节见第 2 节）。— [Zendesk](https://support.zendesk.com/hc/en-us/articles/9409324793498-Creating-help-center-content-using-ticket-data-and-generative-AI)

#### 公开研究：ASK 框架（ECKM 2026 会议论文，法国一家咨询公司内部试点）
- 结构：三个分工的 LLM agent——Assistant（唯一与人对话的，负责提问与追问）、Scribe（每轮问答后按「撰写要求」更新当前这一节的草稿，只看当前一节以减少幻觉与误改别处）、Knowledge Checker（按每条要求给草稿打 0～5 分，全部 4 分以上这一节才算通过，否则挑一条 3 分以下的要求，指示 Assistant 下一问往哪问）。— [Roudiere & Lento, ECKM 2026](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 「撰写要求」（drafting instructions）就是问题设计的来源：文档分节、每节分小节、每小节列内容要求；试点文档是项目经验报告，要求覆盖：任务背景、目标（成功标准、谁受益）、本人角色与交付物、技术背景、遇到的困难、范围变化及原因、结果（最好带指标）、下一步。— [同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 界面功能：可打字也可本地语音转写（转写可改后再提交）；随时看全部各节的当前草稿；可上传文件让系统自动抽取内容补进草稿；可提交图片进最终文档；「锁」按钮把某小节标为定稿、不许 agent 再改；「?」图标看这一小节的要求与当前得分；每完成一节出一个确认页，让人审改、打 1～10 分并写意见。— [同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 背景基线：原先靠人填表，一年里应交 1,200 份只交了 25%，其中 33% 还要补充反馈；人工填一份要 4～5 小时。— [同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 结果（12 名参与者：5 名开发、1 名测试、4 名工业工程师、2 名项目经理；模型 Gemma 3 27B 本地部署）：一次会话平均 94.3 分钟；平均 12.3 轮问答，agent 共问 29.6 个问题（常常一条消息里问两三个）；两次输入之间平均等 54.4 秒；12 份产出的 LLM 评分均值 6.84，高于人工写的高质量档均值 6.47（中档 5.94、低档 5.33），且字数更少。评分由 LLM 评委给出、对照 191 份由资深专家分档的人工文档。— [同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 暴露的问题：用户反馈写作质量总体满意，但「proofreading remains necessary as the agent occasionally produced hallucinated content」；问题相关但有时重复问相似的；处理时间偏长。「任务执行」一节耗时最多（占 45.3%）、满意度最低（5.4/10），12 人里有 7 人把这一节整节锁定来强迫 agent 往下走；耗时与满意度明显负相关。— [同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 作者的改进方向：记住问过的问题、避免总盯着第一条未达标的要求；用户答不上来的要求可以降低门槛；访谈中冒出值得记的新信息时可以临时加要求。— [同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)

#### 该论文综述里引到的其他研究（二手转述，未读原文）
- CLAICA（Freire et al. 2023，制造业）：从有经验的产线工人那里通过对话采集知识、形式化后分享给新手；83 人的用户研究得出关于事先培训、情境经验、交互方式的设计准则；基于 LLM 之前的技术。— [转述自 ECKM 2026 论文](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- Kuks et al. 2025：聊天机器人做半结构化专家访谈并产出结构化摘要入知识库；专家对访谈评价正面，但摘要「showed gaps in completeness and occasional hallucinations」。— [转述自同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- Korn et al. 2025（LLMREI，需求访谈）：33 次模拟访谈里，精修过的提示词在出错率上与受过训练的人类访谈员相当，采到约 70% 的预期需求；局限包括提问过宽、长对话一致性差。— [转述自同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 一则咨询公司案例（检索摘要）：AI 把一处核心计算逻辑理解错了，是领域专家看出来并反馈后才改对。— [codecentric blog](https://www.codecentric.de/en/knowledge-hub/blog/the-accessible-domain-knowledge-engineering-for-ai-assisted-development)

#### 非 AI 的同类做法（方法论）
- KCS 的培训与试点做法：学员带着自己当前最常遇到的十个问题来培训，拿这十个问题练习写知识文章，写出来的就是知识库的第一批内容。— [KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)

### Inferences
- 「AI 问、人答、AI 记」要成立，问题不能临场发挥，得有一张事先写好的「这类知识要包含哪几项」的要求表（ASK 的 drafting instructions、Colossyan 的「已有材料之外的空白」），再由一个检查步骤对照要求表决定下一问。这张表对一个行业是可以预置的。
- 三个来源都指向同一组必须有的出口：访谈产物先是草稿、人确认才生效；AI 自己没把握的地方要标；几个人说法不一要标出来交给人定；人能强行结束某一节（ASK 里 7/12 的人用了锁）。
- ASK 的数据说明访谈式的收益主要在「愿意做、做得完、质量稳定」（原先 25% 的提交率、4～5 小时），不是「不用校对」——幻觉仍在，确认页不能省。
- 一条消息里问两三个问题是 ASK 实际发生的情况，同一研究里用户抱怨重复与耗时；这支持「一次问一件事、问过的不再问」，但论文没有单独对比过一次问一个与一次问几个。

### Gaps
- Colossyan、Galorath、KNOA 都没有公开问题清单、访谈完成率、产物准确率；Galorath 的「80%」没有方法说明。
- 未查到主流知识库 / 客服 AI 产品（Intercom、Zendesk、Guru、Glean、百炼、乐享、飞书、钉钉、Dify、Coze）提供「AI 访谈专家建知识条目」的官方功能说明；Guru 的 Knowledge Agents 是否主动向专家提问，公开资料不足以判断。
- 未查到面向一线业务人员（销售、内勤）而非专家 / 工程师的 AI 访谈式建库公开案例与数据。
- CLAICA、Kuks、Korn 三项研究只读到二手转述，原始数字未核。

## 4. 冷启动应该先放多少、先放哪类，有没有量化建议？

### Takeaway
没有一个被普遍引用的「先放 N 份文档」的权威数字。公开资料里的量化建议都是从问题数倒推的：先拿「最常见的 10 个问题」（KCS）或「前 20 个反复出现的问题」（Crisp）起步；评测集从 10～20 题（飞书）到至少 100 题（百炼）；Zendesk 的自动建库上限是 40 篇文章；方法上一致主张「按需求建、不预先堆」「先小范围高价值再扩」「问题与文档成对收集」。

### Cited Findings

#### 从问题倒推文档
- Azure 架构中心：准备阶段「定领域、收集文档、收集问题」三件事并行做，「The questions that you ask must be answerable by content in the documents and multimedia, and the content must answer the relevant questions.」；先看有没有现成系统里存着真实用户问题——「you might be able to use customer questions from your help desk, FAQs, or ticketing system」。— [Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- Azure 架构中心：这一步的产出是三元组集合——Query（真实用户可能的问法）、Context（文档里回答它的原文，带页码）、Answer（有效答案）；业务专家（SME）当质量闸门，判断收集的文档、测试问题、答案是否全面、有代表性、正确；并且要定期复核。— [同上](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- Azure 架构中心：专家往往列不全问题，可从代表性文档反向生成——每个切片先让模型出 2 个问题与答案，再由专家核对；还要专门收集文档回答不了的问题，用来检验系统会不会老实说不知道。— [同上](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- KCS：知识按需求创建，「we should not add content in the absence of demand」；新文章只在「先搜、多搜」确认没有现成的之后才建；事后补写又贵又慢，而且丢了使用情境——「context cannot be recreated after the fact」。— [KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)；[KCS Technique 1.1](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/030/010/010)；[Technique 3.4（新版指南）](https://library.serviceinnovation.org/KCS/Knowledge-Centered_Success_Practices_Guide/201-Solve_Loop/Practice_3_Capture/Technique_3.4)
- KCS 的启动量：「Students bring their top ten current issues to training and use these issues to practice creating KCS articles.」；新产品上线前，把内测 / 验收测试里遇到的问题按使用情境记下来「is the best way to seed the knowledge base」，这些文章先放 Draft / Not Validated，被复用并补上真实提问情境后再放开。— [KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)
- Zendesk：从 Intents 与 Macros 找最高频的请求与已被验证的解法；试点时只在最高频的意图上做自动化，有把握再扩。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)

#### 量化建议（都带出处与性质）
- 起步问题数：先审「前 20 个反复出现的问题」，文末建议「从你最重复的 10 个问题开始」；话题检测先设 5 个话题、跑两周。（厂商博客）— [Crisp playbook](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- 起步文章数：Zendesk Knowledge Builder 依据最近 30 天工单一次最多生成 40 篇文章草稿。（产品限制，不是建议值）— [Zendesk](https://support.zendesk.com/hc/en-us/articles/9966092609050-Announcing-the-general-availability-of-the-Knowledge-builder)
- 评测集规模：阿里云百炼官方写「准备至少 100 条测试用例，每条包含一个问题和对应的预期结果」，覆盖事实、比较、教程、分析四类问题；先完整跑一遍留作基线。— [阿里云百炼: RAG 效果优化](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- 评测集规模（另一口径）：飞书官网文章建议准备 10 到 20 个代表性问题作标准测试集，用典型用户身份提问，并把失败原因归为资料缺失、版本冲突、权限不符、问题含糊、需复核几类。（检索摘要）— [飞书官网](https://www.feishu.cn/content/article/7667878414023396328)
- 代表性：每种内容变体与格式至少两份测试内容。— [Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- 维护聚焦：只盯 Fin 参与率前 20% 的内容，解决率低于 90% 的才动。（厂商自述）— [Intercom](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)
- 预期管理：上线时自动解决率大约 30% 而不是 80%；每周迭代 4～8 周后爬到 50～60%。（厂商博客，无方法说明）— [Crisp playbook](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- 知识库很小时可以不做检索：小于 200,000 token（约 500 页材料）可整份放进提示词。— [Anthropic: Contextual Retrieval（2024）](https://www.anthropic.com/news/contextual-retrieval)

#### 小范围、高价值、迭代
- 「a curated set of pages beats a full-site crawl every time」；回答含糊时的修法是「deleting training sources, not adding them」；只在一个渠道（网页聊天）上先开，按数据决定扩不扩（"expansion decided by data, not enthusiasm"）。（厂商博客）— [Crisp playbook](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- 微软：先做试点，把 Copilot Studio 限定在治理良好、低风险的站点上，再扩。— [Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 从业者文章：不要把几十年攒下来的知识不加区分地倒进系统。（检索摘要）— [DZone](https://dzone.com/articles/scaling-rag-for-enterprise-applications-best-practices-and-case-studies)
- 评测集不能只有容易的题：「A dataset made only of easy factual lookups will pass everything and tell you nothing」；评分口径变了，评测集版本也要跟着变。（检索摘要）— [Towards Data Science](https://towardsdatascience.com/building-trustworthy-production-rag-systems-through-continuous-evaluation/)；[Statsig](https://statsig.com/perspectives/golden-datasets-evaluation-standards)
- 试点与真实规模差两个数量级的提醒：试点用 500 份精选文档与真实环境 50,000 份公司文档不是一回事（作者举例，非统计）。— [Shelf（厂商博客）](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)

#### 综合各家的步骤清单（每步出处见上）
- ① 定领域与使用人群、定指标（Zendesk Phase 1；Azure「Determine the solution domain」）。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)；[Microsoft Learn](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- ② 收集真实高频问题（工单、FAQ、宏、对话记录），取前 10～20 个。— [Microsoft Learn](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)；[KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)；[Crisp](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)
- ③ 给每个问题找（或写）回答它的那一份内容，同时清掉重复、过期、矛盾的。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)；[Shelf](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)
- ④ 把「问题—出处原文—标准答案」留成评测集，含文档答不了的题，先跑一遍留基线。— [Microsoft Learn](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)；[阿里云百炼](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- ⑤ 小范围试点（一个渠道 / 最高频意图 / 低风险站点）。— [Crisp](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)；[Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)；[Microsoft Learn](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- ⑥ 按没答好的问题每周补缺口，知识每改一次重跑评测。— [Intercom](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)；[Kapa](https://docs.kapa.ai/analytics/coverage-gaps)

### Inferences
- 冷启动的计量单位应该是「问题」而不是「文件」：各家给出的数字（10、20、40、100）量的都是问题数或由问题生成的文章数。对不懂 AI 的业务用户，「你们最常被问的十件事是什么」比「请上传核心文档」更容易回答，而且直接产出评测题。
- 还没有对话日志时（真正的冷启动），可用的问题来源按各家说法依次是：现成的 FAQ / 快捷回复 / 工单（Azure、Intercom、Zendesk）→ 让一线人员当场报出自己最常遇到的十个问题（KCS）→ 从已有文档反向生成问题再让人核（Azure）。
- 评测集规模的两个口径（10～20 对 ≥100）对应两个阶段：前者够判断「这一批内容入对了没有」，后者才够做参数调优的对照。

### Gaps
- 未查到 Gartner、Forrester、McKinsey、APQC、信通院关于「冷启动先放多少份文档 / 覆盖多少比例高频问题」的公开量化建议。
- 「先放 20～50 份核心文档、覆盖 80% 高频问题」这类说法未找到可核实的出处；检索摘要里见到过几条未能核实原页的说法（「先自动化最常见的两三个简单问题」「聚焦工单量最高的前 20～30 个问题」「先放浏览量最高的 50 篇文章加最近 6 个月已解决的二线工单，聊天记录等安全审查与清理后再加」「每月复盘未答问题并指定负责人」），出自 [SleekFlow 博客](https://sleekflow.io/blog/launch-enterprise-cx-ai-agent)、[My AskAI 上线清单](https://myaskai.com/build-ai-support-agent/ai-support-agent-launch-checklist)（打开时返回 403）、[Customer Success Collective 的 playbook PDF](https://www.customersuccesscollective.com/content/files/2026/02/AI---first-support-playbook.pdf) 中的某几篇，没能逐条对上出处，引用前需要再核。
- Intercom「The first 90 days with AI: A 4-step guide」一文没能打开正文。
- KCS 关于历史遗留内容（legacy data）迁移比例的经验数字，本次读到的页面没有给。

## 5. 文档质量对 RAG 效果的影响有哪些公开的实测数据或权威说法？

### Takeaway
「数据质量决定效果」的方向有大量厂商、云平台与新基准支持，但可核实的硬数字很少：Gartner 的两个数是调查与预测（63% 的组织没有或不确定有合适的 AI 数据管理实践；预测到 2026 年无 AI 就绪数据支撑的 AI 项目 60% 会被放弃）；Anthropic 实测补上下文可把检索失败率降 35%～67%；流传很广的「80% 的企业 RAG 项目失败」「治理过的数据 85～92% 对 45～60%」查不到原始研究。

### Cited Findings
- Gartner 新闻稿（2025-02-26）：对 1,203 名数据管理负责人的调查（2024 年 7 月）显示 63% 的组织没有、或不确定自己有适合 AI 的数据管理实践；Gartner 预测到 2026 年，组织将放弃 60% 没有 AI 就绪数据支撑的 AI 项目。后者是预测不是测量，且限定在「缺 AI 就绪数据的项目」，不是全部 AI 项目。— [Gartner press release](https://www.gartner.com/en/newsroom/press-releases/2025-02-26-lack-of-ai-ready-data-puts-ai-projects-at-risk)
- Anthropic（2024）实测：给切片补上文档级上下文后，前 20 条检索失败率 5.7% → 3.7%（降 35%）；加上下文化的 BM25，→ 2.9%（降 49%）；再加重排，→ 1.9%（降 67%）。这量的是「切片是否自带足够上下文」对检索的影响。— [Anthropic: Contextual Retrieval](https://www.anthropic.com/news/contextual-retrieval)
- 微软官方的机制性说明：Copilot Studio 对 SharePoint 只取搜索前三条结果来生成回答——重复或过期的页面一旦排进前三，就直接挤掉正确内容。— [Microsoft Learn](https://learn.microsoft.com/en-us/microsoft-copilot-studio/nlu-generative-answers-sharepoint-onedrive)
- 微软官方表述：「Language models and other AI services don't produce good results if you provide them with poor-quality content.」；带元数据可「reduces the risk of surfacing outdated or off-topic content」。— [Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)；[Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- AWS 官方表述：RAG 应用输出的真实性取决于源数据的真实性。— [AWS](https://docs.aws.amazon.com/ai/responsible-ai/q-business-for-rag-apps/overview.html)
- 学术表述（ECKM 2026）：「RAG is only as strong as the underlying corpus: when key information is missing, outdated, or fragmented, retrieval cannot fill the gaps.」— [Roudiere & Lento](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 新基准把脏数据当成常态来建模：EnterpriseRAG-Bench（arXiv 2605.05253）的语料约 50 万份文档，特意包含放错位置的文档、近似重复、互相矛盾与过期的信息，并设有「文档互相矛盾」的题型；LayerRAG-Bench（arXiv 2607.27353）把陈旧索引、冲突证据列为故障类型。这是基准设计，不是失败率统计。— [EnterpriseRAG-Bench](https://arxiv.org/html/2605.05253)；[LayerRAG-Bench](https://arxiv.org/pdf/2607.27353)
- Shelf（厂商博客）的主张与举例：多数企业 RAG 失败不在模型或管线而在数据层；「Removing outdated and duplicate content improves enterprise RAG accuracy more than any retrieval optimization」；举例说新旧两版退货政策并存时「in 50% of cases, the agent may inform the customer of terms that are no longer in effect」。全文没有引用任何研究，50% 是假设情景。— [Shelf](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)
- 未能溯源的流行数字：「80% 的企业 RAG 项目会遭遇严重失败」（Atlan、Analytics Vidhya 等转述）、「治理过的数据检索准确率 85～92%，未治理的 45～60%」（Atlan）；Atlan 另引一项 2024 年 JMIR Cancer 研究称精选知识库幻觉率 6%、通用网页检索 35%（癌症领域，二手引用，未核原文）。— [Atlan](https://atlan.com/know/llm-knowledge-base-data-quality/)；[Analytics Vidhya](https://www.analyticsvidhya.com/blog/2025/07/silent-killers-of-production-rag/)
- VentureBeat 报道引用的 2024 年企业 RAG 研究：对知识库内容做相对简单的改动就能影响系统表现；检索回更多上下文也可能带进互相冲突的信息。（检索摘要）— [VentureBeat](https://venturebeat.com/ai/companies-can-build-rag-in-days-making-it-reliable-enough-to-run-the-business-is-much-harder)
- Intercom 自述：靠内容回答的信息类咨询自动化率 97%；判断文章好坏看解决率（低于 90% 要优化）而不是浏览量。— [Intercom](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)
- Zendesk 引用的客户案例（厂商自述）：Qualia 99% 的文章在 30 天内被客户引用过，首次回复时间从 144 分钟降到 34 分钟；Humi 应用内工单 57% 被分流。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)

### Inferences
- 对外讲「为什么不能一股脑全放」时，站得住的说法是机制（只取前几条、新旧并存就可能取到旧的、切片离开上下文就读不懂）加 Gartner 的调查数，而不是「80% 失败」这类查不到出处的数字。
- 公开的实测数据集中在「切片上下文」「检索策略」，几乎没有公开研究单独量过「重复 / 过期文档占比每升高多少，错误率升多少」。

### Gaps
- 未查到关于「重复 / 过期内容占比 → 回答错误率」的公开对照实验数据。
- 「80% 失败」「85～92% 对 45～60%」的原始研究未找到；JMIR Cancer 那项研究未核原文。
- Forrester、McKinsey、APQC、信通院的相关量化结论本次未检索到。
- Shelf 之外是否有厂商发布过带方法说明的企业知识库质量普查（重复率、过期率），未查到。

## 6. 对话式引导（conversational onboarding / AI-guided setup）有哪些公开的设计要点？

### Takeaway
没有查到专门针对「AI 对话引导建知识库」的权威设计规范；可引用的是三类相邻资料：NN/g 的向导（wizard）设计建议、Google PAIR《People + AI Guidebook》的 AI 产品上手原则、以及 AI 访谈产品与论文里已经验证过的具体做法。它们合起来覆盖了任务书列的每一条：一次一件事、给例子、可跳过、显示进度、先做最有价值的、每步落成可见结果、能回头接着做。

### Cited Findings

#### NN/g：向导设计建议
- 适用场景：「Use wizards for novice users or infrequent processes (e.g., configuration or setup).」；常做的任务不该用向导，要另给快路。— [NN/g: Wizards](https://www.nngroup.com/articles/wizards/)
- 一页对应多步流程里的一步；每一步要自足——「Wizard steps should be self-sufficient」，不需要用户去别处或回前面找信息。— [同上](https://www.nngroup.com/articles/wizards/)
- 显示整个流程：用步骤列表或图示标出当前在哪一步，每步一个短而具体的名字；按钮写接下来实际要做的事，不写泛泛的「下一步 / 上一步」。— [同上](https://www.nngroup.com/articles/wizards/)
- 存档续做：「Allow users to exit the wizard midway and save state. Allow them to resume the process at a later time.」— [同上](https://www.nngroup.com/articles/wizards/)
- 按前面的回答分支，只让人看到与自己情况相关的步骤。— [同上](https://www.nngroup.com/articles/wizards/)

#### Google PAIR《People + AI Guidebook》：AI 产品的上手
- 分阶段上手，讲清「what it can do, what it can't do, how it may change, and how to improve it」。— [PAIR: Mental Models](https://pair.withgoogle.com/chapter/mental-models/)
- 第一次用就把能做与不能做说在前面："Be up-front about what your product can and can't do the first time the user interacts with it."— [同上](https://pair.withgoogle.com/chapter/mental-models/)
- 讲好处不讲技术："focus on how it specifically makes part of the experience better or delivers new value."— [同上](https://pair.withgoogle.com/chapter/mental-models/)
- 功能在用得上的那一刻才介绍："Try to avoid introducing new features when users are busy doing something unrelated."— [同上](https://pair.withgoogle.com/chapter/mental-models/)
- 上手要短，并给一个低风险、可撤回的动作马上试："Suggest a low-risk or reversible action they can try right away."— [同上](https://pair.withgoogle.com/chapter/mental-models/)
- 不常用的产品，用户的理解会随时间淡掉，要定期提醒、功能有明显变化时重新引导。— [同上](https://pair.withgoogle.com/chapter/mental-models/)

#### 对话式表单与上手向导（厂商 / 从业者文章，观点性，彼此有分歧）
- 一屏只做一件事；即使题数相同，一次一题也显得更轻；例外是紧密相关的一对（如姓与名）不必拆。— [Jotform](https://www.jotform.com/blog/conversational-form-design/)；[Fillout](https://support.fillout.com/blog/one-question-at-a-time-form)
- 进度要真实：分支流程里进度应反映这个人自己的路径，显示的总长与实际不符会毁掉信任。— [screensdesign](https://screensdesign.com/articles/onboarding-progress-indicator-examples/)
- 跳过的分歧：一种看法是可跳过的步骤会被跳过、不可跳过的步骤会让人整个放弃；另一种建议是跳过的标签要具体（跳过这一题与跳过整个设置不是一回事），并说明为什么问这个。回来续做时直接回到下一个没做完的决定，不重放开场白。— [Kompassify: onboarding wizard guide](https://kompassify.com/blog/onboarding-wizard-guide)
- 把步骤砍到「没有它产品就用不了」的那几样，其余能缺省的都缺省。— [同上](https://kompassify.com/blog/onboarding-wizard-guide)

#### 已落地的 AI 引导 / 访谈产品里的具体做法
- 先读已有材料，只问没写下来的；可说可打字；可暂停后回来接着做；不用准备。— [Colossyan](https://www.colossyan.com/features/knowledge-capture/)
- 每完成一节出确认页让人审改；随时能看全部草稿；能锁定一节不让 AI 再改；能看这一节的要求与完成度得分；能上传文件让系统自动抽取补进草稿。— [ECKM 2026 论文](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 反面教训：一条消息问两三个问题、总盯着同一条未达标的要求追问，用户反馈「重复」；最耗时的一节满意度最低，过半的人用锁定强行跳过。— [同上](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 先给预览、人认可再生成：Zendesk Knowledge Builder 先出结构预览，可改输入重新生成（最多 10 次），认可后才生成草稿。— [Zendesk](https://support.zendesk.com/hc/en-us/articles/9409324793498-Creating-help-center-content-using-ticket-data-and-generative-AI)
- 每条建议带证据、带前后对比、点接受即生效：Intercom Fin 的内容建议。— [Intercom](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)
- 先做最有价值的：从最高频的意图 / 最重复的十个问题开始。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)；[Crisp](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)

### Inferences
- 任务书列的七条在公开资料里各有落点：一次问一件事（NN/g 一步一事 + ASK 的反面教训）；给出例子（Microsoft 文档每条建议都配示例页面、ASK 原流程给「示例问题」引导填写——但「引导提问时要举例」本身没有查到专门的研究）；允许跳过（Colossyan 的暂停、ASK 的锁定）；展示进度（NN/g 步骤列表、ASK 的要求得分）；先做最有价值的（高频问题优先）；每一步落成可见结果（确认页、草稿随时可看、接受即生效）；回头接着做（NN/g 存档续做、Colossyan 暂停返回）。
- 「跳过」在引导建库里需要分三种并各记一笔：现在没空（以后再问）、我们没有这类东西（不再问）、不知道（换个人问 / 降低要求）。ASK 的作者也提出对用户答不上来的要求应当降低门槛。
- PAIR 的「先说不能做什么」「给一个可撤回的小动作」对应到建库引导：第一步就让用户拖一份文件、当场看到它被放到哪一类，并且能撤回。

### Gaps
- 未查到专门针对「对话式 AI 引导用户建知识库」的公开设计指南或对照实验；本节的权威来源（NN/g、PAIR）讲的是向导与 AI 产品上手的一般原则。
- 「一次问一个问题比一次问多个完成率高多少」未查到带方法的公开数据；厂商博客的说法互有分歧且无数据。
- Microsoft HAX（Guidelines for Human-AI Interaction）、Google Conversation Design 指南本次未检索。

## 7. 知识治理：谁负责、怎么审、有效期与复审、版本替换、来源可追溯、权限分级，业界怎么做？

### Takeaway
公开做法收敛到六件事：每份内容有具名负责人；发布前有审批、草稿不可见；带有效期或复审周期，到期通知负责人；新版替换旧版时旧版标「已被取代」并归档，只留一份正本；回答能追到原件、改索引不改原件；权限在检索之前按提问人身份过滤，敏感内容另加标签。两家产品（Guru、Notion）把「验证」做成了一等功能，其中 Guru 已把定期提醒让位给 AI 自动巡检。

### Cited Findings

#### 负责人
- 每个站点确认有指定的 owner；内容类型里带 owner 字段；培训内容负责人按规范维护。— [Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 给内容指定 owner、由领域专家复核自己那一块；用共享任务板（文中举 Trello、Asana 等）跟踪更新、建议与审计，责任到人。— [Intercom best practices](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Intercom KM](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)
- Zendesk：负责人与治理规则在规划阶段就定；知识管理者的角色从写文章转向监督 AI、把一线人员的做法沉淀成结构化知识。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)
- KCS：最贴近工作的人负责创建与维护内容；文章在被复用时接受检查与改进（"reuse is review"）。— [Guru: What is KCS](https://www.getguru.com/reference/what-is-knowledge-centered-service)；[BMC](https://blogs.bmc.com/what-is-knowledge-centered-support-kcs-explained)
- 每个知识域一位负责人、按计划的周期复审。（厂商博客）— [Shelf](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)

#### 审核流程
- 文档库开版本控制，考虑「发布版本需审批」，草稿在批准前不可见。— [Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- AI 生成的内容一律先成草稿、人审后发布：Zendesk Knowledge Builder 的文章存为草稿；Intercom 的建议需有内容管理权限的人接受；Colossyan 的 knowledge pack 要签字才往下走；ASK 每节一个确认页。— [Zendesk](https://support.zendesk.com/hc/en-us/articles/9409324793498-Creating-help-center-content-using-ticket-data-and-generative-AI)；[Intercom](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)；[Colossyan](https://www.colossyan.com/features/knowledge-capture/)；[ECKM 2026](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 高风险内容由负责人确认：腾讯乐享的 AI 巡检只发现问题，业务口径冲突或高风险内容由责任人确认。— [中国日报网](https://cn.chinadaily.com.cn/a/202611/02/WS6ae801f8e4b09a165c792dd8.html)
- KCS 的文章状态：未经复用验证的文章处于 Draft / Not Validated，不对客户开放。— [KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)

#### 有效期与复审提醒
- 保留与到期策略：「HR policies autoexpire after one year unless renewed」；用 Power Automate 在文档到期复审或有新版发布时通知负责人，并按复审日期自动归档或改状态；定期审计文档库。— [Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- Notion 页面验证：可设一段有效期或无限期；到期后负责人在 Notion 收件箱与邮件里收到通知并被要求复核；建议按内容类型定复审节奏（如活动素材每月、品牌规范每季）；把「验证页面」列为内容创建的最后一步。— [Notion help](https://www.notion.com/help/guides/verify-knowledge-your-teammates-can-trust-with-page-verification)
- Guru 卡片验证：验证间隔会定期提醒指定的验证人；但官方现在对多数内容建议选 "Does not expire"，把持续的质量检查交给 Knowledge Agents 自动做；验证一张卡片约 1～2 分钟。— [Guru help: verification](https://help.getguru.com/docs/verifying-and-unverifying-cards)；[Guru blog](https://www.getguru.com/blog/introducing-verification)
- Intercom 的维护节奏表（厂商自述）：产品更新每周约 30 小时；AI 建议每周 1 小时；同事反馈每周 5 小时；AI 优化每月 1 小时；补「预期行为说明」每月 1 小时；任务板持续维护。— [Intercom KM](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)

#### 版本替换
- 归档或删除重复、过期内容，「ensure only one authoritative copy exists in the published library」；用元数据标 current / archived / superseded。— [Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 重复文档标明主版本，过期内容加状态标记。（检索摘要）— [飞书官网](https://www.feishu.cn/content/article/7667878414023396328)
- 检索时识别重复与近似重复，并用互动与归属信号判断正本。（厂商自述）— [Glean](https://www.glean.com/perspectives/how-should-i-evaluate-enterprise-ai-knowledge-management-software-for-content)

#### 来源可追溯（保留原件）
- 百炼：对切片的修正「仅影响索引中的切片，不会修改源文档」。— [阿里云百炼](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- 评测集里每条上下文要记页码与原文。— [Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- Galorath：产物可审计，回答「with full traceability to source inputs」。（厂商自述）— [Galorath](https://galorath.com/seerai/agents/knowledge-capture/)
- 从业者文章：给每个文本块补权限、版本、来源、责任人元数据，防止知识库随时间变脏。（检索摘要）— [人人都是产品经理](https://www.woshipm.com/ai/6394287.html)

#### 权限分级
- Copilot Studio「returns only what each user is authorized to see」；默认分享改成「指定人员」，隐藏「除外部用户外的所有人」这类宽范围选项；用数据访问治理报告找出过度共享的站点；审计并执行敏感度标签（Confidential、Highly Confidential）与加密。— [Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 切分时要保留访问权限：不同用户只能看不同内容时，必须弄清怎样在切片方案里保住这些权限。— [Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)
- 飞书：按提问者本人身份与文档权限检索，员工无权访问的文档 AI 不会越权给出；知识库空间管理员可授权哪些人编写权威内容。（检索摘要）— [飞书官网](https://www.feishu.cn/content/article/7667878406574328795)
- 从业者文章：「真正的权限控制，必须发生在检索之前」，不能只靠提示词约束模型。（检索摘要）— [人人都是产品经理](https://www.woshipm.com/ai/6394287.html)
- 按人群分内容：Intercom 用 audience 规则把内容限定给特定用户段；多品牌工作区给 audience 加品牌属性。— [Intercom best practices](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Intercom suggestions](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)

### Inferences
- 治理要素与入库元数据是同一组字段：负责人、生效日期、有效期 / 复审日期、适用范围（地区 / 人群 / 产品）、状态（现行 / 已取代 / 归档）、来源原件。入库引导时一次问齐（或由程序从文件里读出来请人确认），之后的到期提醒、版本替换、权限过滤才有依据。
- 行业趋势是把「定期提醒人去验证」换成「AI 巡检发现问题、人只确认有问题的」（Guru 的建议、腾讯乐享的 AI 巡检、Intercom 的矛盾 / 重复建议），原因多半是定期验证的负担没人扛得住——这一点是推断，各家没有明说。
- 飞书式「不整理、直接按权限读全部群聊与文档」与 KCS / Zendesk 式「精选、结构化、受治理」是两条路线；前者省掉入库引导，但把治理压力全压在源头权限与内容质量上。

### Gaps
- Gartner、Forrester、McKinsey、APQC、信通院关于企业 AI 知识治理（角色设置、RACI、复审周期基准）的公开文章本次未检索到。
- 复审周期的行业基准（多久复审一次合适）未查到带依据的数字，只有 Microsoft 的示例（HR 政策一年）与 Notion 的示例（每月 / 每季）。
- 「保留原件」作为明确建议的官方原文只查到百炼的侧面表述；其余为厂商自述或从业者文章。
- 腾讯乐享、飞书的治理功能细节（入口、字段）未在官方帮助中心核实。

## 8. 常见失败原因是什么，对应怎么预防？

### Takeaway
公开资料反复点名的五种失败——一股脑全倒进去、没人维护、过期内容被检索到、文件互相矛盾、答非所问——都指向同一个根因：把知识库当成一次性的文件搬运。对应的预防办法也是成套的：按问题精选、指定负责人与节奏、有效期与状态、冲突标出来由人定、用评测集与未答问题持续校。

### Cited Findings

#### 一股脑全倒进去
- 现象与说法：不要把几十年攒下来的知识不加区分地倒进系统（检索摘要）；试点 500 份精选文档与真实 50,000 份公司文档的表现不是一回事；清理之前先做 ROT（冗余、过时、琐碎）审计。— [DZone](https://dzone.com/articles/scaling-rag-for-enterprise-applications-best-practices-and-case-studies)；[Shelf](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)
- 预防：精选页面胜过整站抓取；回答含糊时删来源而不是加来源；按需求建、没有需求不加内容；先在低风险、治理好的范围试点。— [Crisp](https://crisp.chat/en/blog/how-to-build-an-ai-agent-for-customer/)；[KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)；[Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)

#### 没人维护
- 现象与说法：一次性清理撑不住，要持续监测退化；没有维护时更强的搜索只会更快暴露过期材料；Rovo 不会替你做内容卫生，清理落在管理员身上。— [Shelf](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)；[Glean](https://www.glean.com/perspectives/how-should-i-evaluate-enterprise-ai-knowledge-management-software-for-content)；[Atlassian community](https://community.atlassian.com/forums/App-Central-articles/Your-Rovo-Rollout-Might-Have-a-Knowledge-Problem/bc-p/3255028)
- 一个可参照的基线：靠人自觉填写经验文档时，一年只交了应交量的 25%，其中三分之一还要返工。— [ECKM 2026](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)
- 预防：规划阶段就定负责人、复审节奏、下线规则；每周审 AI 建议与同事上报、每月做一次优化；给一线人员一个上报内容问题的简单入口。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)；[Intercom KM](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)

#### 过期内容被检索到
- 现象：新旧两版政策并存时检索可能取到任一版（Shelf 的假设情景）；从业者帖称加上时间类元数据后才避开了按旧内容作答（个例）。— [Shelf](https://shelf.io/blog/why-enterprise-rag-fails-the-data-layer-problem/)；[DEV Community](https://dev.to/mahakfaheem/the-problem-my-aws-q-business-bot-didnt-understand-my-data-1ob6)
- 预防：到期策略与复审日期、到期通知负责人、过期内容归档或标 superseded；过期信息在源头归档或删除；按「最后更新时间」排序排查；验证过的页面在检索里优先。— [Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)；[Devoteam](https://uk.devoteam.com/?p=10034)；[Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Notion](https://www.notion.com/help/guides/verify-knowledge-your-teammates-can-trust-with-page-verification)

#### 互相矛盾的文件
- 现象：企业语料里近似重复与互相矛盾的信息是常态，新基准专门设了「文档互相矛盾」的题型；检索回更多上下文也可能带进冲突信息。— [EnterpriseRAG-Bench](https://arxiv.org/html/2605.05253)；[VentureBeat](https://venturebeat.com/ai/companies-can-build-rag-in-days-making-it-reliable-enough-to-run-the-business-is-much-harder)
- 预防：保持一份经审计的 single source of truth；系统主动找出矛盾与重复交给人审（Intercom 的 "Review contradictory content" / "Review duplicate content"、腾讯乐享的冲突检测）；AI 采集知识时遇到说法不一要标出来而不是悄悄选一个；社区建议让 agent 在来源冲突时指出冲突而不是猜。— [Zendesk guide](https://www.zendesk.com/blog/zendesk-insights/expertise/getting-ai-right-starts-with-knowledge-a-guide-for-service-leaders/)；[Intercom](https://www.intercom.com/help/en/articles/11394959-use-ai-powered-suggestions-to-improve-fin)；[中国日报网](https://cn.chinadaily.com.cn/a/202611/02/WS6ae801f8e4b09a165c792dd8.html)；[Colossyan](https://www.colossyan.com/features/knowledge-capture/)；[Atlassian community](https://community.atlassian.com/forums/App-Central-articles/Your-Rovo-Rollout-Might-Have-a-Knowledge-Problem/bc-p/3255028)

#### 答非所问
- 原因（百炼官方对照表）：召回不到——知识缺失、源格式差、语言不一致、术语不统一；召回了不相关的——类别混放、文档相似；切片残缺——切得太短太长或断在句中；多知识库互相干扰。— [阿里云百炼](https://help.aliyun.com/zh/model-studio/use-cases/rag-optimization)
- 原因（机制）：切片离开上下文就不知道说的是谁、哪段时间；没有清晰标题时模型可能从错的小节取内容；只取前三条结果。— [Anthropic](https://www.anthropic.com/news/contextual-retrieval)；[Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)；[Microsoft Learn](https://learn.microsoft.com/en-us/microsoft-copilot-studio/nlu-generative-answers-sharepoint-onedrive)
- 预防：每节自足（重述主语与问题）、一节一个主题、开头摘要、标签与元数据过滤、统一术语；高参与低解决的文章按「不准 / 不全 / 范围不清」三类排查；把失败原因分类记录（资料缺失、版本冲突、权限不符、问题含糊、需复核）；评测集里放文档答不了的题，检验系统会不会说不知道。— [Intercom](https://www.intercom.com/help/en/articles/7860255-fin-ai-agent-content-best-practices)；[Intercom KM](https://www.intercom.com/help/en/articles/11782981-mastering-knowledge-management-for-ai-first-support-with-fin)；[飞书官网](https://www.feishu.cn/content/article/7667878414023396328)；[Microsoft Learn: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase)

#### 其他被点名的失败
- 过度共享：权限松导致不相关或敏感内容出现在回答里。预防：最小权限、敏感度标签、先从低风险站点试点。— [Microsoft Learn: ESS](https://learn.microsoft.com/en-us/copilot/employee-self-service/optimization-sharepoint)
- 只测容易的题：全是简单事实题的评测集「will pass everything and tell you nothing」。（检索摘要）— [Towards Data Science](https://towardsdatascience.com/building-trustworthy-production-rag-systems-through-continuous-evaluation/)
- 由不了解使用情境的人预先写内容：研发写的文章讲的是「怎么造的」，不是用户怎么用、哪里会坏。— [KCS Technique 5.7](https://library.serviceinnovation.org/KCS/KCS_v6/KCS_v6_Practices_Guide/030/040/010/050)
- AI 采集 / 生成的内容不校对：访谈式生成仍偶有幻觉，必须人工校对；有案例是 AI 把核心计算逻辑理解错、靠领域专家纠正（后者为检索摘要）。— [ECKM 2026](https://papers.academic-conferences.org/index.php/eckm/article/download/4875/4580)；[codecentric](https://www.codecentric.de/en/knowledge-hub/blog/the-accessible-domain-knowledge-engineering-for-ai-assisted-development)

### Inferences
- 五种失败里有四种（全倒、过期、矛盾、没人管）在入库那一刻就能预防：入库引导如果逐份问清「这是不是现行的那一版」「和库里哪一份讲的是同一件事」「谁负责、到什么时候」，并拒收或暂存答不上来的文件，后面的检索调优压力会小很多。
- 「答非所问」排查顺序可以固定：先看是不是知识缺失（缺口），再看是不是版本冲突，再看权限，最后才是检索参数——飞书的五类归因与百炼的对照表都把内容问题排在参数之前。
- 失败案例的公开材料以厂商与从业者叙述为主，少有带数据的事后复盘；引用时应写成「常见说法」而不是「统计结论」。

### Gaps
- 未查到带数据的企业 RAG / 知识库项目失败事后复盘（按原因分类的占比）。
- 「没人维护」导致的效果衰减速度（多久不维护、准确率掉多少）未查到公开数据。
- Gartner、Forrester、McKinsey、APQC、信通院对失败原因的归类本次未检索到。
