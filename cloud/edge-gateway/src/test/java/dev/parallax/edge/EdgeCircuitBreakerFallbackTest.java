package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;

import org.junit.jupiter.api.Test;
import org.springframework.test.annotation.DirtiesContext;

@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class EdgeCircuitBreakerFallbackTest extends EdgeIntegrationTestBase {

    @Test
    void opensCircuitAndThenStopsCallingBackend() throws Exception {
        EdgeTestStubs.platformRouteStatus = 500;
        HttpClient client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();

        boolean openObserved = false;
        int lastStatus = 0;
        String lastBody = null;
        int backendCallsWhenObserved = -1;
        for (int i = 0; i < 30 && !openObserved; i++) {
            int before = EdgeTestStubs.PLATFORM_ROUTE_CALLS.get();
            var resp = client.send(
                    HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/api/v1/credentials"))
                            .GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            lastStatus = resp.statusCode();
            lastBody = resp.body();
            int after = EdgeTestStubs.PLATFORM_ROUTE_CALLS.get();
            // 熔断打开后：返回兜底 JSON 且后端调用数不再增加
            openObserved = after == before
                    && lastStatus == 503
                    && lastBody != null
                    && lastBody.contains("熔断保护中");
            backendCallsWhenObserved = after;
        }
        assertThat(openObserved)
                .as("反复失败后应进入熔断并返回兜底 JSON；最后状态=%s 响应=%s 后端调用=%s",
                        lastStatus, lastBody, backendCallsWhenObserved)
                .isTrue();
        assertThat(backendCallsWhenObserved).isBetween(1, 10);

        // 打开期间继续请求：仍返回兜底且不触达后端
        for (int i = 0; i < 3; i++) {
            var again = client.send(
                    HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/api/v1/credentials"))
                            .GET().build(),
                    HttpResponse.BodyHandlers.ofString());
            assertThat(again.statusCode()).isEqualTo(503);
            assertThat(again.body()).contains("熔断保护中");
        }
        assertThat(EdgeTestStubs.PLATFORM_ROUTE_CALLS.get()).isEqualTo(backendCallsWhenObserved);
    }
}
