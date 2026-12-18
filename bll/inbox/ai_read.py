"""AI 收件箱：让 qwen 读订单文件夹里的文件（2026-09-28）。

**模型只做一件事**：这份文件里写了清单上的哪几项、原文是哪一句（`config/prompt_inbox.md`）。
推断、比冲突、判工厂能不能做全由代码做（铁律 1）。

读哪些、怎么读：
- **解析器已经结构化过的**（合同 / 料单 / 任务单）不整份重发——表体早就进库了，只把库里那几段**正文**
  （合同加工要求、料单表尾备注、任务单备注）交给模型；零模型那一遍已经在这几段上跑过正则，模型补的是
  正则认不出的写法。
- **没结构化的**（docx 下单资料、txt / 聊天记录、没认出的 PDF、图片、扫描件、插件写进来的
  `customer_source` / `other`）：走云端取件 `blobs.materialize` → `formats.content.read_content`；
  只有图的（图片、扫描件）先让模型抄成字（`ai_convert.extract_text`，整份扫描 PDF 直发、图片走视觉），
  有字又有图的走 `transcribe_first`。**抄出来的恒只算可推断**（2026-08-27 视觉口径）。
- **图纸也读（2026-10-11 用户「检查 AI 收件箱是否可以自行浏览所有格式的文件，包括 CAD 和图片」→「多几分钟都可以，你做吧」）**：
  DWG / DXF 走整理页与核对框那条自动读法（`formats.content.read_content(automatic=True)`：转 DXF、
  `dwg.service.open_drawing_full` 一次解析，正文 = 程序整理的玻璃清单「编号 | 数量 | 宽 | 高 | 配置 | 加工图号 | 小图」
  + 图上散着的文字与技术要求），交给模型的只是这段**文字**，闸门照旧「quote 逐字在原文里」；矢量图纸 PDF 读它的文字层。
  **没有文字层的矢量图纸 PDF**（字转成了线条）：2026-10-11 那一版记成没读成；2026-10-14 用户「不能读就改成能读」，
  改成同扫描件交给模型认（整份直发或渲染成图，`_drawing_source`）。读到的项一律只算
  **可推断**（2026-09-14 口径：从 CAD 读出的数恒 needs_review）。
  上限沿用自动那条路的 `check_rules.yaml` `auto_read.max_dxf_mb`（缺省 80）与这里的 `ai.max_file_mb`；DWG 转不出而本机
  没有 CAD 通道算**一时没成**（别的机器转得出，不记进公司共享的读后记录）。开关 `ai.read_drawings`（缺省开，代码层同缺省）：
  关了回到 2026-10-11 之前——DWG / DXF 不读、矢量图纸 PDF 记成「没读成」、小窗里按「DWG / DXF 图纸 N 份」数。
  之前存下的「矢量图纸 PDF 不交给 AI 读」那种记录在开关开着时当没读过，再读一次（`_fact_of`）。
  照片 / 扫描件哪怕单据类型标成「图纸」也照图片读（视觉模型抄字）。
  超过 `ai.max_file_mb`（缺省 20）的文件记成没读成；首页写着任务单 / 合同抬头的画线单据 `legacy_kind` 改判成 pdf_text、照常读
  （2026-10-14 起交给 `read_content` 的也是 pdf_text：原先仍按矢量图纸读，表不划、朝向不判）。
- **读之前先摆正（2026-10-14）**：PDF 逐页（有文字层的按字的方向判、扫描页问视觉模型）、图片（EXIF + 视觉模型），
  `bll/formats/auto_orient`；倒着的页原先抽出来的字是逐字倒读的、过得了闸门却是错的。开关 `ai.auto_orient`。
- **这家厂自己加的检查项（2026-10-14，`bll/inbox/custom_items`）**：清单上每一项连同「怎么认」交给模型；读后记录记着
  照哪一份清单读的（`items_tag`）、照哪一版读法读的（`rev`），变了的近几天的文件再读一遍（`stale`）。
- 读后记录一次 evaluate 一条 `IN` 查询（`known_facts`），`model_evidence` 与 `pending_files` 共用。
- **只自动读登记时间在 `ai.auto_read_days` 天内的文件**；更老的要人点「让 AI 读一遍」才读——
  否则第一次开资源页就会把全库几百份历史文件全送去读一遍。
- 「这一单还有几份文件没读到内容」（`unread` / `unread_said`，2026-10-04 起摆在「不算缺」小窗上）2026-10-15 随那一行删了。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——证据出处的「（AI 读）」「（AI 读图纸）」
「（图纸，程序读）」、依据里的「由模型抄录，需对着原件核对」「需对着图纸核对」、「说明」里「AI 没读成」「AI 读到的有
N 条没过核对」「还有 N 份文件没交给 AI 读」「N 天前登记的，没自动交给 AI 读」这几句都删了；判法（只算可推断、闸门、
哪几份要读）一条没动。

**落地前闸门**（铁律 1，照 `formats/form_check` 的口径，代码层、不靠提示词）：
- key 必须是清单里的项；
- quote 必须逐字在给模型看的原文里（去空白、NFKC 之后比）；
- value 里的每个数字必须在 quote 里（`ai_convert.num_in_text`）；
- 占位话丢掉（`ai_convert.is_placeholder`）。
丢掉几条、为什么，记进这一份的 `dropped`（存着，界面上不说）。

**玻璃配置说了算的几项**（加工、钢化、胶片厚度）：这一单有料单逐行配置时，模型从文字里读到的这几项不用
——配置是逐行的原值，一段文字里的「中空」多半只说了其中一种玻璃，拿来比会造出一堆假冲突。
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
import sqlite3
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from bll.inbox import checklist, evidence, facts_store
from bll.inbox.checklist import INFERRED, Evidence

_log = logging.getLogger(__name__)

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_PARSED_KINDS = ("contract", "material_list", "task_sheet")
_SKIP_KINDS = ("dwg", "dxf")
#: 读不读图纸（`config/inbox.yaml` 的 `ai.read_drawings`，铁律 4；数据盘那份没有这一格时照这个）。2026-10-11 起缺省读
READ_DRAWINGS = True
#: 这一单有料单逐行配置时，模型读到的这几项不用（见文件头）。夹层 / 中空（2026-10-21）同理：配置里有没有胶片、间隔层是定论
CONFIG_OWNED = ("process", "temper", "film_thickness", "laminated", "insulated")
#: 模型读到的这几项只记「有没有」、不留原文片段（2026-10-21「价格」：收件箱页签谁都看得见，单价金额是敏感字段）
MASKED_KEYS = {"price": ("有", "无")}

_TAIL = "再说一遍：只交原文里真写了的项，quote 逐字、数字照抄，只输出那一个 JSON。"

#: 一份文件超过多少 MB 不交给 AI 读（`config/inbox.yaml` 的 `ai.max_file_mb`，铁律 4；数据盘那份没有这一格时照这个）。
#: 2026-10-04 卡顿与瘦身：没有文字层的 PDF 是整份直发给模型的，实见 21 MB 的一份被整份送出去
MAX_FILE_MB = 20
#: 没读成的两种说明（记进读后记录的 note；**字一个不改**——老记录按这两句原文认，见 `_fact_of` / `stale`）。
#: 2026-10-15 起界面上不说它们
NOT_READ_DRAWING_PDF = "这是一份矢量图纸 PDF，图纸不交给 AI 读"
NOT_READ_DRAWING_NO_TEXT = "这是一份矢量图纸 PDF，没有文字层，图纸不交给视觉模型认"
#: 读后记录里「正文从哪来」那一格的值（`FileFacts.origin`）：图纸（DWG / DXF / 矢量图纸 PDF 的文字层）。
#: 来自图纸的证据恒只算可推断（2026-09-14 口径：CAD 里读出的数恒 needs_review）
ORIGIN_DRAWING = "drawing"
#: 照知识库「单据格式」里这家单据的读法由程序读出逐片的表格单据（2026-11-29，`bll/parsers/format_sheet.py`）：
#: 「产品明细」「尺寸」那几条是程序照单据上那一格读的原值（带 `program`），**算已收到**，不是图纸那种可推断
ORIGIN_FORMAT = "format"
NOT_READ_TOO_BIG = "文件有 {size}，超过读文件的上限 {cap}"

#: 读法的版本（存进读后记录的 `rev`）。2 = 2026-10-14：读之前先自动摆正（PDF 逐页、图片，`bll/formats/auto_orient`），
#: 没有文字层的矢量图纸 PDF 交给视觉模型认。照老读法读过的 PDF 与图片（没有 `rev` 或比它小）在近 `auto_read_days`
#: 天内会再读一遍——倒着的 PDF 原先抽出来的字是逐字倒读的（「93395.15」读成「51.59339」），过得了闸门、却是错的。
#: 3 = 2026-10-14 产品明细全部读出来：提示词要模型把每一种产品、每一行尺寸都交出来（原先交一条就算答过），图纸上程序整理的
#: 玻璃清单改由程序读。照老读法读过、交过「产品明细」「尺寸」的近几天的文件，与图纸，再读一遍（`stale`）
#: 4 = 2026-10-21 清单照《下单信息表（新）》改了：交货日期、原片要求、价格、彩釉、夹层、中空、铝条颜色 / 做法、粘附框、装U槽
#: 是新问的——老记录里没有它们，近几天读成了的文件都再读一遍
#: 5 = 2026-10-28 图纸：矢量图纸 PDF 上描出来的尺寸数字也认（原先只有编号与形状）、程序清单按表头的名字认列
#: （PDF 那张与数孔与门夹那张原先一行都读不出）、程序判出的异形与孔 / 门夹交成「是否异形」「钻铣」——近几天读过的图纸再读一遍
#: 6 = 2026-11-08 读法补漏（锦绣前程桶里 10 份真文件查出）：Word 里贴的截图交出去抄字、「字画成线条」的 PDF 页与
#: 图只盖住几成的扫描页按图读、抄得太短先换强一档、千问读不成交给文档解析服务（`bll/formats/parsex.py`）。
#: 近几天读成了的 PDF 与 Word 再读一遍；**读失败过的 Word、PDF、图片不论多老都再读一遍**（只有十几份，原先永远挂着「读不了」）
#: 7 = 2026-11-08 客户加工要求对内控标准（`bll/inbox/internal_std`）：另抄原文里对质量、检验、包装提的要求原句（`quality`）
#: ——原先只抄加工方式那几句（`requirements`，包装不算），尺寸偏差、胶深、应力这些话没人抄。近几天读成了的文件都再读一遍
#: 8 = 2026-11-16 图纸上的圆 / 椭圆、不写编号的闭合轮廓也是一片玻璃，「R3340」不再当编号，斜着量的标注不顶宽高，
#: 弯玻璃的平面宽取外面那一面的弧长，矢量图纸 PDF 上的弧边认得出是什么形（`bll/dwg/features`、`pdf_figures`）——
#: 程序整理的那几张清单变了，近几天读过的图纸再读一遍
#: 9 = 2026-11-18 压缩包读得了（`bll/archive.py`：拆开读里面那几份）：原先记成「这是一个压缩包，不是单独的文件」的
#: 那几份读失败的记录再读一遍；别的记录不动
#: 10 = 2026-11-24 异形玻璃的宽1、宽2…、高1、高2…（`features.listing_sides`：图纸上程序整理的清单多「各边宽 | 各边高」两列，
#: 尺寸那一条另记 `sides`）——近几天读过的图纸再读一遍
#: 11 = 2026-11-29 单据格式（知识库里那一类页）：认得上的表格单据逐片由程序读（南玻的生产加工单原先尺寸、产品明细都被
#: 闸门丢掉，页签上「尺寸：没收到」）。只重读**当初丢过尺寸 / 产品明细的 Excel**（`dropped` 里点过名的），别的记录不动
#: 12 = 2026-12-02 解析过的文件抬头落款交给模型、开票资料片段放宽、本厂过滤只认身份
#: 13 = 2026-12-03 开票资料由程序照标签认（`bll/inbox/invoice.py`，`program_invoice`）：模型一项都不交、片段抄短被丢的
#: 那两种从此由程序接住。重读**丢过客户那几项的**与**一条客户名称 / 开票信息都没有的**（图纸不算），别的记录不动
READER_REV = 13
#: 2 那一版的改动只涉及 PDF 与图片（摆正）；3 那一版只涉及交过产品明细 / 尺寸的、与图纸；4 那一版涉及每一份读成了的；
#: 5 那一版只涉及图纸；6 那一版涉及 PDF、Word 与读失败过的图片；7 那一版涉及每一份读成了的；8 那一版只涉及图纸；
#: 9 那一版只涉及读失败过的压缩包；10 那一版只涉及图纸；12 那一版只涉及解析过的合同 / 料单 / 任务单与丢过客户那几项的
_REV_ORIENT = 2
_REV_PRODUCTS = 3
_REV_CHECKLIST = 4
_REV_DRAWINGS = 5
_REV_READ_GAPS = 6
_REV_QUALITY = 7
_REV_SHAPES = 8
_REV_ARCHIVES = 9
_REV_SIDES = 10
_REV_FORMATS = 11
_REV_CUSTOMER = 12
_REV_INVOICE = 13
#: 12 那一版重读的：读后记录里丢过这几项的（客户公司的信息，2026-12-02）
_DROPPED_CUSTOMER_HEADS = ("客户名称「", "联系人电话「", "客户开票信息「", "送货地址「", "业务员姓名「")
#: 解析过的文件交给模型时，原件抬头取前几行、落款取后几行（不含逐片明细那几行），一共最多多少字
_HEAD_LINES, _TAIL_LINES, _HEAD_TAIL_CHARS = 25, 35, 3000
#: 认「这一行是逐片明细」：写着「宽×高」，或者是表格的一行（格子用「|」或制表符隔开）、有三格以上是数
_PIECE_SIZE_RE = re.compile(r"(?<!\d)\d{3,5}(?:\.\d+)?\s*[×xX*＊]\s*\d{3,5}(?!\d)")
_CELL_NUM_RE = re.compile(r"^\s*-?\d+(?:\.\d+)?\s*$")
#: 11 那一版重读的文件：Excel（看名字的后缀）里当初丢过这两项的
_SHEET_SUFFIXES = (".xls", ".xlsx", ".xlsm")
_DROPPED_PRODUCT_HEADS = ("尺寸「", "产品明细「")
#: 6 那一版重读的文件：PDF 与 Word（名字看后缀；判不出的不算）
_READ_GAP_SUFFIXES = (".pdf", ".doc", ".docx", ".wps", ".rtf")
#: 摆不摆正（`config/inbox.yaml` 的 `ai.auto_orient`，铁律 4）；数据盘那份没有这一格时照这个
AUTO_ORIENT = True
#: 一份 PDF 里最多几页扫描页逐页问视觉模型方向（`ai.orient_scan_pages`）；有文字层的页按字的方向判，不花钱
ORIENT_SCAN_PAGES = 5
#: 会被「摆正」改变读法的文件：PDF 与图片（看名字；判不出的照读后记录里「是不是抄出来的」那一格认）
_ORIENTABLE = (".pdf", ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp", ".gif")
#: 这家厂自己加的那几项的口径变了（名字、选项、怎么认），读后记录要照新清单再读：`stale` 的两种原因
STALE_ITEMS = "items"
STALE_REV = "rev"
#: 清单里有这几项才把提示词里玻璃那一段交给模型（`config/prompt_inbox.md` 里 `GLASS_MARK` 之后那一段）
GLASS_KEYS = ("process", "film_type", "coating", "spacer", "gas", "laminated", "insulated", "temper")
GLASS_MARK = "<!-- glass -->"


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.1f} MB"


@dataclass
class FileFacts:
    items: list = field(default_factory=list)          # [{"key", "value", "quote"}]
    transcribed: bool = False                           # 正文是模型抄出来的
    dropped: list = field(default_factory=list)         # 被闸门丢掉的，每条一句
    note: str = ""
    ok: bool = False
    retry: bool = False                                 # 没成是一时的（连不上 / 停止）：不记失败，下一轮再读
    #: 存下来的「没读成」是定了的（重来多半一样）。0.13.1 起存失败时都打上（`read_order`）；读后记录里**没有这一格**的
    #: 失败是 0.13.0 以前存的——那时连不上模型、原件一时取不回也记成了没读成（公司共享，哪台机器都不再自动读），
    #: 所以老记录照新文件那样自动再读一次（`pending_files`），读成了就盖掉，还是读不成就记成定了的（2026-10-05）
    final: bool = False
    #: 一时没成、而且是**模型那头**一时用不上（限流 429、服务 5xx、连不上、欠费）——不是这一份原件取不回来。
    #: 下一份要问的是同一个模型，接着问只会一份一份地撞同一堵墙、每份都等一遍超时，`read_order` 见它就停下这一轮
    #: （2026-10-05 放行审：原先遇到 429 照样把这一单剩下的文件逐份发一次请求）。不存进读后记录。
    model_busy: bool = False
    #: 正文从哪来：空 = 原件里的字（或模型抄的，看 transcribed）；`ORIGIN_DRAWING` = 图纸（程序整理的清单与图上文字），
    #: 证据只算可推断（2026-10-11）。老记录没有这一格 = 空
    origin: str = ""
    #: 照哪一版读法读的（`READER_REV`）；老记录没有这一格 = 1
    rev: int = 0
    #: 读的时候清单上这家厂自己加的那几项是什么样（`custom_items.signature`）；空 = 没有自己加的项
    items_tag: str = ""
    #: 原文里「合计 | 9 | 81.9177 | …」「总计 2」这种片数（程序按行读的，`piece_totals`；一张表一个数，几张表几个数；
    #: 2026-10-19）：「尺寸」那一条读出的片数对不上它就是没收齐——模型漏了一行、程序的闸门丢了一行，逐片核对都看不见，
    #: 这一道看得见。老记录没有这一格 = 没查
    piece_totals: list = field(default_factory=list)
    #: 原文里说加工方式、用什么设备、先后顺序、特殊工艺的原句（逐字，过了 `gate_requirements`；2026-10-15）。
    #: 清单上那几项的值是归过一的（「是否异形：是」），「需水刀切割圆弧」「先钢化后镀膜」这种话只在原句里——
    #: 判工厂能不能做（`capability_ai`）要看它。老记录没有这一格 = 空
    requirements: list = field(default_factory=list)
    #: 原文里对质量、检验、包装提的要求原句（逐字，过了 `gate_quality`；2026-11-08）：尺寸 / 厚度偏差、外观缺陷、
    #: 强度与密封这类指标、检验与验收、包装与标签——收件箱拿它们比厂里的内控标准（`internal_std`）。老记录没有这一格 = 空
    quality: list = field(default_factory=list)

    def to_dict(self) -> dict:
        out = {"items": self.items, "transcribed": self.transcribed, "dropped": self.dropped,
               "note": self.note, "ok": self.ok}
        if self.requirements:
            out["requirements"] = list(self.requirements)
        if self.quality:
            out["quality"] = list(self.quality)
        if self.final:
            out["final"] = True
        if self.origin:
            out["origin"] = self.origin
        if self.rev:
            out["rev"] = int(self.rev)
        if self.items_tag:
            out["items_tag"] = self.items_tag
        if self.piece_totals:
            out["piece_totals"] = [int(x) for x in self.piece_totals]
        return out

    @classmethod
    def from_dict(cls, d: dict) -> "FileFacts":
        try:
            rev = int(d.get("rev") or 0)
        except (TypeError, ValueError):
            rev = 0
        return cls(items=list(d.get("items") or []), transcribed=bool(d.get("transcribed")),
                   dropped=list(d.get("dropped") or []), note=str(d.get("note") or ""),
                   ok=bool(d.get("ok")), final=bool(d.get("final")), origin=str(d.get("origin") or ""),
                   rev=rev, items_tag=str(d.get("items_tag") or ""),
                   piece_totals=[int(x) for x in d.get("piece_totals") or [] if str(x).strip().isdigit()],
                   requirements=[str(x) for x in d.get("requirements") or [] if isinstance(x, str) and x.strip()],
                   quality=[str(x) for x in d.get("quality") or [] if isinstance(x, str) and x.strip()])


@dataclass
class ReadReport:
    read: int = 0
    skipped_old: int = 0
    failed: list = field(default_factory=list)          # 每条一句
    stopped: bool = False
    stored_where: set = field(default_factory=set)
    left: int = 0                                       # 这一轮没轮到（份数上限 / 停了）的份数
    retry: bool = False                                 # 有一时没成的：下一轮该再来


# ---------------------------------------------------------------- 闸门

#: 乘号的几种写法：原文「6451×1782」、模型回「6451*1782」是同一句（2026-09-28 真模型试跑被误拦）
_TIMES = str.maketrans({"×": "*", "✕": "*", "╳": "*", "Ｘ": "*"})


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")).translate(_TIMES))


#: 这几项要的是**客户**的：模型交回来的值或片段里含本厂自己的东西，整条不要
_OWN_KEYS = ("invoice_info", "contact_phone", "delivery_address", "customer")
#: 本厂资料里拿来认「这是我方自己的」那几格（`bll/company`，按公司下发，不写死某一家）。**只认身份**：厂名、简称、税号、
#: 账号、电话（2026-12-02 用户报「审单详情出现多次提及了客户公司的信息以后没有采集到」：原先开户行名也在里面，按子串比，
#: 客户和本厂开在同一家支行，客户的开票信息就被当成本厂的整条丢了）；地址只在够长（一整条，不是一个县名）时才认
_OWN_FIELDS = ("name", "short_name", "tax_id", "address", "phone", "bank_account")
#: 本厂地址至少多长才拿来认「这是我方自己的」（短地址像「某某县」会把同县客户的送货地址也扔掉）
_OWN_ADDRESS_MIN = 10


def own_values() -> list[str]:
    """本厂自己的厂名、简称、税号、地址、电话、账号（读不出就是空表；太短的不要，免得误伤）。

    2026-09-28 真模型试跑：合同落款里我方的开户行与账号被模型报成「客户开票信息」——提示词第 6 条
    写着「落款里我方公司自己的……不算」，模型照样交。那一次是被数字闸门碰巧拦下的，这里拦得名正言顺。
    开户行名不在里面（同一家支行的客户多的是），账号在。
    """
    try:
        from bll import company

        prof = company.profile()
        values = [(k, company.value_of(k, prof)) for k in _OWN_FIELDS]
    except Exception:  # noqa: BLE001 - 本厂资料读不出只是少一道拦截
        return []
    out = []
    for key, value in values:
        bare = _bare(value)
        if len(bare) >= (_OWN_ADDRESS_MIN if key == "address" else 4):
            out.append(bare)
    return out


def _bare(text: str) -> str:
    """比「是不是本厂自己的」用：去空白与分隔符（账号有写成「5380 1201 …」「5380-1201-…」的）。"""
    return re.sub(r"[\s\-－—_/·.]", "", unicodedata.normalize("NFKC", str(text or "")))


#: 原文片段最多多长：提示词写的是 60 字，放宽一点；一整篇当片段，数字检查就形同虚设
_QUOTE_MAX = 80
#: 「产品明细」「尺寸」的片段可以比值本身多这么多字（2026-10-15 真模型：冠鲁回传合同扫描件上的三玻两腔夹胶配置一行就 70 多字，
#: 「8mm超白钢化+1.9PVB(透明)+8mm超白双银Low-E钢化+18Ar(结)+…【无飞边】」，按 80 字一刀切 8 种产品丢了 4 种）
_QUOTE_OVER_VALUE = 40


#: 客户公司那几项的片段也按值的长度放宽（2026-12-02：一整块开票资料「单位名称 + 税号 + 开户行 + 账号」常常 100 多字，按 80 字
#: 一刀切整条丢了——用户报的「客户公司的信息提了好几次也没采集到」就有这一种），但不超过这么长
_CUSTOMER_LONG_KEYS = ("invoice_info", "delivery_address", "contact_phone")
_CUSTOMER_QUOTE_MAX = 240


def _quote_cap(key: str, value: str, raw: dict | None = None) -> int:
    """片段的上限：一般 80 字；产品明细、尺寸按值本身的长度放宽（片段只许比值多 `_QUOTE_OVER_VALUE` 字，整篇照旧当不了片段）。
    「尺寸」那一行带着的产品名、编号、数量也算进去（2026-10-19 真模型跑 ALA 下单资料：产品名是跨 9 行的合并格，抄成字之后
    落在每张表第 1 行里，那一行的片段 100 多字，按 80 字一刀切每张表都丢第 1 行——13 行丢了 4 行，逐片核对根本看不见）。
    开票信息、送货地址、联系人电话同样按值放宽，最多 `_CUSTOMER_QUOTE_MAX` 字（2026-12-02）。"""
    from bll.inbox.products import PRODUCT_KEYS, SIZES_KEY

    if key in _CUSTOMER_LONG_KEYS:
        return min(_CUSTOMER_QUOTE_MAX, max(_QUOTE_MAX, len(_squash(value)) + _QUOTE_OVER_VALUE))
    if key in PRODUCT_KEYS:
        extra = 0
        if key == SIZES_KEY and isinstance(raw, dict):
            extra = sum(len(_squash(str(raw.get(k) or ""))) for k in ("name", "no", "qty"))
        return max(_QUOTE_MAX, len(_squash(value)) + extra + _QUOTE_OVER_VALUE)
    return _QUOTE_MAX
#: 「是否…」这类项上，「无 / 没有 / 否」是真回答（否），不是占位话
_NO_WORDS = {"无", "没有", "否", "不", "不需要", "不用"}
_TOKEN_RE = re.compile(r"[一-鿿]+|[A-Za-z0-9]+(?:[.\-][A-Za-z0-9]+)*")


def _in_ignoring_marks(key: str, squashed_quote: str, src: str) -> bool:
    """开票信息、送货地址、联系人电话的片段常跨几格（截图抄成「| 开户行 | 某某银行 |」的表）：模型抄的时候把竖线、冒号丢了，
    两边去掉标点再比（字还是一个挨一个连着的，2026-12-03）。别的项照旧逐字比。"""
    if key not in _CUSTOMER_LONG_KEYS:
        return False
    q = re.sub(r"[^\w]", "", squashed_quote)
    return len(q) >= 6 and q in re.sub(r"[^\w]", "", src)


def _value_in_quote(value: str, quote: str) -> bool:
    """值里的每个词都在片段里（「赵六 13800000000」对「联系人：赵六 电话：13800000000」算在）。

    2026-12-02：词按值原来的空格、标点分开再比（原先先把空格去掉再切词，「某某公司 张总」成了一整串「某某公司张总」，
    片段里两样分在两格就判成不在）；比的时候片段与词都去掉标点（「开户行中国某某银行」对「开户行：中国某某银行」算在）。"""
    q = re.sub(r"[^\w]", "", _squash(quote))
    text = unicodedata.normalize("NFKC", str(value or "")).translate(_TIMES)
    tokens = [re.sub(r"[^\w]", "", t) for t in _TOKEN_RE.findall(text)]
    tokens = [t for t in tokens if t]
    return bool(tokens) and all(t in q for t in tokens)


def _num_in_quote(n: str, squashed_quote: str, quote: str) -> bool:
    """数字在片段里：按边界逐字出现（日期「2026.09.16」里的 16 算，「2016年」里的 16 不算），或 num_in_text。"""
    from bll.formats.ai_convert import num_in_text

    return bool(re.search(rf"(?<![0-9]){re.escape(n)}(?![0-9])", squashed_quote)) or num_in_text(n, quote)


def gate(raw_items, source_text: str, specs: list, *, own=(), negations: dict | None = None
         ) -> tuple[list[dict], list[str]]:
    """模型交回来的逐条过闸门。返回 (留下的, 丢掉的原因)。`own` = `own_values()`（测试可直接给）。

    2026-09-28 复核补的四道（原先只查了「片段在不在原文里」和「数字在不在片段里」）：
    - 文字项的**值要落在片段里**：编一个「青岛某某建材有限公司」配一句「需方」，原先照收；
    - 片段不许太长（`_QUOTE_MAX`）；
    - 本厂自己的只看**值**（片段是「供方：本厂　需方：客户」这种并排的行时，看片段会把真客户扔掉）；
    - 「是否」类的项上「无 / 没有 / 否」是真回答，收成那一项的否定选项，不当占位话丢。
    """
    from bll.formats.ai_convert import is_placeholder
    from bll.inbox.evidence import norm_date

    labels = {s.key: s.label for s in specs}
    kinds = {s.key: s.kind for s in specs}
    negations = negations or {}
    src = _squash(source_text)
    own = [o for o in own if o]
    kept: list[dict] = []
    dropped: list[str] = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or "").strip()
        value = str(raw.get("value") if raw.get("value") is not None else "").strip()
        quote = str(raw.get("quote") if raw.get("quote") is not None else "").strip()
        name = labels.get(key, key or "（没写是哪一项）")
        if key not in labels:
            dropped.append(f"「{name}」不是清单上的项")
            continue
        if value in _NO_WORDS and key in negations:
            value = str(negations[key])
        if not value or is_placeholder(value):
            continue                                    # 占位话：等于没写，不算丢
        squashed_quote = _squash(quote)
        if not quote or (squashed_quote not in src and not _in_ignoring_marks(key, squashed_quote, src)):
            dropped.append(f"{name}「{value}」：给的原文片段在文件里找不到")
            continue
        cap = _quote_cap(key, value, raw)
        if len(squashed_quote) > cap:
            dropped.append(f"{name}「{value}」：给的原文片段太长（超过 {cap} 字）")
            continue
        if key in _OWN_KEYS and any(o in _bare(value) for o in own):
            dropped.append(f"{name}「{value}」：是本厂自己的，不是客户的")
            continue
        if kinds.get(key) != "choice":
            same_day = key == "order_date" and norm_date(value) and norm_date(value) == norm_date(quote)
            if not same_day and not _value_in_quote(value, quote):
                rebuilt = _invoice_from_quote(quote) if key == "invoice_info" else ""
                if not rebuilt:
                    dropped.append(f"{name}「{value}」：值不在给的原文片段里")
                    continue
                value = rebuilt            # 照片段原文重拼（模型在值里写了原文没有的标签，2026-12-03）
        bad = [n for n in _NUM_RE.findall(value) if not _num_in_quote(n, squashed_quote, quote)]
        if bad:
            dropped.append(f"{name}「{value}」：数字 {'、'.join(bad)} 不在原文片段里")
            continue
        extra, why = _size_extras(raw, key, squashed_quote, quote, is_placeholder, source_text)
        if why:
            dropped.append(f"{name}「{value}」：{why}")
            continue
        kept.append({"key": key, "value": value, "quote": quote[:120], **extra})
    return kept, dropped


#: 程序认出的开票资料那一段最多存多长（一整块开票资料常常七八行）
_PROGRAM_QUOTE_MAX = 400


def program_invoice(text: str, specs: list, own, kept: list) -> None:
    """开票资料由程序照标签认（2026-12-03，`bll/inbox/invoice.py`，就地改 `kept`）。

    用户 2026-12-03「经常性读不出公司的账户信息」：真模型读开票资料截图，一张一项都不交（没写「需方」），另一张交了整块、
    片段只抄一行被闸门丢掉。认出了就交一条「客户开票信息」（值由程序照原文拼，片段是原文那几行），模型交的同一家那几条
    （税号、账号对得上，或者比不出）不要；开票资料上写着单位名称、模型又没交客户名称的，补一条客户名称（清单上
    「客户名称」的认法本来就写着开票资料上的单位名称）。本厂自己的那一家不认（`own`）。扫描件 / 图片抄出来的字照旧只算可推断
    （`model_evidence` 按这份文件抄没抄过定，不看是谁读的）。"""
    from bll.inbox import invoice

    keys = {getattr(s, "key", "") for s in specs}
    if "invoice_info" not in keys:
        return
    try:
        found = invoice.find(text, own=own)
    except Exception:  # noqa: BLE001 - 认不出就照模型那一份
        _log.exception("程序认开票资料出错")
        return
    if found is None:
        return
    value = found.value
    kept[:] = [it for it in kept
               if not (it.get("key") == "invoice_info" and invoice.same(str(it.get("value") or ""), value) is not False)]
    kept.append({"key": "invoice_info", "value": value, "quote": found.quote[:_PROGRAM_QUOTE_MAX], "program": True})
    name = str(found.fields.get("name") or "")
    if name and found.name_quote and "customer" in keys and not any(it.get("key") == "customer" for it in kept):
        kept.append({"key": "customer", "value": name, "quote": found.name_quote, "program": True})


def _invoice_from_quote(quote: str) -> str:
    """模型交的开票信息值里夹着它自己写的标签（「税号」对原文「纳税人识别号」）、对不上片段时：照片段原文由程序重拼。
    片段里认不出税号或账号回空串（照旧丢）。"""
    from bll.inbox import invoice

    try:
        fields = invoice.parse(quote)
    except Exception:  # noqa: BLE001
        return ""
    return invoice.compose(fields) if (fields.get("tax_no") or fields.get("bank_account")) else ""


#: 加工要求原句：一句最长多少字（提示词说 60）、一段最多收几句、一份文件最多存几句
REQ_QUOTE_MAX = 80
REQ_PER_CHUNK = 10
REQ_PER_FILE = 20


def gate_requirements(raw, source_text: str, *, word: str = "加工要求原句", cap: int = REQ_QUOTE_MAX,
                      per_chunk: int = REQ_PER_CHUNK) -> tuple[list[str], list[str]]:
    """模型交回来的加工要求原句（`requirements`）过闸门：要**逐字**在交给它的那一段原文里、不超过 `REQ_QUOTE_MAX` 字，
    占位话不要，同一句只收一次，一段最多 `REQ_PER_CHUNK` 句。返回 (留下的, 丢掉的原因)。不是列表就当没交。
    质量要求原句（`quality`）走同一道，字数与句数另给（`gate_quality`）。"""
    from bll.formats.ai_convert import is_placeholder

    src = _squash(source_text)
    kept: list[str] = []
    seen: set = set()
    dropped: list[str] = []
    for raw_line in raw if isinstance(raw, list) else []:
        line = str(raw_line if isinstance(raw_line, str) else "").strip()
        if not line or is_placeholder(line):
            continue
        sq = _squash(line)
        if sq in seen:
            continue
        if sq not in src:
            dropped.append(f"{word}「{line[:40]}」在文件里找不到")
            continue
        if len(sq) > cap:
            dropped.append(f"{word}「{line[:40]}…」太长（超过 {cap} 字）")
            continue
        seen.add(sq)
        kept.append(line)
        if len(kept) >= per_chunk:
            break
    return kept, dropped


#: 质量要求原句（2026-11-08，`quality`）：一句最长多少字（提示词说 80，带着几档偏差的一句常比加工方式那一句长）、
#: 一段最多收几句、一份文件最多存几句
QUALITY_QUOTE_MAX = 100
QUALITY_PER_CHUNK = 15
QUALITY_PER_FILE = 30


def gate_quality(raw, source_text: str) -> tuple[list[str], list[str]]:
    """质量、检验、包装要求原句（`quality`）过闸门：同 `gate_requirements`（逐字在这一段原文里、占位话不要、同一句只收一次）。"""
    return gate_requirements(raw, source_text, word="质量要求原句", cap=QUALITY_QUOTE_MAX, per_chunk=QUALITY_PER_CHUNK)


def requirement_lines(rows) -> list[str]:
    """这一单读后记录里的加工要求原句（`fact_rows` 的结果），按文件顺序、去重。给 `capability_ai` 交给模型。"""
    out: list[str] = []
    seen: set = set()
    for _f, facts, _name, _old in rows or []:
        for line in getattr(facts, "requirements", None) or []:
            sq = _squash(line)
            if sq and sq not in seen:
                seen.add(sq)
                out.append(str(line))
    return out


#: 「尺寸」那一条能多带的三格（2026-10-14 产品明细全部读出来）：格名 → 说的时候叫什么
_SIZE_EXTRAS = (("qty", "数量"), ("no", "编号"), ("name", "产品"))
#: 编号写在上一行时往前看多少字（去空白之后）；像编号的字：字母开头、带短横 / 点的（B-XY-02、FX-39A、Z1-FF-OC-GL01-048）
#: 或字母接数字的（C001）
_NO_WINDOW = 120
_CODE_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[-.][A-Za-z0-9]+)+|[A-Za-z]+\d+[A-Za-z0-9]*")


def _no_near_before(no: str, quote: str, source_text: str) -> bool:
    """编号不在这一行、而在它前面 `_NO_WINDOW` 字之内，且这一行里**没有别的像编号的字**（2026-10-19 真模型跑 miumiu
    图纸文字查出：「FX-40:439*3334*15mm=2件」下一行「926*3332*15mm=2件」是同一个编号的第二种尺寸，原先整行丢掉）。
    这一行里另有像编号的字（「2|B-XY-02|…」里的 B-XY-02）而模型说的编号不是它，多半是把上一行的编号安到了这一行，照旧拒。"""
    want = _squash(no)
    if not want:
        return False
    others = [t for t in _CODE_RE.findall(_squash(quote)) if t.casefold() != want.casefold()]
    if others:
        return False
    src, q = _squash(source_text), _squash(quote)
    i = src.find(q) if q else -1
    return i >= 0 and want in src[max(0, i - _NO_WINDOW):i]


def _size_extras(raw: dict, key: str, squashed_quote: str, quote: str, is_placeholder,
                 source_text: str = "") -> tuple[dict, str]:
    """「尺寸」那一条带的数量 / 编号 / 产品：数量里的数、编号的每个词要在这一行的片段里；**产品要在交给模型的原文里**
    （不必在这一行）。有一格对不上整条不要（同「值里的数不在片段里」那一道：一行尺寸配错了数量，比少一行糟）。别的项不带这几格。

    产品为什么放宽到整段原文（2026-10-15 真模型跑出来的）：下单资料、聊天记录常写成「1、6钢化+12Ar+6Low-E钢化中空，
    C1 1500×2100 4片，C2 1200×1800 6片」，产品名在分组那一行上、尺寸行里没有；qwen 照样把分组的产品名填进每一行的 name，
    要求它逐字在那一行里，五行尺寸一行不剩、「尺寸」整项成了没收到（重要的，卡片还标红）。产品名是原文里真写着的字，
    挂到哪一行是模型的判断——页签上那一格本来就要人对着原件看。"""
    from bll.inbox.products import SIZES_KEY

    if key != SIZES_KEY:
        return {}, ""
    out: dict = {}
    for field_name, zh in _SIZE_EXTRAS:
        val = str(raw.get(field_name) if raw.get(field_name) is not None else "").strip()
        if not val or is_placeholder(val):
            continue
        if field_name == "qty":
            nums = _NUM_RE.findall(val)
            if not nums or any(not _num_in_quote(n, squashed_quote, quote) for n in nums):
                return {}, f"{zh}「{val}」不在原文片段里"
        elif field_name == "name":
            if not _value_in_quote(val, source_text or quote):
                return {}, f"{zh}「{val}」原文里没有"
        elif not _value_in_quote(val, quote) and not _no_near_before(val, quote, source_text):
            return {}, f"{zh}「{val}」不在原文片段里"
        out[field_name] = val
    return out, ""


# ---------------------------------------------------------------- 哪些文件要读

def _parsed_kind(f: dict) -> str:
    import json

    try:
        got = json.loads(f.get("parsed_json") or "{}")
    except (TypeError, ValueError):
        return ""
    return str(got.get("kind") or "") if isinstance(got, dict) else ""


def _recent(f: dict, days: int, now: _dt.datetime) -> bool:
    raw = str(f.get("created_at") or "")[:19]
    try:
        at = _dt.datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return True                                     # 读不出登记时间：当新的（宁可多读一份）
    return (now - at).days < max(0, int(days))


def known_facts(conn: sqlite3.Connection, data: evidence.OrderData, settings: dict, *,
                fresh: bool = False, extra: dict | None = None) -> dict:
    """这一单（图纸以外）每份文件的读后记录，一条 `IN` 查询取齐（`facts_store.get_many`）：{指纹: 记录}。

    2026-10-04 卡顿与瘦身：原先 `model_evidence` 与 `pending_files` 各逐份 `facts_store.get`，一次 evaluate
    两倍文件数那么多趟库。现在**一次 evaluate 取一次**（`fresh=True`，`service.evaluate` 调），放在
    `data.facts` 里给这两处和后台那一单接着用；读后又存了新的（`read_order`）就作废，下一次 evaluate 重取。
    表不在 / 没权限的探测、本机那份的退路都在 `get_many` 里，口径同 `get`。
    `extra`：同一趟顺手取的别的记录（`facts_store.get_many`；evaluate 拿它取这一单存着的工厂能力判断）。"""
    ver = int(settings.get("spec_version") or 1)
    if not fresh and ver in data.facts:
        return data.facts[ver]
    got = facts_store.get_many(conn, [fact_key(f) for f in data.files if not skipped(f, settings)], ver,
                               extra=extra)
    data.facts = {ver: got}
    return got


def _fact_of(known: dict, f: dict, settings: dict | None = None):
    """这份文件的读后记录；开关开着时，2026-10-11 之前存的「矢量图纸 PDF 不交给 AI 读」那种记录当没读过（再读一次）。"""
    got = known.get(str(fact_key(f) or "").strip())
    if (got is not None and not got.get("ok") and str(got.get("note") or "") == NOT_READ_DRAWING_PDF
            and read_drawings_on(settings)):
        return None
    return got


def read_drawings_on(settings: dict | None) -> bool:
    """读不读图纸（`ai.read_drawings`，缺省 `READ_DRAWINGS`）。"""
    ai = (settings or {}).get("ai") or {}
    val = ai.get("read_drawings", READ_DRAWINGS)
    if isinstance(val, str):
        return val.strip().lower() not in ("false", "0", "no", "off", "否")
    return bool(val)


def skipped(f: dict, settings: dict | None) -> bool:
    """这份文件收件箱压根不读（开关关着时的 DWG / DXF）。开着时一份都不跳过。"""
    return not read_drawings_on(settings) and is_drawing(f)


def auto_orient_on(settings: dict | None) -> bool:
    """读之前摆不摆正（`ai.auto_orient`，缺省 `AUTO_ORIENT`）。"""
    val = ((settings or {}).get("ai") or {}).get("auto_orient", AUTO_ORIENT)
    if isinstance(val, str):
        return val.strip().lower() not in ("false", "0", "no", "off", "否")
    return bool(val)


def _orientable(f: dict) -> bool:
    name = str(f.get("src_path") or f.get("name") or "").split("?", 1)[0].lower()
    return name.endswith(_ORIENTABLE)


def _is_parsed(data: evidence.OrderData, f: dict) -> bool:
    """解析器已经结构化过的文件（交给模型的是库里那几段正文，不碰原件，摆不摆正都一样）。"""
    return _parsed_kind(f) in _PARSED_KINDS or any(
        f.get("id") in (r.get("file_id") for r in rows) for rows in (data.contracts, data.lists, data.sheets))


def stale(got: dict | None, f: dict, settings: dict | None, *, parsed: bool = False) -> str:
    """这份读后记录是不是照旧的读法 / 旧的清单读的：「」/ `STALE_ITEMS`（这家厂自己加的项变了）/ `STALE_REV`
    （读法改了：2026-10-14 起先摆正、没有文字层的矢量图纸 PDF 交给视觉模型）。旧的照用到再读成为止
    （`model_evidence`：清单变了的那份不用它里面自己加的项），只在近 `auto_read_days` 天登记的文件上自动再读。"""
    if not got:
        return ""
    from bll.inbox import custom_items

    try:
        rev = int(got.get("rev") or 1)
    except (TypeError, ValueError):
        rev = 1
    if got.get("ok"):
        sig = custom_items.signature(settings)
        if sig and str(got.get("items_tag") or "") != sig:
            return STALE_ITEMS
        if rev < _REV_ORIENT and not parsed and (got.get("transcribed") or _orientable(f)):
            return STALE_REV
        if rev < _REV_PRODUCTS and not parsed and (str(got.get("origin") or "") == ORIGIN_DRAWING
                                                    or _has_product_items(got)):
            return STALE_REV                # 原先模型只交了第一种产品 / 第一行尺寸；图纸的清单原先由模型逐行抄
        if rev < _REV_CHECKLIST:
            return STALE_REV                # 2026-10-21 清单新问了几项（交货日期、原片要求、彩釉……），老记录里没有
        if rev < _REV_DRAWINGS and not parsed and str(got.get("origin") or "") == ORIGIN_DRAWING:
            return STALE_REV                # 2026-10-28 图纸上的尺寸、形状、孔与门夹原先没读全
        if rev < _REV_READ_GAPS and not parsed and _read_gap_file(f):
            return STALE_REV                # 2026-11-08 PDF 有几种页、Word 里贴的图原先没读进来
        if rev < _REV_QUALITY:
            return STALE_REV                # 2026-11-08 质量、检验、包装要求原句（`quality`）原先没抄，比内控标准要它
        if rev < _REV_SHAPES and not parsed and str(got.get("origin") or "") == ORIGIN_DRAWING:
            return STALE_REV                # 2026-11-16 图纸上的圆形 / 不写编号的片、弯玻璃的宽、假编号「R1143」读法改了
        if rev < _REV_SIDES and not parsed and str(got.get("origin") or "") == ORIGIN_DRAWING:
            return STALE_REV                # 2026-11-24 异形片的宽1、宽2…、高1、高2…原先没有
        if rev < _REV_FORMATS and not parsed and _sheet_file(f) and _dropped_products(got):
            return STALE_REV                # 2026-11-29 认得上单据格式的表格逐片由程序读：当初丢过尺寸 / 产品明细的 Excel 再读
        if rev < _REV_CUSTOMER and (parsed or _dropped_customer(got)):
            return STALE_REV                # 2026-12-02 解析过的文件抬头落款原先不交给模型；开票资料、同支行的客户原先被丢
        if rev < _REV_INVOICE and str(got.get("origin") or "") != ORIGIN_DRAWING and (
                _dropped_customer(got) or not _has_customer_items(got)):
            return STALE_REV                # 2026-12-03 开票资料改由程序认：没读出客户那几项的再读一遍
        return ""
    if rev < _REV_ARCHIVES and "压缩包" in str(got.get("note") or ""):
        return STALE_REV                    # 2026-11-18 压缩包原先读不了（「这是一个压缩包，不是单独的文件」），现在拆开读
    if (rev < _REV_ORIENT and str(got.get("note") or "") == NOT_READ_DRAWING_NO_TEXT
            and read_drawings_on(settings)):
        return STALE_REV                    # 原先没有文字层的矢量图纸 PDF 不交给视觉模型认，现在认
    if rev < _REV_READ_GAPS and (_read_gap_file(f) or _orientable(f)):
        if not read_drawings_on(settings) and str(got.get("note") or "") in (NOT_READ_DRAWING_NO_TEXT,
                                                                             NOT_READ_DRAWING_PDF):
            return ""                       # 图纸开关关着：当初是按图纸没读的，照旧不读（同上面那一条）
        return STALE_REV                    # 2026-11-08 读失败过的 Word / PDF / 图片：读法补过漏、还有文档解析服务兜底
    return ""


def _dropped_customer(got: dict | None) -> bool:
    """这份读后记录里丢过客户公司那几项（客户名称、联系人电话、开票信息、送货地址、业务员）。"""
    return any(str(d).startswith(_DROPPED_CUSTOMER_HEADS) for d in (got or {}).get("dropped") or [])


def _has_customer_items(got: dict | None) -> bool:
    """这份读后记录里有没有客户名称 / 客户开票信息（13 那一版只重读一条都没有的）。"""
    return any(isinstance(it, dict) and it.get("key") in ("customer", "invoice_info") for it in (got or {}).get("items") or [])


def _read_gap_file(f: dict) -> bool:
    """6 那一版重读的文件（PDF、Word，看名字的后缀）。"""
    name = str(f.get("src_path") or f.get("name") or "").split("?", 1)[0].lower()
    return name.endswith(_READ_GAP_SUFFIXES)


def _sheet_file(f: dict) -> bool:
    name = str(f.get("src_path") or f.get("name") or "").split("?", 1)[0].lower()
    return name.endswith(_SHEET_SUFFIXES)


def _dropped_products(got: dict) -> bool:
    """这份读后记录里闸门丢过「尺寸」「产品明细」那几条（`gate` 丢的每一条开头写着是哪一项）。"""
    return any(isinstance(d, str) and d.startswith(_DROPPED_PRODUCT_HEADS) for d in (got.get("dropped") or []))


def _has_product_items(got: dict) -> bool:
    from bll.inbox.products import PRODUCT_KEYS

    return any(isinstance(it, dict) and it.get("key") in PRODUCT_KEYS for it in (got.get("items") or []))


def pending_files(conn: sqlite3.Connection, data: evidence.OrderData, settings: dict, *,
                  include_old: bool = False, now: _dt.datetime | None = None) -> tuple[list[dict], int]:
    """这一单还没读过的文件。返回 (要读的, 因为太老而没自动读的份数)。

    读过的包括**读失败的**（失败也记一笔，`ok=False`）：失败的不在每次刷新时自动重读——截断、格式不对这种
    重读多半还是一样，每次都读就是每次都花钱；要再试由人点「让 AI 读一遍」（`include_old=True`）。
    **例外是老记录**（没有 `final` 那一格，0.13.0 以前存的）：那时一时没读成的也记成了没读成，照新文件那样
    自动再读一次（同样只读近 `auto_read_days` 天登记的），读完就有定论（2026-10-05，用户选「全查并补漏」那一轮）。
    读后记录用 `known_facts`（这一次 evaluate 已经取过就不再查库）。"""
    from bll import clock

    now = now or clock.now().replace(tzinfo=None)
    days = int((settings.get("ai") or {}).get("auto_read_days") or 14)
    known = known_facts(conn, data, settings)
    todo: list[dict] = []
    old = 0
    for f in data.files:
        if skipped(f, settings):
            continue
        got = _fact_of(known, f, settings)
        # 照旧读法 / 旧清单读的（`stale`）：近几天登记的再读一遍，老的照用旧记录（人点「让 AI 读一遍」才重读）
        again = bool(stale(got, f, settings, parsed=_is_parsed(data, f)))
        if got is not None and not again and (got.get("ok") or (got.get("final") and not include_old)):
            continue
        # 读失败过、读法又改过的（2026-11-08，`stale` 末两条）不论多老都再读：它们从没读出过内容，只有十几份，
        # 「太老不自动读」那道闸是为了不在第一次开资源页时把几百份读成过的历史文件全读一遍
        failed_again = again and got is not None and not got.get("ok")
        if not include_old and not failed_again and not _recent(f, days, now):
            if got is None:            # 老的「没读成」不算进「太老没自动读」：它读过，照「没读成」那一句说
                old += 1
            continue
        todo.append(f)
    return todo, old


def fact_key(f: dict) -> str:
    """一份文件读后记录的键：内容指纹；没有指纹的行（有的插件行、取件网址行）用 `id-<文件 id>`。

    2026-09-28 复核：空指纹时原先存不下也取不到，于是每轮都重新读一遍、读完照样扔掉，还算成「读了 1 份」。"""
    sha = str(f.get("sha256") or "").strip()
    return sha if sha else f"id-{f.get('id')}"


def is_drawing(f: dict) -> bool:
    """这份是 CAD 图纸文件：文件类型是 DWG / DXF，或名字 / 网址以 .dwg / .dxf 结尾
    （若依同步来的图纸是取件网址行，`kind="url"`，只看类型会漏）。**单据类型标成「图纸」的照片不算**（2026-10-11）：
    它走图片那条路（视觉模型抄字），原先按单据类型一刀切、把标成图纸的照片也跳过了。
    开关关着时这几份不读（`skipped`）；开着时它们走 `_source` 里图纸那条读法。"""
    if str(f.get("kind") or "").lower() in _SKIP_KINDS:
        return True
    name = str(f.get("src_path") or "").split("?", 1)[0].lower()
    return name.endswith(tuple(f".{k}" for k in _SKIP_KINDS))


# ---------------------------------------------------------------- 读一份

def _structured_text(data: evidence.OrderData, f: dict) -> str:
    """已解析文件交给模型的那几段正文（表体不重发）。"""
    fid = f.get("id")
    parts: list[str] = []
    for c in data.contracts:
        if c.get("file_id") == fid and str(c.get("requirements_text") or "").strip():
            parts.append(f"加工要求：\n{c['requirements_text']}")
    for m in data.lists:
        if m.get("file_id") == fid:
            notes = evidence.note_lines(m.get("notes_json"))     # {工作表名: [备注…]}，两种形状都认
            if notes:
                parts.append("表尾备注：\n" + "\n".join(notes))
    for s in data.sheets:
        if s.get("file_id") == fid and str(s.get("remark_raw") or "").strip():
            parts.append(f"任务单备注：\n{s['remark_raw']}")
    return "\n\n".join(parts)


def _head_and_tail(conn: sqlite3.Connection, f: dict, *, should_stop=None) -> str:
    """解析过的合同 / 料单 / 任务单原件的抬头与落款（2026-12-02 用户：「审单详情出现多次提及了客户公司的信息以后没有采集到」）。

    解析器只把表体与加工要求、备注存进库，需方地址、联系人电话、开户行、税号这些写在抬头与落款里的东西库里一格都没有，
    原先交给模型的又只有库里那几段——客户公司的信息再写几遍也读不到。这里取回原件、零模型抽出正文（`content.read_content`），
    前 `_HEAD_LINES` 行与后 `_TAIL_LINES` 行里去掉逐片明细（一行里有宽高两个数）那几行，最多 `_HEAD_TAIL_CHARS` 字。
    取不回、读不出就不给（只是少一段，库里那几段照旧交）。"""
    try:
        from bll.formats import content
        from bll.store import blobs

        path, _said = blobs.materialize(conn, {"id": f.get("id")})
        if not path:
            return ""
        got = content.read_content(path, automatic=True, should_stop=should_stop)
    except Exception:  # noqa: BLE001 - 抬头落款读不出只是少一段
        return ""
    lines = [ln.strip() for ln in str(getattr(got, "text", "") or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    picked = lines[:_HEAD_LINES] + (lines[-_TAIL_LINES:] if len(lines) > _HEAD_LINES else [])
    seen: list[str] = []
    for line in picked:
        if _piece_row(line) or line in seen:
            continue
        seen.append(line)
    return "\n".join(seen)[:_HEAD_TAIL_CHARS]


def _piece_row(line: str) -> bool:
    """这一行是逐片明细（抬头落款里不要）：写着「宽×高」，或是表格的一行、三格以上是数。账号「6222 0211 …」不算。"""
    if _PIECE_SIZE_RE.search(line):
        return True
    cells = re.split(r"\s*[|\t]\s*", line)
    return len(cells) >= 3 and sum(1 for c in cells if _CELL_NUM_RE.match(c)) >= 3


def _parsed_with_body(data: evidence.OrderData, f: dict) -> bool:
    """这份文件解析出了表体没有（料单 / 任务单有行、合同有价表）。

    **解析过 ≠ 解析出了东西**（2026-09-28 真模型试跑踩到）：青岛沐鑫那份扫描下单资料被导入器当成
    任务单，存成一张 0 行明细的空壳任务单（CLAUDE.md 记过的老问题）。只看「解析过」就只发库里的正文——
    而正文是空的——于是模型一次都没调，这份还被记成「读过了」，以后再也不会读。
    """
    import json

    fid = f.get("id")
    list_ids = {m.get("id") for m in data.lists if m.get("file_id") == fid}
    if any(ln.get("material_list_id") in list_ids for ln in data.lines):
        return True
    sheet_ids = {s.get("id") for s in data.sheets if s.get("file_id") == fid}
    if any(t.get("task_sheet_id") in sheet_ids for t in data.task_lines):
        return True
    for c in data.contracts:
        if c.get("file_id") == fid:
            try:
                if json.loads(c.get("price_rows_json") or "[]"):
                    return True
            except ValueError:
                pass
    return False


def max_file_bytes(settings: dict | None) -> int:
    """一份文件最大多大还交给 AI 读（`config/inbox.yaml` 的 `ai.max_file_mb`，缺省 `MAX_FILE_MB`；0 = 不设）。"""
    try:
        mb = float(((settings or {}).get("ai") or {}).get("max_file_mb", MAX_FILE_MB))
    except (TypeError, ValueError):
        mb = float(MAX_FILE_MB)
    return int(mb * 1024 * 1024) if mb > 0 else 0


def source_text(conn: sqlite3.Connection, data: evidence.OrderData, f: dict, *,
                should_stop=None, settings: dict | None = None) -> tuple[str, bool, str]:
    """一份文件交给模型的正文。返回 (正文, 是不是模型抄的, 没读成时的说明)。

    取回原件之后先挡两种（2026-10-04 卡顿与瘦身，见 `NOT_READ_*`）：**矢量图纸 PDF**（图纸不读，同 DWG / DXF；
    原先整份 PDF 直发给模型，实见 21 MB）与**超过 `ai.max_file_mb` 的文件**。都记成「没读成」（`ok=False`）、
    带一句说明（存进读后记录）：之后不在每次刷新时自动重试。
    要知道「没读成是不是一时的」用 `_source`（`read_one` 用它）。"""
    text, transcribed, why, _transient, _origin = _source(conn, data, f, should_stop=should_stop,
                                                           settings=settings)
    return text, transcribed, why


def _vision_ready() -> bool:
    """这一刻视觉模型用不用得上（问方向要花一次视觉调用；演示模式、没配模型就不问）。"""
    try:
        from bll.ai import availability

        return bool(availability.llm_available()[0])
    except Exception:  # noqa: BLE001
        return False


def _scan_pages_cap(settings: dict | None) -> int:
    return _int(((settings or {}).get("ai") or {}).get("orient_scan_pages"), ORIENT_SCAN_PAGES, low=0)


def _source(conn: sqlite3.Connection, data: evidence.OrderData, f: dict, *,
            should_stop=None, settings: dict | None = None) -> tuple[str, bool, str, bool, str]:
    """同 `source_text`，多交两格：「没读成是不是一时的」、「正文从哪来」（空 / `ORIGIN_DRAWING`）。
    读成了也要说在明处的那句（自动摆正了哪几页）要 `_source_full` 的第六格。"""
    return _source_full(conn, data, f, should_stop=should_stop, settings=settings)[:5]


def _source_full(conn: sqlite3.Connection, data: evidence.OrderData, f: dict, *,
                 should_stop=None, settings: dict | None = None) -> tuple[str, bool, str, bool, str, str]:
    """同 `_source`，多交第六格：读成了也要说在明处的那句（自动摆正了哪几页，2026-10-14），`read_one` 记进读后记录。

    摆正（2026-10-14 用户「确实现在的 ai 收件箱能不能读图纸和没有正确转向的 pdf，不能读就改成能读」，
    `bll/formats/auto_orient`）：PDF 读之前逐页摆正（有文字层的按字的方向判、扫描页问视觉模型）、图片问视觉模型；
    开关 `ai.auto_orient`。按了停止算一时没成。
    没有文字层的矢量图纸 PDF（2026-10-14 起）：同扫描件交给模型认（整份直发或渲染成图），只算可推断、来自图纸。

    图纸（2026-10-11）：DWG / DXF 与矢量图纸 PDF 走 `read_content(automatic=True)`，正文是程序整理的清单 + 图上文字；
    图纸读不出（转不出、超上限、没有文字层）记成没读成，**不渲染成图交给视觉模型**；DWG 转不出而本机没有 CAD 通道
    算一时没成（别的机器有通道）。开关关着时 DWG / DXF 不会走到这里（`skipped`），矢量图纸 PDF 照旧记成不读。

    一时的两种（2026-10-04 复核，用户拍板「全查并补漏」那一轮查出来的）：**原件这一刻取不回来**（网断了、
    这台没配云存储、文件只在别的机器上），以及**抄扫描件 / 图片时连不上模型、按了停止**。读后记录是**公司共享**的，
    这两种原先都记成「没读成」存进去——之后哪台机器都不再自动读它（别的机器明明取得回来、连得上），
    要人点「让 AI 读一遍」才再试。现在交给 `read_one` 当一时没成处理：不存，下一轮再读。"""
    if _is_parsed(data, f):
        text = _structured_text(data, f)
        if text.strip() or _parsed_with_body(data, f):
            head = _head_and_tail(conn, f, should_stop=should_stop)
            if head:
                text = (text + "\n\n" if text.strip() else "") + "单据抬头与落款：\n" + head
            return text, False, "", False, "", ""
        # 解析出的是空壳：照没解析过的读原件（见 _parsed_with_body）
    from bll.formats import ai_convert, auto_orient, content
    from bll.store import blobs

    path, said = blobs.materialize(conn, {"id": f.get("id")})
    if not path:
        return "", False, said or "文件取不回来", True, "", ""
    cap = max_file_bytes(settings)
    try:
        size = Path(str(path)).stat().st_size
    except OSError:
        size = 0
    if cap and size > cap:
        return "", False, NOT_READ_TOO_BIG.format(size=_mb(size), cap=_mb(cap)), False, "", ""
    from dataclasses import replace as _replace

    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    kind = sniff(path)
    legacy = legacy_kind(kind, path)
    vector_pdf = legacy == "pdf_vector"
    if vector_pdf and not read_drawings_on(settings):
        # 首页写着任务单 / 合同抬头的画线单据 `legacy_kind` 已经改判成 pdf_text，照常读
        return "", False, NOT_READ_DRAWING_PDF, False, "", ""
    known = kind
    if kind.kind == "pdf_vector" and legacy == "pdf_text":
        # 画满表格线的单据（首页写着任务单 / 合同抬头，`legacy_kind` 改判过的）照文字版读：原先仍按矢量图纸读，
        # 表不划、朝向不判，还挂一句「被判成矢量图纸」（2026-10-14 查实）
        known = _replace(kind, kind="pdf_text")
    told: list = []
    orient = auto_orient_on(settings)
    vision = orient and _vision_ready()
    if orient and str(kind.kind or "").startswith("pdf"):
        fixed = auto_orient.upright_pdf(path, scan_pages=_scan_pages_cap(settings), vision=vision,
                                        should_stop=should_stop)
        if fixed.stopped:
            return "", False, "已停下来了", True, "", ""
        path = fixed.path
        told += [n for n in fixed.notes if n]
    # 图纸走自动那条路的上限（`check_rules.yaml` 的 `auto_read.max_dxf_mb`）；别的文件 `automatic` 不起作用。
    # 矢量图纸 PDF 上线条描出来的尺寸数字也认（`drawing_dims`，2026-10-28：同整理页，视觉模型只认数、程序按尺寸线长度核；
    # 原先收件箱只拿到编号与形状，高宽一格都没有）。认过的按文件内容存在本机，同一份不再问
    # 审单读图纸时程序整理的清单多「各边宽 | 各边高」两列（异形片的宽1、宽2…，2026-11-24）；整理页、核对、转合同读的照旧没有
    from bll.dwg.features import listing_sides

    with listing_sides():
        got = content.read_content(path, known=known, automatic=True, drawing_dims=vector_pdf, should_stop=should_stop)
    if got.fmt == "image" and got.images and vision:
        turned, note, stopped = auto_orient.upright_image(got.images[0], should_stop=should_stop)
        if stopped:
            return "", False, "已停下来了", True, "", ""
        got.images[0] = turned
        if note:
            told.append(note)
    said_told = "；".join(dict.fromkeys(told))
    if vector_pdf or got.fmt == "drawing":
        return _drawing_source(got, kind, vector_pdf, should_stop=should_stop) + (said_told,)
    if not got.ok and not got.images and not got.raw_pdf:
        return "", False, got.note or "这份文件读不出内容", False, "", ""
    if got.text.strip() and not got.images:
        return got.text, False, "", False, "", said_told
    if got.text.strip():
        shot, note = ai_convert.transcribe_first(got, should_stop=should_stop)
        return shot.text, True, note, False, "", said_told
    said = ai_convert.extract_text(got, should_stop=should_stop)
    if said.ok and said.text.strip():
        return said.text, True, "", False, "", said_told
    return "", False, said.note or "图上的字没抄出来", bool(said.transient), "", ""


def _drawing_source(got, kind, vector_pdf: bool, *, should_stop=None) -> tuple[str, bool, str, bool, str]:
    """图纸读出来的正文（2026-10-11）：有字就交（程序整理的清单在前、散文字在后，`content._read_drawing` 排的），
    没字记成没读成。DWG 转不出而本机没有 CAD 通道：一时没成（别的机器有通道，不记进公司共享的读后记录）。

    **没有文字层的矢量图纸 PDF**（字被转成了线条的那种）：2026-10-11 那一版记成没读成、不交给视觉模型（「图纸上的字
    视觉模型认不准，白花钱」）；2026-10-14 用户「不能读就改成能读」——同扫描件交给模型认（整份直发让它自己认，
    或渲染成图交给视觉模型，`content._read_pdf` 已经备好了），读出来的**只算可推断**（`transcribed` + 图纸）。"""
    fx = getattr(got, "features", None)
    if vector_pdf and fx is not None and getattr(fx, "dims_unread", 0):
        # 图上描出来的尺寸这一次没认成（视觉模型用不上、连不上、按了停止）：一时没成，不存——读后记录是公司共享的，
        # 存下去这份图纸的高宽以后谁都不会再认（2026-10-28）
        return "", False, f"图上的尺寸这一次没认出来：{fx.dims_why or '视觉模型用不上'}", True, ""
    if got.text.strip():
        return got.text, False, "", False, ORIGIN_DRAWING
    if vector_pdf:
        if getattr(got, "raw_pdf", None) is None and not getattr(got, "images", None):
            return "", False, NOT_READ_DRAWING_NO_TEXT, False, ""     # 连图都渲不出来（页数超上限、打不开）
        from bll.formats import ai_convert

        said = ai_convert.extract_text(got, should_stop=should_stop)
        if said.ok and said.text.strip():
            return said.text, True, "", False, ORIGIN_DRAWING
        return "", False, said.note or "图上的字没抄出来", bool(said.transient), ""
    why = got.note or "这份图纸里没读出文字"
    transient = False
    if str(getattr(kind, "kind", kind) or "").lower() == "dwg":
        try:
            from bll.dwg.service import channel_status

            transient = not bool(channel_status().get("ok"))
        except Exception:  # noqa: BLE001 - 通道状态都查不了，按本机没通道算：别记成永远读不成
            transient = True
    return "", False, why, transient, ""


#: 图纸正文里程序整理的那几张清单（2026-10-28 改成按表头的名字认列）：
#: - DWG / DXF 按块属性 / 轮廓整理的玻璃清单（`drawing_sheets.digest_lines`）「玻璃编号 | 数量 | 宽 | 高 | 玻璃配置 | …」；
#: - DWG / DXF 按 LINE / ARC 轮廓数的孔与门夹（`features.FeatureIndex.digest_lines`）「玻璃编号 | 图号 | 数量 | 宽 | 高 | 形状 | 孔… | 门夹…」；
#: - 矢量图纸 PDF 上读出的每一片（`pdf_figures`，同一个 `digest_lines` 的 `_outline_lines`）「玻璃编号 | 数量 | **高 | 宽** | 形状 | 要注意的」。
#: 原先只认第一种的前五格逐字相同，后两种（PDF 的高宽还反着排）一行都读不出、整份交给模型重抄。
#: 第一格必须是「玻璃编号」、表头里得有「宽」「高」；别的列按名字找，没有的就不读。
#: `tests/test_inbox_levels_products.py` 拿三种 `digest_lines` 真写一遍再读回来，两边对不上当场红
_DIGEST_FIRST = "玻璃编号"
_DIGEST_COLS = {"qty": "数量", "w": "宽", "h": "高", "cfg": "玻璃配置", "shape": "形状",
                "holes": "孔（个/片）", "clamps": "门夹（个/片）", "flags": "要注意的",
                # 异形片的宽1、宽2…、高1、高2…（2026-11-24，`features.SIDES_COLUMNS`，只在审单读图纸时有）
                "sw": "各边宽", "sh": "各边高"}
#: 清单那一段到哪儿为止：空行、下一段标题、「（还有 N 片没列）」、合计、要注意
_DIGEST_END = ("【", "（还有", "合计：", "要注意：")
#: 块属性 / 多段线那条读出的异形写在「要注意的」里（`pieces`：「轮廓不是正放的矩形（异形），给的是外接矩形的宽高」）
_ODD_FLAG = "（异形）"
SHAPE_KEY = "shape"
CNC_KEY = "cnc"
#: 程序判出「是」时交的值（与随程序发的清单的选项同字；人改了选项名的，`gate` 那套同义词照常认）
_YES_DRAWING = "是（附图纸）"


def _digest_tables(lines: list[str]):
    """逐张清单交 (列名 → 下标, [这张表的数据行])。"""
    i = 0
    while i < len(lines):
        cells = [c.strip() for c in lines[i].split("|")]
        if cells and cells[0] == _DIGEST_FIRST and "宽" in cells and "高" in cells:
            cols = {k: cells.index(name) for k, name in _DIGEST_COLS.items() if name in cells}
            rows = []
            j = i + 1
            while j < len(lines):
                line = lines[j]
                if not line.strip() or line.lstrip().startswith(_DIGEST_END):
                    break
                if len([c for c in line.split("|")]) < len(cells) - 1:
                    break
                rows.append(line)
                j += 1
            yield cols, rows
            i = j
        i += 1


def _int_cell(text: str) -> int:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return 0


def drawing_items(text: str) -> list[dict]:
    """图纸正文里**程序整理好的**那几张清单 → 读后记录里的「尺寸」几条（带 `program`，2026-10-14），
    外加程序判出来的「是否异形」「钻铣 / 加工中心」（2026-10-28）。

    那几段是程序按块属性 / 轮廓读出来的（编号、数量、宽、高、配置、形状、孔、门夹），原先整段交给模型、模型再逐行抄回来
    （claude-d4 2026-10-14 真跑：flash 把 72 行抄成 72 条「尺寸」，40 秒、几千 token）——数是程序读的，抄一遍只会多出抄错的机会。
    现在程序照那几段直接读，模型不再问这几项（`read_one`）。「-」= 没有；只有编号没有宽高的（没找到轮廓）照样一行。
    同一个编号在几张清单里都有的只算一行：先出现的那张为准，它缺的宽高、配置拿后面那张补（前面那张里这个编号只有一行时）；
    **同一张清单里**同一个编号写了几行（几种尺寸，组3「FX-40:439*3334…」下面接「926*3332…」）照留几行。没写编号的行不要（多半是框、节点）。
    **异形**：有编号的那几片里有一片判成异形（「形状」那一格、或「要注意的」里写着「（异形）」），交一条「是否异形：是（附图纸）」；
    一片都不是异形不交「否」（图上画的未必是这一单的全部玻璃）。**钻铣**：数过孔与门夹的那张清单里有一片孔或门夹不是 0，
    交一条「钻铣 / 加工中心：是（附图纸）」。
    读出来的照旧只算可推断、要对着图纸核（2026-09-14 口径：CAD 里读出的数恒 needs_review）。"""
    from bll.dwg.features import norm_no

    lines = str(text or "").splitlines()
    rows: dict = {}             # 编号 → 先出现的那张清单里这个编号的几行
    owner: dict = {}            # 编号 → 先出现在第几张清单
    out: list = []
    odd_line = ""
    cnc_line = ""
    for t, (cols, body) in enumerate(_digest_tables(lines)):
        for line in body:
            cells = [c.strip() for c in line.split("|")]

            def cell(key: str) -> str:
                k = cols.get(key)
                if k is None or k >= len(cells):
                    return ""
                return "" if cells[k] == "-" else cells[k]

            no = cells[0] if cells and cells[0] != "-" else ""
            if not no:
                continue
            w, h, qty, cfg = cell("w"), cell("h"), cell("qty"), cell("cfg")
            odd = cell("shape") == "异形" or _ODD_FLAG in cell("flags")
            if odd and not odd_line:
                odd_line = line.strip()[:120]
            if (_int_cell(cell("holes")) or _int_cell(cell("clamps"))) and not cnc_line:
                cnc_line = line.strip()[:120]
            key = norm_no(no)
            if key in owner and owner[key] != t:
                # 别的清单里已经有这个编号：只拿来补它缺的（那张里这个编号只有一行时）
                if len(rows[key]) == 1:
                    item = rows[key][0]
                    if not item["value"] and w and h:
                        item["value"] = f"{w}×{h}"
                    if cfg and not item.get("name"):
                        item["name"] = cfg
                    if qty and not item.get("qty"):
                        item["qty"] = qty
                continue
            owner[key] = t
            item = {"key": "sizes", "value": f"{w}×{h}" if w and h else "", "quote": line.strip()[:120],
                    "no": no, "program": True}
            sw, sh = cell("sw"), cell("sh")
            if w and h and (sw or sh):
                # 异形片几条贴外框的边（2026-11-24）：值照旧是外接框那一对（片数、面积、工艺审核照它），另记一份摆给人看
                item["sides"] = f"宽 {sw or w} × 高 {sh or h}"
            if qty:
                item["qty"] = qty
            if cfg:
                item["name"] = cfg
            rows.setdefault(key, []).append(item)
            out.append(item)
    if out and odd_line:
        out.append({"key": SHAPE_KEY, "value": _YES_DRAWING, "quote": odd_line, "program": True})
    if out and cnc_line:
        out.append({"key": CNC_KEY, "value": _YES_DRAWING, "quote": cnc_line, "program": True})
    return out


def _prompt(text: str, specs: list, settings: dict, notes: str = "") -> str:
    """`notes`：这份单据认得上的「单据格式」那几页（`doc_formats.notes_for`，2026-11-29）——这家的单据哪一格是什么、
    代号怎么对照；没认上是空串，提示词与原先逐字节一样。"""
    from bll.config import load_prompt_text

    rules, _ = load_prompt_text("prompt_inbox.md")
    if not rules.strip():
        rules = ("只交原文里真写了的项，quote 逐字抄原文，数字照抄，不猜不推。"
                 '只输出 {"items": [{"key", "value", "quote"}]}。')
    rules = prompt_rules(rules, specs)
    lines = []
    for s in specs:
        opts = f"｜选项：{' / '.join(s.options)}" if s.options else ""
        hint = f"｜怎么认：{s.hint}" if getattr(s, "hint", "") else ""
        lines.append(f"- {s.key}｜{s.label}{opts}{hint}")
    known = f"\n\n{notes.strip()}" if str(notes or "").strip() else ""
    return (f"{rules.strip()}\n\n收件清单（键｜名字｜选项｜怎么认）：\n" + "\n".join(lines)
            + f"{known}\n\n原文：\n{text}\n\n{_TAIL}")


def prompt_rules(rules: str, specs: list) -> str:
    """提示词里玻璃那一段（`GLASS_MARK` 之后）只在清单上还有玻璃那几项（`GLASS_KEYS`）时交给模型
    （2026-10-14 用户「最后不能说只用于玻璃行业」：别的行业把随程序发的玻璃清单停掉之后，提示词里一个玻璃的字都不留）。
    没有那个记号的整份照交。

    `PRODUCTS_OPEN` / `PRODUCTS_CLOSE` 夹着的几段（「产品明细」「尺寸」要全部交、尺寸带哪几格，2026-10-14）只在清单上还有这两项时交：
    图纸那份程序已经读了清单、这两项不问模型（`read_one`），2026-10-15 真模型跑出来——提示词里照留着「要全部交出来」那一条，
    flash 照样把 73 行清单逐行抄回来（50 秒、六千多 token），抄完被程序扔掉。"""
    from bll.inbox.products import PRODUCT_KEYS

    keys = {getattr(s, "key", "") for s in specs or []}
    text = _products_block(str(rules or ""), keep=bool(keys & set(PRODUCT_KEYS)))
    head, mark, glass = text.partition(GLASS_MARK)
    if not mark:
        return text
    if keys & set(GLASS_KEYS):
        return f"{head.rstrip()}\n\n{glass.strip()}"
    return head.rstrip()


PRODUCTS_OPEN = "<!-- products -->"
PRODUCTS_CLOSE = "<!-- /products -->"


def _products_block(text: str, *, keep: bool) -> str:
    """去掉记号（`keep`）或连记号带夹着的那几段一起去掉。记号没配对的照原样（别把后半份提示词吞了）。"""
    out: list[str] = []
    rest = text
    while True:
        head, mark, tail = rest.partition(PRODUCTS_OPEN)
        out.append(head)
        if not mark:
            break
        body, close, after = tail.partition(PRODUCTS_CLOSE)
        if not close:
            out.append(tail)
            break
        if keep:
            out.append(body)
        rest = after
    return "".join(out)


def ask_parts(text: str, specs: list, settings: dict, *, should_stop=None, cfg: dict | None = None,
              notes: str = "") -> tuple[list, list, list, str, bool]:
    """问一次模型。返回 (原样的 items, 原样的加工要求原句 requirements, 原样的质量要求原句 quality, 没成时的说明,
    没成是不是一时的)。

    一时的（连不上、按了停止、限流、key / 额度，见 `LlmError.retryable`）下一轮再读；截断、没按格式回答、
    内容审核没过、文件太大 / 格式不认这种重读多半一样，记成失败、不自动重读。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    ai = settings.get("ai") or {}
    try:
        # 走流式（回调什么都不做）：`should_stop` 只在流式时每收一段查一次——非流式那一次调用没法中途断开，
        # 关窗口时就得干等模型回完（后台线程还在跑时进程退出是 qFatal）
        result = chat([{"role": "user", "content": _prompt(text, specs, settings, notes)}], cfg=cfg,
                      json_mode=True, temperature=0.0, model=str(ai.get("model") or ""),
                      thinking=bool(ai.get("thinking", False)), should_stop=should_stop,
                      stream_cb=lambda _piece: None)
    except LlmError as exc:
        # 一时的才下一轮再读（`LlmError.retryable`）：内容审核没过、太大这类重来多半一样，记成没读成；
        # 欠费（百炼是 400 Arrearage）、key、限流算一时的，充了值 / 改了配置下一轮就读得上
        return [], [], [], str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return [], [], [], "已停下来了", True
    if result.truncated:
        return [], [], [], result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict) or not isinstance(obj.get("items"), list):
        print(f"[inbox] 模型输出不是约定的 JSON: {result.content[:200]!r}", file=sys.stderr, flush=True)
        return [], [], [], "模型这次没有按格式回答", False
    reqs = obj.get("requirements")
    quality = obj.get("quality")
    return (obj["items"], reqs if isinstance(reqs, list) else [], quality if isinstance(quality, list) else [],
            "", False)


def _format_notes(text: str) -> str:
    """这份原文认得上的单据格式那几页，外加原文里出现的代号对照（术语库，2026-12-05，`bll/terms/library.note_for`）：
    接进提示词的一段；知识读不出、没认上、没有认得的代号都是空串（提示词逐字节不变）。永不抛。"""
    try:
        from bll.knowledge import doc_formats
        from bll.terms.library import note_for

        return "\n\n".join(t for t in (doc_formats.notes_for(text), note_for(text)) if t)
    except Exception:  # noqa: BLE001 - 旁路：少一段说明，照旧读
        _log.exception("收件箱取单据格式出错")
        return ""


def _book_text(path) -> str:
    """工作簿前面那些行的字（认单据格式用，`format_sheet.book_text`）；不是工作簿、打不开回空串。永不抛。"""
    try:
        from bll.check.table_read import _xls_open
        from bll.parsers import format_sheet

        return format_sheet.book_text(_xls_open(path), path)
    except Exception:  # noqa: BLE001 - 不是 Excel、坏文件：只是认不上
        return ""


#: 单据格式读法里整张单据一个值的那几条 → 清单上的键（清单上没有 / 停用了的不交）
_FORMAT_ITEM_KEYS = (("customer", "customer"), ("project", "project_name"), ("order_date", "order_date"),
                     ("delivery_date", "delivery_date"))


def _format_facts(conn: sqlite3.Connection, f: dict, text: str, specs: list, own=(), *,
                  parsed: bool = False) -> tuple[str, list, set]:
    """(接进提示词的说明, 程序读出的几条, 不再问模型的键)。没认上哪一页、不是表格、读不出一行：后两格是空的。

    程序读的是单据上那一格的原值（`format_sheet`）：一行尺寸一条，带编号、数量、这一行的产品（`program`）；
    整份单据只有一个值的需方、项目名称、下单日期也由程序交（几张加工单写得不一样的不交，照旧问模型）。
    需方那一格写的是本厂自己就不交（同 `gate` 那一道）。永不抛。

    `parsed`（2026-12-02 复核）：导入时已经解析过的文件（`_is_parsed`，多半是 `xls_material` 照单据格式读成的料单）。
    这时 `text` 只是库里那几段正文加抬头落款，按它认不一定认得上——认不上就按原件那个工作簿的字再认一次；
    逐片也不再照读法交（库里那份料单就是这几行，再交一遍产品明细里同一批玻璃摆两遍），只交整份一个值的那几格。"""
    notes = _format_notes(text)
    if not notes and not parsed:
        return "", [], set()
    try:
        from bll.inbox.products import PRODUCT_KEY, SIZES_KEY
        from bll.numfmt import fmt_num
        from bll.parsers import format_sheet
        from bll.store import blobs

        path, _said = blobs.materialize(conn, {"id": f.get("id")})
        if not notes:
            notes = _format_notes(_book_text(path)) if path else ""
            if not notes:
                return "", [], set()
        got = format_sheet.read_file(path) if path else format_sheet.FormatRead()
        if not got.blocks:
            return notes, [], set()
        active = {s.key for s in specs}
        items: list = []
        for block in ([] if parsed else got.blocks):
            for line, quote in zip(block.lines, block.quotes):
                sized = line.width_mm is not None and line.height_mm is not None
                item = {"key": SIZES_KEY,
                        "value": f"{fmt_num(line.width_mm)}×{fmt_num(line.height_mm)}" if sized else "",
                        "quote": str(quote or line.glass_no or "")[:120], "program": True}
                if line.glass_no:
                    item["no"] = line.glass_no
                if line.qty is not None:
                    item["qty"] = str(line.qty)
                if line.product_config:
                    item["name"] = line.product_config
                items.append(item)
        skip = {PRODUCT_KEY, SIZES_KEY}
        mine = {_squash(v) for v in own or () if str(v).strip()}
        for fkey, ikey in _FORMAT_ITEM_KEYS:
            if ikey not in active:
                continue
            values = {str(b.fields.get(fkey) or "").strip() for b in got.blocks} - {""}
            if len(values) != 1:
                continue
            value = values.pop()
            if ikey == "customer" and _squash(value) in mine:
                continue
            items.append({"key": ikey, "value": value, "quote": value[:120], "program": True})
            skip.add(ikey)
        return notes, items, skip
    except Exception:  # noqa: BLE001 - 旁路：照旧整份交给模型读
        _log.exception("收件箱照单据格式读表出错")
        return notes, [], set()


def read_one(conn: sqlite3.Connection, data: evidence.OrderData, f: dict, specs: list, settings: dict, *,
             should_stop=None, cfg: dict | None = None) -> FileFacts:
    """读一份文件并过闸门（不存）。`FileFacts.retry` 为真 = 这次没成是一时的（连不上 / 按了停止 / 原件这一刻
    取不回来），别记成失败。"""
    text, transcribed, why, transient, origin, told = _source_full(conn, data, f, should_stop=should_stop,
                                                                   settings=settings)
    if not text.strip():
        # 已解析文件没有正文可给（料单只有表体）不算没读成：零模型那一遍已经全看过了
        out = FileFacts(ok=not why, note=why)
        out.retry = bool(why) and transient
        return out
    ai = settings.get("ai") or {}
    limit = _int(ai.get("max_chars_per_file"), 12000, low=1000)
    chunks = split_chunks(text, limit, _int(ai.get("max_chunks_per_file"), MAX_CHUNKS, low=1),
                          overlap=CHUNK_OVERLAP)
    own, negations = own_values(), settings.get("negations") or {}
    kept: list[dict] = []
    dropped: list[str] = []
    seen: set = set()
    reqs: list[str] = []
    quality: list[str] = []
    totals: list[int] = []
    seen_total_quotes: set = set()
    # 图纸上程序整理好的玻璃清单（2026-10-14）：程序照那一段读「尺寸」，模型不再问「产品明细」「尺寸」这两项
    # （它只会把清单逐行抄回来，见 `drawing_items`）；别的项照旧交给模型
    skip_keys: tuple = ()
    prog_nos: set = set()
    if origin == ORIGIN_DRAWING and not transcribed:
        from bll.dwg.features import norm_no
        from bll.inbox.products import PRODUCT_KEY, PRODUCT_KEYS, SIZES_KEY

        active = {s.key for s in specs}
        # 「是否异形」「钻铣」被停用了的（2026-10-14 收件检查项）程序判出来也不交
        prog = [it for it in drawing_items(text) if it["key"] in PRODUCT_KEYS or it["key"] in active]
        if prog:
            kept.extend(prog)
            # 程序读出的那几个玻璃编号：模型把编号当成「产品明细」交回来的不算产品（2026-11-16 真模型读一张没写逐片配置的
            # 异形图：flash 把 YX-01…YX-06 六个编号交成了六种产品，页签上多出六行「宽高未提供」）
            prog_nos = {norm_no(str(it["no"])) for it in prog if it.get("no")}
            # 程序读了哪几项就不问模型哪几项（2026-10-28）：清单里没有配置那一列（矢量图纸 PDF 那张只有编号、块数、高宽、形状）时
            # 「产品明细」照旧交给模型从图上的文字里读（原先两项一起不问，PDF 图纸的产品配置就没了）；
            # 程序判出了异形 / 孔与门夹，那两项也不问
            got = {it["key"] for it in prog}
            skip = {SIZES_KEY} | ({PRODUCT_KEY} if any(it.get("name") for it in prog) else set())
            skip_keys = tuple(sorted(skip | (got - {SIZES_KEY})))
            specs = [s for s in specs if s.key not in skip_keys]
            if not specs:
                chunks = []
    # 单据格式（2026-11-29，知识库里那一类页）：这份表格认得上哪一家的单据，逐片就由程序照它的读法读（原值、算已收到），
    # 这几项不再问模型；认上了的那几页连同代号对照接进提示词，别的项照旧由模型读
    notes = ""
    if not transcribed and not origin:
        notes, prog, skip = _format_facts(conn, f, text, specs, own, parsed=_is_parsed(data, f))
        if prog:
            kept.extend(prog)
            origin = ORIGIN_FORMAT
            skip_keys = tuple(sorted(skip))
            specs = [s for s in specs if s.key not in skip_keys]
            if not specs:
                chunks = []
    elif origin != ORIGIN_DRAWING:
        notes = _format_notes(text)            # 扫描件、照片抄出来的字：只带说明，逐片照旧由模型读
    for cut in chunks:
        if should_stop is not None and should_stop():
            # 停在半路：这一份一条都不交（半截结果比没有更糟），按一时没成处理、下一轮再读
            out = FileFacts(ok=False, note="已停下来了", transcribed=transcribed, origin=origin)
            out.retry = True
            return out
        items, said, qc_said, err, retry = ask_parts(cut, specs, settings, should_stop=should_stop, cfg=cfg,
                                                     notes=notes)
        if err:
            # **一段没成整份算没成**：前几段读成了也不存——存下去这一份就算「读过了」，没读成的那几段再也不会有人读
            out = FileFacts(ok=False, note=err, transcribed=transcribed, origin=origin)
            out.retry = retry
            # 按了停止回来的那一句也是 retry，但停止由 `read_order` 自己看 should_stop，不算模型用不上
            out.model_busy = retry and not (should_stop is not None and should_stop())
            return out
        if skip_keys:
            # 程序已经读了这两项、没问模型；它照样交回来的不算「不是清单上的项」，悄悄不要
            items = [it for it in items if not (isinstance(it, dict) and str(it.get("key") or "") in skip_keys)]
        if prog_nos:
            items = [it for it in items if not (isinstance(it, dict) and str(it.get("key") or "") == PRODUCT_KEY
                                                and norm_no(str(it.get("value") or "")) in prog_nos)]
        # 合计行上的片数（第四笔 B5）：不当清单里的一项，单拿出来核，收进 `FileFacts.piece_totals`
        items, got_totals = take_piece_totals(items, cut, seen_total_quotes)
        totals.extend(got_totals)
        # 每一段只拿它自己那一段原文过闸门：quote 必须逐字在**交给模型的那一段**里
        got, lost = gate(items, cut, specs, own=own, negations=negations)
        for item in got:
            mark = (item["key"], item["value"], _squash(item["quote"]))
            if mark not in seen:          # 两段交叠的那几百字里同一句会被交两次
                seen.add(mark)
                kept.append(item)
        dropped.extend(d for d in lost if d not in dropped)
        lines, lost = gate_requirements(said, cut)
        known_lines = {_squash(x) for x in reqs}
        reqs.extend(x for x in lines if _squash(x) not in known_lines)
        dropped.extend(d for d in lost if d not in dropped)
        lines, lost = gate_quality(qc_said, cut)
        known_lines = {_squash(x) for x in quality}
        quality.extend(x for x in lines if _squash(x) not in known_lines)
        dropped.extend(d for d in lost if d not in dropped)
    program_invoice(text, specs, own, kept)
    covered = chunk_end(text, chunks) if chunks else len(text)
    notes = [n for n in (told, f"只读了前 {covered} 字" if covered < len(text) else "",
                         why if transcribed else "") if n]
    return FileFacts(items=kept, transcribed=transcribed, dropped=dropped, note="；".join(notes), ok=True,
                     origin=origin, requirements=reqs[:REQ_PER_FILE], piece_totals=totals,
                     quality=quality[:QUALITY_PER_FILE])


#: 单据上写着的片数合计（2026-10-19 起程序按「合计 / 总计 / 共计 / 小计」几个字逐行找；**2026-12-17 读法第四笔 B5 改成模型交回**）：
#: 用户原则「能让模型判的就让模型判，算数才归程序」——哪一行是合计行、片数是哪个数，是语义，交收件箱那一问的模型
#: （提示词里的 `piece_total` 条目：数 + 合计那一行原话）；程序只核：原话逐字在原文里、数在原话里、1～`_TOTAL_MAX`。
#: 旧的 `piece_totals(text)` 与 `_TOTAL_WORDS` / `_SUBTOTAL_WORDS` / `_TOTAL_INT` 已删。
PIECE_TOTAL_KEY = "piece_total"
_TOTAL_MAX = 5000
_TOTAL_QUOTE_MAX = 120


def take_piece_totals(items, source_text: str, seen: set) -> tuple[list, list[int]]:
    """把模型交回的 `piece_total` 条目从 items 里拿出来核（它不是清单里的一项、不显示）。返回 (剩下的 items, 收下的片数)。

    核三样：quote 逐字在这一段原文里（去空白、NFKC 之后比，同 `gate`）；value 读成 1～`_TOTAL_MAX` 的整数；
    这个数逐字出现在 quote 里。不过的扔掉、只进运行记录，不说给人。`seen` 装已收过的 quote（去空白后），
    分段读时几段合起来同一个 quote 只算一次。旧的读后记录里的 `piece_totals` 照旧由 `FileFacts.from_dict` 认。"""
    if not isinstance(items, list):
        return items, []
    rest: list = []
    got: list[int] = []
    src = _squash(source_text)
    for it in items:
        if not (isinstance(it, dict) and str(it.get("key") or "").strip() == PIECE_TOTAL_KEY):
            rest.append(it)
            continue
        quote = str(it.get("quote") if it.get("quote") is not None else "").strip()
        value = unicodedata.normalize("NFKC", str(it.get("value") if it.get("value") is not None else "")).strip()
        sq = _squash(quote)
        why = ""
        if not quote or sq not in src:
            why = "原话在文件里找不到"
        elif len(sq) > _TOTAL_QUOTE_MAX:
            why = "原话太长"
        elif not value.isdigit() or not 1 <= int(value) <= _TOTAL_MAX:
            why = "片数不是 1 到 5000 的整数"
        elif not _num_in_quote(str(int(value)), sq, quote):
            why = "片数不在原话里"
        if why:
            _log.info("合计片数没收：%s（value=%r quote=%r）", why, value, quote[:60])
            continue
        if sq in seen:
            continue
        seen.add(sq)
        got.append(int(value))
    return rest, got


#: 长文件分段读（2026-10-07，用户「整理和 ai 收件箱对于上下文过长问题可能还没有完全解决」）：
#: 原先一份文件只交前 `max_chars_per_file` 字（缺省 12000），后面的一个字都不读，只在页签上说一句。
#: 聊天记录、几十页的下单资料，要紧的那几句（送货地址、交期、返利）常在后半截。现在切成几段、每段问一次，
#: 每段的回答只拿那一段原文过闸门，合起来去重。**段数有上限**（`ai.max_chunks_per_file`，缺省 4，
#: 即缺省最多读 48000 字）：每多一段就多一次模型调用，过了上限照旧只说「只读了前 N 字」。
#: 段与段交叠 `CHUNK_OVERLAP` 字，免得一句话正好被切成两半、哪一段都抄不出完整的 quote。
MAX_CHUNKS = 4
CHUNK_OVERLAP = 400


def _int(value, default: int, *, low: int) -> int:
    try:
        got = int(value)
    except (TypeError, ValueError):
        return default
    return got if got >= low else default


def split_chunks(text: str, limit: int, max_chunks: int, *, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """把一份文字切成至多 `max_chunks` 段、每段不超过 `limit` 字，相邻两段交叠 `overlap` 字。
    尽量在换行处切（段尾往前 1/5 以内有换行就切在那儿）。短于 `limit` 的整份一段。"""
    text = str(text or "")
    if len(text) <= limit or max_chunks <= 1:
        return [text[:limit]]
    overlap = max(0, min(overlap, limit // 4))
    out: list[str] = []
    start = 0
    while start < len(text) and len(out) < max_chunks:
        end = min(len(text), start + limit)
        if end < len(text):
            cut = text.rfind("\n", end - limit // 5, end)
            if cut > start:
                end = cut + 1
        out.append(text[start:end])
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return out


def chunk_end(text: str, chunks: list[str]) -> int:
    """这几段一直读到原文第几个字（判「后面还有没交给 AI 的」）。"""
    if not chunks:
        return 0
    if len(chunks) == 1:
        return len(chunks[0])
    at = 0
    end = 0
    for piece in chunks:
        pos = str(text or "").find(piece, at)
        if pos < 0:
            return sum(len(c) for c in chunks)
        end = pos + len(piece)
        at = pos + 1
    return end


def read_order(conn: sqlite3.Connection, order_id: int, *, include_old: bool = False, **kw) -> ReadReport:
    """`_read_order` 的入口。`include_old`（人点「让 AI 读一遍」）= 人明说要重读：这一趟不看模型答案缓存、读完照写
    （`bll/ai/answer_cache.fresh`）。参数说明在 `_read_order`。"""
    if not include_old:
        return _read_order(conn, order_id, include_old=False, **kw)
    from bll.ai import answer_cache

    with answer_cache.fresh():
        return _read_order(conn, order_id, include_old=True, **kw)


def _read_order(conn: sqlite3.Connection, order_id: int, *, files: list | None = None,
                include_old: bool = False, should_stop=None, on_file=None,
                settings: dict | None = None, cfg: dict | None = None,
                data: evidence.OrderData | None = None) -> ReadReport:
    """把这一单还没读过的文件逐份读一遍并存下。`on_file(文件名)` 每读完一份回调一次。

    `data`：调用方刚 `evidence.load` 过的那一份（后台那一单已经取过、evaluate 也用过），给了就不再读一遍库；
    它带着的读后记录（`data.facts`）照用——人点「让 AI 读一遍」（`include_old`）时先重探公司库再重取。
    存了新的读后记录之后 `data.facts` 作废：拿这一份再 evaluate 时重取。"""
    from bll.ai import availability
    from bll.inbox.config import inbox_settings

    settings = settings if settings is not None else inbox_settings()
    report = ReadReport()
    ai = settings.get("ai") or {}
    if not ai.get("enabled", True):
        return report
    if cfg is None:
        ok, why = availability.llm_available()
        if not ok:
            report.failed.append(str(why or "模型用不上"))
            return report
    if data is None:
        data = evidence.load(conn, order_id, files=files)
    if data is None:
        return report
    # 只跟着某几种单据问的项（`ItemSpec.only_with_docs`，2026-12-12 复核）：这一单的文件夹里一份那几种单据都没有，
    # 读文件时也不问模型——判定那一边（`checklist.resolve`）本来就整个不摆它们，问了只是白花 token、读到的也用不上。
    # 判据同 `resolve`：这一单各份文件的单据类型（`checklist.asked_for`）。读后记录照旧记整份清单的签名（`items_tag`
    # 不跟着这一单筛过的那一份变，不会因此「清单变了」再读一遍）
    kinds = {str(f.get("doc_kind") or "").strip() for f in data.files} - {""}
    specs = [s for s in checklist.load_specs(settings) if checklist.asked_for(s, kinds)]
    if include_old:
        facts_store.reset_probe()
        known_facts(conn, data, settings, fresh=True)   # 管理员可能刚把表建好：手上那份是按「表不在」取的
    todo, report.skipped_old = pending_files(conn, data, settings, include_old=include_old)
    ver = int(settings.get("spec_version") or 1)
    from bll.inbox import custom_items

    items_tag = custom_items.signature(settings)
    limit = int(ai.get("max_files_per_pass") or 20)
    report.left = max(0, len(todo) - limit)
    for n_done, f in enumerate(todo[:limit]):
        if should_stop is not None and should_stop():
            report.stopped = True
            report.left += len(todo[:limit]) - n_done
            break
        name = data.file_name(f.get("id"))
        facts = read_one(conn, data, f, specs, settings, should_stop=should_stop, cfg=cfg)
        if should_stop is not None and should_stop():
            report.stopped = True          # 停在半路的那一份不存（半截结果比没有更糟）
            report.left += len(todo[:limit]) - n_done
            break
        if not facts.ok:
            report.failed.append(f"《{name}》：{facts.note}")
            if facts.retry:
                report.retry = True        # 一时没成（连不上）：不记，下一轮再读
                rest = len(todo[:limit]) - n_done - 1
                if facts.model_busy and rest > 0:
                    # 模型那头一时用不上：剩下几份这一轮不再问（`FileFacts.model_busy`）。它们没存记录，冷却过后照常读；
                    # **不算进 `left`**——算进去就成了「没轮到」，不进冷却期，下一次刷新马上又撞一遍
                    break
                continue
            # 记成「读失败」：不在每次刷新时自动重读（重读多半一样、每次都花钱），人点「让 AI 读一遍」再试。
            # 打上「定了的」：没有这一格的老记录会被自动再读一次（见 `FileFacts.final`）
            facts.final = True
        # 照哪一版读法、哪一份清单读的（`stale` 按它认要不要再读，2026-10-14）
        facts.rev = READER_REV
        facts.items_tag = items_tag
        where = facts_store.put(conn, fact_key(f), facts.to_dict(),
                                model=str(ai.get("model") or ""), spec_version=ver)
        if not where:
            report.failed.append(f"《{name}》：没存下来")
            report.retry = True
            continue
        report.stored_where.add(where)
        data.facts = {}                    # 手上那份读后记录过期了：拿 data 再 evaluate 时重取
        if facts.ok:
            report.read += 1
            if on_file is not None:
                on_file(name)
    return report


# ---------------------------------------------------------------- 读过的 → 证据

#: 一格「膜系、膜面」里写的是膜系号 / 膜面（不是「双银 Low-E」这种膜的种类）
_SERIES_RE = re.compile(r"膜系|[A-Z]{2,}\d{2,}")
_SURFACE_RE = re.compile(r"膜面|第\s*[一二三四五六1-6]\s*面")


def coating_aspects(value: str) -> list[str]:
    """模型交的「膜系、膜面」那一格说的是膜系号、膜面，还是两样都说了（2026-10-15 真模型：冠鲁回传合同扫描件上那一格是
    「双银膜系为XDTN0080，单银膜系为XETN0080，双银膜面在室外看第二面，单银膜面在室外看第四面」——里面有「银」字，原先按
    膜的种类（coat）认，跟配置里拆出来的「双银Low-E」比成了冲突；它说的其实是膜系号和膜面，补的正是配置里那两样没写的）。
    两样都没说回空表（照原先那样按种类认）。"""
    text = str(value or "")
    out = []
    if _SERIES_RE.search(text):
        out.append("series")
    if _SURFACE_RE.search(text):
        out.append("surface")
    return out


def aspect_of(key: str, value: str) -> str:
    """模型读到的这一条是这一项的哪个侧面（与 `evidence` 里零模型那一遍用的同一套名字）。

    不配侧面的话，模型读到的「PVB」与配置里的「SGP」根本不会被拿来比冲突（侧面不同不比），
    同一个「国产SGP」也会在界面上摆两遍（2026-09-28 真模型试跑看到的）。
    """
    text = str(value or "")
    if key == "film_type":
        return "type"
    if key == "spacer":
        return "width" if re.match(r"^\s*\d+(?:\.\d+)?\s*(?:mm)?\s*A", text, re.IGNORECASE) else "type"
    if key == "coating":
        said = coating_aspects(text)
        if said:
            return said[0]
        if re.search(r"low-?e|银|镀膜", text, re.IGNORECASE):
            return "coat"
        return "surface" if "面" in text else "series"
    if key == "mark_position":
        return "side" if re.search(r"正标|反标", text) else "size"
    return ""




def fact_rows(conn: sqlite3.Connection, data: evidence.OrderData, settings: dict) -> list[tuple]:
    """这一单有读后记录的那几份：[(文件行, FileFacts, 文件名, 是不是照旧清单读的), …]。读后记录用 `known_facts`
    （这一次 evaluate 已经取过就不再查库）；`model_evidence` 与产品明细（`products.from_fact_rows`）共用。"""
    out: list[tuple] = []
    known = known_facts(conn, data, settings)
    for f in data.files:
        if skipped(f, settings):
            continue                                    # 开关关着：图纸不读（`pending_files` 同一条），也就没有读后记录可取
        got = _fact_of(known, f, settings)
        if got is None:
            continue
        # 照旧清单读的那一份（这家厂自己加的项后来改过名字、选项、怎么认）：里面自己加的项不用，随程序发的那几项照用
        old_items = stale(got, f, settings, parsed=_is_parsed(data, f)) == STALE_ITEMS
        out.append((f, FileFacts.from_dict(got), data.file_name(f.get("id")), old_items))
    return out


def product_configs(rows) -> list[dict]:
    """读后记录里 AI 读到的产品配置（「产品明细」的值、「尺寸」那一条的 `name`），一份文件里同一种只算一次（2026-10-15 用户「要补」）。

    给 `model_evidence` 与 `infer` 照料单那条口径拆出加工、钢化、充气、膜系……（`evidence.config_evidence`，零模型）：
    原先只有料单逐行的配置会被拆，扫描件、下单资料、聊天记录里读到的「10mm超白双银Low-E钢化+16Ar(结)+…」只摆在产品明细里，
    没有料单的单上「膜系、膜面」「中空铝条规格」于是常是没收到。返回 [{config, lines, source, file_id, by_model, kind}]：
    扫描件 / 图片抄来的、图纸上读的只算可推断；`lines` = 这一种下面有几行尺寸（没有就 0）。
    **有料单时调用方不用它**（料单逐行是原值，同 `CONFIG_OWNED` 那条口径）。"""
    from bll.inbox.products import PRODUCT_KEY, PRODUCT_KEYS, SIZES_KEY

    out: list[dict] = []
    for f, facts, name, _old in rows or []:
        if not facts.ok:
            continue
        drawing = facts.origin == ORIGIN_DRAWING
        seen: dict = {}
        for it in facts.items:
            if not isinstance(it, dict) or it.get("key") not in PRODUCT_KEYS:
                continue
            config = str((it.get("value") if it.get("key") == PRODUCT_KEY else it.get("name")) or "").strip()
            if not config:
                continue
            prog = bool(it.get("program"))
            slot = (config, prog)
            if slot not in seen:
                # 出处只写文件名与位置（2026-10-15：不再挂「（AI 读）」「（图纸，程序读）」）；只算不算可推断照旧
                if prog:
                    # 图纸上程序整理的只算可推断；照单据格式从表格里读的是原值（2026-11-29）
                    how = dict(source=f"《{name}》· 玻璃配置", by_model=False,
                               kind=checklist.RECEIVED if facts.origin == ORIGIN_FORMAT else INFERRED)
                else:
                    how = dict(source=f"《{name}》· 产品配置", by_model=True,
                               kind=INFERRED if (facts.transcribed or drawing) else checklist.RECEIVED)
                seen[slot] = dict(config=config, lines=0, file_id=f.get("id"), **how)
            if it.get("key") == SIZES_KEY:
                seen[slot]["lines"] += 1
        out.extend(seen.values())
    return out


def _config_evidence(cfgs: list) -> list[Evidence]:
    """`product_configs` 那几种 → 证据（读不出的不记：多半不是玻璃配置）。"""
    out: list[Evidence] = []
    for c in cfgs:
        base = dict(source=c["source"], quote=c["config"], scope=c["config"], lines=int(c["lines"] or 0),
                    file_id=c["file_id"], by_model=bool(c["by_model"]), kind=c["kind"])
        out.extend(evidence.config_evidence(c["config"], int(c["lines"] or 0), base, unreadable_partial=False))
    return out


def _product_evidence(items: list, *, file_id, how: dict, sizes: bool = True,
                      piece_totals: list | None = None) -> list[Evidence]:
    """一份文件里「产品明细」「尺寸」那几条 → 各收成一条证据。只有一条时值照原样（同原先）；几条时写数：
    「3 种产品」「12 行尺寸」。程序读的（图纸清单，`program`）与模型读的同口径。

    「尺寸」那一条**按行报没收齐**（2026-10-19）：没写宽高的行、写了别的行的数量而这一行没写的，都进 `partial`
    （原先只写在值里「（1 行没写宽高）」，状态照旧「已收到」——5 行里缺 1 行查不出来）。数量只在这份文件里**有的行写了**
    才查：模型一行数量都没交多半是单据上就没有那一列，不替它判缺。`sizes=False`：有料单时模型读出的尺寸不进「尺寸」那一项
    （料单逐行是原值，同 `CONFIG_OWNED`），逐行照旧摆在页签「尺寸」展开的下面（`products`）。
    `piece_totals`：单据上「合计」行写着的片数（`piece_totals(text)`，存在读后记录里）：每一行都写了数量时，读出的片数
    既不等于它们之和、也不等于其中最大的那个，就是没收齐「单据上合计 N 片，读出 M 片」（2026-10-19：ALA 13 行丢了 4 行、
    miumiu 5 行丢了 1 行，逐片核对看不见丢掉的行，这一道看得见）。"""
    from bll.inbox.products import PRODUCT_KEY, SIZES_KEY, from_items, sized

    if not items:
        return []
    out: list[Evidence] = []
    named = [it for it in items if (it.get("key") == PRODUCT_KEY and str(it.get("value") or "").strip())
             or (it.get("key") == SIZES_KEY and str(it.get("name") or "").strip())]
    names = list(dict.fromkeys(str(it.get("value") if it.get("key") == PRODUCT_KEY else it.get("name")).strip()
                               for it in named))
    if names:
        value = names[0] if len(names) == 1 else f"{len(names)} 种产品"
        out.append(Evidence(PRODUCT_KEY, value, quote=str(named[0].get("quote") or ""), file_id=file_id,
                            by_model=True, **how))
    size_items = [it for it in items if it.get("key") == SIZES_KEY]
    rows = sized(from_items(size_items, source="")) if sizes else []
    if rows:
        # 摊成料单行那几个键交给同一份判据（`evidence.rows_evidence`）：认不出宽 × 高、照原样摆着的那一行（`text`）
        # 不算没写宽高（模型给了字，只是程序读不出），数量只在这份文件里有的行写了才查
        any_qty = any(p.qty for p in rows)
        flat = [{"width_mm": p.width or p.text, "height_mm": p.height or p.text, "qty": p.qty if any_qty else "1"}
                for p in rows]
        ev = evidence.rows_evidence(flat, source="", **{k: v for k, v in how.items() if k != "source"})
        partial = ev.partial
        short = _total_mismatch(rows, piece_totals)
        if len(size_items) == 1 and str(size_items[0].get("value") or "").strip():
            value = str(size_items[0]["value"]).strip()
        else:
            bare = sum(1 for p in rows if not p.has_size and not p.text)
            value = f"{len(rows)} 行尺寸" + (f"（{bare} 行没写宽高）" if bare else "")
        if short:
            value += f"（{short}）"
            partial = "；".join(x for x in (partial, short) if x)
        out.append(Evidence(SIZES_KEY, value, quote=str(size_items[0].get("quote") or ""), file_id=file_id,
                            by_model=True, partial=partial, aspect=ev.aspect, **how))
    return out


def _total_mismatch(rows, piece_totals) -> str:
    """读出的片数对不上单据「合计」上的片数时那一句；对得上、单据上没写合计、有一行没写数量（加不出来）都回空。"""
    totals = [int(x) for x in (piece_totals or []) if str(x).strip().isdigit() and int(x) > 0]
    if not totals or not rows:
        return ""
    qtys = []
    for p in rows:
        try:
            qtys.append(int(float(str(p.qty).strip())))
        except (TypeError, ValueError):
            return ""
    got = sum(qtys)
    # 整份的总计常和每页的合计一起印着（[9, 2, 11]）：最大的那个正好等于其余之和时，它就是整份的数
    top = max(totals)
    expected = top if len(totals) > 1 and top == sum(totals) - top else sum(totals)
    if got == expected:
        return ""
    return f"单据上合计 {expected} 片，读出 {got} 片"


def model_evidence(conn: sqlite3.Connection, data: evidence.OrderData, settings: dict) -> list:
    """这一单读过的文件里模型读到的，变成证据。

    2026-10-15 起只交证据：原先另交几句「说明」（哪份 AI 没读成、几条没过核对、还有几份没交给 AI 读），
    那是讲 AI 怎么干的活，界面上不说了（用户：「不要出现任何关于ai的工作状况的提醒文字」）。

    「产品明细」「尺寸」那几条（2026-10-14 起一条一种产品 / 一行尺寸）每份文件收成**一条**证据（「3 种产品」「12 行尺寸」），
    逐行的摆在页签那一行展开的下面（`products`）——一行一条证据的话，那一行的值就是几十个尺寸拼成的一长串。

    读到的产品配置（2026-10-15 用户「要补」）照料单那条口径拆成加工、钢化、充气、膜系……（`product_configs`）：
    **有料单时不拆**（料单逐行是原值）；拆出了认得的配置，这一单从文字里读到的加工 / 钢化 / 胶片厚度就不用
    （`CONFIG_OWNED`，同「有料单逐行配置时」那条：一段文字里的「中空」多半只说了其中一种）。"""
    from bll.inbox import custom_items
    from bll.inbox.products import PRODUCT_KEYS

    rows = fact_rows(conn, data, settings)
    cfg_ev = [] if data.lines else _config_evidence(product_configs(rows))
    owned = set(CONFIG_OWNED) if (data.lines or any(e.key == "process" for e in cfg_ev)) else set()
    mine = custom_items.custom_keys(settings)
    out: list[Evidence] = list(cfg_ev)
    for f, facts, name, old_items in rows:
        if not facts.ok:
            continue
        # 出处只写文件名（2026-10-15：不再挂「（AI 读）」「（AI 读图纸）」）
        if facts.transcribed or facts.origin == ORIGIN_DRAWING:
            # 扫描件 / 图片是模型抄成字再读的、图纸是程序从块属性 / 轮廓 / 图上文字整理的：**只算可推断**，
            # 要人点确认（2026-08-27 视觉口径、2026-09-14 CAD 口径：恒 needs_review；原先当成已收到，
            # 卡片可以只凭 OCR 就说「齐了」）
            how = dict(kind=INFERRED, source=f"《{name}》")
        else:
            how = dict(source=f"《{name}》")
        for it in facts.items:
            key = str(it.get("key") or "")
            if key in owned or (old_items and key in mine) or key in PRODUCT_KEYS:
                continue
            value = str(it.get("value") or "")
            if key in MASKED_KEYS:
                # 只记有没有：值换成「有」、原文片段不留（片段就是那一行单价）
                yes, no = MASKED_KEYS[key]
                shown = no if (value == no or value in _NO_WORDS) else yes
                out.append(Evidence(key, shown, file_id=f.get("id"), by_model=True, norm=shown, **how))
                continue
            both = coating_aspects(value) if key == "coating" else []
            # 一格里膜系号、膜面都说了：两个侧面各记一条（配置里「Low-E 没写膜系号、膜面」那两样才都算补上）
            for aspect in (both if len(both) > 1 else [aspect_of(key, value)]):
                out.append(Evidence(key, value, quote=str(it.get("quote") or ""), file_id=f.get("id"), by_model=True,
                                    aspect=aspect, **how))
        prods = [it for it in facts.items if isinstance(it, dict) and it.get("key") in PRODUCT_KEYS]
        prog = [it for it in prods if it.get("program")]
        # 有料单时模型 / 图纸上读出的尺寸不进「尺寸」那一项（料单逐行是原值；2026-10-19），逐行照旧进页签展开
        want_sizes = not data.lines
        if prog:
            # 图纸上程序整理的清单（`drawing_items`）：照旧只算可推断；照单据格式从表格里读的（2026-11-29）是原值
            prog_how = (dict(source=f"《{name}》") if facts.origin == ORIGIN_FORMAT
                        else dict(kind=INFERRED, source=f"《{name}》"))
            out += _product_evidence(prog, file_id=f.get("id"), how=prog_how, sizes=want_sizes)
        out += _product_evidence([it for it in prods if not it.get("program")], file_id=f.get("id"), how=how,
                                 sizes=want_sizes, piece_totals=facts.piece_totals)
    return out
