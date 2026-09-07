<#
mail_logs.ps1 —— 在「有 C:\logs 的那台电脑」上运行：打包 C:\logs 并直接发邮件（2026-09-02）

定位：Windows 运维脚本（路线 2 · 推送式）。两台电脑不在同一局域网时用此方案：
      本机每天 14:00 无窗口把 C:\logs 打成 zip，作为附件发到收件邮箱；
      注册定时任务见同目录 register_mail_task.ps1。
口径：源默认 C:\logs（只读不删）；先 robocopy 到临时快照再打包（个别文件被程序占用
      时能跳过、不整体失败），zip 用显式 UTF-8 条目名，中文文件名不乱码。
      发送成功即删临时文件，不在本机堆备份（数据落在你的邮箱）；发送失败则保留 zip
      并在日志写明路径，不丢数据。附件超 max_attach_mb 时保留 zip、只发提醒。
      个别文件复制不完整时照样发，但 zip 名/邮件标题/日志全程标注「不完整」，不冒充完整包。
      源目录不存在、配置错、发信失败等如实写 mail_run.log 并尽力发提醒，不编造、不静默。
踩坑（2026-09-02）：QQ 邮箱走 SMTP 用「授权码」不是 QQ 密码，端口用 587；日志函数自吞
      异常（否则 catch 第一行就炸、提醒邮件发不出）；配置解析报错不回显原文（可能带密码）。
用法：powershell -NoProfile -ExecutionPolicy Bypass -File mail_logs.ps1
      可用 -Source 覆盖源目录（默认读配置 source，再默认 C:\logs）。
#>
param(
    [string]$Source = ''
)

$ErrorActionPreference = 'Stop'
$stamp    = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$workRoot = Join-Path $PSScriptRoot '_work'
$dest     = Join-Path $workRoot $stamp
$runLog   = Join-Path $PSScriptRoot 'mail_run.log'
$confPath = Join-Path $PSScriptRoot 'mail_config.json'

# 日志尽力而为：自身失败绝不抛出（磁盘满/文件被杀软占用时，不能把 catch 里的提醒邮件带崩）
function Write-RunLog([string]$msg) {
    try {
        $line = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
        Add-Content -Path $runLog -Value $line -Encoding UTF8
    }
    catch { }
}

function Send-CollectMail($mail, [string]$subject, [string]$body, [string]$attachment) {
    $sec  = ConvertTo-SecureString ([string]$mail.password) -AsPlainText -Force
    $cred = New-Object System.Management.Automation.PSCredential([string]$mail.from, $sec)
    $params = @{
        SmtpServer = [string]$mail.smtp_server
        Port       = [int]$mail.port
        UseSsl     = $true
        From       = [string]$mail.from
        To         = [string]$mail.to
        Subject    = $subject
        Body       = $body
        Encoding   = [Text.Encoding]::UTF8
        Credential = $cred
    }
    if ($attachment) { $params['Attachments'] = $attachment }
    Send-MailMessage @params
}

# 发信尽力而为：失败只记日志并置标记，不中断主流程
function Send-MailSafe($mail, [string]$subject, [string]$body, [string]$attachment) {
    if ($null -eq $mail) { return }
    try {
        Send-CollectMail $mail $subject $body $attachment
        Write-RunLog "邮件已发送至 $($mail.to)：$subject"
    }
    catch {
        Write-RunLog ("发信失败：" + $_.Exception.Message)
        $script:mailFailed = $true
    }
}

$mail = $null
$script:mailFailed = $false
$zipPath = $null
$partial = $false
try {
    New-Item -ItemType Directory -Force -Path $workRoot | Out-Null

    # 清理上次中断（关机/断电）残留的临时快照：只认本脚本的时间戳命名，且超 12 小时才删
    $stale = @(Get-ChildItem -LiteralPath $workRoot -Directory -ErrorAction SilentlyContinue |
               Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}_\d{6}$' -and
                              $_.LastWriteTime -lt (Get-Date).AddHours(-12) })
    if ($stale.Count -gt 0) {
        $stale | Remove-Item -Recurse -Force
        Write-RunLog "清理中断残留：删除 $($stale.Count) 个上次没跑完留下的临时目录"
    }

    # 读配置
    if (-not (Test-Path -LiteralPath $confPath)) {
        Write-RunLog "缺配置：找不到 $confPath，请把 mail_config.example.json 复制成 mail_config.json 并填好"
        exit 1
    }
    try {
        $conf = Get-Content -LiteralPath $confPath -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    catch {
        # 不回显原始解析报错——某些解析错误会把整份配置（含授权码）带进报错文本
        Write-RunLog "配置文件不是有效 JSON：$confPath，请检查逗号、引号与反斜杠转义（路径里 \ 要写成 \\）"
        exit 1
    }
    if ($null -eq $conf.mail -or -not $conf.mail.smtp_server -or
        -not $conf.mail.password -or ([string]$conf.mail.password).StartsWith('TODO')) {
        Write-RunLog "缺配置：mail 段未填全（smtp_server / password），或授权码还是 TODO 占位"
        exit 1
    }
    $mail = $conf.mail

    if (-not $Source) {
        if ($conf.source) { $Source = [string]$conf.source } else { $Source = 'C:\logs' }
    }

    if (-not (Test-Path -LiteralPath $Source)) {
        Write-RunLog "源目录不存在：$Source，本次跳过"
        Send-MailSafe $mail "logs邮件：源目录不存在（$stamp）" `
            "本机目录 $Source 不存在，本次未打包任何文件。" $null
        if ($script:mailFailed) { exit 1 } else { exit 0 }
    }

    New-Item -ItemType Directory -Force -Path $dest | Out-Null

    # robocopy：/E 含子目录（连空目录），/R:2 /W:5 单文件失败重试，/NFL /NDL /NP 关逐文件回显；
    # 退出码 0-7 均为成功，>=8 有文件没抄下来（多半是正在写的日志被占用）——降级为「不完整」继续
    robocopy $Source $dest /E /R:2 /W:5 /NFL /NDL /NP | Out-Null
    $code = $LASTEXITCODE
    if ($code -ge 8) {
        $partial = $true
        Write-RunLog "复制不完整：robocopy 退出码 $code（源：$Source），继续打包已抓到的部分"
    }

    $count = (Get-ChildItem -LiteralPath $dest -Recurse -File | Measure-Object).Count
    $flag = ''
    $zipName = 'logs_' + $stamp
    if ($partial) { $flag = '【不完整】'; $zipName += '_不完整' }
    $zipPath = Join-Path $workRoot ($zipName + '.zip')

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($dest, $zipPath, 'Optimal', $false, [Text.Encoding]::UTF8)
    $zipMB = [math]::Round((Get-Item -LiteralPath $zipPath).Length / 1MB, 2)
    Remove-Item -LiteralPath $dest -Recurse -Force   # 临时快照打包后即删
    Write-RunLog "打包完成$flag：$count 个文件 <- $Source（zip ${zipMB}MB）"

    $bodyNote = ''
    if ($partial) {
        $bodyNote = "注意：打包时有文件复制失败（robocopy 退出码 $code），本包不完整，缺的多半是正在写的日志文件。`r`n"
    }
    $limitMB = 45.0
    if ($mail.max_attach_mb) { $limitMB = [double]$mail.max_attach_mb }

    if ($zipMB -le $limitMB) {
        Send-MailSafe $mail "logs邮件$flag $stamp（$count 个文件，${zipMB}MB）" `
            ($bodyNote + "本机 $Source 的 $count 个文件已打包，见附件。") $zipPath
        # 发送成功才删 zip；失败则保留在 $workRoot 里，日志已记路径，数据不丢
        if (-not $script:mailFailed) { Remove-Item -LiteralPath $zipPath -Force }
        else { Write-RunLog "发信失败，zip 已保留：$zipPath（下次成功后需手动清理）" }
    }
    else {
        Write-RunLog "zip ${zipMB}MB 超过附件上限 ${limitMB}MB，未发送，已保留：$zipPath"
        Send-MailSafe $mail "logs邮件$flag $stamp（$count 个文件，${zipMB}MB 超限未发）" `
            ($bodyNote + "本次 $count 个文件打包后 ${zipMB}MB，超过附件上限 ${limitMB}MB，未随邮件发送。`r`n" +
             "zip 暂存在这台电脑：$zipPath") $null
    }

    if ($partial -or $script:mailFailed) { exit 1 } else { exit 0 }
}
catch {
    $emsg = $_.Exception.Message
    Write-RunLog ("打包/发送异常：" + $emsg)
    if ($zipPath -and (Test-Path -LiteralPath $zipPath)) {
        Write-RunLog "zip 已保留：$zipPath"
    }
    Send-MailSafe $mail "logs邮件失败（$stamp）" "本次未完成：$emsg" $null
    exit 1
}
