"""比两个词的时候「意思一样不一样」怎么判——**确定性词表，不叫模型**（2026-09-14）。

用户原话：「这个核对是需要理解语义的，比如 low-e 玻璃是镀膜玻璃的一种，但是镀膜玻璃
不一定是 low-e，并非只是文字核对」。

为什么不让模型判
----------------
核对是**拦截性**的：判错一次要么放错单过去，要么把对的单拦下来。铁律 1「规则 > AI」
就是为这种地方立的；CLAUDE.md 还记着首轮冒烟时模型没调工具就编造了整段核对结论。
所以语义判断走**人确认过的词表**，模型只能**提议**词条（落成 `status='pending'`，
人在词典页确认才生效——pending → confirmed 的闭环；2026-09-28 删掉的读图词典
`read_hints` 当初也是这么做的）。

三态，不是两态（这是本模块的要点）
----------------------------------
「镀膜」和「Low-E」按字比是「对不上」，按意思是「一边说得更笼统」。方向还不一样：

    料单写 Low-E、任务单写镀膜  → 笼统那边没说是不是 Low-E，**通常不算错**
    料单写镀膜、任务单写 Low-E  → 具体那边**替对方做了假设**，更值得看一眼

所以 `compare` 返回四种：`same` / `broader` / `narrower` / `differ`，
由调用方决定各自算错误还是提醒（默认口径在 `config/check_rules.yaml` 的
`semantics.severity`，铁律 4）。**绝不把「一边更笼统」直接报成「对不上」。**

词表存哪
--------
复用库里早就有的 `normalize_dict`（`dict_type / variant / standard / status`）：

- `dict_type` 是别的值（`product_config` 等）→ **同义**：variant 折到 standard；
- `dict_type = 'is_a'` → **上下位**：variant 是 standard 的一种（窄 → 宽）。

**零 DDL**——共库上 `erpf_app` 没有 ALTER，加列会让所有客户端连不上库，所以
这里一列都不加，只是给 `dict_type` 一个新取值。词典页现成就能增删。

口径
----
- **只认人确认过的**（`status` 不是 `pending`）。pending 的词条不参与判定，
  它们在词典页等人点头。
- 上下位是**有向的**，并且传递（Low-E ⊂ 镀膜 ⊂ 玻璃）。**成环就当没这条关系**
  ——环意味着词表写错了，宁可少判一条，不能让比对陷进死循环。
- 认不出就 `differ`，**不猜**（铁律 3）。「不知道这两个词什么关系」和「这两个词不一样」
  在界面上是同一句话，但都不许说成「一样」。
- 纯字符串加工，零 Qt、零模型。
"""

from __future__ import annotations

#: 上下位关系在 normalize_dict 里的 dict_type
IS_A = "is_a"

#: 比较结果
SAME = "same"           # 归一后同一个词
BROADER = "broader"     # 左边比右边笼统（右边是左边的一种）
NARROWER = "narrower"   # 左边比右边具体
DIFFER = "differ"       # 认不出关系

#: 上下位链最多走几跳。词表写错成环时的兜底（正常词表两三跳到头）
_MAX_HOPS = 8

#: 长串切段的分隔符。玻璃配置用 `+`、括号分层；别的行业的编码常用 `/ - _ ,`。
#: 这几个字符本身**不进内容**，只用来切；切完两边段数不一致就不往下判。
_SEPARATORS = "+/、，,；;　 ()（）[]【】"

#: 语义比对那几个旋钮的**代码层缺省**（2026-09-17 接上）。
#:
#: 这四项在 `config/check_rules.yaml` 的 `semantics:` 段里躺了三天**一处也没人读**
#: ——`enabled` 关不掉词典、`compound` 关不掉切段、`severity_narrower` 更是空的：
#: broader 与 narrower 一直共用 `generic.severity_broader` 那一个值，而 YAML 注释
#: 明写着「两个方向严重程度本来就不一样，所以分开配」。**旋钮转了没反应比没有旋钮糟**
#: （铁律 4 的反面：配置要现读、改完即生效）。
#:
#: 缺省**逐项等于接上之前的行为**，所以升级上来的机器（yaml 里根本没有这一段，
#: `bll/config` 命中第一份就整份返回、不与模板合并）行为一个字不变——
#: 同 `material-dup` 缺省严重度那个坑，别把缺省只写在 YAML 里。
DEFAULTS = {"enabled": True, "compound": True,
            "severity_broader": "warning", "severity_narrower": ""}


def load_params(cfg: dict | None, *, fallback_severity: str = "") -> dict:
    """读 `semantics:` 段。**认不出的值一律退回缺省，不猜**。

    `fallback_severity` 是调用方那一族原有的严重度（`generic.severity_broader`），
    留着是为了不推翻现场 yaml：`semantics:` 段没写时仍按它走；写了就以它为准
    （更具体的那一份说了算）。narrower 没单独写时跟 broader 同值——
    **这正是接上之前的行为**，不是新判断。
    """
    sec = ((cfg or {}).get("semantics") or {})
    got = dict(DEFAULTS)
    if not isinstance(sec, dict):
        sec = {}
    for key in ("enabled", "compound"):
        val = sec.get(key)
        if isinstance(val, bool):
            got[key] = val
    broader = str(sec.get("severity_broader") or "").strip()
    got["severity_broader"] = broader or fallback_severity or DEFAULTS["severity_broader"]
    narrower = str(sec.get("severity_narrower") or "").strip()
    got["severity_narrower"] = narrower or got["severity_broader"]
    return got


def _split(text: str) -> list[str]:
    """按分隔符切段，空段丢掉。"""
    out, buf = [], []
    for ch in str(text or ""):
        if ch in _SEPARATORS:
            if buf:
                out.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf))
    return out


def _strip_common(a: str, b: str) -> tuple[str, str]:
    """剥掉两段共同的前缀与后缀：`双银Low-E` / `双银镀膜玻璃` → `Low-E` / `镀膜玻璃`。"""
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    j = 0
    while j < min(len(a), len(b)) - i and a[len(a) - 1 - j] == b[len(b) - 1 - j]:
        j += 1
    return a[i:len(a) - j], b[i:len(b) - j]


def _clean(text) -> str:
    """比字之前最轻的归一：去首尾空白、全角空格压成半角、大小写折平。

    **只做这三样**——「Low-E」与「low-e」是同一个词，但「低辐射」不是，
    那种要靠词表（同义），不靠猜。
    """
    return " ".join(str(text or "").replace("　", " ").split()).lower()


class Vocabulary:
    """一份词表：同义（variant → standard）+ 上下位（窄 → 宽）。

    从库里装（`from_db`）或直接给字典（测试与配置用）。**不缓存**——
    词典页改完即生效，口径同 `load_check_rules`（铁律 4）。
    """

    def __init__(self, synonyms: dict | None = None, is_a: dict | None = None,
                 *, enabled: bool = True, compound: bool = True) -> None:
        self._syn = {_clean(k): _clean(v) for k, v in (synonyms or {}).items() if k and v}
        self._is_a: dict[str, set[str]] = {}
        for narrow, wide in (is_a or {}).items():
            for w in ([wide] if isinstance(wide, str) else list(wide or [])):
                if narrow and w:
                    self._is_a.setdefault(_clean(narrow), set()).add(_clean(w))
        #: 两个旋钮来自 `config/check_rules.yaml` 的 `semantics:` 段（`load_params`）。
        #: 缺省都是 True = 接上这两个旋钮之前的行为。
        self._enabled = bool(enabled)
        self._compound = bool(compound)

    def configured(self, params: dict | None) -> "Vocabulary":
        """按 `load_params` 给的那几项返回一份同词条、不同旋钮的词表。

        **不改自己**：词表由调用方（核对页）从库里装好传进来，同一份可能同时给几处用；
        就地改旗标会让另一处莫名其妙换了行为。旗标没变就原样返回自己。
        """
        want_on = bool((params or {}).get("enabled", True))
        want_compound = bool((params or {}).get("compound", True))
        if want_on == self._enabled and want_compound == self._compound:
            return self
        out = Vocabulary(enabled=want_on, compound=want_compound)
        out._syn = dict(self._syn)                       # noqa: SLF001 - 同类
        out._is_a = {k: set(v) for k, v in self._is_a.items()}   # noqa: SLF001
        return out

    @classmethod
    def from_db(cls, conn, *, dict_types=None) -> "Vocabulary":
        """从 `normalize_dict` 装。只取人确认过的词条（pending 的不算数）。"""
        syn: dict[str, str] = {}
        is_a: dict[str, list[str]] = {}
        if conn is None:
            return cls()
        try:
            rows = conn.execute(
                "SELECT dict_type, variant, standard, status FROM normalize_dict").fetchall()
        except Exception:       # noqa: BLE001 - 词表读不到就退回纯字面比，不许崩
            return cls()
        for r in rows:
            if str(r["status"] or "").strip() == "pending":
                continue
            kind = str(r["dict_type"] or "").strip()
            variant, standard = str(r["variant"] or ""), str(r["standard"] or "")
            if not variant or not standard:
                continue
            if kind == IS_A:
                is_a.setdefault(variant, []).append(standard)
            elif dict_types is None or kind in dict_types:
                syn[variant] = standard
        return cls(syn, is_a)

    # ---- 归一 ----

    def normalize(self, text) -> str:
        """同义折平：跟着 variant → standard 走，**最多走 `_MAX_HOPS` 跳**。

        「A→B、B→A」这种环是词表写错了，走到上限就停在当前值，不死循环。
        """
        cur = _clean(text)
        for _ in range(_MAX_HOPS):
            nxt = self._syn.get(cur)
            if not nxt or nxt == cur:
                break
            cur = nxt
        return cur

    # ---- 上下位 ----

    def ancestors(self, text) -> set[str]:
        """这个词的所有上位词（更笼统的说法），传递闭包。成环即止。"""
        start = self.normalize(text)
        seen: set[str] = set()
        frontier = [start]
        for _ in range(_MAX_HOPS):
            nxt: list[str] = []
            for node in frontier:
                for wide in self._is_a.get(node, ()):  # 已在构造时 _clean 过
                    wide = self.normalize(wide)
                    if wide and wide not in seen and wide != start:
                        seen.add(wide)
                        nxt.append(wide)
            if not nxt:
                break
            frontier = nxt
        return seen

    def is_a(self, narrow, wide) -> bool:
        """narrow 是不是 wide 的一种。"""
        return self.normalize(wide) in self.ancestors(narrow)

    # ---- 比较 ----

    def compare(self, left, right) -> tuple[str, str]:
        """两个词什么关系。返回 (结果, 中文人话)。

        结果四选一：`same` / `broader`（左边更笼统）/ `narrower`（左边更具体）/ `differ`。
        **认不出关系一律 `differ`，不猜**——但措辞要说清是「看不出关系」而不是「肯定不同」。
        """
        if not self._enabled:
            # 词典被关掉了（`semantics.enabled: false`）：只按字面比，**并说清没查过词典**
            # ——空词表那条路会说「词典里也查不到这两个词的关系」，那是句假话
            # （同 2026-09-15 没登录时静默按字面比那一处的教训）。
            a_raw, b_raw = str(left or "").strip(), str(right or "").strip()
            if _clean(a_raw) == _clean(b_raw):
                return SAME, ""
            return DIFFER, (f"「{a_raw or '空着'}」与「{b_raw or '空着'}」对不上"
                            "（这一次没查语义词典，只按字面比）。")
        verdict, why = self._plain(left, right)
        if verdict != DIFFER:
            return verdict, why
        if not self._compound:
            return verdict, why
        return self._compound_verdict(str(left or "").strip(), str(right or "").strip())

    def _plain(self, left, right) -> tuple[str, str]:
        """整格直接比：归一 → 相等 → 上下位。**不切段、不递归。**

        `compare` 与 `_compound_verdict` 都走这一支（后者 2026-09-17 从 `_compound`
        改名——`self._compound` 现在是那个开关旗标，同名会把方法盖掉）。
        分出来是因为切完段之后
        还要再比一次，而它当初直接回调 `compare` 造成了无限递归
        （`钢化` 对 `Low-E` 切不开、剥不掉，原样再比一遍就自己叫自己）——
        测试一跑就红，值得留个记号。
        """
        a_raw, b_raw = str(left or "").strip(), str(right or "").strip()
        a, b = self.normalize(a_raw), self.normalize(b_raw)
        if not a and not b:
            return SAME, ""
        if not a or not b:
            return DIFFER, "一边有、一边空着。"
        if a == b:
            if _clean(a_raw) != _clean(b_raw):
                return SAME, f"「{a_raw}」和「{b_raw}」按词典是同一个意思。"
            return SAME, ""
        if self.is_a(b, a):
            return BROADER, (f"「{a_raw}」比「{b_raw}」笼统——{b_raw} 是 {a_raw} 的一种。"
                             f"不冲突，但「{a_raw}」这边没说是不是 {b_raw}。")
        if self.is_a(a, b):
            return NARROWER, (f"「{a_raw}」比「{b_raw}」具体——{a_raw} 是 {b_raw} 的一种。"
                              f"「{b_raw}」那边没说这么细，这边是替它定死了。")
        return DIFFER, f"「{a_raw}」与「{b_raw}」对不上（词典里也查不到这两个词的关系）。"

    # ---- 长串里的一小处差异 ----

    def _compound_verdict(self, a_raw: str, b_raw: str) -> tuple[str, str]:
        """整格对不上时，再看看**差异是不是只落在其中一段上**。

        真实的玻璃配置是一长串：

            8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+12钢化夹层双中空玻璃
            8超白+1.9PVB+8超白（双银镀膜玻璃）+18Ar+…

        整串比必然「对不上」，可真正的差别只有 `Low-E` 对 `镀膜玻璃` 这一处，
        而那恰好是词典里的上下位关系。**不切开就永远打不中用户说的那个场景。**

        做法刻意保守，只认最清楚的一种情形：
        - 按分隔符切开之后，两边**各只有一段不一样**（多处不一样就老实说对不上，
          逐处判容易把两个真不同的配置说成「只是更笼统」）；
        - 那一段再剥掉共同的前后缀（`双银Low-E` / `双银镀膜玻璃` → `Low-E` / `镀膜玻璃`），
          剩下的两截过一遍词典。

        判不出就还是 `differ`——**宁可多报一条让人看，不许把差异说没**（铁律 3）。
        """
        a_parts, b_parts = _split(a_raw), _split(b_raw)
        if not a_parts or not b_parts or len(a_parts) != len(b_parts):
            return DIFFER, f"「{a_raw}」与「{b_raw}」对不上（词典里也查不到这两个词的关系）。"
        diffs = [(x, y) for x, y in zip(a_parts, b_parts) if _clean(x) != _clean(y)]
        if len(diffs) != 1:
            return DIFFER, f"「{a_raw}」与「{b_raw}」对不上（有 {len(diffs)} 处不一样）。"
        x, y = _strip_common(*diffs[0])
        if not x or not y:
            return DIFFER, f"「{a_raw}」与「{b_raw}」对不上（差在「{diffs[0][0]}」对「{diffs[0][1]}」）。"
        if (x, y) == (a_raw, b_raw):
            # 切不开也剥不掉（两个单词），那就是整格比的那一种情形，别换个说法再说一遍
            return self._plain(a_raw, b_raw)
        # **只比一次，不回调 compare**——切不开、剥不掉时那就是自己叫自己
        verdict, why = self._plain(x, y)
        if verdict == DIFFER:
            return DIFFER, f"「{a_raw}」与「{b_raw}」对不上（差在「{x}」对「{y}」）。"
        head = "这一处一样" if verdict == SAME else "差的这一处是上下位关系"
        return verdict, f"整串只差一处——{head}：{why}"
