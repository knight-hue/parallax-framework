package dev.parallax.gateway.cloud;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

import dev.parallax.gateway.common.ApiException;
import dev.parallax.gateway.config.ParallaxProperties;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

/** 内部接口令牌校验（与 PlatformWorkerController 的规则一致，供云化档内部端点复用）。 */
@Component
public class InternalTokenGuard {

    private final ParallaxProperties props;

    public InternalTokenGuard(ParallaxProperties props) {
        this.props = props;
    }

    public void require(String token) {
        String expected = props.getGateway().getInternalToken();
        if (expected == null || expected.isBlank()) {
            throw new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "Worker ingress is not configured");
        }
        if (token == null
                || !MessageDigest.isEqual(
                        expected.getBytes(StandardCharsets.UTF_8), token.getBytes(StandardCharsets.UTF_8))) {
            throw ApiException.unauthorized("Worker credential required");
        }
    }
}
