; ── Win7 版专用安装脚本（2026-09-09 用户：「做一个 win7 能用的版本发布网上，win10 版本不变」）──

;

; 与 erpf.iss 的差别只有五处，其余一字不动：

;   1. 取 ..\dist\ERPF-win7\ 的产物（Python 3.8 + PySide2/Qt5.15 打的那份）；

;   2. **安装目录用纯 ASCII（保险，不是已证实的必需）**：PySide2/Qt5.15 装在含中文的

;      路径下时，**开发环境**里 QApplication 一构造就 0xC0000409 崩溃（2026-09-09 实测，

;      Qt6 没这毛病，所以 Win10 版一直没暴露）。**打包后的产物实测不受影响**——同日在中文

;      路径下离屏自检连过 3 次、真实窗口模式也正常启动。但手上没有 Win7 机器可验，

;      而这条限制的代价是零（界面显示名仍是中文，只有磁盘目录是 ASCII），

;      故保留为保险。哪天在真机上验过了，可以放心改回 {autopf}\明之言ERPF系统。

;   3. **另一个 AppId**：与 Win10 版各装各的、各自升级，同一台机器上装两份也不打架；

;   4. 包名带 -win7 后缀，下载页上分得开；

;   5. `MinVersion=6.1`：明确这份只保证 Windows 7 SP1 及以上（Inno 的 6.1 = Win7）。

;      Win10/11 的机器请用不带 -win7 的那份——那份是 Qt6，界面与性能都更好。

;

; 界面上的显示名仍是中文，只有磁盘路径是 ASCII——用户看到的还是中文。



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

; AppId、AppName "ERPF"、ERPF.exe、安装目录 MZY-ERPF 一概不动（同 erpf.iss，tests/test_rename.py 锁着）。

#define AppDisplayName "明言大脑电脑版"

#define AppPublisher   "明之言"

#define AppVersion     "1.24.0"

#define AppExe         "ERPF.exe"



[Setup]

AppId={{7C3E1B94-2D6A-4F58-9E10-5A7B3C8D0F21}

AppName={#AppDisplayName}

AppVersion={#AppVersion}

AppPublisher={#AppPublisher}

; 见文件头第 2 条：Qt5 不认中文路径，这里必须是 ASCII

DefaultDirName={autopf}\MZY-ERPF

DefaultGroupName={#AppDisplayName}

; 不沿用上一次的程序组（改名那一版起，理由同 erpf.iss）

UsePreviousGroup=no

DisableProgramGroupPage=yes

OutputDir=..\dist_installer

OutputBaseFilename={#AppName}-Setup-{#AppVersion}-win7

Compression=lzma2

SolidCompression=yes

; PyInstaller 出的是纯 64 位产物，32 位机器直接拦住，别让现场装完打不开再来问。

; Win7 SP1 及以上（Inno 里 6.1 = Windows 7）

MinVersion=6.1sp1

ArchitecturesAllowed=x64compatible

ArchitecturesInstallIn64BitMode=x64compatible

UninstallDisplayName={#AppDisplayName}（Win7 版）

VersionInfoVersion={#AppVersion}

; 装到 {autopf}（Program Files）需要管理员，Inno 默认就会弹 UAC，这里不另设 PrivilegesRequired。

;

; 应用图标（Win10 那份 2026-11-23 加的，这一份 2026-12-02 恢复 Win7 构建时跟上）：tools\make_app_icon.py 照公司 logo 里那只眼睛画的。

; 安装包自己的图标、「程序和功能」里那一行的图标都用它；exe 里也嵌着同一份（ERPF_win7.spec 的 icon=）。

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

; 一律覆盖、不比版本号（ignoreversion，2026-10-23，理由见 erpf.iss 同一行）：不写的话装机目录里版本号更高的 DLL

; 留着不换，而没有版本号的 .pyd 照换，新旧混在一起就起不来。

Source: "..\dist\ERPF-win7\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs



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

; 提示词按通配打包（2026-09-16，理由见 erpf.iss 同一行）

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



; 改名那一版（0.8）起：旧名字的开始菜单文件夹与桌面快捷方式显式删掉（同 erpf.iss）。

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

Type: files; Name: "{app}\_internal\PySide2\opengl32sw.dll"

Type: files; Name: "{app}\_internal\PySide2\d3dcompiler_47.dll"

Type: files; Name: "{app}\_internal\PySide2\libEGL.dll"

Type: files; Name: "{app}\_internal\PySide2\libGLESv2.dll"

Type: files; Name: "{app}\_internal\PySide2\Qt5VirtualKeyboard.dll"

Type: files; Name: "{app}\_internal\PySide2\Qt5Quick.dll"

Type: files; Name: "{app}\_internal\PySide2\Qt5QmlModels.dll"

Type: files; Name: "{app}\_internal\PySide2\Qt5Pdf.dll"

Type: files; Name: "{app}\_internal\PySide2\Qt5WebSockets.dll"

Type: files; Name: "{app}\_internal\PySide2\Qt5DBus.dll"

Type: files; Name: "{app}\_internal\PySide2\Qt5Svg.dll"

Type: files; Name: "{app}\_internal\PySide2\QtNetwork.pyd"

Type: filesandordirs; Name: "{app}\_internal\PySide2\translations"

Type: filesandordirs; Name: "{app}\_internal\PySide2\plugins\platforminputcontexts"

Type: filesandordirs; Name: "{app}\_internal\PySide2\plugins\platformthemes"

Type: filesandordirs; Name: "{app}\_internal\PySide2\plugins\bearer"

Type: filesandordirs; Name: "{app}\_internal\PySide2\plugins\generic"

Type: filesandordirs; Name: "{app}\_internal\PySide2\plugins\iconengines"

Type: files; Name: "{app}\_internal\PySide2\plugins\imageformats\qpdf.dll"

Type: files; Name: "{app}\_internal\PySide2\plugins\imageformats\qsvg.dll"

Type: files; Name: "{app}\_internal\PySide2\plugins\imageformats\qicns.dll"

Type: files; Name: "{app}\_internal\PySide2\plugins\imageformats\qtga.dll"

Type: files; Name: "{app}\_internal\PySide2\plugins\imageformats\qwbmp.dll"

Type: files; Name: "{app}\_internal\PySide2\plugins\platforms\qwebgl.dll"

Type: files; Name: "{app}\_internal\PySide2\plugins\platforms\qdirect2d.dll"

Type: files; Name: "{app}\_internal\PySide2\plugins\platforms\qminimal.dll"

Type: files; Name: "{app}\_internal\libssl-3-x64.dll"

Type: files; Name: "{app}\_internal\libcrypto-3-x64.dll"

Type: files; Name: "{app}\_internal\PIL\_avif*.pyd"

Type: files; Name: "{app}\_internal\PIL\_imagingtk*.pyd"

Type: files; Name: "{app}\_internal\lxml\objectify*.pyd"

Type: filesandordirs; Name: "{app}\_internal\lxml\html"

Type: filesandordirs; Name: "{app}\_internal\lxml\isoschematron"

Type: filesandordirs; Name: "{app}\_internal\setuptools"

Type: filesandordirs; Name: "{app}\_internal\setuptools-*.dist-info"

; cryptography 换成 42.0.5（2026-10-04 发 0.13.0 前的放行审：45.0.7 的 _rust.pyd 要 Win8 以后才有的函数，

; 真 Win7 上 PDF 全读不了）。覆盖安装时旧版的说明目录会留着、和新版的并排躺着，删掉

Type: filesandordirs; Name: "{app}\_internal\cryptography-45.0.7.dist-info"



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

