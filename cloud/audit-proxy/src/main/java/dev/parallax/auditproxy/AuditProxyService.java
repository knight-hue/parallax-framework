package dev.parallax.auditproxy;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.regex.Pattern;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import io.github.resilience4j.circuitbreaker.CallNotPermittedException;

import jakarta.servlet.http.HttpServletRequest;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

import feign.FeignException;

/**
 * 审计转发核心：白名单 → 向平台登记提交（有 API Key 凭据时）→ 转发引擎 → 原样流式回写 →
 * 有界读取提交响应的 run_id 并回填。鉴权、配额、限流已在边缘网关一次性完成，
 * 本服务只信任 {@link EdgeTrustVerifier} 校验过的信任头。
 */
@Service
public class AuditProxyService {

    private static final Logger log = LoggerFactory.getLogger(AuditProxyService.class);

    /** 与平台 ProxyController 相同的白名单契约（改上游端点时必须同步）。 */
    private static final Pattern ALLOWED = Pattern.compile(
            "^/(health|ready)$"
                    + "|^/api/v1/meta$"
                    + "|^/api/v1/audits(/[A-Za-z0-9_-]{1,64})?(/(events|result|report|receipts))?$"
                    + "|^/api/v1/audits/[A-Za-z0-9_-]{1,64}/repairs(/[a-f0-9]{32}(/approve)?)?$");

    private static final int MAX_CAPTURE_BYTES = 64 * 1024;
    public static final String ERROR_NOT_FOUND = "接口不存在";
    public static final String ERROR_UPSTREAM_CONNECTION = "编排服务连接失败，请稍后重试";
    public static final String ERROR_UPSTREAM_UNAVAILABLE = "编排服务暂时不可用（熔断保护中），请稍后重试";

    private final EngineForwarder forwarder;
    private final PlatformProxyClient platform;
    private final ObjectMapper mapper;

    public AuditProxyService(
            EngineForwarder forwarder, PlatformProxyClient platform, ObjectMapper mapper) {
        this.forwarder = forwarder;
        this.platform = platform;
        this.mapper = mapper;
    }

    public static String whitelistPattern() {
        return ALLOWED.pattern();
    }

    public ResponseEntity<StreamingResponseBody> forward(
            HttpServletRequest request, boolean nonIdempotent, byte[] body) {
        String path = request.getRequestURI();
        if (!ALLOWED.matcher(path).matches()) {
            return json(HttpStatus.NOT_FOUND, "{\"success\":false,\"error\":\"" + ERROR_NOT_FOUND + "\"}");
        }

        Map<String, String> headers = new HashMap<>();
        headers.put(TraceFilter.TRACE_HEADER, TraceFilter.currentTraceId());
        String operatorEncoded = attribute(request, EdgeTrustVerifier.ATTR_OPERATOR_ENCODED);
        if (operatorEncoded != null && !operatorEncoded.isBlank()) {
            headers.put("X-Parallax-Operator", operatorEncoded);
        }
        String credentialId = attribute(request, EdgeTrustVerifier.ATTR_CREDENTIAL_ID);
        if (credentialId != null && !credentialId.isBlank()) {
            headers.put("X-Parallax-Credential-Id", credentialId);
        }
        String lastEventId = request.getHeader("Last-Event-ID");
        if (lastEventId != null && !lastEventId.isBlank()) {
            headers.put("Last-Event-ID", lastEventId);
        }
        String traceparent = request.getHeader("traceparent");
        if (traceparent != null && traceparent.matches("^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")) {
            headers.put("traceparent", traceparent);
        }

        String submissionId = null;
        if (nonIdempotent
                && "/api/v1/audits".equals(path)
                && credentialId != null
                && !credentialId.isBlank()) {
            try {
                Map<String, Object> registered = platform.submissions(
                        new PlatformProxyClient.SubmissionsRequest(
                                credentialId, readText(body, "repo"), readText(body, "question")));
                Object id = registered == null ? null : registered.get("submissionId");
                submissionId = id == null ? null : String.valueOf(id);
            } catch (FeignException ex) {
                log.warn("登记提交失败：{}", ex.getClass().getSimpleName());
                return json(HttpStatus.SERVICE_UNAVAILABLE,
                        "{\"success\":false,\"error\":\"平台服务暂时不可用，请稍后重试\"}");
            }
        }

        try {
            UpstreamResponse response = nonIdempotent
                    ? forwarder.sendNonIdempotent(
                            request.getMethod(), path, request.getQueryString(), headers, body)
                    : forwarder.sendIdempotent(
                            request.getMethod(), path, request.getQueryString(), headers);
            return stream(response, submissionId, response.status() < 300);
        } catch (CallNotPermittedException ex) {
            markFailed(submissionId, "熔断保护中，未转发");
            return json(HttpStatus.SERVICE_UNAVAILABLE,
                    "{\"success\":false,\"error\":\"" + ERROR_UPSTREAM_UNAVAILABLE + "\"}");
        } catch (IOException ex) {
            markFailed(submissionId, "上游连接失败：" + ex.getMessage());
            return json(HttpStatus.BAD_GATEWAY,
                    "{\"success\":false,\"error\":\"" + ERROR_UPSTREAM_CONNECTION + "\"}");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            markFailed(submissionId, "请求被中断");
            return json(HttpStatus.SERVICE_UNAVAILABLE,
                    "{\"success\":false,\"error\":\"请求被中断\"}");
        } catch (RuntimeException ex) {
            log.warn("转发异常：{}: {}", ex.getClass().getSimpleName(), ex.getMessage());
            markFailed(submissionId, "上游调用异常");
            return json(HttpStatus.SERVICE_UNAVAILABLE,
                    "{\"success\":false,\"error\":\"" + ERROR_UPSTREAM_UNAVAILABLE + "\"}");
        }
    }

    private ResponseEntity<StreamingResponseBody> stream(
            UpstreamResponse response, String submissionId, boolean captureRunId) {
        String contentType = response.headers().firstValue("Content-Type")
                .orElse(MediaType.APPLICATION_JSON_VALUE);
        ResponseEntity.BodyBuilder builder = ResponseEntity.status(response.status())
                .contentType(MediaType.parseMediaType(contentType))
                .cacheControl(CacheControl.noCache())
                .header("X-Accel-Buffering", "no");

        if (captureRunId && submissionId != null) {
            byte[] payload = readBounded(response.body());
            attach(submissionId, extractRunId(payload));
            return builder.body(out -> {
                out.write(payload);
                out.flush();
            });
        }
        return builder.body(out -> {
            try (InputStream in = response.body()) {
                byte[] buffer = new byte[8192];
                int read;
                while ((read = in.read(buffer)) != -1) {
                    out.write(buffer, 0, read);
                    // 每个分块立即 flush，SSE 才能实时到达客户端（transferTo 不会逐块 flush）
                    out.flush();
                }
            }
        });
    }

    private void attach(String submissionId, String runId) {
        if (runId == null || runId.isBlank()) {
            return;
        }
        try {
            platform.attach(submissionId, new PlatformProxyClient.AttachRequest(runId));
        } catch (FeignException ex) {
            log.warn("回填上游 run_id 失败：{}", ex.getClass().getSimpleName());
        }
    }

    private void markFailed(String submissionId, String reason) {
        if (submissionId == null) {
            return;
        }
        try {
            platform.fail(submissionId, new PlatformProxyClient.FailRequest(reason));
        } catch (FeignException ex) {
            log.warn("标记提交失败状态失败：{}", ex.getClass().getSimpleName());
        }
    }

    private byte[] readBounded(InputStream in) {
        try (in) {
            return in.readNBytes(MAX_CAPTURE_BYTES);
        } catch (IOException ex) {
            return new byte[0];
        }
    }

    private String extractRunId(byte[] payload) {
        JsonNode node = parse(payload);
        if (node == null) {
            return null;
        }
        JsonNode runId = node.get("run_id");
        return runId == null || runId.isNull() ? null : runId.asText();
    }

    private String readText(byte[] body, String field) {
        JsonNode node = parse(body);
        if (node == null) {
            return null;
        }
        JsonNode value = node.get(field);
        return value == null || value.isNull() ? null : value.asText();
    }

    private JsonNode parse(byte[] payload) {
        if (payload == null || payload.length == 0) {
            return null;
        }
        try {
            return mapper.readTree(new String(payload, StandardCharsets.UTF_8));
        } catch (IOException ex) {
            return null;
        }
    }

    private ResponseEntity<StreamingResponseBody> json(HttpStatus status, String payload) {
        byte[] bytes = payload.getBytes(StandardCharsets.UTF_8);
        return ResponseEntity.status(status)
                .contentType(MediaType.APPLICATION_JSON)
                .contentLength(bytes.length)
                .body(out -> {
                    out.write(bytes);
                    out.flush();
                });
    }

    private static String attribute(HttpServletRequest request, String name) {
        Object value = request.getAttribute(name);
        return value == null ? null : String.valueOf(value);
    }
}
