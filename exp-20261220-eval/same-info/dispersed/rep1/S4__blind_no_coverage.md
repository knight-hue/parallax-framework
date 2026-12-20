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

- **[error_handling/low]** [error_handling] app/application/memory/preference_selector.py:110-112 _rank_by_relevance 中 embed_batch 返回的向量长度与 likes 不一致时仅检查数量，未检查维度（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:110-112`
  - 依据：代码检查了 `len(vectors) != len(likes) or not query_vector`，但未检查每个 vector 的维度是否与 query_vector 一致。不过 _cosine 内部已处理 `len(left) != len(right)` 返回 0.0，因此维度不一致不会抛异常，只会得到 0 分并降级排序，属于可接受的容错行为，不构成缺陷。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:118-120 _rank_by_relevance 声称“回到原始相对顺序输出”，实际按相似度降序返回（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:118-120`
  - 依据：注释声称 picked 会“回到原始相对顺序输出，避免注入块的行序每轮抖动”，但代码直接取 scored[:top_k] 的 preference，scored 已按 (-score, index) 排序，因此返回顺序是相似度降序而非原始顺序。这与 _latest_first 的实现（用 `[p for p in likes if p in newest]` 复原原始顺序）不一致，导致注入块行序随 query 变化而抖动，与注释声明的稳定性目标相悖。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:124-126 _latest_first 用 `p in newest` 做成员判断，依赖 BuyerPreference 的相等语义，可能误删重复偏好（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:124-126`
  - 依据：`[p for p in likes if p in newest]` 使用 `==` 判断成员，而非对象身份。若 BuyerPreference 是 dataclass（值相等），两条内容完全相同但 created_at 不同的偏好会被视为相等；当 newest 只包含其中一条时，`p in newest` 对两条都返回 True，导致返回条数超过 top_k。若 BuyerPreference 未定义 __eq__（默认身份比较），则行为正确。该实现依赖未在本文件可见的 BuyerPreference 相等语义，存在隐患。
- **[security/high]** [security] app/application/memory/preference_selector.py:88-88 select() 末尾的 [:top_k] 截断会丢弃 dislike，违反“黑名单全量保留”的安全底线（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:88-88`
  - 依据：模块文档明确声明 dislike 必须全量保留、不参与 top_k 截断，但 select() 在拼接 dislikes + selected_likes 之后又对整个列表做 [:top_k]。当 dislike 数量 >= top_k 时，dislikes 自身会被截断；当 dislike 数量 < top_k 时，likes 的选取虽然按 top_k 计算，但最终结果仍被截到 top_k，导致 dislikes 与 likes 的总数被压缩，dislike 可能被挤掉（例如 dislikes=2、top_k=2 时 likes 全被丢弃，dislikes 保留；但 dislikes=3、top_k=2 时第 3 条 dislike 被丢弃）。更严重的是：likes 分支用 top_k 作为预算，而 dislikes 也占用同一预算，二者预算未分离，导致 dislike 被截断。触发条件：preferences 中 dislike 条数 > top_k。
- **[boundary/low]** [boundary] app/domain/buyer/preference.py:26-34 BuyerPreference 未校验 buyer_id 为空（确认存在缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/buyer/preference.py:26-34`
  - 依据：BuyerPreference 对 kind 和 statement 都做了非空/白名单校验，但 buyer_id 完全没有校验。PreferenceStore 的语义是“按 buyer 持久化偏好”（list_by_buyer / delete(buyer_id, ...)），空 buyer_id 会生成一条无法归属到任何买家的偏好记录，且 list_by_buyer("") 会把所有这类脏数据一起返回，delete 也无法区分来源。同文件对 statement 使用 `not self.statement.strip()` 的严格校验，说明作者本意是拒绝空标识，buyer_id 属于遗漏。
- **[logic/low]** [logic] app/domain/buyer/preference.py:33-34 BuyerPreference 的 created_at 使用 UTC ISO 字符串，与同仓库 _now_iso 一致，非缺陷（确认并非缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/buyer/preference.py:33-34`
  - 依据：created_at 在 __post_init__ 中用 object.__setattr__ 赋值，这是 frozen dataclass 中修改字段的正确做法（直接 self.created_at = ... 会抛 FrozenInstanceError）。时间戳带 timezone.utc，与 conversation_store.py 的 _now_iso 风格一致，不存在 naive/aware 混用问题。
- **[boundary/low]** [boundary] app/domain/catalog/money.py:24-28 Money.of 未拒绝 bool 类型的 amount（True 被当作 1）（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:24-28`
  - 依据：Money.multiply 显式检查了 `isinstance(quantity, bool)`，但 Money.of 只检查 `isinstance(amount, int)`。由于 bool 是 int 的子类，Money.of(True, 'USD') 会通过校验并创建 amount_in_minor_units=1 的 Money，与 multiply 的防御不一致，属于边界校验遗漏。
- **[boundary/low]** [boundary] app/domain/session/ports/conversation_store.py:24-41 ConversationTurn 声明了 VALID_ROLES 但 __post_init__ 未校验 role（确认存在缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/session/ports/conversation_store.py:24-41`
  - 依据：模块定义了 VALID_ROLES = ("buyer", "agent")，且 ConversationTurn.role 的注释明确限定为 buyer/agent，但 __post_init__ 只校验了 session_id，完全没有使用 VALID_ROLES。因此 role 为任意字符串（如 "system"、""、拼写错误 "buyer "）都能构造成功并写入存储，下游按 role 分支渲染/统计时会出现未覆盖分支或静默丢数据。VALID_ROLES 在整个文件中除定义外无任何引用，说明校验被遗漏而非有意省略。
- **[boundary/low]** [boundary] app/domain/session/ports/conversation_store.py:44-51 ConversationEventRecord 未校验 session_id 与 type 非空（确认存在缺陷）
  - 独立来源 1 个：reader-r0-1｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/session/ports/conversation_store.py:44-51`
  - 依据：ConversationTurn 在 __post_init__ 中强制校验 session_id 非空，而同一文件里语义对等的 ConversationEventRecord 没有任何校验：session_id 为空或 type 为空字符串都能构造成功。事件记录按 session_id 归属会话（list_turns/find_session 均以 session_id 为键），空 session_id 的事件会变成无法追溯的孤儿数据，与模块“供事后追溯、客服排查”的目标直接冲突。
- **[boundary/low]** [boundary] app/infrastructure/cache/cached_embedding_client.py:76-76 embed_batch 用 `vector or []` 会把合法的空向量/零向量替换为空列表（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:76-76`
  - 依据：返回语句 `[vector or [] for vector in results]` 依赖真值判断，若 inner 返回的向量是空列表（例如上游对空文本返回 []）或 results 中某项仍为 None（inner 返回数量少于 pending 时 zip 截断），都会被静默替换成 []，调用方无法区分“未计算”与“空向量”，且长度与输入 texts 可能不一致。
- **[logic/medium]** [logic] app/infrastructure/cache/cached_embedding_client.py:34-36 embedding 缓存 key 未包含 model，换模型后复用旧向量（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:34-36`
  - 依据：模块文档声明 key 用 sha256(model + text)，且 __init__ 保存了 self._model，但 _key 只对 text 做哈希，model 未参与。不同模型（或同一模型不同版本）共享同一缓存键，切换模型后仍会取到旧模型生成的向量，导致检索/语义缓存相似度计算错误，且向量维度不一致时 _cosine 直接返回 0.0 造成静默未命中。
- **[error_handling/medium]** [error_handling] app/infrastructure/cache/redis_cache.py:118-136 zadd_and_count 在 Redis 不可用时返回 0，限流被完全绕过（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:118-136`
  - 依据：Redis 不可用时返回 0 意味着不限流，可能放大上游压力；但这是与 set_if_absent 一致的显式降级策略（注释“按不限流处理”），属于有意设计，不判定为缺陷。
- **[error_handling/low]** [error_handling] app/infrastructure/cache/redis_cache.py:66-72 get_json 解析失败时调用 delete 未做异常保护，可能向上抛出（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:66-72`
  - 依据：get_json 的契约是“全部读写都吞异常并降级为未命中”，但 json.loads 失败分支里直接 await self.delete(key)，而 delete 内部虽有 try/except，若 delete 被替换实现或抛出非 Exception 之外的错误（如 CancelledError 之外的 BaseException）会破坏契约；更直接的问题是此处未像其他分支那样包裹 try，与类文档声明的“全部吞异常”不一致。
- **[boundary/low]** [boundary] app/infrastructure/cache/semantic_cache.py:40-44 _UNSAFE_RE 中“这个/那个/它”等单字模式会误伤正常咨询问句（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:40-44`
  - 依据：这些模式确实会拦截包含“这个/那个/它”的普通问句，导致语义缓存命中率下降，但这是文档明确声明的保守策略（“宁可多花一次调用，也不能给出答非所问的回复”），属于有意的安全取舍而非错误行为，因此不判定为缺陷。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:104-110 语义缓存桶 key 忽略 scope 参数，偏好变更后旧回复不会失效（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:104-110`
  - 依据：_bucket_key 接收 scope 参数并在文档中明确说明 scope 用于装载买家偏好指纹，使偏好新增/撤回后旧回复自动失效；但实现里 sha256 只拼接了 self._namespace 和 buyer_id，scope 完全没有参与计算，因此不同 scope 得到同一个桶 key。lookup/remember 传入的 scope 实际被丢弃，买家撤回偏好后仍会命中撤回前生成的回复（例如仍宣称“符合您不要塑料的偏好”），违反模块自述的安全边界 2b。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:126-130 lookup 未检查 has_history，多轮上下文会话仍会命中语义缓存（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:126-130`
  - 依据：模块文档的安全边界 3 明确要求“会话内已有多轮上下文时不命中”，remember 中确实检查了 has_history，但 lookup 只判断 self._enabled 和 is_cacheable_query(query)，完全没有使用 has_history 参数。因此带上下文的会话（如“那款多少钱”）仍会从缓存返回与上下文无关的旧回复，答非所问。
- **[logic/medium]** [logic] app/infrastructure/cache/semantic_cache.py:166-169 语义缓存 remember 截断保留最旧条目而非最新条目（确认存在缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:166-169`
  - 依据：注释称“单个 buyer 桶内保留的最近条数”，但 entries.append 后使用 entries[:_BUCKET_LIMIT] 取的是列表前 30 条，即最旧的条目，新写入的条目在桶满后被直接丢弃。结果是桶内长期保留陈旧回复，新回复永远无法进入缓存，与“保留最近条数”的意图相反。
- **[security/low]** [security] app/infrastructure/security/content_filter.py:24-32 content_filter 正则未覆盖大小写变体与多行注入，但属已知范围（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/content_filter.py:24-32`
  - 依据：DANGEROUS_PATTERNS 使用 (?i) 已覆盖大小写，且模块文档明确说明只做正则、语义级判断交给 L4 与漂移检测，属于分层防御的既定边界，不判定为缺陷。
- **[security/low]** [security] app/infrastructure/security/output_guard.py:44-52 output_guard 脱敏后未处理跨模式重叠，可能残留部分敏感串（确认并非缺陷）
  - 独立来源 1 个：reader-r0-2｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:44-52`
  - 依据：各模式依次 subn 替换，若某模式替换后产生新的可匹配片段（如 REDACTED 本身不含敏感词）不会造成残留；内部工具名与 URL 模式互不重叠，实际不会出现漏脱敏，因此不判定为缺陷。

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
| `570f58fa92ef` | 1 | 0 | `partition_gap` | — |
| `5d929055a8d9` | 1 | 0 | `partition_gap` | — |
| …另有 16 条未列出 | | | | |

> `reader_miss` 是漏检候选，不是缺陷结论；零检出同样可能是证据真的干净。

## 覆盖率矩阵

| 维度 \ 类型 | logic | concurrency | boundary | error_handling | resource_leak | security | performance | api_misuse |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `app` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/application` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/application/memory` | 1 | 0 | 0 | 1 | 0 | 1 | 0 | 0 |
| `app/domain` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/buyer` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/catalog` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/session` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure/cache` | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| `app/infrastructure/security` | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |

矩阵填充率 14%（单元格值 = 独立 Agent 数）
