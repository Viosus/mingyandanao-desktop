"""全局测试护栏：**任何测试都不许写到真实数据盘**。

2026-08-28 踩到的：眼睛助手的拖动测试没打桩，松手时 `_save_position()` 真把
`corner=tr` 写进了开发机的 `<data_root>/config/ui.yaml`。测试改掉开发者自己的
配置是很隐蔽的伤害——下次启动应用发现眼睛跑到别的角上，谁也想不到是跑测试跑的。

所以在这里统一把「程序可写的配置目录」重定向到临时目录。需要验证真实写入行为的
测试自己 monkeypatch 回去即可（`bll.config._save_yaml` 的原子写逻辑仍受
`test_config_write` 覆盖，那套测试本来就用的临时路径）。

**只挡写、不挡读**：读配置仍走正常路径（读的是 `*.example.yaml` 兜底），
否则一堆测试拿不到缺省值。

2026-09-06 同一类伤害又抓到一次，这回是**库**：真库里躺着 24 条 pytest 临时目录的导出档案
（详见 `_isolate_real_database`）。于是把 `db.connect()` 的缺省库也一并重定向到临时目录。
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path

import pytest


#: 会话级兜底装在哪儿（`pytest_configure` 里定下；用例 `test_tooling_guards` 看它）
SESSION_SANDBOX: Path | None = None

#: `bll.config._data_root` 的原函数（照装机目录那份 app.yaml 认数据盘）。`pytest_configure` 换掉它之前存在
#: 这里——要验证「判据本身」的用例拿它换回去，再把装机目录（`_CONFIG_DIR`）指到假的
REAL_DATA_ROOT_FN = None

#: 同理，另外两个被会话级兜底换掉的原函数（`bll.config.user_config_dir`、`bll.store.db.default_db_path`）
REAL_FNS: dict = {}

#: 每条用例的隔离目录按进程内序号建（`_fresh_dir`）
_DIR_SEQ = itertools.count()


def _fresh_dir(tmp_path_factory, name: str) -> Path:
    """建一个这条用例专用的空目录（2026-12-14）。

    `tmp_path_factory.mktemp` 每建一个目录都把整个 basetemp 扫一遍找最大序号，而下面的 autouse 夹具每条用例
    要建九个：一个 worker 跑到第两千条时 basetemp 下已有一万八千个目录，每条用例光建目录就要 0.1 秒，
    全套一半的耗时花在这儿（实测第 0 条 4 毫秒、第 2000 条 107 毫秒）。这里改成进程内序号、建在 basetemp
    下的 `iso/` 里，O(1)；每条用例照旧拿到一个全新的空目录，隔离不变。"""
    root = tmp_path_factory.getbasetemp() / "iso"
    while True:
        path = root / f"{name}{next(_DIR_SEQ)}"
        try:
            path.mkdir(parents=True)
        except FileExistsError:
            continue
        return path


@pytest.fixture
def tmp_path(tmp_path_factory, request) -> Path:
    """同 pytest 自带的 `tmp_path`（这条用例一个空目录，名字取用例名前 30 个字），只是不扫 basetemp（见 `_fresh_dir`）。
    `_isolate_knowledge_files` 每条用例都要它，原样用自带的那份，全套每条都多付一次扫目录。"""
    return _fresh_dir(tmp_path_factory, re.sub(r"[\W]", "_", request.node.name)[:30])


def pytest_configure(config):
    """**会话级兜底**：函数级 monkeypatch 撤掉之后，那几个「会碰真数据盘 / 真模型」的入口落到这里，
    而不是落回真的那一份（2026-09-28 发 0.9.0 前查实）。

    下面那几条 autouse 夹具都是**每个用例**的 monkeypatch：用例一收尾就撤掉。而会话最后
    `_close_qt_windows_before_exit` 要 `processEvents()` 把窗口收干净——那一刻，前面某个用例留下的核对页
    自动核对计时器照样会响：`llm_available()` 读到开发机数据盘上的**真模型配置**、判成「能用」，
    起一条 AI 核对线程，往真数据盘的 `知识引用记录.log` 写了两行，并且很可能已经拿测试里的合成文件
    去问了真模型。复现：把那一批用例原样再跑一遍，挂一个只记「晚到的调用」的插件，
    `load_llm_config` 与 `knowledge_log.log_path` 各被调了三次、全在用例之外。

    所以在任何夹具之前把这些模块属性换成**永远指向沙箱 / 永远 mock** 的版本，而且**不撤**：
    函数级 monkeypatch 收尾时放回的就是这一份。要测真函数的用例（`test_ai_availability` 那样）
    照旧自己 reload / monkeypatch。"""
    import tempfile

    config.addinivalue_line(
        "markers", "rule_review: 这个用例要转格式填单据之后那一步 AI 复查（缺省关，见 _rule_review_off）")
    config.addinivalue_line(
        "markers", "wording_pass: 这个用例要转格式填单据之后那一步写法整理（缺省关，见 _wording_pass_off）")
    config.addinivalue_line(
        "markers", "twice_pass: 这个用例要转格式填单据时跑两遍比一比（缺省关，见 _twice_pass_off）")

    # 成本模型系数（2026-12-03）：随包模板 config/pricing.example.yaml 空着各厂自己的数，测试照锦绣前程那一套算
    # （tests/fixtures/pricing_jxqc.yaml）。`company_params.machine` 每次现调 `bll.config.load_pricing_config`，换这一处就够
    import copy as _copy

    import yaml as _yaml
    from bll import config as _bll_config

    _jx_pricing = _yaml.safe_load((Path(__file__).parent / "fixtures" / "pricing_jxqc.yaml").read_text(encoding="utf-8"))
    _bll_config.load_pricing_config = lambda: _copy.deepcopy(_jx_pricing)

    global SESSION_SANDBOX
    # 会话沙箱不在收尾时删，由下一轮开跑之前收拾 6 小时以前的（2026-11-09：一个月攒了 4700 个、2.6 GB）。
    # 只在主进程里收拾：并行跑时每个 worker 也走这里，几个进程抢着删同一批没有意义
    if not hasattr(config, "workerinput"):
        from bll import tempdirs

        tempdirs.prune("erpf_pytest_session_", 6 * 3600)
    sandbox = Path(tempfile.mkdtemp(prefix="erpf_pytest_session_"))
    SESSION_SANDBOX = sandbox

    from bll.ai import llm_client

    real_load = llm_client.load_llm_config

    def _mock_llm_config():
        try:
            cfg = dict(real_load() or {})
        except Exception:  # noqa: BLE001 - 配置读不出也照样 mock
            cfg = {}
        cfg["mock"] = True
        return cfg

    llm_client.load_llm_config = _mock_llm_config

    from bll.knowledge import knowledge_log, snapshot, vectors

    knowledge_log.log_path = lambda: sandbox / knowledge_log.LOG_NAME
    snapshot.path = lambda: sandbox / "knowledge_pages.json"
    # 参考资料的向量（2026-10-10）：落沙箱；检索时不自动补（现有检索用例要的是纯字面那条路）；补就当场算、不起线程
    vectors.store_dir = lambda: sandbox / "knowledge_vectors"
    vectors.AUTO_FILL = False
    vectors.BACKGROUND = False

    from bll.formats import convert_log

    convert_log.log_path = lambda: sandbox / convert_log.LOG_NAME

    from bll.todos import local_store

    local_store.path = lambda: sandbox / local_store.FILE_NAME

    # 同一个晚到的计时器走模块核对那条路时会连库（读词典）、会读写缓存与可写配置：
    # 下面几条与 `_isolate_user_config` / `_isolate_real_database` / `_isolate_blob_cache` /
    # `_isolate_brain_cache` 一一对应，是它们撤掉之后的落脚处（断网那条本来就是整个进程断着）
    import bll.config as cfg_mod
    import bll.store.blobs as blobs_mod
    import bll.store.db as db_mod
    from bll.brain import cache as brain_cache

    (sandbox / "user_config").mkdir()
    # 数据盘根本身（2026-10-04「data_root 只认一处」）：`<data_root>/…` 一律经 `bll.config._data_root`
    # 出，这里换掉它，晚到的计时器算出来的每一条数据盘路径都落沙箱。原函数留在 `REAL_DATA_ROOT_FN`，
    # 要照「装机那份 app.yaml」验证判据的用例（`test_data_root_single_source`）拿它换回去。
    global REAL_DATA_ROOT_FN
    REAL_DATA_ROOT_FN = cfg_mod._data_root
    REAL_FNS.update({"user_config_dir": cfg_mod.user_config_dir,
                     "default_db_path": db_mod.default_db_path})
    (sandbox / "data_root").mkdir()
    cfg_mod._data_root = lambda: sandbox / "data_root"
    # 设置页「更换存储位置」记新位置的那一份（2026-11-19，`%ProgramData%\明言大脑电脑版\data_root.json`）：
    # 测试全程读写沙箱里那一份——拿 `REAL_DATA_ROOT_FN` 验判据的用例才不会读到这台电脑上真的那一份
    from bll import data_location

    data_location.DIR_OVERRIDE = sandbox / "programdata"
    data_location._FROZEN.clear()
    cfg_mod.user_config_dir = lambda: sandbox / "user_config"
    db_mod.default_db_path = lambda: sandbox / "erpf.db"
    db_mod.load_db_config = lambda: {"engine": "sqlite"}
    blobs_mod.cache_root = lambda cfg=None: sandbox / "blob_cache" / (
        blobs_mod._safe_seg(getattr(cfg, "bucket", "")) or "_unconfigured")
    brain_cache._root = lambda: sandbox / "brain_cache"

    # 本厂资料：测试全程不去公司服务器取（`bll/company.ensure_profile` 缺资料时会顺手去取，
    # 2026-09-28）。要测取件那条路的用例自己把它打开、并注入假服务器。
    from bll import company

    company.FETCH_ENABLED = False

    # AI 收件箱（2026-09-28）：`_isolate_inbox_cache` 撤掉之后的落脚处。会话收尾时晚到的计时器要是让
    # 资源页 refresh 一次，不许起线程、不许往真数据盘写卡片状态缓存与模型读后记录
    from activity import inbox_board
    from bll.inbox import facts_store

    facts_store.cache_dir = lambda: sandbox / "inbox_cache"
    inbox_board.AUTO = False
    inbox_board.SYNC = True
    # 「AI审单」审几个文件那一轮（2026-11-08，`activity/audit_board`）同理：当场在调用线程上跑完
    from activity import audit_board as _audit_board

    _audit_board.SYNC = True
    # 「AI审单」三步工作流程的第 1 步「核对文件」（2026-11-24，`activity/audit_check`）：当场跑完、缺省按模块核对（不问模型），
    # 要测 AI 那一条的用例自己打开 `AI`
    from activity import audit_check as _audit_check

    _audit_check.SYNC = True
    _audit_check.AI = False
    # 车间草稿本的同步调度（2026-12-02，`activity/shop_board`）：测试全程不起定时器、不连 ERP；人点的那一趟当场在调用线程上跑完
    from activity import shop_board as _shop_board

    _shop_board.AUTO = False
    _shop_board.SYNC = True
    # 整理页把 AI 收件箱读到的资料带进「临时信息」（2026-10-20）：整理页在用例里成百次进门、点名一单，
    # 每次都算一遍收件结论还往框里放字，会改掉一大批照「框底下空着」写的用例。要测它的用例自己打开
    from activity import format_activity as _format_activity

    _format_activity.INBOX_CARRY = False
    # 新手引导（2026-10-11）：测试里 ui.yaml 恒退回模板、没有看过记录，不关每条建主窗口的用例都会冒泡；
    # `test_no_hints_ui` 的运行时扫描连藏着的标签都查。关着时气泡控件根本不建；要测它的用例自己打开
    from bll.onboarding import seen as _seen

    _seen.AUTO = False
    # 更新公告（2026-12-07，`bll/release_notes.py`）：测试全程不弹、不挂红点、不写 ui.yaml；要测它的用例自己打开
    from bll import release_notes as _release_notes

    _release_notes.AUTO = False
    # 应用内自动更新（2026-10-11）：测试全程不起检查定时器、不去下载服务器（没注 MockTransport 的请求一律拒）
    from bll.update import client as _upd_client, service as _upd_service

    _upd_service.AUTO = False
    _upd_client.block_network("测试不联网，这里不去看有没有新版本。")
    # 文档解析服务兜底（2026-11-08，`bll/formats/parsex.py`）：测试全程不交（模型配置本来就钉成 mock，这里再断一道；
    # 要测它的用例自己 `unblock_network()` 并注 httpx.MockTransport）
    from bll.formats import parsex as _parsex

    _parsex.block_network("测试不联网，这里不交文档解析服务。")
    # ERP 直连（2026-11-17，`bll/erp_api`）：没注 transport 的会话一律不建（用例都走 tests/erp_fake.py 的假 ERP）
    from bll.erp_api import session as _erp_session

    _erp_session.block_network("测试不联网，这里不连 ERP。")
    # 后台使用画像（2026-10-08）：测试全程不起定时器、不问模型（要测的用例直接调 `profile.run` 并传假模型配置）
    from bll.knowledge import profile as _profile

    _profile.AUTO = False
    # 每天后台拿「已制合同」改规则（2026-10-19）：测试全程不起定时器、不问模型（要测的用例直接调 `contract_learn.run`
    # 并传假模型 / 自己把 AUTO 打开）
    from bll.rules import contract_learn as _contract_learn

    _contract_learn.AUTO = False
    # 助手自己跑（2026-12-15）：测试全程不起定时器、不开对话、不问模型（要测的用例直接调 `autorun.sweep` 并传假服务 /
    # 自己把 `agent_autorun.AUTO` 打开）
    from activity import agent_autorun as _agent_autorun

    _agent_autorun.AUTO = False
    # 收件齐了后台先转合同草稿（2026-10-21）：测试全程不排、不问模型（要测的用例自己打开 `contract_draft.AUTO`）
    from bll.formats import contract_draft as _contract_draft

    _contract_draft.AUTO = False
    # 资源页「文件」页签下面的合同预览（2026-11-04）：进文件夹不自动拼（要测的用例自己打开 `doc_preview.AUTO`）
    from bll.inbox import doc_preview as _doc_preview

    _doc_preview.AUTO = False
    # 订单助手（2026-12-09）：测试全程不自动打开 AI 栏、不问模型要推荐（要测的用例自己打开 `settings.AUTO` / `advise.ENABLED`）
    from bll.order_assist import advise as _assist_advise
    from bll.order_assist import settings as _assist_settings

    _assist_settings.AUTO = False
    _assist_advise.ENABLED = False
    # 待办到点提醒（2026-10-12）：测试全程不起计时器、不弹提醒小窗（要测的用例自己打开 `todo_reminder.AUTO`）
    from activity import todo_reminder as _todo_reminder

    _todo_reminder.AUTO = False
    # 进订单文件夹时后台核 ERP 里那几张单还在不在（2026-12-13）：测试全程不起（要测的用例自己打开 `erp_gone_check.AUTO`）
    from activity import erp_gone_check as _erp_gone_check

    _erp_gone_check.AUTO = False
    # 一键下载安装 ODA 转换器（2026-10-12）：测试全程不去 ODA 官网（没注 MockTransport 的请求一律拒）
    from bll.dwg import oda_install as _oda_install

    _oda_install.block_network("测试不联网，这里不去 ODA 官网。")
    # 不在 Program Files 下的转换器要验 ODA 的签名才用（2026-11-09 安全评估）：用例里的转换器都是临时目录里造的假文件，
    # 验签名还要起 PowerShell。要测这一道的用例自己打开 `channels.SIGNATURE_CHECK`、换掉 `oda_install.verify_signature`
    from bll.dwg import channels as _channels

    _channels.SIGNATURE_CHECK = False
    # LibreDWG 读图通道（2026-10-22）：测试全程不自动找它——开发机取回过 packaging/win7/libredwg/ 的话，
    # 「ODA 不在」那几条用例会悄悄走到它上面去。要测的用例在配置里明写 libredwg_path（或自己打开 AUTO_FIND）
    from bll.dwg import libredwg as _libredwg

    _libredwg.AUTO_FIND = False
    # 侧栏「ERP」（2026-10-15）：测试全程不起 Edge、不交给默认浏览器（要看命令的用例自己打开 `LAUNCH_ENABLED`
    # 并换掉 `_popen` / `_startfile`）
    from bll import erp_web as _erp_web

    _erp_web.LAUNCH_ENABLED = False
    # 设置页「在文件管理器中显示」（2026-11-23）：测试全程不起资源管理器（要看命令的用例自己打开 `REVEAL_ENABLED`
    # 并换掉 `_spawn`）
    from bll import storage_move as _storage_move

    _storage_move.REVEAL_ENABLED = False
    # 小眼睛的眨眼循环（2026-11-02）：测试全程不自己排下一次眨眼——用例收尾时晚到的计时器不许再画一只
    # 已经在拆的眼睛；要看眨眼的用例直接调 `eye._blink_now()` 或自己把 `BLINK_AUTO` 打开
    from ui.widgets import eye_assistant as _eye_assistant

    _eye_assistant.EyeAssistant.BLINK_AUTO = False

    # 导出目录与用户模板目录（2026-09-28 那一回）不用再单独换：`export_root` / `templates_dir` 从
    # 2026-10-04 起都经上面换掉的 `_data_root` 出，晚到的计时器让交付页 / 整理页 refresh 一次也只会在
    # 沙箱下 mkdir


#: 锦绣前程那份本厂资料——与 2026-09-28 之前写死在模板与代码里的逐字相同。
#: **只给要按「照旧」口径断言的用例用**（`jx_company` 夹具）：那些用例是照着锦绣前程的单据写的。
#: 测试不随安装包发，这份放在这里不影响别的公司。
JX_COMPANY = {
    "server_id": "jxqc",
    "name": "锦绣前程玻璃有限责任公司",
    "address": "河北省沧州市青县经济开发区北区",
    "phone": "0317-5281158",
    "bank_name": "沧州银行股份有限公司青县支行",
    "bank_account": "5380 1201 0000 0694 806",
    "bank_code": "313143205386",
    "word_bank_name": "中国银行青县支行",
    "word_bank_account": "100640161460",
    "court": "河北省青县人民法院",
    "contract_wording": {
        "price_note": "此单价含税",
        "tail": ["发货前付清余款", "如需代办运输运费另计。"],
        "drop_when_ship": ["如需代办运输运费另计。"],
        "insulated_lead_days": 12,
    },
    "statement": {"min_area_m2": 0.5},
}


@pytest.fixture
def jx_company(monkeypatch):
    """这一个用例里本厂资料 = 锦绣前程那份（见 `JX_COMPANY`）。"""
    import copy

    from bll import company

    monkeypatch.setattr(company, "load_company_config", lambda: copy.deepcopy(JX_COMPANY))
    return JX_COMPANY


@pytest.fixture(autouse=True)
def _isolate_user_config(tmp_path_factory, monkeypatch):
    """把可写配置目录指到临时路径，隔离掉对真实 ui.yaml 的写入。"""
    import bll.config as cfg_mod

    sandbox = _fresh_dir(tmp_path_factory, "user_config")
    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: Path(sandbox))
    yield


@pytest.fixture(autouse=True)
def _isolate_real_database(tmp_path_factory, monkeypatch):
    """`db.connect()` 不带路径时落到临时库，绝不碰真实数据盘上的 erpf.db。

    2026-09-06 抓到的：真库 `files` 表 25 行里 24 行是 pytest 临时目录里的 docx——
    tests/test_forms.py 那几个 docx 用例只打桩了 `templates_dir` / `exports_dir`，
    没打桩落库那一步，`exports_docx.render_form_docx` 里的 `register_export` 就顺着
    `db.connect()` 写进了开发机的真库。文件本身在 tmp 里，跑完就没了，库里却留下 24 条
    指向不存在路径的档案——同 ui.yaml 那次，是很隐蔽的伤害。

    顺带把引擎钉死成 sqlite：开发机一旦有了 `db.yaml`（共库口令下发之后就会有），
    `connect()` 会按 `database.engine` 去连公司 RDS——**测试绝不能连生产库**。
    需要验证真实路径 / MySQL 分流的测试自己 monkeypatch 回去即可。
    """
    import bll.store.db as db_mod

    sandbox = _fresh_dir(tmp_path_factory, "real_db")
    monkeypatch.setattr(db_mod, "default_db_path", lambda: Path(sandbox) / "erpf.db")
    monkeypatch.setattr(db_mod, "load_db_config", lambda: {"engine": "sqlite"})
    yield


@pytest.fixture(autouse=True)
def _isolate_blob_cache(tmp_path_factory, monkeypatch):
    """取件缓存落临时目录，绝不写进开发机的 `<data_root>/cache/blobs/`。

    2026-09-12 当场又抓到一次，是同一类伤害的第三回：读取口径改成「云端为真、本机是缓存」之后，
    `blobs.materialize` 会把取回的字节落进 `<data_root>/cache/blobs/<桶名>/<对象键>`，
    而 `cache_root()` 走的是真实 `data_root()`——于是 `test_oss_blobs.py` 跑一遍，
    开发机数据盘上就多出一个 `erpf-private-test` 桶目录。更阴的是**它会让下一次跑变绿得不对**：
    缓存按内容寻址，键在每次跑里都一样，第二遍就直接命中上一遍留下的缓存、
    根本不走下载那条路，「已从云端取回」那句断言便扑空了（实测就是这么红的）。

    要验证真实缓存位置的测试自己 monkeypatch `bll.config.data_root` 回去即可
    ——这里换掉的是 `blobs.cache_root`，**桶名分目录照旧生效**，隔离不掩盖那条口径。
    """
    import bll.store.blobs as blobs_mod

    sandbox = _fresh_dir(tmp_path_factory, "blob_cache")

    def _fake_root(cfg=None):
        bucket = blobs_mod._safe_seg(getattr(cfg, "bucket", "")) or "_unconfigured"
        return Path(sandbox) / bucket

    monkeypatch.setattr(blobs_mod, "cache_root", _fake_root)
    yield


@pytest.fixture(autouse=True)
def _isolate_convert_log(tmp_path_factory, monkeypatch):
    """`转格式记录.log` 落临时目录，绝不追加到开发机的 `<data_root>/转格式记录.log`。

    2026-09-24 迁仓比对 E 盘与抢救副本时抓到的，是同一类伤害的第四回：`convert_log.log_path()`
    走真实 `data_root()`，于是**每跑一遍全套测试，真数据盘上的回执就多出几十条测试产生的记录**
    ——那份日志本来是拿来数「模型忘了哪几条规矩」的，混进测试数据，数出来的就不是真事。
    要验证真实日志位置的测试自己 monkeypatch `log_path` 回去即可。
    """
    from bll.formats import convert_log

    sandbox = _fresh_dir(tmp_path_factory, "convert_log")
    monkeypatch.setattr(convert_log, "log_path", lambda: Path(sandbox) / convert_log.LOG_NAME)
    yield


#: 全套测试里明言大脑的断网原因（用例里有断言原样找这句话的）
BRAIN_BLOCK_REASON = "测试不联网"


def _block_the_brain_server() -> None:
    from bll.brain import client as brain_client

    brain_client.block_network(BRAIN_BLOCK_REASON)


# conftest 一被导入就断网，不等第一条用例的夹具：收集阶段导入的模块、模块级建的页面也挡在里面
_block_the_brain_server()


@pytest.fixture(autouse=True)
def _never_call_the_brain_server():
    """全套测试不连明言大脑服务器（2026-09-25 改版 P8a 加）。

    「客户」「会话记录」两页的数据在手机版服务器上，页面一建出来就会去取。开发机上登录过公司账号，
    凭证里有真的会话令牌——一条没打桩的用例就会拿着它去打真服务器（读到真客户数据、甚至改了它）。
    所以这里把 `bll.brain.client` 的全局断网开关打开：`BrainClient.from_login()` 一律抛
    `BrainError("blocked", …)`，页面照「没取回来」的样子建出来。
    用例要验证请求本身的，直接 `BrainClient(..., transport=httpx.MockTransport(...))`——
    断网开关只挡 `from_login()` 这条路，不挡显式给了 transport 的客户端。

    **收尾时是重新断网，不是放开**（2026-09-25 复核）：原先用例一结束就 `unblock_network()`，
    而上一条用例起的 `BrainTask` 线程可能还活着——它在网放开之后才跑到 `from_login()`，
    就拿着真令牌去打真服务器了；两条用例之间、整个会话收尾时也都是放开的。
    现在从 conftest 导入那一刻起到进程退出一直断着。用例自己调了 `unblock_network()` 的，
    收尾这一步会把它重新断上（不管它自己恢复没恢复）。
    """
    _block_the_brain_server()
    yield
    _block_the_brain_server()


@pytest.fixture(autouse=True)
def _isolate_brain_cache(tmp_path_factory, monkeypatch):
    """明言大脑的录音 / 资料缓存落临时目录，绝不写进开发机的 `<data_root>/cache/brain/`。

    同 `_isolate_blob_cache` 那一类伤害（第五回防在前头）：下载测试会真的写文件，
    走真实 `data_root()` 就写进了数据盘，而且按账号分目录、按 sha 命中缓存——
    第二次跑会直接命中上一次留下的文件、不走下载那条路，断言变绿得不对。
    """
    from bll.brain import cache as brain_cache

    sandbox = _fresh_dir(tmp_path_factory, "brain_cache")
    monkeypatch.setattr(brain_cache, "_root", lambda: Path(sandbox))
    yield


@pytest.fixture(autouse=True)
def _isolate_data_root(tmp_path_factory, monkeypatch):
    """数据盘根落临时目录：`bll.config._data_root` 换成这条用例自己的一个空目录（2026-10-04）。

    凡是 `<data_root>/…` 的路径——库、导出目录、用户模板目录、图纸缓存、归档目录、凭据位置——
    从这天起都经 `bll.config.data_root()` / `data_path()` 出，它们按模块属性现查 `_data_root`，
    换这一个就全换了。在此之前这里换的是 `bll.exports` / `bll.exports_docx` 两个模块里的
    `load_app_config`（2026-09-28 第八回：整理页、交付页一建就在真数据盘下 mkdir `exports/` 与
    `templates/`，连 data_root 本身都被建出来，「data_root 指的目录不存在」那道闸门从此判不出来），
    而图纸缓存（`test_oda_real` 真往数据盘的 `cache/dxf` 写过）、归档目录、凭据位置一直没人换。

    要验证某个位置的用例照旧自己 monkeypatch（`bll.config._data_root` / `data_root` / 那个函数本身）——
    函数级的 monkeypatch 排在这条后面，盖得住它。要验证「装机那份 app.yaml 怎么判」的用例把
    `_data_root` 换回 `REAL_DATA_ROOT_FN`。
    """
    import bll.config as cfg_mod

    sandbox = Path(_fresh_dir(tmp_path_factory, "data_root"))
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: sandbox)
    yield


@pytest.fixture(autouse=True)
def _restore_export_dirs():
    """`main._isolate_db_for_selftest()` 把导出目录与用户模板目录换成沙箱（2026-09-25 P9）——它是直接
    赋值模块属性的（自检进程里本来就该一直换着）。用例里直接调它的，收尾把这两个函数放回原样，
    免得沙箱路径漏到后面的用例里。"""
    import bll.exports as exports_mod
    import bll.exports_docx as exports_docx_mod

    saved = (exports_mod.export_root, exports_docx_mod.templates_dir)
    yield
    exports_mod.export_root, exports_docx_mod.templates_dir = saved


@pytest.fixture(autouse=True)
def _clear_check_read_memo():
    """核对框读文件的备忘（`bll.check.from_files`，2026-10-04 起）是进程级的：两条用例对同一份真样例
    换了不同的打桩，后一条会直接拿到前一条读出来的结果。每条前后各清一次。"""
    from bll.check import ai_review, from_files

    from_files.clear_read_memo()
    ai_review.clear_understand_memo()       # AI 看文件那一步的进程级备忘（2026-11-04），同理
    yield
    from_files.clear_read_memo()
    ai_review.clear_understand_memo()


@pytest.fixture(autouse=True)
def _upload_tasks_run_inline(monkeypatch):
    """上传 / 导入任务在用例里当场跑完（2026-09-27 #13b）。

    页面的导入挪到 `activity/upload_tasks.UploadTask`（QThread）上之后，既有的二十多处同步用例
    （`page.import_paths([...])` 立刻拿返回的那句话）会拿到「已开始上传」。`SYNC = True` 让 `start()`
    不起线程、在调用它的线程上当场跑完并按同样顺序发同样的信号——**这是唯一的测试缝**。
    要验证真线程的用例自己 monkeypatch 回 False。
    """
    from activity import upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", True)
    yield


@pytest.fixture
def no_slot_errors(monkeypatch):
    """槽里抛过异常的用例判红（**不是 autouse**：明言大脑那几份测试用 `pytestmark` 挂上）。

    Qt 把槽里抛的异常只往 stderr 打一段堆栈、然后吞掉，用例照样是绿的。2026-09-25 第二轮核验逮到：
    客户页 `_on_created_checked` 末尾留着一句 `self._start(job, …)`，每次「没存上」都抛 NameError，
    三条用例跑的时候都打着堆栈、全是绿的。明言大脑两页全是线程回调驱动的，这一类漏洞最容易藏。
    收尾先等后台任务停、把排队的信号送完，再看有没有接到异常。
    """
    import sys

    caught = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: caught.append(exc))
    yield caught
    try:
        from activity import brain_tasks, upload_tasks
        from PySide6.QtWidgets import QApplication

        brain_tasks.wait_all(3000)
        upload_tasks.wait_all(3000)
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
    except ImportError:
        pass
    assert not caught, "槽里抛了异常：" + "; ".join(
        f"{t.__name__}: {v}" for t, v, _tb in caught)


@pytest.fixture(autouse=True)
def _restore_theme_state():
    """每个用例跑完把主题模式与字号缩放还回原样（2026-09-24 缺省改成浅色时加）。

    `bll.widgets.theme` 的当前模式是进程级全局量：某个用例切到深色没切回来，后面所有
    按「当前主题」取色的断言都在另一套主题里跑——红得莫名其妙，还跟用例顺序有关。
    """
    from bll.widgets import theme

    mode, scale = theme.current_mode(), theme.font_scale()
    # 应用级的样式表 / 字体 / 调色板同理（2026-09-28 晚查出）：`test_arrows_and_text_check` 给整个应用
    # `apply_app_styles` 之后没撤，于是按字母排在它后面的几千条用例全在全局样式下跑、排在前面的不在——
    # 分屏那 6 条在全套里红、单跑绿，就是这么来的。没变就不动（换样式表要把所有控件重抛光一遍，不白花）
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        QApplication = None
    app = QApplication.instance() if QApplication is not None else None
    saved = (app.styleSheet(), app.font(), app.palette()) if app is not None else None
    yield
    theme.set_mode(mode)
    theme.set_font_scale(scale)
    if app is not None and saved is not None and QApplication.instance() is app:
        sheet, font, palette = saved
        if app.styleSheet() != sheet:
            app.setStyleSheet(sheet)
        if app.font() != font:
            app.setFont(font)
        if app.palette() != palette:
            app.setPalette(palette)


@pytest.fixture(scope="session", autouse=True)
def _close_qt_windows_before_exit():
    """跑完把 Qt 的窗口收干净再让解释器退出。

    2026-09-06 两次抓到：全部用例都跑过了（一个 F 都没有）、打完 100% 之后**进程以 116 崩掉**，
    faulthandler 打的是 C 层栈——这是 PySide6 在解释器关闭时的析构竞争：十几个离屏测试模块各自
    持有 `_app = QApplication.instance() or QApplication([])`，退出时 Python 的 GC 与 Qt 抢着
    析构还活着的顶层窗口。测试结论其实是绿的，但退出码是红的，两次都得人工去翻输出才敢下结论。

    这里在会话最后主动 close + deleteLater 掉所有顶层窗口，并把事件循环走完，让 Qt 自己把它们
    释放干净；之后解释器再关就没有东西可抢了。**只清窗口，不销毁 QApplication**——单例交给
    Qt 自己收，硬删它反而会引发同一类崩溃。
    """
    yield
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    for widget in list(app.topLevelWidgets()):
        try:
            widget.close()
            widget.deleteLater()
        except RuntimeError:
            pass            # 已经被 Qt 释放过了，跳过
    app.processEvents()


@pytest.fixture(scope="session", autouse=True)
def _column_map_probe_for_module_fixtures():
    """认表、认行的替身整个会话都换上（2026-12-15 第三笔）：厂里的合同、订单也问模型认表头了，`scope="module"` 的夹具
    （读一次样例合同给一整份用例用的那几处）比逐用例的 `_never_call_the_real_model` 先跑，不在这里换就读成空的。
    逐用例那一道照留（用例自己打桩后由它复位）。"""
    from bll.formats import column_map
    from tests import probes_column_map

    mp = pytest.MonkeyPatch()
    mp.setattr(column_map, "ask_model", probes_column_map.answer)
    yield
    mp.undo()


@pytest.fixture(autouse=True)
def _isolate_knowledge_files(monkeypatch, tmp_path):
    """公司知识层落在数据盘上的两份文件（快照 `knowledge/pages.json`、回执 `知识引用记录.log`）
    一律指到临时目录（2026-09-26）。新的数据盘文件不隔离，用例就会往真数据盘写——本仓已经出过四次。
    快照按内容覆盖，用例写进真快照的假页会在下一次真转换里被当成公司知识发给模型。"""
    from bll.knowledge import knowledge_log, snapshot, vectors

    root = tmp_path / "knowledge_iso"
    root.mkdir(exist_ok=True)
    monkeypatch.setattr(snapshot, "path", lambda: root / "pages.json")
    monkeypatch.setattr(knowledge_log, "log_path", lambda: root / "知识引用记录.log")
    monkeypatch.setattr(vectors, "store_dir", lambda: root / "vectors")
    vectors.forget()
    yield
    vectors.forget()


@pytest.fixture(autouse=True)
def _rule_review_off(request, monkeypatch):
    """转格式填单据之后的 AI 复查（`bll/formats/rule_review.py`，2026-09-30）在测试里缺省关。

    产品里合同 / 订单 / 对账单缺省开；而现有几十条用例把「最后一次发给模型的提示词」当成填表那一次
    来断言，复查是后一次调用，开着就把它们的断言换成了复查的问法。复查自己的行为在
    `tests/test_rule_review.py` 里测，那些用例挂 `@pytest.mark.rule_review` 打开。"""
    if request.node.get_closest_marker("rule_review"):
        return
    from bll.formats import rule_review

    monkeypatch.setattr(rule_review, "enabled_for", lambda *_a, **_k: False)


@pytest.fixture(autouse=True)
def _wording_pass_off(request, monkeypatch):
    """转格式填单据之后的写法整理（`bll/formats/wording_pass.py`，2026-10-19）在测试里缺省关，同 `_rule_review_off`
    的理由：它是填表之后又一两次模型调用，现有用例把「最后一次发给模型的提示词」当填表那一次断言。
    自己的行为在 `tests/test_compare_group5.py` 里测，那些用例挂 `@pytest.mark.wording_pass` 打开。"""
    if request.node.get_closest_marker("wording_pass"):
        return
    from bll.formats import wording_pass

    monkeypatch.setattr(wording_pass, "enabled_for", lambda *_a, **_k: False)


@pytest.fixture(autouse=True)
def _twice_pass_off(request, monkeypatch):
    """转格式填单据时的「跑两遍比一比」（`bll/formats/twice.py`，2026-10-23）在测试里缺省关，同 `_rule_review_off`：
    现有几十条用例的假模型按调用次序交回不同的东西，多一次填表就把后面那几次的回答错位了。
    自己的行为在 `tests/test_twice_pass.py` 里测，那些用例挂 `@pytest.mark.twice_pass` 打开。"""
    if request.node.get_closest_marker("twice_pass"):
        return
    from bll.formats import twice

    monkeypatch.setattr(twice, "enabled_for", lambda *_a, **_k: False)


@pytest.fixture(autouse=True)
def _isolate_todos_file(tmp_path_factory, monkeypatch):
    """手写待办 `<data_root>/todos.json` 落临时目录，绝不写进开发机的数据盘（2026-09-27 S5 #5）。

    同上面那几条是一族（第六回防在前头）：首页的待办栏加一条就落盘，用例里加的假待办要是写进
    真数据盘，下次启动首页上就多出几条「测试用的待办」，谁也想不到是跑测试跑的。
    路径判据只在 `local_store.path()` 一处，这里就换它；要验证真实位置的用例自己 monkeypatch 回去。
    """
    from bll.todos import local_store

    sandbox = _fresh_dir(tmp_path_factory, "todos")
    monkeypatch.setattr(local_store, "path", lambda: Path(sandbox) / local_store.FILE_NAME)
    # 服务器上的待办在这台电脑上弹过没有（2026-11-05 三端互通）：同一个沙箱
    from bll.todos import notified

    monkeypatch.setattr(notified, "path", lambda: Path(sandbox) / notified.FILE_NAME)
    yield


@pytest.fixture(autouse=True)
def _isolate_inbox_cache(tmp_path_factory, monkeypatch):
    """AI 收件箱的本机缓存 `<data_root>/cache/inbox/` 落临时目录（2026-09-28，同上面那一族的第七回防在前头）。

    模型读到的内容（公司库没那张表时的退路）和卡片状态缓存都写在这儿；用例写进真数据盘，下次打开资源页
    卡片上就挂着测试造出来的「缺 3 项」。路径判据只在 `facts_store.cache_dir()` 一处，这里就换它；
    「这一轮表不在」的探测结果也一并复位，免得前一个用例的库影响后一个。
    """
    from bll.inbox import facts_store

    sandbox = _fresh_dir(tmp_path_factory, "inbox_cache")
    monkeypatch.setattr(facts_store, "cache_dir", lambda: Path(sandbox))
    facts_store.reset_probe()
    # 调度的两个测试缝（同 upload_tasks.SYNC）：资源页刷新后缺省不自动排（几十条既有的资源页用例
    # 不该平白多起一条线程）；要排的用例（test_inbox_*_offscreen）自己把 AUTO 打开，线程一律当场跑完。
    from activity import inbox_board

    monkeypatch.setattr(inbox_board, "AUTO", False)
    monkeypatch.setattr(inbox_board, "SYNC", True)
    yield
    facts_store.reset_probe()


@pytest.fixture(autouse=True)
def _never_call_the_real_model(monkeypatch):
    """全套测试零联网：模型一律 mock。

    2026-09-23 查实这一条此前**没有任何一处在守**——CLAUDE.md 写着「测试（零联网：llm mock 模式）」，
    靠的是各用例自己打桩；开发机数据盘上的 llm.yaml 是真配置，一条没打桩的用例
    （核对框读扫描件那条）当场打了两次真模型、等了四分钟。现在把 `chat()` 取缺省配置的那一格
    钉成 mock：真配置照读（模型名、家、上限都在），只是加一面 `mock: true` 的旗，
    `llm_client.chat` 见旗就回演示样例、不打网。用例要真模型的没有——要真跑请写脚本，别进 pytest。
    """
    from bll.ai import llm_client

    real = llm_client.load_llm_config

    def mocked():
        try:
            cfg = dict(real() or {})
        except Exception:  # noqa: BLE001 - 配置读不出也照样 mock
            cfg = {}
        cfg["mock"] = True
        return cfg

    monkeypatch.setattr(llm_client, "load_llm_config", mocked)
    # 2026-09-27 核对页「模型可用就默认走 AI」：拖进框那一拍先问 `bll.ai.availability.llm_available`。
    # 它本来就跟着上面那面 mock 旗判成「用不上」，这里再钉一道——两道闸门总有一道在，
    # 离屏用例绝不会因为哪天判据改了就起一条 AI 线程去打模型。要模型「可用」的用例自己再 patch 它。
    from bll.ai import availability

    monkeypatch.setattr(availability, "llm_available",
                        lambda *a, **k: (False, "测试不联网：模型是演示模式"))
    # 2026-12-15 客户 Excel 的表头交给模型认（`bll/formats/column_map`）：解析入库与整理每读一份客户料单都要问一次，
    # mock 模式下真问法只会说「模型是演示模式」、一行都读不出。测试里换成照表头粗认的替身（`tests/probes_column_map`），
    # 要测别的回答的用例自己再打桩
    from bll.formats import column_map
    from tests import probes_column_map

    monkeypatch.setattr(column_map, "ask_model", probes_column_map.answer)



@pytest.fixture(autouse=True)
def _drop_windows_this_test_left_behind(_isolate_user_config, _isolate_real_database, _isolate_blob_cache,
                                        _isolate_convert_log, _isolate_brain_cache, _isolate_data_root,
                                        _isolate_knowledge_files, _isolate_todos_file, _isolate_inbox_cache,
                                        _never_call_the_real_model):
    """用例跑完，把**这一条用例**建出来的顶层窗口删掉（2026-09-28 晚，全套卡死查出来的）。

    离屏用例没有事件循环：`deleteLater()` 排队的删除永远不执行，`close()` 又不删（窗口没设
    `WA_DeleteOnClose`），而主窗口被页面拿着的绑定方法（`navigate_handler = win._go` 这类）和
    shiboken 的父子关系兜成一个 gc 看不穿的环——于是**每一扇 MainWindow 都活到进程结束**。
    erpf-cd 的探针：开关 12 次主窗口，12 扇全活着，顶层控件从几个涨到 363（首页换视图时
    `setParent(None)` 摘下来等删的那张卡片网格与表、二十几个 QFrame……）。全套几百处 `MainWindow()`
    攒到 8GB，排在后面的分屏用例（量窗口宽度、换字号）在一台机器上红 6 条、在另一台上单核 100% 卡死。

    做法：开头记下已有的顶层窗，收尾把新冒出来的逐个 `deleteLater()`，再把排队的删除送出去
    （`sendPostedEvents(None, DeferredDelete)`——没有事件循环时只有这一句会真删）。三条讲究：
    - **不 `close()`**：主窗口的关闭会问「还有草稿，确定退出？」，离屏里一问就卡住；删不走关闭那条路。
    - **后台线程还在跑的那扇不删**：子线程随窗口一起析构、线程还没停，Qt 当场 abort。先请它停、等 10 秒，
      还不停就留着这一扇（宁可多占内存，不许把整个进程带崩）。
    - **排在隔离夹具之后收尾**（参数里点名要了它们）：析构时有控件会存配置（眼睛位置之类），
      那一刻 `user_config_dir` 等必须还指着沙箱，不然就写进开发机的真数据盘。
    """
    try:
        from PySide6.QtCore import QCoreApplication, QEvent, QThread
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield
        return
    app = QApplication.instance()
    before = list(app.topLevelWidgets()) if app is not None else []
    seen = {id(w) for w in before}              # `before` 拿着这些包装，id 在这条用例里不会被复用
    yield
    app = QApplication.instance()
    if app is None:
        return
    for widget in list(app.topLevelWidgets()):
        if id(widget) in seen:
            continue
        try:
            busy = [t for t in widget.findChildren(QThread) if t.isRunning()]
            for thread in busy:
                thread.requestInterruption()
                thread.wait(10000)
            if any(t.isRunning() for t in busy):
                continue
            widget.deleteLater()
        except RuntimeError:
            pass                                # 包装还在、C++ 那头已经没了
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    del before
