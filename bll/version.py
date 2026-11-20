"""版本号唯一真值源。



原先散在三处（顶栏标题、关于页、安装脚本），改版本要改三个地方，漏一个就出现

「窗口标题写 V0.2、关于页写 V0.1」这种事（2026-08-28 实见）。



`installer/erpf.iss` 是 Inno Setup 的 pascal 语法，读不了 Python，仍需手改——

改版本时记得同步那一处，`tests/test_version.py` 盯着两边一致

（2026-08-30 补：这句承诺写了两天测试却一直不存在，于是 version.py 走到 0.2.0、

erpf.iss 停在 0.1.0 都没人拦——承诺有测试就必须真有测试）。

"""



from __future__ import annotations



#: 语义化版本号（与 installer/erpf.iss 的 AppVersion 保持一致）

VERSION = "1.18.0"



#: 界面上显示的短版本（大版本.次版本，不带修订号）

DISPLAY_VERSION = "V1.18"



#: 产品显示名。2026-09-24 用户：「erpf 不再用这个名字，而是明言大脑电脑版」。

#: **只换显示出来的字**：数据目录缺省名、erpf.db、表前缀 erpf_、ERPF.exe、AppId、

#: 发版文件名这些稳定标识一个都不动（tests/test_rename.py 两边都锁着）。

APP_NAME = "明言大脑电脑版"



#: 出品方（公司名）。关于页「出品」原先切 APP_NAME 前三个字，改名后会成「明言大公司」。

VENDOR_NAME = "明之言"



#: 内置 AI 的名字（侧栏「明言AI」、提示词里它对自己的称呼）

AI_NAME = "明言AI"



#: 顶栏与关于页共用的标题

APP_TITLE = f"{APP_NAME} {DISPLAY_VERSION}"

