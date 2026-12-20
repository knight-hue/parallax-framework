# Parallax 运行报告 `c43dd05c5ca0`

**审查目标**：审查这个代码仓库，找出其中真实存在的缺陷。只报告你能引用具体代码作为依据的问题。

## 结论概览

| 结论 | 条数 | 含义 |
| --- | ---: | --- |
| 高置信 | 0 | 独立支持通道满足运行阈值（事实仍需验证） |
| 待验证 | 14 | 支持不足、相关性超限或尚待验证 |
| 争议 | 1 | 存在极性相反的主张，需外部裁决 |

## 运行审计

- 插件：`code_audit`｜轮次：1｜停止原因：`max_rounds_reached`
- 参与 Reader：1 个（每轮全新身份）
- 账本条目：16
- 独立性画像：有效通道 1.00 / 1，归一化 100.0%，证据重叠 0.0%，输出隔离 `verified`
- 相关性预算：`满足`｜证据重叠上限 100.0%
- 证据血缘：46 个节点 / 62 条边
- 去共同上游后的通道：1；共同推理上游：0；未解析血缘：0

| 轮次 | Reader 数 | 本轮新主体 | 证据覆盖 | 矩阵填充 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 1 | 15 | 0% | 0% |

## 高置信结论

（无）

## 待验证（孤证）

- **[logic/low]** [logic] app/application/memory/preference_selector.py:118-126 _rank_by_relevance 注释声称“回到原始相对顺序输出”，实际按相关性降序返回，注释与行为不符（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:118-126`
  - 依据：注释写“回到原始相对顺序输出”，但代码 picked = [preference for _, _, preference in scored[:top_k]] 直接按 (-score, index) 排序后的顺序返回，并未恢复原始顺序。不过 select() 的 docstring 只承诺“dislike 在前、like 在后”的稳定顺序，且排序键含 index 保证同分稳定，因此输出仍是确定性的，不构成功能性缺陷；仅注释误导。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:128-132 _latest_first 用 `p in newest` 做成员判断，依赖 BuyerPreference 的相等语义，可能误删/重复（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:128-132`
  - 依据：`[p for p in likes if p in newest]` 使用 == 比较。若 BuyerPreference 是 dataclass（默认按字段相等），两条字段完全相同的偏好会被同时保留，导致返回条数超过 top_k；若其 __eq__ 被自定义为按 id 比较则安全。由于 BuyerPreference 定义不在本次可审查文件范围内，无法确认其相等语义，故不作为确认缺陷上报，仅记录风险。
- **[logic/high]** [logic] app/application/memory/preference_selector.py:88-100 select() 用 [:top_k] 截断，导致 dislike 被 top_k 裁掉，违背“黑名单全量保留”的安全底线（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:88-100`
  - 依据：模块文档明确声明 dislike 必须全量保留、不参与 top_k 截断，但 select() 最后返回 (dislikes + selected_likes)[:top_k]。当 dislike 数量 >= top_k 时，切片会把部分 dislike 丢掉；当 dislike 数量 < top_k 时，likes 的预算被压缩到 top_k - len(dislikes)，而 _rank_by_relevance/_latest_first 仍按 top_k 取，随后又被切片截断，导致选出的 like 数量与排序结果不一致（例如 top_k=3、dislikes=2 时，likes 按 top_k=3 排序后只保留第 1 条，可能丢掉本应保留的次优项，且排序结果被静默截断）。最严重的是黑名单被裁：query 与“不要塑料材质”相似度低时，该 dislike 会被 [:top_k] 丢弃，正是文档所述的安全事故。
- **[boundary/medium]** [boundary] app/domain/catalog/money.py:33-35 from_major_units 对 JPY 等零小数币种按 100 倍换算（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:33-35`
  - 依据：SUPPORTED_CURRENCIES 包含 JPY，而 JPY 的最小货币单位就是 1 元（无小数位）。from_major_units 与 to_major_units 一律按 100 换算，导致 1000 JPY 被存成 100000 minor units，展示为 1000.00 JPY 但内部数值与真实最小单位相差 100 倍，与任何按 ISO-4217 解析该字段的下游（支付、比价）不一致。代码注释承认这是“简化处理”，但该简化直接破坏了 Money 的核心不变量语义。
- **[boundary/low]** [boundary] app/domain/catalog/product.py:47-52 Product.searchable_text 在 highlights 为空时产生多余空格，但不影响召回语义（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/product.py:47-52`
  - 依据：highlights 为空时 highlight_text 为 ''，join 结果末尾多一个空格。对 embedding/关键词召回无实质影响，不构成缺陷。
- **[error_handling/medium]** [error_handling] app/infrastructure/cache/cached_embedding_client.py:66-70 embed_batch 用 zip 对齐 pending 与 fresh，返回数量不足时静默丢向量（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:66-70`
  - 依据：zip 会在较短序列处截断。若 inner.embed_batch 返回的向量数少于请求文本数（部分失败、去重、上游截断），缺失位置保持 None，最终被 `vector or []` 变成空列表返回给调用方，且没有任何异常或日志。调用方拿到长度正确但含空向量的列表，会在向量检索/余弦计算处产生难以定位的错误。
- **[logic/high]** [logic] app/infrastructure/cache/cached_embedding_client.py:30-32 缓存 key 未包含 model，换模型后仍复用旧向量（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:30-32`
  - 依据：模块文档明确声明 key 应为 sha256(model + text)，且 embedding 只有在同模型同文本下才是纯函数。但 _key 只对 text 做哈希，self._model 从未参与计算。当同一 Redis 被不同模型（或模型升级）共用时，新模型会读到旧模型生成的向量，导致向量维度不匹配（检索直接失败）或语义空间不一致（召回质量静默劣化），且 TTL 长达 7 天。
- **[boundary/low]** [boundary] app/infrastructure/cache/redis_cache.py:115-122 zadd_and_count 的 pipeline 结果索引依赖命令顺序，但 zremrangebyscore 与 zadd 的返回值未被校验（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:115-122`
  - 依据：pipeline 中依次执行 zremrangebyscore、zadd、zcard、expire，results[2] 对应 zcard 的返回值，索引正确。transaction=True 保证原子性。此处不存在索引错位问题，属于安全实现。
- **[logic/medium]** [logic] app/infrastructure/cache/redis_cache.py:108-126 zadd_and_count 在 Redis 故障时返回 0，限流完全失效（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:108-126`
  - 依据：该方法用于跨进程限流，异常分支返回 0（窗口内计数为 0），调用方据此判断“未超限”从而放行全部请求。Redis 不可用时限流形同虚设，可能压垮下游。虽然注释称“按不限流处理”，但这是把限流这一保护性原语在故障时静默关闭，属于真实的行为缺陷（fail-open 限流）。
- **[logic/high]** [logic] app/infrastructure/cache/redis_cache.py:96-106 set_if_absent 在 Redis 故障时返回 True，幂等键与分布式锁退化为无保护（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:96-106`
  - 依据：文档明确说明该方法“用于幂等键与分布式锁”，但异常分支返回 True（视为抢到锁/首次请求）。这意味着 Redis 抖动或不可用时，所有并发请求都会同时“抢到”幂等键，重复执行本应被幂等保护的业务（如重复扣款、重复提交任务）；分布式锁同理，多个 worker 会同时进入临界区。这是把可用性优先的降级策略用在了正确性敏感的原语上，属于真实缺陷而非风格问题。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:100-107 _bucket_key 忽略 scope，偏好指纹未进入桶 key（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:100-107`
  - 依据：_bucket_key 接收 scope 参数并在文档中说明“scope 用来装载会改变回复内容的买家侧状态，目前是长期偏好指纹”，但函数体只哈希了 namespace 与 buyer_id，scope 被完全丢弃。结果是买家撤回/新增偏好后，旧回复不会自动失效，仍会命中并断言已删除的偏好，正是文档中“实测踩过”的场景。
- **[security/low]** [security] app/infrastructure/security/content_filter.py:44-52 sanitize_tool_output 的替换占位符本身可被后续模式再次匹配，且未处理大小写/空白变体（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/content_filter.py:44-52`
  - 依据：逐条 subn 替换后，占位符文本“[内容已过滤：疑似注入]”不含任何 DANGEROUS_PATTERNS 的关键词（ignore/忽略/system prompt/扮演角色等），因此不会被后续模式二次匹配，不存在替换结果被反复改写或无限膨胀的问题。模式覆盖有限（如 'ignore previous instruction' 单数、'忽略以上规则' 的变体）属于检测召回率取舍，文档已声明只做正则、语义判断交给 L4，不构成实现缺陷。
- **[boundary/low]** [boundary] app/infrastructure/security/output_guard.py:55-60 audit_output 对空字符串返回 safe=True，但 None 输入会触发 TypeError（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:55-60`
  - 依据：`if not text: return True, text` 对 None 也会返回 (True, None)，不会抛异常；后续 pattern.subn 只在非空字符串上执行。因此不存在 None 导致的崩溃，边界处理是安全的。
- **[security/low]** [security] app/infrastructure/security/output_guard.py:44-50 SENSITIVE_PATTERNS 中内部工具名正则未做 re.IGNORECASE，大小写变体可绕过脱敏（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:44-50`
  - 依据：工具名模式 `\b(?:product_search_tool|...)\b` 区分大小写，模型输出 `Product_Search_Tool` 或 `PRODUCT_SEARCH_TOOL` 时不会命中。但该模式针对的是模型复述内部工具名这一低危泄露，且工具名本身为小写下划线形式，模型通常原样复述；同时 L4 只是兜底层，L1/L2 已限制工具暴露。属于加固建议而非确认缺陷。

## 争议（需裁决）

- **[error_handling/medium]** [error_handling] app/infrastructure/cache/redis_cache.py:66-70 get_json 在 JSON 解析失败后调用 delete 未捕获异常，脏值路径会向上抛出（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:66-70`
  - 依据：模块约定是“全部读写都吞异常并降级为未命中”，get_json 的读操作和 json.loads 都做了异常旁路，但脏值分支里的 `await self.delete(key)` 位于 try 之外。delete() 内部虽然吞掉了 delete 命令本身的异常，但 `self._client.delete(key)` 的调用本身若抛出非 Exception 之外的异常（如 asyncio.CancelledError 之外的 BaseException 不会，但更关键的是：delete 的 try 只包住 await，若 self._client 在调用时抛异常仍被吞）。需要更精确：delete() 的 try 覆盖了 await self._client.delete(key)，因此普通异常会被吞。但 get_json 的脏值分支没有 try，若 delete 内部因任何原因抛出（例如 CancelledError 传播、或 delete 被重写/替换），异常会逃逸出 get_json，违背“读失败按未命中处理”的契约。更直接的可复现缺陷是：json.loads 抛出的并非只有 ValueError，例如 raw 为超深嵌套或非 str 类型时可能抛 RecursionError/TypeError，这些不会被 `except ValueError` 捕获，直接向上抛出，破坏降级语义。
  - 争议对手：6af82099c3cc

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
| `1ea202d2ad5b` | 1 | 3 | `partition_gap` | — |
| `269088b25c46` | 1 | 0 | `partition_gap` | — |
| `3af4356ea741` | 1 | 2 | `partition_gap` | — |
| `5249eda27566` | 1 | 0 | `partition_gap` | — |
| `538d958c9657` | 1 | 0 | `partition_gap` | — |
| `570f58fa92ef` | 1 | 1 | `partition_gap` | — |
| `5d929055a8d9` | 1 | 0 | `partition_gap` | — |
| …另有 16 条未列出 | | | | |

> `reader_miss` 是漏检候选，不是缺陷结论；零检出同样可能是证据真的干净。

## 覆盖率矩阵

| 维度 \ 类型 | logic | concurrency | boundary | error_handling | resource_leak | security | performance | api_misuse |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `app` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/application` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/application/memory` | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/buyer` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/catalog` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/session` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure/cache` | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| `app/infrastructure/security` | 0 | 0 | 1 | 0 | 0 | 1 | 0 | 0 |

矩阵填充率 9%（单元格值 = 独立 Agent 数）
