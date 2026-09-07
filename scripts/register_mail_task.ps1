<#
register_mail_task.ps1 —— 在「有 C:\logs 的那台电脑」上注册每天 14:00 发邮件任务（2026-09-02）

定位：一次性安装脚本，用管理员 PowerShell 运行；注册后每天下午 2 点（系统时间）
      后台执行同目录 mail_logs.ps1，把 C:\logs 打包发到收件邮箱。
      关机错过会开机补跑（只在有网络时启动）；失败每 10 分钟重试一次、最多 3 次。
无窗口：任务以 S4U 方式注册（不管用户是否登录都运行、不存密码），跑在非交互会话里，
      不弹任何窗口；-WindowStyle Hidden 再兜一层底。
改隔天：把 -DaysInterval 1 改成 2。
取消：Unregister-ScheduledTask -TaskName 'MailCLogs' -Confirm:$false
查看：Get-ScheduledTask -TaskName 'MailCLogs' | Get-ScheduledTaskInfo
#>
$ErrorActionPreference = 'Stop'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Host '注册计划任务需要管理员权限：请右键「以管理员身份运行」PowerShell 后再执行本脚本。'
    exit 1
}

$scriptPath = Join-Path $PSScriptRoot 'mail_logs.ps1'
if (-not (Test-Path -LiteralPath $scriptPath)) {
    Write-Host "找不到发送脚本：$scriptPath"
    exit 1
}

$action    = New-ScheduledTaskAction -Execute 'powershell.exe' `
             -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$scriptPath`""
$trigger   = New-ScheduledTaskTrigger -Daily -DaysInterval 1 -At 14:00
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
             -LogonType S4U -RunLevel Limited
$settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable `
             -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 10) `
             -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName 'MailCLogs' -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings `
    -Description '每天 14:00 打包 C:\logs 并邮件发送到收件邮箱' -Force

Write-Host "已注册计划任务 MailCLogs：每天 14:00 后台运行 $scriptPath（无窗口，失败自动重试 3 次）"
