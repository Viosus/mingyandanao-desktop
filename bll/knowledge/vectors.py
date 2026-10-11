"""参考资料的向量：算、存、取（2026-10-10，第三期接上）。

用户：「找一个中文的通用 embedding 模块去做」。选的是阿里百炼 **`text-embedding-v4`**（Qwen3-Embedding 那一代：中文通用、
100 多种语言、一条最长 8192 token、一次最多 10 条、维度 64～2048 缺省 1024），走 llm.yaml **text 段同一个 base_url 与 key**
的 OpenAI 兼容 `/embeddings`（`llm_client.embed`）。数据口径只授权了那两家（2026-08-26），向量化 2026-09-26 已拍板
「与订单数据同等对待」。DeepSeek 没有 embedding 接口：text 段配成 DeepSeek 的机器上这条路会被拒掉，检索退回只按字面
并把原因说出来（`Found.vectors`）。
**为什么不用本地模型**（bge / text2vec 那些）：要带 torch 或 onnxruntime，安装包多几百 MB（2026-10-04 刚瘦到 247MB），
Win7 那套 Python 3.8 装不上新版本；而每台机器各算一遍，一份 170 条的国标约 5 万 token、不到三分钱。

**向量只存本机**（`<data_root>/knowledge/vectors/`），是快照（`pages.json`）的派生物：转格式 / 核对 / 对话自动检索
那几条路本来就只读快照不连库，向量跟着快照走。公司库那张 `knowledge_vectors` 表**照旧没人读写**：它是一页一行、
`vec_json TEXT`，装不下一页几百段的向量（MySQL 的 TEXT 只有 64KB），要跨机器共享得另建按段的表（管理员 DDL）。

存法：一个模型一个维度一对文件 `<model>_<dim>.npy`（float16、逐行单位化）+ 同名 `.json`（每行的键）。
键 = sha256(模型 | 维度 | 发给模型的那段字)，所以同一段字换台机器算出来落在同一个键上、页改了没动的段不重算。
写是原子的（.tmp 再换名）、写不下去不抛；进程内一把锁。

什么时候算：启动与登录之后 `startup.warm`（后台线程）把快照里参考资料缺的段补齐；知识库页保存 / 确认刷快照时
（`sources.refresh_snapshot`）后台补一次；检索时发现缺的也在后台补（`AUTO_FILL`，测试里关着）。
检索那一刻**只读**——缺的段只按字面找，`Found.vectors` 里说缺几段。

mock 模式（pytest 全程）下 `llm_client.embed` 回的是按字面二元组散列出来的假向量：只让离线流程走得通，不代表语义，
语义那一半的用例自己换 `embed_texts`。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

MODEL_DEFAULT = "text-embedding-v4"
DIMS_DEFAULT = 1024
#: 发给模型的一段最多多少字：模型服务一条 8192 token，汉字按 1 token 估、留足余量
MAX_INPUT_CHARS = 6000
#: 检索时发现缺向量就在后台补一次（测试里 conftest 关掉：现有检索用例要的是纯字面那条路）
AUTO_FILL = True
#: 后台补向量真起线程；关掉就当场同步算（测试）
BACKGROUND = True

_LOCK = threading.RLock()
_STORES: dict = {}
_QUERY_CACHE: dict = {}
_QUERY_CACHE_MAX = 64
_FILL_FLAG = threading.Lock()


def store_dir() -> Path | None:
    """向量落在哪儿。取不到数据盘就 None（不记，也不报错）。"""
    try:
        from bll.config import data_root

        root = data_root()
        return root / "knowledge" / "vectors" if root.is_dir() else None
    except Exception:  # noqa: BLE001
        return None


def embedding_settings(cfg: dict | None = None) -> dict:
    from bll.knowledge.config import embedding_settings as _settings

    return _settings(cfg)


def usable(cfg: dict | None = None) -> tuple[bool, str]:
    """能不能算向量：开着、模型服务配好了（mock 算配好了，回的是假向量）。返回 (能不能, 不能的原因)。"""
    emb = embedding_settings(cfg)
    if not emb.get("enabled"):
        return False, "语义检索没开（knowledge.yaml 的 embedding.enabled）"
    try:
        from bll.ai import llm_client

        llm_cfg = llm_client.load_llm_config()
        if llm_cfg.get("mock"):
            return True, ""
        if not llm_client.llm_ready(llm_cfg):
            return False, "模型服务没配好（llm.yaml 的 text 段）"
    except Exception as exc:  # noqa: BLE001
        return False, f"模型配置读不出（{exc.__class__.__name__}）"
    return True, ""


def model_and_dims(cfg: dict | None = None) -> tuple[str, int]:
    emb = embedding_settings(cfg)
    model = str(emb.get("model") or MODEL_DEFAULT).strip() or MODEL_DEFAULT
    try:
        dims = int(emb.get("dimensions") or DIMS_DEFAULT)
    except (TypeError, ValueError):
        dims = DIMS_DEFAULT
    return model, max(1, dims)


def embed_input(page_title: str, heading: str, text: str) -> str:
    """发给模型的那段字：资料名 + 条款路径 + 正文（标题带着，单看一段也知道是谁家的哪一条）。"""
    parts = [str(page_title or "").strip(), str(heading or "").strip(), str(text or "").strip()]
    joined = "\n".join(p for p in parts if p)
    return joined[:MAX_INPUT_CHARS]


def chunk_key(model: str, dims: int, text: str) -> str:
    raw = f"{model}|{int(dims)}|{text}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def key_of(chunk, model: str, dims: int) -> str:
    return chunk_key(model, dims, embed_input(chunk.page_title, chunk.heading, chunk.text))


# ---------------------------------------------------------------- 本机存储

def _safe_name(model: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in model) or "model"


@dataclass
class _Store:
    model: str
    dims: int
    root: Path | None
    keys: dict          # 键 → 行号
    matrix: object      # numpy float16 (n × dims)，n 可以是 0
    version: int = 0    # 每次追加 +1（检索那边拿它当缓存键）

    def _paths(self) -> tuple[Path, Path] | None:
        if self.root is None:
            return None
        stem = f"{_safe_name(self.model)}_{int(self.dims)}"
        return self.root / f"{stem}.npy", self.root / f"{stem}.json"

    def rows_for(self, keys: list[str]) -> list:
        """每个键对应的行号；没有的 -1。"""
        return [self.keys.get(k, -1) for k in keys]

    def append(self, keys: list[str], vectors: list) -> int:
        """追加几行（已有的键跳过）。返回追加了几行。写盘原子、写不下去不抛。"""
        import numpy as np

        fresh = [(k, v) for k, v in zip(keys, vectors) if k not in self.keys]
        if not fresh:
            return 0
        rows = np.asarray([_unit(v, self.dims) for _k, v in fresh], dtype=np.float32)
        with _LOCK:
            start = int(self.matrix.shape[0])
            self.matrix = (rows.astype(np.float16) if start == 0
                           else np.concatenate([self.matrix, rows.astype(np.float16)], axis=0))
            for n, (k, _v) in enumerate(fresh):
                self.keys[k] = start + n
            self.version += 1
            self._save()
        return len(fresh)

    def _save(self) -> None:
        import numpy as np

        paths = self._paths()
        if paths is None:
            return
        npy, meta = paths
        try:
            npy.parent.mkdir(parents=True, exist_ok=True)
            tmp_npy = npy.with_name(npy.name + ".tmp.npy")
            np.save(str(tmp_npy), self.matrix)
            os.replace(tmp_npy, npy)
            ordered = sorted(self.keys.items(), key=lambda kv: kv[1])
            body = {"model": self.model, "dims": int(self.dims), "keys": [k for k, _r in ordered]}
            tmp_meta = meta.with_name(meta.name + ".tmp")
            with open(tmp_meta, "w", encoding="utf-8", newline="\n") as f:
                json.dump(body, f, ensure_ascii=False)
            os.replace(tmp_meta, meta)
        except Exception as exc:  # noqa: BLE001 - 记向量这一步绝不能成为第二个故障点
            print(f"[knowledge] 向量没写成（不影响本次）: {exc!r}", file=sys.stderr, flush=True)


def _unit(vec, dims: int):
    import numpy as np

    arr = np.asarray(list(vec)[:dims], dtype=np.float32)
    if arr.shape[0] < dims:
        arr = np.concatenate([arr, np.zeros(dims - arr.shape[0], dtype=np.float32)])
    norm = float(np.linalg.norm(arr))
    return arr / norm if norm > 0 else arr


def _load_store(model: str, dims: int) -> _Store:
    import numpy as np

    root = store_dir()
    store = _Store(model=model, dims=dims, root=root, keys={},
                   matrix=np.zeros((0, dims), dtype=np.float16))
    paths = store._paths()  # noqa: SLF001
    if paths is None:
        return store
    npy, meta = paths
    if not (npy.is_file() and meta.is_file()):
        return store
    try:
        body = json.loads(meta.read_text(encoding="utf-8"))
        keys = [str(k) for k in (body.get("keys") or [])]
        matrix = np.load(str(npy), allow_pickle=False)
        if (int(body.get("dims") or 0) != dims or matrix.ndim != 2 or matrix.shape[1] != dims
                or matrix.shape[0] != len(keys)):
            print(f"[knowledge] 本机向量文件对不上（{npy.name}），这一次当没有、会重算",
                  file=sys.stderr, flush=True)
            return store
        store.keys = {k: i for i, k in enumerate(keys)}
        store.matrix = matrix.astype(np.float16)
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 本机向量读不出（当没有、会重算）: {exc!r}", file=sys.stderr, flush=True)
    return store


def _store(model: str, dims: int) -> _Store:
    key = (str(store_dir()), model, int(dims))
    with _LOCK:
        got = _STORES.get(key)
        if got is None:
            got = _load_store(model, int(dims))
            _STORES[key] = got
        return got


def forget() -> None:
    """清掉进程内的缓存（测试换目录时用）。"""
    with _LOCK:
        _STORES.clear()
        _QUERY_CACHE.clear()


def version(cfg: dict | None = None) -> int:
    model, dims = model_and_dims(cfg)
    return _store(model, dims).version


# ---------------------------------------------------------------- 算

def embed_texts(texts: list[str], *, cfg: dict | None = None) -> list[list[float]]:
    """几段字 → 几个向量（顺序对应）。模型名、维度、时限取 `embedding` 段。出错抛 `LlmError`。

    用例要换语义就换这一处。"""
    from bll.ai import llm_client

    emb = embedding_settings(cfg)
    model, dims = model_and_dims(cfg)
    try:
        timeout_s = float(emb.get("timeout_s") or 20.0)
    except (TypeError, ValueError):
        timeout_s = 20.0
    return llm_client.embed([str(t or "")[:MAX_INPUT_CHARS] for t in texts], model=model,
                            dimensions=dims, timeout_s=timeout_s)


def _said_error(exc: Exception) -> str:
    from bll.ai.llm_client import LlmError

    if isinstance(exc, LlmError):
        return str(exc)
    return f"算向量时出错（{exc.__class__.__name__}）"


def fill_missing(chunks: list, *, cfg: dict | None = None, should_stop=None) -> tuple[int, str]:
    """把这些段里还没有向量的算出来、存进本机。返回 (新算了几段, 没算完的原因或空串)。

    一批一批算（`llm_client.EMBED_BATCH`），每批存一次：中途断了、停了，算过的不白算。永不抛。"""
    ok, why = usable(cfg)
    if not ok:
        return 0, why
    model, dims = model_and_dims(cfg)
    store = _store(model, dims)
    todo: dict[str, str] = {}
    for c in chunks:
        text = embed_input(c.page_title, c.heading, c.text)
        if not text.strip():
            continue
        k = chunk_key(model, dims, text)
        if k not in store.keys and k not in todo:
            todo[k] = text
    if not todo:
        return 0, ""
    from bll.ai.llm_client import EMBED_BATCH

    keys = list(todo)
    added = 0
    for i in range(0, len(keys), EMBED_BATCH):
        if should_stop is not None and should_stop():
            return added, f"按了停止，还有 {len(keys) - i} 段没算"
        batch = keys[i:i + EMBED_BATCH]
        try:
            vecs = embed_texts([todo[k] for k in batch], cfg=cfg)
        except Exception as exc:  # noqa: BLE001 - 一时算不了就停在这儿，下次接着算
            return added, f"{_said_error(exc)}，还有 {len(keys) - i} 段没算"
        if len(vecs) != len(batch):
            return added, f"模型回的向量数对不上（要 {len(batch)} 个回了 {len(vecs)} 个），还有 {len(keys) - i} 段没算"
        added += store.append(batch, vecs)
    return added, ""


def chunks_of_pages(pages: list, *, cfg: dict | None = None) -> list:
    """检索范围里那些页切出来的全部段（与检索那一侧同一把刀：`retrieve.chunks_of`）。"""
    from bll.knowledge import retrieve

    out: list = []
    for p in retrieve.searchable(pages):
        out.extend(retrieve.chunks_of(p, max_tokens=retrieve.chunk_tokens(cfg)))
    return out


def fill_for_pages(pages: list, *, cfg: dict | None = None, should_stop=None) -> tuple[int, str]:
    """这些页里参考资料与知识页缺的向量都补上（`startup.warm` 在后台线程里调）。永不抛。"""
    try:
        return fill_missing(chunks_of_pages(pages, cfg=cfg), cfg=cfg, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001
        return 0, f"算向量时出错（{exc.__class__.__name__}）"


def fill_in_background(chunks_or_pages: list, *, pages: bool = False, cfg: dict | None = None) -> bool:
    """缺的向量在后台补一次。同一时刻只跑一条；`AUTO_FILL` 关着什么都不做；`BACKGROUND` 关着当场算。
    返回有没有真的去算。"""
    if not AUTO_FILL:
        return False
    ok, _why = usable(cfg)
    if not ok:
        return False

    def job() -> None:
        try:
            if pages:
                _added, why = fill_for_pages(chunks_or_pages, cfg=cfg)
            else:
                _added, why = fill_missing(chunks_or_pages, cfg=cfg)
            if why:
                print(f"[knowledge] 后台补向量没补完：{why}", file=sys.stderr, flush=True)
        finally:
            _FILL_FLAG.release()

    if not _FILL_FLAG.acquire(blocking=False):
        return False
    if not BACKGROUND:
        job()
        return True
    threading.Thread(target=job, name="knowledge-vectors-fill", daemon=True).start()
    return True


# ---------------------------------------------------------------- 取

def matrix_for(chunks: list, *, cfg: dict | None = None):
    """这些段的向量矩阵（float32、逐行单位化，没有向量的那几行全 0）与「哪几行有」。
    一行都没有时矩阵是 None。"""
    import numpy as np

    model, dims = model_and_dims(cfg)
    store = _store(model, dims)
    rows = store.rows_for([key_of(c, model, dims) for c in chunks])
    has = [r >= 0 for r in rows]
    if not any(has):
        return None, has
    with _LOCK:
        base = store.matrix.astype(np.float32)
    out = np.zeros((len(rows), dims), dtype=np.float32)
    for i, r in enumerate(rows):
        if r >= 0:
            out[i] = base[r]
    return out, has


def query_vector(text: str, *, cfg: dict | None = None):
    """问题那一句的向量（单位化的 numpy 向量）。算不了返回 (None, 原因)。同一句短时间内只算一次。"""
    import numpy as np

    model, dims = model_and_dims(cfg)
    cache_key = (model, dims, str(text or "").strip())
    with _LOCK:
        hit = _QUERY_CACHE.get(cache_key)
    if hit is not None:
        return hit, ""
    try:
        vecs = embed_texts([cache_key[2]], cfg=cfg)
    except Exception as exc:  # noqa: BLE001
        return None, _said_error(exc)
    if not vecs:
        return None, "模型没有返回向量"
    vec = _unit(vecs[0], dims)
    if not float(np.linalg.norm(vec)) > 0:
        return None, "模型回的是零向量"
    with _LOCK:
        if len(_QUERY_CACHE) >= _QUERY_CACHE_MAX:
            _QUERY_CACHE.pop(next(iter(_QUERY_CACHE)))
        _QUERY_CACHE[cache_key] = vec
    return vec, ""


def cosine(matrix, q, has: list[bool] | None = None):
    """每一行与问题的余弦相似度；没有向量的行记 -1（永远排不到前面）。"""
    import numpy as np

    sims = matrix @ q
    if has is not None:
        sims = np.where(np.asarray(has, dtype=bool), sims, -1.0)
    return sims
