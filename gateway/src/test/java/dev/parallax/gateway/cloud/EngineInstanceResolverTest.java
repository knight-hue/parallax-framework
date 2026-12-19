package dev.parallax.gateway.cloud;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.cloud.client.DefaultServiceInstance;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.cloud.client.loadbalancer.LoadBalancerClient;

import dev.parallax.gateway.config.ParallaxProperties;

class EngineInstanceResolverTest {

    @SuppressWarnings("unchecked")
    private static ObjectProvider<LoadBalancerClient> provider(LoadBalancerClient client) {
        ObjectProvider<LoadBalancerClient> provider = mock(ObjectProvider.class);
        when(provider.getIfAvailable()).thenReturn(client);
        return provider;
    }

    private static ParallaxProperties props() {
        ParallaxProperties props = new ParallaxProperties();
        props.getGateway().setUpstreamBaseUrl("http://fallback:8000");
        return props;
    }

    @Test
    void usesLoadBalancerInstanceWhenAvailable() {
        LoadBalancerClient client = mock(LoadBalancerClient.class);
        ServiceInstance instance = new DefaultServiceInstance("id-1", "parallax-engine", "127.0.0.1", 9001, false);
        when(client.choose("parallax-engine")).thenReturn(instance);
        var resolver = new EngineInstanceResolver(provider(client), props(), "parallax-engine");

        assertThat(resolver.resolveBaseUrl()).isEqualTo("http://127.0.0.1:9001");
    }

    @Test
    void fallsBackToStaticUrlWhenNoInstanceOrClient() {
        LoadBalancerClient empty = mock(LoadBalancerClient.class);
        when(empty.choose("parallax-engine")).thenReturn(null);
        assertThat(new EngineInstanceResolver(provider(empty), props(), "parallax-engine").resolveBaseUrl())
                .isEqualTo("http://fallback:8000");

        LoadBalancerClient failing = mock(LoadBalancerClient.class);
        when(failing.choose("parallax-engine")).thenThrow(new IllegalStateException("registry down"));
        assertThat(new EngineInstanceResolver(provider(failing), props(), "parallax-engine").resolveBaseUrl())
                .isEqualTo("http://fallback:8000");

        assertThat(new EngineInstanceResolver(provider(null), props(), "parallax-engine").resolveBaseUrl())
                .isEqualTo("http://fallback:8000");
    }
}
