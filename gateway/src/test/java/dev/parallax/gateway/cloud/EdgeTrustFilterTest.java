package dev.parallax.gateway.cloud;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.test.context.ActiveProfiles;

@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                "parallax.edge.trust-token=trusted-secret",
                "parallax.edge.trust-token-previous=previous-secret",
                "parallax.gateway.require-auth=true",
                "parallax.jwt.secret=0123456789abcdef0123456789abcdef"
        })
@ActiveProfiles("test")
class EdgeTrustFilterTest {

    @Autowired
    private TestRestTemplate rest;

    @Test
    void validTrustTokenCreatesAuthorizedPrincipalWithoutCredentials() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "trusted-secret");
        headers.set("X-Parallax-Operator", "alice");
        headers.set("X-Parallax-Role", "ADMIN");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/credentials", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
    }

    @Test
    void spoofedPrincipalWithoutValidTrustTokenIsRejected() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Operator", "alice");
        headers.set("X-Parallax-Role", "ADMIN");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/credentials", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
    }

    @Test
    void wrongTrustTokenIsRejected() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "wrong-secret");
        headers.set("X-Parallax-Operator", "alice");
        headers.set("X-Parallax-Role", "ADMIN");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/credentials", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
    }

    @Test
    void previousTrustTokenIsAcceptedDuringRotationWindow() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "previous-secret");
        headers.set("X-Parallax-Operator", "alice");
        headers.set("X-Parallax-Role", "ADMIN");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/credentials", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
    }

    @Test
    void viewerRoleFromTrustHeadersCannotAccessAdminEndpoint() {
        HttpHeaders headers = new HttpHeaders();
        headers.set("X-Parallax-Edge-Auth", "trusted-secret");
        headers.set("X-Parallax-Operator", "bob");
        headers.set("X-Parallax-Role", "VIEWER");

        ResponseEntity<String> response = rest.exchange(
                "/api/v1/credentials", HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.FORBIDDEN);
    }
}
