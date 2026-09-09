# 明之言ERPF系统 — AI 协作规范

钢化玻璃厂运营部门的订单核对与 AI 交互桌面应用（PySide6 + SQLite）。明之言公司出品。
实施计划与背景调研见 `docs/`；样例单据在 `samples/`（真实客户数据，不进 git）。

## 铁律

1. **规则 > AI**：任何写库/写文件/写 DWG 的产出，落地前必过确定性校验；违规如实呈现并拦截。
2. **数字不由 LLM 静默落地**：AI 发起的写操作必须弹确认卡片，参数原值回显给用户，点确认才执行。
3. **缺值如实说**：显示「未提供」，绝不编数、绝不用占位数字放行。
4. **限值/词表/规则参数禁硬编码**：全放 `config/*.yaml`，每次使用现读，改完即生效。
   `*.example.yaml` 进 git，真配置 gitignore，占位写 `TODO(plant)`。
5. **UI 纯文字**：禁 emoji、禁图形小图标（产品线统一约定）。
6. **错误提示说人话**：异常类名/堆栈只进日志；给用户看的是中文人话（「连不上模型服务，请检查网络后重试」）。
7. **中文路径**：`cv2.imread` 会失败，必须 `np.fromfile` + `cv2.imdecode`；文件读写显式 `encoding="utf-8"`，CSV 用 `utf-8-sig`。
8. **openpyxl**：色值必须 8 位（`FF` 前缀），列分组必须设 `max_outline=1`（否则 WPS/Excel 判文件损坏）。
9. **分层**：`bll` 不许 import `ui`（反向依赖禁止）；页面逻辑在 `activity/`，业务在 `bll/`，契约在 `schemas/`。
10. **文件头写中文 docstring**：定位、口径、踩坑日期、拍板记录；复用自兄弟项目的模块标注来源路径。

## 真实模型实测结论（2026-08-27，qwen-plus / qwen-vl-max）

- **文本链路可用**，但模型不会自觉守规矩：首轮冒烟时它没调工具就编造了整段核对结论
  （假日期、假合同号、把项目名当客户名）。对策已落地：`config/prompt_chat.md` 把
  「涉及库里数据必须先调工具」写成第一条铁律并给了自查话术；重测后行为纠正。
  **改提示词时不要削弱这一条。**
- **模型输出会带 emoji 与 Markdown**，违反 UI 纯文字铁律。提示词禁了仍会出现，
  故加了代码层最后闸门 `bll/ai/sanitize.py`（只剥格式记号，数字与文字一个字符不动），
  在 chat_service 交付前净化一次。
- **视觉识别（qwen-vl）不可用于自动抽取业务数据**。对真实回传合同扫描件两轮实测
  （含加强提示词、提到 2560px）：供需方颠倒、公司名认错、**编造出不存在的公司名**、
  合计面积三次给出三个错数，6 个字段最好只对 1 个。故：
  **有电子原件一律用原件**（回传合同的原件就是那份合同 XLS）；只有扫描件时，
  识别结果仅作录入辅助，每字段恒 `needs_review`，必须人工逐项核对后才入库
  （见 `bll/parsers/pdf_scan.py`，护栏有测试锁定，不要放宽）。

## 数据口径

- 订单内容（含客户名/单价）**允许直发国内大模型 API**（DeepSeek/阿里 dashscope），只发当轮最小数据
  ——2026-08-26 用户拍板，留档于 `config/llm.example.yaml` 头部 ⚠ 块。仅此两家，不得扩大。
- **销售侧财务数据同等对待（2026-09-07 拍板）**：客户回款、应收欠款、发票、CRM 合同额与销售订单
  金额，**逐笔明细**也可随对话发给上述两家（用户原话：与订单数据同等对待）。读取在
  `bll/erp_link/finance.py`——**只读、不落库、不镜像**，实时查若依 CRM 那 6 张表；
  AI 工具 `get_customer_finance` / `get_receivables` 均为只读，且与带价文书同受 `can_see_price`
  门控。采购侧（`tb_hrmprocure_*`）虽然现在有读权限，但**代码层不读**，不在这条授权里。
  两个必须守的口径（当天实测踩出来的）：
  ① **表名列名一律以真库为准**，`doc/jxqchrm2026.sql` 转储已被证实与 RDS 不符
  （`payment_plan_installment` 真库没有、`payment_plan` 的列整张对不上），照转储写必然 1054/1146；
  ② **一切财务查询必须过滤 `del_flag`**——真库 `tb_hrmcrm_payment` 那 10 行全是 `'2'`（已作废），
  不过滤就会把作废的钱算成已收，应收凭空少一大截。财务上给错数比不给数严重得多。
- **模型密钥集中下发**（2026-08-31 拍板「所有人同一个百炼和 deepseek」）：正式 key 只存公司云
  服务器私有目录，客户端登录公司账号后经 `bll/auth/llm_provision.py` 拉取落到
  `<data_root>/config/llm.yaml`——这是 `_WRITABLE` 白名单外**唯一**的人工发起写密钥通道，
  AI 工具够不着；客户端带两家官方 https 白名单（测试锁定，不得放宽）。安装包/git 仍然绝不带 key。
- 数据根目录由 `config/app.yaml` 的 `data_root` 指定（专门硬盘）；库 = `<data_root>/erpf.db`，
  原始文件按订单归档到 `<data_root>/archive/`。仓库目录内不落业务数据。
- 价格是敏感字段：提料单/分单等"下车间"视图与低权限账号一律不显示单价与金额。
- **共库（2026-09-05 拍板）**：业务数据的第二个去向是阿里云 RDS MySQL 的 `erpf_*` 表，与
  「锦绣前程综合管理系统」（若依）共库；ERPF 对它的表**只读、零写入**。
  **权限范围 2026-09-07 用户拍板放开为「整库只读」**（`GRANT SELECT ON jxqchrm2026.*`，
  167 张表都看得见）；写权限没动，仍只有 `erpf_*` 逐表 DML，实测 UPDATE 若依表被拒 1142。
  **权限是上限，不是许可**：代码层每个模块仍然只读自己文件头声明的那几张表，
  要读新表先在模块里写明读哪张、为什么，别因为「反正有权限」就随手连表。连接口令是专用账号
  `erpf_app`，走 `bll/auth/db_provision.py` 登录下发到 `<data_root>/config/db.yaml`，不进安装包/git。
  单号：`JX` 号由 LKD ERP 出，ERPF **只采用不生成**，临时号前缀 `LS`。
  留档见 `docs/锦绣前程综合管理系统_结构说明.md` 第十节。
  **补片表只查号不建单（2026-09-07 拍板）**：`tb_api_erp_bupian` 是补破片明细，按 `DISTINCT sodjno`
  采用会凭空多出 340 个空壳单（当天已实际发生并清理）；它只回答「这个 JX 号存不存在」，
  以及提供流程卡号对照。**动 RDS 数据只准碰 `erpf_*` 表**，若依的 `tb_*` 一行都不许改
  （用户原话：「只要不要删除管理系统原本数据库的文件就行」），删改前后拍行数快照自证。
- **导出订单 = 客户的大合同（2026-09-05 拍板）**：「出的订单就是要和大合同的格式一模一样，
  合同上没有的东西也要问，但不是强制性的回答」。版式 = `templates/工程玻璃定作加工合同.docx`
  （由 `tools/make_contract_template.py` 从 `docs/大合同模版.docx` 生成，**只把画线空白换成
  `{{键}}`，条款一字不动**）；渲染在 `bll/exports_contract.py`，取数在 `bll/exports_order.py`。
  合同上有的项在表单里必填，下单信息表那些（磨边/钢化/包装…）选填，答了才附成附件页。
  **原信息不含报价时先转报价页**，报完回接单页接着出（`price_status` 判定）。
  **产品表两个来源（2026-09-06 用户：「导出订单的明细在 docs 里的合同模板和大合同模板里面有」）**：
  有料单就把逐片明细并成配置行；没有料单就用合同里那张价表（`contracts.price_rows_json` →
  `exports_order.contract_price_items`）——真实签回的加工承揽合同表体本来就是「产品名称 +
  X 米以内具体尺寸见料单 + 面积/单价/金额」，与大合同产品表同一粒度。合计取**合同上的原值**，
  不由价档行重算；附加计费行（粘附框按米/切边按个）单价不进「元/M2」列，只写备注。
  **厂里自己开的单据是第三种版式（2026-09-07 用户报「合同和料单的功能没有正常的运作」查明）**：
  「锦绣前程玻璃有限责任公司订单」与加工承揽合同（XLS 或打印成 PDF）表体都是**逐片明细**
  （编号|高度|宽度|数量|面积|单价|金额，「产品名称：」行分组），表头写「编号」不写「玻璃编号」、
  明细行首列常空、尺寸格有时是文本格式的数字。读取集中在 `bll/parsers/piece_table.py`
  （XLS）与 `bll/parsers/pdf_contract.py`（PDF），料单/合同两个解析器共用；这种合同同时存
  合同（并档进价表）与料单（逐片明细）、共用一个 file_id。解析器修过之后用
  `tools/reparse_files.py` 按归档副本重解析已登记的文件，别重新导入（会多出重复档案）。
  **SQL 里禁写 `列 IS ?`**（SQLite 专有的 NULL 安全等于，MySQL 上绑真实值就 1064——
  这正是合同/料单在共库上一行都存不进去的根因；`tests/test_dbapi.py` 全仓扫描锁定）。
- **客户资料（2026-09-05 第 4 条）**：`customers` 扩了联系人/电话/地址/税号/开户行等列，
  录入在接单页「客户资料」、`bll/store/customers.py`；ERP 导出的客户清单 xlsx 走
  `bll/sources/customers_xlsx.py` 按表头自动认、按编号幂等，**已有档案里人改过的值不覆盖**。
  合同表单的甲方落款从这里带。AI 能查能录能改，**不能删**。
- **全自动算价（2026-09-08 拍板）**：价目表对不上的配置按成本模型逐层算 元/㎡（单片价 = 原片元/吨 ×
  吨/㎡ ÷ 取材率 ÷ 0.97 ÷ 利润系数，再加胶片/中空/镀膜/均质/防火/弯钢），来源 `samples/2026年价格表.pdf`。
  **公式系数在 `config/pricing.yaml` 的 `cost_model` 段；价表数字在 RDS `price_rules` 的「成本模型（自动算价）」
  价目表**（种子 `config/cost_model.yaml`，含内部成本价，不进 git/安装包；报价页「导入成本模型价表」写入，
  重复导入=整表刷新）。明确写在价目表里的价永远优先，成本模型只兜底；任一格子缺、写了 Low-E 没写单/双银、
  彩釉/半钢/尺寸超限一律 needs_input 不猜。带 `charge` 的规则不进逐行加价循环、成本表不当通用表挑
  （`engine._rules` / `pick_price_book`，测试锁定）。实现 `bll/pricing/cost_model.py`。
- **读出来的数要走到取数的那张表（2026-09-08 用户报「导出订单有很多信息没读出来，格式是 pdf」）**：
  合同 PDF 其实读出来了，掉在两处——① 订货/交货时间只进 `contracts`，`orders` 那两列仍是空串，
  而表单「签订日期/交期」取的是 `order.*`；已在 `stores.upsert_order` 回填，**只补空格不覆盖**
  （人改过的、先导单据填过的不许被后导的冲掉）。② `pickup_method`（提货方式）/`terms_text`
  在 `contracts` 表**没有列**，入库即丢。**共库上 `erpf_app` 只有 SELECT/INSERT/UPDATE/DELETE，
  没有 ALTER**（当天 SHOW GRANTS 实查）；`db.verify_schema` 缺列即抛 DbUnavailable，
  **往 `_ADDED_COLUMNS` 加列会让所有客户端在管理员补列前直接连不上库**——所以别加列，
  解析原值整份存进 `files.parsed_json`（`bll/readout.py`，两个引擎上都早已存在）。
  表单预填新增 `contract.*` 一族来源；「导出订单」界面顶部的可折叠「从文件读出来的信息」
  面板列的就是这份快照（含没解析的文件与**为什么没读**，说辞与导入提示共用 `readout.skip_reason`）。
  快照是这天才开始存的，老文件没有——`tools/reparse_files.py` 重解析会补上，别重新导入。
- **交货方式只认三个词，认不得就两条都留（2026-09-08 修）**：`exports_contract._apply_delivery_mode`
  原先写的是 `keep_two = mode == "乙方送货"`，**除此之外任何值都当甲方自提**、静默删掉方式2。
  这格是可自己敲的下拉，合同上读来的提货方式也往里填，而真实合同的选项里就有「代办运输」
  ——那本该是乙方送货，会被静默印成「甲方自提，乙方负责装货」。正式合同上印错运输责任比空着严重得多。
  现在只认 `_DELIVERY_MODES` 那三个（= 表单 options），认不得的两条都留着并如实报缺项；
  合同原词→选项的对照表在 `config/forms.yaml` 的 `delivery_mode_from_contract`（铁律 4，翻不出就不预填）。
- **无合同号的合同：认文件 → 认当前单 → 才新建（2026-09-08 拍板）**：`upsert_order` 的
  「找已有单」被 `if contract_no:` 整段包着、`save_contract` 的去重也是 `if c.contract_no`，
  于是**无号合同导 3 次 = 3 张单 + 3 行合同**，而 `files` 只有 1 行卡在第 1 张单上
  ——最新那份合同落在没有任何文件的空壳单上（实跑复现；同 340 张空壳单那类事故）。
  现在走 `importer.contract_order_id`：有号仍按号（口径 5 不动），无号先按 sha256 认这份
  文件之前挂在哪一单（重导幂等），再用界面锁定的那一单，都没有才新建**并如实说已另立一单**；
  复用已有单时用 `stores.backfill_order` 只补空格。`save_contract` 无号时改按 file_id 去重。
  `tools/reparse_files.py` 走同一个函数，反复 `--apply` 不再繁殖空壳单
  （`tests/test_reparse_idempotent.py` 锁定，实测旧写法会红）。
- **表单的硬约束只有产品参数（2026-09-08 拍板）**：用户原话「导出订单的时候硬约束只有产品本身的
  参数，交期之类的无所谓的」。合同表单**一个 required 都不留**，合同项改 `advise: true`
  （「建议填」，缺了在确认卡上如实列出但不拦生成，文书里照样空着不编数）；产品参数的闸门
  仍在 `exports_order.price_status` 与接单页「导出订单」那一层，没明细/算不出价照旧拦。
- **核对页也有导入口（2026-09-08 用户第 4 条）**：「订单云文件夹」按钮归到壳层 `order_context()`
  给的当前单，导入走 `bll.sources.importer.import_paths`（当天从接单页抽出来的公共函数，
  两页一份口径），导完自动**只重跑这一单**的核对；没锁定单号如实说并指去接单页，不猜。
- **合同不认调用方传的 order_id，别再假设它落在当前单上**（2026-09-08 审出）：`_import_contract`
  按**合同上的合同号** `upsert_order`（口径 5，为挡住「甲客户的单上挂着乙客户的合同」），
  而 ERPF 自建单的 `orders.contract_no` 是 JX 采用号 / LS 临时号，与纸面合同号天然不是一个号段
  ——「先建单 → 再导合同」几乎每次都另落一单。故 `import_paths` 的汇总必须按 `results[].order_id`
  说实话（`elsewhere_note` 点名落到了哪个号），核对页重跑也要跑 `landed_orders` 给的那一单；
  盲目照当前单号说「已归到单号 X 名下」并对 X 重跑，是对一张空单报「补件成功」。
- **AI 检索硬约束（2026-09-08）**：问「有没有记录 / 之前怎么处理 / 库里有什么」必须先按关键词（多种写法）
  检索各库，检索无果才能说没有——`config/prompt_chat.md` 铁律八 + `chat_service._HARD_RULES` 第四条
  （代码层，提示词被覆盖也删不掉）。与铁律一叠加，不替换。
- **手画图自动描线（2026-09-08）**：用户放宽「当然不用百分百准确」并选「加 OpenCV、效果优先」。
  `bll/dwg/sketch_vector.py` 把手绘草图照片抽成 DXF **参考稿**（「自动描线」+「原图底图」两层，人在 CAD 里改），
  不推翻 8-28「准确矢量化做不到、不承诺」；比例不猜（1 px = 1 单位）、手写数字不读、圆弧不抽。阈值全在
  `config/dwg.yaml` 的 `sketch` 段。依赖 `opencv-python-headless`（不能与 opencv-python 同装）。
  坑：`dwg.yaml` 的 `dxf_version` 是 ODA 写法（ACAD2018），ezdxf 只认 R2018——已在 `_new_doc` 映射；
  cv2 5 的 HoughLinesP 返回 (N,4)。**至今没用真实手绘照片验过**，只有合成草图。
- **阶段五步**（2026-09-05 起）：接单 → 格式 → 核对 → 报价 → 交付。独立的「图纸」页已裁
  （用户：格式与图纸本是一个功能，就是把各种格式的表格与图纸转成 Excel 与 CAD）；
  `bll/dwg/` 的读图能力保留给格式页与文件预览。

## Win7 版（2026-09-09 用户：「做一个 win7 能用的版本发布网上，win10 版本不变」）

- **Win7 上不去有两道坎**（实测，别重复排查）：① `python314.dll` 要
  `api-ms-win-core-path-l1-1-0.dll`（PathCch*，Win8 才引入）——这是用户看到的报错；
  ② **Qt6 的 `qwindows.dll` 平台插件要 WinRT**，这条绕不过，没有平台插件连窗口都开不出来。
  所以 Win7 版必须 Python 3.8 + PySide2/Qt5.15，缺一不可。那个「丢失的 DLL」是**虚拟 API set**，
  磁盘上本来就没有文件（Win11 上也没有），报缺失 = 系统的 API set 表里没有这一项 = 早于 Win8。
- **代码库不分叉**：`packaging/win7/PySide6/` 是个把导入转发给 PySide2 的垫片，
  Win7 版把它放进 `pathex` 即可，**源码一行不改**。全限定枚举（`Qt.AlignmentFlag.AlignTop`）
  PySide2 也认，实测过。故意不提供 QtPdf —— 让 `pdf_viewer.available()` 走它已有的降级路径。
- **构建机必须纯 ASCII 路径**：PySide2/Qt5.15 装在中文路径下 `QApplication` 一构造就
  0xC0000409 崩（Qt 连日志都来不及打），Python 3.8 的 pathlib 解析中文路径抛 WinError 123。
  Qt6 没这毛病，所以 Win10 版一直没暴露。构建在 `C:\erpf7\src`（源码）+ `C:\erpf7env`（3.8 环境）。
- **安装目录用 ASCII 是保险，不是必需**：中文路径崩的是**开发环境**（site-packages 里的
  PySide2）；**打包后的产物实测不受影响**——2026-09-09 在中文路径下离屏自检连过 3 次、
  真实窗口模式（qwindows.dll）也正常启动。但没有 Win7 真机可验，而这条限制代价为零
  （界面显示名仍是中文，只有磁盘目录叫 `MZY-ERPF`），故 `erpf_win7.iss` 保留 ASCII 目录。
- **垫片补别名必须补成真函数，绝不能直接赋 `exec_`（2026-09-09 用户报「点『更多』程序
  未响应、设置根本打不开」的根因）**：PySide2 里 `QMenu.exec_` 在 `__dict__` 里是
  **staticmethod**（有静态重载），通过类取到的是**未绑定的 builtin_function_or_method**，
  而内建函数**不实现描述符协议**——挂上去当 `exec` 后实例访问不重新绑定，
  `menu.exec(pos)` 实际调 `exec_(pos)`、**self 丢了**，shiboken 拿错位参数直接
  0xC0000005 访问违例（实测退出码 -1073741819）。不打这个别名反而更安全（只抛
  AttributeError）。正确写法：挂 `def exec(self,*a,**k): return self.exec_(*a,**k)`——
  **走实例属性**，别写 `type(self).exec_(self,...)`（那是静态调用，抛 TypeError）。
- **离屏测试的盲区：`_exec_dialogs = False` 把模态那条路整个跳过了**。1174 个测试全绿
  而真机一点就崩，就是漏在这里。`tests/test_win7_shim.py` 补了**真实模态**用例
  （让菜单真的 exec、用定时器关掉），两个绑定上都跑。以后加弹窗/菜单，别只测打桩那条路。
- **全仓 Qt 名字扫描**：用「把源码里每个 `from PySide6.X import A` 和 `Qt.Enum.Value`
  在 PySide2 上取一遍」的办法扫过 165 个文件，除 QtPdf（有意缺，走降级）外**零缺失**。
  改动 Qt 相关代码后可以再扫一遍。
- 打包：`ERPF_win7.spec`（与 ERPF.spec 只差 pathex / PySide2 / 产物名三处）。
- **两版本共存**：Win10 版 = Python 3.14 + PySide6，仓库 `.venv`，`ERPF.spec`，照旧发布；
  Win7 版另出一份包与下载入口，版本号跟随同一个 `bll/version.py`。

## 常用命令

```
.venv\Scripts\python.exe main.py              # 启动
.venv\Scripts\python.exe main.py --selftest   # 离屏自检
.venv\Scripts\python.exe -m pytest tests -q   # 测试（零联网：llm mock 模式）
```

## 术语（同物异名，代码统一用左列）

| 代码字段 | 客户料单叫法 | 生产任务单叫法 |
|---|---|---|
| glass_no | 玻璃编号 | 楼层编号 |
| drawing_no | 玻璃加工图编号 | 加工要求列"图号：XXX" |
| product_config | 玻璃配置 | 产品名称 |

完整字段名册见 `CONVENTIONS.md`。视觉风格完全跟 GlassApp 正式版工控绿黑（勿引入 VI 三蓝）。
