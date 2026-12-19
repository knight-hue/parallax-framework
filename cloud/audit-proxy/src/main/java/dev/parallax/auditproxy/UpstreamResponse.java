package dev.parallax.auditproxy;

import java.io.InputStream;
import java.net.http.HttpHeaders;

/** 引擎响应（响应体保持流式，不缓冲）。 */
public record UpstreamResponse(int status, HttpHeaders headers, InputStream body) {}
