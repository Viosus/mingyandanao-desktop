"""维护口令设置助手：读一个口令,打印可贴进 config/auth.yaml 的 YAML 片段。

用法（在装机机器上）：

    .venv\\Scripts\\python.exe tools/maintenance_passphrase.py

**本脚本一个字节都不写文件**——auth.yaml 含 cloud_secret,在 `_WRITABLE` 白名单
之外,只能由人手工编辑（bll/config.py 文件头的口径,别放宽）。

粘贴注意（很重要）：auth.yaml 的回落是**整份文件级**的——只要 config/auth.yaml
存在,auth.example.yaml 就整份失效。所以**不要**新建一个只有 maintenance 段的
auth.yaml,那会把 enabled/base_url 这些键全弄丢。正确做法见脚本打印的提示。
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    from bll.auth.maintenance import make_hash

    print("为「维护模式对话」设置口令。口令不会显示、不会存盘,只打印哈希。")
    one = getpass.getpass("输入口令: ")
    if not one.strip():
        print("口令不能是空的。")
        return 1
    two = getpass.getpass("再输一遍: ")
    if one != two:
        print("两次输入不一致,没有生成。")
        return 1

    hashed = make_hash(one)
    auth_path = ROOT / "config" / "auth.yaml"
    example = ROOT / "config" / "auth.example.yaml"
    print()
    print("把下面这一段加进 config/auth.yaml（已有 maintenance 段就只换 hash 那行）：")
    print()
    print("maintenance:")
    print(f'  passphrase_hash: "{hashed}"')
    print()
    if auth_path.is_file():
        print(f"config/auth.yaml 已存在（{auth_path}）,直接把上面这段贴到文件末尾。")
    else:
        print("注意:config/auth.yaml 还不存在。**先把 auth.example.yaml 完整复制"
              "一份改名 auth.yaml**,再把上面这段贴进去——")
        print(f"  复制:{example}")
        print(f"  改名为:{auth_path}")
        print("不要新建一个只有 maintenance 段的文件:auth.yaml 一旦存在,"
              "example 整份失效,别的键会全部丢掉。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
