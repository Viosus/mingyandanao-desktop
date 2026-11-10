# -*- coding: utf-8 -*-
r"""开发机补原件工具（`tools/kb_attach_originals.py` + `bll/knowledge/backfill.py`）与 `tools/oss_smoke.py --kb`（2026-11-08）。

锁（计划第四节「其余补法」、第二节末、第十节第 3 步）：
- 拿 `D:\明言大脑资料备份\国标与工艺资料\原件\` 与仓库 `docs/锦绣前程加工工艺/` 里的**真实文件名**（2026-11-08 只读列的）认页：
  标准号不锚定（GbT / GB_T / GB-T / GBT+ 都认）；`.doc` 页配另存的 `.docx`（那几行摆出来历写的名字）；`.doc` 与另存的 `.docx`
  都给了用来历写的那一份；同一份内容在两个文件夹里只算一份；只认唯一；要点页跟着全文页；认上的页手上的证据说是另一份内容的不配；
  `--map` 压过自动认的；
- 不带 `--apply`：库、两张分类表、云存储一个字都不写；`--apply` 才登记原件、挂上、记原件指纹；
- `--company` / `--bucket` 对不上登录的公司与配的桶（还有没登录、单机、连的不是公司云库）一律在连库之前就拒；`--apply` 要「维护知识库」；
- `--relink`：1.13.0 改了类型 / 删掉的那一行，按分类行记着的指纹在 kb 分区找回对象（只 HEAD），`--apply` 取回、核指纹、重登一行挂回，
  不传第二份；那一行还在、只是页没挂着的直接挂回、一个请求都不发；`--note`：挂着原件、分类行没记指纹的页记上；
  `--copy-legacy`：挂着业务那一行的老页拷一份进 kb 分区，业务那一行不改挂单与类型；
- `tools/oss_smoke.py --kb`：在 `<键前缀>kb/_smoke/` 下 PUT / HEAD / GET 一个按内容寻址的小对象、不删；两个工具 import 时什么都不做。
零联网：OSS 一律是 httpx.MockTransport 的假桶；库是临时目录里的 SQLite；工具碰外面的那几个函数（身份、云存储配置、连库、
是不是公司云库、读全文、打印）逐个换掉。
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import backfill, classify, originals, store  # noqa: E402
from bll.knowledge.doc_digest import source_ref_of  # noqa: E402
from bll.knowledge.model import INDUSTRY_DOC_KIND, Page  # noqa: E402
from bll.store import db, oss  # noqa: E402
from bll.store.customer_overview import KB_ORIGINAL_KIND  # noqa: E402
from tools import kb_attach_originals as tool  # noqa: E402
from tools import oss_smoke  # noqa: E402

_CFG = {"enabled": True, "endpoint": "oss-cn-beijing.aliyuncs.com", "bucket": "erpf-private-test",
        "access_key_id": "AK_TEST", "access_key_secret": "SK_TEST", "key_prefix": "erpf/blobs/",
        "signed_url_ttl_s": 900}
CFG = oss.OssConfig.from_dict(_CFG)
#: 登录着这家公司的管理员（单机全权的身份过不了 --company 那道闸）
JX = Identity(username="tester", membership="admin", via="cloud", server_id="jxqc")
ARGS = ["--company", "jxqc", "--bucket", "erpf-private-test"]
#: 工具里「连上的是不是公司云库」那道闸原本的样子（`env` 夹具把它换掉了，专门那一条用例换回来）
REAL_CLOUD_REFUSAL = tool._cloud_refusal

# ---------------------------------------------------------------- 真实文件名（2026-11-08 只读列的）

#: `原件\国标\`
STANDARDS = {
    "hollow": "01 中空玻璃GbT 11944-2025-.pdf",
    "laminated": "03 夹层玻璃GB_T 15763.3-2025(2).pdf",
    "safety": "GB 46030-2025 建筑用安全玻璃安全技术要求.pdf",
    "tempered": "GB-T 15763.2-2025 建筑用安全玻璃 第2部分 钢化玻璃（Word 版，原名20260824150703_7710）.docx",
    "fire": "防火玻璃 GBT+15763.1-2025(1)(2).pdf",
}
#: `原件\国标\已被新版代替_未录入\`（2002 年的老版，公司库里没有它们的页）
SUPERSEDED = ("镀膜玻璃第1部分阳光控制镀膜玻璃GBT18915[1].1-.pdf", "镀膜玻璃第2部分低辐射镀膜玻璃GBT18915[1].2-200.pdf")
#: `原件\工艺_另存好的docx\`（老版 .doc 在 Word / WPS 里另存成的 .docx）
SAVED_DOCX = {
    "cutting": "1.切割工艺作业指导书.docx",
    "enamel": "12.彩釉工序工艺作业指导书2026.1.18日.docx",
    "edging": "2.磨边工艺作业指导书.docx",
    "drilling": "3.钻孔工艺作业指导书.docx",
    "milling": "4.钻铣工艺作业指导书.docx",
    "tempering": "6.钢化工艺作业指导书-已修改2025.5.10最新.docx",
    "craft": "标准加工工艺（锦绣前程）.docx",
    "blank": "玻璃深加工厂标准加工工艺（通用空白版）.docx",
}
#: 仓库 `docs\锦绣前程加工工艺\`（另存之前的原件；磨边那一份本来就是 .docx，和另存好的那一份逐字节相同）
OLD_DOC = {
    "cutting": "1.切割工艺作业指导书.doc",
    "enamel": "12.彩釉工序工艺作业指导书2026.1.18日.doc",
    "edging": "2.磨边工艺作业指导书.docx",
    "drilling": "3.钻孔工艺作业指导书.doc",
    "milling": "4.钻铣工艺作业指导书.doc",
    "tempering": "6.钢化工艺作业指导书-已修改2025.5.10最新.doc",
    "craft": "标准加工工艺（锦绣前程）.doc",
}
#: 公司库里那几页的标题与来历（照 `国标_2025版四份.erpfkb.md` / `锦绣前程_工艺资料七份.erpfkb.md` 的导出，
#: 钢化国标那一页是 10-26「从文件导入」厂里给的 Word 原名）
STANDARD_TITLES = {
    "hollow": ("GB/T 11944-2025 中空玻璃", STANDARDS["hollow"]),
    "laminated": ("GB/T 15763.3-2025 建筑用安全玻璃 第3部分：夹层玻璃", STANDARDS["laminated"]),
    "safety": ("GB 46030-2025 建筑用安全玻璃安全技术要求", STANDARDS["safety"]),
    "tempered": ("GB/T 15763.2-2025 建筑用安全玻璃 第2部分：钢化玻璃", "20260824150703_7710.docx"),
    "fire": ("GB/T 15763.1-2025 建筑用安全玻璃 第1部分：防火玻璃", STANDARDS["fire"]),
}
CRAFT_TITLES = {
    "cutting": "切割工艺作业指导书（锦绣前程）", "enamel": "彩釉工序工艺作业指导书（锦绣前程）",
    "edging": "磨边工艺作业指导书（锦绣前程）", "drilling": "钻孔工艺作业指导书（锦绣前程）",
    "milling": "钻铣工艺作业指导书（锦绣前程）", "tempering": "钢化工艺作业指导书（锦绣前程）",
    "craft": "标准加工工艺（锦绣前程）",
}


# ---------------------------------------------------------------- 假桶、夹具

class Bucket:
    """记着东西的假桶：PUT 存、HEAD 查、GET 取、DELETE 删；`calls` 收「方法 键」。"""

    def __init__(self, *, refuse_put: bool = False, bad_get: bool = False) -> None:
        self.objects: dict[str, bytes] = {}
        self.calls: list[str] = []
        self.refuse_put = refuse_put
        self.bad_get = bad_get

    def client(self) -> oss.OssClient:
        def handler(request: httpx.Request) -> httpx.Response:
            key = request.url.path.lstrip("/")
            self.calls.append(f"{request.method} {key}")
            if request.method == "PUT":
                if self.refuse_put:
                    return httpx.Response(403)
                self.objects[key] = request.read()
                return httpx.Response(200)
            if request.method == "HEAD":
                return httpx.Response(200 if key in self.objects else 404)
            if request.method == "GET":
                if key not in self.objects:
                    return httpx.Response(404)
                return httpx.Response(200, content=self.objects[key] + (b"!" if self.bad_get else b""))
            if request.method == "DELETE":
                self.objects.pop(key, None)
                return httpx.Response(204)
            return httpx.Response(405)

        return oss.OssClient(CFG, transport=httpx.MockTransport(handler))

    def methods(self) -> list[str]:
        return [c.split(" ", 1)[0] for c in self.calls]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """一个沙箱库 + 一个假桶 + 工具碰外面的那几样全换掉；`said` 收工具打印的每一行。"""
    path = tmp_path / "kb_tool.db"
    conn = db.connect(str(path))
    bucket = Bucket()
    said: list[str] = []
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: JX)
    monkeypatch.setattr(tool, "_oss_config", lambda: (CFG, ""))
    monkeypatch.setattr(tool, "_oss_client", bucket.client)
    monkeypatch.setattr(tool, "_connect", lambda: db.connect(str(path)))
    monkeypatch.setattr(tool, "_cloud_refusal", lambda _conn: "")
    monkeypatch.setattr(tool, "_read_text", lambda _path: None)
    monkeypatch.setattr(tool, "_say", said.append)
    yield SimpleNamespace(conn=conn, bucket=bucket, said=said, path=path, tmp=tmp_path)
    conn.close()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(folder: Path, name: str, data: bytes | None = None) -> Path:
    p = folder / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if data is not None else f"原件内容：{name}".encode("utf-8"))
    return p


def _backup(root: Path) -> Path:
    """照 `D:\\明言大脑资料备份\\国标与工艺资料\\原件\\` 摆一份（名字逐字照抄，内容是假的）。"""
    base = root / "原件"
    for name in STANDARDS.values():
        _write(base / "国标", name)
    for name in SUPERSEDED:
        _write(base / "国标" / "已被新版代替_未录入", name)
    for key, name in SAVED_DOCX.items():
        _write(base / "工艺_另存好的docx", name, b"edging-same-bytes" if key == "edging" else None)
    return base


def _old_docs(root: Path) -> Path:
    base = root / "锦绣前程加工工艺"
    for key, name in OLD_DOC.items():
        _write(base, name, b"edging-same-bytes" if key == "edging" else None)
    return base


def _page(conn, title: str, *, kind: str = "reference", source_ref: str = "", doc_kind: str = "",
          body: str = "正文。", file_id=None) -> Page:
    p = Page(slug="", title=title, body=body, kind=kind, source_ref=source_ref, doc_kind=doc_kind, file_id=file_id)
    ok, said = store.add_page(conn, p, updated_by="t")
    assert ok, said
    return p


def _library(conn) -> dict[str, Page]:
    """公司库里的那几页：五份国标（行业通识）、七份工艺资料、一份通用空白版（来历是另一个名字）、中空国标的一页要点。"""
    pages: dict[str, Page] = {}
    for key, (title, src) in STANDARD_TITLES.items():
        pages[key] = _page(conn, title, source_ref=f"{originals.FILE_HEAD}{src}", doc_kind=INDUSTRY_DOC_KIND)
    for key, title in CRAFT_TITLES.items():
        pages[key] = _page(conn, title, source_ref=f"{originals.FILE_HEAD}{OLD_DOC[key]}", doc_kind="参考资料")
    pages["blank"] = _page(conn, "玻璃深加工厂标准加工工艺（通用空白版）", source_ref=f"{originals.FILE_HEAD}g0.docx",
                           doc_kind="参考资料")
    pages["hollow_summary"] = _page(conn, f"{STANDARD_TITLES['hollow'][0]}（要点）", kind="doc")
    return pages


def _fresh(conn, page: Page) -> Page:
    return store.pages_of(conn, [page.db_id])[0]


def _snapshot(env) -> tuple:
    """库里那几张表与假桶此刻的样子（「一个字都没写」就是它前后一模一样）。"""
    c = env.conn
    rows = tuple(tuple(r) for r in c.execute("SELECT id, sha256, src_path, oss_key, doc_kind, order_id FROM files"
                                              " ORDER BY id").fetchall())
    pages = tuple(tuple(r) for r in c.execute("SELECT id, file_id, status, updated_at FROM knowledge_pages"
                                               " ORDER BY id").fetchall())
    labels = tuple(tuple(r) for r in c.execute("SELECT page_ref, folder_id, tags, orig_sha256, orig_name"
                                                " FROM knowledge_labels ORDER BY page_ref").fetchall())
    folders = c.execute("SELECT COUNT(*) FROM knowledge_folders").fetchone()[0]
    return rows, pages, labels, folders, tuple(sorted(env.bucket.objects))


def _kb_rows(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM files WHERE doc_kind = ? ORDER BY id",
                                          (KB_ORIGINAL_KIND,)).fetchall()]


def _plan(env, files, *, maps=()) -> dict[str, backfill.Pairing]:
    lib, why = backfill.load_library(env.conn)
    assert not why, why
    rows = backfill.plan_files(env.conn, lib, files, maps=maps)
    return {Path(r.path).name if r.wanted is None else f"map:{Path(r.path).name}": r for r in rows}


def _reg(env, path: Path, pages, *, name: str = "") -> tuple[int, str]:
    """照新版导入那样登记一份原件、传上假桶、挂上那几页（原件指纹记进分类行）。"""
    name = name or path.name
    fid, said = originals.register(env.conn, path, name=name, client=env.bucket.client())
    assert fid is not None and said == "", said
    sha = _sha(path.read_bytes())
    n, said = originals.attach(env.conn, pages, fid, sha256=sha, name=name, gate=False)
    assert n == len(pages), said
    return fid, sha


# ---------------------------------------------------------------- 认哪一页：真实文件名

def test_real_names_pair_uniquely_and_the_plan_writes_nothing(env) -> None:
    """`--dir 原件`（连子文件夹）：五份国标、八份另存好的 Word 全认上；钢化国标按标准号（来历是厂里给的 Word 原名）、
    通用空白版按归一标题、.doc 页配另存的 .docx——这几行摆出来历写的名字；两份没录过的老版说没认出。一个字都不写。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    before = _snapshot(env)
    code = tool.main([*ARGS, "--dir", str(base)])
    assert code == 0, env.said
    assert _snapshot(env) == before, "不带 --apply 一个字都不写"
    assert env.bucket.calls == [], "按文件列计划一个请求都不发"

    files, problems = backfill.collect_files([base])
    assert not problems and len(files) == len(STANDARDS) + len(SUPERSEDED) + len(SAVED_DOCX)
    by = _plan(env, files)
    want = {
        STANDARDS["hollow"]: ("hollow", originals.FILENAME, ""),
        STANDARDS["laminated"]: ("laminated", originals.FILENAME, ""),
        STANDARDS["safety"]: ("safety", originals.FILENAME, ""),
        STANDARDS["fire"]: ("fire", originals.FILENAME, ""),
        STANDARDS["tempered"]: ("tempered", backfill.CODE, "20260824150703_7710.docx"),
        SAVED_DOCX["edging"]: ("edging", originals.FILENAME, ""),
        SAVED_DOCX["blank"]: ("blank", backfill.TITLE, "g0.docx"),
    }
    for key in ("cutting", "enamel", "drilling", "milling", "tempering", "craft"):
        want[SAVED_DOCX[key]] = (key, originals.FILENAME, OLD_DOC[key])        # .doc 页配另存的 .docx
    for name, (key, how, source) in want.items():
        row = by[name]
        assert row.page is not None and row.page.db_id == pages[key].db_id, (name, row.said)
        assert row.how == how and row.source_name == source, (name, row.how, row.source_name)
    assert [p.db_id for p in by[STANDARDS["hollow"]].followers] == [pages["hollow_summary"].db_id], "要点页跟着全文页"
    for name in SUPERSEDED:
        assert by[name].page is None and by[name].said == "没认出是哪一页。"

    text = "\n".join(env.said)
    assert "按文件补原件：15 份文件，配上 13 份。" in text
    assert f"「{SAVED_DOCX['cutting']}」" in text and f"来历写的是「{OLD_DOC['cutting']}」" in text
    assert "其中 8 份配上的文件和来历写的名字不是同一个" in text
    assert "以上只是计划，库与云存储一个字都没写" in text


def test_the_original_doc_wins_over_its_saved_docx_and_one_content_counts_once(env) -> None:
    """另存好的 .docx 与仓库里的原件 .doc 一起给：来历逐字写着 .doc 的用 .doc，另存的那一份说一句、不配；
    磨边那一份两处逐字节相同，只算一份（不然两份都认到同一页，按「只认唯一」一份都不配）。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    old = _old_docs(env.tmp)
    files, _ = backfill.collect_files([base, old])
    by = {}
    lib, _why = backfill.load_library(env.conn)
    for row in backfill.plan_files(env.conn, lib, files):
        by[row.path] = row
    for key in ("cutting", "enamel", "drilling", "milling", "tempering", "craft"):
        doc = by[str(old / OLD_DOC[key])]
        assert doc.page is not None and doc.page.db_id == pages[key].db_id and doc.source_name == "", key
        saved = by[str(base / "工艺_另存好的docx" / SAVED_DOCX[key])]
        assert saved.page is None and saved.said == f"来历写的是「{OLD_DOC[key]}」，原件用那一份。", key
    edging = by[str(base / "工艺_另存好的docx" / SAVED_DOCX["edging"])]
    twin = by[str(old / OLD_DOC["edging"])]
    assert edging.page is not None and edging.page.db_id == pages["edging"].db_id
    assert twin.page is None and twin.said == f"和「{SAVED_DOCX['edging']}」是同一份内容。"


def test_apply_registers_attaches_and_records_the_fingerprints(env) -> None:
    """`--apply`：每一份配上的登记一行知识库原件、传进 kb 分区、挂上那几页（要点页跟着），原件指纹与原名记进分类行；
    页的状态与「最后改的人」不动（挂原件不是改内容）。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    status = {p.db_id: (_fresh(env.conn, p).status, _fresh(env.conn, p).updated_at) for p in pages.values()}
    code = tool.main([*ARGS, "--dir", str(base), "--apply"])
    assert code == 0, env.said
    kb = _kb_rows(env.conn)
    assert len(kb) == 13 and all(r["oss_key"].startswith("erpf/blobs/kb/") for r in kb)
    assert {r["oss_key"] for r in kb} <= set(env.bucket.objects)
    shelf = classify.load(env.conn)
    for key, name in [("hollow", STANDARDS["hollow"]), ("tempered", STANDARDS["tempered"]),
                      ("cutting", SAVED_DOCX["cutting"]), ("blank", SAVED_DOCX["blank"])]:
        folder = "国标" if key in STANDARDS else "工艺_另存好的docx"
        sha = _sha((base / folder / name).read_bytes())
        page = _fresh(env.conn, pages[key])
        row = next(r for r in kb if r["id"] == page.file_id)
        assert row["sha256"] == sha and row["order_id"] is None, key
        lab = shelf.label_of(page)
        assert lab is not None and lab.orig_sha256 == sha and lab.orig_name == name, key
    hollow = _fresh(env.conn, pages["hollow"])
    assert _fresh(env.conn, pages["hollow_summary"]).file_id == hollow.file_id, "要点页挂同一行原件"
    assert {p.db_id: (_fresh(env.conn, p).status, _fresh(env.conn, p).updated_at) for p in pages.values()} == status
    desc = originals.describe(env.conn, [hollow], shelf=shelf)
    assert desc[hollow.id] is not None and desc[hollow.id].on_cloud
    assert "已挂上原件" in "\n".join(env.said)


def test_apply_counts_an_original_that_did_not_reach_the_cloud_as_not_done(env) -> None:
    """桶拒收（钥匙没覆盖 kb 那一段前缀）：页照样挂上这台机器登记的那一行（种子在本机，补传时自己传），
    可那一行说「原件还没上云：原因」、退出码 1——验收要换一台机器打开原件，没上云的不能报成做完了。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    env.bucket.refuse_put = True
    code = tool.main([*ARGS, "--dir", str(base / "国标" / STANDARDS["hollow"]), "--apply"])
    assert code == 1, env.said
    (kb,) = _kb_rows(env.conn)
    assert not kb["oss_key"] and _fresh(env.conn, pages["hollow"]).file_id == kb["id"]
    line = next(s for s in env.said if s.startswith(f"  「{STANDARDS['hollow']}」：已挂上原件"))
    assert "原件还没上云：" in line, line


def test_only_unique_matches_are_paired(env) -> None:
    """两份不同的文件认到同一页、一份文件认出好几页，一律不配。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    fire = base / "国标" / STANDARDS["fire"]
    other = _write(env.tmp / "另一处", "GB-T 15763.1 防火玻璃 另一份.pdf")       # 按标准号也认到防火那一页
    by = _plan(env, [fire, other])
    assert all(r.page is None and r.said.startswith("好几份文件都认到") for r in by.values()), by
    _page(env.conn, "GB 46030-2025 建筑用安全玻璃安全技术要求（2）", doc_kind=INDUSTRY_DOC_KIND)
    lone = _write(env.tmp / "又一处", "GB 46030 另一份.pdf")
    (row,) = _plan(env, [lone]).values()
    assert row.page is None and row.said.startswith("认出好几页："), row
    assert pages["safety"].db_id


def test_a_page_whose_own_evidence_names_other_content_is_not_paired(env) -> None:
    """认上的页自己手上的证据说是另一份内容：分类行记着的原件指纹、来历里的内容指纹对不上这一份——不配。"""
    pages = _library(env.conn)
    drill = _write(env.tmp / "工艺", SAVED_DOCX["drilling"])
    classify.note_original(env.conn, [pages["drilling"]], sha256=_sha(b"older version"), name=OLD_DOC["drilling"])
    dragged = _page(env.conn, "钢化工艺", kind="reference",
                    source_ref=source_ref_of("钢化工艺.txt", "0123456789ab"))
    same_title = _write(env.tmp / "工艺", "钢化工艺.txt", b"not the dragged one")
    by = _plan(env, [drill, same_title])
    assert by[drill.name].page is None and by[drill.name].said == f"「{CRAFT_TITLES['drilling']}」记着的原件是另一份内容，没有配。"
    assert by[same_title.name].page is None
    assert by[same_title.name].said == f"「{dragged.title}」来历里的内容指纹对不上这一份，没有配。"


def test_map_beats_automatic_matching_and_refuses_what_it_cannot_do(env) -> None:
    """`--map 页编号=文件`：人指定的压过自动认的（那一页与那一份都不再自动认）；已经有原件的、一页指定两份的不配。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    renamed = _write(env.tmp / "手上", "钢化国标（扫描）.pdf")
    files, _ = backfill.collect_files([base / "国标"])
    maps, problems = backfill.parse_maps([f"{pages['tempered'].db_id}={renamed}"])
    assert not problems
    lib, _why = backfill.load_library(env.conn)
    rows = backfill.plan_files(env.conn, lib, files, maps=maps)
    mapped = rows[-1]
    assert mapped.wanted == pages["tempered"].db_id and mapped.how == backfill.MAP
    assert mapped.page is not None and mapped.page.db_id == pages["tempered"].db_id
    auto = next(r for r in rows if r.name == STANDARDS["tempered"])
    assert auto.page is None and auto.said == f"「{STANDARD_TITLES['tempered'][0]}」用 --map 指定的「{renamed.name}」。"
    # 同一份文件放在文件夹里又 --map 指定了：只在 --map 那一行出现
    rows = backfill.plan_files(env.conn, lib, [*files, renamed], maps=maps)
    assert [r.name for r in rows].count(renamed.name) == 1

    _reg(env, base / "国标" / STANDARDS["hollow"], [pages["hollow"]])
    again = _write(env.tmp / "手上", "随便.pdf")
    other = _write(env.tmp / "手上", "另一份.pdf")
    maps, problems = backfill.parse_maps([
        f"db:{pages['hollow'].db_id}={again}",                                    # 已经有原件
        f"{pages['fire'].db_id}={other}", f"{pages['fire'].db_id}={again}",       # 一页指定了两份
        f"{pages['laminated'].db_id}={renamed}", f"{pages['safety'].db_id}={renamed}",   # 一份给了两页
        f"999999={again}",
    ])
    assert not problems
    lib, _why = backfill.load_library(env.conn)
    rows = backfill.plan_files(env.conn, lib, [], maps=maps)
    assert all(r.page is None for r in rows)
    assert [r.said for r in rows] == [
        f"「{STANDARD_TITLES['hollow'][0]}」已经有原件了。",
        f"--map 给「{STANDARD_TITLES['fire'][0]}」指定了好几份文件。",
        f"--map 给「{STANDARD_TITLES['fire'][0]}」指定了好几份文件。",
        "这一份 --map 给了好几页。", "这一份 --map 给了好几页。",
        "公司知识里没有编号为 999999 的页。",
    ]


def test_bad_arguments_stop_before_anything_is_touched(env, monkeypatch) -> None:
    def boom():
        raise AssertionError("参数不对时不许连库")

    monkeypatch.setattr(tool, "_connect", boom)
    assert tool.main([*ARGS]) == 2 and "至少给一样" in env.said[-1]
    assert tool.main([*ARGS, "--dir", str(env.tmp / "不存在的文件夹")]) == 2
    assert tool.main([*ARGS, "--map", "十二=x.pdf"]) == 2
    assert any("认不出「十二=x.pdf」" in s for s in env.said)


def test_collect_files_skips_junk_and_counts_each_file_once(tmp_path) -> None:
    base = _backup(tmp_path)
    for junk in ("~$切割工艺作业指导书.docx", "Thumbs.db", ".DS_Store", "国标_2025版四份.erpfkb.md", "半截.pdf.part"):
        _write(base / "工艺_另存好的docx", junk)
    files, problems = backfill.collect_files([base, base / "国标", base / "国标" / STANDARDS["hollow"]])
    names = [f.name for f in files]
    assert not problems and len(names) == len(set(names)) == 15
    assert not any(n.startswith(("~$", ".")) or n.endswith((".erpfkb.md", ".part", ".db")) for n in names)
    _f, problems = backfill.collect_files([""])
    assert problems == ["--dir 后面是空的。"], "空的 --dir 不许当成当前文件夹"


# ---------------------------------------------------------------- 公司、桶、权限

@pytest.mark.parametrize("ident, extra, cfg_company, said", [
    (Identity("tester", "admin", "cloud", server_id="mzy"), [], "", "这台电脑登录的是公司「mzy」，不是「jxqc」"),
    (JX, ["--bucket", "another-bucket"], "", "这台电脑配的云存储桶是「erpf-private-test」，不是「another-bucket」"),
    (Identity("", "basic", "cache", why_not="还没登录公司账号。"), [], "", "还没登录公司账号，什么都没做。"),
    (Identity("", "admin", "standalone"), [], "", "这台电脑是单机模式，没有登录公司账号"),
    (JX, [], "mzy", "这台电脑的云存储配置写的是公司「mzy」，不是「jxqc」"),
])
def test_company_and_bucket_must_match_before_any_access(env, monkeypatch, ident, extra, cfg_company, said) -> None:
    _library(env.conn)
    base = _backup(env.tmp)
    before = _snapshot(env)

    def boom():
        raise AssertionError("公司、桶对不上时不许连库")

    monkeypatch.setattr("bll.auth.service.current_identity", lambda: ident)
    monkeypatch.setattr(tool, "_oss_config", lambda: (CFG, cfg_company))
    monkeypatch.setattr(tool, "_connect", boom)
    code = tool.main([*ARGS, *extra, "--dir", str(base), "--apply"])
    assert code == 2 and said in env.said[-1], env.said
    assert _snapshot(env) == before and env.bucket.calls == []


def test_a_database_that_is_not_the_company_cloud_is_refused(env, monkeypatch) -> None:
    """连上的不是公司云数据库（`data_root` 写错时程序静默开一个本机空库）：照真的那道闸判，什么都不写。"""
    _library(env.conn)
    base = _backup(env.tmp)
    before = _snapshot(env)
    monkeypatch.setattr(tool, "_cloud_refusal", REAL_CLOUD_REFUSAL)
    code = tool.main([*ARGS, "--dir", str(base), "--apply"])
    assert code == 2 and env.said[-1].startswith("现在连的不是公司云数据库（"), env.said
    assert env.said[-1].endswith("），什么都没做。")
    assert _snapshot(env) == before and env.bucket.calls == []


def test_apply_needs_kb_edit_but_the_plan_does_not(env, monkeypatch) -> None:
    _library(env.conn)
    base = _backup(env.tmp)
    seller = Identity("seller", "pro", "cloud", server_id="jxqc", caps=())
    monkeypatch.setattr("bll.auth.service.current_identity", lambda: seller)
    before = _snapshot(env)
    assert tool.main([*ARGS, "--dir", str(base), "--apply"]) == 2
    assert env.said[-1] == "没有「维护知识库」权限，什么都没写。"
    assert tool.main([*ARGS, "--dir", str(base)]) == 0, env.said
    assert _snapshot(env) == before


# ---------------------------------------------------------------- --relink / --note / --copy-legacy

@pytest.mark.parametrize("damage", ["retyped", "deleted"])
def test_relink_finds_the_object_by_fingerprint_and_reattaches_without_a_second_upload(env, damage) -> None:
    """1.13.0 把原件那一行改了类型 / 删了：分类行还记着指纹 → 推出 kb 分区的键、HEAD 到了；`--apply` 取回核指纹、重登一行挂回，
    桶里不多一个对象（上传那一步 HEAD 到同一个键）。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    fid, sha = _reg(env, base / "国标" / STANDARDS["hollow"], [pages["hollow"], pages["hollow_summary"]])
    key = next(r["oss_key"] for r in _kb_rows(env.conn) if r["id"] == fid)
    if damage == "retyped":
        env.conn.execute("UPDATE files SET doc_kind = 'contract', kind = 'pdf' WHERE id = ?", (fid,))
    else:
        env.conn.execute("DELETE FROM files WHERE id = ?", (fid,))
    env.conn.commit()
    lib, _ = backfill.load_library(env.conn)
    assert lib.original(pages["hollow"]) is None, "坏了的那一行不再算原件"

    env.bucket.calls.clear()
    before = _snapshot(env)
    assert tool.main([*ARGS, "--relink"]) == 0, env.said
    assert _snapshot(env) == before and set(env.bucket.methods()) == {"HEAD"}, env.bucket.calls
    assert any(f"云上找着「{key}」" in s for s in env.said), env.said

    env.bucket.calls.clear()
    objects = set(env.bucket.objects)
    assert tool.main([*ARGS, "--relink", "--apply"]) == 0, env.said
    assert "PUT" not in env.bucket.methods() and f"GET {key}" in env.bucket.calls, env.bucket.calls
    assert set(env.bucket.objects) == objects, "不传第二份"
    new = [r for r in _kb_rows(env.conn) if r["id"] != fid]
    assert len(new) == 1 and new[0]["sha256"] == sha and new[0]["oss_key"] == key
    for p in (pages["hollow"], pages["hollow_summary"]):
        assert _fresh(env.conn, p).file_id == new[0]["id"]
    lib, _ = backfill.load_library(env.conn)
    assert lib.original(pages["hollow"]) is not None and lib.original(pages["hollow"]).on_cloud
    if damage == "retyped":
        assert env.conn.execute("SELECT doc_kind FROM files WHERE id = ?", (fid,)).fetchone()[0] == "contract"


def test_relink_reattaches_a_row_that_is_still_there_without_any_request(env) -> None:
    pages = _library(env.conn)
    base = _backup(env.tmp)
    fid, _sha_ = _reg(env, base / "国标" / STANDARDS["fire"], [pages["fire"]])
    env.conn.execute("UPDATE knowledge_pages SET file_id = NULL WHERE id = ?", (pages["fire"].db_id,))
    env.conn.commit()
    env.bucket.calls.clear()
    assert tool.main([*ARGS, "--relink", "--apply"]) == 0, env.said
    assert env.bucket.calls == [] and _fresh(env.conn, pages["fire"]).file_id == fid
    assert any(f"库里还在那一行原件（编号 {fid}）" in s for s in env.said)


def test_relink_says_when_the_cloud_has_nothing_under_that_fingerprint(env) -> None:
    pages = _library(env.conn)
    classify.note_original(env.conn, [pages["safety"]], sha256=_sha(b"lost"), name=STANDARDS["safety"])
    assert tool.main([*ARGS, "--relink", "--apply"]) == 0, env.said
    keys = backfill.kb_keys(CFG, _sha(b"lost"), STANDARDS["safety"])
    assert any(f"云上没有这份原件（按记着的指纹试了 {len(keys)} 个键）。" in s for s in env.said), env.said
    assert set(env.bucket.methods()) == {"HEAD"} and _fresh(env.conn, pages["safety"]).file_id is None


def test_note_records_the_fingerprint_of_an_attached_original(env) -> None:
    """挂着知识库原件、分类行没记指纹的页（挂的时候两张分类表还没建）：`--note` 只列，`--note --apply` 记上，别的一格不动。"""
    pages = _library(env.conn)
    base = _backup(env.tmp)
    path = base / "工艺_另存好的docx" / SAVED_DOCX["milling"]
    fid, said = originals.register(env.conn, path, name=path.name, client=env.bucket.client())
    assert fid is not None, said
    n, _said = store.set_file(env.conn, [pages["milling"].db_id], fid, gate=False)     # 只挂上、不记指纹
    assert n == 1 and classify.load(env.conn).label_of(pages["milling"]) is None
    before = _snapshot(env)
    assert tool.main([*ARGS, "--note"]) == 0 and _snapshot(env) == before, env.said
    assert any(f"记上原件「{path.name}」的指纹" in s for s in env.said)
    env.bucket.calls.clear()
    assert tool.main([*ARGS, "--note", "--apply"]) == 0, env.said
    lab = classify.load(env.conn).label_of(pages["milling"])
    assert lab is not None and lab.orig_sha256 == _sha(path.read_bytes()) and lab.orig_name == path.name
    assert _fresh(env.conn, pages["milling"]).file_id == fid and env.bucket.calls == []
    assert "补记原件指纹，写：记上 1 页（要记 1 页）。" in env.said


def test_note_and_relink_say_so_when_the_label_tables_are_missing(env) -> None:
    pages = _library(env.conn)
    base = _backup(env.tmp)
    for table in ("knowledge_labels", "knowledge_folders"):
        env.conn.execute(f"DROP TABLE {table}")
    env.conn.commit()
    assert tool.main([*ARGS, "--note", "--relink", "--dir", str(base / "国标"), "--apply"]) == 0, env.said
    text = "\n".join(env.said)
    assert classify.MISSING_SAID in text
    assert "重新挂回：两张分类表读不出（见上）" in text and "补记原件指纹：两张分类表读不出（见上）" in text
    assert _fresh(env.conn, pages["hollow"]).file_id is not None, "分类表不在，原件照样挂上"


def test_copy_legacy_copies_a_business_file_into_the_kb_partition(env) -> None:
    """挂着业务那一行的老页（2026-10-13 起从资源页拖来的）：拷一份进 kb 分区另登记一行、挂上；业务那一行不改挂单、不改类型。"""
    contract = _write(env.tmp / "资源页", "金昌达合同.pdf", b"a business contract")
    fid = int(env.conn.execute(
        "INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, parse_status) VALUES(?,?,?,?,?,'registered')",
        (7, _sha(contract.read_bytes()), str(contract), "pdf", "contract")).lastrowid)
    env.conn.commit()
    old = _page(env.conn, "金昌达合同", source_ref=f"{originals.FILE_HEAD}金昌达合同.pdf", file_id=fid)
    lib, _ = backfill.load_library(env.conn)
    assert lib.original(old) is not None and lib.original(old).legacy
    before = _snapshot(env)
    assert tool.main([*ARGS, "--copy-legacy"]) == 0 and _snapshot(env) == before, env.said
    assert any(f"挂着资源页那一份「金昌达合同.pdf」（文件编号 {fid}）" in s for s in env.said)
    assert tool.main([*ARGS, "--copy-legacy", "--apply"]) == 0, env.said
    (kb,) = _kb_rows(env.conn)
    assert kb["sha256"] == _sha(b"a business contract") and kb["oss_key"].startswith("erpf/blobs/kb/")
    assert _fresh(env.conn, old).file_id == kb["id"]
    biz = dict(env.conn.execute("SELECT order_id, doc_kind FROM files WHERE id = ?", (fid,)).fetchone())
    assert biz == {"order_id": 7, "doc_kind": "contract"}
    lab = classify.load(env.conn).label_of(old)
    assert lab is not None and lab.orig_sha256 == kb["sha256"] and lab.orig_name == "金昌达合同.pdf"


def test_kb_keys_and_the_relink_name_follow_the_upload_suffix() -> None:
    sha = _sha(b"x")
    keys = backfill.kb_keys(CFG, sha, STANDARDS["hollow"])
    assert keys[0] == f"erpf/blobs/kb/{sha[:2]}/{sha}.pdf"
    assert f"erpf/blobs/kb/{sha[:2]}/{sha}.PDF" in keys and keys[-1] == f"erpf/blobs/kb/{sha[:2]}/{sha}"
    assert backfill.kb_keys(CFG, sha, "") == [f"erpf/blobs/kb/{sha[:2]}/{sha}"]
    row = backfill.Relink(sha=sha, name="钢化.PDF", pages=[], key=f"erpf/blobs/kb/{sha[:2]}/{sha}.pdf")
    assert backfill.relink_name(row) == "钢化.pdf"
    row = backfill.Relink(sha=sha, name="", pages=[Page(slug="", title="钢化工艺", body="x")],
                          key=f"erpf/blobs/kb/{sha[:2]}/{sha}.docx")
    assert backfill.relink_name(row) == "钢化工艺.docx"
    # 云上那个键不带后缀、只记着标题（标题里有点）：名字里不能留一个像后缀的点，不然组出另一个键、再传一份
    title = STANDARD_TITLES["laminated"][0]
    row = backfill.Relink(sha=sha, name="", pages=[Page(slug="", title=title, body="x")],
                          key=f"erpf/blobs/kb/{sha[:2]}/{sha}")
    name = backfill.relink_name(row)
    assert Path(originals.safe_name(name)).suffix == "" and name.replace("．", ".") == title


# ---------------------------------------------------------------- oss_smoke --kb

def test_oss_smoke_kb_puts_heads_and_gets_one_content_addressed_object(capsys) -> None:
    bucket = Bucket()
    assert oss_smoke.main(["--kb"], client=bucket.client()) == 0
    key = oss_smoke.kb_smoke_key(CFG)
    sha = _sha(oss_smoke.KB_SMOKE_PAYLOAD)
    assert key == f"erpf/blobs/kb/_smoke/{sha[:2]}/{sha}.txt"
    assert bucket.calls == [f"PUT {key}", f"HEAD {key}", f"GET {key}"], "只 PUT / HEAD / GET，不删"
    assert oss_smoke.main(["--kb"], client=bucket.client()) == 0
    assert list(bucket.objects) == [key], "内容固定、键按内容算：跑几次都是同一个对象"
    out = capsys.readouterr().out
    assert "全部通过" in out and "AK_TEST" not in out and "SK_TEST" not in out


def test_oss_smoke_kb_reports_a_refused_write_and_a_wrong_read() -> None:
    assert oss_smoke.main(["--kb"], client=Bucket(refuse_put=True).client()) == 2
    assert oss_smoke.main(["--kb"], client=Bucket(bad_get=True).client()) == 1


def test_help_prints_the_usage_of_both_tools(capsys) -> None:
    """`--help` 照文件头印用法（argparse 会拿帮助字串做 % 格式化，写进去一个百分号就整个起不来）。"""
    for main, flag in ((tool.main, "--copy-legacy"), (oss_smoke.main, "--kb")):
        with pytest.raises(SystemExit) as stop:
            main(["--help"])
        assert stop.value.code == 0
        assert flag in capsys.readouterr().out


def test_importing_the_two_tools_does_nothing() -> None:
    """import 时不改 import 路径、不把 bll 带进来（不读配置、不连库、不联网）：直接跑脚本时才在 main 里补路径。"""
    code = ("import sys\n"
            "before = list(sys.path)\n"
            "import tools.oss_smoke, tools.kb_attach_originals\n"
            "print('SAME' if sys.path == before else 'CHANGED')\n"
            "print('NOBLL' if not any(m == 'bll' or m.startswith('bll.') for m in sys.modules) else 'BLL')\n")
    out = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=str(ROOT), capture_output=True, text=True,
                         encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split() == ["SAME", "NOBLL"], out.stdout
