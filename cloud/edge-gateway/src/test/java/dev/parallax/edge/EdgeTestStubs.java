package dev.parallax.edge;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Function;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

/**
 * 测试用本地 HTTP 桩：一个扮演平台服务（含 /internal/proxy/authorize），
 * 一个扮演 audit-proxy。全部真实走 HTTP，不 mock 协议层。
 */
public final class EdgeTestStubs {

    public static final ObjectMapper MAPPER = new ObjectMapper();
    public static final int PLATFORM_PORT;
    public static final int AUDIT_PORT;

    public static final AtomicInteger AUTHORIZE_CALLS = new AtomicInteger();
    public static final AtomicInteger PLATFORM_ROUTE_CALLS = new AtomicInteger();
    public static final AtomicInteger AUDIT_CALLS = new AtomicInteger();
    public static final List<String> PLATFORM_ROUTE_PATHS = new CopyOnWriteArrayList<>();

    public static volatile String lastAuthorizeBody = "";
    public static volatile Map<String, String> lastPlatformHeaders = Map.of();
    public static volatile Map<String, String> lastAuditHeaders = Map.of();
    public static volatile int lastAuditBodyLength = -1;
    public static volatile String lastAuditBody = "";

    public static volatile Function<String, String> authorizeResponder =
            body -> "{\"allowed\":true,\"operator\":\"alice\",\"role\":\"ADMIN\",\"credentialId\":\"cred-1\"}";
    public static volatile int authorizeHttpStatus = 200;
    public static volatile int platformRouteStatus = 200;
    public static volatile int auditStatus = 200;
    public static volatile int sseDelayMs = 800;

    static {
        try {
            HttpServer platform = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            platform.setExecutor(Executors.newCachedThreadPool());
            platform.createContext("/", ex -> {
                try {
                    String path = ex.getRequestURI().getPath();
                    byte[] body = ex.getRequestBody().readAllBytes();
                    if (path.equals("/api/v1/internal/proxy/authorize")) {
                        AUTHORIZE_CALLS.incrementAndGet();
                        lastAuthorizeBody = new String(body, StandardCharsets.UTF_8);
                        if (authorizeHttpStatus != 200) {
                            respond(ex, authorizeHttpStatus, "{\"error\":\"down\"}");
                            return;
                        }
                        respond(ex, 200, authorizeResponder.apply(lastAuthorizeBody));
                        return;
                    }
                    PLATFORM_ROUTE_CALLS.incrementAndGet();
                    PLATFORM_ROUTE_PATHS.add(ex.getRequestMethod() + " " + path);
                    lastPlatformHeaders = headerMap(ex.getRequestHeaders());
                    if (platformRouteStatus != 200) {
                        respond(ex, platformRouteStatus, "{\"error\":\"platform error\"}");
                        return;
                    }
                    respond(ex, 200, echo("platform", path, ex));
                } catch (Exception e) {
                    safeError(ex);
                } finally {
                    ex.close();
                }
            });
            platform.start();
            PLATFORM_PORT = platform.getAddress().getPort();

            HttpServer audit = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            audit.setExecutor(Executors.newCachedThreadPool());
            audit.createContext("/", ex -> {
                try {
                    String path = ex.getRequestURI().getPath();
                    byte[] body = ex.getRequestBody().readAllBytes();
                    AUDIT_CALLS.incrementAndGet();
                    lastAuditHeaders = headerMap(ex.getRequestHeaders());
                    lastAuditBodyLength = body.length;
                    lastAuditBody = new String(body, StandardCharsets.UTF_8);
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
                    if (auditStatus != 200) {
                        respond(ex, auditStatus, "{\"error\":\"audit error\"}");
                        return;
                    }
                    if (path.equals("/api/v1/audits") && "POST".equalsIgnoreCase(ex.getRequestMethod())) {
                        Map<String, Object> resp = new LinkedHashMap<>();
                        resp.put("run_id", "run-42");
                        resp.put("service", "audit-proxy");
                        resp.put("len", body.length);
                        resp.put("headers", headerMap(ex.getRequestHeaders()));
                        respond(ex, 202, MAPPER.writeValueAsString(resp));
                        return;
                    }
                    respond(ex, 200, echo("audit-proxy", path, ex));
                } catch (Exception e) {
                    safeError(ex);
                } finally {
                    ex.close();
                }
            });
            audit.start();
            AUDIT_PORT = audit.getAddress().getPort();
        } catch (IOException e) {
            throw new ExceptionInInitializerError(e);
        }
    }

    private EdgeTestStubs() {}

    public static void reset() {
        AUTHORIZE_CALLS.set(0);
        PLATFORM_ROUTE_CALLS.set(0);
        PLATFORM_ROUTE_PATHS.clear();
        AUDIT_CALLS.set(0);
        lastAuthorizeBody = "";
        lastPlatformHeaders = Map.of();
        lastAuditHeaders = Map.of();
        lastAuditBodyLength = -1;
        lastAuditBody = "";
        authorizeResponder =
                body -> "{\"allowed\":true,\"operator\":\"alice\",\"role\":\"ADMIN\",\"credentialId\":\"cred-1\"}";
        authorizeHttpStatus = 200;
        platformRouteStatus = 200;
        auditStatus = 200;
        sseDelayMs = 800;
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

    private static String echo(String service, String path, HttpExchange ex) throws IOException {
        Map<String, Object> resp = new LinkedHashMap<>();
        resp.put("service", service);
        resp.put("path", path);
        resp.put("headers", headerMap(ex.getRequestHeaders()));
        return MAPPER.writeValueAsString(resp);
    }

    private static void respond(HttpExchange ex, int status, String json) throws IOException {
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
            // headers already sent (e.g. SSE) — nothing else to do
        }
    }
}
