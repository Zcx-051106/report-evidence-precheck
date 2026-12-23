#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""report_evidence_precheck.py — 报告证据结构预检（免费开源版）v0.1.0

定位：只对报告与证据表的“书写结构”做确定性预检，包括来源条目字段、
引用编号闭环、日期与链接格式、证据表基础结构、占位符残留。
不判定数据是否真实、不识别造假、不验证链接内容、不保证报告可交付。

安全边界：完全离线，不发起任何网络请求；只读输入文件，只写 --out 目录；
输出文件与任一输入文件指向同一文件时在写入前拒绝执行；导出 CSV 做公式注入防护。
依赖：Python 3.8+ 标准库。
"""
import argparse
import csv
import datetime as _dt
import hashlib
import io
import ipaddress
import json
import os
import re
import sys
from urllib.parse import urlparse

VERSION = "0.1.0"
TOOL_NAME = "report-evidence-precheck"
MAX_BYTES = 5 * 1024 * 1024
SEV_ORDER = {"FAIL": 0, "WARN": 1, "INFO": 2}
OUTPUT_NAMES = ("audit-report.md", "findings.csv", "summary.json")

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_INPUT = 2
EXIT_INSUFFICIENT = 3

# 免费版规则集：只做结构规则；高级商业文本检查不在本包内。
RULES = {
    "R01": "链接缺失、占位或格式无效（格式有效也不代表内容真实）",
    "R02": "同一链接在正文重复出现（INFO）",
    "R03": "链接指向网站首页/根域名，难以支撑具体数据",
    "R04": "引用编号与来源清单/证据表不闭环",
    "R05": "来源条目缺少必需字段（URL/核查日期/等级/类型）",
    "R06": "日期格式错误或晚于审查日期",
    "R09": "证据表缺少必需列、id/status/url 等基础字段不自洽",
    "R11": "占位符/待办残留",
}
POSITIONING = "证据结构预检：不判定数据真实、不识别造假、不保证可交付"
PRIVACY_NOTE = (
    "隐私说明：本脚本完全在本机离线运行，不向任何服务器发送被审内容。"
    "若由宿主 AI/Agent 调用本脚本，该宿主是否把报告内容传输给其云端模型，"
    "取决于宿主自身的产品与配置，与本脚本无关。"
)

URL_RE = re.compile(r"https?://[^\s\)\]\>\u3000，。；、\"'`]+")
URL_TRAIL = ".,;:!?)]}>'\"。，；、）】》"
URL_PART_RE = re.compile(r"^(?:(?:url|链接|网址)\s*[:：]?\s*)?(\S+)$", re.I)
URLISH_RE = re.compile(r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:[/:?#].*)?$")
WWW_LINK_RE = re.compile(
    r"(?<![A-Za-z0-9:/])www\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+[^\s，。；、）\)\]》]*", re.I
)
PLACEHOLDER_HOSTS = {
    "example.com", "www.example.com", "example.org", "example.net",
    "localhost", "127.0.0.1", "0.0.0.0", "yourdomain.com", "xxx.com", "test.com",
}
PLACEHOLDER_KEYS = ("待补充", "your-", "your_", "xxx", "placeholder", "todo")
MARKER_RE = re.compile(r"\[([A-Za-z]{1,2}\d{1,4})\]")
SOURCE_ENTRY_RE = re.compile(
    r"^\s*(?:[-*+]\s+|\|\s*)(S\d{1,3})\s*(?:\||：|:)\s*(.+?)\s*\|?\s*$"
)
FIELD_SPLIT_RE = re.compile(r"[|｜]")
DATE_LABELED_RE = re.compile(r"^(?:核查日期|核查日|日期)\s*[:：]?\s*(\d{4}-\d{2}-\d{2})$")
DATE_EXACT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})$")
GRADE_LABELED_RE = re.compile(r"^(?:来源等级|等级|级别)\s*[:：]?\s*(S[1-4])$")
GRADE_EXACT_RE = re.compile(r"^(S[1-4])$")
TYPE_LABELED_RE = re.compile(r"^(?:来源类型|类型)\s*[:：]?\s*(.+)$")
TYPE_MAP = {
    "real": "real", "真实需求": "real", "真实公开需求": "real",
    "historical": "historical", "历史案例": "historical", "历史完成案例": "historical",
    "vendor_quote": "vendor_quote", "服务商报价": "vendor_quote",
    "unknown": "unknown", "未知": "unknown",
}
ALLOWED_STATUS = {"real", "historical", "vendor_quote", "unknown"}
REQUIRED_COLS = ("id", "title", "url", "check_date", "status")
PLACEHOLDER_WORDS = re.compile(r"TODO|TBD|FIXME|待补充|待完善|待定|XXX|lorem ipsum", re.I)
HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


class InputError(Exception):
    """输入不可处理（退出码 2）。"""


def make_finding(rule, severity, line, excerpt_text, message, suggestion):
    return {
        "rule": rule, "severity": severity, "line": line,
        "excerpt": excerpt_text, "message": message, "suggestion": suggestion,
    }


# --------------------------------------------------------------------------
# 读取 / 路径冲突 / 安全
# --------------------------------------------------------------------------

def read_text(path, what="文件"):
    if not os.path.isfile(path):
        raise InputError("找不到%s：%s" % (what, path))
    with open(path, "rb") as fh:
        data = fh.read()
    if not data.strip():
        raise InputError("%s为空：%s" % (what, path))
    if len(data) > MAX_BYTES:
        raise InputError("%s超过 %d 字节上限：%s" % (what, MAX_BYTES, path))
    if b"\x00" in data[:4096]:
        raise InputError("%s看起来是二进制内容，不是文本：%s" % (what, path))
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("gb18030"), "gb18030"
    except UnicodeDecodeError:
        raise InputError("%s编码无法识别（仅支持 UTF-8 / GB18030）：%s" % (what, path))


def _same_file(a, b):
    """判断两个路径是否指向同一文件：规范化绝对路径、realpath（跟随符号链接）、文件身份（设备号+inode / samefile）。"""
    try:
        ra = os.path.normcase(os.path.realpath(a))
        rb = os.path.normcase(os.path.realpath(b))
        if ra == rb:
            return True
    except OSError:
        pass
    try:
        if os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b):
            return True
    except OSError:
        pass
    try:
        sa, sb = os.stat(a), os.stat(b)
        if (sa.st_dev, sa.st_ino) == (sb.st_dev, sb.st_ino):
            return True
    except OSError:
        pass
    return False


def check_conflict(report, evidence, out_dir):
    """任何输出文件与任一输入文件指向同一文件时，在写入前拒绝执行。"""
    inputs = [p for p in (report, evidence) if p]
    for name in OUTPUT_NAMES:
        out_path = os.path.join(out_dir, name)
        for inp in inputs:
            if _same_file(out_path, inp):
                kind = "报告" if inp == report else "证据表"
                return (
                    "输出文件 %s 与输入%s（%s）指向同一文件，拒绝执行以免覆盖原始输入；"
                    "请更换 --out 目录或重命名输入文件" % (out_path, kind, inp)
                )
    return None


def csv_safe(value):
    """CSV 公式注入防护：不可信文本以 = + - @ 或制表符/回车开头（含前置空白后）时前置单引号。"""
    if not isinstance(value, str):
        return value
    stripped = value.lstrip(" \t\r\n")
    if value[:1] in ("=", "+", "-", "@", "\t", "\r") or stripped[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


# --------------------------------------------------------------------------
# URL 格式校验（只查格式，不访问网络、不判断内容真实）
# --------------------------------------------------------------------------

def validate_url(url):
    """校验 URL 基本格式，返回 (ok, reason)。格式有效 ≠ 内容真实或可达。"""
    if not isinstance(url, str) or not url:
        return False, "为空"
    if any(ch.isspace() for ch in url):
        return False, "包含空白字符"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        return False, "包含控制字符"
    if not re.match(r"^https?://", url, re.I):
        return False, "协议必须是 http 或 https"
    try:
        p = urlparse(url)
    except ValueError:
        return False, "无法解析"
    if p.scheme.lower() not in ("http", "https"):
        return False, "协议必须是 http 或 https"
    if not p.netloc or not p.hostname:
        return False, "缺少主机名"
    if "@" in p.netloc:
        return False, "不允许包含用户信息（userinfo@）"
    try:
        port = p.port
    except ValueError:
        return False, "端口无效"
    if port is not None and not (1 <= port <= 65535):
        return False, "端口无效"
    host = p.hostname
    try:
        ipaddress.ip_address(host)
        return True, ""
    except ValueError:
        pass
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except Exception:
        return False, "主机名不是合法域名"
    if len(ascii_host) > 253:
        return False, "主机名过长"
    labels = ascii_host.split(".")
    if len(labels) < 2:
        return False, "主机名缺少顶级域"
    for lab in labels:
        if not HOST_LABEL_RE.match(lab):
            return False, "主机名标签不合法"
    if labels[-1].isdigit() or len(labels[-1]) < 2:
        return False, "顶级域不合法"
    return True, ""


def looks_like_url_field(text):
    """无标签字段是否“像 URL 字段”：像则交给 validate_url 判定格式，不像则不算 URL 字段（按缺字段处理）。"""
    if not text or any(ch.isspace() for ch in text):
        return False
    if "://" in text or text.lower().startswith("www."):
        return True
    return bool(URLISH_RE.match(text))


def clean_url(url):
    return url.rstrip(URL_TRAIL)


def host_of(url):
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def is_placeholder_url(url):
    low = url.lower()
    return host_of(url) in PLACEHOLDER_HOSTS or any(k in low for k in PLACEHOLDER_KEYS)


def is_homepage(url):
    try:
        p = urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and p.path in ("", "/") and not p.query and not p.fragment


def url_key(url):
    try:
        p = urlparse(url)
    except ValueError:
        return url
    return "%s://%s%s%s" % (
        p.scheme.lower(), (p.hostname or "").lower(),
        p.path.rstrip("/") or "/", ("?" + p.query) if p.query else "",
    )


# --------------------------------------------------------------------------
# 文本辅助
# --------------------------------------------------------------------------

def excerpt(text, n=70):
    t = text.strip()
    t = re.sub(r"^(?:[>\|]\s*)+", "", t)
    t = re.sub(r"^[-*+]\s+", "", t)
    t = t.replace("|", "｜")
    return t if len(t) <= n else t[: n - 1] + "…"


def iter_lines(lines):
    """yield (lineno, text, in_code)；反引号代码块内的行不参与文本规则。"""
    in_code = False
    for i, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            yield i, line, True
            continue
        yield i, line, in_code


def parse_date(s):
    m = re.search(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", s or "")
    if not m:
        return None
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return "INVALID"


# --------------------------------------------------------------------------
# 来源条目按字段边界解析
# --------------------------------------------------------------------------

def parse_source_fields(body):
    """按 | 分隔的显式字段解析，避免标题或 URL 中偶然出现的日期/等级/类型词被误认为字段。

    支持格式：
      - S1 | 标题 | URL | 核查日期 2026-12-20 | 等级 S1 | 类型 real
      | S1 | 标题 | URL | 2026-12-20 | S1 | real |
      每个字段可带标签（URL:/链接:/核查日期/等级/类型），或无标签但整个字段恰好是对应取值。
    第 1 个字段视为标题，不参与无标签取值匹配（带标签的字段除外）。
    """
    out = {"url": "", "date_raw": "", "date": None, "grade": "", "type": ""}
    parts = [p.strip() for p in FIELD_SPLIT_RE.split(body)]
    for idx, part in enumerate(parts):
        if not part:
            continue
        m = URL_PART_RE.match(part)
        if m and not out["url"]:
            cand = m.group(1)
            labelled = part.strip() != cand
            if labelled or (idx > 0 and looks_like_url_field(cand)):
                out["url"] = cand
                continue
        for rx in (DATE_LABELED_RE, GRADE_LABELED_RE, TYPE_LABELED_RE):
            m = rx.match(part)
            if not m:
                continue
            if rx is DATE_LABELED_RE and not out["date_raw"]:
                out["date_raw"] = m.group(1)
                out["date"] = parse_date(m.group(1))
            elif rx is GRADE_LABELED_RE and not out["grade"]:
                out["grade"] = m.group(1).upper()
            elif rx is TYPE_LABELED_RE and not out["type"]:
                tok = m.group(1).strip()
                canon = TYPE_MAP.get(tok.lower(), TYPE_MAP.get(tok))
                if canon:
                    out["type"] = canon
            break
        else:
            # 无标签：仅当不是第 1 个字段（标题）且整字段恰为取值时才认定
            if idx == 0:
                continue
            m = DATE_EXACT_RE.match(part)
            if m and not out["date_raw"]:
                out["date_raw"] = m.group(1)
                out["date"] = parse_date(m.group(1))
                continue
            m = GRADE_EXACT_RE.match(part)
            if m and not out["grade"]:
                out["grade"] = m.group(1).upper()
                continue
            canon = TYPE_MAP.get(part.lower(), TYPE_MAP.get(part))
            if canon and not out["type"]:
                out["type"] = canon
    return out


# --------------------------------------------------------------------------
# 报告审查
# --------------------------------------------------------------------------

def audit_report(text, today, findings):
    lines = text.splitlines()

    sources = {}
    source_lines = set()
    for no, line, in_code in iter_lines(lines):
        if in_code:
            continue
        m = SOURCE_ENTRY_RE.match(line)
        if not m:
            continue
        sid = m.group(1).upper()
        if sid in sources:
            findings.append(make_finding("R04", "FAIL", no, excerpt(line),
                                         "来源编号重复：%s" % sid, "每个来源编号只定义一次"))
        else:
            sources[sid] = {"line": no, "text": line, "body": m.group(2)}
            source_lines.add(no)

    for sid, info in sorted(sources.items(), key=lambda kv: kv[1]["line"]):
        no, raw = info["line"], info["text"]
        f = parse_source_fields(info["body"])
        info["fields"] = f
        missing = []
        if not f["url"]:
            missing.append("URL")
        if not f["date_raw"]:
            missing.append("核查日期(YYYY-MM-DD)")
        if not f["grade"]:
            missing.append("来源等级(S1-S4)")
        if not f["type"]:
            missing.append("来源类型(real/historical/vendor_quote/unknown)")
        if missing:
            findings.append(make_finding("R05", "FAIL", no, excerpt(raw),
                                         "%s 缺少字段：%s" % (sid, "、".join(missing)),
                                         "来源条目按 | 分隔逐字段补全：标题 | URL | 核查日期 YYYY-MM-DD | 等级 S1-S4 | 类型"))
        if f["date_raw"]:
            dt = f["date"]
            if dt == "INVALID":
                findings.append(make_finding("R06", "FAIL", no, excerpt(raw),
                                             "%s 的核查日期不是合法日历日期" % sid,
                                             "改为 YYYY-MM-DD 的真实日期"))
            elif dt is not None and dt > today:
                findings.append(make_finding("R06", "FAIL", no, excerpt(raw),
                                             "%s 核查日期 %s 晚于审查日期 %s" % (
                                                 sid, dt.isoformat(), today.isoformat()),
                                             "核查日期不能晚于今天"))
        if f["url"]:
            url = clean_url(f["url"])
            ok, reason = validate_url(url)
            if is_placeholder_url(url):
                findings.append(make_finding("R01", "FAIL", no, excerpt(raw),
                                             "%s 链接为占位/示例地址：%s" % (sid, host_of(url)),
                                             "替换为真实可追溯的原始来源链接（格式有效也不代表内容真实）"))
            elif not ok:
                findings.append(make_finding("R01", "FAIL", no, excerpt(raw),
                                             "%s 的 URL 格式无效（%s）；格式校验不判断内容真实" % (sid, reason),
                                             "改为完整的 http(s):// 合法主机名地址"))
            elif is_homepage(url):
                findings.append(make_finding("R03", "WARN", no, excerpt(raw),
                                             "%s 链接指向首页，通常无法直接支撑具体数据" % sid,
                                             "改为能对应正文数据的深层链接或存档链接"))

    cited = {}
    body_urls = {}
    for no, line, in_code in iter_lines(lines):
        if in_code or no in source_lines:
            continue
        for mm in MARKER_RE.finditer(line):
            cid = mm.group(1).upper()
            cited.setdefault(cid, (no, line))
        for um in URL_RE.finditer(line):
            u = clean_url(um.group(0))
            body_urls.setdefault(u, []).append(no)
    return lines, sources, cited, source_lines, body_urls


def _code_placeholder_links(lines):
    for no, line, in_code in iter_lines(lines):
        if not in_code and re.search(r"\]\(\s*\)", line):
            yield no, line


def audit_body(lines, sources, cited, source_lines, body_urls, today, findings, extra_defined=()):
    for no, line, in_code in iter_lines(lines):
        if in_code or no in source_lines:
            continue
        for wm in WWW_LINK_RE.finditer(line):
            findings.append(make_finding("R01", "FAIL", no, excerpt(wm.group(0)),
                                         "正文链接缺少协议（需 http:// 或 https://），格式无效",
                                         "改为完整的 http(s):// 合法主机名地址"))
    by_key = {}
    for u, nos in body_urls.items():
        if is_placeholder_url(u):
            findings.append(make_finding("R01", "FAIL", nos[0], excerpt(u),
                                         "正文含占位/示例链接：%s" % host_of(u), "替换为真实来源链接"))
        else:
            ok, reason = validate_url(u)
            if not ok:
                findings.append(make_finding("R01", "FAIL", nos[0], excerpt(u),
                                             "正文链接格式无效（%s）" % reason, "改为完整的 http(s):// 合法主机名地址"))
            elif is_homepage(u):
                findings.append(make_finding("R03", "WARN", nos[0], excerpt(u),
                                             "正文链接指向首页：%s" % host_of(u), "改为可支撑该陈述的深层链接"))
        by_key.setdefault(url_key(u), []).append((u, nos))
    for k, items in by_key.items():
        total = sum(len(nos) for _, nos in items)
        if total > 1:
            lines_txt = ",".join(str(n) for _, nos in items for n in nos[:5])
            findings.append(make_finding("R02", "INFO", items[0][1][0], excerpt(items[0][0]),
                                         "同一链接出现 %d 次（行 %s）" % (total, lines_txt),
                                         "可考虑合并为同一来源编号"))
    for no, line in _code_placeholder_links(lines):
        findings.append(make_finding("R01", "FAIL", no, excerpt(line), "存在空链接 []()", "补全链接或删除"))

    for cid, (no, line) in sorted(cited.items(), key=lambda kv: kv[1][0]):
        if cid not in sources and cid not in extra_defined:
            findings.append(make_finding("R04", "FAIL", no, excerpt(line),
                                         "正文引用 [%s] 在来源清单中未定义" % cid,
                                         "在来源清单补充 [%s]，或修正引用编号" % cid))
    for sid, info in sources.items():
        if sid not in cited:
            findings.append(make_finding("R04", "WARN", info["line"], excerpt(info["text"]),
                                         "来源 %s 已定义但正文从未引用" % sid, "在正文对应处引用或删除该条"))

    for no, line, in_code in iter_lines(lines):
        if in_code or no in source_lines:
            continue
        if not line.strip():
            continue
        if PLACEHOLDER_WORDS.search(line):
            findings.append(make_finding("R11", "WARN", no, excerpt(line),
                                         "存在占位符/待办字样", "交付前替换为最终内容"))
    return findings


# --------------------------------------------------------------------------
# 证据表（基础结构规则）
# --------------------------------------------------------------------------

def audit_evidence(path, today, findings):
    text, enc = read_text(path, "证据表")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise InputError("证据表没有表头：%s" % path)
    cols = [c.strip() for c in reader.fieldnames]
    missing_cols = [c for c in REQUIRED_COLS if c not in cols]
    rows = []
    ids = {}
    if missing_cols:
        findings.append(make_finding("R09", "FAIL", 1, excerpt(",".join(cols)),
                                     "证据表缺少必需列：%s" % "、".join(missing_cols),
                                     "表头至少包含：%s" % ",".join(REQUIRED_COLS)))
    for i, row in enumerate(reader, start=2):
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items() if k is not None}
        rows.append(row)
        rid = row.get("id", "")
        if not rid:
            findings.append(make_finding("R09", "FAIL", i, excerpt(str(row)),
                                         "证据表第 %d 行缺少 id" % i, "补全唯一编号"))
            continue
        if rid in ids:
            findings.append(make_finding("R09", "FAIL", i, excerpt(str(row)),
                                         "证据表 id 重复：%s" % rid, "每个 id 只出现一次"))
        else:
            ids[rid] = i
        st = row.get("status", "").lower()
        if st not in ALLOWED_STATUS:
            findings.append(make_finding("R09", "FAIL", i, excerpt(str(row)),
                                         "%s 的 status=%r 不在允许值 real/historical/vendor_quote/unknown 内" % (
                                             rid, row.get("status", "")),
                                         "使用规定的状态词，不要自造"))
        url = row.get("url", "")
        if not url:
            findings.append(make_finding("R09", "FAIL", i, excerpt(str(row)),
                                         "%s 缺少 url" % rid, "填写原始来源链接"))
        elif is_placeholder_url(url):
            findings.append(make_finding("R09", "FAIL", i, excerpt(str(row)),
                                         "%s 的 url 为占位/示例地址：%s" % (rid, host_of(url)),
                                         "填写原始来源链接"))
        else:
            ok, reason = validate_url(url)
            if not ok:
                findings.append(make_finding("R09", "FAIL", i, excerpt(str(row)),
                                             "%s 的 url 格式无效（%s）；格式有效也不代表内容真实" % (rid, reason),
                                             "改为完整的 http(s):// 合法主机名地址"))
            elif is_homepage(url):
                findings.append(make_finding("R03", "WARN", i, excerpt(url),
                                             "%s 的 url 指向首页" % rid, "改为深层链接"))
        dt = parse_date(row.get("check_date", "")) if row.get("check_date", "") else None
        if dt is None:
            findings.append(make_finding("R06", "FAIL", i, excerpt(str(row)),
                                         "%s 的 check_date 缺失或不是 YYYY-MM-DD" % rid, "填写核查日期"))
        elif dt == "INVALID":
            findings.append(make_finding("R06", "FAIL", i, excerpt(str(row)),
                                         "%s 的 check_date 不是合法日期" % rid, "修正日期"))
        elif dt > today:
            findings.append(make_finding("R06", "FAIL", i, excerpt(str(row)),
                                         "%s 的 check_date 晚于审查日期" % rid, "核查日期不能晚于今天"))
        if not row.get("title", ""):
            findings.append(make_finding("R09", "WARN", i, excerpt(str(row)),
                                         "%s 缺少 title" % rid, "补充标题"))
    return rows, ids, cols, enc


# --------------------------------------------------------------------------
# 汇总 / 输出
# --------------------------------------------------------------------------

def build_summary(findings):
    counts = {"FAIL": 0, "WARN": 0, "INFO": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    ordered = sorted(findings, key=lambda f: (SEV_ORDER.get(f["severity"], 9), f["rule"], f["line"]))
    rule_counts = {}
    for f in ordered:
        rule_counts[f["rule"]] = rule_counts.get(f["rule"], 0) + 1
    return counts, ordered, rule_counts


def build_coverage(sources, cited, table_ids):
    defined = set(sources.keys()) | set(table_ids)
    cited_defined = set(c for c in cited.keys() if c in defined)
    sufficient = bool(defined) and bool(cited_defined)
    cov = {
        "recognized_source_entries": len(sources), "evidence_rows": len(table_ids),
        "citations_in_report": len(cited), "cited_defined_ids": len(cited_defined),
        "sufficient": sufficient, "notice": "",
    }
    if not sufficient:
        if not defined and not cited:
            cov["notice"] = (
                "覆盖不足：未识别到来源清单（形如 - S1 | 标题 | URL | 核查日期 | 等级 | 类型）"
                "或证据表引用编号，本次只运行了文本规则，未对证据链完整性作出任何判断，不能视为审查通过。"
            )
        elif defined and not cited_defined:
            cov["notice"] = (
                "覆盖不足：已识别到来源条目/证据表，但正文没有使用可对应的 [S#]/[E#] 引用编号，"
                "无法核对证据链，不能视为审查通过。"
            )
        else:
            cov["notice"] = (
                "覆盖不足：正文出现了引用编号，但没有可识别的来源清单或证据表可与之对应，"
                "无法核对证据链，不能视为审查通过。"
            )
    return cov


def evaluate_verdict(counts, coverage):
    if counts["FAIL"]:
        return "fail"
    if not coverage["sufficient"]:
        return "insufficient"
    if counts["WARN"]:
        return "warn"
    return "pass"


def render_markdown(ctx, counts, ordered, rule_counts, coverage, verdict):
    if verdict == "fail":
        head = "不通过（存在 %d 项阻断问题）" % counts["FAIL"]
        if not coverage["sufficient"]:
            head += "；同时覆盖不足"
    elif verdict == "insufficient":
        head = "覆盖不足（无法确认证据链完整性，不能视为通过）"
    elif verdict == "warn":
        head = "有警告（0 项阻断，%d 项警告；仅结构预检，仍需人工核对）" % counts["WARN"]
    else:
        head = "通过结构预检（未发现阻断与警告；仅代表书写结构未命中规则，不判定内容真实，也不保证可交付）"
    out = []
    out.append("# 证据结构预检报告（免费开源版）")
    out.append("")
    out.append("> 本报告只对证据的书写结构做预检，不判定数据是否真实、不识别造假、不保证报告可交付。")
    out.append("")
    out.append("- 工具：%s v%s（确定性结构规则；脚本在本机离线运行，不联网）" % (TOOL_NAME, VERSION))
    out.append("- 审查日期：%s" % ctx["today"])
    out.append("- 被审报告：`%s`（%d 行，编码 %s，SHA-256 `%s`）" % (
        ctx["report_name"], ctx["report_lines"], ctx["report_enc"], ctx["report_sha"][:16]))
    if ctx.get("evidence_name"):
        out.append("- 证据表：`%s`（%d 条记录，编码 %s，SHA-256 `%s`）" % (
            ctx["evidence_name"], ctx["evidence_rows"], ctx["evidence_enc"], ctx["evidence_sha"][:16]))
    else:
        out.append("- 证据表：未提供")
    out.append("")
    out.append("## 结论：%s" % head)
    out.append("")
    out.append("| FAIL | WARN | INFO |")
    out.append("|---|---|---|")
    out.append("| %d | %d | %d |" % (counts["FAIL"], counts["WARN"], counts["INFO"]))
    out.append("")
    out.append("## 覆盖情况")
    out.append("")
    out.append("| 可识别来源条目 | 证据表条目 | 正文引用编号数 | 能对应到定义的引用数 | 覆盖是否充分 |")
    out.append("|---|---|---|---|---|")
    out.append("| %d | %d | %d | %d | %s |" % (
        coverage["recognized_source_entries"], coverage["evidence_rows"],
        coverage["citations_in_report"], coverage["cited_defined_ids"],
        "是" if coverage["sufficient"] else "否"))
    out.append("")
    if coverage["notice"]:
        out.append("> **覆盖不足提示**：%s" % coverage["notice"])
        out.append("")
    if rule_counts:
        out.append("## 命中规则统计")
        out.append("")
        out.append("| 规则 | 含义 | 命中数 |")
        out.append("|---|---|---|")
        for rule in sorted(rule_counts):
            out.append("| %s | %s | %d |" % (rule, RULES.get(rule, ""), rule_counts[rule]))
        out.append("")
    out.append("## 问题明细")
    out.append("")
    if not ordered:
        out.append("未命中任何规则。")
    else:
        out.append("| # | 级别 | 规则 | 行号 | 说明 | 建议 | 摘要 |")
        out.append("|---|---|---|---|---|---|---|")
        for i, f in enumerate(ordered, 1):
            out.append("| %d | %s | %s | %s | %s | %s | %s |" % (
                i, f["severity"], f["rule"], f["line"] or "-",
                f["message"].replace("|", "｜"),
                f["suggestion"].replace("|", "｜"),
                f["excerpt"].replace("|", "｜")))
    out.append("")
    out.append("## 审查范围与局限")
    out.append("")
    out.append("- 本免费版只核对书写结构：来源条目字段与格式、引用编号闭环、日期与链接格式、证据表基础字段、占位符残留。")
    out.append("- 不判断来源是否可信、内容是否真实、观点是否成立；链接校验只检查格式（协议、主机、基本结构），不访问链接，格式有效不等于内容真实。")
    out.append("- WARN 项需人工复核，不能直接当作事实错误；结论“通过结构预检”不代表数据真实，也不保证报告可交付或通过审核。")
    out.append("- 本免费版不检查正文金额与证据表金额是否一致，也不做数字陈述来源提示等高级文本检查。")
    out.append("- " + PRIVACY_NOTE)
    out.append("")
    return "\n".join(out)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(
        prog="report_evidence_precheck.py",
        description="报告证据结构预检（免费开源版）v%s：按确定性结构规则预检 Markdown 报告与可选证据表 CSV。完全离线，不判定内容真实。" % VERSION,
    )
    ap.add_argument("report", help="待审报告（Markdown 文本）")
    ap.add_argument("--evidence", help="可选：证据表 CSV（列 id,title,url,check_date,status）")
    ap.add_argument("--out", default="audit-out", help="输出目录（默认 ./audit-out）")
    ap.add_argument("--today", default=None, help="审查日期 YYYY-MM-DD（默认今天）")
    ap.add_argument("--strict", action="store_true", help="有 WARN 也返回退出码 1")
    args = ap.parse_args(argv)

    try:
        today = _dt.date.fromisoformat(args.today) if args.today else _dt.date.today()
    except ValueError:
        sys.stderr.write("错误：--today 需要 YYYY-MM-DD\n")
        return EXIT_INPUT

    try:
        conflict = check_conflict(args.report, args.evidence, args.out)
        if conflict:
            raise InputError(conflict)
        if os.path.exists(args.out) and not os.path.isdir(args.out):
            raise InputError("输出路径不是目录：%s" % args.out)
        text, enc = read_text(args.report, "报告")
        findings = []
        ev_rows, ev_ids, ev_cols, ev_enc = [], {}, [], ""
        if args.evidence:
            ev_rows, ev_ids, ev_cols, ev_enc = audit_evidence(args.evidence, today, findings)
        lines, sources, cited, source_lines, body_urls = audit_report(text, today, findings)
        audit_body(lines, sources, cited, source_lines, body_urls, today, findings, extra_defined=set(ev_ids.keys()))
        for tid in sorted(set(ev_ids.keys())):
            if tid not in set(cited.keys()):
                findings.append(make_finding("R09", "INFO", ev_ids[tid], "",
                                             "证据表条目 %s 未被正文引用" % tid,
                                             "在正文引用或移出证据表"))
    except InputError as e:
        sys.stderr.write("错误：%s\n" % e)
        return EXIT_INPUT

    counts, ordered, rule_counts = build_summary(findings)
    coverage = build_coverage(sources, cited, set(ev_ids.keys()))
    verdict = evaluate_verdict(counts, coverage)
    if verdict == "fail":
        exit_code = EXIT_FAIL
    elif verdict == "insufficient":
        exit_code = EXIT_INSUFFICIENT
    elif args.strict and counts["WARN"]:
        exit_code = EXIT_FAIL
    else:
        exit_code = EXIT_PASS
    with open(args.report, "rb") as fh:
        report_sha = hashlib.sha256(fh.read()).hexdigest()
    ev_sha = ""
    if args.evidence:
        with open(args.evidence, "rb") as fh:
            ev_sha = hashlib.sha256(fh.read()).hexdigest()
    ctx = {
        "today": today.isoformat(), "report_name": os.path.basename(args.report),
        "report_lines": len(lines), "report_enc": enc, "report_sha": report_sha,
        "evidence_name": os.path.basename(args.evidence) if args.evidence else "",
        "evidence_rows": len(ev_rows), "evidence_enc": ev_enc, "evidence_sha": ev_sha,
    }
    md = render_markdown(ctx, counts, ordered, rule_counts, coverage, verdict)

    out_dir = args.out
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "audit-report.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(md)
        with open(os.path.join(out_dir, "findings.csv"), "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["rule_id", "severity", "line", "excerpt", "message", "suggestion"])
            for f in ordered:
                w.writerow([csv_safe(f["rule"]), csv_safe(f["severity"]), f["line"],
                            csv_safe(f["excerpt"]), csv_safe(f["message"]), csv_safe(f["suggestion"])])
        summary = {
            "tool": TOOL_NAME, "version": VERSION, "edition": "free",
            "positioning": POSITIONING, "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
            "today": ctx["today"],
            "report": {"name": ctx["report_name"], "lines": ctx["report_lines"], "encoding": enc, "sha256": report_sha},
            "evidence": ({"name": ctx["evidence_name"], "rows": len(ev_rows), "encoding": ev_enc, "sha256": ev_sha} if args.evidence else None),
            "offline": True, "verdict": verdict, "coverage": coverage,
            "strict": args.strict, "exit_code": exit_code, "counts": counts, "rules": rule_counts,
            "findings": ordered,
        }
        with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    except OSError as e:
        sys.stderr.write("错误：无法写出结果：%s\n" % e)
        return EXIT_INPUT

    labels = {"pass": "通过结构预检", "warn": "有警告", "fail": "不通过", "insufficient": "覆盖不足（不能视为通过）"}
    sys.stdout.write("审查结论：%s（FAIL %d / WARN %d / INFO %d）\n输出目录：%s\n" % (
        labels[verdict], counts["FAIL"], counts["WARN"], counts["INFO"], os.path.abspath(out_dir)))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
