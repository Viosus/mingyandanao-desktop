# 明言大脑电脑版（原名 ERPF）

钢化玻璃厂运营部门的**订单核对**与 **AI 交互**桌面应用。明之言公司出品。

做四件事：把客户料单、合同、生产任务单、CAD 图纸里的信息**交叉核对**出矛盾；把所有订单
存进一个库并允许用**对话**方式查询和维护；把厂里的**备注话术**沉淀成可检索、可复用的资产；
读写 **DWG 图纸**并与单据的图号对起来。

## 快速上手

```
.venv\Scripts\python.exe main.py                    启动
.venv\Scripts\python.exe main.py --selftest         离屏自检（八页可建即通过）
.venv\Scripts\python.exe -m pytest tests -q         全部测试（零联网）
```

首次使用先跑配置向导，它会把 `config/*.example.yaml` 复制成真配置并问你数据盘放哪：

```
.venv\Scripts\python.exe tools\first_run_setup.py
```

然后按提示填 `config/llm.yaml` 里的 API Key（百炼一个 key 同时供文本与视觉）。
详细装机步骤见 [docs/装机与部署.md](docs/装机与部署.md)。

## 界面八页

| 页面 | 做什么 |
|---|---|
| 对话 | AI 助手。查订单、跑核对、起草备注、记录事项；写操作会弹确认卡片给你过目 |
| 订单 | 已入库的任务单清单；导出提料分单（下车间版，无价）或带价料单 |
| 核对 | 最近一次跨文件核对的全部发现，按错误/提醒/说明分级如实列出 |
| 图纸 | 打开 DWG/DXF 看预览与图内文字；按图号查关联单据；从料单生成玻璃编号图 |
| 词典 | 备注话术库（种子/待确认/已确认）与同物异名归一词典——**运营部维护的核心资产** |
| 记录 | 常用做法与罕见情况的记录库，AI 对话能检索到并照着回答 |
| 设置 | 账号权限、数据盘、模型、CAD 通道的当前状态（只读；改配置去 config/*.yaml） |
| 关于 | 版本信息 |

## 常用命令行工具

```
tools\first_run_setup.py     首次运行配置向导（--yes 非交互）
tools\import_samples.py      导入 samples/ 的整套单据并跑一次核对
tools\seed_remarks.py        从生产任务单 PDF 提取备注话术入库（幂等可重跑）
build_windows.bat            打包出 dist\ERPF\ERPF.exe
build_installer.bat          再打成安装包 dist_installer\ERPF-Setup-*.exe
```

## 代码结构

```
main.py              入口（--selftest 离屏自检）
activity/            页面层，一页一文件
bll/                 业务逻辑层（禁 import ui）
  parsers/           xls / pdf / docx / 扫描件 解析
  check/             核对引擎（规则在 config/check_rules.yaml）
  remarks/           备注拆行、槽位抽取、话术种子
  ai/                LLM 客户端、工具注册表、对话编排、输出净化
  dwg/               DXF 读写、DWG 缩略图、CAD 双通道、编号图生成
  store/             SQLite 存储与离线重放队列
  auth/              gls1 令牌离线验签与权限
ui/                  QSS 样式与自定义控件
schemas/             pydantic 数据契约
config/              *.example.yaml 进 git，真配置本地生成
tests/               pytest（零联网，mock 模式）
docs/                装机与部署、CAD 通道装机指引
samples/             真实客户单据（不进 git；金标准测试依赖它）
```

## 给接手的人

动手前先读 [CLAUDE.md](CLAUDE.md)（工程铁律与真实模型实测结论）和
[CONVENTIONS.md](CONVENTIONS.md)（字段名册——同一概念禁止出现第二套叫法）。

几条最容易踩的：

- **数字不由 AI 静默落地**。AI 发起的写操作一律弹确认卡片回显参数原值，点确认才执行。
- **缺值如实说「未提供」**，绝不编数、绝不用占位数字放行。
- **限值与词表全在 `config/*.yaml`**，每次使用现读，改完即生效——不要写死在代码里。
- **视觉识别不可信**。实测 qwen-vl 会把供需方认反、会编造公司名；有电子原件一律用原件，
  只有扫描件时结果仅作录入辅助且必须人工逐项核对。
- **UI 纯文字**，禁 emoji 与图形图标；模型输出会带，已在 `bll/ai/sanitize.py` 兜底剥掉。

## 状态

v0.1.0，四个里程碑完成，311 项测试全绿。

装机后仍需现场验证：ODA/COM 真实转换（开发机无 CAD，双通道只做过打桩测试，
清单见 [docs/CAD通道装机指引.md](docs/CAD通道装机指引.md) 第六节）、
Inno 中文安装界面、快捷方式生成。
