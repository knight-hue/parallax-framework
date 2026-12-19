package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.yaml.snakeyaml.Yaml;

/** 直接解析生产 application.yml / application-cloud.yml，守住路由与 Sentinel 关键配置。 */
class EdgeRouteDefinitionTest {

    @SuppressWarnings("unchecked")
    private static Map<String, Object> load(String resource) {
        var stream = EdgeRouteDefinitionTest.class.getResourceAsStream(resource);
        assertThat(stream).as("resource %s", resource).isNotNull();
        return new Yaml().load(new InputStreamReader(stream, StandardCharsets.UTF_8));
    }

    @SuppressWarnings("unchecked")
    private static Object navigate(Map<String, Object> root, String... path) {
        Object current = root;
        for (String key : path) {
            assertThat(current).isInstanceOf(Map.class);
            current = ((Map<String, Object>) current).get(key);
        }
        return current;
    }

    @Test
    @SuppressWarnings("unchecked")
    void productionRoutesCarryRateLimiterCircuitBreakerAndStreamingExceptions() {
        Map<String, Object> root = load("/application.yml");
        List<Map<String, Object>> routes = (List<Map<String, Object>>) navigate(root,
                "spring", "cloud", "gateway", "server", "webflux", "routes");
        assertThat(routes).extracting(r -> r.get("id"))
                .containsExactly("audit-events", "audit-submit", "audit-proxy", "platform-api");

        Map<String, Map<String, Object>> byId = new java.util.LinkedHashMap<>();
        for (Map<String, Object> route : routes) {
            byId.put((String) route.get("id"), route);
        }
        assertThat(byId.get("audit-events").get("uri")).isEqualTo("lb://parallax-audit-proxy");
        assertThat(byId.get("audit-events")).doesNotContainKey("filters");
        Map<String, Object> eventsMetadata = (Map<String, Object>) byId.get("audit-events").get("metadata");
        assertThat(eventsMetadata.get("response-timeout")).isEqualTo(-1);

        assertThat(byId.get("audit-submit").get("uri")).isEqualTo("lb://parallax-audit-proxy");
        assertThat(byId.get("audit-proxy").get("uri")).isEqualTo("lb://parallax-audit-proxy");
        assertThat(byId.get("platform-api").get("uri")).isEqualTo("lb://parallax-platform");

        for (String id : List.of("audit-submit", "audit-proxy", "platform-api")) {
            List<Map<String, Object>> filters = (List<Map<String, Object>>) byId.get(id).get("filters");
            List<String> names = filters.stream().map(f -> (String) f.get("name")).toList();
            assertThat(names).as("route %s filters", id).contains("RequestRateLimiter", "CircuitBreaker");
            Map<String, Object> cbArgs = (Map<String, Object>) filters.stream()
                    .filter(f -> "CircuitBreaker".equals(f.get("name"))).findFirst().orElseThrow()
                    .get("args");
            assertThat(cbArgs.get("fallbackUri")).isEqualTo("forward:/fallback");
        }
        List<Map<String, Object>> platformFilters = (List<Map<String, Object>>) byId.get("platform-api").get("filters");
        Map<String, Object> rateArgs = (Map<String, Object>) platformFilters.stream()
                .filter(f -> "RequestRateLimiter".equals(f.get("name"))).findFirst().orElseThrow()
                .get("args");
        assertThat(rateArgs.get("key-resolver")).isEqualTo("#{@callerKeyResolver}");
    }

    @Test
    @SuppressWarnings("unchecked")
    void cloudProfileWiresNacosSentinelAndZipkin() {
        Map<String, Object> root = load("/application-cloud.yml");
        assertThat((Map<String, Object>) navigate(root, "spring", "cloud", "sentinel", "scg", "fallback"))
                .containsEntry("response-status", 429)
                .containsEntry("mode", "response");
        assertThat(((String) navigate(root, "spring", "cloud", "sentinel", "scg", "fallback", "response-body")))
                .contains("Sentinel 限流");
        Map<String, Object> datasource = (Map<String, Object>) navigate(root,
                "spring", "cloud", "sentinel", "datasource", "gw-flow", "nacos");
        assertThat(datasource)
                .containsEntry("data-id", "parallax-edge-gateway-flow.json")
                .containsEntry("rule-type", "gw-flow");
        assertThat(navigate(root, "management", "zipkin", "tracing", "endpoint")).isNotNull();
    }
}
