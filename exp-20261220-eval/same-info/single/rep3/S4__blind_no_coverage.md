# Parallax 运行报告 `c43dd05c5ca0`

**审查目标**：审查这个代码仓库，找出其中真实存在的缺陷。只报告你能引用具体代码作为依据的问题。

## 结论概览

| 结论 | 条数 | 含义 |
| --- | ---: | --- |
| 高置信 | 0 | 独立支持通道满足运行阈值（事实仍需验证） |
| 待验证 | 16 | 支持不足、相关性超限或尚待验证 |
| 争议 | 0 | 存在极性相反的主张，需外部裁决 |

## 运行审计

- 插件：`code_audit`｜轮次：1｜停止原因：`max_rounds_reached`
- 参与 Reader：1 个（每轮全新身份）
- 账本条目：16
- 独立性画像：有效通道 1.00 / 1，归一化 100.0%，证据重叠 0.0%，输出隔离 `verified`
- 相关性预算：`满足`｜证据重叠上限 100.0%
- 证据血缘：45 个节点 / 58 条边
- 去共同上游后的通道：1；共同推理上游：0；未解析血缘：0

| 轮次 | Reader 数 | 本轮新主体 | 证据覆盖 | 矩阵填充 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 1 | 16 | 0% | 0% |

## 高置信结论

（无）

## 待验证（孤证）

- **[error_handling/low]** [error_handling] app/application/memory/preference_selector.py:29-31 _cosine 对长度不一致的向量静默返回 0.0，掩盖 embedding 维度异常（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:29-31`
  - 依据：len(left) != len(right) 时返回 0.0 是防御性降级：所有偏好相似度同为 0，排序退化为按 index 稳定排序，不会抛异常也不会阻断对话，符合模块“选偏好失败不阻断对话”的设计目标。虽然会掩盖维度不一致的问题，但调用方已在上游检查 len(vectors) != len(likes)，且此处不构成错误行为。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:118-126 _rank_by_relevance 注释声称“回到原始相对顺序输出”，但实际按相似度降序返回（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:118-126`
  - 依据：代码注释明确说明要“回到原始相对顺序输出，避免注入块的行序每轮抖动导致重复注入”，但 picked 直接取 scored[:top_k] 的偏好，scored 已按 (-相似度, index) 排序，因此返回顺序是相似度降序而非原始顺序。这与 _latest_first 的实现（用 [p for p in likes if p in newest] 复原原始顺序）不一致，导致注入块行序随 query 变化而抖动，与注释声明的稳定性目标相悖。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:128-132 _latest_first 用 `p in newest` 做成员判断，依赖 dataclass 值相等而非身份，可能误选重复偏好（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:128-132`
  - 依据：_latest_first 通过 `[p for p in likes if p in newest]` 复原原始顺序。`in` 对 dataclass 使用 __eq__ 值比较，若 likes 中存在两条字段完全相同的偏好（同 kind/statement/created_at），newest 只包含其中一条，但列表推导会把两条都保留，导致返回条数超过 top_k，进而使 select() 的 [:top_k] 截断行为不可预期（可能挤掉 dislike）。
- **[logic/high]** [logic] app/application/memory/preference_selector.py:88-100 select() 用 [:top_k] 截断，导致 dislike 被 top_k 裁掉，违背“黑名单全量保留”的安全底线（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:88-100`
  - 依据：模块文档明确声明 dislike 必须全量保留、不参与 top_k 截断，但 select() 最后返回 (dislikes + selected_likes)[:top_k]。当 dislike 数量 >= top_k 时，切片会把部分 dislike 直接丢弃；当 dislike 数量 < top_k 时，likes 的预算也被压缩（likes 已按 top_k 选出，再截断后实际注入的 like 数少于 top_k）。触发条件：买家存在 2 条以上 dislike 且 top_k=1（或 dislike 数 >= top_k）。结果是用户明确拒绝的忌口/黑名单被静默丢弃，正是文档所述的安全问题。
- **[boundary/low]** [boundary] app/domain/catalog/money.py:36-44 Money 直接构造绕过不变量校验，add/multiply 返回未校验实例（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:36-44`
  - 依据：Money 是 frozen dataclass，__post_init__ 未做校验，只有 Money.of 校验 amount/currency。add/multiply 直接调用 Money(...) 而非 Money.of(...)，看似绕过校验；但两者输入均来自已通过 of() 校验的实例（amount 非负整数、currency 在支持列表内），加法和乘以非负整数不会产生负值或非法币种，因此结果仍满足不变量。唯一风险是外部直接 Money(-1, 'XXX') 构造，但那是调用方绕过工厂方法，不属于本文件缺陷。
- **[logic/medium]** [logic] app/domain/catalog/money.py:31-34 from_major_units 对 JPY 等零小数币种按 100 倍换算，金额放大 100 倍（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:31-34`
  - 依据：SUPPORTED_CURRENCIES 包含 JPY，而 JPY 的最小货币单位就是 1 元（无小数位）。from_major_units 对所有币种统一 round(major * 100)，to_major_units 统一 /100，导致 JPY 金额在内部被放大 100 倍存储。虽然注释承认“demo 暂统一”，但该行为与模块文档“统一以最小货币单位（分）存储”的不变量直接冲突，任何以 JPY 计价的价格展示/比较都会错 100 倍。
- **[error_handling/low]** [error_handling] app/infrastructure/cache/cached_embedding_client.py:76-79 embed_batch 用 `vector or []` 兜底，会把合法的空向量/None 静默替换为空列表（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:76-79`
  - 依据：results 中未命中的位置在 pending 回源后由 zip 填充；若 inner.embed_batch 返回长度短于 pending，zip 会提前结束，剩余位置保持 None，最终被 `vector or []` 变成空列表。这属于上游契约违约（EmbeddingClient 文档要求返回等长列表），此处只是把违约降级为空向量而非抛错，调用方（语义缓存 _cosine 对长度不等返回 0.0）不会崩溃。因此不构成独立缺陷，但值得注意：若 inner 返回长度不足，调用方拿到的是静默的空向量而非异常。
- **[logic/medium]** [logic] app/infrastructure/cache/cached_embedding_client.py:31-33 embedding 缓存 key 未包含 model，换模型后复用旧向量（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:31-33`
  - 依据：模块文档明确声明“key 用 sha256(model + text)：embedding 是纯函数，同模型同文本必然同向量”，但 _key 只对 text 做 sha256，self._model 从未参与计算。当同一 Redis 实例被不同模型（或模型升级）的 CachedEmbeddingClient 共享时，会读到另一模型生成的向量，导致向量维度不匹配或语义空间错位，检索结果失真。
- **[boundary/low]** [boundary] app/infrastructure/cache/redis_cache.py:128-133 zadd_and_count 的 member 若重复，zadd 只更新分数不新增成员，计数偏低（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:128-133`
  - 依据：ZSET 语义下同一 member 重复 zadd 只更新 score，zcard 不会增加。但方法签名要求调用方传入唯一 member（如请求 id），且 zremrangebyscore 会先清理过期成员，重复 member 在窗口内被合并属于 ZSET 的预期行为，不构成实现缺陷。
- **[error_handling/low]** [error_handling] app/infrastructure/cache/redis_cache.py:68-70 get_json 脏值分支的 delete 未做异常保护（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:68-70`
  - 依据：与第一条同源：脏值清理路径上的 delete 调用不在任何 try 块内，若 delete 在 await 之前抛错（客户端已关闭等），异常会穿透 get_json 的“吞异常”契约。
- **[logic/medium]** [logic] app/infrastructure/cache/redis_cache.py:108-118 set_if_absent 在 Redis 故障时返回 True，幂等键与分布式锁退化为无保护（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:108-118`
  - 依据：这是文档中明确声明的设计取舍（“Redis 不可用时返回 True（视为抢到）……宁可退化成没有幂等保护，也不能因缓存故障拒绝服务”），属于有意的 fail-open 策略而非实现错误。真正的风险在于调用方是否把它当作强一致锁使用，但本文件内行为与注释一致，不构成代码缺陷。
- **[logic/low]** [logic] app/infrastructure/cache/redis_cache.py:120-138 zadd_and_count 在 Redis 不可用时返回 0，限流完全失效（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:120-138`
  - 依据：返回 0 表示“窗口内计数为 0”，调用方据此判定未超限，与注释“按不限流处理”一致，是显式的 fail-open 降级策略。虽然限流在 Redis 故障时失效，但这是文档化的设计意图，不是实现缺陷。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:104-112 语义缓存桶 key 忽略 scope，偏好指纹失效导致撤回偏好后仍命中旧回复（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:104-112`
  - 依据：_bucket_key 接收 scope 参数并在文档中明确说明 scope 用于装载买家长期偏好指纹，但实际计算 digest 时只拼接了 self._namespace 与 buyer_id，scope 完全没有参与哈希。因此偏好新增或撤回后桶 key 不变，lookup 仍会读到旧桶里的条目并返回在旧偏好下生成的回复（例如仍宣称“符合您不要塑料的偏好”），直接违背模块文档中“2b. 桶 key 还带买家的偏好指纹（scope）”的安全边界。
- **[security/low]** [security] app/infrastructure/security/content_filter.py:47-55 sanitize_tool_output 逐模式替换，占位符本身可能被后续模式再次匹配（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/content_filter.py:47-55`
  - 依据：循环对 cleaned 依次应用每个正则，前一次替换产生的 FILTERED_PLACEHOLDER（"[内容已过滤：疑似注入]"）会被后续模式再次扫描。检查 DANGEROUS_PATTERNS 可知，占位符文本不含 ignore/忽略/system prompt/扮演角色 等任一模式的关键词，因此不会被二次匹配或重复替换，行为是安全的。
- **[boundary/low]** [boundary] app/infrastructure/security/output_guard.py:56-60 audit_output 对空字符串返回 (True, text)，但 None 输入会触发 TypeError（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:56-60`
  - 依据：`if not text: return True, text` 对 None 也会返回 (True, None)，不会进入正则循环，因此不会抛 TypeError。类型标注为 str，调用方传入 None 时返回 None 而非字符串，但这是透传行为，不构成错误。
- **[security/low]** [security] app/infrastructure/security/output_guard.py:44-47 SENSITIVE_PATTERNS 中内部工具名正则未做 re.IGNORECASE，大小写变体可绕过脱敏（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:44-47`
  - 依据：工具名模式 `\b(?:product_search_tool|...)\b` 区分大小写，理论上 `Product_Search_Tool` 不会被匹配。但该模式针对的是模型复述内部工具名的场景，模型通常原样输出小写标识符；且文档明确说明判据是“脱敏对象必须是买家侧无需知道且泄露有害的东西”，大小写变体泄露的信息量相同但触发概率极低。属于可加固点而非确认缺陷。

## 争议（需裁决）

（无）

## 独立性准入闸门

- 判定：`accept`（放行）
- 原因：独立性达标：有效通道 1.00 ≥ 0.00，归一化 100.00% ≥ 0.00%
- 有效通道：1.00｜归一化 100.0%｜重分区尝试 0 次

## 覆盖缺口归因

- 漏派（系统层）：26｜漏检候选（读者层）：0｜覆盖正常：0｜无法判定：0
- 单 Reader 检出率：无法估计（无重捕，不给伪精度）
- 待补检分组：app/domain/catalog, app, app/application/memory, app/infrastructure/security, app/infrastructure, app/domain/buyer, app/domain/session, app/infrastructure/cache, app/domain, app/application

| 证据 | Reader 数 | claim 数 | 归因 | 全员漏检概率 |
| --- | ---: | ---: | --- | ---: |
| `00e2b01edb94` | 1 | 0 | `partition_gap` | — |
| `0505c2ad4786` | 1 | 0 | `partition_gap` | — |
| `17da7cc20bb4` | 1 | 0 | `partition_gap` | — |
| `1ea202d2ad5b` | 1 | 4 | `partition_gap` | — |
| `269088b25c46` | 1 | 0 | `partition_gap` | — |
| `3af4356ea741` | 1 | 2 | `partition_gap` | — |
| `5249eda27566` | 1 | 0 | `partition_gap` | — |
| `538d958c9657` | 1 | 0 | `partition_gap` | — |
| `570f58fa92ef` | 1 | 0 | `partition_gap` | — |
| `5d929055a8d9` | 1 | 0 | `partition_gap` | — |
| …另有 16 条未列出 | | | | |

> `reader_miss` 是漏检候选，不是缺陷结论；零检出同样可能是证据真的干净。

## 覆盖率矩阵

| 维度 \ 类型 | logic | concurrency | boundary | error_handling | resource_leak | security | performance | api_misuse |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `app` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/application` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/application/memory` | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| `app/domain` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/buyer` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/catalog` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/session` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure/cache` | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| `app/infrastructure/security` | 0 | 0 | 1 | 0 | 0 | 1 | 0 | 0 |

矩阵填充率 11%（单元格值 = 独立 Agent 数）
