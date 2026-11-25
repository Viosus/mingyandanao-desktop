; 明言大脑电脑版（原 ERPF）—— Windows 安装包脚本（Inno Setup 6；本机用 6.7.3 编译验证通过）

;

; 体例照抄公司现成打包链 D:\GlassApp\installer\glassapp.iss，段落顺序与写法尽量一致，

; 差异之处（中文语言文件探测、卸载保配置、补两份 example 模板）都在下面就地注释说明。

;

; 前置：先跑 build_windows.bat 生成 dist\ERPF\，再用 ISCC 编译本文件；

;       或者直接跑仓库根的 build_installer.bat 一条龙（推荐，它会自己找 ISCC.exe）。

; 产物：dist_installer\ERPF-Setup-<版本>.exe

;

; 【编码】本文件必须存为 UTF-8 **带 BOM**。Inno Setup 见不到 BOM 就按系统 ANSI 代码页

;         （本机 ACP=936/GBK）解析，中文界面文案会变乱码。改完记得别被编辑器去掉 BOM。

;

; 2026-08-27 首版。



#define AppName        "ERPF"

; 显示名 2026-09-24 起为「明言大脑电脑版」（原名 ERPF）。**只换显示名**：

; AppId、AppName "ERPF"（安装包文件名 ERPF-Setup-* 靠它）、ERPF.exe、安装目录一概不动，

; 否则升级会装出第二份程序、网页上的下载链接断掉。tests/test_rename.py 锁着。

#define AppDisplayName "明言大脑电脑版"

#define AppPublisher   "明之言"

#define AppVersion     "1.22.0"

#define AppExe         "ERPF.exe"



[Setup]

AppId={{48442AFC-498A-44BE-B980-F4EAB473DDBD}

AppName={#AppDisplayName}

AppVersion={#AppVersion}

AppPublisher={#AppPublisher}

; 安装目录**写死旧名字**，不跟显示名走：装机文档、first_run_setup.py 都指着它，

; 升级也要装回同一个位置（显示名改了，目录不改）。

DefaultDirName={autopf}\明之言ERPF系统

DefaultGroupName={#AppDisplayName}

; 不沿用上一次的程序组（改名那一版起）：缺省沿用时升级会把新快捷方式建进旧名字的文件夹，

; 旧名字从此留在开始菜单上。旧文件夹里那枚与空文件夹由下面 [InstallDelete] 收掉。

UsePreviousGroup=no

DisableProgramGroupPage=yes

OutputDir=..\dist_installer

OutputBaseFilename={#AppName}-Setup-{#AppVersion}

Compression=lzma2

SolidCompression=yes

; PyInstaller 出的是纯 64 位产物，32 位机器直接拦住，别让现场装完打不开再来问。

ArchitecturesAllowed=x64compatible

ArchitecturesInstallIn64BitMode=x64compatible

UninstallDisplayName={#AppDisplayName}

VersionInfoVersion={#AppVersion}

; 装到 {autopf}（Program Files）需要管理员，Inno 默认就会弹 UAC，这里不另设 PrivilegesRequired。

;

; 应用图标（2026-11-23）：tools\make_app_icon.py 照公司 logo 里那只眼睛画的。安装包自己的图标、「应用和功能」里那一行的图标
; 都用它；exe 里也嵌着同一份（ERPF.spec 的 icon=），桌面与开始菜单的快捷方式取 exe 的图标。

SetupIconFile=..\ui\assets\app_icon.ico

UninstallDisplayIcon={app}\{#AppExe}



[Languages]

; ── 中文安装界面 ──────────────────────────────────────────────────────────

; Inno Setup 6 的官方安装包**不自带** ChineseSimplified.isl（简中属于非官方翻译，

; 官方只随包发 Default.isl 和 Languages\ 下那二十几个语言）。本机实测

; C:\Program Files (x86)\Inno Setup 6\Languages\ 里确实没有它。

;

; 要出简体中文安装界面，需手工下载一次，放到 Inno 安装目录的 Languages 子目录：

;     C:\Program Files (x86)\Inno Setup 6\Languages\ChineseSimplified.isl

;     取自 https://github.com/jrsoftware/issrc/tree/main/Files/Languages/Unofficial

;     （文件本身要求是 UTF-8 带 BOM，从 GitHub 上「Download raw file」下来即可，别复制粘贴）

;

; 下面用 ISPP 的 FileExists 在**编译期**探测：有就用简中，没有就回落官方 Default.isl，

; 并打一条编译期提示。这样任何一台机器上都能编出安装包，不会因为缺语言文件直接编译失败。

; 注意：回落成 Default.isl 只是把「下一步/浏览/取消」这类**框架文案**变成英文；

; 本脚本自己写的 [Tasks]/[Run] 描述始终是中文（Inno 6 是 Unicode 版，中文照常显示）。

#define ChineseIsl AddBackslash(CompilerPath) + "Languages\ChineseSimplified.isl"

#if FileExists(ChineseIsl)

  #pragma message "[erpf.iss] 已找到 ChineseSimplified.isl，安装界面 = 简体中文。"

Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

#else

  #pragma message "[erpf.iss] 提示：未找到 ChineseSimplified.isl，安装界面框架文案回落为英文 Default.isl。"

  #pragma message "[erpf.iss] 想要中文界面，把 ChineseSimplified.isl 放进 Inno 的 Languages 目录后重新编译即可。"

Name: "default"; MessagesFile: "compiler:Default.isl"

#endif



[Tasks]

Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"



[Files]

; PyInstaller COLLECT（onedir）产物：ERPF.exe + _internal\ 全部子目录一起搬。

;

; ── 一律覆盖，不比版本号（ignoreversion，2026-10-23）──────────────────────────

; 1.4.0 在一台装过 1.2.x 的电脑上自动更新之后起不来：

;   ImportError: DLL load failed while importing QtCore: 找不到指定的程序。

; 这一行原先没写 ignoreversion，Inno Setup 就按文件里的版本号决定换不换：装机目录里那份版本更高就留着不换。

; 而包里 Qt6Core.dll 这类带版本号（6.11.2.0），QtCore.pyd / pyside6.abi3.dll / shiboken6.abi3.dll 一个版本号都没有

; （88 个 DLL / PYD 里 39 个没有）。1.2.x 是在出差笔记本上打的，那台的依赖比开发机新，升上来以后就成了

; 「新的 QtCore.pyd + 旧机器留下的版本更高的 Qt6Core.dll」，一导入就对不上。

; 包里每一份都是一起打、一起验过的（verify_dist 的冻结自检），只能整份替换。tests/test_packaging.py 盯着这一格。

Source: "..\dist\ERPF\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs



; ── 补齐配置模板（兜底，重要）────────────────────────────────────────────

; ERPF.spec 的 datas 是一份一份手写的（app / llm / dwg 三条），新增模板很容易忘记加进去。

; 2026-08-27 实测就漏了 check_rules / remark_slots / auth 三个 *.example.yaml。

; bll\config.py 的口径是「真配置缺失就回落 *.example.yaml」，模板一起缺

;   ⇒ load_check_rules()/load_remark_slots() 返回空字典

;   ⇒ 装机后核对规则和备注词表是空的，而且不报错，属于最难查的一类现场问题。

; 本次任务不允许改 ERPF.spec，所以在安装包这一层用通配符把 config\ 下的模板全量补进去。

; 跟 spec 已经打过的那三个重叠没有关系 —— 同名同内容，装的时候覆盖一遍而已。

; 只搬 *.example.yaml 模板；真配置 *.yaml 本来就不进 git，也绝不能进安装包。

; TODO：等 ERPF.spec 的 datas 改成 ("config", "config") 整目录后，这一行可以删掉。

Source: "..\config\*.example.yaml"; DestDir: "{app}\_internal\config"; Flags: ignoreversion

; 对话提示词模板同理，是程序资产不是用户配置。

; 提示词按通配打包（2026-09-16 发 0.6.11 前审出：新加的 prompt_check_ai.md 按名单列时漏了，

; 装出来的 AI 核对只剩内置的一句话兜底——与 yaml 模板 08-27 改通配是同一个教训）

Source: "..\config\prompt_*.md";     DestDir: "{app}\_internal\config"; Flags: ignoreversion



; 实施人员在现场要看的东西：装机文档 + 首次运行配置向导。

; 向导是 .py，需要现场有 Python 才跑得起来（安装包本身不带解释器）；

; 没有 Python 的机器按 docs\装机与部署.md 的「手工配置」小节走，三步就完事。

;

; ── 文档**显式逐份列出，不许再用 `docs\*.md` 通配**（2026-09-08）──────────────

; 通配曾把 docs 下全部五份都发到客户机器上，其中三份是内部资料：

;   装机与部署.md 里当时还带着发版服务器 IP、/opt/erpf/private 私有配置目录、部署密钥名、

;   下发接口的 curl 探测配方（这几节已拆去 docs\发版与运维.md，那份不打包）；

;   锦绣前程综合管理系统_结构说明.md 是共库结构与授权范围；

;   工厂考察答案_修改需求映射.md 是内部需求映射。

; 新增文档时**想清楚该不该给客户**再往下面加一行；不确定就别加，放 docs\ 里不打包即可。

Source: "..\docs\使用手册.md";           DestDir: "{app}\docs";  Flags: ignoreversion

Source: "..\docs\装机与部署.md";         DestDir: "{app}\docs";  Flags: ignoreversion

Source: "..\docs\CAD通道装机指引.md";    DestDir: "{app}\docs";  Flags: ignoreversion

Source: "..\tools\first_run_setup.py";   DestDir: "{app}\tools"; Flags: ignoreversion



; 改名那一版（0.8）起：旧名字的开始菜单文件夹与桌面快捷方式要显式删掉，不然新旧两个并排摆着，

; 点哪个都是同一个程序，却像装了两份。文件夹只在删空了之后才删（dirifempty），别人放进去的东西不碰。

[InstallDelete]

Type: files; Name: "{autoprograms}\明之言ERPF系统\明之言ERPF系统.lnk"

Type: dirifempty; Name: "{autoprograms}\明之言ERPF系统"

Type: files; Name: "{autodesktop}\明之言ERPF系统.lnk"



; ── 安装包瘦身（2026-10-04）：新包里不再带的文件，覆盖安装时先删掉 ─────────────

; 覆盖安装只会新增 / 覆盖，不会删掉旧版装过、新版不再带的文件；不删的话这些旧文件一直躺在

; _internal 里（老机器白占几十 MB，而且排掉的 Python 模块还可能被从磁盘上捡起来用）。

; **只点名删，绝不整个删 {app}\_internal**：那下面的 config\*.yaml 是现场生成的真配置（带 key）。

; 每一条对应 spec 里一条排除 / 过滤，改 spec 时两边一起改（tests/test_packaging.py 盯着）。

Type: files; Name: "{app}\_internal\cv2\opencv_videoio_ffmpeg*.dll"

Type: files; Name: "{app}\_internal\PySide6\opengl32sw.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6VirtualKeyboard.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6Quick.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6Qml.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6QmlModels.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6QmlMeta.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6QmlWorkerScript.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6OpenGL.dll"

Type: files; Name: "{app}\_internal\PySide6\Qt6Svg.dll"

Type: files; Name: "{app}\_internal\PySide6\QtNetwork.pyd"

Type: filesandordirs; Name: "{app}\_internal\PySide6\translations"

Type: filesandordirs; Name: "{app}\_internal\PySide6\plugins\platforminputcontexts"

Type: filesandordirs; Name: "{app}\_internal\PySide6\plugins\tls"

Type: filesandordirs; Name: "{app}\_internal\PySide6\plugins\networkinformation"

Type: filesandordirs; Name: "{app}\_internal\PySide6\plugins\generic"

Type: filesandordirs; Name: "{app}\_internal\PySide6\plugins\iconengines"

Type: filesandordirs; Name: "{app}\_internal\PySide6\plugins\styles"

Type: files; Name: "{app}\_internal\PySide6\plugins\imageformats\qsvg.dll"

Type: files; Name: "{app}\_internal\PySide6\plugins\imageformats\qicns.dll"

Type: files; Name: "{app}\_internal\PySide6\plugins\imageformats\qtga.dll"

Type: files; Name: "{app}\_internal\PySide6\plugins\imageformats\qwbmp.dll"

Type: files; Name: "{app}\_internal\PySide6\plugins\imageformats\qpdf.dll"

Type: files; Name: "{app}\_internal\PySide6\plugins\platforms\qdirect2d.dll"

Type: files; Name: "{app}\_internal\PySide6\plugins\platforms\qminimal.dll"

; Git for Windows 的 OpenSSL（Python 自己的 libssl-3.dll / libcrypto-3.dll 名字不同，不在此列）

Type: files; Name: "{app}\_internal\libssl-3-x64.dll"

Type: files; Name: "{app}\_internal\libcrypto-3-x64.dll"

; UCRT 转发库：Win10 起系统自带（Win7 版的安装脚本里没有这两条，那边要留）

Type: files; Name: "{app}\_internal\api-ms-win-*.dll"

Type: files; Name: "{app}\_internal\ucrtbase.dll"

Type: files; Name: "{app}\_internal\PIL\_avif*.pyd"

Type: files; Name: "{app}\_internal\PIL\_imagingtk*.pyd"

Type: files; Name: "{app}\_internal\lxml\objectify*.pyd"

Type: filesandordirs; Name: "{app}\_internal\lxml\html"

Type: filesandordirs; Name: "{app}\_internal\lxml\isoschematron"

Type: filesandordirs; Name: "{app}\_internal\setuptools"



[Icons]

Name: "{group}\{#AppDisplayName}"; Filename: "{app}\{#AppExe}"

Name: "{autodesktop}\{#AppDisplayName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon



[Run]

Filename: "{app}\{#AppExe}"; Description: "立即运行 {#AppDisplayName}"; Flags: nowait postinstall skipifsilent



; ── 卸载口径：不删用户数据（重要，别随手往下面加 [UninstallDelete]）────────────

;

; 1) 业务数据根本不在安装目录。库 <data_root>\erpf.db、云端文件缓存 <data_root>\cache\

;    与老机器上的 <data_root>\archive\（2026-09-15 起不再写入，只是不删）

;    都在 config\app.yaml 指定的 data_root（专门硬盘）。安装程序从头到尾不碰那个盘，

;    卸载自然一根汗毛都动不了。

;

; 2) 现场生成的真配置会保留。Inno 的卸载器只删「安装时记录进 unins000.dat 的那批文件」。

;    装机后现场自己建的 {app}\_internal\config\*.yaml

;    （app.yaml / llm.yaml / dwg.yaml / check_rules.yaml / remark_slots.yaml，里面有 API key）

;    不在那张清单里，卸载时会原样留下；_internal\config 目录因为非空也不会被删掉。

;    安装包只负责 *.example.yaml 模板，那些是程序自带资产，卸载时删掉是对的。

;

; 3) 所以本脚本**故意不写任何 [UninstallDelete] 段**。

;    UninstallDelete 的语义是「额外再删点什么」，它没有「排除」这一说；

;    真写了 Type: filesandordirs 指向 {app}，反而会把现场配置连同 key 一起抹掉。

;    「卸载不删用户数据」在 Inno 里就是靠「什么都不写」实现的。

;

; 4) 代价说清楚：卸载后 {app} 目录会残留 config\*.yaml 和运行期产生的文件，

;    Windows 会提示「有些文件未能删除」。这是有意为之，需要彻底清干净时手工删目录。

;    覆盖安装（升级）走的是同一个 AppId，config\*.yaml 同样原样保留，见 docs\装机与部署.md 第 6 节。

