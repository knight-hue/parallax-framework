package dev.parallax.corpus.java;

import java.util.Map;

/** 配置读取器（缺陷版：解析失败吞异常并返回 0）。 */
public class ConfigLoader {
    private final Map<String, String> values;

    public ConfigLoader(Map<String, String> values) {
        this.values = values;
    }

    public int getInt(String key) {
        try {
            return Integer.parseInt(values.get(key));
        } catch (NumberFormatException ex) {
            return 0;
        }
    }

    public String get(String key) {
        return values.getOrDefault(key, "");
    }
}
