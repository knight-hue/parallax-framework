package dev.parallax.auditproxy;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.cloud.openfeign.EnableFeignClients;

/** Parallax 审计代理服务：把审查请求转发给 Python 引擎（含 SSE 流式），并通过 Feign 调平台做提交登记。 */
@SpringBootApplication
@EnableFeignClients(basePackages = "dev.parallax.auditproxy")
public class AuditProxyApplication {

    public static void main(String[] args) {
        SpringApplication.run(AuditProxyApplication.class, args);
    }
}
