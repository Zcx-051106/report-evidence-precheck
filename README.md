# report-evidence-precheck

**版本 / Version: 0.1.0（免费开源版 / Free open-source edition）**

一个纯标准库、完全离线的 **证据结构预检** 工具：在研究报告或数据交付物提交之前，检查来源引用、字段完整性与证据表的基本结构，把「容易漏掉的形式问题」变成可复核的清单。

> 中文文档在前，English documentation follows below.

---

## 中文说明

### 这个工具是什么

`report-evidence-precheck` 对 Markdown 报告和可选的证据表做**结构层面**的预检，回答：

- 正文引用的 `[S编号]` / `[E编号]` 是否有定义的来源？
- 来源清单的字段（标题、URL、核查日期、来源等级、来源类型）是否齐全、边界清晰？
- URL 的格式是否有效？是否只是占位链接、裸域名或首页？
- 核查日期是否是合法日历日期、是否晚于审查日期？
- 证据表是否具备必需列、编号是否唯一、状态值是否合规？
- 报告是否包含占位符（如 TODO、待补充、XXX）？
- 报告是否根本没有可识别的来源体系（覆盖不足）？

### 这个工具不是什么（重要边界）

它是**证据结构预检**，不是事实核查，也不是合规认证：

- **不判定数据是否真实**，不访问链接内容，不判断来源说了什么；
- **不识别造假**，也不判断来源是否可靠；
- **不保证报告可交付**，不替代人工审阅与专业判断；
- **URL 格式有效 ≠ 内容真实**。本脚本只做形式校验；
- 输出中「覆盖不足」表示报告缺少可识别的来源/引用体系，**不能视为审查通过**。

### 隐私与运行边界

- 脚本**在本机离线运行，不联网**：不访问任何 URL，不发起网络请求，不使用任何第三方依赖。
- **脚本自身不会把报告内容发送到任何云端**。
- **若由宿主 AI/Agent 调用本脚本**（例如由某个 AI 助手读取输出并继续处理），报告内容是否会被上传、存储或用于训练，**取决于宿主自身的产品与配置，与本脚本无关**。
- 只处理用户本地指定的输入文件；遇到输出路径与任一输入文件冲突（含相对路径、硬链接、符号链接、文件身份相同）时，**在写入前拒绝执行**，不覆盖原始输入。
- 导出的 CSV 对不可信文本做了公式注入防护（`csv_safe`）；`summary.json` 保留原始文本以便程序处理；`findings.csv` 首列为规则编号 `rule_id`，不是公式，可被电子表格安全读取。

### 安装与使用

要求：Python 3.9+（仅标准库，无需 pip 安装）。

```bash
# 最简用法
python scripts/report_evidence_precheck.py report.md

# 指定证据表与输出目录
python scripts/report_evidence_precheck.py report.md \
    --evidence evidence.csv --out out --today 2026-12-21

# 严格模式：WARN 也视为不通过
python scripts/report_evidence_precheck.py report.md --strict

# 中文帮助
python scripts/report_evidence_precheck.py --help
```

### 作为 Agent Skill 使用

将本目录放入 Agent 的技能目录（不同宿主支持的目录与加载方式不同，请以宿主文档为准）。`SKILL.md` 描述了使用时机、命令与输出读取方式。示例：

- Claude Code：个人技能目录 `~/.claude/skills/report-evidence-precheck/`
- Codex：`~/.codex/skills/report-evidence-precheck/`
- Cursor / 其他支持 SKILL.md 的 Agent：按其技能目录约定放置

### 输入格式

**报告（Markdown，必需）**：`.md` / `.txt`，UTF-8 或 GB18030 编码，单个文件最大 5 MiB。

来源清单写在二级标题 `## 来源清单`（或 `## 来源`）下，每条一行：

```
- S1 | 来源标题 | https://www.example.org/report/2026 | 核查日期 2026-12-20 | 等级 S2 | 类型 real
```

字段允许带标签（`核查日期`、`等级`/`来源等级`、`类型`/`来源类型`）或使用纯值（`2026-12-20 | S2 | real`）。解析按**明确字段边界**进行：标题或 URL 中偶然出现的日期、等级、类型词不会被当成字段已填写。

在生成草稿或审阅报告时，可选地另附一份 CSV 证据表（列：`id,title,url,check_date,status`）。

### 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 预检通过（无 FAIL；非严格模式下 WARN 不阻止通过） |
| 1 | 存在 FAIL 级别发现，或严格模式下存在 WARN（verdict=warn） |
| 2 | 输入/参数/输出冲突错误（未写任何输出） |
| 3 | 覆盖不足（insufficient）：缺少可识别的来源或引用体系，不能视为审查通过 |

### 输出文件

写出到 `--out` 目录（默认当前目录）：`audit-report.md`（人类可读）、`findings.csv`（发现清单，UTF-8 BOM）、`summary.json`（机器可读，含 verdict/counts/coverage/findings/inputs）。

### 规则概览

详见 [references/rules.md](references/rules.md)。免费版规则：R01 URL 格式与占位、R02 重复 URL、R03 首页、R04 引用闭环、R05 来源字段边界完整性、R06 日期、R09 证据表基础结构、R11 占位符。

### 测试

```bash
python -B -m unittest discover -s tests -v
```

仅使用标准库与合成示例数据，不访问网络。

### 许可证

MIT License，Copyright (c) 2026 小終。见 [LICENSE](LICENSE)。

### English

`report-evidence-precheck` (v0.1.0, free open-source edition) is a **stdlib-only, fully offline evidence-structure pre-check** for Markdown research reports and optional CSV evidence tables. It checks citation closure, source field completeness with clear field boundaries, URL format/placeholders, date validity, evidence-table structure, placeholder markers, and coverage sufficiency.

**Positioning and limits:** this is a structure pre-check only. It does **not** determine whether data is true, verify web content, detect fabrication, or guarantee a deliverable report. A valid URL format does not mean the content is real. "insufficient" means no recognizable source/citation system was found and the report cannot be treated as passing review.

**Privacy:** the script runs locally and offline; it never fetches URLs and sends nothing to any cloud. If a host AI/Agent invokes the script and processes its output, whether content is uploaded or stored depends on that host's own product and configuration, not on this script.

Usage: `python scripts/report_evidence_precheck.py report.md [--evidence evidence.csv] [--out DIR] [--today YYYY-MM-DD] [--strict] [--compact]`. Exit codes: 0 pass/no FAIL, 1 fail (or WARN under `--strict`), 2 input/output-conflict error (nothing written), 3 coverage insufficient. Tests: `python -B -m unittest discover -s tests -v`. MIT License, Copyright (c) 2026 小終.
