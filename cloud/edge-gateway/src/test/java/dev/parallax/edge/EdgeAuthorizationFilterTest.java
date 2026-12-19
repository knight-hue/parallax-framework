package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import com.fasterxml.jackson.databind.JsonNode;

class EdgeAuthorizationFilterTest extends EdgeIntegrationTestBase {

    @Test
    void deny401ReturnsJsonAndDoesNotReachBackend() throws Exception {
        EdgeTestStubs.authorizeResponder =
                body -> "{\"allowed\":false,\"status\":401,\"error\":\"未提供有效的访问令牌\"}";

        ResponseEntity<String> response = rest.getForEntity("/api/v1/meta", String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.UNAUTHORIZED);
        JsonNode body = EdgeTestStubs.MAPPER.readTree(response.getBody());
        assertThat(body.get("success").asBoolean()).isFalse();
        assertThat(body.get("error").asText()).isEqualTo("未提供有效的访问令牌");
        assertThat(EdgeTestStubs.AUDIT_CALLS.get()).isZero();
        assertThat(EdgeTestStubs.PLATFORM_ROUTE_CALLS.get()).isZero();
    }

    @Test
    void deny403And429PassThroughStatusAndRetryAfter() throws Exception {
        EdgeTestStubs.authorizeResponder =
                body -> "{\"allowed\":false,\"status\":403,\"error\":\"需要管理员权限\"}";
        ResponseEntity<String> forbidden = rest.getForEntity("/api/v1/audits/x/repairs", String.class);
        assertThat(forbidden.getStatusCode()).isEqualTo(HttpStatus.FORBIDDEN);
        assertThat(EdgeTestStubs.MAPPER.readTree(forbidden.getBody()).get("error").asText())
                .isEqualTo("需要管理员权限");

        EdgeTestStubs.authorizeResponder =
                body -> "{\"allowed\":false,\"status\":429,\"error\":\"请求过于频繁，请稍后再试\",\"retryAfterSeconds\":17}";
        ResponseEntity<String> tooMany = rest.getForEntity("/api/v1/meta", String.class);
        assertThat(tooMany.getStatusCode()).isEqualTo(HttpStatus.TOO_MANY_REQUESTS);
        assertThat(tooMany.getHeaders().getFirst("Retry-After")).isEqualTo("17");
        assertThat(EdgeTestStubs.MAPPER.readTree(tooMany.getBody()).get("error").asText())
                .isEqualTo("请求过于频繁，请稍后再试");
        assertThat(EdgeTestStubs.AUDIT_CALLS.get()).isZero();
    }

    @Test
    void authorizeUnavailableFailsClosed() throws Exception {
        EdgeTestStubs.authorizeHttpStatus = 503;

        ResponseEntity<String> response = rest.getForEntity("/api/v1/meta", String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(EdgeTestStubs.MAPPER.readTree(response.getBody()).get("error").asText())
                .isEqualTo("平台服务暂时不可用，请稍后重试");
        assertThat(EdgeTestStubs.AUDIT_CALLS.get()).isZero();
    }

    @Test
    void operatorIsUrlEncodedInTrustHeader() throws Exception {
        String operator = "张 三";
        String encoded = URLEncoder.encode(operator, StandardCharsets.UTF_8);
        EdgeTestStubs.authorizeResponder = body -> "{\"allowed\":true,\"operator\":\"" + operator
                + "\",\"role\":\"VIEWER\"}";

        ResponseEntity<String> response = rest.getForEntity("/api/v1/meta", String.class);

        assertThat(response.getStatusCode()).isEqualTo(HttpStatus.OK);
        JsonNode received = EdgeTestStubs.MAPPER.readTree(response.getBody()).get("headers");
        assertThat(received.get("x-parallax-operator").asText()).isEqualTo(encoded);
        assertThat(received.has("x-parallax-credential-id")).isFalse();
        assertThat(received.get("x-parallax-role").asText()).isEqualTo("VIEWER");
    }
}
