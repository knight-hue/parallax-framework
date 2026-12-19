package dev.parallax.edge;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.cloud.context.config.annotation.RefreshScope;
import org.springframework.stereotype.Component;

/**
 * 可从 Nacos 配置热更新的运行标签。
 *
 * <p>用 {@code @RefreshScope} 让配置中心修改 {@code parallax.runtime.label} 后，无需重启即可
 * 在响应头 {@code X-Parallax-Runtime-Label} 中观察到新值。
 */
@Component
@RefreshScope
public class RuntimeLabel {

    private final String label;

    public RuntimeLabel(@Value("${parallax.runtime.label:edge-default}") String label) {
        this.label = label;
    }

    public String label() {
        return label;
    }
}
