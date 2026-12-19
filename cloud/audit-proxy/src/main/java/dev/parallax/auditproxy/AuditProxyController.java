package dev.parallax.auditproxy;

import jakarta.servlet.http.HttpServletRequest;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

/** 与平台内置 ProxyController 同契约的端点映射（云化档由本服务承担审计转发）。 */
@RestController
public class AuditProxyController {

    private final AuditProxyService service;

    public AuditProxyController(AuditProxyService service) {
        this.service = service;
    }

    @GetMapping({"/health", "/ready", "/api/v1/meta", "/api/v1/audits", "/api/v1/audits/**"})
    public ResponseEntity<StreamingResponseBody> forwardGet(HttpServletRequest request) {
        return service.forward(request, false, null);
    }

    @PostMapping("/api/v1/audits")
    public ResponseEntity<StreamingResponseBody> forwardPost(
            HttpServletRequest request, @RequestBody(required = false) byte[] body) {
        return service.forward(request, true, body);
    }

    @DeleteMapping("/api/v1/audits/**")
    public ResponseEntity<StreamingResponseBody> cancel(HttpServletRequest request) {
        return service.forward(request, false, null);
    }

    @PostMapping({"/api/v1/audits/{runId}/repairs", "/api/v1/audits/{runId}/repairs/{repairId}/approve"})
    public ResponseEntity<StreamingResponseBody> forwardRepair(
            HttpServletRequest request, @RequestBody byte[] body) {
        return service.forward(request, true, body);
    }
}
