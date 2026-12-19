"""把 cloud/nacos-config/ 下的配置与 Sentinel 规则发布到 Nacos（标准库，幂等可重跑）。

用法（仓库根目录）：
    backend/.venv/Scripts/python.exe cloud/nacos-config/bootstrap_nacos.py \
        --nacos http://127.0.0.1:8848

- *.yaml / *.yml 发布到 DEFAULT_GROUP（dataId = 文件名）；
- *.json 发布到 SENTINEL_GROUP（Sentinel 规则数据源，dataId = 文件名）；
- --sentinel-rules-empty：把所有 *.json 以 `[]` 发布（清空规则），供冒烟开始前使用。
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path


def _post_form(url: str, data: dict[str, str], timeout: float = 5.0) -> tuple[int, str]:
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=encoded,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - 本地地址
        return response.status, response.read().decode("utf-8", errors="replace")


def publish(
    nacos: str,
    data_id: str,
    group: str,
    content: str,
    namespace: str = "",
    token: str = "",
) -> tuple[int, str]:
    data = {"dataId": data_id, "group": group, "content": content}
    if namespace:
        data["tenant"] = namespace
    if token:
        data["accessToken"] = token
    return _post_form(f"{nacos.rstrip('/')}/nacos/v1/cs/configs", data)


def login(nacos: str, username: str, password: str) -> str:
    if not username:
        return ""
    data = urllib.parse.urlencode({"username": username, "password": password}).encode("utf-8")
    request = urllib.request.Request(
        f"{nacos.rstrip('/')}/nacos/v1/auth/login",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5.0) as response:  # noqa: S310
            return json.loads(response.read().decode("utf-8")).get("accessToken", "")
    except Exception:  # noqa: BLE001 - 认证关闭/失败时匿名发布
        return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="发布 Parallax Nacos 配置与 Sentinel 规则")
    parser.add_argument("--nacos", default="http://127.0.0.1:8848")
    parser.add_argument("--namespace", default="")
    parser.add_argument("--username", default="")
    parser.add_argument("--password", default="")
    parser.add_argument(
        "--dir", default=str(Path(__file__).resolve().parent), help="配置目录"
    )
    parser.add_argument("--default-group", default="DEFAULT_GROUP")
    parser.add_argument("--sentinel-group", default="SENTINEL_GROUP")
    parser.add_argument(
        "--sentinel-rules-empty",
        action="store_true",
        help="把 Sentinel 规则文件以空数组发布（清空规则）",
    )
    args = parser.parse_args(argv)

    root = Path(args.dir)
    nacos = args.nacos.rstrip("/")
    token = login(nacos, args.username, args.password)
    failures = 0
    published = 0

    for path in sorted(root.iterdir()):
        if not path.is_file():
            continue
        if path.suffix in {".yaml", ".yml"}:
            group = args.default_group
            content = path.read_text(encoding="utf-8")
        elif path.suffix == ".json":
            group = args.sentinel_group
            content = "[]" if args.sentinel_rules_empty else path.read_text(encoding="utf-8")
        else:
            continue
        try:
            status, body = publish(nacos, path.name, group, content, args.namespace, token)
            ok = status == 200 and body.strip().lower() == "true"
            print(f"[{'OK' if ok else 'FAIL'}] {group}/{path.name} -> {status} {body[:80]}")
            if ok:
                published += 1
            else:
                failures += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {group}/{path.name}: {exc}")
            failures += 1
    print(f"published={published} failures={failures}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
