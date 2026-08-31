# 明之言ERPF系统 — AI 协作规范

钢化玻璃厂运营部门的订单核对与 AI 交互桌面应用（PySide6 + SQLite）。明之言公司出品。
实施计划与背景调研见 `docs/`；样例单据在 `samples/`（真实客户数据，不进 git）。

## 铁律

1. **规则 > AI**：任何写库/写文件/写 DWG 的产出，落地前必过确定性校验；违规如实呈现并拦截。
2. **数字不由 LLM 静默落地**：AI 发起的写操作必须弹确认卡片，参数原值回显给用户，点确认才执行。
3. **缺值如实说**：显示「未提供」，绝不编数、绝不用占位数字放行。
4. **限值/词表/规则参数禁硬编码**：全放 `config/*.yaml`，每次使用现读，改完即生效。
   `*.example.yaml` 进 git，真配置 gitignore，占位写 `TODO(plant)`。
5. **UI 纯文字**：禁 emoji、禁图形小图标（产品线统一约定）。
6. **错误提示说人话**：异常类名/堆栈只进日志；给用户看的是中文人话（「连不上模型服务，请检查网络后重试」）。
7. **中文路径**：`cv2.imread` 会失败，必须 `np.fromfile` + `cv2.imdecode`；文件读写显式 `encoding="utf-8"`，CSV 用 `utf-8-sig`。
8. **openpyxl**：色值必须 8 位（`FF` 前缀），列分组必须设 `max_outline=1`（否则 WPS/Excel 判文件损坏）。
9. **分层**：`bll` 不许 import `ui`（反向依赖禁止）；页面逻辑在 `activity/`，业务在 `bll/`，契约在 `schemas/`。
10. **文件头写中文 docstring**：定位、口径、踩坑日期、拍板记录；复用自兄弟项目的模块标注来源路径。

## 真实模型实测结论（2026-08-27，qwen-plus / qwen-vl-max）

- **文本链路可用**，但模型不会自觉守规矩：首轮冒烟时它没调工具就编造了整段核对结论
  （假日期、假合同号、把项目名当客户名）。对策已落地：`config/prompt_chat.md` 把
  「涉及库里数据必须先调工具」写成第一条铁律并给了自查话术；重测后行为纠正。
  **改提示词时不要削弱这一条。**
- **模型输出会带 emoji 与 Markdown**，违反 UI 纯文字铁律。提示词禁了仍会出现，
  故加了代码层最后闸门 `bll/ai/sanitize.py`（只剥格式记号，数字与文字一个字符不动），
  在 chat_service 交付前净化一次。
- **视觉识别（qwen-vl）不可用于自动抽取业务数据**。对真实回传合同扫描件两轮实测
  （含加强提示词、提到 2560px）：供需方颠倒、公司名认错、**编造出不存在的公司名**、
  合计面积三次给出三个错数，6 个字段最好只对 1 个。故：
  **有电子原件一律用原件**（回传合同的原件就是那份合同 XLS）；只有扫描件时，
  识别结果仅作录入辅助，每字段恒 `needs_review`，必须人工逐项核对后才入库
  （见 `bll/parsers/pdf_scan.py`，护栏有测试锁定，不要放宽）。

## 数据口径

- 订单内容（含客户名/单价）**允许直发国内大模型 API**（DeepSeek/阿里 dashscope），只发当轮最小数据
  ——2026-08-26 用户拍板，留档于 `config/llm.example.yaml` 头部 ⚠ 块。仅此两家，不得扩大。
- **模型密钥集中下发**（2026-08-31 拍板「所有人同一个百炼和 deepseek」）：正式 key 只存公司云
  服务器私有目录，客户端登录公司账号后经 `bll/auth/llm_provision.py` 拉取落到
  `<data_root>/config/llm.yaml`——这是 `_WRITABLE` 白名单外**唯一**的人工发起写密钥通道，
  AI 工具够不着；客户端带两家官方 https 白名单（测试锁定，不得放宽）。安装包/git 仍然绝不带 key。
- 数据根目录由 `config/app.yaml` 的 `data_root` 指定（专门硬盘）；库 = `<data_root>/erpf.db`，
  原始文件按订单归档到 `<data_root>/archive/`。仓库目录内不落业务数据。
- 价格是敏感字段：提料单/分单等"下车间"视图与低权限账号一律不显示单价与金额。

## 常用命令

```
.venv\Scripts\python.exe main.py              # 启动
.venv\Scripts\python.exe main.py --selftest   # 离屏自检
.venv\Scripts\python.exe -m pytest tests -q   # 测试（零联网：llm mock 模式）
```

## 术语（同物异名，代码统一用左列）

| 代码字段 | 客户料单叫法 | 生产任务单叫法 |
|---|---|---|
| glass_no | 玻璃编号 | 楼层编号 |
| drawing_no | 玻璃加工图编号 | 加工要求列"图号：XXX" |
| product_config | 玻璃配置 | 产品名称 |

完整字段名册见 `CONVENTIONS.md`。视觉风格完全跟 GlassApp 正式版工控绿黑（勿引入 VI 三蓝）。
