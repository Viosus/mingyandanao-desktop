"""设置页「模型」那一组的字（2026-10-27 网页版第 8 期从 `activity/settings_activity.py` 挪来，电脑版转调、说法逐字不变）。

电脑版与网页版说同一句话：运行模式、文本 / 视觉模型、key 打码、公司数据库、云存储、「待上云」那半句、
本机缓存那一行、清理缓存之后那一句。改这几样字改这一份。

- **key 永远不给编辑**：含密钥的配置只能手工改 `config/llm.yaml`；这里只显示可辨识度（前 4 后 2）。
  网页版连那几个字都不露（`ends=False`），只说配没配——浏览器那一头不是这台机器的主人。
- **清缓存只删 `cache/blobs/<桶>/` 下的东西，绝不碰 `archive/`**（那是本机备份，清了就真没了）。
- 数据库、云存储那两格的字由 `db_provision` / `oss_provision` / `db.connection_status` 给；任何一样读不出来，
  页面照样画得出来（只说那一格读取失败）。
"""

from __future__ import annotations

import shutil
from pathlib import Path

MODE_MOCK = "演示模式（不联网）"
MODE_LIVE = "联网调用真实模型"
KEY_NONE = "未配置"
CACHE_NO_ROOT = "云存储还没配好，本机还没有缓存目录。"
CACHE_EMPTY_SAID = "本机没有缓存文件。"


def mask_key(key: str, *, ends: bool = True) -> str:
    """key 只显示可辨识度：前 4 后 2，中间打码；未配置如实说。`ends=False` 只说配没配。"""
    key = (key or "").strip()
    if not key or key.startswith("TODO"):
        return KEY_NONE
    if not ends or len(key) <= 8:
        return "已配置（••••）"
    return f"已配置（{key[:4]}••••{key[-2:]}）"


def _model_line(seg: dict, *, show_host: bool) -> str:
    model = seg.get("model") or "未配置"
    if not show_host:
        return str(model)
    return f"{model}　@　{seg.get('base_url') or '—'}"


def llm_rows(cfg: dict | None = None, *, show_host: bool = True, key_ends: bool = True) -> list[tuple[str, str]]:
    """运行模式与两段模型（电脑版 `_refresh_model` 那五行）。"""
    if cfg is None:
        from bll.config import load_llm_config

        cfg = load_llm_config()
    text_cfg = cfg.get("text") or {}
    vision_cfg = cfg.get("vision") or {}
    return [
        ("运行模式", MODE_MOCK if cfg.get("mock") else MODE_LIVE),
        ("文本模型", _model_line(text_cfg, show_host=show_host)),
        ("文本 key", mask_key(str(text_cfg.get("api_key") or ""), ends=key_ends)),
        ("视觉模型", _model_line(vision_cfg, show_host=show_host)),
        ("视觉 key", mask_key(str(vision_cfg.get("api_key") or ""), ends=key_ends)),
    ]


def db_line(*, show_host: bool = True) -> str:
    """「公司数据库」那一格。`status_text` 只读 db.yaml、不过登录闸门，连不上时接一句原因。

    `show_host=False`（网页版）只说是不是公司云库、连不连得上，不摆主机、库名与账号。
    """
    from bll.store import db as _db

    try:
        st = _db.connection_status()
    except Exception:  # noqa: BLE001 - 状态算不出来时退回只读配置那一句
        st = {}
    if show_host:
        try:
            from bll.auth.db_provision import status_text

            text = status_text()
        except Exception:  # noqa: BLE001 - 配置坏了也要把页面画出来
            text = "数据库配置读取失败"
    else:
        if st.get("engine") == "mysql":
            text = "公司数据库 MySQL"
        elif st:
            text = "单机 SQLite（本机数据盘）。"
        else:
            text = "数据库配置读取失败"
    if st.get("engine") == "mysql" and not st.get("cloud") and st.get("reason"):
        text += f"　但现在连不上：{st['reason']}"
    return text


def oss_line(*, show_host: bool = True) -> str:
    """「云存储」那一格（不含密钥）。`show_host=False` 只说配没配，不摆桶名与 endpoint。"""
    try:
        if show_host:
            from bll.auth.oss_provision import status_text

            return status_text()
        from bll.config import load_oss_config
        from bll.store.oss import OssConfig

        ok, why = OssConfig.from_dict(load_oss_config() or {}).is_ready()
        return "云存储已配置。" if ok else f"云存储未启用：{why}"
    except Exception:  # noqa: BLE001
        return "云存储配置读取失败"


def pending_note() -> str:
    """「库里还有 N 份没上云」——「去本地化」做完没做完的唯一一个可核对的数字。读不了库要说没读出来。"""
    from bll import errtext
    from bll.store import blobs, db

    try:
        conn = db.connect()
    except OSError as exc:
        return f"　待上云数量读不出来：打不开数据库——{errtext.said(exc)}"
    try:
        n = blobs.pending_count(conn)
    except Exception:  # noqa: BLE001 - 数不出来就不说数字，但要说没数出来
        return "　待上云数量数不出来。"
    finally:
        conn.close()
    if not n:
        return "　库里的文件全都在云端了。"
    return f"　库里还有 {n} 份没上云。"


def cache_usage() -> tuple[str, int, int]:
    """本机缓存 (目录, 份数, 占用字节)。目录不在就是 0 份；配置坏了当没有缓存（目录空串）。"""
    from bll.store import blobs

    try:
        root = blobs.cache_root()
    except Exception:  # noqa: BLE001 - 配置坏了就当没有缓存
        return "", 0, 0
    n = total = 0
    if root.is_dir():
        for f in root.rglob("*"):
            try:
                if f.is_file():
                    n += 1
                    total += f.stat().st_size
            except OSError:
                continue
    return str(root), n, total


def cache_line(usage, *, show_root: bool = True) -> str:
    """本机缓存那一行。`show_root=False`（网页版）不摆服务器上的目录。"""
    root, n, total = usage
    if not root:
        return CACHE_NO_ROOT
    where = f"目录：{root}" if show_root else ""
    if not n:
        return f"还没有缓存文件。{where}" if where else "还没有缓存文件。"
    head = f"{n} 份、共 {total / 1024 / 1024:.1f} MB。"
    return head + where


def clear_cache(usage) -> str:
    """清掉缓存目录下的全部东西，交回那一句结果。`usage` 是清之前量的那一份（调用方自己量，好让测试换掉量法）。"""
    root, n, _total = usage
    if not root or not n:
        return CACHE_EMPTY_SAID
    failed = 0
    for child in Path(root).iterdir():
        try:
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
        except OSError:
            failed += 1
    if failed:
        return f"清了缓存，有 {failed} 项没删掉（多半正被别的程序占着）。"
    return f"已清掉 {n} 份缓存。"
