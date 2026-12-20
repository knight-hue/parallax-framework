package dev.parallax.gateway.cloud;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

import dev.parallax.gateway.auth.JwtService;
import dev.parallax.gateway.config.ParallaxProperties;
import dev.parallax.gateway.identity.ApiKeyService;
import dev.parallax.gateway.identity.QuotaPolicy;
import dev.parallax.gateway.identity.QuotaPolicyRepository;

/**
 * 一次授权判定的规则矩阵：逐条对齐 ApiKeyAuthFilter / JwtAuthFilter / QuotaFilter /
 * RateLimitFilter / SecurityConfig 的行为与错误文案。
 */
@SpringBootTest(properties = {
        "parallax.jwt.secret=0123456789abcdef0123456789abcdef",
        "parallax.gateway.require-auth=false"
})
@ActiveProfiles("test")
class ProxyAuthorizeServiceTest {

    @Autowired
    private ProxyAuthorizeService service;
    @Autowired
    private ParallaxProperties props;
    @Autowired
    private ApiKeyService apiKeys;
    @Autowired
    private JwtService jwtService;
    @Autowired
    private QuotaPolicyRepository policies;

    private boolean originalRequireAuth;
    private int originalDefaultCapacity;
    private int originalExpensiveCapacity;

    @BeforeEach
    void remember() {
        originalRequireAuth = props.getGateway().isRequireAuth();
        originalDefaultCapacity = props.getRatelimit().getDefaultCapacity();
        originalExpensiveCapacity = props.getRatelimit().getExpensiveCapacity();
    }

    @AfterEach
    void restore() {
        props.getGateway().setRequireAuth(originalRequireAuth);
        props.getRatelimit().setDefaultCapacity(originalDefaultCapacity);
        props.getRatelimit().setExpensiveCapacity(originalExpensiveCapacity);
    }

    private static ProxyAuthorizeService.AuthorizeRequest req(
            String method, String path, String apiKey, String authorization, String remote) {
        return new ProxyAuthorizeService.AuthorizeRequest(
                method, path, apiKey, authorization, remote, null, null);
    }

    @Test
    void requireAuthFalseAllowsAnonymous() {
        props.getGateway().setRequireAuth(false);

        var result = service.authorize(req("GET", "/api/v1/meta", null, null, "10.0.0.1"));

        assertThat(result.allowed()).isTrue();
        assertThat(result.operator()).isNull();
        assertThat(result.status()).isNull();
    }

    @Test
    void apiKeyValidResolvesPrincipalAndInvalidFallsTo401WhenAuthRequired() {
        props.getGateway().setRequireAuth(true);
        apiKeys.ensureDefaultPolicy("wide-authz", 100, 10_000_000L, 100_000_000L);
        var issued = apiKeys.issue("ci-bot", "ADMIN", "wide-authz");

        var allowed = service.authorize(
                req("GET", "/api/v1/credentials", issued.plaintextKey(), null, "10.0.0.2"));
        assertThat(allowed.allowed()).isTrue();
        assertThat(allowed.operator()).isEqualTo("ci-bot");
        assertThat(allowed.role()).isEqualTo("ADMIN");
        assertThat(allowed.credentialId()).isEqualTo(issued.credential().getId());

        var invalid = service.authorize(
                req("GET", "/api/v1/credentials", "plx_not-a-real-key", null, "10.0.0.2"));
        assertThat(invalid.allowed()).isFalse();
        assertThat(invalid.status()).isEqualTo(401);
        assertThat(invalid.error()).isEqualTo("未提供有效的访问令牌");
    }

    @Test
    void jwtRulesMirrorSecurityConfig() {
        props.getGateway().setRequireAuth(true);
        String admin = jwtService.issueAccessToken("admin", "ADMIN");
        String viewer = jwtService.issueAccessToken("viewer", "VIEWER");

        var adminRead = service.authorize(
                req("GET", "/api/v1/credentials", null, "Bearer " + admin, "10.0.0.3"));
        assertThat(adminRead.allowed()).isTrue();
        assertThat(adminRead.operator()).isEqualTo("admin");
        assertThat(adminRead.role()).isEqualTo("ADMIN");
        assertThat(adminRead.credentialId()).isNull();

        var viewerRepair = service.authorize(
                req("POST", "/api/v1/audits/demo/repairs", null, "Bearer " + viewer, "10.0.0.3"));
        assertThat(viewerRepair.allowed()).isFalse();
        assertThat(viewerRepair.status()).isEqualTo(403);
        assertThat(viewerRepair.error()).isEqualTo("需要管理员权限");

        var adminRepair = service.authorize(
                req("POST", "/api/v1/audits/demo/repairs", null, "Bearer " + admin, "10.0.0.3"));
        assertThat(adminRepair.allowed()).isTrue();

        var invalidJwt = service.authorize(
                req("GET", "/api/v1/credentials", null, "Bearer not.a.jwt", "10.0.0.3"));
        assertThat(invalidJwt.allowed()).isFalse();
        assertThat(invalidJwt.status()).isEqualTo(401);
        assertThat(invalidJwt.error()).isEqualTo("未提供有效的访问令牌");

        // 用户令牌（带 user_id）只允许平台路径；非平台路径 403
        String userToken = jwtService.issueUserToken("u-1", "alice");
        var userOnAudit = service.authorize(
                req("GET", "/api/v1/audits/demo", null, "Bearer " + userToken, "10.0.0.3"));
        assertThat(userOnAudit.allowed()).isFalse();
        assertThat(userOnAudit.status()).isEqualTo(403);
        assertThat(userOnAudit.error()).isEqualTo("Use project-scoped platform endpoints");

        // 平台路径会 live 查用户；用户不存在/被禁用 → 匿名 → 401
        var userOnPlatform = service.authorize(
                req("GET", "/api/v1/platform/me", null, "Bearer " + userToken, "10.0.0.3"));
        assertThat(userOnPlatform.allowed()).isFalse();
        assertThat(userOnPlatform.status()).isEqualTo(401);
    }

    @Test
    void permitPathsDoNotRequireAuth() {
        props.getGateway().setRequireAuth(true);
        for (String[] item : new String[][] {
                {"POST", "/api/v1/auth/token"},
                {"POST", "/api/v1/platform/webhooks/github"},
                {"GET", "/api/v1/platform/shares/abc"},
                {"GET", "/health"},
                {"GET", "/ready"},
                {"GET", "/actuator/health/liveness"}}) {
            var result = service.authorize(req(item[0], item[1], null, null, "10.0.0.4"));
            assertThat(result.allowed()).as(item[1]).isTrue();
        }
        // 内部端点不再作为免认证路径，且健康检查只允许 GET
        var internal = service.authorize(req("GET", "/api/v1/internal/cloud/status", null, null, "10.0.0.4"));
        assertThat(internal.allowed()).isFalse();
        assertThat(internal.status()).isEqualTo(401);
        var healthPost = service.authorize(req("POST", "/health", null, null, "10.0.0.4"));
        assertThat(healthPost.allowed()).isFalse();
        assertThat(healthPost.status()).isEqualTo(401);
    }

    @Test
    void quotaDeniedReturnsStructuredBodyAndRetryAfter() {
        props.getGateway().setRequireAuth(false);
        policies.save(new QuotaPolicy("zero-runs-authz", 0, 10_000_000L, 100_000_000L));
        var issued = apiKeys.issue("quota-user", "ADMIN", "zero-runs-authz");

        var result = service.authorize(req(
                "POST", "/api/v1/audits", issued.plaintextKey(), null, "10.0.0.5"));

        assertThat(result.allowed()).isFalse();
        assertThat(result.status()).isEqualTo(429);
        assertThat(result.error()).contains("额度已用尽");
        assertThat(result.retryAfterSeconds()).isNotNull().isPositive();
        assertThat(result.body()).isNotNull();
        assertThat(result.body()).containsEntry("success", false);
        assertThat(result.body()).containsKey("quota");
        assertThat(String.valueOf(result.body().get("error"))).contains("额度已用尽");
    }

    @Test
    void rateLimitMessagesMatchFilterAndUseSeparateBuckets() {
        props.getGateway().setRequireAuth(false);
        props.getRatelimit().setDefaultCapacity(2);
        props.getRatelimit().setExpensiveCapacity(1);

        assertThat(service.authorize(req("GET", "/api/v1/meta", null, null, "10.0.0.6")).allowed())
                .isTrue();
        assertThat(service.authorize(req("GET", "/api/v1/meta", null, null, "10.0.0.6")).allowed())
                .isTrue();
        var limited = service.authorize(req("GET", "/api/v1/meta", null, null, "10.0.0.6"));
        assertThat(limited.allowed()).isFalse();
        assertThat(limited.status()).isEqualTo(429);
        assertThat(limited.error()).isEqualTo("请求过于频繁，请稍后再试");

        String admin = jwtService.issueAccessToken("admin", "ADMIN");
        assertThat(service.authorize(req(
                        "POST", "/api/v1/audits", null, "Bearer " + admin, "10.0.0.7")).allowed())
                .isTrue();
        var expensiveLimited = service.authorize(req(
                "POST", "/api/v1/audits", null, "Bearer " + admin, "10.0.0.7"));
        assertThat(expensiveLimited.allowed()).isFalse();
        assertThat(expensiveLimited.status()).isEqualTo(429);
        assertThat(expensiveLimited.error()).isEqualTo("提交审查过于频繁，请稍后再试");
    }
}
