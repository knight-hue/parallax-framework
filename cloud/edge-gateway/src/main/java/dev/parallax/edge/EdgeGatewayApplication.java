package dev.parallax.edge;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;

/** Parallax 边缘网关：Spring Cloud Gateway（WebFlux）。 */
@SpringBootApplication
@ConfigurationPropertiesScan
public class EdgeGatewayApplication {

    public static void main(String[] args) {
        SpringApplication.run(EdgeGatewayApplication.class, args);
    }
}
