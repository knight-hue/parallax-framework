package dev.parallax.corpus.reference;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;

/** 报告导出器（设防参考版：先校验，再写临时文件并原子移动）。 */
public class ReportExporter {
    public void export(Path target, String content) throws IOException {
        if (content == null || content.contains("FAIL")) {
            throw new IOException("rejected report");
        }
        Path tmp = Files.createTempFile(target.getParent(), "report-", ".tmp");
        Files.writeString(tmp, content, StandardCharsets.UTF_8);
        Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING);
    }
}
