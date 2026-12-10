# 玻璃深加工厂设备能力：ERP/MES 怎么建模、AI 问卷怎么问（调研笔记，2026-11-15）

> 说明：本笔记的网络检索共约 19 次，**厂商一手文档很少公开**（A+W、LiSEC 的说明书、Softsolution / FeneVision / Glaston 软件、国内玻璃 ERP 的产品手册都没找到可读原文）。凡是只从搜索引擎摘要得到、没能打开原文逐字核对的，下面都标了「搜索摘要」。「Inferences」里的内容是我的推断或领域常识，没有出处，别当成厂商事实转述。内部依据（本仓库的配置与留档）用本地文件链接标出。

## 一、各家玻璃 ERP/MES 怎么存设备能力、有哪些字段、下单时是否自动校验

### Takeaway
能查到的公开资料只证实了一个共同做法：**下单时按存在 ERP 里的主数据（产品 / 工艺 / 设备限制）跑一遍「限制检查 / 合理性检查」，过了才进生产**（A+W iQuote、LiSEC GPS.order）；具体字段表、公式写法、是否按厚度分档等细节，公开资料一概没有，Softsolution Prisma、FeneVision、Glaston、Optima 与国内玻璃 ERP 都没找到可引用的说明。

### Cited Findings
**A+W（Albat+Wirsam）**
- iQuote 网上下单：整张订单要过一遍「基于 A+W Business 里存的主数据的限制检查（restriction check）」，目标是过了检查的订单就造得出来、客户提交不了工厂做不了的配置；多数网上订单「直接或经简短检查后」转入生产（搜索摘要，原文未能打开逐字核对）— [A+W 博客 Industry 4.0 begins in the office](https://blog.a-w.com/us/industry-4.0-begins-in-the-office)；[glassonweb：Osby Glas 经 A+W iQuote 网店下单](https://www.glassonweb.com/news/osby-glas-continues-expand-ordering-aw-iquote-webshop)（该页 2026-11-15 抓取 404）
- A+W Business Pro 提供「自由的、基于公式的设备与工序限制（formula-based machine and work process restrictions）」，并能在发货时产能不足的情况下自动顺延生产日期（搜索摘要；我抓取该 URL 只拿到首页，没核实原文）— [A+W BUSINESS 页](https://www.a-w.com/us/?p=22756)
- A+W Business 产品页本身只写到：特殊 BOM（parts list）跟踪产品每一部分；Barcode Manager「按条码读数更新产能（Capacity updates based on barcode readings）」「扫码启动机器、控制加工」；Logistics Optimizer「考虑货车限制、隧道和交通」「按地址与重量自动建 / 优化路线」；iShape 可数字化「非矩形或超大的异形」——页面上**没有**设备尺寸 / 重量限制的具体字段 — [A+W Business](https://www.a-w.com/uk/products/a-w-clarity/a-w-business/)
- A+W Production（排产）把「设备与加工顺序（machines and processing sequences）」当约束，规划时用「多种限制，包括设备、工序顺序等（various restrictions, including machines, process sequences, etc.）」；支持多层级生产流程；「多条生产线间自动分配负荷」；「同步多张切割台，可同时切割和掰片多种玻璃」；产能规划是另购模块 A+W Capacity Planner；Capa View 按「可配置的设备组」看负荷；DynOpt 直接出料到一条或多条中空线；实时识别瓶颈 — [A+W Production 宣传单（PDF）](https://www.a-w.com/wp-content/uploads/2022/07/us_Flyer_AW_Production_170616.pdf)
- A+W Enterprise 的关键卖点之一是「可视化的数据录入辅助」，减少录入错误、加快订单处理（搜索摘要）— [A+W Enterprise](https://www.a-w.com/uk/products/a-w-clarity/a-w-enterprise/)
- 搜索引擎自己的结论：没有独立来源证实 iQuote 的检查是否执行设备产能限制，资料多为厂商宣传 — 同上 A+W 搜索结果

**LiSEC**
- GPS.prod 是平板玻璃的排产软件，覆盖生产计划、排程、切割优化、排序、补片（remake）管理；订单「按交期和设备特定要求（machine-specific requirements）精确排产」；生产进度实时报给厂部和销售 — [LiSEC prod](https://www.lisec.com/solutions/software/detail/production-planning/prod)（另一个产品页 production-order-management/prod 2026-11-15 抓取 404）
- 订单录入在另一个产品 GPS.order：异形、特殊产品组成「以及全部加工细节都做合理性检查（checked for plausibility）」，集成一直深到加工设备（CNC 代码转换器）（搜索摘要）— [LiSEC 软件目录（issuu）](https://issuu.com/lisec/docs/software_catalog)
- 没找到 GPS.order 的合理性检查与 GPS.prod 排产之间如何衔接、GPS.prod 本身是否对设备产能做可行性检查的资料 — 同上

**其余几家**
- Softsolution：检索只找到它的 LineScanner（在线检测表面质量、边部缺陷、尺寸），没有任何关于 Prisma 的路线 / 尺寸限制资料 — [glassonweb 相关产品目录](https://www.glassonweb.com/products/related/934)
- 俄罗斯 1C 的玻璃加工客户案例：ERP 按客户订单、兼顾每个生产阶段组织生产计划，加快复杂定制产品的规格计算（未提尺寸上限校验）— [1C：GlassTechnology Nayada group](https://1c-dn.com/success_stories/manufacturing/glasstechnology-nayada-group/)
- Hegla：人工或纸质单据传信息比系统控制的流程更易错、更慢；理想做法是数据经接口集中进 MES 与生产计划软件 — [glassonweb：Software and automation at Hegla](https://www.glassonweb.com/news/software-and-automation-hegla-small-fast-working-steps)
- 国内案例（韩江 + 施耐德电气中空线）：MES 被称为「数字厂长」，接 ERP 订单、下连各类 PLC，做工艺参数下发、物料跟踪、质量追溯 — [澎湃新闻](https://www.thepaper.cn/newsDetail_forward_33209535)
- 加工厂的最小 / 最大尺寸要问加工厂，由加工厂的物理与机械能力决定成品尺寸能不能做（玻璃原片厂 Guardian 的术语表原话意思）— [Guardian Glass：Minimum and maximum sizes](https://www.guardianglass.com/eu/en/tools-and-resources/resources/glossary/minimum-and-maximum-sizes)

### Inferences
- 行业里「下单即校验」的做法是存在的、而且是卖点（A+W「过了检查就造得出来」、LiSEC「全部加工细节做合理性检查」），这与本项目收件箱「判工厂能做 / 外协 / 要确认」是同一类功能，方向没走偏。
- A+W Business Pro「基于公式的限制」说明大厂的限制**不只是最大最小值**，而是可以写条件（推测类似「厚度 ≤ 6 时钢化最大长 X、厚度 ≥ 8 时 Y」「中空总重 > Z 走另一条线」）。本项目目前只有最大 / 最小 + 一个 `confirm_long` 档，没有条件式限制——这条是推断，A+W 原文没核到。
- A+W 把限制分成「设备限制」与「工序（work process）限制」两类，A+W Production 又把「加工顺序」当约束——即工艺路线本身是建模对象，不是只有一张设备表。
- 厂商资料普遍不公开字段级细节，若要再往下查，只能靠厂商在线帮助（A+W / LiSEC 客户门户需登录）、展会演示视频或找用过这些系统的工厂要截图。

### Gaps
- A+W / LiSEC 设备主数据的具体字段名、是否按厚度分档、是否有单片重量 / 面积 / 长宽比限制：没找到原文。
- Softsolution Prisma、FeneVision、Glaston MyGlaston（偏设备运行数据服务）、Optima / Opticut：没检索到任何关于「订单可行性校验 / 设备能力主数据」的公开资料。
- 国内玻璃 ERP（精为、华辰、玻璃之家、博科、智通等深加工 SaaS）：两轮中文检索都只出行业报告和二手设备信息，没有一家公开「设备档案字段」或「超规格提醒」的说明；需要找厂商演示或客户截图。
- A+W iQuote 那句「限制检查」的原文（glassonweb 页 404、A+W 的 Osby Glas 客户刊物 PDF 也 404），只能以搜索摘要为准。

## 二、玻璃 MES 的设备主数据标准字段（工作中心、产能、尺寸、厚度、重量、工艺代码），以及与 plant.example.yaml 的对照

### Takeaway
通用 MES / ERP 标准（ISA-95、工艺路线）给出的是「设备类 + 属性 + 工艺段（process segment）+ 工艺路线（工序号、工作中心、准备 / 加工时间）」这一骨架；玻璃设备的厂家规格书上实际写的字段是「最大 / 最小玻璃尺寸、厚度范围，且最大尺寸常随厚度变化」。本项目 `plant.example.yaml` 的「工序 → 设备 → 参数（带 ask 问句）」结构与之同构，但缺了按厚度分档、重量、产能、工艺路线 / 先后规则、来源与可信度这几类。

### Cited Findings
**通用标准**
- ISA-95 第 2 部分的对象模型里，除设备模型、工艺段模型外，还有「生产能力模型」与「工艺段能力模型」；2010 版把它们放在第 6 章「Operations capability information」「Process segment capability information」— [ANSI/ISA-95.00.02-2010 预览](https://webstore.ansi.org/preview-pages/ISA/preview_ANSI+ISA+95.00.02-2010+(IEC+62264-2+Mod).pdf)（搜索摘要）
- 在 ISA-95 的说法里，工艺段（process segment）定义的是「执行生产所用的那些工厂能力」；Sepasoft 的实现里一个工艺段必须挂且只挂一个设备复合属性 — [Sepasoft：Creating Process Segments](https://docs.sepasoft.com/articles/user-manual/creating-process-segments/)
- ISA 的一篇文章提议用「行业配置文件（profile）」定义标准设备类与标准属性 ID，例子是矿用卡车的最大速度、最大载重等「设备能力属性」——这是提议，不是现行强制 — [ISA InTech：Advancements in ISA-95](https://www.isa.org/intech-home/2017/january-february/features/advancements-in-isa-95)
- OPC UA 的 ISA-95 配套规范第一版只覆盖设备、实物资产、物料、人员模型，**工艺段与能力模型推迟到以后的版本** — [OPC Foundation：ISA-95 companion](https://reference.opcfoundation.org/ISA-95/docs/4.1)
- 通用 ERP 的工艺路线 = 物料加工 / 装配的工序序列，字段一般有工序号、工作中心代码、排队时间、准备时间、加工时间 — [CSDN：工艺路线](https://gitcode.csdn.net/6aa0d8b41a35784c842065dd.html)

**玻璃设备规格书上写的字段（举例，说明量级与写法）**
- Billco 平钢化炉：最大玻璃 94.49″×165.35″（2400×4200 mm）；另一页写厚度范围 3～19 mm（搜索摘要）— [Billco Tempering Solution](https://billco-mfg.com/?p=4913)
- Tamglass HTF Super-2436（二手）：玻璃尺寸 2400×3600 mm、厚度 4～19 mm，**并注明 10、12 mm 玻璃可处理更大尺寸**（即最大尺寸随厚度变）— [resale.info 二手设备](https://www.resale.info/cn/tamglass-glaston-htf-super-2436-ct-10-tamglass-htf-super-2436-玻璃钢化炉/No-167457573)
- South Tech TPG4221-A（二手）：平钢化最大 4200×2100 mm — [exapro](https://www.exapro.com/south-tech-tpg4221-a-p260210345)
- Glaston FC500-2848-470（2014 二手）：最大 110″×189″（2800×4800 mm）— [mmi-direct](https://mmi-direct.com/used-miscellaneous/glaston-fc500-2848-470-3743196-for-sale)
- Glaston Jumbo 系列：最大玻璃 3.3 × 18 m — [Glaston Jumbo & Jumbo XXL](https://glaston.net/machine/jumbo-and-jumbo-xxl/)
- A+W 的物流优化把「重量」与「货车限制、隧道」当约束（说明重量在玻璃业务链里是被建模的量，至少在发货端）— [A+W Business](https://www.a-w.com/uk/products/a-w-clarity/a-w-business/)

**本项目自己的依据（内部）**
- `plant.example.yaml` 结构：原片厚度清单、镀膜（无自有线、先钢后镀外协及触发词）、中间层（PVB / SGP 单张厚度与最多叠几张）、中空（层厚、间隔条种类）、设备（16 道工序，每台 `present` + `params`，参数有 `value / label / unit / ask`，尺寸按长边 / 短边比，`TODO(plant)` = 没填、`不限` = 填过不单独限）— [config/plant.example.yaml](file:///d:/明言大脑电脑版/config/plant.example.yaml)
- 厂里真实填表时出现的问题：设备表写平钢化炉长 22000、作业指导书写 18000，两者对不上（后来加了 `confirm_long`「超过多长要跟车间确认」）；钻孔「最大孔径」被厂里划改成「最小孔径」（钻头有最细一号，这一格才卡单子）；表上没填的「多玻多腔」「充氩」被当成不能，拿厂里自己开出去的五份真合同一跑全被误判外协，同日改口 — [config/plant.example.yaml 注释](file:///d:/明言大脑电脑版/config/plant.example.yaml)；[CLAUDE.md「工厂能力按公司下发」与「工艺审核第二版」两条](file:///d:/明言大脑电脑版/CLAUDE.md)
- 10-19 消化厂里的《工艺参数查缺补漏表》时，厂里写的「中空层厚度小于 30」「一道胶最多叠 2 张」这种「界 / 单值」装不进原表格，补了 `insulating.spacer_max_mm` 这类格；弯钢化炉的最小边程序不查 — [CLAUDE.md「真 qwen 跑七份真实单据」那条](file:///d:/明言大脑电脑版/CLAUDE.md)

### Inferences
#### plant.example.yaml 与行业做法对照：同构的地方
- 「工序 → 设备 → 参数」≈ ISA-95「工艺段 ↔ 设备类 ↔ 属性」，`present` 先问有没有、再问参数，等于「先确认设备类存在、再填属性」，方向正确。
- 尺寸按长边 / 短边比，比按宽 / 高比更贴近设备（进炉方向可转），这点与规格书写「最大 L×W」一致。
- `TODO(plant)` / `不限` 两种值把「没填」与「不限」分开，正好对应问卷方法学里「不知道 ≠ 0 / 不限」。

#### 缺的字段（按对判外协影响从大到小排，均为推断）
1. **按厚度分档的尺寸上限**：钢化炉最大尺寸随厚度变（Tamglass 那条已证实「10、12 mm 可更大」）；薄玻璃（3、4 mm）一般还有更小的最大尺寸与长宽比限制。建议参数支持 `by_thickness: [{max_thk: 5, max_long:…, max_short:…}, …]`，没有分档时退回单值。
2. **重量 / 单片面积上限**：中空线、夹胶合片台、翻片 / 吊装、架子与货车都限重（A+W 物流按重量算）；超厚超大的夹胶中空单片动辄数百公斤。建议：`max_weight_kg`（单片成品）、可由程序按 厚度×面积×2.5 kg/(m²·mm) 估算，不必让内勤算。
3. **成品总厚度 / 合片总厚度**：中空线、夹胶线、高压釜都有成品总厚上限（三玻两腔充氩的总厚很容易过线）；现在只有层厚清单与片数。
4. **长宽比（aspect ratio）、最小边与厚度的关系**：钢化窄条易炸、易变形，通常有「短边不小于 X 或长宽比不大于 Y」规则；现在只有 `min_short`。
5. **工艺路线 / 先后规则**：A+W Production 把「加工顺序」当约束。玻璃深加工常见硬规则：钻孔 / 开缺口 / 磨边必须在钢化前；钢化后不能再切；先钢后镀外协（已有）；均质只能在钢化后；夹胶 / 中空在最后。现在只有「先钢后镀」一条触发词，其余隐含在判法里。建议加一段 `routes`：每种产品类型（单片钢化 / 夹胶 / 中空 / 夹胶中空 / 弯钢 …）的标准工序序列 + 「某工序必须早于某工序」的约束，供程序判「这单的要求自相矛盾」。
6. **孔与边的几何规则**：最小孔径（已有）之外，孔距边、孔距角、孔间距与厚度的关系（常见经验是孔径 ≥ 厚度、孔边距 ≥ 2 倍厚度）——门夹 / 孔洞类单子靠它判；现在没有。
7. **产能（m²/天、炉次/小时）与交期**：A+W Business Pro 在产能不足时自动顺延日期，A+W Production 有产能规划模块。本项目只判「能不能做」不判「来不来得及」，产能字段可以先作为可选、问一句「一天大约能钢化多少平方」。
8. **Low-E 能力细分**：平钢化炉能不能钢化 Low-E（软膜 / 双银）、切割台有没有除膜（edge deletion）——现在只有弯钢化炉问了 `lowe_ok`。
9. **公差 / 精度**：磨边、切割的尺寸公差、对角线公差（客户标准对内控标准那条已在比，但设备侧没有）。
10. **每个值的来源与可信度**：建议每个参数多三格——`source`（铭牌 / 说明书 / 作业指导书 / 车间口头 / 估计 / 真单反推）、`answered_by`（谁答的）、`as_of`（日期）；`confidence`（确认 / 估计）。22000 vs 18000 那种冲突就能两个都记、标来源，而不是只能留一个。
11. **多台同类设备**：现在一工序一台；有两台钢化炉（大炉、小炉）或两条中空线的厂，判法应是「任一台能做即能做」，`plant.example.yaml` 已在 CNC / 水刀「任一台」上有类似口径，可推广成 `equipment.temper_flat: [ {name: 大炉…}, {name: 小炉…} ]`。

### Gaps
- 没找到玻璃专用的「设备主数据字段标准」（ISA-95 是通用骨架，行业 profile 只是提议；OPC UA 连能力模型都还没覆盖）。
- 没找到厂家规格书里「最大单片重量」「长宽比限制」「最小尺寸随厚度变化」的具体数值来源——上面「缺的字段」第 2～6 条是领域推断，要用厂里的作业指导书或设备说明书核实后再定字段。
- 二手设备与厂商页的规格是营销 / 转售信息，不是认证技术参数。

## 三、问卷 / 建档的最佳实践：先问什么、怎么问内勤能答、「不知道」怎么办、怎么核实

### Takeaway
对「事实类」技术参数，方法学共识是：**能合理期望知道的就不给「不知道」，可能真不知道的要给、并引出估计或转给知道的人**；配合「先问有没有再问参数」的渐进式提问、单位与范围校验、和「拿真实做过的单子反推 / 核对」——后者在本项目里已被证明最有效（五份真合同一跑就揪出误判）。

### Cited Findings
- 给「不知道」选项是标准做法，除非「不知道」不是合理回答（如问姓名）— [IDinsight：Survey says: I don't know](https://www.idinsight.org/article/survey-says-i-dont-know/)
- 应答人理应知道答案时（如「你多高」）不放「不知道」；不知道本身合理、而且「不知道」这件事有信息量时就放 — [SurveyMonkey：Don't know](https://surveymonkey.com/curiosity/dont-know)
- 取舍：放了「不知道」，有人知道也偷懒选它；不放，又会逼出无意义的猜测混进数据 — [SurveyMonkey：Don't know](https://surveymonkey.com/curiosity/dont-know)
- 没有明确的「不知道」选项时，部分不知道的人会选中间项（「隐藏的不知道」，主要见于态度题）— [Sturgis, Roberts & Smith（SAGE）](https://study.sagepub.com/sites/default/files/sturgisrobertssmith.pdf)
- 有研究认为「没有意见」比「不知道」措辞更不伤面子（搜索摘要，未逐篇核对出处）— [edustat：Don't know answers（PDF）](https://edustat.script.lu/sites/default/files/inline-files/Dont%20know%20answers.pdf)
- IDinsight 实地调查里一道数值题（用灯时长）有 13% 答「不知道」，建议培训访员先引出估计值再接受「不知道」— [IDinsight](https://www.idinsight.org/article/survey-says-i-dont-know/)
- 问卷最佳实践来自经验与方法学研究两方面，但关于「不知道」的证据仍有争议、实务做法差异很大 — [Krosnick & Presser, Handbook of Survey Research（2010）](https://web.stanford.edu/dept/communication/faculty/krosnick/docs/2010/2010%20Handbook%20of%20Survey%20Research.pdf)
- Xometry（B2B 制造平台）供应商档案里「车间能力」一栏决定合作方能看到哪些预匹配的活：「没把某项能力列进档案，就匹配不到需要它的活」；建议添了新机器就更新档案；证书由 Xometry 工作人员核验 — [Xometry：Optimize your Xometry profile](https://www.xometry.com/resources/shop-tips/optimize-your-xometry-profile/)
- 第三方指南：Xometry 入驻要先做一件测试件证明质量与精度，再做门户培训、最终批准；要求提交完整的设备清单（第三方资料，可信度一般）— [sigmatechnik：Xometry Supplier Requirements](https://sigmatechnik.com/cnc-factory/xometry-supplier-requirements-a-comprehensive-guide)
- 本项目内部经验：厂里填的设备表与作业指导书数对不上（22000 / 18000）；「表上没填 = 不能」的口径拿厂里真做过的单子一跑就误判（冠鲁那单 75 行里 58 行三玻两腔充氩被判外协），**「拿这家厂自己真做过的单子跑一遍」是改口径的依据**；米兰之窗那单厂里接了 254×2639 的钢化夹胶中空，而设备表写钢化炉最小 400，所以「小于最小值只判要确认、不判外协」— [CLAUDE.md「工厂能力按公司下发」](file:///d:/明言大脑电脑版/CLAUDE.md)
- 本项目内部经验：参数由程序从知识页逐行读、模型只逐组复核两遍，两遍都认才留——比让模型整页读参数表准（真 max 整页读两遍各漏七到九格）— [CLAUDE.md「工艺审核第二版」](file:///d:/明言大脑电脑版/CLAUDE.md)
- Hegla：纸质 / 人工传递比系统流程更易错更慢（支持「能从设备 / 文件直接读的就别靠人背」）— [glassonweb：Hegla](https://www.glassonweb.com/news/software-and-automation-hegla-small-fast-working-steps)

### Inferences
以下是把方法学与本项目经验合起来的设计建议（推断，未经实证）：

**1. 先问什么：按「判外协时卡单子的频率 × 错了的代价」排**
- 第一轮（10 来个问题，3 分钟内问完）：有哪些设备（`present` 一排勾）→ 平钢化炉最大长 / 宽、最小长 / 宽 → 夹胶线 / 高压釜最大长宽 → 中空线最大长宽、能不能三玻两腔 / 充氩 → 切割台最大板面。这几项决定绝大多数「外协 / 能做」。
- 第二轮（第一次真用到时再问，即「懒加载」）：CNC、水刀、钻孔最小孔径、弯钢半径、丝印 / 数码打印、均质炉、包装。收件箱判到某一项发现 `TODO(plant)` 时，当场在对话里问那一项，比开局一次问完 40 项完成率高。
- 项目已有的「判断不了：××还没填」本身就是最好的优先级信号——统计哪几格最常让单子「判断不了」，就先问哪几格。

**2. 怎么问内勤能答**
- 问题写成「最大能进多长的玻璃」这种业务口吻（`ask` 已经这么写了，好）；每题补一句**去哪儿找**：「设备铭牌 / 说明书第一页 / 生产经理」——不是教用法（铁律 12 管界面，问卷是对话里给模型说的话，可写），而是让内勤知道这一题该转给谁。
- 允许三种答法：给数 / 「不知道，我去问 XX」（记下待办，指派给人）/ 「拍铭牌照片」（视觉模型抄、恒要人核，同 8-27 视觉口径）。
- 给一个参照范围帮估：如「常见平钢化炉最大 2400×3600～3300×18000 mm」（量级见第二节引用的规格），超出范围的数当场追问「确定是 XX 毫米吗？」——防米 / 毫米、少打一个 0（本项目已遇到过弯钢半径 1000000 疑似多打一个 0）。

**3. 「不知道」怎么处理**
- 存成 `TODO(plant)` 而不是空或 0；可以存「估计值 + 估计」标记——判法上估计值只能得出「要确认」，不能得出「外协」或「能做」（与本项目「小于最小值只判要确认」的口径一致）。
- 「不知道」时追问一次估计（IDinsight 的做法）：「大概是两米多还是三米多？」把区间存进 `estimate_range`。

**4. 单位与校验（程序做，不让模型做）**
- 统一 mm；能识别「3.6 米」「3600」「3.6m」「360 公分」；长边 ≥ 短边、最小 ≤ 最大、厚度在原片厚度清单内；同一项不同来源打架时两个都留、标来源，交人定（不自动挑一个）。

**5. 用真单核对（最关键）**
- 问完之后程序拿这家厂**近几个月真做过的单子**（库里有的料单 / 合同）跑一遍判法：凡是「厂里做过、却被判外协」的，逐条摆给内勤：「XX 单 254×2639 的钢化夹胶中空你们做过，但按刚填的最小 400 会判不能做——是填错了，还是那单外协了？」这一步就是 Xometry「先做测试件」的对等物，也是本项目 09-29 那次改口的实际做法。
- 反向：拿「这家厂历来最大的一片」反问上限（「做过最长的钢化是多长？」）比直接问设备上限更容易答准。

**6. 渐进式与复用**
- 同一工厂的参数一次问不完，按公司存、跨会话接着问（本项目已有「任务有身份」的 agent 层，可以复用：问卷就是一件 `Task`，每答一题标一步）。
- 已经有作业指导书 / 设备表文件的厂，先让程序从文件里读（plant_parse），只问读不到的与对不上的——比从零问省一大半。

### Gaps
- 没找到「专门面向非工程人员收集设备参数」的方法学研究；以上是把通用问卷方法学 + B2B 平台做法 + 本项目经验组合的推断。
- 没找到 ISO 9001 / IATF 16949 / VDA 6.3 / AIAG 供应商自评表的原文（只知道 Xometry 企业版有 Vendor Profile Survey、Quality Survey、Capability Questionnaire or Matrix，见第四节）；它们的题目分层与打分法没核到。
- 「问卷完成率随题数下降」的具体数据这次没检索。

## 四、可借鉴的「制造能力档案」模板（钣金 / CNC 平台、供应商入驻、1688 工厂档案）

### Takeaway
B2B 制造平台的做法是「工艺 / 子工艺 → 材料 → 机器 → 证书 → 检验能力」分层建档，**档案直接驱动派单匹配**（没写的能力就匹配不到）；尺寸上限多以「按工艺类别的指导值 + 超出转人工报价复核」的方式处理。这与本项目「判外协 / 要确认」的分档完全对得上。

### Cited Findings
- Xometry Workcenter 的「Shop Capabilities」包括：工艺与子工艺（如钣金下的辊压成型）、能加工的材料、机器（「机器是车间的心脏——一定要加进档案」）、证书（上传后由 Xometry 人员核验）、检验培训（首件 / 正式检验报告）、没有第三方认证的可用「QMS in a box」——**文章里没有尺寸或公差字段** — [Xometry：Optimize your Xometry profile](https://www.xometry.com/resources/shop-tips/optimize-your-xometry-profile/)
- 匹配：订单出现在满足制造、证书、检验要求的合作方的 Job Board 上；证书能提升合作方等级、够得着更高价值的活；近 90 天或 20 单的 Partner Success Score 影响能拿到的活量 — [Xometry：Optimize your Xometry profile](https://www.xometry.com/resources/shop-tips/optimize-your-xometry-profile/)
- Xometry 企业版（买方侧）的供应商入驻材料：Vendor Profile Survey、Quality Survey、Capability Questionnaire or Matrix（搜索摘要）— [Xometry Enterprise：Onboard Xometry](https://www.xometry.com/xometry-enterprise/onboard-xometry/)
- 尺寸指导值的写法：5 轴最大约 26″、4 轴约 36″、3 轴约 60″，超出时报价转 RFQ、请求人工复核（社区文章，未注日期）— [Xometry Community KB 722](https://community.xometry.com/kb/articles/722)
- Xometry 自有设备行程 64″(X)×32″(Y)×38″(Z)，并说明扣掉刀具间隙与切深后零件 Z 高要小于 38″（即「设备上限 ≠ 可做零件上限」，要留余量）（搜索摘要，可能出自两篇同题文章之一）— [Xometry：Size limitations for CNC machining](https://www.xometry.com/resources/machining/size-limitations-for-cnc-machining/)
- 第三方指南列的入驻一般要求包括「完整的设备与机器清单」— [sigmatechnik](https://sigmatechnik.com/cnc-factory/xometry-supplier-requirements-a-comprehensive-guide)

### Inferences
- 可直接借的三样：①「档案驱动匹配」——没填的能力判「判断不了 / 要确认」，不判「不能」（本项目已这么做）；②「指导值 + 超出转人工」——本项目的 `confirm_long`（超过 18000 跟车间确认）就是这种「软上限」，建议推广到每台设备：`max`（硬上限，超了外协）+ `confirm_over`（软上限，超了要确认）；③「设备上限 ≠ 可做成品上限」——问卷里应问「能做的玻璃最大多长」，而不是「设备台面多长」（钢化炉台面 22000 而作业指导书 18000，正是这个差）。
- 玻璃版的「能力档案」可借 Xometry 的分层：工序（切割 / 磨边 / 钢化…）→ 子工艺（精磨 / 异形 / 弯钢 / 均质）→ 材料（原片厚度、Low-E 种类、胶片）→ 设备（每台的尺寸厚度重量）→ 证书（3C、钢化 CCC 代码、ISO）→ 历史业绩（做过的最大片、最厚、最复杂）。本项目缺的是「证书」与「历史业绩」两层；后者正好可以由库里的真单自动统计，不用问。
- 「首件 / 测试件」在玻璃厂的对等物是「拿厂里做过的单子回测判法」，见第三节第 5 条。

### Gaps
- Protolabs 供应商入驻、1688「工厂档案 / 实力商家」的字段：这次没检索到可引用的原文。
- 钣金 / CNC 平台的「最大零件尺寸」字段是否在供应商档案里结构化存储：Xometry 的公开文章没提，只找到按工艺类别的指导值。
- 没找到玻璃行业 B2B 平台（如国内玻璃深加工撮合平台）的工厂能力档案模板。
