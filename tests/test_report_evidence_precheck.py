# -*- coding: utf-8 -*-
"""report-evidence-precheck（免费开源版）本地回归测试。仅标准库。"""
import ast
import csv
import hashlib
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "report_evidence_precheck.py"

_spec = importlib.util.spec_from_file_location("report_evidence_precheck_mod", SCRIPT)
MOD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(MOD)

GOOD_SOURCE = (
    "- S1 | 示例机构公开披露页 | https://www.reuters.com/business/2026/fictional-example-story/ "
    "| 核查日期 2026-12-20 | 等级 S2 | 类型 real"
)
CLEAN_REPORT = (
    "# 公开资料摘要\n\n"
    "某机构在公开页面披露了一项业务计划 [S1]。\n\n"
    "## 来源清单\n\n" + GOOD_SOURCE + "\n"
)


def sha256_bytes(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class CliCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, name, text, encoding="utf-8"):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding=encoding, newline="\n") as fh:
            fh.write(text)
        return p

    def run_cli(self, *args, cwd=None):
        cmd = [sys.executable, "-B", str(SCRIPT)] + [str(a) for a in args]
        return subprocess.run(cmd, cwd=str(cwd or self.dir), capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def summary(self, out):
        with open(Path(out) / "summary.json", encoding="utf-8") as fh:
            return json.load(fh)

    def report_md(self, out):
        return (Path(out) / "audit-report.md").read_text(encoding="utf-8")

    def findings(self, summary):
        return summary["findings"]


class TestCleanAndInputs(CliCase):
    def test_clean_report_passes(self):
        r = self.run_cli(ROOT / "examples" / "sample-report.md", "--out", self.dir / "out", "--today", "2026-12-21")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        s = self.summary(self.dir / "out")
        self.assertEqual(s["tool"], "report-evidence-precheck")
        self.assertEqual(s["version"], MOD.VERSION)
        self.assertEqual(s["edition"], "free")
        self.assertEqual(s["verdict"], "pass")
        self.assertEqual(s["counts"], {"FAIL": 0, "WARN": 0, "INFO": 0})
        self.assertTrue(s["coverage"]["sufficient"])
        self.assertTrue(s["offline"])

    def test_clean_with_evidence_passes(self):
        out = self.dir / "out-ev"
        r = self.run_cli(ROOT / "examples" / "sample-report-with-evidence.md",
                         "--evidence", ROOT / "examples" / "sample-evidence.csv",
                         "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertEqual(s["verdict"], "pass")
        self.assertEqual(s["coverage"]["evidence_rows"], 1)
        self.assertEqual(s["coverage"]["cited_defined_ids"], 1)

    def test_strict_clean_still_zero(self):
        r = self.run_cli(ROOT / "examples" / "sample-report.md", "--out", self.dir / "out",
                         "--today", "2026-12-21", "--strict")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_gb18030_and_bom_inputs(self):
        for enc in ("gb18030", "utf-8-sig"):
            with self.subTest(enc=enc):
                rep = self.write("report-%s.md" % enc, CLEAN_REPORT, encoding=enc)
                out = self.dir / ("out-" + enc)
                r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
                self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                s = self.summary(out)
                self.assertEqual(s["report"]["encoding"], enc)
                self.assertEqual(s["verdict"], "pass")

    def test_inputs_not_modified_on_normal_run(self):
        rep = self.write("report.md", CLEAN_REPORT)
        ev = self.write("evidence.csv", "id,title,url,check_date,status\n"
                                       "E1,示例,https://www.reuters.com/business/x/,2026-12-20,real\n")
        before = (sha256_bytes(rep), sha256_bytes(ev))
        r = self.run_cli(rep, "--evidence", ev, "--out", self.dir / "out", "--today", "2026-12-21")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual((sha256_bytes(rep), sha256_bytes(ev)), before)


class TestCoverage(CliCase):
    def test_plain_table_report_insufficient(self):
        rep = self.write("table.md", "| 指标 | 数值 |\n|---|---|\n| 收入 | 100 |\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 3, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertEqual(s["verdict"], "insufficient")
        self.assertFalse(s["coverage"]["sufficient"])
        self.assertIn("覆盖不足", s["coverage"]["notice"])
        self.assertIn("不能视为审查通过", s["coverage"]["notice"])
        md = self.report_md(out)
        self.assertIn("覆盖不足", md)
        self.assertIn("不能视为通过", md)

    def test_prose_without_any_citation_insufficient(self):
        rep = self.write("plain.md", "# 说明\n\n这是一段没有任何引用的说明文字。\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 3, r.stderr + r.stdout)
        self.assertEqual(self.summary(out)["verdict"], "insufficient")

    def test_sources_without_body_citations_insufficient(self):
        rep = self.write("nocite.md", "# 说明\n\n正文没有任何编号。\n\n## 来源清单\n\n" + GOOD_SOURCE + "\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 3, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertEqual(s["verdict"], "insufficient")
        self.assertEqual(s["counts"]["FAIL"], 0)
        self.assertEqual(s["counts"]["WARN"], 1)
        self.assertTrue(any(f["rule"] == "R04" and f["severity"] == "WARN" for f in s["findings"]))

    def test_table_without_body_citation_insufficient_and_info(self):
        rep = self.write("nocite-table.md", "# 说明\n\n正文没有引用证据表编号。\n")
        ev = self.write("ev.csv", "id,title,url,check_date,status\n"
                                  "E1,示例,https://www.reuters.com/business/x/,2026-12-20,real\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--evidence", ev, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 3, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertEqual(s["verdict"], "insufficient")
        self.assertTrue(any(f["rule"] == "R09" and f["severity"] == "INFO" and "未被正文引用" in f["message"]
                            for f in s["findings"]))

    def test_fail_takes_precedence_over_insufficient(self):
        rep = self.write("bad.md", "| 指标 | 数值 |\n|---|---|\n| 收入 | 100 |\n\nTODO 见 [S9]\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertEqual(s["verdict"], "fail")
        self.assertFalse(s["coverage"]["sufficient"])
        self.assertIn("覆盖不足", self.report_md(out))

    def test_citation_without_source_is_fail(self):
        rep = self.write("onlycite.md", "# 说明\n\n正文引用了 [S1] 但没有来源清单。\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertTrue(any(f["rule"] == "R04" and f["severity"] == "FAIL" and "未定义" in f["message"]
                            for f in s["findings"]))


class TestFieldBoundaryAndCitations(CliCase):
    def test_title_and_url_words_not_treated_as_fields(self):
        rep = self.write(
            "boundary.md",
            "# 报告\n\n正文引用 [S1]。\n\n## 来源清单\n\n"
            "- S1 | 2026-12-20 的 S1 真实需求报告 | https://www.reuters.com/2026-12-20/real-story | 类型 real\n",
        )
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        r05 = [f for f in self.findings(self.summary(out)) if f["rule"] == "R05"]
        self.assertEqual(len(r05), 1)
        msg = r05[0]["message"]
        self.assertIn("核查日期", msg)
        self.assertIn("来源等级", msg)
        self.assertNotIn("URL", msg)
        self.assertNotIn("来源类型", msg)

    def test_explicit_fields_all_recognized(self):
        rep = self.write(
            "explicit.md",
            "# 报告\n\n正文引用 [S1]。\n\n## 来源清单\n\n"
            "- S1 | 只有标题 | https://www.reuters.com/business/2026/story/ | 2026-12-20 | S2 | historical\n",
        )
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(self.summary(out)["verdict"], "pass")

    def test_missing_url_field_reported(self):
        rep = self.write(
            "nourl.md",
            "# 报告\n\n正文引用 [S1]。\n\n## 来源清单\n\n"
            "- S1 | 只有标题 | 核查日期 2026-12-20 | 等级 S2 | 类型 real\n",
        )
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        msg = [f for f in self.findings(self.summary(out)) if f["rule"] == "R05"][0]["message"]
        self.assertIn("缺少字段：URL", msg)

    def test_source_url_without_protocol_fails_format(self):
        rep = self.write(
            "noscheme.md",
            "# 报告\n\n正文引用 [S1]。\n\n## 来源清单\n\n"
            "- S1 | 标题 | www.reuters.com/business/2026/story/ | 核查日期 2026-12-20 | 等级 S2 | 类型 real\n",
        )
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertTrue(any(f["rule"] == "R01" and f["severity"] == "FAIL" and "格式无效" in f["message"]
                            for f in s["findings"]))

    def test_duplicate_source_definition_fails(self):
        rep = self.write(
            "dup.md",
            "# 报告\n\n正文引用 [S1]。\n\n## 来源清单\n\n" + GOOD_SOURCE + "\n" + GOOD_SOURCE + "\n",
        )
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        self.assertTrue(any(f["rule"] == "R04" and "来源编号重复" in f["message"]
                            for f in self.findings(self.summary(out))))

    def test_future_and_invalid_dates_fail(self):
        future = self.write(
            "future.md",
            "# 报告\n\n引用 [S1]。\n\n- S1 | 标题 | https://www.reuters.com/business/2026/story/ | 核查日期 2026-12-22 | 等级 S2 | 类型 real\n",
        )
        r = self.run_cli(future, "--out", self.dir / "o1", "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s1 = self.summary(self.dir / "o1")
        self.assertTrue(any(f["rule"] == "R06" and "晚于审查日期" in f["message"] for f in s1["findings"]))
        invalid = self.write(
            "invalid.md",
            "# 报告\n\n引用 [S1]。\n\n- S1 | 标题 | https://www.reuters.com/business/2026/story/ | 核查日期 2026-02-30 | 等级 S2 | 类型 real\n",
        )
        r = self.run_cli(invalid, "--out", self.dir / "o2", "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s2 = self.summary(self.dir / "o2")
        self.assertTrue(any(f["rule"] == "R06" and "不是合法日历日期" in f["message"] for f in s2["findings"]))


class TestUrlAndEvidence(CliCase):
    def test_validate_url_unit_cases(self):
        for ok_url in ("https://www.reuters.com/business/story", "http://sub.domain.co.uk/a?b=1#c"):
            self.assertEqual(MOD.validate_url(ok_url)[0], True, ok_url)
        for bad_url in ("", "www.zbj.com/task/1.html", "ftp://reuters.com/a", "https://exa_mple.com/a",
                        "https://reuters.com:99999/a", "https://", "not a url", "javascript:alert(1)",
                        "https://-bad.com/a", "https://reuters.com:abc/a", "https://reuters.com/a b",
                        "https://user:pass@reuters.com/a"):
            self.assertEqual(MOD.validate_url(bad_url)[0], False, bad_url)

    def test_evidence_table_invalid_urls_all_fail(self):
        bad = ["www.zbj.com/task/1.html", "ftp://reuters.com/a", "https://reuters.com:99999/a",
               "https://exa_mple.com/a", "https://", "https://reuters.com/a b",
               "https://user:pass@reuters.com/a", "javascript:alert(1)", "https://-bad.com/a",
               "https://reuters.com:abc/a"]
        ev = self.dir / "bad.csv"
        with open(ev, "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "title", "url", "check_date", "status"])
            for i, u in enumerate(bad, 1):
                w.writerow(["E%d" % i, "标题%d" % i, u, "2026-12-20", "real"])
        body = "；".join("第%d条 [E%d]" % (i, i) for i in range(1, len(bad) + 1))
        rep = self.write("urls.md", "# 报告\n\n" + body + "。\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--evidence", ev, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s = self.summary(out)
        fmt = [f for f in s["findings"] if f["rule"] == "R09" and f["severity"] == "FAIL"
               and "url 格式无效" in f["message"]]
        self.assertEqual(len(fmt), len(bad))
        self.assertIn("格式有效也不代表内容真实", fmt[0]["message"])

    def test_placeholder_and_bare_www_fail(self):
        rep = self.write(
            "ph.md",
            "# 报告\n\n正文引用 [S1]，另见 www.reuters.com/business/x 。\n\n## 来源清单\n\n"
            "- S1 | 标题 | https://www.example.com/report/1 | 核查日期 2026-12-20 | 等级 S2 | 类型 real\n",
        )
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        r01 = [f for f in self.findings(self.summary(out)) if f["rule"] == "R01" and f["severity"] == "FAIL"]
        msgs = " ".join(f["message"] for f in r01)
        self.assertIn("占位", msgs)
        self.assertIn("缺少协议", msgs)

    def test_homepage_warn_and_strict(self):
        rep = self.write(
            "home.md",
            "# 报告\n\n正文引用 [S1]。\n\n- S1 | 标题 | https://www.reuters.com/ | 核查日期 2026-12-20 | 等级 S2 | 类型 real\n",
        )
        out1, out2 = self.dir / "o1", self.dir / "o2"
        r1 = self.run_cli(rep, "--out", out1, "--today", "2026-12-21")
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        self.assertEqual(self.summary(out1)["verdict"], "warn")
        r2 = self.run_cli(rep, "--out", out2, "--today", "2026-12-21", "--strict")
        self.assertEqual(r2.returncode, 1, r2.stderr + r2.stdout)
        self.assertEqual(self.summary(out2)["verdict"], "warn")

    def test_evidence_structure_problems_fail(self):
        ev = self.write("ev.csv",
                        "id,title,url,check_date,status\n"
                        "E1,,https://www.reuters.com/business/a/,2026-12-20,real\n"
                        "E1,重复,https://www.reuters.com/business/b/,2026-12-20,real\n"
                        "E2,坏状态,https://www.reuters.com/business/c/,2026-12-20,maybe\n"
                        ",空编号,https://www.reuters.com/business/d/,2026-12-20,real\n")
        rep = self.write("ev.md", "# 报告\n\n引用 [E1] 与 [E2]。\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--evidence", ev, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s = self.summary(out)
        msgs = " ".join(f["message"] for f in s["findings"])
        for token in ("缺少 title", "id 重复：E1", "status='maybe'", "缺少 id"):
            self.assertIn(token, msgs)

    def test_evidence_missing_required_columns_fails(self):
        ev = self.write("ev.csv", "id,title,url\nE1,标题,https://www.reuters.com/business/a/\n")
        rep = self.write("ev.md", "# 报告\n\n引用 [E1]。\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--evidence", ev, "--out", out, "--today", "2026-12-20")
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        s = self.summary(out)
        self.assertTrue(any("缺少必需列" in f["message"] for f in s["findings"]))


class TestFileProtectionAndSafety(CliCase):
    def test_report_is_output_refused_and_unchanged(self):
        rep = self.write("audit-report.md", CLEAN_REPORT)
        before = sha256_bytes(rep)
        r = self.run_cli("audit-report.md", "--out", ".", "--today", "2026-12-21", cwd=self.dir)
        self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
        self.assertIn("拒绝执行", r.stderr)
        self.assertEqual(sha256_bytes(rep), before)
        self.assertFalse((self.dir / "summary.json").exists())

    def test_evidence_is_output_refused_and_unchanged(self):
        rep = self.write("report.md", CLEAN_REPORT)
        ev = self.write("findings.csv", "id,title,url,check_date,status\n"
                                       "E1,示例,https://www.reuters.com/business/a/,2026-12-20,real\n")
        before = sha256_bytes(ev)
        r = self.run_cli("report.md", "--evidence", "findings.csv", "--out", ".", "--today", "2026-12-21", cwd=self.dir)
        self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
        self.assertIn("证据表", r.stderr)
        self.assertEqual(sha256_bytes(ev), before)

    def test_summary_json_input_refused(self):
        rep = self.write("summary.json", CLEAN_REPORT)
        before = sha256_bytes(rep)
        r = self.run_cli("summary.json", "--out", ".", "--today", "2026-12-21", cwd=self.dir)
        self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
        self.assertEqual(sha256_bytes(rep), before)

    def test_hardlink_conflict_refused_and_unchanged(self):
        rep = self.write("report.md", CLEAN_REPORT)
        out = self.dir / "out"
        out.mkdir()
        try:
            os.link(str(rep), str(out / "audit-report.md"))
        except (OSError, NotImplementedError) as exc:
            self.skipTest("hardlink not supported here: %s" % exc)
        before = sha256_bytes(rep)
        r = self.run_cli("report.md", "--out", "out", "--today", "2026-12-21", cwd=self.dir)
        self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
        self.assertIn("拒绝执行", r.stderr)
        self.assertEqual(sha256_bytes(rep), before)

    def test_symlink_conflict_refused_and_unchanged(self):
        rep = self.write("report.md", CLEAN_REPORT)
        out = self.dir / "out"
        out.mkdir()
        link = out / "audit-report.md"
        try:
            os.symlink(str(rep), str(link))
        except (OSError, NotImplementedError) as exc:
            self.skipTest("symlink not permitted here: %s" % exc)
        before = sha256_bytes(rep)
        r = self.run_cli("report.md", "--out", "out", "--today", "2026-12-21", cwd=self.dir)
        self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
        self.assertIn("拒绝执行", r.stderr)
        self.assertEqual(sha256_bytes(rep), before)

    def test_input_errors_exit_2(self):
        empty = self.write("empty.md", "")
        binary = self.dir / "bin.md"
        binary.write_bytes(b"\x00\x01\x02PK\x00")
        huge = self.dir / "huge.md"
        huge.write_bytes(b"a" * (MOD.MAX_BYTES + 1))
        rep = self.write("ok.md", CLEAN_REPORT)
        cases = [
            ("missing", ["nope.md", "--out", self.dir / "o1"]),
            ("empty", [empty, "--out", self.dir / "o2"]),
            ("binary", [binary, "--out", self.dir / "o3"]),
            ("huge", [huge, "--out", self.dir / "o4"]),
            ("bad-today", [rep, "--today", "2026-13-40", "--out", self.dir / "o5"]),
            ("out-is-file", [rep, "--out", rep]),
        ]
        for name, args in cases:
            with self.subTest(case=name):
                r = self.run_cli(*args)
                self.assertEqual(r.returncode, 2, r.stderr + r.stdout)
                self.assertIn("错误：", r.stderr)

    def test_csv_safe_unit_values(self):
        self.assertEqual(MOD.csv_safe("=1+1"), "'=1+1")
        self.assertEqual(MOD.csv_safe("+cmd"), "'+cmd")
        self.assertEqual(MOD.csv_safe("-2+3"), "'-2+3")
        self.assertEqual(MOD.csv_safe("@SUM"), "'@SUM")
        self.assertEqual(MOD.csv_safe("\t=1"), "'\t=1")
        self.assertEqual(MOD.csv_safe("\r=1"), "'\r=1")
        self.assertEqual(MOD.csv_safe("  =1"), "'  =1")
        self.assertEqual(MOD.csv_safe("普通文本"), "普通文本")
        self.assertEqual(MOD.csv_safe(7), 7)

    def test_cli_csv_escaped_json_raw(self):
        rep = self.write("inject.md", "# 报告\n\n正文引用 [S1]。\n\n=1+1 TODO\n\n- S1 | 标题 | https://www.reuters.com/business/x/ | 核查日期 2026-12-20 | 等级 S2 | 类型 real\n")
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        s = self.summary(out)
        hit = [f for f in s["findings"] if f["rule"] == "R11"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["excerpt"], "=1+1 TODO")
        raw = (out / "findings.csv").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        row = [x for x in rows if x["rule_id"] == "R11"][0]
        self.assertEqual(row["excerpt"], "'=1+1 TODO")
        self.assertTrue(row["message"])
        self.assertEqual(row["rule_id"], "R11")


class TestOfflinePositioningAndPackaging(CliCase):
    def test_no_network_imports_and_only_stdlib(self):
        src = SCRIPT.read_text(encoding="utf-8")
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module.split(".")[0])
        allowed = {"argparse", "csv", "datetime", "hashlib", "io", "ipaddress", "json",
                   "os", "re", "sys", "urllib"}
        self.assertTrue(imported <= allowed, imported - allowed)
        for token in ("urllib.request", "socket", "http.client", "requests", "httpx",
                      "--check-links", "urlopen", "subprocess"):
            self.assertNotIn(token, src, token)

    def test_no_paid_only_logic_in_free_source(self):
        src = SCRIPT.read_text(encoding="utf-8")
        for token in ("parse_amount", "cross_check", "QUOTE_WORDS", "STRONG_WORDS",
                      "NUM_UNIT_RE", "BODY_MONEY_RE", "R07", "R08", "R10"):
            self.assertNotIn(token, src, token)

    def test_runs_with_socket_blocked(self):
        rep = self.write("socket.md", CLEAN_REPORT)
        out = self.dir / "out"
        def blocked(*args, **kwargs):
            raise AssertionError("network access attempted")
        with mock.patch.object(socket, "socket", side_effect=blocked):
            rc = MOD.main([str(rep), "--out", str(out), "--today", "2026-12-21"])
        self.assertEqual(rc, 0)
        self.assertEqual(self.summary(out)["verdict"], "pass")

    def test_generated_report_positioning_and_privacy(self):
        rep = self.write("report.md", CLEAN_REPORT)
        out = self.dir / "out"
        r = self.run_cli(rep, "--out", out, "--today", "2026-12-21")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        md = self.report_md(out)
        for phrase in ("证据结构预检", "不判定数据是否真实", "不识别造假", "不保证报告可交付",
                       "脚本在本机离线运行，不联网", "若由宿主 AI/Agent 调用本脚本",
                       "取决于宿主自身的产品与配置，与本脚本无关"):
            self.assertIn(phrase, md, phrase)

    def test_docs_positioning_and_version(self):
        for name in ("README.md", "SKILL.md", "references/rules.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("report-evidence-precheck", text, name)
            self.assertIn("0.1.0", text, name)
            self.assertIn("不判定数据", text, name)
            self.assertIn("宿主", text, name)
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill.startswith("---\n"))
        self.assertIn("name: report-evidence-precheck", skill)

    def test_public_package_has_no_private_or_commercial_leakage(self):
        banned = ["BIZ" + "SCAN", "Skill" + "Pay", "P" + "01", "D:\\" + "MYSELF",
                  "gpt-quota-" + "ledger", "133" + "07", "C:\\" + "Users", "work" + "bench", "ai-" + "stack"]
        skip_dirs = {".git", "__pycache__"}
        scanned = 0
        for p in ROOT.rglob("*"):
            if not p.is_file() or any(part in skip_dirs for part in p.parts):
                continue
            if p.suffix.lower() in (".pyc", ".png", ".jpg", ".zip"):
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            scanned += 1
            for token in banned:
                self.assertNotIn(token, text, "%s contains %r" % (p.name, token))
        self.assertGreater(scanned, 5)

    def test_license_is_mit_with_confirmed_owner(self):
        lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)
        self.assertIn("Permission is hereby granted", lic)
        self.assertIn("Copyright (c) 2026 小終", lic)
        self.assertNotIn("待所有者确认", lic)
        self.assertNotIn("<COPYRIGHT HOLDER", lic)

    def test_workflows_read_only_no_auto_publish(self):
        test_wf = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
        metrics_wf = (ROOT / ".github" / "workflows" / "metrics.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:", test_wf)
        self.assertIn("contents: read", test_wf)
        self.assertIn("unittest discover", test_wf)
        self.assertIn("contents: read", metrics_wf)
        for wf in (test_wf, metrics_wf):
            for bad in ("write-all", "contents: write", "issues: write", "pull-requests: write",
                        "git push", "gh release", "gh pr", "issues.create", "pulls.create"):
                self.assertNotIn(bad, wf, bad)
        self.assertIn("TRAFFIC_TOKEN", metrics_wf)
        self.assertIn("schedule:", metrics_wf)


if __name__ == "__main__":
    unittest.main(verbosity=2)
