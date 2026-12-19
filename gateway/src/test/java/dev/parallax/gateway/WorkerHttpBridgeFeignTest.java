package dev.parallax.gateway;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.InetSocketAddress;
import java.time.Instant;
import java.util.concurrent.atomic.AtomicInteger;

import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.databind.json.JsonMapper;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import com.sun.net.httpserver.HttpServer;

import org.junit.jupiter.api.Test;

import dev.parallax.gateway.platform.WorkerHttpBridge;
import dev.parallax.gateway.task.WorkerTask;

/** Feign 版 WorkerHttpBridge 的边界语义：过期 DISPATCH 不发起调用、CANCEL 走独立路径、非法消息拒收。 */
class WorkerHttpBridgeFeignTest {

    private final JsonMapper mapper = JsonMapper.builder()
            .addModule(new JavaTimeModule())
            .disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS)
            .build();

    private String taskJson(Instant deadline) throws Exception {
        return mapper.writeValueAsString(new WorkerTask(
                1, "task-1", 1, 1, "org", "project", "repository",
                "a".repeat(40), "policy", 100, deadline, null));
    }

    @Test
    void expiredDispatchIsAcknowledgedWithoutCallingWorker() throws Exception {
        AtomicInteger calls = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            calls.incrementAndGet();
            exchange.getRequestBody().readAllBytes();
            exchange.sendResponseHeaders(202, -1);
            exchange.close();
        });
        server.start();
        try {
            var bridge = new WorkerHttpBridge("http://127.0.0.1:" + server.getAddress().getPort(), "tok");
            String expired = taskJson(Instant.now().minusSeconds(30));
            assertThat(bridge.deliver("DISPATCH", expired)).isEqualTo(WorkerHttpBridge.Delivery.ACK);
            assertThat(calls.get()).isZero();
        } finally {
            server.stop(0);
        }
    }

    @Test
    void cancelUsesCancelPathAndUnknownKindIsDeadLetter() throws Exception {
        AtomicInteger executeCalls = new AtomicInteger();
        AtomicInteger cancelCalls = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/api/v1/platform-worker/execute", exchange -> {
            executeCalls.incrementAndGet();
            exchange.getRequestBody().readAllBytes();
            exchange.sendResponseHeaders(202, -1);
            exchange.close();
        });
        server.createContext("/api/v1/platform-worker/cancel", exchange -> {
            cancelCalls.incrementAndGet();
            assertThat(exchange.getRequestHeaders().getFirst("X-Internal-Token")).isEqualTo("tok");
            assertThat(exchange.getRequestHeaders().getFirst("X-Trace-Id"))
                    .matches("[A-Za-z0-9_-]{1,64}");
            exchange.getRequestBody().readAllBytes();
            exchange.sendResponseHeaders(202, -1);
            exchange.close();
        });
        server.start();
        try {
            var bridge = new WorkerHttpBridge("http://127.0.0.1:" + server.getAddress().getPort(), "tok");
            String payload = taskJson(Instant.now().plusSeconds(3600));
            assertThat(bridge.deliver("CANCEL", payload)).isEqualTo(WorkerHttpBridge.Delivery.ACK);
            assertThat(bridge.deliver("SOMETHING_ELSE", payload)).isEqualTo(WorkerHttpBridge.Delivery.DEAD_LETTER);
            assertThat(bridge.deliver("DISPATCH", "{\"unexpected\":true}"))
                    .isEqualTo(WorkerHttpBridge.Delivery.DEAD_LETTER);
            assertThat(cancelCalls.get()).isEqualTo(1);
            assertThat(executeCalls.get()).isZero();
        } finally {
            server.stop(0);
        }
    }
}
