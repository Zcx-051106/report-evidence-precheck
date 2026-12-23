# report-evidence-precheck 规则说明（免费版 v0.1.0）

本工具只做**证据结构预检**：检查引用、来源字段、URL 格式、日期、证据表结构与覆盖情况。
它**不判定数据是否真实、不识别造假、不保证报告可交付**；URL 格式有效也不代表内容真实。
免费版不检查正文金额与证据表金额是否一致、不做报价/成交措辞检查、不做绝对化用语检查或其它付费全量规则。

## 严重级别与结论

- `FAIL`：明确的结构性错误。
- `WARN`：需要人工注意的风险点；非严格模式下不影响退出码 0。
- `INFO`：提示信息。
- `verdict`：存在 FAIL → `fail`；否则覆盖不足 → `insufficient`（退出码 3，**不能视为审查通过**）；否则有 WARN → `warn`（`--strict` 下退出码 1）；否则 `pass`。
- 严格模式 `--strict` 下只要有 FAIL 或 WARN 即退出码 1；`--compact` 仅减少屏幕摘要，不改变输出文件。

## 覆盖（coverage）

满足以下条件才视为「覆盖充分」：

1. 报告存在来源清单（`## 来源清单` 或 `## 来源` 标题）且解析出至少一条 `[S编号]` 来源；或存在证据表且至少一行数据。
2. 正文（去除来源清单与证据表区块后）至少引用了一个已定义的编号（`[Sx]` 或 `[Ex]`）。

只有表格、没有来源/引用，或只有无引用的散文，都判为**覆盖不足**：输出 `insufficient`，并在 `audit-report.md` 中写明「覆盖不足……不能视为通过」。这避免把「脚本没有发现规则问题」误解为完整审查通过。

## 规则表

| 规则 | 默认级别 | 检查内容 |
|---|---|---|
| R01 | FAIL | URL 校验：占位域名（example.com/org/net、test.com、localhost、invalid 等）或占位提示（占位、示例、待填、placeholder、fake）；裸 `www.xxx` 缺协议；Markdown 链接、`http(s)://` 文本、`www.` 文本中格式无效的 URL（缺协议、非法主机/端口、含空白等）。格式有效不代表内容真实。 |
| R02 | INFO | 同一 URL 在来源清单/证据表中重复写明。 |
| R03 | WARN | 来源 URL 仅为域名首页（无路径）或本机内网地址（localhost、IP、.local/.internal/…）。 |
| R04 | FAIL/WARN | 引用闭环：正文引用了未定义编号、来源编号重复定义、来源或证据表已定义却未被正文引用（WARN）、来源清单为空。 |
| R05 | FAIL | 来源字段完整性：每条来源须有编号、标题、URL、核查日期、来源等级、来源类型。字段解析按**明确字段边界**：以 `|` 分段，识别 URL、日期、等级（S1–S4 及别名）、类型（real/historical/vendor_quote/official_vendor…）；带标签的字段需标签与值完整。标题或 URL 中偶然出现的日期、等级、类型词不算字段已填写。 |
| R06 | FAIL | 核查日期必须是合法日历日期（如 2026-02-30 非法），且不得晚于审查日期（`--today`，默认本机当天）。 |
| R09 | FAIL/WARN/INFO | 证据表基础结构：缺少必需列（id,title,url,check_date,status）、缺少 id/title/url、id 重复、status 非 real/historical/vendor_quote；`url` 格式无效或为占位链接（FAIL）；`check_date` 非法/晚于审查日期（FAIL）；未被正文引用（INFO）。不做金额比对。 |
| R11 | WARN | 报告正文出现占位符词（TODO、待补充、待填写、待补、XXX、TBD、FIXME、占位符、[待填] 等），且不在「待提供数据」一类明确标记缺失的短语内。 |

> 编号存在跳号（如没有 R07/R08/R10）是因为这些高级规则仅存在于付费全量版本；免费版源码不含其实现，本规则表已如实反映。

## 输入与安全

- 报告：`.md`/`.txt`，UTF-8（含 BOM）或 GB18030，≤5 MiB；空文件、二进制内容、过大文件、缺失文件 → 退出码 2。
- 证据表：CSV，≤5 MiB，必需列同上。
- `--today` 必须是合法 YYYY-MM-DD，否则退出码 2。
- **原文件保护**：输出路径（`audit-report.md`、`findings.csv`、`summary.json`）与输入报告/证据表为同一文件时——包括相对路径、符号链接、硬链接或其它指向同一文件身份的写法——脚本在读取/写入前拒绝执行（退出码 2），不产生任何输出。
- **CSV 注入防护**：`findings.csv` 中来自报告的不可信文本（如发现的摘录）若以 `=`、`+`、`-`、`@`、制表符、回车或前导空白后接这些字符开头，会被加单引号前缀；`rule_id` 首列为规则编号。`summary.json` 保留原始文本。
- 离线：脚本仅导入标准库模块，不发起任何网络请求，也不调用子进程。

## 输出文件

- `audit-report.md`：中文预检报告，含定位声明（证据结构预检、不判定数据是否真实、不识别造假、不保证报告可交付）、结论、规则发现表、覆盖说明、隐私说明。隐私说明写明：脚本在本机离线运行，不联网；若由宿主 AI/Agent 调用本脚本，内容是否上传或存储取决于宿主自身的产品与配置，与本脚本无关。
- `findings.csv`：UTF-8 BOM，列 `rule_id,severity,location,excerpt,message`。
- `summary.json`：UTF-8，含 `tool`、`version`、`edition`、`verdict`、`counts`、`coverage`、`findings`、`inputs`（路径、大小、编码、sha256）、`offline`、`privacy_note`。

## 许可证

MIT License，Copyright (c) 2026 小終。
