"""把 Qt5 的老写法补成 Qt6 的写法，让同一份源码两边都能跑（Win7 版垫片的一部分）。

两条：
1. **Qt6 用 `exec()`，Qt5 只有 `exec_()`**（`exec` 在 Python 2 是关键字，所以 PySide2
   一直叫 `exec_`）。源码里有 22 处 `.exec()`，与其改源码，不如在这里给所有带 `exec_`
   的 Qt 类补一个 `exec` 别名——实测 shiboken 的类型允许 setattr。
2. **Qt6 的鼠标事件用 `position()` 返回 QPointF，Qt5 叫 `localPos()`**
   （`ui/widgets/eye_assistant.py` 拖动助手时用到，2026-09-09 实测撞到）。
   同理补别名，`globalPosition()` → `screenPos()` 一并补上。

只补不存在的，绝不覆盖 Qt 自己已有的东西。
"""


def install(*modules) -> list:
    """给传进来的 Qt 模块里所有有 `exec_` 没 `exec` 的类补上别名。返回补过的类名。"""
    patched = []
    for mod in modules:
        for name in dir(mod):
            obj = getattr(mod, name, None)
            if not isinstance(obj, type):
                continue
            if hasattr(obj, "exec_") and "exec" not in obj.__dict__:
                try:
                    obj.exec = obj.exec_
                except (TypeError, AttributeError):
                    continue      # 补不上就算了，调用方会照常报 AttributeError
                patched.append(f"{mod.__name__}.{name}")
    return patched


#: Qt6 方法名 → Qt5 的旧名。只在类**两个都有其一**时补别名。
_RENAMED = {
    "position": "localPos",              # QMouseEvent 等：Qt6 返回 QPointF
    "globalPosition": "screenPos",
    "scenePosition": "windowPos",
}


def install_event_aliases(*modules) -> list:
    """给鼠标/指针事件类补上 Qt6 的取坐标方法名。返回补过的 `类.方法`。"""
    patched = []
    for mod in modules:
        for name in dir(mod):
            obj = getattr(mod, name, None)
            if not isinstance(obj, type):
                continue
            for new_name, old_name in _RENAMED.items():
                if new_name in obj.__dict__ or not hasattr(obj, old_name):
                    continue
                try:
                    setattr(obj, new_name, getattr(obj, old_name))
                except (TypeError, AttributeError):
                    continue
                patched.append(f"{mod.__name__}.{name}.{new_name}")
    return patched
