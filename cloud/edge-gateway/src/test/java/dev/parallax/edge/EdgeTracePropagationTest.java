package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.ResponseEntity;

import com.fasterxml.jackson.databind.JsonNode;

class EdgeTracePropagationTest extends EdgeIntegrationTestBase {

    private static final String W3C = "^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$";

    @Test
    void incomingTraceIdIsPreservedAndTraceparentGenerated() throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Trace-Id", "traceFixed123");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/meta", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode().is2xxSuccessful()).isTrue();
        assertThat(response.getHeaders().getFirst("X-Trace-Id")).isEqualTo("traceFixed123");
        JsonNode received = EdgeTestStubs.MAPPER.readTree(response.getBody()).get("headers");
        assertThat(received.get("x-trace-id").asText()).isEqualTo("traceFixed123");
        assertThat(received.get("traceparent").asText()).matches(W3C);
    }

    @Test
    void missingTraceIdIsGeneratedConsistentlyAndTraceparentPassedThrough() throws Exception {
        String incomingTraceparent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01";
        HttpHeaders headers = new HttpHeaders();
        headers.set("traceparent", incomingTraceparent);

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/meta", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode().is2xxSuccessful()).isTrue();
        String traceId = response.getHeaders().getFirst("X-Trace-Id");
        assertThat(traceId).matches("[A-Za-z0-9_-]{1,64}");
        JsonNode received = EdgeTestStubs.MAPPER.readTree(response.getBody()).get("headers");
        assertThat(received.get("x-trace-id").asText()).isEqualTo(traceId);
        assertThat(received.get("traceparent").asText()).isEqualTo(incomingTraceparent);
    }

    @Test
    void invalidTraceIdIsReplaced() throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Trace-Id", "bad trace/value with spaces");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/meta", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        String traceId = response.getHeaders().getFirst("X-Trace-Id");
        assertThat(traceId).matches("[A-Za-z0-9_-]{1,64}");
        assertThat(traceId).isNotEqualTo("bad trace/value with spaces");
    }
}
