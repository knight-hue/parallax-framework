package dev.parallax.gateway.cloud;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.util.TestPropertyValues;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.cloud.context.refresh.ContextRefresher;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.ActiveProfiles;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("test")
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class CloudStatusControllerTest {

    @Autowired
    private TestRestTemplate rest;
    @Autowired
    private ObjectMapper mapper;
    @Autowired
    private ConfigurableApplicationContext context;
    @Autowired
    private ContextRefresher refresher;

    private HttpHeaders internal() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Internal-Token", "test-internal-token");
        return headers;
    }

    @Test
    void statusRequiresInternalToken() {
        ResponseEntity<String> response = rest.getForEntity("/api/v1/internal/cloud/status", String.class);
        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
    }

    @Test
    void statusReportsInstanceLabelDiscoveryAndEngineProbe() throws Exception {
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/internal/cloud/status", HttpMethod.GET,
                new HttpEntity<>(internal()), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        JsonNode body = mapper.readTree(response.getBody());
        assertThat(body.get("instance").asText()).contains(":");
        assertThat(body.get("runtime").get("label").asText()).isNotBlank();
        assertThat(body.get("discovery").get("instances").has("parallax-platform")).isTrue();
        assertThat(body.get("discovery").get("instances").get("parallax-engine").isArray()).isTrue();
        assertThat(body.get("engine").get("via").asText()).isEqualTo("feign");
        assertThat(body.get("engine").has("error")).isTrue();
    }

    @Test
    void runtimeLabelRefreshesWithoutRestart() throws Exception {
        JsonNode before = mapper.readTree(rest.exchange(
                "/api/v1/internal/cloud/status", HttpMethod.GET,
                new HttpEntity<>(internal()), String.class).getBody());
        String original = before.get("runtime").get("label").asText();

        TestPropertyValues.of("parallax.runtime.label=refreshed-v2").applyTo(context);
        refresher.refresh();

        JsonNode after = mapper.readTree(rest.exchange(
                "/api/v1/internal/cloud/status", HttpMethod.GET,
                new HttpEntity<>(internal()), String.class).getBody());
        assertThat(after.get("runtime").get("label").asText()).isEqualTo("refreshed-v2");

        // 还原，避免影响同上下文的其他测试
        TestPropertyValues.of("parallax.runtime.label=" + original).applyTo(context);
        refresher.refresh();
    }
}
