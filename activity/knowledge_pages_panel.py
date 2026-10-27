"""知识库里「AI 规矩」与「公司知识」两个页签共用的面板（2026-09-30 从 `dict_activity` 抽出来）。

由来：用户 2026-09-30「我本意是想把 ai 规则做进 RAG 里面，这样就可以避免 ai 规则没读全的问题」
「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」。AI 规则从此就是公司知识表里
「类型 = 规矩」的页（`bll/knowledge/`），和公司知识同一张表、同一套键、同一套按键挑选——所以两个页签
也是同一个编辑器，只差 `rules`：
- `rules=True`（AI 规矩）：只列规矩；类型那一格不摆（恒为规矩）；级别叫「必守 / 应当 / 提示」；
  关掉 / 删除 / 导入要「维护 AI 规则」权限。
- `rules=False`（公司知识）：只列客户档案 / 案例 / 制度文档；级别叫「必带 / 应带 / 提示」；
  关掉 / 删除 / 导入要「维护知识库」权限。
两边都要「审核确认」才能确认。按钮按权限置灰（`sync_caps`），bll 那道闸兜底。

表里同时列**文件里的条目**（来源「随程序发」或「本机文件」：原件在应用里改不了、删不了，
能关掉、能另存一条盖住它）与**公司库里的条目**。在这里新加、改过的一律先是「待确认」，确认之后下一次装配才带。
界面上的确认 / 关掉 / 删除不要口令——人已在环。每次改动后顺手把库里的条目写成本机快照
（转格式与核对那两条路只读快照、不连库）。

规则中心（2026-10-09，`bll/rules/`，代码地图 `docs/claude/平台/25-规则中心.md`）——只对 `rules=True`：
- 读写换成 `bll/rules/store`（`_store`），同名的那几个函数用法不变，**只是认每一行自己的编号**（`_key`）：
  生效 / 关掉的那一行 `rule:N`，等审的那一版 `ver:N`（同一条规则在表上可能摆两行）；
- 冲突列换成**规则体检**（`bll/rules/audit`）：已生效对已生效、待确认对已生效、规则对程序护栏，一次问模型、按内容缓存；
  选中一条时那个框给三样——二选一、「不算冲突」（记进公司库、两边任一边改了就重开）、「重复」的那一对多一个
  「写合并稿」（程序核过数字与引号里的字才给「用合并稿」，审核的人读过点了才换）；与护栏相反的那一种不给二选一；
- 选中一条等审的改法：编辑区下面摆它和生效那一版的逐行对比（`workbench`，数据）；写规则的人的原话原先也摆在这里，
  2026-10-26 用户「完全不需要显示原话」——每日合同分析交的那几条原话里带着整段依据，把编辑小窗整个占满，删了，库里照存；
  「历史版本」列出这一条的每一版，能回滚到生效过的那一版（要「审核确认」）；
- 选中一条时原先还摆一句效果账（`bll/rules/usage.tally`）。
2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——效果账那一句、「正在让 AI 体检…」「AI 体检了 N 条规则」
「AI 看出来的，需人工核实」「程序查出来的」「正在让 AI 写合并稿」「正在让 AI 定阶段和级别」、保存时接的提醒与「AI 定的是…」、
确认框里的「删除后不可恢复」都删了；冲突那一行只摆查出几处。判据与闸门一条没动。
「同一条规则的两个版本」那一种程序查出的冲突没有了：一条规则一个身份、最多一版生效，结构上不会出现。

`host` 是 `DictActivity`：开库（`_open_db`，顺带记 `_db_why`）、删之前问一句（`_confirm_delete`）、
测试开关（`_exec_dialogs`）、「问 AI」信号都用它的，两个页签一份口径。

确认与二选一（2026-10-04 用户拍板，四条都按推荐；闸门 2026-10-09 起在 `bll/rules/store.py`，这里只管摆与传）：
- （原先冲突列还并进程序查出来的「同一条规则的两个版本」——规则中心里结构上不会再有，2026-10-09 删了）；
- 「确认选中」**多选时**跳过冲突列里有字的、这一批 AI 还在查时一条都不确认；**只选一条照确认**（留给 AI 误报的
  出口——程序查出来的那一种由 store 那道闸拦）；
- 二选一：留下的那条在这一批结果里还和别的有冲突时只处理另一条、不确认它；按钮名带编号，
  两条标题一样也分得清；
- 「驳回选中」只给「AI 规矩」页签，按「审核确认」置灰，只收待确认的提议；
- 关掉已确认的随包改法缺省「退回随程序发的」，右键另给「连随程序发的一起关」；退回之后它自己那一行不摆了，
  随包原条那一行给「历史版本」（`_history_rule`，2026-10-09），有「审核确认」的人能把那一份改法回滚回来；
- 列表里待确认的库行**不再**把同 slug 的文件行藏掉——待确认的还没生效，文件里那一条一直在生效，
  藏掉它审核的人就看不到它要被谁顶掉；只有已确认 / 已关掉的库行才盖掉同 slug 的文件行。
  于是文件那一行一直摆着：再点它改一遍走 `store.add_file_edit`，同一个位置上已经有一行库里的就不另存 -2
  （2026-10-04 复核：知识页两条都能确认、两种写法一起进提示词）。

2026-10-04 复核又补的几处（逐条修、各有一条修之前红的用例）：
- 编辑区摆着的那一条被眼前的筛选筛掉之后再存一次，照摆进来时那一份带 slug 与来历（`_edit_row`）——原先按标题另起
  slug、来历清空，随包改法离开 S 那个位置、版本那道闸也认不出它；
- 「适用」换成收件核对再换回来，锁住的那几格照换进去之前的值摆回去（`_before_inbox`），不再清空；
- 右键「退回随程序发的 / 连随程序发的一起关」按随包那一组认（已确认的 S-数字 也给），同 store 的关掉那道闸；
- 「驳回选中」那一扇写「确认驳回」「驳回」；二选一那两颗键有对象名（键上是数据，铁律 12 那道扫描登记得了）。

旧的转换规则（2026-10-04 加、2026-10-05 删）：「AI 规矩」页签的「从文件导入」原先认得旧规则窗导出的文件与数据盘上
那份旧的转换规则原样，先摆预检窗、人点「交上去」才交成提议；「公司知识」页签遇到旧格式不收；刷新时数据盘上还留着
没迁的旧文件，状态行写一句。用户 2026-10-05「旧规则迁移代码肯定是可以删了」（D14），这一支连同判据、预检窗与
状态行那一句整个删了：选文件那一扇只列 `.erpfkb.md`（公司知识页签另列 PDF / Word），不再列旧格式。
有人从「所有文件」里硬挑一份旧规则文件（同日复核实跑出来的）：原先它按知识文件读——「AI 规矩」页签一条不收、还说
「到『公司知识』页签导入」（假话），「公司知识」页签把每个 `## 节` 收成一页待确认的「制度文档」。现在两个页签都先问
`pagefile.is_old_rules_file`，认出来只说一句「这份是旧的转换规则文件，这里不收，一条都没存」，一条都不存。

收件规则（2026-10-04 用户拍板「收件箱的检查规则写进规则库」，实现计划第 9 步；判法在 `bll/inbox/policy.py`）：
- 「全部功能」里多一项「收件核对」（只在「AI 规矩」页签）：**严格相等**，只列收件规则（被老版编辑器强转成「都适用」的
  也认正文首行，列在这里）；选别的功能时不列收件规则（`_feature_hit`）；
- 表格里收件规则那一行：「客户」写正文里解析出来的（「客户」那一格恒空），「级别」空着；
- 编辑区正文下面一行「程序读到的：项 封胶｜不算缺｜所有客户｜加工是中空」（程序将来照着执行的那一份），读不出就点名
  第几行、存不进去另说一句；命中词那一格不摆程序补的那个记号（存的时候补回去）；
- 新增一条、「适用」选「收件核对」：正文空着就摆六行句式骨架，版式 / 阶段 / 客户 / 命中词 / 归属 / 级别灰掉
  （收件规则只能是缺省值、公司共享）；标题空着就照句式拼。**按公司下发的开关关着时「适用」里没有这一项**
  （拍板第 4 条），正改着的那一条是收件规则时照摆——不然这一格显示不出它真正的值；
- `page_from_editor` 带上原行的单据、来历、标题路径（原先一律清空：参考资料页改一次「参考资料」记号就没了，
  迁移来的规则改一次标题来历就没了）；
- 冲突列并进程序查出的收件规则重复 / 说法相反（`policy.review_conflicts`，零模型）；
- `select_page`：收件箱「看规则」跳过来时选中那一条（`dict_activity.apply_params` 的 `select`）。

格式页「转换规则」小窗（2026-10-05 用户：「切换到了某一个功能以后打开规则就是一个小窗口，只显示此功能相关的规则……
可以直接做维护」；窗在 `activity/format_rules_window.py`）——**同一个面板，给了 `scope`（一个 `assemble.Context`）**，
不另写一条存的路：
- 只列这一条转换会带的规则：照装配合页的顺序摆好，交给 `assemble.rules_for`（与装配同一份判据），待确认、已关掉的
  也列；多一列「哪一组」（通用 / 各种单据 / 版式名 / 图纸 / 客户专用写着原文提到哪几个词才带），按组摆；
- 「用在哪」那个筛子、导入、导出藏起来；新加一条缺省「适用 = 转格式、版式 = 这一条转换的版式」（`_scope_defaults`）；
- 用户拍板：**有「审核确认」的人存一条就当场确认**（`_confirm_after_save` → `store.confirm_now`，走 `set_status`
  那一条路，版本那道闸照拦，拦下来留在待确认并把那一句接上）；没有的照这一页一样存成待确认；
- 一打开先把本机快照刷成库里现在的样子（转格式只读快照）；连不上公司库就摆本机快照里的规则，只能看（`offline`）；
- 存完这一条要是不归这一条转换用了（「适用」「版式」改走了），照实说一句它不在列表里了。
`scope` 不给时（知识库那两个页签）每一处都跟原来一样。
**2026-10-12 小窗收窄**（用户「转换规则的小窗口里面内容太多……确认选中、驳回选中、关掉选中、删除选中全在专门的ai规矩界面搞，
这里不用……起码要一次能浏览六行规则和六行规则标题」），取代上面「有审核权限的人存一条就当场确认」那一条——小窗从此只改自己的规则：
最上面「公司共享 / 我自己」（`owner_tabs`，换那个不露面的 `owner_filter`；打开时先摆「我自己」，没登录时摆公司共享）与「新增一条」（只在「我自己」那一栏）；表格只摆
`_SCOPE_COLUMNS` 三列；编辑区只有标题、正文、保存（`keys_box`、`editing`、历史版本、等审改法的对比、二选一都不摆）；
`_scope_editable` 定读写——公司共享的只读、新加的一律归我自己（`store.own`，存了就生效）；检索、状态筛子、确认 / 驳回 / 关掉 / 删除
（`acts_box`）、AI 体检、效果账、右键删除与关掉都不在小窗里；表格至少 `SCOPE_ROWS` 行、正文至少 `SCOPE_BODY_LINES` 行
（`_fit_scope_heights`，按眼前的字号现量）。
**2026-10-15 公司共享那一栏也能新加**（用户：「转换规则的小弹窗里面需要可以新增公司共享规则，现在文本框虽然在，但是没有新增按键，
没法往空框里写东西」）：「新增一条」两栏都摆；在「公司共享」那一栏新加的一条归公司，有「审核确认」的存了就当场确认
（`_confirm_after_save` → `store.confirm_now`，同 2026-10-05 与冲突对照窗那条口径；当场确认的这一条不经 AI 按意思查冲突，
下一次「AI 规矩」页签体检时它在里面），没有的存成待确认；公司共享**已有的**那几条照旧只能看（改、确认、驳回、关掉、删除在
「AI 规矩」页签）。新加公司共享的不要登录（单机模式没有登录这回事），新加自己的照旧要。
**2026-10-17 公司共享已有的那几条也能改**（用户：「盘查一下整理页面不能修改选中的转换规则的问题」——查下来不是坏了，是上面
那条把它锁成了只读，10-15 刚新加的一条存完也立刻改不了）：选中公司共享的一条，标题与正文能改、「保存这一条」摆着；存是交一份
这一条的改法（`store.update_page`，确认之前生效的那一版不动），有「审核确认」的当场确认、没有的存成待确认（替掉别人那份等审的改法
照旧要「维护 AI 规则」，`store.propose` 那道闸）。程序执行的规则两栏都照旧只能看；确认、驳回、关掉、删除照旧在「AI 规矩」页签。

规则不让人填的四格（2026-10-08 用户：「转换规则里不要让用户自己填写阶段和级别，ai自行判断，客户和命中词这两栏也砍掉
不要让用户填写，特别是客户这一栏，直接在规则里全局弃用。此外，用户需要能单门看到属于『我自己』的规则，这些规则不用审核
能直接用」）——只对 `rules=True`（AI 规矩页签与格式页小窗），公司知识页签照旧四格都在：
- 编辑区不摆「阶段」「级别」「客户」「命中词」，表里不摆「客户」那一列（「阶段」「级别」两列照摆，是 AI 定下来的数据）；
- **阶段与级别存之前问一次模型**（`bll/knowledge/rule_keys`，后台线程 `_JudgeWorker`）：新的一条一定问；改已有的一条只在
  标题、正文、适用、版式变了时问，没变就照原来的值。模型没配、没问成、回的不在词表里都退回原值（新的一条是全阶段 · 应当）
  （2026-10-15 起不说出来），不拦存。阶段只对「适用」是对话的规则有意义，别的一律全阶段（代码层，`rule_keys.decide`）。收件规则不问。
- 客户与命中词规则里一律空着（`model.normalize`），装配也不看（`assemble._customer_hit`）；
- 「全部归属 / 公司共享 / 我自己」筛子（`owner_filter`），选「我自己」时新增一条缺省归我自己；**我自己的规则存了就生效**，
  不等审核（`bll/rules/store.own`）。
同日复核修掉的四处（`tests/test_format_rules_window.py` 末几条锁着）：
- 这一次带不带由 `sources.merge` 算（装配合页就是它），不在这里仿一份；状态 / 关键词只筛显示、不筛合页；
- 选中一条、一格没改就点保存：不另存（原先会给随程序发的那一条另存一份冻结的副本，审核人那里还当场确认、永久盖住它）；
- 存下的这一条不归这一条转换用时不当场确认，照知识库那一页存成待确认；
- 读库出错时快照也刷不成，两边是同一句，只说一遍。
**当场确认的规则存的那一刻不经 AI 按意思查**：收件规则那一道照拦；2026-10-09 起规则体检看的是**全部已生效的**规则，
下一次有「审核确认」的人打开「AI 规矩」页签时它也在里面（原先只拿待确认的去查，存即确认的从来没被查过）。

编辑区挪进小窗（2026-10-20 用户：「现在的ai规则界面以及公司知识界面同时显示了输入框和规则，能否做成默认只显示规则，
只有选中规则或者新建规则的时候才出现小窗口显示所有的输入框」）——只对知识库那两个页签（`scope` 不给），格式页小窗照旧：
- 编辑区（标题、几个键、正文、「程序读到的」、保存、「正在改」、历史版本、等审改法的对比）连同二选一那个框，建好之后整块交给
  `activity/page_editor_window.PageEditorWindow`（`editor_window`，非模态，父对象是这个面板：控件仍是面板的子孙，名字一处没变）；
- 开：人左键点一行、没按 Ctrl / Shift（`_on_row_clicked`；按着是在多选）、回车或双击（`activated`）、「新增」键（`_on_new_clicked`）、
  收件箱「看规则」（`select_page(open_editor=True)`）。**程序自己选中一行只把编辑区填好、不开**（刷新、导入完、冲突对照窗存完）；
- 关：存成了（结果在列表下面那一行）、二选一 / 合并稿 / 回滚做成了、列表上确认 / 驳回 / 关掉 / 删除动了正在改的那一条
  （`_close_editor_for`：窗里摆的已经不是库里的样子）、换页签或离开这一页（`hideEvent`，只藏，改了一半的字照留）；
  没存成窗留着，窗底下那一行跟着列表下面那一行走（`_HintLabel.said`）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStringListModel, QThread, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bll import errtext
from ui.styles.loader import mark_table, set_btn_role
from ui.widgets.line_icons import IconButton
from ui.widgets.table_menu import install_row_menu
from ui.widgets.tips import bare_placeholder

#: 列表一条都没有、也没带任何筛选条件时底下那一行写的事实（空着只说事实，2026-09-28 铁律 12）。
#: 列表怎么列（哪几条归哪个页签、怎么筛、怎么合、每一格摆什么、空着时那一句）2026-10-26 挪进 `bll/knowledge/listing.py`
#: （网页版知识库同一份），这里转调；两个老名字照旧（`dict_activity` 与用例按它们取）
from bll.knowledge.listing import NO_PAGES as _NO_PAGES, NO_RULES as _NO_RULES  # noqa: E402

#: 格式页「转换规则」小窗只摆这三列（2026-10-12 用户「转换规则的小窗口里面内容太多」）；别的列在知识库「AI 规矩」页签看
_SCOPE_COLUMNS = ("哪一组", "状态", "标题")

#: 文件里的条目按来源怎么称呼（与表里「来源」那一列同一份叫法：随程序发 / 本机文件）
_FILE_SOURCE_SAID = {"shipped": "随程序发的", "local": "本机文件里的"}


def _pages_empty_fact(keyword: str, status_zh: str, *, rules: bool = False, industry: bool = False) -> str:
    """列表空着时那一句事实（`bll/knowledge/listing.empty_fact`）。"""
    from bll.knowledge.listing import empty_fact

    return empty_fact(keyword, status_zh, rules=rules, industry=industry)


def _say_state(hint, text: str, last: str) -> str:
    """把列表刷新得出的那一句状态（空着的事实 / 开库失败 / 读页出的问题）写到 `hint` 上，返回这回写的字。

    这一句只在它还成立时挂着：这回没什么要说、而那一行上还是上一回刷新写的那句，就清掉——
    否则加了一条、或把筛选条件清掉之后，表里明明有行，底下还写着「没有…」（2026-09-28 复核，
    同报价页 `_NO_ORDERS` 那条）。那一行上是别的字（动作的结果）时不碰它。
    """
    if text:
        hint.setText(text)
        return text
    if last and hint.text() == last:
        hint.setText("")
    return ""


def _file_pages_said(pages, *, unit: str = "页") -> str:
    """几条**文件里的条目**按来源数一数：「随程序发的 2 页、本机文件里的 1 页」。

    文件里的条目有两种（2026-09-28 起分两档）：随程序发的（安装目录里）与本机文件（数据盘 config 下，
    只在这一台机器上）。两种都**在应用里删不了、只能关掉**，所以「删不了 / 本来就在生效」这类结果
    要对两种都成立，并照实说是哪一种（表里「来源」那一列写什么，这里就说什么）。
    认 `Page`，也认右键菜单交来的行 dict（带 "source"）。
    """
    from bll.knowledge.model import SOURCE_ZH

    counts: dict[str, int] = {}
    for p in pages:
        src = p.get("source") if isinstance(p, dict) else getattr(p, "source", "")
        src = str(src or "")
        counts[src] = counts.get(src, 0) + 1
    order = [s for s in _FILE_SOURCE_SAID if s in counts] + \
            [s for s in counts if s not in _FILE_SOURCE_SAID]
    parts = []
    for src in order:
        head = _FILE_SOURCE_SAID.get(src) or (f"{SOURCE_ZH.get(src, src)}的" if src else "文件里的")
        parts.append(f"{head} {counts[src]} {unit}")
    return "、".join(parts)


def _narrow_combo() -> QComboBox:
    """按内容取最小宽的下拉（缺省策略会按最长一项撑开，几个并排就把页面顶宽）。"""
    combo = QComboBox()
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(4)
    return combo


def _combo_of(words: dict) -> QComboBox:
    combo = _narrow_combo()
    for key, zh in words.items():
        combo.addItem(zh, key)
    return combo


def _pick(combo: QComboBox, key) -> None:
    if hasattr(combo, "set_value"):
        combo.set_value(key)            # 规则的「版式」是一排勾选框（2026-10-21，`ui/widgets/layout_checks.py`）
        return
    for i in range(combo.count()):
        if combo.itemData(i) == key:
            combo.setCurrentIndex(i)
            return
    combo.setCurrentIndex(0)


def owner_name() -> str:
    from bll.knowledge.sources import current_owner_name

    return current_owner_name()


def who_label() -> str:
    """记在「谁交的 / 谁改的」那一格里的名字（「姓名（账号）」，单机 = 本机）。"""
    from bll.knowledge.sources import current_proposer_label

    return current_proposer_label()


class _Hit:
    """冲突列与下面那个框认的一处冲突：另一边是谁、什么种类、为什么、谁查出来的（ai / program）、体检那一条发现。"""

    __slots__ = ("other", "kind", "why", "by", "finding")

    def __init__(self, other, kind, why, by, finding) -> None:
        self.other, self.kind, self.why, self.by, self.finding = other, kind, why, by, finding


def _guard_page(guard):
    """一条程序护栏摆成冲突那一边的样子（只给冲突列与下面那个框认「另一边是谁」，不进列表、不进装配）。"""
    from bll.knowledge.model import RULE_KIND, Page

    text = guard.text if len(guard.text) <= 20 else guard.text[:20] + "…"
    page = Page(slug=guard.code, title=f"程序护栏：{text}", body=guard.text, kind=RULE_KIND, source="guard",
                status="confirmed")
    page.id = guard.code
    return page


class _AuditWorker(QThread):
    """规则体检（`bll/rules/audit.run`）：已生效的、待确认的、程序护栏一次交给模型。
    线程里只调模型、不碰任何控件；结果由 `done` 交回面板。"""

    done = Signal(object, str)          # (Audit, 这一批的指纹)

    def __init__(self, live, pending, key: str, parent=None) -> None:
        super().__init__(parent)
        self._live, self._pending, self._key = live, pending, key

    def run(self) -> None:  # noqa: D102
        from bll.rules import audit

        try:
            report = audit.run(self._live, self._pending, should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[rule-audit] 体检出错: {exc!r}", file=sys.stderr, flush=True)
            report = audit.Audit(note="体检出错了。")         # 不上屏（2026-10-15 起没跑成不说）
        self.done.emit(report, self._key)


class _MergeWorker(QThread):
    """「重复」的一对写合并稿（`bll/rules/merge.draft`，会打网）。线程里不碰控件。"""

    done = Signal(object, object, object)     # (a, b, Merged)

    def __init__(self, a, b, parent=None) -> None:
        super().__init__(parent)
        self._a, self._b = a, b

    def run(self) -> None:  # noqa: D102
        from bll.rules import merge

        try:
            got = merge.draft(self._a, self._b, should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001
            import sys

            print(f"[rule-merge] 写合并稿出错: {exc!r}", file=sys.stderr, flush=True)
            got = merge.Merged(note="合并稿没写成。")
        self.done.emit(self._a, self._b, got)


class _JudgeWorker(QThread):
    """存一条规则之前让 AI 定阶段与级别（`bll/knowledge/rule_keys.judge`，会打网）。线程里不碰控件。"""

    done = Signal(object, object)       # (要存的 Page, rule_keys.Judged)

    def __init__(self, page, fallback, parent=None) -> None:
        super().__init__(parent)
        self._page, self._fallback = page, fallback

    def run(self) -> None:  # noqa: D102
        from bll.knowledge import rule_keys

        try:
            got = rule_keys.judge(self._page.title, self._page.body, feature=self._page.feature,
                                  layout=self._page.layout, fallback=self._fallback,
                                  should_stop=self.isInterruptionRequested)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[rule-keys] 判阶段级别出错: {exc!r}", file=sys.stderr, flush=True)
            got = rule_keys.Judged(stage=self._fallback[0], priority=self._fallback[1], note="没问成模型")
        self.done.emit(self._page, got)


class _DropImportWorker(QThread):
    """拖进「公司知识」的文件逐份读全文、让 AI 写要点、存两页（`bll/knowledge/doc_digest`，会打网，2026-10-13）。
    线程里不碰控件；库连接在线程里开、用完就关（同 `upload_tasks.UploadTask`）。"""

    progress = Signal(int, int, str)    # (第几份, 共几份, 文件名)
    done = Signal(object)               # list[doc_digest.Outcome]

    def __init__(self, items, *, who: str, viewer: str, industry: bool | None = None, parent=None) -> None:
        super().__init__(parent)
        self._items, self._who, self._viewer = list(items), who, viewer
        self._industry = industry

    def run(self) -> None:  # noqa: D102
        from bll.knowledge import doc_digest
        from bll.store import db

        try:
            conn = db.connect()
        except Exception as exc:  # noqa: BLE001 - DbUnavailable 带中文原因（照说）；别的只说打不开
            why = errtext.said(exc) if isinstance(exc, OSError) and errtext.said(exc) else "打不开数据库"
            self.done.emit([doc_digest.Outcome(name="", said=f"没有导入：{why}")])
            return
        try:
            outs = doc_digest.import_all(conn, self._items, updated_by=self._who, viewer=self._viewer,
                                         progress=lambda i, n, name: self.progress.emit(i, n, name),
                                         should_stop=self.isInterruptionRequested, industry=self._industry)
        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
            import sys

            print(f"[kb-digest] 导入出错: {exc!r}", file=sys.stderr, flush=True)
            outs = [doc_digest.Outcome(name="", said="导入时出错了。")]
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - 关不上也不该把结果吞掉
                pass
        self.done.emit(outs)


class _HintLabel(QLabel):
    """列表下面那一行（做完一下的结果）：每写一次发一次 `said`，编辑小窗开着时跟着摆在窗底下（2026-10-20）。
    这一页写结果的地方几十处、都走 `setText`（`_say_state`、`_open_db`、右键菜单的 `on_result`），在这里接一次就够。"""

    said = Signal(str)

    def setText(self, text) -> None:  # noqa: N802 - Qt 的名字
        super().setText(text)
        self.said.emit(str(text or ""))


class PagesPanel(QWidget):
    """一个页签：列表 + 筛选 + 动作 + 编辑区。`rules` 决定列的是 AI 规则还是公司知识；`industry`（2026-10-26）列的是
    行业通识（国标这类参考资料，`model.is_industry`）——只摆编号、状态、来源、提议人、标题，编辑区只有标题与正文。
    知识库那两个页签的编辑区在一扇小窗里（`editor_window`，2026-10-20）；格式页「转换规则」小窗（给了 `scope`）照旧摆在面板里。"""

    #: 冲突对照窗存了一条之后（2026-10-12）：(存下的那一页，没存成是 None；那一句结果)
    rule_saved = Signal(object, str)

    #: 测试里置 False：查冲突不起线程，在刷新里当场跑（conftest 把模型钉成 mock，不会真打网）
    _conflict_threads = True

    #: 列表刷新完（格式页「转换规则」小窗跟着重算「下一次会带几条」，2026-10-05）
    refreshed = Signal()

    def __init__(self, host, *, rules: bool, scope=None, industry: bool = False) -> None:
        super().__init__()
        self._host = host
        self.rules = rules
        #: 「行业通识」页签（2026-10-26 用户：「要给国标的文档打标签，要和公司内容分开管理，这属于行业通识」）
        self.industry = bool(industry) and not rules
        #: 格式页「转换规则」小窗（2026-10-05）：给了 `assemble.Context` 就只列这一条转换会带的规则（见文件头）
        self.scope = scope if rules else None
        #: 小窗里每一行是 `assemble.RuleLine`（与 `rows` 一一对应：归哪一组、这一次带不带）
        self.lines: list = []
        #: 小窗连不上公司库：摆本机快照、只能看
        self.offline = False
        self._snapshot_synced = False
        self._noun = "AI 规则" if rules else ("行业通识" if self.industry else "公司知识")
        self._unit = "条" if rules else "页"
        #: 这一列表上一回刷新时写在底下那一行的状态（`_say_state`）
        self.state_said = ""
        self.edit_id = ""           # "" 新的 / "db:12" / "shipped:…"
        #: 编辑区摆进来的那一行（它被眼前的筛选筛掉之后，存的时候照它带 slug 与来历，`page_from_editor`）
        self._edit_row = None
        #: 「适用」换成收件核对之前那几格的值（换回来时照摆，`_on_feature_changed`）；None = 没换过
        self._before_inbox = None
        #: 编辑区摆好那一刻的各格（`_editor_key`）：小窗里没改就点保存不另存（2026-10-05 复核）；None = 新的一条
        self._shown_key = None
        self.last_export_text = ""  # 离屏用例看导出的内容（不弹文件框时）
        self.rows: list = []        # bll.knowledge.model.Page，与表格行一一对应
        #: 规则体检（2026-10-09，只在「AI 规矩」页签、看的人有「审核确认」权限时跑；`bll/rules/audit`）
        self.conflicts = None                  # bll.rules.audit.Audit | None
        self._program_conflicts: list = []     # 程序查出来的（收件规则之间重复 / 说法相反），每次刷新现算
        self._conflict_pages: dict = {}        # id → Page（已生效的 + 待确认的 + 护栏，二选一与「不算冲突」要用）
        self._conflict_key = ""                # 这一批规则的指纹（结果对不上这一批就不摆）
        self._conflict_workers: list = []      # 还在跑的线程（留着引用，关窗时等它们停）
        self._closing = False
        self._pair = None                      # 编辑区下面那个框现在摆的是哪一对 (a, b, 那一条发现)
        self._ai_note = ""                     # 冲突那一行的体检那一半（只摆查出几处，2026-10-15）
        self._dismissed: set = set()           # 公司库里判过「不算冲突」的那几对（`rules.store.dismissed_keys`）
        self._conflict_window = None           # 开着的冲突对照窗（`activity/rule_conflict_window.py`，2026-10-12）
        self._guards: list = []                # 程序护栏（`audit.guardrails`），每次刷新现取
        self._draft = None                     # 写好的合并稿 (a, b, Merged)，只对眼前那一对
        self._shipped_titles: dict = {}        # 随程序发的页 slug → 标题（右键「连随程序发的一起关」看它）
        #: 收件规则（2026-10-04）：编辑区正在摆一条（换「适用」时别动正文与那几格）；这一次刷新读到的收件清单
        self._filling = False
        self._lex = None
        self._build()

    # ---------------------------------------------------------------- 搭界面

    def _build(self) -> None:
        from bll.knowledge.model import (FEATURE_ZH, INBOX_FEATURE, KIND_ZH, KNOWLEDGE_KINDS,
                                         PRIORITY_ZH, QUOTE_FEATURE, RULE_PRIORITY_ZH, STAGE_ZH, STATUS_ZH)

        v = QVBoxLayout(self)
        v.setSpacing(8)

        # 按钮分两排：一排九颗会把这一页的最小宽度顶到 800 多，超过工作区的下限 600
        # （2026-09-24 P5 量出来的那条：这一页一宽，明言AI 栏一开三栏互压）
        bar = QHBoxLayout()
        self.keyword = QLineEdit()
        bare_placeholder(self.keyword, "搜索")
        self.keyword.returnPressed.connect(self.refresh)
        search = IconButton("search", label="检索")
        search.clicked.connect(self.refresh)
        self.status = _narrow_combo()
        self.status.addItem("全部状态", "")
        for key, zh in STATUS_ZH.items():
            self.status.addItem(zh, key)
        self.status.currentIndexChanged.connect(lambda _i: self.refresh())
        # 按「用在哪」筛（格式页「转换规则」那颗键跳过来时筛成转格式，2026-09-30）。
        # 「收件核对」（2026-10-04）只在「AI 规矩」页签：收件规则只能是规矩；选它只列收件规则（严格相等，`_feature_hit`）
        self.feature_filter = _narrow_combo()
        self.feature_filter.addItem("全部功能", "")
        from bll.knowledge.listing import feature_choices      # 哪几项摆出来：网页版同一份（2026-10-26）

        for key, zh in feature_choices(self.rules):
            self.feature_filter.addItem(zh, key)
        self.feature_filter.currentIndexChanged.connect(lambda _i: self.refresh())
        # 按归属筛（2026-10-08 用户「用户需要能单门看到属于『我自己』的规则」）：只在「AI 规矩」页签与小窗
        self.owner_filter = _narrow_combo()
        for zh, key in (("全部归属", ""), ("公司共享", "shared"), ("我自己", "mine")):
            self.owner_filter.addItem(zh, key)
        if self.scope is not None:
            # 小窗（2026-10-12）：没有「全部归属」，由上面那一对「公司共享 / 我自己」带着换，这个下拉不露面。打开时先摆
            # 「我自己」（同日用户「点开转换规则以后先显示我自己的规则」）；没登录（个人规则存不了）时摆公司共享
            self.owner_filter.setCurrentIndex(2 if owner_name() else 1)
        self.owner_filter.currentIndexChanged.connect(lambda _i: self._on_owner_filter())
        self.owner_filter.setVisible(self.rules and self.scope is None)
        # 行业通识只按问题检索，「用在哪」对它没有意义（2026-10-26）
        self.feature_filter.setVisible(not self.industry)
        new = QPushButton("新增一条" if self.rules else "新增一页")
        set_btn_role(new, "ghost")
        new.clicked.connect(self._on_new_clicked)
        # 「从文件导入」挪到这一排、挨着「新增」（2026-10-04 加「驳回选中」之后下面那排六颗键把页面顶到 640，
        # 超过工作区下限 600；导入和新增都是往表里加东西）
        # 2026-10-13 换成图标键（名字照旧「从文件导入」，悬停与读屏都是它）：10-12 字号 +2px 之后这一排最小 606px，
        # 页面再加 28px 页边就顶穿工作区下限 600（`test_knowledge_section_offscreen` 逮到的），文字键占 114px、图标键 36px
        imp = IconButton("upload", label="从文件导入")
        imp.clicked.connect(self.import_pages)
        #: 小窗（2026-10-12）：「公司共享 / 我自己」那一对摆在这一排最前面，窗在这一排末尾接上「下一次会带几条」
        self.top_bar = bar
        self.owner_tabs = None
        if self.scope is not None:
            from ui.widgets.segmented_tabs import SegmentedTabs

            self.owner_tabs = SegmentedTabs([("shared", "公司共享"), ("mine", "我自己")])
            self.owner_tabs.set_current(self._owner_tab())
            self.owner_tabs.picked.connect(self._on_owner_tab)
            bar.addWidget(self.owner_tabs)
        for w in (self.keyword, search, self.status, self.feature_filter, new, imp):
            bar.addWidget(w)
        bar.addStretch()
        v.addLayout(bar)

        # 包在一个控件里：小窗里整排藏起来时连这一排的间距也不占
        self.acts_box = QWidget()
        acts = QHBoxLayout(self.acts_box)
        acts.setContentsMargins(0, 0, 0, 0)
        confirm = QPushButton("确认选中")
        set_btn_role(confirm, "primary")
        confirm.clicked.connect(self.confirm_selected)
        # 驳回待确认的提议（2026-10-04 用户拍板：有「审核确认」就能驳回，只限待确认的）；只在「AI 规矩」页签
        reject = None
        if self.rules:
            reject = QPushButton("驳回选中")
            set_btn_role(reject, "ghost")
            reject.clicked.connect(self.reject_selected)
        hide = QPushButton("关掉选中")
        set_btn_role(hide, "ghost")
        hide.clicked.connect(lambda: self.hide_selected())
        delete = QPushButton("删除选中")
        set_btn_role(delete, "fail")
        delete.clicked.connect(self.delete_selected)
        export = QPushButton("导出给别人")
        set_btn_role(export, "ghost")
        export.clicked.connect(self.export_pages)
        # 按权限开关（sync_caps）。自己的个人页 bll 那道闸不拦，右键删除照样走得通
        self.confirm_btn, self.hide_btn, self.delete_btn, self.import_btn = confirm, hide, delete, imp
        self.reject_btn = reject
        for w in (confirm, reject, hide, delete, export):
            if w is not None:
                acts.addWidget(w)
        acts.addStretch()
        v.addWidget(self.acts_box)
        self.new_btn = new
        if self.scope is not None:
            # 格式页「转换规则」小窗：用在哪由那一条转换定死了（2026-10-05）。2026-10-12 用户「转换规则的小窗口里面内容
            # 太多……确认选中、驳回选中、关掉选中、删除选中全在专门的ai规矩界面搞，这里不用」：检索、状态筛子、导入导出、
            # 确认 / 驳回 / 关掉 / 删除这一排都不摆，只留「公司共享 / 我自己」与给自己新加一条
            for w in (self.keyword, search, self.status, self.feature_filter, imp, export):
                w.setVisible(False)
            self.acts_box.setVisible(False)

        # 「AI 查冲突」那一行状态（查着 / 查出几处 / 没查成）；只有「AI 规矩」页签用得上
        self.conflict_note = QLabel("")
        self.conflict_note.setObjectName("dictRuleConflictNote")
        self.conflict_note.setProperty("class", "infoText")
        self.conflict_note.setWordWrap(True)
        self.conflict_note.setVisible(False)
        # 归属筛子与「AI 查冲突」那一行摆一排：塞进上面两排任何一排，这一页最小宽度都会顶过工作区下限 600
        note_row = QHBoxLayout()
        if self.rules:
            # 不跟着撑满：「AI 查冲突」那一行没字（藏着）时，下拉会把整排占了
            self.owner_filter.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            note_row.addWidget(self.owner_filter)
        note_row.addWidget(self.conflict_note, 1)
        if self.rules:
            note_row.addStretch()
        v.addLayout(note_row)

        # 「提议人」= 谁交的 / 谁最后改的（2026-09-30：审核的人要分得清哪条是谁写的）；
        # 「冲突」= AI 按意思查出来的（只在「AI 规矩」页签）
        from bll.knowledge.listing import columns

        heads = (["哪一组"] if self.scope is not None else []) + columns(self.rules, industry=self.industry)
        self.table = QTableWidget(0, len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        if self.scope is not None:
            # 小窗只摆三列：哪一组、状态、标题（2026-10-12；标题挪到最后、撑满。只挪显示的位置，逻辑列号不动、
            # 填格子的代码一行不改）。编号、适用、版式、阶段、级别、冲突、来源、提议人在知识库「AI 规矩」页签看
            head = self.table.horizontalHeader()
            head.moveSection(head.visualIndex(heads.index("状态")), 1)
            head.moveSection(head.visualIndex(heads.index("标题")), len(heads) - 1)
            for c, name in enumerate(heads):
                self.table.setColumnHidden(c, name not in _SCOPE_COLUMNS)
        self.table.itemSelectionChanged.connect(self.show_selected)
        if self.scope is None:
            # 编辑小窗（2026-10-20）：人点一行（左键、没按 Ctrl / Shift）、在一行上按回车或双击才开（`_open_editor`）；
            # 程序自己选中一行（刷新、导入完）只把编辑区填好、不开
            self.table.clicked.connect(self._on_row_clicked)
            self.table.activated.connect(lambda _ix: self._open_editor())
        mark_table(self.table)
        menu = install_row_menu(
            self.table, kind="knowledge_page", label="规则" if self.rules else "知识页",
            row_getter=self.row_dict,
            on_delete=self.menu_delete if self.scope is None else None,
            on_result=lambda t: self.hint.setText(t),
            extra=self._menu_extra if self.scope is None else None)
        menu.ask_ai.connect(self._host.ask_ai)
        self._row_menu = menu
        # 小窗：多出来的高度多分给规则列表（2 : 1，正文那一栏至少 6 行由 `_fit_scope_heights` 管）
        v.addWidget(self.table, stretch=2 if self.scope is not None else 1)

        # 编辑区：选中一行就摆进来改；「新增」清空它
        edit = QFrame()
        e = QVBoxLayout(edit)
        e.setContentsMargins(0, 0, 0, 0)
        e.setSpacing(6)
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("标题"))
        # 旁边已经摆着字段名，输入框不另写占位（2026-09-28 铁律 12）
        self.title = QLineEdit()
        row1.addWidget(self.title, 1)
        e.addLayout(row1)
        # 键分两排、下拉按内容取最小宽（同格式页那两个下拉的做法），不然这一排就要 700 多。
        # 「收件核对」不在这里放：只在「AI 规矩」页签、收件规则开关打开时由 `_sync_inbox_option` 补上（2026-10-04）
        # 「报价」（2026-10-22）只给公司知识页：规则不许标它（`model.validate_keys`），「AI 规矩」页签不摆这一项
        self.feature = _combo_of({k: v for k, v in FEATURE_ZH.items()
                                  if k != INBOX_FEATURE and not (self.rules and k == QUOTE_FEATURE)})
        # 「版式」可以勾几种（2026-10-21 用户：「把规则适用的范围改成可勾选制，而非武断的适用于全部或者适用于其一」）。
        # 公司知识页同样是勾选框（2026-10-21 复核）：AI 与导入写进来的几种接成一串的版式，下拉摆不出来，人一存就悄悄变成都适用。
        # 名字照旧叫 layout_combo：取值、摆值、清空、收件规则锁住都按下拉的写法调它（`LayoutChecks` 认那几个名字）
        from ui.widgets.layout_checks import LayoutChecks

        self.layout_combo = LayoutChecks()
        self.stage = _combo_of(STAGE_ZH)
        self.kind = _combo_of({k: KIND_ZH[k] for k in KNOWLEDGE_KINDS})
        self.priority = _narrow_combo()
        for n, zh in (RULE_PRIORITY_ZH if self.rules else PRIORITY_ZH).items():
            self.priority.addItem(zh, n)
        self.priority.setCurrentIndex(1)
        self.owner = _narrow_combo()
        self.owner.addItem("公司共享", "")
        # 规则（2026-10-08）：阶段与级别 AI 定（`rule_keys`），客户与命中词弃用——这四格不摆，控件留着装着值
        # （改已有的一条时没让 AI 重判就照原值存）
        if self.rules:
            # 「版式」那一排勾选框单独一行（`layout_row`，下面）：格式页小窗里不摆「适用」「归属」，版式照样要勾
            groups = ((("适用", self.feature), ("归属", self.owner)),)
        else:
            groups = ((("适用", self.feature), ("阶段", self.stage)),
                      (("类型", self.kind), ("级别", self.priority), ("归属", self.owner)))
        self.keys_box = QWidget()
        keys = QVBoxLayout(self.keys_box)
        keys.setContentsMargins(0, 0, 0, 0)
        keys.setSpacing(6)
        for group in groups:
            row2 = QHBoxLayout()
            for lab, combo in group:
                row2.addWidget(QLabel(lab))
                row2.addWidget(combo)
            row2.addStretch()
            keys.addLayout(row2)
        e.addWidget(self.keys_box)
        # 小窗（2026-10-12）：适用、归属不摆——给自己新加的一条就是转格式的、归我自己（`_scope_defaults` /
        # `_default_owner`）；控件留着装着值，改自己已有的一条时照原值存
        # 行业通识（2026-10-26）：适用 / 阶段 / 类型 / 级别 / 归属都由 `model.tag_industry` 定死，不摆
        self.keys_box.setVisible(self.scope is None and not self.industry)
        #: 「版式」那一排勾选框（2026-10-21）单独一行：知识库两个页签与格式页小窗都摆（小窗里缺省勾的是这一条转换的那一种）
        self.layout_row = QWidget()
        lr = QHBoxLayout(self.layout_row)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.addWidget(QLabel("版式"))
        lr.addWidget(self.layout_combo, 1)
        e.addWidget(self.layout_row)
        self.layout_row.setVisible(not self.industry)
        self.customer = QLineEdit()
        # 打几个字下面就列出名字里带着这几个字的客户（2026-10-26 用户：「假如要把文件绑定客户，需要有写入部分名称后
        # 直接下面出现一列相关客户名字可选」）。同眼睛新建订单文件夹那一格：名册是 `customer_overview.customer_choices`，
        # 按包含、不分大小写比；名册在 `refresh` 那一趟已经开着的连接上顺手读（不另开库），只给公司知识那一页
        self._customer_names = QStringListModel([], self)
        completer = QCompleter(self._customer_names, self.customer)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.customer.setCompleter(completer)
        self.terms = QLineEdit()
        if not self.rules and not self.industry:
            row3 = QHBoxLayout()
            row3.addWidget(QLabel("客户"))
            row3.addWidget(self.customer, 1)
            row3.addWidget(QLabel("命中词"))
            row3.addWidget(self.terms, 1)
            e.addLayout(row3)
        elif self.industry:
            for w in (self.customer, self.terms):
                w.setParent(edit)
                w.setVisible(False)
        else:
            for w in (self.stage, self.priority, self.customer, self.terms):
                w.setParent(edit)
                w.setVisible(False)
        self.body = QPlainTextEdit()
        bare_placeholder(self.body, "正文")
        self.body.setTabChangesFocus(True)
        # 正文跟着窗长：知识库那两个页签的编辑区在编辑小窗里（2026-10-20，原先摆在列表下面、最高 140）；
        # 格式页小窗里至少摆得下 `SCOPE_BODY_LINES` 行（`_fit_scope_heights`）
        e.addWidget(self.body, 1)
        # 收件规则（2026-10-04）：正文下面一行「程序读到的：项｜处理｜客户｜条件」——程序将来照着执行的那一份（数据），
        # 读不出就点名第几行、存不进去就说原因（结果）。只在这一条是收件规则时露出来
        self.readout = QLabel("")
        self.readout.setObjectName("dictRuleReadout")
        self.readout.setProperty("class", "infoText")
        self.readout.setTextFormat(Qt.TextFormat.PlainText)
        self.readout.setWordWrap(True)
        self.readout.setVisible(False)
        e.addWidget(self.readout)
        row4 = QHBoxLayout()
        save = QPushButton("保存这一条" if self.rules else "保存这一页")
        set_btn_role(save, "primary")
        save.clicked.connect(self.save)
        self.save_btn = save
        row4.addWidget(save)
        self.editing = QLabel(self._new_label())
        self.editing.setObjectName("dictRuleEditing" if self.rules else "dictPageEditing")  # 编辑区现在是哪一条
        self.editing.setProperty("class", "infoText")
        self.editing.setWordWrap(True)
        # 小窗（2026-10-12 用户「在保存这一条右边不需要出现正在改……这些文字全不要显示」）：这一行不摆
        self.editing.setVisible(self.scope is None)
        row4.addWidget(self.editing, 1)
        if self.scope is not None:
            row4.addStretch()
        # 规则中心（2026-10-09）：这一条的每一版、回滚到生效过的那一版（要「审核确认」）
        self.history_btn = QPushButton("历史版本")
        set_btn_role(self.history_btn, "ghost")
        self.history_btn.clicked.connect(self.show_history)
        self.history_btn.setVisible(False)
        row4.addWidget(self.history_btn)
        e.addLayout(row4)
        # 等审的改法：和生效那一版的逐行对比（数据，`_workbench_text`；原话 2026-10-26 起不摆）
        self.workbench = QLabel("")
        self.workbench.setObjectName("dictRuleWorkbench")
        self.workbench.setProperty("class", "infoText")
        self.workbench.setTextFormat(Qt.TextFormat.PlainText)
        self.workbench.setWordWrap(True)
        self.workbench.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.workbench.setVisible(False)
        e.addWidget(self.workbench)
        if self.scope is not None:
            v.addWidget(edit, 1)
        # 知识库那两个页签：编辑区整块交给编辑小窗（下面 `editor_window`），列表下面只摆规则表与结果那一行

        # 二选一（2026-09-30 用户：「检测到新规则本身和已有规则冲突再提出二选一」）：选中一条有冲突的规则时摆出来
        self.conflict_box = QFrame()
        cb = QVBoxLayout(self.conflict_box)
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(6)
        self.conflict_text = QLabel("")
        self.conflict_text.setObjectName("dictRuleConflict")
        self.conflict_text.setProperty("class", "infoText")
        self.conflict_text.setWordWrap(True)
        cb.addWidget(self.conflict_text)
        pick = QHBoxLayout()
        # 键上写的是数据（规则标题 + 编号，收件规则的标题恒带「：」）：给对象名，铁律 12 那道扫描才登记得了它们
        self.keep_a_btn = QPushButton("留这一条")
        self.keep_a_btn.setObjectName("dictRuleKeepA")
        set_btn_role(self.keep_a_btn, "primary")
        self.keep_a_btn.clicked.connect(lambda: self._resolve(first=True))
        self.keep_b_btn = QPushButton("留另一条")
        self.keep_b_btn.setObjectName("dictRuleKeepB")
        set_btn_role(self.keep_b_btn, "ghost")
        self.keep_b_btn.clicked.connect(lambda: self._resolve(first=False))
        # 规则中心（2026-10-09）：判成「不算冲突」（记进公司库）、「重复」的那一对写合并稿 / 用合并稿
        self.dismiss_btn = QPushButton("不算冲突")
        self.dismiss_btn.setObjectName("dictRuleDismiss")
        set_btn_role(self.dismiss_btn, "ghost")
        self.dismiss_btn.clicked.connect(self._dismiss)
        self.merge_btn = QPushButton("写合并稿")
        self.merge_btn.setObjectName("dictRuleMerge")
        set_btn_role(self.merge_btn, "ghost")
        self.merge_btn.clicked.connect(self._draft_merge)
        self.use_merge_btn = QPushButton("用合并稿")
        self.use_merge_btn.setObjectName("dictRuleUseMerge")
        set_btn_role(self.use_merge_btn, "primary")
        self.use_merge_btn.clicked.connect(self._use_merge)
        # 对照着改（2026-10-12 用户：「左边放原文，右边放和其起冲突的规则，让用户可以对照着改」）
        self.compare_btn = QPushButton("对照着改")
        self.compare_btn.setObjectName("dictRuleCompare")
        set_btn_role(self.compare_btn, "ghost")
        self.compare_btn.clicked.connect(lambda: self.open_conflict_window())
        for w in (self.keep_a_btn, self.keep_b_btn, self.dismiss_btn, self.merge_btn, self.use_merge_btn,
                  self.compare_btn):
            pick.addWidget(w)
        pick.addStretch()
        cb.addLayout(pick)
        self.conflict_box.setVisible(False)
        if self.scope is not None:
            v.addWidget(self.conflict_box)

        # 开页空着，只写动作的结果（2026-09-28 铁律 12）
        self.hint = _HintLabel("")
        self.hint.setObjectName("dictRulesHint" if self.rules else "dictPagesHint")
        self.hint.setProperty("class", "infoText")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)

        # 收件规则（2026-10-04）：「适用」换成收件核对时锁几格、正文空着摆六行骨架；正文改着时下面那一行跟着重读
        # （停 0.2 秒再读：不每敲一个字就把收件清单读一遍）
        self._inbox_locked = (self.layout_combo, self.stage, self.customer, self.terms, self.owner, self.priority)
        self._readout_timer = QTimer(self)
        self._readout_timer.setSingleShot(True)
        self._readout_timer.setInterval(200)
        self._readout_timer.timeout.connect(self._sync_readout)
        self.feature.currentIndexChanged.connect(self._on_feature_changed)
        self.body.textChanged.connect(self._readout_timer.start)
        #: 编辑小窗（2026-10-20，`activity/page_editor_window.py`）：编辑区与二选一那个框在里面；格式页小窗里是 None
        self.editor_window = None
        if self.scope is None:
            from activity.page_editor_window import PageEditorWindow

            self.editor_window = PageEditorWindow(self, edit, self.conflict_box, save_row=row4)
        self._sync_inbox_option()
        self._scope_defaults()
        self._fit_scope_heights()
        self._sync_scope_editor()

    def _new_label(self) -> str:
        return "新的一条" if self.rules else "新的一页"

    # ---------------------------------------------------------------- 权限

    def sync_caps(self) -> None:
        """按这个人的维护权限开关按钮（判据在 `bll/auth/caps.py`）。灰着不写原因（铁律 12）。"""
        try:
            from bll.auth import caps

            review = caps.has(caps.KB_REVIEW)
            edit = caps.has(caps.RULES_EDIT if self.rules else caps.KB_EDIT)
        except Exception:  # noqa: BLE001 - 判不出来就当没有（往紧的方向错）
            review = edit = False
        self.confirm_btn.setEnabled(review)
        if self.reject_btn is not None:                    # 驳回待确认的提议也是审核
            self.reject_btn.setEnabled(review)
        for btn in (self.hide_btn, self.delete_btn):
            btn.setEnabled(edit)
        # 「AI 规矩」页签的「从文件导入」人人可点（2026-10-04 用户问「没法确认另外一台机子上是否有冲突的规则」）。
        # 当初的理由是旧转换规则导入先预检、交上去的都是待确认的提议；那一支 2026-10-05 随迁移删了（D14），
        # 按键照旧人人可点，现在的理由是：导进「我自己」那一栏不用权限（store._denied 不拦自己的个人页），
        # 往公司共享里导的权限闸在 bll（store.import_pages），没权限照实说一页没导。「公司知识」页签照旧按权限
        self.import_btn.setEnabled(True if self.rules else edit)
        for btn in (self.keep_a_btn, self.keep_b_btn, self.dismiss_btn, self.merge_btn,
                    self.use_merge_btn):           # 二选一、不算冲突、合并都是审核
            btn.setEnabled(review)
        if self.scope is not None:
            # 格式页小窗：「我自己」那一栏新加的归自己（不用审核、存了就生效，2026-10-12）；「公司共享」那一栏也能新加一条
            # （2026-10-15 用户「转换规则的小弹窗里面需要可以新增公司共享规则」）、也能改已有的一条（2026-10-17），有「审核确认」
            # 的存了就生效、没有的存成待确认（`_confirm_after_save`）。个人规则要登录了才存得了，公司共享的不要
            # （单机模式没有登录这回事）。连不上公司库时摆的是本机快照，什么都改不了（2026-10-05）
            mine = self._owner_tab() == "mine"
            for btn in (self.new_btn, self.save_btn):
                btn.setEnabled(not self.offline and (bool(owner_name()) or not mine))
            self._sync_scope_editor()
            if self.offline:
                for btn in (self.confirm_btn, self.reject_btn, self.hide_btn, self.delete_btn,
                            self.keep_a_btn, self.keep_b_btn, self.dismiss_btn, self.merge_btn,
                            self.use_merge_btn):
                    if btn is not None:
                        btn.setEnabled(False)

    def _can_edit(self) -> bool:
        try:
            from bll.auth import caps

            return caps.has(caps.RULES_EDIT if self.rules else caps.KB_EDIT)
        except Exception:  # noqa: BLE001
            return False

    # ---------------------------------------------------------------- 写入口与编号（2026-10-09 规则中心）

    @property
    def _store(self):
        """「AI 规矩」读写规则中心（`bll/rules/store`），「公司知识」照旧读写 `knowledge_pages`。同名函数，用法一样。"""
        if self.rules:
            from bll.rules import store
        else:
            from bll.knowledge import store
        return store

    def _key(self, page):
        """交给写入口的编号：规则认每一行自己的编号（`rule:N` / `ver:N`），公司知识认数字编号。文件里的条目是 None。"""
        if page.db_id is None:
            return None
        return page.id if self.rules else page.db_id

    # ---------------------------------------------------------------- 列表

    def row_dict(self, i: int):
        if not (0 <= i < len(self.rows)):
            return None
        p = self.rows[i]
        return {"id": self._key(p), "title": p.title, "source": p.source, "page_id": p.id,
                "slug": p.slug, "status": p.status, "owner": p.owner}

    def _shipped_edit(self, row: dict) -> bool:
        """右键交来的这一行是不是随程序发的某一条的改法、关它会牵动随包那一条（判据同 store 的关掉那道闸）：
        落在随包那个 slug 上的（待确认 / 已确认），或者已确认的 S-数字（2026-10-04 复核：原先按 slug 精确比，
        二选一留下的 S-数字 那两项不给）。待确认的 S-数字 关掉碰不到随包那一条，不给。"""
        # 规则中心（2026-10-09）：一条规则一个身份，随包那一条在这家公司的改法 slug 就是随包那一条的 slug，
        # 不再有 S-数字（原先按 `versions.shipped_root` 认的那一种）
        slug, status = str(row.get("slug") or ""), row.get("status")
        if row.get("id") is None or status not in ("pending", "confirmed"):
            return False
        return slug in self._shipped_titles

    def _menu_extra(self, menu, rows: list) -> None:
        """右键：选中的里面有库里的、随程序发的某一页的改法，摆「关掉」的两种做法（2026-10-04）。
        「关掉选中」那颗键走缺省的「退回随程序发的」；要连随包那一页一起关，从这里点。
        **「AI 规矩」那一页不摆**（2026-10-12）：随程序发的规则成了程序规则、关不掉，关掉一条改法就是改用程序里那一条，
        「关掉选中」做的正是这件事。"""
        if self.rules:
            return
        self._section_menu(menu, rows)
        mine = [r for r in rows if self._shipped_edit(r)]
        if not mine:
            return
        can = self._can_edit()
        menu.addSeparator()
        if any(r.get("status") == "confirmed" for r in mine):
            act = menu.addAction("退回随程序发的", lambda: self.hide_selected())
            act.setEnabled(can)
        act = menu.addAction("连随程序发的一起关", lambda: self.hide_selected(with_shipped=True))
        act.setEnabled(can)

    def _section_menu(self, menu, rows: list) -> None:
        """右键：公司知识里的参考资料「放进行业通识」，行业通识里的「放回公司知识」（2026-10-26）。只给库里的、公司共享的
        参考资料（别的类型挪过去就成了只按问题检索、再也不整页带，那是另一件事）。"""
        from bll.knowledge.model import REFERENCE

        ids = {r.get("id") for r in rows if r.get("id") is not None}
        pick = [p.db_id for p in self.rows if p.db_id in ids and p.kind == REFERENCE and not p.owner]
        if not pick:
            return
        menu.addSeparator()
        act = menu.addAction("放回公司知识" if self.industry else "放进行业通识",
                             lambda: self.move_section(pick))
        act.setEnabled(self._can_edit())

    def move_section(self, ids: list[int]) -> str:
        """把这几页挪到另一拨（`store.set_industry`）。返回中文一句话，也写在这一页下面。"""
        from bll.knowledge import store

        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            said = [store.set_industry(conn, list(ids), not self.industry, updated_by=who_label()),
                    self._snapshot_said(conn)]
        finally:
            conn.close()
        self.refresh()
        text = " ".join(x for x in said if x)
        self.hint.setText(text)
        return text

    def _mine(self, page) -> bool:
        """这一条属于这个页签吗（`bll/knowledge/listing.belongs`）。"""
        from bll.knowledge.listing import belongs

        return belongs(page, self.rules, industry=self.industry)

    @staticmethod
    def _feature_hit(page, feature: str) -> bool:
        """按「用在哪」筛（`bll/knowledge/listing.feature_hit`）。"""
        from bll.knowledge.listing import feature_hit

        return feature_hit(page, feature)

    def refresh(self) -> None:
        self.sync_caps()
        store = self._store
        from bll.knowledge.model import (FEATURE_ZH, KIND_ZH, SOURCE_ZH, STAGE_ZH, STATUS_ZH,
                                         is_hard_rule, is_inbox_rule, layout_zh, priority_zh)
        from bll.knowledge.sources import load_shipped

        keyword = self.keyword.text().strip()
        status = str(self.status.currentData() or "")
        feature = str(self.feature_filter.currentData() or "")
        owner = owner_name()
        if self.owner.count() == 1 and owner:
            self.owner.addItem(f"我自己（{owner}）", owner)
        # 收件清单与开关每次刷新现读（铁律 4：改完即生效）
        self._lex = None
        self._sync_inbox_option()
        try:
            from bll.knowledge import versions

            self._shipped_titles = versions.shipped_titles(rules_only=False)
        except Exception:  # noqa: BLE001 - 读不出就当没有（右键少两项，别的照常）
            self._shipped_titles = {}
        shipped, problems = load_shipped()
        # 程序规则（随程序发的那几条 AI 规则，2026-10-12 用户「全部都变成硬规则，不予显示」）不摆：改不了、关不掉，
        # 照旧发给模型（`model.is_hard_rule`）。公司库里对它交过的改法是库里的一行，照旧摆
        shipped = [p for p in shipped if not is_hard_rule(p)]
        from bll.knowledge import listing

        rows = listing.filter_file_rows(shipped, rules=self.rules, status=status, feature=feature, keyword=keyword,
                                        industry=self.industry)
        why = ""
        conflict_input = None
        scope = self.scope is not None
        # 小窗（2026-10-05 复核）：「这一次带不带」要按**没筛过**的全部规则合页算（同装配），状态 / 关键词只筛显示
        # ——先筛再合，一条被筛掉的「个人关掉」就盖不住同名的公司那一条，列表上会把它当成会带
        file_rows = [p for p in shipped if self._mine(p)] if scope else rows
        db_rows, scope_said = [], ""
        conn = self._host._open_db(self.hint)                     # noqa: SLF001 - 同一页的开库口径
        # 开库失败那句（`_open_db` 刚写上）也算这回的状态：下面若还有别的要说，别把它盖掉
        db_said = self.hint.text() if conn is None else ""
        if conn is not None:
            try:
                if scope:
                    got, why = store.list_pages(conn, owner=owner, rules=self.rules, limit=5000)
                else:
                    got, why = store.list_pages(conn, owner=owner, status=status, keyword=keyword,
                                                rules=self.rules)
                if self.rules and not scope:
                    # 小窗不查冲突、不读历史版本那一份（2026-10-12：这些都在知识库「AI 规矩」页签做）
                    conflict_input = self._gather_conflicts(conn, owner)
                    self._follow, _fwhy = store.follow_slots(conn, owner)
                if self.scope is not None and not self._snapshot_synced:
                    # 小窗一打开先把本机快照刷成库里现在的样子：转格式只读快照，列出来的「已确认」才是下一次真会带的
                    scope_said = self._snapshot_said(conn)
                    self._snapshot_synced = True
                if not self.rules and not self.industry:
                    self._load_customer_names(conn)
            finally:
                conn.close()
            if feature:
                got = [p for p in got if self._feature_hit(p, feature)]
            if not self.rules:
                # 公司知识与行业通识是同一张表里的两拨（2026-10-26）：各列各的
                got = [p for p in got if self._mine(p)]
            db_rows = got
            # 库里已确认 / 已关掉的条目按 (owner, slug) 盖掉同名的文件里的——显示上也一样（装配时就是这样合的）。
            # **待确认的不盖**（2026-10-04）：它还没生效，文件里那一条一直在生效；藏掉它，审核的人就看不到
            # 自己要确认的这一条会顶掉谁
            rows = listing.merge(rows, got)
        elif scope:
            db_rows, scope_said = self._offline_rows(owner)
        if scope:
            self.offline = conn is None
            self.sync_caps()
            rows = self._scope_rows(file_rows, db_rows, status=status, keyword=keyword)
        rows = self._owner_rows(rows, owner)
        self.rows = rows
        self.table.setRowCount(len(rows))
        for i, p in enumerate(rows):
            # 收件规则（2026-10-04）：「客户」是正文里写的（「客户」那一格恒空，老版装配按它命中）；没有「级别」这回事。
            # 每一格摆什么在 `bll/knowledge/listing.row_values`（网页版同一份）
            inbox = is_inbox_rule(p)
            values = listing.row_values(p, self.rules, conflict=self._conflict_cell(p) if self.rules else "",
                                        sentence=self._inbox_sentence(p) if inbox else None, industry=self.industry)
            if self.scope is not None:
                values.insert(0, self._group_said(self.lines[i]) if i < len(self.lines) else "")
            for c, value in enumerate(values):
                self.table.setItem(i, c, QTableWidgetItem(str(value)))
        self.table.resizeColumnsToContents()
        if self.rules:
            self._start_conflict_check(conflict_input)
        said = [s for s in (db_said, why) if s]
        if problems:
            # 每一条自己点名是哪一份（本机数据盘上的那几份带「本机数据盘上的」），这里不再冠「随程序发的」
            said.append("知识文件里有几条没接进去：" + "；".join(problems))
        if scope_said and scope_said not in said:
            # 格式页小窗（2026-10-05）：本机快照那一句（只能看 / 快照没刷成）接在开库那一句后面。
            # 读库出错时快照也刷不成、两边交回的是**同一句**（表没建 / 读库没成），只说一遍（2026-10-05 复核）
            said.insert(1 if db_said else 0, scope_said)
        if not rows and not said:
            # 库没开成时 db_said 已在 said 里，走不到这儿：没读到库就不说「没有」
            if scope:
                said.append("没有我自己的规则。" if self._owner_tab() == "mine" else "没有公司共享的规则。")
            else:
                said.append(_pages_empty_fact(keyword, STATUS_ZH.get(status, status), rules=self.rules,
                                              industry=self.industry))
        self.state_said = _say_state(self.hint, " ".join(said), self.state_said)
        self.refreshed.emit()

    def _owner_rows(self, rows: list, owner: str) -> list:
        """按「归属」那个筛子筛（只在规则那边有）：公司共享 = 归属空着；我自己 = 归属是现在登录的这个人。
        小窗那份 `lines` 跟着一起筛（它与 `rows` 一一对应）。"""
        want = str(self.owner_filter.currentData() or "") if self.rules else ""
        if not want:
            return rows
        keep = [i for i, p in enumerate(rows)
                if (not p.owner if want == "shared" else bool(owner) and p.owner == owner)]
        if self.scope is not None and len(self.lines) == len(rows):
            self.lines = [self.lines[i] for i in keep]
        return [rows[i] for i in keep]

    def _on_owner_filter(self) -> None:
        """换了归属筛子：重列；编辑区是新的一条时，归属跟着筛子（选「我自己」就缺省归我自己）。"""
        self.refresh()
        if not self.edit_id:
            self._default_owner()

    def _on_owner_tab(self, key: str) -> None:
        """小窗「公司共享 / 我自己」（2026-10-12）：换那个不露面的归属筛子（`_owner_rows` 认它、它一换就重列），
        编辑区回到空的一条（公司共享那一栏是空着、只能看的）。"""
        _pick(self.owner_filter, key)
        self.new_page()

    def _owner_tab(self) -> str:
        """归属筛子现在是哪一栏：「」全部（只在知识库那一页）/ shared / mine。"""
        return str(self.owner_filter.currentData() or "") if self.rules else ""

    def _scope_editable(self) -> bool:
        """小窗里编辑区现在能不能改、能不能存（2026-10-12）：连得上公司库，并且
        - 「我自己」那一栏：登录了，摆着的是新的一条或自己的一条；
        - 「公司共享」那一栏：摆着的是新的一条（2026-10-15 用户「需要可以新增公司共享规则」）或公司共享的一条
          （2026-10-17 用户「盘查一下整理页面不能修改选中的转换规则的问题」：原先已有的只能看）。改公司共享的一条是交一份
          改法，有「审核确认」的存了就生效、没有的存成待确认（同新加那条，`_confirm_after_save`）；确认、驳回、关掉、删除
          照旧在知识库「AI 规矩」页签做。不要登录（单机模式没有登录这回事）。
        两栏里程序执行的规则都只能看：标题与正文由程序按参数写，改了存的时候也会被程序写回去。
        知识库那一页恒为真（不管）。"""
        if self.scope is None:
            return True
        if self.offline:
            return False
        mine = self._owner_tab() == "mine"
        me = owner_name()
        if mine and not me:
            return False
        if not self.edit_id:
            return True
        row = self._edit_row
        if row is None or (row.extra or {}).get("enforce") == "program":
            return False
        return row.owner == me if mine else not row.owner

    def _sync_scope_editor(self) -> None:
        """小窗：编辑区读写跟着 `_scope_editable`；保存键只在能存的时候摆出来。"""
        if self.scope is None:
            return
        editable = self._scope_editable()
        self.title.setReadOnly(not editable)
        self.body.setReadOnly(not editable)
        self.save_btn.setVisible(editable)
        self.layout_combo.setEnabled(editable)         # 只能看的那几条，版式也只能看

    #: 小窗一眼至少看得到几条规则、正文至少摆得下几行（2026-10-12 用户「起码要一次能浏览六行规则和六行规则标题」）
    SCOPE_ROWS = 6
    SCOPE_BODY_LINES = 6

    def _fit_scope_heights(self) -> None:
        """小窗：表格至少摆得下 `SCOPE_ROWS` 行、正文至少摆得下 `SCOPE_BODY_LINES` 行。按眼前的字号现量（换字号再量一次）。"""
        if self.scope is None:
            return
        self.table.ensurePolished()
        head = self.table.horizontalHeader()
        row_h = self.table.verticalHeader().defaultSectionSize()
        self.table.setMinimumHeight(head.sizeHint().height() + row_h * self.SCOPE_ROWS + self.table.frameWidth() * 2 + 2)
        self.body.ensurePolished()
        from bll.widgets.theme import T

        doc = int(round(self.body.document().documentMargin() * 2))
        # 输入框的上下内边距与边框（base.qss：padding 4px、border 1px）
        self.body.setMinimumHeight(self.body.fontMetrics().lineSpacing() * self.SCOPE_BODY_LINES + doc
                                   + self.body.frameWidth() * 2 + T.px(10) + 2)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        super().changeEvent(event)
        from PySide6.QtCore import QEvent

        if self.scope is not None and event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit_scope_heights()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        super().showEvent(event)
        self._fit_scope_heights()

    def _default_owner(self) -> None:
        mine = str(self.owner_filter.currentData() or "") == "mine" and self.rules
        _pick(self.owner, owner_name() if mine and owner_name() else "")

    # ---------------------------------------------------------------- 格式页「转换规则」小窗（2026-10-05）

    def _scope_layout(self) -> str:
        """小窗里新加一条时「版式」缺省填哪一个：这一条转换的版式（同族的归一，合同不附明细也是合同）；没有就都适用。"""
        from bll.knowledge.model import LAYOUT_ALIAS, LAYOUTS

        want = LAYOUT_ALIAS.get(self.scope.layout, self.scope.layout) if self.scope is not None else ""
        return want if want in LAYOUTS else "any"

    def _scope_defaults(self) -> None:
        """小窗里编辑区的缺省：适用 = 转格式、版式 = 这一条转换的版式。知识库那一页不动。"""
        if self.scope is None:
            return
        _pick(self.feature, self.scope.feature)
        _pick(self.layout_combo, self._scope_layout())

    def _offline_rows(self, owner: str) -> tuple[list, str]:
        """连不上公司库时小窗摆什么：本机快照里的规则（转格式读的就是这一份；状态 / 关键词由 `_scope_rows` 筛显示）。
        返回 (行, 那一句事实)。"""
        from bll.knowledge import snapshot

        pages, taken = snapshot.read()
        rows = [p for p in pages if self._mine(p) and p.owner in ("", owner)]
        if taken:
            return rows, f"摆的是本机 {taken} 的规则副本，这里改不了。"
        return rows, "这台电脑上还没有公司库里规则的本机副本，只摆了文件里的，这里改不了。"

    def _scope_rows(self, files: list, db_rows: list, *, status: str = "", keyword: str = "") -> list:
        """小窗列哪几行。`files` / `db_rows` 是**没按状态、关键词筛过**的全部规则。

        - 生效的那几条**就用装配合页的那个函数算**（`sources.merge`：库里已确认 / 已关掉的按编号盖住文件里同名的，
          个人关掉的连同名的公司那一条也关掉），交给 `assemble.rules_for` 挑——这一次带不带与装配是同一份结果；
          2026-10-05 复核：原先这里仿着 merge 自己写了一份，「个人关掉 + 同名公司已确认」时会把公司那条标成会带；
        - 不生效、但要摆出来看的接在后面、一律不带：库里待确认的、已关掉的、被自己关掉的公司那一条。
          文件里被库行盖住 / 关掉的那一条不另摆（同知识库那一页）；
        - 按组摆（通用 → 各种单据 → 这一种版式 → 图纸 → 客户专用），同一组里照装配的顺序；最后才按状态 / 关键词筛显示。"""
        from dataclasses import replace

        from bll.knowledge.assemble import RULE_GROUPS, rules_for
        from bll.knowledge.sources import merge

        live = sorted((p for p in db_rows if p.status in ("confirmed", "hidden")), key=lambda p: p.db_id or 0)
        effective = merge(list(files), live)
        in_effect = {id(p) for p in effective}
        rest = sorted((p for p in db_rows if id(p) not in in_effect), key=lambda p: p.db_id or 0)
        lines = [line if id(line.page) in in_effect else replace(line, carried=False, hits=(), executes=False)
                 for line in rules_for(self.scope, effective + rest)]
        rank = {g: i for i, g in enumerate(RULE_GROUPS)}
        lines.sort(key=lambda line: rank.get(line.group, len(rank)))
        if status or keyword:
            lines = [line for line in lines
                     if (not status or line.page.status == status)
                     and (not keyword or keyword in (line.page.title + line.page.body + line.page.customer
                                                     + "、".join(line.page.match_terms)))]
        self.lines = lines
        return [line.page for line in lines]

    @staticmethod
    def _group_said(line) -> str:
        """「哪一组」那一格：通用 / 各种单据 / 版式名 / 图纸；客户专用的写上原文提到哪几个词才带。
        已确认、这一次却不带的（被同名的「个人关掉」那一条盖住，2026-10-05 复核）后面照实接一句——
        「状态」那一格写着已确认，不说这一句就像会带。"""
        from bll.knowledge.assemble import RULE_GROUP_ZH
        from bll.knowledge.model import layout_zh

        page = line.page
        if line.group == "program":
            # 程序执行的规则（2026-10-09）：不发给模型，「带不带」说的是这一次程序照不照它做
            said = RULE_GROUP_ZH["program"]
            if page.status == "confirmed" and not line.executes:
                said += "（被你关掉了，这一次不做）"
            return said
        if line.group == "layout":
            said = layout_zh(page.layout)
        elif line.group == "customer":
            terms = [t for t in (page.customer, *page.match_terms) if str(t).strip()]
            return f"客户专用（原文提到「{'、'.join(terms)}」时才带）"
        else:
            said = RULE_GROUP_ZH.get(line.group, line.group)
        if page.status == "confirmed" and not line.carried:
            said += "（被你关掉了，这一次不带）"
        return said

    def _confirm_after_save(self, conn, page, said: str, *, force: bool = False, edit_id: str = "") -> str:
        """小窗里有「审核确认」的人存一条就当场确认（2026-10-05 用户拍板）：存还是那一条路（一律待确认），
        存成了交给 `store.confirm_now`——版本那道闸、收件规则那道闸照拦，拦下来就留在待确认、把那一句接上。
        没有这项权限的不确认，存的那一句本来就写着「待确认」。知识库那一页不走这里，
        **除了冲突对照窗**（`force`，2026-10-12 用户拍板「有审核权限就存即生效」）。"""
        if (self.scope is None and not force) or not self._can_review() or page.status == "confirmed":
            return said
        edit_id = edit_id or self.edit_id
        store = self._store
        if self.rules:
            # 规则中心：存成了的那一版的编号（`ver:N`；自己的个人规则直接生效时是 `rule:N`，那就不用再确认）
            target = page.id if str(page.id or "").startswith("ver:") else None
        else:
            target = page.db_id
            if target is None and edit_id.startswith("db:"):
                target = int(edit_id[3:])
        if target is None:
            return said
        done, told = store.confirm_now(conn, target, updated_by=who_label())
        if done:
            # 替下了别人交的那一份等审的改法：当场确认之后照样说出来（`rules_store.REPLACED_HEAD`）
            head = getattr(store, "REPLACED_HEAD", "")
            at = said.find(head) if head else -1
            replaced = said[at:] if at >= 0 else ""             # 那半句总在 `propose` 那一句的最后
            return " ".join(s for s in (f"已存好「{page.title}」（编号 {page.db_id if self.rules else target}）。{told}",
                                        replaced) if s)
        return f"{said} {told}".strip()

    def set_feature_filter(self, feature: str) -> None:
        """按「用在哪」筛（不重复刷新：换选项本身就会触发 refresh）。"""
        _pick(self.feature_filter, feature or "")

    def select_page(self, page_id, *, open_editor: bool = False) -> bool:
        """选中库里编号为 `page_id` 的那一条（收件箱「看规则」跳过来时用，2026-10-04）。选中了回 True；
        这一条不在现在的列表里（筛掉了、已经不在了）回 False。`open_editor`：顺手把编辑小窗打开（人点名要看这一条，
        2026-10-20）；导入完、冲突对照窗存完那几处程序自己选中的不开。"""
        try:
            want = int(page_id)
        except (TypeError, ValueError):
            return False
        for i, p in enumerate(self.rows):
            if p.db_id == want:
                self.table.selectRow(i)
                self.table.scrollToItem(self.table.item(i, 0))
                if open_editor:
                    self._open_editor()
                return True
        return False

    # ---------------------------------------------------------------- 收件规则（2026-10-04，只在「AI 规矩」页签）
    #
    # 一条收件规则就是规则库里 kind=rule、适用 = 收件核对的一行，正文是固定句式，程序照它判 AI收件箱里「这一项算不算缺」，
    # 不发给 AI（`bll/inbox/policy.py`）。这一页只管摆：按「收件核对」筛、表格里「客户」写正文里的、编辑区正文下面
    # 一行「程序读到的」、新增时适用选收件核对就摆六行骨架并锁住用不上的几格。按公司下发的开关关着时「适用」里没有
    # 「收件核对」这一项（拍板第 4 条），正改着的那一条是收件规则时照摆（不然这一格显示不出它真正的值）。

    @staticmethod
    def _inbox_on() -> bool:
        try:
            from bll.inbox import policy

            return policy.switch_on()
        except Exception:  # noqa: BLE001 - 判不出就当关着
            return False

    def _sync_inbox_option(self, *, keep: bool = False) -> None:
        """编辑区「适用」里摆不摆「收件核对」：「AI 规矩」页签、开关打开，或者正改着的就是收件规则（`keep`）。
        正选着它的时候不拿掉（拿掉会把这一格悄悄换成别的值）。"""
        if not self.rules:
            return
        from bll.knowledge.model import FEATURE_ZH, INBOX_FEATURE

        at = self.feature.findData(INBOX_FEATURE)
        want = keep or self._inbox_on() or (at >= 0 and self.feature.currentIndex() == at)
        if want and at < 0:
            self.feature.addItem(FEATURE_ZH[INBOX_FEATURE], INBOX_FEATURE)
        elif not want and at >= 0:
            self.feature.removeItem(at)

    def _inbox_lexicon(self):
        """这一次刷新读到的收件清单（`policy.lexicon`，几处共用；刷新时丢掉重读）。"""
        if self._lex is None:
            from bll.inbox import policy

            self._lex = policy.lexicon()
        return self._lex

    def _inbox_sentence(self, page) -> str:
        """表格最后一格：收件那一类的行摆大白话（`bll/knowledge/listing.inbox_sentence`），读不出照旧摆标题。"""
        from bll.knowledge.listing import inbox_sentence

        try:
            plex = self._inbox_lexicon()
        except Exception:  # noqa: BLE001 - 清单读不出就让它自己读
            plex = None
        return inbox_sentence(page, plex=plex)

    def _editor_inbox(self) -> bool:
        """编辑区现在的「适用」是不是收件核对。"""
        from bll.knowledge.model import INBOX_FEATURE

        return self.rules and self.feature.currentData() == INBOX_FEATURE

    def _on_feature_changed(self, _i=None) -> None:
        """「适用」换成收件核对：版式、阶段、客户、命中词、归属、级别灰掉并摆回缺省（收件规则只能是这些，命中词由程序补
        那个记号）；正文空着就摆出六行句式骨架。换走时正文还是没动过的骨架就清掉——不然存成别的规则时被当成收件规则拦下。
        编辑区正在摆选中的那一条时（`_filling`）只换灰不灰，不动值与正文。

        **换进去之前那几格的值记下、换回来时照摆**（2026-10-04 复核）：原先换进去就清空、换回来不复原——「适用」误选成
        收件核对（下拉的最后一项，滚轮滚过去就停在它上面）再换回来，一条只管某某门窗、只管合同的规则存一次就成了
        对所有客户、所有版式生效的那种，审核的人看不出改过什么。"""
        from bll.inbox import policy
        from bll.knowledge.model import QUOTE_FEATURE, QUOTE_STAGE

        inbox = self._editor_inbox()
        for w in self._inbox_locked:
            w.setEnabled(not inbox)
        if not self._filling:
            if inbox:
                if self._before_inbox is None:
                    self._before_inbox = self._locked_values()
                _pick(self.layout_combo, "any")
                _pick(self.stage, "global")
                _pick(self.owner, "")
                _pick(self.priority, 2)
                self.customer.clear()
                self.terms.clear()
                if not self.body.toPlainText().strip():
                    self.body.setPlainText(policy.skeleton())
            else:
                if self._before_inbox is not None:
                    self._put_locked_values(self._before_inbox)
                    self._before_inbox = None
                if self.body.toPlainText().strip() == policy.skeleton().strip():
                    self.body.clear()
        # 版式只在转格式里看（`assemble._layout_ok`）：「适用」是对话、核对、识图这些的，版式定在都适用、灰着
        # （2026-10-21 复核）——不然勾了合同的对话规则哪儿都带不上，一句话都不说。正在摆已有的一条时只灰不改值。
        # 排在上面那一段之后：换进收件核对之前要先记下原来勾的几种，换回来才摆得回去
        feature = self.feature.currentData()
        self.layout_combo.lock_any(feature not in ("any", "format"), keep_value=self._filling)
        if not self.rules:
            # 报价那一档（2026-10-22）：阶段钉成报价、灰着（存的时候 `model.normalize` 也钉；为什么见 `QUOTE_STAGE` 上面那段）。
            # 正在摆已有的一条时只灰不改值
            quote = feature == QUOTE_FEATURE
            if quote and not self._filling:
                _pick(self.stage, QUOTE_STAGE)
            self.stage.setEnabled(not quote)
        self._sync_readout()

    def _locked_values(self) -> tuple:
        """收件规则锁住的那几格现在的值：(版式, 阶段, 归属, 级别, 客户, 命中词)。"""
        return (self.layout_combo.currentData(), self.stage.currentData(), self.owner.currentData(),
                self.priority.currentData(), self.customer.text(), self.terms.text())

    def _put_locked_values(self, values: tuple) -> None:
        layout, stage, owner, priority, customer, terms = values
        _pick(self.layout_combo, layout)
        _pick(self.stage, stage)
        _pick(self.owner, owner)
        _pick(self.priority, priority)
        self.customer.setText(customer)
        self.terms.setText(terms)

    def inbox_readout(self, page) -> str:
        """「程序读到的：项 封胶｜不算缺｜所有客户｜加工是中空」；读不出就「程序读不出：第 3 行…」；
        读得出但存不进去的另起一行「存不进去：…」（同 store 写入口那一道 `policy.check_page`，不管开关）。"""
        from bll.inbox import custom_items, policy

        if custom_items.is_item_body(page.body):
            # 收件检查项（2026-10-14）：「程序读到的：新加 付款方式｜单选｜…」/「程序读不出：…」
            try:
                own = custom_items.item_key(page.db_id) if getattr(page, "db_id", None) is not None else ""
                obj, bad = custom_items.parse_body(page.body, custom_items.lexicon(), own_key=own)
            except Exception:  # noqa: BLE001 - 解析出错只是这一行不摆
                import logging

                logging.getLogger(__name__).exception("收件检查项那一行没读成")
                return ""
            if obj is None:
                return "程序读不出：" + "；".join(str(b).rstrip("。") for b in bad)
            # 2026-10-18 起摆大白话（`bll/inbox/plain.explain`），六行句式照旧在编辑区里
            from bll.inbox import plain

            return "程序读到的：" + (plain.explain(obj) or custom_items.readout(obj))
        try:
            from bll.inbox import plain

            lex = self._inbox_lexicon()
            rule, bad = policy.parse_body(page.body, lex=lex)
            if rule is None:
                return "程序读不出：" + "；".join(str(b).rstrip("。") for b in bad)
            lines = ["程序读到的：" + (plain.explain(rule, plex=lex) or policy.readout(rule, lex=lex))]
            more = [p for p in policy.check_page(page, lex=lex) if p not in bad]
        except Exception:  # noqa: BLE001 - 解析出错只是这一行不摆
            import logging

            logging.getLogger(__name__).exception("收件规则那一行没读成")
            return ""
        if more:
            lines.append("存不进去：" + "；".join(str(p).rstrip("。") for p in more))
        return "\n".join(lines)

    def _sync_readout(self) -> None:
        """正文下面那一行：编辑区里这一条是收件规则才摆（`model.is_inbox_rule`：适用是收件核对、或正文首行是标记）。"""
        self._readout_timer.stop()              # 当场读了：排着的那一次不用再来（也不留晚到的计时器）
        if not self.rules:
            return
        from bll.knowledge.model import is_inbox_rule

        page = self.page_from_editor()
        extra = page.extra or {}
        if extra.get("enforce") == "program":
            # 程序执行的规则（2026-10-09）：参数写成一行（数据）。标题与正文由程序按参数写，编辑区里改不了
            from bll.rules import program

            text = "程序执行：" + program.summary(str(extra.get("type_code") or ""), extra.get("params") or {})
        else:
            text = self.inbox_readout(page) if is_inbox_rule(page) else ""
        self.readout.setText(text)
        self.readout.setVisible(bool(text))

    # ---------------------------------------------------------------- AI 查冲突（只在「AI 规矩」页签）
    #
    # 2026-09-30 用户：「检测到新规则本身和已有规则冲突再提出二选一，这个检测完全要用语义去理解，
    # 不要靠标签和模块」。判断全交给模型（2026-10-09 起是规则体检 `bll/rules/audit.py`），这里只管：什么时候查、
    # 结果摆在哪、二选一点下去交给 `store.resolve_conflict`。**只有看的人有「审核确认」权限才查**
    # ——查一次要花一次强模型，没权限的人看了也点不了二选一。同一批规则查过就走本机缓存。

    def _gather_conflicts(self, conn, owner: str):
        """这一次体检要看的 (已生效的, 待确认的)（`bll/rules/audit.gather`）。取不到返回 None（维持上一回的结果不动）。
        顺手把程序查出来的那一种现算好（收件规则之间重复 / 说法相反，零模型、谁打开都算，`policy.review_conflicts`），
        读公司库里判过「不算冲突」的那几对，取一遍程序护栏。收件规则不进 AI 那一批，但在 `_conflict_pages` 里——
        冲突列认「另一条是谁」要用。"""
        try:
            from bll.knowledge.model import is_inbox_rule
            from bll.rules import audit
            from bll.rules import store as rules_store

            live, pending, _why = audit.gather(conn, owner)
            rows, _rwhy = rules_store.list_entries(conn, owner=owner, limit=5000)
            inbox = [p for p in rows if is_inbox_rule(p)]
            self._guards = audit.guardrails()
            self._dismissed, _dwhy = rules_store.dismissed_keys(conn)
        except Exception as exc:  # noqa: BLE001 - 体检出错不该让列表刷不出来
            import sys

            print(f"[rule-audit] 取体检要看的规则出错: {exc!r}", file=sys.stderr, flush=True)
            return None
        guard_pages = [_guard_page(g) for g in self._guards]
        self._conflict_pages = {p.id: p for p in live + pending + inbox + guard_pages}
        try:
            from bll.inbox import policy

            self._program_conflicts = policy.review_conflicts(
                [p for p in inbox if p.status == "pending"], [p for p in inbox if p.status == "confirmed"])
        except Exception:  # noqa: BLE001 - 程序查不出来就当没有
            self._program_conflicts = []
        return live, pending

    @staticmethod
    def _can_review() -> bool:
        try:
            from bll.auth import caps

            return caps.has(caps.KB_REVIEW)
        except Exception:  # noqa: BLE001
            return False

    def _set_note(self, text: str) -> None:
        """冲突那一行（数据）：体检查出的那一半是 `text`（「N 处说法打架。」，没有就空），前面接上收件规则之间的
        重复或说法相反（程序查的，零模型，谁打开都有）。2026-10-15 用户：界面上不说 AI 怎么干的活（铁律 12 延伸）——
        「正在让 AI 体检…」「AI 体检了 N 条规则」「AI 看出来的，需人工核实」「没能让 AI 体检」「程序查出」这些都不摆了，
        只摆查出几处。"""
        self._ai_note = text
        inbox = len(self._program_conflicts)
        head = f"{inbox} 处收件规则重复或说法相反。" if inbox else ""
        said = " ".join(s for s in (head, text) if s)
        self.conflict_note.setText(said)
        self.conflict_note.setVisible(bool(said) and self.scope is None)

    def _checking(self) -> bool:
        """这一批规则 AI 还在体检（线程在跑、结果还没回来）。"""
        key = self._conflict_key
        return bool(key) and self.conflicts is None and any(
            isinstance(w, _AuditWorker) and getattr(w, "_key", "") == key and w.isRunning()
            for w in self._conflict_workers)

    def _start_conflict_check(self, got) -> None:
        if got is None:
            return
        live, pending = got
        if not self._can_review():
            # 体检一次要花一次强模型，没有「审核确认」的人看了也处理不了：不跑，只摆程序查出来的那一种
            self._set_note("")
            self._refresh_conflict_view()
            return
        from bll.rules import audit

        key = audit.fingerprint(audit.ai_batch(live), audit.ai_batch(pending), self._guards, "")
        running = any(isinstance(w, _AuditWorker) and getattr(w, "_key", "") == key and w.isRunning()
                      for w in self._conflict_workers)
        if key == self._conflict_key and (self.conflicts is not None or running):
            self._set_note(self._ai_note)
            self._refresh_conflict_view()
            return
        self._conflict_key = key
        self.conflicts = None
        self._draft = None
        if self._closing:
            return
        cached = audit.cached(live, pending, guards=self._guards)
        if cached.ok:
            self.apply_conflicts(cached, key)
            return
        if not self._conflict_threads:
            self.apply_conflicts(audit.run(live, pending, guards=self._guards), key)
            return
        self._set_note("")
        # 上一批的 AI 结果不能留在冲突列上：它对的是上一批，「确认选中」照它跳过就跳错了
        self._refresh_conflict_view()
        worker = _AuditWorker(live, pending, key, parent=self)
        worker.done.connect(self.apply_conflicts)
        worker.finished.connect(lambda w=worker: self._forget_worker(w))
        self._conflict_workers.append(worker)
        worker.start()

    def _forget_worker(self, worker) -> None:
        if worker in self._conflict_workers:
            self._conflict_workers.remove(worker)
        worker.deleteLater()

    def apply_conflicts(self, report, key: str) -> None:
        """线程交回来的体检结果。不是这一批的（规则在查的时候又变了）就不摆。"""
        if key != self._conflict_key or self._closing:
            return
        self.conflicts = report
        n = len(self._open_findings()) if report.ok else 0
        self._set_note(f"{n} 处说法打架。" if n else "")
        self._refresh_conflict_view()

    def _open_findings(self) -> list:
        """体检结果里还没判过「不算冲突」的那几条。"""
        report = self.conflicts
        if report is None or not getattr(report, "ok", False):
            return []
        from bll.rules import audit

        return audit.open_findings(report, list(self._conflict_pages.values()), self._guards, self._dismissed)

    def _related(self, page_id: str) -> list:
        """跟这一条有关的冲突：程序查出来的在前（收件规则之间），AI 体检的跟在后面；同一对只摆一条（程序的优先）。"""
        out = [_Hit(c.old_id if c.new_id == page_id else c.new_id, c.kind, c.why, "program", None)
               for c in self._program_conflicts if page_id in (c.new_id, c.old_id)]
        seen = {h.other for h in out}
        for f in self._open_findings():
            if page_id in (f.a, f.b):
                other = f.b if f.a == page_id else f.a
                if other not in seen:
                    seen.add(other)
                    out.append(_Hit(other, f.kind, f.why, "ai", f))
        return out

    def _other(self, hit):
        return self._conflict_pages.get(hit.other)

    @staticmethod
    def _tag(page) -> str:
        """按钮与冲突列上区分同名两条用的：库里的写编号，文件里的写来源。"""
        from bll.knowledge.model import SOURCE_ZH

        if page.db_id is not None:
            return f"#{page.db_id}"
        return f"（{SOURCE_ZH.get(page.source, page.source)}）"

    def _conflict_cell(self, page) -> str:
        related = self._related(page.id)
        if not related:
            return ""
        h = related[0]
        other = self._other(h)
        name = other.title if other is not None else "另一条"
        num = f"#{other.db_id}" if other is not None and other.db_id is not None else ""
        pending = "（待确认）" if other is not None and other.status == "pending" else ""
        more = f" 等 {len(related)} 处" if len(related) > 1 else ""
        # 2026-10-15：不再标「（程序查出）」（同 AI 那一种不再标「AI 看出来的」，铁律 12 延伸）
        return f"{h.kind}：「{name}」{num}{pending}{more}"

    def _refresh_conflict_view(self) -> None:
        """「冲突」那一列与下面那个框跟着结果重摆（不重新读库）。"""
        col = next((i for i in range(self.table.columnCount())
                    if self.table.horizontalHeaderItem(i).text() == "冲突"), None)
        if col is not None:
            for i, p in enumerate(self.rows):
                self.table.setItem(i, col, QTableWidgetItem(self._conflict_cell(p)))
        model = self.table.selectionModel()
        sel = model.selectedRows() if model else []
        if sel and 0 <= sel[0].row() < len(self.rows):
            self._show_pair(self.rows[sel[0].row()])
        else:
            self._show_pair(None)
        if self._conflict_window is not None:
            self._conflict_window.reload()

    # ---- 冲突对照窗用的几样（2026-10-12；窗口只摆、只转交，判据与写库都在这一页） ----

    def open_conflict_window(self):
        """冲突框里点「对照着改」：开（或换成这一条）对照窗。没有选中有冲突的那一条就什么都不做。"""
        if self._pair is None:
            return None
        from activity.rule_conflict_window import RuleConflictWindow

        page = self._pair[0]
        if self._conflict_window is None:
            win = RuleConflictWindow(self, page)
            win.finished.connect(lambda _code, w=win: self._forget_conflict_window(w))
            self._conflict_window = win
        else:
            self._conflict_window.show_for(page)
        self._conflict_window.show()
        self._conflict_window.raise_()
        return self._conflict_window

    def _forget_conflict_window(self, win) -> None:
        if self._conflict_window is win:
            self._conflict_window = None
        win.deleteLater()

    def rules_matching(self, ident) -> list:
        """列表上与体检那一批里身份是 `ident` 的那几行（同一条规则生效的那一版与等审的改法都算）。"""
        from activity.rule_conflict_window import identity

        if not ident:
            return []
        seen, out = set(), []
        for p in list(self.rows) + list(self._conflict_pages.values()):
            if p.id in seen or identity(p) != tuple(ident):
                continue
            seen.add(p.id)
            out.append(p)
        return out

    def related_conflicts(self, page_id) -> list:
        """跟这一条有关的冲突（同冲突列那一份）。"""
        return self._related(page_id)

    def conflict_side(self, ref):
        """冲突的另一边（规则或护栏）。"""
        return self._conflict_pages.get(ref)

    def can_review_rules(self) -> bool:
        return self._can_review()

    def resolve_pair(self, a, b, hit, *, keep_first: bool) -> str:
        """对照窗里的「留左边 / 留右边」：同冲突框的二选一（`_resolve`）。回那一句结果。"""
        if a is None or b is None or hit is None:
            return ""
        self._pair = (a, b, hit)
        self._resolve(first=keep_first)
        return self.hint.text()

    def dismiss_hit(self, a, b, hit) -> str:
        """对照窗里的「不算冲突」：同冲突框那一颗（`_dismiss`）。回那一句结果。"""
        if a is None or b is None or hit is None or hit.finding is None:
            return ""
        self._pair = (a, b, hit)
        self._dismiss()
        return self.hint.text()

    def _show_pair(self, page) -> None:
        related = self._related(page.id) if page is not None and self.scope is None else []
        h = related[0] if related else None
        other = self._other(h) if h is not None else None
        if h is None or other is None:
            self._pair = None
            self.conflict_box.setVisible(False)
            return
        self._pair = (page, other, h)
        # 只摆冲突本身（2026-10-15：「程序查出来的：」「AI 看出来的，需人工核实：」两种署名都摘了，铁律 12 延伸）
        if h.by == "program":
            text = h.why
        else:
            text = f"「{page.title}」和「{other.title}」{h.kind}——{h.why}"
        if len(related) > 1:
            text += f"（这一条还和另外 {len(related) - 1} 条有冲突）"
        draft = self._draft
        if draft is not None and {draft[0].id, draft[1].id} != {page.id, other.id}:
            draft = None
        if draft is not None:
            merged = draft[2]
            text += (f"\n合并稿：【{merged.title}】\n{merged.body}" if merged.ok else f"\n{merged.note}")
        self.conflict_text.setText(text)

        def short(p) -> str:
            return p.title if len(p.title) <= 14 else p.title[:14] + "…"

        guard = str(other.id).startswith("guard:")
        # 带编号（2026-10-04）：两台电脑交上来的两个版本标题常常一字不差，光写标题两颗键分不清
        self.keep_a_btn.setText(f"留「{short(page)}」{self._tag(page)}")
        self.keep_b_btn.setText(f"留「{short(other)}」{self._tag(other)}")
        # 与护栏相反的那一种不给二选一（护栏不归规则库管，只能改这一条或关掉它）
        for w in (self.keep_a_btn, self.keep_b_btn):
            w.setVisible(not guard)
        self.dismiss_btn.setVisible(h.by == "ai")
        self.merge_btn.setVisible(h.by == "ai" and h.kind == "重复" and draft is None)
        self.use_merge_btn.setVisible(draft is not None and draft[2].ok)
        self.conflict_box.setVisible(True)

    def _resolve(self, *, first: bool) -> None:
        """二选一：留下点的那一条，另一条驳回（待确认的提议）或关掉（已经生效的）。

        留下的那条在这一批结果里还和别的有冲突时，只处理另一条、不确认它（`confirm_keep=False`），
        并说清为什么——原先照样确认，那几处冲突随即从页签上消失。"""
        if self._pair is None:
            return
        a, b, _h = self._pair
        keep, drop = (a, b) if first else (b, a)
        others = [x for x in self._related(keep.id) if x.other != drop.id]
        confirm_keep = not others
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        try:
            ok, said = self._store.resolve_conflict(conn, keep, drop, updated_by=who_label(),
                                                    confirm_keep=confirm_keep)
            if ok:
                note = self._snapshot_said(conn)
                said = (said + " " + note).strip()
        finally:
            conn.close()
        if not confirm_keep and keep.db_id is not None and keep.status == "pending":
            names = "、".join(f"「{o.title}」" for o in
                              (self._other(x) for x in others) if o is not None) or "别的规则"
            said += f" 「{keep.title}」还和{names}有冲突，这一次没确认。"
        self.refresh()
        self.hint.setText(said.strip())
        if ok:
            self._close_editor_for(None)

    def _fp_of(self, ref: str) -> str:
        """一边的指纹：规则按标题 + 正文，护栏按编号 + 原文（同 `audit.open_findings` 认的那两种）。"""
        from bll.rules import audit

        if str(ref).startswith("guard:"):
            guard = next((g for g in self._guards if g.code == ref), None)
            return audit.guard_fp(guard) if guard is not None else ""
        page = self._conflict_pages.get(ref)
        return audit.page_fp(page) if page is not None else ""

    def _dismiss(self) -> None:
        """「不算冲突」：记进公司库（要「审核确认」），按两边各自那一版的指纹认——任一边改过，这一对会重新冒出来。"""
        if self._pair is None or self._pair[2].finding is None:
            return
        from bll.rules import store as rules_store

        f = self._pair[2].finding
        a_fp, b_fp = self._fp_of(f.a), self._fp_of(f.b)
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        try:
            ok, said = rules_store.dismiss_pair(conn, f.a, a_fp, f.b, b_fp, f.kind, f.why, updated_by=who_label())
        finally:
            conn.close()
        if ok:
            self._dismissed.add(rules_store.pair_key(f.a, a_fp, f.b, b_fp, f.kind))
            if self.conflicts is not None and getattr(self.conflicts, "ok", False):
                self.apply_conflicts(self.conflicts, self._conflict_key)
            else:
                self._refresh_conflict_view()
        self.hint.setText(said)

    def _draft_merge(self) -> None:
        """「写合并稿」：让 AI 把「重复」的那一对合成一条（`bll/rules/merge.draft`，会打网，放线程里）。"""
        if self._pair is None or self._pair[2].finding is None or self._pair[2].kind != "重复":
            return
        a, b, _h = self._pair
        if not self._conflict_threads:
            from bll.rules import merge

            self._apply_draft(a, b, merge.draft(a, b))
            return
        self.merge_btn.setEnabled(False)
        self.hint.setText("正在写合并稿……")
        worker = _MergeWorker(a, b, parent=self)
        worker.done.connect(self._apply_draft)
        worker.finished.connect(lambda w=worker: self._forget_worker(w))
        self._conflict_workers.append(worker)
        worker.start()

    def _apply_draft(self, a, b, got) -> None:
        if self._closing:
            return
        self._draft = (a, b, got)
        self.merge_btn.setEnabled(self._can_review())
        self._refresh_conflict_view()
        self.hint.setText("合并稿写好了。" if got.ok else got.note)

    @staticmethod
    def _merge_keep(a, b) -> tuple:
        """合并稿换到哪一条上：生效的那一条优先，其次随程序发的（交它的改法），最后才是等审的。"""
        def rank(p) -> int:
            if str(p.id).startswith("rule:"):
                return 0
            if getattr(p, "source", "") in ("shipped", "local"):
                return 1
            return 2

        return (a, b) if rank(a) <= rank(b) else (b, a)

    def _use_merge(self) -> None:
        """「用合并稿」：合并稿作为留下那一条的新一版直接生效（审核的人读过、点了才换），另一条退场。"""
        if self._draft is None or not self._draft[2].ok:
            return
        from bll.rules import store as rules_store

        a, b, got = self._draft
        keep, drop = self._merge_keep(a, b)
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        try:
            ok, said = rules_store.merge_pair(conn, keep, drop, got.title, got.body, updated_by=who_label())
            if ok:
                said = (said + " " + self._snapshot_said(conn)).strip()
        finally:
            conn.close()
        self._draft = None
        self.refresh()
        self.hint.setText(said)
        if ok:
            self._close_editor_for(None)

    # ---------------------------------------------------------------- 历史版本（2026-10-09 规则中心）

    #: 离屏用例看「历史版本」那一列菜单摆了什么（不弹菜单时）
    last_history: list = []

    def _history_rule(self, p):
        """这一行的历史挂在哪一条规则上：库里的那一行就是它自己；随程序发的那一行，公司库里同一个位置上的改法退回过
        （「照随程序发的」，列表上不摆它自己的行）就是那一条——它的历史还在，能回滚回来。没有回 None。"""
        if p is None:
            return None
        if p.db_id is not None:
            return int(p.db_id)
        return getattr(self, "_follow", {}).get((p.owner or "", p.slug))

    def show_history(self) -> None:
        """「历史版本」：列出这一条的每一版；生效过、又不是现在生效的那一版能回滚（要「审核确认」）。"""
        p = self._edit_row
        rid = self._history_rule(p) if self.rules else None
        if rid is None:
            return
        from bll.rules import store as rules_store
        from bll.rules.model import DECISION_ZH

        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        try:
            versions = rules_store.versions_of(conn, rid)
            rule = rules_store.get_rule(conn, rid)
        except Exception as exc:  # noqa: BLE001
            self.hint.setText(rules_store._trouble(exc, "读不出历史版本"))  # noqa: SLF001
            return
        finally:
            conn.close()
        if not versions:
            self.hint.setText("这一条还没有历史版本。")
            return
        review = self._can_review()
        items = []
        for v in versions:
            live = rule is not None and rule.live_version_id == v.id
            state = "现在生效" if live else DECISION_ZH.get(v.decision, v.decision)
            can = review and not live and v.decision in ("confirmed", "superseded")
            items.append((v.id, f"第 {v.no} 版（{state}）：{v.title}", can))
        self.last_history = items
        if not self._host._exec_dialogs:                          # noqa: SLF001
            return
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        for vid, label, can in items:
            act = menu.addAction(label)
            act.setEnabled(can)
            act.triggered.connect(lambda _checked=False, v=vid: self.rollback_to(v))
        menu.exec(self.history_btn.mapToGlobal(self.history_btn.rect().bottomLeft()))

    def rollback_to(self, version_id: int) -> None:
        """回滚到这一条的某一版（`rules.store.rollback`，要「审核确认」）。"""
        rid = self._history_rule(self._edit_row)
        if rid is None:
            return
        from bll.rules import store as rules_store

        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        try:
            ok, said = rules_store.rollback(conn, f"rule:{rid}", int(version_id), updated_by=who_label())
            if ok:
                said = (said + " " + self._snapshot_said(conn)).strip()
        finally:
            conn.close()
        self.refresh()
        self.hint.setText(said)
        if ok:
            self._close_editor_for(None)

    def stop_workers(self) -> None:
        """关窗时：请查冲突的线程停下并等到它停（模型那头流式，收到下一片就停）。对照窗一并关掉。"""
        self._closing = True
        self._readout_timer.stop()
        if self._conflict_window is not None:
            self._conflict_window.close()
        if self.editor_window is not None:
            self.editor_window.close()
        for worker in list(self._conflict_workers):
            try:
                if worker.isRunning():
                    worker.requestInterruption()
                    worker.wait()
            except RuntimeError:
                pass          # 已经被 Qt 释放了

    def workers_running(self) -> bool:
        return any(w.isRunning() for w in self._conflict_workers)

    # ---------------------------------------------------------------- 拖进来的文件（2026-10-13，只对公司知识）

    #: 测试里置 False：拖进来的文件不起线程，当场导（conftest 把模型钉成 mock，`doc_digest` 不会打网）
    _import_threads = True

    def importing(self) -> bool:
        """拖进来的文件还在整理（壳层退出时说一句用）。"""
        return any(isinstance(w, _DropImportWorker) and w.isRunning() for w in self._conflict_workers)

    def import_dropped(self, items) -> str:
        """拖进 / 粘进「公司知识」的文件（`DictActivity` 已经问过「确认导入」）：后台逐份读全文、让 AI 写一页要点、
        全文另存一页参考资料（`bll/knowledge/doc_digest`）。返回中文一句话。"""
        items = list(items or ())
        if self.rules or self.scope is not None or self._closing or not items:
            return ""
        if self.importing():
            said = "上一批文件还在整理。"
            self.hint.setText(said)
            return said
        if not self._import_threads:
            from bll.knowledge import doc_digest

            conn = self._host._open_db(self.hint)                 # noqa: SLF001
            if conn is None:
                return self.hint.text()
            try:
                outs = doc_digest.import_all(conn, items, updated_by=who_label(), viewer=owner_name(),
                                             industry=True if self.industry else None)
            finally:
                conn.close()
            return self._import_done(outs)
        worker = _DropImportWorker(items, who=who_label(), viewer=owner_name(),
                                   industry=True if self.industry else None, parent=self)
        worker.progress.connect(self._import_progress)
        worker.done.connect(self._import_done)
        worker.finished.connect(lambda w=worker: self._forget_worker(w))
        self._conflict_workers.append(worker)
        worker.start()
        said = f"正在整理 {len(items)} 份文件……"
        self.hint.setText(said)
        return said

    def _import_progress(self, index: int, total: int, name: str) -> None:
        if self._closing:
            return
        shown = f"「{name}」" if name else "文件"
        self.hint.setText(f"正在整理{shown}（第 {index} / {total} 份）……" if total > 1 else f"正在整理{shown}……")

    def _import_done(self, outs) -> str:
        said = " ".join(str(getattr(o, "said", "") or "") for o in outs or ()).strip() or "没有导入。"
        if self._closing:
            return said
        self.refresh()
        # 选中第一份新存的那一页（有要点就是要点）：AI 写了什么，编辑区里当场看得到
        first = next((o.page_ids[0] for o in outs or () if getattr(o, "saved", 0) and o.page_ids), None)
        if first is not None:
            self.select_page(first)
        self.hint.setText(said)
        return said

    # ---------------------------------------------------------------- 编辑小窗（2026-10-20，知识库那两个页签）

    def _on_new_clicked(self) -> None:
        """「新增一条 / 新增一页」：编辑区清空，知识库那两个页签把编辑小窗打开、光标放进标题框。"""
        self.new_page()
        self._open_editor(new=True)

    def _on_row_clicked(self, _index) -> None:
        """在列表上左键点了一行：只选中了这一行、又没按 Ctrl / Shift（按着是在多选，要批量确认、删除）才开编辑小窗。"""
        from PySide6.QtWidgets import QApplication

        mods = QApplication.keyboardModifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return
        if len(self.selected()) == 1:
            self._open_editor()

    def _open_editor(self, *, new: bool = False) -> None:
        """把编辑小窗打开（开着就提到前面）。不是新的一条时摆的是选中的那一行：编辑区摆着的正是它就不重摆
        （人在窗里改了一半关掉、再点同一行，改的字还在）。格式页小窗里没有这扇窗，什么都不做。"""
        win = self.editor_window
        if win is None:
            return
        if not new:
            sel = self.selected()
            if not sel:
                return
            if sel[0].id != self.edit_id:
                self.show_selected()
        win.open_for(self._editor_title(), focus=self.title if new else None)

    def _editor_title(self) -> str:
        """编辑小窗的窗题：正在改的那一条的标题（数据）；新的一条写「新增一条 / 新增一页」（名字）。"""
        if self.edit_id and self._edit_row is not None:
            return self._edit_row.title or self._noun
        return "新增一条" if self.rules else "新增一页"

    def _retitle_editor(self) -> None:
        if self.editor_window is not None:
            self.editor_window.setWindowTitle(self._editor_title())

    def _close_editor_for(self, ids) -> None:
        """列表上那几颗键（确认 / 驳回 / 关掉 / 删除）动了编辑小窗里摆着的那一条、或者二选一 / 合并 / 回滚做成了：
        窗关掉——里面摆的已经不是库里现在的样子，接着存就是拿旧的一份去盖。`ids` 给 None = 不论是哪一条都关。"""
        win = self.editor_window
        if win is None or not win.isVisible():
            return
        if ids is None or (self.edit_id and self.edit_id in {str(i) for i in ids}):
            win.close()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt 的名字
        """换页签、离开这一页：编辑小窗跟着藏起来（它是一扇单独的窗，不会随面板一起藏）。改了一半的字照留。
        窗口最小化那种（系统发来的）不管：Windows 会把这扇窗跟主窗口一起收起来。"""
        super().hideEvent(event)
        win = getattr(self, "editor_window", None)
        if win is not None and not event.spontaneous():
            win.hide()

    # ---------------------------------------------------------------- 编辑区

    def show_selected(self) -> None:
        model = self.table.selectionModel()
        sel = model.selectedRows() if model else []
        if not sel or not (0 <= sel[0].row() < len(self.rows)):
            return
        from bll.knowledge.model import INBOX_SENTINEL, SOURCE_ZH, STATUS_ZH, is_inbox_rule

        p = self.rows[sel[0].row()]
        self.edit_id = p.id
        self._edit_row = p
        self._before_inbox = None                 # 摆的是这一条自己的值，换「适用」前记下的那几格作废
        # 程序执行的规则（2026-10-09）：标题与正文由程序按参数写，这里不许改（改了存的时候也会被程序写回去，
        # 那就成了「改了没反应」）；参数摆在正文下面那一行
        program = self.rules and (p.extra or {}).get("enforce") == "program"
        self.title.setReadOnly(program)
        self.body.setReadOnly(program)
        self.title.setText(p.title)
        inbox = is_inbox_rule(p)
        self._filling = True
        try:
            # 收件规则：开关关着时「适用」里也得摆得出「收件核对」，不然这一格显示成别的值、保存时就被强转了
            self._sync_inbox_option(keep=inbox)
            _pick(self.feature, p.feature)
            self._sync_inbox_option(keep=inbox)    # 刚才摆的若是收件规则、这一条不是：那一项收回去（开关关着时）
            _pick(self.layout_combo, p.layout)
            _pick(self.stage, p.stage)
            _pick(self.kind, p.kind)
            _pick(self.priority, int(p.priority or 2))
            _pick(self.owner, p.owner)
            self.customer.setText(p.customer)
            # 收件规则命中词里那个记号是程序补的（存的时候 store 再补回去），这一格不摆它
            self.terms.setText("、".join(t for t in p.match_terms if t != INBOX_SENTINEL))
            self.body.setPlainText(p.body)
            self._on_feature_changed()          # 灰不灰跟着这一条的「适用」（正在摆：不动值与正文）
        finally:
            self._filling = False
        self._readout_timer.stop()
        facts = [SOURCE_ZH.get(p.source, p.source), STATUS_ZH.get(p.status, p.status)]
        if p.db_id is not None and p.updated_by:
            facts.append(f"提议人 {p.updated_by}")
        text = f"正在改：{p.title}（{'，'.join(facts)}）"
        if p.source_ref:
            text += f"　来历：{p.source_ref}"
        # 原先这里接一句效果账（「这一版带了 N 次，复查 N 次里查出没守住 N 次」，2026-10-07）；2026-10-15 用户：界面上不说
        # AI 怎么干的活（铁律 12 延伸）——那一句删了，回执与公司库 `rule_usage` 照记
        self.editing.setText(text)
        # 小窗（2026-10-12）：等审改法的对比、二选一、历史版本都在知识库「AI 规矩」页签做，这里不摆
        bench = self._workbench_text(p) if self.scope is None else ""
        self.workbench.setText(bench)
        self.workbench.setVisible(bool(bench))
        self.history_btn.setVisible(self.rules and self.scope is None and self._history_rule(p) is not None)
        self._shown_key = self._editor_key()
        if self.rules and self.scope is None:
            self._show_pair(p)
        self._sync_scope_editor()
        self._retitle_editor()

    def _load_customer_names(self, conn) -> None:
        """「客户」那一格的下拉名册（数据）。读不出就留着上一次那份——下拉少几个名字不该挡住这一页刷新。"""
        from bll.store import customer_overview

        try:
            names = customer_overview.customer_choices(conn)
        except Exception:  # noqa: BLE001 - 名册只是帮人少打几个字
            import logging

            logging.getLogger(__name__).exception("客户名册没读成")
            return
        self._customer_names.setStringList(names)

    def _workbench_text(self, p) -> str:
        """选中一条等审的改法时摆的数据（2026-10-09 规则中心）：它和生效那一版的逐行对比。

        写规则的人的原话（`source_text`）**不摆**（2026-10-26 用户：「点开ai规则的某一条之后，ai的原话会把整个小窗口占满，
        其实完全不需要显示原话」——每日合同分析交的那几条，原话里带着整段依据与样本原句）。库里照存、只留档。"""
        extra = getattr(p, "extra", None) or {}
        if not self.rules or extra.get("entry") != "pending":
            return ""
        lines: list[str] = []
        if extra.get("live_version_id"):
            live = next((r for r in self.rows if r.id == f"rule:{p.db_id}"), None)
            if live is not None:
                import difflib

                diff = [d for d in difflib.ndiff(live.body.splitlines(), p.body.splitlines())
                        if d[:2] in ("- ", "+ ")]
                if live.title != p.title:
                    diff = [f"- 标题 {live.title}", f"+ 标题 {p.title}"] + diff
                if diff:
                    shown = [("删：" if d.startswith("- ") else "加：") + d[2:] for d in diff[:12]]
                    if len(diff) > 12:
                        shown.append(f"另有 {len(diff) - 12} 处")
                    lines.append("和生效那一版比：")
                    lines.extend(shown)
                else:
                    lines.append("和生效那一版比：正文一样，改的是用在哪或级别。")
        return "\n".join(lines)

    def _editor_key(self) -> tuple:
        """编辑区现在各格的值（判「有没有改过」用，小窗 2026-10-05 复核）。"""
        return (self.title.text().strip(), self.body.toPlainText(), self.feature.currentData(),
                self.layout_combo.currentData(), self.stage.currentData(), self.kind.currentData(),
                self.priority.currentData(), self.owner.currentData(), self.customer.text().strip(),
                self.terms.text().strip())

    def new_page(self) -> None:
        self.edit_id = ""
        self._edit_row = None
        self.title.setReadOnly(False)
        self.body.setReadOnly(False)
        self._before_inbox = None
        self._shown_key = None
        self.table.clearSelection()
        for box in (self.title, self.customer, self.terms):
            box.clear()
        self.body.clear()
        for combo in (self.feature, self.layout_combo, self.stage, self.kind, self.owner):
            combo.setCurrentIndex(0)
        self.priority.setCurrentIndex(1)
        self._scope_defaults()
        self._default_owner()
        self.editing.setText(self._new_label())
        self.workbench.setVisible(False)
        self.history_btn.setVisible(False)
        self._sync_inbox_option()                   # 刚才那一条若是收件规则、开关又关着：这一项收回去
        self._sync_readout()
        self._sync_scope_editor()
        self._show_pair(None)                       # 二选一那个框说的是上一条，新的一条不摆
        self._retitle_editor()
        self.title.setFocus()

    def page_from_editor(self):
        """编辑区 → 一页。**带上原行的单据、来历、标题路径**（2026-10-04）：原先这三格一律清空——参考资料页改一次，
        「参考资料」那个记号就没了（0.11.0 老版靠它跳过整页）；迁移来的规则改一次标题，来历就没了。
        「适用」是收件核对时，版式 / 阶段 / 客户 / 归属 / 级别固定成缺省，命中词就是程序补的那个记号。"""
        from bll.knowledge.model import INBOX_FEATURE, INBOX_SENTINEL, RULE_KIND, Page, slugify, split_terms

        title = self.title.text().strip()
        slug = ""
        row = next((p for p in self.rows if p.id == self.edit_id), None) if self.edit_id else None
        if row is None and self._edit_row is not None and self._edit_row.id == self.edit_id:
            # 编辑区摆着的那一条已经被眼前的筛选筛掉了（「已确认」筛着、存一次它退回待确认就不在列表里了）：
            # 照摆进来时的那一份带 slug 与来历——原先找不到就按标题另起 slug、来历清空，随包改法离开 S 那个位置，
            # 版本那道闸也认不出它了（2026-10-04 复核）
            row = self._edit_row
        if self.edit_id.startswith(("shipped:", "local:")):
            slug = self.edit_id.split("/", 1)[-1]       # 同 slug 才盖得住文件里的那一条
        elif self.edit_id.startswith(("db:", "rule:", "ver:")):
            slug = row.slug if row is not None else ""
        feature = str(self.feature.currentData() or "any")
        inbox = self.rules and feature == INBOX_FEATURE
        page = Page(slug=slug or slugify(title), title=title, body=self.body.toPlainText(),
                    feature=feature,
                    layout=str(self.layout_combo.currentData() or "any"),
                    stage=str(self.stage.currentData() or "global"),
                    kind=RULE_KIND if self.rules else str(self.kind.currentData() or "doc"),
                    priority=int(self.priority.currentData() or 2),
                    owner=str(self.owner.currentData() or ""),
                    customer="" if self.rules else self.customer.text().strip(),
                    match_terms=() if self.rules else split_terms(self.terms.text()),
                    status="pending", source="db",
                    doc_kind=row.doc_kind if row is not None else "",
                    source_ref=row.source_ref if row is not None else "",
                    heading_path=row.heading_path if row is not None else "")
        if self.industry:
            # 行业通识（2026-10-26）：参考资料、单据写行业通识、公司共享（编辑区里那几格不摆）
            from bll.knowledge.model import tag_industry

            tag_industry(page)
        if self.rules and row is not None and (row.extra or {}).get("enforce") == "program":
            # 程序执行的规则（2026-10-09）：存的时候带上怎么执行与参数——不带就成了一条发给模型的规则，
            # 正文是程序写的那一句「这一条由程序执行，不发给 AI」，模型照它什么都做不了
            page.extra = {k: row.extra[k] for k in ("enforce", "type_code", "params") if k in row.extra}
        if inbox:
            page.layout, page.stage, page.customer, page.owner, page.priority = "any", "global", "", "", 2
            page.match_terms = (INBOX_SENTINEL,)
            if not title or not slug:
                # 手写的收件规则：标题空着就照句式拼（「收件：封胶不算缺（加工是中空）」），新的一条 slug 用 inbox-<项键>
                # （同收件箱小窗交上来的那种，`policy.make_page`）。正文读不出就照人写的存，store 那一道会点名
                from bll.inbox import custom_items, policy

                if custom_items.is_item_body(page.body):
                    # 手写的收件检查项（2026-10-14）：标题照句式拼（「检查项：付款方式」「停用检查项：封胶」）
                    try:
                        obj, _bad = custom_items.parse_body(page.body, custom_items.lexicon())
                    except Exception:  # noqa: BLE001
                        obj = None
                    if obj is not None:
                        page.title = title or custom_items.title_for(obj)
                        page.slug = slug or custom_items.slug_for(obj)
                    return page
                try:
                    lex = self._inbox_lexicon()
                    rule, _bad = policy.parse_body(page.body, lex=lex)
                except Exception:  # noqa: BLE001
                    rule, lex = None, None
                if rule is not None:
                    page.title = title or policy.title_for(rule, lex=lex)
                    page.slug = slug or f"inbox-{rule.item}"
        return page

    def page_from_row(self, row, title: str, body: str):
        """列表上那一行 + 改过的标题与正文 → 要交给写入口的一页（同 `page_from_editor` 的口径，只是不从编辑区读）：
        slug、适用、版式、阶段、级别、归属、来历照那一行；程序执行的规则带上怎么执行与参数；收件规则锁那几格。"""
        from bll.knowledge.model import INBOX_SENTINEL, RULE_KIND, Page, is_inbox_rule

        slug = row.slug
        if str(row.id).startswith(("shipped:", "local:")):
            slug = str(row.id).split("/", 1)[-1]       # 同 slug 才盖得住文件里的那一条
        page = Page(slug=slug, title=str(title or "").strip(), body=str(body or ""),
                    feature=row.feature, layout=row.layout, stage=row.stage, kind=RULE_KIND,
                    priority=int(row.priority or 2), owner=row.owner or "", status="pending", source="db",
                    doc_kind=row.doc_kind, source_ref=row.source_ref, heading_path=row.heading_path)
        extra = row.extra or {}
        if extra.get("enforce") == "program":
            page.extra = {k: extra[k] for k in ("enforce", "type_code", "params") if k in extra}
        if is_inbox_rule(row):
            page.layout, page.stage, page.owner, page.priority = "any", "global", "", 2
            page.match_terms = (INBOX_SENTINEL,)
        return page

    def save_rule_text(self, row, title: str, body: str) -> None:
        """冲突对照窗里改了一条、点了保存（2026-10-12 用户：「可以有一个小窗口，左边放原文，右边放和其起冲突的规则，
        让用户可以对照着改」）。与编辑区「保存」走同一条路（AI 定阶段级别 → `_store_page` 交给写入口），只是改的是 `row`
        那一条；有「审核确认」的当场确认（用户拍板「有审核权限就存即生效」），没有的照旧存成待确认。结果交给 `rule_saved`。"""
        page = self.page_from_row(row, title, body)
        target = (row.id, row)
        if (page.title, page.body.strip()) == (row.title, row.body.strip()):
            self.rule_saved.emit(None, f"「{row.title}」没有改动，没有存。")
            return
        if self._judging():
            self.rule_saved.emit(None, "上一条还在存。")
            return
        fallback, ask = self._judge_plan(page, row, editor=False)
        if not ask:
            self._store_page(page, target=target)
            return
        from bll.knowledge import rule_keys

        ready, _why = rule_keys.model_ready()
        if not ready or not self._judge_threads:
            got = rule_keys.judge(page.title, page.body, feature=page.feature, layout=page.layout, fallback=fallback)
            self._apply_judged(page, got, target)
            return
        worker = _JudgeWorker(page, fallback, parent=self)
        worker.done.connect(lambda p, g, t=target: self._apply_judged(p, g, t))
        worker.finished.connect(lambda w=worker: self._forget_worker(w))
        self._conflict_workers.append(worker)
        worker.start()

    def _snapshot_said(self, conn) -> str:
        """改完顺手刷本机快照；刷成了不说话，没刷成说一句。"""
        from bll.knowledge.sources import refresh_snapshot

        ok, said = refresh_snapshot(conn, owner_name())
        return "" if ok else said

    def save(self) -> None:
        if self.scope is not None and not self._scope_editable():
            # 小窗里改不了的（程序执行的规则、连不上公司库、没登录时「我自己」那一栏）：界面上这时根本没有保存键，
            # 代码硬调到这儿也什么都不存
            self.hint.setText("这一条在这里改不了。")
            return
        page = self.page_from_editor()
        if self.scope is not None and not self.edit_id:
            # 小窗里新加的一条：在「我自己」那一栏归我自己（不用审核、存了就生效）；在「公司共享」那一栏归公司（2026-10-15，
            # 有「审核确认」的当场确认，没有的存成待确认）
            page.owner = owner_name() if self._owner_tab() == "mine" else ""
        if self.scope is not None and self.edit_id and self._shown_key is not None \
                and self._editor_key() == self._shown_key:
            # 小窗（2026-10-05 复核）：选中一条、一格没改就点保存，原先照样另存一行同 slug 的、审核人那里还当场确认——
            # 随程序发的那一条就此被一份冻结的副本永久盖住，以后发版改了它的正文这家厂也拿不到，而且没有一句话说过
            self.hint.setText(f"「{page.title}」没有改动，没有存。")
            return
        if self._judging():
            self.hint.setText("上一条还在存。")
            return
        fallback, ask = self._judge_plan(page)
        if not ask:
            self._store_page(page)
            return
        from bll.knowledge import rule_keys

        ready, _why = rule_keys.model_ready()
        if not ready or not self._judge_threads:
            # 模型没配齐（或测试不起线程）：当场按词表收，退回原值 / 缺省（2026-10-15 起不说为什么）
            got = rule_keys.judge(page.title, page.body, feature=page.feature, layout=page.layout,
                                  fallback=fallback)
            self._apply_judged(page, got)
            return
        self.save_btn.setEnabled(False)
        # 存之前先问一次模型（几秒），这一格没有转圈：写一句不提 AI 的进度，免得像点了没反应（2026-10-15）
        self.hint.setText("正在存……")
        worker = _JudgeWorker(page, fallback, parent=self)
        worker.done.connect(self._apply_judged)
        worker.finished.connect(lambda w=worker: self._forget_worker(w))
        worker.finished.connect(lambda: self.save_btn.setEnabled(True))
        self._conflict_workers.append(worker)
        worker.start()

    #: 测试里置 False：判阶段级别不起线程，当场跑（conftest 把模型钉成 mock，`rule_keys` 不会打网）
    _judge_threads = True

    def _judging(self) -> bool:
        return any(isinstance(w, _JudgeWorker) and w.isRunning() for w in self._conflict_workers)

    def _judge_plan(self, page, row=None, *, editor: bool = True) -> tuple[tuple[str, int], bool]:
        """((退回用的阶段, 级别), 要不要问 AI)。只有规则问；收件规则不问（它的阶段级别固定）；
        改已有的一条只在标题、正文、适用、版式变了时问——没变照原值（`show_selected` 摆进隐藏那两格的就是原值）。
        `editor=False`：改的是 `row` 那一条（冲突对照窗），不看编辑区。"""
        from bll.knowledge.model import is_inbox_rule

        fallback = (str(page.stage or "global"), int(page.priority or 2))
        if not self.rules or is_inbox_rule(page):
            return fallback, False
        if editor:
            row = self._edit_row if self.edit_id else None
        if row is None:
            return ("global", 2), True
        changed = (row.title.strip(), row.body.strip(), row.feature, row.layout) != \
            (page.title.strip(), page.body.strip(), page.feature, page.layout)
        return fallback, changed

    def _apply_judged(self, page, got, target=None) -> None:
        """AI 定下来的阶段与级别写进这一页，接着存。线程里回来的也走这里。`target` 见 `_store_page`。
        定成了什么、没定成为什么，2026-10-15 起不接在结果后面（用户：界面上不说 AI 怎么干的活）——表里那两列就是数据。"""
        if self._closing:
            return
        page.stage, page.priority = got.stage, int(got.priority)
        if target is None:
            _pick(self.stage, page.stage)
            _pick(self.priority, page.priority)
        self._store_page(page, target=target)

    def _store_page(self, page, *, target=None) -> None:
        """真正写库那一段（原先的 `save` 后半）。

        `target`（2026-10-12 冲突对照窗）：`(编号, 那一行)`——改的是那一条、不是编辑区摆着的那一条；有「审核确认」的
        当场确认（`_confirm_after_save(force=True)`）；编辑区摆着的不是它就不动编辑区；存完交给 `rule_saved`。
        2026-10-15 用户「检查所有页面上的提醒文字，全删」：结果后面原先接的三样——保存时的提醒（`bll/knowledge/lint`，
        「要注意的：有 N 处可能不生效…」）、「AI 定的阶段级别」、「规则里的客户在客户资料和订单里都找不到」——都不接了。"""
        store = self._store
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            if target is not None:
                self.rule_saved.emit(None, self.hint.text())
            return
        edit_id = self.edit_id if target is None else str(target[0] or "")
        who = who_label()
        #: 小窗里存的这一条还归不归这一条转换用（「适用」「版式」改走了就不归）：不归的不当场确认（2026-10-05 复核）
        belongs = True
        try:
            if edit_id.startswith(("rule:", "ver:")) and self.rules:
                # 规则中心：交一份这一条的改法（确认之前生效的那一版不动；自己的个人规则改了直接生效）
                ok, said = store.update_page(conn, edit_id, page, updated_by=who)
            elif edit_id.startswith("db:"):
                ok, said = store.update_page(conn, int(edit_id[3:]), page, updated_by=who)
            elif edit_id.startswith(("shipped:", "local:")):
                # 改文件里的那一条：同一个位置上已经有一行库里的就不另存 -2（`store.add_file_edit`，2026-10-04 复核）
                ok, said = store.add_file_edit(conn, page, updated_by=who)
            else:
                ok, said = store.add_page(conn, page, updated_by=who)
            if ok:
                if self.scope is not None:
                    from bll.knowledge.assemble import rules_for

                    belongs = bool(rules_for(self.scope, [page]))
                if belongs:
                    said = self._confirm_after_save(conn, page, said, force=target is not None, edit_id=edit_id)
                said += " " + self._snapshot_said(conn)
        finally:
            conn.close()
        if ok:
            showing = target is None or (self.edit_id and self.edit_id == edit_id)
            self.refresh()
            if page.id and target is None:
                self.edit_id = page.id
                self._edit_row = page
                self._shown_key = self._editor_key()      # 编辑区现在摆的就是刚存下的这一条
                # 小窗：编辑区现在摆的是已有的一条了，读写与保存键照它重判（2026-10-17 起公司共享的也能接着改）
                self._sync_scope_editor()
            elif page.id and showing:
                # 冲突对照窗改的正是编辑区摆着的那一条：编辑区换成刚存下的
                self.select_page(page.db_id if page.db_id is not None else page.id)
            if not belongs:
                # 「适用」「版式」改成了这一条转换碰不到的（小窗 2026-10-05）：存是存了、列表里不摆；审核人那里也不当场确认
                # ——拍板说的是「在这扇窗里维护这一条转换的规则存即生效」，别的功能的规则照知识库那一页待确认
                said += " 这一条不归这一条转换用，列表里不摆它" + \
                    ("，也没有当场确认" if self._can_review() and page.status != "confirmed" else "") + "。"
        self.hint.setText(said.strip())
        if ok and target is None and self.editor_window is not None:
            # 编辑小窗（2026-10-20）：存成了就关，结果在列表下面那一行；没存成窗留着，原因在窗底下（跟着那一行）
            self.editor_window.close()
        if target is not None:
            self.rule_saved.emit(page if ok else None, said.strip())

    # ---------------------------------------------------------------- 动作

    def selected(self) -> list:
        model = self.table.selectionModel()
        sel = model.selectedRows() if model else []
        return [self.rows[ix.row()] for ix in sel if 0 <= ix.row() < len(self.rows)]

    def confirm_selected(self) -> None:
        """确认选中的（2026-10-04 用户拍板）：**多选时**跳过冲突列里有字的（程序查出的、AI 查出的都算）、
        这一批 AI 还在查时一条都不确认；**只选一条照确认**——那是 AI 误报的出口，程序查出来的
        「同一条规则的两个版本」由 store 那道闸拦（界面与对话同一道）。"""
        store = self._store
        pages = self.selected()
        if not pages:
            self.hint.setText(f"没有选中{self._unit_word()}。")
            return
        in_db = [p for p in pages if p.db_id is not None]
        in_files = [p for p in pages if p.db_id is None]      # 随程序发的 + 本机文件
        held: list = []
        if self.rules and len(in_db) > 1:
            if self._checking():
                self.hint.setText("这一批还在查冲突，这一次没确认。")
                return
            # 已确认的选进来只是不动（重确认一遍什么都不变），不算「有冲突没确认」
            held = [p for p in in_db if p.status != "confirmed" and self._related(p.id)]
            in_db = [p for p in in_db if p not in held]
        ids = [self._key(p) for p in in_db]
        said = []
        if ids:
            conn = self._host._open_db(self.hint)                 # noqa: SLF001
            if conn is None:
                return
            try:
                said.append(store.set_status(conn, ids, "confirmed", updated_by=who_label()))
                said.append(self._snapshot_said(conn))
            finally:
                conn.close()
        if held:
            said.append(f"{len(held)} 条有冲突没确认：" + "、".join(f"「{p.title}」" for p in held) + "。")
        if in_files:
            said.append(f"{_file_pages_said(in_files, unit=self._unit)}本来就在生效。")
        self.refresh()
        self.hint.setText(" ".join(s for s in said if s))
        if ids:
            self._close_editor_for([p.id for p in in_db])

    def reject_selected(self) -> None:
        """驳回选中的待确认提议（2026-10-04 用户拍板：有「审核确认」就能驳回，只限待确认的）。
        驳回 = 删掉这条提议（正文记进更改记录），所以先问一句，同删除那一扇。"""
        store = self._store
        pages = self.selected()
        if not pages:
            self.hint.setText(f"没有选中{self._unit_word()}。")
            return
        ids = [self._key(p) for p in pages if p.db_id is not None]
        in_files = [p for p in pages if p.db_id is None]
        if not ids:
            self.hint.setText(f"{_file_pages_said(in_files, unit=self._unit)}不是提议。")
            return
        n = sum(1 for p in pages if p.db_id is not None and p.status == "pending")
        # 窗题与确认键照这个动作写（2026-10-04 复核：原先借删除那一扇，写的是「确认删除」「删除」——
        # 只有审核权限的人点的是「驳回选中」，「删除选中」那颗键对他是灰的）
        if n and not self._host._confirm_delete(                      # noqa: SLF001
                f"驳回选中的 {n} 条提议？", title="确认驳回", confirm_text="驳回"):
            return
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        try:
            said = store.reject_pending(conn, ids, updated_by=who_label())
            note = self._snapshot_said(conn)
        finally:
            conn.close()
        if in_files:
            said += f" 另外{_file_pages_said(in_files, unit=self._unit)}不是提议。"
        self.refresh()
        self.hint.setText((said + " " + note).strip())
        self._close_editor_for([p.id for p in pages if p.db_id is not None])

    def _unit_word(self) -> str:
        return "规则" if self.rules else "页"

    def hide_selected(self, *, with_shipped: bool = False) -> None:
        """关掉选中的。库里那几条的说法由 store 定（`set_status` 的关掉那道闸）。公司知识：已确认的随包改法缺省
        「退回随程序发的」，`with_shipped=True`（右键「连随程序发的一起关」）才连随包那一页一起关。
        AI 规矩没有 `with_shipped`（2026-10-12：程序规则关不掉，关掉一条改法就是改用程序里那一条）。"""
        from bll.knowledge.model import Page

        store = self._store
        pages = self.selected()
        if not pages:
            self.hint.setText(f"没有选中{self._unit_word()}。")
            return
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return
        who = who_label()
        said = []
        try:
            ids = [self._key(p) for p in pages if p.db_id is not None]
            if ids:
                more = {} if self.rules else {"with_shipped": with_shipped}
                said.append(store.set_status(conn, ids, "hidden", updated_by=who, **more))
            for p in pages:
                if p.db_id is not None:
                    continue
                # 文件里的条目（随程序发的 / 本机文件）：另存一行同 slug 的「已关掉」公司条目盖住它
                # （原件在安装目录或数据盘上，应用里不改它）
                src_said = _FILE_SOURCE_SAID.get(p.source, "文件里的")
                mask = Page(slug=p.slug, title=p.title, body=p.body, feature=p.feature,
                            layout=p.layout, stage=p.stage, kind=p.kind, priority=p.priority,
                            customer=p.customer, match_terms=p.match_terms, owner="",
                            status="hidden", source="db", source_ref=f"关掉{src_said} {p.id}")
                ok, s = store.add_page(conn, mask, updated_by=who)
                said.append(f"已关掉「{p.title}」。" if ok else s)
            said.append(self._snapshot_said(conn))
        finally:
            conn.close()
        self.refresh()
        self.hint.setText(" ".join(s for s in said if s))
        self._close_editor_for([p.id for p in pages])

    def delete_selected(self) -> None:
        pages = self.selected()
        if not pages:
            return
        ids = [self._key(p) for p in pages if p.db_id is not None]
        in_files = [p for p in pages if p.db_id is None]      # 随程序发的 + 本机文件：删不了，只能关掉
        if not ids:
            self.hint.setText(f"{_file_pages_said(in_files, unit=self._unit)}删不了。")
            return
        noun = f" {self._noun}" if self.rules else self._noun      # 「1 条 AI 规则」「1 页公司知识」
        if not self._host._confirm_delete(                         # noqa: SLF001
                f"删除选中的 {len(ids)} {self._unit}{noun}？"):
            return
        said = self.menu_delete([{"id": i} for i in ids])
        if in_files:
            said += f" 另外{_file_pages_said(in_files, unit=self._unit)}删不了。"
        self.hint.setText(said)

    def menu_delete(self, rows: list[dict]) -> str:
        store = self._store
        # 规则认每一行自己的编号（`rule:N` 整条删 / `ver:N` 撤回等审的改法），公司知识认数字编号
        ids = [r["id"] if self.rules else int(r["id"]) for r in rows if r.get("id") is not None]
        if not ids:
            # 右键点在文件里的条目上（随程序发的 / 本机文件）：行 dict 带着 "source"，照实说是哪一种
            said = f"{_file_pages_said(rows, unit=self._unit) or '文件里的条目'}删不了。"
            self.hint.setText(said)
            return said
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            said = store.delete_pages(conn, ids, updated_by=who_label())
            note = self._snapshot_said(conn)
        finally:
            conn.close()
        # 右键一次选了库里的和文件里的：文件里那几条没删，照实说（不许让人以为全删了）
        in_files = [r for r in rows if r.get("id") is None]
        if in_files:
            said += f" 另外{_file_pages_said(in_files, unit=self._unit)}删不了。"
        self.refresh()
        self.hint.setText((said + " " + note).strip())
        # 右键交来的行带 page_id；「删除选中」那颗键交来的只有 id（规则是 rule:N / ver:N，公司知识是数字，编辑区记的是 db:N）
        gone = [r.get("page_id") or r.get("id") for r in rows if r.get("id") is not None]
        self._close_editor_for(gone + [f"db:{i}" for i in ids if isinstance(i, int)])
        return said

    def export_pages(self) -> None:
        from bll.knowledge.pagefile import EXPORT_SUFFIX, export_text

        pages = self.selected() or list(self.rows)
        if not pages:
            self.hint.setText(f"表里没有可导出的{self._unit_word()}。")
            return
        text = export_text(pages, who=owner_name() or "本机")
        if not self._host._exec_dialogs:                          # noqa: SLF001
            self.last_export_text = text
            self.hint.setText(f"（离屏）已备好 {len(pages)} {self._unit}的导出内容。")
            return
        from PySide6.QtWidgets import QFileDialog

        name = "AI规则" if self.rules else "公司知识"
        path, _f = QFileDialog.getSaveFileName(self, f"导出{self._noun}", f"{name}{EXPORT_SUFFIX}",
                                               f"{self._noun} (*{EXPORT_SUFFIX})")
        if not path:
            return
        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as exc:
            self.hint.setText(f"没写成：{errtext.said(exc)}")
            return
        self.hint.setText(f"已把 {len(pages)} {self._unit}写到 {path}。")

    def import_pages(self) -> None:
        if not self._host._exec_dialogs:                          # noqa: SLF001
            return
        from PySide6.QtWidgets import QFileDialog

        from bll.knowledge.pagefile import EXPORT_SUFFIX

        # 公司知识页签还收整份的资料文件（国标 PDF、作业指导书 Word），读成一页「参考资料」（2026-09-30）
        kinds = f"{self._noun} (*{EXPORT_SUFFIX})"
        if not self.rules:
            kinds = f"{self._noun}与资料文件 (*{EXPORT_SUFFIX} *.pdf *.docx);;" + kinds
        path, _f = QFileDialog.getOpenFileName(self, f"导入{self._noun}", "", kinds + ";;所有文件 (*)")
        if path:
            self.import_from(path)

    def import_from(self, path: str) -> str:
        """读一份 .erpfkb.md 放进公司库（待确认）。返回说给人听的一句。

        导进哪个页签就只收哪一类：在「AI 规矩」里导的，文件里的知识页不收（反过来一样），并说一句。
        公司知识页签还收 PDF / Word：整份读成一页「参考资料」（按条款切好，只按问题检索，`doc_import`）。
        旧的转换规则那一支（2026-10-04 加，先摆预检窗再交）2026-10-05 随迁移整条链删了（D14）；同日起旧规则文件
        在两个页签都只认出来、说一句、一条都不存（`pagefile.is_old_rules_file`，文件头「旧的转换规则」那段）。"""
        from bll.knowledge.pagefile import OLD_RULES_SAID, is_old_rules_file, parse_export

        store = self._store

        try:
            raw = Path(path).read_bytes()
        except OSError as exc:
            said = f"读不出这份文件：{errtext.said(exc)}"
            self.hint.setText(said)
            return said
        if not self.rules and raw[:4] in (b"%PDF", b"PK\x03\x04", b"\xd0\xcf\x11\xe0"):
            return self._import_document(path)
        text = raw.decode("utf-8-sig", errors="replace")
        if is_old_rules_file(Path(path).name, text):
            # 2026-10-05：不认的话它按知识文件读，「AI 规矩」页签还说「到『公司知识』页签导入」（那边同样不该收）
            self.hint.setText(OLD_RULES_SAID)
            return OLD_RULES_SAID
        pages, problems, origin = parse_export(text)
        owner = "" if self.industry else str(self.owner.currentData() or "")
        moved = 0
        if self.industry:
            # 导进「行业通识」页签的参考资料一律算行业通识（2026-10-26）；别的类型不收
            from bll.knowledge.model import REFERENCE, tag_industry

            for page in pages:
                if page.kind == REFERENCE:
                    tag_industry(page)
            mine = [p for p in pages if self._mine(p)]
        elif not self.rules:
            # 导进「公司知识」的：标题开头像标准编号的参考资料顺手放进行业通识，照收、说一句（同「从文件导入」认出国标封面）
            from bll.knowledge.model import auto_industry, is_industry, is_rule

            if not owner:
                for page in pages:
                    auto_industry(page)
            mine = [p for p in pages if not is_rule(p)]
            moved = sum(1 for p in mine if is_industry(p))
        else:
            mine = [p for p in pages if self._mine(p)]
        other = len(pages) - len(mine)
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            _kept, _skipped, said = store.import_pages(
                conn, mine, owner=owner, status="pending", updated_by=who_label())
        finally:
            conn.close()
        if origin:
            said = f"来历：{origin}。" + said
        if moved:
            said += f" 其中 {moved} 页是标准，放进了行业通识。"
        if other:
            # 2026-10-15：后面原先接「（到「…」页签导入）」——指路，删了（铁律 12）
            said += f" 文件里另有 {other} 条不是{self._noun}，这里没收。"
        if problems:
            said += " 有几条没进来：" + "；".join(problems)
        self.refresh()
        self.hint.setText(said)
        return said

    def _import_document(self, path: str) -> str:
        """一份 PDF / Word 资料 → 一页「参考资料」，放进公司库（待确认，同「从文件导入」的口径）。"""
        from bll.knowledge import store
        from bll.knowledge.doc_import import from_file

        from bll.knowledge.model import is_industry, tag_industry

        got = from_file(path)
        if not got.ok or got.page is None:
            self.hint.setText(got.note)
            return got.note
        if self.industry:
            tag_industry(got.page)                # 导进「行业通识」页签的一律算行业通识（2026-10-26）
        industry = is_industry(got.page)          # 公司知识页签里认出国标封面的，`doc_import` 已经打上了标签
        conn = self._host._open_db(self.hint)                     # noqa: SLF001
        if conn is None:
            return self.hint.text()
        try:
            _kept, _skipped, said = store.import_pages(
                conn, [got.page], owner="" if industry else str(self.owner.currentData() or ""), status="pending",
                updated_by=who_label())
        finally:
            conn.close()
        # `got.warnings`（没按意思并段、没按条款切这类）2026-10-15 起不接在结果后面（铁律 12 延伸：结果一句话说完就停）
        said = got.note + said
        if industry and not self.industry:
            said += " 这一份是标准，放进了行业通识。"
        self.refresh()
        self.hint.setText(said)
        return said
