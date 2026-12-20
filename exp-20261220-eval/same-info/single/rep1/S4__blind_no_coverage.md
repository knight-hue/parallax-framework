# Parallax 运行报告 `c43dd05c5ca0`

**审查目标**：审查这个代码仓库，找出其中真实存在的缺陷。只报告你能引用具体代码作为依据的问题。

## 结论概览

| 结论 | 条数 | 含义 |
| --- | ---: | --- |
| 高置信 | 0 | 独立支持通道满足运行阈值（事实仍需验证） |
| 待验证 | 15 | 支持不足、相关性超限或尚待验证 |
| 争议 | 1 | 存在极性相反的主张，需外部裁决 |

## 运行审计

- 插件：`code_audit`｜轮次：1｜停止原因：`max_rounds_reached`
- 参与 Reader：1 个（每轮全新身份）
- 账本条目：17
- 独立性画像：有效通道 1.00 / 1，归一化 100.0%，证据重叠 0.0%，输出隔离 `verified`
- 相关性预算：`满足`｜证据重叠上限 100.0%
- 证据血缘：47 个节点 / 64 条边
- 去共同上游后的通道：1；共同推理上游：0；未解析血缘：0

| 轮次 | Reader 数 | 本轮新主体 | 证据覆盖 | 矩阵填充 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 1 | 16 | 0% | 0% |

## 高置信结论

（无）

## 待验证（孤证）

- **[logic/low]** [logic] app/application/memory/preference_selector.py:118-126 _rank_by_relevance 的注释声称“回到原始相对顺序输出”，但实际按相似度排序返回（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:118-126`
  - 依据：代码注释写明“回到原始相对顺序输出，避免注入块的行序每轮抖动导致重复注入”，但实现直接 `picked = [preference for _, _, preference in scored[:top_k]]`，scored 已按 (-相似度, index) 排序，因此返回的是相似度降序而非原始相对顺序。这与 _latest_first 的实现（`[p for p in likes if p in newest]` 恢复原始顺序）不一致，导致开启相关性排序时注入块行序随 query 变化，与注释声明的稳定性目标相反，也会让依赖“稳定行序”的 Prompt Cache / 去重逻辑失效。
- **[logic/low]** [logic] app/application/memory/preference_selector.py:128-132 _latest_first 用 `p in newest` 做成员判断，依赖 BuyerPreference 的值相等语义，可能误删/误留重复偏好（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:128-132`
  - 依据：`[p for p in likes if p in newest]` 使用 `in` 运算符，对 dataclass 而言是值相等比较（__eq__），而不是对象身份比较。若两条偏好内容完全相同（同 kind、同 statement、同 created_at），它们会被视为相等：当 newest 只包含其中一条时，两条都会被保留，导致返回数量超过 top_k；反之若 newest 含一条而 likes 中有多条相等项，也会全部保留。这破坏了“取 top_k 条”的契约。
- **[logic/high]** [logic] app/application/memory/preference_selector.py:88-100 select() 在 dislikes 数量超过 top_k 时仍截断黑名单，违反“dislike 全量保留”的安全底线（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/application/memory/preference_selector.py:88-100`
  - 依据：模块文档明确声明 dislike（忌口/黑名单）必须全量保留、不参与 top_k 截断，因为漏掉黑名单会导致推荐用户明确拒绝的商品。但 select() 最后一行 `return (dislikes + selected_likes)[:top_k]` 对整个拼接结果做切片，当 dislikes 数量 >= top_k 时，部分 dislike 会被直接丢弃；当 dislikes 数量 > top_k 时，甚至所有 like 都被挤掉且黑名单仍不完整。触发条件：买家积累的 dislike 条数达到或超过 top_k（例如 top_k=5 而买家有 6 条忌口）。此时返回的偏好列表缺少至少一条黑名单，与文档承诺的安全语义直接矛盾。
- **[boundary/low]** [boundary] app/domain/catalog/money.py:36-44 Money 直接构造绕过不变量校验，add/multiply 返回未校验实例（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:36-44`
  - 依据：Money.of 校验了 amount 非负整数与 currency 受支持，但 add/multiply 直接调用 dataclass 构造器 Money(...) 而非 Money.of(...)，且 __post_init__ 未做任何校验。因此 Money(amount_in_minor_units=-1, currency='XXX') 可以合法构造，add/multiply 的结果也不经过不变量检查；同时 from_major_units 对负数 major 会经 round 后由 of 抛错，但直接构造路径完全无防护，与模块 docstring 声明的“不变量”不符。
- **[logic/medium]** [logic] app/domain/catalog/money.py:30-33 Money.from_major_units 对 JPY 等零小数币种按 100 倍换算，金额放大 100 倍（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/catalog/money.py:30-33`
  - 依据：SUPPORTED_CURRENCIES 包含 JPY，而 JPY 的最小货币单位就是 1 元（无小数位）。from_major_units 对所有币种统一 round(major * 100)，to_major_units 统一 /100，导致 JPY 金额被放大 100 倍（1000 日元变成 100000 分，展示为 1000.00 JPY 但内部值错误），与“以最小货币单位存储”的不变量冲突。注释虽标注“demo 暂统一”，但这是价格核心不变量上的真实错误行为。
- **[boundary/low]** [boundary] app/domain/session/ports/conversation_store.py:29-40 ConversationTurn 未校验 role 是否在 VALID_ROLES 内（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/domain/session/ports/conversation_store.py:29-40`
  - 依据：模块定义了 VALID_ROLES = ("buyer", "agent")，但 ConversationTurn.__post_init__ 只校验了 session_id 非空，role 字段完全没有校验。传入任意字符串（如 'system'、'assistant'、空串）都能构造成功并落库，下游按 role 分支渲染/统计时会出现未预期值。
- **[boundary/low]** [boundary] app/infrastructure/cache/cached_embedding_client.py:76-79 embed_batch 用 `vector or []` 兜底，零向量/空向量被静默替换为空列表（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:76-79`
  - 依据：返回语句 `[vector or [] for vector in results]` 会把任何 falsy 的向量（空列表）替换成新的空列表，同时若 inner.embed_batch 返回的条数少于 pending（例如部分失败或实现返回空），zip 会静默截断，剩余 results 位置保持 None 并被转成 []，调用方拿到长度正确但内容为空的向量，且没有任何异常或日志，问题被掩盖到下游检索阶段。
- **[logic/medium]** [logic] app/infrastructure/cache/cached_embedding_client.py:33-35 embedding 缓存 key 未包含 model，换模型后返回旧模型的向量（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/cached_embedding_client.py:33-35`
  - 依据：模块 docstring 明确声明“key 用 sha256(model + text)”，构造函数也接收并保存了 self._model，但 _key 只对 text 做 sha256，model 从未参与。不同模型（或同一模型不同版本/维度）的向量会共用同一缓存键，换模型后仍返回旧向量，导致向量维度不匹配或检索质量下降；且 _TTL_SECONDS 为 7 天，污染窗口很长。
- **[logic/medium]** [logic] app/infrastructure/cache/redis_cache.py:104-116 set_if_absent 在 Redis 故障时返回 True，幂等键失效导致重复执行（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:104-116`
  - 依据：文档明确说明这是有意的降级：宁可退化成没有幂等保护，也不能因缓存故障拒绝服务。属于设计取舍，不是实现缺陷。
- **[logic/low]** [logic] app/infrastructure/cache/redis_cache.py:126-133 zadd_and_count 的 pipeline 中 zcard 结果索引依赖命令顺序，且 expire 在事务内执行，逻辑正确（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:126-133`
  - 依据：pipeline(transaction=True) 保证命令按序执行，results 顺序为 [zremrangebyscore, zadd, zcard, expire]，results[2] 确实是 zcard 结果；zremrangebyscore 使用 0 作为下界，若成员分数为负则不会被清理，但 now 为时间戳通常为正。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:104-112 语义缓存桶 key 忽略 scope，偏好指纹失效导致撤回偏好后仍命中旧回复（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:104-112`
  - 依据：_bucket_key 接收 scope 参数并在 docstring 中明确说明 scope 用于装载买家长期偏好指纹，但实际计算 digest 时只拼接了 self._namespace 与 buyer_id，scope 完全没有参与哈希。因此偏好新增或撤回后桶 key 不变，lookup 仍会读到旧桶里的条目并返回在旧偏好下生成的回复——正是注释里描述的“向用户断言一条刚删掉的偏好”的事故。同时 remember 写入也落在同一个桶，新旧偏好下的回复混在一起。
- **[logic/high]** [logic] app/infrastructure/cache/semantic_cache.py:121-126 lookup 未校验 has_history，多轮上下文会话仍会命中语义缓存（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/semantic_cache.py:121-126`
  - 依据：模块 docstring 的安全边界第 3 条要求“会话内已有多轮上下文时不命中”，remember 也确实用 has_history 做了写入拦截，但 lookup 只检查了 self._enabled 与 is_cacheable_query(query)，完全没有使用 has_history 参数。结果是：只要桶里存在历史条目，带上下文的会话（如“那款多少钱”）仍会命中并返回脱离上下文的旧回复。
- **[security/low]** [security] app/infrastructure/security/content_filter.py:44-52 sanitize_tool_output 的替换占位符本身可能被后续模式再次匹配，且未处理大小写/空白变体（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/content_filter.py:44-52`
  - 依据：逐条 pattern.subn 顺序执行，占位符 FILTERED_PLACEHOLDER 为中文“内容已过滤：疑似注入”，不匹配任何 DANGEROUS_PATTERNS（均为英文或“忽略/扮演”等中文动词），因此不会出现二次替换或无限膨胀；hit 标志用 count 累积，逻辑正确。正则覆盖有限属于设计取舍（docstring 已说明只做正则、语义判断交给 L4），不构成可复现缺陷。
- **[error_handling/low]** [error_handling] app/infrastructure/security/output_guard.py:57-70 audit_output 对空字符串返回 safe=True，但非字符串/None 输入会抛异常（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:57-70`
  - 依据：`if not text: return True, text` 对空串与 None 都返回安全，随后 `pattern.subn(REDACTED, cleaned)` 要求 cleaned 为 str。若调用方传入 None，会因 `not text` 为真而提前返回 (True, None)，不会抛异常；传入非 str 的非空对象（如 int）才会在 subn 处抛 TypeError。但函数签名标注 text: str，调用方按契约传 str，因此不构成真实缺陷。
- **[security/low]** [security] app/infrastructure/security/output_guard.py:40-44 SENSITIVE_PATTERNS 中内部工具名正则未做 re.IGNORECASE，大小写变体可绕过脱敏（确认并非缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/security/output_guard.py:40-44`
  - 依据：`\b(?:product_search_tool|...)\b` 默认区分大小写，若模型输出 `Product_Search_Tool` 则不会命中。但该层定位是“最后一道闸”的兜底脱敏，且工具名由系统 prompt 与工具 schema 固定为小写下发，模型复述时通常保持原样；同时 L1/L2 层已限制工具暴露。属于可加固点而非可确认的缺陷，故记为 not_a_defect。

## 争议（需裁决）

- **[error_handling/medium]** [error_handling] app/infrastructure/cache/redis_cache.py:62-66 get_json 在 JSON 解析失败时调用 delete 未做异常保护，脏值会向上抛出异常（确认存在缺陷）
  - 独立来源 1 个：reader-r0-0｜置信度 0.5
  - 反证状态：`unverified`
  - 源：`app/infrastructure/cache/redis_cache.py:62-66`
  - 依据：模块约定所有缓存读写都吞异常并降级为未命中，但 get_json 的 ValueError 分支里直接 `await self.delete(key)`。delete 内部虽然吞掉了 Redis 异常，但 `self._client.delete(key)` 的调用本身在 delete 的 try 内，所以这里其实安全……需要确认：delete 的 try 覆盖了 await，因此不会抛出。
  - 争议对手：6af82099c3cc, 6af82099c3cc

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
| `570f58fa92ef` | 1 | 0 | `partition_gap` | — |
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
| `app/domain/catalog` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/domain/session` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `app/infrastructure/cache` | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| `app/infrastructure/security` | 0 | 0 | 0 | 1 | 0 | 1 | 0 | 0 |

矩阵填充率 11%（单元格值 = 独立 Agent 数）
