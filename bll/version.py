"""版本号唯一真值源。

原先散在三处（顶栏标题、关于页、安装脚本），改版本要改三个地方，漏一个就出现
「窗口标题写 V0.2、关于页写 V0.1」这种事（2026-08-28 实见）。

`installer/erpf.iss` 是 Inno Setup 的 pascal 语法，读不了 Python，仍需手改——
改版本时记得同步那一处，`test_version` 会盯着两边一致。
"""

from __future__ import annotations

#: 语义化版本号（与 installer/erpf.iss 的 AppVersion 保持一致）
VERSION = "0.2.0"

#: 界面上显示的短版本（大版本.次版本，不带修订号）
DISPLAY_VERSION = "V0.2"

APP_NAME = "明之言ERPF系统"

#: 顶栏与关于页共用的标题
APP_TITLE = f"{APP_NAME} {DISPLAY_VERSION}"
