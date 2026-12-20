package dev.parallax.gateway.cloud;

import java.time.Duration;
import java.time.Instant;
import java.util.Locale;
import java.util.Map;

import dev.parallax.gateway.auth.AuthPrincipal;
import dev.parallax.gateway.auth.JwtService;
import dev.parallax.gateway.config.ParallaxProperties;
import dev.parallax.gateway.identity.ApiCredential;
import dev.parallax.gateway.identity.ApiKeyService;
import dev.parallax.gateway.identity.QuotaService;
import dev.parallax.gateway.observability.ParallaxMetrics;
import dev.parallax.gateway.platform.PlatformIdentityService;
import dev.parallax.gateway.ratelimit.BucketSpec;
import dev.parallax.gateway.ratelimit.ResilientRateLimiter;

import io.jsonwebtoken.Claims;
import io.jsonwebtoken.JwtException;

import org.springframework.stereotype.Service;

/**
 * 边缘网关统一鉴权的一次性判定：逐条镜像 ApiKeyAuthFilter / JwtAuthFilter /
 * QuotaFilter / RateLimitFilter / SecurityConfig 的规则，并把配额与限流的扣减
 * 集中在这一次调用中完成（返回给网关后由下游信任头携带主体，不再重复查库）。
 */
@Service
public class ProxyAuthorizeService {

    public record AuthorizeRequest(
            String method,
            String path,
            String apiKey,
            String authorization,
            String remoteAddr,
            String forwardedFor,
            String realIp) {}

    public record AuthorizeResult(
            boolean allowed,
            Integer status,
            String error,
            Long retryAfterSeconds,
            String operator,
            String role,
            String credentialId,
            Map<String, Object> body) {}

    private final ParallaxProperties props;
    private final ApiKeyService apiKeys;
    private final JwtService jwtService;
    private final PlatformIdentityService users;
    private final QuotaService quotaService;
    private final ResilientRateLimiter rateLimiter;
    private final ParallaxMetrics metrics;

    public ProxyAuthorizeService(
            ParallaxProperties props,
            ApiKeyService apiKeys,
            JwtService jwtService,
            PlatformIdentityService users,
            QuotaService quotaService,
            ResilientRateLimiter rateLimiter,
            ParallaxMetrics metrics) {
        this.props = props;
        this.apiKeys = apiKeys;
        this.jwtService = jwtService;
        this.users = users;
        this.quotaService = quotaService;
        this.rateLimiter = rateLimiter;
        this.metrics = metrics;
    }

    public AuthorizeResult authorize(AuthorizeRequest request) {
        String method = request.method() == null ? "" : request.method().toUpperCase(Locale.ROOT);
        String path = request.path() == null ? "" : request.path();

        AuthPrincipal principal = null;
        ApiCredential apiCredential = null;

        // ① API Key（仅 identity.enabled 时生效）
        if (props.getIdentity().isEnabled() && request.apiKey() != null && !request.apiKey().isBlank()) {
            var resolved = apiKeys.resolve(request.apiKey().trim());
            if (resolved.isPresent()) {
                apiCredential = resolved.get();
                principal = ApiKeyService.principalOf(apiCredential);
            }
        }
        // ② JWT（仅在尚无认证主体时解析，与 JwtAuthFilter 的优先级一致）
        if (principal == null
                && request.authorization() != null
                && request.authorization().startsWith("Bearer ")) {
            try {
                Claims claims = jwtService.parse(request.authorization().substring(7).trim());
                if (JwtService.TYPE_ACCESS.equals(claims.get(JwtService.CLAIM_TYPE, String.class))) {
                    String role = claims.get("role", String.class);
                    String userId = claims.get("user_id", String.class);
                    if (userId != null) {
                        if (!path.startsWith("/api/v1/platform/")) {
                            return deny(403, "Use project-scoped platform endpoints");
                        }
                        var user = users.activeUser(userId);
                        principal = new AuthPrincipal(
                                user.username(), AuthPrincipal.ROLE_VIEWER, null, user.id());
                    } else {
                        principal = new AuthPrincipal(
                                claims.getSubject(),
                                role == null ? AuthPrincipal.ROLE_VIEWER : role);
                    }
                }
            } catch (JwtException | IllegalArgumentException
                    | dev.parallax.gateway.common.ApiException ignored) {
                // 无效令牌保持匿名，由下面的 SecurityConfig 规则决定是否 401
            }
        }

        // ③ SecurityConfig 等价规则
        if (props.getGateway().isRequireAuth() && !isPermitPath(method, path)) {
            if (isRepairsPath(path)) {
                if (principal == null || !AuthPrincipal.ROLE_ADMIN.equals(principal.role())) {
                    return deny(403, "需要管理员权限");
                }
            } else if (principal == null) {
                return deny(401, "未提供有效的访问令牌");
            }
        }

        // ④ 配额（与 QuotaFilter 一致：identity.enabled、POST /api/v1/audits、凭据主体）
        Instant now = Instant.now();
        if (props.getIdentity().isEnabled()
                && "POST".equals(method)
                && "/api/v1/audits".equals(path)
                && principal != null
                && principal.hasCredential()) {
            QuotaService.Decision decision;
            try {
                decision = quotaService.check(principal.credentialId(), now);
            } catch (dev.parallax.gateway.common.ApiException ex) {
                return deny(ex.getStatus().value(), ex.getMessage());
            }
            if (!decision.allowed()) {
                metrics.quotaRejected(decision.metric());
                Long retryAfter = null;
                if (decision.resetsAt() != null) {
                    retryAfter = Math.max(1, Duration.between(now, decision.resetsAt()).toSeconds());
                }
                return new AuthorizeResult(
                        false, 429, "额度已用尽，请稍后再试或申请提高配额", retryAfter,
                        null, null, null, decision.asBody());
            }
        }

        // ⑤ 限流（与 RateLimitFilter 同一键规则与文案）
        if (props.getRatelimit().isEnabled() && path.startsWith("/api/")) {
            boolean expensive = isExpensive(method, path);
            String subject = principal == null ? "anon" : String.valueOf(principal);
            String bucketKey = (expensive ? "audit:" : "api:") + clientIp(request) + ":" + subject;
            BucketSpec spec = expensive
                    ? new BucketSpec(
                            props.getRatelimit().getExpensiveCapacity(),
                            Duration.ofSeconds(props.getRatelimit().getExpensiveWindowSeconds()))
                    : new BucketSpec(
                            props.getRatelimit().getDefaultCapacity(),
                            Duration.ofSeconds(props.getRatelimit().getDefaultWindowSeconds()));
            if (!rateLimiter.tryConsume(bucketKey, spec)) {
                return deny(
                        429,
                        expensive ? "提交审查过于频繁，请稍后再试" : "请求过于频繁，请稍后再试");
            }
        }

        // ⑥ API Key 的 last_used_at 更新（与 ApiKeyAuthFilter 一致）
        if (apiCredential != null) {
            apiKeys.touch(apiCredential);
        }

        return new AuthorizeResult(
                true,
                null,
                null,
                null,
                principal == null ? null : principal.subject(),
                principal == null ? null : principal.role(),
                principal == null ? null : principal.credentialId(),
                null);
    }

    private static AuthorizeResult deny(int status, String error) {
        return new AuthorizeResult(false, status, error, null, null, null, null, null);
    }

    private static boolean isPermitPath(String method, String path) {
        boolean healthProbe = "GET".equals(method) && (path.equals("/health") || path.equals("/ready"));
        return healthProbe
                || matchesPrefix(path, "/actuator/health")
                || path.equals("/actuator/info")
                || matchesPrefix(path, "/api/v1/auth")
                || matchesPrefix(path, "/api/v1/platform/webhooks")
                || matchesPrefix(path, "/api/v1/platform/shares");
    }

    private static boolean matchesPrefix(String path, String base) {
        return path.equals(base) || path.startsWith(base + "/");
    }

    private static boolean isRepairsPath(String path) {
        return path.matches("/api/v1/audits/[^/]+/repairs(/.*)?");
    }

    private static boolean isExpensive(String method, String path) {
        return ("/api/v1/audits".equals(path)
                        || path.matches("/api/v1/audits/[A-Za-z0-9_-]+/repairs(/.*)?"))
                && "POST".equals(method);
    }

    private static String clientIp(AuthorizeRequest request) {
        String forwarded = request.forwardedFor();
        if (forwarded != null && !forwarded.isBlank()) {
            return forwarded.split(",")[0].trim();
        }
        String realIp = request.realIp();
        if (realIp != null && !realIp.isBlank()) {
            return realIp.trim();
        }
        return request.remoteAddr() == null ? "" : request.remoteAddr();
    }
}
