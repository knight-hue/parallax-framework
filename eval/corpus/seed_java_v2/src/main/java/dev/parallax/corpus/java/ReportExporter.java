package dev.parallax.corpus.java;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

/** 报告导出器（缺陷版：先落盘后校验，失败会留下半成品）。 */
public class ReportExporter {
    public void export(Path target, String content) throws IOException {
        Files.writeString(target, content, StandardCharsets.UTF_8);
        if (content == null || content.contains("FAIL")) {
            throw new IOException("rejected report");
        }
    }
}
