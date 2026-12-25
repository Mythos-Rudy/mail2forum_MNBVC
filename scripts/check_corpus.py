# -*- coding: utf-8 -*-
"""论坛语料与关联多模态 Parquet 校验（六项）：
1. Schema 与类型自洽（对齐 MNBVC ForumCorpus / ForumMessage，含非空与 ID 去重）
2. 时间归一化与时间钳制（校验真实日历日期，防伪日期与子楼早于父楼）
3. 残留物特征（分 html_tag / attach_placeholder / entity / ctrl_char 四类独立扫描，互不遮蔽）
4. 引用链与楼ID连续性自洽
5. 超大单行记录 / 异常楼层数检测（防 base64 泄漏与通用主题巨型误并）
6. （可选 --parquet）多模态 Parquet 12 表头/体积/非空约束及与 JSONL 邮件ID/实体ID 双向对齐校验

用法:
    python check_corpus.py <语料.jsonl | 语料.jsonl.gz | 输出目录> \
        [--parquet <多模态.parquet | 输出目录>] \
        [--limit 20] [--max-line-mb 10] [--max-floors 500] [--report check_report.txt]

全部通过输出 "PASS" 并返回退出码 0，否则输出 "FAIL" 并返回退出码 1（输入路径无效返回 2）。
"""
import argparse
import datetime
import gzip
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote


def _attachment_links_only(body):
    """Only generated [filename](filename) lines, never ordinary web links."""
    if not isinstance(body, str) or not body.strip():
        return False
    has_filename = False
    for line in body.strip().splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"!?\[([^\[\]]+)\]\((.+)\)", line.strip())
        if not match:
            return False
        label, target = match.groups()
        if "/" in label or "\\" in label or ":" in label:
            return False
        if label not in (target, unquote(target)):
            return False
        has_filename |= bool(Path(label).suffix)
    return has_filename

DATE8 = re.compile(r"^\d{8}$")
DT = re.compile(r"^\d{8} \d{2}:\d{2}:\d{2}$")

# 对齐 DataCheck_MNBVC/data_types.py expected_fields（12 个固定表头）
EXPECTED_PARQUET_FIELDS = {
    "实体ID": "string",
    "块ID": "int64",
    "时间": "string",
    "扩展字段": "string",
    "文本": "string",
    "图片": "binary",
    "OCR文本": "string",
    "音频": "binary",
    "STT文本": "string",
    "块类型": "string",
    "md5": "string",
    "页ID": "int64",
}
PARQUET_MAX_FILE_BYTES = 512 * 1024 * 1024

# 与 references/patterns.md 保持完全同源的附件占位符定义（含跨行/控制字符/双扩展名/wm[fs]）
_SP = r"[\s\x00-\x1f\x7f]*"
EXT_ALTERNATION = r"jpe?g|png|gif|bmp|emz|wm[fs]|ics|vcf|pdf|docx?|xlsx?|pptx?"
_EXT = rf"(?:{_SP}\.{_SP}(?:{EXT_ALTERNATION}))+"
# 排除常见公共邮箱域名，避免正文内如 <alisa.doc@gmail.com> 被误判为带 @CID 的附件占位符
_PUBLIC_MAIL_DOMAINS = (
    r"(?:gmail|outlook|hotmail|yahoo|icloud|qq|163|126|live|msn|protonmail|proton|me|aol)"
    r"\.(?:com|net|org|cn|me|co\.[a-z]{2})"
)
P_ATTACH = (
    r"<\s*~?\s*[A-Za-z0-9][A-Za-z0-9.\-]{0,60}(?:\[\d+\])?"
    + _EXT
    + _SP
    + rf"(?:@(?!{_PUBLIC_MAIL_DOMAINS}\s*>)[^\s>]{{0,80}})?"
    + _SP
    + r">\d{0,4}"
)

# 残留物分 4 类独立扫描：同一楼层命中不同类别不会互相遮蔽，同时针对常见误报做精细收窄
FRAG_RULES = (
    (
        "html_tag",
        re.compile(
            r"</[a-z]{1,8}>"                                                          # 完整 HTML 闭合标签
            r"|(?<![\w/])/(?:span|div|p|br|font|b|i|u|td|tr|table|tbody|strong|em|a|blockquote|o:p|h[1-6])>"  # 无 '<' 的半截闭合残片 (/span> 等)
            r"|<(?:span|div|font|table|tr|td|th|tbody|style|script|blockquote|o:p|br|hr|img|meta|html|head|body)(?:\s[^>\n]{0,120})?\s*/?>"  # 带属性或自闭合 HTML 残留标签
            r"|<(?:p|b|i|u|strong|em|a|ul|ol|li|h[1-6])\s*>"                          # 常见无属性短开标签（避开 List<string> 等泛型）
            r"|o:p>"                                                                  # Word 半截标签
            r"|(?<![\w/>])b>(?!\s*[=\d])",                                            # 半截 b> 残片（避开 a, b>0 / b>=1 等比较式）
            re.I,
        ),
    ),
    (
        "attach_placeholder",
        re.compile(P_ATTACH + r"|<\s*mime-attachment\s*>", re.I),
    ),
    (
        "entity",
        re.compile(
            r"&(?:quot|nbsp|amp|lt|gt|apos);"                                         # 带 '&' 的实体残段
            r"|(?<![A-Za-z])(?:quot|nbsp|amp);"                                       # 无 '&' 的实体残段（词首锚定，避开 camp;/lamp; 误报）
            r"|&#[0-9]{2,5};?"                                                        # 十进制数字实体
            r"|&#x[0-9a-fA-F]{2,5};?",                                                # 十六进制数字实体（如 &#x200B;）
            re.I,
        ),
    ),
    (
        "ctrl_char",
        re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]"),
    ),
)

# 向后兼容：汇总版正则（便于外部脚本直接复用 FRAG）
FRAG = re.compile("|".join(f"(?:{rx.pattern})" for _, rx in FRAG_RULES), re.I)


def _is_valid_date8(val: str) -> bool:
    if not DATE8.match(val):
        return False
    try:
        dt = datetime.datetime.strptime(val, "%Y%m%d")
    except ValueError:
        return False
    return 1970 <= dt.year <= 2100


def _is_valid_dt(val: str) -> bool:
    if not DT.match(val):
        return False
    try:
        dt = datetime.datetime.strptime(val, "%Y%m%d %H:%M:%S")
    except ValueError:
        return False
    return 1970 <= dt.year <= 2100


def _iter_input_files(target: Path):
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(
            p for p in target.rglob("*")
            if p.is_file() and (p.name.endswith(".jsonl") or p.name.endswith(".jsonl.gz"))
        )
    raise FileNotFoundError(f"输入路径不存在: {target}")


def _open_text(path: Path):
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, "r", encoding="utf-8")


def _parse_ext_json(val, label, rid, bad_schema):
    """校验扩展字段必须是 str（JSON 字符串），并解析返回 dict（空串返回 {}）。"""
    if not isinstance(val, str):
        bad_schema.append((rid, label, f"扩展字段应为 JSON 字符串(str)，实际为 {type(val).__name__}"))
        return None
    if not val.strip():
        return {}
    try:
        parsed = json.loads(val)
    except json.JSONDecodeError as e:
        bad_schema.append((rid, label, f"扩展字段不是合法 JSON 字符串: {e.msg}"))
        return None
    if not isinstance(parsed, dict):
        bad_schema.append((rid, label, f"扩展字段 JSON 解码后应为 dict，实际为 {type(parsed).__name__}"))
        return None
    return parsed


def _iter_parquet_files(target: Path):
    if target.is_file():
        return [target]
    if target.is_dir():
        return sorted(p for p in target.rglob("*.parquet") if p.is_file())
    raise FileNotFoundError(f"Parquet 输入路径不存在: {target}")


def _check_parquet(parquet_path, jsonl_entity_ids: set, bad_mm: list):
    """校验多模态 Parquet 12 表头、体积限制、关键列非空约束及与 JSONL 实体ID 双向对齐。"""
    try:
        import pyarrow.parquet as pq
    except ImportError as e:
        bad_mm.append(("依赖缺失", "pyarrow", f"校验 --parquet 需要安装 pyarrow: {e}"))
        return 0, 0

    target = Path(parquet_path)
    pfiles = _iter_parquet_files(target)
    if not pfiles:
        bad_mm.append((str(target), "空目录", "未找到任何 .parquet 文件"))
        return 0, 0

    parquet_entity_ids = set()
    total_rows = 0

    for pf in pfiles:
        try:
            fsize = pf.stat().st_size
            if fsize > PARQUET_MAX_FILE_BYTES:
                bad_mm.append((pf.name, "文件超限", f"{fsize / (1 << 20):.2f}MB > 512MB"))

            schema = pq.read_schema(pf)
            actual = {field.name: str(field.type) for field in schema}
            missing = [k for k in EXPECTED_PARQUET_FIELDS if k not in actual]
            if missing:
                bad_mm.append((pf.name, "缺失表头", f"缺失列: {missing}"))
                continue
            for col, exp_t in EXPECTED_PARQUET_FIELDS.items():
                if actual[col] != exp_t and actual[col] != "null":
                    bad_mm.append((pf.name, f"列类型错误:{col}", f"期望 {exp_t}，实际 {actual[col]}"))

            reader = pq.ParquetFile(pf)
            for rg_idx in range(reader.num_row_groups):
                tbl = reader.read_row_group(
                    rg_idx,
                    columns=["实体ID", "块ID", "时间", "扩展字段", "块类型", "md5", "页ID"],
                )
                cols = tbl.to_pydict()
                rg_rows = len(cols["实体ID"])
                total_rows += rg_rows
                for r_i in range(rg_rows):
                    eid = cols["实体ID"][r_i]
                    bid = cols["块ID"][r_i]
                    pid = cols["页ID"][r_i]
                    tm = cols["时间"][r_i]
                    ext_s = cols["扩展字段"][r_i]
                    btype = cols["块类型"][r_i]
                    md5v = cols["md5"][r_i]
                    loc = f"{pf.name}:rg{rg_idx}#{r_i}"

                    if not isinstance(eid, str) or not eid.strip():
                        bad_mm.append((loc, "实体ID", f"必须为非空 str，实际 {eid!r}"))
                    else:
                        parquet_entity_ids.add(eid)

                    if isinstance(bid, bool) or not isinstance(bid, int):
                        bad_mm.append((loc, "块ID", f"必须为 int 且不可为 None，实际 {bid!r}"))
                    if isinstance(pid, bool) or not isinstance(pid, int):
                        bad_mm.append((loc, "页ID", f"必须为 int 且不可为 None，实际 {pid!r}"))
                    if not isinstance(tm, str) or (tm and not _is_valid_date8(tm)):
                        bad_mm.append((loc, "时间", f"应为 YYYYMMDD 或空串，实际 {tm!r}"))
                    if not isinstance(btype, str) or not btype.strip():
                        bad_mm.append((loc, "块类型", f"必须为非空 str，实际 {btype!r}"))
                    if not isinstance(md5v, str) or not md5v.strip():
                        bad_mm.append((loc, "md5", f"必须为非空 str，实际 {md5v!r}"))

                    if not isinstance(ext_s, str):
                        bad_mm.append((loc, "扩展字段", f"应为 JSON str，实际 {type(ext_s).__name__}"))
                    elif ext_s.strip():
                        try:
                            ext_d = json.loads(ext_s)
                        except json.JSONDecodeError as e:
                            bad_mm.append((loc, "扩展字段", f"非合法 JSON: {e.msg}"))
                        else:
                            if not isinstance(ext_d, dict):
                                bad_mm.append((loc, "扩展字段", f"解码后应为 dict，实际 {type(ext_d).__name__}"))
                            else:
                                mid = ext_d.get("邮件ID")
                                if mid and isinstance(eid, str) and eid != mid and not eid.startswith(mid + "#"):
                                    bad_mm.append((loc, "实体ID前缀不匹配", f"实体ID={eid!r} 与 邮件ID={mid!r} 不一致"))
        except Exception as e:
            bad_mm.append((str(pf), "Parquet读取失败", f"{type(e).__name__}: {e}"))

    # JSONL ↔ Parquet 实体ID 双向交叉校验
    for eid in sorted(jsonl_entity_ids - parquet_entity_ids):
        bad_mm.append((eid, "JSONL引用缺失", "JSONL 多模态实体 声明了该 实体ID，但在 Parquet 中未找到"))
    for eid in sorted(parquet_entity_ids - jsonl_entity_ids):
        bad_mm.append((eid, "Parquet孤立实体", "Parquet 中存在该 实体ID，但未在任何 JSONL 楼层中引用"))

    return len(pfiles), total_rows


def check(path, max_line_mb: float = 10.0, max_floors: int = 500, parquet_path=None):
    """校验单个文件或目录下所有 jsonl / jsonl.gz 文件（及可选关联多模态 Parquet），返回统计字典。"""
    target = Path(path)
    files = _iter_input_files(target)
    bad_schema, bad_time, bad_frag, bad_chain, bad_size, bad_mm = [], [], [], [], [], []
    seen_ids = set()
    jsonl_entity_ids = set()
    n = 0
    max_line_bytes = int(max_line_mb * (1 << 20)) if max_line_mb and max_line_mb > 0 else 0

    if not files:
        bad_schema.append((str(target), "空目录", "未找到任何 .jsonl / .jsonl.gz 文件"))

    for fp in files:
        try:
            with _open_text(fp) as fh:
                for line_no, line in enumerate(fh, 1):
                    if not line.strip():
                        continue

                    line_bytes = len(line.encode("utf-8"))
                    if max_line_bytes and line_bytes > max_line_bytes:
                        bad_size.append((f"{fp.name}:{line_no}", "超大单行", f"{line_bytes / (1 << 20):.2f}MB > {max_line_mb}MB"))

                    try:
                        r = json.loads(line)
                    except json.JSONDecodeError as e:
                        bad_schema.append((f"{fp.name}:{line_no}", "JSON", f"行解析失败: {e.msg}"))
                        continue

                    n += 1
                    if not isinstance(r, dict):
                        bad_schema.append((f"{fp.name}:{line_no}", "记录", "顶层必须是 JSON 对象"))
                        continue

                    rid = r.get("ID", f"{fp.name}:{line_no}")

                    # 1) 顶层字段、ID 去重与 MNBVC ForumCorpus 对齐检查
                    if isinstance(r.get("ID"), bool) or not isinstance(r.get("ID"), int):
                        bad_schema.append((rid, "ID", f"应为 int，实际为 {type(r.get('ID')).__name__}"))
                    else:
                        if rid in seen_ids:
                            bad_schema.append((rid, "ID", "重复的会话 ID"))
                        else:
                            seen_ids.add(rid)

                    for k in ("主题", "来源"):
                        if not isinstance(r.get(k), str):
                            bad_schema.append((rid, k, "缺失或非 str"))

                    top_date = r.get("时间")
                    if not isinstance(top_date, str):
                        bad_schema.append((rid, "时间", "缺少顶层 '时间' 字段(YYYYMMDD)或非 str"))
                    elif top_date and not _is_valid_date8(top_date):
                        bad_time.append((rid, "顶层时间非法", top_date[:40]))

                    meta = r.get("元数据")
                    replies = r.get("回复")
                    if not isinstance(meta, dict):
                        bad_schema.append((rid, "元数据", "缺失或非 dict"))
                        continue
                    if not isinstance(replies, list):
                        bad_schema.append((rid, "回复", "缺失或非 list"))
                        continue
                    if not replies:
                        bad_schema.append((rid, "回复", "会话回复列表为空（至少应包含楼1主楼）"))

                    if max_floors and max_floors > 0 and len(replies) > max_floors:
                        bad_size.append((rid, "异常楼层数", f"{len(replies)} > {max_floors}（疑似误并）"))

                    if meta.get("回复数") != len(replies):
                        bad_schema.append((rid, "元数据.回复数", f"{meta.get('回复数')} != len(回复)={len(replies)}"))

                    post_time = meta.get("发帖时间") or ""
                    post_time_ok = bool(post_time and _is_valid_dt(post_time))
                    if post_time and not post_time_ok:
                        bad_time.append((rid, "发帖时间", str(post_time)[:40]))
                    elif post_time_ok and isinstance(top_date, str) and _is_valid_date8(top_date) and top_date != post_time[:8]:
                        bad_time.append((rid, "顶层时间!=发帖日期", f"{top_date} vs {post_time[:8]}"))

                    meta_ext = _parse_ext_json(meta.get("扩展字段", ""), "元数据.扩展字段", rid, bad_schema)

                    # 仅对正文文本做残留物检查，不扫描发件人/收件人邮箱字段
                    body_targets = []
                    if isinstance(meta_ext, dict) and meta_ext.get("原文"):
                        body_targets.append(("元数据.原文", str(meta_ext["原文"])))

                    # 2) 楼层遍历：类型、空正文、楼ID连续性、引用链、时间归一化与时间钳制
                    floor_times = {}
                    for i, x in enumerate(replies, 1):
                        if not isinstance(x, dict):
                            bad_schema.append((rid, f"回复[{i}]", "楼层对象非 dict"))
                            continue

                        fid = x.get("楼ID")
                        if fid != str(i):
                            bad_chain.append((rid, f"回复[{i}].楼ID", f"期望 '{i}'，实际 {fid!r}"))

                        body = x.get("回复")
                        if not isinstance(body, str):
                            bad_schema.append((rid, f"楼{fid}.回复", "缺失或非 str"))
                        elif not body.strip():
                            bad_schema.append((rid, f"楼{fid}.回复", "楼层正文为空白"))
                        else:
                            body_targets.append((f"楼{fid}", body))

                        ext = _parse_ext_json(x.get("扩展字段"), f"楼{fid}.扩展字段", rid, bad_schema)
                        if ext is None:
                            continue

                        # 可选：校验 邮件ID 与 多模态实体 关联结构
                        mail_id = ext.get("邮件ID")
                        if mail_id is not None and not isinstance(mail_id, str):
                            bad_mm.append((rid, f"楼{fid}.邮件ID", f"应为 str，实际 {type(mail_id).__name__}"))
                            mail_id = ""
                        mm_list = ext.get("多模态实体")
                        if mm_list is not None:
                            if not isinstance(mm_list, list):
                                bad_mm.append((rid, f"楼{fid}.多模态实体", f"应为 list，实际 {type(mm_list).__name__}"))
                            else:
                                if (mail_id and _attachment_links_only(body)
                                        and not any(isinstance(item, dict)
                                                    and item.get("状态") != "skipped"
                                                    and item.get("实体ID") for item in mm_list)):
                                    bad_mm.append((rid, f"楼{fid}", "正文仅含附件占位链接，缺少有效多模态实体"))
                                for idx_m, item in enumerate(mm_list):
                                    if not isinstance(item, dict):
                                        bad_mm.append((rid, f"楼{fid}.多模态实体[{idx_m}]", "元素应为 dict"))
                                        continue
                                    if item.get("状态") == "skipped":
                                        continue
                                    eid = item.get("实体ID")
                                    if not isinstance(eid, str) or not eid.strip():
                                        bad_mm.append((rid, f"楼{fid}.多模态实体[{idx_m}]", "缺少非空 实体ID"))
                                    else:
                                        if mail_id and eid != mail_id and not eid.startswith(mail_id + "#"):
                                            bad_mm.append((rid, f"楼{fid}.多模态实体[{idx_m}]", f"实体ID={eid!r} 未以 邮件ID={mail_id!r} 为前缀"))
                                        jsonl_entity_ids.add(eid)

                        rt = ext.get("回复时间") or ""
                        rt_ok = bool(rt and _is_valid_dt(rt))
                        if rt and not rt_ok:
                            bad_time.append((rid, f"楼{fid}回复时间", str(rt)[:40]))
                        elif rt_ok:
                            floor_times[i] = rt

                        qid_raw = ext.get("引用ID")
                        if not isinstance(qid_raw, str) or not qid_raw.isdigit():
                            bad_chain.append((rid, f"楼{fid}.引用ID", f"应为数字字符串，实际 {qid_raw!r}"))
                            continue

                        qid = int(qid_raw)
                        if i == 1:
                            if qid != 0:
                                bad_chain.append((rid, f"楼{fid}", f"楼1引用ID应为0，实际 {qid_raw}"))
                        else:
                            if not (0 <= qid < i):
                                bad_chain.append((rid, f"楼{fid}", f"前向/越界引用: {qid_raw}"))
                            elif rt_ok:
                                parent_ts = floor_times.get(qid) if qid > 0 else (floor_times.get(1) or (post_time if post_time_ok else ""))
                                if parent_ts and rt < parent_ts:
                                    bad_time.append((rid, f"楼{fid}<父楼{qid or 1}", f"{rt} < {parent_ts}"))

                    # 3) 正文残留物扫描：按 4 类规则逐类扫描，同一楼层多类问题互不遮蔽
                    for label, txt in body_targets:
                        for cat, rx in FRAG_RULES:
                            m = rx.search(txt)
                            if m:
                                s = max(0, m.start() - 30)
                                ctx = txt[s:m.end() + 30]
                                bad_frag.append((rid, label, cat, m.group(0)[:30], f"@{m.start()}: {ctx!r}"))
        except (OSError, EOFError, UnicodeDecodeError, gzip.BadGzipFile) as e:
            bad_schema.append((str(fp), "文件读取失败", f"{type(e).__name__}: {e}"))

    if files and n == 0 and not bad_schema:
        bad_schema.append((str(target), "空语料", "未读取到任何有效记录"))

    parquet_files, parquet_rows = 0, 0
    if parquet_path:
        parquet_files, parquet_rows = _check_parquet(parquet_path, jsonl_entity_ids, bad_mm)

    return {
        "files": len(files),
        "records": n,
        "parquet_files": parquet_files,
        "parquet_rows": parquet_rows,
        "bad_schema": bad_schema,
        "bad_time": bad_time,
        "bad_frag": bad_frag,
        "bad_chain": bad_chain,
        "bad_size": bad_size,
        "bad_mm": bad_mm,
        "ok": not (bad_schema or bad_time or bad_frag or bad_chain or bad_size or bad_mm),
    }


def format_report(res, limit=20):
    lines = [
        f"文件数: {res['files']}",
        f"记录数: {res['records']}",
    ]
    if res.get("parquet_files") or res.get("bad_mm"):
        lines.append(f"Parquet文件数: {res.get('parquet_files', 0)}，行数: {res.get('parquet_rows', 0)}")
    sections = [
        ("Schema/类型异常", res["bad_schema"]),
        ("时间未归一化/倒挂", res["bad_time"]),
        ("残留物", res["bad_frag"]),
        ("引用链/楼ID异常", res["bad_chain"]),
        ("超大记录/异常楼层", res["bad_size"]),
        ("多模态/关联异常", res.get("bad_mm", [])),
    ]
    for title, items in sections:
        if not items:
            lines.append(f"{title}: 无")
        else:
            lines.append(f"{title} (共 {len(items)} 处，展示前 {min(len(items), limit)} 处):")
            for item in items[:limit]:
                lines.append(f"  - {item}")
    lines.append("PASS" if res["ok"] else "FAIL")
    return "\n".join(lines)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="MNBVC 邮件转论坛语料（及关联多模态 Parquet）质量校验脚本")
    parser.add_argument("path", nargs="?", default="corpus/mail_forum.jsonl",
                        help="待校验的 .jsonl / .jsonl.gz 文件或输出目录")
    parser.add_argument("--parquet", type=str, default=None,
                        help="可选：待联合校验的多模态 .parquet 文件或目录（校验 12 表头及 实体ID 双向对齐）")
    parser.add_argument("--limit", type=int, default=20,
                        help="每类异常最多打印的样例条数（默认 20）")
    parser.add_argument("--max-line-mb", type=float, default=10.0,
                        help="单行 JSON 体积告警上限（MB，默认 10，设为 0 关闭）")
    parser.add_argument("--max-floors", type=int, default=500,
                        help="单会话楼层数告警上限（默认 500，设为 0 关闭）")
    parser.add_argument("--report", type=str, default="",
                        help="可选：将完整校验报告写入指定文件路径")
    args = parser.parse_args(argv)

    try:
        res = check(
            args.path,
            max_line_mb=args.max_line_mb,
            max_floors=args.max_floors,
            parquet_path=args.parquet,
        )
    except FileNotFoundError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2

    report_text = format_report(res, limit=args.limit)
    print(report_text)

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report_text + "\n", encoding="utf-8")

    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
