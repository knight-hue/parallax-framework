package dev.parallax.auditproxy;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

/** 测试用本地 HTTP 桩：平台内部代理端点桩 + Python 引擎桩。 */
public final class AuditProxyTestStubs {

    public static final ObjectMapper MAPPER = new ObjectMapper();
    public static final int PLATFORM_PORT;
    public static final int ENGINE_PORT;

    public static final AtomicInteger ENGINE_CALLS = new AtomicInteger();
    public static final List<String> PLATFORM_CALLS = new CopyOnWriteArrayList<>();
    public static final List<String> PLATFORM_BODIES = new CopyOnWriteArrayList<>();
    public static final AtomicInteger PLATFORM_CALLS_WITH_TOKEN = new AtomicInteger();

    public static volatile Map<String, String> lastEngineHeaders = Map.of();
    public static volatile Map<String, String> lastPlatformHeaders = Map.of();
    public static volatile int lastEngineBodyLength = -1;
    public static volatile int engineStatus = 200;
    public static volatile int platformStatus = 200;
    public static volatile int sseDelayMs = 1500;

    static {
        try {
            HttpServer platform = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            platform.setExecutor(Executors.newCachedThreadPool());
            platform.createContext("/", ex -> {
                try {
                    String path = ex.getRequestURI().getPath();
                    byte[] body = ex.getRequestBody().readAllBytes();
                    lastPlatformHeaders = headerMap(ex.getRequestHeaders());
                    if ("test-internal-token".equals(
                            ex.getRequestHeaders().getFirst("X-Internal-Token"))) {
                        PLATFORM_CALLS_WITH_TOKEN.incrementAndGet();
                    }
                    PLATFORM_CALLS.add(ex.getRequestMethod() + " " + path);
                    PLATFORM_BODIES.add(new String(body, StandardCharsets.UTF_8));
                    if (platformStatus != 200) {
                        respond(ex, platformStatus, "{\"error\":\"platform error\"}");
                        return;
                    }
                    if (path.equals("/api/v1/internal/proxy/submissions")) {
                        JsonNode req = MAPPER.readTree(body);
                        String id = req.hasNonNull("credentialId") ? "sub-1" : null;
                        respondRaw(ex, 200,
                                id == null
                                        ? "{\"submissionId\":null}"
                                        : MAPPER.writeValueAsString(Map.of("submissionId", id)));
                        return;
                    }
                    if (path.endsWith("/attach")) {
                        respond(ex, 200, "{\"ok\":true}");
                        return;
                    }
                    if (path.endsWith("/fail")) {
                        respond(ex, 200, "{\"ok\":true}");
                        return;
                    }
                    respond(ex, 404, "{\"error\":\"not found\"}");
                } catch (Exception e) {
                    safeError(ex);
                } finally {
                    ex.close();
                }
            });
            platform.start();
            PLATFORM_PORT = platform.getAddress().getPort();

            HttpServer engine = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            engine.setExecutor(Executors.newCachedThreadPool());
            engine.createContext("/", ex -> {
                try {
                    String path = ex.getRequestURI().getPath();
                    byte[] body = ex.getRequestBody().readAllBytes();
                    ENGINE_CALLS.incrementAndGet();
                    lastEngineHeaders = headerMap(ex.getRequestHeaders());
                    lastEngineBodyLength = body.length;
                    if (path.equals("/api/v1/audits/demo/events")) {
                        ex.getResponseHeaders().set("Content-Type", "text/event-stream");
                        ex.sendResponseHeaders(200, 0);
                        OutputStream out = ex.getResponseBody();
                        out.write("data: one\n\n".getBytes(StandardCharsets.UTF_8));
                        out.flush();
                        Thread.sleep(sseDelayMs);
                        out.write("data: two\n\n".getBytes(StandardCharsets.UTF_8));
                        out.flush();
                        return;
                    }
                    if (engineStatus != 200) {
                        respond(ex, engineStatus, "{\"error\":\"engine error\"}");
                        return;
                    }
                    if (path.equals("/api/v1/audits") && "POST".equalsIgnoreCase(ex.getRequestMethod())) {
                        respond(ex, 202, "{\"run_id\":\"run-77\",\"len\":" + body.length + "}");
                        return;
                    }
                    Map<String, Object> resp = new LinkedHashMap<>();
                    resp.put("service", "engine");
                    resp.put("path", path);
                    resp.put("headers", headerMap(ex.getRequestHeaders()));
                    respond(ex, 200, MAPPER.writeValueAsString(resp));
                } catch (Exception e) {
                    safeError(ex);
                } finally {
                    ex.close();
                }
            });
            engine.start();
            ENGINE_PORT = engine.getAddress().getPort();
        } catch (IOException e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    private AuditProxyTestStubs() {}

    public static void reset() {
        ENGINE_CALLS.set(0);
        PLATFORM_CALLS.clear();
        PLATFORM_BODIES.clear();
        PLATFORM_CALLS_WITH_TOKEN.set(0);
        lastEngineHeaders = Map.of();
        lastPlatformHeaders = Map.of();
        lastEngineBodyLength = -1;
        engineStatus = 200;
        platformStatus = 200;
        sseDelayMs = 1500;
    }

    static Map<String, String> headerMap(Headers headers) {
        Map<String, String> out = new LinkedHashMap<>();
        for (Map.Entry<String, List<String>> entry : headers.entrySet()) {
            if (!entry.getValue().isEmpty()) {
                out.put(entry.getKey().toLowerCase(), entry.getValue().get(0));
            }
        }
        return out;
    }

    private static void respond(HttpExchange ex, int status, String json) throws IOException {
        respondRaw(ex, status, json);
    }

    private static void respondRaw(HttpExchange ex, int status, String json) throws IOException {
        byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(status, bytes.length);
        try (OutputStream out = ex.getResponseBody()) {
            out.write(bytes);
        }
    }

    private static void safeError(HttpExchange ex) {
        try {
            respond(ex, 500, "{\"error\":\"stub failure\"}");
        } catch (Exception ignored) {
            // headers already sent
        }
    }
}
