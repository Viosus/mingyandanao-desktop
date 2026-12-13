"""打包配置的护栏测试：模板要打全，真配置绝不能打进去。

背景（2026-08-27 两次踩坑，见 ERPF.spec 文件头）：
1. 逐个列 example 文件名 → 新增模板时漏掉，漏 prompt_chat.md 会让对话质量静默劣化；
2. 改成整目录打包 → 把开发机上带 API Key 的 config/llm.yaml 打进了安装包（当场抓到）。
本测试同时锁住这两头：既要覆盖全部模板，又不许出现真配置。
"""

from __future__ import annotations  # Win7 那套 Python 3.8 也要跑这一份：注解里的 list[str] 不在运行时求值

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SPEC = ROOT / "ERPF.spec"
CONFIG_DIR = ROOT / "config"
# 「包里有没有真配置 / key」「模板齐不齐」的判据只此一份，在 tools/verify_dist.py（2026-10-04 挪过去）。


def _spec_text() -> str:
    return SPEC.read_text(encoding="utf-8")


def _spec_code_lines() -> str:
    """spec 的非注释行（踩坑说明里会引用反例写法，不能算命中）。"""
    return "\n".join(
        line for line in _spec_text().splitlines()
        if not line.lstrip().startswith("#")
    )


def test_spec_never_packs_config_directory_wholesale() -> None:
    """禁止整目录打包 config——构建机上可能存在带 key 的真配置。"""
    assert '("config", "config")' not in _spec_code_lines(), (
        "不能整目录打包 config：开发机上的 config/llm.yaml 含 API Key，会被打进安装包"
    )


def test_spec_uses_glob_for_templates() -> None:
    """用通配符收全部模板，避免新增模板时漏打。"""
    text = _spec_text()
    assert "config/*.example.yaml" in text


#: 打包清单要列文件的四处：两份 spec 的 datas、两份安装脚本的 [Files]
_PACK_LISTS = (ROOT / "ERPF.spec", ROOT / "ERPF_win7.spec",
               ROOT / "installer" / "erpf.iss", ROOT / "installer" / "erpf_win7.iss")


def test_spec_includes_prompt_files_by_glob() -> None:
    """提示词按 `config/prompt_*.md` 通配打包，四处清单都是。

    2026-09-16 发 0.6.11 前审出：`prompt_chat.md` 按名单列着，新加的 `prompt_check_ai.md`
    四处都漏了，包里没有它，装出来的 AI 核对只剩内置的一句话兜底——全套测试与离屏自检全绿。
    与 08-27「逐个列 example 文件名会漏」是同一个教训，yaml 当时改了通配、md 没改。
    """
    for path in _PACK_LISTS:
        text = path.read_text(encoding="utf-8-sig")
        assert "prompt_*.md" in text, f"{path.name} 里提示词没有按 prompt_*.md 通配打包"
        assert "prompt_chat.md" not in "\n".join(
            line for line in text.splitlines()
            if not line.lstrip().startswith(("#", ";"))), \
            f"{path.name} 还在按文件名单列 prompt_chat.md（该走通配）"


def test_every_prompt_file_would_be_packed() -> None:
    """仓库 config 下的每一份提示词都要能被 `prompt_*.md` 通配覆盖到——起名跑偏就漏打。"""
    prompts = sorted(p.name for p in CONFIG_DIR.glob("*.md"))
    assert "prompt_chat.md" in prompts and "prompt_check_ai.md" in prompts
    for name in prompts:
        assert name.startswith("prompt_") and name.endswith(".md"), \
            f"config/{name} 不匹配 prompt_*.md，不会进安装包"


def test_every_template_would_be_packed() -> None:
    """仓库里每个 *.example.yaml 都能被 spec 的通配符覆盖到。"""
    templates = sorted(p.name for p in CONFIG_DIR.glob("*.example.yaml"))
    assert templates, "config 下应当有模板文件"
    # 通配符 config/*.example.yaml 天然覆盖全部；这里断言命名规范没跑偏
    for name in templates:
        assert name.endswith(".example.yaml"), name


def test_real_config_is_gitignored() -> None:
    """真配置必须被 git 忽略、模板必须能进 git——直接问 git，不猜 .gitignore 写法。

    llm.yaml 有 API Key、auth.yaml 有 cloud_secret，漏一个就是密钥进版本库。
    """
    import subprocess

    def ignored(path: str) -> bool:
        r = subprocess.run(["git", "check-ignore", "-q", path],
                           cwd=str(ROOT), capture_output=True)
        return r.returncode == 0

    for name in ("config/llm.yaml", "config/auth.yaml", "config/app.yaml",
                 "config/dwg.yaml", "config/check_rules.yaml", "config/remark_slots.yaml",
                 "config/db.yaml"):          # 2026-09-05：公司数据库口令
        assert ignored(name), f"{name} 必须被 git 忽略（可能含密钥）"

    # 模板反过来必须能提交，否则新机器拿不到配置样板
    for name in ("config/llm.example.yaml", "config/auth.example.yaml",
                 "config/app.example.yaml", "config/prompt_chat.md"):
        assert not ignored(name), f"{name} 是模板，不该被忽略"


#: 两个变体的程序包目录（2026-10-04 起两份都查；原先只查 Win10 那份的模板）
_DISTS = {"win10": ROOT / "dist" / "ERPF", "win7": ROOT / "dist" / "ERPF-win7"}


def _fresh_dist(variant: str) -> Path:
    """磁盘上那份 dist 是不是**这一个提交**打的；不是就跳过（2026-10-04 F4-9）。

    原先这两条对着磁盘上随便哪一份旧 dist 比：每加一份模板或提示词，全套测试就红到下次重打包
    （0.6.12 / 0.10.0 / 0.11.0 三次发版记录里都写着「这条红是预期的」），红成了常态，人就学会了
    不看红。判据本身没丢：挪进了 `tools/verify_dist.py`（每次打完包对着刚打的包跑，发布那一侧
    认它写的检查戳），这里只在 dist 恰好就是 HEAD 打的时候顺手再查一遍。
    """
    from tools import verify_dist

    dist = _DISTS[variant]
    try:
        built = str(verify_dist.read_build_info(dist).get("git_head") or "")
    except (OSError, ValueError):
        pytest.skip(f"没有 {variant} 的程序包（或读不出 build_info）：打包后由 tools/verify_dist.py 查")
    head = verify_dist._git(ROOT, "rev-parse", "HEAD")
    if not verify_dist.same_commit(built, head):
        pytest.skip(f"dist/{dist.name} 是 {built or '未知提交'} 打的，不是 HEAD：打包后由 tools/verify_dist.py 查")
    return dist


@pytest.mark.parametrize("variant", sorted(_DISTS))
def test_built_package_has_no_api_key(variant) -> None:
    """已构建的包里不许出现真配置与任何 API Key（2026-08-27 事故）。判据在 verify_dist，只此一份。"""
    from tools import verify_dist

    # 不看是不是 HEAD 打的（2026-10-04 复核）：密钥扫描与提交无关，磁盘上有哪份旧包就扫哪份——
    # 只有模板那条才需要「dist 就是 HEAD 打的」（拿这棵树的模板去比旧包没有意义）。
    dist = _DISTS[variant]
    if not dist.is_dir():
        pytest.skip(f"没有 {variant} 的程序包")
    assert not verify_dist.real_config_leaks(dist), "包内混入了真配置"
    assert not verify_dist.key_leaks(dist), "包内文件含 API Key"


def test_nothing_under_dist_has_a_key() -> None:
    """dist/ 下面不管哪个目录（两个变体之外的旧包、手工拷出来的副本）都不许有 key 形态。"""
    from tools import verify_dist

    if not (ROOT / "dist").is_dir():
        pytest.skip("没有 dist/")
    assert not verify_dist.key_leaks(ROOT / "dist"), "dist/ 下有文件含 API Key"


@pytest.mark.parametrize("variant", sorted(_DISTS))
def test_built_package_has_all_templates(variant) -> None:
    """已构建的包里模板、提示词、单据原版要齐（两个变体都查）。判据在 verify_dist，只此一份。"""
    from tools import verify_dist

    dist = _fresh_dist(variant)
    assert not verify_dist.missing_templates(dist, ROOT)


def _fake_dist(root: Path) -> Path:
    """一份最小的假程序包：照源码树把该进包的全放进去。"""
    from tools import verify_dist

    dist = root / "ERPF"
    for rel in verify_dist.expected_packed_files(ROOT):
        dst = dist / "_internal" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"x")
    return dist


def test_verify_dist_catches_real_config_and_keys(tmp_path) -> None:
    """判据本身每次都测（不依赖磁盘上有没有 dist）：真配置、任何文本里的 key 形态都抓得到。"""
    from tools import verify_dist

    dist = _fake_dist(tmp_path)
    assert not verify_dist.real_config_leaks(dist) and not verify_dist.key_leaks(dist)
    (dist / "_internal" / "config" / "llm.yaml").write_text("api_key: x\n", encoding="utf-8")
    assert verify_dist.real_config_leaks(dist) == ["llm.yaml"]
    deep = dist / "_internal" / "somepkg" / "notes.txt"
    deep.parent.mkdir(parents=True)
    deep.write_text("key = sk-" + "0123456789abcdef" * 2 + "\n", encoding="utf-8")
    assert verify_dist.key_leaks(dist) == ["_internal/somepkg/notes.txt"]


def test_verify_dist_catches_a_missing_template_or_prompt(tmp_path) -> None:
    """少一份模板、少一份提示词、少一份单据原版都要点名（0.6.11 漏 prompt_check_ai.md 那一类）。"""
    from tools import verify_dist

    dist = _fake_dist(tmp_path)
    assert verify_dist.missing_templates(dist, ROOT) == []
    expected = verify_dist.expected_packed_files(ROOT)
    assert "config/prompt_chat.md" in expected and "templates/工程玻璃定作加工合同.docx" in expected
    assert any(r.endswith(".example.yaml") for r in expected)
    for rel in ("config/prompt_check_ai.md", "templates/工程玻璃定作加工合同.docx"):
        (dist / "_internal" / rel).unlink()
    assert verify_dist.missing_templates(dist, ROOT) == ["config/prompt_check_ai.md",
                                                         "templates/工程玻璃定作加工合同.docx"]


def test_contract_template_is_shipped_and_packed() -> None:
    """合同 Word 模板进 git、进安装包：仓库里有文件，spec 里有通配符。"""
    assert (ROOT / "templates" / "工程玻璃定作加工合同.docx").is_file()
    assert "templates/*.docx" in _spec_text()


# ---------------------------------------------------------------- 只发该发的（2026-09-08）

ISS = ROOT / "installer" / "erpf.iss"
DOCS = ROOT / "docs"

#: 客户机器上该有的文档；其余 docs/*.md 一律是内部资料，不打包
CUSTOMER_DOCS = ("使用手册.md", "装机与部署.md", "CAD通道装机指引.md")
#: 明确不许进安装包的内部文档
INTERNAL_DOCS = ("发版与运维.md", "锦绣前程综合管理系统_结构说明.md", "工厂考察答案_修改需求映射.md")


def _iss_code_lines() -> str:
    """erpf.iss 的非注释行（注释里会引用反例写法，不能算命中）。"""
    return "\n".join(line for line in ISS.read_text(encoding="utf-8-sig").splitlines()
                     if not line.lstrip().startswith(";"))


def test_engineering_notes_are_not_packed() -> None:
    """CLAUDE.md / CONVENTIONS.md 不进安装包。

    那是工程口径（库账号、共库名、授权范围、财务数据外发的拍板留档、成本模型内部口径），
    装到厂里机器上没有任何用途，纯增暴露面；运行时也从来没有按路径读过它们。
    """
    code = _spec_code_lines()
    for name in ("CLAUDE.md", "CONVENTIONS.md"):
        assert f'("{name}"' not in code, f"{name} 不该打进安装包"


def test_installer_lists_docs_explicitly() -> None:
    """安装脚本不许再用 `docs\\*.md` 通配——那会把内部文档一起发给客户。"""
    code = _iss_code_lines()
    assert r"..\docs\*.md" not in code, (
        "不能用 docs\\*.md 通配打包：docs 下混着发版运维、共库结构等内部资料"
    )
    for name in CUSTOMER_DOCS:
        assert name in code, f"安装包里少了该给客户的文档：{name}"
    for name in INTERNAL_DOCS:
        assert name not in code, f"内部文档不该进安装包：{name}"


def test_customer_docs_all_exist() -> None:
    """显式列出来的三份文档必须真在仓库里（列错名字会让 ISCC 编译失败）。"""
    for name in CUSTOMER_DOCS:
        assert (DOCS / name).is_file(), f"erpf.iss 列了 docs/{name}，但仓库里没有这个文件"


#: 只该内部看的东西。凑齐这几样 + 一个口令，就能替换下载页上的安装包、或者对库账号爆破。
_INTERNAL_TOKENS = ("/opt/erpf", "annot_deploy_key", "erpf_app", "glassauth", "jxqchrm2026",
                    "root@", "oceanjacy")   # oceanjacy：一家厂若依那套的公共读桶（2026-10-04 放行审）

#: 唯一的例外：账号服务地址。客户机器**必须**够得着它才登得上（登录之前什么配置都还没有），
#: 而它本来就挂着免登录下载页，不是秘密。只许出现在 auth.example.yaml 的 base_url。
#: 2026-09-25（改版 P8a）加第二处 brain.example.yaml：「客户」「会话记录」两页的数据在明言大脑手机版
#: 服务器上，那是**同一台主机**的 /sales 路径（手机端装机时人人都要填的地址），客户机器同样必须够得着；
#: 那份模板里没有任何账号、口令或目录，主机另有代码级白名单（auth_provision.base_url_allowed）把关。
_ADDRESS_OK_IN = {"auth.example.yaml", "brain.example.yaml"}


def _without_base_url_line(text: str) -> str:
    """摘掉顶格的 `base_url:` 那一行之后剩下的内容（2026-09-25 复核 R3#9）。

    例外只放行**那一行**：只按文件名放行等于整份文件里写多少遍地址都行——注释里再点一遍
    「服务器在某某地址」，就又成了一份随包发出去的内部说明。
    """
    return "\n".join(line for line in text.splitlines() if not line.startswith("base_url:"))


def _address_offense(name: str, text: str) -> str:
    """这份随包文件里服务器地址出现得对不对；对返回空串，不对返回原因。"""
    if "106.15.230.133" not in text:
        return ""
    if name not in _ADDRESS_OK_IN:
        return f"服务器地址（只允许出现在 {_ADDRESS_OK_IN} 的 base_url 那一行）"
    if "106.15.230.133" in _without_base_url_line(text):
        return "服务器地址出现在 base_url 那一行之外（注释里也不行）"
    return ""


def test_the_address_exception_covers_only_the_base_url_line() -> None:
    """放行的只是 base_url 那一行：同一份模板的注释里再写一遍地址照样拦（R3#9）。"""
    ok = 'base_url: "http://106.15.230.133/sales"\ntimeout:\n  read_s: 20\n'
    assert _address_offense("brain.example.yaml", ok) == ""
    in_comment = "# 服务器在 106.15.230.133，别外传\n" + ok
    assert _address_offense("brain.example.yaml", in_comment)
    indented = 'meetings:\n  base_url: "http://106.15.230.133/x"\n'      # 不是顶格那一行也不放行
    assert _address_offense("brain.example.yaml", indented)
    assert _address_offense("llm.example.yaml", ok)                          # 名单外的文件一行都不行


def _shipped_text_files() -> list:
    """**真正会装到客户机器上的**每一份文本文件。

    判据不是"我觉得哪些会发"，而是照着两个安装脚本的 [Files] 段与 spec 的 datas 列的：
    config/*.example.yaml + config/prompt_*.md + 显式列出的那三份 docs。
    """
    out = [p for p in sorted((ROOT / "config").glob("*.example.yaml"))]
    out += sorted((ROOT / "config").glob("prompt_*.md"))
    out += [DOCS / name for name in ("使用手册.md", "装机与部署.md", "CAD通道装机指引.md")]
    out += [ROOT / "tools" / "first_run_setup.py"]   # 两份 iss 都把装机向导装进 {app}\tools（2026-10-04 放行审）
    return [p for p in out if p.is_file()]


def test_shipped_files_have_no_internal_infrastructure() -> None:
    """**随包发出去的每一份文本**里都不许出现发版服务器、私有配置目录、共库名与库账号名。

    2026-09-08 第一版只扫 `docs/装机与部署.md` 一份——那几节当时刚从它里面拆去
    `docs/发版与运维.md`（不打包），护栏就照着那一份写了。
    2026-09-15 放行前审查出**同一批词从 config 模板那条路照样进了每一台工厂机器**：
    装好的机器上 `_internal/config/paths.example.yaml` 里逐字写着
    「例：root@<发版服务器IP>」「例：/opt/erpf/dist」，llm 模板里写着密钥存在
    `/opt/erpf/private/llm.yaml`，db 模板里写着共库叫什么、应用账号叫什么。
    任何能打开记事本的人一次就读全「往哪台机器、用哪个账号传安装包」和「爆破哪个库账号」。
    在产物里实见（dist/ERPF/_internal/config/ 与 Win7 那份都有），而全套测试与离屏自检全绿
    ——因为没有任何一条断言看过随包发出去的模板正文。
    **所以这条测试的射程必须是「会发出去的全部文件」，不是某一份**。
    新增随包文件时，把它加进 `_shipped_text_files()`。
    """
    offenders = []
    for path in _shipped_text_files():
        text = path.read_text(encoding="utf-8")
        for token in _INTERNAL_TOKENS:
            if token in text:
                offenders.append(f"{path.name}: {token}")
        why = _address_offense(path.name, text)
        if why:
            offenders.append(f"{path.name}: {why}")
    assert not offenders, (
        "这些会装到客户机器上的文件里有只该内部看的信息：" + chr(10) + "  "
        + (chr(10) + "  ").join(offenders))


def test_the_shipped_file_list_is_not_silently_short() -> None:
    """护栏自身别缩水：config 下每一份 *.example.yaml 都要在射程里。

    上一版的毛病不是判据错，是**射程只有一份文件**。这条盯着射程本身。
    """
    listed = {p.name for p in _shipped_text_files()}
    for tpl in (ROOT / "config").glob("*.example.yaml"):
        assert tpl.name in listed, f"{tpl.name} 会随包发出去，却不在护栏的射程里"


#: 见过的厂名 / 客户名 / 公司标识（2026-09-28 用户：「这个软件不只是给锦绣前程用的，注意写死的
#: 内容的边界，不能影响到别的公司使用」）。**这只是回归护栏**：名单只收查到过的名字，拦的是它们
#: 再被写回随包文件；名单外的新客户它拦不住，往随包文件里加字时仍要问一句「这是不是只对一家厂成立」。
_ONE_FACTORY_WORDS = ("锦绣", "jxqc", "冠鲁", "金昌达", "沐鑫", "格拉斯", "米兰之窗", "保建", "海兴",
                      "江河", "沧州", "青县", "武清",
                      # 2026-11-27 正式版清查：formats.example.yaml 的注释里查到的（比对组的客户、聊天发言人）
                      "miumiu", "代丽", "肖文", "新华强",
                      # 2026-12-02 手画图转绘：第一家的绘图标准只属于那一家，不进随包文件
                      "中融",
                      # 2026-12-12 订单包与联动调价：那一家的总包、项目只属于那一家（提示词里原先写着它们）
                      "五局", "中建", "正奇")
#: 手机号，与「四位一组」写法的银行账号
_PRIVATE_NUMBER_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)|\d{4} \d{4} \d{4}")


def test_shipped_text_names_no_particular_factory_or_customer() -> None:
    """随包发出去的文本不写某一家厂、某一家客户的名字、电话、账号。

    这些文件装到**每一家**用这个软件的厂的机器上：提示词发给模型、模板注释有人读、手册有人照着做。
    写着一家厂的名字，别的厂出的单据、读到的说明就带着它（原先 `ai_form._DOC_ZH` 把订单叫
    「锦绣前程玻璃有限责任公司订单」，别的厂转订单模型看到的也是这句）。一家厂自己的东西放公司知识
    （公司库）或数据盘上的本机文件；印在单据上的厂名、户头、话术放本厂资料（`bll/company.py`，
    按公司下发）。`templates/` 那几份单据模板另有一条（下一条用例）。
    """
    offenders = []
    for path in _shipped_text_files():
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            hit = next((w for w in _ONE_FACTORY_WORDS if w in line), "")
            if not hit:
                m = _PRIVATE_NUMBER_RE.search(line)
                hit = m.group(0) if m else ""
            if hit:
                offenders.append(f"{path.name}:{i}: {hit}")
    assert not offenders, (
        "这些随包文件里写着某一家厂或客户的东西（别的公司装上也带着）：" + chr(10) + "  "
        + (chr(10) + "  ").join(offenders))


#: 员工姓名与登录账号（2026-10-04 发 0.13.0 前的放行审）：ERPF.exe 没开 optimize，文档串原样编进包里，
#: 下载页上谁都能解出来——写在文档串里的「姓名（账号）」等于把账号服务的登录名公之于众。
#: 随包的文本与编译进包的字符串（文档串也是字符串常量）一律不许出现；例子用「姓名（账号）」「某某」。
_PEOPLE = ("czzyf", "czzhy", "czlq", "张永斐", "张浩雨", "张浩宇", "李群")
#: 编译进包的字符串里也不许出现的：某一家厂的桶名（2026-10-04 从 blobs 的文档串里拿掉的那一个）。
#: `_INTERNAL_TOKENS` 别的几项（库账号名、私有目录……）现在还躺在一批文档串里，要等 optimize=2 那一笔一起清，
#: 不在这里一刀切——切了当场红一片，红成了常态就没人看了。
_CODE_STRING_TOKENS = ("oceanjacy",)


def test_shipped_text_and_code_strings_name_no_staff_or_accounts() -> None:
    import ast

    offenders = []
    for path in _shipped_text_files():
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            hit = next((w for w in _PEOPLE if w in line), "")
            if hit:
                offenders.append(f"{path.name}:{i}: {hit}")
    sources = [ROOT / "main.py"] + [p for base in ("bll", "activity", "ui", "schemas", "packaging/win7")
                                    for p in sorted((ROOT / base).rglob("*.py"))]
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                hit = next((w for w in _PEOPLE + _CODE_STRING_TOKENS if w in node.value), "")
                if hit:
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}: {hit}")
    assert not offenders, "这些随包的文本 / 编译进包的字符串里写着员工姓名或登录账号：" + chr(10) + "  " + (
        chr(10) + "  ").join(offenders)


def test_compiled_strings_name_no_particular_customer() -> None:
    """编译进程序的字符串常量（**不算文档串**：打包时 `tools/strip_docstrings.py` 剥掉了；注释从不编译）不写某一家客户的名字。

    2026-11-27 正式版清查查到两处：明言AI 一个工具的说明里拿「沐鑫 9.16」举例、填表提示词里拿「送货新华强工厂」举例
    ——这两句发给模型，也原样编进下载页上谁都下得到的安装包。例子一律写「某某」。
    """
    import ast

    offenders = []
    sources = [ROOT / "main.py"] + [p for base in ("bll", "activity", "ui", "schemas")
                                    for p in sorted((ROOT / base).rglob("*.py"))]
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = set()
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and body \
                    and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docs.add(id(body[0].value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                hit = next((w for w in _CUSTOMER_WORDS if w in node.value), "")
                if hit:
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno}: {hit}")
    assert not offenders, "这些编译进包的字符串里写着某一家客户的名字：" + chr(10) + "  " + (
        chr(10) + "  ").join(offenders)


#: 上面那条用例查的：只收客户的名字（本厂的厂名、地名另有用处——本厂资料、地名表）
_CUSTOMER_WORDS = ("冠鲁", "金昌达", "沐鑫", "格拉斯", "米兰之窗", "保建", "海兴", "武清", "miumiu", "代丽", "肖文", "新华强")


#: 单据模板上一串十位以上的数字，只可能是某一家的账号、行号、电话——模板里一个都不该有
_LONG_NUMBER_RE = re.compile(r"(?<!\d)\d{10,}(?!\d)|(?<!\d)0\d{2,3}-\d{7,8}(?!\d)")


def _template_texts(path: Path) -> list[str]:
    """一份单据模板上**印出来的字**（xlsx 逐格、docx 逐段 + 表格 + 页眉页脚）。"""
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(str(path))
        try:
            return [str(c.value) for ws in wb.worksheets for row in ws.iter_rows()
                    for c in row if isinstance(c.value, str)]
        finally:
            wb.close()
    import docx

    doc = docx.Document(str(path))
    out = [p.text for p in doc.paragraphs]
    out += [c.text for t in doc.tables for r in t.rows for c in r.cells]
    for section in doc.sections:
        for part in (section.header, section.footer):
            out += [p.text for p in part.paragraphs]
    return out


def test_shipped_templates_name_no_particular_factory() -> None:
    """随包发的单据模板（`templates/`）上不许印某一家厂的厂名、地址、电话、开户行、账号。

    2026-09-28 之前加工承揽合同、Word 大合同、订单、订货明细四份模板把原版那家厂的这些东西
    直接印在格子里——换一家厂装上，导出的合同落款与**收款账号**都是那家的。用户拍板
    「现在就做」之后改成 `{{company_*}}` 占位格，由本厂资料（`bll/company.py`，按公司下发）填。
    """
    pytest.importorskip("openpyxl")
    pytest.importorskip("docx")
    offenders = []
    for path in sorted((ROOT / "templates").iterdir()):
        if path.suffix.lower() not in (".xlsx", ".docx"):
            continue
        for text in _template_texts(path):
            hit = next((w for w in _ONE_FACTORY_WORDS if w in text), "")
            if not hit:
                m = _PRIVATE_NUMBER_RE.search(text) or _LONG_NUMBER_RE.search(text)
                hit = m.group(0) if m else ""
            if hit:
                offenders.append(f"{path.name}: {hit}")
    assert not offenders, (
        "这些随包发的单据模板上印着某一家厂的东西（别的公司导出的单据也带着）：" + chr(10) + "  "
        + (chr(10) + "  ").join(dict.fromkeys(offenders)))


def test_release_ops_doc_exists_and_is_internal() -> None:
    """内部运维文档在仓库里、且自己写明不随安装包发布。"""
    text = (DOCS / "发版与运维.md").read_text(encoding="utf-8")
    assert "不随安装包发布" in text
    assert "106.15.230.133" in text, "发版服务器口径应当留在这份内部文档里"


# ---------------------------------------------------------------- 发布闸门（2026-09-08）

def test_spec_writes_build_info() -> None:
    """spec 要把 build_info.json 打进包，publish_release 靠它判断包干不干净。"""
    code = _spec_code_lines()
    assert '("build/build_info.json", ".")' in code
    assert "build_info" in code


def test_publish_refuses_when_build_info_is_missing(tmp_path, monkeypatch) -> None:
    """闸门 fail-closed：读不到构建信息一律拒发，绝不默认放行。"""
    from tools import publish_release

    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    ok, reasons = publish_release.check_build_is_publishable()
    assert not ok and reasons
    assert any("构建信息" in r or "build_info" in r for r in reasons)


def test_publish_refuses_when_build_was_dirty(tmp_path, monkeypatch) -> None:
    """构建那一刻树是脏的 → 拒发（包里可能夹带别人没提交的改动）。"""
    import json

    from tools import publish_release

    info = tmp_path / "dist" / "ERPF" / "_internal"
    info.mkdir(parents=True)
    (info / "build_info.json").write_text(
        json.dumps({"version": "9.9.9", "built_at": "2026-09-08T12:00:00",
                    "git_head": "abc1234", "clean": False}),
        encoding="utf-8")
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    ok, reasons = publish_release.check_build_is_publishable()
    assert not ok
    assert any("不干净" in r for r in reasons)


# ---------------------------------------------------------------- 安装包瘦身（2026-10-04）
# 用户「现在重点关注桌面端应用瘦身问题」。两份 spec 排掉开发包与用不上的 Qt / 编解码，
# Analysis 之后按包内路径再删一层；安装脚本点名删掉老机器上残留的那些文件。
# 这几条盯的是「以后有人改一边忘了另一边」与「删过头」。

import ast  # noqa: E402
import fnmatch  # noqa: E402

WIN7_SPEC = ROOT / "ERPF_win7.spec"
ISS_WIN7 = ROOT / "installer" / "erpf_win7.iss"

#: 两份 spec 都必须排掉的模块（开发 / 测试包、setuptools 运行时 hook 的源头、用不上的编解码与扩展）
_BOTH_EXCLUDES = ("pygments", "httpx._main", "_pytest", "pytest", "pluggy", "iniconfig",
                  "setuptools", "pkg_resources", "_distutils_hack", "distutils", "tomli",
                  "pydantic.mypy", "pydantic.v1.mypy", "PIL._avif", "PIL.ImageTk",
                  "lxml.objectify", "lxml.html", "lxml.isoschematron")
#: 绝不能排的：标准库 html 界面在用；docx / openpyxl / xlrd 靠 lxml.etree；Win7 的 cryptography 靠 cffi
_NEVER_EXCLUDE = ("html", "lxml", "lxml.etree", "cffi", "PIL", "numpy", "cv2", "pydantic", "httpx")


def _spec_literals(path: Path) -> dict:
    """spec 顶层那几张字面量表（_EXCLUDES / _SLIM_* / _MUST_KEEP）。"""
    out = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in ("_EXCLUDES", "_SLIM_BINARIES", "_SLIM_DATAS", "_MUST_KEEP",
                                           "_MUST_KEEP_UCRT")):
            out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


def _analysis_kw(path: Path, kw: str):
    """Analysis(...) 调用里某个关键字参数的字面量。"""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Analysis":
            for k in node.keywords:
                if k.arg == kw:
                    return k.value
    raise AssertionError(f"{path.name} 里找不到 Analysis({kw}=...)")


def _drop_patterns(lits: dict) -> list:
    return [p for _why, _must, pats in lits["_SLIM_BINARIES"] + lits["_SLIM_DATAS"] for p in pats]


def _dropped(name: str, lits: dict) -> bool:
    name = name.replace("\\", "/").lower()
    return any(fnmatch.fnmatchcase(name, p) for p in _drop_patterns(lits))


@pytest.mark.parametrize("spec", [SPEC, WIN7_SPEC], ids=["win10", "win7"])
def test_spec_excludes_dev_packages_and_unused_extras(spec) -> None:
    lits = _spec_literals(spec)
    assert isinstance(_analysis_kw(spec, "excludes"), ast.Name), f"{spec.name}：excludes 要用上面那张 _EXCLUDES"
    excludes = lits["_EXCLUDES"]
    missing = [m for m in _BOTH_EXCLUDES if m not in excludes]
    assert not missing, f"{spec.name} 少排了：{missing}"
    bad = [m for m in _NEVER_EXCLUDE if m in excludes]
    assert not bad, f"{spec.name} 排了不能排的模块：{bad}（标准库 html / lxml.etree / cffi 都在用）"
    qt_net = "PySide6.QtNetwork" if spec is SPEC else "PySide2.QtNetwork"
    assert qt_net in excludes, f"{spec.name}：Qt 网络绑定没人用，要排掉"
    if spec is WIN7_SPEC:
        assert "cffi._shimmed_dist_utils" in excludes, "Win7 的 setuptools 是从 cffi 的 distutils 垫片进来的"


@pytest.mark.parametrize("spec", [SPEC, WIN7_SPEC], ids=["win10", "win7"])
def test_every_string_registered_renderer_is_a_hidden_import(spec) -> None:
    """整理页按字符串挑文书渲染器（importlib），PyInstaller 看不见——每一个都得点名进包（F1-5）。"""
    from bll.formats import any_export

    hidden = ast.literal_eval(_analysis_kw(spec, "hiddenimports"))
    modules = sorted({where[0] for where in any_export._SHEET_RENDERERS.values()})
    assert modules, "渲染器注册表是空的？"
    missing = [m for m in modules if m not in hidden]
    assert not missing, f"{spec.name} 的 hiddenimports 少了这些按字符串挑的渲染器：{missing}"


@pytest.mark.parametrize("spec", [SPEC, WIN7_SPEC], ids=["win10", "win7"])
def test_slim_filters_drop_the_planned_files(spec) -> None:
    lits = _spec_literals(spec)
    qt = "pyside6" if spec is SPEC else "pyside2"
    must_go = ["cv2/opencv_videoio_ffmpeg500_64.dll", f"{qt}/opengl32sw.dll",
               f"{qt}/translations/qt_zh_CN.qm", f"{qt}/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
               f"{qt}/plugins/imageformats/qsvg.dll", f"{qt}/plugins/platforms/qminimal.dll",
               f"{qt}/plugins/generic/qtuiotouchplugin.dll", "libssl-3-x64.dll", "libcrypto-3-x64.dll"]
    if spec is SPEC:
        must_go += ["pyside6/qt6quick.dll", "pyside6/qt6qml.dll", "pyside6/qt6svg.dll",
                    "pyside6/plugins/styles/qmodernwindowsstyle.dll", "api-ms-win-crt-heap-l1-1-0.dll",
                    "ucrtbase.dll"]
    else:
        must_go += ["pyside2/qt5quick.dll", "pyside2/qt5pdf.dll", "pyside2/libegl.dll",
                    "pyside2/d3dcompiler_47.dll", "pyside2/qt5dbus.dll", "pyside2/qt5svg.dll"]
    kept = [n for n in must_go if not _dropped(n, lits)]
    assert not kept, f"{spec.name} 的瘦身过滤器漏了：{kept}"


@pytest.mark.parametrize("spec", [SPEC, WIN7_SPEC], ids=["win10", "win7"])
def test_slim_filters_keep_what_the_app_loads(spec) -> None:
    """删多了比删少了糟：装得上、开得了，点到某处才炸。"""
    lits = _spec_literals(spec)
    if spec is SPEC:
        # QtPdf / QtPdfWidgets 的绑定与 Qt6PdfWidgets.dll 2026-10-12 随预览换成 pdfium 退役；Qt6Pdf.dll 图片插件还链接它
        keep = ["PySide6\\Qt6Network.dll", "PySide6\\Qt6Pdf.dll",
                "PySide6\\plugins\\platforms\\qwindows.dll", "PySide6\\plugins\\platforms\\qoffscreen.dll",
                "libssl-3.dll", "libcrypto-3.dll"]
    else:
        keep = ["PySide2\\Qt5Qml.dll", "PySide2\\Qt5Network.dll",
                "PySide2\\plugins\\platforms\\qwindows.dll", "PySide2\\plugins\\platforms\\qoffscreen.dll",
                "PySide2\\plugins\\styles\\qwindowsvistastyle.dll",
                "libssl-1_1.dll", "libcrypto-1_1.dll", "ucrtbase.dll", "api-ms-win-crt-heap-l1-1-0.dll"]
    qt = "PySide6" if spec is SPEC else "PySide2"
    keep += [f"{qt}\\plugins\\imageformats\\q{f}.dll" for f in ("jpeg", "gif", "ico", "webp", "tiff")]
    keep += ["cv2\\cv2.pyd", "numpy.libs\\libscipy_openblas64_.dll", "pypdfium2_raw\\pdfium.dll"]
    wrongly = [n for n in keep if _dropped(n, lits)]
    assert not wrongly, f"{spec.name} 把要用的删了：{wrongly}"
    # 构建期的「必须还在」断言也要点名最要紧的几样
    must_keep = lits["_MUST_KEEP"]
    for n in (f"{qt}/plugins/platforms/qwindows.dll", f"{qt}/plugins/platforms/qoffscreen.dll", "cv2/cv2.pyd"):
        assert n.lower() in must_keep, f"{spec.name} 的 _MUST_KEEP 少了 {n}"
    assert ("pyside6/qt6network.dll" if spec is SPEC else "pyside2/qt5qml.dll") in must_keep


def _slim_function(spec: Path):
    """把 spec 里的 `_slim_norm` 与 `_slim` 原样拿出来跑（不跑整份 spec——那要 PyInstaller）。"""
    tree = ast.parse(spec.read_text(encoding="utf-8"))
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("_slim_norm", "_slim")]
    assert len(funcs) == 2, f"{spec.name} 里要有 _slim_norm 与 _slim"
    ns = {"_fnmatch": fnmatch}
    exec(compile(ast.Module(body=funcs, type_ignores=[]), spec.name, "exec"), ns)  # noqa: S102
    return ns["_slim"]


@pytest.mark.parametrize("spec", [SPEC, WIN7_SPEC], ids=["win10", "win7"])
def test_slim_normalises_backslashes_and_fails_loudly_when_a_pattern_misses(spec, capsys) -> None:
    slim = _slim_function(spec)
    groups = [("视频插件", True, ["cv2/opencv_videoio_ffmpeg*.dll"]),
              ("可能没有", False, ["libssl-3-x64.dll"])]
    entries = [("cv2\\opencv_videoio_ffmpeg500_64.dll", "src", "BINARY"),     # TOC 名是反斜杠
               ("cv2\\cv2.pyd", "src", "EXTENSION")]
    kept = slim(entries, groups, "binaries")
    assert [e[0] for e in kept] == ["cv2\\cv2.pyd"]
    assert "删掉 1 条" in capsys.readouterr().out
    # 必须删到的模式一条没删到（比如升级后改了名）→ 构建当场失败，不许静默放过
    with pytest.raises(SystemExit) as exc:
        slim([("cv2\\cv2.pyd", "src", "EXTENSION")], groups, "binaries")
    assert "opencv_videoio_ffmpeg" in str(exc.value)


#: Win7 包里 python38.dll / Qt5Core / pyside2.abi3 导入的 UCRT 转发库（0.12.0 dist 上 pefile 实查）
_WIN7_UCRT_IMPORTED = ["api-ms-win-crt-" + n + "-l1-1-0.dll" for n in (
    "conio", "convert", "environment", "filesystem", "heap", "locale", "math", "process",
    "runtime", "stdio", "string", "time", "utility")]


def test_win7_ucrt_is_checked_separately_and_names_its_source() -> None:
    """Win7 的 UCRT 是从 PATH 上收的；缺了要构建失败，而且不能说成「瘦身删多了」（2026-10-04 复核）。"""
    lits = _spec_literals(WIN7_SPEC)
    ucrt = lits["_MUST_KEEP_UCRT"]
    missing = [n for n in ["ucrtbase.dll"] + _WIN7_UCRT_IMPORTED if n not in ucrt]
    assert not missing, f"Win7 的 _MUST_KEEP_UCRT 少了：{missing}"
    assert not [n for n in ucrt if n in lits["_MUST_KEEP"]], "UCRT 不要再混进 _MUST_KEEP（报错原因不一样）"
    assert not [n for n in ucrt if _dropped(n, lits)], "Win7 的瘦身过滤器不许删 UCRT"
    tree = ast.parse(WIN7_SPEC.read_text(encoding="utf-8"))
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_check_ucrt"]
    assert funcs, "ERPF_win7.spec 里要有 _check_ucrt"
    calls = [n for n in tree.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
             and getattr(n.value.func, "id", "") == "_check_ucrt"]
    assert calls, "_check_ucrt 定义了却没在顶层调用"
    ns = {"_MUST_KEEP_UCRT": ucrt}
    exec(compile(ast.Module(body=funcs, type_ignores=[]), WIN7_SPEC.name, "exec"), ns)  # noqa: S102
    ns["_check_ucrt"](set(ucrt))                                  # 齐了不报
    left = set(ucrt) - {"api-ms-win-crt-runtime-l1-1-0.dll"}      # 只缺一个转发库也要拦
    with pytest.raises(SystemExit) as exc:
        ns["_check_ucrt"](left)
    msg = str(exc.value)
    assert "api-ms-win-crt-runtime-l1-1-0.dll" in msg and "PATH" in msg
    assert "瘦身删多了" not in msg


def test_style_plugin_drop_relies_on_fusion() -> None:
    """Win10 删掉了样式插件，只因为 main.py 紧接着 setStyle("Fusion") 把它换掉。那一行没了就得把插件放回来。"""
    assert _dropped("PySide6\\plugins\\styles\\qmodernwindowsstyle.dll", _spec_literals(SPEC))
    assert 'app.setStyle("Fusion")' in (ROOT / "main.py").read_text(encoding="utf-8")


def test_win7_spec_stays_python38_compatible() -> None:
    """Win7 版用 Python 3.8 打包：spec 里不许出现 3.8 解析不了的写法。"""
    src = WIN7_SPEC.read_text(encoding="utf-8")
    ast.parse(src, feature_version=(3, 8))
    assert "from __future__ import annotations" in src


def _install_delete(iss: Path) -> list:
    """[InstallDelete] 里指向 {app} 的条目：(类型, 包内相对路径，正斜杠小写)。"""
    out = []
    for line in iss.read_text(encoding="utf-8-sig").splitlines():
        m = re.match(r'Type:\s*(files|filesandordirs|dirifempty);\s*Name:\s*"\{app\}\\(.+)"', line.strip())
        if m:
            out.append((m.group(1), m.group(2).replace("\\", "/").lower()))
    return out


def _deleted_by(entries: list, rel: str) -> bool:
    rel = rel.lower()
    for typ, pat in entries:
        if fnmatch.fnmatchcase(rel, pat):
            return True
        if typ == "filesandordirs":
            parts = rel.split("/")
            if any(fnmatch.fnmatchcase("/".join(parts[:i]), pat) for i in range(1, len(parts))):
                return True
    return False


@pytest.mark.parametrize("spec,iss", [(SPEC, ISS), (WIN7_SPEC, ISS_WIN7)], ids=["win10", "win7"])
def test_installer_deletes_what_the_spec_stopped_shipping(spec, iss) -> None:
    """覆盖安装不会删旧文件：spec 里每一条过滤，安装脚本都得有一条点名删掉老机器上的那份。"""
    entries = _install_delete(iss)
    lits = _spec_literals(spec)
    uncovered = []
    for pat in _drop_patterns(lits):
        sample = "_internal/" + pat.replace("*", "x")
        if not _deleted_by(entries, sample):
            uncovered.append(pat)
    assert not uncovered, f"{iss.name} 没删这些老文件：{uncovered}"
    qt = "pyside6" if spec is SPEC else "pyside2"
    for rel in (f"_internal/{qt}/qtnetwork.pyd", "_internal/lxml/html/diff.cp38-win_amd64.pyd",
                "_internal/lxml/isoschematron/resources/rng/iso-schematron.rng",
                "_internal/lxml/objectify.cp314-win_amd64.pyd", "_internal/pil/_imagingtk.cp38-win_amd64.pyd"):
        assert _deleted_by(entries, rel), f"{iss.name} 没删 {rel}"


@pytest.mark.parametrize("iss", [ISS, ISS_WIN7], ids=["win10", "win7"])
def test_installer_never_deletes_config_or_what_is_still_shipped(iss) -> None:
    """_internal\\config 里是现场生成的真配置（带 key）：绝不整个删 _internal，也不碰 config。"""
    entries = _install_delete(iss)
    for typ, pat in entries:
        assert pat not in ("_internal", "_internal/*", "*", "_internal/config") and not pat.startswith(
            "_internal/config"), f"{iss.name} 删得太宽：{typ} {pat}"
    protected = ["_internal/config/llm.yaml", "_internal/config/app.yaml", "erpf.exe",
                 "_internal/cv2/cv2.pyd", "_internal/base_library.zip"]
    if iss is ISS:
        protected += ["_internal/pyside6/qt6network.dll", "_internal/pyside6/qt6pdf.dll",
                      "_internal/pyside6/plugins/platforms/qwindows.dll",
                      "_internal/pyside6/plugins/imageformats/qjpeg.dll",
                      "_internal/libssl-3.dll", "_internal/libcrypto-3.dll"]
    else:
        protected += ["_internal/pyside2/qt5qml.dll", "_internal/pyside2/qt5network.dll",
                      "_internal/pyside2/plugins/platforms/qwindows.dll",
                      "_internal/pyside2/plugins/styles/qwindowsvistastyle.dll",
                      "_internal/ucrtbase.dll", "_internal/api-ms-win-crt-heap-l1-1-0.dll",
                      "_internal/libssl-1_1.dll"]
    hit = [p for p in protected if _deleted_by(entries, p)]
    assert not hit, f"{iss.name} 会删掉还要用的文件：{hit}"


@pytest.mark.parametrize("iss", [ISS, ISS_WIN7], ids=["win10", "win7"])
def test_installer_replaces_every_program_file_regardless_of_version(iss) -> None:
    """程序文件那一行必须带 ignoreversion（2026-10-23 1.4.0 自动更新后起不来）。

    不带的话 Inno Setup 按版本号决定换不换：装机目录里版本更高的 Qt6Core.dll 留着不换，而 QtCore.pyd 这类
    没有版本号的照换——出差笔记本打的 1.2.x 升到开发机打的 1.4.0，就成了新旧混装，
    `DLL load failed while importing QtCore: 找不到指定的程序`。"""
    lines = [ln.strip() for ln in iss.read_text(encoding="utf-8-sig").splitlines()
             if re.match(r'\s*Source:\s*"\.\.\\dist\\', ln)]
    assert lines, f"{iss.name} 里找不到程序文件那一行"
    for ln in lines:
        flags = re.search(r"Flags:\s*([^;]+)", ln)
        assert flags and "ignoreversion" in flags.group(1).split(), f"{iss.name} 这一行没写 ignoreversion：{ln}"


def test_production_code_never_imports_qttest() -> None:
    """生产代码不许 import PySide6.QtTest（2026-10-12 打 0.16.0 撞到）：一 import，PyInstaller 的 QtTest hook 就把
    Win7 垫片 `packaging/win7/PySide6/QtTest.py` 当 DLL 读（`PEFormatError: DOS Header magic not found`），
    整个 Win7 构建当场失败；Win10 那份也会白白多收一个 Qt6Test.dll。要发按键就 `QApplication.sendEvent(QKeyEvent)`。"""
    import re

    pat = re.compile(r"^\s*(from\s+PySide6\.QtTest\s+import|import\s+PySide6\.QtTest)", re.M)
    hits = []
    for top in ("activity", "bll", "ui"):
        for path in (ROOT / top).rglob("*.py"):
            if pat.search(path.read_text(encoding="utf-8")):
                hits.append(str(path.relative_to(ROOT)))
    if pat.search((ROOT / "main.py").read_text(encoding="utf-8")):
        hits.append("main.py")
    assert hits == [], f"生产代码 import 了 QtTest：{hits}"


def test_every_qt_module_used_in_production_has_a_win7_hook() -> None:
    """生产代码用到的每个 PySide6 子模块，Win7 那份都要有一个盖掉内置 hook 的空 hook（2026-12-09 打 1.30.0 撞到）：
    12-07 返利明细的打印加了垫片 `QtPrintSupport.py` 没配 hook，内置的 `hook-PySide6.QtPrintSupport` 把垫片当 DLL 读，
    `PEFormatError: DOS Header magic not found`，整个 Win7 构建失败。同 QtTest 那一次（上一条），这一回按名字逐个查。"""
    import re

    pat = re.compile(r"^\s*(?:from\s+PySide6\.(\w+)\s+import|import\s+PySide6\.(\w+))", re.M)
    used: set[str] = set()
    files = [ROOT / "main.py"] + [p for top in ("activity", "bll", "ui") for p in (ROOT / top).rglob("*.py")]
    for path in files:
        for m in pat.finditer(path.read_text(encoding="utf-8")):
            used.add(m.group(1) or m.group(2))
    assert used, "一个 PySide6 子模块都没找到，正则坏了"
    hooks = ROOT / "packaging" / "win7" / "hooks"
    shims = ROOT / "packaging" / "win7" / "PySide6"
    missing = sorted(mod for mod in used if not (hooks / f"hook-PySide6.{mod}.py").is_file())
    assert missing == [], f"这几个 Qt 模块 Win7 那份没有空 hook（packaging/win7/hooks）：{missing}"
    no_shim = sorted(mod for mod in used if not (shims / f"{mod}.py").is_file())
    assert no_shim == [], f"这几个 Qt 模块 Win7 垫片里没有（packaging/win7/PySide6）：{no_shim}"


# ---------------------------------------------------------------- Win7 那份跟着 Win10 那份走（2026-12-02）
# 2026-11-08 到 12-02 之间 Win7 包停过一阵（当时拍板「不再更新」），ERPF.spec 那期间加的三步——随包的 7-Zip、
# 打包时剥说明文字、应用图标——Win7 那份都落下了；用户改回「还是要根据 win7 进行更新」之后补齐。
# 这几条盯的是「以后 ERPF.spec 再加一步，另一份又忘了跟」。

_SPEC_STEPS = {
    "随包的 7-Zip": ("_fetch_7zip.check(_SEVENZIP)", '"toolchain/7zip"', "_7z_gone"),
    "剥说明文字": ("strip_code_cache(", "strip_script(", "_main_hit != 1"),
    "应用图标": ("icon=str(_APP_ICON)", '"app_icon.ico"'),
}


@pytest.mark.parametrize("spec", [ROOT / "ERPF.spec", WIN7_SPEC], ids=lambda p: p.name)
def test_both_specs_carry_the_same_build_steps(spec) -> None:
    src = spec.read_text(encoding="utf-8")
    for step, marks in _SPEC_STEPS.items():
        missing = [m for m in marks if m not in src]
        assert not missing, f"{spec.name} 少了「{step}」那一步（找不到 {missing}）"


def test_the_win7_build_fetches_what_its_spec_checks() -> None:
    """spec 里核 7-Zip 与 LibreDWG 齐不齐，缺了不许打包：构建脚本得在 PyInstaller 之前把它们取回来。"""
    ps1 = (ROOT / "tools" / "build_win7.ps1").read_text(encoding="utf-8-sig")
    build = ps1.index("PyInstaller ERPF_win7.spec")
    for tool in ("tools\\fetch_libredwg.py", "tools\\fetch_7zip.py"):
        assert tool in ps1 and ps1.index(tool) < build, f"build_win7.ps1 要在打包之前跑 {tool}"


def test_verify_dist_checks_both_variants_the_same_way() -> None:
    """说明文字与随包的 7-Zip 两项不许再只查 Win10——Win7 那份同样在下载页上、同样拆得开。"""
    src = (ROOT / "tools" / "verify_dist.py").read_text(encoding="utf-8")
    body = src[src.index("def verify("):src.index("def sevenzip_problems")]
    for name in ('record("code_strings"', 'record("sevenzip"'):
        at = body.index(name)
        guard = body.rfind("if variant ==", 0, at)
        between = body[guard:at] if guard >= 0 else ""
        # 这一项前面最近的那句 `if variant == …` 得是别的检查的（中间隔着另一个 record(…)），不是它自己的
        assert guard < 0 or "record(" in between, f"verify_dist 的 {name} 又只对一个变体查了"
    iss = ISS_WIN7.read_text(encoding="utf-8")
    assert "\nSetupIconFile=..\\ui\\assets\\app_icon.ico" in iss and "\nUninstallDisplayIcon={app}\\{#AppExe}" in iss
