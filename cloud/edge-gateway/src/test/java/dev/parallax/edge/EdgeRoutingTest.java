package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import com.fasterxml.jackson.databind.JsonNode;

class EdgeRoutingTest extends EdgeIntegrationTestBase {

    @Test
    void routesAuditPathsToAuditProxyAndInjectsTrustHeaders() throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-API-Key", "plx_key");
        // 客户端伪造的身份/信任头必须被剥离
        headers.set("X-Parallax-Edge-Auth", "spoofed-trust");
        headers.set("X-Parallax-Operator", "spoofed-operator");
        headers.set("X-Parallax-Credential-Id", "spoofed-cred");
        headers.set("X-Parallax-Role", "VIEWER");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/meta", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        JsonNode body = EdgeTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("service").asText()).isEqualTo("audit-proxy");
        JsonNode received = body.get("headers");
        assertThat(received.get("x-parallax-edge-auth").asText()).isEqualTo("test-trust-token");
        assertThat(received.get("x-parallax-operator").asText()).isEqualTo("alice");
        assertThat(received.get("x-parallax-credential-id").asText()).isEqualTo("cred-1");
        assertThat(received.get("x-parallax-role").asText()).isEqualTo("ADMIN");
        assertThat(received.get("x-api-key").asText()).isEqualTo("plx_key");
        assertThat(response.getHeaders().getFirst("X-Trace-Id")).matches("[A-Za-z0-9_-]{1,64}");
        assertThat(response.getHeaders().getFirst("X-Parallax-Runtime-Label")).isEqualTo("edge-test");

        JsonNode authorizeRequest = EdgeTestStubs.MAPPER.readTree(EdgeTestStubs.lastAuthorizeBody);
        assertThat(authorizeRequest.get("method").asText()).isEqualTo("GET");
        assertThat(authorizeRequest.get("path").asText()).isEqualTo("/api/v1/meta");
        assertThat(authorizeRequest.get("apiKey").asText()).isEqualTo("plx_key");
    }

    @Test
    void routesPlatformPathsToPlatform() throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.setBearerAuth("some-jwt");
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/credentials", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        JsonNode body = EdgeTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("service").asText()).isEqualTo("platform");
        assertThat(body.get("headers").get("authorization").asText()).isEqualTo("Bearer some-jwt");
        assertThat(EdgeTestStubs.PLATFORM_ROUTE_CALLS.get()).isEqualTo(1);
        assertThat(EdgeTestStubs.AUDIT_CALLS.get()).isZero();
    }

    @Test
    void routesAuditSubmitToAuditProxyWithRunId() throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(org.springframework.http.MediaType.APPLICATION_JSON);
        headers.set("X-API-Key", "plx_key");
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits", HttpMethod.POST,
                new HttpEntity<>("{\"repo\":\"r\",\"question\":\"q\"}", headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
        JsonNode body = EdgeTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("run_id").asText()).isEqualTo("run-42");
        assertThat(body.get("headers").get("x-parallax-credential-id").asText()).isEqualTo("cred-1");

        JsonNode authorizeRequest = EdgeTestStubs.MAPPER.readTree(EdgeTestStubs.lastAuthorizeBody);
        assertThat(authorizeRequest.get("method").asText()).isEqualTo("POST");
        assertThat(authorizeRequest.get("path").asText()).isEqualTo("/api/v1/audits");
    }
}
