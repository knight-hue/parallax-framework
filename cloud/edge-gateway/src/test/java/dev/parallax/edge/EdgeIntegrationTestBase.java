package dev.parallax.edge;

import org.junit.jupiter.api.BeforeEach;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("test")
abstract class EdgeIntegrationTestBase {

    @LocalServerPort
    protected int port;

    @Autowired
    protected TestRestTemplate rest;

    @DynamicPropertySource
    static void stubDiscovery(DynamicPropertyRegistry registry) {
        registry.add(
                "spring.cloud.discovery.client.simple.instances.parallax-platform[0].uri",
                () -> "http://127.0.0.1:" + EdgeTestStubs.PLATFORM_PORT);
        registry.add(
                "spring.cloud.discovery.client.simple.instances.parallax-audit-proxy[0].uri",
                () -> "http://127.0.0.1:" + EdgeTestStubs.AUDIT_PORT);
    }

    @BeforeEach
    void resetStubs() {
        EdgeTestStubs.reset();
    }
}
