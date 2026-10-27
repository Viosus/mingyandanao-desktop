"""Excel 直连编辑（用户反馈 v0.4 第 7 条，2026-08-30 拍板：应用内编辑页）。

「这个应用应该可以直连 excel，然后用 ai 做 excel 的编辑」。落法：

- `session.py`：文件级读写（openpyxl），**保存前恒备份原件**、老 .xls 只读、
  .xlsm 拒收（openpyxl 写回会丢宏）。纯 bll 零 Qt，全部返回中文说明不 raise。
- 界面：`activity/excel_activity.py`（表格显示可编辑、保存/另存为）；网页版 `web/server/excel_work.py`。
  两边说的字与几条小判据在 `page_text.py`，「转成 xlsx」登记进库那一步在 `library.py`（2026-10-26）。
- AI：`excel_read`（只读）与 `excel_set_cells`（写操作 → 确认卡片原值回显）。
  工具**无状态走文件路径**——handler 跑在工作线程，拿不到页面对象。

COM 直连本机 Excel/WPS 未做（开发机没装验证不了），要做时照 CAD 的
`bll/dwg/channels.py` 双通道套路留接口。
"""
