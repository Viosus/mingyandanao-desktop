"""量网页版服务端扛不扛得住大文件（2026-10-27 网页版第 8 期，计划第六节「负载量法」）。

一份 380 页的生产任务单 PDF、一张 20MB 的编号图 DWG：网页版的核对框、明言AI 读文件、图纸画成 PDF 走的都是电脑版那几条
bll（`check/from_files.read_box`、`formats/content.read_content`、`dwg/to_pdf.render_pdf`），这里在沙箱里各跑一遍，
量用时与这一件的内存峰值；再量几件同时跑（pdfium 是全进程一把锁，`bll/pdfium_guard.py`）时各自要等多久。

    python web/tools/measure_load.py                     # 用 samples/ 里那两份，结果印成表
    python web/tools/measure_load.py --pdf X.pdf --dwg Y.dwg --parallel 3 --json out.json

**只读、零联网、不碰真数据盘**：先 `web.server.boot.configure_process(<临时目录>)`（同网页版服务进程的设法），
DWG 转出来的缓存、画出来的 PDF 都落那个临时目录，跑完删掉；模型配置钉成演示模式（读 PDF 那一条不交给模型）。
每一件在单独的子进程里跑：内存峰值按进程算（Linux 的 ru_maxrss、Windows 的 PeakWorkingSetSize），不互相沾。
服务器上量（Ubuntu、只装 LibreDWG）才是作数的那一份；开发机上量的只当参照。DWG 那一件要本机有转换通道，没有就如实说跳过。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "samples"
DEFAULT_PDF = SAMPLES / "ReportServer.pdf"
DEFAULT_DWG = SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804" / "02-玻璃编号图.dwg"
CASES = ("pdf_box", "pdf_content", "dwg_pdf", "pdf_box_parallel")


def _peak_mb() -> float:
    """这个进程到现在为止的内存峰值（MB）。"""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        psapi = ctypes.WinDLL("psapi")
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
        return pmc.PeakWorkingSetSize / 1024 / 1024
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024     # Linux 上是 KB


def _sandbox(root: Path) -> None:
    sys.path.insert(0, str(ROOT))
    from web.server.boot import configure_process

    configure_process(root)
    (root / "config").mkdir(parents=True, exist_ok=True)
    from bll.ai import llm_client

    base = llm_client.load_llm_config

    def mocked(*a, **k):
        cfg = dict(base(*a, **k) or {})
        cfg["mock"] = True
        return cfg

    llm_client.load_llm_config = mocked


def _one(case: str, src: Path, root: Path, parallel: int) -> dict:
    """子进程里跑一件，回一行结果。"""
    _sandbox(root)
    base_mb = _peak_mb()
    t0 = time.perf_counter()
    out: dict = {"case": case, "file": src.name, "size_mb": round(src.stat().st_size / 1024 / 1024, 2)}
    if case == "pdf_box":
        from bll.check.from_files import read_box

        box = read_box([str(src)], label="核对框 1")
        out["summary"] = box.summary_text() if hasattr(box, "summary_text") else ""
    elif case == "pdf_content":
        from bll.formats.content import read_content

        got = read_content(src, allow_direct=False)
        out["chars"] = len(got.text or "")
    elif case == "dwg_pdf":
        from bll.dwg.to_pdf import render_pdf

        res = render_pdf(src, root / "out.pdf")
        out["pages"] = getattr(res, "pages", None)
        out["note"] = str(getattr(res, "note", "") or "")[:120]
        out["ok"] = (root / "out.pdf").is_file()
    elif case == "pdf_box_parallel":
        from bll.check.from_files import read_box

        spans: list = []

        def work(i: int) -> None:
            a = time.perf_counter()
            read_box([str(src)], label=f"核对框 {i + 1}")
            spans.append(round(time.perf_counter() - a, 2))

        threads = [threading.Thread(target=work, args=(i,)) for i in range(parallel)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        out["parallel"] = parallel
        out["each_s"] = sorted(spans)
    out["seconds"] = round(time.perf_counter() - t0, 2)
    out["peak_mb"] = round(_peak_mb(), 1)
    out["base_mb"] = round(base_mb, 1)
    return out


def _spawn(case: str, src: Path, parallel: int) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="brain-web-load-"))
    try:
        cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--child", case, "--src", str(src),
               "--root", str(tmp), "--parallel", str(parallel)]
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT))
        lines = [ln for ln in (proc.stdout or "").splitlines() if ln.startswith("{")]
        if proc.returncode != 0 or not lines:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
            return {"case": case, "file": src.name, "error": " / ".join(tail) or f"退出码 {proc.returncode}"}
        return json.loads(lines[-1])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="量网页版服务端读大文件的用时与内存")
    ap.add_argument("--pdf", default=str(DEFAULT_PDF))
    ap.add_argument("--dwg", default=str(DEFAULT_DWG))
    ap.add_argument("--parallel", type=int, default=3)
    ap.add_argument("--cases", default=",".join(CASES))
    ap.add_argument("--json", default="")
    ap.add_argument("--child", default="")
    ap.add_argument("--src", default="")
    ap.add_argument("--root", default="")
    args = ap.parse_args(argv)
    if args.child:
        print(json.dumps(_one(args.child, Path(args.src), Path(args.root), max(1, args.parallel)), ensure_ascii=False))
        return 0
    rows = []
    for case in [c for c in args.cases.split(",") if c in CASES]:
        src = Path(args.dwg if case.startswith("dwg") else args.pdf)
        if not src.is_file():
            rows.append({"case": case, "file": src.name, "error": "没有这份文件，跳过"})
            continue
        print(f"== {case}：{src.name} …", flush=True)
        rows.append(_spawn(case, src, max(1, args.parallel)))
        print("   " + json.dumps(rows[-1], ensure_ascii=False), flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print()
    print(f"{'件':<18}{'文件':<22}{'用时(秒)':>10}{'内存峰值(MB)':>14}  说明")
    for r in rows:
        extra = r.get("error") or r.get("note") or r.get("summary") or ""
        if r.get("each_s"):
            extra = f"{r['parallel']} 件同时，各自 {r['each_s']} 秒"
        print(f"{r['case']:<18}{r['file'][:20]:<22}{r.get('seconds', '-'):>10}{r.get('peak_mb', '-'):>14}  {str(extra)[:80]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
