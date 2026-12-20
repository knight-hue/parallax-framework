# Parallax 运行报告 `fec04b32e461`

**审查目标**：审查这个代码仓库，找出其中真实存在的缺陷。只报告你能引用具体代码作为依据的问题。

## 结论概览

| 结论 | 条数 | 含义 |
| --- | ---: | --- |
| 高置信 | 0 | 独立支持通道满足运行阈值（事实仍需验证） |
| 待验证 | 20 | 支持不足、相关性超限或尚待验证 |
| 争议 | 0 | 存在极性相反的主张，需外部裁决 |

## 运行审计

- 插件：`code_audit`｜轮次：1｜停止原因：`max_rounds_reached`
- 参与 Reader：3 个（每轮全新身份）
- 账本条目：20
- 独立性画像：有效通道 3.00 / 3，归一化 100.0%，证据重叠 0.0%，输出隔离 `verified`
- 相关性预算：`满足`｜证据重叠上限 100.0%
- 证据血缘：51 个节点 / 66 条边
- 去共同上游后的通道：3；共同推理上游：0；未解析血缘：0

| 轮次 | Reader 数 | 本轮新主体 | 证据覆盖 | 矩阵填充 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 3 | 20 | 0% | 0% |

## 高置信结论

（无）

## 待验证（孤证）

- **[boundary/low]** [boundary] app/application/memory/preference_selector.py:125-127 _latest_first 用 `p in newest` 做成员判断，依赖 dataclass 值相等，重复偏好会被一并保留（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:125-127`
  - 依据：`[p for p in likes if p in newest]` 使用 == 比较（BuyerPreference 为 dataclass，默认按字段值比较）。若 likes 中存在两条字段完全相同（同 kind、同 statement、同 created_at）的偏好，而 newest 只包含其中一条，则两条都会被保留，返回长度超过 top_k，破坏 top_k 预算约束。此外该写法是 O(n*k) 的线性成员检查，在偏好数量大时性能退化。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:118-120 _rank_by_relevance 声称“回到原始相对顺序输出”，实际按相似度降序返回（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:118-120`
  - 依据：注释写明“回到原始相对顺序输出，避免注入块的行序每轮抖动导致重复注入”，但 picked 直接由 scored[:top_k] 取出，scored 已按 (-score, index) 排序，因此返回的是按相似度降序排列的偏好，而非原始相对顺序。这与 _latest_first 的实现（用 [p for p in likes if p in newest] 复原原始顺序）不一致，也与注释承诺不符：注入块行序会随 query 变化而抖动，破坏 prompt 前缀稳定性（该模块正是为 Prompt Cache 命中率而设计）。
- **[logic/high]** [logic] app/application/memory/preference_selector.py:88-88 select() 用 [:top_k] 截断，dislike 会被 top_k 裁掉，违背“黑名单全量保留”的安全底线（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:88-88`
  - 依据：模块文档明确声明 dislike 必须全量保留、不参与 top_k 截断，但最终返回语句是 (dislikes + selected_likes)[:top_k]。当 dislike 数量 >= top_k 时，切片会把部分 dislike 丢掉；当 dislike 数量 < top_k 时，likes 的预算被压缩到 top_k - len(dislikes)，而前面 len(likes) <= top_k 的分支判断用的是原始 top_k，导致 likes 数量介于 (top_k - len(dislikes), top_k] 时全部 like 被保留、总长度被截断，实际注入的 like 数少于预期且顺序依赖 dislikes 在前。最严重的是 dislike 被截断：例如 top_k=3、有 5 条 dislike，只会注入前 3 条，另外 2 条忌口/黑名单丢失，正是文档所说的“推了用户明确拒绝的东西”的安全问题。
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
- **[boundary/low]** [boundary] app/domain/catalog/money.py:36-38 Money.from_major_units 未校验 major 为 NaN/Inf，round 后可能绕过非负校验或抛异常（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:36-38`
  - 依据：from_major_units 直接 round(major * 100) 后交给 Money.of。若 major 为 float('nan')，round(nan) 抛 ValueError（信息不友好但仍是异常）；若 major 为 float('inf')，round(inf) 抛 OverflowError，而非 ValueError，调用方若只捕获 ValueError 会漏掉。更关键的是 major 为负数时 round(-0.001*100)=0 会通过非负校验，静默产生 0 金额，掩盖了负价格输入。
- **[logic/low]** [logic] app/domain/catalog/money.py:40-47 Money.add/multiply 直接构造 Money 绕过 of() 校验，但输入已受控，不构成缺陷（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:40-47`
  - 依据：add 与 multiply 用 Money(...) 直接构造而非 Money.of(...)，看似绕过了不变量校验。但两个操作数都是已通过 of() 或构造校验的 Money 实例：add 的金额为非负整数之和，multiply 已显式校验 quantity 为非负 int（且排除 bool），currency 来自 self 已校验。因此结果必然满足不变量，不构成缺陷。
- **[logic/low]** [logic] app/domain/catalog/product.py:47-52 Product.searchable_text 未包含 skus 的规格信息，但文档只声明标题+品牌+品类+描述+亮点，属设计选择（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/product.py:47-52`
  - 依据：searchable_text 的 docstring 明确列出“标题 + 品牌 + 品类 + 描述 + 亮点”，实现与文档一致，且额外包含了 origin_country。未纳入 sku.spec 是文档声明的范围，不是实现与声明不符的缺陷。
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
- **[boundary/low]** [boundary] app/infrastructure/cache/cached_embedding_client.py:76-76 embed_batch 用 `vector or []` 兜底，零向量/空结果被静默替换（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:76-76`
  - 依据：返回语句 `[vector or [] for vector in results]` 中，若 inner.embed_batch 返回的向量是空列表（例如上游对某条文本返回空向量），会被替换为 []，与“未命中”无法区分；更关键的是若 inner 返回的 fresh 数量少于 pending（zip 截断），对应 results 位置保持 None 并被静默转成 []，调用方无法感知缺失，可能把空向量写入下游或参与余弦计算得到 0 相似度。
- **[logic/medium]** [logic] app/infrastructure/cache/cached_embedding_client.py:33-35 embedding 缓存 key 未包含 model，换模型后返回旧模型向量（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:33-35`
  - 依据：模块文档声明 key 用 sha256(model + text)，构造函数也保存了 self._model，但 _key 只对 text 做哈希，model 未参与。不同模型（维度或语义空间不同）对同一文本会共享同一缓存键，换模型后仍返回旧模型向量，可能导致向量维度不匹配或相似度计算错误。
- **[error_handling/medium]** [error_handling] app/infrastructure/cache/redis_cache.py:118-126 set_if_absent 在 Redis 异常时返回 True，幂等保护静默失效（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:118-126`
  - 依据：文档明确说明这是有意的降级策略：Redis 不可用时返回 True 视为抢到，避免因缓存故障拒绝服务。虽然会导致幂等键失效、可能重复执行写操作，但这是显式记录的设计决策而非实现错误。
- **[error_handling/medium]** [error_handling] app/infrastructure/cache/redis_cache.py:128-146 zadd_and_count 在 Redis 不可用时返回 0，限流静默失效（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:128-146`
  - 依据：与 set_if_absent 类似，文档明确说明 Redis 不可用时按不限流处理（返回 0），属于有意的可用性优先降级策略，不是实现缺陷。
- **[error_handling/low]** [error_handling] app/infrastructure/cache/redis_cache.py:66-72 get_json 解析失败时调用 delete，可能误删非 JSON 键（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:66-72`
  - 依据：get_json 在 json.loads 失败时删除键，但 get_raw 的文档已明确说明幂等键等裸字符串值必须走 get_raw 而非 get_json，因此该删除行为只作用于本应存 JSON 的键，属于有意的脏值清理。
- **[boundary/low]** [boundary] app/infrastructure/cache/semantic_cache.py:66-69 _normalize 只去尾部标点，未处理大小写与全角/半角差异（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:66-69`
  - 依据：_normalize 仅压缩空白并去除尾部标点，未做大小写归一化。但语义缓存依赖向量相似度而非字符串相等，大小写差异对 embedding 影响很小，且阈值 0.95 已提供容错；这属于设计取舍而非明确缺陷。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:104-112 语义缓存桶 key 忽略 scope，偏好变更后旧回复仍会命中（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:104-112`
  - 依据：_bucket_key 接收 scope 参数并在文档中明确说明 scope 用于装载买家偏好指纹，使偏好新增/撤回后旧回复自动失效；但实际计算 digest 时只拼接了 self._namespace 和 buyer_id，scope 完全没有参与哈希。因此 lookup/remember 传入不同 scope 时读写的是同一个桶，撤回偏好后仍会命中撤回前生成的回复（例如仍宣称“符合您不要塑料的偏好”），直接违反模块自身声明的安全边界 2b。
- **[logic/medium]** [logic] app/infrastructure/cache/semantic_cache.py:126-131 lookup 未检查 has_history，多轮上下文问句仍会命中缓存（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:126-131`
  - 依据：模块文档安全边界 3 要求“会话内已有多轮上下文时不命中”，remember 中确实检查了 has_history，但 lookup 只检查了 _enabled 和 is_cacheable_query，完全没有使用 has_history 参数。因此当会话已有历史上下文时，依赖上下文的问句（未被 _UNSAFE_PATTERNS 覆盖的，如“那款多少钱”）仍会命中并返回跨会话复用的旧回复，答非所问。
- **[logic/low]** [logic] app/infrastructure/security/content_filter.py:47-55 sanitize_tool_output 逐模式替换，占位符可能被后续模式再次匹配（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/content_filter.py:47-55`
  - 依据：占位符 FILTERED_PLACEHOLDER 为“[内容已过滤：疑似注入]”，不含任何 DANGEROUS_PATTERNS 的关键词（ignore/忽略/system prompt 等），后续模式不会再次匹配它，因此不存在重复替换或占位符被破坏的问题。
- **[security/low]** [security] app/infrastructure/security/output_guard.py:36-40 audit_output 的 URL 模式未覆盖带路径前缀的内部地址（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:36-40`
  - 依据：模式 `https?://(?:vllm|reranker|qdrant|redis|opensearch)(?::\d+)?(?:/\S*)?` 已覆盖主机名、可选端口和任意路径，能匹配如 http://vllm:8000/v1/chat 这类内部地址；未覆盖的是带子域名或 IP 形式，但文档已声明范围收窄，属于设计取舍。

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
| `1ea202d2ad5b` | 1 | 3 | `partition_gap` | — |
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
| `app/application/memory` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/buyer` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/catalog` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/session` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| `app/infrastructure` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure/cache` | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| `app/infrastructure/security` | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |

矩阵填充率 16%（单元格值 = 独立 Agent 数）
