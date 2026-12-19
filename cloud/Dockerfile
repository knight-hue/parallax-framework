# syntax=docker/dockerfile:1
#
# Parallax 云化档镜像（edge-gateway / audit-proxy 共用）。
# 用法：在仓库根目录执行
#   docker build -f cloud/Dockerfile --build-arg MODULE=edge-gateway -t parallax-edge:0.1.0 cloud
#   docker build -f cloud/Dockerfile --build-arg MODULE=audit-proxy -t parallax-audit-proxy:0.1.0 cloud
#
# 未在本机 Docker 中实际构建验收（仅做 compose 配置校验），见 eval/java-platform/spring-cloud.json。

FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
ARG MODULE=edge-gateway
COPY pom.xml ./
COPY edge-gateway/pom.xml edge-gateway/pom.xml
COPY audit-proxy/pom.xml audit-proxy/pom.xml
# 先只拷 pom 预热依赖层
RUN mvn -B -q -pl ${MODULE} -am dependency:go-offline
COPY edge-gateway/src edge-gateway/src
COPY audit-proxy/src audit-proxy/src
RUN mvn -B -q -pl ${MODULE} -am package -DskipTests

FROM eclipse-temurin:21-jre-alpine AS runner
WORKDIR /app
ARG MODULE=edge-gateway
RUN addgroup -S parallax && adduser -S parallax -G parallax
COPY --from=build --chown=parallax:parallax /build/${MODULE}/target/*.jar app.jar

USER parallax
# edge 默认 8080；audit-proxy 默认 8083（compose 中通过 healthcheck 覆盖端口）
EXPOSE 8080 8083

ENV JAVA_OPTS="-XX:MaxRAMPercentage=70 -XX:+UseSerialGC"

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
  CMD wget -qO- "http://127.0.0.1:${HEALTH_PORT:-8080}/actuator/health/liveness" >/dev/null 2>&1 || exit 1

ENTRYPOINT ["sh", "-c", "exec java $JAVA_OPTS -jar app.jar"]
