# -*- coding: utf-8 -*-
"""「会话记录」页（页面 key = meetings，2026-09-25 改版 P8a 第二波）。

数据在哪
--------
销售在手机上录的现场录音、导入的通话录音、记的笔记，连同服务器转写、整理出来的纪要与复盘，
都在明言大脑手机版的服务器上（服务器路由叫 meeting）。电脑版**不另存一份**：每次进页现取，
动作（关联客户、改目的、共享、删除、勾待办、生成复盘、重新生成复盘、上传录音）都直接写回服务器，
手机上同一时刻看得到。服务器只给看**自己录的**（admin 也一样，契约 v0.10.5）；销售共享出来的
记录另走「团队共享」（见下）。

上传录音、重新生成复盘、团队共享（2026-09-27 第二轮 S7 / P8b）
--------------------------------------------------------------
- **上传录音**（标题行「上传录音」图标，或 `{"focus": "upload"}`：选文件窗排到事件循环里再弹）：选文件（过滤器第二项是
  「所有文件」，格式按文件头认、不看后缀）→ 本机预检，一次请求都不发（不在 / 0 字节 / 超过上限 /
  认不出格式，`bll/brain/upload.precheck_reason`）→ 选「当面谈话 / 电话录音」→ 后台
  `upload.import_recording`（建场 → 上传 seq 0 → 提交生成复盘）。**同一时间只传一段**（传着时那颗键
  不灰：再点只把进度连「停止」挂回眼前、不开第二段——别的动作结果盖掉那一句之后，这是找回「停止」的路）；
  状态条带「停止」；建出来的那场在列表与详情上标「上传中」，删除、播放、生成、重新生成、改关联一律
  拒（`visit_list.UPLOADING_TIP`；按了「停止」、还没收完的是 `STOPPING_TIP`）。传成了**只在人还停在「我的」列表上时**
  打开新的那一场，人走开了 / 开了别的场只说结果（人眼前那一处也说一句，见「S7 三次复核之后」），不把人拽回来。
  失败时服务器上那场空记录怎么收拾归 `bll/brain/upload.py`，
  这里把它那句话原样摆出来（删没删、留了哪一场），不另编一句。
  **退出时正在上传会被中断**——这是「写请求不打断」那条的有意例外：任务带
  `quit_note=UPLOAD_QUIT_NOTE` 与 `interrupts_on_quit=True`（按了「停止」就放下，那时它已经在作废了），
  退出确认框照实说「会中断、删掉空记录、最多等十几秒」，标题栏 × / Alt+F4 也照样问。按了「停止」之后
  那一句换成 `UPLOAD_STOPPING_QUIT_NOTE`（正在停、正在删那场记录，最多等十几秒），× 不再为它问。
- **重新生成复盘**（详情动作行那颗键，摆不摆由 `visit_detail.can_rerun` 判）：服务器同步跑九次上下的
  模型调用，一两分钟。**闸在客户端**：只放已复盘 / 复盘失败、不是笔记、录音在云端的场——服务器不拦
  「录音超时已停」，可放开就会把手机上没传完的块作废。先弹确认（要跑九次上下的模型调用、待办会重建）；
  复盘失败的场先取一次转写，一段都没有就说重新生成帮不上（转写那一步就失败了）。回来三种：
  超时 / 断连（请求可能已经到了服务器的那种，`BrainError.maybe_sent`）/ 网关 504 → 「不确定成没成」并重读
  这一场（nginx 切断之后服务器照样会提交），**绝不说失败、不给盲重试**；连都没连上的（请求根本没出去）
  与别的错一样是失败、照原话说；200 + status=failed 是失败（原因照服务器说）；其余是成了，同一场原地换上，
  页签与滚动不动。跑着的时候退出要问（任务举着 `asks_on_quit`，见「S7 二次复核之后」）。
- **团队共享**（标题行「我的 / 团队共享」，只有运营管理账号摆出来：`via=="cloud" and can("admin")`，
  与客户页同一句判据）：服务器 `/api/archive/meetings`，一次最多给 200 场（要的比这多就分段取）。**只读**：
  卡片与总结，唯一的动作是「复制总结」；没有菜单、播放、编辑、删除、共享（那几个端点对别人录的场一律 404）。
  403 的原话照说、不给重试；非管理员只收到 `{"team": True}` 时照实说、一个请求都不发（带着 customer_id 时
  照实说一句、不切，改列他自己录的这家的记录）。客户筛选两边共用，换筛选只重取眼前这一边，另一边切过去时
  再取。团队视图不轮询（共享出来的记录不会自己变）。

页面结构
--------
页内一个 `QStackedWidget`：列表（`ui/widgets/brain/visit_list.VisitList`，得到那种录音笔记卡、
按月份分组、电话子记录缩进；团队共享时换成 `ui/widgets/brain/archive_view.ArchiveList`）、
详情（`ui/widgets/brain/visit_detail.VisitDetail`）与团队共享的一场（`archive_view.ArchiveDetailView`）。
**状态文字只在一处说**：列表（我的 / 团队共享各一个）、详情、团队共享的一场各一个 `StatePanel`
（正在取 / 没取回来 / 要先登录 / 空的 / 动作的结果），别处不另摆一句同样意思的话（上传 / 重新生成的结果记在「我的」
列表上、人眼前那一处也说一句时，两处不会同时露着：列表那一块这时是藏着的）。「列不出」绝不说成
「没有」——连不上、超时、401、本进程断网时说原因，不说「还没有记录」。

后台任务（四条规矩见 `activity/brain_tasks.py` 文件头）
------------------------------------------------------
- 每次访问服务器都是一个 `BrainTask`（线程里建 client），`client_factory` 可注入（测试给假的）；
- **读取结果按代次丢弃**（列表、详情、转写、补充资料、挑联系人、团队共享列表与那一场各一个
  `ReadGeneration`），**写入结果不丢**（改关联、共享、删除、勾待办、生成复盘、重新生成复盘、
  上传录音：成没成都要告诉人）；
- 收尾（放开「加载更多」、停转圈、放开「上传录音」）挂在 `finished` 上。

轮询
----
页面看得见、并且已加载的记录里有「转写中」（或开着的那一场在转写中），就每隔
`meetings.poll_interval_s` 秒刷新一次（列表 + 开着的那一场）；`on_leave` 与 `hideEvent` 时停。
同一轮盯了 `meetings.poll_max_minutes` 分钟还没转完就停下并说清楚，人点「刷新」再接着盯；
离开再回来算新的一趟，重新计时接着盯（不一声不响地停着）。
取的时候碰上重试也没用的错（要登录、没权限、地址没配 / 不在授权名单、本进程断网）轮询当场停，
不再每隔几秒打一次；超时、连不上这类临时的照盯。下一次取成了再接着盯。
参数每次现读（铁律 4）。

复核之后补的几条口径（2026-09-25 P8a 复核，别退回去）
------------------------------------------------------
- **账号换没换看两样**：先比会话指纹，一样就什么都不做（设置页每次露面都会调一次
  `on_identity_changed`，照旧清空就是「进一次设置页，会话记录就被重置」）；指纹变了，也只有
  **新旧两个账号名都不为空并且不同**才清空。本机身份失效（账号名为空）不是换了人：数据留着，
  状态条上说原因、给「去设置登录」；同一个人登录回来接着刷新。
- **写操作的结果压过读取**：删除、改关联 / 目的 / 性质 / 联系人、共享、勾待办、生成复盘、
  重新生成复盘——发出去时这一场记一个写序号，回来的不是最新那一次就只说结果、不上屏；写的前后都作废
  之前发出去的读取，写完安静地重取一次（列表只在写成时重取）。写在路上时读回来的那一场按原样留着，
  等写回来再取。删掉的场（含上传没成、收拾掉的空记录）记进本地的已删名单，读回来的结果里一律滤掉，
  直到删之后发出去的读取确认它也没了。重新生成复盘回来的就是全量：原地换上之后只重取列表、不再重取
  这一场，省一次详情请求（起初这么做是因为两次重摆挨着来，滚动条会被夹回顶上；那个毛病 2026-09-27
  复核 #39 已在 `VisitDetail._show_built` 里修掉，改目的 / 性质照样挨着重摆两次、滚动不动）。
- **`notice` 参数**（客户页「建档并关联」之后跳过来带的那句话）：说在当前视图的状态条上；
  和 `meeting_id` 一起给时，打开那一场之后再说。它和「正在取」「没取回来」并排说，不互相吃掉。
- 服务器的文字（主题、客户名、文件名……）一律先过 `present.plain()`，标签一律按纯文字摆。

第二轮复核之后补的几条（2026-09-25，别退回去）
--------------------------------------------
- **服务器列表一次最多给 500 场**（`routers/meetings.py`：limit 1～500，超了回 400 并把参数名
  limit 原样说出来）。页面算出来的 limit 一律不超过 `MEETINGS_LIMIT_MAX`：手上超过 500 场时，
  安静重取只取头 500 场、按编号并进手上那份（排在它们后面的留着，没重读）；「加载更多」撞上
  顺序变了要整段重取、又超过 500 场时，分几段取（offset 0、500……）再拼（C1 / C20）。
  **只换头有个前提：后面那一截没动过**（第三轮核验者复现）。服务器总数的变化要正好等于头那一段里
  「新冒出来的 − 不见了的」；对不上（手机上删了没重读的那一截里的场）还只换头，手上的条数就和服务器
  对不上，下一次「加载更多」按错位的 offset 拼上、静默跳过真存在的场。对不上就在同一趟里把后面的也
  分段重读完（`_list_head_checked`）。
- **忙碌提示记着挂在哪一处、是谁挂的**（tag）：结果说在人此刻看的那一处，收尾挂在 `finished` 上
  只摘自己那一句——人中途从列表点进了那一场，列表上那句「正在……」也有人摘（C21）。
- **「录音超时已停」的场只在手机上补传完才该生成复盘**：电脑版不知道手机上还有没有没传完的块，
  所以「生成复盘」前先问一句（C3）；这种场与转写中的场也不给播放（C2，判据在
  `visit_list.play_block_reason`，列表与详情共用）。
- **人不在的时候说的话，下一趟接着说**：写的结果回来时页面已经离开（或者单独窗口关了），那句话
  留到下一次进页才摘（C8 / C37 / C38：壳层开窗补调 `on_enter`、关窗补调 `on_leave`）。删掉的正好是
  列表里最后一场、回来时手上一场都没有，进页那次取数不安静，也不许顺手把这句清掉（`keep_note`）。
- **「这一场已经不在了」只对手上有过这一场的说**（C25）：第一次打开就读回「记录不存在」的（编号带错了），
  照原来的说法「记录 #N 没取回来：记录不存在」并给「重试」。

S7 复核之后补的几条（2026-09-27，别退回去）
------------------------------------------
- **重新生成超时之后先按住那颗键**：服务器的 `_analyze` 只在最后一步才写状态、提交，跑着的那段时间重读回来
  的还是旧状态（失败的场照旧写着失败、指着「重新生成复盘」）。这时再点就是两轮模型调用一起跑同一场。
  所以「不确定」的那一场记进 `_rerun_unsure`，按住期间再点只说一句 `RERUN_MAYBE_RUNNING`、不发；详情那颗键借
  `set_rerun_busy` 灰着，外加 `set_rerun_held`——悬停与失败那一块改说「上一次没回话、可能还在跑、过几分钟刷新」，
  不再指向一颗灰着的键。到点、或者读回来的状态变了才放开。按住多久、从哪一刻算、按谁记，见「S7 二次复核之后」。
- **上传 / 重新生成跑到一半换了账号**：任务是用旧账号的令牌建的，照样跑完；结果**照样说**（写不丢），
  但记在「上一个账号（名字）」头上，不在新账号的列表上标「上传中」、不重取、不打开那一场（新账号读它是 404）。
  判据是账号名（`_user`，同 `_check_identity`：两边都不为空并且不同），同一个人重新登录不算换人。
  上一个账号的结果只说一句 warn、**不摆键**：登录已过期这类错给新账号摆「去设置登录」，他登录了也救不回
  那一个账号的令牌。
- **「正在上传」那一句刷新、换客户筛选、列表空着时刷新都不摘**（`_load_list` 里护着）——「停止」键只挂在
  它上面。摘它的是上传收尾、换账号，以及「要先登录」这类必须露出来的错（C21）。
- **进页参数里同时带着 `focus: "upload"`**：上传的是自己的记录、结果说在「我的」列表上，所以不先切到
  团队共享、不先打开那一场（切过去马上又被上传切回来，那一句「正在打开 / 正在列团队共享」就是假话），
  照实说一句没切 / 没打开。
- **从团队共享那边打开自己的一场**（带 `meeting_id` 跳过来）：先回「我的」——它是「我的」那一边的记录，
  轮询只在「我的」跑，「返回会话记录」也该回「我的」列表。
- 改了目的 / 性质之后那句「点「重新生成复盘」」只在那颗键摆出来、而且点得动时说（`can_rerun`）：笔记指去手机上，
  只存手机的场只说不会自动重算；那颗键按住着（上一次不确定成没成）时也不指向它，改说可能还在跑、过几分钟
  刷新看（`KIND_CHANGED_HELD`）；正在重新生成时同样不指向它，改说等它跑完再看（`KIND_CHANGED_RUNNING`，三次复核 #205）。

S7 二次复核之后补的几条（2026-09-27，别退回去）
----------------------------------------------
- **按住从发出去那一刻算，状态也在那一刻记**：原先按「不确定」回来那一刻取这一场的状态，那一刻它若既不在详情
  也不在列表里（人换了客户筛选、先回了列表），记下的是空串，随后任何一次读回来的状态都「不一样」，按住当场就
  放开——盲重试又能发了（复核 #108 / #121）。现在 `_confirm_and_rerun` 发出去时记下时刻与状态；状态仍然不知道
  的，只等到点，不拿状态比。按住的长度 `_rerun_hold_s()` = `max(RERUN_HOLD_MIN_S, 2 × timeout.rerun_s)`，
  从发出去那一刻算：缺省 180 秒时与原先一样（等满 180 秒、再按住 180 秒），`rerun_s` 被调短时也不跟着缩
  （复核 #128：一次正常的重新生成就要一两分钟，按住跟着客户端超时缩到几十秒，服务器还在跑就放开了）。
- **请求根本没出去的不算「不确定」**：`BrainError.maybe_sent` 为假（连接失败、连接超时——服务器肯定什么都没收到）
  照失败说、不按住（复核 #122）；原先只看 kind，关着 Wi-Fi 点一下就说「可能还在跑」、再按住三分钟。
- **按住按账号记**（键是 (账号名, 编号)，复核 #111 / #123）：换账号不清，只是新账号的详情上不摆；换回来接着按住。
  上一个账号那边「不确定」的结果回来时也照样记在它头上——那句话说了「换回那个账号先别急着再点」，得兑现。
- **重新生成跑着时退出要问**（复核 #124）：任务举着 `asks_on_quit`，标题栏 × / Alt+F4 也照样问（壳层按
  `brain_tasks.asking_tasks()`）。不问的话窗口一藏，隐藏的进程要等它跑完（最多 `timeout.rerun_s`）才退，人马上
  再开一个就没有按住，一点又是两轮一起跑。
- **上传途中本机登录失效**（复核 #126）：「上传录音」那颗键先看是不是正在传，再看有没有登录——传着就把进度连
  「停止」挂回眼前（任务拿的是旧令牌，照样在传）；同一个人登录回来，状态条空着就把那一句挂回去。登录失效时传完
  了：身份失效那一句连「去设置登录」留着，结果接在前面说，不重取、不打开那一场（读它也是「没登录」），也不说
  「本页会自动刷新」（轮询停着）；登录回来那半句划掉、结果留着。
- **页面一直露着时换了账号**（单独窗口里），按新账号重取列表时不摘「上一个账号的录音还在上传」那一句（复核 #109）。
- **管理员带着 `{"team": True, "meeting_id": N}` 进页**：打开的是「我的」那一场，不先切团队共享、不白取一次共享
  列表，照实说一句没切（复核 #112）。
- **团队共享安静重取不缩水**：切过去、刷新、回到本页时按手上已有的条数取（同「我的」那边），不把加载了三页的列表
  缩回第一页（复核 #125）。
- **正在上传时列表没取回来**：「正在上传」那一句护着不摘，没取回来的原因接在它后面说，不许整趟上传期间看不见
  （复核 #113）。
- **按了「停止」之后**：退出确认那一句换成 `UPLOAD_STOPPING_QUIT_NOTE`，那颗键的悬停换成 `UPLOAD_STOPPING_TIP`
  ——还说「可以停止」「还没传完」就是假话（复核 #107 / #129）。

S7 三次复核之后补的几条（2026-09-27，别退回去）
----------------------------------------------
- **按了「停止」，那一场的卡片与详情也当场换说法**（#210）：`_stopping_ids()` 交给 `VisitList.set_items(stopping=)` 与
  `VisitDetail.set_uploading(stopping=)`，那一行换成「正在停止上传、会删掉这场」，拒动作那句换成 `STOPPING_TIP`，
  直到这一趟收尾；原先同一屏上状态条说「正在停止」、卡片还说「传完会自动提交生成复盘」。
- **结果说在人眼前那一处**（#17 (a)/(b)）：上传与重新生成的结果照旧记在「我的」列表上（回去就看得到），人开着的正是
  那一场的详情、开着一场共享记录、或者停在团队共享的列表上时，那一处也说一句（`_mirror_result`）；传成了自动打开
  那一场时，打开之后在那一场上接着说。原先只说在藏着的列表上，人眼前一个字都没有。
- **上传 / 重新生成的结果带记号**（`_RESULT_TAG`）：同一个人登录回来、按他重取列表时只留这种（#204：原先见话就留，
  登录失效时点「上传录音」回的「上传不了：还没登录」登录回来也留着）；先登出、再换成别的账号时，登录失效期间回来的
  这种结果摘出来，记在「上一个账号（名字）的记录 #N」头上接着说（#209：原先 `_reset_data` 一并清掉、一个字不说）。
  留下的话也盖不住列表没取回来：原因连「重试」接在后面说（`_render_list_state`，#204）。
- **重新生成成了只作废开着的那一场的详情读取**（#207）：原先一律作废，人开着的另一场读回来被当成过期丢掉、详情一片空白。
- **「加载更多」再点一次就摘掉上一次没取回来那句**（「我的」与团队共享两边，#208）：原先取成了它也一直挂着。
- **筛着的时候开始上传先不筛**（#214）：新传的那一场没挂客户、还在录音中，只看某家、或者状态筛的是别的，「上传中」那张
  卡与传完之后的自动刷新都落空；先去掉并说一句（`UPLOAD_CLEARED_FILTER`），关键词不动。
- **`focus: "upload"` 不在 `apply_params` 里当场弹窗**（#215）：选文件窗排到事件循环下一轮（同整理页 `pick_order_file`），
  当场回 `UPLOAD_PICKER_QUEUED`；眼下没有哪个入口带这个参数（AI 的 `open_page` 只带页面名）。
- **转写那一步就失败的场**（#213）：`RERUN_NO_TRANSCRIPT` 先说删掉会连云端的录音一起删、找不回来，手上没有原文件的
  先点「播放录音」把它下到这台电脑上再删——手机上实时录的那种手上根本没有文件，照原话先删就再也传不上来了。
  下下来的那份在本机缓存里（`cache/brain/<账号>_<哈希>/audio`，按大小淘汰、设置页「清理缓存」随时清），所以那句话
  还叫人先复制到别处存好；播放成了那一句写出它在哪个文件夹（`AUDIO_CACHE_NOTE`，四次复核 F3）。

S7 四次复核之后补的几条（2026-09-27，别退回去）
----------------------------------------------
- **上传没成那句的开头按服务器上那场的下落挑**（`_upload_failed_lead`，fresh-eyes）：录音已经在服务器上、只是提交生成
  复盘那一下没成（`cleanup == "kept"`）说「录音提交生成复盘没成」，提交那一下可能已经到了（`maybe_sent`）说「成没成说不准」，
  重读不出、到没到说不准（`unsure`）说「传没传上去说不准」，其余才说「录音没传成」；那几种里通用的「请稍后重试」由
  `upload._no_retry` 摘掉——照它把文件再传一遍，服务器上就是两场同样的录音、转写与复盘各跑两遍。登录失效时、换了账号时
  那两处同一个挑法。
- **重新生成的结果在登录失效期间回来**（F3，#126 的重新生成这一侧）：同上传一样走 `_say_while_logged_out`（开着那一场时
  说在详情上），身份失效那一句连「去设置登录」留着；没成的也记成结果，换账号时照样带过去（原先是不带记号的错，#209 摘不到）。
- **登出那一刻状态条上正说着一句结果**（人不在的时候说的也算）：不整句顶掉，折成七格接在身份失效那句前面
  （`_logged_out_note`，F3）；登录回来、换账号时和登录失效期间回来的结果一样处理。
- **登录失效时点「上传录音」回的「上传不了」带记号**（`_CANT_UPLOAD_TAG`，F3 / #204 (b) 手上有记录的那一种）：
  同一个人登录回来就摘掉——原先只有列表空着（那次取数不安静）时才摘，手上有记录时一直挂到人点「刷新」。

S7 五次复核之后补的一条（2026-09-27，别退回去）
----------------------------------------------
- **登录着的时候没成的那一句也记成结果**（`_result_failure`）：上传没成（`_on_upload_done` 平常那一路，连同说在开着的
  那一场详情上的那一句）、重新生成没成（`_panel_fail(result=True)`）原先记成四格的 error，`_result_of` 认不出——人不在的时候
  说的这一句，随后一登出（`_logged_out_note`）就被身份失效那句整句顶掉，登录回来、换账号都找不回来；最糟的是人不在的时候
  本机登录也没了，一回来 `on_enter` 走身份失效那一路，「录音提交生成复盘没成：……打开记录 #N 点「生成复盘」再试」一眼都没
  露过就没了，而那是服务器上那场没提交的录音唯一的交代。现在记成七格：前四格照旧按错误摆（要重新登录的照样连
  「去设置登录」），第五、六、七格是这句话（开头 + 错误原话）、语气与编号；登出时接在身份失效那句前面，先登出再换账号时
  带过去，同一个人登录回来时换成带 `_RESULT_TAG` 的一句（那颗「去设置登录」这时已经是假话，摘掉；列表空着时这次取数
  也不清它）。

播放录音：`download_audio` 下到本机缓存，再交给 `bll.files_open.open_file` 用电脑上的播放器开
——**不用 QtMultimedia**（Qt5 / Qt6 两套 API 不兼容、Qt6 的 FFmpeg 后端太重、播放器带不了令牌请求头）。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QElapsedTimer, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from activity._base import PageActivity
from activity.brain_tasks import BrainTask, ReadGeneration
from bll.brain import audio_sniff, present
from bll.brain import upload as recording_upload
from bll.brain.errors import BrainError
from bll.brain.models import ArchivePage, MeetingPage
from bll.widgets.theme import T
from ui.styles.loader import set_btn_role, wire_button_cursors
from ui.widgets.arrow_marks import arrow_icon
from ui.widgets.brain.archive_view import ArchiveDetailView, ArchiveList
from ui.widgets.brain.choice_chips import ChoiceChips
from ui.widgets.brain.choice_dialog import ChoiceDialog
from ui.widgets.brain.customer_pick_dialog import CustomerPickDialog
from ui.widgets.brain.state_panel import StatePanel
from ui.widgets.brain.visit_detail import (
    IMPORTED_NO_AUDIO_TAIL,
    TAB_LABELS,
    VisitDetail,
    can_rerun,
    is_imported,
)
from ui.widgets.brain.visit_info_dialog import (
    ACTION_CONTACT,
    ACTION_CUSTOMER,
    ACTION_DELETE,
    ACTION_KIND,
    ACTION_PURPOSE,
    ACTION_SHARE,
    VisitInfoDialog,
    share_block_reason,
)
from ui.widgets.brain.visit_list import (
    STOPPING_TIP,
    UPLOADING_TIP,
    VisitList,
    is_note,
    play_block_reason,
)
from ui.widgets.line_icons import IconButton
from ui.widgets.segmented_tabs import SegmentedTabs

# ── 页面上的字 ────────────────────────────────────────────────────────────

SEARCH_PLACEHOLDER = "搜索主题 / 标签 / 客户 / 联系人 / 目的"
LIST_LOADING = "正在从明言大脑取会话记录……"
LIST_FAILED = "会话记录没取回来："
STALE_FAILED = "刷新没成功（下面是上一次取回来的）："
EMPTY_TEXT = ("明言大脑里还没有你录的记录。在手机上录音、导入通话录音或记笔记，"
              "整理好就会出现在这里（和手机上是同一份）。")
NO_MATCH_TEXT = "没有符合筛选条件的记录，换个关键词或状态看看。"
BACK_TEXT = "返回会话记录"
DELETE_CONFIRM_TITLE = "删掉这场录音？"
DELETE_CONFIRM_BODY = "删掉这场录音？\n录音原件会被真删、找不回来；转写与复盘会留着。"
DELETED_TEXT = "已删除这场录音。"
PURPOSE_PROMPT = "这次是去做什么的？"
PURPOSE_NOTE = "标了目的，复盘就按场合来：前期接触不会再被按订单口径挑毛病。"
KIND_PROMPT = "这场对话是什么性质？"
CONTACT_PROMPT = "这场在和谁说？"
NO_CONTACTS_TEXT = "这个客户还没有联系人，先到「客户」页给它添加联系人。"
FINISH_DONE = "已提交生成复盘：AI 正在转写并整理，通常几分钟内完成，本页会自动刷新。"
#: 「生成复盘」前那一问（C3）：录音超时已停的场，块可能还在手机上没传完；一生成，服务器就不再收这一场的
#: 录音了，手机上剩下的块永远传不上来。电脑版看不见手机上还有没有块，只能照实问一句
FINISH_CONFIRM_TITLE = "现在就生成复盘？"
FINISH_CONFIRM_BODY = ("如果录音的那台手机上还有这场没传完的录音，生成之后就再也传不上来了。"
                       "先在手机上确认已经全部传完，或者直接在手机上点「补传本机录音并生成复盘」。")
FINISH_CONFIRM_OK = "仍然生成"
#: 能在这里生成复盘的两种（`finish` 的闸）：导入的场（从这台电脑传的、手机上导入的文件与通话录音都算）
#: 录音传上云端之后还停在「录音中」也能点——那是传完了没提交，不是「中途断了」（复核 #119，同 #8 的口径）
FINISH_BLOCKED = ("只有「录音超时已停」、云端有录音的那种，或者导入的录音已经传上云端、还停在「录音中」的那种，"
                  "能在这里生成复盘。")
DELETE_CONFIRM_OK = "删除"
#: 开着的那一场读回来「记录不存在」（C25）
DETAIL_GONE_TEXT = "这一场已经不在了，可能在手机上删掉了。"
AUDIO_BUSY = "正在下载录音……"
ATTACHMENT_BUSY = "正在下载资料……"
#: 整页读取还在路上时点了「加载更多」：等它回来再接着取（C26）
MORE_WAIT_TIP = "正在刷新列表，刷新完接着加载更早的记录"
MORE_BUSY_TIP = "正在取更早的记录"
#: 「加载更多」没取回来那句的开头（再点一次时按它摘掉，复核 #208）
MORE_FAILED = "更早的记录没取回来："
#: 共享成功那句：取 `present.SHARED_DONE` 那一份（手机端原话带「ERPF」，改名后在 present 里改了口，
#: 不在这里另抄一份——两处各写一份，改一处另一处就对不上）
SHARED_TEXT = present.SHARED_DONE
MENU_EMPTY_TIP = "列表里还没有记录可操作（先刷新，或等手机上录的记录传上来）"
#: 本机身份失效时状态条的开头（后面接 `current_session` 给的原因）
IDENTITY_LOST_PREFIX = "本机的登录状态失效了（下面仍是之前取回来的，没有清掉；重新登录后接着刷新）："
#: 同上，但手上本来就什么都没取到（不说「下面仍是之前取回来的」——下面什么都没有）
IDENTITY_LOST_BARE = "本机的登录状态失效了："
_IDENTITY_PREFIXES = (IDENTITY_LOST_PREFIX, IDENTITY_LOST_BARE)
CONTACTS_BUSY = "正在取这家客户的联系人……"

# ── 上传录音（2026-09-27 第二轮 S7）──
#: 标题行那颗图标键的悬停（「这几个字：一句说明」）；读屏名是「上传录音」
UPLOAD_TIP = "上传录音：把电脑上的录音文件传到明言大脑，服务器转写并生成复盘"
UPLOAD_LABEL = "上传录音"
UPLOAD_CANT_PREFIX = "上传不了录音："
UPLOAD_NO_FILE = "没有选录音文件，没上传。"
UPLOAD_NO_KIND = "没选录音类型，没上传。"
UPLOAD_ONE_AT_A_TIME = "已有一段录音在上传，传完再传下一段。"
UPLOAD_BUSY = "正在上传录音……"
UPLOAD_STOPPING = "正在停止上传……"
UPLOAD_STOP_ACTION = "停止"
UPLOAD_PICK_TITLE = "选一段录音文件"
UPLOAD_KIND_TITLE = "录音类型"
UPLOAD_KIND_PROMPT = "这段录音是："
UPLOAD_KIND_OPTIONS = (("in_person", "当面谈话"), ("phone", "电话录音"))
UPLOAD_DONE = "录音已上传并提交生成复盘：AI 正在转写并整理，通常几分钟内完成，本页会自动刷新。"
#: 传完的时候本机登录已经失效（复核 #126）：轮询停着，不说「本页会自动刷新」；这句接在身份失效那句前面
UPLOAD_DONE_LOGGED_OUT = "录音已上传并提交生成复盘：AI 正在转写并整理，通常几分钟内完成。"
UPLOAD_FAILED_PREFIX = "录音没传成："
#: 上传没成那句的开头按服务器上那场的下落挑（`_upload_failed_lead`，2026-09-27 四次复核 fresh-eyes）：录音已经在服务器上、
#: 只是提交生成复盘那一下没成（`cleanup == "kept"`）时说「没传成」是假话——人照着把文件再传一遍，服务器上就是两场同样的
#: 录音、转写与复盘各跑两遍。提交那一下可能已经到了（`maybe_sent`）时连「没成」也说不准
UPLOAD_KEPT_PREFIX = "录音提交生成复盘没成："
UPLOAD_KEPT_UNSURE_PREFIX = "录音提交生成复盘成没成说不准："
#: 上传失败、重读那一场也没成（`unsure`）：录音到没到服务器说不准，同样不说「没传成」
UPLOAD_UNSURE_PREFIX = "录音传没传上去说不准："
#: 登录失效时点「上传录音」回的那句「上传不了」的记号（状态条 message 的 tag 格）：同一个人登录回来就摘掉——
#: 那时它已经是假话了（四次复核 F3 / #204 (b)：原先只有列表空着、那次取数不安静时才摘）
_CANT_UPLOAD_TAG = "cant_upload"
UPLOAD_STOPPED_PREFIX = "已停止上传。"
UPLOAD_STARTED = "已开始上传录音"
#: `apply_params({"focus": "upload"})`：选文件窗排到事件循环下一轮再弹（复核 #215），当场回这一句
UPLOAD_PICKER_QUEUED = "正在打开选录音文件的窗口，选好文件和录音类型就开始上传"
#: 筛着的时候开始上传（复核 #214）：新传的那一场没挂客户、还在录音中，筛着就看不见它（「上传中」那张卡、
#: 传完之后的自动刷新都落空），所以先不筛了并照实说一句。`what` 是原来筛的那几样（「只看「X」」、状态「Y」）
UPLOAD_CLEARED_FILTER = "列表先不筛了（原来是{what}）：新传的这一场还没挂客户、还没整理，筛着就看不见它"
#: 传着的时候那颗键不灰：再点一下把那句「正在上传」（连「停止」键）挂回眼前——别的动作结果盖掉那一句之后，
#: 这是找回「停止」的路
UPLOAD_RUNNING_TIP = "上传录音：已有一段录音在上传，点一下看进度、可以停止；传完再传下一段"
#: 按了「停止」、那一趟还在收尾（删那场记录）时那颗键的悬停，与再点一下回的那句（复核 #129）
UPLOAD_STOPPING_TIP = "上传录音：上一段正在停止上传、清理那场记录，停下之后再传下一段"
UPLOAD_WAIT_STOPPING = "上一段录音正在停止上传，停下之后再传下一段。"
#: 上传在跑时退出，确认框说的那句（`BrainTask.quit_note`）：它是「写请求不打断」的有意例外——
#: 中断请求一秒上下就能让正在发的那一块停下（网络卡住时也是，客户端那边有看门狗），同一个 job 里再把空记录
#: 删掉（`upload.CLEANUP_TIMEOUT_S` 秒）。两段加起来是「十几秒」，不写死成那一段的秒数。
#: 「十几秒」说的是退出落在发录音那一步（最常见）；落在建场 / 提交上照普通请求等，缺省配置下可到四十秒上下，
#: 已经发出去的提交不作废（复核 #104，见 `brain_tasks.wait_all`）——别把它当上限引用
UPLOAD_QUIT_NOTE = ("正在上传录音，还没传完。退出会中断上传，并把服务器上那场空的记录删掉"
                    "（最多等十几秒），这次上传作废；下次打开重新上传。")
#: 按了「停止」之后换上的那一句（`cancel_upload` 换进 `task.quit_note`，复核 #107 / #129）：这时它已经在停、
#: 在删那场记录（不一定是空的：录音可能已经整份发出去了），再说「还没传完、退出会中断」就是假话
UPLOAD_STOPPING_QUIT_NOTE = ("正在停止上传录音，并把服务器上那场记录删掉；退出会等它清理完再关"
                             "（最多等十几秒），这次上传作废。")
#: 进页参数带着 `focus: "upload"`：上传的是自己的记录，不先切到团队共享 / 不先打开那一场（切过去马上又被切回来）
UPLOAD_SKIPS_TEAM = "上传录音要回「我的」，没切到团队共享"
UPLOAD_SKIPS_OPEN = "上传录音要回「我的」列表，没打开记录 #{mid}"
#: 上传 / 重新生成跑到一半换了账号：结果照样说，但记在上一个账号头上（新账号读那一场是 404）
OTHER_ACCOUNT_PREFIX = "上一个账号（{user}）"
UPLOAD_OTHER_DONE = "的录音已上传并提交生成复盘，换回那个账号才看得到。"
UPLOAD_OTHER_STOPPED = "的录音已停止上传。"
UPLOAD_OTHER_RUNNING = "的录音还在上传，传完才能传下一段；要停下它，换回那个账号。"
UPLOAD_OTHER_STILL = "的录音还在上传，传完会在这里说一句。"
UPLOAD_OTHER_RUNNING_TIP = "上传录音：上一个账号的录音还在上传，传完才能传下一段"
#: 管理员带着 `{"team": True, "meeting_id": N}` 进页：那一场是「我的」那边的，不先切团队共享（复核 #112）
TEAM_SKIPS_FOR_OPEN = "记录 #{mid} 在「我的」那边打开，没切到团队共享"

# ── 重新生成复盘（2026-09-27 第二轮 S7）──


def rerun_quit_note(rerun_s: Any = 180) -> str:
    """重新生成复盘在跑时退出，确认框说的那句。它不看中断标志（一次同步请求，最多等 `timeout.rerun_s` 秒），
    退出会等它做完——等多久按那一格现算（改了配置不说错数），不到一分钟也说「约 1 分钟」。"""
    try:
        minutes = max(1, int(round(float(rerun_s) / 60)))
    except (TypeError, ValueError):
        minutes = 3
    return (f"正在重新生成复盘，还没做完。退出会等它做完再关（最多约 {minutes} 分钟），只是这次看不到结果；"
            "下次打开刷新看看。")


#: 缺省配置（`timeout.rerun_s` = 180）下的那一句
RERUN_QUIT_NOTE = rerun_quit_note(180)


#: 「不确定成没成」之后按住的下限（秒，**从发出去那一刻算**，2026-09-27 复核 #128）。服务器同步跑九次上下的
#: 模型调用，一般一两分钟；nginx 300 秒切断之后服务器照样跑完、提交。360 = 缺省 `timeout.rerun_s` 180 秒等满、
#: 再按住同样长的一段（与原先的缺省行为一样）；`rerun_s` 被调短（比如 60）时按住不跟着缩到几十秒
RERUN_HOLD_MIN_S = 360.0


def _rerun_hold_s() -> float:
    """重新生成「不确定成没成」之后，这一场的那颗键按住多少秒，**从发出去那一刻算**：
    `max(RERUN_HOLD_MIN_S, 2 × timeout.rerun_s)`——客户端等满 `rerun_s`、服务器那边再给同样长的一段，
    又不短于下限（现读配置；读不出按下限）。"""
    try:
        return max(RERUN_HOLD_MIN_S, 2.0 * float(_settings().rerun_s))
    except Exception as exc:  # noqa: BLE001 - 读不出配置也要按住，不能因此放开盲重试
        _log(f"读重新生成的超时设置出错：{type(exc).__name__}")
        return RERUN_HOLD_MIN_S


def _rerun_maybe_ran(err: Any) -> bool:
    """重新生成回来的这个错说明不了「没跑」：超时、断连——**只算请求可能已经到了服务器的那种**
    （`BrainError.maybe_sent`：读超时、连接被重置这类；连接失败、连接超时是服务器肯定什么都没收到，复核 #122）——
    外加网关超时 504：nginx 先切断，服务器照样跑完提交（2026-09-27 复核 25 / 26 的 (b)：`timeout.rerun_s`
    上限压到 280、低于 nginx 的 300 秒之后，只在 nginx 那一格被调低时才会撞上）。这几种一律说「不确定」、按住，
    不说失败、不给重试；请求根本没出去的照失败说（什么都没跑，再点一次是安全的）。"""
    if getattr(err, "status", 0) == 504:
        return True
    return getattr(err, "kind", "") in ("timeout", "offline") and bool(getattr(err, "maybe_sent", True))


RERUN_CONFIRM_TITLE = "重新生成复盘？"
RERUN_CONFIRM_BODY = ("会让服务器重新跑一遍 AI 复盘，大约一两分钟，要跑九次上下的模型调用。\n"
                      "复盘、纪要、要点会整个重写；AI 提的待办会重建，只有标题一字不差的才保留勾选，"
                      "你自己加的待办不动；已复盘的也可能变成失败。")
RERUN_CONFIRM_OK = "重新生成"
RERUN_BUSY = "正在重新生成复盘（大约一两分钟）……"
RERUN_DONE = "复盘已重新生成。"
RERUN_FAILED_PREFIX = "复盘没生成成："
#: 超时 / 断连：服务器可能还在跑（nginx 切断之后照样提交），不说失败、不给重试键。跑完之前重读回来的还是
#: 旧状态（服务器只在最后一步写状态），所以不说「以状态为准」；这一场的那颗键先按住几分钟（`_rerun_unsure`）
RERUN_UNSURE = ("服务器太久没回应，不确定重新生成成没成：它可能还在跑，跑完之前状态会照旧显示。"
                "这一场的「重新生成复盘」先停几分钟，别急着再点；过几分钟点「刷新」看复盘有没有换新。")
#: 上一个账号那一场「不确定成没成」（换了账号之后才回来，复核 #111）：新账号没有那颗键，不说「这一场的键先停几分钟」；
#: 按住照样记在那个账号头上（`_hold_rerun`），换回去那颗键是灰的，这句话兑现得了
RERUN_OTHER_UNSURE = ("重新生成时服务器太久没回应，不确定成没成，它可能还在跑；"
                      "换回那个账号之后先别急着再点，过几分钟刷新看复盘有没有换新。")
#: 按住的那几分钟里又点了「重新生成复盘」（不发：再发就是两轮一起跑同一场）
RERUN_MAYBE_RUNNING = "上一次重新生成服务器没回话，可能还在跑，先别再点；过几分钟点「刷新」看复盘有没有换新。"
#: 按住的那几分钟里改了目的 / 性质（复核 #127 的页面这一侧）：那颗键灰着，不能说「点「重新生成复盘」」
KIND_CHANGED_HELD = ("改了之后复盘不会自动重算；上一次重新生成服务器没回话、可能还在跑，"
                     "过几分钟点「刷新」看复盘有没有换新，再决定要不要重新生成。")
#: 重新生成正在跑的时候改了目的 / 性质（复核 #205）：那颗键同样灰着，不指向它；跑完再看要不要按新的来
KIND_CHANGED_RUNNING = ("改了之后复盘不会自动重算；这一场正在重新生成复盘，"
                        "等它跑完看看复盘，再决定要不要按新的来重新生成一次。")
#: 失败的场点了重新生成、还在看有没有转写时人走开了：不替他接着弹确认框，也不一声不吭地丢掉
RERUN_LEFT = "没有接着重新生成复盘（查转写的时候你离开了这一场），要生成请回到这一场再点一次「重新生成复盘」。"
#: 改了目的 / 性质之后那一句：那颗键没摆出来的场（笔记、只存手机）不指向它
KIND_CHANGED_NO_KEY = "改了之后复盘不会自动重算。"
KIND_CHANGED_NOTE_PHONE = "改了之后笔记不会自动重新整理，要按新的来请在手机上点「重新生成」。"
RERUN_BLOCKED = "只有「已复盘」或「失败」、录音已在云端的记录能重新生成复盘。"
RERUN_NOTE_NOT_READY = "笔记的重新整理这一版电脑上还没做，请在手机上点「重新生成」。"
#: 转写那一步就失败的场（复核 #213）：要重来只能删了重传，可删除会连云端的录音一起删、找不回来，
#: 手机上实时录的那种手上根本没有文件——先说怎么留一份，再说删。下下来的那份在本机缓存里，按大小淘汰、
#: 「清理缓存」随时清（四次复核 F3），所以还要先复制到别处；播放成了那一句写它在哪个文件夹（`AUDIO_CACHE_NOTE`）
RERUN_NO_TRANSCRIPT = ("转写那一步就失败了（服务器上没有这场的转写），重新生成帮不上。"
                       "要重来只能删掉这场、重新上传录音；删掉会连云端的录音一起删、找不回来，"
                       "所以先确认手上还有原来的录音文件。没有的话先点「播放录音」把它下到这台电脑上："
                       "下下来的那份在本机缓存里、会被自动清理，照状态条写的文件夹把它复制到别处存好，再删。")
#: 录音播放成了那一句后面接的（`_on_file_ready`）：下下来的那份在哪、会被清理——`RERUN_NO_TRANSCRIPT` 叫人照它复制出来
AUDIO_CACHE_NOTE = "这份录音下在本机缓存里（{folder}），缓存会被自动清理；要留着，把它复制到别处存好。"
RERUN_CHECKING = "正在看这场有没有转写……"
RERUN_WAIT_SAVE = "这场有改动还在保存，稍后再点「重新生成复盘」。"
RERUN_CHECK_FAILED = "没法判断能不能重新生成："

# ── 团队共享（2026-09-27 第二轮 S7；只有运营管理账号摆出来）──
SCOPE_MINE = "我的"
SCOPE_TEAM = "团队共享"
TEAM_SEARCH_PLACEHOLDER = "搜索主题 / 标签 / 客户 / 销售"
TEAM_NOT_ADMIN = "团队共享只有运营管理账号能看；这个账号不是管理员，这里只列你自己录的记录。"
TEAM_LOADING = "正在从明言大脑取团队共享的记录……"
TEAM_FAILED = "团队共享没取回来："
TEAM_STALE_FAILED = STALE_FAILED
TEAM_EMPTY = "还没有销售共享出来的记录。"
TEAM_NO_MATCH = "没有符合关键词的共享记录，换个关键词看看。"
TEAM_MORE_FAILED = "更早的共享记录没取回来："
TEAM_DETAIL_FAILED = "这场共享记录没取回来："
TEAM_COPIED = "总结已复制（纯文字，可以直接贴进微信）"
TEAM_COPY_EMPTY = "服务器返回的总结是空的，没有可复制的。"
BACK_TO_TEAM = "返回团队共享"

#: 这几类错重试也没用（要登录 / 没权限 / 没配地址 / 本进程断网 / 地址不在授权名单）：
#: 轮询当场停下，写失败后也不再重取
_FATAL_KINDS = ("no_session", "expired", "forbidden", "not_configured", "blocked", "bad_host")

#: 「盯满时限先停下」那句话的记号（C23）：轮询重开、那一场转完了，就按它把这句摘掉
_POLL_EXPIRED_TAG = "poll_expired"

#: 上传录音 / 重新生成复盘的结果那句话的记号：状态条 message 的 tag 格记成 `(_RESULT_TAG, 编号或 None)`。
#: 同一个人登录回来、按他重取列表时不摘它（复核 #204：原先见 message 就留，登录失效时点「上传录音」回的那句
#: 「上传不了：还没登录」登录回来也留着，成了假话）；登录失效期间回来、随后换成别的账号时，它是上一个账号的结果，
#: 摘出来记在「上一个账号（名字）」头上接着说（复核 #209）
_RESULT_TAG = "result"


def _is_result(note: Any) -> bool:
    """状态条上这一句是不是上传 / 重新生成的结果（带 `_RESULT_TAG` 的 message）。"""
    return (note is not None and note[0] == "message" and len(note) > 3
            and isinstance(note[3], tuple) and note[3][:1] == (_RESULT_TAG,))


def _result_of(note: Any) -> Optional[Tuple[str, str, Any]]:
    """状态条上这一句带着的上传 / 重新生成结果 → (话, 语气, 编号)；不是结果返回 None。两种形状：带 `_RESULT_TAG` 的
    message，与七格 error（第五、六格是结果与语气，第七格是编号）——七格的有两种来历：登录失效时记的
    （`_say_while_logged_out` / `_logged_out_note`，第三格是结果接身份失效那句），与登录着的时候没成的那一句
    （`_result_failure`，第三格只是开头、照错误摆）。"""
    if note is None:
        return None
    if note[0] == "error" and len(note) > 5 and note[4]:
        return str(note[4]), str(note[5]), (note[6] if len(note) > 6 else None)
    if _is_result(note):
        return str(note[1]), str(note[2]), note[3][1]
    return None


def _result_failure(err: Any, prefix: str, mid: Optional[int]) -> tuple:
    """上传 / 重新生成没成的那一句（登录着的时候说的），记成七格 error：前四格照常按错误摆（要重新登录的照样连
    「去设置登录」，不给重试——上传要重新选文件、重新生成的原话自己说清了该怎么办），第五、六、七格是这句结果的
    原话（开头 + 错误原话，与状态条上摆出来的同一个拼法）、语气与编号，`_result_of` 按它认出这是结果：登出时接在
    身份失效那句前面（`_logged_out_note`）、先登出再换账号时带过去（`_results_to_carry`）、同一个人登录回来时
    留成带 `_RESULT_TAG` 的一句（`_check_identity`）。
    原先记成四格、认不出（2026-09-27 五次复核）：人不在的时候说的没成那句，一登出就被身份失效那句整句顶掉——
    「录音提交生成复盘没成：……打开记录 #N 点「生成复盘」再试」是服务器上那场没提交的录音唯一的交代，人一眼没看到就没了。"""
    why = str(getattr(err, "message", "") or "").strip()
    return ("error", err, prefix, None, prefix + why, "warn", mid)


def _upload_failed_lead(err: Any) -> str:
    """上传没成那句的开头（见 `UPLOAD_KEPT_PREFIX` 那一段）：录音已经在服务器上的（kept）说提交没成 / 说不准，
    到没到说不准的（unsure）说说不准，其余才说「录音没传成」。换了账号那一句是「上一个账号（名字）的」接它。"""
    if getattr(err, "cleanup", "") == "kept":
        return UPLOAD_KEPT_UNSURE_PREFIX if getattr(err, "maybe_sent", False) else UPLOAD_KEPT_PREFIX
    if getattr(err, "unsure", False):
        return UPLOAD_UNSURE_PREFIX
    return UPLOAD_FAILED_PREFIX

#: 「···」菜单上的字
MENU_VIEW = "查看"
MENU_LINK = "关联客户…"
MENU_COPY = "复制纪要"
MENU_DELETE = "删除这场录音"

#: 列宽上限（与首页那一列同一个量级；得到的正文区也是居中一列）
_COLUMN_MAX = 1040


def _log(msg: str) -> None:
    print(f"[meetings] {msg}", file=sys.stderr, flush=True)


def _get(m: Any, key: str, default: Any = None) -> Any:
    if m is None:
        return default
    if isinstance(m, dict):
        return m.get(key, default)
    return getattr(m, key, default)


def _s(v: Any) -> str:
    return str(v).strip() if isinstance(v, str) else ""


def _int(v: Any) -> Optional[int]:
    """编号：整数、整数字符串（"12"）、整数值的浮点数（12.0，JSON 里常见）都认；别的认不出返回 None。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and v.strip().isdigit():
        try:
            return int(v.strip())
        except ValueError:                      # 个别 Unicode 数字 isdigit 为真、int 却不收
            return None
    return None


def _given(v: Any) -> bool:
    """参数里真给了这个值（不是没给、不是空串）。"""
    return v is not None and not (isinstance(v, str) and not v.strip())


def _echo(v: Any) -> str:
    """把认不出的参数原样说回去时的写法：字符串过 `plain()`、太长截断；别的类型不念（英文不上界面）。"""
    if isinstance(v, str):
        t = present.plain(v.strip())
        return t[:40] + ("……" if len(t) > 40 else "")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return ""


def _sentence(text: str) -> str:
    """一句话收尾：已经以句号、省略号、问号、叹号结尾的原样，其余补一个句号（几句拼在一起时不乱）。"""
    t = str(text or "").strip()
    return t if t.endswith(("。", "……", "？", "！")) else t + "。"


def _with_notice(notice: str, text: str) -> str:
    """`notice`（跳过来时带的那句话）放在前面，和状态条本来要说的并排说，谁也不吃掉谁。"""
    if not notice:
        return text
    return _sentence(notice) + str(text or "")


def _show_busy(panel: StatePanel, note: tuple, text: str) -> None:
    """把一句「正在……」摆上状态条。note 是 ("loading", 字, tag[, 键上的字, 点了做什么])：
    后两格只有上传录音给（「停止」），其余的忙碌提示照旧只转圈、不摆键。"""
    action_text = note[3] if len(note) > 3 else ""
    on_action = note[4] if len(note) > 4 else None
    panel.show_loading(text, action_text=action_text, on_action=on_action)


def _kind_parts(v: Any) -> Tuple[str, bool]:
    if isinstance(v, str):
        return v.strip(), False
    return _s(_get(v, "kind")), _get(v, "inferred") is True


def _settings():
    from bll.brain.settings import load_settings

    return load_settings()


def _limit_max() -> int:
    """服务器列表一次最多给几场（C1 / C20）。唯一真值在 `bll.brain.client.MEETINGS_LIMIT_MAX`，
    现取（不在模块顶上 import：client 会带进 httpx，页面建起来时用不着它）。"""
    from bll.brain.client import MEETINGS_LIMIT_MAX

    return max(1, int(MEETINGS_LIMIT_MAX))


def _archive_limit_max() -> int:
    """团队共享列表一次最多给几场（服务器 `routers/archive.py` 是 200，不是会话记录那边的 500）。
    唯一真值在 `bll.brain.settings.ARCHIVE_LIMIT_MAX`（client 转手导出的是同一个对象）。"""
    from bll.brain.settings import ARCHIVE_LIMIT_MAX

    return max(1, int(ARCHIVE_LIMIT_MAX))


def _archive_in_segments(c: Any, cid: Optional[int], want: int, cap: int) -> ArchivePage:
    """团队共享那一边要从头整段重取、要的又比服务器一次给的多（加载更多撞上顺序变了、手上已经超过 200 场）：
    分几段取完再拼，同「我的」那边的 `_list_in_segments`。在线程里跑、不碰控件。共享列表的键是
    `meeting_id`（不是 `id`），按它去重；某一段没取满就停；总数取最后一段回的那个。"""
    items: List[Any] = []
    seen: Set[Any] = set()
    total: Optional[int] = None
    offset = 0
    while offset < want:
        n = min(cap, want - offset)
        page = c.list_archive(customer_id=cid, limit=n, offset=offset)
        got = list(getattr(page, "items", None) or [])
        total = getattr(page, "total", None)
        for m in got:
            key = _get(m, "meeting_id")
            if key in seen:
                continue
            seen.add(key)
            items.append(m)
        if len(got) < n:
            break
        offset += n
        if total is not None and offset >= int(total):
            break
    return ArchivePage(items=items, total=total)


def _list_in_segments(c: Any, cid: Optional[int], want: int, cap: int,
                      first: Any = None) -> MeetingPage:
    """整段重取要的比服务器一次给的多：分几段取完再拼（offset 0、cap、2cap……，C20）。
    在线程里跑、不碰控件。两段之间服务器上可能又多了一场，下一段开头就和上一段重了——按编号去重；
    某一段没取满（后面没有了）就停。总数取最后一段回的那个。`first`：头那一段已经取过了（安静重取
    先取的那一次，见 `_list_head_checked`），拿来当第一段，不再取一遍。"""
    items: List[Any] = []
    seen: Set[Any] = set()
    total: Optional[int] = None
    offset = 0
    while offset < want:
        n = min(cap, want - offset)
        if first is not None and offset == 0:
            page = first
        else:
            page = c.list_meetings(customer_id=cid, limit=n, offset=offset)
        got = list(getattr(page, "items", None) or [])
        total = getattr(page, "total", None)
        for m in got:
            key = _get(m, "id")
            if key in seen:
                continue
            seen.add(key)
            items.append(m)
        if len(got) < n:
            break
        offset += n
        if total is not None and offset >= int(total):
            break
    return MeetingPage(items=items, total=total)


def _head_explains(head_ids: List[Any], total: Any, base_total: Any, known: Tuple[Any, ...],
                   tomb: frozenset) -> bool:
    """只重读了头那一段：服务器总数的变化，头那一段看得见的变化解释得了吗（第三轮，核验者复现）。

    `known` 是手上那份的编号（按顺序），`base_total` 是手上那份对得上的那个服务器总数（`_server_total`）。
    头那一段里新冒出来的（不在手上、也不是本地刚删的）算「多了」，手上排在头那一段最后一场之前、头那一段里
    已经没有的算「少了」；总数的变化正好等于「多了 − 少了」，才算后面那一截没动过，只换头、后面的照原样接着。
    对不上（手机上删了没重读的那一截里的场、或者新录一场的同时删了一场）就不能只换头：只换头的话，手上的
    条数和服务器上排到同一场为止的条数对不上，人再点「加载更多」按错位的 offset 拼上，会跳过真存在的场、
    还挂着删掉的，而且条数恰好对得上（R1#2 那种静默跳行）。

    总数有一边不知道就判解释不了（宁可多重读一遍）。本地刚删的场服务器那边真删了，总数少的那一场这里也算
    解释不了、整段重读一次——只在删完那一次多两个请求，换来不用另记「总数是哪一次读的」。"""
    if total is None or base_total is None:
        return False
    try:
        delta = int(total) - int(base_total)
    except (TypeError, ValueError):
        return False
    in_head = set(head_ids)
    have = set(known)
    anchor = -1
    for i, mid in enumerate(known):
        if mid in in_head:
            anchor = i
    added = sum(1 for mid in head_ids if mid not in have and mid not in tomb)
    removed = sum(1 for mid in known[:anchor + 1] if mid not in in_head)
    return delta == added - removed


def _list_head_checked(c: Any, cid: Optional[int], want: int, cap: int, base_total: Any,
                       known: Tuple[Any, ...], tomb: frozenset) -> Tuple[Any, bool]:
    """安静重取、手上超过服务器一次给的上限（C1）：先取头 `cap` 场。头那一段解释得了总数的变化
    （`_head_explains`）就只换头；解释不了，在同一趟里接着把后面的分段重读完（`want` 场），整段换掉。
    在线程里跑、不碰控件。返回 (这一页, 是不是只取了头那一段)。"""
    head = c.list_meetings(customer_id=cid, limit=cap, offset=0)
    got = list(getattr(head, "items", None) or [])
    if len(got) < cap:
        return head, False                     # 头那一段就是全部：照常整个换掉
    if _head_explains([_get(m, "id") for m in got], getattr(head, "total", None), base_total,
                      known, tomb):
        return head, True
    return _list_in_segments(c, cid, want, cap, first=head), False


def _make_confirm(parent: Optional[QWidget], title: str, body: str, confirm_text: str):
    """本页的确认窗：危险动作那种（确认键走红、缺省焦点在「取消」），QDialog 不是 QMessageBox。"""
    from ui.widgets.confirm_dialog import ConfirmDialog

    return ConfirmDialog(parent, title, body, confirm_text=confirm_text, cancel_text="取消",
                         danger=True)


#: 本页问人的三句话（Win7 排查脚本从 `confirm_dialog()` 建，不联网、不用先取数）。
#: 「重新生成复盘？」也走危险那一种（红键、缺省焦点在「取消」）：它不删数据，可要跑九次上下的模型调用、
#: 会重建 AI 待办，已复盘的也可能变成失败——点错了收不回来
_CONFIRMS = {
    "delete": (DELETE_CONFIRM_TITLE, DELETE_CONFIRM_BODY, DELETE_CONFIRM_OK),
    "finish": (FINISH_CONFIRM_TITLE, FINISH_CONFIRM_BODY, FINISH_CONFIRM_OK),
    "rerun": (RERUN_CONFIRM_TITLE, RERUN_CONFIRM_BODY, RERUN_CONFIRM_OK),
}


def confirm_dialog(parent: Optional[QWidget], which: str):
    """「删掉这场录音？」（`which="delete"`）、「现在就生成复盘？」（`"finish"`）或
    「重新生成复盘？」（`"rerun"`）那扇确认窗，与页面上真弹的是同一份字、同一种样子。
    给 `tools/win7_dialog_sweep.py` 真 exec 用。"""
    title, body, ok = _CONFIRMS[which]
    return _make_confirm(parent, title, body, ok)


def _recap_tail(m: Any, held: bool = False, running: bool = False) -> str:
    """改了目的 / 性质之后接在结果后面的那一句。只对已经整理好的场说；指向「重新生成复盘」的那一句只在那颗键
    摆出来、而且点得动时说（`can_rerun`，同 visit_detail 文件头「不许指向一颗界面上并不存在的键」）：笔记指去手机上，
    只存手机的场只说不会自动重算。那颗键摆着却灰着的两种也不指向它：`held`（上一次重新生成不确定成没成、按住着，
    复核 #127）改说可能还在跑、过几分钟刷新；`running`（这一场正在重新生成，复核 #205）改说等它跑完再看。"""
    if _s(_get(m, "status")) != "analyzed":
        return ""
    if can_rerun(m):
        if held:
            return KIND_CHANGED_HELD
        if running:
            return KIND_CHANGED_RUNNING
        return _sentence(present.KIND_CHANGED_NOTE)
    return KIND_CHANGED_NOTE_PHONE if is_note(m) else KIND_CHANGED_NO_KEY


def _upload_kind_note(filename: Any) -> str:
    """选录音类型那扇窗上的一行说明：传的是哪个文件（文件名过 `plain()`，路径不摆）。"""
    name = present.plain(Path(str(filename or "")).name)
    return f"文件：{name}" if name else ""


def upload_kind_dialog(parent: Optional[QWidget], filename: Any = "示例录音.mp3") -> ChoiceDialog:
    """上传录音时「这段录音是：当面谈话 / 电话录音」那扇窗，与 `start_upload` 真弹的是同一份字。
    给 `tools/win7_dialog_sweep.py` 真 exec 用（选文件那扇系统窗有意不打，见那个脚本的文件头）。"""
    return ChoiceDialog(parent, UPLOAD_KIND_TITLE, list(UPLOAD_KIND_OPTIONS),
                        prompt=UPLOAD_KIND_PROMPT, note=_upload_kind_note(filename))


class MeetingsActivity(PageActivity):
    page_key = "meetings"
    theme_key = "order"
    page_title = "会话记录"
    #: 建 client 的工厂（测试注入假的；None = BrainClient.from_login）。交给每一个 BrainTask
    client_factory: Optional[Callable[[], Any]] = None
    #: 测试置 False：弹窗与菜单只建不弹（按取消算）
    _exec_dialogs = True
    #: 测试置 False：删除不弹确认、直接放行（同资源页的 `_confirm_dialogs`）
    _confirm_dialogs = True
    #: 上传录音那一趟在服务器上建好了那一场（编号）。**从上传任务的线程里发**（`import_recording` 的
    #: `on_created`），跨线程自动排队送到页面上——线程里只许发这个信号，不碰任何控件
    upload_created = Signal(int)

    # ================================================================== 建

    def _build(self) -> None:
        self._list_reads = ReadGeneration()
        self._detail_reads = ReadGeneration()
        self._tr_reads = ReadGeneration()
        self._att_reads = ReadGeneration()
        self._pick_reads = ReadGeneration()
        self._tasks: set = set()
        self._items: List[Any] = []
        self._total: Optional[int] = None
        self._maybe_more = False
        self._loaded_once = False
        self._list_error: Any = None
        self._list_note: Any = None
        self._list_inflight = 0
        self._more_inflight = False
        #: 服务器上一次整页 / 加载更多回的总数（原样，没减本地已删名单）；「加载更多」拿它判两次之间变没变
        self._server_total: Optional[int] = None
        #: 「加载更多」撞上顺序变了、正在从头整段重取的趟数（这期间「加载更多」灰着）
        self._resyncing = 0
        self._customer_filter: Optional[Tuple[int, str]] = None
        #: 数据是在哪个会话指纹、哪个账号名下取的（None = 还没比过）
        self._fp: Optional[str] = None
        self._user = ""
        #: 本机身份失效的原因（空 = 有身份）。失效时数据留着，只是说出来
        self._no_identity = ""
        #: 这一页开着的时候本机登录失效了（`_check_identity` 的 lost 那一路置上，back / switched 放下）。
        #: 上传结果据此不重取、不打开那一场（复核 #126）；建页那一刻就没登录的不算（那时根本传不起来）
        self._identity_lost = False
        #: 写序号：每一场最新那一次写的序号（全页一个计数器递增，换账号清空后也不会撞号）
        self._write_counter = 0
        self._write_seq: Dict[int, int] = {}
        #: 每一场还在路上的写（序号的集合）；有写在路上时读回来的那一场按原样留着
        self._pending_writes: Dict[int, Set[int]] = {}
        #: 本地的已删名单：场次 → 删成那一刻列表读取的代次；之后发出去的读取确认它没了才划掉
        self._tombstones: Dict[int, int] = {}
        #: 轮询被哪一类错停下（空 = 没停）；下一次取成了清掉
        self._poll_halted = ""
        #: 跳过来时带的那句话：列表那一句；详情那一句带着场次（打开那一场之后才说）
        self._list_notice = ""
        self._detail_notice: Optional[Tuple[int, str]] = None
        self._entered = False
        self._view = "list"
        self._detail_mid: Optional[int] = None
        self._wanted_tab = ""
        self._detail_error: Any = None
        self._detail_note: Any = None
        self._detail_inflight = 0
        #: 状态条上那一句（`_list_note` / `_detail_note`）三种形状：
        #: ("loading", 字, tag[, 键上的字, 点了做什么]) / ("message", 字, 语气, tag, 人不在时说的) /
        #: ("error", 错, 前缀, 重试[, 结果, 语气, 编号])。loading 的后两格只有上传录音给（「停止」）；error 的后三格只有
        #: 登录失效时回来的上传结果给（`_say_while_logged_out`）；message 的 tag 是 `(_RESULT_TAG, 编号)` 的是上传 /
        #: 重新生成的结果（`_is_result`）
        self._playing: set = set()
        #: 正在下载的录音 / 资料 → 它挂的那句忙碌提示的 tag（再点一下只把那句挪到人眼前，不再发请求）
        self._play_tags: Dict[int, object] = {}
        self._opening: Dict[int, object] = {}
        #: 挂着忙碌提示、任务还没收尾的 tag
        self._busy_live: Set[object] = set()
        #: 待办：每张卡最新那一次写的序号（C22：回滚按卡判，不按场判）
        self._todo_seq: Dict[Tuple[int, int], int] = {}
        #: 开着的那一场读回来「记录不存在」（C25）：不再当它在转写，轮询不再取它
        self._detail_gone = False
        #: 整页读取还在路上时点了「加载更多」，等它回来再发（C26）
        self._more_queued = False
        self._poll_since: Optional[float] = None
        self._poll_expired = False
        self._last_confirm = None
        self._last_info = None
        self._last_menu = None

        # ---- 团队共享（只有运营管理账号摆出来；数据与「我的」分开记）----
        #: 列表那一层眼前是哪一边：mine（我的）/ team（团队共享）
        self._scope = "mine"
        self._admin = False
        self._team_items: List[Any] = []
        self._team_total: Optional[int] = None
        #: 服务器没给总数时，上一页取满了就当后面可能还有
        self._team_maybe_more = False
        self._team_loaded_once = False
        self._team_error: Any = None
        #: 团队列表状态条上那一句（形状同 `_list_note`）
        self._team_note: Any = None
        self._team_inflight = 0
        self._team_more_inflight = False
        self._team_reads = ReadGeneration()
        self._team_detail_reads = ReadGeneration()
        #: 开着的那一场共享记录（团队共享的详情）
        self._team_mid: Optional[int] = None
        self._team_detail_error: Any = None
        self._team_detail_note: Any = None
        self._team_detail_inflight = 0

        # ---- 上传录音（同一时间一段）----
        self._upload_task: Optional[BrainTask] = None
        self._upload_tag: Any = None
        #: 这一趟在服务器上建出来的那一场（建好之前是 None）
        self._upload_mid: Optional[int] = None
        #: 已经按了「停止」：之后到的进度不再把「停止」键摆回去
        self._upload_stopping = False
        #: 这一趟最后一句不是进度的话（录音其实已经到了服务器、改为直接提交那一句），结果里接着说
        self._upload_said = ""
        #: 最近一句上传进度（人再点「上传录音」把那一句挂回眼前时用）
        self._upload_progress = ""
        #: 正从这台电脑上传录音的那几场（卡片与详情标「上传中」，动作一律拒）
        self._uploading: Set[int] = set()
        #: 这一趟是哪个账号开的（`_user`）。换了账号之后结果记在上一个账号头上（见文件头「S7 复核之后」）
        self._upload_user = ""
        #: 换人时摘出来的上一个账号的结果，碰上「正在上传」连「停止」顶不得时先存在这里，这一趟收尾时接在结果前面说
        #: （`_say_carried`，复核 #209）
        self._carried_for_upload = ""

        # ---- 重新生成复盘 ----
        #: 正在看有没有转写的那几场 → 它挂的那句忙碌提示的 tag（防重：再点只把那句挪到人眼前）
        self._rerun_checking: Dict[int, object] = {}
        #: 正在重新生成的那几场 → 忙碌提示的 tag
        self._rerun_tags: Dict[int, object] = {}
        #: 正在重新生成的那几场是哪个账号发的（换回那个人时那颗键接着灰着）
        self._rerun_by: Dict[int, str] = {}
        #: 重新生成「不确定成没成」的那几场：(账号名, 编号) → (发出去那一刻的 monotonic 时刻, 那一刻的状态)。
        #: 按住期间再点不发。按账号记（复核 #123）：换账号不清，只是新账号的详情上不摆；状态是空串 = 发的时候
        #: 不知道，只等到点、不拿状态比（复核 #108 / #121）
        self._rerun_unsure: Dict[Tuple[str, int], Tuple[float, str]] = {}
        self._hold_timer = QTimer(self)
        self._hold_timer.setSingleShot(True)
        self._hold_timer.timeout.connect(self._expire_rerun_holds)

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_tick)
        self.upload_created.connect(self._on_upload_created)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(T.px(24), T.px(16), T.px(24), T.px(12))
        outer.setSpacing(0)
        outer.addStretch()
        column = QWidget()
        column.setObjectName("meetingsColumn")
        column.setMaximumWidth(T.px(_COLUMN_MAX))
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        outer.addWidget(column, stretch=1)
        outer.addStretch()

        self._stack = QStackedWidget()
        col.addWidget(self._stack)
        self._stack.addWidget(self._build_list_view())
        self._stack.addWidget(self._build_detail_view())
        self._stack.addWidget(self._build_team_detail_view())
        wire_button_cursors(self)
        self._render_list()
        self._refresh_admin()

    def _build_list_view(self) -> QWidget:
        view = QWidget()
        v = QVBoxLayout(view)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(10))

        head = QHBoxLayout()
        head.setSpacing(T.px(8))
        title = QLabel(self.page_title)
        title.setProperty("class", "pageTitle")
        head.addWidget(title)
        self._count_badge = QLabel("")
        self._count_badge.setObjectName("visitCountBadge")
        self._count_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._count_badge.hide()
        head.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        # 读屏名就叫「刷新」：轮询到点那句「稍后点「刷新」再看」指的就是它，名字得对得上
        self._refresh_btn = IconButton("refresh", "刷新：重新取会话记录", label="刷新")
        self._refresh_btn.clicked.connect(self._on_refresh_clicked)
        head.addWidget(self._refresh_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self._upload_btn = IconButton("upload", UPLOAD_TIP, label=UPLOAD_LABEL)
        self._upload_btn.clicked.connect(lambda _c=False: self.start_upload())
        head.addWidget(self._upload_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        # 「我的 / 团队共享」：只有运营管理账号摆出来（`_refresh_admin`）。沿用 base.qss 的 #segmentedTabs
        # 样式（objectName 不改，改了那一段样式就套不上）
        self._view_tabs = SegmentedTabs([("mine", SCOPE_MINE), ("team", SCOPE_TEAM)])
        self._view_tabs.set_current("mine")
        self._view_tabs.picked.connect(self.show_view)
        self._view_tabs.hide()
        head.addWidget(self._view_tabs, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        self._search = QLineEdit()
        self._search.setObjectName("visitSearch")
        self._search.setPlaceholderText(SEARCH_PLACEHOLDER)
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(T.px(160))
        self._search.setMaximumWidth(T.px(300))
        self._search.textChanged.connect(lambda _t: self._on_search_changed())
        head.addWidget(self._search, 1)
        v.addLayout(head)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(T.px(8))
        self._chips = ChoiceChips(options=present.STATUS_FILTERS, current="", clearable=False)
        self._chips.changed.connect(lambda _v: self._render_list())
        chips_row.addWidget(self._chips, 1)
        self._filter_note = QLabel("")
        self._filter_note.setObjectName("visitFilterNote")
        self._filter_note.setTextFormat(Qt.TextFormat.PlainText)     # 客户名是服务器给的
        self._filter_note.hide()
        chips_row.addWidget(self._filter_note, 0, Qt.AlignmentFlag.AlignVCenter)
        # 「清除」2026-09-26 起是一枚叉的图标键（objectName 照旧叫 visitClearFilter），读屏名仍是「清除」
        self._clear_filter = IconButton("close", "清除：不再只看这一家，列出全部记录", label="清除")
        self._clear_filter.setObjectName("visitClearFilter")
        self._clear_filter.clicked.connect(self.clear_customer_filter)
        self._clear_filter.hide()
        chips_row.addWidget(self._clear_filter, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(chips_row)

        self._hint = QLabel("")
        self._hint.setObjectName("visitSearchHint")
        self._hint.setTextFormat(Qt.TextFormat.PlainText)
        self._hint.setWordWrap(True)
        self._hint.hide()
        v.addWidget(self._hint)

        # 「我的」与「团队共享」各一块（状态条 + 列表），切换时整块换：StatePanel 自己管显隐（说话时 show、
        # 没话时 hide），只藏它本身藏不住——它一说话又自己露出来了
        self._mine_box = QWidget()
        mine = QVBoxLayout(self._mine_box)
        mine.setContentsMargins(0, 0, 0, 0)
        mine.setSpacing(T.px(10))
        self._list_state = StatePanel()
        self._list_state.login_requested.connect(self._go_login)
        mine.addWidget(self._list_state)

        self._list = VisitList()
        self._list.open_requested.connect(self.open_meeting)
        self._list.menu_requested.connect(lambda mid: self.show_card_menu(mid))
        self._list.play_requested.connect(self.play)
        self._list.more_requested.connect(self._load_more)
        mine.addWidget(self._list, 1)
        v.addWidget(self._mine_box, 1)

        self._team_box = QWidget()
        team = QVBoxLayout(self._team_box)
        team.setContentsMargins(0, 0, 0, 0)
        team.setSpacing(T.px(10))
        self._team_state = StatePanel()
        self._team_state.login_requested.connect(self._go_login)
        team.addWidget(self._team_state)
        self._team_list = ArchiveList()
        self._team_list.open_requested.connect(self.open_archive)
        self._team_list.more_requested.connect(self._load_team_more)
        team.addWidget(self._team_list, 1)
        self._team_box.hide()
        v.addWidget(self._team_box, 1)
        return view

    def _build_detail_view(self) -> QWidget:
        view = QWidget()
        v = QVBoxLayout(view)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(10))
        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        self._back_btn = QPushButton(BACK_TEXT)
        self._back_btn.setObjectName("visitBack")
        # 返回键不出按下的波纹（2026-09-26 用户点名的例外，判据在 ui/widgets/press_feedback.py）
        self._back_btn.setProperty("pressFeedback", "off")
        set_btn_role(self._back_btn, "muted")
        self._back_btn.setIcon(arrow_icon("left", token="text.secondary"))
        self._back_btn.clicked.connect(self.show_list)
        row.addWidget(self._back_btn)
        row.addStretch(1)
        self._detail_refresh = IconButton("refresh", "重新取这一场")
        self._detail_refresh.clicked.connect(self._on_detail_refresh)
        row.addWidget(self._detail_refresh)
        v.addLayout(row)

        self._detail_state = StatePanel()
        self._detail_state.login_requested.connect(self._go_login)
        v.addWidget(self._detail_state)

        d = VisitDetail()
        d.open_meeting.connect(lambda mid: self.open_meeting(mid))
        d.link_customer.connect(lambda: self._pick_customer(self._detail_mid))
        d.build_customer.connect(self._build_customer)
        d.info_requested.connect(self.open_info)
        d.play_requested.connect(lambda: self.play(self._detail_mid))
        d.copy_minutes_requested.connect(lambda: self.copy_minutes(self._detail_mid))
        d.finish_requested.connect(lambda: self.finish(self._detail_mid))
        d.rerun_requested.connect(lambda: self.rerun(self._detail_mid))
        d.delete_requested.connect(lambda: self.delete(self._detail_mid))
        d.todo_toggled.connect(self._on_todo)
        d.transcript_wanted.connect(self._load_transcript)
        d.attachments_wanted.connect(self._load_attachments)
        d.attachment_open.connect(self._open_attachment)
        self._detail = d
        v.addWidget(d, 1)
        return view

    def _build_team_detail_view(self) -> QWidget:
        """团队共享的一场（栈里第三页）：返回键、重新取、状态条、只读的总结。"""
        view = QWidget()
        v = QVBoxLayout(view)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(T.px(10))
        row = QHBoxLayout()
        row.setSpacing(T.px(6))
        self._back_team_btn = QPushButton(BACK_TO_TEAM)
        self._back_team_btn.setObjectName("visitBack")
        # 同「返回会话记录」：返回键不出按下的波纹（ui/widgets/press_feedback.py 的例外）
        self._back_team_btn.setProperty("pressFeedback", "off")
        set_btn_role(self._back_team_btn, "muted")
        self._back_team_btn.setIcon(arrow_icon("left", token="text.secondary"))
        self._back_team_btn.clicked.connect(self.show_team_list)
        row.addWidget(self._back_team_btn)
        row.addStretch(1)
        self._team_detail_refresh = IconButton("refresh", "重新取这一场共享记录")
        self._team_detail_refresh.clicked.connect(self._on_team_detail_refresh)
        row.addWidget(self._team_detail_refresh)
        v.addLayout(row)

        self._team_detail_state = StatePanel()
        self._team_detail_state.login_requested.connect(self._go_login)
        v.addWidget(self._team_detail_state)

        self._team_detail = ArchiveDetailView()
        self._team_detail.copy_requested.connect(self.copy_summary)
        v.addWidget(self._team_detail, 1)
        return view

    # ================================================================== 生命周期

    def on_enter(self, params: Optional[dict] = None) -> str:
        """进页：真换了账号就清空重取（身份失效只说原因、不清）；参数交给 apply_params；参数没发起
        读取的，列表（与开着的那一场）安静地重取一遍——进页就是现取，和手机上保持同一份。"""
        self._entered = True
        self._check_identity()
        # 上一趟留下的动作结果（「已删除这场录音」之类）与跳过来时带的话不跟着人到下一趟；正在下载的那句留着。
        # 人不在的时候才回来的结果（C38：写完时页面已经离开 / 单独窗口已经关了）这一趟接着说，下一趟再摘
        for attr in ("_list_note", "_team_note"):
            note = getattr(self, attr)
            if note is not None and note[0] == "message":
                setattr(self, attr, note[:4] + (False,) if len(note) > 4 and note[4] else None)
        for attr in ("_detail_note", "_team_detail_note"):
            note = getattr(self, attr)
            if note is not None and note[0] == "message" and len(note) > 4 and note[4]:
                setattr(self, attr, note[:4] + (False,))
        self._list_notice = ""
        self._detail_notice = None
        # 挂着的「正在……」已经没有任务在跑（收尾没送到）：摘掉，不让它一直转、压住后面的错（C21）
        for attr in ("_list_note", "_detail_note"):
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and note[2] not in self._busy_live:
                setattr(self, attr, None)
        # 新的一趟：上一趟盯满时限停下的轮询重新计时接着盯（C6：不一声不响地停着）；那句「先停下」摘掉（C23）
        self._poll_expired = False
        self._drop_poll_note()
        list_gen = self._list_reads.value
        detail_gen = self._detail_reads.value
        team_gen = self._team_reads.value
        team_detail_gen = self._team_detail_reads.value
        said = self.apply_params(params) if params else ""
        if self._scope == "team":
            # 团队共享那一边：进页同样现取（眼前这一边；「我的」切过去时再取）
            if self._team_reads.value == team_gen:
                self._load_team(quiet=bool(self._team_items), keep_note=True)
            if self._view == "team_detail" and self._team_detail_reads.value == team_detail_gen:
                self._load_team_detail(quiet=self._team_detail.detail() is not None)
        elif self._list_reads.value == list_gen:
            # 手上一场都没有时这次取数不安静（说「正在取」），但状态条上那句留着：上面已经把上一趟的旧话
            # 摘过了，剩下的是人不在的时候才回来的结果——删掉的正好是最后一场时，原先在这里被一并清掉
            self._load_list(quiet=bool(self._items), keep_note=True)
        if self._view == "detail" and self._detail_reads.value == detail_gen:
            self._load_detail(quiet=self._detail.meeting() is not None)
        self._sync_poll()
        self._render_team()
        return said

    def on_leave(self) -> None:
        """离开：读的结果作废（回来会重取）、停轮询。写的结果照样交代（BrainTask 由模块握着）。"""
        self._entered = False
        self._more_queued = False
        self._list_reads.bump()
        self._detail_reads.bump()
        self._pick_reads.bump()
        self._team_reads.bump()
        self._team_detail_reads.bump()
        self._stop_poll()
        self._render_more()
        self._render_team_more()

    def refresh(self) -> None:
        """重取眼前这一边：「我的」是列表 + 开着的那一场（人点了刷新，停下的轮询重新盯）；
        团队共享是共享列表（从第一页取起）+ 开着的那一场共享记录。"""
        if self._scope == "team":
            # 「我的」那边的一场不会开在团队共享底下（`open_meeting` 先切回「我的」），这里只有共享那两样
            self._load_team(quiet=bool(self._team_items))
            if self._view == "team_detail" and self._team_mid is not None:
                self._load_team_detail(quiet=self._team_detail.detail() is not None)
            return
        self._poll_expired = False
        self._drop_poll_note()
        self._load_list(quiet=bool(self._items))
        if self._view == "detail" and self._detail_mid is not None:
            self._load_detail(quiet=self._detail.meeting() is not None)

    def on_identity_changed(self) -> None:
        """设置页每次露面、登录 / 登出之后都会调（壳层 `refresh_identity`）。

        - 会话指纹没变：什么都不做（C1：原先照旧清空，进一次设置页会话记录就被重置）；
        - 真换了账号（新旧账号名都不为空并且不同）：清空全部数据，进过这一页的话马上按新账号重取；
        - 本机身份失效（账号名为空）：数据留着，状态条上说原因；
        - 同一个人重新登录回来：划掉那句原因，进过这一页的话接着安静地刷新。

        按新账号重取列表时，手上一场都没有（这次取数不安静）也只留**这两种**话（复核 #204：原先见 message 就留，
        登录失效时点「上传录音」回的「上传不了：还没登录」登录回来也留着，成了假话）：换了账号时 `_reset_data` 已经把
        旧话清掉了，剩下的只会是刚说的——「上一个账号的录音还在上传」（`_upload_after_switch`，页面一直露着时原先当场
        被摘掉，复核 #109）或上一个账号登录失效期间回来的结果（复核 #209）；同一个人登录回来时，只留带 `_RESULT_TAG` 的
        上传 / 重新生成结果（`_check_identity` 刚从身份失效那句里摘出来的一句话，复核 #126；登录着的时候没成的那一句
        `_result_failure` 也由它换成这种，五次复核——原先是错、不留，列表空着时这次取数一清就没了）。留下的话也盖不住这次
        取数没成：`_render_list_state` 把原因连「重试」接在它后面说。手上有记录时这次取数是安静的、不碰状态条，
        所以「上传不了：还没登录」那一句另带 `_CANT_UPLOAD_TAG`，由 `_check_identity` 的 back 那一路直接摘掉
        （四次复核 F3）。
        """
        state = self._check_identity()
        if state not in ("switched", "back") or not self._entered:
            return
        if self._scope == "team":
            self._load_team(quiet=bool(self._team_items))
            if self._view == "team_detail" and self._team_mid is not None:
                self._load_team_detail(quiet=self._team_detail.detail() is not None)
        else:
            note = self._list_note
            keep = note is not None and note[0] == "message" and (state == "switched" or _is_result(note))
            self._load_list(quiet=bool(self._items), keep_note=keep)
        if self._view == "detail" and self._detail_mid is not None:
            self._load_detail(quiet=self._detail.meeting() is not None)
        self._sync_poll()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_poll()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._stop_poll()
        super().hideEvent(event)

    @staticmethod
    def _identity() -> Tuple[str, str, str]:
        """(会话指纹, 账号名, 没有身份的原因)。有身份时第三项是空串。"""
        from bll.brain.errors import NO_SESSION_MSG
        from bll.brain.session import READ_FAILED_MSG

        try:
            from bll.brain.session import current_session, fingerprint_of

            token, user, why = current_session()
            token, user = str(token or ""), str(user or "").strip()
            return fingerprint_of(token, user), user, ("" if token else (str(why or "").strip()
                                                                       or NO_SESSION_MSG))
        except Exception as exc:  # noqa: BLE001 - 取不到身份不该让页面起不来
            _log(f"取本机身份出错：{type(exc).__name__}")
            return "", "", READ_FAILED_MSG

    def _check_identity(self) -> str:
        """和「数据是在哪个身份下取的」比一下。返回 first / same / switched / lost / back。

        判据（C1，同客户页 B1 的口径）：指纹一样 = same，什么都不做；新旧账号名**都不为空并且不同**
        才算换了人（switched，清空）；现在没身份 = lost（数据留着、说原因、停轮询）；其余（同一个人
        重新登录、令牌换了）= back（划掉那句原因）。
        """
        fp, user, why = self._identity()
        if self._fp is None:
            self._fp, self._user, self._no_identity = fp, user, why
            self._refresh_admin()
            return "first"
        if fp == self._fp:
            return "same"
        # 是不是管理员只会随指纹一起变（换人、失效、重新登录），所以只在指纹变了的四路里重判
        old_user = self._user
        self._fp = fp
        if old_user and user and user != old_user:
            # 先登出、再登另一个账号（复核 #209）：登录失效期间回来的上传 / 重新生成结果是上一个账号的，
            # `_reset_data` 会把它们一并清掉——先摘出来，换完再记在「上一个账号（名字）」头上说
            carried = self._results_to_carry(old_user) if self._identity_lost else None
            self._reset_data()
            self._user, self._no_identity = user, why
            self._identity_lost = False
            self._refresh_admin()
            self._show_rerun_state()
            self._upload_after_switch()
            if carried is not None:
                self._say_carried(*carried)
            return "switched"
        self._refresh_admin()
        if why:
            self._no_identity = why
            self._identity_lost = True
            self._poll_halted = "no_session"          # 取也是同样的错：轮询停着，登录回来再盯
            self._stop_poll()
            err = BrainError("no_session", why)
            kept = bool(self._items) or self._detail.meeting() is not None
            prefix = IDENTITY_LOST_PREFIX if kept else IDENTITY_LOST_BARE
            self._list_note = self._logged_out_note(err, prefix, self._list_note)
            self._list_notice = ""
            if self._view == "detail" and self._detail_mid is not None:
                self._detail_note = self._logged_out_note(err, prefix, self._detail_note)
                self._detail_notice = None
            # 团队共享那一边同样说（人可能正看着它）；手上那份也留着
            team_prefix = IDENTITY_LOST_PREFIX if self._team_items else IDENTITY_LOST_BARE
            self._team_note = ("error", err, team_prefix, None)
            if self._view == "team_detail" and self._team_mid is not None:
                self._team_detail_note = ("error", err, IDENTITY_LOST_PREFIX
                                          if self._team_detail.detail() is not None
                                          else IDENTITY_LOST_BARE, None)
            self._render_list_state()
            self._render_detail_state()
            self._render_team_state()
            self._render_team_detail_state()
            return "lost"
        if user:
            self._user = user
        self._no_identity = ""
        self._identity_lost = False
        self._poll_halted = ""
        note = self._list_note
        if note is not None and note[0] == "message" and len(note) > 3 and note[3] == _CANT_UPLOAD_TAG:
            self._list_note = None                  # 「上传不了：还没登录」这时已经是假话（四次复核 F3 / #204 (b)）
        for attr in ("_list_note", "_detail_note", "_team_note", "_team_detail_note"):
            note = getattr(self, attr)
            if note is None or note[0] != "error":
                continue
            got = _result_of(note)
            if got is not None:
                # 上传 / 重新生成的结果留着，记成带 `_RESULT_TAG` 的一句（`on_identity_changed` 按它留，复核 #204）：
                # 登录失效时回来的接在身份失效那句前面（`_say_while_logged_out`），那半句划掉；登录着的时候没成的那一句
                # （`_result_failure`）摘掉它的键——那时是「去设置登录」的话，人刚登录回来，那颗键已经是假话（五次复核）
                text, tone, mid = got
                setattr(self, attr, self._message(text, tone, (_RESULT_TAG, mid), away=True))
            elif len(note) > 2 and str(note[2]).endswith(_IDENTITY_PREFIXES):
                setattr(self, attr, None)
        # 登录失效那一句顶掉了「正在上传」（连「停止」）：同一个人回来、状态条空着，就挂回去（复核 #126）
        if self.upload_running() and not self._is_other(self._upload_user) and self._list_note is None:
            self._panel_busy(None, self._upload_line(), self._upload_tag, **self._upload_stop_action())
        self._sync_upload_btn()
        self._render_list_state()
        self._render_detail_state()
        self._render_team_state()
        self._render_team_detail_state()
        return "back"

    def _reset_data(self) -> None:
        for gen in (self._list_reads, self._detail_reads, self._tr_reads, self._att_reads,
                    self._pick_reads, self._team_reads, self._team_detail_reads):
            gen.bump()
        self._clear_team_data()
        self._team_mid = None
        self._team_detail_error = None
        self._team_detail_note = None
        self._team_detail.clear()
        # 换了人：回到「我的」（新账号是不是管理员，末尾 `_refresh_admin` 重判）
        self._set_scope("mine")
        # 还在传的那一段照样传完、结果照样说（写不丢）；只是新账号的列表上不再标它（`_upload_after_switch`
        # 按新账号是不是开这一趟的那个人再定怎么说）
        self._uploading = set()
        self._detail.set_uploading(())
        # 正在跑、按住的那几场是上一个账号的：详情上先全放开（新账号看不到它们）；记录不清——按账号记着
        # （`_rerun_unsure` 的键带账号名，复核 #123），换回那个人时 `_show_rerun_state` 再摆回去，计时器照走
        self._detail.set_rerun_busy(False)
        self._detail.set_rerun_held(False)
        self._items = []
        self._total = None
        self._server_total = None
        self._maybe_more = False
        self._loaded_once = False
        self._list_error = None
        self._list_note = None
        self._list_notice = ""
        self._customer_filter = None
        self._detail_mid = None
        self._detail_error = None
        self._detail_note = None
        self._detail_notice = None
        self._wanted_tab = ""
        self._write_seq = {}
        self._todo_seq = {}
        self._pending_writes = {}
        self._tombstones = {}
        self._poll_halted = ""
        self._detail_gone = False
        self._more_queued = False
        self._detail.clear()
        self._view = "list"
        self._stack.setCurrentIndex(0)
        self.back_state_changed.emit()
        self._stop_poll()
        self._poll_expired = False
        self._render_list()
        self._render_detail_state()
        self._render_team()
        self._render_team_detail_state()
        self._refresh_admin()

    def _clear_team_data(self) -> None:
        """团队共享列表那一份数据清空（换账号、换客户筛选时）。不动开着的那一场共享记录。"""
        self._team_items = []
        self._team_total = None
        self._team_maybe_more = False
        self._team_loaded_once = False
        self._team_error = None
        self._team_note = None

    def _results_to_carry(self, old_user: str) -> Optional[Tuple[str, str]]:
        """先登出、再换成别的账号（复核 #209）：登录失效期间回来的上传 / 重新生成结果，换成「上一个账号（名字）的
        记录 #N：…」重新说的那句话与语气；一句都没有返回 None。

        只摘结果（`_result_of` 认得出的）：列表 / 详情上的七格 error（第五、六格是结果与语气，第七格是编号——登录失效时
        回来的、登出那一刻正说着的，连同登录着的时候没成的那一句 `_result_failure`，五次复核），以及带 `_RESULT_TAG` 的
        message。身份失效那句、盯满时限那句、登录失效时点「上传录音」回的「上传不了」都不是结果，不带过去。
        带过去的只说一句、不摆键（同 #110：上一个账号的「去设置登录」救不了它的那一趟）。
        「不确定成没成」那句换成 `RERUN_OTHER_UNSURE`：原话说「这一场的键先停几分钟」，新账号没有那颗键。"""
        who = self._other_account(old_user)
        lines: List[str] = []
        warn = False
        for note in (self._list_note, self._detail_note):
            got = _result_of(note)
            if got is None:
                continue
            text, tone, mid = got
            if text == RERUN_UNSURE:
                text = RERUN_OTHER_UNSURE
            line = _sentence(who + (f"的记录 #{mid}：" if isinstance(mid, int) else "：") + text)
            if line not in lines:
                lines.append(line)
                warn = warn or tone == "warn"
        if not lines:
            return None
        return "".join(lines), ("warn" if warn else "info")

    @staticmethod
    def _logged_out_note(err: Any, prefix: str, old: Any) -> tuple:
        """登录失效那一句（连「去设置登录」）。状态条上原来正说着一句上传 / 重新生成的结果（人不在的时候说的也算）时
        不整句顶掉，接在它前面、记成七格（同 `_say_while_logged_out`，四次复核 F3）：原先顶掉之后，登录回来、换账号
        都找不回那句结果。没成的那一句（`_result_failure`）同样算结果（五次复核：原先是四格、认不出，照样被顶掉），
        它自己的键让给身份失效那一句的「去设置登录」。"""
        got = _result_of(old)
        if got is None:
            return ("error", err, prefix, None)
        text, tone, mid = got
        return ("error", err, _sentence(text) + prefix, None, text, tone, mid)

    def _say_carried(self, text: str, tone: str) -> None:
        """换了账号之后，把上一个账号的结果说在新账号的列表上（一句 warn / info、**不摆键**，同 #110）。
        `_upload_after_switch` 刚说了一句（「上一个账号的录音还在上传」）就接在它前面；它挂回的是「正在上传」连
        「停止」（换回了开那一趟的人）时不能顶掉那一句：先放在跳过来带的那句话的位置上与它并排说，再记进
        `_carried_for_upload`，那一趟收尾时接在它的结果前面（`_on_upload_finished`）——跳过来带的那句话离开页面就摘，
        只放在那儿的话，人从设置页回来时它就没了。"""
        now = self._list_note
        if self._is_upload_note(now):
            self._list_notice = text
            self._carried_for_upload = _sentence(text)
            self._render_list_state()
            return
        if now is not None and now[0] == "message":
            text = text + now[1]
            tone = "warn" if "warn" in (tone, now[2]) else tone
        # 不带 `_RESULT_TAG`：它已经是「上一个账号」的话了，再换一次账号不该再套一层「上一个账号（新的这个）」；
        # 记成「人不在的时候说的」：换账号常常是进页那一下才发现的，别让紧接着的摘旧话当场摘掉（六次复核）
        self._list_say(text, tone, away=True)

    # ================================================================== 团队共享：谁看得到、切哪一边

    def _detect_admin(self) -> bool:
        """这台机器上登录的是不是运营管理账号（以本机令牌为准）。与客户页 `_detect_admin` 同一句判据：
        `via == "cloud" and can("admin")`——服务器的 archive 只给 admin 读，别人摆出来也是 403。"""
        try:
            from bll.auth.service import current_identity

            ident = current_identity()
            return getattr(ident, "via", "") == "cloud" and bool(ident.can("admin"))
        except Exception as exc:  # noqa: BLE001 - 判不出来就当不是管理员（少摆一个入口，不多摆一个会 403 的）
            _log(f"读本机身份出错：{type(exc).__name__}")
            return False

    def _refresh_admin(self) -> None:
        """重判是不是管理员：「我的 / 团队共享」那一排只给管理员摆；不是管理员了还停在团队共享，退回「我的」
        （不顺手取数：下一次进页 / 刷新时再取）。"""
        self._admin = bool(self._detect_admin())
        self._view_tabs.setVisible(self._admin)
        if not self._admin and self._scope == "team":
            self.show_view("mine", load=False)

    def _set_scope(self, key: str) -> None:
        """只换界面：哪一块露着、页签亮哪一段、搜索框提示、状态筛选摆不摆。不取数、不离开详情。"""
        team = key == "team"
        self._scope = "team" if team else "mine"
        self._view_tabs.set_current(self._scope)
        self._mine_box.setVisible(not team)
        self._team_box.setVisible(team)
        self._chips.setVisible(not team)            # 共享记录没有状态可筛
        self._search.setPlaceholderText(TEAM_SEARCH_PLACEHOLDER if team else SEARCH_PLACEHOLDER)

    def show_view(self, key: str, *, load: bool = True) -> None:
        """切到「我的」（`mine`）或「团队共享」（`team`）。不是管理员一律是「我的」。开着详情时先回列表。

        `load`：切过去那一边还没取过就取；取过了、而且是从另一边切过来的，安静地重取一遍（进页就是现取）。"""
        want = "team" if key == "team" and self._admin else "mine"
        changed = want != self._scope
        self._back_to_lists()
        self._set_scope(want)
        if load:
            if want == "team":
                if not self._team_loaded_once and not self._team_inflight:
                    self._load_team()
                elif changed:
                    self._load_team(quiet=True)
            elif not self._loaded_once and not self._list_inflight:
                self._load_list()
            elif changed:
                self._load_list(quiet=True)
        self._render_list()
        self._render_team()
        self._sync_poll()
        self.back_state_changed.emit()

    def current_scope(self) -> str:
        return self._scope

    def _back_to_lists(self) -> None:
        """开着一场（我的 / 团队共享）时回到列表那一层。"""
        if self._view == "detail":
            self.show_list()
        elif self._view == "team_detail":
            self.show_team_list()

    # ================================================================== 动作契约

    def apply_params(self, params: dict) -> str:
        """认这几个键（都回中文实话）：

        - `meeting_id`（+ 可选 `tab`：review / outline / attachments / note 或它们的中文）→ 打开那一场；
        - `customer_id`（+ 可选 `customer_name` / `name`）→ 只列这家客户名下的记录（服务器端筛）；
        - `keyword` → 填进搜索框（只在已加载的里搜）；`status` → 状态筛选；
        - `notice` → 一句话（客户页建档并关联之后带过来的）：说在当前视图的状态条上、返回值里也带上；
          和 `meeting_id` 一起给时，打开那一场之后再说；
        - `team: True`（+ 可选 `customer_id`）→ 切到「团队共享」（客户页「去团队共享看」带过来的）；
          不是运营管理账号就照实说、不切：只给 `team` 时一个请求都不发，带着 `customer_id` 时改列他自己录的
          这家的记录（那一句 `TEAM_NOT_ADMIN` 说的正是这个）；管理员同时给了 `meeting_id` 的，那一场是「我的」
          那边的（`open_meeting` 会切回「我的」），不先切团队共享、不白取一次共享列表，照实说一句没切
          （`TEAM_SKIPS_FOR_OPEN`，复核 #112；客户筛选落在「我的」上）；
        - `focus: "upload"` → 上传录音：不用弹窗就能判的（没登录、断网、已有一段在传）当场回实话；能往下走时
          选文件窗**排到事件循环下一轮再弹**（`QTimer.singleShot(0)`，同整理页 `pick_order_file`，复核 #215）——
          这里还在壳层切页那一串调用里，当场 exec 会把导航卡在半路、调用方拿不到返回值，所以当场回的是
          `UPLOAD_PICKER_QUEUED`，选没选、传没传由状态条说。眼下没有哪个入口会带这个参数进来（AI 的 `open_page`
          只带页面名），留着是给以后的入口的。上传的是自己的记录、结果说在「我的」列表上：同时给了 `team` /
          `meeting_id` 的，不先切到团队共享、不先打开那一场，照实说一句没切 / 没打开（客户筛选照样落在「我的」上）。

        编号认得整数与整数字符串（"12"）；认不出的说出来（「记录编号「abc」认不出」），不静默丢掉。
        """
        if not isinstance(params, dict) or not params:
            return f"已打开「{self.page_title}」页"
        said: List[str] = []
        why = self._offline_reason()
        upload = _s(params.get("focus")) == "upload"
        if upload and (self._scope == "team" or self._view != "list"):
            # 先回「我的」列表（不取数）：下面的 notice、客户筛选都落在上传结果要说的那一边
            self.show_view("mine", load=False)
        raw_notice = params.get("notice")
        notice = present.plain(raw_notice) if isinstance(raw_notice, str) else ""
        raw_mid = params.get("meeting_id")
        mid = _int(raw_mid)
        if notice:
            said.append(notice)
            if mid is None or upload:
                self._show_notice(notice)
        raw_cid = params.get("customer_id")
        cid = _int(raw_cid)
        team = False
        if params.get("team"):
            self._refresh_admin()
            if not self._admin:
                said.append(TEAM_NOT_ADMIN)
            elif upload:
                said.append(UPLOAD_SKIPS_TEAM)
            elif mid is not None:
                # 要打开的那一场是「我的」那边的：切过去马上又被 `open_meeting` 切回来，「正在列团队共享」是假话
                said.append(TEAM_SKIPS_FOR_OPEN.format(mid=mid))
                if cid is not None and self._scope == "team":
                    # 换客户筛选只重取眼前那一边：先回「我的」，筛选落在要打开的那一边，不白取一次共享列表
                    self.show_view("mine", load=False)
            else:
                team = True
                if cid is None:
                    self.show_view("team")
                    said.append(f"列不出团队共享的记录：{why}" if why else "正在列团队共享的记录……")
        if cid is not None:
            name = present.plain(_s(params.get("customer_name")) or _s(params.get("name")))
            label = name or f"客户 #{cid}"
            if team:
                # 先只换界面到团队共享、不取；筛选一换，就只取团队共享那一边（「我的」切过去时再取）
                self.show_view("team", load=False)
                self.set_customer_filter(cid, name)
                said.append(f"列不出「{label}」名下的团队共享记录：{why}" if why
                            else f"正在列「{label}」名下的团队共享记录……")
            else:
                self.set_customer_filter(cid, name)
                said.append(f"列不出「{label}」名下的记录：{why}" if why
                            else f"正在列「{label}」名下的记录……")
        elif _given(raw_cid):
            shown = _echo(raw_cid)
            said.append((f"客户编号「{shown}」认不出" if shown else "客户编号认不出")
                        + "，没按客户筛")
        if isinstance(params.get("keyword"), str):
            kw = params["keyword"].strip()
            self._search.setText(kw)
            in_team = self._scope == "team"
            n = len(self._team_items) if in_team else len(self._items)
            loaded = self._team_loaded_once if in_team else self._loaded_once
            shown_kw = present.plain(kw)
            if not kw:
                said.append("已清空会话记录的搜索框")
            elif loaded:
                said.append(f"已在会话记录里搜「{shown_kw}」（只搜已加载的 {n} 场）")
            elif why:
                # C7：断网 / 没登录时列表根本取不回来，不说「还在取」
                said.append(f"列表没取回来：{why.rstrip('。')}；关键词「{shown_kw}」已填好，取回来后按它筛")
            else:
                said.append(f"已在会话记录里搜「{shown_kw}」（列表还在取，取回来就按它筛）")
        status = params.get("status")
        if isinstance(status, str):
            labels = dict(present.STATUS_FILTERS)
            if status.strip() in labels:
                self._chips.set_value(status.strip())
                self._render_list()
                said.append(f"状态筛选换成「{labels[status.strip()]}」")
            else:
                said.append(f"认不得状态「{status}」，可选："
                            + "、".join(lab for _v, lab in present.STATUS_FILTERS))
        tab = params.get("tab")
        if mid is not None and upload:
            said.append(UPLOAD_SKIPS_OPEN.format(mid=mid))
        elif mid is not None:
            self.open_meeting(mid, _s(tab) if isinstance(tab, str) else "")
            if notice:
                self._detail_notice = (mid, notice)
                self._render_detail_state()
            said.append(f"打不开记录 #{mid}：{why}" if why else f"正在打开记录 #{mid}……")
        elif _given(raw_mid):
            shown = _echo(raw_mid)
            said.append(f"记录编号「{shown}」认不出" if shown else "记录编号认不出")
        elif isinstance(tab, str) and tab.strip():
            if self._view == "detail" and self._detail.set_tab(tab):
                said.append(f"已切到「{TAB_LABELS.get(self._detail.current_tab(), '')}」页签")
            else:
                said.append("现在没有打开哪一场，或者这一场没有那个页签")
        if upload:
            # 放在最后：筛选、关键词先落定，再弹选文件窗
            said.append(self._upload_from_params())
        return "".join(_sentence(s) for s in said) if said else f"已打开「{self.page_title}」页"

    def _upload_from_params(self) -> str:
        """`focus: "upload"` 那一步（复核 #215）：不用弹窗就能判的当场判、当场回；能往下走就把 `start_upload`
        排到事件循环下一轮（它再判一遍：这中间可能已经有人点了「上传录音」），回 `UPLOAD_PICKER_QUEUED`。
        测试置 `_exec_dialogs = False` 时不排（同整理页），照 `start_upload` 在那种情形下的说法回。"""
        refused = self._upload_refusal()
        if refused:
            return refused
        if not self._exec_dialogs:
            return "（没弹选文件窗）" + UPLOAD_NO_FILE
        QTimer.singleShot(0, lambda: self.start_upload())
        return UPLOAD_PICKER_QUEUED

    def _offline_reason(self) -> str:
        """现在去取一定取不到的原因（本进程断网 / 没登录）；取得到返回空串。注入了 client 工厂时不判。"""
        if self.client_factory is not None:
            return ""
        try:
            from bll.brain.client import network_blocked
            from bll.brain.session import current_session

            blocked = network_blocked()
            if blocked:
                return blocked
            token, _user, why = current_session()
            return "" if token else why
        except Exception as exc:  # noqa: BLE001
            _log(f"判登录状态出错：{type(exc).__name__}")
            return ""

    # ================================================================== 任务

    def _start(self, task: BrainTask) -> BrainTask:
        self._tasks.add(task)
        task.finished.connect(lambda t=task: self._tasks.discard(t))
        task.start()
        return task

    def _task(self, job: Callable[..., Any], label: str, *, writes: bool = False,
              quit_note: str = "") -> BrainTask:
        """`quit_note`：它还在跑时退出，确认框说的那句（空 = 缺省那句「会等它做完」，见 brain_tasks 文件头）。"""
        return BrainTask(job, label=label, writes=writes, quit_note=quit_note,
                         client_factory=self.client_factory)

    def wait_idle(self, ms: int = 3000) -> bool:
        """测试钩子：等本页发出去的任务都跑完、信号都送到（跑完又接着发的也等）。超时返回 False。"""
        app = QApplication.instance()
        timer = QElapsedTimer()
        timer.start()
        quiet_rounds = 0
        while quiet_rounds < 3:
            if app is not None:
                app.processEvents()
            live = [t for t in list(self._tasks) if not t.isFinished()]
            if live:
                quiet_rounds = 0
                for t in live:
                    t.wait(10)
            else:
                quiet_rounds += 1
            if timer.elapsed() > ms:
                return False
        if app is not None:
            for _ in range(3):
                app.processEvents()
        return not [t for t in list(self._tasks) if not t.isFinished()]

    # ================================================================== 列表

    def _load_list(self, *, quiet: bool = False, limit: Optional[int] = None,
                   resync: bool = False, keep_note: bool = False) -> None:
        """从头取一页。`quiet`：手上有东西时不说「正在取」、不清掉动作结果，limit 至少是已有条数。
        `limit` 指定取几场；`resync`：「加载更多」撞上顺序变了、从头整段重取（见 `_on_more_loaded`）。
        `keep_note`：不安静地取，但状态条上那句话留着（进页时用：该摘的 `on_enter` 已经摘过了，
        剩下的是人不在的时候才回来的结果，C38）。「正在上传」那一句这里一律留着：「停止」键只挂在它上面，
        刷新、换客户筛选、列表空着时刷新都走到这里（摘它的是上传收尾、换账号与 `_halt_on_fatal`）。

        服务器一次最多给 `_limit_max()` 场（C1 / C20）：要的比它多时，整段重取分几段取完再拼；
        安静重取先取头那一段——头那一段解释得了总数的变化，就按编号并进手上那份（`_merge_head`），
        排在后面的留着；解释不了，同一趟里把后面的也分段重读完（`_list_head_checked`）。"""
        s = _settings()
        cap = _limit_max()
        page_size = min(int(s.meeting_page_size), cap)
        if limit is None:
            limit = max(page_size, len(self._items)) if quiet else page_size
        want = max(1, int(limit))
        cid = self._customer_filter[0] if self._customer_filter else None
        gen = self._list_reads.next()
        if not quiet:
            self._list_error = None
            if not keep_note and not self._is_upload_note(self._list_note):
                self._list_note = None
        self._list_inflight += 1
        n = want
        if want <= cap:
            job = lambda c, _cancel, _progress: c.list_meetings(customer_id=cid, limit=n, offset=0)  # noqa: E731
        elif resync:
            job = lambda c, _cancel, _progress: _list_in_segments(c, cid, n, cap)  # noqa: E731
        else:
            # 手上那份的样子在这一刻拍下来交给线程（线程里不碰页面的字段）
            known = tuple(_get(m, "id") for m in self._items)
            tomb = frozenset(self._tombstones)
            base = self._server_total
            job = lambda c, _cancel, _progress: _list_head_checked(  # noqa: E731
                c, cid, n, cap, base, known, tomb)
        task = self._task(job, "取会话记录")
        task.done.connect(lambda r, e, g=gen, n_=n, k=cap: self._on_list_result(g, r, e, n_, k))
        task.finished.connect(self._on_list_finished)
        if resync:
            self._resyncing += 1
            task.finished.connect(self._on_resync_finished)
            self._render_more()
        self._start(task)
        self._render_list_state()

    def _on_resync_finished(self) -> None:
        self._resyncing = max(0, self._resyncing - 1)
        self._render_more()

    def _on_list_result(self, gen: int, result: Any, err: Any, want: int, cap: int) -> None:
        """整页读取回来了。安静重取那条（`_list_head_checked`）回的是 (这一页, 是不是只取了头那一段)，
        别的两条回的就是这一页。只取了头那一段时，「取满没有」按头那一段的大小判。"""
        if isinstance(result, tuple):
            page, head_only = result
        else:
            page, head_only = result, False
        self._on_list_loaded(gen, page, err, cap if head_only else want, bool(head_only))

    def _on_list_loaded(self, gen: int, result: Any, err: Any, limit: int,
                        head_only: bool = False) -> None:
        if not self._list_reads.is_current(gen):
            return
        if err is not None:
            self._list_error = err
            self._halt_on_fatal(err)
            self._render_list()
            return
        self._list_error = None
        self._poll_halted = ""
        raw = list(getattr(result, "items", None) or [])
        # 只取了头那一段、而且取满了：服务器上后面还有，手上排在后面的接着摆（C1）。没取满 = 头那一段
        # 就是全部，照常整个换掉。只重读了头那一段时，已删名单不能拿「没列出来」当服务器确认删了
        head = head_only and len(raw) >= limit
        items, dropped = self._drop_tombstoned(raw, confirm_gen=None if head else gen)
        items = self._keep_pending(items)
        self._items = self._merge_head(items) if head else items
        total = getattr(result, "total", None)
        # 只换了头那一段时也照记新总数：能走到只换头，是头那一段已经解释得了总数的变化（线程里
        # `_head_explains` 判过），手上那份与这个总数对得上；解释不了的那种已经整段重读过了
        self._server_total = total
        self._total = None if total is None else max(0, int(total) - dropped)
        self._maybe_more = total is None and (self._maybe_more if head else len(raw) >= limit)
        self._loaded_once = True
        self._release_holds_if_changed(self._items)
        if not self._has_transcribing_items():
            self._drop_poll_note(detail=False)
        if self._customer_filter and not self._customer_filter[1]:
            name = next((present.plain(_get(m, "customer_name")) for m in self._items
                         if _get(m, "customer_id") == self._customer_filter[0]
                         and present.plain(_get(m, "customer_name"))), "")
            if name:
                self._customer_filter = (self._customer_filter[0], name)
        self._render_list()
        self._sync_poll()

    def _drop_tombstoned(self, items: List[Any], *, confirm_gen: Optional[int] = None
                         ) -> Tuple[List[Any], int]:
        """滤掉本地已删名单里的场（C2）。`confirm_gen`：这一次整页读取的代次——删成之后才发出去的
        整页读取里没有它了，就算服务器也确认它没了，从名单上划掉。返回 (留下的, 滤掉了几场)。"""
        if not self._tombstones:
            return items, 0
        if confirm_gen is not None:
            ids = {_get(m, "id") for m in items}
            for mid, tomb_gen in list(self._tombstones.items()):
                if confirm_gen > tomb_gen and mid not in ids:
                    del self._tombstones[mid]
        kept = [m for m in items if _get(m, "id") not in self._tombstones]
        return kept, len(items) - len(kept)

    def _keep_pending(self, items: List[Any]) -> List[Any]:
        """有写在路上的那几场，读回来的可能是写之前的样子：按手上现在的样子留着，等写回来再取（C3）。"""
        if not self._pending_writes:
            return items
        now = {_get(m, "id"): m for m in self._items}
        return [now.get(_get(m, "id"), m) if self._pending_writes.get(_get(m, "id")) else m
                for m in items]

    def _merge_head(self, head: List[Any]) -> List[Any]:
        """安静重取只取回了头那一段（手上超过服务器一次给的上限，C1）：按编号并进手上那份。

        手上那份里**最后一场也在头那一段里的**，它后面的原样接在后头（那些更早的没重读，按上一次的
        样子摆）；它前面、而头那一段里已经没有的，是服务器上删掉 / 挪走了的，不接。头那一段和手上
        一场都对不上（手机上一下子新录了一大批）：手上的整个接在后头。
        走到这里之前线程里已经判过「后面那一截没动过」（`_head_explains`），动过的整段重读了、不走这里。"""
        ids = {_get(m, "id") for m in head}
        anchor = -1
        for i, m in enumerate(self._items):
            if _get(m, "id") in ids:
                anchor = i
        tail = [m for m in self._items[anchor + 1:] if _get(m, "id") not in ids]
        return list(head) + tail

    def _on_list_finished(self) -> None:
        self._list_inflight = max(0, self._list_inflight - 1)
        if self._more_queued and self._list_inflight == 0 and not self._resyncing:
            # 人在整页读取回来之前点了「加载更多」（C26）：现在接着取；读取没成、或者已经没有更多了就不取
            self._more_queued = False
            if self._entered and self._list_error is None and self._loaded_once and self._has_more():
                self._load_more()
            else:
                self._render_more()
        self._render_list_state()

    def _load_more(self) -> None:
        if self._more_inflight or self._resyncing:
            return
        # 上一次「加载更多」没取回来的那句（连「重试」）：这一次接着取了，摘掉——原先取成了它也一直挂着，
        # 「重试」再点就是悄悄又取一页（复核 #208）
        note = self._list_note
        if note is not None and note[0] == "error" and note[2] == MORE_FAILED:
            self._list_note = None
            self._render_list_state()
        if self._list_inflight:
            # 整页读取（进页、刷新、写完后的重取）还在路上：这时候按已有条数算 offset，它回来就会把刚拼上的
            # 那一页整个换掉（C26）。等它回来再接着取
            self._more_queued = True
            self._render_more()
            return
        s = _settings()
        limit = min(int(s.meeting_page_size), _limit_max())
        offset = len(self._items)
        cid = self._customer_filter[0] if self._customer_filter else None
        gen = self._list_reads.value
        self._more_inflight = True
        self._render_more()
        task = self._task(lambda c, _cancel, _progress: c.list_meetings(customer_id=cid, limit=limit,
                                                                         offset=offset),
                          "取更多会话记录")
        task.done.connect(lambda r, e, g=gen, o=offset, n=limit: self._on_more_loaded(g, o, r, e, n))
        task.finished.connect(self._on_more_finished)
        self._start(task)

    def _on_more_loaded(self, gen: int, offset: int, result: Any, err: Any, limit: int) -> None:
        """「加载更多」回来了。按 offset 分页，两次请求之间服务器上多了 / 少了一场（手机上刚录的、刚删的），
        这一页就错了位：少了一场时会**跳过一场、被删的那场还挂着，而且条数恰好对得上**，看着像取全了
        （R1#2）。所以接不上就从头整段重取（offset 0、limit = 已有条数 + 一页），整段换掉，不再拼接。
        判「接不上」：这一页里有已经有的；服务器的总数和上一次不一样；已有 + 这一页 ≠ 按总数该有的条数。"""
        # 列表在这期间整页重取过（换筛选、刷新、离开），这一页接不上了，丢掉
        if not self._list_reads.is_current(gen):
            return
        if err is not None:
            self._list_note = ("error", err, MORE_FAILED, self._load_more)
            self._list_notice = ""
            self._render_list_state()
            return
        raw = list(getattr(result, "items", None) or [])
        total = getattr(result, "total", None)
        have = {_get(m, "id") for m in self._items}
        fresh = [m for m in raw if _get(m, "id") not in have]
        why = ""
        if len(fresh) < len(raw):
            why = f"这一页 {len(raw)} 场里有 {len(raw) - len(fresh)} 场与已有的重了"
        elif total is not None and self._server_total is not None and total != self._server_total:
            why = f"服务器上的总数从 {self._server_total} 变成了 {total}"
        elif total is not None and offset + len(raw) != min(int(total), offset + int(limit)):
            why = f"已有 {offset} 场加这一页 {len(raw)} 场，和总数 {total} 对不上"
        if why:
            _log(f"加载更多：{why}，从头整段重取")
            self._load_list(quiet=True, limit=len(self._items) + int(limit), resync=True)
            return
        new, _dropped = self._drop_tombstoned(fresh)
        self._items.extend(new)
        if total is not None:
            self._server_total = total
            # 已删名单里还挂着的（服务器还列着、本地滤掉了）从总数里扣掉，角标才和列表对得上
            self._total = max(0, int(total) - len(self._tombstones))
        self._maybe_more = total is None and len(raw) >= limit
        self._render_list()
        self._sync_poll()

    def _on_more_finished(self) -> None:
        self._more_inflight = False
        self._render_more()

    def _filtered(self) -> List[Any]:
        q = self._search.text().strip()
        status = self._chips.value() or ""
        return [m for m in self._items if present.matches(m, q, status)]

    def _render_list(self) -> None:
        shown = self._filtered()
        # 正从这台电脑上传的那几场标「上传中」、四颗键灰着（名单变了卡片会重建）；按了「停止」、还没收完的那一场
        # 那一行换成停止的说法（复核 #210：还说「传完会自动提交生成复盘」就是假话）
        self._list.set_items(shown, uploading=self._uploading, stopping=self._stopping_ids())
        self._render_header()
        self._render_more()
        self._render_list_state()

    def _on_search_changed(self) -> None:
        """搜索框两边共用：两边都按新关键词重摆（没取过的那一边摆的是空的，不费事）。"""
        self._render_list()
        self._render_team()

    def _render_header(self) -> None:
        """标题行的角标、「只看某家」那一行、「只在已加载的里搜」那句：跟着眼前这一边（我的 / 团队共享）。"""
        team = self._scope == "team"
        total = self._team_total if team else self._total
        count = len(self._team_items) if team else len(self._items)
        loaded = self._team_loaded_once if team else self._loaded_once
        if total is not None:
            self._count_badge.setText(str(total))
            self._count_badge.setToolTip(
                f"服务器上一共 {total} 场共享记录（已加载 {count} 场）" if team
                else f"服务器上一共 {total} 场（已加载 {count} 场）")
            self._count_badge.show()
        elif loaded:
            self._count_badge.setText(str(count))
            self._count_badge.setToolTip("服务器没给总数，这是已加载的场数")
            self._count_badge.show()
        else:
            self._count_badge.hide()
        if self._customer_filter:
            cid, name = self._customer_filter
            self._filter_note.setText(f"只看「{name or f'客户 #{cid}'}」")
            self._filter_note.show()
            self._clear_filter.show()
        else:
            self._filter_note.hide()
            self._clear_filter.hide()
        if team:
            filtering = bool(self._search.text().strip())
            more_on_server = self._team_has_more()
        else:
            filtering = bool(self._search.text().strip() or (self._chips.value() or ""))
            more_on_server = self._has_more()
        if filtering and loaded and more_on_server:
            self._hint.setText(f"只在已加载的 {count} 场里搜；更早的先点「加载更多」。")
            self._hint.show()
        else:
            self._hint.hide()

    def _has_more(self) -> bool:
        if self._total is not None:
            return self._total > len(self._items)
        return self._maybe_more

    def _render_more(self) -> None:
        if not self._loaded_once or not self._has_more():
            self._list.set_more(visible=False)
            return
        text = f"加载更多（共 {self._total} 场）" if self._total is not None else "加载更多"
        if self._more_queued:
            self._list.set_more("正在加载……", visible=True, enabled=False, tip=MORE_WAIT_TIP)
        elif self._more_inflight or self._resyncing:
            self._list.set_more("正在加载……", visible=True, enabled=False, tip=MORE_BUSY_TIP)
        else:
            self._list.set_more(text, visible=True)

    def _render_list_state(self) -> None:
        """列表那一条状态。跳过来时带的那句话（`_list_notice`）放在最前面，和本来要说的并排说。
        「正在上传」那一句护着不摘（「停止」只挂在它上面），这时列表没取回来的原因接在它后面说（复核 #113）：
        原先整趟上传期间一个字都看不见，筛过的空列表像是「没有记录」。一句动作结果同样盖不住列表没取回来
        （复核 #204）：结果在前，原因连「重试」接在后面——原先换了账号、新账号的列表 500 了，人只看得见「上一个账号的
        录音还在上传」那一句，空列表像是「没有记录」，也没有「重试」。"""
        p = self._list_state
        notice = self._list_notice
        note = self._list_note
        if note is not None:
            if note[0] == "error":
                p.show_error(note[1], prefix=_with_notice(notice, note[2]),
                             retry=note[3] if len(note) > 3 else None)
            elif note[0] == "loading":
                text = _with_notice(notice, note[1])
                err = self._list_error
                if err is not None and self._is_upload_note(note):
                    why = str(getattr(err, "message", "") or "").strip()
                    text = (_sentence(text) + (STALE_FAILED if self._items else LIST_FAILED)
                            + (why or "没取回来，请点「刷新」再试。"))
                _show_busy(p, note, text)
            elif self._list_error is not None:
                head = _sentence(_with_notice(notice, note[1]))
                p.show_error(self._list_error,
                             prefix=head + (STALE_FAILED if self._items else LIST_FAILED),
                             retry=self._on_refresh_clicked)
            else:
                p.show_message(_with_notice(notice, note[1]), tone=note[2])
            return
        if self._list_error is not None:
            p.show_error(self._list_error,
                         prefix=_with_notice(notice, STALE_FAILED if self._items else LIST_FAILED),
                         retry=self._on_refresh_clicked)
            return
        if self._list_inflight and not self._items:
            p.show_loading(_with_notice(notice, LIST_LOADING))
            return
        if not self._loaded_once:
            if notice:
                p.show_message(_sentence(notice))
            else:
                p.clear()                              # 没查过的事不下结论
            return
        if not self._items:
            if self._customer_filter:
                cid, name = self._customer_filter
                p.show_message(_with_notice(notice, f"「{name or f'客户 #{cid}'}」名下还没有你录的记录。"))
            else:
                p.show_message(_with_notice(notice, EMPTY_TEXT))
            return
        if not self._filtered():
            p.show_message(_with_notice(notice, NO_MATCH_TEXT))
            return
        if notice:
            p.show_message(_sentence(notice))
            return
        p.clear()

    def _message(self, text: str, tone: str = "info", tag: Any = None, *, away: Optional[bool] = None) -> tuple:
        """一句动作结果（状态条上的 message）。最后一格记「是不是人不在的时候说的」：
        那种下一次进页接着说，不当成上一趟的旧话摘掉（C38）。`away` 不给就按此刻进没进页算；
        跨过一次账号变化带过来的结果一律记成「人不在的时候说的」（`away=True`，2026-09-27 六次复核）：
        账号变化常常是进页那一下（`on_enter` 先记进页、再判身份）才发现的，照「此刻进着页」记，
        紧接着的「上一趟的旧话摘掉」就把它当场摘了——人一眼都没看到。"""
        return ("message", text, tone, tag, (not self._entered) if away is None else bool(away))

    def _list_say(self, text: str, tone: str = "info", tag: Any = None, *, away: Optional[bool] = None) -> None:
        self._list_note = self._message(text, tone, tag, away=away)
        self._list_notice = ""                 # 新的动作结果接替跳过来时带的那句话
        self._render_list_state()

    def _show_notice(self, text: str) -> None:
        """`notice` 参数（没带 meeting_id）：说在当前视图的状态条上。"""
        if self._view == "detail" and self._detail_mid is not None:
            self._detail_notice = (self._detail_mid, text)
            self._render_detail_state()
        elif self._view == "team_detail":
            self._team_detail_say(_sentence(text))
        elif self._scope == "team":
            self._team_say(_sentence(text))
        else:
            self._list_notice = text
            self._render_list_state()

    def _on_refresh_clicked(self) -> None:
        if self._scope == "team":
            self._team_note = None
        else:
            # 正在上传的那一句不摘：「停止」键只挂在它上面，摘了人就停不下来了
            if not self._is_upload_note(self._list_note):
                self._list_note = None
            self._list_notice = ""
        self.refresh()

    # ---- 客户筛选 ----

    def set_customer_filter(self, customer_id: int, name: str = "") -> None:
        """只列这家客户名下的记录（服务器端筛）。名字只拿来显示，先过 `plain()`。
        「我的」与「团队共享」共用这一个筛选：只重取眼前这一边，另一边手上那份作废、切过去时再取。"""
        self._customer_filter = (int(customer_id), present.plain(_s(name)))
        self._refilter()

    def clear_customer_filter(self) -> None:
        if self._customer_filter is None:
            return
        self._customer_filter = None
        self._refilter()

    def _refilter(self) -> None:
        """客户筛选换了：两边手上那份都作废（按旧筛选取的），只重取眼前这一边。"""
        self._more_queued = False
        self._items = []
        self._total = None
        self._server_total = None
        self._loaded_once = False
        self._maybe_more = False
        self._clear_team_data()
        self._back_to_lists()
        if self._scope == "team":
            self._list_reads.bump()                 # 「我的」那边按旧筛选发出去的读取作废
            self._load_team()
        else:
            self._team_reads.bump()
            self._load_list()
        self._render_list()
        self._render_team()

    def customer_filter(self) -> Optional[Tuple[int, str]]:
        return self._customer_filter

    # ================================================================== 团队共享（只读）

    def _team_page_size(self) -> int:
        return max(1, min(int(_settings().meeting_page_size), _archive_limit_max()))

    def _load_team(self, *, quiet: bool = False, limit: Optional[int] = None,
                   keep_note: bool = False) -> None:
        """从第一页取团队共享的记录。`quiet`：手上有东西时不说「正在取」、不清掉状态条上那句；
        `keep_note` 同「我的」那边（进页时用）。团队视图不轮询，也就没有「只重读头那一段」那一套——
        取回来整个换掉。服务器一次最多给 `_archive_limit_max()`（200）场：要的比它多（加载更多撞上顺序变了、
        手上已经超过 200 场）就分几段取完再拼（`_archive_in_segments`），不许把手上 250 场悄悄缩回 200 场。
        安静重取（切过来、刷新、回到本页）没给 `limit` 时按手上已有的条数取，同「我的」那边——原先一律取一页，
        加载了三页的列表一切换就缩回第一页、滚到的位置也没了，一句话都不说（复核 #125）。"""
        cap = _archive_limit_max()
        page = self._team_page_size()
        if limit is None:
            limit = max(page, len(self._team_items)) if quiet else page
        want = max(1, int(limit))
        cid = self._customer_filter[0] if self._customer_filter else None
        gen = self._team_reads.next()
        if not quiet:
            self._team_error = None
            if not keep_note:
                self._team_note = None
        self._team_inflight += 1
        if want <= cap:
            job = lambda c, _cancel, _progress: c.list_archive(  # noqa: E731
                customer_id=cid, limit=want, offset=0)
        else:
            job = lambda c, _cancel, _progress: _archive_in_segments(c, cid, want, cap)  # noqa: E731
        task = self._task(job, "取团队共享的记录")
        task.done.connect(lambda r, e, g=gen, n=want: self._on_team_loaded(g, r, e, n))
        task.finished.connect(self._on_team_finished)
        self._start(task)
        self._render_team()

    def _on_team_loaded(self, gen: int, result: Any, err: Any, limit: int) -> None:
        if not self._team_reads.is_current(gen):
            return
        if err is not None:
            # 团队视图没有轮询，不用 `_halt_on_fatal`；403（不是管理员）的原话照说、不给重试
            self._team_error = err
            self._render_team()
            return
        self._team_error = None
        raw = list(getattr(result, "items", None) or [])
        self._team_items = raw
        total = getattr(result, "total", None)
        self._team_total = None if total is None else max(0, int(total))
        self._team_maybe_more = total is None and len(raw) >= limit
        self._team_loaded_once = True
        if self._customer_filter and not self._customer_filter[1]:
            # 只带了客户编号过来（没带名字）：从共享记录里补上名字，同「我的」那边（`_on_list_loaded`）
            name = next((present.plain(_get(m, "customer_name")) for m in self._team_items
                         if _get(m, "customer_id") == self._customer_filter[0]
                         and present.plain(_get(m, "customer_name"))), "")
            if name:
                self._customer_filter = (self._customer_filter[0], name)
        self._render_team()

    def _on_team_finished(self) -> None:
        self._team_inflight = max(0, self._team_inflight - 1)
        self._render_team()

    def _load_team_more(self) -> None:
        """「加载更多」：按 offset 接着取。两次之间服务器上的总数变了（有人刚共享 / 撤回），
        这一页就错了位——同「我的」那边的口径，接不上就从头整段重取一次（已有条数 + 一页，超过服务器一次
        给的上限就分段取，见 `_load_team`）。"""
        if self._team_more_inflight or self._team_inflight or not self._team_loaded_once:
            return
        # 上一次没取回来的那句（连「重试」）：这一次接着取了就摘掉，同「我的」那边（复核 #208）
        note = self._team_note
        if note is not None and note[0] == "error" and note[2] == TEAM_MORE_FAILED:
            self._team_note = None
            self._render_team_state()
        limit = self._team_page_size()
        offset = len(self._team_items)
        cid = self._customer_filter[0] if self._customer_filter else None
        gen = self._team_reads.value
        self._team_more_inflight = True
        self._render_team_more()
        task = self._task(lambda c, _cancel, _progress: c.list_archive(customer_id=cid, limit=limit,
                                                                        offset=offset),
                          "取更早的团队共享记录")
        task.done.connect(lambda r, e, g=gen, o=offset, n=limit: self._on_team_more(g, o, r, e, n))
        task.finished.connect(self._on_team_more_finished)
        self._start(task)

    def _on_team_more(self, gen: int, offset: int, result: Any, err: Any, limit: int) -> None:
        if not self._team_reads.is_current(gen):
            return
        if err is not None:
            retry = None if getattr(err, "kind", "") == "forbidden" else self._load_team_more
            self._team_note = ("error", err, TEAM_MORE_FAILED, retry)
            self._render_team_state()
            return
        raw = list(getattr(result, "items", None) or [])
        total = getattr(result, "total", None)
        have = {_get(m, "meeting_id") for m in self._team_items}
        fresh = [m for m in raw if _get(m, "meeting_id") not in have]
        why = ""
        if len(fresh) < len(raw):
            why = f"这一页 {len(raw)} 场里有 {len(raw) - len(fresh)} 场与已有的重了"
        elif total is not None and self._team_total is not None and int(total) != self._team_total:
            why = f"服务器上的总数从 {self._team_total} 变成了 {total}"
        elif total is not None and offset + len(raw) != min(int(total), offset + int(limit)):
            why = f"已有 {offset} 场加这一页 {len(raw)} 场，和总数 {total} 对不上"
        if why:
            _log(f"团队共享加载更多：{why}，从头整段重取")
            self._load_team(quiet=True, limit=len(self._team_items) + int(limit))
            return
        self._team_items.extend(fresh)
        if total is not None:
            self._team_total = max(0, int(total))
        self._team_maybe_more = total is None and len(raw) >= limit
        self._render_team()

    def _on_team_more_finished(self) -> None:
        self._team_more_inflight = False
        self._render_team_more()

    def _team_filtered(self) -> List[Any]:
        q = self._search.text().strip()
        return [i for i in self._team_items if present.archive_matches(i, q)]

    def _team_has_more(self) -> bool:
        if self._team_total is not None:
            return self._team_total > len(self._team_items)
        return self._team_maybe_more

    def _render_team(self) -> None:
        self._team_list.set_items(self._team_filtered())
        if self._scope == "team":
            self._render_header()
        self._render_team_more()
        self._render_team_state()

    def _render_team_more(self) -> None:
        if not self._team_loaded_once or not self._team_has_more():
            self._team_list.set_more(visible=False)
            return
        if self._team_more_inflight or self._team_inflight:
            self._team_list.set_more("正在加载……", visible=True, enabled=False, tip=MORE_BUSY_TIP)
            return
        total = self._team_total
        self._team_list.set_more(f"加载更多（共 {total} 场）" if total is not None else "加载更多",
                                 visible=True)

    def _render_team_state(self) -> None:
        """团队共享列表那一条状态。403（不是管理员）原话照说、不给「重试」——重试也是 403。"""
        p = self._team_state
        note = self._team_note
        if note is not None:
            if note[0] == "error":
                p.show_error(note[1], prefix=note[2], retry=note[3] if len(note) > 3 else None)
            elif note[0] == "loading":
                _show_busy(p, note, note[1])
            else:
                p.show_message(note[1], tone=note[2])
            return
        err = self._team_error
        if err is not None:
            retry = None if getattr(err, "kind", "") == "forbidden" else self._on_refresh_clicked
            p.show_error(err, prefix=TEAM_STALE_FAILED if self._team_items else TEAM_FAILED,
                         retry=retry)
            return
        if self._team_inflight and not self._team_items:
            p.show_loading(TEAM_LOADING)
            return
        if not self._team_loaded_once:
            p.clear()                               # 没查过的事不下结论
            return
        if not self._team_items:
            if self._customer_filter:
                cid, name = self._customer_filter
                p.show_message(f"「{name or f'客户 #{cid}'}」名下还没有销售共享出来的记录。")
            else:
                p.show_message(TEAM_EMPTY)
            return
        if not self._team_filtered():
            p.show_message(TEAM_NO_MATCH)
            return
        p.clear()

    def _team_say(self, text: str, tone: str = "info") -> None:
        self._team_note = self._message(text, tone)
        self._render_team_state()

    # ---- 团队共享的一场 ----

    def open_archive(self, mid: Any) -> None:
        """打开一场共享记录（异步：先切过去说「正在取」，取回来再摆）。"""
        mid = _int(mid)
        if mid is None:
            return
        if self._view == "team_detail" and self._team_mid == mid \
                and self._team_detail.detail() is not None:
            return
        self._team_mid = mid
        self._team_detail_reads.bump()
        self._team_detail_error = None
        self._team_detail_note = None
        self._team_detail.clear()
        self._view = "team_detail"
        self._stack.setCurrentIndex(2)
        self.back_state_changed.emit()
        self._load_team_detail()

    def show_team_list(self) -> None:
        """回到团队共享列表（「返回团队共享」）。开着的那一场共享记录的读取作废。"""
        if self._view != "team_detail":
            return
        self._view = "list"
        self._stack.setCurrentIndex(0)
        self.back_state_changed.emit()
        self._team_detail_reads.bump()
        self._team_mid = None
        self._team_detail_error = None
        self._team_detail_note = None
        self._team_detail.clear()
        self._render_team_detail_state()

    def _on_team_detail_refresh(self) -> None:
        self._team_detail_note = None
        self._load_team_detail(quiet=self._team_detail.detail() is not None)

    def _load_team_detail(self, *, quiet: bool = False) -> None:
        mid = self._team_mid
        if mid is None:
            return
        gen = self._team_detail_reads.next()
        if not quiet:
            self._team_detail_error = None
        self._team_detail_inflight += 1
        task = self._task(lambda c, _cancel, _progress: c.get_archive(mid), "取共享记录")
        task.done.connect(lambda r, e, g=gen, m=mid: self._on_team_detail(g, m, r, e))
        task.finished.connect(self._on_team_detail_finished)
        self._start(task)
        self._render_team_detail_state()

    def _on_team_detail(self, gen: int, mid: int, result: Any, err: Any) -> None:
        if not self._team_detail_reads.is_current(gen) or mid != self._team_mid:
            return
        if err is not None:
            self._team_detail_error = err
            self._render_team_detail_state()
            return
        self._team_detail_error = None
        self._team_detail.set_detail(result)
        self._render_team_detail_state()

    def _on_team_detail_finished(self) -> None:
        self._team_detail_inflight = max(0, self._team_detail_inflight - 1)
        self._render_team_detail_state()

    def _render_team_detail_state(self) -> None:
        p = self._team_detail_state
        note = self._team_detail_note
        if note is not None:
            if note[0] == "error":
                p.show_error(note[1], prefix=note[2], retry=note[3] if len(note) > 3 else None)
            else:
                p.show_message(note[1], tone=note[2])
            return
        mid = self._team_mid
        if mid is None:
            p.clear()
            return
        err = self._team_detail_error
        if err is not None:
            has = self._team_detail.detail() is not None
            retry = None if getattr(err, "kind", "") == "forbidden" else self._on_team_detail_refresh
            p.show_error(err, prefix=STALE_FAILED if has else TEAM_DETAIL_FAILED, retry=retry)
            return
        if self._team_detail_inflight and self._team_detail.detail() is None:
            p.show_loading(f"正在取共享记录 #{mid}……")
            return
        p.clear()

    def _team_detail_say(self, text: str, tone: str = "info") -> None:
        self._team_detail_note = self._message(text, tone)
        self._render_team_detail_state()

    def copy_summary(self) -> None:
        """「复制总结」：把这场共享记录的总结过 `plain()` 变纯文字，放进剪贴板（与屏幕上摆的是同一份）。"""
        detail = self._team_detail.detail()
        if detail is None:
            return
        clean = present.plain(_get(detail, "summary_text"))
        if not clean:
            self._team_detail_say(TEAM_COPY_EMPTY, "warn")
            return
        QGuiApplication.clipboard().setText(clean)
        self._team_detail_say(TEAM_COPIED)

    # ================================================================== 详情

    def open_meeting(self, mid: Any, tab: str = "") -> None:
        """打开一场（异步：先切过去说「正在取」，取回来再摆）。"""
        mid = _int(mid)
        if mid is None:
            return
        if self._view == "detail" and self._detail_mid == mid and self._detail.meeting() is not None:
            if tab:
                self._detail.set_tab(tab)
            return
        if self._view == "team_detail":
            self.show_team_list()                  # 开着的那一场共享记录收掉，别留一份过时的
        if self._scope == "team":
            # 这是「我的」那边的一场（团队共享的走 `open_archive`）：先回「我的」——轮询只在「我的」跑，
            # 「返回会话记录」也该回「我的」列表（客户页历史记录那一行跳过来时人可能停在团队共享）
            self._set_scope("mine")
            if self._entered and not self._loaded_once and not self._list_inflight:
                self._load_list()                  # 「我的」还没取过：回列表时有东西可看
            self._render_list()
        self._detail_mid = mid
        self._wanted_tab = str(tab or "")
        for gen in (self._detail_reads, self._tr_reads, self._att_reads, self._pick_reads):
            gen.bump()
        self._detail_error = None
        self._detail_note = None
        self._detail_gone = False
        if self._detail_notice is not None and self._detail_notice[0] != mid:
            self._detail_notice = None
        self._detail.clear()
        self._view = "detail"
        self._stack.setCurrentIndex(1)
        self.back_state_changed.emit()
        self._load_detail()

    def handle_back(self) -> bool:
        """壳层的「返回」/ Alt+左（2026-09-25）：开着一场会话的详情时回会话列表（与「返回会话记录」
        那颗键同一条路）；开着一场共享记录时回团队共享列表（「返回团队共享」）；列表层不接，
        壳层照常回上一页。"""
        if not self.can_handle_back():
            return False
        if self._view == "team_detail":
            self.show_team_list()
        else:
            self.show_list()
        return True

    def can_handle_back(self) -> bool:
        """详情（我的 / 团队共享）露着 = 有一层可回。变了在 `open_meeting` / `open_archive` /
        `show_list` / `show_team_list` / `show_view` / `_reset_data` 里 emit。"""
        return self._view in ("detail", "team_detail")

    def show_list(self) -> None:
        """回到列表（「返回会话记录」）。开着的那一场的读取作废。开着的是一场共享记录时走
        `show_team_list`（同一件事，那一页的收尾不一样）。"""
        if self._view == "team_detail":
            self.show_team_list()
            return
        if self._view == "list":
            return
        self._view = "list"
        self._stack.setCurrentIndex(0)
        self.back_state_changed.emit()
        for gen in (self._detail_reads, self._tr_reads, self._att_reads, self._pick_reads):
            gen.bump()
        self._detail_mid = None
        self._detail_error = None
        self._detail_note = None
        self._detail_notice = None
        self._detail_gone = False
        self._detail.clear()
        self._render_detail_state()
        self._sync_poll()

    def _on_detail_refresh(self) -> None:
        """人点了「重新取这一场」：连转写与补充资料也在当前页签重取（C24）——手机上重新生成了、
        新传了资料，点刷新还摆着第一次取的，就是把「列不出」说成「没有」。轮询那条路不走这里，照旧不重取。
        上传 / 重新生成的结果那一句不摘（同列表那边的「刷新」，七次复核）：「打开记录 #N 点「生成复盘」再试」这类话是
        那一场唯一的交代，人点「重新取这一场」是想看最新状态，不是想把它划掉。"""
        if not _is_result(self._detail_note):
            self._detail_note = None
        self._detail_notice = None
        self._poll_expired = False
        self._detail.invalidate_aux()
        self._load_detail(quiet=self._detail.meeting() is not None)

    def _load_detail(self, *, quiet: bool = False) -> None:
        mid = self._detail_mid
        if mid is None:
            return
        gen = self._detail_reads.next()
        if not quiet:
            self._detail_error = None
        self._detail_inflight += 1
        task = self._task(lambda c, _cancel, _progress: c.get_meeting(mid), "取记录详情")
        task.done.connect(lambda r, e, g=gen, m=mid: self._on_detail_loaded(g, m, r, e))
        task.finished.connect(self._on_detail_finished)
        self._start(task)
        self._render_detail_state()

    def _on_detail_loaded(self, gen: int, mid: int, result: Any, err: Any) -> None:
        if not self._detail_reads.is_current(gen) or mid != self._detail_mid:
            return
        if self._pending_writes.get(mid) and self._detail.meeting() is not None:
            # 这一场有写在路上：读回来的可能是写之前的样子，别盖掉；写回来后会再取一次（C3）
            return
        if err is not None:
            if getattr(err, "kind", "") == "not_found" and self._detail.meeting() is not None:
                # 服务器说这一场没了（手机上删了）：手上那份旧数据不再当成在转写，轮询不再每隔几秒
                # 取它一次、盯满时限还说「转写还没完成」（C25）。旧数据留着给人看，状态条说清楚。
                # 只对手上有过这一场的这么说；第一次打开就读回「不存在」（编号带错了）照下面原来的说法
                # ——说一个从没取到过的编号「已经不在了」，不如「记录 #N 没取回来：记录不存在」准
                self._detail_gone = True
                self._detail_error = None
                self._detail_note = self._message(DETAIL_GONE_TEXT, "warn")
                self._detail_notice = None
                self._render_detail_state()
                self._sync_poll()
                return
            self._detail_error = err
            self._halt_on_fatal(err, detail=True)
            self._render_detail_state()
            return
        self._detail_error = None
        self._detail_gone = False
        self._poll_halted = ""
        tab, self._wanted_tab = self._wanted_tab, ""
        self._detail.set_meeting(result, tab=tab)
        self._merge_item(result)
        self._release_holds_if_changed([result])
        if _s(_get(result, "status")) != "transcribing":
            self._drop_poll_note(lst=False)          # 转完了：那句「转写还没完成」不再成立（C23）
        self._render_detail_state()
        self._sync_poll()

    def _on_detail_finished(self) -> None:
        self._detail_inflight = max(0, self._detail_inflight - 1)
        self._render_detail_state()

    def _render_detail_state(self) -> None:
        """详情那一条状态。跳过来时带的那句话（`_detail_notice`）**打开那一场之后**才说，
        和本来要说的并排说（「正在取记录 #N」那一刻不说——那时候那一场还没打开）。"""
        p = self._detail_state
        mid = self._detail_mid
        pending = self._detail_notice
        notice = pending[1] if pending is not None and mid is not None and pending[0] == mid else ""
        note = self._detail_note
        if note is not None:
            if note[0] == "error":
                p.show_error(note[1], prefix=_with_notice(notice, note[2]), retry=note[3])
            elif note[0] == "loading":
                _show_busy(p, note, _with_notice(notice, note[1]))
            elif self._detail_error is not None and _is_result(note):
                # 一句上传 / 重新生成的结果同样盖不住这一场没取回来（同列表那边，复核 #204 / 六次复核）：结果在前，
                # 原因连它的键（要登录的是「去设置登录」）在后；读成了错撤掉，只剩结果
                has = self._detail.meeting() is not None
                head = _sentence(_with_notice(notice, note[1]))
                p.show_error(self._detail_error,
                             prefix=head + (STALE_FAILED if has else f"记录 #{mid} 没取回来："),
                             retry=self._on_detail_refresh)
            else:
                p.show_message(_with_notice(notice, note[1]), tone=note[2])
            return
        if mid is None:
            p.clear()
            return
        if self._detail_error is not None:
            has = self._detail.meeting() is not None
            p.show_error(self._detail_error,
                         prefix=_with_notice(notice, STALE_FAILED if has else f"记录 #{mid} 没取回来："),
                         retry=self._on_detail_refresh)
            return
        if self._detail_inflight and self._detail.meeting() is None:
            p.show_loading(f"正在取记录 #{mid}……")
            return
        if notice:
            p.show_message(_sentence(notice))
            return
        p.clear()

    def _detail_say(self, text: str, tone: str = "info", tag: Any = None) -> None:
        self._detail_note = self._message(text, tone, tag)
        self._detail_notice = None             # 新的动作结果接替跳过来时带的那句话
        self._render_detail_state()

    def _spot(self, mid: Optional[int]) -> str:
        """这一场的动作结果此刻该说在哪一处：开着这一场就是详情，否则是列表。"""
        if self._view == "detail" and mid is not None and mid == self._detail_mid:
            return "detail"
        return "list"

    def _panel_say(self, mid: Optional[int], text: str, tone: str = "info") -> None:
        """动作的结果说在它所在那一处：开着这一场就说在详情上，否则说在列表上。"""
        if self._spot(mid) == "detail":
            self._detail_say(text, tone)
        else:
            self._list_say(text, tone)

    def _refuse_uploading(self, mid: Optional[int]) -> bool:
        """这一场的录音正从这台电脑上传：删除、播放、生成、重新生成、改关联一律不做，说一句为什么。
        服务器上它这会儿确实还没有录音，动了只会出错（或把一段正在传的录音删掉）。"""
        if mid is None or mid not in self._uploading:
            return False
        self._panel_say(mid, _sentence(self._upload_tip(mid)), "warn")
        return True

    def _upload_tip(self, mid: Optional[int]) -> str:
        """正在上传的那一场为什么不能动：按了「停止」、还没收完的说它会被删掉（`STOPPING_TIP`，复核 #210——
        「传完才能操作」这时是假话），其余说还在上传（`UPLOADING_TIP`）。"""
        return STOPPING_TIP if mid is not None and mid in self._stopping_ids() else UPLOADING_TIP

    def _mirror_result(self, mid: Optional[int], text: str, tone: str = "info", *,
                       err: Any = None, prefix: str = "") -> None:
        """上传 / 重新生成的结果已经记在「我的」列表上（回去就看得到），人此刻看的是别处时那一处也说一句
        （复核 #17 (a)/(b)：原先只说在藏着的列表上，人眼前一个字都没有）：开着的正是这一场的详情；开着一场共享记录；
        停在团队共享的列表上。开着别的场不说（那是另一场的状态条）。`err` 给了就照错误摆（前缀 `prefix`，不给重试）；
        说在详情上的同样认得出是结果（换账号时摘得出来，复核 #209）：成了的带 `_RESULT_TAG`，没成的记成
        `_result_failure` 那种七格（五次复核）。"""
        if self._view == "detail":
            if mid is None or mid != self._detail_mid:
                return
            if err is not None:
                self._detail_note = _result_failure(err, prefix, mid)
                self._detail_notice = None
                self._render_detail_state()
            else:
                self._detail_say(text, tone, (_RESULT_TAG, mid))
        elif self._view == "team_detail":
            if err is not None:
                self._team_detail_note = ("error", err, prefix, None)
                self._render_team_detail_state()
            else:
                self._team_detail_say(text, tone)
        elif self._scope == "team":
            if err is not None:
                self._team_note = ("error", err, prefix, None)
                self._render_team_state()
            else:
                self._team_say(text, tone)

    def _result_say(self, mid: Optional[int], text: str, tone: str = "info") -> None:
        """重新生成的结果：开着这一场就说在详情上，否则记在「我的」列表上，人停在团队共享时那边也说一句
        （`_mirror_result`，复核 #17 (b)）。都带 `_RESULT_TAG`（复核 #204 / #209）。"""
        if self._spot(mid) == "detail":
            self._detail_say(text, tone, (_RESULT_TAG, mid))
            return
        self._list_say(text, tone, (_RESULT_TAG, mid))
        self._mirror_result(mid, text, tone)

    def _panel_fail(self, mid: Optional[int], err: Any, prefix: str,
                    retry: Optional[Callable[[], Any]] = None, *, result: bool = False) -> None:
        """动作没成：说在它所在那一处（开着这一场就是详情，否则是列表）。`result`：这是重新生成的结果（不给重试），
        记成 `_result_failure` 那种七格——登出、换账号时认得出是结果（五次复核）。"""
        note = _result_failure(err, prefix, mid) if result else ("error", err, prefix, retry)
        if self._spot(mid) == "detail":
            self._detail_note = note
            self._detail_notice = None
            self._render_detail_state()
        else:
            self._list_note = note
            self._list_notice = ""
            self._render_list_state()

    # ---- 忙碌提示（C21）：挂在哪一处按动作开始那一刻定，收尾挂在 finished 上只摘自己那一句 ----

    def _notes(self) -> Tuple[Tuple[str, Callable[[], None]], ...]:
        return (("_detail_note", self._render_detail_state), ("_list_note", self._render_list_state))

    def _panel_busy(self, mid: Optional[int], text: str, tag: Any = None, *,
                    action_text: str = "", on_action: Optional[Callable[[], Any]] = None) -> None:
        """挂一句「正在……」。`tag` 认的是「这一句是谁挂上的」：结果说在人此刻看的那一处（可能已经
        不是挂的那一处了），收尾时按 tag 把自己挂的那一句摘掉（`_drop_busy`）。
        `action_text` + `on_action`：转圈旁边再摆一颗键（上传录音的「停止」），两样都给才摆。"""
        note = ("loading", text, tag, action_text, on_action) if action_text and on_action \
            else ("loading", text, tag)
        if self._spot(mid) == "detail":
            self._detail_note = note
            self._render_detail_state()
        else:
            self._list_note = note
            self._render_list_state()

    def _busy_progress(self, text: str, tag: Any) -> None:
        """下载 / 上传进度：只在自己那一句还挂着时原地换字（挂着的键跟着留下——上传的「停止」不能一刷进度
        就没了）。那一句已经被别的话换掉了（人点了刷新、碰上要登录的错），不拿进度盖回去——盖回去就把
        「去设置登录」又压住了。"""
        for attr, render in self._notes():
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and note[2] is tag:
                setattr(self, attr, ("loading", str(text or note[1]), tag) + tuple(note[3:]))
                render()
                return

    def _announce_busy(self, mid: Optional[int], text: str, tag: Any, *,
                       action_text: str = "", on_action: Optional[Callable[[], Any]] = None) -> None:
        """同一件事还在路上时人又点了一下：不再发请求，只把那一句挪到人此刻看的那一处（已经在那儿就不动）。
        那一句带着键（上传的「停止」）就连键一起挪；那一句已经被别的话换掉了，按给的字与键重新挂上。"""
        spot_attr = "_detail_note" if self._spot(mid) == "detail" else "_list_note"
        for attr, _render in self._notes():
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and note[2] is tag:
                if attr == spot_attr:
                    return
                text = note[1]
                if len(note) > 4:
                    action_text, on_action = note[3], note[4]
        self._drop_busy(tag)
        self._panel_busy(mid, text, tag, action_text=action_text, on_action=on_action)

    def _busy_until_finished(self, task: BrainTask, tag: Any) -> None:
        """这一句忙碌提示的收尾挂在任务的 finished 上（done 没发、结果作废也摘得掉）。"""
        self._busy_live.add(tag)
        task.finished.connect(lambda t=tag: self._busy_done(t))

    def _busy_done(self, tag: Any) -> None:
        self._busy_live.discard(tag)
        self._drop_busy(tag)

    def _drop_busy(self, tag: Any) -> None:
        """摘掉某一次挂上的忙碌提示（它的结果作废了、或者说在了另一处）。别人挂的、已经换成结果的不动。"""
        for attr, render in self._notes():
            note = getattr(self, attr)
            if note is not None and note[0] == "loading" and len(note) > 2 and note[2] is tag:
                setattr(self, attr, None)
                render()

    def _drop_poll_note(self, *, detail: bool = True, lst: bool = True) -> None:
        """摘掉「转写还没完成……先停下」那一句（C23）：轮询重开了、或者那一场已经不在转写了。"""
        for attr, render in self._notes():
            if (attr == "_detail_note" and not detail) or (attr == "_list_note" and not lst):
                continue
            note = getattr(self, attr)
            if note is not None and note[0] == "message" and len(note) > 3 \
                    and note[3] == _POLL_EXPIRED_TAG:
                setattr(self, attr, None)
                render()

    def _merge_item(self, m: Any) -> None:
        """一场的最新样子（详情、PATCH 回来的全量）换进列表里，列表跟着重摆。"""
        mid = _get(m, "id")
        for i, old in enumerate(self._items):
            if _get(old, "id") == mid:
                self._items[i] = m
                self._render_list()
                return

    def _apply_meeting(self, m: Any) -> None:
        """写请求回来的那一场：详情开着就换上（同一场，页签与滚动不动），列表里也换。"""
        if self._view == "detail" and _get(m, "id") == self._detail_mid:
            self._detail.set_meeting(m)
        self._merge_item(m)
        self._sync_poll()

    def _meeting_for(self, mid: Optional[int]) -> Any:
        if mid is None:
            return None
        d = self._detail.meeting()
        if d is not None and _get(d, "id") == mid:
            return d
        for m in self._items:
            if _get(m, "id") == mid:
                return m
        return None

    # ---- 转写 / 补充资料（第一次打开那个页签时才取） ----

    def _load_transcript(self, mid: int) -> None:
        gen = self._tr_reads.next()
        task = self._task(lambda c, _cancel, _progress: c.get_transcript(mid), "取转写")
        task.done.connect(lambda r, e, g=gen, m=mid: self._on_transcript(g, m, r, e))
        self._start(task)

    def _on_transcript(self, gen: int, mid: int, result: Any, err: Any) -> None:
        if not self._tr_reads.is_current(gen):
            return
        if err is not None:
            self._detail.set_transcript_error(mid, getattr(err, "message", "") or str(err))
            if getattr(err, "needs_login", False):
                self._detail_note = ("error", err, "转写没取回来：", None)
                self._render_detail_state()
            return
        self._detail.set_transcript(mid, list(result or []))

    def _load_attachments(self, mid: int) -> None:
        gen = self._att_reads.next()
        task = self._task(lambda c, _cancel, _progress: c.list_attachments("meeting", mid),
                          "取补充资料")
        task.done.connect(lambda r, e, g=gen, m=mid: self._on_attachments(g, m, r, e))
        self._start(task)

    def _on_attachments(self, gen: int, mid: int, result: Any, err: Any) -> None:
        if not self._att_reads.is_current(gen):
            return
        if err is not None:
            self._detail.set_attachments_error(mid, getattr(err, "message", "") or str(err))
            if getattr(err, "needs_login", False):
                self._detail_note = ("error", err, "补充资料没取回来：", None)
                self._render_detail_state()
            return
        self._detail.set_attachments(mid, list(result or []))

    def _open_attachment(self, att: Any) -> None:
        aid = _int(_get(att, "id"))
        if aid is None:
            return
        mid = self._detail_mid
        if aid in self._opening:
            # 这一份还在下（C27）：连点两下就是两个线程写同一份缓存，先下完的那个改名撞上另一个还开着的
            # 句柄，会报一句「存不进本机缓存目录」的假话。只说一句「正在下载」，不再发请求
            self._announce_busy(mid, ATTACHMENT_BUSY, self._opening[aid])
            return
        filename = _s(_get(att, "filename"))
        tag = object()
        self._opening[aid] = tag
        self._panel_busy(mid, ATTACHMENT_BUSY, tag)
        # 把列表里那一项整个交进去（`attachment=`）：落盘的后缀按白名单与它的 kind / mime 定，
        # 缓存命中与下载完成时按它登记的大小、sha256 核对（原文件名只拿来显示，R1#4 / R3#1）
        task = self._task(lambda c, cancel, progress: c.download_attachment(
            aid, filename=filename, attachment=att, cancel=cancel, progress=progress), "下载补充资料")
        task.progress.connect(lambda text, t=tag: self._busy_progress(text, t))
        task.done.connect(lambda r, e, m=mid, a=att: self._on_file_ready(
            m, r, e, "资料", "程序", retry=lambda a_=a: self._open_attachment(a_)))
        task.finished.connect(lambda a_=aid: self._opening.pop(a_, None))
        self._busy_until_finished(task, tag)
        self._start(task)

    # ================================================================== 播放 / 纪要 / 生成复盘

    def play(self, mid: Any = None) -> None:
        """下载这场录音到本机缓存，再交给电脑上的播放器（不在程序里放）。"""
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        why = play_block_reason(m)
        if why:
            self._panel_say(mid, why + "。", "warn")
            return
        if mid in self._playing:
            self._announce_busy(mid, AUDIO_BUSY, self._play_tags.get(mid))
            return
        sha = _s(_get(m, "audio_sha256")) or None
        tag = object()
        self._playing.add(mid)
        self._play_tags[mid] = tag
        self._panel_busy(mid, AUDIO_BUSY, tag)
        task = self._task(lambda c, cancel, progress: c.download_audio(
            mid, audio_sha256=sha, cancel=cancel, progress=progress), "下载录音")
        task.progress.connect(lambda text, t=tag: self._busy_progress(text, t))
        task.done.connect(lambda r, e, m_=mid: self._on_file_ready(
            m_, r, e, "录音", "播放器", retry=lambda x=m_: self.play(x), cache_note=True))
        task.finished.connect(lambda m_=mid: (self._playing.discard(m_), self._play_tags.pop(m_, None)))
        self._busy_until_finished(task, tag)
        self._start(task)

    def _on_file_ready(self, mid: Optional[int], path: Any, err: Any, what: str, app: str, *,
                       retry: Optional[Callable[[], Any]] = None, cache_note: bool = False) -> None:
        """下好了就交给电脑上的程序开。`cache_note`（录音）：开成了也写出那份在哪个缓存文件夹、会被清理
        （`AUDIO_CACHE_NOTE`）——转写就失败的场要先把它复制出来再删（`RERUN_NO_TRANSCRIPT`，四次复核 F3）。"""
        if err is not None:
            # 「这种格式为了安全不下载」（unsupported）重试也还是不下：不摆重试键，只说原因
            if getattr(err, "kind", "") == "unsupported":
                retry = None
            self._panel_fail(mid, err, f"{what}没下载下来：", retry)
            return
        from bll import files_open

        p = Path(str(path))
        ok, _why = files_open.open_file(p)
        # 文件名是服务器给的（资料的原名）：上状态条之前先过 plain()（R3#5）。目录是本机缓存目录，
        # 不过 plain()——那一道会剥下划线之类的记号，路径就不对了
        name = present.plain(p.name) or what
        if ok:
            said = f"已用电脑上的{app}打开{what}（{name}）。"
            self._panel_say(mid, said + AUDIO_CACHE_NOTE.format(folder=p.parent) if cache_note else said)
        else:
            suffix = present.plain(p.suffix.lstrip(".")) or "这种"
            self._panel_say(mid, f"{what}下载好了，但电脑上没能打开它：可能没有装能打开 {suffix} 格式的{app}。"
                                 f"文件在：{p.parent}（{name}）", "warn")

    def copy_minutes(self, mid: Any = None) -> None:
        """取纪要原文、过 `present.plain()` 变纯文字，放进剪贴板（好贴进微信）。"""
        mid = _int(mid)
        m = self._meeting_for(mid)
        if m is None:
            return
        if _s(_get(m, "status")) != "analyzed":
            self._panel_say(mid, present.MINUTES_NOT_READY + "。", "warn")
            return
        tag = object()
        self._panel_busy(mid, "正在取纪要……", tag)
        task = self._task(lambda c, _cancel, _progress: c.minutes_text(mid), "取纪要")
        task.done.connect(lambda r, e, m_=mid: self._on_minutes(m_, r, e))
        self._busy_until_finished(task, tag)
        self._start(task)

    def _on_minutes(self, mid: Optional[int], text: Any, err: Any) -> None:
        if err is not None:
            self._panel_fail(mid, err, "纪要没取回来：", lambda m_=mid: self.copy_minutes(m_))
            return
        clean = present.plain(text)
        if not clean:
            self._panel_say(mid, "服务器返回的纪要是空的，请稍后重试。", "warn")
            return
        QGuiApplication.clipboard().setText(clean)
        self._panel_say(mid, present.MINUTES_COPIED)

    def finish(self, mid: Any = None) -> None:
        """「生成复盘」（`finish_meeting`）：录音超时已停、云端有录音的那种；外加导入的录音（从这台电脑传的、
        手机上导入的文件与通话录音都算）已经传上云端、还停在「录音中」的那种——传完了没提交，不是「中途断了」
        （2026-09-27 S7：整份一次传上来，没有手机上的块；复核 #119）。"""
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        status = _s(_get(m, "status"))
        imported = is_imported(m)
        if not (status == "stopped" or (status == "recording" and imported)) or is_note(m) \
                or _s(_get(m, "share_state")) == "local":
            self._panel_say(mid, FINISH_BLOCKED, "warn")
            return
        if _get(m, "has_audio") is not True:
            # 导入的场云端没收到录音：分不出是手机上导入的还在传、还是从这台电脑传断了，
            # 那句话两条路都说（`IMPORTED_NO_AUDIO_TAIL`，复核 #8）
            self._panel_say(mid, IMPORTED_NO_AUDIO_TAIL if imported
                            else "云端还没有这场的录音，要在手机上补传后才能生成复盘。", "warn")
            return
        # C3：一生成，服务器就不再收这一场的录音（transcribing 之后 upload_audio 回 409），手机上没传完的块
        # 永远传不上来、补传入口也跟着消失。电脑版看不见手机上还有没有块，只能先照实问一句。
        # 导入的场整份一次传上来（只有 seq 0），没有手机上的块，这一问对它是假话，不问
        if not imported and not self._confirm(FINISH_CONFIRM_TITLE, FINISH_CONFIRM_BODY,
                                              FINISH_CONFIRM_OK):
            return
        tag = object()
        self._panel_busy(mid, "正在提交生成复盘……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.finish_meeting(mid), "正在提交生成复盘",
                          lambda seq, r, e, m_=mid: self._on_finished_meeting(m_, seq, r, e),
                          busy_tag=tag)

    def _on_finished_meeting(self, mid: int, seq: int, status: Any, err: Any) -> None:
        latest = self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, "没提交成：")
            self._after_write(mid, err)
            return
        new = _s(status) or "transcribing"
        if latest:
            for m in (self._detail.meeting(), *[x for x in self._items if _get(x, "id") == mid]):
                if m is not None and _get(m, "id") == mid and not isinstance(m, dict):
                    try:
                        m.status = new
                    except AttributeError:
                        pass
        self._poll_expired = False
        self._panel_say(mid, FINISH_DONE)
        self._render_list()
        if latest and self._view == "detail" and mid == self._detail_mid \
                and self._detail.meeting() is not None:
            self._detail.set_meeting(self._detail.meeting())
        self._after_write(mid, None)

    # ================================================================== 上传录音（2026-09-27 第二轮 S7）

    def start_upload(self, path: Any = None) -> str:
        """上传一段录音：选文件 → 本机预检 → 选「当面谈话 / 电话录音」→ 后台上传。返回这一步的中文实话；
        要紧的那几句（为什么没开始、开始了、结果）同时说在状态条上——标题行那颗键不看返回值，
        `apply_params({"focus": "upload"})` 那条路把选文件窗排到事件循环里（复核 #215），也拿不到它。

        `path` 给了就不弹选文件窗。结果说在「我的」列表的状态条上：人正开着一场、或者在团队共享，先回
        「我的」列表（传上去的是自己的记录）。同一时间只传一段：还有一段在传时不再开，只把那句
        「正在上传」连「停止」键挂回人眼前。列表筛着（只看某家客户、状态筛选）的时候先不筛了并照实说一句
        （复核 #214：新传的那一场没挂客户、还没整理，筛着就看不见「上传中」那张卡，传完的自动刷新也盯不到它）。

        **先看是不是正在传，再看有没有登录**（复核 #126）：传着的那一趟拿的是开始时的令牌，登录失效了照样在传；
        原先先判登录，传着的时候点这颗键回的是「上传不了录音：还没登录」，「停止」再也挂不回来。"""
        refused = self._upload_refusal()
        if refused:
            return refused
        if path is None:
            if not self._exec_dialogs:
                return "（没弹选文件窗）" + UPLOAD_NO_FILE
            # 过滤器第二项是「所有文件」：格式按文件头认，后缀不对的也可以选进来，预检照样嗅一次
            picked, _flt = QFileDialog.getOpenFileName(self.dialog_parent(), UPLOAD_PICK_TITLE, "",
                                                       audio_sniff.FILE_FILTER)
            if not picked:
                return UPLOAD_NO_FILE
            path = picked
        path = str(path)
        s = _settings()
        reason = recording_upload.precheck_reason(path, max_bytes=s.upload_max_bytes)
        if reason:
            # 本机预检没过：一次请求都没发，服务器上什么都没留
            text = UPLOAD_CANT_PREFIX + reason
            self._list_say(text, "warn")
            return text
        kind = ChoiceDialog.choose(self.dialog_parent(), UPLOAD_KIND_TITLE, list(UPLOAD_KIND_OPTIONS),
                                   prompt=UPLOAD_KIND_PROMPT, note=_upload_kind_note(path),
                                   exec_dialog=self._exec_dialogs)
        if kind not in dict(UPLOAD_KIND_OPTIONS):
            return UPLOAD_NO_KIND
        cleared = self._unfilter_for_upload()
        tag = object()
        self._upload_tag = tag
        self._upload_mid = None
        self._upload_stopping = False
        self._upload_said = ""
        self._upload_progress = ""
        self._upload_user = self._user
        self._panel_busy(None, UPLOAD_BUSY, tag, **self._upload_stop_action())
        if cleared:
            # 放在跳过来带的那句话的位置上：进度一刷新「正在上传」那一句就换字，这句接在它前面不跟着没
            self._list_notice = cleared
            self._render_list_state()
        created = self.upload_created
        max_bytes = s.upload_max_bytes
        # 不预挂当前的客户筛选：上传的是哪家的录音由人事后在「本场信息」里关联，不替他猜
        job = lambda c, cancel, progress: recording_upload.import_recording(  # noqa: E731
            c, path, segment_kind=kind, cancel=cancel, progress=progress,
            on_created=lambda mid: created.emit(int(mid)), max_bytes=max_bytes)
        task = self._task(job, "正在上传录音", writes=True, quit_note=UPLOAD_QUIT_NOTE)
        # 退出会把它打断、这一趟作废：标题栏 × / Alt+F4 也要先问一句（壳层按 `brain_tasks.asking_tasks()`，
        # 它含 `interrupting_tasks()` 那几个）
        task.interrupts_on_quit = True
        task.progress.connect(lambda text, t=tag: self._on_upload_progress(text, t))
        task.done.connect(lambda r, e, t=tag: self._on_upload_done(r, e, t))
        task.finished.connect(lambda t=tag: self._on_upload_finished(t))
        self._busy_until_finished(task, tag)
        self._upload_task = task
        self._sync_upload_btn()
        self._start(task)
        return _sentence(UPLOAD_STARTED) + cleared if cleared else UPLOAD_STARTED

    def _upload_refusal(self) -> str:
        """上传前不用弹窗就能判的那几条（先回「我的」列表：传上去的是自己的记录）。拒了返回那句话（已经说在
        状态条上）；能往下走返回空串。先看是不是正在传、再看有没有登录（复核 #126）。"""
        why = self._offline_reason()
        self.show_view("mine", load=self._entered and not why)
        if self.upload_running():
            if self._is_other(self._upload_user):
                # 换了账号之后上一个账号那一段还在传：不把「停止」交给新账号（停下它是删上一个账号的记录）
                text = self._other_account(self._upload_user) + UPLOAD_OTHER_RUNNING
                self._list_say(text, "warn")
                return text
            self._announce_busy(None, self._upload_line(), self._upload_tag,
                                **self._upload_stop_action())
            return UPLOAD_WAIT_STOPPING if self._upload_stopping else UPLOAD_ONE_AT_A_TIME
        if why:
            text = UPLOAD_CANT_PREFIX + why
            self._list_say(text, "warn", _CANT_UPLOAD_TAG)   # 登录回来就摘（`_check_identity` 的 back 那一路）
            return text
        return ""

    def _unfilter_for_upload(self) -> str:
        """开始上传前，列表筛着就先不筛（复核 #214）：新传的那一场没挂客户（不预挂客户筛选，见 `start_upload`）、
        状态是「录音中」，只看某家客户、或者状态筛的是别的，「上传中」那张卡就不在列表里，传完之后的自动刷新也盯不到它
        ——手册上「传的时候那一场在列表里标「上传中」」落了空。关键词不动（人自己敲的，而且新的那一场本来就没有主题）。
        返回照实说的那一句（没筛着返回空串）。"""
        what: List[str] = []
        if self._customer_filter is not None:
            cid, name = self._customer_filter
            what.append(f"只看「{name or f'客户 #{cid}'}」")
        status = self._chips.value() or ""
        hides = status not in ("", "recording")
        if hides:
            label = dict(present.STATUS_FILTERS).get(status, "")
            what.append(f"状态「{label}」" if label else "按状态筛")
        if not what:
            return ""
        if hides:
            self._chips.set_value("")
        if self._customer_filter is not None:
            self._customer_filter = None
            self._refilter()                       # 按不筛重取列表（「上传中」那张卡要在里面）
        else:
            self._render_list()
        return UPLOAD_CLEARED_FILTER.format(what="、".join(what))

    def _upload_stop_action(self) -> Dict[str, Any]:
        """「正在上传」那一句上的键：还没按停就摆「停止」，按过了就不再摆。"""
        if self._upload_stopping:
            return {}
        return {"action_text": UPLOAD_STOP_ACTION, "on_action": self.cancel_upload}

    def _upload_line(self) -> str:
        """把「正在上传」那一句重新挂上时说什么：按过停是「正在停止上传」，否则是最近一句进度。"""
        if self._upload_stopping:
            return UPLOAD_STOPPING
        return self._upload_progress or UPLOAD_BUSY

    def _is_upload_note(self, note: Any) -> bool:
        return (note is not None and note[0] == "loading" and self._upload_tag is not None
                and len(note) > 2 and note[2] is self._upload_tag)

    def cancel_upload(self) -> None:
        """「停止」：请求中断（读下一块之前会停；卡在一次发送上、或者在等回话时，客户端的守望线程约一秒内关掉连接），
        那一句换成「正在停止上传……」（不再摆键）。服务器上那场记录由上传那一趟自己收拾，结果回来时照它说的讲。

        退出确认框那一句与这颗键的悬停当场换掉（复核 #107 / #129）：还说「还没传完、退出会中断」「可以停止」就是假话。
        那一场的卡片与详情同样当场换成停止的说法（复核 #210：还挂着「传完会自动提交生成复盘」，同一屏上自相矛盾），
        直到这一趟收尾（`_stopping_ids`）。"""
        task = self._upload_task
        if task is None:
            return
        self._upload_stopping = True
        # 已经在作废了：标题栏 × 不用再为它另问一句（问了也只是把同一件事说第二遍）；菜单「退出」照样问，
        # 说的是它正在停、正在清理
        task.interrupts_on_quit = False
        task.quit_note = UPLOAD_STOPPING_QUIT_NOTE
        task.cancel()
        tag = self._upload_tag
        self._drop_busy(tag)
        self._panel_busy(None, UPLOAD_STOPPING, tag)
        self._sync_upload_btn()
        self._sync_detail_uploading()
        self._render_list()

    def _stopping_ids(self) -> Set[int]:
        """按了「停止」、还没收完的那一场（空 = 没有）。只算还标着「上传中」的：结果回来已经放开了的不算；
        上一个账号那一趟不算（新账号的列表上本来就不标它）。"""
        mid = self._upload_mid
        if not self._upload_stopping or mid is None or mid not in self._uploading \
                or self._is_other(self._upload_user):
            return set()
        return {mid}

    def _sync_detail_uploading(self) -> None:
        """把「哪几场正在上传、其中哪一场按了停止」交给详情（卡片那边随 `_render_list` 一起交）。"""
        self._detail.set_uploading(self._uploading, stopping=self._stopping_ids())

    def _on_upload_progress(self, text: str, tag: Any) -> None:
        if tag is not self._upload_tag:
            return
        mid = self._upload_mid
        if mid is not None and text == recording_upload.KEPT_AUDIO_ARRIVED.format(mid=mid):
            self._upload_said = text                # 结果那句接着说：录音其实到了、改为直接提交
        else:
            self._upload_progress = text
        if not self._upload_stopping:
            self._busy_progress(text, tag)

    def _on_upload_created(self, mid: Any) -> None:
        """上传那一趟在服务器上建好了那一场（从线程里发、排队送到这里）：列表与详情上标「上传中」，
        人在「我的」列表上就安静地重取一遍，让那一场马上出现。"""
        mid = _int(mid)
        if mid is None:
            return
        self._upload_mid = mid
        if self._is_other(self._upload_user):
            return                                  # 上一个账号的那一场：新账号的列表里没有它，不标、不重取
        self._uploading.add(mid)
        self._sync_detail_uploading()
        self._render_list()
        if self._entered and self._scope == "mine":
            self._load_list(quiet=True)

    def _is_other(self, user: str) -> bool:
        """`user` 开的那一趟，现在是不是换了人（同 `_check_identity`：两边账号名都不为空并且不同）。
        同一个人重新登录、令牌换了都不算。"""
        return bool(user) and bool(self._user) and user != self._user

    @staticmethod
    def _other_account(user: str) -> str:
        return OTHER_ACCOUNT_PREFIX.format(user=present.plain(user))

    def _upload_after_switch(self) -> None:
        """真换了账号（`_reset_data` 已经把「正在上传」那一句连「停止」清掉）之后，还在传的那一段怎么说：
        是上一个账号开的，就在新账号的列表上说一句它还在传（不给「停止」）；换回了开它的那个人，
        把那一场的「上传中」与那一句（连「停止」）挂回来。"""
        if not self.upload_running():
            return
        self._sync_upload_btn()
        if self._is_other(self._upload_user):
            # 记成「人不在的时候说的」：换账号常常是进页那一下才发现的，别让紧接着的摘旧话当场摘掉（七次复核）
            self._list_say(self._other_account(self._upload_user) + UPLOAD_OTHER_STILL, away=True)
            return
        if self._upload_mid is not None:
            self._uploading.add(self._upload_mid)
            self._sync_detail_uploading()
        self._panel_busy(None, self._upload_line(), self._upload_tag, **self._upload_stop_action())
        self._render_list()

    def _on_upload_done(self, result: Any, err: Any, tag: Any) -> None:
        """上传那一趟回来了（写的结果，永远要交代）。失败时那句话里已经写明服务器上那场怎么收拾的
        （`upload.UploadFailed`），原样摆出来、不给重试键——重传要重新选文件。
        中途换了账号：结果照样说，但记在上一个账号头上，不碰新账号的列表与详情（`_upload_done_elsewhere`）。
        本机登录已经失效（复核 #126）：身份失效那一句连「去设置登录」留着，结果接在前面说（`_say_while_logged_out`）；
        不重取、不打开那一场（读它也是「没登录」，人会被拽进一句「记录 #N 没取回来」），也不说「本页会自动刷新」
        （轮询停着）。同一个人登录回来，页面照常重取。
        没成那句的开头按服务器上那场的下落挑（`_upload_failed_lead`）：录音其实在服务器上、或者到没到说不准的，
        不说「录音没传成」（四次复核 fresh-eyes：照它再传一遍就是两场同样的录音）。登录着的时候没成的那一句照错误摆、
        同时记成结果（`_result_failure`，五次复核）：随后登出、换账号都认得出，不被身份失效那句顶掉。
        结果记在「我的」列表上（回去就看得到），人此刻开着的正是这一场、或者停在团队共享那一边时，那一处也说一句
        （`_upload_say` / `_mirror_result`，复核 #17 (a)/(b)）；传成了自动打开那一场时，打开之后在那一场上也说。"""
        said, self._upload_said = self._upload_said, ""
        if self._is_other(self._upload_user):
            self._upload_done_elsewhere(err)
            return
        mid = _int(result) if err is None else getattr(err, "meeting_id", None)
        if isinstance(mid, int):
            self._uploading.discard(mid)
            self._sync_detail_uploading()
        logged_out = self._identity_lost
        if err is not None:
            deleted = getattr(err, "cleanup", "") == "deleted" and isinstance(mid, int)
            if deleted:
                self._forget_deleted(mid)
                if self._view == "detail" and self._detail_mid == mid:
                    self.show_list()                # 开着的正是那场空记录：它已经删掉了
            if getattr(err, "kind", "") == "cancelled":
                text = UPLOAD_STOPPED_PREFIX + str(getattr(err, "cleanup_note", "") or "")
                if logged_out:
                    self._say_while_logged_out(text, "warn", mid)
                else:
                    self._upload_say(mid, text, "warn")
            elif logged_out:
                why = str(getattr(err, "message", "") or "").strip()
                self._say_while_logged_out(_upload_failed_lead(err) + why, "warn", mid)
            else:
                # 照错误摆（要重新登录的连「去设置登录」），同时记成结果（`_result_failure`，五次复核）：人不在的时候
                # 说的这一句，登出、换账号时原先认不出、被身份失效那句顶掉
                lead = _upload_failed_lead(err)
                self._list_note = _result_failure(err, lead, mid)
                self._list_notice = ""
                self._mirror_result(mid, "", err=err, prefix=lead)
            self._render_list()
            if isinstance(mid, int) and self._entered and not logged_out:
                # 留下的那场（录音其实到了 / 删没删成）摆出来、删掉的那场让服务器确认没了
                self._list_reads.bump()
                self._load_list(quiet=True)
                self._reload_if_open(mid)
            return
        if logged_out:
            self._say_while_logged_out(said + UPLOAD_DONE_LOGGED_OUT if said else UPLOAD_DONE_LOGGED_OUT,
                                       "info", mid)
            self._render_list()
            return
        text = said + UPLOAD_DONE if said else UPLOAD_DONE
        self._upload_say(mid, text)
        self._poll_expired = False
        if self._entered:
            self._list_reads.bump()
            self._load_list(quiet=True)
            self._reload_if_open(mid)
        self._sync_poll()
        # 传成了，只在人还停在「我的」列表上时打开新的那一场；人走开了 / 开了别的场只说结果，不把人拽回来
        if mid is not None and self._entered and self._view == "list" and self._scope == "mine":
            self.open_meeting(mid)
            # 列表那一句这时藏在后面：打开之后在那一场上接着说（「打开之后才说」的那一格，同 `notice` 参数）
            self._detail_notice = (mid, text)
            self._render_detail_state()

    def _upload_say(self, mid: Optional[int], text: str, tone: str = "info") -> None:
        """上传的结果：记在「我的」列表上（带 `_RESULT_TAG`，复核 #204 / #209），人此刻看的是别处时那一处也说一句
        （`_mirror_result`，复核 #17）。"""
        self._list_say(text, tone, (_RESULT_TAG, mid))
        self._mirror_result(mid, text, tone)

    def _upload_done_elsewhere(self, err: Any) -> None:
        """上传跑到一半换了账号，这一趟是上一个账号的：结果说在新账号的列表上（写不丢），记在上一个账号头上。
        不标、不重取、不打开那一场——新账号读它是 404「记录不存在」，列表里也永远不会有它。
        「录音其实到了、改为直接提交」那一句不再接：成了就是成了，那一句只对开它的人有用。
        没传成也只说一句 warn、不摆键（复核 #110）：按错误摆的话，上一个账号的令牌过期（401）会给新账号摆一颗
        「去设置登录」，他登录了也救不回那一个账号的这一趟。"""
        who = self._other_account(self._upload_user)
        if err is None:
            text, tone = who + UPLOAD_OTHER_DONE, "info"
        elif getattr(err, "kind", "") == "cancelled":
            text, tone = who + UPLOAD_OTHER_STOPPED + str(getattr(err, "cleanup_note", "") or ""), "warn"
        else:
            why = str(getattr(err, "message", "") or "").strip()
            text, tone = who + "的" + _upload_failed_lead(err) + why, "warn"
        self._list_say(text, tone)
        # 新账号停在团队共享那一边时那边也说一句（复核 #17 (b)）；编号不给：新账号手上同号的那一场是他自己的
        self._mirror_result(None, text, tone)

    def _say_while_logged_out(self, text: str, tone: str, mid: Optional[int] = None, *,
                              detail: bool = False) -> None:
        """本机登录失效时回来的上传 / 重新生成结果（复核 #126）：状态条上那句身份失效的话连「去设置登录」留着，结果接在
        前面说。记成 ("error", 错, 结果 + 身份失效那句, None, 结果, 语气, 编号)：同一个人登录回来（`_check_identity` 的
        back 那一路）只划掉后半句、结果留着；换成别的账号时按「上一个账号（名字）的记录 #编号」接着说（复核 #209）。
        `detail`：说在详情上（重新生成的那一场正开着，四次复核 F3），同样七格、同样处理。"""
        err = BrainError("no_session", self._no_identity)
        kept = bool(self._items) or self._detail.meeting() is not None
        prefix = IDENTITY_LOST_PREFIX if kept else IDENTITY_LOST_BARE
        note = ("error", err, _sentence(text) + prefix, None, text, tone, mid)
        if detail:
            self._detail_note = note
            self._detail_notice = None
            self._render_detail_state()
            return
        self._list_note = note
        self._list_notice = ""
        self._render_list_state()

    def _reload_if_open(self, mid: Optional[int]) -> None:
        """人正开着那一场（上传中点进去看过）：安静地重取一遍——上传那一趟改了它的状态与有没有录音。"""
        if mid is not None and self._view == "detail" and self._detail_mid == mid:
            self._detail_reads.bump()
            self._load_detail(quiet=self._detail.meeting() is not None)

    def _on_upload_finished(self, tag: Any) -> None:
        if tag is not self._upload_tag:
            return
        if self._upload_mid is not None:
            self._uploading.discard(self._upload_mid)
        self._upload_task = None
        self._upload_tag = None
        self._upload_mid = None
        self._upload_stopping = False
        self._upload_progress = ""
        self._upload_user = ""
        self._sync_detail_uploading()
        self._sync_upload_btn()
        self._render_list()
        carried, self._carried_for_upload = self._carried_for_upload, ""
        if carried:
            self._release_carried(carried)

    def _release_carried(self, carried: str) -> None:
        """换人时存下的上一个账号的结果（`_say_carried`）：这一趟的结果已经说了，接在它前面，谁也不吃掉谁。"""
        if self._list_notice and _sentence(self._list_notice) == carried:
            self._list_notice = ""                      # 还并排摆着的那一份：并进来，别说两遍
        note = self._list_note
        if note is None:
            self._list_say(carried)
            return
        if note[0] == "message":
            self._list_note = ("message", carried + str(note[1])) + tuple(note[2:])
        elif note[0] == "error":
            head = (carried + str(note[4]),) if len(note) > 5 else ()
            self._list_note = (note[:2] + (carried + str(note[2]),) + tuple(note[3:4]) + head
                               + tuple(note[5:]))
        else:
            self._list_note = self._message(carried)
        self._render_list_state()

    def _sync_upload_btn(self) -> None:
        """传着的时候不灰：再点一下把「正在上传」连「停止」挂回眼前（见 `UPLOAD_RUNNING_TIP`）；
        传着的是上一个账号的那一段时，点了只说一句它还在传（不交出「停止」）；按过「停止」、还在收尾时说
        正在停止（`UPLOAD_STOPPING_TIP`，复核 #129：那时已经停不了第二次了）。"""
        if not self.upload_running():
            tip = UPLOAD_TIP
        elif self._is_other(self._upload_user):
            tip = UPLOAD_OTHER_RUNNING_TIP
        elif self._upload_stopping:
            tip = UPLOAD_STOPPING_TIP
        else:
            tip = UPLOAD_RUNNING_TIP
        self._upload_btn.setToolTip(tip)

    def upload_running(self) -> bool:
        """这一页有一段录音正在上传（任务还没收尾）。"""
        return self._upload_task is not None

    # ================================================================== 重新生成复盘（2026-09-27 第二轮 S7）

    def rerun(self, mid: Any = None) -> None:
        """「重新生成复盘」。闸在这里（服务器不拦「录音超时已停」）：上传中 → 笔记 → 只存手机 / 状态不对 →
        上一次「不确定成没成」、还在按住的那几分钟里 → 正在跑 / 正在看转写 → 还有改动在保存；
        复盘失败的场先看有没有转写；已复盘的直接问一句再发。"""
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        if is_note(m):
            self._panel_say(mid, RERUN_NOTE_NOT_READY, "warn")
            return
        status = _s(_get(m, "status"))
        if _s(_get(m, "share_state")) == "local" or status not in ("analyzed", "failed"):
            self._panel_say(mid, RERUN_BLOCKED, "warn")
            return
        if self._rerun_held(mid):
            # 服务器可能还在跑上一次（跑完之前读回来的是旧状态）：再发就是两轮一起跑同一场
            self._panel_say(mid, RERUN_MAYBE_RUNNING, "warn")
            return
        if mid in self._rerun_tags:
            self._announce_busy(mid, RERUN_BUSY, self._rerun_tags[mid])
            return
        if mid in self._rerun_checking:
            self._announce_busy(mid, RERUN_CHECKING, self._rerun_checking[mid])
            return
        if self._pending_writes.get(mid):
            self._panel_say(mid, RERUN_WAIT_SAVE, "warn")
            return
        if status == "failed":
            self._check_transcript_then_rerun(mid)
            return
        self._confirm_and_rerun(mid)

    def _check_transcript_then_rerun(self, mid: int) -> None:
        """复盘失败的场：重新生成只重跑分析、不重新转写。转写那一步就失败的场服务器上一段转写都没有，
        重跑出来是一份空复盘——先取一次转写，一段都没有就照实说，不发。"""
        tag = object()
        spot = self._spot(mid)
        user = self._user
        self._rerun_checking[mid] = tag
        self._panel_busy(mid, RERUN_CHECKING, tag)
        task = self._task(lambda c, _cancel, _progress: c.get_transcript(mid), "看这场有没有转写")
        task.done.connect(lambda r, e, m_=mid, t=tag, s=spot, u=user:
                          self._on_transcript_checked(m_, r, e, t, s, u))
        task.finished.connect(lambda m_=mid: self._rerun_checking.pop(m_, None))
        self._busy_until_finished(task, tag)
        self._start(task)

    def _on_transcript_checked(self, mid: int, result: Any, err: Any, tag: Any, spot: str,
                               user: str = "") -> None:
        if self._is_other(user):
            return                                  # 上一个账号那一场的读取：换了人，同别的读取一样作废
        if not self._entered or self._spot(mid) != spot:
            # 人已经走开了（离开页面 / 换了一场）：这只是一次读取，不替他接着弹确认框，可也不能一声不吭——
            # 他会以为已经在重新生成了。说一句没接着做（说在这一场此刻所在的那一处；离开了页面就留到下一趟），
            # 查转写出了错的这一句同样盖得住。「正在看……」那一句由 finished 摘掉
            self._panel_say(mid, RERUN_LEFT, "warn")
            return
        if err is not None:
            self._panel_fail(mid, err, RERUN_CHECK_FAILED, lambda m_=mid: self.rerun(m_))
            return
        self._drop_busy(tag)
        if not list(result or []):
            self._panel_say(mid, RERUN_NO_TRANSCRIPT, "warn")
            return
        self._confirm_and_rerun(mid)

    def _confirm_and_rerun(self, mid: int) -> None:
        """问一句再发。发出去的这一刻记下时刻、这一场的状态与账号（复核 #108 / #121 / #123）：「不确定」回来时
        按住从这一刻算、拿这一刻的状态比——回来那一刻这一场可能既不在详情也不在列表里（人换了客户筛选、先回了
        列表），那时再取就是空串，随后任何一次读回来都「不一样」，按住当场就放开。"""
        if not self._confirm(*_CONFIRMS["rerun"]):
            return
        tag = object()
        user = self._user
        started = time.monotonic()
        status0 = _s(_get(self._meeting_for(mid), "status"))
        self._rerun_tags[mid] = tag
        self._rerun_by[mid] = user
        self._panel_busy(mid, RERUN_BUSY, tag)
        self._detail.set_rerun_busy(True, mid)
        # 跑着的时候退出要问（复核 #124）：`asks_on_quit`，标题栏 × 也照样问（壳层按 `brain_tasks.asking_tasks()`）
        self._start_write(mid, lambda c, _cancel, _progress: c.rerun_debrief(mid), "正在重新生成复盘",
                          lambda seq, r, e, m_=mid, u=user, t0=started, s0=status0:
                          self._on_rerun_done(m_, seq, r, e, u, t0, s0),
                          busy_tag=tag, quit_note=rerun_quit_note(_settings().rerun_s),
                          on_finished=lambda m_=mid, u=user: self._on_rerun_finished(m_, u),
                          asks_on_quit=True)

    def _on_rerun_done(self, mid: int, seq: int, result: Any, err: Any, user: str = "",
                       started: Optional[float] = None, status0: str = "") -> None:
        """重新生成回来了（写的结果，永远要交代）。三种：

        - 超时 / 断连（请求可能已经到了服务器的那种）/ 网关 504（`_rerun_maybe_ran`）：服务器可能还在跑
          （nginx 切断之后照样会提交）——说「不确定」，列表与这一场都重读；跑完之前重读回来的还是旧状态，所以这一场
          从发出去那一刻（`started`）起按住 `_rerun_hold_s()` 秒（`_hold_rerun`）；**不说失败、不摆重试键**
          （盲重试就是再跑一整轮模型调用、两轮一起跑）；
        - 别的错（409 这类，以及请求根本没出去的连接失败）：原话，照错误摆，同时记成结果（`_panel_fail(result=True)`，
          五次复核：原先是认不出的四格，人不在的时候说的这一句随后一登出就被身份失效那句顶掉）；
        - 回了全量：status=failed 也是 200，那是失败（原因照服务器说）；其余是成了。同一场原地换上，
          页签与滚动不动。
        中途换了账号（`user` 不是现在这个人）：结果照样说在列表上、记在上一个账号头上，不重取；「不确定」的照样
        按住（记在那个账号名下，换回去才摆出来）。
        本机登录已经失效（四次复核 F3，#126 的重新生成这一侧）：结果走 `_rerun_say` 接在身份失效那句前面（「去设置登录」
        留着），没成的也记成结果（登录回来留着、换账号带过去——原先是不带记号的错，#209 摘不到）。"""
        if started is None:
            started = time.monotonic()
        if self._is_other(user):
            self._rerun_done_elsewhere(mid, user, result, err, started, status0)
            return
        latest = self._write_done(mid, seq)
        if err is not None:
            if _rerun_maybe_ran(err):
                self._hold_rerun(mid, user, started, status0)
                self._rerun_say(mid, RERUN_UNSURE, "warn")
                self._after_write(mid, None)
                return
            if self._identity_lost:
                why = str(getattr(err, "message", "") or "").strip()
                self._rerun_say(mid, RERUN_FAILED_PREFIX + why, "warn")
            else:
                self._panel_fail(mid, err, RERUN_FAILED_PREFIX, result=True)     # 记成结果（五次复核）
                if self._spot(mid) != "detail":
                    self._mirror_result(mid, "", err=err, prefix=RERUN_FAILED_PREFIX)   # 复核 #17 (b)
            self._after_write(mid, err)
            return
        if result is not None and latest:
            self._apply_meeting(result)
        if _s(_get(result, "status")) == "failed":
            reason = present.plain(_get(result, "fail_reason")) or present.FAILED_NO_REASON
            self._rerun_say(mid, RERUN_FAILED_PREFIX + reason, "warn")
        else:
            self._rerun_say(mid, RERUN_DONE)
        if result is not None and latest:
            # 回来的就是这一场的全量、已经原地换上了：只重取列表（主题、状态变了），省一次详情请求。
            # 起初这么做是因为两次重摆挨着来，滚动条会被夹回顶上；那个毛病已在 `VisitDetail._show_built` 里
            # 修掉（2026-09-27 复核 #39），现在挨着重摆两次也不跳。
            # 作废详情读取只作废**这一场的**（复核 #207）：人跑着重新生成回了列表、又开了另一场，那一场的读取
            # 还在路上时原先照样作废，回来被当成过期的丢掉，那一场的详情一片空白、一个字都不说
            if self._view == "detail" and mid == self._detail_mid:
                self._detail_reads.bump()
            self._list_reads.bump()
            if self._entered:
                self._load_list(quiet=True)
            self._sync_poll()
            return
        self._after_write(mid, None)

    def _rerun_say(self, mid: int, text: str, tone: str = "info") -> None:
        """重新生成的结果：照常走 `_result_say`；本机登录已经失效时走 `_say_while_logged_out`（开着这一场就说在详情上），
        身份失效那一句连「去设置登录」留着（四次复核 F3：原先整句顶掉，机器明明还没登录、轮询停着，状态条只剩「复盘已
        重新生成」）。"""
        if self._identity_lost:
            self._say_while_logged_out(text, tone, mid, detail=self._spot(mid) == "detail")
        else:
            self._result_say(mid, text, tone)

    def _on_rerun_finished(self, mid: int, user: str = "") -> None:
        self._rerun_tags.pop(mid, None)
        self._rerun_by.pop(mid, None)
        if (user, mid) not in self._rerun_unsure and not self._is_other(user):
            self._detail.set_rerun_busy(False, mid)   # 「不确定」按住的那一场，那颗键接着灰着

    def _rerun_done_elsewhere(self, mid: int, user: str, result: Any, err: Any,
                              started: float, status0: str) -> None:
        """重新生成跑到一半换了账号：那一场是上一个账号的，新账号看不到它。结果说在新账号的列表上（写不丢），
        记在上一个账号头上；不上屏、不重取。只说一句 warn、不摆键（复核 #110：上一个账号的令牌过期时，按错误摆会给
        新账号一颗救不了那一趟的「去设置登录」）。「不确定」的照样按住、记在那个账号名下（复核 #111 / #123）：
        那句话说的是「换回那个账号之后先别急着再点」，换回去那颗键得真是灰的。"""
        who = self._other_account(user) + f"的记录 #{mid}："
        if err is not None:
            if _rerun_maybe_ran(err):
                self._hold_rerun(mid, user, started, status0)
                text, tone = who + RERUN_OTHER_UNSURE, "warn"
            else:
                why = str(getattr(err, "message", "") or "").strip()
                text, tone = who + RERUN_FAILED_PREFIX + why, "warn"
        elif _s(_get(result, "status")) == "failed":
            reason = present.plain(_get(result, "fail_reason")) or present.FAILED_NO_REASON
            text, tone = who + RERUN_FAILED_PREFIX + reason, "warn"
        else:
            text, tone = who + RERUN_DONE, "info"
        self._list_say(text, tone)
        # 新账号停在团队共享那一边时那边也说一句（复核 #17 (b)）；编号不给：新账号手上同号的那一场是他自己的
        self._mirror_result(None, text, tone)

    # ---- 「不确定成没成」之后按住那颗键（按账号记，复核 #123）----

    def _hold_rerun(self, mid: int, user: str, started: float, status0: str) -> None:
        """记下这一场「不确定成没成」：发出去那一刻的时刻与状态，记在发它的那个账号名下；从那一刻起按住
        `_rerun_hold_s()` 秒——这期间再点只说一句、不发；详情那颗键借 `set_rerun_busy` 灰着、`set_rerun_held`
        说为什么（只在是现在这个账号的时候摆）。到点（`_hold_timer`）、或者读回来的状态变了才放开；
        状态是空串（发的时候不知道）的只等到点。"""
        self._rerun_unsure[(user, mid)] = (float(started), str(status0 or ""))
        if not self._is_other(user):
            self._detail.set_rerun_busy(True, mid)
            self._detail.set_rerun_held(True, mid)
        self._arm_hold_timer()

    def _hold_key(self, mid: Optional[int]) -> Optional[Tuple[str, int]]:
        """现在这个账号名下按住的那一场的键；没有返回 None。账号名空着的记录（没登录时发的）也算现在这个人的，
        判据同 `_is_other`。"""
        if mid is None:
            return None
        for key in self._rerun_unsure:
            if key[1] == mid and not self._is_other(key[0]):
                return key
        return None

    def _rerun_held(self, mid: Optional[int]) -> bool:
        """这一场（现在这个账号的）还在按住的那几分钟里吗。已经过点的顺手放开（计时器没赶上的那一下也算数）。"""
        key = self._hold_key(mid)
        if key is None:
            return False
        if time.monotonic() - self._rerun_unsure[key][0] >= _rerun_hold_s():
            self._release_rerun_hold(key)
            return False
        return True

    def _rerun_running(self, mid: Optional[int]) -> bool:
        """这一场（现在这个账号的）正在重新生成：那颗键灰着说「正在生成」（复核 #205：这时改了目的 / 性质，
        那句话不许指向它）。上一个账号那一场同号的不算，判据同 `_show_rerun_state`。"""
        return mid is not None and mid in self._rerun_tags \
            and not self._is_other(self._rerun_by.get(mid, ""))

    def _release_rerun_hold(self, key: Tuple[str, int]) -> None:
        if self._rerun_unsure.pop(key, None) is None:
            return
        user, mid = key
        if not self._is_other(user):
            self._detail.set_rerun_held(False, mid)
            if mid not in self._rerun_tags:         # 已经又在跑一次了（到点之后人点的）：那颗键接着灰
                self._detail.set_rerun_busy(False, mid)
        self._arm_hold_timer()

    def _release_holds_if_changed(self, items: List[Any]) -> None:
        """读回来的某一场状态和发出去那一刻不一样了（失败变成已复盘、已复盘变成失败）：服务器那一轮跑完了，放开。
        状态一样说明不了什么（已复盘的跑完还是已复盘），那种等到点；发的时候不知道状态（空串）的也只等到点
        ——拿空串去比，读回来什么都「不一样」（复核 #108 / #121）。读回来的都是现在这个账号的，只看他名下的。"""
        if not self._rerun_unsure:
            return
        for m in items:
            key = self._hold_key(_get(m, "id"))
            if key is None:
                continue
            status0 = self._rerun_unsure[key][1]
            if status0 and _s(_get(m, "status")) != status0:
                self._release_rerun_hold(key)

    def _show_rerun_state(self) -> None:
        """换了账号之后（`_reset_data` 已经把详情上的「正在生成」「按住」全放开了）：把现在这个账号还在跑的、
        还按住的那几场摆回详情上（换回原来那个人时，那颗键接着灰着，复核 #111 / #123）。"""
        for mid, user in self._rerun_by.items():
            if not self._is_other(user):
                self._detail.set_rerun_busy(True, mid)
        for user, mid in list(self._rerun_unsure):
            if not self._is_other(user):
                self._detail.set_rerun_busy(True, mid)
                self._detail.set_rerun_held(True, mid)

    def _arm_hold_timer(self) -> None:
        """按住的那几场（所有账号的）里最早到点的那一刻叫醒 `_expire_rerun_holds`；一场都没有就停。"""
        if not self._rerun_unsure:
            self._hold_timer.stop()
            return
        hold = _rerun_hold_s()
        now = time.monotonic()
        left = min(t + hold - now for t, _status in self._rerun_unsure.values())
        self._hold_timer.start(max(50, int(left * 1000) + 1))

    def _expire_rerun_holds(self) -> None:
        hold = _rerun_hold_s()
        now = time.monotonic()
        for key, (t, _status) in list(self._rerun_unsure.items()):
            if now - t >= hold:
                self._release_rerun_hold(key)
        self._arm_hold_timer()

    # ================================================================== 本场信息与改关联

    def open_info(self) -> str:
        """「本场信息」小窗：选了哪一项就接着开对应的挑选窗。返回选中的动作串（取消 = 空串）。"""
        m = self._detail.meeting()
        if m is None:
            return ""
        if not self._exec_dialogs:
            if self._last_info is not None:
                self._last_info.deleteLater()
            self._last_info = VisitInfoDialog(self.dialog_parent(), m)
            return ""
        action = VisitInfoDialog.ask(self.dialog_parent(), m)
        if action:
            self.run_info_action(action)
        return action

    def run_info_action(self, action: str, mid: Any = None) -> None:
        """执行「本场信息」里选中的那一项（测试与 Win7 排查也从这里进）。"""
        mid = _int(mid) if mid is not None else self._detail_mid
        if action == ACTION_CUSTOMER:
            self._pick_customer(mid)
        elif action == ACTION_CONTACT:
            self._pick_contact(mid)
        elif action == ACTION_PURPOSE:
            self._pick_purpose(mid)
        elif action == ACTION_KIND:
            self._pick_kind(mid)
        elif action == ACTION_SHARE:
            self._toggle_share(mid)
        elif action == ACTION_DELETE:
            self.delete(mid)

    def _pick_customer(self, mid: Any) -> None:
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        current = _get(m, "customer_id")
        picked = CustomerPickDialog.choose(
            self.dialog_parent(), exec_dialog=self._exec_dialogs, on_login=self._go_login,
            title="关联客户", current_id=current if isinstance(current, int) else None,
            allow_clear=isinstance(current, int), clear_text="解除关联",
            client_factory=self.client_factory)
        if picked is None:
            return
        if picked is CustomerPickDialog.CLEAR:
            self._patch(mid, "客户", "已解除关联。", customer_id=None)
            return
        cid = _get(picked, "id")
        if not isinstance(cid, int) or isinstance(cid, bool):
            return
        name = present.plain(_get(picked, "name")) or f"客户 #{cid}"
        self._patch(mid, "客户", f"已关联到「{name}」。", customer_id=cid)

    def _pick_contact(self, mid: Any) -> None:
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        cid = _get(m, "customer_id")
        if not isinstance(cid, int) or isinstance(cid, bool):
            self._panel_say(mid, "先关联客户，才能指定联系人。", "warn")
            return
        gen = self._pick_reads.next()
        tag = object()
        self._panel_busy(mid, CONTACTS_BUSY, tag)
        task = self._task(lambda c, _cancel, _progress: c.get_customer(cid), "取联系人")
        task.done.connect(lambda r, e, g=gen, m_=mid, t=tag: self._on_contacts(g, m_, r, e, t))
        # C4：结果因代次作废（人离开了页面 / 换了一场）时 done 那头什么都不说——忙碌提示的收尾挂在
        # finished 上：还挂着的是这一次那句，就摘掉；已经换成结果或别人的提示，不动
        self._busy_until_finished(task, tag)
        self._start(task)

    def _on_contacts(self, gen: int, mid: Optional[int], customer: Any, err: Any,
                     tag: Any = None) -> None:
        if not self._pick_reads.is_current(gen):
            return
        if err is not None:
            self._panel_fail(mid, err, "联系人没取回来：", lambda m_=mid: self._pick_contact(m_))
            return
        self._drop_busy(tag)                     # 只摘自己那一句，别人挂的「正在……」不动（C21）
        m = self._meeting_for(mid)
        contacts = [c for c in (_get(customer, "contacts") or []) if isinstance(_get(c, "id"), int)]
        if not contacts:
            self._panel_say(mid, NO_CONTACTS_TEXT, "warn")
            return
        labels = {}
        options = []
        for c in contacts:
            cname = present.plain(_get(c, "name"))
            parts = [cname or f"联系人 #{_get(c, 'id')}"]
            for extra in (present.plain(_get(c, "role")), present.plain(_get(c, "phone"))):
                if extra:
                    parts.append(extra)
            label = " · ".join(parts)
            labels[_get(c, "id")] = cname or label
            options.append((_get(c, "id"), label))
        current = _get(m, "contact_id")
        name = present.plain(_get(customer, "name"))
        picked = ChoiceDialog.choose(
            self.dialog_parent(), "联系人", options, current=current, prompt=CONTACT_PROMPT,
            note=f"客户：{name}" if name else "",
            clear_text="不指定联系人" if isinstance(current, int) else "",
            exec_dialog=self._exec_dialogs)
        if picked is None:
            return
        if picked is ChoiceDialog.CLEAR:
            self._patch(mid, "联系人", "已改成不指定联系人。", contact_id=None)
            return
        self._patch(mid, "联系人", f"联系人已改成「{labels.get(picked, picked)}」。", contact_id=picked)

    def _pick_purpose(self, mid: Any) -> None:
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        current = _s(_get(m, "visit_purpose")) or None
        picked = ChoiceDialog.choose(
            self.dialog_parent(), "目的", list(_settings().visit_purposes), current=current,
            prompt=PURPOSE_PROMPT, note=PURPOSE_NOTE,
            clear_text="清除标注" if current else "", exec_dialog=self._exec_dialogs)
        if picked is None:
            return
        tail = _recap_tail(m, self._rerun_held(mid), self._rerun_running(mid))
        if picked is ChoiceDialog.CLEAR:
            self._patch(mid, "目的", "目的已清除。" + tail, visit_purpose=None)
            return
        # 服务器上存的目的不在清单里时，挑选窗多摆一项、选中返回的是原值（C30）：说给人听的那一句先过
        # plain()，发给服务器的仍是原值（一个字不动）
        shown = present.plain(str(picked)) or "清单外的值"
        self._patch(mid, "目的", f"目的已改成「{shown}」。" + tail, visit_purpose=picked)

    def _pick_kind(self, mid: Any) -> None:
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        kind, inferred = _kind_parts(_get(m, "conversation_kind"))
        options = [(k, present.kind_label(k)) for k in _settings().conversation_kinds]
        picked = ChoiceDialog.choose(
            self.dialog_parent(), "对话性质", options, current=kind or None, prompt=KIND_PROMPT,
            note=present.KIND_PICK_NOTE_INFERRED if inferred else present.KIND_PICK_NOTE,
            clear_text=present.KIND_CLEAR_TEXT if kind else "", exec_dialog=self._exec_dialogs)
        if picked is None:
            return
        tail = _recap_tail(m, self._rerun_held(mid), self._rerun_running(mid))
        if picked is ChoiceDialog.CLEAR:
            self._patch(mid, "对话性质", "对话性质已交回 AI 判定。" + tail, conversation_kind=None)
            return
        self._patch(mid, "对话性质", f"对话性质已改成「{present.kind_label(picked)}」。" + tail,
                    conversation_kind=picked)

    def _patch(self, mid: Optional[int], what: str, done_text: str, **fields: Any) -> None:
        if mid is None:
            return
        tag = object()
        self._panel_busy(mid, f"正在保存{what}……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.patch_meeting(mid, **fields),
                          f"正在改这场的{what}",
                          lambda seq, r, e, m_=mid, w=what, t=done_text:
                          self._on_patched(m_, seq, w, t, r, e), busy_tag=tag)

    def _on_patched(self, mid: int, seq: int, what: str, done_text: str, result: Any,
                    err: Any) -> None:
        latest = self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, f"{what}没改成：")
            self._after_write(mid, err)
            return
        # 不是最新那一次写的回应（后发的那次先回来了）：只说结果，不上屏——上屏就是拿旧样子盖新样子
        if result is not None and latest:
            self._apply_meeting(result)
        self._panel_say(mid, done_text)
        self._after_write(mid, None)

    def _toggle_share(self, mid: Any) -> None:
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        m = self._meeting_for(mid)
        if m is None:
            return
        state = _get(m, "share_state")
        why = share_block_reason(state)
        if why:
            self._panel_say(mid, why + "。", "warn")
            return
        want = _s(state) != "shared"
        tag = object()
        self._panel_busy(mid, "正在共享给运营……" if want else "正在撤回共享……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.set_share(mid, want), "正在改共享",
                          lambda seq, r, e, m_=mid, w=want: self._on_shared(m_, seq, w, r, e),
                          busy_tag=tag)

    def _on_shared(self, mid: int, seq: int, want: bool, result: Any, err: Any) -> None:
        latest = self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, "共享没改成：")
            self._after_write(mid, err)
            return
        if result is not None and latest:
            self._apply_meeting(result)
        self._panel_say(mid, SHARED_TEXT if want else present.UNSHARED_DONE)
        self._after_write(mid, None)

    def _build_customer(self, name: str) -> None:
        """「建档并关联」：去客户页新建一家（名称预填录音里识别出的），建完那边把这场关联上。"""
        mid = self._detail_mid
        if mid is None:
            return
        self.go("customers", {"focus": "new", "name": str(name or ""), "link_meeting_id": mid})

    def _go_login(self) -> None:
        self.go("settings", {"focus": "account"})

    # ================================================================== 写（C2 / C3）

    def _start_write(self, mid: int, job: Callable[..., Any], label: str,
                     on_done: Callable[[int, Any, Any], Any], *, busy_tag: Any = None,
                     quit_note: str = "", on_finished: Optional[Callable[[], Any]] = None,
                     asks_on_quit: bool = False) -> int:
        """发一次写。这一场记一个新的写序号（回来时据此判「是不是最新那一次」），记为「在路上」，
        并作废写之前发出去的详情读取（它们读的是写之前的样子）。`on_done(序号, 结果, 错)`。
        `busy_tag`：这次写挂的那句「正在……」，收尾时摘掉（C21）。`quit_note`：它在跑时退出，
        确认框说的那句（重新生成复盘要等三分钟，缺省那句的「约 25 秒」对它不对）。`on_finished`：
        另一样收尾（放开那颗键），同样挂在 finished 上。`asks_on_quit`：它在跑时标题栏 × 也要问
        （重新生成复盘，复核 #124；壳层按 `brain_tasks.asking_tasks()`）。返回写序号。"""
        self._write_counter += 1
        seq = self._write_counter
        self._write_seq[mid] = seq
        self._pending_writes.setdefault(mid, set()).add(seq)
        if mid == self._detail_mid:
            self._detail_reads.bump()
        task = self._task(job, label, writes=True, quit_note=quit_note)
        if asks_on_quit:
            # 普通属性（`BrainTask` 的第二个举手标志，与 `interrupts_on_quit` 同一套：主线程读写）
            task.asks_on_quit = True
        task.done.connect(lambda r, e, s=seq: on_done(s, r, e))
        # 兜底：万一 done 没发（线程被杀），「在路上」也要划掉，不然这一场的读取永远被挡着
        task.finished.connect(lambda m=mid, s=seq: self._write_end(m, s))
        if on_finished is not None:
            task.finished.connect(on_finished)
        if busy_tag is not None:
            self._busy_until_finished(task, busy_tag)
        self._start(task)
        return seq

    def _write_end(self, mid: int, seq: int) -> None:
        live = self._pending_writes.get(mid)
        if live is not None:
            live.discard(seq)
            if not live:
                del self._pending_writes[mid]

    def _write_done(self, mid: int, seq: int) -> bool:
        """写回来了：划掉「在路上」，返回它是不是这一场最新那一次写。"""
        self._write_end(mid, seq)
        return self._write_seq.get(mid) == seq

    def _after_write(self, mid: Optional[int], err: Any) -> None:
        """写回来之后：写之前发出去的读取一律作废，再安静地重取——写成了重取列表；开着这一场就重取详情
        （写失败也取，看看服务器上到底是什么样；要登录 / 没权限这类重取也没用的不取）。"""
        fatal = getattr(err, "kind", "") in _FATAL_KINDS
        if err is None:
            self._list_reads.bump()
            if self._entered:
                self._load_list(quiet=True)
        if mid is not None and mid == self._detail_mid and self._view == "detail":
            self._detail_reads.bump()
            if self._entered and not fatal:
                self._load_detail(quiet=self._detail.meeting() is not None)
        self._sync_poll()

    # ================================================================== 删除 / 待办

    def delete(self, mid: Any = None) -> None:
        """删这场录音：先问一句（危险动作，缺省焦点在「取消」），再 DELETE。已共享的 409 原话照说。"""
        mid = _int(mid)
        if self._refuse_uploading(mid):
            return
        if mid is None or self._meeting_for(mid) is None:
            return
        if not self._confirm(DELETE_CONFIRM_TITLE, DELETE_CONFIRM_BODY, DELETE_CONFIRM_OK):
            return
        tag = object()
        self._panel_busy(mid, "正在删除这场录音……", tag)
        self._start_write(mid, lambda c, _cancel, _progress: c.delete_meeting(mid), "正在删除这场录音",
                          lambda seq, r, e, m_=mid: self._on_deleted(m_, seq, e), busy_tag=tag)

    def _on_deleted(self, mid: int, seq: int, err: Any) -> None:
        self._write_done(mid, seq)
        if err is not None:
            self._panel_fail(mid, err, "没删成：")
            self._after_write(mid, err)
            return
        self._forget_deleted(mid)
        if self._view == "detail" and self._detail_mid == mid:
            self.show_list()
        self._list_note = self._message(DELETED_TEXT)
        self._list_notice = ""
        self._render_list()
        self._after_write(mid, None)

    def _forget_deleted(self, mid: int) -> None:
        """服务器上这一场删掉了（人点了删除，或者上传没成、空记录收拾掉了）：从手上那份里拿掉。

        C2：删之前发出去的列表读取（安静刷新、轮询）晚回来会把它摆回去——先作废它们，
        再记进本地的已删名单：之后读回来的结果里一律滤掉，直到删之后发出去的读取确认它也没了。"""
        self._list_reads.bump()
        self._tombstones[mid] = self._list_reads.value
        before = len(self._items)
        self._items = [m for m in self._items if _get(m, "id") != mid]
        if self._total is not None and len(self._items) < before:
            self._total = max(0, self._total - 1)

    def _confirm(self, title: str, body: str, confirm_text: str) -> bool:
        """问一句。`_confirm_dialogs=False` 直接放行（测试用）；`_exec_dialogs=False` 只建不弹、
        按没确认算——没人点「删除」就不该删。QDialog 不是 QMessageBox。"""
        if not self._confirm_dialogs:
            return True
        dlg = _make_confirm(self.dialog_parent(), title, body, confirm_text)
        if not self._exec_dialogs:
            if self._last_confirm is not None:
                self._last_confirm.deleteLater()
            self._last_confirm = dlg
            return False
        try:
            return int(dlg.exec()) == 1
        finally:
            dlg.deleteLater()

    def _on_todo(self, card_id: int, resolved: bool) -> None:
        mid = self._detail_mid
        if mid is None:
            return
        seq = self._start_write(mid, lambda c, _cancel, _progress: c.set_card(mid, card_id,
                                                                                resolved=resolved),
                                "正在改待办",
                                lambda s, r, e, m_=mid, c_=card_id: self._on_todo_done(m_, c_, s, r, e))
        self._todo_seq[(mid, card_id)] = seq

    def _on_todo_done(self, mid: int, card_id: int, seq: int, card: Any, err: Any) -> None:
        self._write_done(mid, seq)
        # 回滚与上屏按**这张卡**最新那一次判，不按这一场（C22）：先勾 A、再勾 B，A 没存上时它不是这一场
        # 最新的写，照「按场」判就不放回去，A 在界面上一直显示已勾，服务器上其实没改
        latest = self._todo_seq.get((mid, card_id)) == seq
        if latest:
            self._todo_seq.pop((mid, card_id), None)
        if self._detail.mid() != mid:
            if err is not None:
                self._list_note = ("error", err, "待办没改成：", None)
                self._list_notice = ""
                self._render_list_state()
            self._after_write(mid, err)
            return
        if err is not None:
            # 后面又勾过一次（还在路上或已经回来）：框上是人最后那一下，不拿这一次的失败去翻它
            if latest:
                self._detail.revert_todo(card_id)
            self._detail_note = ("error", err, "待办没改成：", None)
            self._detail_notice = None
            self._render_detail_state()
            self._after_write(mid, err)
            return
        if card is not None and latest:
            self._detail.apply_card(card)
        self._after_write(mid, None)

    # ================================================================== 「···」菜单

    def show_card_menu(self, mid: Any = None) -> QMenu:
        """一张卡片的「···」菜单：查看 / 关联客户… / 复制纪要 / 删除这场录音。

        `mid` 为空时对第一张卡片弹（给 Win7 排查脚本用）；一张卡片都没有时弹一个全置灰、
        每项都说为什么的菜单，不抛。菜单在 `QCursor.pos()` 弹（Qt5 没有 `globalPosition()`）。
        """
        mid = _int(mid)
        if mid is None:
            first = self._list.first_meeting()
            mid = _int(_get(first, "id")) if first is not None else None
        m = self._meeting_for(mid)
        menu = QMenu(self.dialog_parent())
        menu.setObjectName("visitCardMenu")
        menu.setToolTipsVisible(True)
        view = menu.addAction(MENU_VIEW)
        link = menu.addAction(MENU_LINK)
        copy = menu.addAction(MENU_COPY)
        menu.addSeparator()
        delete = menu.addAction(MENU_DELETE)
        if m is None:
            for act in (view, link, copy, delete):
                act.setEnabled(False)
                act.setToolTip(MENU_EMPTY_TIP)
        elif mid in self._uploading:
            # 这一场的录音正从这台电脑上传：服务器上它还没录音，四项都等传完（卡片上的「···」本来就灰着，
            # 这里兜住键盘与排查脚本那条路）
            for act in (view, link, copy, delete):
                act.setEnabled(False)
                act.setToolTip(self._upload_tip(mid))
        else:
            view.triggered.connect(lambda _c=False, x=mid: self.open_meeting(x))
            link.setToolTip("把这场挂到一家客户名下（或换一家、解除关联）")
            link.triggered.connect(lambda _c=False, x=mid: self._pick_customer(x))
            ready = _s(_get(m, "status")) == "analyzed"
            copy.setEnabled(ready)
            copy.setToolTip("" if ready else present.MINUTES_NOT_READY)
            copy.triggered.connect(lambda _c=False, x=mid: self.copy_minutes(x))
            delete.setToolTip("录音原件会被真删、找不回来；转写与复盘会留着")
            delete.triggered.connect(lambda _c=False, x=mid: self.delete(x))
        if self._last_menu is not None:
            try:
                self._last_menu.deleteLater()
            except RuntimeError:
                pass
        self._last_menu = menu
        if self._exec_dialogs:
            menu.exec(QCursor.pos())
        return menu

    # ================================================================== 轮询

    def _has_transcribing_items(self) -> bool:
        return any(_s(_get(m, "status")) == "transcribing" and _s(_get(m, "share_state")) != "local"
                   for m in self._items)

    def _has_transcribing(self) -> bool:
        if self._has_transcribing_items():
            return True
        d = self._detail.meeting()
        # 读回来「记录不存在」的那一场不算（C25）：手上那份旧数据还写着转写中，可它已经没了
        return (self._view == "detail" and d is not None and not self._detail_gone
                and _s(_get(d, "status")) == "transcribing")

    def _halt_on_fatal(self, err: Any, *, detail: bool = False) -> None:
        """读取碰上重试也没用的错（要登录、没权限、没配地址、断网、地址不在授权名单）：轮询当场停下（C5），
        不再每隔几秒打一次。那一处要是还挂着一句过时的动作结果、或者一句「正在……」，都让位给这个错
        ——它挡着「去设置登录」（C21：挂着的「正在下载」照样压住它）。"""
        if getattr(err, "kind", "") not in _FATAL_KINDS:
            return
        self._poll_halted = str(getattr(err, "kind", ""))
        self._stop_poll()
        attr = "_detail_note" if detail else "_list_note"
        note = getattr(self, attr)
        if note is None:
            return
        if note[0] == "message" and _is_result(note):
            # 上传 / 重新生成的结果不让位（2026-09-27 六次复核）：原先整句摘掉——「录音提交生成复盘没成：……打开记录 #N
            # 点「生成复盘」再试」人还没看到，刷新一被 401 / 403 挡回来就没了。**也不并进这个错**：并成一句固定的错，
            # 之后读成了它还一直挂着「刷新没成功」（七次复核抓到）。留着这句结果，这个错照旧记在 `_list_error` /
            # `_detail_error` 上，两处画状态时接在结果后面说（连「去设置登录」），读成了错自己就撤了。
            # 这一趟它是跟着错一起摆的——人多半照着去重新登录了，回来那一趟还得看得到它：记回「人不在的时候说的」，
            # 下一个读成了的一趟接着说一次，再往后照常摘
            if len(note) > 4:
                setattr(self, attr, note[:4] + (True,))
            return
        if note[0] in ("message", "loading"):
            setattr(self, attr, None)

    def _sync_poll(self) -> None:
        # 团队共享那一边不轮询（共享出来的记录不会自己变）；切回「我的」时再盯
        want = (self._entered and self.isVisible() and not self._poll_expired
                and not self._poll_halted and self._scope == "mine"
                and self._has_transcribing())
        if want and not self._poll_timer.isActive():
            s = _settings()
            self._poll_timer.start(max(1000, int(float(s.poll_interval_s) * 1000)))
            if self._poll_since is None:
                self._poll_since = time.monotonic()
            self._drop_poll_note()               # 轮询重开了：「先停下」那句不再成立（C23）
        elif not want:
            self._stop_poll(keep_clock=self._has_transcribing())

    def _stop_poll(self, *, keep_clock: bool = False) -> None:
        if self._poll_timer.isActive():
            self._poll_timer.stop()
        if not keep_clock:
            self._poll_since = None

    def _poll_tick(self) -> None:
        if self._poll_halted:
            # 上一轮碰上了要登录 / 没权限这类错：再打也是同样的错，停着等人处理（C5）
            self._stop_poll()
            return
        s = _settings()
        if self._poll_since is not None \
                and time.monotonic() - self._poll_since > float(s.poll_max_minutes) * 60:
            self._stop_poll()
            self._poll_expired = True
            text = (f"转写还没完成：已经自动刷新了 {int(s.poll_max_minutes)} 分钟，先停下；"
                    "稍后点「刷新」再看。")
            # 带记号（C23）：轮询重开、那一场转完了，按它摘掉——不许轮询在跑、界面却说停了
            if self._view == "detail" and self._detail_mid is not None:
                self._detail_say(text, "warn", _POLL_EXPIRED_TAG)
            else:
                self._list_say(text, "warn", _POLL_EXPIRED_TAG)
            return
        if not self._has_transcribing():
            self._stop_poll()
            return
        # 人刚点了「加载更多」还没回来：这一轮不整页重取（重取会让那一页作废，人得再点一次）
        if self._list_inflight == 0 and not self._more_inflight:
            self._load_list(quiet=True)
        d = self._detail.meeting()
        if self._view == "detail" and d is not None and _s(_get(d, "status")) == "transcribing" \
                and not self._detail_gone \
                and self._detail_inflight == 0 and not self._pending_writes.get(self._detail_mid):
            self._load_detail(quiet=True)

    # ================================================================== 查（测试与截图用）

    def poll_active(self) -> bool:
        return self._poll_timer.isActive()

    def current_view(self) -> str:
        return self._view

    def list_widget(self) -> VisitList:
        return self._list

    def detail_widget(self) -> VisitDetail:
        return self._detail

    def list_state(self) -> StatePanel:
        return self._list_state

    def detail_state(self) -> StatePanel:
        return self._detail_state

    def search_box(self) -> QLineEdit:
        return self._search

    def status_chips(self) -> ChoiceChips:
        return self._chips

    def items(self) -> List[Any]:
        return list(self._items)

    def count_text(self) -> str:
        return self._count_badge.text() if not self._count_badge.isHidden() else ""

    def search_hint(self) -> str:
        return self._hint.text() if not self._hint.isHidden() else ""

    def upload_button(self) -> IconButton:
        return self._upload_btn

    def view_tabs(self) -> SegmentedTabs:
        return self._view_tabs

    def team_list_widget(self) -> ArchiveList:
        return self._team_list

    def team_state(self) -> StatePanel:
        return self._team_state

    def team_detail_widget(self) -> ArchiveDetailView:
        return self._team_detail

    def team_detail_state(self) -> StatePanel:
        return self._team_detail_state

    def team_items(self) -> List[Any]:
        return list(self._team_items)

    def uploading_ids(self) -> Set[int]:
        return set(self._uploading)

