"""设置 →「模型」那一组（2026-10-27 网页版第 8 期），字取 `bll/widgets/model_text`（与电脑版同一份）。

- **谁都看得见那几行**：运行模式、文本 / 视觉模型、两把 key 配没配、公司数据库连不连得上、云存储配没配 +「待上云」那半句、
  服务器上的文件缓存那一行。**网页上不摆主机、库名、账号、桶名、endpoint 与 key 的任何字**（`show_host=False` / `ends=False`）：
  这些是这台服务器的配置，浏览器那一头不是这台机器的主人；电脑版那一组照旧全摆。
- **「刷新配置」**就是「账号与权限」那颗（向账号服务换一张令牌）；模型、数据库、云存储的配置在服务器上，网页上没有可刷的。
- **「清理缓存」只给管理员**：缓存是这个进程（一家公司）所有人共用的那一份，清掉之后大家打开文件都要重新从云上取。
  缓存那一行不摆服务器上的目录。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from web.server.db import forbidden
from web.server.deps import WebUser, current_user
from web.server.features import require_feature

# 岗位用不了设置「模型」那一组（`settings.model`，2026-11-02）的人：这两条接口 403、照实说一句；浏览器那一组也不摆
router = APIRouter(dependencies=[Depends(require_feature("settings.model"))])

ADMIN_ONLY = "只有管理员能清理服务器上的缓存。"


def _cache_line() -> str:
    from bll.widgets import model_text

    try:
        return model_text.cache_line(model_text.cache_usage(), show_root=False)
    except OSError:
        return ""


def model_payload() -> dict:
    from bll.auth import service
    from bll.widgets import model_text

    rows = model_text.llm_rows(show_host=False, key_ends=False)
    rows.append(("公司数据库", model_text.db_line(show_host=False)))
    rows.append(("云存储", model_text.oss_line(show_host=False) + model_text.pending_note()))
    return {
        "rows": [list(r) for r in rows],
        "cache": _cache_line(),
        "can_clear": bool(service.can_admin()),
    }


@router.get("/settings/model")
def get_model(user: WebUser = Depends(current_user)) -> dict:
    return model_payload()


@router.post("/settings/cache/clear")
def clear_cache(user: WebUser = Depends(current_user)) -> dict:
    from bll.auth import service
    from bll.widgets import model_text

    if not service.can_admin():
        raise forbidden(ADMIN_ONLY)
    said = model_text.clear_cache(model_text.cache_usage())
    return {"said": said, "cache": _cache_line()}
