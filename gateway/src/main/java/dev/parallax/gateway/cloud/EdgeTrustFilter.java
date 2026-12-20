package dev.parallax.gateway.cloud;

import java.io.IOException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;

import dev.parallax.gateway.auth.AuthPrincipal;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * 云化档的信任边界：边缘网关一次授权后，用内部信任令牌（{@code X-Parallax-Edge-Auth}）
 * 与主体头把结果下传。只有令牌恒定时间匹配时才写入 SecurityContext 并打上
 * {@code parallax.edge.preauthorized} 标记，让后续 API Key / 配额 / 限流过滤器不重复查库。
 *
 * <p>令牌为空或请求不匹配时什么也不做，既有过滤器链照常（fail closed；独立档与测试不受影响）。
 */
@Component
public class EdgeTrustFilter extends OncePerRequestFilter {

    public static final String TRUST_HEADER = "X-Parallax-Edge-Auth";
    public static final String OPERATOR_HEADER = "X-Parallax-Operator";
    public static final String CREDENTIAL_HEADER = "X-Parallax-Credential-Id";
    public static final String ROLE_HEADER = "X-Parallax-Role";
    public static final String PREAUTHORIZED_ATTR = "parallax.edge.preauthorized";

    private final String trustToken;
    private final String previousTrustToken;

    public EdgeTrustFilter(
            @Value("${parallax.edge.trust-token:}") String trustToken,
            @Value("${parallax.edge.trust-token-previous:}") String previousTrustToken) {
        this.trustToken = trustToken == null ? "" : trustToken;
        this.previousTrustToken = previousTrustToken == null ? "" : previousTrustToken;
    }

    @Override
    protected void doFilterInternal(
            HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String supplied = request.getHeader(TRUST_HEADER);
        if (supplied != null && (matches(trustToken, supplied) || matches(previousTrustToken, supplied))) {
                String operator = decode(request.getHeader(OPERATOR_HEADER));
                String role = request.getHeader(ROLE_HEADER);
                String credentialId = request.getHeader(CREDENTIAL_HEADER);
                AuthPrincipal principal = new AuthPrincipal(
                        operator == null || operator.isBlank() ? "edge" : operator,
                        role == null || role.isBlank() ? AuthPrincipal.ROLE_VIEWER : role,
                        credentialId == null || credentialId.isBlank() ? null : credentialId);
                var authentication = new UsernamePasswordAuthenticationToken(
                        principal,
                        null,
                        List.of(new SimpleGrantedAuthority("ROLE_" + principal.role())));
                SecurityContextHolder.getContext().setAuthentication(authentication);
                request.setAttribute(PREAUTHORIZED_ATTR, Boolean.TRUE);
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

    private static String decode(String value) {
        if (value == null) {
            return null;
        }
        try {
            return URLDecoder.decode(value, StandardCharsets.UTF_8);
        } catch (IllegalArgumentException ex) {
            return value;
        }
    }
}
