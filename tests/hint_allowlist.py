"""铁律 12 护栏的豁免名单：`tests/test_no_hints_ui.py` 只读这一份（2026-09-28 立）。

铁律 12 原话（用户，2026-09-28）：「你做设计的习惯太差，很喜欢在一个功能旁边加很多备注，我现在需要你
系统性地排查所有的提示，不管有没有用，全部都删掉，如果我需要我会让你加回来。把这一条写进铁律里面。」

界面上的字只许是三样：**名字**、**数据**、**结果**（结果一句话说完就停，不接下一步）。护栏按规矩扫，
扫到的每一处要么改掉，要么在这里登一条、写清为什么放行。四种放行：

- `SITES`：源码扫描（AST）的放行。每条对准**一条规矩 + 一个文件 + 一个作用域**（函数的限定名，
  模块 / 类一级的常量写常量名），`contains` 再收窄到那一段字。**每一条都必须还逮得到东西**——
  代码改掉了、放行没删，护栏会当场红（`test_every_allowlist_site_still_matches_something`），
  免得名单越攒越长、谁也不敢删。bll 里会上屏的那几个消息模块（`BLL_MESSAGE_MODULES`）只扫「下一步」
  那一条，它们的放行也登在这里（路径写 `bll/…`）。
- `DATA_LABELS`：界面上可以长、可以带标点的那几种标签——它们装的是数据或结果，按 objectName
  （或 `class` 属性）认。名字必须真在 `activity/` / `ui/` 的源码里出现过。
- `PLACEHOLDERS`：用户点名要留的占位原文（日期 + 原话）。
- `IDLE_FACTS`：页面一打开、空库时状态行里那一句**空状态事实**（「没有记录」那种，决定第 4 条
  「空状态只说事实」），逐字写死——换成别的句子就得回来登记。

送给模型的字（提示词、工具描述、`apply_params` 回给模型的那句）不在射程里，但护栏分不出哪句最后
上了屏，所以它们也在这里逐条登记（`rule="tail-marker"` / `"reminder"`，理由写「送给模型」）；同一句不许再写到页面上。

**用户点名要加回来的提示**，照铁律 12 写进 CLAUDE.md 那条下面（日期 + 原话），再在这里登一条；
别处不许自己加回去。
"""

from __future__ import annotations

from typing import NamedTuple


class Site(NamedTuple):
    """源码扫描的一条放行。"""

    #: 哪一条规矩：tooltip-call / placeholder-call / statustip-call / whatsthis-call /
    #: tooltips-visible / tooltip-role / hint-name / label-literal / iconbutton-name / name-tip /
    #: tail-marker / reminder（bll 那几个会上屏的消息模块只查这两条，见 test_no_hints_ui.BLL_MESSAGE_MODULES；
    #: reminder 是 2026-10-15 加的：讲 AI 怎么干的活、叫人小心的那几句）
    rule: str
    #: 仓库相对路径（正斜杠）
    path: str
    #: 作用域：函数写「类.方法」，模块 / 类一级的常量写常量名（类里的写「类.常量」）
    scope: str
    #: 为什么放行
    why: str
    #: 只放行含这一段的命中（空 = 这个作用域里这条规矩的全部命中）
    contains: str = ""


_PROMPT_ONLY = "只给模型看的提示词，不上屏"
_AI = "送给模型的字：只经 apply_params / on_enter 的返回值回给 AI，人自己点进这一页时这句被丢掉、不上屏"

SITES: tuple[Site, ...] = (
    # ------------------------------------------------------------ 悬停：名字 / 数据，只是没走 tips
    Site("tooltip-call", "ui/widgets/sidebar.py", "NavButton._render_badge",
         "侧栏导航键：收成图标轨时悬停是它的名字（字藏起来了），展开时清空。读屏名要一直是名字，"
         "tips.name_tip 会在展开时把读屏名一起清掉，所以这里只动悬停"),
    Site("tooltip-call", "ui/widgets/tab_strip.py", "_TabButton.event",
         "页签：同一颗键两句悬停按停在哪儿分——关闭标上是它的名字「关闭」（tab_strip.CLOSE_NAME），"
         "别处是这一签的标题（= 读屏名）；Qt 自己只会拿整颗键的 toolTip 说一句，所以自己接 QEvent.ToolTip"),
    Site("tooltip-call", "ui/widgets/eye_assistant.py", "EyeAssistant._sync_tooltip",
         "眼睛：闲着时悬停 = 读屏名「明言AI」；主窗口最小化又出了事时接一行那一下的结果"
         "（眼睛不说话，2026-09-25 用户拍板，这是它唯一能带话的地方），属于「结果」"),

    Site("tooltip-role", "ui/widgets/card_grid.py", "CardListModel.data",
         "卡片网格的悬停 = 这张卡片的几个字段（bll/widgets/card_text 拼的「字段：值」，数据）；"
         "erpf-a1 的文件"),

    # ------------------------------------------------------------ 占位：用户点名要留的
    Site("placeholder-call", "ui/widgets/prompt_box.py", "PromptBox.__init__",
         "首页输入框的占位「有什么可以帮到你的吗？」——用户点名要留（见 PLACEHOLDERS），"
         "超过 8 个字，tips.bare_placeholder 会拒收，所以这里直接设"),

    # ------------------------------------------------------------ 名字像说明、其实不是
    # （本场信息窗那几个动作串 2026-10-26 挪进 bll/brain/meeting_view.py，不在这条扫描的射程里了，放行随之删掉）

    # ------------------------------------------------------------ 开发者看的异常
    Site("tail-marker", "ui/styles/loader.py", "_sub_tokens.repl",
         "QSS 里用了没定义的颜色令牌时抛的 KeyError：开发机上一建窗口就当场抛，写样式的人看的，"
         "发不到用户手里（令牌名册由 tests/test_theme_tokens.py 锁着）"),

    # ------------------------------------------------------------ bll：不上屏 / 说给模型听的
    Site("tail-marker", "bll/ai/chat_service.py", "ChatService._exec_tool",
         "工具没做成时**只回给模型**的那半句（「请重试并给出正确的参数」「请换个方式或稍后再试」是叫模型换个调法，"
         "不是叫人）。2026-12-06 起话拆成两份：上屏（工具条的结果）与存档只用给人看的那一句"
         "（「参数读不出来，没有做。」「X没做成：程序出错了。」），这半句接在后面只进回给模型的消息，"
         "tests/test_chat_service.py 钉着它不上屏"),
    # bll/ai/chat_service.py 的拒绝句（2026-12-06 起是 _denial，原 _deny_reason）那一条 2026-10-16 拿掉了：维护模式挪进
    # 「模式切换」之后那句改写过，不再带「请在…点」这类记号（只说用户可以在「模式切换」里换到「维护模式」，而且只给模型）
    Site("tail-marker", "bll/brain/upload.py", "_RETRY_RE",
         "正则不是话：从服务器转过来的原话（5xx 的中文 detail）末尾摘掉「请稍后重试」那半截，"
         "摘完才上屏——它恰恰是这条规矩的执行者"),

    # ------------------------------------------------------------ 送给模型的字
    Site("tail-marker", "activity/customers_activity.py", "NEW_OPENED", _AI
         + "（客户页 apply_params 开新建客户那一句）"),
    Site("tail-marker", "activity/customers_activity.py", "CustomersActivity._apply_new", _AI
         + "（带着电话 / 会话记录开新建客户时补的那半句）"),
    Site("tail-marker", "activity/format_activity.py", "FormatActivity._open_order_file_picker", _AI
         + "（没锁定单时回给模型的那句；页面提示条走 _handoff_note，只写事实）"),
    # ------------------------------------------------------------ 「提醒」记号：不上屏的（2026-10-15）
    Site("reminder", "bll/formats/ai_form.py", "_MIXED_RULES",
         _PROMPT_ONLY + "（告诉模型「图纸信息」那一段不是原件）"),
    Site("reminder", "bll/formats/glass_takeoff.py", "_PROMPT",
         _PROMPT_ONLY + "（叫模型写「需要人工核实」的那几条——它们是数据，上屏时标题叫「待核实」）"),
    Site("reminder", "bll/formats/rule_review.py", "_REVIEW_HEAD", _PROMPT_ONLY + "（复查员那一次）"),
    Site("reminder", "bll/formats/rule_review.py", "_FIX_HEAD", _PROMPT_ONLY + "（让填表的模型按复查改）"),
    Site("reminder", "bll/formats/rule_review.py", "PRECEDENCE_HEAD", _PROMPT_ONLY + "（程序定的先后那一节的标题）"),
    Site("reminder", "bll/formats/rule_review.py", "VERDICT_BAD",
         "复查员回的 JSON 里的判定词（模型协议，程序拿它认「没守住」），不上屏"),
    Site("reminder", "bll/knowledge/rule_stats.py", "review_ids",
         "转格式记录.log 回执里的 JSON 键名（「复查」「第一遍没守住」），只进日志与效果账，不上屏"),
    Site("reminder", "bll/rules/usage.py", "_rows_of",
         "读转格式记录.log 回执的 JSON 键名（「复查」「第一遍没守住」），补传效果账用，不上屏"),
    Site("reminder", "bll/inbox/ai_read.py", "NOT_READ_DRAWING_PDF",
         "存进读后记录的老标记，老记录按原文等值认（`_fact_of`），不上屏"),
    Site("reminder", "bll/inbox/ai_read.py", "NOT_READ_DRAWING_NO_TEXT",
         "存进读后记录的老标记，老记录按原文等值认（`_fact_of`），不上屏"),
    Site("reminder", "bll/knowledge/profile.py", "OLD_HEAD",
         "2026-10-15 之前存下的使用画像的开头，只用来认老画像（`human_lines`），新写的不再带"),
    Site("tail-marker", "activity/orders_activity.py", "OrdersActivity.apply_params", _AI
         + "（focus=filter 那一句：首页「筛选」跳过来时返回值被丢弃）"),
)


#: 新手引导的文案只许在这一份文件里带「下一步」的记号（气泡与明言AI 的 app_guide 读的都是它）
TOUR_COPY = ("config/prompt_tour.md",
             "2026-10-11 用户原话：「…给初次使用用户提供引导…只有初次使用的用户会看到指引，不要让老用户被这些"
             "引导打扰」——「下一步」的记号只许在这一份文件里")


#: 更新公告的正文只在这一份文件里（标题栏「公告」与网页版底栏「公告」读的都是它，`bll/release_notes.py`）
RELEASE_NOTES = ("config/prompt_release_notes.md",
                 "2026-12-07 用户原话：「每一次发版都必须在标题栏右上角发布更新公告，公告的更新要写进配置文件」"
                 "——说这一版改了什么的话只许在这一份文件里")


def _names(names: str, why: str) -> dict[str, str]:
    return {n: why for n in names.split()}


#: objectName（或 `class` 属性）→ 为什么这种标签可以长、可以带标点。
DATA_LABELS: dict[str, str] = {}
DATA_LABELS.update(_names(
    "releaseNotesText",
    "2026-12-07 用户点名要的更新公告：正文框装的是 config/prompt_release_notes.md 里这几版的公告（数据），"
    "标题栏「公告」点开、更新后第一次打开弹一次（bll/release_notes.py）"))
DATA_LABELS.update(_names(
    "tourText tourStep",
    "2026-10-11 用户点名要的新手引导：标签装的是 config/prompt_tour.md 里的文案（tourText）与第几步"
    "（tourStep），数据；只给第一次用的人看，看过的人气泡根本不建（bll/onboarding/seen.py）"))
DATA_LABELS.update(_names(
    "ordersStats ordersHint ordersFilterNote ordersSelectionNote folderMeta summaryTitle summaryText "
    "logNote filesNote crumbTitle countBadge docPreviewNote",
    "资源页：统计、筛选条件、文件夹概况与记录（数据），ordersHint 是做完一下的结果；"
    "docPreviewNote 是「文件」页签下面那张合同预览上「空着 N 格」或没拼成的原因（2026-11-04，数据与结果），"
    "2026-11-21 起还有整理功能填着时「正在填写……」（中性进度）、人点了「填写」没填出来的原因（结果）"))
DATA_LABELS.update(_names(
    "homeNote homeCurrentNote homeFilterNote homeCountBadge homeTodoTitle homeTodoDetail homeTodoMore "
    "homeTodoNote homeTodoEmpty",
    "首页：当前单、筛选条件、待办的标题与详情（数据），homeNote / homeTodoNote 是结果"))
DATA_LABELS.update(_names(
    "formatOrderContext formatPickOrderNo formatReviewHead formatReviewIssues",
    "整理页：当前单是哪一单、识别出的表的自检（数据）"))
DATA_LABELS.update(_names(
    "pdfRotateQuestion pdfRotateNote pdfRotatePreview",
    "PDF 方向确认窗：问题本身、第几页 / 渲不出来的原因（数据与结果）"))
DATA_LABELS.update(_names(
    "checkDropSheets checkDropPages fileDropPages pdfPagesFile pdfPagesCount",
    "文件框里 Excel 勾了哪几张工作表、PDF 选了哪几页（2026-10-21，键上写的是选中的那几张 / 那几页，数据；"
    "fileDropPages 是明言AI 对话里文件卡片上那一格，2026-10-24）；"
    "选页窗上的文件名与「选了 N 页 / 共 M 页」（数据）"))
DATA_LABELS.update(_names(
    "missingInfoQuestion missingInfoMore missingInfoField",
    "缺漏确认窗：问题本身、模板上那一格的原话（取自模板）"))
DATA_LABELS.update(_names(
    "checkSummary checkFilterState checkDropState checkDropRowName "
    "checkDropRowNote checkDropTitle",
    "核对页：核对报告与小结、框里每份文件读出了什么（数据）"))
DATA_LABELS.update(_names(
    "noticeLine sidePanelNote readoutCaption readoutFile readoutReason readoutRow formFieldHint "
    "formDraftLine formProblem fileDropName fileDropInfo fileDropPath parseTargetFile chatHint busyHint",
    "对话与表单：结果行、侧栏读不出来的原因、从文件读出来的信息、这一项带不出来的原因"
    "（铁律 3 的缺值状态）、文件卡上的文件名与路径（数据与结果）"))
DATA_LABELS.update(_names(
    "confirmTitle confirmDesc confirmArgs confirmState confirmSaid toolSaid briefRowValue briefLines",
    "对话里写操作的确认卡片与工具条（class 属性）：工具名、动的是哪几样、参数原值回显（铁律 2）与执行结果；"
    "2026-12-06 用户点名要的自然语言说明：程序拼的那一句与逐项的值，数据"))
DATA_LABELS["greeting"] = (
    "对话空状态的问候「你好，来和明言AI聊聊」：照抄得到（2026-09-24 用户「ui 设计将完全照抄得到大脑的"
    "设计……每一个 ui 都要理解其含义然后照抄」），2026-09-28 删提示那一轮拍板留下问候、删掉后面那一段")
DATA_LABELS["suggestChip"] = (
    "对话空状态那几颗示例问题：键上的字就是点了原样发给明言AI 的那一句（送给模型的字），照抄得到"
    "（同上 2026-09-24）；2026-09-28 删的是它们的悬停，问题本身留着")
DATA_LABELS["parseTargetCurrent"] = (
    "解析入库「挂到哪一单」窗：「当前锁定的这一单：」+ 那一单的合同号与项目（数据）")
DATA_LABELS["inboxInferred"] = (
    "AI收件箱补答小窗：「推断的值：」+ 模型从文件里读出来的那个值（数据；erpf-a1 的窗）")
DATA_LABELS["inboxChoiceValue"] = (
    "AI收件箱页签「值」那一格直接勾的键后面（2026-10-21）：这一行原来的值——推断的、几份资料各写的、人填的「其他：…」"
    "（数据）；没收到的那一行不写")
DATA_LABELS.update(_names(
    "footerStats footerClock footerRingText alarmText navBadge switcherNote eyeDockNote eyeDockTitle eyeNewFolderNote",
    "壳层：底栏统计与时钟、上传进度、状态 / 报警 / 结果那一格、侧栏阶段角标的计数、"
    "快速跳转列不出来的原因、眼睛小窗的结果与标题、「新建订单文件夹」小窗那一句结果（数据与结果）"))
DATA_LABELS.update(_names(
    "customersCount customerDetailTitle customerHint contactTitle contactPhoneNote historyTitle historyLine "
    "recapText recapMeta recapSectionTitle",
    "客户页：客户与联系人的字段、会话记录与复盘（数据），customerHint 装的是复盘抬头 / 最近联系这类数据"))
DATA_LABELS.update(_names(
    "brainStateText brainStatusChip brainChoiceTitle brainChoiceNote visitInfoValue visitInfoLabel",
    "明言大脑两页共用：取数进度与取不到的原因（结果）、状态片、挑一项窗的问题与对象名、本场信息（数据）"))
DATA_LABELS.update(_names(
    "customerSyncHead customerSyncTotals",
    "客户双端同步的清单窗：读到了两边各几家、照现在的勾选会写多少（数据；2026-10-03）"))
DATA_LABELS.update(_names(
    "visitCountBadge visitFilterNote visitSearchHint visitCardTitle visitCardSub visitMeta visitWhen "
    "visitMonth visitTag visitTopicTag visitWorkingNote visitFailNote visitPlayText visitOpenLink "
    "visitDetailTitle visitDetailSub visitDetailSummary visitDetailNote visitBarText visitWarnText "
    "visitWarnTitle visitErrorTitle visitErrorText visitMuted visitBody visitSectionTitle visitSubTitle "
    "visitSectionNote visitTopicTitle visitTodoTitle visitKvLabel visitKvValue visitClock "
    "visitCardBarTitle visitAttachName",
    "会话记录：列表卡片与详情里的纪要、复盘、转写、待办（数据）与进度 / 失败原因（结果）"))
DATA_LABELS.update(_names(
    "dictRulesHint dictRuleEditing dictRuleConflict "
    "dictRuleConflictNote dictPagesHint "
    "dictPageEditing dictNormalizeHint dictEditorNote",
    "知识库各页：正在编辑哪一条、规矩正文（数据），各 *Hint 是做完一下的结果；dictEditorNote 是编辑小窗底下那一行"
    "（2026-10-20，跟着列表下面那一行走：没存成的原因、正在存）"))
DATA_LABELS.update(_names(
    "dictPageOriginal kbSortSaid",
    "知识库「公司知识」「行业通识」（2026-11-08 文件夹、标签与原件）：编辑小窗里原件那一格是这一页挂着的原件的原名与大小"
    "（数据，`originals.cell`；悬停是云端的键或「还没上云」）；kbSortSaid 是「整理分类」审核窗底下「应用选中」没成的那一句（结果）"))
DATA_LABELS.update(_names(
    "todosHint todosNote todoToastItem todoToastMore",
    "侧栏「待办」页与到点提醒小窗（2026-10-12）：todosHint 是做完一下的结果，todosNote 是会后待办取的结果 / "
    "没取的原因与「没有待办」那句事实，提醒小窗里是到点的待办原文与提醒时间（数据）"))
DATA_LABELS.update(_names(
    "ruleConflictWhy ruleConflictMeta ruleConflictResult",
    "AI 规矩的规则冲突对照窗（2026-10-12）：冲突种类与理由（AI 体检的原话，数据）、每栏那一行用在哪 / 状态 / 来源"
    "（数据）、存了没有（结果）"))
DATA_LABELS.update(_names(
    "settingsHint accountHint provisionHint cacheState cadState settingsValue aboutValue",
    "设置与关于：每一格的值（路径、版本、身份、CAD 通道状态、库里的计数），各 *Hint 是结果"
    "（capsHint 2026-11-01 随「维护权限」挪去侧栏「权限管理」）"))
DATA_LABELS.update(_names(
    "accessState accessPeopleHint accessFolderHint accessRolesHint accessRoleFeaturesTitle",
    "侧栏「权限管理」页（2026-11-01）：accessState 是「这个账号不是本厂管理员。」这句事实或岗位名单读不出来的原因（数据）、"
    "三个 *Hint 是读回来几个人 / 几个岗位 / 几个文件夹、存了几个、没存成的原因（结果）；"
    "accessRoleFeaturesTitle 是「岗位」那一段编辑区上面「「X」能用的功能」——带着正在改的那个岗位的名字（数据，2026-11-02）"))
DATA_LABELS["registerAccountSaid"] = (
    "侧栏「权限管理」「新建账号」小窗窗底那一行（2026-11-02，ui/widgets/register_account_dialog.py）：正在新建账号（进度）"
    "或没建成的原因（账号服务那一句，结果）；建成了窗就关，那一句写在人员那一段的 accessPeopleHint 上")
DATA_LABELS.update(_names(
    "outsourceState outsourceFoldersNote outsourceFilesNote",
    "侧栏「外协管理」页（2026-11-02）：outsourceState 是没有「外发给外协」权限那一句、外协名单读不出来的原因或这一次的结果"
    "（数据 / 结果），两行 note 是两张表下面的条数（数据）"))
DATA_LABELS.update(_names(
    "pricingHint hintBarText quoteTitle quoteTotal quoteConfirmCount quoteWarnings quoteLastPrice quoteFilesNote",
    "报价页（2026-10-22 起两段：报价 / 报价文件）：报价单名字、总报价、「N/M 已确认」、算不出几行与低于底价、"
    "这家客户上一次报这种玻璃的原值（数据），报价文件那两张表没建 / 没权限的原因、状态行与提示条（结果）"))
DATA_LABELS["agreedBookHead"] = (
    "报价页「价目表」→「约定价」右边那一栏的抬头（2026-12-06，activity/agreed_prices_panel.py）：选中那一本价目表的名字、"
    "给谁用、现在在不在用——「冠鲁·合同（冠鲁玻璃，在用）」（数据，`agreed.book_head`）；没有价目表时空着")
DATA_LABELS.update(_names(
    "quoteKnowledgeEmpty",
    "报价页「相关知识」小窗（2026-10-22）：一页都没有时那一句空状态事实「没有用在报价上的公司知识。」，"
    "或者公司知识读不出来的原因（结果）；有页时藏着"))
DATA_LABELS.update(_names(
    "deliverDir deliverHint excelHint",
    "交付页的导出落点（路径是数据）、交付 / Excel 页做完一下的结果"))
DATA_LABELS.update(_names(
    "docPageLabel docHint confirmBody",
    "预览窗（PDF 与图片同一扇，ui/widgets/doc_viewer.py，2026-10-12）的页码「第 N / M 页」与上一个动作的结果 / "
    "打不开的原因（数据与结果）、确认框的问题本身（问题 + 对象名）"))
DATA_LABELS.update(_names(
    "inboxExcuseTrial inboxExcuseScopeMine inboxExcuseCond",
    "AI收件箱「不算缺」小窗（2026-10-04）：拿草拟的规则当场试跑的结果与存不进去的原因"
    "（数据与结果）；「只这家：」后面是这一单的客户、条件那几个勾是这一单着落的值（名字 + 数据）"))
DATA_LABELS.update(_names(
    "inboxItemsSaid inboxItemEditProblems inboxItemEditMore",
    "AI收件箱「检查项」窗（2026-10-14 收件检查项）：做完一下的结果（交成了 / 存不进去的原话，规则中心那一道说的）、"
    "编辑窗里存不进去的原因（同 store 写入口那一道）、手写进去的另几条条件（数据）"))
DATA_LABELS.update(_names(
    "erpScanStatus fillModeHint",
    "2026-11-21：扫描件录进 ERP 之前「核对明细」那一窗窗底下这一下的结果（还有几行没勾、哪一格不是数）；"
    "设置页「合同预览」那一格存不下来的原因（结果）。审单详情里那一行合同草稿 2026-11-21 并进了合同预览"))
DATA_LABELS["inboxSayReadout"] = (
    "AI收件箱页签「一句话写规则」那一行下面（2026-10-18）：程序从这一句里读到的那一句大白话、试跑结果、"
    "要问的话、存不进去的原因（数据与结果）；人点「存」才写库")
DATA_LABELS["dictRuleReadout"] = (
    "知识库「AI 规矩」编辑区正文下面那一行（2026-10-04）：程序读到的收件规则「项｜处理｜客户｜条件」、"
    "读不出的第几行、存不进去的原因（数据与结果）")
DATA_LABELS.update(_names(
    "dictRuleKeepA dictRuleKeepB",
    "知识库「AI 规矩」二选一那两颗键（2026-10-04 复核）：留哪一条——规则标题 + 编号或来源（数据；收件规则的标题恒带「：」）"))
DATA_LABELS.update(_names(
    "formatQueueName formatQueueState compareFileName compareNote compareEmpty",
    "整理页转换队列（2026-10-21，ui/widgets/convert_queue.py）：一条任务的名字（来源文件名 + 目标 / 版式，数据）"
    "与状态（排队中 / 在转 / 待补 N 格 / 转好了 / 没转成 / 停下了，结果）；对照窗（ui/widgets/compare_dialog.py）"
    "上那一边的文件名、表太长时「前 N 行 / 共 M 行」（数据）与摆不出来的原因（结果）"))
DATA_LABELS.update(_names(
    "formatRulesTitle formatRulesCount formatRulesNone",
    "格式页「转换规则」小窗（2026-10-05）：这一条转换叫什么、下一次会带几条规则（数据）、"
    "不带规则的那几条转换各自那一句事实（数据）"))
DATA_LABELS.update(_names(
    "shopSheetHead shopSheetAlert shopSheetSaid shopLayerName",
    "车间草稿本的任务单窗（2026-12-02，ui/widgets/shop_sheet_window.py）：最上面一行是任务单号、客户、项目、状态与同步时间"
    "（数据），后面用警示色写的那一句是撤回了 / 走完流程了 / ERP 里撤了 / 任务单改过（任务单现在的状态，数据）；"
    "最下面一行是这一下的结果（被退回的原因、勾上了哪一行）；图层面板里是工序名（清单里的数据）"))
DATA_LABELS.update(_names(
    "shopHint shopNotes shopCount shopDetailHead shopCrewSaid",
    "车间页（2026-12-02，activity/shop_activity.py）：状态行是人刚做的那一下的结果（bll/shop/text.py 的原话，车间用不了时"
    "是那一句原因），下面一行灰字是同步附带的那几句（哪张图纸没出成、页图没上云，数据）；左表下面是几张任务单（数据）；"
    "右详情顶上是任务单号、客户、项目、状态与同步时间（数据）。车间名单窗底下是保存的结果（一人一句，access.set_member 的原话）"))
DATA_LABELS.update(_names(
    "assistHead assistState assistOpening assistChoice assistGlass assistCheck "
    "assistModeHint",
    "订单助手卡（2026-12-09 用户「在订单文件夹里明言助手会自动弹出帮助用户查缺补漏、确定一些疑惑项、给用户一些推荐选项」，"
    "ui/widgets/order_assist_card.py）：头一行是这一单的客户、项目、订单号，状态行是这一单此刻的样子（审单详情那一句 / "
    "合同预览空着哪几格 / 已制合同几份，数据），开场一句与每个推荐的理由是模型说的、程序核过（AI 说的话，数据），"
    "题里能点的键（assistChoice，2026-12-12 起在 question_card.py）上是值本身（几份资料的说法、清单选项、这家客户上一单写的，数据），"
    "世上没有的玻璃与要核一下的那几行是审单详情的数据；assistModeHint 是设置页「订单助手」那一格存不下来的原因（结果）"))
DATA_LABELS.update(_names(
    "questionStep questionTitle questionHead questionNote questionWhy flowAnswer",
    "订单助手的「一次问一题」（2026-12-12 用户第 3 条「程序定步骤的先后，对话一次只问一题：几个选项、最多一个推荐、「其他」自己写」，"
    "ui/widgets/question_card.py）：第一行灰字是第几步、还有几题（数据），题目是问这一单的哪一项（一句问话，数据，bll/order_assist/text.py），"
    "下面一行灰字是这一项此刻的样子（状态：现值，数据）；每个选项下面那一行是出处（哪份资料 / 按哪条规则 / 这家客户上一单，数据），"
    "推荐那一个再一行理由（模型说的、程序核过，数据）；flowAnswer 是对话里那一行「订单助手：磨边：精磨四边」——人在卡上点过的（数据）"))
DATA_LABELS.update(_names(
    "questionStuck questionStuckTitle questionStuckCause questionStuckWhy questionStuckFixes questionFix",
    "订单助手一题点了没过去（2026-12-13 用户点名要的：「所有的页面轮回问题无非是程序本身bug或者是信息缺少，会话有义务"
    "让用户知道问题在哪里，并且给出解决方案」，ui/widgets/question_card.py、bll/order_assist/stuck.py）：题头与出在哪一头"
    "是名字，「问题在哪：」后面是程序手上的原因（那一下交回的结果 / 这一项此刻的状态，结果与数据），「怎么办」后面的键"
    "（questionFix）是真干活的动作或 ERP 里名字相近的那几项（数据）；对话里「没过去」那一行用的是 flowAnswer"))
DATA_LABELS.update(_names(
    "aiHeadMode workModeSaid",
    "明言AI 工作模式（2026-10-16，bll/ai/work_modes.py）：面板头名字右边那一小段是眼前这个对话的模式名"
    "（人建的模式名字是人起的，数据）；「创建工作模式」窗底那一行是存不进去的原因（结果）"))


#: 占位原文 → 为什么（用户点名要留的：日期 + 原话）。
PLACEHOLDERS: dict[str, str] = {
    "有什么可以帮到你的吗？": (
        "首页输入框：照抄得到（2026-09-24 用户「ui 设计将完全照抄得到大脑的设计……每一个 ui 都要理解其含义"
        "然后照抄」）；2026-09-28 删提示那一轮拍板「问候语与首页输入框占位「有什么可以帮到你的吗？」留」"),
}


#: 页面类名 → (空库、一进页时状态行 `_hint` 上那一句, 为什么)。
#: 决定第 4 条「空状态只说事实（「没有记录」）」：不带引导、不指路，一句事实。
#: 2026-09-28 主会话拍板的读法：「空状态只说事实」允许这一句写在状态行 `_hint` 上（它就是数据），
#: 所以「一进页 `_hint` 为空」对这几页不成立、只对其余各页成立；换成别的句子得回来登记。
IDLE_FACTS: dict[str, tuple[str, str]] = {
    "DeliverActivity": ("没有导出记录。", "空状态事实：原先接「上面四枚按钮就是出口」，已删"),
}
