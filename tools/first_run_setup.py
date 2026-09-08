"""首次运行配置向导（命令行）。

定位
    装机后跑一次，把 config\\*.example.yaml 铺成真配置 config\\*.yaml，
    问一下数据盘放哪儿，最后把还需要人工填的 TODO(plant) 逐条列给实施人员。
    目标读者是运营部的实施同事，不是开发，所以全程中文人话、不打异常类名。

口径（拍板 2026-08-27）
    1. **绝不覆盖已存在的真配置**。同名 *.yaml 已经在了就跳过并如实说一句，
       宁可让人自己去改，也不能把现场填好的 API key 冲掉（铁律 3、铁律 4）。
    2. **只改 app.yaml 的 data_root 一行**，而且只在这一份是本次新生成的时候改。
       改法是行级正则替换，不走 yaml.safe_load + dump —— 那会把模板里的中文注释全吃掉，
       而模板注释正是现场唯一的填写说明。
    3. **不写日志、不回显密钥**。全程只打印键名（如 text.api_key）和该去哪儿申请，
       从不打印任何 *.yaml 里已有的值。TODO(plant) 是占位符不是密钥，可以打。
    4. data_root 不许落在仓库/安装目录里面（CLAUDE.md 数据口径：仓库目录内不落业务数据），
       检测到就直接拦住。

用法
    python tools/first_run_setup.py                       交互式，问数据盘路径
    python tools/first_run_setup.py --yes                 非交互，全用缺省值（装机批处理用）
    python tools/first_run_setup.py --yes --data-root E:/erpf_data
    python tools/first_run_setup.py --config-dir "C:/Program Files/明之言ERPF系统/_internal/config"

    退出码：0 成功 / 1 用户中止或参数不对 / 2 数据盘不可用

配置目录在哪儿
    源码仓库：      <仓库根>\\config
    安装后（PyInstaller onedir）：<安装目录>\\_internal\\config
        —— bll/config.py 用 Path(__file__).parents[1]/"config" 定位，冻结后 __file__
           落在 _internal 里，所以真配置也必须放 _internal\\config，不是安装根目录。
    本脚本会自己按上面两处探测；探不对就用 --config-dir 显式指定。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# 本机控制台通常是 GBK(936)。不强改编码（强改反而乱码），只让编不出来的字符降级成 ?，
# 避免向导因为一个偏僻字符直接 UnicodeEncodeError 崩掉。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

DEFAULT_DATA_ROOT = "D:/明之言ERPF系统_data"

LINE = "=" * 60
THIN = "-" * 60

# 已知 TODO(plant) 的填写说明。键 =(文件名, 点分键路径)。
# 找不到对应说明时回落到模板里那一行上方的注释，见 _describe_todo()。
TODO_HELP: dict[tuple[str, str], str] = {
    ("llm.yaml", "text.api_key"): (
        "DeepSeek 的 API Key（文本模型，日常对话与订单抽取都走它）。\n"
        "        申请：浏览器打开 https://platform.deepseek.com -> 注册/登录 ->\n"
        "              左侧「API keys」-> 「创建 API key」-> 复制 sk- 开头的那一串。\n"
        "        注意：key 只在创建时显示一次，当场复制好；账户要充值后才能真正调用。"
    ),
    ("llm.yaml", "vision.api_key"): (
        "阿里云百炼（dashscope）的 API Key（视觉模型，扫描件/图片料单抽取用）。\n"
        "        申请：浏览器打开 https://bailian.console.aliyun.com -> 用阿里云账号登录 ->\n"
        "              开通「百炼」服务 -> 右上角「API-KEY」-> 「创建我的 API-KEY」->\n"
        "              复制 sk- 开头的那一串。\n"
        "        注意：要在百炼控制台把 qwen3.8-max 模型开通/授权，否则调用会报没权限。\n"
        "              （2026-09-08 起文本与视觉同用 qwen3.8-max，它是多模态的；此前视觉是 qwen-vl-max。）"
    ),
    ("auth.yaml", "base_url"): (
        "公司统一账号服务地址（形如 http://账号服务器IP:8630）。\n"
        "        **只有 auth.yaml 里 enabled 改成 true（多人共用一台机、要限制低权限账号看价）\n"
        "        才需要填**。缺省 enabled: false 是单机模式、全功能可用，这条留着不管即可。\n"
        "        地址向管理员要，别自己猜。"
    ),
    ("auth.yaml", "cloud_secret"): (
        "本机离线验签密钥，由管理员在开通本厂时下发，必须和云端名册里本机那一行完全一致。\n"
        "        同上：enabled: false（单机模式）时不用填。\n"
        "        这是密钥，泄露等于别人能伪造本系统的登录令牌 ——\n"
        "        只填进 auth.yaml，不要贴进微信/邮件/工单，也不要截图。\n"
        "        填之前先确认 .gitignore 里有 config/auth.yaml 这一行。"
    ),
    ("dwg.yaml", "oda_converter_path"): (
        "ODA File Converter 主程序的完整路径（DWG <-> DXF 转换用）。\n"
        "        形如 C:/Program Files/ODA/ODAFileConverter 25.12.0/ODAFileConverter.exe\n"
        "        （路径里的反斜杠建议全换成正斜杠，或者整行用单引号包起来，免得 YAML 转义出错）\n"
        "        下载与装机步骤：见 docs\\CAD通道装机指引.md 第二节，那份文档写得更细。\n"
        "        暂时不用图纸功能的话，这条可以先放着不填，只是「图纸」页用不了。"
    ),
}

# 只匹配顶格的 data_root（模板里它是顶层键），避免误伤嵌套的同名键。
_DATA_ROOT_RE = re.compile(r"^(data_root\s*:\s*).*$", re.MULTILINE)
_KEY_RE = re.compile(r"^(\s*)([A-Za-z_][A-Za-z0-9_\-]*)\s*:(.*)$")


# --------------------------------------------------------------------------- 路径

def _script_base() -> Path:
    """本脚本所在目录的上一级：源码仓库里是仓库根，安装后是安装根。"""
    return Path(__file__).resolve().parents[1]


def _default_config_dir() -> Path:
    base = _script_base()
    for cand in (base / "config", base / "_internal" / "config"):
        if cand.is_dir():
            return cand
    return base / "config"


def _clean_path_text(raw: str) -> str:
    """洗一遍用户粘进来的路径文本。

    2026-08-27 实测踩坑：从网页/Word/PowerShell 管道里复制粘贴的路径，头上常挂着
    BOM(\\ufeff) 或零宽字符，肉眼完全看不出来，但会让路径变成相对路径，
    Path.resolve() 又会静默把它拼到当前工作目录上 —— 于是数据盘莫名其妙建到了程序目录里。
    所以这些不可见字符必须先洗掉，不能指望 strip()。
    """
    import os

    text = raw.strip().strip('"').strip("'").strip()
    # 全部写成 \u 转义：这些字符在编辑器里是隐形的，写字面量早晚会被谁不小心删掉。
    for ch in (
        "﻿",  # BOM / 零宽不断空格
        "​",  # 零宽空格
        "‎", "‏",  # 左右书写方向标记
        "‪", "‬",  # 方向嵌入/弹出（从资源管理器「复制地址」有时会带）
        "\xa0",  # 不断行空格（从网页复制常见）
    ):
        text = text.replace(ch, "")
    return os.path.expandvars(os.path.expanduser(text)).strip()


def _normalize(raw: str) -> Path:
    """用户输的路径 -> 绝对 Path。调用前请先用 _is_absolute_input() 挡掉相对路径。"""
    return Path(_clean_path_text(raw)).resolve()


def _is_absolute_input(raw: str) -> bool:
    """输入本身是不是带盘符/UNC 的完整路径（resolve 之前判，否则永远是 True）。"""
    text = _clean_path_text(raw)
    return bool(text) and Path(text).is_absolute()


# --------------------------------------------------------------------------- 数据盘

def _check_data_root(root: Path, verbose: bool) -> tuple[str | None, str | None]:
    """校验数据根目录。返回 (致命原因, 警告)，都是给用户看的中文；None 表示没有。"""
    anchor = root.anchor
    if not anchor:
        return f"「{root}」不是一个完整路径，请写成带盘符的形式，例如 D:/明之言ERPF系统_data。", None
    if not Path(anchor).exists():
        return (
            f"盘符 {anchor} 在这台机器上不存在。\n"
            "        请先确认数据盘已经接好、在「此电脑」里能看到，再填它的盘符。"
        ), None

    base = _script_base()
    warning: str | None = None
    if root == base or base in root.parents:
        return (
            f"「{root}」落在了程序目录里面（{base}）。\n"
            "        公司口径是业务数据必须放在仓库/安装目录之外的专门硬盘：\n"
            "        一来升级或卸载时容易被连带清掉，二来备份不好拷。请换一个位置。"
        ), None
    if root in base.parents:
        # 不拦，但要说一声：程序目录被包在数据根里，整目录备份会把程序也拷进去。
        warning = (
            f"程序目录 {base} 就在这个数据根目录下面。\n"
            "        不影响使用，但「整个目录拷走就是一份备份」时会把程序一起拷上，体积变大。\n"
            "        条件允许的话，数据盘另起一个专门子目录、或者干脆换一块盘更清爽。"
        )

    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        if verbose:
            print(f"        [--verbose] {exc!r}")
        return (
            f"建不出目录「{root}」。\n"
            "        常见原因：这个盘是只读的/是光驱或网络盘没连上/当前账号没有写权限。\n"
            "        可以先在资源管理器里手动建一下这个文件夹试试，或者换个盘。"
        ), None

    probe = root / ".erpf_write_probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        if verbose:
            print(f"        [--verbose] {exc!r}")
        return (
            f"目录「{root}」建出来了，但写不进去文件。\n"
            "        多半是权限问题：右键该文件夹 -> 属性 -> 安全，给当前账号「修改」权限；\n"
            "        或者换一个当前账号能写的位置。"
        ), None
    return None, warning


# --------------------------------------------------------------------------- 配置生成

def _write_data_root(path: Path, data_root: Path) -> bool:
    """把 app.yaml 里的 data_root 换成用户填的路径。返回是否真的替换到了。

    正斜杠形式写入：YAML 双引号字符串里的反斜杠是转义字符，"D:\\x" 会解析失败或走样。
    """
    text = path.read_text(encoding="utf-8")
    value = _slash(data_root)
    # 用函数做替换：replacement 字符串里的反斜杠会被 re 当转义，路径里正好有一堆。
    new_text, count = _DATA_ROOT_RE.subn(lambda m: f'{m.group(1)}"{value}"', text, count=1)
    if count:
        path.write_text(new_text, encoding="utf-8")
    return bool(count)


def _read_data_root(path: Path) -> str | None:
    m = _DATA_ROOT_RE.search(path.read_text(encoding="utf-8"))
    if not m:
        return None
    return m.group(0).split(":", 1)[1].strip().strip('"').strip("'") or None


def _slash(path: Path) -> str:
    """路径统一用正斜杠展示/写入，避免 YAML 双引号里的反斜杠被当成转义。"""
    return str(path).replace("\\", "/")


def _scan_todos(path: Path) -> list[tuple[str, int, str]]:
    """扫一份 yaml 里的 TODO(plant)，返回 [(点分键路径, 行号, 上方注释)]。

    按缩进维护键栈得到键路径。只看行内是否含 TODO(plant)，不解析也不打印任何其他值，
    所以不会把现场已填好的 key 带出来。
    """
    out: list[tuple[str, int, str]] = []
    stack: list[tuple[int, str]] = []
    last_comment = ""
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw.strip()
        if not stripped:
            last_comment = ""
            continue
        if stripped.startswith("#"):
            last_comment = stripped.lstrip("# ").strip()
            continue
        m = _KEY_RE.match(raw)
        if not m:
            continue
        indent, key, rest = len(m.group(1)), m.group(2), m.group(3)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if "TODO(plant)" in rest:
            out.append((".".join(k for _, k in stack), lineno, last_comment))
        last_comment = ""
    return out


def _describe_todo(filename: str, keypath: str, comment: str) -> str:
    help_text = TODO_HELP.get((filename, keypath))
    if help_text:
        return help_text
    if comment:
        return f"模板里的说明是：{comment}\n        具体填什么请问开发同事，别猜着填。"
    return "模板里没写说明，请问开发同事该填什么，别猜着填、更别填占位数字。"


# --------------------------------------------------------------------------- 主流程

_NOT_ABSOLUTE = (
    "请写完整路径，要带盘符。\n"
    "        对：D:/明之言ERPF系统_data        错：明之言ERPF系统_data、.\\data\n"
    "        写成相对路径的话，数据会落到当前目录下面，多半就是程序目录，那是不允许的。"
)


def _ask_data_root(assume_yes: bool, cli_value: str | None) -> str:
    """返回用户给的数据盘路径**原文**（还没转成 Path，绝对性交给 main 判）。"""
    if cli_value:
        return cli_value
    if assume_yes:
        print(f"  --yes 模式，数据盘用缺省值：{DEFAULT_DATA_ROOT}")
        return DEFAULT_DATA_ROOT
    print("  数据盘用来放数据库和原始单据归档，建议单独一块硬盘，不要跟系统盘混。")
    print("  这个目录以后要定期整体备份，选一个好找、空间够的位置。")
    print(f"  直接回车 = 用缺省值 {DEFAULT_DATA_ROOT}")
    while True:
        try:
            raw = input("  数据盘路径> ").strip() or DEFAULT_DATA_ROOT
        except (EOFError, KeyboardInterrupt):
            print("\n  已取消，没有改动任何文件。")
            raise SystemExit(1) from None
        if _is_absolute_input(raw):
            return raw
        print(f"  {_NOT_ABSOLUTE}")  # 交互模式下重问，不用退出重跑


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="first_run_setup.py",
        description="明之言ERPF系统 首次运行配置向导",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--yes", "-y", action="store_true",
                        help="非交互模式，全部用缺省值（装机批处理调用）")
    parser.add_argument("--data-root", default=None,
                        help=f"直接指定数据根目录，跳过提问（缺省 {DEFAULT_DATA_ROOT}）")
    parser.add_argument("--config-dir", default=None,
                        help="配置目录。默认自动探测：源码为 <仓库根>/config，"
                             "安装后为 <安装目录>/_internal/config")
    parser.add_argument("--verbose", action="store_true",
                        help="出错时额外打印技术细节（给开发排查用）")
    args = parser.parse_args(argv)

    print(LINE)
    print(" 明之言ERPF系统 首次运行配置向导")
    print(LINE)
    print()

    config_dir = _normalize(args.config_dir) if args.config_dir else _default_config_dir()
    if not config_dir.is_dir():
        print(f"【失败】找不到配置目录：{config_dir}")
        print("        源码仓库里它应该是 <仓库根>\\config；")
        print("        安装之后它应该是 <安装目录>\\_internal\\config。")
        print("        用 --config-dir 显式指定一下，例如：")
        print('        python first_run_setup.py --config-dir "C:/Program Files/明之言ERPF系统/_internal/config"')
        return 1
    print(f"  配置目录：{config_dir}")
    print()

    templates = sorted(config_dir.glob("*.example.yaml"))
    if not templates:
        print(f"【失败】{config_dir} 里一个 *.example.yaml 模板都没有，装机包可能不完整。")
        print("        请找开发同事重新出一份安装包。")
        return 1

    # ---- 1/4 数据盘 -------------------------------------------------------
    print("[1/4] 数据盘")
    raw_root = _ask_data_root(args.yes, args.data_root)
    if not _is_absolute_input(raw_root):
        # 只有 --data-root / --yes 这类非交互路径会走到这里；交互模式已经在提问时重问过了。
        print()
        print(f"【失败】数据盘路径不对：{_NOT_ABSOLUTE}")
        print("        配置文件一个都没动。")
        return 2
    data_root = _normalize(raw_root)
    reason, warning = _check_data_root(data_root, args.verbose)
    if reason:
        print()
        print(f"【失败】数据盘不可用：{reason}")
        print("        配置文件一个都没动，解决后重新跑一遍即可。")
        return 2
    if warning:
        print(f"  【提醒】{warning}")
    archive = data_root / "archive"
    try:
        archive.mkdir(parents=True, exist_ok=True)
    except OSError:
        archive = None  # 不致命，程序首次归档时自己会建
    print(f"  已确认可用：{data_root}")
    if archive:
        print(f"  已建好归档目录：{archive}")
    print()

    # ---- 2/4 铺配置 -------------------------------------------------------
    print("[2/4] 生成配置文件（已存在的一律跳过，不覆盖）")
    created: list[Path] = []
    skipped: list[Path] = []
    for tpl in templates:
        target = config_dir / tpl.name.replace(".example.yaml", ".yaml")
        if target.exists():
            skipped.append(target)
            print(f"  跳过  {target.name:<26} 已存在，保留现场配置不动")
            continue
        target.write_text(tpl.read_text(encoding="utf-8"), encoding="utf-8")
        created.append(target)
        print(f"  生成  {target.name:<26} 来自 {tpl.name}")

    app_yaml = config_dir / "app.yaml"
    if app_yaml in created:
        if _write_data_root(app_yaml, data_root):
            print(f"  写入  app.yaml 的 data_root = {_slash(data_root)}")
        else:
            print("  注意  app.yaml 里没找到 data_root 这一行，需要手工加上：")
            print(f'        data_root: "{_slash(data_root)}"')
    elif app_yaml.exists():
        current = _read_data_root(app_yaml)
        print("  注意  app.yaml 是本来就有的，没有动它的 data_root。")
        print(f"        它现在指向：{current or '（没写 data_root）'}")
        if current and _normalize(current) != data_root:
            print(f"        跟你这次填的 {data_root} 不一致。")
            print("        要改的话请手工编辑 app.yaml，改完保存即生效（程序不缓存配置）。")
    print()

    # ---- 3/4 待填清单 -----------------------------------------------------
    print("[3/4] 还需要人工填的占位（TODO(plant)）")
    total = 0
    for target in sorted(set(created) | set(skipped)):
        try:
            todos = _scan_todos(target)
        except OSError:
            print(f"  {target.name} 读不了，跳过检查。")
            continue
        if not todos:
            continue
        print(f"  {THIN}")
        print(f"  文件：{target}")
        for keypath, lineno, comment in todos:
            total += 1
            print(f"    - 键：{keypath}   （第 {lineno} 行）")
            print(f"        {_describe_todo(target.name, keypath, comment)}")
    if total == 0:
        print("  没有待填项，全部配置已就绪。")
    else:
        print(f"  {THIN}")
        print(f"  合计 {total} 处需要人工填写。用记事本打开上面列的文件，")
        print("  把引号里的 TODO(plant) 换成真值，保存即可（程序每次用配置都现读，不用重启）。")
        print("  填不上来的先留着，只是对应功能用不了，不影响其他页面。")
    print()

    # ---- 4/4 下一步 -------------------------------------------------------
    print("[4/4] 下一步")
    llm_yaml = config_dir / "llm.yaml"
    if llm_yaml.exists():
        try:
            if re.search(r"^mock\s*:\s*true\s*$", llm_yaml.read_text(encoding="utf-8"), re.MULTILINE):
                print("  llm.yaml 现在是 mock: true（离线演示模式，全程不联网、返回固定样例）。")
                print("  两个 api_key 填好之后，把这一行改成 mock: false 才会真的调模型。")
        except OSError:
            pass
    print("  1) 填完上面的 TODO(plant)；")
    print("  2) 跑一次离屏自检确认能起来：ERPF.exe --selftest（源码环境用 python main.py --selftest）；")
    print("  3) 打开程序，八个页面都点一遍，再导一份料单跑核对；")
    print(f"  4) 把数据盘 {data_root} 纳入日常备份 —— 整个目录拷走就是一份完整备份。")
    print("  详细验收步骤见 docs\\装机与部署.md。")
    print()
    print(LINE)
    print(" 配置向导完成。")
    print(LINE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
