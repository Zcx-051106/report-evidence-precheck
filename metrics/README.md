# 指标口径（V4.1）

本目录只保存**允许采集的公开指标快照**与发布日登记，不含任何用户级遥测。version 0.1.0。

## D0 与门槛

- **D0 = 仓库公开发布日**（所有者确认并写入 `metrics/state.json` 的 `d0`，或采集时用 `--d0` / 环境变量 `D0` 指定）。未公开发布前保持 `null`，相关计算一律 `UNKNOWN`。
- **D+7**：检查是否被检索/索引；若未索引，记录障碍，不反复安装或刷取。
- **D+14**：若无外部安装且访客数 < 20，则停止主动投入。
- **D+28**：外部安装达 5 次，或出现明确真实需求 → 提交下一阶段建议；否则停止。
- 本阶段不以付费订单为验收目标（本免费版不新增任何付费 SKU）。

## 指标定义与口径

| 指标 | 来源 | 口径与限制 |
|---|---|---|
| 公开仓库元数据 | GitHub REST `/repos/{owner}/{repo}`（公开） | stars、forks、watchers、open_issues、创建/推送时间。star 不等于使用。 |
| GitHub 流量 views / clones | GitHub Traffic API `/repos/{owner}/{repo}/traffic/views`、`/clones`（需额外凭证） | 仅提供最近 14 天滚动窗口的日聚合与窗口总计 count/uniques；`daily.uniques` 是平台按天去重，**不得跨天相加**；窗口 uniques 不代表独立真实用户；count 只是访问/克隆次数。 |
| skills.sh 安装/浏览计数 | 平台页面人工核对 | 手工填报；不抓取、不估算。 |
| 内部安装次数 | 所有者登记 | 手工；与外部安装分开记，不冒充外部安装。 |
| 真实反馈 | issue/私信等实际记录 | 手工计数；草稿或测试不计入。 |
| 收录申请状态 | 收录平台实际回复 | 只提交一次；状态按实际回复登记。 |
| 未知项 | —— | 一律写 `UNKNOWN` 并附原因，不得填充猜测数字。 |

**不得把安装数当作独立用户数或真实运行次数；不得伪造或绕过平台限制获取数据。**

## GitHub Actions 权限说明

- `.github/workflows/test.yml` 与 `metrics.yml` 顶层均只有 `permissions: contents: read`，不授予写权限。
- GitHub 官方 REST 文档：Traffic 端点需要对该仓库的 push 权限（classic PAT 的 `repo` 范围，细粒度 PAT 的 Administration: Read）。默认 `GITHUB_TOKEN` 属 GitHub App 安装令牌，实测对 `/traffic/views` 返回 403 `Resource not accessible by integration`，**不能**通过给 workflow 增加 `contents: write` 来解决。
- 因此 `metrics.yml` 只在仓库 secret 配置了 `TRAFFIC_TOKEN`（细粒度 PAT，仅对目标仓库授予 Administration: Read——是否创建该凭证**由所有者决定**，本仓库不提供任何凭证）时调用流量接口；未配置时 `traffic` 字段为 `UNKNOWN`，工作流不失败、不重试绕过。
- 采集为只读：不自动发版、不自动回复 issue/PR、不自动修改商品、不写入仓库、不收集个人信息；快照仅作为 Actions artifact 与 job summary 输出，由人审阅后决定是否登记到版本库。

## 手工填报模板

复制 `snapshot-latest.json` 里 `skills_sh` / `internal_installs` / `real_user_feedback` / `submission_status` 字段，在周度人工核对（预算 ≤10 分钟/周）时改为实际值或继续 `UNKNOWN`。
