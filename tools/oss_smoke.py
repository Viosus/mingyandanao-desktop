# -*- coding: utf-8 -*-
"""文件上云（OSS）冒烟：按 oss.yaml 真连一次，传一个小对象、查在不在、取回来、出签名链接、删掉。

用法
    python tools/oss_smoke.py            读 <数据盘>/config/oss.yaml
    python tools/oss_smoke.py --keep     传完不删（想去控制台里眼见为实时用）

全程中文；**不回显任何密钥**。退出码：0 全通过 / 1 有问题 / 2 没配好或连不上
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _say(text: str) -> None:
    print(text, flush=True)


def main(argv: list[str] | None = None) -> int:
    from bll.config import load_oss_config
    from bll.store import oss

    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--keep", action="store_true", help="传完不删除测试对象")
    args = p.parse_args(argv)

    cfg = oss.OssConfig.from_dict(load_oss_config() or {})
    ready, why = cfg.is_ready()
    if not ready:
        _say(f"云存储还没配好：{why}")
        _say(r"请把 config\oss.example.yaml 复制成 <数据盘>\config\oss.yaml 并填真值。")
        return 2

    _say(f"桶 {cfg.bucket}，endpoint {cfg.endpoint}，键前缀 {cfg.key_prefix}")
    try:
        client = oss.OssClient(cfg)
    except oss.OssUnavailable as exc:
        _say(str(exc))
        return 2

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    payload = f"ERPF 云存储冒烟 {stamp}".encode("utf-8")
    import hashlib

    sha = hashlib.sha256(payload).hexdigest()
    key = oss.blob_key(cfg.key_prefix, sha, ".txt")
    _say(f"测试对象键：{key}")

    problems = 0
    try:
        _say("1/5 上传……")
        client.put_object(key, payload, content_type="text/plain")
        _say("    上传成功")

        _say("2/5 查在不在（HEAD）……")
        if client.object_exists(key):
            _say("    在")
        else:
            _say("    不在——上传像是没生效")
            problems += 1

        _say("3/5 取回来对内容……")
        got = client.get_object(key)
        if got == payload:
            _say(f"    取回 {len(got)} 字节，与上传的一致")
        else:
            _say("    取回来的内容和传上去的对不上")
            problems += 1

        _say("4/5 生成带签名的临时下载链接……")
        url = client.signed_get_url(key, ttl_s=600)
        if "Signature=" in url and cfg.access_key_secret not in url:
            _say(f"    已生成（10 分钟有效）：{url[:96]}…")
        else:
            _say("    链接不对劲")
            problems += 1

        if args.keep:
            _say("5/5 --keep：保留测试对象，去 OSS 控制台该前缀下能看到它。")
        else:
            _say("5/5 删除测试对象……")
            try:
                client.delete_object(key)
                _say("    已删除")
            except oss.OssUnavailable as exc:
                _say(f"    没删掉（{exc}）。不影响使用，可去控制台手动删；"
                     "要能自动清理请在 RAM 策略里加 oss:DeleteObject。")
    except oss.OssUnavailable as exc:
        _say(f"出错了：{exc}")
        _say("常见原因：AccessKey 不对、RAM 策略没覆盖这个桶或这个前缀、桶名/endpoint 写错、本机网络不通。")
        return 2

    if problems:
        _say(f"\n有 {problems} 项没通过。")
        return 1
    _say("\n全部通过：这台机器能往云端写、能读回来、能出临时链接。导入的文件会自动上云。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
