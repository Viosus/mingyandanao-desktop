"""出一份「公共格式」绘图标准文件（对外绘图用，2026-12-13）。

公共格式本身在 `bll/dwg/draw/public_format.py`（照 AutoCAD 公制缺省的 ISO-25 标注样式与国标图幅、比例、字、线宽排的）；
这个工具只是把它（带上某一家的说法、五金预设、单位名称）写成一份能在设置页「绘图标准」导入的文件。

usage:
    python tools/make_public_drawing_standard.py <输出.json> [--company-std 对内标准.json] [--company 单位名称]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg.draw import standard  # noqa: E402
from bll.dwg.draw.public_format import public_standard  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="出一份公共格式绘图标准")
    ap.add_argument("out")
    ap.add_argument("--company-std", default="")
    ap.add_argument("--company", default="")
    a = ap.parse_args(argv)
    theirs = None
    if a.company_std:
        theirs, bad = standard.loads(Path(a.company_std).read_text(encoding="utf-8"))
        if theirs is None or bad:
            print("对内标准读不成：", "；".join(bad))
            return 2
    std = public_standard(theirs, a.company)
    bad = standard.problems(std)
    if bad:
        print("公共格式那一份有问题：", "；".join(bad))
        return 2
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(standard.dumps(std), encoding="utf-8")
    print("已写：", a.out, "指纹", standard.fingerprint(std))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
