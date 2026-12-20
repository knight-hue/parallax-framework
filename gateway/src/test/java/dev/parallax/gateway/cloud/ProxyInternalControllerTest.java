package dev.parallax.gateway.cloud;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.Map;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.test.context.ActiveProfiles;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import dev.parallax.gateway.identity.ApiKeyService;
import dev.parallax.gateway.identity.QuotaPolicy;
import dev.parallax.gateway.identity.QuotaPolicyRepository;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("test")
class ProxyInternalControllerTest {

    @Autowired
    private TestRestTemplate rest;
    @Autowired
    private ApiKeyService apiKeys;
    @Autowired
    private QuotaPolicyRepository policies;
    @Autowired
    private ObjectMapper mapper;

    private static final String TOKEN = "test-internal-token";

    private HttpHeaders headers() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Internal-Token", TOKEN);
        headers.setContentType(MediaType.APPLICATION_JSON);
        return headers;
    }

    @Test
    void internalEndpointsRequireInternalToken() {
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/internal/proxy/authorize", HttpMethod.POST,
                new HttpEntity<>("{\"method\":\"GET\",\"path\":\"/api/v1/meta\"}", headersWithoutToken()),
                String.class);
        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
    }

    @Test
    void previousInternalTokenAcceptedDuringRotationWindow() throws Exception {
        HttpHeaders headers = headers();
        headers.set("X-Internal-Token", "old-internal-token");
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/internal/proxy/authorize", HttpMethod.POST,
                new HttpEntity<>("{\"method\":\"GET\",\"path\":\"/api/v1/meta\"}", headers),
                String.class);
        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
    }

    private HttpHeaders headersWithoutToken() {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        return headers;
    }

    @Test
    void authorizeEndpointReturnsDecision() throws Exception {
        String body = "{\"method\":\"GET\",\"path\":\"/api/v1/meta\",\"remoteAddr\":\"10.1.1.1\"}";
        ResponseEntity<String> response = rest.exchange(
                "/api/v1/internal/proxy/authorize", HttpMethod.POST,
                new HttpEntity<>(body, headers()), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        JsonNode json = mapper.readTree(response.getBody());
        assertThat(json.get("allowed").asBoolean()).isTrue();
    }

    @Test
    void submissionsRegisterAttachAndFailFlow() throws Exception {
        policies.save(new QuotaPolicy("internal-proxy-test", 10, 10_000_000L, 100_000_000L));
        var issued = apiKeys.issue("internal-proxy-ci", "ADMIN", "internal-proxy-test");
        String credentialId = issued.credential().getId();
        String registerBody = mapper.writeValueAsString(Map.of(
                "credentialId", credentialId,
                "repoPath", "org/repo",
                "question", "find defects"));

        ResponseEntity<String> registered = rest.exchange(
                "/api/v1/internal/proxy/submissions", HttpMethod.POST,
                new HttpEntity<>(registerBody, headers()), String.class);
        assertThat(registered.getStatusCode()).isEqualTo(HttpStatus.OK);
        String submissionId = mapper.readTree(registered.getBody()).get("submissionId").asText();
        assertThat(submissionId).isNotBlank();

        ResponseEntity<String> attached = rest.exchange(
                "/api/v1/internal/proxy/submissions/" + submissionId + "/attach", HttpMethod.POST,
                new HttpEntity<>("{\"runId\":\"upstream-run-1\"}", headers()), String.class);
        assertThat(attached.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(mapper.readTree(attached.getBody()).get("ok").asBoolean()).isTrue();

        ResponseEntity<String> failed = rest.exchange(
                "/api/v1/internal/proxy/submissions/" + submissionId + "/fail", HttpMethod.POST,
                new HttpEntity<>("{\"reason\":\"测试失败\"}", headers()), String.class);
        assertThat(failed.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(mapper.readTree(failed.getBody()).get("ok").asBoolean()).isTrue();
    }

    @Test
    void submissionsWithoutCredentialReturnNullId() throws Exception {
        ResponseEntity<String> registered = rest.exchange(
                "/api/v1/internal/proxy/submissions", HttpMethod.POST,
                new HttpEntity<>("{\"credentialId\":null}", headers()), String.class);
        assertThat(registered.getStatusCode()).isEqualTo(HttpStatus.OK);
        assertThat(mapper.readTree(registered.getBody()).get("submissionId").isNull()).isTrue();
    }
}
