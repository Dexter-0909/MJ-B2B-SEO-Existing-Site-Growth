# 语义判断、页面决策与验收

先研究行业，再检查本网站。对产品品类、系列、材料、规格、表面工艺、性能、应用、加工、客户类型、定制采购服务、技术知识、选型比较与常见问题逐维扫描。词频供找主题，实际判断依实体、买家动作及对应落地页。将排名词与 URL 按同市场对比。保留每组真实页面的发现、日期和证据路径。

先定案能由已接收语义、企业目录、现有页或竞品落地页解释的组。打开高权重及边界样本，核同义组、特殊规格和重叠页。明确行业外归档。已识别但缺核心买家条件、低价值或要求出站的查询经规则审查后放储备，记录业务理由。未审阅词保留 unanalyzed，继续处理本轮尾部。只有涉及核心买家、独立页决定或真实歧义，且已有证据无法解决时设专项，按问题组设置缺失证据及解决条件。同一根词可以分成已定案的行业切片和高价值混义裸词。学员操作区只呈现页面与待回答的供货事项。

## review.json

按语义先归组。为单复数、词序或经过核实的同义短语定义 `quality.families[]`，含 `id,english_topic,pattern`。模式匹配术语表达时可识别中间加号空格，但原词 ID 和来源不变。多个词出现不同主题或去向时给 `split_evidence`，用业务和 SERP 的实质差别解释。对材料名、颜色、供应动作、应用或尺寸存在实体歧义的短语优先读完整查询。

核实的同行页登记至 `quality.peer_roles[]`，每项填 `url,role,evidence`，role 可为 related_commercial、related_knowledge、supply_chain、unrelated。同词有相关排名，但仍储备或排除时，为该词 ID 在 `quality.archive_reviews` 中保留 `reason,evidence`，说明为什么真实证据仍不支持本轮行动。整页指标辅助判断页面，单独的排名位置或量不替代语义证据。抽查同组得失配对，保存旧规则、覆盖人数、正例、反例、边界以及重新运行后的去向。

- `groups[]` 每组提供 `id,title,dimension,entity,intent,buyer_need,fit,evidence,priority`。优先级 P0–P3，fit 用 core、adjacent、undetermined 或 out_of_scope。可加 `preferred_terms[]`、`peer_pages[{url,evidence}]`。仅开放的研究组应为 P0 或 P1，并提供 `specialist:{task,missing_evidence,method,success_criterion}`。同名产品的不同交付形态、采购动作或目标人群分组。候选主词来自组内精确查询。已关联排名、整页指标、量/KD 覆盖和成员进入机会表。
- `rules[]` 每项写 `id,group_id,pattern,state,reason,reviewed_by,evidence`，可加 `except`（Python 正则）。按数组从上到下议定优先顺序。首次按主题审阅，代表词覆盖核心词量、长尾、竞品重叠、空指标、歧义和否定条件。脚本导出实际命中、抢占和排除例外。明示多数规则后的短语歧义和误差。可用 `overrides[]` 逐词提交 `keyword_id,group_id,state,reason,reviewed_by,evidence`，只保留真实的 Codex 单词复核。
- 状态包括 `semantic` 逐词判断、`reviewed_rule` 已审阅规则、`intent_research` 尚有歧义且须落实检索任务、`business_confirmation` 搜索实体已判但企业供货需证据、`unanalyzed` 尚未分析、`excluded` 范围外、`reserve` 有边缘价值的储备。同义扩展保留成员，不能用兜底正则把未知词标作已判定。
- `placements[]` 在组定义完成后写 `group_id,action,decision_reason,next_action`。已有页面使用 `page_id,module_id,page_evidence,coverage`，部分覆盖必须有 `remaining_need`，写具体尚未回答的买家需求。可加 `required_materials,delivery_check`。动作是 reuse、update、section、new_commercial、conditional_commercial、new_content、update_content、business_confirmation、research、reserve、exclude。
- 建议模块填写 `module_id,module_name,module_content,module_state`。没有现成模块时，沿稳定组号形成拟新增章节，写实际标题和可验收内容。同页正向归属最多保留一个主词，其余持辅助角色。条件页的比较原页仅充当证据。
- 建新页需相同任务的组、内容独立理由 `independent_value`、`candidate_url`、`page_type`，可执行建页需 `ready_evidence`。检查站内同义任务、归属冲突、同 URL、历史保护与企业供货。应用/方案用实际部件、工序或限制与可交付 SKU 证明独立性；存在成熟产品系列时避免单款与系列同词。文章与商业页面分开决策。
- `business_questions[]` 每题写 `id,group_ids,question,evidence,options`。问询交付对象、规格、产销或服务，粒度与实际可回答条件一致。一个组只绑定一个业务题，多个组可归一题。为研究或待核词定义具体实验、证据与成功条件。

## 答复与复核

将用户答复另存 `answers.json`。键为题号，值包含 `status,date,evidence,summary`。可选 `confirmed,unavailable,partial`。partial 必须带已证实的 `confirmed_ids` 或 `unavailable_ids`。程式按题目作用到所有成员，未答词保留待确认。确认后重新审查可供范围、页面信号和独立价值。若部分词能推进，先通过 overrides 拆组、更新企业题的关联，然后补获确认的证据和 placement。曾标为条件候选的整组即使全量确认，也先进入页面复核。采纳新的去向前先比对历史页号和 URL。

先验证真实结构，再由负责验收的人核对来源、词组边界、机会与剩余需求。将 `acceptance:{approved:true,reviewed_by,date,evidence}` 写进审阅文件，仅用于已经经受该轮人工复核的范围。导入、统计、初步分类、语义完成、高价值专项、页面规划独立计数。新建候选不要求凑数。缺搜索量或 KD 可以继续形成需求组。当前仍存专项意图词时标为阶段性草案，说明待查批次和优先组。
