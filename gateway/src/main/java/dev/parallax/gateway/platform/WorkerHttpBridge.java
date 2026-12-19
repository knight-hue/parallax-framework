package dev.parallax.gateway.platform;

import java.net.URI;
import java.time.Instant;

import dev.parallax.gateway.cloud.CloudTrace;
import dev.parallax.gateway.cloud.EngineWorkerClient;
import dev.parallax.gateway.task.WorkerProtocol;

import feign.Client;
import feign.Feign;
import feign.codec.Encoder;
import feign.FeignException;
import feign.Headers;
import feign.RequestLine;
import feign.RetryableException;
import feign.Retryer;

/**
 * 固定 worker 端点的调用桥（绝不接受来自消息的 URL 或路径）。
 *
 * <p>实现改为 OpenFeign：独立档/测试用 Feign 直连固定地址；云化档（{@link #viaFeign}）
 * 使用带 Nacos 负载均衡的 {@link EngineWorkerClient}。对外签名与状态映射保持不变：
 * 2xx/409/410 → ACK；429/5xx/连接失败 → RETRY；其它 4xx/非法消息 → DEAD_LETTER；
 * 已过期的 DISPATCH 直接 ACK。
 */
public final class WorkerHttpBridge {

    public enum Delivery { ACK, RETRY, DEAD_LETTER }

    /** 直连模式下的 Feign 声明式接口（单参数视为请求体，Encoder.Default 原样发送字符串）。 */
    interface EngineApi {
        @RequestLine("POST /api/v1/platform-worker/execute")
        @Headers("Content-Type: application/json")
        void execute(String payload);

        @RequestLine("POST /api/v1/platform-worker/cancel")
        @Headers("Content-Type: application/json")
        void cancel(String payload);
    }

    @FunctionalInterface
    private interface Sender {
        void send(String kind, String payload);
    }

    private final Sender sender;

    /** 直连固定 worker 地址（独立档、既有测试、RabbitDispatchIT）。 */
    public WorkerHttpBridge(String base, String token) {
        URI uri = URI.create(base);
        if (!("http".equals(uri.getScheme()) || "https".equals(uri.getScheme()))
                || uri.getHost() == null
                || uri.getRawUserInfo() != null
                || uri.getRawQuery() != null
                || uri.getRawFragment() != null
                || token == null
                || token.isBlank()) {
            throw new IllegalArgumentException("Explicit worker endpoint and internal token are required");
        }
        String root = base.replaceAll("/+$", "");
        EngineApi api = Feign.builder()
                .client(new Client.Default(null, null))
                .retryer(Retryer.NEVER_RETRY)
                .encoder(new Encoder.Default())
                .requestInterceptor(template -> {
                    template.header("X-Internal-Token", token);
                    template.header("X-Trace-Id", CloudTrace.current());
                })
                .target(EngineApi.class, root);
        this.sender = (kind, payload) -> {
            if ("DISPATCH".equals(kind)) {
                api.execute(payload);
            } else {
                api.cancel(payload);
            }
        };
    }

    private WorkerHttpBridge(EngineWorkerClient client) {
        this.sender = (kind, payload) -> {
            if ("DISPATCH".equals(kind)) {
                client.execute(payload);
            } else {
                client.cancel(payload);
            }
        };
    }

    /** 云化档：通过 OpenFeign + Spring Cloud LoadBalancer（Nacos 注册表）调用引擎实例。 */
    public static WorkerHttpBridge viaFeign(EngineWorkerClient client) {
        if (client == null) {
            throw new IllegalArgumentException("EngineWorkerClient is required");
        }
        return new WorkerHttpBridge(client);
    }

    public Delivery deliver(String kind, String payload) throws InterruptedException {
        dev.parallax.gateway.task.WorkerTask task;
        try {
            task = WorkerProtocol.readTask(payload);
        } catch (java.io.IOException | IllegalArgumentException ex) {
            return Delivery.DEAD_LETTER;
        }
        try {
            if (kind.equals("DISPATCH")) {
                if (!task.deadline().isAfter(Instant.now())) {
                    return Delivery.ACK;
                }
            } else if (!kind.equals("CANCEL")) {
                return Delivery.DEAD_LETTER;
            }
            sender.send(kind, payload);
            return Delivery.ACK;
        } catch (RetryableException ex) {
            return Delivery.RETRY;
        } catch (FeignException ex) {
            int status = ex.status();
            if ((status >= 200 && status < 300) || status == 409 || status == 410) {
                return Delivery.ACK;
            }
            if (status == 429 || status >= 500 || status <= 0) {
                return Delivery.RETRY;
            }
            return Delivery.DEAD_LETTER;
        } catch (IllegalArgumentException ex) {
            return Delivery.DEAD_LETTER;
        } catch (RuntimeException ex) {
            return Delivery.RETRY;
        }
    }

    /** 调度线程上没有 Web 请求的 MDC，缺 traceId 时生成一个，保证下游日志仍能串联。 */
    static String traceId() {
        return CloudTrace.current();
    }
}
