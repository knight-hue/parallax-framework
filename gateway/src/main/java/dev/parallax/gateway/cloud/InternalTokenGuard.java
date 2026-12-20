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
        String previous = props.getGateway().getInternalTokenPrevious();
        boolean currentConfigured = expected != null && !expected.isBlank();
        boolean previousConfigured = previous != null && !previous.isBlank();
        if (!currentConfigured && !previousConfigured) {
            throw new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "Worker ingress is not configured");
        }
        if (token == null
                || !(matches(expected, token)
                        || (previousConfigured && matches(previous, token)))) {
            throw ApiException.unauthorized("Worker credential required");
        }
    }

    private static boolean matches(String expected, String supplied) {
        return expected != null
                && !expected.isBlank()
                && MessageDigest.isEqual(
                        expected.getBytes(StandardCharsets.UTF_8),
                        supplied.getBytes(StandardCharsets.UTF_8));
    }
}
