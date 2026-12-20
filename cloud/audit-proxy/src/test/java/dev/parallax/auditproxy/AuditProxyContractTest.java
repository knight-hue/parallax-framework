package dev.parallax.auditproxy;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.regex.Pattern;

import org.junit.jupiter.api.Test;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/** 从共享合同 contracts/proxy-contract.json 读取白名单与错误文案（与平台侧 ProxyContractTest 同源）。 */
class AuditProxyContractTest {

    private final Pattern allowed = Pattern.compile(AuditProxyService.whitelistPattern());

    private static JsonNode contract() throws Exception {
        Path path = Path.of(System.getProperty("user.dir")).resolve("../../contracts/proxy-contract.json")
                .normalize();
        assertThat(Files.isRegularFile(path)).as("shared contract %s", path).isTrue();
        return new ObjectMapper().readTree(Files.readString(path));
    }

    @Test
    void whitelistMatchesSharedContract() throws Exception {
        JsonNode contract = contract();
        for (JsonNode ok : contract.get("whitelist_allowed")) {
            assertThat(allowed.matcher(ok.asText()).matches()).as(ok.asText()).isTrue();
        }
        for (JsonNode bad : contract.get("whitelist_denied")) {
            assertThat(allowed.matcher(bad.asText()).matches()).as(bad.asText()).isFalse();
        }
    }

    @Test
    void errorMessagesMatchSharedContract() throws Exception {
        JsonNode contract = contract();
        assertThat(AuditProxyService.ERROR_NOT_FOUND).isEqualTo(contract.get("not_found_error").asText());
        assertThat(AuditProxyService.ERROR_UPSTREAM_CONNECTION)
                .isEqualTo(contract.get("upstream_connection_error").asText());
        assertThat(AuditProxyService.ERROR_UPSTREAM_UNAVAILABLE)
                .isEqualTo(contract.get("upstream_unavailable_error").asText());
        assertThat(contract.get("not_found_status").asInt()).isEqualTo(404);
    }
}
