package dev.parallax.auditproxy;

import org.junit.jupiter.api.BeforeEach;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.http.HttpHeaders;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("test")
abstract class AuditProxyIntegrationTestBase {

    @LocalServerPort
    protected int port;

    @Autowired
    protected TestRestTemplate rest;

    @DynamicPropertySource
    static void stubs(DynamicPropertyRegistry registry) {
        registry.add(
                "spring.cloud.discovery.client.simple.instances.parallax-engine[0].uri",
                () -> "http://127.0.0.1:" + AuditProxyTestStubs.ENGINE_PORT);
        registry.add(
                "parallax.platform.feign-url",
                () -> "http://127.0.0.1:" + AuditProxyTestStubs.PLATFORM_PORT);
    }

    @BeforeEach
    void resetStubs() {
        AuditProxyTestStubs.reset();
    }

    protected static HttpHeaders trustedHeaders() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "test-trust-token");
        headers.set("X-Parallax-Operator", "alice");
        headers.set("X-Parallax-Credential-Id", "cred-1");
        return headers;
    }
}
