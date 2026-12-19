package dev.parallax.gateway.cloud;

import java.net.InetAddress;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.client.ServiceInstance;
import org.springframework.cloud.client.discovery.DiscoveryClient;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

/** 云化档状态与取证端点（内部令牌保护）：实例地址、运行标签、Nacos 注册实例、Feign 调引擎结果。 */
@RestController
public class CloudStatusController {

    private final InternalTokenGuard tokenGuard;
    private final CloudRuntimeConfig runtimeConfig;
    private final ObjectProvider<DiscoveryClient> discoveryClient;
    private final ObjectProvider<EngineMetaClient> engineMetaClient;
    private final int serverPort;
    private final String instanceId;

    public CloudStatusController(
            InternalTokenGuard tokenGuard,
            CloudRuntimeConfig runtimeConfig,
            ObjectProvider<DiscoveryClient> discoveryClient,
            ObjectProvider<EngineMetaClient> engineMetaClient,
            @Value("${server.port:8080}") int serverPort,
            @Value("${spring.application.name:parallax-platform}") String applicationName) {
        this.tokenGuard = tokenGuard;
        this.runtimeConfig = runtimeConfig;
        this.discoveryClient = discoveryClient;
        this.engineMetaClient = engineMetaClient;
        this.serverPort = serverPort;
        this.instanceId = hostName() + ":" + serverPort;
    }

    @GetMapping("/api/v1/internal/cloud/status")
    public Map<String, Object> status(
            @RequestHeader(value = "X-Internal-Token", required = false) String token) {
        tokenGuard.require(token);
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("instance", instanceId);
        body.put("runtime", Map.of("label", runtimeConfig.label()));
        body.put("discovery", discovery());
        body.put("engine", engineMeta());
        return body;
    }

    private Map<String, Object> discovery() {
        Map<String, Object> out = new LinkedHashMap<>();
        DiscoveryClient client = discoveryClient.getIfAvailable();
        out.put("enabled", client != null);
        out.put("instances", Map.of(
                "parallax-platform", instances(client, "parallax-platform"),
                "parallax-engine", instances(client, "parallax-engine")));
        return out;
    }

    private static List<Map<String, Object>> instances(DiscoveryClient client, String service) {
        List<Map<String, Object>> list = new ArrayList<>();
        if (client == null) {
            return list;
        }
        try {
            for (ServiceInstance instance : client.getInstances(service)) {
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("instanceId", instance.getInstanceId());
                item.put("host", instance.getHost());
                item.put("port", instance.getPort());
                item.put("uri", instance.getUri() == null ? null : instance.getUri().toString());
                list.add(item);
            }
        } catch (RuntimeException ignored) {
            // 注册表不可用时返回空列表，不拖垮状态接口
        }
        return list;
    }

    private Map<String, Object> engineMeta() {
        Map<String, Object> out = new LinkedHashMap<>();
        EngineMetaClient client = engineMetaClient.getIfAvailable();
        if (client == null) {
            out.put("via", "unavailable");
            out.put("error", "EngineMetaClient not configured");
            return out;
        }
        try {
            out.put("via", "feign");
            // 每次状态查询只发一次 Feign 调用，便于用返回的 instance 字段观察负载均衡分布
            out.put("meta", client.meta());
        } catch (RuntimeException ex) {
            out.put("via", "feign");
            out.put("error", ex.getClass().getSimpleName());
        }
        return out;
    }

    private static String hostName() {
        try {
            return InetAddress.getLocalHost().getHostName();
        } catch (Exception ex) {
            return "unknown";
        }
    }
}
