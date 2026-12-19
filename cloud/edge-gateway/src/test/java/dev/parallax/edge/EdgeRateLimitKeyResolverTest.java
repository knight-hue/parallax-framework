package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.InetSocketAddress;

import org.junit.jupiter.api.Test;
import org.springframework.cloud.gateway.filter.ratelimit.KeyResolver;
import org.springframework.mock.http.server.reactive.MockServerHttpRequest;
import org.springframework.mock.web.server.MockServerWebExchange;

class EdgeRateLimitKeyResolverTest {

    private final KeyResolver resolver = new EdgeRateLimitConfig().callerKeyResolver();

    @Test
    void prefersCredentialThenOperatorThenRemoteAddress() {
        var withCredential = MockServerWebExchange.from(MockServerHttpRequest.get("/x")
                .header("X-Parallax-Credential-Id", "cred-9")
                .header("X-Parallax-Operator", "alice")
                .remoteAddress(new InetSocketAddress("10.0.0.1", 1234))
                .build());
        assertThat(resolver.resolve(withCredential).block()).isEqualTo("cred-9");

        var withOperator = MockServerWebExchange.from(MockServerHttpRequest.get("/x")
                .header("X-Parallax-Operator", "alice")
                .remoteAddress(new InetSocketAddress("10.0.0.1", 1234))
                .build());
        assertThat(resolver.resolve(withOperator).block()).isEqualTo("alice");

        var withAddress = MockServerWebExchange.from(MockServerHttpRequest.get("/x")
                .remoteAddress(new InetSocketAddress("10.0.0.1", 1234))
                .build());
        assertThat(resolver.resolve(withAddress).block()).isEqualTo("10.0.0.1");
    }
}
