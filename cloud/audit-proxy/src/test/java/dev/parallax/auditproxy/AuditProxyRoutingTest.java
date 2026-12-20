package dev.parallax.auditproxy;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import com.fasterxml.jackson.databind.JsonNode;

class AuditProxyRoutingTest extends AuditProxyIntegrationTestBase {

    @Test
    void whitelistedGetPathsForwardToEngine() throws Exception {
        for (String path : new String[] {
                "/health", "/ready", "/api/v1/meta",
                "/api/v1/audits", "/api/v1/audits/demo", "/api/v1/audits/demo/result",
                "/api/v1/audits/demo/report", "/api/v1/audits/demo/receipts"}) {
            ResponseEntity<String> response = rest.exchange(
                    path, HttpMethod.GET, new HttpEntity<>(trustedHeaders()), String.class);
            assertThat(response.getStatusCode()).as(path).isEqualTo(HttpStatus.OK);
            assertThat(response.getHeaders().getFirst("X-Accel-Buffering")).as(path).isEqualTo("no");
            JsonNode body = AuditProxyTestStubs.MAPPER.readTree(response.getBody());
            assertThat(body.get("service").asText()).as(path).isEqualTo("engine");
            assertThat(body.get("path").asText()).as(path).isEqualTo(path);
        }
    }

    @Test
    void nonWhitelistedMappedPathReturns404JsonWithoutCallingEngine() throws Exception {
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits/demo/unknownthing",
                HttpMethod.GET, new HttpEntity<>(trustedHeaders()), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.NOT_FOUND);
        JsonNode body = AuditProxyTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("success").asBoolean()).isFalse();
        assertThat(body.get("error").asText()).isEqualTo("接口不存在");
        assertThat(AuditProxyTestStubs.ENGINE_CALLS.get()).isZero();
    }

    @Test
    void deleteCancelAndRepairPostAreForwarded() {
        ResponseEntity<String> cancel = rest.exchange(
                "/api/v1/audits/demo", HttpMethod.DELETE,
                new HttpEntity<>(trustedHeaders()), String.class);
        assertThat(cancel.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(cancel.getBody()).contains("\"service\":\"engine\"");

        HttpHeaders json = trustedHeaders();
        json.setContentType(org.springframework.http.MediaType.APPLICATION_JSON);
        ResponseEntity<String> repair = rest.exchange(
                "/api/v1/audits/demo/repairs", HttpMethod.POST,
                new HttpEntity<>("{}", json), String.class);
        assertThat(repair.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(repair.getBody()).contains("/api/v1/audits/demo/repairs");
    }

    @Test
    void lastEventIdIsForwardedToEngine() throws Exception {
        HttpHeaders headers = trustedHeaders();
        headers.set("Last-Event-ID", "9");
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits/demo/result", HttpMethod.GET,
                new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        JsonNode received = AuditProxyTestStubs.MAPPER.readTree(response.getBody()).get("headers");
        assertThat(received.get("last-event-id").asText()).isEqualTo("9");
        assertThat(received.get("x-parallax-credential-id").asText()).isEqualTo("cred-1");
    }
}
