package dev.parallax.gateway.cloud;

import java.util.Map;

import org.springframework.cloud.openfeign.FeignClient;
import org.springframework.web.bind.annotation.GetMapping;

/** 声明式调用 Python 引擎的元数据接口（云化档通过 Nacos 负载均衡；独立档可按需直连）。 */
@FeignClient(
        name = "${parallax.engine.service-name:parallax-engine}",
        contextId = "engineMetaClient",
        url = "${parallax.engine.feign-url:}",
        configuration = EngineFeignConfiguration.class)
public interface EngineMetaClient {

    @GetMapping("/health")
    Map<String, Object> health();

    @GetMapping("/api/v1/meta")
    Map<String, Object> meta();
}
