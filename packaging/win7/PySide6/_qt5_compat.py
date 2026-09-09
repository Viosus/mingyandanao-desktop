"""把 Qt5 的老写法补成 Qt6 的写法，让同一份源码两边都能跑（Win7 版垫片的一部分）。

两条：
1. **Qt6 用 `exec()`，Qt5 只有 `exec_()`**（`exec` 在 Python 2 是关键字，所以 PySide2
   一直叫 `exec_`）。源码里有 22 处 `.exec()`。
2. **Qt6 的鼠标事件用 `position()` 返回 QPointF，Qt5 叫 `localPos()`**
   （`ui/widgets/eye_assistant.py` 拖动助手时用到）。同理补别名。

绝不覆盖 Qt 自己已有的东西——只补它没有的。

⚠ 别名必须是**真正的 Python 函数**，不能直接把 `exec_` 赋过去（2026-09-09 血的教训）
---------------------------------------------------------------------------------
第一版写的是 `cls.exec = cls.exec_`，用户装上 Win7 包后报「点『更多』程序未响应、
设置根本打不开」。查明：

- PySide2 里 `QMenu.exec_` 在 `__dict__` 里是 **staticmethod**（因为 QMenu 有一个静态
  重载 `exec_(actions, pos, ...)`）。通过**类**取 `QMenu.exec_` 拿到的是**未绑定**的
  `builtin_function_or_method`。
- 而 `builtin_function_or_method` **不实现描述符协议**（没有 `__get__`）。把它挂到类上
  当 `exec`，实例访问 `menu.exec` 时**不会重新绑定**，于是 `menu.exec(pos)` 实际调用的是
  `exec_(pos)`——**self 丢了**。shiboken 拿着错位的参数往下走，直接 0xC0000005 访问违例，
  整个进程崩掉（当天用 offscreen 最小脚本复现，退出码 -1073741819）。
- 讽刺的是，**不打这个别名反而更安全**：裸 PySide2 上 `menu.exec(pos)` 只是抛
  AttributeError。是这个别名把「报错」升级成了「崩溃」。

正确做法：挂一个真正的 Python 函数 `def exec(self, *a, **k): return self.exec_(*a, **k)`。
Python 函数实现了 `__get__`，`menu.exec(pos)` 会正常绑定成 `menu` + `pos`；而
`self.exec_` 通过**实例**取，shiboken 会给出**已绑定**的方法，参数不会错位（实测
`menu.exec_(QPoint(10,10))` 正常返回）。

**注意别写成 `type(self).exec_(self, *a)`**：那等于用类去调静态重载，实测抛
`TypeError: called with wrong argument types`。必须走实例属性 `self.exec_`。
"""


def _make_exec():
    """造一个转调 `self.exec_` 的真函数。见模块文件头「⚠」那段，别改成直接赋值。"""

    def exec(self, *args, **kwargs):        # noqa: A001 - 就是要叫这个名字
        return self.exec_(*args, **kwargs)

    exec.__doc__ = "Qt6 写法的 exec()，转调 Qt5 的 exec_()（Win7 版垫片）。"
    return exec


def install(*modules) -> list:
    """给传进来的 Qt 模块里所有有 `exec_` 没 `exec` 的类补上 `exec`。返回补过的类名。"""
    patched = []
    for mod in modules:
        for name in dir(mod):
            obj = getattr(mod, name, None)
            if not isinstance(obj, type):
                continue
            if hasattr(obj, "exec_") and "exec" not in obj.__dict__:
                try:
                    obj.exec = _make_exec()
                except (TypeError, AttributeError):
                    continue      # 补不上就算了，调用方会照常报 AttributeError
                patched.append(f"{mod.__name__}.{name}")
    return patched


#: Qt6 方法名 → Qt5 的旧名。只在类有旧名、没新名时补。
_RENAMED = {
    "position": "localPos",              # QMouseEvent 等：Qt6 返回 QPointF
    "globalPosition": "screenPos",
    "scenePosition": "windowPos",
}


def _make_forward(old_name: str):
    """造一个转调 `self.<old_name>()` 的真函数。理由同 `_make_exec`：
    这些取坐标的方法在 shiboken 里同样可能是未绑定的内建函数，直接赋值会丢 self。"""

    def forward(self, *args, **kwargs):
        return getattr(self, old_name)(*args, **kwargs)

    forward.__doc__ = f"Qt6 写法，转调 Qt5 的 {old_name}()（Win7 版垫片）。"
    return forward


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
                    setattr(obj, new_name, _make_forward(old_name))
                except (TypeError, AttributeError):
                    continue
                patched.append(f"{mod.__name__}.{name}.{new_name}")
    return patched
