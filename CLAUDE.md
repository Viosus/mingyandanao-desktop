# 明言大脑电脑版（原名 明之言ERPF系统）— AI 协作规范

钢化玻璃厂的订单回路：收资料、审单、出合同、录进 ERP，往后接客户确认、生产回推与客诉。眼下主力是这份桌面应用（PySide6 + SQLite / 公司 RDS），
方向是让回路在服务器上自己转、人只处理对不上的（见「方针」）。明之言公司出品；同一份 bll 还跑着网页版（`web/`），
手机端在销售仓（`D:\明之言明言大脑（销售用app）`）。样例单据在 `samples/`、比对组在 `docs/比对组/`、图纸组在 `docs/图纸组/`（真实客户数据，不进 git）。

**这份文件只放每个会话都要知道的。**其余去三处找：
- **代码地图** `docs/claude/`（索引 `docs/claude/README.md`）：一个功能由哪几个文件组成、数据怎么流、哪些口径不能退、改它跑哪些测试。接手先看。
  地图很大的那几份（`阶段/02-格式.md` 等）按标题或关键词 grep 着读，别整份读。
- **拍板原文** `docs/claude/拍板/`：2026-08 起每一次用户拍板与经过（2026-12-13 从原 CLAUDE.md 逐字搬去，`拍板/索引.md` 列着每一段在哪）。
  **改某个功能之前，先 grep 这里那个功能的关键词**，看有没有拍过板、踩过坑、有没有「别退回去的」。
  代码注释与测试里写着「见 CLAUDE.md X 那条」的（约 380 处，不改），按 X 那几个字 grep `docs/claude/拍板/` 就是原文。
- **运维**：《docs/发版与运维.md》（发版记录、Win7 构建环境）、《docs/账号系统上线_管理员落地.md》（账号服务与服务器上每一次改动、回退）。

**以后怎么写（2026-12-13 拍板，别再往这里追加经过）**：做完一件事，现状写进对应的代码地图；拍板经过（日期、用户原话、别退回去的几条）
追加到 `docs/claude/拍板/` 对应那份末尾——**这份文件不动**。只有出现一条跨功能、每个会话都得知道的新规矩，才在「常设规矩」加一行（≤ 2 行）；
新的一大块功能在「动哪一块先读哪份」加一行。上限 3 万字，`tests/test_claude_md_size.py` 盯着。

## 方针（2026-12-15 拍板）

模型每进化一代，「让模型读得更准」那一半就贬值一截；我们押在模型越强越值钱的那一半，是用模型的一方、不是和模型竞争的一方。
动手之前先过一句：**模型能力明天翻倍，这块东西是更有用还是没用？**新力气只往「更有用」那边花。
- **多投**：接在厂里真实系统上（ERP 直连、微信客服、公司库、OSS、按公司隔离）；判对错的标准（比对组标准、回放库、每周真跑、图纸组）；
  每家厂自己的规则、知识、价表；服务器上的回路（资料进来就转，人只处理对不上的）；对客户开放的确认与留证。
- **少投、能删就删**：为补模型能力写的补丁；提示词技巧；桌面外壳（标题栏、页签、分屏、眼睛、动效）**只修错、用户点名的照做**，不主动新做。
  新模型过了比对组，`tools/gate_audit.py` 里不再拦东西的闸列成「可以删的补丁」问用户——删补丁算正常工作。
- **新业务写成不绑界面的 bll**，能在服务端进程（`brain-web@<公司>`）里没人看着也跑得完；界面只摆结果、问人。模型只经 `llm_client.chat`，换不换由比对组定。
  「资料进来就审」只在 brain-web 一处跑（前提是不影响手机使用）；网页版界面只追回路要的，只是电脑版界面上的东西在对齐账本记「不做」。
- **录进 ERP 恒有人二次确认**：回路自动走到「待确认」，录不录由人点；资料有问题要回头确认，不做没人碰的自动录。
- **不拿操作电脑界面（computer use）当主干**：ERP 有接口；截图里是客户名与单价（只许发两家国内模型）；个人微信被操控会封号。只给没接口的系统兜底。
- 终点、各环节现状、第 0～4 段与 2026-12-15 拍下的七条在 `docs/claude/路线.md`；动手前看这件事落在哪一段，做完回去改它。

## 系统一览

- **侧栏**（`activity/nav_map.py`，括号里是页面 key，AI 契约，别改）：首页（`home`）、待办（`todos`）、资源（`orders`，订单文件夹；交付页 `deliver` 收在里面）、
  AI审单（`audit`）、明言AI（`chat`）；「文件与知识」整理（`format`）、核对（`check`）、报价（`pricing`）、知识库（`kb`，词典页 `dict` 收成它的页签）；
  「客户与拜访」客户（`customers`）、会话记录（`meetings`）；「生产」车间（`shop`）；底下设置（`settings`，关于收在里面）。
  管理员另有权限管理（`access`），有「外发给外协」的另有外协管理（`outsource`）；配了 ERP 地址的另有一个外部入口「ERP」（不是一页）。
  页面显示名改过几轮，key 一个没动（代码地图与老留档里的「接单页 / 格式页 / 对话栏」= 资源 / 整理 / 明言AI）。
- **业务阶段**（代码里的阶段名没改）：接单（资源页收资料、订单文件夹）→ 格式（整理：任意文件转 Excel / PDF / Word / DXF，模型读、程序核、转合同订单对账单外协单报价单）
  → 核对（几个框里的文件互相比）→ 报价 → 交付（导出单据、录进 ERP）。AI审单（原「AI 收件箱」，资源页文件夹里的「审单详情」页签同一份）查一单缺什么、
  能不能做（工艺审核）、合同预览；明言AI 能调用上面几乎所有功能。
- **外壳**：真无边框窗口、自绘标题栏（页签能拖、能分屏、能拖出单独窗口）、桌面上的小眼睛（`ui/widgets/eye_*.py`）、底部细状态条；配色拂晓蓝，浅色缺省。
- **权限**：账号服务下发的令牌里带等级（basic / pro / admin）、能力（`c`）、限制（`l`）、范围（`p`）、岗位（`r` / `f`）；判据在 `bll/auth/`（`caps` / `limits` / `features`）。
- **服务端**（公司 ECS）：账号服务（`D:\GlassApp\server`）；网页版 `brain-web@<公司>`（直接 import HEAD 的 bll，收件箱 `InboxHub` 一家厂一份，眼下要有人开资源页才排单）；
  明言大脑服务器（销售仓 `server/`：手机 App、客户、会话记录、待办、客户收件链接；收件引擎是 `server/vendor/erpf/` 里的一份快照）；企微版（`D:\明言大脑企微版`，等备案域名，没上线）。
  录进 ERP 与车间同步眼下只在电脑版跑（ERP 账号 DPAPI 存本机）。

## 铁律

（压缩版；原文与历次例外的经过在 `docs/claude/拍板/铁律原文.md`。）

1. **规则 > AI**：写库 / 写文件 / 写 DWG / 写 ERP 的产出，落地前必过确定性校验；违规如实呈现并拦截。模型只读与填空，数由程序算、由程序核。
2. **数字不由 LLM 静默落地**：AI 发起的写操作照 `ToolSpec.asks`（判据只在 `bll/ai/tools.asks_card`）决定弹不弹确认卡——**只新增一条、只产一份文件的直接做**
   （记待办 / 记忆、新建订单与客户、提议规则与知识页、转格式、跑核对、导出、试转；工具条照摆参数与结果，2026-11-05 用户「尽量少点按钮」）；
   **改已有的、删除、让规则生效、价目表的写（含新增）恒弹卡**；一次回答里的几项合成一张卡。判不出一律弹卡。
   **2026-12-14 例外：用户这一句要求了的写操作除删除外直接做**——模型在 `user_said` 里逐字摘用户原话，程序核得上才不弹卡
   （`chat_service._user_asked`；删除类 `tools.DELETERS` 恒弹卡，新加删除工具同一笔登进去）。
   卡与工具条第一行是程序拼的一句「要做的事」（`ToolSpec.brief`，不由模型写），逐项「中文名：值」，原始 JSON 收在「展开原始参数」里（2026-12-06）。
   **新加一个写工具要三样**：`bll/ai/tool_names` 中文名、`bll/ai/arg_labels` 每个参数的中文名、`brief`（`tests/test_tool_brief.py`）。
3. **缺值如实说**：显示「未提供」，绝不编数、不用占位数字放行。算不出的合计空着，不写 0。
4. **限值 / 词表 / 规则参数禁硬编码**：放 `config/*.yaml`，每次现读；`*.example.yaml` 进 git，真配置 gitignore，占位写 `TODO(plant)`。
   **新配置段代码层必须有同值缺省**——装机那天抄出去的配置之后不与模板合并，升级上来的机器读不到新段（这个坑踩过七次以上）；
   新加一个配置键，同一笔带上读它的代码（`tests/test_config_templates_all_read.py`，墓碑 `GONE`）。
5. **UI 纯文字**：文字里禁 emoji、箭头、象形字符（AI 输出经 `bll/ai/sanitize.py` 剥；界面文字 `tests/test_plain_text_ui.py`、字符串字面量 `tests/test_no_arrow_literals.py`）。
   **界面元素不在此限**：圆角、状态色、拖放高亮、自绘转圈与图标照做——图标一律 QPainter 画（`ui/widgets/line_icons.py`，Win7 垫片不转发 QtSvg）。
6. **错误说人话**：异常类名 / 堆栈只进日志（`<data_root>/logs/运行记录.log`，`bll/runlog.py`）；给人看的走 `bll/errtext.said`（「连不上模型服务」）。只说原因，不接下一步（铁律 12）。
7. **中文路径**：`cv2.imread` 会失败，用 `np.fromfile` + `cv2.imdecode`；文件读写显式 `encoding="utf-8"`，读文本用 `utf-8-sig`（记事本的 BOM），CSV 写 `utf-8-sig`。
8. **openpyxl**：色值 8 位（`FF` 前缀）；列分组 `max_outline=1`（否则 WPS/Excel 判损坏）；`insert_rows/delete_rows` 不挪合并区；跨工作簿不能复制 `cell._style`。
9. **分层**：`bll` 不许 import `ui` / `activity`；页面逻辑在 `activity/`、业务在 `bll/`、契约在 `schemas/`。电脑版不许 import `web`；`web/server` 不碰 Qt / win32com / startfile。
10. **文件头写中文 docstring**：定位、口径、踩坑日期、拍板记录；复用兄弟项目的标注来源路径。**打包时说明文字会被剥成空串**（`tools/strip_docstrings.py`），代码别靠 `__doc__` 干活。
11. **多会话共用一个工作树：动手前先认领陌生改动**。`git status` 里不是自己写的先问清是谁的，别猜、别顺手带走、别当自己的 bug。
    提交只 `git add <具体文件>`（`-A` / `commit -a` 必卷走别人没写完的）；同一文件混着几家 hunk 按 hunk 切（`git diff -- 文件 > patch` 删别家整段再 `git apply --cached`）；
    几家互相 import 卡成环时被 import 的那家先落库；认不出主的当无主件，收下并在提交信息写明来历与哪一段没验过。仓库根上的真实单据别让 `git add` 卷进去。
12. **界面上不写提示（2026-09-28）**。界面上的字只许三样：**名字**（页、区块、键、字段、菜单项、表头；图标键悬停与读屏名就是名字；占位只许是缺掉的字段名）、
    **数据**（库里、文件里、算出来的，含「未提供」与截短格的全文悬停）、**结果**（刚做的那一下成没成、正在做到哪、做不成的原因——一句话说完就停）。
    不写：功能说明与副标题、闲着时的提示条与底栏闲话、空状态引导、怎么填、悬停里的用法与快捷键、**灰着的键为什么灰**、「请稍后再试 / 到 X 页 / 点 X / 也可以…」这类下一步；
    只为指路的键删。会出事的**事实**照说（「不确定存上没有」「可能还在跑」），防重复防丢数据的代码闸门一道不松。确认框只剩问题 + 对象名。
    **不说 AI / 模型怎么干的活**（2026-10-15）：署名免责（「AI 读出」「需人工核实」）、过程报告（「这次按 N 条规则填的」「复查没守住」）、AI 当主语的进度、
    AI 那一步没成而活照样出了结果的交代——哪儿都不说，产物「说明」页也不写；`needs_review` 等闸门照旧，只是不说。名字里带 AI 的照留（「AI 核对」）。
    一件事非得教才会用，把那句话写进键的名字（「按 1:5 转换」）。用户点名要回来、唯一放行的：新手引导（文案只在 `config/prompt_tour.md`）、
    确认卡与工具条的说明（`ToolSpec.brief`）、订单助手的「这一题没过去」（`bll/order_assist/stuck.py`）、更新公告（`config/prompt_release_notes.md`）、首页输入框占位与空对话问候、长任务的实时进度与预估时间（`bll/check/progress`）。别处不许自己加回去；用户再点名要回来的，
    在 `docs/claude/拍板/铁律原文.md` 第 12 条下面记日期 + 原话，并在 `tests/hint_allowlist.py` 登一条。
    帮手只在 `ui/widgets/tips.py`（`name_tip` / `data_tip` / `item_data_tip` / `bare_placeholder`）；护栏 `tests/test_no_hints_ui.py`；
    `bll` 里会上屏的话也照这条（`BLL_MESSAGE_MODULES`，名单只许变长）。只给模型看的字（提示词、工具描述、回给模型的那句）不在射程里，但同一句不许再写到页面上。
13. **显示栏位与文本框起码看得见三行（2026-12-04）**：表格 / 列表 / 树交给 `ui/widgets/min_rows.keep_rows(view)`，多行框 `keep_lines(edit)`；
    别直接 `setMinimumHeight` 多行框（base.qss 的 `min-height` 会把它盖掉）；放不下就滚，不许挤成一行。护栏 `tests/test_min_rows.py`（`GRANDFATHERED` 只许变短）。
14. **整理这条路不许越补越胖（2026-12-08）**：骨架对（模型读、程序核、对不上问人），长法不对（撞上一个错就在出错处加一道）。改它守五条：
    ① 修一个错先找这件事在哪儿定义、改那一处，不在下游再加补丁；② 同一件事只许一份判据——读产品名称只经 `bll/quote_core/glass_name.py`（`tests/test_glass_name.py`）；
    ③ 加一步同一笔说清删了哪一步（`ai_form.fill_doc_form` / `_build` 的步数只许持平或变少，`tests/test_fill_chain_ceiling.py`）；
    ④ 只在一份样本里见过的写法写进规则或单据格式（数据），不写进代码；⑤ 每道闸都要在回放库里有一盘证明它在用（`tools/gate_audit.py`；补不出的交用户定）。

## 常设规矩（跨功能、反复踩过的坑）

**数据与库**
- 公司库（阿里云 RDS MySQL，表前缀 `erpf_`）上应用账号 `erpf_app` **没有 ALTER / CREATE / DROP**：`verify_schema` 逐列核对，**往必需表加列或加必需表 = 管理员补齐之前全体连不上公司库**。
  新表进 `db._OPTIONAL_TABLES`（没有时只少一个功能、如实说表名）；DDL 与 GRANT 交管理员（`tools/db_migrate_to_mysql.py --print-ddl / --print-grants / --check`，
  建新库要把 `--print-ddl` 整份执行到最后那段补列）。能用 `form_drafts`（`form_key` 前缀，零 DDL）存的就别建表。程序任何地方都不发 DROP。
- SQL：禁写 `列 IS ?`（SQLite 专有，MySQL 1064，`tests/test_dbapi.py`）；`IN` 每块 ≤ 900（Win7 那套 SQLite 上限 999）；带参数的语句字面量里不写 `%`、不用 `LIKE '%'`
  （`dbapi` 做 `query % args`）、`?` 会被换成 `%s`；PyMySQL 只把 INSERT 的 `executemany` 并成一条，UPDATE / DELETE 写成 `WHERE id IN (...)`。
- `erpf_*` 表不是本程序独占的（插件、网页版、手机服务端都写）：凡是把库里的码翻成中文、按码分支的地方，都要兜得住没见过的值——翻不出说人话、别显示原码、别 KeyError。
- **一单只有订单号**（`orders.order_no`，ERP 出的 JX 号；2026-10-23 起合同号、任务单号、单据号、LS 临时号都弃用，没号写「未提供」）：读写只走 `bll/store/order_ops`，
  按号找单一律 `find_order`（一个文件夹可以挂几个号）。
- **时间一律北京时间**：`bll/clock`（`now / today_str / now_str / stamp`），SQL 写 `datetime('now', '+8 hours')`；业务代码不许 `datetime.now()`、SQL 不许 `localtime`（`tests/test_clock.py`）。
  例外只有 `bll/auth/` 里本机时间跟自己比的那几处。
- **数据盘根**只经 `bll.config.data_root()` / `data_path(...)`（设置页「更换存储位置」记在 `%ProgramData%\明言大脑电脑版\data_root.json`，先看它再看 `config/app.yaml`）。
  `data_root` 指错 = 静默退回空 SQLite、界面与 AI 都只看得到空库（2026-09-11）；换机换盘先核对，只读验法 `db.connection_status()` 必须是 mysql / cloud。
- **云端为真、本机只是缓存**：取件只走 `bll/store/blobs.materialize`（读取路径零写库）；库里记的本机路径只经 `blobs._local_path_of(row, purpose)` 读（网络路径一律不碰）；
  界面上不许有「打开本机文件夹」一类入口（`tests/test_no_local_disk_interfaces.py`）。`cache/blobs` 随时可清，**`cache/kb/`、`cache/archives/`、`cache/pasted/` 别手清**（没上云的种子只有这一份）。
- **公司边界**：本厂资料（`company.yaml`）、工厂能力、规则快照、模型密钥、明言大脑服务器地址都按公司走、读时核 `server_id`（`bll.config._for_this_company`）；
  一家厂自己的东西（客户名、红章、话术、账号、价、logo）不进随包文件与代码字符串（`tests/test_packaging.py` 扫一家厂名单）。规则快照按库分目录（`knowledge/by_db/<库>/`）。
- 本厂缺省（原件没写就补的那几样）做成「AI 规矩」里的程序规则（`bll/rules/program*.py`），不放服务器的本厂资料——厂里自己改不了那份。
- 价格是敏感字段：下车间视图与没有看价权限的账号一律不显示单价与金额（`bll/ai/tools.price_allowed`、`bll/pricing/books` 里的看价判据，别各写一份）。

**线程与界面**
- 界面线程上不连库、不下载、不解析大文件：按编号打开 / 取件走 `activity/file_fetch.fetch_then`，后台活走 `activity/upload_tasks.run_task`（测试里 `SYNC=True` 同步跑）；
  公司库连接只复用界面线程那一条（`bll/store/conn_reuse.py`）。QThread 退出时要**等到停**——关窗时析构在跑的线程就是 0xC0000409；新线程接进壳层 closeEvent 的等待
  （`brain_tasks.wait_all` / `upload_tasks.wait_all` / 各页 `stop_workers`），不许 `os._exit` 了事。
- 碰 pypdfium2 的每一句都在 `bll/pdfium_guard.held()` 里，在锁里显式关、渲染用 `render_pil`、长循环里 `breathe()`（两个线程同时碰 pdfium 进程直接没了；`tests/test_pdfium_guard_audit.py`）。
- **弹窗不用 QMessageBox**（PySide2 + offscreen 上 exec 必段错误，Win7 那关验不到）：用 `ui/widgets/confirm_dialog.ConfirmDialog` 这类 QDialog，危险动作缺省焦点在「取消」；
  新弹窗登记进 `tools/win7_dialog_sweep.py`。QMessageBox 还剩零处没换，新代码不许再加（`tests/test_doc_claims_match_code.py` 数这一句）。
- **离屏测试的盲区**：`_exec_dialogs = False` 把模态那条路整个跳过，新弹窗 / 菜单要有真 exec 的用例；Qt 槽里抛的异常会被吞、用例照样绿——线程回调的用例挂 `no_slot_errors`；
  发完带 Shift / Ctrl 的事件补一次不带修饰键的 `keyRelease`（全局修饰键会停住）；判开没开用 `isHidden()` 不用 `isVisible()`（没 show 的窗口恒 False）；
  真鼠标点要走 `QTest.mouseClick(win.windowHandle(), …)`，别用 `btn.click()`。
- 刷新函数不许重建正在被人操作的控件（下拉「选了却被弹回去」）；「人选了哪个」记在自己的状态里，别从可见性推。
- 颜色只认 `bll/widgets/theme.py` 的 token（QSS 写 `@{token}`，`tests/test_theme_tokens.py`）；强调色只一支 `accent.primary`（`tests/test_single_accent.py`）；字号与图标走 `T.px` / `T.icon_px`。
- 共用的几样帮手：表格格子里放控件 `ui/widgets/cell_widgets.put_cell_widget` + `fit_rows`；一排键 `WrapRow`（放不下折行；别在建键时按 sizeHint 设最小宽度）；
  灰色数据行 `NoteLine`（一行、末尾省略、全文进悬停）；日期格 `DateField`；文件框 `CheckDropBox`（新加一个文件框同一笔设 `paste_handler`）。
  每一页套上真样式表最窄要塞得进工作区 600（`tests/test_min_width_real_style_offscreen.py`）。
- 新功能键登进 `bll/auth/features.PAGES`，每个键在界面上要有一处真门；用不了的不摆（不是灰着）。目录外的键 `features.allowed` 恒放行——**漏登 = 管不住**。
- 新加 AI 工具在 `bll/ai/tool_names` 起中文名（工具条、确认卡、回放老对话都靠它）；只对某几家厂有用的工具挂 `ToolSpec.needs_data`。

**测试与验证**
- **验证动作绝不碰真数据盘、真库、真模型**：pytest 之外的脚本第一句 `main._isolate_db_for_selftest()`（子代理要按名字导入 conftest 里每一个 autouse fixture，`from tests.conftest import *` 什么都不导入）；
  测试零联网，靠 `tests/conftest.py` 的会话级兜底（**别改回逐用例的 monkeypatch**，会话收尾那一刻它们已经撤了）；真跑模型走 `tools/measure_doc_fill.py --sandbox` /
  `tools/run_compare_groups.py`（读 `<data_root>/config/llm.test.yaml` 那把 jxqc 的 key、一律按锦绣前程的本厂资料与规则，不碰下发的 key）。
- 只给测试看的东西写进 `tests/probes_*.py`，别给界面类加只有测试在调的公开方法（`tests/test_no_dead_code.py`）；打桩别 `raising=False` 换模块里没有的名字（`tests/test_monkeypatch_targets.py`）。
- 造测试数据照真库的形状（料单表尾备注存的是 `{工作表名: [...]}`，测试写成列表就把 bug 掩住了）。parametrize 的值里有现算的东西就写 `ids=`（xdist 各 worker 收集要一致）。
- 只跑改到的那几份；全套 `-n 8 --dist loadfile` 提交前跑一次、只看结尾的失败摘要。

**判据只此一份（改它就改那一处）**
- 产品名称拆层 `bll/quote_core/glass_name.py`；中空层 `bll/quote_core/layers.is_spacer_segment`；编号后面的记号 `bll/formats/glass_no_marks.py`（一律「/」）；
  图纸上像不像玻璃编号 `bll/dwg/glass_no.py`；数字读写 `bll/numfmt.py`；日期 `bll/dates.py`；术语与代号 `bll/terms/library.py`；判档 `bll/formats/sniff.py`（看内容不看后缀）；表格哪一列、哪一行是什么 `bll/formats/column_map.py` + `table_rows.py`（模型认、程序照它取数与核，别往词表里加词；Excel 已换，PDF / 图片 / 图纸表是第二步）；
  面积金额 `bll/formats/price_fill.py`（照员工的 Excel：乘没取整的面积、合计加没取整的金额）；对不对得上 `price_fill.area_agrees / amount_agrees`；
  一单有哪些文件 `customer_overview.order_file_rows`；看不看得见 `bll/auth/limits.orders_where / can_see`（**新加一处问「这一单看不看得见」的地方问 `filtering` / `can_see`，别拿 `restricted()` 判**）。
- **对不上就问人**（2026-12-03 用户原则）：原件与算出来的、两遍之间、几份文件之间对不上的格清空、缺漏确认窗里问、两边都摆、一个都不预选；动早先拍过板的那几处先问用户。

**AI 与模型**
- 模型：llm.yaml text / vision 两段都是 `qwen4-max`；整理页「跑两遍」的第二遍是 `kimi-k3`（只经百炼）。往模型发东西一律走 `bll/ai/llm_client.chat`
  （`bll/model_limits` 闸门：输入约 93 万 token、单个 data URI 20 MiB、整份 PDF 约 15.7 MB、每页出第一个字约 0.6 秒；看图调用一律流式）；
  要 JSON 用 `json_mode=True` + `extract_json_object`，别自己 `json.loads` 模型输出。改模型、换服务商、加一条要 JSON 的调用之前读 `拍板/平台-10-AI对话与工具.md` 开头那四节。
- 提示词文件一律叫 `config/prompt_*.md`（打包按通配收）；改 `config/prompt_chat.md` 不许削弱第一条「涉及库里数据必须先调工具」（模型不调工具会编整段结论）。
- AI 规则在规则中心（`bll/rules/`）；随包规则 `config/prompt_knowledge_rules.md`，**slug 一个字都别改**（各厂库里盖住它靠 slug）。写公司库规则用 `tools/rules_*.py` 一次性脚本，
  缺省只读、`--apply` 之前把计划给用户看；改短 / 删公司库规则之前先 `run_compare_groups.py --once --repeat 2 --snapshot-patch <脚本>` 真跑（回放照不出模型答得不一样）。
- 每做完一组比对或一批规则改动，列出可以写死进程序的候选问用户，不自己定。

**整理 / 图纸的回归网**
- 动整理那条路（`bll/formats`、`bll/rules`、随包规则、模板、换模型）：先看 `build/compare_runs/weekly-last.json`（每周自动真跑），有「错」先告诉用户；
  修一处 = 先有一盘红的回放（`tests/test_compare_replay.py`、`tools/compare_replay.py`）再修；标准照员工那份与拍过的板定（`docs/比对组/标准/`），不照程序今天的输出认。
- 动 `bll/dwg/` 或 `bll/formats/drawing_sheets.py`：先跑 `tests/test_drawing_corpus.py`（图纸组），修好一处把标准里那条「已知不稳」拿掉。
- 发版闸门 `tools/eval_gate.py`：基准要在、30 天内、那一轮之后 `bll/formats` 等没改过（改了就重跑一遍 `measure_doc_fill --sandbox`）。

**打包与 Win7**
- **Win7 照旧要更新**（2026-12-02 用户：中融只有 Win7 的电脑）：每次发版 Win10、Win7 从同一个提交打、同一趟发（`publish_release.py --win7`）。
  `ERPF.spec` 加一步，`ERPF_win7.spec` 同一笔跟上（`tests/test_packaging.py::test_both_specs_carry_the_same_build_steps`）；
  Win7 那套是 Python 3.8 + PySide2（构建根 `D:\erpf7`，`tools/build_win7.ps1`），运行时求值的注解别写 `tuple[...]`、别写 `dict | dict`；
  生产代码每多用一个 Qt 模块，同一笔在 `packaging/win7/hooks/` 配空 hook；PySide2 上别从 `painter.device()` 取东西；垫片补别名要补成真函数。
  改完 Qt 相关代码跑 Win7 三关（`tools/win7_qt_scan.py` / `win7_click_sweep.py` / `win7_dialog_sweep.py`），全套在那套上用 `tools/win7_pytest.py` 跑。没有 Win7 真机，别把「扫过了」说成「验过了」。
- 按字符串挑的渲染器，两份 spec 的 `hiddenimports` 都要点名。冻结包里没有 `__doc__`、没有控制台。
- 构建与发布分开：`build_installer.bat` 只构建（PyInstaller → `tools/verify_dist.py` → ISCC），发布只走 `tools/publish_release.py`（先 `--dry-run`；`verify_dist` 检查戳对不上不放行；
  更新清单用数据盘 config 里的私钥签名，丢了就得发一版换公钥）。ISCC 没出 Successful compile 别发布。

**网页版**
- 共享 bll 只许「没绑上下文就走原路」（`bll/context.py` 的 ContextVar，电脑版从不 bind，`tests/test_web_context.py`）；页面上的字与判据先挪进 bll 再给网页用，两边同一份。
- 网页写接口挂 `web/server/deps.WRITABLE`（外协 403）；手册加一节，同一笔在 `docs/claude/平台/29-网页版.md`「对齐账本」那一节加一行（`tests/test_web_parity_ledger.py`）；
  网页的字只在 `web/client/src/locale/zh-CN.ts`；改了 `theme.py` / `line_icons.py` 跑 `tools/make_web_theme.py` / `make_web_icons.py`；服务端新 import 的文件加进 `publish_web.sh` 打包清单。
- 一家公司一个服务进程（`brain-web@<公司>`），对外一个网址按 cookie 挑进程；**别把几家并进一个进程**（数据盘根是整个进程一份）。

**安全与服务器**
- 数据库口令、OSS 密钥、模型 key 都随登录下发到每台电脑（外协除外）：**客户端判的权限不是安全边界**，真要挡人的判据放服务端；新写服务端接口别离线验客户端递来的 gls1。
- 账号服务（`D:\GlassApp\server`，明之言的）管人、岗位、能力、限制，权限不建在客户的库里；每家账号只进自己一家（内部号例外）。
  读服务器地址走 `auth_provision.secure_url` / `brain/settings`（106.15.230.133 一律 https，连不上不许退回 http）；连公司库验证书（`bll/store/rds_ca.py`）。
- **谁都不许读到别人的录音、纪要、对话、待办**（管理员也不行）；新加读明言大脑会话记录的接口一律只认本人。
- 服务器（ECS 106.15.230.133，跑着账号服务、nginx、网页版、手机服务端、插件服务）：改之前先备份，**要用户点头**；改动与回退记进《账号系统上线_管理员落地》。

**发版必做**
- 版本号三处一起改：`bll/version.py`（`VERSION` / `DISPLAY_VERSION`）、两份 `.iss` 的 `AppVersion`（`tests/test_version.py`）。
- **更新公告**：`config/prompt_release_notes.md` 最上面一节「## 版本（北京时间 YYYY-MM-DD）」，每条「- 」开头说用户看得见的变化；改了用户看得见的功能**同一笔**往「待发」那一节加一条；
  `publish_release.py` 认它（没有这一节、日期还是「待发」、一条没写都拒发）。随包发给每一家厂：不写客户名、单号、人名、服务器地址、模型名，不许 emoji 与箭头。
- **官网使用手册**（`D:\明之言官网`，不是 git）：页面由 `python scripts/build_manual.py` 从 `manual_src/` 生成，别直接改 html；改了用户看得见的功能，发版那一笔改 `manual_src/desktop.md`
  对应的卡（网页版没有的标 `[pc]`）、`meta.txt` 版本日期；**照上一次对到的提交 `git diff` 全量对**（2026-12-16 对到 1.35.0 `77a0dd6b`），以发版那次提交里的 `docs/使用手册.md` 为准；
  `python scripts/check_names.py` 要 0 命中；传服务器之前先比 sha256、留备份。细节在官网目录 README。
- 发版记录写进《docs/发版与运维.md》第三节；网页版两家进程之外，中融后台 `brain-web@zr` 发完要另重启。

## 数据去向

- 订单内容（含客户名、单价）与销售侧财务数据**只许直发两家国内大模型 API**（阿里百炼、DeepSeek），只发当轮最小数据（2026-08-26、09-07 拍板，留档 `config/llm.example.yaml` 头部）。
- 联网搜索（`web_search`）、kimi-k3、文档解析 ParseX、向量 `text-embedding-v4` 都只经百炼（同一个主机与 key），不另接第三方、不加新 key。
  ParseX 的解析结果在阿里那边留存数天、明之言控制台看得到：在意的厂在 `company.yaml` 写 `data_flows.parsex: false`。对外说法 `docs/数据去向与风险.md`，**每加一条往外交数据的路同一笔补一行**。
- 模型密钥、库口令、OSS 密钥由服务器按公司下发（登录时 `bll/auth/provision.py` 一次取回几份，公司判别键 = gls1 的 `s` = `server_id`）；安装包与 git 绝不带 key。
- 公司库：锦绣前程那一家原先与若依共库，程序只碰 `erpf_*` 表，2026-10-14 起若依的 `tb_*` 一张都不读；`erpf_*` 表别的程序也在写（见常设规矩）。
- 本机：`<data_root>/erpf.db`（单机 SQLite）、`cache/`（云端文件的缓存与几样种子）、`exports/`（导出产物）、`config/`（下发的配置）、`logs/`。仓库目录内不落业务数据。

## 公司与环境

- 名册里三家：`jxqc` 锦绣前程（正式在用，RDS 北京）、`mzy` 明之言测试版（给客户演示的展示板，库里的文件夹、知识、价表是从锦绣前程搬来的，别当泄漏去删）、
  `zr` 佛山市中融昊特（中融有三家，另两家以后另起标识；只有 Win7）。接新公司照 `docs/中融玻璃_独立RDS与OSS落地.md`。
- 外部系统：ERP（LKD，锦绣前程 `bjjxqc.lkderp.com`，`bll/erp_api/` 用本人账号直连录单，绝不模仿它客户端的签名）；ERP 助手插件 2026-12-08 起全部卸载弃用，新功能不跟；
  明言大脑服务器（客户、会话记录、待办，手机端同一份）。
- 仓库 `D:\明言大脑电脑版`（GitHub 远端见 memory）；开发机上装着两份明言大脑，用户天天开的是 `D:\明之言ERPF系统`。没有 Win7 真机，真显示器验证只摆副屏。

## 动哪一块先读哪份

| 要动的 | 代码地图 | 拍板原文 |
|---|---|---|
| 方针、路线、先做哪件、服务器上的回路 | `路线.md` | `拍板/00-方针与路线.md` |
| 资源页、订单文件夹、订单号、导入、文件页签 | `阶段/01-接单.md` | `拍板/阶段-01-接单.md` |
| 整理 / 转格式、转合同订单、比对组、写法规则的程序那一半 | `阶段/02-格式.md`（大，grep 着读） | `拍板/阶段-02-格式.md` |
| 核对 | `阶段/03-核对.md` | `拍板/阶段-03-核对.md` |
| 报价、价目表 | `阶段/04-报价.md` | `拍板/阶段-04-报价.md` |
| 导出单据的版式、交付页 | `阶段/05-交付与导出.md` | `拍板/阶段-05-交付与导出.md` |
| 明言AI、工具、确认卡、模型、工作模式、agent、助手（建、改、自己跑） | `平台/10-AI对话与工具.md` | `拍板/平台-10-AI对话与工具.md` |
| 账号、权限、岗位、限制、安全 | `平台/11-账号与权限.md` | `拍板/平台-11-账号与权限.md` |
| 库、数据去向、时间、数据盘 | `平台/12-数据与存储.md` | `拍板/平台-12-数据与存储.md` |
| 云端文件、取件、压缩包、读文件 | `平台/13-文件与云端.md` | `拍板/平台-13-文件与云端.md` |
| 图纸、CAD、手画图转绘 | `平台/14-图纸与CAD.md` | `拍板/平台-14-图纸与CAD.md` |
| 解析器、单据版式 | `平台/15-解析器与单据版式.md` | （散在 02、03、14） |
| 配置文件、本厂资料按公司 | `平台/16-配置文件.md` | `拍板/平台-16-配置文件.md` |
| 外壳、侧栏、眼睛、页签、样式、字号 | `平台/17-界面与视觉.md` | `拍板/平台-17-界面与视觉.md` |
| 知识库、记忆、术语库、参考资料 | `平台/18-知识资产.md` | `拍板/平台-18-知识资产.md` |
| 打包、发版、Win7、更新公告、官网手册 | `平台/19-打包发版与Win7.md` | `拍板/平台-19-打包发版与Win7.md` |
| 测试、自检、回归网 | `平台/20-测试与自检.md` | `拍板/平台-20-测试与自检.md` |
| 客户、会话记录、待办 | `平台/22-客户与会话记录.md` | `拍板/平台-22-客户与会话记录.md` |
| AI审单 / 收件箱、合同预览、工艺审核、订单助手 | `平台/24-AI收件箱.md` | `拍板/平台-24-AI收件箱.md` |
| AI 规则、规则中心、程序规则 | `平台/25-规则中心.md` | `拍板/平台-25-规则中心.md` |
| 新手引导 / 自动更新 | `平台/26`、`平台/27` | `拍板/平台-26`、`拍板/平台-27` |
| 网页版 | `平台/29-网页版.md`（含对齐账本） | `拍板/平台-29-网页版.md` |
| 外协 / 录进 ERP / 车间 / 出单格式 | `平台/30`、`31`、`32`、`33` | 同号的 `拍板/平台-…` |
| 中融：五局订单包 / 联动调价 / 项目文件夹 | `平台/34`、`35`、`36` | `拍板/平台-34`、`拍板/平台-36` |
| 卡顿、线程、瘦身的口径 | `00-架构总览.md` | `拍板/00-架构总览.md` |

## 常用命令

```
.venv\Scripts\python.exe main.py              # 启动
.venv\Scripts\python.exe main.py --selftest   # 离屏自检
.venv\Scripts\python.exe -m pytest tests -q -n 8 --dist loadfile   # 全套测试，并行约 4～6 分钟（零联网：llm mock 模式）
.venv\Scripts\python.exe -m pytest tests\test_xxx.py -q            # 只跑改到的那几份，不用 -n
.venv\Scripts\python.exe tools\run_compare_groups.py --once --repeat 2   # 比对组真跑（花百炼的钱，约 10 元 / 20 分钟）
```

- 在 Claude 的 Bash 工具里跑全套要放后台或给够超时；Python 印中文加 `-X utf8`；裸 `python` 可能是商店占位程序，一律用 `.venv\Scripts\python.exe`。
- 从仓库里起的程序带低完整性标记，只能写仓库目录（写不了 %TEMP% 与会话 scratchpad）。
- Win7 那套环境（`D:\erpf7\venv`）没装 xdist，在那儿跑去掉 `-n 8 --dist loadfile`，或用 `tools/win7_pytest.py`。

## 术语（同物异名，代码统一用左列）

| 代码字段 | 客户料单叫法 | 生产任务单叫法 |
|---|---|---|
| glass_no | 玻璃编号 | 楼层编号 |
| drawing_no | 玻璃加工图编号 | 加工要求列"图号：XXX" |
| product_config | 玻璃配置 | 产品名称 |

完整字段名册见 `CONVENTIONS.md`。
