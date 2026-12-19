package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;

import org.junit.jupiter.api.Test;

class EdgeSseStreamingTest extends EdgeIntegrationTestBase {

    @Test
    void sseChunksArriveIncrementallyAndLastEventIdIsForwarded() throws Exception {
        EdgeTestStubs.sseDelayMs = 1500;
        HttpClient client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
        HttpRequest request = HttpRequest.newBuilder(
                        URI.create("http://127.0.0.1:" + port + "/api/v1/audits/demo/events"))
                .header("Accept", "text/event-stream")
                .header("Last-Event-ID", "12")
                .GET()
                .build();
        long start = System.nanoTime();
        HttpResponse<InputStream> response = client.send(request, HttpResponse.BodyHandlers.ofInputStream());
        assertThat(response.statusCode()).isEqualTo(200);
        assertThat(response.headers().firstValue("Content-Type").orElse("")).contains("text/event-stream");
        assertThat(response.headers().firstValue("X-Trace-Id")).isPresent();

        String first = readUntil(response.body(), "data: one");
        long firstAtMs = (System.nanoTime() - start) / 1_000_000;
        String second = readUntil(response.body(), "data: two");
        long secondAtMs = (System.nanoTime() - start) / 1_000_000;

        assertThat(first).contains("data: one");
        assertThat(second).contains("data: two");
        assertThat(firstAtMs).as("首个分块必须在流结束前到达（不缓冲）").isLessThan(1200);
        assertThat(secondAtMs).as("第二块应在延迟之后到达").isGreaterThanOrEqualTo(1400);

        assertThat(EdgeTestStubs.lastAuditHeaders.get("last-event-id")).isEqualTo("12");
        assertThat(EdgeTestStubs.lastAuditHeaders.get("x-parallax-edge-auth")).isEqualTo("test-trust-token");
    }

    private static String readUntil(InputStream in, String needle) throws Exception {
        StringBuilder buffer = new StringBuilder();
        byte[] one = new byte[1];
        while (in.read(one) != -1) {
            buffer.append(new String(one, StandardCharsets.UTF_8));
            if (buffer.indexOf(needle) >= 0) {
                break;
            }
        }
        return buffer.toString();
    }
}
