<#
push_logs.ps1 —— 装在「对方电脑」上：每天把本机 C:\logs 打包发邮件到指定邮箱（2026-09-02）

定位：路线 2（两台电脑不在同一局域网）的单机推送脚本，配合计划任务每天 14:00 无窗口
      运行（注册见 register_push_task.ps1，普通人用法见 说明.txt）。逻辑复用自
      ../collect_c_logs.ps1（2026-09-02 多代理核查过的版本），去掉了远程连接部分。
口径：本地 robocopy 到临时快照再打 zip（直接对源打包会被正在写的日志文件卡死）；
      磁盘只留 zip（<DestRoot>\logs_*.zip），按 keep_days 自动清理；个别文件被占用时
      照样打包发出但全程标注「不完整」；zip 超过 max_attach_mb 只发提醒不带附件。
      失败如实写 push_run.log 并尽力发提醒邮件，不编造、不静默。中途断电残留的
      临时目录由下次运行自动清理（12 小时阈值）。
用法：powershell -NoProfile -ExecutionPolicy Bypass -File push_logs.ps