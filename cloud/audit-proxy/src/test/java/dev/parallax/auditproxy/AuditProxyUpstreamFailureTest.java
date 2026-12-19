package dev.parallax.auditproxy;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/** 引擎实例不可达：GET 返回 502，带凭据的提交会先登记再标记失败。 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("test")
class AuditProxyUpstreamFailureTest {

    @LocalServerPort
    private int port;

    @Autowired
    private TestRestTemplate rest;

    @DynamicPropertySource
    static void stubs(DynamicPropertyRegistry registry) {
        // 指向不可达端口，模拟引擎实例下线
        registry.add(
                "spring.cloud.discovery.client.simple.instances.parallax-engine[0].uri",
                () -> "http://127.0.0.1:1");
        registry.add(
                "parallax.platform.feign-url",
                () -> "http://127.0.0.1:" + AuditProxyTestStubs.PLATFORM_PORT);
    }

    @BeforeEach
    void reset() {
        AuditProxyTestStubs.reset();
    }

    @Test
    void unreachableEngineReturns502Json() throws Exception {
        HttpHeaders headers = trustedHeaders();

        ResponseEntity<String> response = rest.exchange(
                "/health", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.BAD_GATEWAY);
        assertThat(response.getBody()).contains("编排服务连接失败，请稍后重试");
    }

    @Test
    void unreachableEngineMarksRegisteredSubmissionFailed() throws Exception {
        HttpHeaders headers = trustedHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/audits", HttpMethod.POST,
                new HttpEntity<>("{\"repo\":\"r1\",\"question\":\"q1\"}", headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.BAD_GATEWAY);
        assertThat(response.getBody()).contains("编排服务连接失败，请稍后重试");
        assertThat(AuditProxyTestStubs.PLATFORM_CALLS).containsExactly(
                "POST /api/v1/internal/proxy/submissions",
                "POST /api/v1/internal/proxy/submissions/sub-1/fail");
    }

    private static HttpHeaders trustedHeaders() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "test-trust-token");
        headers.set("X-Parallax-Operator", "alice");
        headers.set("X-Parallax-Credential-Id", "cred-1");
        return headers;
    }
}
