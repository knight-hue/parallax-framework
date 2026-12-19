package dev.parallax.auditproxy;

import java.util.Map;

import org.springframework.cloud.openfeign.FeignClient;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;

/** 平台内部代理端点（OpenFeign + Nacos 负载均衡）：只做提交登记 / 回填 / 失败标记。 */
@FeignClient(
        name = "parallax-platform",
        contextId = "platformProxyClient",
        url = "${parallax.platform.feign-url:}",
        path = "/api/v1/internal/proxy",
        configuration = InternalFeignConfig.class)
public interface PlatformProxyClient {

    record SubmissionsRequest(String credentialId, String repoPath, String question) {}

    record AttachRequest(String runId) {}

    record FailRequest(String reason) {}

    @PostMapping("/submissions")
    Map<String, Object> submissions(@RequestBody SubmissionsRequest request);

    @PostMapping("/submissions/{id}/attach")
    Map<String, Object> attach(@PathVariable("id") String id, @RequestBody AttachRequest request);

    @PostMapping("/submissions/{id}/fail")
    Map<String, Object> fail(@PathVariable("id") String id, @RequestBody FailRequest request);
}
