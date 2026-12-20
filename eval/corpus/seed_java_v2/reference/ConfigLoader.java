package dev.parallax.corpus.reference;

import java.util.Map;

/** 配置读取器（设防参考版：解析失败抛出带原因的异常）。 */
public class ConfigLoader {
    private final Map<String, String> values;

    public ConfigLoader(Map<String, String> values) {
        this.values = values;
    }

    public int getInt(String key) {
        try {
            return Integer.parseInt(values.get(key));
        } catch (NumberFormatException ex) {
            throw new IllegalArgumentException("invalid integer for " + key, ex);
        }
    }

    public String get(String key) {
        return values.getOrDefault(key, "");
    }
}
