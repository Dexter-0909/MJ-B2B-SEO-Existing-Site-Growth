# 范围与命令

Python 3.11+，标准库。Codex 可将指定工作簿所选表和行另存为 UTF-8 CSV/TSV，记录工作表、首行、筛选规则及原件。直接读取表格的列、行与 URL；真实页面和企业资料辅助判定。每次规划选新目录。

```sh
python scripts/growth.py scope --inputs inputs.json --out scope-01.json
python scripts/growth.py prepare --inputs inputs.json --out intake-01
python scripts/growth.py build --inputs inputs.json --scope scope-01.json --review review.json --out growth-01
python scripts/workbench.py --workbench growth-01 --open
```

Scope 列出所收到的原行与实际纳入词的来源。向用户核对数据范围，之后才将该 scope 文件交给 build。目录、旧草案、网站项目中的表格可以定位资料，只有用户指定的文件加入行业词。明确指定的竞品逐词报告可贡献发现词，本轮只有已知行业表的场景可设置为 evidence。Top Pages 固定是辅助。禁止将 GSC、自站排名、博客词库、历史追踪、网站诊断、关键词 ID 对照或企业资料作为自动发现项。

```json
{
  "site": "https://example.com",
  "market": "US",
  "language": "en",
  "revision": "US-en-2026-12-03",
  "existing_pages": "audit/existing-pages.csv",
  "history_protection": "audit/history-protection.csv",
  "audit_materials": "audit/materials.json",
  "sources": [
    {"id":"seed", "file":"seeds.csv", "role":"keyword_scope", "kind":"keywords",
     "provider":"semrush", "date":"2026-12-03", "columns":{"keyword":"Keyword","volume":"Volume","kd":"Keyword Difficulty"}},
    {"id":"rank", "file":"ranks.csv", "role":"evidence", "kind":"rankings",
     "columns":{"keyword":"Keyword","url":"URL","position":"Position"}, "filters":{"Position Type":["organic"]}},
    {"id":"top","file":"top.csv","role":"evidence","kind":"top_pages",
     "columns":{"url":"URL","traffic":"Traffic","keyword_count":"Number of Keywords"}}
  ]
}
```

- 文件路径相对配置所在目录。CSV/TSV 原行字段和过滤结果保留。筛选按原表类型字段核实，需数字区间时先另存已查验副本并保留原行号。
- 只有原表提供时，增加 `columns.cpc`，保留单位或币种的原字段名与观察行。可选 `page_performance` 指向按真实 URL 准备的 `url,summary`，摘要保留工具、时间窗与市场缺项。可选 `optimization_records` 为历史回执数组，每项含 `page_id,recorded_at,evidence`。能触发当前轮完成的回执须同时满足[正式优化完成回写](handoff.md#正式优化完成回写)的身份与验收条件。用 `--carry-from` 延续同页同址的优化轮次和已核回执。将经诊断判定的分页或功能出口写入 `non_planning_pages` 的 URL 列表，原始保护账保留。
- 关键词按 Unicode NFC、大小写、空白去重。规格和标点保留。旧 `keyword_ids` 用于保持编号。若它包含范围外旧词，用本轮收录词和旧表精确关联并保存范围内的 ID 对照。旧 `history` 只用于处理状态和批次。老项目的 `architecture_tables` 支持旧页号与 URL 对照。
- 来源用途与列映射参与指纹。改变文件内容、角色、筛选、顺序或范围后先再核；build 会拒绝旧锁。显式追加用新 `revision`，运行 scope 时传 `--previous-scope scope-01.json`。经确认后 build 到新目录。
- `scope-lock.json` 与 `source-register.json` 可在工作台查阅。GSC 和企业资料按 URL、市场、窗口及型号取证。Top Pages 的流量/排名词数与同词排名、词量分开。
- 新输出可加 `--carry-from OLD_WORKBENCH`。匹配同站且 ID 和 URL 一致的原选择随新版本保留。冲突单列旧回执，企业文字答复不能自行转换为型号、标准或发布证据。
- `--require-complete` 在有明确剩余高价值意图研究或其他阶段未通过时返回 2，仍可交付阶段草案。缺量或 KD 原样保留。
