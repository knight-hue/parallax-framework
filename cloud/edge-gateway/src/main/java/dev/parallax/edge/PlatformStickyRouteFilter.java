package dev.parallax.edge;

import java.net.URI;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.gateway.filter.GatewayFilterChain;
import org.springframework.cloud.gateway.filter.GlobalFilter;
import org.springframework.cloud.gateway.filter.RouteToRequestUrlFilter;
import org.springframework.cloud.gateway.support.ServerWebExchangeUtils;
import org.springframework.core.Ordered;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ServerWebExchange;
import org.springframework.web.util.UriComponentsBuilder;

import reactor.core.publisher.Mono;

/**
 * 平台路由粘滞：{@link EdgeAuthorizationFilter} 已为本请求选好一个平台实例（一次 LB 选择），
 * 这里在 RouteToRequestUrlFilter(10000) 之后、ReactiveLoadBalancerClientFilter(10150) 之前，
 * 把 {@code lb://parallax-platform/...} 改写成该实例的真实 URL，使授权与业务转发落到同一实例，
 * 并让轮询计数每次请求只前进一格（两实例严格交替）。
 */
@Component
public class PlatformStickyRouteFilter implements GlobalFilter, Ordered {

    private final String platformService;

    public PlatformStickyRouteFilter(
            @Value("${parallax.edge.platform-service:parallax-platform}") String platformService) {
        this.platformService = platformService;
    }

    @Override
    public Mono<Void> filter(ServerWebExchange exchange, GatewayFilterChain chain) {
        URI url = exchange.getAttribute(ServerWebExchangeUtils.GATEWAY_REQUEST_URL_ATTR);
        String chosen = exchange.getAttribute(EdgeAuthorizationFilter.CHOSEN_PLATFORM_URI_ATTR);
        if (url != null
                && chosen != null
                && "lb".equalsIgnoreCase(url.getScheme())
                && platformService.equalsIgnoreCase(url.getHost())) {
            URI instance = URI.create(chosen);
            URI target = UriComponentsBuilder.fromUri(url)
                    .scheme(instance.getScheme())
                    .host(instance.getHost())
                    .port(instance.getPort())
                    .build(true)
                    .toUri();
            exchange.getAttributes().put(ServerWebExchangeUtils.GATEWAY_REQUEST_URL_ATTR, target);
        }
        return chain.filter(exchange);
    }

    @Override
    public int getOrder() {
        return RouteToRequestUrlFilter.ROUTE_TO_URL_FILTER_ORDER + 50;
    }
}
