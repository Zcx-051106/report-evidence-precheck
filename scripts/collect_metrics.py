# -*- coding: utf-8 -*-
"""V4.1 允许的指标采集（GitHub Actions 用，可选）。

只读取公开仓库元数据与 GitHub Traffic API 的 views/clones 聚合数据；
不访问用户身份、不收集运行遥测、不伪造流量、不绕过平台限制。
未配置 TRAFFIC_TOKEN 时 traffic 记为 UNKNOWN（不失败）。
仅标准库。
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
UA = "report-evidence-precheck-metrics/0.1.0"


def iso_now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def get_json(url, token=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": UA,
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return {"ok": True, "status": resp.status, "data": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        msg = ""
        try:
            msg = json.loads(body).get("message", "")
        except Exception:
            msg = body
        return {"ok": False, "status": exc.code, "message": msg or str(exc)}
    except Exception as exc:  # network error etc.
        return {"ok": False, "status": None, "message": "UNKNOWN: %s" % exc}


def unknown(reason):
    return {"status": "UNKNOWN", "reason": reason}


def load_d0(arg_d0):
    if arg_d0:
        dt.date.fromisoformat(arg_d0)
        return arg_d0
    env = os.environ.get("D0", "").strip()
    if env:
        dt.date.fromisoformat(env)
        return env
    state = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "metrics", "state.json")
    if os.path.exists(state):
        try:
            with open(state, encoding="utf-8") as fh:
                d0 = json.load(fh).get("d0")
            if d0:
                dt.date.fromisoformat(d0)
                return d0
        except Exception:
            pass
    return None


def collect(repo, token, today):
    out = {
        "schema": "report-evidence-precheck.metrics/1",
        "collected_at": iso_now(),
        "repo": repo,
        "today": today.isoformat(),
        "d0": None,
        "days_since_d0": None,
        "github": {"status": "UNKNOWN"},
        "skills_sh": unknown("manual: 该平台安装/浏览计数需人工在页面核对并填入；本脚本不抓取、不估算"),
        "internal_installs": unknown("manual: 内部安装次数由所有者按事实登记，不由本脚本采集"),
        "real_user_feedback": unknown("manual: 真实反馈条数以实际 issue/私信记录为准"),
        "submission_status": unknown("manual: 收录申请状态按平台实际回复登记"),
        "notes": [
            "GitHub Traffic API 只提供最近 14 天窗口的 views/clones 日聚合与窗口总计 count/uniques；",
            "uniq 是平台按天去重的访客/克隆者数，不得跨天相加，也不代表独立真实用户；",
            "安装数不能等同独立用户数或真实运行次数；未知一律保留 UNKNOWN，不虚构数字。",
            "D+7 门槛：以 D0（公开发布日）+7 天检查是否被索引，不通过反复安装刷取。",
        ],
    }
    if not repo:
        out["github"] = unknown("未提供仓库（GITHUB_REPOSITORY 为空）")
        return out
    repo = repo.strip("/")
    meta = get_json("%s/repos/%s" % (API, repo), token if token else None)
    gh = {}
    if meta["ok"]:
        d = meta["data"]
        gh["metadata"] = {
            "full_name": d.get("full_name"), "private": d.get("private"), "created_at": d.get("created_at"),
            "pushed_at": d.get("pushed_at"), "stargazers_count": d.get("stargazers_count"),
            "forks_count": d.get("forks_count"), "subscribers_count(deprecated,use watchers)": d.get("subscribers_count"),
            "watchers_count": d.get("watchers_count"), "open_issues_count": d.get("open_issues_count"),
            "license": (d.get("license") or {}).get("spdx_id"),
        }
    else:
        gh["metadata"] = unknown("HTTP %s: %s" % (meta.get("status"), meta.get("message")))
    if not token:
        gh["traffic"] = unknown("TRAFFIC_TOKEN 未配置：GitHub Traffic API 需要精细粒度 PAT（Administration: Read）或 classic PAT；默认 GITHUB_TOKEN 即使 contents/write 也会 403。不绕过。")
        gh["traffic_source"] = "TRAFFIC_TOKEN (fine-grained PAT, Administration: Read)"
    else:
        traffic = {}
        for name, endpoint in (("views", "views"), ("clones", "clones")):
            r = get_json("%s/repos/%s/traffic/%s?per_page=100" % (API, repo, endpoint), token)
            if r["ok"]:
                d = r["data"]
                daily = []
                for item in d.get("views", d.get("clones", [])) or []:
                    daily.append({"timestamp": item.get("timestamp"), "count": item.get("count"), "uniques": item.get("uniques")})
                traffic[name] = {"status": "OK", "window_total_count": d.get("count"), "window_total_uniques": d.get("uniques"),
                                 "is_14_day_rolling_window": True, "daily": daily,
                                 "warning": "count/uniques 为窗口总计；daily.uniques 不得跨天相加；count 为页面访问/克隆次数，不等同真实用户数。"}
            else:
                traffic[name] = unknown("HTTP %s: %s" % (r.get("status"), r.get("message")))
        gh["traffic"] = traffic
    out["github"] = gh
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect allowed public metrics for report-evidence-precheck (read-only).")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="owner/name (default env GITHUB_REPOSITORY)")
    ap.add_argument("--token", default=os.environ.get("TRAFFIC_TOKEN", ""), help="TRAFFIC_TOKEN (never the default GITHUB_TOKEN for traffic)")
    ap.add_argument("--out", default="metrics/snapshot-latest.json")
    ap.add_argument("--d0", default=None, help="D0 publish date YYYY-MM-DD (default: env D0 or metrics/state.json)")
    ap.add_argument("--today", default=None, help="override today YYYY-MM-DD (for testing)")
    args = ap.parse_args(argv)
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    d0 = load_d0(args.d0)
    out = collect(args.repo, args.token, today)
    out["d0"] = d0 or "UNKNOWN: 尚未登记公开发布日（发布当日由所有者确认并写入 metrics/state.json 或 --d0）"
    if d0:
        days = (today - dt.date.fromisoformat(d0)).days
        out["days_since_d0"] = days
        out["d7_check_due"] = days >= 7
    else:
        out["days_since_d0"] = "UNKNOWN"
        out["d7_check_due"] = "UNKNOWN"
    parent = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(parent, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"out": args.out, "repo": out["repo"], "d0": out["d0"],
                      "github_metadata": out["github"].get("metadata", {}).get("status", "OK")
                      if isinstance(out["github"], dict) else "UNKNOWN"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
