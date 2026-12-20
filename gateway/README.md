# Parallax Java 平台后端（当前实现为网关）

最终方向：Java 管理组织/项目权限、任务、预算、报告和审批，平台统一使用 MySQL；Python 保留证据装配与隔离执行。见 [最终目标](../docs/PROJECT_GOALS.md) 和 [升级方案](../docs/JAVA_BACKEND_PLAN_V2.md)。

本文配置、端点及测试描述当前网关实现，默认运行档为 MySQL 8.4。

## 当前能力与后续职责

| 能力 | 当前实现 | 后续升级 |
| --- | --- | --- |
| 身份 | API Key、共享管理员口令换 JWT | 用户/组织/项目权限和逐资源授权 |
| 配额 | 提交前检查、完成回调、唯一 run_id 账本 | 原子预算预占、结算/释放和对账 |
| 任务 | 网关运行记录，Python 管执行与内部事件 | Java 状态机、可靠派发和权威事件 |
| 流控 | Redis/Bucket4j、故障回退、Resilience4j | 并发隔离、资源上限及多实例故障验收 |
| 观测 | Micrometer、traceId | 跨进程链路、线程池/预算/队列指标及 JVM 诊断 |

Python 配置内部令牌后会校验内部调用凭据，但不提供完整组织/项目权限。普通 API 不直接公开；受控工作区与代码访问需要单独限制，白名单转发不等于路径授权。

## 目标职责约定

Java 采用模块化单体管理平台业务生命周期，Python 负责分区、盲读、Claim 来源、反证和聚合。不再受旧“仅身份/配额/持久化/可观测性”清单限制；每项能力必须明确业务归属、状态权威和故障处理。

MySQL、Outbox、消息幂等和 attempt/fencing 已落地。XA/TCC/Seata、秒杀为独立实验，不加入默认平台拓扑。

## 五条踩过的坑（都写进了代码注释）

1. **必须强制 HTTP/1.1。** JDK 的 `HttpClient` 对明文 HTTP 会尝试 h2c 升级，
   而 uvicorn 不监听 upgrade，连接会被直接断开，报错形同"上游崩了"。
2. **重试必须区分幂等性。** 重试 `POST /audits` 会创建两个运行、烧两份额度，
   所以只有读接口走带 `@Retry` 的方法。
3. **异步超时必须放宽。** 一次审查的 SSE 流持续几分钟，而 Tomcat 异步请求
   默认 30 秒超时——不改配置的话前端会在第 30 秒莫名断流。
4. **`Filter` 类型的 Bean 会被 servlet 容器再注册一次。** `ApiKeyAuthFilter` 与
   `QuotaFilter` 的语义要求恰好只运行一次、且必须位于 Security 链内；
   不加 `FilterRegistrationBean.setEnabled(false)` 的话，`QuotaFilter` 会跑在
   Security 链之外，取不到认证主体。
5. **`@ConditionalOnProperty` 把空字符串视为"匹配"。** `redis-url: ${X:}` 会让属性
   存在但为空，于是 `RedisClient.create("")` 抛 `URI must not be empty`，
   **没配 Redis 的部署全都起不来**。改用显式 `Condition` 判断非空，并加测试守住。

## 端点

| 网关端点 | 说明 |
| --- | --- |
| `GET /health`、`GET /ready` | 转发上游探针 |
| `GET /api/v1/meta` | 转发上游能力与默认配置 |
| `POST /api/v1/audits` | 提交审查（限流更严、**不重试**、**转发前校验配额**） |
| `GET /api/v1/audits[/{id}[/events\|/result\|/report]]` | 查询、SSE 进度流、结果与报告 |
| `POST /api/v1/auth/token` | 用共享密钥换 JWT（运营人员） |
| `POST\|GET /api/v1/credentials`、`DELETE /api/v1/credentials/{id}` | 签发 / 查看 / 吊销 API Key（ADMIN） |
| `GET /api/v1/usage/me` | 当前凭据的今日与本月用量 |
| `GET /api/v1/usage` | 全部凭据的用量汇总（ADMIN） |
| `GET /api/v1/runs[/{runId}]` | 运行历史（分页 + 过滤）与运行详情（含事件留痕） |
| `POST /api/v1/internal/runs/{runId}/complete` | 编排服务的完成回调（`X-Internal-Token`） |
| `GET /actuator/health`、`GET /actuator/prometheus` | 网关自身探针与指标 |
| `GET /swagger-ui.html` | 自动生成的接口文档 |

SSE 是**原样透传**的：不缓冲、不聚合，并透传 `Last-Event-ID`，
所以前端断线重连仍能补发缺口事件。
唯一的例外是 `POST /api/v1/audits`——它要有界地读一次响应体以取出 `run_id`
（该端点响应只有几十字节，且不涉及 SSE）。

## 平台能力怎么用

```bash
# 1) 换运营令牌
TOKEN=$(curl -s -X POST localhost:8080/api/v1/auth/token \
        -H 'Content-Type: application/json' \
        -d "{\"secret\":\"$PARALLAX_GATEWAY_ADMIN_SECRET\"}" | jq -r .accessToken)

# 2) 建一把 API Key（明文只在这里返回一次）
curl -s -X POST localhost:8080/api/v1/credentials \
     -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
     -d '{"name":"ci-bot","quotaPolicy":"default"}'
# → {"id":"...","keyPrefix":"plx_AbCdEfGh…","apiKey":"plx_...","quota":{...}}

# 3) 用这把 key 提交审查
curl -X POST localhost:8080/api/v1/audits \
     -H "X-API-Key: plx_..." -H 'Content-Type: application/json' \
     -d '{"repo_path":"/workspace/myrepo"}'

# 4) 看自己的用量
curl -H "X-API-Key: plx_..." localhost:8080/api/v1/usage/me

# 5) 吊销（立即生效，不等令牌自然过期）
curl -X DELETE -H "Authorization: Bearer $TOKEN" \
     localhost:8080/api/v1/credentials/<id>
```

**没有"再查一次 key"的端点**，因为服务端根本不存明文——
需要再取一次的正确做法是吊销旧的、签发新的。

## 运行

### 当前容器运行档（MySQL 与 Redis）

```bash
docker compose --env-file ../backend/.env -f ../docker-compose.yml -f ../docker-compose.production.yml --profile gateway up -d --no-build --pull never
```

### 本地

```bash
# 1) 备好 MySQL（Flyway 会在启动时自动建表）
# 2) 起上游
cd ../backend && python -m parallax.service.app
# 3) 起网关
cd ../gateway && mvn spring-boot:run
```

### 公网暴露前

默认 `require-auth=false`，本地与内网演示开箱即用。**公网暴露前必须打开**：

```bash
export PARALLAX_GATEWAY_REQUIRE_AUTH=true
export PARALLAX_IDENTITY_ENABLED=true
export PARALLAX_JWT_SECRET=$(openssl rand -hex 32)      # >= 32 字节
export PARALLAX_GATEWAY_ADMIN_SECRET=$(openssl rand -hex 16)
mvn spring-boot:run
```

`PARALLAX_JWT_SECRET` 不配置时网关**不会**随机生成密钥——那会让"重启后所有令牌
失效"变成难以复现的线上问题；它选择显式不可用。

### 让编排服务回传用量

网关的配额与报表依赖编排服务的完成回调：

```bash
# 编排服务侧
export PARALLAX_CALLBACK_URL=http://gateway:8080
export PARALLAX_CALLBACK_TOKEN=$PARALLAX_GATEWAY_INTERNAL_TOKEN
```

**不配也不会出错**——回调默认关闭，只是网关账本会停在 0。

## 配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `PARALLAX_GATEWAY_PORT` | `8080` | 网关端口 |
| `PARALLAX_UPSTREAM_URL` | `http://127.0.0.1:8000` | 上游编排服务地址 |
| `PARALLAX_MYSQL_URL` / `PARALLAX_DB_USER` / `PARALLAX_DB_PASSWORD` | `jdbc:mysql://127.0.0.1:3306/parallax?connectionTimeZone=UTC&forceConnectionTimeZoneToSession=true` | 平台数据存储 |
| `PARALLAX_IDENTITY_ENABLED` | `false` | 是否启用身份与配额（生产必须打开） |
| `PARALLAX_GATEWAY_INTERNAL_TOKEN` | 空 | 与上游共享的内部令牌（回调校验用） |
| `PARALLAX_GATEWAY_REQUIRE_AUTH` | `false` | 是否要求 JWT |
| `PARALLAX_JWT_SECRET` | 空 | HS256 密钥，>= 32 字节 |
| `PARALLAX_GATEWAY_ADMIN_SECRET` | 空 | 换取令牌、签发凭据的共享密钥 |
| `PARALLAX_RATELIMIT_ENABLED` | `true` | 限流开关 |
| `PARALLAX_RATELIMIT_REDIS_URL` | 空 | 留空 = 单实例内存桶；配了则多实例共享配额 |
| `PARALLAX_RATELIMIT_REDIS_TIMEOUT_MS` | `250` | Redis 命令超时（限流在关键路径上，必须短） |
| `PARALLAX_RATELIMIT_DEGRADED_COOLDOWN_SECONDS` | `30` | 降级后多久才重新尝试 Redis |
| `PARALLAX_RATELIMIT_EXPENSIVE_CAPACITY` | `10` | 提交审查的桶容量（次/窗口） |
| `PARALLAX_CONNECT_TIMEOUT_MS` / `PARALLAX_READ_TIMEOUT_MS` | `5000` / `30000` | 连接与响应头超时 |

## 测试

```bat
mvn -o test        :: 141 项单元测试（原有 116 + 云化档相关 25）；H2 MySQL 兼容模式；不需要 Docker / 中间件
                   :: 云化档两个服务另在 cloud/ 构建根：mvn -o -B test（36 项）
mvn -o -Pit verify :: 集成测试；Redis/RabbitMQ 由 Testcontainers 启动
                   :: MySQL IT 另需真实库：设置 PARALLAX_TEST_DB_URL 并加 -Dparallax.test.mysql=true
                   :: 缺失的 redis:7-alpine 会按需拉取；离线可先 docker pull
python tools/mutation_audit.py :: Java 关键策略变异门禁（临时副本，不修改工作树）
```

`ProxyIntegrationTest` 会**起一个真实的 HTTP 服务桩**当上游。
不 mock HTTP 的原因：这条链路上会坏的地方几乎都在 HTTP 层——协议协商、分块传输、
请求头透传、异步超时，把它们 mock 掉等于把最可能坏的那层换成"永不坏的实现"。

### 默认档为什么用 H2，以及这样做的代价

贡献者机器上不一定有 Docker；本机已安装，仍需先检查实际路径与缓存。如果整套测试都要求真实 MySQL，
本地就只能跑单元测试，集成测试会长期处于"只有 CI 知道"的状态。

代价必须说清楚：**H2 不能替代真实 MySQL 做验证**。它验证的是
"测试 schema 能被解析、JPA 映射与表结构一致、业务逻辑正确"，
而 MySQL 特有的行为（类型推导、`coalesce(sum(bigint))` 返回 DECIMAL、时区往返、
并发与隔离级别）一概没测到。所以另有 `MysqlPersistenceIT` 与 `RedisRateLimitIT`
跑真库。`gateway-it` 跑 Redis/RabbitMQ；`MysqlPersistenceIT` 需要显式开启
（`-Dparallax.test.mysql=true` + `PARALLAX_TEST_DB_URL`）。

Redis/RabbitMQ 的 IT 用 `disabledWithoutDocker = true`，本地无 Docker 时自动跳过；
`MysqlPersistenceIT` 由系统属性显式开启，不会误连本机库。

> 本机没有全局 Maven / JDK 21 时，用仓内便携工具链：
>
> ```bat
> set JAVA_HOME=%CD%\..\.toolchain\jdk
> set PATH=%JAVA_HOME%\bin;%CD%\..\.toolchain\maven\bin;%PATH%
> mvn -o -B test
> ```
>
> 详见 [../docs/OPERATIONS.md](../docs/OPERATIONS.md)。

MySQL 升级后需增加真实 MySQL 的迁移、锁和隔离测试；H2/历史 PG 结果不能代替。跳过的集成测试不得记为通过。


---

## 云化档（profile=cloud）与 Spring Cloud Alibaba 接入

默认独立档（`mysql` / `test` profile）行为完全不变；以 `SPRING_PROFILES_ACTIVE=mysql,cloud` 启动时启用云化档：

- 依赖：Spring Cloud Alibaba 2025.0.0.0（`nacos-discovery`、`nacos-config`）+ Spring Cloud 2025.0.3（`openfeign`、`loadbalancer`）+ `micrometer-tracing-bridge-brave`、`zipkin-reporter-brave`、`feign-micrometer`；不引入 Sentinel / Bus / Config Server / Eureka。
- 配置：`src/main/resources/application-cloud.yml`（Nacos 注册与配置导入、负载均衡关闭 SCA NacosLoadBalancer 用默认轮询并关闭缓存、Zipkin 端点、`parallax.edge.trust-token`）。基础 `application.yml` 中云组件默认关闭（`PARALLAX_NACOS_ENABLED=false`）。
- 新包 `dev.parallax.gateway.cloud`：
  - `ProxyAuthorizeService` + `ProxyInternalController`：一次 `authorize`（API Key/JWT/SecurityConfig 规则/配额/限流/touch 逐条镜像现有过滤器链，含与过滤器链一致性测试）与提交登记 `submissions/{attach,fail}` 内部端点（`X-Internal-Token`）。
  - `EdgeTrustFilter`：校验 `X-Parallax-Edge-Auth`（`PARALLAX_EDGE_TRUST_TOKEN`），匹配时写入 SecurityContext 并标记 `parallax.edge.preauthorized`，`ApiKeyAuthFilter`/`QuotaFilter`/`RateLimitFilter` 见到标记即跳过不重复查库；不匹配则原过滤器链照常（独立档与 116 项既有测试不变）。
  - `EngineWorkerClient` / `EngineMetaClient`（OpenFeign，`name=parallax-engine`，`contextId` 区分）；`WorkerHttpBridge` 在云化档经 `WorkerHttpBridge.viaFeign` 走 Feign+LB（独立档/测试仍直连固定 URL，状态映射不变）；`EngineInstanceResolver` 用 `LoadBalancerClient` 解析引擎实例，无实例回退 `upstream-base-url`。
  - `CloudStatusController`（`GET /api/v1/internal/cloud/status`，内部令牌）：实例 ID、运行标签、Nacos 实例列表、Feign 引擎元数据。
  - `TraceFilter` 用 ThreadLocal 持有权威 `X-Trace-Id`，避免 Brave 打开观测作用域时覆写 MDC 中 traceId；`ProxyController` SSE 改为逐块 flush。
- 测试：原有 116 项不动断言全绿；云化相关 25 项（授权矩阵、内部端点、信任边界/令牌轮换、共享代理合同、状态/热更新、实例解析、Feign 派发桥边界），共 141 项。
- 完整云化架构、多进程启动与冒烟见 [../cloud/README.md](../cloud/README.md)。
