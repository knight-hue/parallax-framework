package dev.parallax.auditproxy;

import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Map;

import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.cloud.client.loadbalancer.LoadBalancerClient;
import org.springframework.stereotype.Service;

import io.github.resilience4j.circuitbreaker.annotation.CircuitBreaker;
import io.github.resilience4j.retry.annotation.Retry;

/**
 * 转发到 Python 引擎：经 Nacos 注册表 + Spring Cloud LoadBalancer 选实例（无实例回退静态地址），
 * 强制 HTTP/1.1（uvicorn 不支持 h2c 升级），响应体不缓冲（SSE 必须流式），
 * 幂等请求才允许连接失败重试，非幂等 POST 绝不重试。
 */
@Service
public class EngineForwarder {

    private final ObjectProvider<LoadBalancerClient> loadBalancer;
    private final String engineService;
    private final String fallbackBaseUrl;
    private final int readTimeoutMs;
    private final String internalToken;
    private final HttpClient httpClient;

    public EngineForwarder(
            ObjectProvider<LoadBalancerClient> loadBalancer,
            @Value("${parallax.engine.service-name:parallax-engine}") String engineService,
            @Value("${parallax.gateway.upstream-base-url:http://127.0.0.1:8000}") String fallbackBaseUrl,
            @Value("${parallax.gateway.connect-timeout-ms:5000}") int connectTimeoutMs,
            @Value("${parallax.gateway.read-timeout-ms:30000}") int readTimeoutMs,
            @Value("${parallax.gateway.internal-token:}") String internalToken) {
        this.loadBalancer = loadBalancer;
        this.engineService = engineService;
        this.fallbackBaseUrl = fallbackBaseUrl;
        this.readTimeoutMs = readTimeoutMs;
        this.internalToken = internalToken == null ? "" : internalToken;
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofMillis(Math.max(100, connectTimeoutMs)))
                .followRedirects(HttpClient.Redirect.NORMAL)
                .build();
    }

    /** 幂等请求（GET / HEAD）：允许连接阶段失败后换实例重试。 */
    @CircuitBreaker(name = "upstream")
    @Retry(name = "upstreamRead")
    public UpstreamResponse sendIdempotent(
            String method, String path, String query, Map<String, String> headers)
            throws IOException, InterruptedException {
        return send(method, path, query, headers, null);
    }

    /** 非幂等请求（POST / DELETE）：熔断保护生效，但不重试。 */
    @CircuitBreaker(name = "upstream")
    public UpstreamResponse sendNonIdempotent(
            String method, String path, String query, Map<String, String> headers, byte[] body)
            throws IOException, InterruptedException {
        return send(method, path, query, headers, body);
    }

    private UpstreamResponse send(
            String method, String path, String query, Map<String, String> headers, byte[] body)
            throws IOException, InterruptedException {
        String baseUrl = resolveBaseUrl();
        if (baseUrl == null || baseUrl.isBlank()) {
            throw new IOException("上游地址未配置（PARALLAX_UPSTREAM_URL）");
        }
        String url = trimTrailingSlash(baseUrl) + path
                + (query == null || query.isBlank() ? "" : "?" + query);
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create(url))
                .timeout(path.contains("/repairs")
                        ? Duration.ofMinutes(5)
                        : Duration.ofMillis(Math.max(100, readTimeoutMs)))
                .header("Accept", "text/event-stream, application/json");

        copyHeader(headers, builder, "X-Trace-Id");
        if (!internalToken.isBlank()) {
            builder.header("X-Internal-Token", internalToken);
        }
        copyHeader(headers, builder, "X-Parallax-Operator");
        copyHeader(headers, builder, "X-Parallax-Credential-Id");
        copyHeader(headers, builder, "Last-Event-ID");
        copyHeader(headers, builder, "traceparent");

        HttpRequest.BodyPublisher publisher = body == null
                ? HttpRequest.BodyPublishers.noBody()
                : HttpRequest.BodyPublishers.ofByteArray(body);
        if (body != null) {
            builder.header("Content-Type", "application/json");
        }
        builder.method(method, publisher);

        HttpResponse<InputStream> response =
                httpClient.send(builder.build(), HttpResponse.BodyHandlers.ofInputStream());
        return new UpstreamResponse(response.statusCode(), response.headers(), response.body());
    }

    private static void copyHeader(Map<String, String> headers, HttpRequest.Builder builder, String name) {
        String value = headers.get(name);
        if (value != null && !value.isBlank()) {
            builder.header(name, value);
        }
    }

    private String resolveBaseUrl() {
        LoadBalancerClient client = loadBalancer.getIfAvailable();
        if (client != null) {
            try {
                ServiceInstance instance = client.choose(engineService);
                if (instance != null && instance.getUri() != null) {
                    return instance.getUri().toString();
                }
            } catch (RuntimeException ignored) {
                // 注册表不可用时回退静态地址
            }
        }
        return fallbackBaseUrl;
    }

    private static String trimTrailingSlash(String value) {
        return value.endsWith("/") ? value.substring(0, value.length() - 1) : value;
    }
}
