package dev.parallax.gateway.cloud;

import dev.parallax.gateway.config.ParallaxProperties;

import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.cloud.client.loadbalancer.LoadBalancerClient;
import org.springframework.stereotype.Component;

/**
 * 解析 Python 引擎实例地址：云化档经 Nacos 注册表 + Spring Cloud LoadBalancer 选实例，
 * 无可用实例（独立档 / 测试 / 注册表为空）时回退到静态 {@code upstream-base-url}。
 */
@Component
public class EngineInstanceResolver {

    private final ObjectProvider<LoadBalancerClient> loadBalancer;
    private final ParallaxProperties props;
    private final String serviceName;

    public EngineInstanceResolver(
            ObjectProvider<LoadBalancerClient> loadBalancer,
            ParallaxProperties props,
            @Value("${parallax.engine.service-name:parallax-engine}") String serviceName) {
        this.loadBalancer = loadBalancer;
        this.props = props;
        this.serviceName = serviceName;
    }

    public String resolveBaseUrl() {
        LoadBalancerClient client = loadBalancer.getIfAvailable();
        if (client != null) {
            try {
                ServiceInstance instance = client.choose(serviceName);
                if (instance != null && instance.getUri() != null) {
                    return instance.getUri().toString();
                }
            } catch (RuntimeException ignored) {
                // 注册表不可用时回退静态地址，保持独立档行为
            }
        }
        return props.getGateway().getUpstreamBaseUrl();
    }
}
