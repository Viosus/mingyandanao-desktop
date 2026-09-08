# CAD 通道装机指引

给运营部电脑做图纸功能的开机准备。照着做一遍，本程序就能读写 DWG 图纸了。
不需要懂编程，跟着步骤填两行配置即可。有拿不准的地方，把这份文档发给开发同事。

> 本文档写于 2026-08-27。开发机上没有装 ODA File Converter，也没有装任何 CAD，
> 所以文中凡是标了「现场核实」的地方，都必须在运营部电脑上实际做一遍再确认，
> 不要当成已经验证过的结论。文末「装机验收清单」列全了要核实的项。

---

## 一、为什么要装

本程序内部只认 DXF 格式（一种 CAD 图纸的文本格式）。而厂里流转的图纸是 DWG。
中间需要一个「翻译」把 DWG 和 DXF 互转，这个翻译就叫**通道**。有两条可选：

| | 通道一：ODA 转换器 | 通道二：CAD 通道 |
|---|---|---|
| 配置名 | `oda` | `com` |
| 要装什么 | ODA File Converter（免费小工具，约 100 MB） | 本机的 AutoCAD / 中望 / 浩辰 + pywin32 |
| 需要 CAD 吗 | **不需要** | 需要，而且要能正常打开 |
| 速度 | 快，一次能批量转一堆 | 慢，每次要驱动 CAD 开关文件 |
| 稳定性 | 高，不受 CAD 弹窗干扰 | 会被 CAD 的对话框卡住 |
| 能力上限 | 只能做格式互转 | 除了转格式，还能直接驱动 CAD 做更复杂的操作（画图、改图层、打印） |
| 占用 | 转换时会闪一下转换器窗口 | 会占用 CAD，转换期间不要动那个 CAD 窗口 |
| 授权 | 免费（填邮箱下载） | 用的是本机已有的 CAD 授权 |

**建议**：两条都装。日常走 ODA 通道（快且稳），CAD 通道留作备用和后续做复杂图纸操作。
配置里 `channel` 填 `auto` 时，程序会自己先试 ODA、不行再试 CAD。

---

## 二、通道一：装 ODA File Converter

### 1. 下载

打开：<https://www.opendesign.com/guestfiles/oda_file_converter>

- 免费，但要填一个邮箱（填公司邮箱即可），页面会直接给下载链接。
- 选 **Windows 64 位**的安装包。文件名形如
  `ODAFileConverter_QT*_vc*_dll_<版本号>.exe`，具体名字以网站上实际列出的为准。
- 页面上会有好几个版本（不同 Qt / 编译器组合），随便选一个 Windows 64 位的即可。

### 2. 安装

一路下一步，装到默认位置就行。

### 3. 装完先手动双击运行一次（**这一步不能省**）

第一次运行会弹出许可协议，要点一次「同意」。
如果没点过，程序在后台调用它时会一直卡在那个协议窗口上，最后报「转换超时」——
这是最容易踩的坑。所以：**装完先自己双击打开一次，点掉协议，再关掉。**

### 4. 找到 exe 的完整路径

默认路径长这样（版本号那段每个版本都不一样，以你机器上的实际情况为准）：

```
C:\Program Files\ODA\ODAFileConverter <版本号>\ODAFileConverter.exe
```

找不到就在「开始」菜单里搜 `cmd` 打开命令提示符，粘这一行回车，它会把路径打出来：

```
where /r "C:\Program Files" ODAFileConverter.exe
```

### 5. 让程序认到它（2026-09-08 起不用改 yaml）

装到默认位置（`C:\Program Files\ODA\…`）程序启动时会**自动找到**；打开「设置」页的
**「CAD 通道」**组，状态一行会写「可用：ODA 转换器通道（自动找到的）」。

没自动认出来（装在别处、或者装的是绿色版）就在同一组里点**「选择转换器…」**指到
`ODAFileConverter.exe`，或者把转换器整个目录放进数据盘的 `tools\` 下再点「自动查找」。
选好会存进数据盘的 `config\dwg.yaml`，重装程序也不丢。

最后一定点一次**「测试转换」**：它会造一张小图 DXF 转 DWG 再转回来，真跑一遍才算打通。
第一次跑会弹转换器的许可协议窗口（见第 3 步），点掉即可。

> 手工改 yaml 仍然可以（数据盘 `config\dwg.yaml`，键 `oda_converter_path`，路径用正斜杠 `/`
> 或双反斜杠，双引号包起来，UTF-8 保存），但没必要。

---

## 三、通道二：CAD 通道（COM 自动化）

### 1. 装 pywin32

这是让 Python 能驱动 CAD 的桥。在程序目录下打开命令提示符，执行：

```
.venv\Scripts\python.exe -m pip install pywin32
```

装完重启本程序。没装的话程序会提示「本机还没装 pywin32，CAD 通道用不了」。

### 2. 确认 CAD 本身能用

- CAD 必须装在**这台**电脑上，而且能正常双击打开图纸；
- **装完后至少手动启动过一次**——CAD 第一次启动时才会把自动化接口注册到系统里，
  没启动过的话程序会报「本机没有找到可以调用的 XXX」；
- 本程序和 CAD 要用**同一个 Windows 用户**运行。
  如果本程序是「以管理员身份运行」而 CAD 是普通身份（或者反过来），
  两边看不见对方，会报「没能启动 XXX」。

### 3. 填进配置

```yaml
channel: com
com:
  vendor: autocad     # autocad=AutoCAD / zwcad=中望 / gcad=浩辰
  visible: false      # true=转换时把 CAD 窗口显示出来（排查问题时开）
```

`vendor` 与实际调用的对应关系：

| vendor | CAD | 程序会依次尝试的接口名 |
|---|---|---|
| `autocad` | AutoCAD | `AutoCAD.Application` |
| `zwcad` | 中望 CAD | `ZWCAD.Application` |
| `gcad` | 浩辰 CAD | `GstarCAD.Application`，不行再试 `GCAD.Application` |

如果厂里用的是别的牌子，或者接口名跟上表对不上，可以直接指定，不用改代码：

```yaml
com:
  vendor: gcad
  progid: "GCAD.Application"     # 直接指定接口名，写了就以它为准
```

### 4. 另存格式代号（`saveas_type`）——**需要现场核实**

驱动 CAD 另存成 DXF 时，要告诉 CAD 一个「格式代号」（数字）。
这个数字在 AutoCAD 里有公开取值，但中望和浩辰未必完全一致。

程序里内置了一张 AutoCAD 的对照表兜底（`ACAD2018` 对应 DWG=64、DXF=65），
**但这张表在开发机上无法验证**。装机后请按下面的办法核一遍：

**核实办法（试转法，最直接）**

1. 先不填 `saveas_type`，用内置表跑一次转换（见第五节的验证办法）；
2. 转出来的 `.dxf` 文件用**记事本**打开：
   - 开头能看到 `  0` 换行 `SECTION` 这样的**纯文本**内容 → 格式对了，内置表可用；
   - 开头是 `AC1032`、`AC1027` 之类再跟一堆乱码 → 存出来的其实还是 DWG，代号不对；
3. 代号不对的话，问 CAD 厂商技术支持要一份 `SaveAs` 的格式代号表，
   或者在 CAD 里按 `Alt+F11` 打开 VBA 编辑器，用对象浏览器（F2）搜 `acSaveAsType`，
   照着里面 2018 对应的 `dxf` / `dwg` 两个值填；
4. 填进配置，立刻生效，不用改程序：

```yaml
com:
  vendor: zwcad
  saveas_type:
    dxf: 65      # 现场核实后填这里，会覆盖程序内置表
    dwg: 64
```

如果程序提示「CAD 说已经另存，但目标位置没见到文件」，基本就是这个代号不对。

---

## 四、可以另外加的配置项（都有缺省值，不填也能跑）

这几个键 `dwg.example.yaml` 模板里还没有，需要时自己加到 `config\dwg.yaml`：

| 键 | 缺省 | 什么时候要改 |
|---|---|---|
| `oda_timeout_s` | `120` | 单个文件转换的等待上限（秒）。老是报「超过 120 秒还没完成」而图纸确实很大时调大 |
| `oda_audit` | `0` | 填 `1` 打开转换器的「审核并修复」，转得慢一些，但能救回一部分坏图 |
| `oda_temp_root` | 空（系统临时目录） | 转换时的中转目录。**Windows 用户名是中文**、转换莫名失败时，指一个纯英文目录，例如 `D:\erpf_temp` |
| `com.progid` | 按 vendor 推 | CAD 接口名跟上表对不上时直接指定 |
| `com.saveas_type` | 内置 AutoCAD 表 | 见上一节，现场核实后填 |

一份填全的样子：

```yaml
channel: auto
oda_converter_path: "C:/Program Files/ODA/ODAFileConverter 25.12/ODAFileConverter.exe"
oda_timeout_s: 180
oda_audit: 0
oda_temp_root: "D:/erpf_temp"
com:
  vendor: zwcad
  visible: false
  saveas_type:
    dxf: 65
    dwg: 64
dxf_version: "ACAD2018"
```

`dxf_version` 只能填转换器认的这些：
`ACAD9` `ACAD10` `ACAD12` `ACAD13` `ACAD14` `ACAD2000` `ACAD2004` `ACAD2007`
`ACAD2010` `ACAD2013` `ACAD2018`。厂里统一用 `ACAD2018`，别的机器打不开再往下降。

---

## 五、怎么验证通道可用

### 第一步：看通道通不通

在程序目录下打开命令提示符，粘这一行回车：

```
.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, '.'); from bll.dwg.channels import get_channel; ch = get_channel(); print(ch.label, ch.available())"
```

- 打出 `... (True, '')` → 通道可用，进第二步；
- 打出 `(False, '还没有填 ODA File Converter 的安装路径……')` 之类 →
  括号里那句中文就是原因和该怎么办，照着做完再跑一遍。

### 第二步：真转一张图

找一张不重要的图纸（比如 `D:\test.dwg`），存成上面这段代码同目录的位置，然后：

```
.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, '.'); from bll.dwg.channels import get_channel; print(get_channel().dwg_to_dxf(r'D:\test.dwg', r'D:\test.dxf'))"
```

- 打出 `D:\test.dxf` 且这个文件确实生成了 → 成了；
- 报中文错误 → 按提示处理；
- 走 CAD 通道时，还要按第三节第 4 步用记事本确认转出来的确实是 DXF 文本。

### 第三步：转回去

```
.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, '.'); from bll.dwg.channels import get_channel; print(get_channel().dxf_to_dwg(r'D:\test.dxf', r'D:\test2.dwg'))"
```

用 CAD 打开 `D:\test2.dwg`，图能正常显示、字没变成乱码，就算通过。

---

## 六、装机验收清单

### 已实测通过（2026-08-27，ODA File Converter 27.1.0）

开发机已装上转换器并跑通真实链路，以下几条**不必再验**，直接采用：

| 项 | 实测结果 |
|---|---|
| exe 完整路径 | `C:\Program Files\ODA\ODAFileConverter 27.1.0\ODAFileConverter.exe` |
| 转换成功退出码 | `0` |
| 产物命名规则 | 「原文件名 + 新后缀」（程序按此认领，确认无误） |
| 后台调用 | 不弹窗、不挡操作 |
| 中文路径 | **正常**（样例路径 `samples\T6-01 玻璃提料单-0804\…\01-玻璃加工图_t3.dwg` 全中文，转换与读取均无问题） |
| 典型耗时 | 1.8MB 图 → 1.1 秒；19.1MB 图 → 5.4 秒。`oda_timeout_s` 设 180 秒余量充足 |
| 产物体积 | DWG→DXF 约放大 6 倍（1.8MB→12.1MB，19.1MB→116.5MB），注意数据盘空间 |
| 读图耗时 | 12.1MB DXF → 2.7 秒；116.5MB DXF → 17.5 秒（已做转换缓存，同图第二次打开秒开） |
| **图号关联** | 从加工图读出 48 个图号，**46 个对上料单的 drawing_no**（未对上的 2 个是型材/五金编号，非玻璃图号，属正常） |

回归测试：`tests/test_oda_real.py`（装了转换器就跑真链路，没装自动跳过）。

### 仍需在运营部实机验证

**ODA 通道**

- [ ] 装完手动运行过一次、许可协议已点掉（**开发机是装好后直接后台调用成功的，未遇协议拦截**；若现场首次调用超时，多半卡在这里）
- [ ] 给一张**故意损坏**的图，看退出码和输出目录里有没有错误报告文件
- [ ] 如果本机 Windows 用户名是中文，不设 `oda_temp_root` 时能不能转；不能就填一个纯英文目录再试
      （开发机用户名是英文 `Administrator`，这条没覆盖到）

**CAD 通道**

- [ ] `pip install pywin32` 装成功
- [ ] 本机 CAD 的牌子和版本、`vendor` 该填哪个
- [ ] 实际生效的接口名（浩辰是 `GstarCAD.Application` 还是 `GCAD.Application`）
- [ ] `saveas_type` 的 DXF / DWG 实际代号（用第三节第 4 步的试转法核）
- [ ] CAD 已经开着时，程序会去蹭那个实例、并且**不会**在转换完把它关掉
      （程序只关自己启动的 CAD——这条要实测确认，别让操作员正在改的图被关掉）
- [ ] CAD 没开时，程序能不能自己把它拉起来、转完能不能干净退出（任务管理器里不留进程）
- [ ] `visible: false` 时 CAD 窗口是不是真的不弹

---

## 七、常见问题

**报「转换这份图纸超过 120 秒还没完成」**
八成是 ODA 转换器弹了许可协议在等人点。手动双击打开一次转换器，点掉协议，再试。
确实是大图的话，把 `oda_timeout_s` 调大。

**报「按 config/dwg.yaml 填的路径没找到 ODA File Converter」**
路径写错了。用第二节第 4 步的 `where` 命令重新查一遍，注意反斜杠要写两个。

**报「本机还没装 pywin32」**
执行第三节第 1 步，装完**重启本程序**。

**报「本机没有找到可以调用的 AutoCAD」**
CAD 没装，或者装了但从来没启动过。手动打开一次 CAD 再试。
`vendor` 填错也会这样（装的是中望却填了 `autocad`）。

**报「CAD 正忙着」**
CAD 那边弹了对话框在等人点（比如「是否保存」「许可证提醒」）。
切到 CAD 窗口处理掉再重试。

**报「CAD 说已经另存，但目标位置没见到文件」**
另存格式代号不对，见第三节第 4 步。

**报「本机还没有可用的 CAD 通道」**
两条通道都没配好。错误信息后面会分别列出两条通道各自卡在哪，照着处理。

**转出来的图纸中文变成问号或方框**
字体问题，跟通道无关。CAD 那边缺对应字体，把厂里常用的字体文件（.shx）
拷到 CAD 的 Fonts 目录里。
