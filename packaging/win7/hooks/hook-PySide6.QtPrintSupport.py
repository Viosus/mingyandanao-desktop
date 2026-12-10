"""空 hook：盖掉 PyInstaller 内置的 `PySide6.QtPrintSupport` hook（Win7 版专用，2026-12-09）。

理由同 hook-PySide6.py：这个名字底下只有一个转发给 PySide2 的垫片（返利明细的打印，2026-12-07 加的），没有 Qt6 二进制。
不盖的话内置 hook 把垫片 `QtPrintSupport.py` 当 DLL 读，`PEFormatError: DOS Header magic not found`，整个 Win7 构建当场失败
（打 1.30.0 时撞到，同 2026-10-12 QtTest 那一次）。真正要收的是 PySide2.QtPrintSupport，在这里点名，让 PySide2 的内置 hook 去干活。
"""

hiddenimports = ["PySide2.QtPrintSupport"]
datas = []
binaries = []
