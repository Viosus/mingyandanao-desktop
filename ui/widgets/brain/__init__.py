# -*- coding: utf-8 -*-
"""「客户」「会话记录」两页共用的小控件（2026-09-25 改版 P8a）。

- `state_panel.StatePanel`：一个视图只用它一个说加载状态（正在取 / 没取回来 / 要先登录 / 空的）；
- `choice_chips.ChoiceChips`：一排可点的选项（客户类型、企业性质、决策角色、状态筛选），
  服务器给的、清单里没有的当前值多摆一颗保住，不清掉；
- `choice_dialog.ChoiceDialog`：单选小窗 + 一行可选的「清除」（联系人、拜访目的、对话性质）；
- `customer_pick_dialog.CustomerPickDialog`：在服务器上搜客户、挑一家（关联客户用）；
- `status_chip.StatusChip`：状态小徽章（颜色由 QSS 按 `tone` 属性给，不在代码里写色值）；
- `archive_view.ArchiveList` / `ArchiveDetailView`：「会话记录 · 团队共享」的只读卡片列表与一场的总结
  （只有运营管理账号能看，没有播放 / 编辑 / 删除 / 菜单，2026-09-27 第二轮 S7）；它只给会话记录页用，
  样式同会话记录那几件在 `ui/styles/pages/meetings.qss`。

样式在 `ui/styles/widgets/brain.qss`；全部纯文字（铁律 5），图标一律用 `ui/widgets/line_icons.py` 画。
弹窗都是 QDialog（不是 QMessageBox——那个在 PySide2 离屏上必段错误），都能进 Win7 模态排查。
"""
