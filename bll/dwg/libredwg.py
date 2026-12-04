"""Win7 上的读图通道：LibreDWG 的 `dwg2dxf.exe`，只读（DWG → DXF），随 Win7 安装包带（2026-10-22）。

**为什么有它**（2026-10-22 用户：「win7不能下oda convertor的问题有办法解决嘛？」「只要保证win7可以读cad就行了」）：
ODA File Converter 官网只发 Qt6 版（Windows 10 起），能在 Win7 上跑的 Qt5 旧版（23.x～24.x）原先在
`download.opendesign.com/guestfiles/Demo/` 下，2026-10-22 实查一律 301 到会员登录页，不对外了；ODA 的协议又不许
随商业软件分发（见 `oda_install.py` 文件头）。所以 Win7 上要能读图纸，只能换一个能合法随包带的转换器：
GNU LibreDWG（GPLv3）。它是**单独的程序**，我们只按命令行调它、交换的是文件——随包带它、连同它的源码与许可证
（`packaging/win7/libredwg/`，`tools/fetch_libredwg.py` 取回并核 sha256），不改它一个字节。

**实测（2026-10-22，开发机，ODA 27.1 对照）**：21 份真实图纸（AutoCAD 2000～2018 各版本，最大 54MB），
用的是 0.14 稳定版与 0.14.8612 夜间版，经我们自己的读图链路（`read_dxf` / `read_sheet_index` / `read_pieces` /
`read_features`，S1 立面图另跑一遍玻璃尺寸统计）逐项比：
- 夜间版 20 份**读出来一样**：文字一字不差、图号、小图、玻璃片（编号与宽高）、孔与门夹、S1 立面图 304 块逐行相同；
  0.14 稳定版在 S1 立面图（14MB，AC1032）上中途崩（0xC0000005），只留半截 DXF——所以钉的是夜间版；
- **AutoCAD 2000 格式（AC1015）丢块属性**：一份 54MB 的图 6431 条属性只剩 3623 条，图号少 67 个、玻璃少 1 种，
  两个版本都这样、换 `--as r2018` 也绕不过去。块属性正是玻璃编号与图号放的地方，所以**转完数一遍**：块定义里有、
  引用上没有的属性有一条就整份不交（`DwgChannelError`）——缺了几片和完整的图从外观上分不出来，比不转危险
  （同 `pdf_vector` 那条「超上限拒绝，不截断」）。ODA 的结果与 LibreDWG 转对的那 20 份，这个数全是 0；
- **天正 / 代理实体不输出**（ODA 输出成 `ACAD_PROXY_ENTITY`）：读图那几处「图里有 N 个天正对象读不出来」的数
  改由 `geom.dropped_tch` 从 DXF 的类表补上，那句如实交代不会悄悄消失；
- **长文字分段切在半个汉字上**：DXF 2007 起是 UTF-8，LibreDWG 按 250 字节一段写 MTEXT（组码 3 / 1），
  「家」的三个字节被劈到两段里，读回来成了乱码（3 份 2010 格式的图里各 1～3 处）。转完把劈开的那半个字挪到下一段开头
  （`_repair`，只动这种「上一段末尾半个字 + 下一段开头接得上」的地方，别的一个字节不动）；
- 弧长标注（ARC_DIMENSION）、大半径标注不输出——读图链路不用它们；块表里多出几个匿名块——不影响读。

**只读**：LibreDWG 写 DWG 有 CRC 错（它自己的 README 写着 R2010～2018 写出来校验不过），而程序里只有设置页
「测试转换」那一下会写 DWG（`service.probe_channel`），所以这条通道 `dxf_to_dwg` 直接说做不到，测试转换改成读
随包那份 `probe.dwg`（ODA 生成的 AutoCAD 2018 小图，带中文和块属性）。

**什么时候用它**：`channels.get_channel` 里配置写 `oda`（模板缺省）而 ODA 找不到时、`auto` 里 ODA 与 CAD 都不行时、
或明写 `channel: libredwg`。找它的地方：配置 `libredwg_path` → 包里 `toolchain/libredwg/`（Win7 安装包）→
数据盘 `tools/libredwg/` → 源码跑时仓库的 `packaging/win7/libredwg/`。Win10 安装包不带它，有 ODA 用 ODA。
`AUTO_FIND`：测试会话里关掉自动查找（conftest），只认配置里明写的路径。

**怎么调**：拷到临时目录叫 `in.dwg`、在那个目录里跑 `dwg2dxf -y -o out.dxf in.dwg`——它是 MinGW 编的、
按 ANSI 代码页开文件，中文路径交给它不保险，相对路径的纯 ASCII 名字没这个问题（工作目录照样可以是中文）。
退出码非 0（崩了）、产物没有 EOF（半截）都算没转成；stderr 只进日志。

**没验过的**：没在 Win7 真机上跑过（导入表只有 kernel32 / msvcrt / 包里的两个 DLL，子系统版本 5.2，
`tools/verify_dist.py` 的 Win7 闭包检查会在打包时再扫一遍）；R14 及更早的格式一份样本都没有。

**网页版服务器换 0.15 稳定版（2026-12-04 用户：「服务器需要能读所有CAD文件。」）**：服务器上读 DWG 只有这条通道
（ODA 非会员只许非商业用途，不装）。11-14 装的是与 Win7 包同一份 0.14.8612，拿 25 份真图纸 + 3 份图各让 ODA 另存成
R12 / R13 / R14 / 2000～2018 共 27 份版本样本、ODA 那一份当对照逐项比（`drawing_facts` 那一套）：0.14.8612 读 R13 / R14 / 2000
的图丢块属性或整份读不回来，25 份真图纸里海智和那份（连同它的 .bak）读出来少一片玻璃；**0.15 稳定版**（ftp.gnu.org，GPG 签名与哈希都核过）25 份真图纸全部读得与 ODA
一样，版本样本里 R13～2018 全部一样。为它改的三样：
- **各版本**：R13 / R14 的图照原样写出来是 R13 版 DXF，ezdxf 读不回来（缺打印样式，整份打不开）——让它写成 R2000 版
  （`out_version_args`，0.14 也认 `--as`）；R12 写成 R2000 结构会坏，照原样；2000 起照原样。**R12（AC1009）照旧读不了**：
  0.15 把 R12 图里每个块引用的属性整个丢光（3 份里 2 份），检查照样拦下、整份不交。
- **检查数属性时同一个 tag 有几种写法**（`_tag_key`）：块定义里 LibreDWG 把 GBK 的「平面图」写成 `\\U+00C6\\U+00BD…`、引用上写成
  那几个字节本身，ODA 那一份块定义里是乱码、引用上是正经的「平面图」；0.15 把多行属性按行拆成「工程名称_001」「_002」…几条写
  （`_SPLIT_TAG`）。原先逐字比，示范区平立面那份 16 条全算「转丢了」整份不交，其实读出来与 ODA 一样。
- **一条属性都没有的引用**：块定义后来加了属性、老引用没同步，ODA 转出来同样没有（08fa… 那份 1 个）。几个以内不算
  （`BARE_TOLERANCE`），多了照数——R12 那种整个丢光的不许由这一条放过去。少一两条的照旧一条一条数（0.14 读 2000 格式丢的就是这种，
  照样拦得住）。
另：多行属性在 0.15 的产物里是拆开的几条，读图那几处按 tag 认的（图号、图名、BH…）碰上写成多行的会认不出；这一轮的真图纸里没有。
**Win7 包照旧带 0.14.8612**（0.15 的 Windows 版多两个 DLL，要不要换另定）。量法脚本在当天会话 scratchpad，没进仓库。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from bll import tempdirs
from bll.dwg.channels import DwgChannel, DwgChannelError, DwgStopped

#: 测试会话关掉自动查找（只认配置里明写的 `libredwg_path`）：开发机上取回过 LibreDWG 的话，
#: 「ODA 不在」的那几条用例会悄悄走到它上面去
AUTO_FIND = True

EXE = "dwg2dxf.exe" if os.name == "nt" else "dwg2dxf"
#: `dwg2dxf.exe` 旁边必须有的两个 DLL（缺了 Windows 弹「找不到 xxx.dll」或退出码 0xC0000135）
NEEDED_DLLS = ("libredwg-0.dll", "libiconv-2.dll") if os.name == "nt" else ()
PROBE = "probe.dwg"

#: `config/dwg.yaml` 没写时的转换时限（秒）。54MB 的图实测 6 秒
DEFAULT_TIMEOUT_S = 300.0

SAID_READ_ONLY = "LibreDWG 读图通道只能把 DWG 转成 DXF，写不了 DWG。"


def _log(msg: str) -> None:
    print(f"[dwg] {msg}", file=sys.stderr, flush=True)


def _is_placeholder(value) -> bool:
    text = str(value or "").strip()
    return not text or text.upper().startswith("TODO")


def _bundle_dirs() -> list[Path]:
    """自动查找的候选目录（按先后）。"""
    out: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        out.append(Path(meipass) / "toolchain" / "libredwg")
    if getattr(sys, "frozen", False):
        out.append(Path(sys.executable).resolve().parent / "_internal" / "toolchain" / "libredwg")
    try:
        from bll.config import data_path

        out.append(data_path("tools", "libredwg"))
    except Exception:  # noqa: BLE001 - 配置读不到也不影响后面的候选
        pass
    if not getattr(sys, "frozen", False):
        out.append(Path(__file__).resolve().parents[2] / "packaging" / "win7" / "libredwg")
    return out


def find_libredwg(cfg: dict | None = None) -> tuple[str, str]:
    """(dwg2dxf 的完整路径, 来源)。来源：'配置' / '随程序带的' / ''（没有）。不抛。

    配置 `libredwg_path` 可以填 exe 本身，也可以填它所在的目录；填了而不在，照样往下自动找。"""
    cfg = cfg or {}
    configured = str(cfg.get("libredwg_path") or "").strip().strip('"')
    if not _is_placeholder(configured):
        try:
            p = Path(configured)
            if p.is_dir():
                p = p / EXE
            if p.is_file():
                return str(p), "配置"
        except OSError as e:
            _log(f"检查 LibreDWG 路径失败: {e.__class__.__name__}: {e}")
    if not AUTO_FIND:
        return "", ""
    for root in _bundle_dirs():
        try:
            cand = root / EXE
            if cand.is_file():
                return str(cand), "随程序带的"
        except OSError:
            continue
    return "", ""


# ---------------------------------------------------------------- 转完之后过一遍

@dataclass
class FixReport:
    """`check_and_repair` 的结果。"""

    version: str = ""            # $ACADVER，如 AC1032
    repaired: int = 0            # 挪回去的半个字（处）
    inserts: int = 0             # 块定义里有可填属性的块引用（个）
    missing_attribs: int = 0     # 块定义里有、引用上没有的属性（条）
    bare_inserts: int = 0        # 其中一条属性都没有的引用（个），少数几个不算转丢的，见 `BARE_TOLERANCE`


#: DXF 从这一版起按 UTF-8 写（2007 及以后）；更早的按 $DWGCODEPAGE（GBK 之类），不碰
_UTF8_FROM = "AC1021"


def _need_more(body: bytes) -> int:
    """`body` 末尾若是一个没写完的 UTF-8 多字节字，返回它还缺几个字节；写完了或不是 UTF-8 返回 0。"""
    n = len(body)
    i = n - 1
    seen = 0
    while i >= 0 and seen < 3 and 0x80 <= body[i] <= 0xBF:
        i -= 1
        seen += 1
    if i < 0:
        return 0
    lead = body[i]
    if lead >= 0xF0:
        want = 4
    elif lead >= 0xE0:
        want = 3
    elif lead >= 0xC0:
        want = 2
    else:
        return 0
    have = n - i
    return want - have if have < want else 0


def _split_eol(line: bytes) -> tuple[bytes, bytes]:
    if line.endswith(b"\r\n"):
        return line[:-2], b"\r\n"
    if line.endswith(b"\n"):
        return line[:-1], b"\n"
    return line, b""


def _repair(prev: bytes, nxt: bytes) -> tuple[bytes, bytes] | None:
    """上一段值末尾半个字、下一段值开头正好是它缺的那几个续字节：把那半个字挪到下一段开头。
    返回 (新的上一段, 新的下一段)；不是这种情形返回 None。"""
    missing = _need_more(prev)
    if not missing or len(nxt) < missing or any(not 0x80 <= b <= 0xBF for b in nxt[:missing]):
        return None
    cut = len(prev) - (_utf8_len(prev) - missing)
    head = prev[:cut]
    char = prev[cut:] + nxt[:missing]
    try:
        head.decode("utf-8")
        char.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return head, char + nxt[missing:]


def _utf8_len(body: bytes) -> int:
    """末尾那个（没写完的）多字节字应有的总长。只在 `_need_more` 非 0 时调。"""
    i = len(body) - 1
    while i >= 0 and 0x80 <= body[i] <= 0xBF:
        i -= 1
    lead = body[i]
    return 4 if lead >= 0xF0 else 3 if lead >= 0xE0 else 2


def check_and_repair(src: Path, dst: Path, *, should_stop=None) -> FixReport:
    """逐对读 `src` 的组码 / 值，把劈开的汉字补回去写到 `dst`，顺手数块属性。不抛 DwgChannelError，
    读写出错抛 OSError（调用方说人话）。按行流式处理，几百 MB 的 DXF 也不整份进内存。"""
    rep = FixReport()
    attdefs: dict[bytes, set[bytes]] = {}          # 块名 → 可填属性的 tag
    inserts: list[tuple[bytes, set[bytes]]] = []   # (块名, 引用上实有的 tag)
    utf8 = False

    block = b""                 # 正在 BLOCKS 段里的哪个块（b"\0" = 刚进 BLOCK、名字还没读到）
    ent = b""                   # 当前实体类型
    ent_name = b""              # INSERT 的块名 / ATTDEF、ATTRIB 的 tag（实体里第一个组码 2）
    ent_flags = -1              # ATTDEF 的第一个组码 70（-1 = 还没读到）
    insert_open: tuple[bytes, set[bytes]] | None = None   # 正在收属性的那个 INSERT
    ver_next = False

    def close_entity() -> None:
        """上一个实体读完了（下一个组码 0 来了）：记下它。ATTRIB 跟在 INSERT 后面、SEQEND 收尾。"""
        nonlocal insert_open
        if ent == b"ATTRIB":
            if insert_open is not None:
                insert_open[1].add(ent_name)
            return
        if ent == b"INSERT":
            insert_open = (ent_name, set())
            inserts.append(insert_open)
            return
        insert_open = None
        if ent == b"ATTDEF" and block not in (b"", b"\0") and not max(ent_flags, 0) & 2:
            attdefs.setdefault(block, set()).add(ent_name)       # 70 的第 2 位 = 常量属性，引用上不出现

    pending: list[bytes] | None = None     # [组码行, 值, 行尾]——等下一对来了再决定要不要挪字
    n = 0
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        while True:
            cline = fin.readline()
            if not cline:
                break
            vline = fin.readline()
            n += 1
            if should_stop is not None and n % 200000 == 0 and should_stop():
                raise DwgStopped()
            body, eol = _split_eol(vline)
            if pending is not None:
                if utf8 and not body.isascii() and not pending[1].isascii():
                    fixed = _repair(pending[1], body)
                    if fixed is not None:
                        pending[1], body = fixed
                        rep.repaired += 1
                fout.write(pending[0] + pending[1] + pending[2])
            pending = [cline, body, eol]

            code = cline.strip()
            if ver_next:
                rep.version = body.strip().decode("ascii", "replace")
                utf8 = rep.version >= _UTF8_FROM
                ver_next = False
            if code == b"9" and body.strip() == b"$ACADVER":
                ver_next = True
            if code == b"0":
                close_entity()
                ent = body.strip()
                ent_name, ent_flags = b"", -1
                if ent == b"BLOCK":
                    block = b"\0"            # 名字跟在后面的组码 2 上
                elif ent == b"ENDBLK":
                    block = b""
                continue
            if code == b"2":
                if ent == b"BLOCK" and block == b"\0":
                    block = body.strip()
                elif ent in (b"INSERT", b"ATTDEF", b"ATTRIB") and not ent_name:
                    ent_name = body.strip()
            elif code == b"70" and ent == b"ATTDEF" and ent_flags < 0:
                try:
                    ent_flags = int(body.strip() or b"0")
                except ValueError:
                    ent_flags = 0
        if pending is not None:
            fout.write(pending[0] + pending[1] + pending[2])

    defs = {name: {_tag_key(t) for t in tags} for name, tags in attdefs.items()}
    bare_missing = 0
    for name, have in inserts:
        want = defs.get(name)
        if not want:
            continue
        rep.inserts += 1
        if not have:
            rep.bare_inserts += 1
            bare_missing += len(want)
            continue
        got = {_tag_key(t) for t in have}
        got |= {m.group(1) for t in got if (m := _SPLIT_TAG.match(t)) and t not in want}
        rep.missing_attribs += len(want - got)
    if rep.bare_inserts > max(BARE_TOLERANCE, rep.inserts // 20):
        rep.missing_attribs += bare_missing
    return rep


#: 一条属性都没有的块引用，几个以内当作 DWG 里本来就没有（2026-12-04）：块定义后来加了属性、老引用没同步，ODA 转出来同样没有
#: （真图 08fa… 那份 1 个，ODA 那一份也是 1 个）。多了（超过这个数、也超过带属性引用的 5%）就当转丢的照数——
#: LibreDWG 读 R12 的图会把每个引用的属性整个丢光
BARE_TOLERANCE = 3


#: LibreDWG 0.15 把多行属性（MTEXT 属性）按行拆成「tag_001」「tag_002」…几条写（2026-12-04 实测）
_SPLIT_TAG = re.compile(r"^(.+)_\d{3}$")
_U_ESCAPE = re.compile(r"\\U\+([0-9A-Fa-f]{4})")


def _tag_key(raw: bytes) -> str:
    """属性 tag 拿来比的样子（2026-12-04）。同一个 tag，块定义里 LibreDWG 写成 `\\U+00C6\\U+00BD…`、引用上写成那几个字节本身，
    都是 GBK 的「平面图」被当成 Latin-1：先把 `\\U+XXXX` 换回字、字节读不成 UTF-8 就按 Latin-1，再把只占一个字节的那串
    按 GBK 还原；AutoCAD 的 tag 不分大小写。"""
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        s = raw.decode("latin-1")
    s = _U_ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), s).strip()
    if not s.isascii() and all(ord(c) < 256 for c in s):
        try:
            s = s.encode("latin-1").decode("gbk")
        except UnicodeError:
            pass
    return s.upper()


# ---------------------------------------------------------------- 通道

class LibreDwgChannel(DwgChannel):
    """LibreDWG `dwg2dxf` 命令行：只读，DWG → DXF。见文件头。"""

    name = "libredwg"
    label = "LibreDWG 读图通道"
    read_only = True
    stoppable = True

    def __init__(self, cfg: dict | None = None) -> None:
        self._cfg = cfg

    def _conf(self) -> dict:
        if self._cfg is not None:
            return self._cfg
        from bll.config import load_dwg_config

        return load_dwg_config() or {}

    def resolve_exe(self, cfg: dict | None = None) -> tuple[str, str]:
        return find_libredwg(cfg if cfg is not None else self._conf())

    def available(self) -> tuple[bool, str]:
        try:
            exe, _source = self.resolve_exe()
        except Exception as e:  # noqa: BLE001 - 状态查询不许抛
            _log(f"找 LibreDWG 出错: {e.__class__.__name__}: {e}")
            return False, "读不到 DWG 通道配置（config/dwg.yaml 可能格式有误）。"
        if not exe:
            return False, "本机没有 LibreDWG 读图通道。"
        missing = [d for d in NEEDED_DLLS if not (Path(exe).parent / d).is_file()]
        if missing:
            return False, f"LibreDWG 读图通道不全：{Path(exe).parent} 里缺 {'、'.join(missing)}。"
        return True, ""

    def probe_file(self) -> Path | None:
        """设置页「测试转换」读的那份小图（与 dwg2dxf 放在一起）。"""
        exe, _ = self.resolve_exe()
        if not exe:
            return None
        p = Path(exe).parent / PROBE
        return p if p.is_file() else None

    def _timeout(self) -> float:
        try:
            value = float(self._conf().get("libredwg_timeout_s") or DEFAULT_TIMEOUT_S)
        except (TypeError, ValueError, OverflowError):
            return DEFAULT_TIMEOUT_S
        return value if 0 < value < 86400 else DEFAULT_TIMEOUT_S

    def _temp_base(self) -> Path:
        """临时目录：照 ODA 那一格 `oda_temp_root`（中文用户名下出问题时指一个纯英文目录），没配用系统的。"""
        root = str(self._conf().get("oda_temp_root") or "").strip()
        parent = None
        if not _is_placeholder(root):
            try:
                Path(root).mkdir(parents=True, exist_ok=True)
                parent = root
            except OSError as e:
                _log(f"oda_temp_root 不可用，回落系统临时目录: {e.__class__.__name__}: {e}")
        tempdirs.prune("erpf_lrd_", 24 * 3600, parent=parent)  # 同 channels._temp_base（2026-11-09）
        try:
            return Path(tempfile.mkdtemp(prefix="erpf_lrd_", dir=parent))
        except OSError as e:
            _log(f"建临时目录失败: {e.__class__.__name__}: {e}")
            raise DwgChannelError("建不了临时工作目录（磁盘可能满了或没有写入权限），转换没能开始。") from e

    def dxf_to_dwg(self, dxf_path: str, out_dwg: str, **_opts) -> str:
        raise DwgChannelError(SAID_READ_ONLY)

    def dwg_to_dxf(self, dwg_path: str, out_dxf: str, *, should_stop=None, **_opts) -> str:
        """`_opts` 收下 service 那边给 ODA 的 `audit=` / `version=`，这条通道没有这两样，不理。"""
        self.require()
        exe, _source = self.resolve_exe()
        src = Path(dwg_path)
        if not src.is_file():
            raise DwgChannelError(f"要转换的图纸文件不在了：{src}。")
        out = Path(out_dxf)
        base = self._temp_base()
        try:
            try:
                # 只拷内容不拷只读位，不然转完 rmtree 删不掉（同 channels._convert，2026-11-09）
                shutil.copyfile(str(src), str(base / "in.dwg"))
            except OSError as e:
                _log(f"拷贝源文件到临时目录失败: {e.__class__.__name__}: {e}")
                raise DwgChannelError(
                    f"读不了这份图纸：{src.name}（文件可能正被 CAD 占用，或没有读取权限）。") from e
            self._run(exe, base, src, should_stop)
            raw = base / "out.dxf"
            if not _complete(raw):
                raise DwgChannelError(f"LibreDWG 没能转完这份图纸：{src.name}（转出来的 DXF 是半截的）。")
            fixed = base / "fixed.dxf"
            try:
                rep = check_and_repair(raw, fixed, should_stop=should_stop)
            except OSError as e:
                _log(f"整理 LibreDWG 产物失败: {e.__class__.__name__}: {e}")
                raise DwgChannelError("转出来的 DXF 读不回来（临时目录读写出错）。") from e
            _log(f"LibreDWG {src.name}: 版本 {rep.version}，补回半个字 {rep.repaired} 处，"
                 f"带属性的块引用 {rep.inserts} 个（一条都没有的 {rep.bare_inserts} 个），缺属性 {rep.missing_attribs} 条")
            if rep.missing_attribs:
                raise DwgChannelError(
                    f"LibreDWG 转这份图纸丢了 {rep.missing_attribs} 条块属性（玻璃编号、图号多半写在块属性里），"
                    f"转出来的不全，没有用：{src.name}。")
            return _deliver(fixed, out)
        finally:
            shutil.rmtree(str(base), ignore_errors=True)

    def _run(self, exe: str, base: Path, src: Path, should_stop) -> None:
        timeout_s = self._timeout()
        argv = [exe, "-y", *out_version_args(base / "in.dwg"), "-o", "out.dxf", "in.dwg"]
        _log(f"LibreDWG 命令: {argv}（目录 {base}）")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("QT_")}
        kwargs: dict = {"cwd": str(base), "env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        err_path = base / "stderr.txt"
        try:
            with open(err_path, "wb") as err:
                try:
                    proc = subprocess.Popen(argv, stderr=err, **kwargs)
                except OSError as e:
                    _log(f"启动 LibreDWG 失败: {e.__class__.__name__}: {e}")
                    raise DwgChannelError("启动 LibreDWG 读图通道没成功（程序文件不全或被拦下了）。") from e
                deadline = time.monotonic() + timeout_s
                while proc.poll() is None:
                    stopped = False
                    if should_stop is not None:
                        try:
                            stopped = bool(should_stop())
                        except Exception:  # noqa: BLE001 - 停止判据自己出错就当没按
                            stopped = False
                    if stopped or time.monotonic() > deadline:
                        proc.kill()
                        try:
                            proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            pass
                        if stopped:
                            _log(f"LibreDWG 被停止: {src.name}")
                            raise DwgStopped()
                        _log(f"LibreDWG 超时 {timeout_s}s: {src.name}")
                        raise DwgChannelError(
                            f"转换这份图纸超过了 {int(timeout_s)} 秒还没完成：{src.name}。")
                    time.sleep(0.1)
        except OSError as e:
            _log(f"写 LibreDWG 日志失败: {e.__class__.__name__}: {e}")
            raise DwgChannelError("建不了临时工作目录里的文件，转换没能开始。") from e
        code = proc.returncode
        if code:
            _log(f"LibreDWG 退出码={code} stderr 末尾={_tail(err_path)}")
            raise DwgChannelError(f"LibreDWG 没能转完这份图纸：{src.name}（它中途出错退出了，退出代码 {code}）。")


#: 照原样版本写 DXF 读不回来的那几个 DWG 版本 → 让它写成哪一版（2026-12-04，见文件头「各版本」）
_WRITE_AS = {b"AC1012": "r2000", b"AC1014": "r2000"}


def dwg_version(path: Path) -> bytes:
    """DWG 文件头的版本串（前 6 个字节，如 b"AC1032"）；读不出回空。"""
    try:
        with open(path, "rb") as f:
            return f.read(6)
    except OSError:
        return b""


def out_version_args(path: Path) -> list[str]:
    """R13 / R14 的图（AC1012 / AC1014）照原样写出来的是 R13 版 DXF，ezdxf 读不回来（缺 Normal 打印样式，整份打不开）：
    让它写成 R2000 版（实测同三份图 R13 / R14 都读对）。R12 及更早的不能这么写（写成 R2000 结构坏了），照原样；
    2000 起照原样（与 ODA 那一份逐项一样）。"""
    as_ = _WRITE_AS.get(dwg_version(path))
    return ["--as", as_] if as_ else []


def _tail(path: Path, n: int = 600) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return data[-n:].decode("utf-8", errors="replace")


def _complete(path: Path) -> bool:
    try:
        size = path.stat().st_size
        if size < 16:
            return False
        with open(path, "rb") as f:
            f.seek(max(0, size - 64))
            return b"EOF" in f.read()
    except OSError:
        return False


def _deliver(produced: Path, out: Path) -> str:
    """同 `OdaChannel._deliver`：先挪到目标同目录下的临时名，再 `os.replace` 顶上去（原子）。"""
    tmp = out.with_name(f".{out.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(produced), str(tmp))
        os.replace(str(tmp), str(out))
    except OSError as e:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        _log(f"取回产物失败: {e.__class__.__name__}: {e}")
        raise DwgChannelError(
            f"转换出来了，但存不到目标位置：{out}（目录不在、没有写入权限，或文件被别的程序占用）。") from e
    return str(out)
