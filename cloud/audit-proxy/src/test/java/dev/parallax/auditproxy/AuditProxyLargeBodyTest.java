package dev.parallax.auditproxy;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.charset.StandardCharsets;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;

import com.fasterxml.jackson.databind.JsonNode;

class AuditProxyLargeBodyTest extends AuditProxyIntegrationTestBase {

    @Test
    void oneMegabyteJsonBodyPassesThroughUnchanged() throws Exception {
        String big = "{\"repo\":\"r\",\"question\":\"" + "x".repeat(1_048_576) + "\"}";
        int expected = big.getBytes(StandardCharsets.UTF_8).length;
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "test-trust-token");
        headers.setContentType(MediaType.APPLICATION_JSON);

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits", HttpMethod.POST, new HttpEntity<>(big, headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.ACCEPTED);
        JsonNode body = AuditProxyTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("len").asInt()).isEqualTo(expected);
        assertThat(AuditProxyTestStubs.lastEngineBodyLength).isEqualTo(expected);
    }
}
