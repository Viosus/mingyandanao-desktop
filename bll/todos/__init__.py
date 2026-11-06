"""待办事项（2026-09-27 第二轮 S5 #5；2026-10-12 改；2026-11-05 三端互通）：侧栏「待办」页与首页「待办事项」栏的数据层，纯 bll、零 Qt。

两个来源合成一张清单：
- 明言大脑服务器上的（`server_todos`：一次 `GET /api/todos` 取本人全部待办——记录上的「会后」与个人待办，
  电脑版、网页版、手机同一张清单；加、改、勾、删都写服务器；这台电脑上弹过没有记在 `notified`）；
- 本机文件里的（`local_store`，`<data_root>/todos.json`，**不建表**——共库上 `erpf_app` 没有 CREATE 权），
  可以带提醒时间（`model.is_due` / `due_unnotified`）。没登录 / 单机时就是全部；登录了它就是「还没传上去的」，
  下一次跟服务器对的时候搬上去（`server_todos.push_local`）。
2026-11-05 之前会后待办是逐家客户翻 `customer_recap` 收的（`meeting_todos`，最多 30 家、没关联客户的取不到），删了。

2026-10-12 拿掉了第三个来源「单子卡在哪一步」（`stage_todos`，用户：做完了还反复提醒、功能里的待办完全没必要提醒），
见 `model.py` 文件头。`model.aggregate` 定顺序：手写（新在前）→ 会后（按时间）。
界面那一侧在 `activity/todos_activity.py`（待办页）与 `ui/widgets/todo_bar.py`（首页那一条），
桥在 `activity/todo_feed.py`，到点提醒在 `activity/todo_reminder.py`。
"""
