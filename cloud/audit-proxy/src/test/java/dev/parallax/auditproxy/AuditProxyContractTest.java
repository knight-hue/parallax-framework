package dev.parallax.auditproxy;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.regex.Pattern;

import org.junit.jupiter.api.Test;

/** 与平台内置 ProxyController 的白名单契约一致（改上游路由时同步两边）。 */
class AuditProxyContractTest {

    private final Pattern allowed = Pattern.compile(AuditProxyService.whitelistPattern());

    @Test
    void whitelistMatchesLegacyProxyContract() {
        for (String ok : new String[] {
                "/health", "/ready", "/api/v1/meta",
                "/api/v1/audits", "/api/v1/audits/demo",
                "/api/v1/audits/demo/events", "/api/v1/audits/demo/result",
                "/api/v1/audits/demo/report", "/api/v1/audits/demo/receipts",
                "/api/v1/audits/demo/repairs",
                "/api/v1/audits/demo/repairs/0123456789abcdef0123456789abcdef",
                "/api/v1/audits/demo/repairs/0123456789abcdef0123456789abcdef/approve"}) {
            assertThat(allowed.matcher(ok).matches()).as(ok).isTrue();
        }
        for (String bad : new String[] {
                "/api/v1/platform/me", "/api/v1/audits/demo/unknown",
                "/api/v1/audits/demo/events/extra", "/api/v1/audits/bad id",
                "/api/v1/audits/demo/repairs/not-a-hex-id"}) {
            assertThat(allowed.matcher(bad).matches()).as(bad).isFalse();
        }
    }
}
