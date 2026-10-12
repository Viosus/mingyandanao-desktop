"""待办事项（2026-09-27 第二轮 S5 #5；2026-10-12 改）：侧栏「待办」页与首页「待办事项」栏的数据层，纯 bll、零 Qt。

两个来源合成一张清单：
- 会后待办（`meeting_todos`，从明言大脑服务器每家客户的复盘里收 `todos_open`，只读；勾掉走 `set_card`）；
- 自己手写的（`local_store`，`<data_root>/todos.json`，**不建表**——共库上 `erpf_app` 没有 CREATE 权），
  可以带提醒时间（`model.is_due` / `due_unnotified`）。

2026-10-12 拿掉了第三个来源「单子卡在哪一步」（`stage_todos`，用户：做完了还反复提醒、功能里的待办完全没必要提醒），
见 `model.py` 文件头。`model.aggregate` 定顺序：手写（新在前）→ 会后（按时间）。
界面那一侧在 `activity/todos_activity.py`（待办页）与 `ui/widgets/todo_bar.py`（首页那一条），
桥在 `activity/todo_feed.py`，到点提醒在 `activity/todo_reminder.py`。
"""
