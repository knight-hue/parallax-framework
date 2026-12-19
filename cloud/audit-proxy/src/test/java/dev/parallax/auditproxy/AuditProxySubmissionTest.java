package dev.parallax.auditproxy;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;

import com.fasterxml.jackson.databind.JsonNode;

class AuditProxySubmissionTest extends AuditProxyIntegrationTestBase {

    @Test
    void postAuditWithCredentialRegistersThenAttachesRunId() throws Exception {
        HttpHeaders headers = trustedHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits", HttpMethod.POST,
                new HttpEntity<>("{\"repo\":\"r1\",\"question\":\"q1\"}", headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
        JsonNode body = AuditProxyTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("run_id").asText()).isEqualTo("run-77");

        assertThat(AuditProxyTestStubs.PLATFORM_CALLS).containsExactly(
                "POST /api/v1/internal/proxy/submissions",
                "POST /api/v1/internal/proxy/submissions/sub-1/attach");
        String registerBody = AuditProxyTestStubs.PLATFORM_BODIES.get(0);
        assertThat(registerBody).contains("\"credentialId\":\"cred-1\"")
                .contains("\"repoPath\":\"r1\"")
                .contains("\"question\":\"q1\"");
        assertThat(AuditProxyTestStubs.PLATFORM_BODIES.get(1)).contains("\"runId\":\"run-77\"");
        assertThat(AuditProxyTestStubs.PLATFORM_CALLS_WITH_TOKEN.get()).isEqualTo(2);

        assertThat(AuditProxyTestStubs.lastEngineHeaders.get("x-parallax-credential-id"))
                .isEqualTo("cred-1");
        assertThat(AuditProxyTestStubs.lastEngineHeaders.get("x-parallax-operator"))
                .isEqualTo("alice");
    }

    @Test
    void postAuditWithoutCredentialSkipsRegistration() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "test-trust-token");
        headers.set("X-Parallax-Operator", "alice");
        headers.setContentType(MediaType.APPLICATION_JSON);

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits", HttpMethod.POST,
                new HttpEntity<>("{\"repo\":\"r1\"}", headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
        assertThat(AuditProxyTestStubs.PLATFORM_CALLS).isEmpty();
        assertThat(AuditProxyTestStubs.ENGINE_CALLS.get()).isEqualTo(1);
    }

    @Test
    void engineErrorStatusIsStreamedBackAsIs() {
        AuditProxyTestStubs.engineStatus = 500;
        HttpHeaders headers = trustedHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits", HttpMethod.POST,
                new HttpEntity<>("{\"repo\":\"r1\"}", headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.INTERNAL_SERVER_ERROR);
        assertThat(response.getBody()).contains("engine error");
    }
}
