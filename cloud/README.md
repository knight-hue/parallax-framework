# Parallax 云化档（Spring Cloud Alibaba）

> **先独立，后共识。** 云化档是可选的部署形态：在默认单进程 `gateway` 之外，用 Spring Cloud Alibaba
> 把入口治理与审计转发拆成两个独立服务，并由真实 Nacos / Sentinel / Zipkin 验证。
> **默认独立档完全不变**（云组件默认关闭，116 项既有测试与 `gateway` 单进程运行不受影响）。

## 1. 架构

```text
客户端 / web ──▶ edge :8080  parallax-edge（Spring Cloud Gateway / WebFlux）
                  ├─ EdgeAuthorizationFilter：每个请求调平台 POST /api/v1/internal/proxy/authorize 一次
                  │    （API Key/JWT 解析、require-auth 与角色规则、配额、限流扣减、last_used，全部在平台与 DB 同源完成）
                  │    允许：剥离客户端伪造头 → 注入 X-Parallax-Edge-Auth(=PARALLAX_EDGE_TRUST_TOKEN)+主体头；
                  │    拒绝：按返回 status/error/Retry-After 输出与平台一致的 JSON；失败关闭 503
                  ├─ 一次负载均衡选择：用 Spring Cloud LoadBalancer 选平台实例，授权直连该实例，
                  │    PlatformStickyRouteFilter 把 lb://parallax-platform 改写为同一实例（授权与转发不重复选）
                  ├─ TraceRelayGlobalFilter：X-Trace-Id 沿用/生成 + traceparent + 响应头 X-Parallax-Runtime-Label
                  ├─ RequestRateLimiter(Redis)：按调用方（credentialId → operator → IP）分桶限额
                  ├─ Sentinel 网关流控（gw-flow 规则来自 Nacos datasource）：超限 429 JSON
                  └─ Spring Cloud CircuitBreaker(Resilience4j)：路由级熔断 → /fallback 503 JSON（SSE 路由不套 CB）
                        │ lb://
                        ▼
audit-proxy :8083  parallax-audit-proxy（Spring MVC，第二个 Java 业务服务）
   ├─ EdgeTrustVerifier：只接受携带正确 X-Parallax-Edge-Auth 的请求（否则 401）
   ├─ 白名单转发 / SSE 逐块 flush / 幂等重试仅限 GET / 修复路径 5 分钟超时（契约与平台内置 ProxyController 一致）
   ├─ PlatformProxyClient（OpenFeign，name=parallax-platform，Nacos LB）：
   │    POST /api/v1/internal/proxy/submissions · /{id}/attach · /{id}/fail（提交登记/回填/失败标记）
   └─ EngineForwarder：Spring Cloud LoadBalancer 选 parallax-engine 实例（无实例回退静态 URL）
        + Resilience4j（@CircuitBreaker("upstream") / @Retry("upstreamRead")）+ traceparent 透传
                        │ lb://
                        ▼
gateway/ → parallax-platform :8081/:8082（Spring MVC，原代码原地保留；profile=mysql,cloud 时启用云组件）
   ├─ ProxyAuthorizeService / ProxyInternalController（一次授权 + 提交登记内部端点，X-Internal-Token）
   ├─ EdgeTrustFilter（信任令牌有效时直接注入 SecurityContext 并标记 preauthorized，原过滤器链跳过不重复查库；
   │    无信任令牌时原 ApiKey/Jwt/Quota/RateLimit 过滤器照常工作 —— 独立档与 116 项测试不变）
   ├─ EngineWorkerClient / EngineMetaClient（OpenFeign，Nacos LB；WorkerHttpBridge 在云化档改走 Feign）
   ├─ EngineInstanceResolver（LoadBalancerClient 选引擎实例，空则回退 PARALLAX_UPSTREAM_URL）
   └─ /api/v1/internal/cloud/status（内部令牌；实例、运行标签、Nacos 实例列表、Feign 引擎元数据）

外部基础设施（本地中间件目录或 compose cloud 档；本地路径由环境变量/参数指定）：
  Nacos 3.0.3 :8848（gRPC 9848/9849；控制台 8858；MySQL 持久化库 nacos_config）
  Sentinel Dashboard 1.8.9 :8718（客户端传输 8719） · Zipkin 3.6.1 :9411（内存存储，含 UI）
  MySQL 8.4 :3307（parallax 库，Flyway V1–V11 不新增表） · Redis :6379
```

## 2. 组件分工（面试口径）

| 关注点 | 用的是什么 | 为什么不是另一个 |
| --- | --- | --- |
| 注册中心 | Nacos（`nacos-discovery`，gRPC 长连接） | 一个组件同时覆盖注册与配置，国内岗位主流 |
| 配置中心 | Nacos Config（`spring.config.import: optional:nacos:...`）+ `@RefreshScope` | 改配置毫秒/秒级推送到实例，无需重启；**不引入 Spring Cloud Bus**（与 Nacos 配置推送重复，评估后未上） |
| 负载均衡 | Spring Cloud LoadBalancer（默认 RoundRobin；关闭 SCA 的 `NacosLoadBalancer`：`spring.cloud.loadbalancer.nacos.enabled=false`） | 两实例严格交替可验证；`cache.enabled=false` 让注册表变化即时生效（故障切换约 3 秒） |
| 网关 | Spring Cloud Gateway（`spring-cloud-starter-gateway-server-webflux`） | 统一入口、路由、限流、熔断、追踪；**一次负载均衡选择**（授权与转发复用同一实例） |
| 网关鉴权 | **一次 authorize**：网关把方法/路径/API Key/Authorization/客户端 IP 交给平台 `ProxyAuthorizeService` | 规则与数据库同源，一次调用完成鉴权+配额+限流+touch；结果以内部信任令牌下发，下游不重复查库（独立档仍走原过滤器链） |
| 流控 vs 限流 | Sentinel 网关流控 = 路由/API 维度的全局保护；Redis RequestRateLimiter = 按调用方（凭据/操作员）配额 | 一个是全局过载保护，一个是租户公平；规则存 Nacos `SENTINEL_GROUP` |
| 熔断 | 网关路由：Spring Cloud CircuitBreaker(Resilience4j) → `/fallback`；服务出站：已有 Resilience4j 注解 | Sentinel 只做网关流控，避免两套熔断混淆 |
| 服务调用 | OpenFeign（平台→引擎、审计代理→平台内部端点） | 带 `X-Internal-Token`/`X-Trace-Id` 拦截器、短超时、`Retryer.NEVER_RETRY`；SSE 流式转发仍用 JDK HttpClient（Feign 不适合流） |
| 链路追踪 | Micrometer Tracing(Brave) + `zipkin-reporter-brave` → Zipkin | `X-Trace-Id` 是日志/跨进程关联号（`TraceFilter` 用 ThreadLocal 持有权威值，防止 Brave 覆写 MDC）；`traceparent` 走 W3C |
| 事务 | 平台主链路仍是本地事务 + Outbox + 幂等（不用 Seata） | Seata 2.6.0 AT/TCC 真实验收保留在 `labs/seata`；长模型任务不持全局锁 |

## 3. 本地运行（真 MySQL / Redis / Nacos / Sentinel / Zipkin）

依赖的本地组件不在仓库里，脚本不内置任何本机路径；通过 CLI 参数或环境变量指定（Windows 与 Linux/macOS 均可）：

| 组件 | 期望位置（可由环境变量/参数覆盖） | 端口 |
| --- | --- | --- |
| Nacos 3.0.3 | `PARALLAX_NACOS_HOME` 或 `PARALLAX_TOOLS_DIR/nacos`（standalone + MySQL 库 `nacos_config`，控制台 8858；目录下需有 `bin/startup.cmd` 或 `bin/startup.sh`） | 8848 / 9848 / 9849 / 8858 |
| Sentinel Dashboard 1.8.9 | `PARALLAX_SENTINEL_JAR` 或 `PARALLAX_TOOLS_DIR/sentinel-dashboard/sentinel-dashboard-1.8.9.jar` | 8718（客户端 8719） |
| Zipkin 3.6.1 | `PARALLAX_ZIPKIN_JAR` 或 `PARALLAX_TOOLS_DIR/zipkin/zipkin-server-3.6.1-exec.jar` | 9411 |
| Redis | `PARALLAX_REDIS_SERVER` 或 `PARALLAX_TOOLS_DIR/redis/redis-server[.exe]` 或 PATH | 6379 |
| MySQL 8.4 | 已有实例（默认 `127.0.0.1:3307`，库 `parallax`，`parallax/parallax`；可用 `--mysql-url/--db-user/--db-password` 覆盖） | 3307 |
| JDK / Maven | `JAVA_HOME`/`--java-home`（或 `.toolchain/jdk`）；PATH / `PARALLAX_MAVEN` / `.toolchain/maven` | — |

Linux/macOS 快速前置示例（先启动 Nacos/Redis/MySQL，或让脚本自动拉起前两者）：

```bash
export PARALLAX_TOOLS_DIR=/opt/parallax-tools   # 其下放 nacos/、sentinel-dashboard/、zipkin/、redis/
export JAVA_HOME=/usr/lib/jvm/java-21-openjdk
backend/.venv/bin/python cloud/tools/verify_spring_cloud.py --out eval/java-platform/spring-cloud.json
# 也可逐项覆盖：--nacos-home / --sentinel-jar / --zipkin-jar / --redis-server / --maven / --java-home
```

一条命令跑完整冒烟（自动启动缺失的本地中间件、发布 Nacos 配置、启动 2 平台 + audit-proxy + 2 引擎桩 + edge、
跑 31 项检查与量化测量并写 `eval/java-platform/spring-cloud.json`）：

```powershell
cd "$R\backend"
.venv\Scripts\python.exe ..\cloud\tools\verify_spring_cloud.py --out ..\eval\java-platform\spring-cloud.json
# 首次或改了代码/配置：加 --build 重新打 jar；额外起真实 Python 引擎验证 Nacos 注册：加 --python .venv\Scripts\python.exe
```

Nacos 配置与 Sentinel 规则发布（`verify_spring_cloud.py` 会自动调用；手工可单独执行）：

```powershell
.venv\Scripts\python.exe ..\cloud\nacos-config\bootstrap_nacos.py --nacos http://127.0.0.1:8848
```

| Nacos dataId | Group | 作用 |
| --- | --- | --- |
| `parallax-platform.yaml` | DEFAULT_GROUP | 平台运行标签 `parallax.runtime.label`（热更新证据） |
| `parallax-edge.yaml` | DEFAULT_GROUP | 边缘网关运行标签与限流桶参数 |
| `parallax-audit-proxy.yaml` | DEFAULT_GROUP | 审计代理读超时等 |
| `parallax-edge-gateway-flow.json` | SENTINEL_GROUP | Sentinel 网关流控规则（gw-flow），冒烟时临时发布再清空 |

Docker Compose 云化档（叠加层，不改默认档）：

```powershell
docker compose --env-file backend/.env -f docker-compose.yml -f docker-compose.cloud.yml `
  --profile gateway --profile cloud config --quiet
```

> 镜像说明：`parallax-edge:0.1.0` / `parallax-audit-proxy:0.1.0` 由 `cloud/Dockerfile` 构建；`nacos`、`sentinel-dashboard`、
> `zipkin` 镜像需本地自备（本仓库不拉取）。CI 已新增 `cloud-docker` job 构建两个模块并校验 cloud compose；
> **2026-12-20 本机 Docker 29.7.2 实际构建通过**：`parallax-edge:local`（442MB）与 `parallax-audit-proxy:local`（419MB），
> 两者 `java -version` 正常、cloud compose `config --quiet` 通过；**未执行 compose 全栈启动**（Nacos/Sentinel/Zipkin 镜像自备）。
> compose 云化档要求显式设置 `PARALLAX_GATEWAY_INTERNAL_TOKEN`、`PARALLAX_EDGE_TRUST_TOKEN`、`PARALLAX_MYSQL_ROOT_PASSWORD`
> 与 Nacos 认证变量，不再提供弱默认值。

## 4. 关键环境变量

| 变量 | 说明 |
| --- | --- |
| `PARALLAX_NACOS_ADDR` | Nacos 地址（`127.0.0.1:8848`；compose 内 `nacos:8848`）；留空 Python 不注册，Java 默认关闭 |
| `PARALLAX_NACOS_ENABLED` | Java 云化档开关（独立档默认 false） |
| `PARALLAX_NACOS_INSTANCE_IP` | 注册到 Nacos 的 IP；本地多进程设 `127.0.0.1`，容器内留空自动探测 |
| `PARALLAX_EDGE_TRUST_TOKEN` | 边缘网关与平台/audit-proxy 共享的信任令牌（下游校验 `X-Parallax-Edge-Auth`）；compose 云化档必填，无默认弱值 |
| `PARALLAX_EDGE_TRUST_TOKEN_PREVIOUS` | 上一枚信任令牌（轮换窗口内同时接受新旧两枚；旧令牌收敛后立即清空） |
| `PARALLAX_GATEWAY_INTERNAL_TOKEN` | 内部端点令牌（内部服务调用；compose 云化档必填，无默认弱值）。`/api/v1/internal/**` 不再经公开 edge 路由暴露 |
| `PARALLAX_GATEWAY_INTERNAL_TOKEN_PREVIOUS` | 上一枚内部令牌（轮换窗口内同时接受新旧两枚） |
| `PARALLAX_ZIPKIN_ENDPOINT` | Zipkin 上报地址，默认 `http://127.0.0.1:9411/api/v2/spans` |
| `PARALLAX_SENTINEL_DASHBOARD` | Sentinel 控制台地址（`127.0.0.1:8718`） |
| `PARALLAX_RATELIMIT_EXPENSIVE_CAPACITY` | 平台业务昂贵桶容量（冒烟临时调大，避免测试自身触发业务限流；默认 10） |
| `PARALLAX_TOOLS_DIR` / `PARALLAX_NACOS_HOME` / `PARALLAX_SENTINEL_JAR` / `PARALLAX_ZIPKIN_JAR` / `PARALLAX_REDIS_SERVER` / `PARALLAX_MAVEN` | 本地冒烟脚本定位中间件与构建工具（不内置本机绝对路径；缺省回退 `.toolchain` / PATH） |

## 5. 证据与量化结果（`eval/java-platform/spring-cloud.json`）

`verify_spring_cloud.py` 实测 31 项检查全部 PASS，包括：Nacos 服务列表（平台×2 / edge / audit-proxy / 引擎×2）、
统一鉴权（401/200、API Key 信任头、伪造头被拒）、三处负载均衡交替（edge→平台、audit-proxy→引擎、Feign→引擎）、
Nacos 配置热更新（2026-12-20 复跑约 1.7 秒）、Sentinel 网关流控（429 Sentinel 文案 + 清规则恢复）、Redis 限流（按调用方桶）、
SSE 首块毫秒级到达、1MB 请求体透传、提交登记/回填（Feign）、Zipkin 三服务调用链（15 span）、故障切换（约 3 秒稳定）、
熔断兜底与恢复（audit-proxy 下线、引擎全下线）、平台下线 fail-closed 503、Nacos 重启后配置仍在且实例自动重连、
默认独立档裸启动仍可用、Sentinel 控制台与 Zipkin UI 可达。

测量见 JSON `measurements`（单机 localhost 短时，非容量结论；2026-12-20 复跑）：网关开销直连 p50 30.86ms vs
经 edge 42.59ms（**+11.73ms**，经 `/api/v1/credentials` 含一次 authorize + LB + 转发）；配置传播约 1.74 秒；
平台实例故障切换首成功 0.64 秒 / 稳定 3.21 秒；引擎熔断恢复约 19.8 秒（open state 20s）；Zipkin 三服务 15 span。

**Redis 真实故障演练（2026-12-20，`--drill-redis-outage`）**：停掉脚本自启的 Redis 后经 edge 连续 3 次
`GET /api/v1/credentials` 均返回 200（edge 日志出现 `Redis rate limiter unavailable`），Redis 重启后恢复 200；
证据 `eval/java-platform/spring-cloud-redis-fallback.json`（32 项检查全 PASS）。降级使用的内存令牌桶只在单实例有效，
多实例间不共享配额，Redis 恢复后自动回到 Redis 计数。

## 6. 已知限制（与证据 limitations 一致）

- 单机 localhost 短时冒烟，不构成容量/生产可用性结论；本地已构建两个云化镜像（2026-12-20），但未做 compose 全栈启动/Nacos 等自备镜像验收；
- Nacos standalone + MySQL 持久化（非集群）；控制台登录接口在 Nacos 3 默认需初始化管理员，本环境只用其 Open API；
- Sentinel 客户端规则以 Nacos datasource 为准；Dashboard 推送为内存态；
- Zipkin 内存存储；Python 引擎未接入追踪（span 覆盖 edge/platform/audit-proxy 三个 Java 服务）；
- 冒烟默认用引擎桩（`--python` 可加起真实 Python 引擎验证注册）；
- 独立档保留平台内置代理、云化档由 audit-proxy 承担：两份代理逻辑为有意取舍，白名单与错误文案由共享合同 `contracts/proxy-contract.json` + 双端测试约束（runtime 异常统一映射 503；SSE/逐块 flush 另有测试）；
- Seata 不进主链路；Spring Cloud Bus 未引入。

## 7. 简历 / 面试素材

> **微服务治理（Spring Cloud Alibaba）**：Nacos 注册配置中心、Spring Cloud Gateway 统一鉴权（一次
> authorize + 内部信任头下传、免重复查库）、Sentinel 网关流控（规则 Nacos 持久化）、OpenFeign + LoadBalancer
> 服务调用与两实例严格轮询、Spring Cloud CircuitBreaker 路由级熔断兜底、Micrometer Tracing + Zipkin 全链路追踪；
> 编写多进程冒烟脚本完成 31 项真实环境校验（独立证据 `eval/java-platform/spring-cloud.json`）。

常见追问：

- **为什么选库化单体 + 边缘网关 + 审计代理，而不是拆很多微服务？** 核心业务强关联同一 MySQL 事务边界，
  强制拆库会引入分布式事务与一致性成本；只把「入口治理」和「长任务转发/SSE」两个天然边界拆出去，边界清晰。
- **为什么看门狗式鉴权不放在每个服务里重复查库？** 网关一次调平台 `authorize`（与数据库同源），结果用
  内部令牌下传；下游只校验令牌与主体头，失败关闭；独立档没有网关时仍走原有过滤器链。
- **内部令牌/信任令牌怎么轮换与加固？** 静态共享令牌是当前最小实现：支持 `*_PREVIOUS` 双令牌窗口平滑轮换；
  内部端点不经公开 edge 路由暴露，只允许内部网络访问；mTLS/动态签发作为后续加固项，不在当前实现内。
- **负载均衡为什么自己选实例？** 授权与转发如果各自选一次，两次轮询会把「授权选 A、转发选 B」错位成固定实例；
  一次选择 + 粘滞路由保证两实例严格交替，也少一跳 LB。
- **为什么不用 Spring Cloud Bus？** Nacos 配置中心本身已有实时推送，再上 Bus 广播属于重复能力，评估后不引入。
- **为什么主链路不用 Seata？** 本地事务 + Outbox + 幂等 + 对账是正确的最终一致性方案；Seata AT/TCC 的真实
  2.6.0 验收保留在 `labs/seata`，作为独立实验与对照。
