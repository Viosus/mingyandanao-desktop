"""账号与权限模块：单机缺省全权，可选接公司统一账号服务（云端 8630）离线验签。

对上层只暴露 service 的这几个名字；tokens 是底层格式实现，UI/页面不要直接用。
权限口径与价格字段口径见 service.py 文件头（那里是唯一真值源）。
"""

from bll.auth.service import (
    AuthError,
    Identity,
    can,
    can_see_price,
    credential_path,
    current_identity,
    is_authenticated,
    load_auth_config,
    login,
    logout,
)
from bll.auth.tokens import (
    MEMBERSHIP_LABELS,
    MEMBERSHIP_RANK,
    membership_label,
    rank_at_least,
    sign_gls1,
    verify_gls1,
)

__all__ = [
    "AuthError",
    "Identity",
    "MEMBERSHIP_LABELS",
    "MEMBERSHIP_RANK",
    "can",
    "can_see_price",
    "credential_path",
    "current_identity",
    "is_authenticated",
    "load_auth_config",
    "login",
    "logout",
    "membership_label",
    "rank_at_least",
    "sign_gls1",
    "verify_gls1",
]
