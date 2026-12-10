"""空 hook：盖掉 PyInstaller 内置的 `PySide6.QtWidgets` hook（Win7 版专用）。

理由同 hook-PySide6.py：这个名字底下只有一个转发给 PySide2 的垫片，没有 Qt6 二进制。
真正要收的是 PySide2.QtWidgets，所以在这里点名，让 PySide2 的内置 hook 去干活。
"""

hiddenimports = ["PySide2.QtWidgets"]
datas = []
binaries = []
