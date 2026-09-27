"""待办事项（2026-09-27 第二轮 S5 #5）：首页「待办事项」栏的数据层，纯 bll、零 Qt。

三个来源合成一张清单（用户拍板「三样都要」）：
- 单子卡在哪一步（`stage_todos`，由阶段状态 `bll.workflow.stages.StageState` 算出，不落盘）；
- 会后待办（`meeting_todos`，从明言大脑服务器每家客户的复盘里收 `todos_open`，只读；勾掉走 `set_card`）；
- 自己手写的（`local_store`，`<data_root>/todos.json`，**不建表**——共库上 `erpf_app` 没有 CREATE 权）。

`model.aggregate` 定顺序：卡住的 → 进行中带角标的 → 手写（新在前）→ 会后（按时间）。
界面那一侧在 `ui/widgets/todo_bar.py`，两边的桥在 `activity/todo_feed.py`。
"""
