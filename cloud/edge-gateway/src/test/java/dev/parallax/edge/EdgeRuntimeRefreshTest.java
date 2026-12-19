package dev.parallax.edge;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.util.TestPropertyValues;
import org.springframework.cloud.context.refresh.ContextRefresher;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.test.annotation.DirtiesContext;

@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class EdgeRuntimeRefreshTest extends EdgeIntegrationTestBase {

    @Autowired
    private ConfigurableApplicationContext context;

    @Autowired
    private ContextRefresher refresher;

    @Test
    void runtimeLabelRefreshesWithoutRestart() {
        assertThat(rest.getForEntity("/api/v1/meta", String.class)
                .getHeaders().getFirst("X-Parallax-Runtime-Label")).isEqualTo("edge-test");

        TestPropertyValues.of("parallax.runtime.label=refreshed-v2").applyTo(context);
        refresher.refresh();

        assertThat(rest.getForEntity("/api/v1/meta", String.class)
                .getHeaders().getFirst("X-Parallax-Runtime-Label")).isEqualTo("refreshed-v2");
    }
}
