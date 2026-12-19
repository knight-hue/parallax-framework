package dev.parallax.gateway.cloud;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.context.config.annotation.RefreshScope;
import org.springframework.stereotype.Component;

/** 可由 Nacos 配置热更新的运行标签（{@code parallax.runtime.label}）。 */
@Component
@RefreshScope
public class CloudRuntimeConfig {

    private final String label;

    public CloudRuntimeConfig(@Value("${parallax.runtime.label:platform-default}") String label) {
        this.label = label;
    }

    public String label() {
        return label;
    }
}
