"""空 hook：盖掉 PyInstaller 内置的 PySide6 hook（Win7 版专用）。

Win7 版里 `PySide6` 只是个转发给 PySide2 的垫片（见 ../PySide6/__init__.py），
本身不含任何 Qt 二进制。但 PyInstaller 一看到这个名字就会跑它内置的 PySide6 hook 去收 Qt6，
接着发现 PySide2 也在收，于是直接中止：
    ERROR: Aborting build process due to attempt to collect multiple Qt bindings packages

`hookspath` 里的 hook 优先于内置 hook，所以这里放一个什么都不做的同名 hook 就能让它闭嘴。
真正的 Qt 由 PySide2 那套内置 hook 负责收集，一份不少。
"""

hiddenimports = []
datas = []
binaries = []
