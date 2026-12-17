# 14 · 图纸与 CAD

> 2026-12-13 瘦身后的地图，只写现状。瘦身前全文（原节号、实测数、经过）：`../拍板/代码地图原文/平台-14-图纸与CAD.md`；拍板经过：`../拍板/平台-14-图纸与CAD.md`。

## 这块是什么

独立「图纸」页已裁；`bll/dwg/` 服务于整理页（key `format`）、文件预览、核对、收件箱与 AI 工具。首页「图纸信息提取」卡与整理页转 Excel 第二个框「玻璃尺寸统计（立面图）」「玻璃尺寸表（加工图）」「图纸清单」、转 DXF 的「对内 / 对外绘图」都在这里取数。读图能力三类：读 DWG/DXF（ODA / LibreDWG 通道）、读矢量图纸 PDF、把手画图或客户 CAD 重画成公司标准的 DXF。

## 文件地图

| 文件 | 管什么 |
|---|---|
| `bll/drawings.py`、`bll/dwg/service.py` | 统一入口 `open_any_drawing`；`open_drawing_full` 一次解析喂文字 / 小图 / 玻璃 / features / 详图；`convert_dwg_to_dxf`（缓存、半截重转）、`conversion_notes`、`channel_hint` |
| `bll/dwg/channels.py`、`libredwg.py`、`oda_install.py` | 通道（oda / com / libredwg 只读）、LibreDWG 修补与属性核查、ODA 应用内下载安装 |
| `bll/dwg/dxf_reader.py`、`geom.py` | 读 DXF（Model + 全部图纸空间布局）；坐标 / OCS→WCS 判据、`dwg_params`、`new_doc`、`tags_of`、`tag_key` / `tag_core`、`dropped_tch` |
| `bll/dwg/sheets.py`、`pieces.py`、`glass_no.py` | 切小图（图框块 / 视口 / 画出来的矩形框）、读玻璃（块属性 / 轮廓 / 裸文字 / 窗型表 / 图上表格 / 标题式）、「像不像玻璃编号」唯一判据 |
| `bll/dwg/features.py`、`dwg_faces.py`、`shapes.py`、`drawing_tables.py` | 轮廓、孔与门夹、形状与半径直径弧长、沿线走出一圈、图上横排表格（`drawing_tables` 2026-12-18 第四笔 B7 起只管几何：按纵向空隙切出像表的块、照横坐标对成列、摆成格子交 `column_map.read_grids`；哪一列是什么、宽高米还是毫米（认表的 `size_unit`）、读到哪里停由认表认行说；`without_model()` 里读不出、不退回按词认） |
| `bll/dwg/detail_frames.py`、`frame_strips.py` | 加工图插件「一片一张详图」；副框（粘附框）画在哪几条边 |
| `bll/dwg/pdf_classify.py`、`pdf_vector.py`、`pdf_scale.py`、`pdf_figures.py` | 判档、矢量 PDF→DXF、比例、矢量图纸 PDF 上的每一片玻璃与描出来的尺寸 |
| `bll/dwg/elevation.py`、`bll/formats/glass_takeoff.py` | 幕墙立面图读数（零模型）与 qwen 语义复核 + 出统计表 |
| `bll/dwg/census.py`、`conventions.py`、`convention_learn.py` | 认不出时读「这张图的约定」 |
| `bll/dwg/to_pdf.py`、`bubbles.py` | 图纸转 PDF / 图片（分页、中文字体）、编号对照图 |
| `bll/formats/drawing_sheets.py`、`detail_takeoff.py`、`frame_text.py` | 图纸清单 xlsx / `digest_lines`、玻璃尺寸表（加工图）、副框认价与认边 |
| `bll/dwg/numbering_plan.py`、`raster_underlay.py`、`sketch_vector.py` | 写图：编号图、描图底、自动描线（参考稿，依赖 `opencv-python-headless`） |
| `bll/dwg/sketch_read.py`、`redraw_review.py`、`public_cad.py`、`draw/`（`standard` `company` `standard_form` `public_format` `frame` `resolve` `annotate` `views` `bent` `details` `countersink` `emit` `verify` `layout_check` `picture` `examples` `hardware` `geometry`） | 手画图转绘与客户 CAD 转内部格式：识别、确认判据、读客户 CAD、绘制引擎 |
| `bll/formats/redraw.py`、`redraw_detect.py`、`activity/redraw_folder.py`、`ui/widgets/redraw_dialog.py`、`cad_preview.py`、`activity/drawing_standard_panel.py` | 转绘接线、自动认图、订单文件夹「自动制图」、确认窗与预览、设置页绘图标准 |
| `schemas/dwg.py`、`schemas/sketch.py`、`config/dwg.yaml` | 契约与参数（每段都有代码层同缺省）；`config/prompt_sketch_read.md`、`prompt_redraw_detect.md`、`prompt_dwg_conventions.md` |
| `tools/cad_look.py`、`drawing_facts.py`、`run_drawing_corpus.py`、`measure_redraw.py`、`measure_dwg_conventions.py`、`fetch_libredwg.py` | 看图、图纸组回归、量法、取回 LibreDWG |

## 数据怎么流

**A. 读 DWG / DXF → 清单**
1. `convert_dwg_to_dxf`：缓存按内容 sha 命名、每份一把锁、同目录临时名再原子替换；命中或新转的先查结尾 `EOF`，半截就按审核修复（`oda_retry_audit`）重转，还半截就删掉拒绝；`*.err` 存 `<产物>.err.txt`。
2. `open_drawing_full` 一次 `ezdxf.readfile` 喂 `read_dxf`（文字）、`sheets`（小图）、`pieces`（玻璃）、`features`（轮廓 / 孔门夹 / 形状）、`detail_frames`（详图并进 features）、`frame_strips`。
3. 认不出玻璃的图 → 普查（census）→ 模型答约定 → 程序核 → 照约定重读（仅人点的读图问模型）。
4. `drawing_sheets` 出 xlsx（玻璃清单第一页七列：玻璃编号 / 图上编号 / 宽 / 高 / 图上的标注值 / 数量 / 玻璃配置；其余列挪到第二张「玻璃其他信息」；另有每张小图、图号对照、孔与门夹、其他构件、没归到小图的文字、读了什么）；`digest_lines` 给模型 / 提取文字 / 收件箱（`ai_read.drawing_items` 按表头名认列）。
5. 用户要的话另出 `_编号对照.pdf`（`bubbles`，先画临时文件、成了才写「图上编号」列）。

**B. 矢量图纸 PDF**：`pdf_classify` 判档 → 转 DXF 走 `pdf_vector`（比例只认图上注记，找不到退回 1 单位 = 1 点）；读每一片走 `pdf_figures`（轮廓 → 聚数字块 → 按尺寸线转正 → 视觉模型只认数 → 数 ÷ 线长得比例核对 → 高宽）；标题式编号（「FX-39:2447*3334*15mm=1件」）另一路；清单摆文字层前面、`Content.features` 交填表。

**C. 立面图**：`elevation` 读数（图例、空间聚立面、宽度取排、跨柱、拆门）→ `glass_takeoff.review_with_ai`（qwen 只起部位名 / 挪行 / 写核实，碰不到数字）→ `write_xlsx` 四张表。

**D. 手画图转绘**：视觉模型抄录表 + 只引用抄录表编号的结构（`sketch_read`，读两遍）→ `redraw_review` 确认窗（图上读来的数一律待核，人改或勾过才出图）→ `draw.build` / `write`（参数 + 标准 → ezdxf → `verify` 自检，对不上不出文件）。入口：整理页「对内绘图 / 对外绘图」、订单文件夹文件卡片右上角「自动制图」（`redraw_detect` 认图，三条件：配了绘图标准 + 岗位 `orders.redraw` + `dwg.yaml redraw.detect`）。

**E. 客户 CAD 转内部格式**：`public_cad` 零模型读成一片一份 `SketchSpec`（一圈首尾相接直线 / 弧、圈上至少挂两条标注 = 一片；摆正；孔、喇叭孔沉头合片、顶点缺口）→ 确认窗一片一页、没读进来的线（`spec.unread`）要勾 → 每片一张 DXF；`verify.agrees` 对客户原图核角点与孔心 0.05 毫米。手画图在这家配了对外标准时先出公共格式（`_对外_`）再出内部（`_转绘_`）。

## 不能退回去的口径

通道与读图
- ODA 在任何失败下都返回 exit 0，`channels._run` 里 `if code: raise` 是死代码，兜底靠 `_pick_product` 取不到产物；别改成信退出码（2026-09）。
- 「配好 CAD 通道」只在通道真不通时说（`service.channel_hint`）；ODA 子进程剥掉 `QT_*`（否则离屏下崩 0xC0000409）（2026-09-22）。
- ODA 不能随包发（协议），只能应用内一键下载安装：不跟随自动跳转、每跳只认 https 与名单主机、核大小 / MSI 魔数 / Authenticode 签名后才交 `msiexec`；先走系统代理再直连；「从文件安装…」也核；不在自己服务器放 ODA 包；Win7 不摆这颗键（2026-10-12 / 11-23）。
- Win7 读图用随包 LibreDWG `dwg2dxf`（只读，钉夜间版）：拷到临时目录叫 `in.dwg` 再跑；退出码非 0 与无 EOF 都算失败；块属性核查（tag 归一、多行属性拆成 `tag_001`、少数无属性引用容忍）有丢就整份不交；2007+ 长文字被劈半个汉字要修；天正实体报数（`geom.dropped_tch`）；R13 / R14 写成 R2000 DXF；R12 读不了；`libredwg.AUTO_FIND` 测试会话关；服务器网页版用 0.15 稳定版（`/opt/brain-web/libredwg-0.15`），进程内存 3G/4G（2026-10-22 / 12-04）。
- `dxf_reader` 遍历 Model + 全部图纸空间布局；坐标一律 OCS→WCS（`geom`）；标注测量值只认组码 42 `actual_measurement`，全仓禁 `get_measurement()`（静默返回 0.0）（2026-09）。
- 加工图（参数化型式图，占位矩形）不读尺寸，读完要说「图里本来就没有」；能交付的是图签元数据；图签连接键用 `(图号, 图名)` 二元组（2026-09-14）。
- 编号图 / 加工图读出的数恒 `needs_review`，不落库、不进报价与导出（样本只有一家绘图室）。
- 图框右边界收 1e-6（`sheets._contains`）；绝不就近归属；一张小图压两套说明时两套都留；图名标签不是图框；技术要求按 ATTRIB 出现顺序拼；连接键含图签 tag 一律按 `geom.tag_key` 比（去空白、全角冒号、末尾冒号），带前缀的用 `tag_core`；比例类 tag 值为空不当比例填（2026-09 / 11-28）。
- 一片都没读出玻璃但切出小图时，「每张小图」排清单第一张；只有什么都没读出来才不出文件。

玻璃、孔、形状
- 「像不像玻璃编号」只此一份 `glass_no.Rules`：strong 哪儿都认，`in_outline` 再认带短横且末段是数字的，`in_form` 再认短代号；加工图号、规范号、写成字的半径直径哪儿都不认；末段「字母+数字」不认；别处再写正则就是第二份判据（2026-11-28）。
- 轮廓文字归最里面那一圈；整面外框 / 套着带编号玻璃或两圈以上的不算一片；双线取外圈（`features.double_inners`，`pieces` 同用）；分格画的沿线走出（`dwg_faces`，虚线不算边，圆弧按角度展开，不许改回整图两两求交）；沿线走出与 PDF 上的玻璃 `Figure.counted = False`，孔门夹列写「-」、报价孔数门夹数空着（0 是没数不是数过是 0）（2026-10-28）。
- 孔 / 门夹（`features`）：LINE / ARC 闭合环为轮廓，闭合不上的报个数不数；门夹 = 角上小圆弧组，圆角（相切小弧）不算；外形标注按组码 42 且两头落在相对两条边上；图上量的与料单差得少才照图纸，且原文说了尺寸看图纸才改，否则照料单（`ai_form._apply_drawing_features`）（2026-10-20 / 10-23）。
- 形状 `Figure.shape` 只有「矩形 / 异形」（下游按这两个词认）；具体形状与尺寸在 `kind` + `shape_text`（图上量的），半径直径弧长在 `curve_dims`（标注印的字），两样不互相顶；圆 / 椭圆 / 样条算一片要有凭据；「R3340」不是编号；斜着量的对齐标注不当宽高；PDF 弧边半径取整到毫米、`fit_arc` 容差取 0.1 pt 与半径万分之四大的；弯玻璃平面（扇环形、内外半径差落在厚度范围）宽 = 外弧长、半径 = 外半径、高空着（2026-11-16）。
- 异形宽高分列（宽1、宽2… 高1…）只给图纸清单 / 玻璃尺寸表 / 审单尺寸，合同 / 订单 / 订货明细照旧最大宽 × 最大高；几何只在 `shapes.box_sides` / `side_values`，最大的恒等于原先宽高（2026-11-24）。
- 平板玻璃弧边的半径不是弯钢半径：`ai_form._drop_edge_radius` 拿掉编号里与图上弧边半径对得上的「R数」；原件没提飞边的拿掉编号后「飞边」（`_drop_unsaid_fly`）（2026-11-17）。
- 加工详图（`detail_frames`）：编号表落在哪个外框里，框里标注就是这一片的，不按远近配；表头只是光秃秃「编号」时收严；厚度范围内的数（3～120）只当剖面厚度；半径标注圆心到弧两端正好是半径才归这段弧；同心取外面那一面；S 弧不填宽高半径、每段写进 arcs；弧长标注按自带圆心量半径时标「图上没印」；数照图上印的字（`radius_text`）；员工尺寸表 PDF 照文字版读；转合同时每片配置由 `drawing_sheets.tag_detail_configs` 写 `Figure.config` 并由 `ai_form._drawing_configs` 核（2026-11-09 / 11-14）。
- 副框（`frame_strips` + `frame_text`）：图上画在哪几条边、原文的字压过图纸、图纸上的字不算粘法依据、定不了问人；认价含中文数字与下一条消息（2026-11-03 / 10-27）。
- 矢量图纸 PDF（`pdf_figures`）：不许把共线挨着的线一律接起来；每条标注 ÷ 尺寸线得比例，多数对得上才定，定不出比例一个尺寸都不用；认字只在调用方要（`read_dims=True`：整理页、明言AI、收件箱）时问视觉模型，认过按内容存 `cache/pdf_figures/`；收件箱这次没认成算一时没成不存；表格 / 任务单 / 合同 / 一页找不到轮廓的不当图纸（2026-10-28）。
- 立面图：宽、高只写图上标注直接对得上的数，没有写「缺数据」标红、量得的数只进「图上量得（仅供参考）」，不编数；几段标注相加盖住一块玻璃不算有数；宽度取排用 `dwg.yaml elevation.width_row`；提示词「缺数据不补、不按比例反推」那句不许删，`elevation.ai_guess_words` 闸门（2026-09-29 / 09-30）。
- 认不出时读约定：数一个都不让模型给，宽高数量由程序照约定读；模型只答哪一组 / 哪一种字；答的编号例子里有一条是小图自己的图号整条不用；只在人自己点的读图里问；读出恒 `method="convention"` 要人核；规则类型 `drawing_convention` 不进提示词、不进体检（2026-11-28）。
- 图纸组回归：标准照员工单据定、不照程序今天输出定；改 `bll/dwg/` 或 `drawing_sheets` 先跑它；「已知不稳」对了必须从标准拿掉（2026-11-28）。

PDF → CAD
- 判档看路径分段总数（阈值 500），不看对象数；`pdf_scan_marked` 单列一档；超上限（`pdf_vector.max_points` 800000）拒绝不截断；没定比例 `$INSUNITS` 显式写 0；比例只认图上注记、不做实测法；`pdf_scale.is_scale_pair`（任一侧带前导零否、必须有一侧是 1）`sheets` 复用同一个函数，别改成禁斜杠；用 pdfium，自己转 `/Rotate`；每一句 pypdfium2 都在 `pdfium_guard.held()` 里（2026-09-14）。
- 比例那一格不走模态框，两步式：第一次点后按钮写「按 1:5 转换」，换文件 / 目标 / 做法退回「确认转换」；转 DXF 在后台线程跑，第一下找比例也在线程里。
- 自动描线不推翻「准确矢量化做不到」：比例不猜、手写数字不读、圆弧不抽，只出参考稿。

图纸转 PDF / 图片：先分页再画（`sheet` → `layout` → `whole`，`tile` 要人选；`whole` 要如实说）；不新增依赖，ezdxf 记录 replay 到 reportlab；中文方框两步都要（SHX 映射 + 每个文字样式 font 都改）；一片空间只录一遍、裁前复制 Player；每页挂「N. 图号 图名」书签；一定走后台线程可停（2026-09-17）。

编号对照图：编号规则只在 `bubbles.label`；坐标换算只在 `to_pdf.PageFit.to_paper`；画不出只出 Excel 并说原因（2026-10-21）。

手画图转绘 / 绘图标准
- 不描像素：识别 → 人确认 → 确定性绘制三段；数字从头到尾不由模型落地；抄录表之外的数一律「未提供」；`_settle_arc_edges` 是程序唯一会改模型交回结构的一处，只挪序号不改数（2026-12-02）。
- 一家公司的标准与模板只属于它：`docs/绘图标准-*` 不进 git，随包代码只有中性基线 `standard.BASELINE`，测试夹具 `tests/fixtures/drawing_standard_neutral.json`；公司口子 = 「AI 规矩」里程序执行规则 `drawing_standard`（对内 slug `drawing-standard`、对外 `drawing-standard-out`，类型码同一个，不进提示词 / 体检 / `copy_company_rules`）；`company.active(which)` 只读本机快照、永不抛；设置页「绘图标准」按字段目录 `standard.FIELDS` 生成控件（2026-12-02 / 12-10）。
- 写图硬约定：顶层 LINE/ARC/CIRCLE 只画 1:1 玻璃真形，放大图 / 剖面 / 示意一律装块；标注是真 DIMENSION（斜划 `OBLIQUE`，逐条补组码 42 走 `Dim.measured`，不写 `dimrnd`）；新建文档只走 `geom.new_doc(setup=False)`、`$INSUNITS=4`；线宽两档（玻璃线粗、标记线细）；五金尺寸只在标准预设里；不依赖 cv2。
- Win7 也要画得出：运行时类型别名写 `typing.Tuple`，别写 `tuple[...]` / `dict | dict`；中融只有 Win7 机器（2026-12）。
- 确认窗：主色键不灰，点了只写原因；有没读进来的线（`spec.unread`）要勾完才出图；勾掉它们不算改参数；一片一页、换页不重读；标准有对外格式时预览按对外摆。
- 公共格式（对外）：带图框（`frame.on`）时标准里长度是纸上毫米，出图按 `frame.framed` 挑国标比例、`standard.scaled` 乘 S/ref_scale，玻璃照旧 1:1；标题栏格子是自排的，不得对外说「符合 GB/T 10609.1」；`dim.arrow` 缺省 `oblique`；取值范围下限放低，1.31.x 及以前认不出（2026-12-13）。
- 客户 CAD：认图只决定摆不摆「自动制图」键，数仍由人在确认窗核；产物登记 `converted`（别登 `export`）；认过按内容指纹存 `facts_store`（键 `redraw-<sha>`）；文件夹里有「草图名_转绘_时间.dxf」不再冒键（`redraw.DRAWN_MARK`；草图名照原件的名字 `redraw_detect.name_of`——
2026-12-14 修：原先资源页那一份文件行没有 `file_name`，产物照取回来的缓存起成了内容指纹名，认不回原件；订单助手对外绘图那一份是「_对外_」；同一个文件夹里同名不同内容的几份照 `redraw_detect.source_name` 接上一级目录起名、认，不然画了一份另一份也算画过）；公共格式孔位 / 引线 / 同一排孔（`dim.hole_row_tol`）画法照员工图校；排版检查 `layout_check` 不拦出图；缺口读不进参数只说出来。
- 立面图 / 小图 / 对照图等产出恒要人核、不落库、不进报价与导出。

## 改它要跑的测试

通道与读图：`tests/test_dwg_channels.py`、`test_oda_install.py`、`test_oda_real.py`（需 ODA）、`test_libredwg_channel.py`、`test_dxf_reader.py`、`test_dwg_service.py`、`test_dwg_sheets.py`、`test_dwg_frame_tags_1128.py`、`test_dwg_pieces.py`、`test_dwg_glass_no_1128.py`、`test_dwg_structure_1128.py`、`test_dwg_conventions_1128.py`、`test_dwg_features.py`、`test_dwg_faces.py`、`test_dwg_shapes.py`、`test_dwg_round_and_curves.py`、`test_dwg_dedupe_and_codes.py`、`test_drawing_corpus.py`（有 `docs/图纸组` 才跑）。
PDF：`test_pdf_figures.py`、`test_pdf_title_specs.py`、`test_pdf_figure_shapes.py`、`test_pdf_to_cad.py`、`test_detect_adapter.py`、`test_pdfium_guard_audit.py`、`test_pdfium_guard_stress.py`、`test_format_dxf_worker_offscreen.py`。
详图 / 副框 / 清单：`test_detail_frames.py`、`test_detail_check_and_takeoff.py`、`test_detail_drawings_offscreen.py`、`test_frame_auto_1103.py`、`test_drawing_sheets_export.py`、`test_inbox_drawing_lists.py`、`test_compare_group9.py`、`test_drawing_bubbles.py`、`test_dwg_to_pdf.py`、`test_glass_takeoff.py`、`test_glass_takeoff_offscreen.py`、`test_numbering_plan.py`、`test_sketch_vector.py`、`test_drawings_any.py`、`test_shared_numbers.py`、`test_shared_files_dates.py`。
转绘：`test_draw_engine.py`、`test_draw_frame.py`、`test_draw_skill_checks.py`、`test_public_cad.py`、`test_redraw_cad_cases.py`（案例不在则跳过）、`test_cad_unread_offscreen.py`、`test_sketch_read.py`、`test_redraw_review.py`、`test_redraw_offscreen.py`、`test_redraw_folder.py`、`test_drawing_standard_rule.py`、`test_drawing_standard_form.py`、`test_drawing_standard_panel_offscreen.py`；两扇窗在 `tools/win7_dialog_sweep.py`。

## 已知没做 / 没验过

- 加工图上的尺寸（参数化占位矩形）不读；北立面那种散线画的异形早期只有编号；开启线画成实线会把一片切成三角；DWG 上的标题式编号、块属性 tag 不在词表时按值认、ATTDEF 当文字读、两行表头图上表格没做。
- 样本量各只有一家绘图室（编号图、立面图、详图插件、分格画法、标题式编号）；PDF 上孔与门夹不数；PDF 描出来的「R3340」与斜写弧长认不了。
- 手画图：识别准确度只用现画的干净图量过，真手写字没量；喇叭孔沉头以外的剖面示意、五金开口自改尺寸、弯的哪一面朝外、只出 DXF、网页版没做；缺口与粘附框带子不进参数；弯玻璃平面客户 CAD 不认。
- 编号对照图、立面图读数、绘图引擎多是合成图 / 现画图验过，真显示器与真 Win7 机器没跑过。
