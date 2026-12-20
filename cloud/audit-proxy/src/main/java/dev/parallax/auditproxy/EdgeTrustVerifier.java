package dev.parallax.auditproxy;

import java.io.IOException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 信任边界：云化档只允许来自边缘网关的请求。校验内部信任令牌（{@code X-Parallax-Edge-Auth}）
 * 与 {@code parallax.edge.trust-token} 恒定时间匹配，通过后把主体头放进请求属性供转发使用；
 * 不匹配直接 401（鉴权、配额、限流已在网关一次性完成，本服务不再重复查库）。
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 20)
public class EdgeTrustVerifier extends OncePerRequestFilter {

    public static final String ATTR_OPERATOR_ENCODED = "parallax.edge.operatorEncoded";
    public static final String ATTR_OPERATOR = "parallax.edge.operator";
    public static final String ATTR_CREDENTIAL_ID = "parallax.edge.credentialId";

    private final String trustToken;
    private final String previousTrustToken;

    public EdgeTrustVerifier(
            @Value("${parallax.edge.trust-token:}") String trustToken,
            @Value("${parallax.edge.trust-token-previous:}") String previousTrustToken) {
        this.trustToken = trustToken == null ? "" : trustToken;
        this.previousTrustToken = previousTrustToken == null ? "" : previousTrustToken;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        return request.getRequestURI().startsWith("/actuator");
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String supplied = request.getHeader("X-Parallax-Edge-Auth");
        boolean ok = supplied != null
                && (matches(trustToken, supplied) || matches(previousTrustToken, supplied));
        if (!ok) {
            byte[] body = "{\"success\":false,\"error\":\"未提供有效的访问令牌\"}"
                    .getBytes(StandardCharsets.UTF_8);
            response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
            response.setCharacterEncoding(StandardCharsets.UTF_8.name());
            response.setContentLength(body.length);
            response.getOutputStream().write(body);
            return;
        }
        String operatorEncoded = request.getHeader("X-Parallax-Operator");
        if (operatorEncoded != null && !operatorEncoded.isBlank()) {
            request.setAttribute(ATTR_OPERATOR_ENCODED, operatorEncoded);
            try {
                request.setAttribute(
                        ATTR_OPERATOR, URLDecoder.decode(operatorEncoded, StandardCharsets.UTF_8));
            } catch (IllegalArgumentException ex) {
                request.setAttribute(ATTR_OPERATOR, operatorEncoded);
            }
        }
        String credentialId = request.getHeader("X-Parallax-Credential-Id");
        if (credentialId != null && !credentialId.isBlank()) {
            request.setAttribute(ATTR_CREDENTIAL_ID, credentialId);
        }
        chain.doFilter(request, response);
    }

    private static boolean matches(String expected, String supplied) {
        return expected != null
                && !expected.isBlank()
                && MessageDigest.isEqual(
                        expected.getBytes(StandardCharsets.UTF_8),
                        supplied.getBytes(StandardCharsets.UTF_8));
    }
}
