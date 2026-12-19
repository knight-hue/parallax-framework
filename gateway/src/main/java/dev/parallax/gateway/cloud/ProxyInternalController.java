package dev.parallax.gateway.cloud;

import java.util.LinkedHashMap;
import java.util.Map;

import dev.parallax.gateway.config.ParallaxProperties;
import dev.parallax.gateway.runs.RunService;

import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 云化档内部端点（仅边缘网关与 audit-proxy 携带 {@code X-Internal-Token} 调用）：
 * 一次授权判定，以及审计提交记录的登记 / 回填 / 失败标记。
 */
@RestController
@RequestMapping("/api/v1/internal/proxy")
public class ProxyInternalController {

    public record SubmissionsRequest(String credentialId, String repoPath, String question) {}

    public record AttachRequest(String runId) {}

    public record FailRequest(String reason) {}

    private final InternalTokenGuard tokenGuard;
    private final ProxyAuthorizeService authorizeService;
    private final RunService runService;
    private final ParallaxProperties props;

    public ProxyInternalController(
            InternalTokenGuard tokenGuard,
            ProxyAuthorizeService authorizeService,
            RunService runService,
            ParallaxProperties props) {
        this.tokenGuard = tokenGuard;
        this.authorizeService = authorizeService;
        this.runService = runService;
        this.props = props;
    }

    @PostMapping("/authorize")
    public ProxyAuthorizeService.AuthorizeResult authorize(
            @RequestHeader(value = "X-Internal-Token", required = false) String token,
            @RequestBody ProxyAuthorizeService.AuthorizeRequest request) {
        tokenGuard.require(token);
        return authorizeService.authorize(request);
    }

    @PostMapping("/submissions")
    public Map<String, Object> submissions(
            @RequestHeader(value = "X-Internal-Token", required = false) String token,
            @RequestBody SubmissionsRequest request) {
        tokenGuard.require(token);
        String submissionId = null;
        if (props.getIdentity().isEnabled()
                && request != null
                && request.credentialId() != null
                && !request.credentialId().isBlank()) {
            submissionId = runService.registerSubmission(
                    request.credentialId(), request.repoPath(), request.question());
        }
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("submissionId", submissionId);
        return body;
    }

    @PostMapping("/submissions/{id}/attach")
    public Map<String, Object> attach(
            @RequestHeader(value = "X-Internal-Token", required = false) String token,
            @PathVariable String id,
            @RequestBody AttachRequest request) {
        tokenGuard.require(token);
        runService.attachUpstreamRunId(id, request == null ? null : request.runId());
        return Map.of("ok", true);
    }

    @PostMapping("/submissions/{id}/fail")
    public Map<String, Object> fail(
            @RequestHeader(value = "X-Internal-Token", required = false) String token,
            @PathVariable String id,
            @RequestBody FailRequest request) {
        tokenGuard.require(token);
        runService.markFailed(id, request == null ? null : request.reason());
        return Map.of("ok", true);
    }
}
