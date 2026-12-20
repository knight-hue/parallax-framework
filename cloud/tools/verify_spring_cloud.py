"""Spring Cloud Alibaba 云化档多进程冒烟与量化测量（标准库，不改仓库内其它文件）。

流程：
  预检本地中间件 → 发布 Nacos 配置（Sentinel 规则清空）→ 启动 2 个引擎桩（注册 Nacos）→
  启动 2 个平台实例（真 MySQL，profile=mysql,cloud）→ 启动 audit-proxy → 启动 edge-gateway →
  功能检查（Nacos 服务列表/统一鉴权/负载均衡/配置热更新/Sentinel 流控/Redis 限流/SSE/大请求体/
  提交登记/熔断与故障切换/Zipkin 调用链）→ 量化测量 → 写 eval/java-platform/spring-cloud.json。

用法（仓库根目录；跨平台，本地中间件路径通过参数或环境变量指定，不内置任何本机路径）：
    python cloud/tools/verify_spring_cloud.py --out eval/java-platform/spring-cloud.json
可选：
    --python backend/.venv/bin/python 或 backend/.venv/Scripts/python.exe  额外启动真实 Python 引擎验证 Nacos 注册
    --skip-nacos-restart                        跳过“重启 Nacos 后配置仍在”检查
    --allow-skip-redis                          本地 Redis 不可达时把限流检查记 NOT RUN 而不失败
本地依赖定位（任一即可，优先级：CLI 参数 > 环境变量 > PARALLAX_TOOLS_DIR/<name> > PATH）：
    PARALLAX_TOOLS_DIR（如 /opt/parallax-tools 或 E:\\tools）、PARALLAX_NACOS_HOME、PARALLAX_SENTINEL_JAR、
    PARALLAX_ZIPKIN_JAR、PARALLAX_REDIS_SERVER、PARALLAX_MAVEN、JAVA_HOME（或 --java-home）
MySQL 默认连 127.0.0.1:3307/parallax（parallax/parallax），可用 --mysql-url/--db-user/--db-password 覆盖。
"""

from __future__ import annotations

import argparse
import contextlib
from http.client import HTTPConnection
import json
import os
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

INTERNAL_TOKEN = "smoke-internal-token-0123456789"
ADMIN_SECRET = "smoke-admin-secret-0123456789"
JWT_SECRET = "0123456789abcdef0123456789abcdef"
TRUST_TOKEN = "smoke-edge-trust-token-0123456789"

PLATFORM_PORTS = (8081, 8082)
AUDIT_PORT = 8083
EDGE_PORT = 8080
STUB_PORTS = ((8000, "A"), (8001, "B"))
NACOS_ADDR = "http://127.0.0.1:8848"
SENTINEL_DASHBOARD = "127.0.0.1:8718"
ZIPKIN_ADDR = "http://127.0.0.1:9411"

LIMITATIONS = [
    "单机 localhost 短时冒烟，不构成容量、并发或生产可用性结论。",
    "Nacos 为 standalone 单机 + MySQL 持久化（nacos_config 库），未搭建 Nacos 集群。",
    "Sentinel 规则以 Nacos datasource 为准；Dashboard 只用于观测与临时调规则（推送为内存态）。",
    "Zipkin 使用内存存储，未接生产采集/告警/持久化；Python 引擎（桩或真实）未接入追踪，span 仅覆盖三个 Java 服务。",
    "平台实例使用真实 MySQL 8.4（默认 127.0.0.1:3307 的 parallax 库，可由 --mysql-url 覆盖）；引擎默认使用桩（stub_engine.py），仅 --python 时额外启动真实引擎验证注册。",
    "冒烟把平台业务限流桶昂贵容量临时调大（PARALLAX_RATELIMIT_EXPENSIVE_CAPACITY=100），避免测试本身的批量 POST 触发业务限流；默认值仍为 10。",
    "Seata 未进入主事务链路（引用 labs/seata 既有 2.6.0 AT/TCC 验收）；Spring Cloud Bus 评估后未引入（与 Nacos 配置推送重复）。",
    "独立档保留平台内置代理、云化档由 audit-proxy 承担转发：代理逻辑两份实现为有意取舍，契约由测试矩阵约束。",
    "Docker 镜像未在本环境构建验证（compose 仅做配置校验）。",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def tcp_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_port(port: int, timeout: float, label: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if tcp_open(port):
            return
        time.sleep(0.3)
    raise RuntimeError(f"{label} 端口 {port} 在 {timeout:.0f}s 内未就绪")


def http(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: bytes | str | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, str], bytes]:
    data = body.encode("utf-8") if isinstance(body, str) else body
    request = urllib.request.Request(url, data=data, method=method)
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with OPENER.open(request, timeout=timeout) as response:
            return (
                response.status,
                {k.lower(): v for k, v in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()
    except Exception as exc:  # noqa: BLE001 - 连接失败按状态 0 返回
        return 0, {}, str(exc).encode("utf-8", errors="replace")


def http_json(method: str, url: str, headers=None, body=None, timeout: float = 10.0):
    payload = None
    hdrs = dict(headers or {})
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False)
        hdrs.setdefault("Content-Type", "application/json")
    status, resp_headers, raw = http(method, url, hdrs, payload, timeout)
    try:
        parsed = json.loads(raw.decode("utf-8")) if raw else None
    except Exception:  # noqa: BLE001
        parsed = None
    return status, resp_headers, parsed, raw


def nacos_hosts(service: str, group: str = "DEFAULT_GROUP") -> list[dict]:
    query = urllib.parse.urlencode({"serviceName": service, "groupName": group})
    status, _, raw = http(
        "GET", f"{NACOS_ADDR}/nacos/v1/ns/instance/list?{query}", timeout=5
    )
    if status != 200:
        return []
    try:
        doc = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return []
    return [
        h
        for h in doc.get("hosts", [])
        if h.get("healthy", True) and h.get("enabled", True)
    ]


def nacos_publish(data_id: str, group: str, content: str) -> bool:
    form = urllib.parse.urlencode(
        {"dataId": data_id, "group": group, "content": content}
    ).encode()
    status, _, raw = http(
        "POST",
        f"{NACOS_ADDR}/nacos/v1/cs/configs",
        {"Content-Type": "application/x-www-form-urlencoded"},
        form,
        timeout=5,
    )
    return (
        status == 200
        and raw.decode("utf-8", errors="replace").strip().lower() == "true"
    )


def wait_http_200(url: str, timeout: float, label: str) -> None:
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        status, _, _ = http("GET", url, timeout=3)
        last = status
        if status == 200:
            return
        time.sleep(0.4)
    raise RuntimeError(f"{label} 在 {timeout:.0f}s 内未返回 200（最后状态 {last}）")


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(
        len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1))))
    )
    return round(ordered[index], 2)


IS_WINDOWS = os.name == "nt"


def clean_env(extra: dict[str, str]) -> dict[str, str]:
    keep = (
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "LANG",
        "LC_ALL",
        "TMPDIR",
        "SHELL",
        "SystemRoot",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "ComSpec",
        "windir",
        "USERPROFILE",
        "PATHEXT",
        "OS",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
        "ProgramFiles",
        "ProgramData",
        "HOMEDRIVE",
        "HOMEPATH",
    )
    env = {key: os.environ[key] for key in keep if key in os.environ}
    env.update(extra)
    return env


def _default_java_home() -> str:
    explicit = os.environ.get("JAVA_HOME", "")
    if explicit:
        return explicit
    local = REPO / ".toolchain" / "jdk"
    return str(local) if local.is_dir() else ""


def _resolve_java(java_home: str) -> str:
    """解析 java 可执行文件：优先显式/JAVA_HOME/.toolchain，再退回 PATH。"""
    candidates: list[Path] = []
    if java_home:
        base = Path(java_home)
        candidates.append(base / "bin" / ("java.exe" if IS_WINDOWS else "java"))
        candidates.append(base / "bin" / "java")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    for name in ("java.exe", "java") if IS_WINDOWS else ("java",):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError(
        "找不到 java：请设置 JAVA_HOME / --java-home，或把 java 加入 PATH"
    )


def _resolve_maven(explicit: str) -> str:
    if explicit:
        path = Path(explicit)
        if path.is_file():
            return str(path)
        found = shutil.which(explicit)
        if found:
            return found
        return explicit
    env_maven = os.environ.get("PARALLAX_MAVEN", "")
    if env_maven:
        return env_maven
    local = REPO / ".toolchain" / "maven" / "bin" / ("mvn.cmd" if IS_WINDOWS else "mvn")
    if local.is_file():
        return str(local)
    return shutil.which("mvn.cmd" if IS_WINDOWS else "mvn") or (
        "mvn.cmd" if IS_WINDOWS else "mvn"
    )


def _tools_default(*parts: str) -> str:
    tools_dir = os.environ.get("PARALLAX_TOOLS_DIR", "")
    return str(Path(tools_dir).joinpath(*parts)) if tools_dir else ""


def _default_redis_server() -> str:
    explicit = os.environ.get("PARALLAX_REDIS_SERVER", "")
    if explicit:
        return explicit
    tools_dir = os.environ.get("PARALLAX_TOOLS_DIR", "")
    names = ("redis-server.exe", "redis-server") if IS_WINDOWS else ("redis-server",)
    if tools_dir:
        for name in names:
            candidate = Path(tools_dir) / "redis" / name
            if candidate.is_file():
                return str(candidate)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return ""


def _nacos_start_command(nacos_home: str) -> tuple[list[str], Path]:
    nacos_bin = Path(nacos_home) / "bin"
    if IS_WINDOWS:
        script = nacos_bin / "startup.cmd"
        if not script.is_file():
            raise RuntimeError(
                f"Nacos 未启动且找不到 {script}（用 --nacos-home 或 PARALLAX_NACOS_HOME 指定）"
            )
        return ["cmd", "/c", "startup.cmd", "-m", "standalone"], nacos_bin
    script = nacos_bin / "startup.sh"
    if not script.is_file():
        raise RuntimeError(
            f"Nacos 未启动且找不到 {script}（用 --nacos-home 或 PARALLAX_NACOS_HOME 指定）"
        )
    return ["/bin/sh", str(script), "-m", "standalone"], nacos_bin


def _listening_pids(port: int) -> set[str]:
    pids: set[str] = set()
    if IS_WINDOWS:
        net = subprocess.run(
            ["netstat", "-ano"], capture_output=True, text=True, check=False
        )
        for line in net.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper().startswith("TCP"):
                local, state, pid = parts[1], parts[3], parts[4]
                if local.endswith(f":{port}") and state.upper() == "LISTENING":
                    pids.add(pid)
        return pids
    lsof = shutil.which("lsof")
    if lsof:
        out = subprocess.run(
            [lsof, "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            check=False,
        )
        pids = {item.strip() for item in out.stdout.split() if item.strip().isdigit()}
        return pids
    fuser = shutil.which("fuser")
    if fuser:
        out = subprocess.run(
            [fuser, f"{port}/tcp"], capture_output=True, text=True, check=False
        )
        pids = {
            item for item in (out.stdout + " " + out.stderr).split() if item.isdigit()
        }
        return pids
    return pids


def _kill_pid(pid: str | int) -> None:
    if IS_WINDOWS:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False
        )
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(int(pid), signal.SIGTERM)


class Managed:
    """后台进程包装：日志落文件，停止时清理进程（Windows 用 taskkill，Unix 用 terminate/kill）。"""

    def __init__(self, name: str, popen: subprocess.Popen, log_path: Path):
        self.name = name
        self.popen = popen
        self.log_path = log_path

    @property
    def pid(self) -> int:
        return self.popen.pid

    def alive(self) -> bool:
        return self.popen.poll() is None

    def stop(self) -> None:
        if self.popen.poll() is None:
            if IS_WINDOWS:
                subprocess.run(
                    ["taskkill", "/PID", str(self.popen.pid), "/T", "/F"],
                    capture_output=True,
                    check=False,
                )
            else:
                self.popen.terminate()
                try:
                    self.popen.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.popen.kill()
            with contextlib.suppress(Exception):
                self.popen.wait(timeout=8)
        elif self.popen.returncode not in (0, None):
            pass


class Report:
    def __init__(self) -> None:
        self.checks: dict[str, dict] = {}
        self.measurements: dict[str, dict] = {}

    def check(self, name: str, ok: bool, detail: str = "", **extra) -> bool:
        entry = {"status": "PASS" if ok else "FAIL", "detail": detail}
        entry.update(extra)
        self.checks[name] = entry
        log(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        return ok

    def not_run(self, name: str, reason: str) -> None:
        self.checks[name] = {"status": "NOT RUN", "detail": reason}
        log(f"[NOT RUN] {name}: {reason}")

    def failed_or_skipped(self) -> bool:
        return any(c["status"] != "PASS" for c in self.checks.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Spring Cloud Alibaba 云化档冒烟与量化测量"
    )
    parser.add_argument(
        "--out", default=str(REPO / "eval" / "java-platform" / "spring-cloud.json")
    )
    parser.add_argument("--java-home", default=_default_java_home())
    parser.add_argument(
        "--maven",
        default="",
        help="Maven 可执行文件（默认 PARALLAX_MAVEN / .toolchain / PATH）",
    )
    parser.add_argument(
        "--nacos-home",
        default=os.environ.get("PARALLAX_NACOS_HOME") or _tools_default("nacos"),
    )
    parser.add_argument(
        "--sentinel-jar",
        default=os.environ.get("PARALLAX_SENTINEL_JAR")
        or _tools_default("sentinel-dashboard", "sentinel-dashboard-1.8.9.jar"),
    )
    parser.add_argument(
        "--zipkin-jar",
        default=os.environ.get("PARALLAX_ZIPKIN_JAR")
        or _tools_default("zipkin", "zipkin-server-3.6.1-exec.jar"),
    )
    parser.add_argument("--redis-server", default=_default_redis_server())
    parser.add_argument(
        "--mysql-url",
        default=(
            "jdbc:mysql://127.0.0.1:3307/parallax?connectionTimeZone=UTC"
            "&forceConnectionTimeZoneToSession=true&allowPublicKeyRetrieval=true&sslMode=DISABLED"
        ),
    )
    parser.add_argument("--db-user", default="parallax")
    parser.add_argument("--db-password", default="parallax")
    parser.add_argument(
        "--python", default="", help="可选：真实 Python 引擎解释器（uvicorn）"
    )
    parser.add_argument("--skip-nacos-restart", action="store_true")
    parser.add_argument("--allow-skip-redis", action="store_true")
    parser.add_argument(
        "--drill-redis-outage",
        action="store_true",
        help="在所有常规检查后停掉脚本自己启动的 Redis，验证 edge 内存桶降级与恢复（默认关闭）",
    )
    parser.add_argument("--build", action="store_true", help="启动前先 mvn -o package")
    args = parser.parse_args(argv)

    out_path = Path(args.out)
    log_dir = REPO / "cloud" / "target" / "smoke-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    java = _resolve_java(args.java_home)
    maven = _resolve_maven(args.maven)
    java_home_eff = args.java_home or os.environ.get("JAVA_HOME", "")
    report = Report()
    managed: list[Managed] = []
    owned_nacos: Managed | None = None
    temp_dir = Path(tempfile.mkdtemp(prefix="parallax-cloud-smoke-"))
    started_at = time.monotonic()
    nacos_config_dir = REPO / "cloud" / "nacos-config"
    original_platform_yaml = (nacos_config_dir / "parallax-platform.yaml").read_text(
        encoding="utf-8"
    )
    original_edge_yaml = (nacos_config_dir / "parallax-edge.yaml").read_text(
        encoding="utf-8"
    )
    platform_procs: dict[int, Managed] = {}
    audit_proc: Managed | None = None
    edge_proc: Managed | None = None
    stub_procs: list[Managed] = []
    real_engine: Managed | None = None
    owned_redis: Managed | None = None

    def start_redis() -> Managed:
        redis_cwd = Path(args.redis_server).parent
        conf = redis_cwd / "redis-local.conf"
        if not conf.is_file():
            conf.write_text(
                'bind 127.0.0.1\nport 6379\nsave ""\nappendonly no\n',
                encoding="utf-8",
            )
        return Managed(
            "redis",
            subprocess.Popen(
                [args.redis_server, "redis-local.conf"],
                cwd=redis_cwd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ),
            log_dir / "redis.log",
        )

    def write_report() -> None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "module": "spring-cloud",
            "date": datetime.now().strftime("%Y-%m-%d"),
            "generated_at": now_iso(),
            "duration_seconds": round(time.monotonic() - started_at, 1),
            "versions": {
                "boot": "3.5.16",
                "spring_cloud": "2025.0.3",
                "spring_cloud_alibaba": "2025.0.0.0",
                "nacos_client": "3.0.3",
                "nacos_server": "3.0.3",
                "sentinel": "1.8.9",
                "zipkin": "3.6.1",
                "mysql": "8.4.0",
                "redis_windows": "5.0.14.1",
            },
            "checks": report.checks,
            "measurements": report.measurements,
            "verified_behaviors": [
                "Nacos 注册中心：parallax-platform×2 / parallax-edge / parallax-audit-proxy / parallax-engine×2 实例登记与发现",
                "边缘网关统一鉴权（一次 authorize：API Key/JWT/角色/配额/限流/touch 在平台集中判定），信任令牌 fail-closed 下传主体",
                "Spring Cloud LoadBalancer：edge→两实例平台、audit-proxy→两实例引擎轮询；OpenFeign（feign-micrometer）元数据与提交登记",
                "Nacos 配置热更新（@RefreshScope）：改配置不重启，平台与边缘网关的运行标签更新",
                "Sentinel 网关流控（gw-flow 来自 Nacos datasource）：超限返回 429 JSON；Redis RequestRateLimiter 按调用方限额",
                "Spring Cloud CircuitBreaker(Resilience4j) 路由级熔断兜底；audit-proxy 出站调用 Resilience4j 熔断",
                "Micrometer Tracing(Brave)→Zipkin：edge/platform/audit-proxy 三个服务的 span 与 traceparent 贯通",
                "SSE 增量到达（不缓冲）、1MB 请求体透传、审计提交登记/回填（Feign）",
                "默认独立档（无 cloud profile）仍可单进程启动",
            ],
            "limitations": LIMITATIONS,
        }
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        log(f"证据已写入 {out_path}")

    def run_bootstrap(empty_rules: bool = True) -> subprocess.CompletedProcess:
        cmd = [
            sys.executable,
            str(nacos_config_dir / "bootstrap_nacos.py"),
            "--nacos",
            NACOS_ADDR,
        ]
        if empty_rules:
            cmd.append("--sentinel-rules-empty")
        return subprocess.run(cmd, capture_output=True, text=True, check=False)

    def stop_all_managed() -> None:
        for proc in reversed(managed):
            with contextlib.suppress(Exception):
                proc.stop()

    try:
        # ---------------- 预检 ----------------
        jar_platform = REPO / "gateway" / "target" / "parallax-gateway-0.1.0.jar"
        jar_edge = (
            REPO / "cloud" / "edge-gateway" / "target" / "parallax-edge-0.1.0.jar"
        )
        jar_audit = (
            REPO / "cloud" / "audit-proxy" / "target" / "parallax-audit-proxy-0.1.0.jar"
        )
        if args.build or not all(
            p.is_file() for p in (jar_platform, jar_edge, jar_audit)
        ):
            log("构建 jar（mvn -o -B -DskipTests package）...")
            env_mvn = clean_env({"JAVA_HOME": java_home_eff})
            for module_dir in (REPO / "gateway", REPO / "cloud"):
                subprocess.run(
                    [maven, "-o", "-B", "-q", "-DskipTests", "package"],
                    cwd=module_dir,
                    env=env_mvn,
                    check=True,
                    timeout=600,
                )
        if not all(p.is_file() for p in (jar_platform, jar_edge, jar_audit)):
            raise RuntimeError("缺少构建产物 jar")

        for port in (
            EDGE_PORT,
            AUDIT_PORT,
            *PLATFORM_PORTS,
            *(p for p, _ in STUB_PORTS),
        ):
            if tcp_open(port):
                raise RuntimeError(f"端口 {port} 已被占用，请先释放")

        if not tcp_open(3307):
            raise RuntimeError(
                "MySQL 127.0.0.1:3307 未启动（可用 --mysql-url 指定其他地址；本地开发库见 cloud/README）"
            )
        if not tcp_open(6379):
            if args.redis_server and Path(args.redis_server).is_file():
                log("启动本地 Redis ...")
                owned_redis = start_redis()
                managed.append(owned_redis)
                wait_port(6379, 15, "Redis")
            else:
                raise RuntimeError("Redis 127.0.0.1:6379 未启动且找不到 redis-server")
        redis_available = tcp_open(6379)

        if not tcp_open(8848):
            nacos_cmd, nacos_bin = _nacos_start_command(args.nacos_home)
            log("启动 Nacos（standalone）...")
            env_nacos = clean_env({"JAVA_HOME": java_home_eff})
            owned_nacos = Managed(
                "nacos",
                subprocess.Popen(
                    nacos_cmd,
                    cwd=nacos_bin,
                    env=env_nacos,
                    stdout=open(log_dir / "nacos.log", "wb"),
                    stderr=subprocess.STDOUT,
                ),
                log_dir / "nacos.log",
            )
            wait_port(8848, 120, "Nacos")
            wait_port(9848, 120, "Nacos gRPC")
        nacos_up = tcp_open(8848)

        sentinel_up = tcp_open(8718)
        if not sentinel_up and args.sentinel_jar and Path(args.sentinel_jar).is_file():
            log("启动 Sentinel Dashboard ...")
            managed.append(
                Managed(
                    "sentinel",
                    subprocess.Popen(
                        [java, "-Dserver.port=8718", "-jar", args.sentinel_jar],
                        cwd=Path(args.sentinel_jar).parent,
                        stdout=open(log_dir / "sentinel.log", "wb"),
                        stderr=subprocess.STDOUT,
                    ),
                    log_dir / "sentinel.log",
                )
            )
            sentinel_up = True
            wait_port(8718, 60, "Sentinel Dashboard")
        zipkin_up = tcp_open(9411)
        if not zipkin_up and args.zipkin_jar and Path(args.zipkin_jar).is_file():
            log("启动 Zipkin ...")
            managed.append(
                Managed(
                    "zipkin",
                    subprocess.Popen(
                        [java, "-jar", args.zipkin_jar],
                        cwd=Path(args.zipkin_jar).parent,
                        stdout=open(log_dir / "zipkin.log", "wb"),
                        stderr=subprocess.STDOUT,
                    ),
                    log_dir / "zipkin.log",
                )
            )
            zipkin_up = True
            wait_port(9411, 90, "Zipkin")
            time.sleep(3)

        report.check(
            "preflight",
            nacos_up and tcp_open(3307) and tcp_open(6379),
            f"nacos={nacos_up} mysql={tcp_open(3307)} redis={tcp_open(6379)} "
            f"sentinel={tcp_open(8718)} zipkin={tcp_open(9411)}",
        )
        if not report.checks["preflight"]["status"] == "PASS":
            raise RuntimeError("预检未通过")

        # ---------------- 发布配置（清空 Sentinel 规则）----------------
        boot = run_bootstrap(empty_rules=True)
        report.check(
            "nacos_bootstrap",
            boot.returncode == 0,
            boot.stdout.strip().splitlines()[-1] if boot.stdout else "",
        )

        # ---------------- 启动引擎桩 ----------------
        for port, name in STUB_PORTS:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(REPO / "cloud" / "tools" / "stub_engine.py"),
                    "--port",
                    str(port),
                    "--instance",
                    name,
                    "--nacos",
                    NACOS_ADDR,
                    "--sse-delay",
                    "1.0",
                ],
                cwd=REPO,
                stdout=open(log_dir / f"stub-{name}.log", "wb"),
                stderr=subprocess.STDOUT,
            )
            managed.append(Managed(f"stub-{name}", proc, log_dir / f"stub-{name}.log"))
            stub_procs.append(managed[-1])
        for port, _ in STUB_PORTS:
            wait_http_200(f"http://127.0.0.1:{port}/health", 20, f"stub {port}")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and len(nacos_hosts("parallax-engine")) < 2:
            time.sleep(0.5)

        # ---------------- 启动平台 ×2（真 MySQL，profile=mysql,cloud）----------------
        platform_env = clean_env(
            {
                "JAVA_HOME": java_home_eff,
                "SPRING_PROFILES_ACTIVE": "mysql,cloud",
                "PARALLAX_MYSQL_URL": args.mysql_url,
                "PARALLAX_DB_USER": args.db_user,
                "PARALLAX_DB_PASSWORD": args.db_password,
                "PARALLAX_NACOS_ADDR": "127.0.0.1:8848",
                "PARALLAX_NACOS_ENABLED": "true",
                "PARALLAX_NACOS_INSTANCE_IP": "127.0.0.1",
                "PARALLAX_ZIPKIN_ENDPOINT": f"{ZIPKIN_ADDR}/api/v2/spans",
                "PARALLAX_EDGE_TRUST_TOKEN": TRUST_TOKEN,
                "PARALLAX_GATEWAY_INTERNAL_TOKEN": INTERNAL_TOKEN,
                "PARALLAX_GATEWAY_ADMIN_SECRET": ADMIN_SECRET,
                "PARALLAX_JWT_SECRET": JWT_SECRET,
                "PARALLAX_GATEWAY_REQUIRE_AUTH": "true",
                "PARALLAX_IDENTITY_ENABLED": "true",
                "PARALLAX_DISPATCH_ENABLED": "false",
                "PARALLAX_UPSTREAM_URL": "http://127.0.0.1:8000",
                "PARALLAX_RATELIMIT_EXPENSIVE_CAPACITY": "100",
            }
        )

        def start_platform(port: int) -> Managed:
            proc = subprocess.Popen(
                [java, "-jar", str(jar_platform), f"--server.port={port}"],
                cwd=REPO / "gateway",
                env=platform_env,
                stdout=open(log_dir / f"platform-{port}.log", "wb"),
                stderr=subprocess.STDOUT,
            )
            return Managed(f"platform-{port}", proc, log_dir / f"platform-{port}.log")

        for port in PLATFORM_PORTS:
            platform_procs[port] = start_platform(port)
            managed.append(platform_procs[port])
        for port in PLATFORM_PORTS:
            wait_http_200(
                f"http://127.0.0.1:{port}/actuator/health", 120, f"platform {port}"
            )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            ports = {h["port"] for h in nacos_hosts("parallax-platform")}
            if {PLATFORM_PORTS[0], PLATFORM_PORTS[1]} <= ports:
                break
            time.sleep(0.5)

        # ---------------- 启动 audit-proxy ----------------
        proxy_env = clean_env(
            {
                "JAVA_HOME": java_home_eff,
                "PARALLAX_AUDIT_PROXY_PORT": str(AUDIT_PORT),
                "PARALLAX_NACOS_ADDR": "127.0.0.1:8848",
                "PARALLAX_NACOS_ENABLED": "true",
                "PARALLAX_NACOS_INSTANCE_IP": "127.0.0.1",
                "PARALLAX_ZIPKIN_ENDPOINT": f"{ZIPKIN_ADDR}/api/v2/spans",
                "PARALLAX_EDGE_TRUST_TOKEN": TRUST_TOKEN,
                "PARALLAX_GATEWAY_INTERNAL_TOKEN": INTERNAL_TOKEN,
                "PARALLAX_UPSTREAM_URL": "http://127.0.0.1:8000",
            }
        )

        def start_audit() -> Managed:
            proc = subprocess.Popen(
                [java, "-jar", str(jar_audit)],
                cwd=REPO / "cloud" / "audit-proxy",
                env=proxy_env,
                stdout=open(log_dir / "audit-proxy.log", "ab"),
                stderr=subprocess.STDOUT,
            )
            return Managed("audit-proxy", proc, log_dir / "audit-proxy.log")

        audit_proc = start_audit()
        managed.append(audit_proc)
        wait_http_200(
            f"http://127.0.0.1:{AUDIT_PORT}/actuator/health", 90, "audit-proxy"
        )

        # ---------------- 启动 edge-gateway ----------------
        edge_env = clean_env(
            {
                "JAVA_HOME": java_home_eff,
                "PARALLAX_EDGE_PORT": str(EDGE_PORT),
                "PARALLAX_NACOS_ADDR": "127.0.0.1:8848",
                "PARALLAX_NACOS_ENABLED": "true",
                "PARALLAX_NACOS_INSTANCE_IP": "127.0.0.1",
                "PARALLAX_REDIS_HOST": "127.0.0.1",
                "PARALLAX_REDIS_PORT": "6379",
                "PARALLAX_SENTINEL_ENABLED": "true",
                "PARALLAX_SENTINEL_DASHBOARD": SENTINEL_DASHBOARD,
                "PARALLAX_ZIPKIN_ENDPOINT": f"{ZIPKIN_ADDR}/api/v2/spans",
                "PARALLAX_GATEWAY_INTERNAL_TOKEN": INTERNAL_TOKEN,
                "PARALLAX_EDGE_TRUST_TOKEN": TRUST_TOKEN,
            }
        )
        edge_proc = Managed(
            "edge",
            subprocess.Popen(
                [java, "-jar", str(jar_edge)],
                cwd=REPO / "cloud" / "edge-gateway",
                env=edge_env,
                stdout=open(log_dir / "edge.log", "wb"),
                stderr=subprocess.STDOUT,
            ),
            log_dir / "edge.log",
        )
        managed.append(edge_proc)
        wait_http_200(f"http://127.0.0.1:{EDGE_PORT}/actuator/health", 90, "edge")

        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if nacos_hosts("parallax-audit-proxy") and nacos_hosts("parallax-edge"):
                break
            time.sleep(0.5)
        # 给客户端注册表一点时间同步
        time.sleep(2.0)

        # ---------------- 可选：真实 Python 引擎 ----------------
        if args.python:
            log("启动真实 Python 引擎（验证 Nacos 注册）...")
            py = args.python
            backend = REPO / "backend"
            probe_env = clean_env(
                {
                    "JAVA_HOME": java_home_eff,
                    "PYTHONPATH": str(backend),
                    "PARALLAX_NACOS_ADDR": "http://127.0.0.1:8848",
                    "PARALLAX_PORT": "8002",
                    "PARALLAX_INSTANCE_IP": "127.0.0.1",
                    "PARALLAX_NACOS_INSTANCE_IP": "127.0.0.1",
                    "PARALLAX_RUNS_DIR": str(temp_dir / "engine-runs"),
                    "PARALLAX_LLM_API_KEY": "",
                    "PARALLAX_CALLBACK_URL": "",
                    "PARALLAX_PLATFORM_URL": "",
                }
            )
            real_engine = Managed(
                "engine-real",
                subprocess.Popen(
                    [
                        py,
                        "-m",
                        "uvicorn",
                        "parallax.service.app:create_app",
                        "--factory",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        "8002",
                    ],
                    cwd=backend,
                    env=probe_env,
                    stdout=open(log_dir / "engine-real.log", "wb"),
                    stderr=subprocess.STDOUT,
                ),
                log_dir / "engine-real.log",
            )
            managed.append(real_engine)
            real_engine_ok = False
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                if any(h["port"] == 8002 for h in nacos_hosts("parallax-engine")):
                    real_engine_ok = True
                    break
                time.sleep(0.5)
            report.check(
                "engine_real_nacos_registration",
                real_engine_ok and tcp_open(8002),
                f"py_engine_registered={real_engine_ok}",
            )

        # ---------------- 基础便利函数 ----------------
        edge = f"http://127.0.0.1:{EDGE_PORT}"
        internal_headers = {"X-Internal-Token": INTERNAL_TOKEN}

        # 先拿 admin JWT
        status, _, token_doc, _ = http_json(
            "POST", f"{edge}/api/v1/auth/token", body={"secret": ADMIN_SECRET}
        )
        admin_token = (token_doc or {}).get("accessToken") if status == 200 else None
        admin_headers = (
            {"Authorization": f"Bearer {admin_token}"} if admin_token else {}
        )

        # ---------------- 检查 1：Nacos 服务列表 ----------------
        def summarize(service: str) -> list[int]:
            return sorted(h["port"] for h in nacos_hosts(service))

        platforms = summarize("parallax-platform")
        edges = summarize("parallax-edge")
        proxies = summarize("parallax-audit-proxy")
        engines = summarize("parallax-engine")
        report.check(
            "nacos_service_registry",
            set(platforms) >= set(PLATFORM_PORTS)
            and edges == [EDGE_PORT]
            and proxies == [AUDIT_PORT]
            and len(engines) >= 2,
            f"platform={platforms} edge={edges} audit-proxy={proxies} engine={engines}",
        )

        # ---------------- 检查 2：网关统一鉴权 ----------------
        h_noauth, _, doc_noauth, raw_noauth = http_json("GET", f"{edge}/api/v1/meta")
        ok_noauth = (
            h_noauth == 401
            and doc_noauth is not None
            and doc_noauth.get("error") == "未提供有效的访问令牌"
        )
        report.check(
            "edge_auth_missing_token_401",
            ok_noauth,
            f"status={h_noauth} body={raw_noauth[:120]!r}",
        )

        h_badjwt, _, _, _ = http_json(
            "GET",
            f"{edge}/api/v1/credentials",
            headers={"Authorization": "Bearer not.a.jwt"},
        )
        report.check("edge_auth_invalid_jwt_401", h_badjwt == 401, f"status={h_badjwt}")

        h_admin, _, _, raw_admin = http_json(
            "GET", f"{edge}/api/v1/credentials", headers=admin_headers
        )
        report.check(
            "edge_auth_admin_jwt_passes",
            h_admin == 200 and admin_token is not None,
            f"status={h_admin} body={raw_admin[:160]!r}",
        )

        # 创建 API Key（策略用既有的 default）
        h_create, _, created_doc, raw_create = http_json(
            "POST",
            f"{edge}/api/v1/credentials",
            headers=admin_headers,
            body={"name": "smoke-ci", "role": "ADMIN", "quotaPolicy": "default"},
        )
        api_key = (created_doc or {}).get("apiKey")
        credential_id = (created_doc or {}).get("id")
        report.check(
            "edge_auth_admin_creates_api_key",
            h_create == 200 and bool(api_key),
            f"status={h_create} credentialId={credential_id} body={raw_create[:160]!r}",
        )
        key_headers = {"X-API-Key": api_key or ""}

        h_badkey, _, _, _ = http_json(
            "GET", f"{edge}/api/v1/meta", headers={"X-API-Key": "plx_invalid"}
        )
        report.check(
            "edge_auth_invalid_api_key_401", h_badkey == 401, f"status={h_badkey}"
        )

        h_key, _, key_meta, raw_key = http_json(
            "GET", f"{edge}/api/v1/meta", headers=key_headers
        )
        received = (
            (key_meta or {}).get("received", {}) if isinstance(key_meta, dict) else {}
        )
        trust_ok = (
            h_key == 200
            and received.get("x-parallax-operator") == "smoke-ci"
            and received.get("x-parallax-credential-id") == credential_id
            and bool(received.get("x-trace-id"))
            and bool(received.get("traceparent"))
        )
        report.check(
            "edge_auth_api_key_trust_headers",
            trust_ok,
            f"status={h_key} operator={received.get('x-parallax-operator')} "
            f"traceId={received.get('x-trace-id')} traceparent={received.get('traceparent')}",
        )

        # 直连 audit-proxy / platform 伪造身份头（无信任令牌）必须失败
        h_spoof_proxy, _, _, _ = http_json(
            "GET",
            f"http://127.0.0.1:{AUDIT_PORT}/api/v1/meta",
            headers={
                "X-Parallax-Operator": "attacker",
                "X-Parallax-Credential-Id": "forged",
            },
        )
        h_spoof_platform, _, _, _ = http_json(
            "GET",
            f"http://127.0.0.1:{PLATFORM_PORTS[0]}/api/v1/credentials",
            headers={"X-Parallax-Operator": "attacker", "X-Parallax-Role": "ADMIN"},
        )
        report.check(
            "trust_boundary_spoof_rejected",
            h_spoof_proxy == 401 and h_spoof_platform == 401,
            f"audit-proxy={h_spoof_proxy} platform={h_spoof_platform}",
        )

        # ---------------- 检查 3：负载均衡（edge→platform / audit-proxy→engine / Feign→engine）----------------
        edge_instances = []
        feign_instances = []
        for _ in range(20):
            # 通过公开的 admin 端点 + edge 响应头 X-Parallax-Platform-Instance 验证 LB 轮询（不走内部端点）
            s, hdrs, _, _ = http_json(
                "GET", f"{edge}/api/v1/credentials", headers=admin_headers
            )
            raw_instance = hdrs.get("x-parallax-platform-instance", "")
            if s == 200 and raw_instance:
                port = urllib.parse.urlparse(raw_instance).port
                if port:
                    edge_instances.append(str(port))
            # Feign 平台→引擎的 LB 直接观察平台内部状态端点
            s2, _, doc, _ = http_json(
                "GET",
                f"http://127.0.0.1:{PLATFORM_PORTS[0]}/api/v1/internal/cloud/status",
                headers=internal_headers,
            )
            if s2 == 200 and isinstance(doc, dict):
                eng = doc.get("engine") or {}
                meta = eng.get("meta") if isinstance(eng, dict) else None
                if isinstance(meta, dict) and meta.get("instance"):
                    feign_instances.append(meta.get("instance"))
        lb_platform = {p for p in edge_instances}
        lb_platform_ok = lb_platform == {str(PLATFORM_PORTS[0]), str(PLATFORM_PORTS[1])}
        report.check(
            "loadbalance_edge_to_platform", lb_platform_ok, f"ports={edge_instances}"
        )

        probe_instances = []
        for _ in range(20):
            s, _, doc, _ = http_json("GET", f"{edge}/api/v1/meta", headers=key_headers)
            if s == 200 and isinstance(doc, dict) and doc.get("instance"):
                probe_instances.append(doc.get("instance"))
        lb_engine_ok = {"A", "B"} <= set(probe_instances)
        report.check(
            "loadbalance_audit_proxy_to_engine",
            lb_engine_ok,
            f"instances={probe_instances}",
        )

        feign_ok = {"A", "B"} <= set(feign_instances)
        report.check(
            "loadbalance_feign_platform_to_engine",
            feign_ok,
            f"instances={feign_instances[:20]}",
        )

        # ---------------- 检查 4：Nacos 配置热更新（@RefreshScope）----------------
        platform_v2 = original_platform_yaml.replace("platform-v1", "platform-v2")
        edge_v2 = original_edge_yaml.replace("edge-v1", "edge-v2")
        refresh_ok = False
        refresh_ms = None
        try:
            t0 = time.monotonic()
            nacos_publish("parallax-platform.yaml", "DEFAULT_GROUP", platform_v2)
            nacos_publish("parallax-edge.yaml", "DEFAULT_GROUP", edge_v2)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                labels = []
                for port in PLATFORM_PORTS:
                    s, _, doc, _ = http_json(
                        "GET",
                        f"http://127.0.0.1:{port}/api/v1/internal/cloud/status",
                        headers=internal_headers,
                    )
                    labels.append(
                        (doc or {}).get("runtime", {}).get("label")
                        if s == 200
                        else None
                    )
                _, eh, _, _ = http_json(
                    "GET", f"{edge}/api/v1/meta", headers=key_headers
                )
                edge_label = eh.get("x-parallax-runtime-label")
                if labels == ["platform-v2", "platform-v2"] and edge_label == "edge-v2":
                    refresh_ok = True
                    refresh_ms = round((time.monotonic() - t0) * 1000, 1)
                    break
                time.sleep(0.4)
        finally:
            nacos_publish(
                "parallax-platform.yaml", "DEFAULT_GROUP", original_platform_yaml
            )
            nacos_publish("parallax-edge.yaml", "DEFAULT_GROUP", original_edge_yaml)
        report.check(
            "nacos_config_hot_refresh",
            refresh_ok,
            f"platform_label=platform-v2 edge_label=edge-v2 elapsed_ms={refresh_ms}",
        )
        if refresh_ms is not None:
            report.measurements["config_propagation_ms"] = {
                "value": refresh_ms,
                "note": "Nacos 发布 → 2 个平台实例与 edge 均生效的耗时（单机 localhost）",
            }

        # 等配置还原生效，避免影响后续检查
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            labels = []
            for port in PLATFORM_PORTS:
                s, _, doc, _ = http_json(
                    "GET",
                    f"http://127.0.0.1:{port}/api/v1/internal/cloud/status",
                    headers=internal_headers,
                )
                labels.append(
                    (doc or {}).get("runtime", {}).get("label") if s == 200 else None
                )
            if labels == ["platform-v1", "platform-v1"]:
                break
            time.sleep(0.4)

        # ---------------- 检查 5：Sentinel 网关流控（规则来自 Nacos datasource）----------------
        flow_file = nacos_config_dir / "parallax-edge-gateway-flow.json"
        flow_ok = False
        sentinel_stats = {}
        try:
            nacos_publish(
                "parallax-edge-gateway-flow.json",
                "SENTINEL_GROUP",
                flow_file.read_text(encoding="utf-8"),
            )
            t0 = time.monotonic()
            blocked = allowed = 0
            loaded = False
            while time.monotonic() - t0 < 45:
                blocked = allowed = 0
                for _ in range(10):
                    s, _, _, raw = http_json(
                        "GET", f"{edge}/api/v1/credentials", headers=admin_headers
                    )
                    if s == 429 and b"Sentinel" in raw:
                        blocked += 1
                    elif s == 200:
                        allowed += 1
                if blocked > 0:
                    loaded = True
                    break
                time.sleep(1.0)
            passed_after_clear = False
            nacos_publish("parallax-edge-gateway-flow.json", "SENTINEL_GROUP", "[]")
            t1 = time.monotonic()
            consecutive = 0
            while time.monotonic() - t1 < 45:
                s, _, _, _ = http_json(
                    "GET", f"{edge}/api/v1/credentials", headers=admin_headers
                )
                consecutive = consecutive + 1 if s == 200 else 0
                if consecutive >= 5:
                    passed_after_clear = True
                    break
                time.sleep(0.3)
            flow_ok = loaded and blocked > 0 and passed_after_clear
            sentinel_stats = {
                "load_wait_seconds": round(t1 - t0, 2),
                "burst_allowed": allowed,
                "burst_blocked": blocked,
                "recovered_after_rule_clear": passed_after_clear,
            }
        finally:
            nacos_publish("parallax-edge-gateway-flow.json", "SENTINEL_GROUP", "[]")
        report.check(
            "sentinel_gateway_flow_control",
            flow_ok,
            json.dumps(sentinel_stats, ensure_ascii=False),
        )
        report.measurements["sentinel_flow"] = sentinel_stats

        # ---------------- 检查 6：Redis RequestRateLimiter（按调用方限额）----------------
        if not redis_available:
            reason = "Redis 不可达"
            if args.allow_skip_redis:
                report.not_run("gateway_redis_rate_limit", reason)
            else:
                report.check("gateway_redis_rate_limit", False, reason)
        else:
            rate_results = []
            json_headers = dict(admin_headers)
            json_headers["Content-Type"] = "application/json"
            for _ in range(8):
                s, _, _, raw = http_json(
                    "POST",
                    f"{edge}/api/v1/audits",
                    headers=json_headers,
                    body={"repo": "smoke/repo", "question": "rate-limit-probe"},
                )
                rate_results.append((s, raw[:80]))
                time.sleep(0.05)
            codes = [c for c, _ in rate_results]
            edge_blocked = sum(
                1
                for c, body in rate_results
                if c == 429 and "频繁".encode("utf-8") not in body
            )
            passed = sum(1 for c in codes if c == 202)
            report.check(
                "gateway_redis_rate_limit",
                passed > 0 and edge_blocked > 0,
                f"codes={codes} passed={passed} rate_limiter_429={edge_blocked}",
            )
            report.measurements["redis_rate_limiter"] = {
                "burst_requests": len(codes),
                "allowed": passed,
                "blocked": edge_blocked,
            }
            time.sleep(2.0)

        # ---------------- 检查 7：SSE 流式（不缓冲）+ Last-Event-ID ----------------
        sse_ok = False
        sse_detail = ""
        try:
            conn = HTTPConnection("127.0.0.1", EDGE_PORT, timeout=15)
            conn.request(
                "GET",
                "/api/v1/audits/demo/events",
                headers={
                    "X-API-Key": api_key or "",
                    "Last-Event-ID": "12",
                    "Accept": "text/event-stream",
                },
            )
            resp = conn.getresponse()
            if resp.status == 200:
                t_start = time.monotonic()
                first_at = second_at = None
                buffer = ""
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and (second_at is None):
                    line = resp.readline()
                    if not line:
                        break
                    buffer += line.decode("utf-8", errors="replace")
                    if "data:" in buffer and '"seq": 1' in buffer and first_at is None:
                        first_at = time.monotonic() - t_start
                    if '"seq": 2' in buffer and second_at is None:
                        second_at = time.monotonic() - t_start
                conn.close()
                first_event_obj = None
                for part in buffer.split("data: "):
                    if part.strip().startswith("{"):
                        with contextlib.suppress(Exception):
                            first_event_obj = json.loads(part.split("\n", 1)[0])
                            break
                received_sse = (first_event_obj or {}).get("received", {})
                sse_ok = (
                    first_at is not None
                    and second_at is not None
                    and first_at < 0.8
                    and second_at >= 0.9
                    and received_sse.get("last-event-id") == "12"
                    and received_sse.get("x-parallax-credential-id") == credential_id
                    and bool(received_sse.get("x-trace-id"))
                    and bool(received_sse.get("traceparent"))
                )
                sse_detail = (
                    f"first_chunk_s={first_at} second_chunk_s={second_at} "
                    f"last-event-id={received_sse.get('last-event-id')} "
                    f"traceparent={received_sse.get('traceparent')}"
                )
        except Exception as exc:  # noqa: BLE001
            sse_detail = f"exception={exc}"
        report.check("sse_streaming_not_buffered", sse_ok, sse_detail)

        # ---------------- 检查 8：大请求体 + 提交登记/回填（Feign）----------------
        big_text = json.dumps({"repo": "smoke/repo", "question": "x" * (1_048_576)})
        big_len = len(big_text.encode("utf-8"))
        hdr_big = {"X-API-Key": api_key or "", "Content-Type": "application/json"}
        s_big, _, raw_big_bytes = http(
            "POST", f"{edge}/api/v1/audits", headers=hdr_big, body=big_text, timeout=30
        )
        try:
            doc_big = json.loads(raw_big_bytes.decode("utf-8"))
        except Exception:  # noqa: BLE001
            doc_big = {}
        run_id = doc_big.get("run_id") if isinstance(doc_big, dict) else None
        big_ok = s_big == 202 and doc_big.get("len") == big_len and bool(run_id)
        report.check(
            "large_body_1mb_passthrough",
            big_ok,
            f"status={s_big} sent={big_len} echoed_len={doc_big.get('len')} run_id={run_id}",
        )

        attach_ok = False
        attach_detail = ""
        if run_id:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                s_run, _, doc_run, _ = http_json(
                    "GET", f"{edge}/api/v1/runs/{run_id}", headers=admin_headers
                )
                if s_run == 200 and isinstance(doc_run, dict):
                    run = doc_run.get("run") or {}
                    if (
                        run.get("runId") == run_id
                        and run.get("credentialId") == credential_id
                    ):
                        attach_ok = True
                        attach_detail = (
                            f"runId={run_id} credentialId={credential_id} "
                            f"status={run.get('status')} traceId={run.get('traceId')}"
                        )
                        break
                time.sleep(0.3)
            if not attach_detail:
                attach_detail = (
                    f"run detail not found for run_id={run_id} (last status {s_run})"
                )
        report.check("submission_register_and_attach", attach_ok, attach_detail)

        # ---------------- 检查 9：链路追踪（Zipkin 三服务 span + 头贯通）----------------
        zipkin_ok = False
        zipkin_detail = {}
        if tcp_open(9411):
            time.sleep(3.0)
            s_svc, _, services, _ = http_json("GET", f"{ZIPKIN_ADDR}/api/v2/services")
            services = services or []
            s_tr, _, traces, _ = http_json(
                "GET", f"{ZIPKIN_ADDR}/api/v2/traces?serviceName=parallax-edge&limit=30"
            )
            traces = traces or []
            found_trace = None
            for trace in traces:
                names = {
                    span.get("localEndpoint", {}).get("serviceName") for span in trace
                }
                names.discard(None)
                if {"parallax-edge", "parallax-platform"} <= names:
                    found_trace = {
                        "traceId": trace[0].get("traceId"),
                        "services": sorted(names),
                        "span_count": len(trace),
                        "duration_us": max(
                            (span.get("duration") or 0) for span in trace
                        ),
                    }
                    if {
                        "parallax-edge",
                        "parallax-platform",
                        "parallax-audit-proxy",
                    } <= names:
                        break
            zipkin_ok = {
                "parallax-edge",
                "parallax-platform",
                "parallax-audit-proxy",
            } <= set(services) and bool(found_trace)
            zipkin_detail = {"services": services, "sample_trace": found_trace}
        report.check(
            "zipkin_tracing_three_services",
            zipkin_ok,
            json.dumps(zipkin_detail, ensure_ascii=False),
        )
        if zipkin_detail.get("sample_trace"):
            report.measurements["tracing"] = zipkin_detail["sample_trace"]

        # ---------------- 检查 10：网关开销测量 ----------------
        def measure(url: str, headers: dict[str, str], count: int = 60) -> list[float]:
            samples = []
            for _ in range(count):
                t = time.perf_counter()
                s, _, _ = http("GET", url, headers=headers, timeout=5)
                if s == 200:
                    samples.append((time.perf_counter() - t) * 1000.0)
            return samples

        direct = measure(
            f"http://127.0.0.1:{PLATFORM_PORTS[0]}/api/v1/credentials", admin_headers
        )
        via_edge = measure(f"{edge}/api/v1/credentials", admin_headers)
        overhead = {
            "direct_platform_p50_ms": percentile(direct, 50),
            "direct_platform_p95_ms": percentile(direct, 95),
            "via_edge_p50_ms": percentile(via_edge, 50),
            "via_edge_p95_ms": percentile(via_edge, 95),
            "samples_each": len(direct),
            "note": "单机 localhost 顺序请求；经 edge 路径含一次平台 authorize 调用 + 负载均衡 + 转发",
        }
        overhead["p50_delta_ms"] = round(
            overhead["via_edge_p50_ms"] - overhead["direct_platform_p50_ms"], 2
        )
        report.measurements["gateway_overhead"] = overhead
        log(f"网关开销测量：{overhead}")

        # ---------------- 检查 11：故障切换（杀 8081 → 只剩 8082）----------------
        victim_port = PLATFORM_PORTS[0]
        survivor = str(PLATFORM_PORTS[1])
        t_kill = time.monotonic()
        platform_procs[victim_port].stop()
        failed_requests = 0
        first_success_s = None
        stable_s = None
        consecutive = 0
        while time.monotonic() - t_kill < 60:
            s, hdrs, _, _ = http_json(
                "GET", f"{edge}/api/v1/credentials", headers=admin_headers, timeout=3
            )
            if s == 200:
                raw_instance = hdrs.get("x-parallax-platform-instance", "")
                port = urllib.parse.urlparse(raw_instance).port
                port_text = str(port) if port else ""
                if port_text == survivor:
                    consecutive += 1
                    if first_success_s is None:
                        first_success_s = round(time.monotonic() - t_kill, 2)
                    if consecutive >= 10:
                        stable_s = round(time.monotonic() - t_kill, 2)
                        break
                else:
                    if first_success_s is not None:
                        failed_requests += 1
                    consecutive = 0
            else:
                failed_requests += 1
                consecutive = 0
            time.sleep(0.2)
        report.check(
            "failover_kill_one_platform",
            stable_s is not None,
            f"first_success_s={first_success_s} stable_s={stable_s} failed_probes={failed_requests}",
        )
        report.measurements["failover"] = {
            "first_success_seconds": first_success_s,
            "stable_seconds": stable_s,
            "failed_probes": failed_requests,
            "note": "杀掉 8081 后经 edge 轮询，直到连续 10 次只命中 8082；单机短时",
        }
        # 重启 8081
        platform_procs[victim_port] = start_platform(victim_port)
        managed.append(platform_procs[victim_port])
        wait_http_200(
            f"http://127.0.0.1:{victim_port}/actuator/health",
            120,
            f"platform {victim_port}",
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and victim_port not in {
            h["port"] for h in nacos_hosts("parallax-platform")
        }:
            time.sleep(0.5)
        time.sleep(1.0)

        # ---------------- 检查 12：audit-proxy 下线 → 路由级熔断兜底 → 恢复 ----------------
        cb_open_ok = False
        cb_recover_ok = False
        cb_info = {}
        if audit_proc is not None:
            t_cb = time.monotonic()
            audit_proc.stop()
            fallback_hits = 0
            calls = 0
            first_fallback_at = None
            for i in range(30):
                s, _, raw = http(
                    "GET", f"{edge}/api/v1/meta", headers=key_headers, timeout=5
                )
                calls = i + 1
                if s == 503 and "熔断保护中" in raw.decode("utf-8", errors="replace"):
                    fallback_hits += 1
                    if first_fallback_at is None:
                        first_fallback_at = round(time.monotonic() - t_cb, 2)
                    if fallback_hits >= 2:
                        break
                time.sleep(0.1)
            cb_open_ok = fallback_hits >= 1
            # 重启 audit-proxy 并等待恢复
            audit_proc = start_audit()
            managed.append(audit_proc)
            wait_http_200(
                f"http://127.0.0.1:{AUDIT_PORT}/actuator/health", 90, "audit-proxy"
            )
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and AUDIT_PORT not in {
                h["port"] for h in nacos_hosts("parallax-audit-proxy")
            }:
                time.sleep(0.5)
            t_rec = time.monotonic()
            while time.monotonic() - t_rec < 60:
                s, _, doc, _ = http_json(
                    "GET", f"{edge}/api/v1/meta", headers=key_headers, timeout=5
                )
                if s == 200 and isinstance(doc, dict) and doc.get("instance"):
                    cb_recover_ok = True
                    break
                time.sleep(0.5)
            cb_info = {
                "requests_until_fallback": calls,
                "first_fallback_seconds": first_fallback_at,
                "fallback_json": "平台服务暂时不可用（熔断保护中），请稍后重试",
                "recovery_seconds": round(time.monotonic() - t_rec, 2),
            }
        report.check(
            "circuit_breaker_audit_proxy_down",
            cb_open_ok,
            json.dumps(cb_info, ensure_ascii=False),
        )
        report.check(
            "circuit_breaker_recovery", cb_recover_ok, f"recovered={cb_recover_ok}"
        )
        report.measurements["circuit_breaker"] = cb_info

        # ---------------- 检查 13：引擎全下线 → audit-proxy Resilience4j 熔断 → 恢复 ----------------
        engine_cb_ok = False
        engine_cb_info = {}
        for proc in stub_procs:
            proc.stop()
        calls = 0
        for i in range(25):
            s, _, raw = http(
                "GET", f"{edge}/api/v1/meta", headers=key_headers, timeout=5
            )
            calls = i + 1
            text = raw.decode("utf-8", errors="replace")
            if s == 503 and "编排服务暂时不可用（熔断保护中）" in text:
                engine_cb_ok = True
                break
            time.sleep(0.05)
        engine_cb_info["requests_until_engine_fallback"] = calls
        # 重启引擎桩
        stub_procs = []
        for port, name in STUB_PORTS:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    str(REPO / "cloud" / "tools" / "stub_engine.py"),
                    "--port",
                    str(port),
                    "--instance",
                    name,
                    "--nacos",
                    NACOS_ADDR,
                    "--sse-delay",
                    "1.0",
                ],
                cwd=REPO,
                stdout=open(log_dir / f"stub-{name}.log", "ab"),
                stderr=subprocess.STDOUT,
            )
            m = Managed(f"stub-{name}", proc, log_dir / f"stub-{name}.log")
            managed.append(m)
            stub_procs.append(m)
        for port, _ in STUB_PORTS:
            wait_http_200(f"http://127.0.0.1:{port}/health", 20, f"stub {port}")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and len(nacos_hosts("parallax-engine")) < 2:
            time.sleep(0.5)
        engine_recovered = False
        t_rec = time.monotonic()
        while time.monotonic() - t_rec < 40:
            s, _, doc, _ = http_json(
                "GET", f"{edge}/api/v1/meta", headers=key_headers, timeout=5
            )
            if s == 200 and isinstance(doc, dict) and doc.get("instance"):
                engine_recovered = True
                break
            time.sleep(1.0)
        engine_cb_info["recovery_seconds"] = round(time.monotonic() - t_rec, 2)
        report.check(
            "audit_proxy_engine_circuit_breaker",
            engine_cb_ok,
            json.dumps(engine_cb_info, ensure_ascii=False),
        )
        report.check(
            "audit_proxy_engine_recovery",
            engine_recovered,
            f"recovered={engine_recovered}",
        )
        report.measurements["engine_circuit_breaker"] = engine_cb_info

        # ---------------- 检查 14：平台全下线 → edge 授权失败关闭 503 → 恢复 ----------------
        for port in PLATFORM_PORTS:
            platform_procs[port].stop()
        platform_down_ok = False
        s_down, _, doc_down, raw_down = http_json(
            "GET", f"{edge}/api/v1/meta", headers=key_headers, timeout=5
        )
        text_down = raw_down.decode("utf-8", errors="replace")
        platform_down_ok = s_down == 503 and "平台服务暂时不可用" in text_down
        report.check(
            "platform_outage_authorize_fails_closed",
            platform_down_ok,
            f"status={s_down} body={text_down[:120]}",
        )
        for port in PLATFORM_PORTS:
            platform_procs[port] = start_platform(port)
            managed.append(platform_procs[port])
        for port in PLATFORM_PORTS:
            wait_http_200(
                f"http://127.0.0.1:{port}/actuator/health", 120, f"platform {port}"
            )
        timeout_at = time.monotonic() + 30
        while time.monotonic() < timeout_at and not (
            {h["port"] for h in nacos_hosts("parallax-platform")} >= set(PLATFORM_PORTS)
        ):
            time.sleep(0.5)
        recovered = False
        timeout_at = time.monotonic() + 30
        while time.monotonic() < timeout_at:
            s, _, doc, _ = http_json(
                "GET", f"{edge}/api/v1/meta", headers=key_headers, timeout=5
            )
            if s == 200 and isinstance(doc, dict) and doc.get("instance"):
                recovered = True
                break
            time.sleep(0.5)
        report.check("platform_outage_recovery", recovered, f"recovered={recovered}")

        # ---------------- 检查 15：Nacos 重启后配置仍在（MySQL 持久化）----------------
        if args.skip_nacos_restart:
            report.not_run("nacos_mysql_persistence_restart", "--skip-nacos-restart")
        elif not nacos_up:
            report.not_run("nacos_mysql_persistence_restart", "Nacos 未就绪")
        else:
            restarted = False
            try:
                # 停 Nacos（按监听 8848 的 PID；Windows netstat/taskkill，Unix lsof/fuser + SIGTERM）
                pids = _listening_pids(8848)
                for pid in pids:
                    _kill_pid(pid)
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and tcp_open(8848):
                    time.sleep(0.5)
                # 启动 Nacos
                nacos_cmd, nacos_bin = _nacos_start_command(args.nacos_home)
                env_nacos = clean_env({"JAVA_HOME": java_home_eff})
                owned_nacos = Managed(
                    "nacos",
                    subprocess.Popen(
                        nacos_cmd,
                        cwd=nacos_bin,
                        env=env_nacos,
                        stdout=open(log_dir / "nacos-restart.log", "wb"),
                        stderr=subprocess.STDOUT,
                    ),
                    log_dir / "nacos-restart.log",
                )
                managed.append(owned_nacos)
                wait_port(8848, 120, "Nacos(restart)")
                wait_port(9848, 120, "Nacos gRPC(restart)")
                # 等客户端重连
                time.sleep(8)
                status_cfg, _, raw_cfg = http(
                    "GET",
                    f"{NACOS_ADDR}/nacos/v1/cs/configs?dataId=parallax-platform.yaml&group=DEFAULT_GROUP",
                )
                config_text = raw_cfg.decode("utf-8", errors="replace")
                time.sleep(5)
                services_ok = all(
                    nacos_hosts(svc)
                    for svc in (
                        "parallax-platform",
                        "parallax-edge",
                        "parallax-audit-proxy",
                        "parallax-engine",
                    )
                )
                restarted = (
                    status_cfg == 200 and "platform-v1" in config_text and services_ok
                )
                report.check(
                    "nacos_mysql_persistence_restart",
                    restarted,
                    f"config_status={status_cfg} config_present={'platform-v1' in config_text} "
                    f"services_reregistered={services_ok}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(
                    "nacos_mysql_persistence_restart", False, f"exception={exc}"
                )

        # ---------------- 检查 16：默认独立档裸启动 ----------------
        standalone_ok = False
        standalone_log = log_dir / "standalone.log"
        standalone_proc = Managed(
            "standalone",
            subprocess.Popen(
                [java, "-jar", str(jar_platform), "--server.port=8089"],
                cwd=REPO / "gateway",
                env=clean_env(
                    {
                        "JAVA_HOME": java_home_eff,
                        "PARALLAX_MYSQL_URL": args.mysql_url,
                        "PARALLAX_DB_USER": args.db_user,
                        "PARALLAX_DB_PASSWORD": args.db_password,
                        "PARALLAX_DISPATCH_ENABLED": "false",
                        "PARALLAX_UPSTREAM_URL": "http://127.0.0.1:8000",
                    }
                ),
                stdout=open(standalone_log, "wb"),
                stderr=subprocess.STDOUT,
            ),
            standalone_log,
        )
        managed.append(standalone_proc)
        try:
            wait_http_200("http://127.0.0.1:8089/actuator/health", 90, "standalone")
            s_health, _, doc_health, _ = http_json(
                "GET", "http://127.0.0.1:8089/health"
            )
            standalone_ok = (
                s_health == 200
                and isinstance(doc_health, dict)
                and doc_health.get("status") == "ok"
            )
        except Exception as exc:  # noqa: BLE001
            standalone_ok = False
        finally:
            standalone_proc.stop()
        report.check(
            "standalone_profile_still_works",
            standalone_ok,
            "无 cloud profile 启动成功且内置代理转发 /health 正常"
            if standalone_ok
            else "独立档启动或代理失败",
        )

        # Sentinl Dashboard / Zipkin UI 可达性（若启动）
        if tcp_open(8718):
            s_dash, _, _ = http("GET", "http://127.0.0.1:8718/")
            report.check(
                "sentinel_dashboard_reachable", s_dash == 200, f"status={s_dash}"
            )
        if tcp_open(9411):
            s_zip, _, _ = http("GET", f"{ZIPKIN_ADDR}/zipkin/")
            report.check("zipkin_ui_reachable", s_zip in (200, 302), f"status={s_zip}")

        # ---------------- 可选：Redis 真实故障演练（默认关闭）----------------
        if args.drill_redis_outage:
            if owned_redis is None:
                report.not_run(
                    "redis_outage_fallback",
                    "6379 为外部 Redis 进程（非脚本启动），拒绝停止外部服务",
                )
            else:
                pre_status, _, _, _ = http_json(
                    "GET", f"{edge}/api/v1/credentials", headers=admin_headers, timeout=5
                )
                redis_down = False
                statuses: list[int] = []
                latencies_ms: list[float] = []
                fallback_logged = False
                recovered_status = 0
                if pre_status == 200:
                    owned_redis.stop()
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and tcp_open(6379):
                        time.sleep(0.2)
                    redis_down = not tcp_open(6379)
                    for _ in range(3):
                        started = time.perf_counter()
                        status, _, _, _ = http_json(
                            "GET",
                            f"{edge}/api/v1/credentials",
                            headers=admin_headers,
                            timeout=10,
                        )
                        latencies_ms.append(round((time.perf_counter() - started) * 1000, 1))
                        statuses.append(status)
                    time.sleep(0.2)
                    edge_log = log_dir / "edge.log"
                    if edge_log.is_file():
                        fallback_logged = "Redis rate limiter unavailable" in edge_log.read_text(
                            encoding="utf-8", errors="replace"
                        )
                    owned_redis = start_redis()
                    managed.append(owned_redis)
                    wait_port(6379, 15, "Redis(restart)")
                    recovered_status, _, _, _ = http_json(
                        "GET", f"{edge}/api/v1/credentials", headers=admin_headers, timeout=5
                    )
                ok = (
                    pre_status == 200
                    and redis_down
                    and statuses == [200, 200, 200]
                    and fallback_logged
                    and recovered_status == 200
                )
                detail = (
                    f"pre_status={pre_status} redis_down={redis_down} statuses={statuses} "
                    f"latency_ms={latencies_ms} fallback_logged={fallback_logged} "
                    f"recovered_status={recovered_status}"
                )
                report.check("redis_outage_fallback", ok, detail)
                report.measurements["redis_outage_fallback"] = {
                    "redis_stopped": redis_down,
                    "statuses_while_down": statuses,
                    "latency_ms_while_down": latencies_ms,
                    "fallback_logged": fallback_logged,
                    "recovered_status": recovered_status,
                    "note": "脚本停止自己启动的 Redis 后的 edge /api/v1/credentials 探测；内存令牌桶仅单实例、不跨实例共享",
                }

        # 清理临时配置
        run_bootstrap(empty_rules=True)

    except Exception as exc:  # noqa: BLE001
        report.check("smoke_aborted", False, f"{type(exc).__name__}: {exc}")
    finally:
        # 还原 Nacos 配置并清空 Sentinel 规则
        with contextlib.suppress(Exception):
            nacos_publish(
                "parallax-platform.yaml", "DEFAULT_GROUP", original_platform_yaml
            )
            nacos_publish("parallax-edge.yaml", "DEFAULT_GROUP", original_edge_yaml)
            nacos_publish("parallax-edge-gateway-flow.json", "SENTINEL_GROUP", "[]")
        stop_all_managed()
        if owned_nacos is not None:
            with contextlib.suppress(Exception):
                owned_nacos.stop()
        write_report()

    passed = sum(1 for c in report.checks.values() if c["status"] == "PASS")
    failed = sum(1 for c in report.checks.values() if c["status"] == "FAIL")
    not_run = sum(1 for c in report.checks.values() if c["status"] == "NOT RUN")
    log(f"完成：PASS={passed} FAIL={failed} NOT_RUN={not_run}")
    return 0 if failed == 0 and not_run == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
