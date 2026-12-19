package dev.parallax.gateway.cloud;

import org.springframework.cloud.openfeign.FeignClient;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;

/** 声明式调用 Python 引擎的 Worker 入口（派发执行与取消）。 */
@FeignClient(
        name = "${parallax.engine.service-name:parallax-engine}",
        contextId = "engineWorkerClient",
        url = "${parallax.engine.feign-url:}",
        configuration = EngineFeignConfiguration.class)
public interface EngineWorkerClient {

    @PostMapping(value = "/api/v1/platform-worker/execute", consumes = MediaType.APPLICATION_JSON_VALUE)
    void execute(@RequestBody String payload);

    @PostMapping(value = "/api/v1/platform-worker/cancel", consumes = MediaType.APPLICATION_JSON_VALUE)
    void cancel(@RequestBody String payload);
}
