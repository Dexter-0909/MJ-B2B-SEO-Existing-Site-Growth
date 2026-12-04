# 学员操作与接续执行

1. 提交企业资料和四类行业资料。运行已有网站 SEO 诊断，沿用诊断交接的 `existing-pages.csv`、`history-protection.csv`、`materials.json`。
2. 在客户项目调用本 Skill。核对一次本轮文件、市场和草案范围。工作台只监听本机，Codex 通过 `python scripts/workbench.py --workbench 完整成果目录 --open` 打开。关闭本机进程后用相同目录重开。
3. 从左侧选「现有页面优化」「新增商业页面」「博客及内容建设」。展开检查需求、关键词、竞品与剩余缺口。变化后按保存。旧 URL 保持原状，条件候选需补企业材料并由 Codex 重新评审。
4. 在「企业待确认」选可供、部分可供或不供，写清事实和型号后保存。导出答复交给 Codex。Codex 对齐 `review.json` 中问题与成员，用 `--answers` 接到新输出；部分确认按成员范围处理，未答的原条件仍有效。
5. 在页面卡选原址优化或页内承接，并选择日期。到「SEO 执行排期」核对。到「给 Codex 的任务」下载 `seo-tasks.json` 后交给 On-page Skill。更新新页或新增文章先完成草案的事实和重复检查。状态保存在成果目录的 `workbench-choices.json`，随目录保留。

## On-page SEO

在「给 Codex 的任务」下载当前 `seo-tasks.json`。执行范围取 `tasks[]` 中已审核且已排期的记录。只有 `type: onpage` 的现网页交给单页读取入口。`prepare_content` 属于已批准的新页准备任务，执行另行安排。`onpage/` 提供所有可优化页面的规划资料。

把任务文件、实际工作台目录和预期的项目地址、市场、语言交给校验脚本。脚本核查工作台版本、`revision`、`fingerprint`、保存选择的 `version` 及当前任务清单，然后对每个已排期现网页调用原版 `architecture-page`。输出是原版逐页读取结果与交接回执。

```sh
python scripts/onpage_handoff.py --workbench GROWTH --tasks seo-tasks.json \
  --site https://www.example.com --market US --language en \
  --onpage-script ONPAGE/scripts/onpage.py --out PAGE_INPUTS
```

逐页命令明确传入 `--page-id`、`--keyword-map`、`--library`、`--market`、`--language` 和 `--source`。页级主词来自逐词归属表的 `primary` 行，在任务顶层提供 `page_primary_keyword_id` 和 `page_primary_keyword`。需求组代表词在简报中以 `group_representative_keyword` 显示。只有辅助词的页内模块任务可保留空页级主词。

空任务、已有本轮正式优化完成回执、工作台或选择版本已变化、页面身份或规划与任务不符时，脚本在调用原版前停止。用 V1.0.4 的 `workbench.py` 打开原成果目录并重新下载任务，可沿用原有工作台和选择记录。

默认逐页交接无需原版 `site-queue`。项目明确需要该入口时，先按原版规范单独准备项目索引与已核的选择记录。实际改稿、网站写入与进度记录由项目接续流程负责。

## 正式优化完成回写

正式网站保存并回读验收后，通过正在运行的 V1.0.4 工作台回写。工作台将完成回执存入本轮记录，原审核决定、排期及先前回执仍保留。原任务导出会因选择版本变化失效，下一次执行前应重新下载。

```sh
python scripts/optimization.py --port PORT --fingerprint FINGERPRINT record --receipt completion.json
```

每份新回执从任务文件复制 `page_id`（任务的 `id`）、`url`、`round_id`、`site`、`market`、`language`、`revision`、`fingerprint`。填写 `status: "optimized"`、`environment: "production"`、带时区的 `published_at` 和 `recorded_at`，以及正式保存和前台回读的 `evidence`。验收对象 `acceptance` 含 `result: "passed"`、`http_status: 200` 和匹配原址的 `canonical`。工作台保存既有选择与排期快照，可附实测记录、截图或备份路径。

已嵌入规划数据的正式回执与新回写共用完成判断。有发布验收且可精确匹配页面及项目的旧回执仍有效。草稿、测试环境、单页读取结果和缺验收的记录不触发完成。对同一真实回执的重复提交可安全重试。

## 主动开启新一轮

用户明确要求再次优化已完成页面时，指定原页号、处理方式和新的排期。可在 Codex 中直接提出，也可执行下面的命令。

```sh
python scripts/optimization.py --port PORT --fingerprint FINGERPRINT reopen \
  --page-id PAGE_ID --decision optimize --date YYYY-MM-DD
```

新一轮拥有独立的 `round_id`，旧审核、排期及完成历史仍可追溯。新的回执须使用该轮 ID 和本轮实际发布验收。重开后重新下载执行任务。
