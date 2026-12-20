package dev.parallax.edge;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.cloud.client.loadbalancer.DefaultRequest;
import org.springframework.cloud.client.loadbalancer.DefaultRequestContext;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.cloud.loadbalancer.core.ReactorServiceInstanceLoadBalancer;
import org.springframework.cloud.loadbalancer.support.LoadBalancerClientFactory;
import org.springframework.core.Ordered;
import org.springframework.core.io.buffer.DataBuffer;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.MediaType;
import org.springframework.http.server.reactive.ServerHttpRequest;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ServerWebExchange;

import com.fasterxml.jackson.databind.ObjectMapper;

import reactor.core.publisher.Mono;

/**
 * 网关统一鉴权（一次授权）：
 *
 * <p>每个路由请求先调用平台的 {@code POST /api/v1/internal/proxy/authorize}，由平台在同一个
 * 与数据库同源的位置完成：API Key/JWT 解析、require-auth 与角色规则、配额校验、限流扣减、
 * 凭据 last_used 更新。网关只按返回结果放行/拒绝；放行时剥离客户端可能伪造的身份头，
 * 再注入内部信任头（{@code X-Parallax-Edge-Auth} + 主体头），下游平台与 audit-proxy
 * 校验信任令牌后直接信任，不再重复查库。
 *
 * <p>负载均衡只选一次：本过滤器用 Spring Cloud LoadBalancer 选出平台实例，授权调用直连该实例，
 * 并把选中实例记到 exchange 属性里；随后 {@link PlatformStickyRouteFilter} 把平台路由的
 * {@code lb://parallax-platform} URL 改写成同一实例，避免路由阶段再选一次把轮询计数打乱。
 *
 * <p>失败关闭（fail closed）：授权端点不可达时返回 503，而不是放行；下游路由异常不在这里吞掉，
 * 交给路由级 CircuitBreaker 与 fallback 处理。
 */
@Component
public class EdgeAuthorizationFilter implements GlobalFilter, Ordered {

    public static final String EDGE_AUTH_HEADER = "X-Parallax-Edge-Auth";
    public static final String OPERATOR_HEADER = "X-Parallax-Operator";
    public static final String CREDENTIAL_HEADER = "X-Parallax-Credential-Id";
    public static final String ROLE_HEADER = "X-Parallax-Role";
    public static final String API_KEY_HEADER = "X-API-Key";
    /** 本次请求授权时选中的平台实例基础 URI（供 PlatformStickyRouteFilter 复用）。 */
    public static final String CHOSEN_PLATFORM_URI_ATTR = "parallax.edge.chosenPlatformUri";

    private static final Logger log = LoggerFactory.getLogger(EdgeAuthorizationFilter.class);

    public record AuthorizeRequest(
            String method,
            String path,
            String apiKey,
            String authorization,
            String remoteAddr,
            String forwardedFor,
            String realIp) {}

    public record AuthorizeResponse(
            boolean allowed,
            Integer status,
            String error,
            Long retryAfterSeconds,
            String operator,
            String role,
            String credentialId,
            Map<String, Object> body) {}

    private final WebClient client;
    private final LoadBalancerClientFactory loadBalancerClientFactory;
    private final ObjectMapper mapper;
    private final String platformService;
    private final String internalToken;
    private final String trustToken;
    private final Duration timeout;

    public EdgeAuthorizationFilter(
            LoadBalancerClientFactory loadBalancerClientFactory,
            ObjectMapper mapper,
            @Value("${parallax.edge.platform-service:parallax-platform}") String platformService,
            @Value("${parallax.gateway.internal-token:}") String internalToken,
            @Value("${parallax.edge.trust-token:}") String trustToken,
            @Value("${parallax.edge.authorize-timeout-ms:2000}") long timeoutMs) {
        this.client = WebClient.builder().build();
        this.loadBalancerClientFactory = loadBalancerClientFactory;
        this.mapper = mapper;
        this.platformService = platformService;
        this.internalToken = internalToken;
        this.trustToken = trustToken;
        this.timeout = Duration.ofMillis(Math.max(100, timeoutMs));
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        String path = exchange.getRequest().getPath().value();
        if (path.startsWith("/actuator") || path.startsWith("/fallback") || path.equals("/error")) {
            return chain.filter(exchange);
        }
        ServerHttpRequest req = exchange.getRequest();
        HttpHeaders headers = req.getHeaders();
        String remoteAddr = "";
        if (req.getRemoteAddress() != null && req.getRemoteAddress().getAddress() != null) {
            remoteAddr = req.getRemoteAddress().getAddress().getHostAddress();
        }
        AuthorizeRequest body = new AuthorizeRequest(
                req.getMethod().name(),
                path,
                headers.getFirst(API_KEY_HEADER),
                headers.getFirst(HttpHeaders.AUTHORIZATION),
                remoteAddr,
                headers.getFirst("X-Forwarded-For"),
                headers.getFirst("X-Real-IP"));

        Mono<Optional<ServiceInstance>> chosen = choose(platformService)
                .map(Optional::of)
                .defaultIfEmpty(Optional.empty());
        return chosen.flatMap(choice -> {
            ServiceInstance instance = choice.orElse(null);
            if (instance == null) {
                log.warn("平台服务无可用实例");
                return deny(exchange, 503, "平台服务暂时不可用，请稍后重试", null, null);
            }
            String baseUri = instance.getUri().toString();
            Mono<AuthorizeResponse> authorize = client.post()
                    .uri(baseUri + "/api/v1/internal/proxy/authorize")
                    .header("X-Internal-Token", nullToEmpty(internalToken))
                    .contentType(MediaType.APPLICATION_JSON)
                    .bodyValue(body)
                    .retrieve()
                    .bodyToMono(AuthorizeResponse.class)
                    .timeout(timeout)
                    .onErrorResume(ex -> {
                        log.warn("authorize 调用失败：{}", ex.toString());
                        return Mono.just(new AuthorizeResponse(
                                false, 503, "平台服务暂时不可用，请稍后重试", null, null, null, null, null));
                    });
            return authorize.flatMap(result -> onResult(exchange, req, chain, result, baseUri));
        });
    }

    private Mono<Void> onResult(
            ServerWebExchange exchange,
            ServerHttpRequest req,
            GatewayFilterChain chain,
            AuthorizeResponse result,
            String chosenPlatformBaseUri) {
        if (result == null) {
            return deny(exchange, 503, "平台服务暂时不可用，请稍后重试", null, null);
        }
        if (!result.allowed()) {
            int status = result.status() == null ? 403 : result.status();
            return deny(exchange, status, result.error(), result.retryAfterSeconds(), result.body());
        }
        exchange.getAttributes().put(CHOSEN_PLATFORM_URI_ATTR, chosenPlatformBaseUri);
        // 响应头带出本次选中的平台实例（用于冒烟校验 LB 轮询 / 故障切换；不泄露凭据）
        exchange.getResponse().getHeaders().set("X-Parallax-Platform-Instance", chosenPlatformBaseUri);
        ServerHttpRequest mutated = req.mutate().headers(h -> {
            h.remove(EDGE_AUTH_HEADER);
            h.remove(OPERATOR_HEADER);
            h.remove(CREDENTIAL_HEADER);
            h.remove(ROLE_HEADER);
            if (trustToken != null && !trustToken.isBlank()) {
                h.set(EDGE_AUTH_HEADER, trustToken);
            }
            if (result.operator() != null && !result.operator().isBlank()) {
                h.set(OPERATOR_HEADER, URLEncoder.encode(result.operator(), StandardCharsets.UTF_8));
            }
            if (result.credentialId() != null && !result.credentialId().isBlank()) {
                h.set(CREDENTIAL_HEADER, result.credentialId());
            }
            if (result.role() != null && !result.role().isBlank()) {
                h.set(ROLE_HEADER, result.role());
            }
        }).build();
        // 下游路由异常在此之后抛出，交给路由级 CircuitBreaker/fallback 处理
        return chain.filter(exchange.mutate().request(mutated).build());
    }

    private Mono<ServiceInstance> choose(String serviceId) {
        ReactorServiceInstanceLoadBalancer balancer =
                loadBalancerClientFactory.getInstance(serviceId, ReactorServiceInstanceLoadBalancer.class);
        if (balancer == null) {
            return Mono.empty();
        }
        return balancer.choose(new DefaultRequest<>(new DefaultRequestContext()))
                .filter(response -> response.hasServer())
                .map(response -> response.getServer());
    }

    private Mono<Void> deny(
            ServerWebExchange exchange,
            int status,
            String error,
            Long retryAfterSeconds,
            Map<String, Object> details) {
        Map<String, Object> payload;
        if (details != null && !details.isEmpty()) {
            payload = details;
        } else {
            payload = new LinkedHashMap<>();
            payload.put("success", false);
            payload.put("error", error == null || error.isBlank() ? "未提供有效的访问令牌" : error);
        }
        byte[] bytes;
        try {
            bytes = mapper.writeValueAsBytes(payload);
        } catch (Exception ex) {
            bytes = "{\"success\":false,\"error\":\"forbidden\"}".getBytes(StandardCharsets.UTF_8);
        }
        var response = exchange.getResponse();
        response.setStatusCode(HttpStatusCode.valueOf(status));
        response.getHeaders().setContentType(MediaType.APPLICATION_JSON);
        if (retryAfterSeconds != null && retryAfterSeconds > 0) {
            response.getHeaders().set(HttpHeaders.RETRY_AFTER, Long.toString(retryAfterSeconds));
        }
        DataBuffer buffer = response.bufferFactory().wrap(bytes);
        return response.writeWith(Mono.just(buffer));
    }

    private static String nullToEmpty(String value) {
        return value == null ? "" : value;
    }

    @Override
    public int getOrder() {
        // 必须在路由过滤器（RequestRateLimiter 等）之前，保证信任头已注入、限流键能读到调用方
        return Ordered.HIGHEST_PRECEDENCE + 10;
    }
}
