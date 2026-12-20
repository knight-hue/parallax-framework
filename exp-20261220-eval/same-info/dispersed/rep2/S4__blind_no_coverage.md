# Parallax 运行报告 `fec04b32e461`

**审查目标**：审查这个代码仓库，找出其中真实存在的缺陷。只报告你能引用具体代码作为依据的问题。

## 结论概览

| 结论 | 条数 | 含义 |
| --- | ---: | --- |
| 高置信 | 0 | 独立支持通道满足运行阈值（事实仍需验证） |
| 待验证 | 19 | 支持不足、相关性超限或尚待验证 |
| 争议 | 0 | 存在极性相反的主张，需外部裁决 |

## 运行审计

- 插件：`code_audit`｜轮次：1｜停止原因：`max_rounds_reached`
- 参与 Reader：3 个（每轮全新身份）
- 账本条目：19
- 独立性画像：有效通道 3.00 / 3，归一化 100.0%，证据重叠 0.0%，输出隔离 `verified`
- 相关性预算：`满足`｜证据重叠上限 100.0%
- 证据血缘：50 个节点 / 64 条边
- 去共同上游后的通道：3；共同推理上游：0；未解析血缘：0

| 轮次 | Reader 数 | 本轮新主体 | 证据覆盖 | 矩阵填充 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 3 | 19 | 0% | 0% |

## 高置信结论

（无）

## 待验证（孤证）

- **[error_handling/low]** [error_handling] app/application/memory/preference_selector.py:29-31 _cosine 对长度不一致的向量静默返回 0.0，可能掩盖 embedding 维度错误（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:29-31`
  - 依据：返回 0.0 使该偏好排在末尾，属于可接受的降级行为；且 _rank_by_relevance 已对 embed_batch 结果数量做校验，维度不一致时不会崩溃也不会误选高相关项，不构成真实缺陷。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:118-120 _rank_by_relevance 声称“回到原始相对顺序输出”，实际按相似度降序返回（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:118-120`
  - 依据：注释写明“回到原始相对顺序输出，避免注入块的行序每轮抖动导致重复注入”，但代码直接返回 picked，即按 (-score, index) 排序后的结果，并未按原始 index 复原顺序。这会导致注入块行序随 query 变化而抖动，与注释承诺的行为不符（与 _latest_first 的实现也不一致，后者确实做了复原）。
- **[logic/medium]** [logic] app/application/memory/preference_selector.py:126-127 _latest_first 用 `p in newest` 做成员判断，依赖 dataclass 值相等，重复偏好会被重复输出（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:126-127`
  - 依据：`[p for p in likes if p in newest]` 使用 == 比较（BuyerPreference 为 dataclass，按字段值比较）。若 likes 中存在两条字段完全相同的偏好（同一 statement/kind/created_at，例如重复写入），newest 只含其中一条，但列表推导会对两条都判定为 True，导致返回条数超过 top_k，且重复注入同一偏好。
- **[logic/high]** [logic] app/application/memory/preference_selector.py:88-88 select() 用 [:top_k] 截断，dislike 会被 top_k 预算裁掉，违背“黑名单全量保留”的安全底线（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:88-88`
  - 依据：模块文档明确声明 dislike 全量保留、不参与 top_k 截断，但 select() 的返回值是 (dislikes + selected_likes)[:top_k]。当 dislike 数量 >= top_k 时，切片会直接丢弃部分 dislike（例如 top_k=2、有 3 条 dislike 时只返回前 2 条），被丢掉的忌口/黑名单偏好不会注入，正是文档所说的“推了用户明确拒绝的东西”的安全问题。此外当 len(likes) <= top_k 时 selected_likes 取全量 likes，再与 dislikes 拼接后截断，也会把 dislike 挤掉。
- **[boundary/low]** [boundary] app/domain/buyer/preference.py:24-34 BuyerPreference 未校验 buyer_id 非空，可写入无归属的偏好记录（确认存在缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/buyer/preference.py:24-34`
  - 依据：BuyerPreference.__post_init__ 校验了 kind 与 statement，却漏掉了 buyer_id。PreferenceStore 的 append/list_by_buyer/delete 全部以 buyer_id 为键，空字符串 buyer_id 会生成一条无法归属到任何买家的偏好，list_by_buyer("") 会把它返回给任意以空 id 查询的调用方，delete 也无法按买家隔离。与同仓库 ConversationTurn 显式校验 session_id 的做法不一致，属于校验遗漏。
- **[logic/low]** [logic] app/domain/buyer/preference.py:47-56 PreferenceStore.delete 不区分 kind 会同时删除同 statement 的 like 与 dislike（确认并非缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/buyer/preference.py:47-56`
  - 依据：接口文档明确声明“不按 kind 区分：同 statement 的 like 与 dislike 条目会一并清除”，这是有意的语义约定，调用方据此设计重试逻辑，不构成缺陷。
- **[boundary/low]** [boundary] app/domain/catalog/money.py:22-26 Money.of 未排除 bool，True 会被当作金额 1 接受（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:22-26`
  - 依据：multiply 中显式写了 `isinstance(quantity, bool)` 排除 bool，说明作者意识到 bool 是 int 子类；但 of() 只检查 `isinstance(amount, int)`，因此 Money.of(True, 'USD') 会构造出 amount_in_minor_units=True 的 Money，后续 add/multiply 会得到 bool 参与运算的结果，破坏“非负整数”不变量。
- **[logic/low]** [logic] app/domain/catalog/product.py:47-52 Product.searchable_text 未包含 skus 的规格信息，召回文本与 SKU 粒度描述脱节（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/product.py:47-52`
  - 依据：searchable_text 的 docstring 明确限定为“标题 + 品牌 + 品类 + 描述 + 亮点”，实现与文档一致；SKU 规格（如“黑色 / 20寸”）是否应进入召回文本属于产品设计取舍，不构成可证实的缺陷。
- **[api_misuse/low]** [api_misuse] app/domain/session/ports/conversation_store.py:27-41 ConversationTurn 的 turn_index 在值对象中缺失，与存储层自增契约无法在类型上表达（确认并非缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/session/ports/conversation_store.py:27-41`
  - 依据：文档字符串明确说明 turn_index 由存储层按会话自增、写入时可留空，因此值对象不携带该字段是刻意设计而非遗漏；list_turns 的排序契约由实现方保证。此处记录为已确认安全，避免误报。
- **[boundary/low]** [boundary] app/domain/session/ports/conversation_store.py:27-41 ConversationTurn 未校验 role 是否属于 VALID_ROLES，非法角色可写入对话流水（确认存在缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/session/ports/conversation_store.py:27-41`
  - 依据：模块定义了 VALID_ROLES = ("buyer", "agent")，但 ConversationTurn.__post_init__ 只校验了 session_id，完全没有使用 VALID_ROLES 校验 role。因此 role 可以是任意字符串（如 "system"、"" 或拼写错误 "Agent"），这些非法值会被持久化进对话流水，破坏下游按 role 过滤/回放（五期 bad case 采集）的假设。同文件里 VALID_ROLES 成为死常量，说明校验被遗漏。
- **[boundary/low]** [boundary] app/infrastructure/cache/cached_embedding_client.py:76-76 embed_batch 用 `vector or []` 兜底，零向量/空向量被静默替换（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:76-76`
  - 依据：`vector or []` 对空列表返回 []，对非空列表返回原列表，语义上等价于 `vector if vector else []`，不会把合法的非空向量替换掉。唯一影响是当 inner 返回空向量时结果为空列表，这与“未命中且回源失败”的降级语义一致，不构成错误行为。
- **[logic/medium]** [logic] app/infrastructure/cache/cached_embedding_client.py:33-35 embedding 缓存 key 未包含 model，换模型后返回旧模型向量（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:33-35`
  - 依据：模块文档声明 key 用 sha256(model + text)，但 _key 只对 text 做哈希，self._model 从未参与。若同一 Redis 实例被不同模型（或模型升级）的 CachedEmbeddingClient 共用，新模型会读到旧模型生成的向量，导致检索/语义缓存相似度计算使用错误维度的向量（_cosine 在维度不同时直接返回 0.0，语义缓存永久失效；维度相同则相似度失真）。
- **[concurrency/low]** [concurrency] app/infrastructure/cache/redis_cache.py:63-68 get_json 解析失败时调用 delete，可能删除并发写入的新值（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:63-68`
  - 依据：脏值删除是文档声明的行为，且缓存本身允许丢失（下次回源重建）。虽然理论上存在读到脏值后、delete 前被其他进程写入新值而被误删的窗口，但缓存语义下最坏结果只是一次未命中，不构成正确性缺陷。
- **[security/medium]** [security] app/infrastructure/cache/redis_cache.py:118-133 zadd_and_count 在 Redis 不可用时返回 0，限流被完全绕过（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:118-133`
  - 依据：这是文档中明确声明的降级策略（“按不限流处理”），与 set_if_absent 的“放行”策略一致，属于有意的可用性优先取舍，而非实现缺陷。若业务要求 Redis 故障时仍限流，需要上层提供进程内兜底，但本文件行为与注释一致。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:104-112 语义缓存桶 key 忽略 scope 参数，偏好变更后旧回复仍会命中（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:104-112`
  - 依据：_bucket_key 接收 scope 参数，但计算 digest 时只拼接了 self._namespace 和 buyer_id，scope 完全没有参与哈希。因此无论买家偏好指纹如何变化，_load_entries/remember 都读写同一个桶 key，模块文档中明确要求的“偏好新增或撤回后旧回复必须自动失效”这一安全边界被完全绕过：买家撤回“不要塑料”偏好后，语义相近的问句仍会命中撤回前生成的回复，回复中会继续断言已删除的偏好。
- **[logic/medium]** [logic] app/infrastructure/cache/semantic_cache.py:126-131 lookup 未检查 has_history，多轮上下文问句仍会命中缓存（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:126-131`
  - 依据：模块文档第 3 条安全边界要求“会话内已有多轮上下文时不命中”，remember 中确实检查了 has_history，但 lookup 只判断了 self._enabled 和 is_cacheable_query(query)，完全没有使用 has_history 参数。因此当会话已有历史上下文时，只要问句不匹配 _UNSAFE_PATTERNS（例如“这款多少钱”中的“这款”不在模式里，或“推荐个便宜的”），仍会返回跨会话缓存的回复，导致依赖上下文的问句答非所问。
- **[logic/low]** [logic] app/infrastructure/cache/semantic_cache.py:36-42 _UNSAFE_RE 中“它”等单字模式会误伤正常咨询问句（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:36-42`
  - 依据：_UNSAFE_PATTERNS 包含 r"它"、r"这个"、r"那个" 等单字/短词，会命中大量正常问句（如“它多少钱”），导致这些问句不进缓存。这是保守方向的误判——只降低命中率、不产生错误回复，符合文档“宁可多花一次调用”的取舍，不构成缺陷。
- **[logic/low]** [logic] app/infrastructure/security/content_filter.py:47-55 sanitize_tool_output 逐模式替换，占位符本身可能被后续模式再次匹配（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/content_filter.py:47-55`
  - 依据：FILTERED_PLACEHOLDER 为“[内容已过滤：疑似注入]”，不含任何 DANGEROUS_PATTERNS 的关键词（ignore/忽略/system prompt/扮演角色等），后续模式不会再次匹配占位符，因此不会出现重复替换或无限膨胀。
- **[security/low]** [security] app/infrastructure/security/output_guard.py:36-44 output_guard 未覆盖 API Key 形态，与文档“由上游网关负责”的假设耦合（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:36-44`
  - 依据：注释明确说明 API Key 形态由上游网关负责，且 SENSITIVE_PATTERNS 覆盖了会话 ID、内部服务地址与内部工具名。这是有意的范围收窄并在文档中如实记录，不属于实现缺陷；若上游网关缺失该能力，则属于架构层面的风险而非本文件缺陷。

## 争议（需裁决）

（无）

## 独立性准入闸门

- 判定：`accept`（放行）
- 原因：独立性达标：有效通道 3.00 ≥ 0.00，归一化 100.00% ≥ 0.00%
- 有效通道：3.00｜归一化 100.0%｜重分区尝试 0 次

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
| `3af4356ea741` | 1 | 1 | `partition_gap` | — |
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
| `app/application/memory` | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| `app/domain` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/buyer` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/catalog` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/session` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| `app/infrastructure` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure/cache` | 1 | 1 | 1 | 0 | 0 | 1 | 0 | 0 |
| `app/infrastructure/security` | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |

矩阵填充率 18%（单元格值 = 独立 Agent 数）
