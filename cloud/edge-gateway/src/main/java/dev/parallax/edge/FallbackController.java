package dev.parallax.edge;

import java.nio.charset.StandardCharsets;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestMethod;
import org.springframework.web.bind.annotation.RestController;

/** CircuitBreaker 打开或路由失败时的兜底响应（与既有熔断文案一致）。 */
@RestController
public class FallbackController {

    private static final String BODY =
            "{\"success\":false,\"error\":\"平台服务暂时不可用（熔断保护中），请稍后重试\"}";

    @RequestMapping(
            value = "/fallback",
            method = {RequestMethod.GET, RequestMethod.POST, RequestMethod.PUT,
                    RequestMethod.DELETE, RequestMethod.PATCH})
    public ResponseEntity<byte[]> fallback() {
        byte[] bytes = BODY.getBytes(StandardCharsets.UTF_8);
        return ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
                .contentType(MediaType.APPLICATION_JSON)
                .contentLength(bytes.length)
                .body(bytes);
    }
}
