package dev.parallax.auditproxy;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import com.fasterxml.jackson.databind.JsonNode;

class AuditProxyTrustTest extends AuditProxyIntegrationTestBase {

    @Test
    void missingTrustHeaderIsRejectedWith401() throws Exception {
        ResponseEntity<String> response = rest.getForEntity("/api/v1/meta", String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
        JsonNode body = AuditProxyTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("success").asBoolean()).isFalse();
        assertThat(body.get("error").asText()).isEqualTo("未提供有效的访问令牌");
        assertThat(AuditProxyTestStubs.ENGINE_CALLS.get()).isZero();
    }

    @Test
    void wrongTrustHeaderIsRejectedWith401() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "wrong-token");
        headers.set("X-Parallax-Operator", "attacker");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/meta", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
        assertThat(AuditProxyTestStubs.ENGINE_CALLS.get()).isZero();
    }

    @Test
    void previousTrustTokenIsAcceptedDuringRotationWindow() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "old-trust-token");
        headers.set("X-Parallax-Operator", "legacy");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/meta", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
    }

    @Test
    void trustedRequestForwardsOperatorCredentialAndTraceId() throws Exception {
        String encodedOperator = "%E5%BC%A0+%E4%B8%89";
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "test-trust-token");
        headers.set("X-Parallax-Operator", encodedOperator);
        headers.set("X-Parallax-Credential-Id", "cred-1");
        headers.set("X-Trace-Id", "tracefixed123");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/meta", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(response.getHeaders().getFirst("X-Trace-Id")).isEqualTo("tracefixed123");
        JsonNode received = AuditProxyTestStubs.MAPPER.readTree(response.getBody()).get("headers");
        assertThat(received.get("x-parallax-operator").asText()).isEqualTo(encodedOperator);
        assertThat(received.get("x-parallax-credential-id").asText()).isEqualTo("cred-1");
        assertThat(received.get("x-internal-token").asText()).isEqualTo("test-internal-token");
        assertThat(received.get("x-trace-id").asText()).isEqualTo("tracefixed123");
    }
}
