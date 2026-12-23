---
name: report-evidence-precheck
description: 本地离线证据结构预检（v0.1.0 免费版）。当需要检查 Markdown 研究报告或数据交付物的来源引用闭环、来源字段完整性、URL 格式、日期、证据表结构、占位符与引用覆盖时使用；仅做形式预检，不判定数据是否真实、不识别造假、不保证报告可交付。
---

# report-evidence-precheck

对研究报告 / 数据交付物做**证据结构预检**的本地技能。纯标准库、完全离线、不联网。

## 什么时候使用

- 用户准备提交一份带来源引用的 Markdown 报告，想在交付前检查引用与来源结构；
- 需要快速发现未定义引用、重复来源、缺少字段、未来/非法日期、证据表结构问题；
- 需要判断报告是否**根本没有可识别的来源体系**（覆盖不足）。

不要把它当作事实核查、来源可信度评估、反造假检测或合规认证。

## 必须遵守的边界

1. 只调用本地脚本；不联网访问任何 URL，不安装依赖。
2. 输出定位为**证据结构预检**：不声称数据真实、不声称识别造假、不声称报告一定可交付。
3. 结论以脚本的 `verdict` 为准：`insufficient`（覆盖不足）不能表述为「审查通过」。
4. URL「格式有效」不等于「内容真实」。
5. 若把脚本输出交给云端模型处理，应向用户说明宿主 AI 的数据处理边界与本脚本无关。
6. 不覆盖输入文件：若输出路径与输入冲突，脚本会拒绝执行（退出码 2），不要绕过。

## 运行

```bash
python scripts/report_evidence_precheck.py <report.md> \
  [--evidence <evidence.csv>] [--out <dir>] [--today YYYY-MM-DD] \
  [--strict] [--compact]
```

- 报告：Markdown `.md`/`.txt`，UTF-8 或 GB18030，≤5 MiB。
- 证据表（可选）：CSV，必需列 `id,title,url,check_date,status`。
- 来源清单：二级标题 `## 来源清单` 下逐行 `- S1 | 标题 | URL | 核查日期 YYYY-MM-DD | 等级 S1-S4 | 类型 real/…`。

## 阅读输出

输出目录（默认当前目录）包含：

- `audit-report.md`：人类可读报告（含定位声明与隐私说明）；
- `findings.csv`：发现清单（`rule_id,severity,location,excerpt,message`，UTF-8 BOM，已做公式注入防护）；
- `summary.json`：机器可读结果，字段 `verdict`（pass/warn/fail/insufficient）、`counts`、`coverage`、`findings`、`inputs`。

退出码：0 通过；1 FAIL（或 `--strict` 下存在 WARN）；2 输入/参数/输出冲突错误；3 覆盖不足。

向用户汇报时请给出：verdict、各严重级别计数、覆盖是否充分、关键发现（规则编号 + 位置 + 说明），并提醒这只是结构预检。

## 规则

R01 URL 格式/占位/裸链接、R02 重复 URL（INFO）、R03 首页（WARN）、R04 引用闭环、R05 来源字段完整性、R06 日期合法性/未来日期、R09 证据表基础结构、R11 占位符（WARN）。详见 `references/rules.md`。

## 测试

```bash
python -B -m unittest discover -s tests -v
```
