# 引用头模式族与清洗规则（标签模板版，语言无关）

## 模式族模板

全部正则由 `references/lexicon.md` 的标签绑定生成，**模板本身不含任何具体语言字面量**。命名组统一 `who / date / time / subj`：

```python
import re

def _alt(tag, lexicon):
    """标签 -> '(?:literal1|literal2)'。
    关键约束：
    1) 按长度降序防短前缀吞并长词条；
    2) 逐词 re.escape() 防 '.'、'/' 等元字符破坏正则；
    3) 必须用 (?:...) 包裹，防止外侧拼接 '\\s*:' 时因 '|' 优先级低导致只绑定最后一项；
    4) 标签缺失或为空列表时返回永不匹配占位 '(?!x)x'，避免空分组匹配任意位置。
    """
    items = sorted(lexicon.get(tag) or [], key=len, reverse=True)
    if not items:
        return r"(?!x)x"
    return "(?:" + "|".join(re.escape(x) for x in items) + ")"

SP = r"[\s\x00-\x1f\x7f]*"    # 容忍空白与控制字符（blockquote 深度标记 \x02/\x03）

def compile_quote_patterns(lexicon, month_class=r"[A-Za-zÀ-ÿ]+"):
    """根据 lexicon 与 month_class 生成可直接编译执行的引用头模式族。"""
    P_FROM      = _alt("FROM", lexicon)
    P_TO        = _alt("TO", lexicon)
    P_CC        = _alt("CC", lexicon)
    P_BCC       = _alt("BCC", lexicon)
    P_DATE      = _alt("DATE", lexicon)
    P_SENT      = _alt("SENT", lexicon)
    P_SUBJ      = _alt("SUBJECT", lexicon)
    P_WROTE     = _alt("WROTE", lexicon)
    P_ON        = _alt("ON_DATE", lexicon)
    P_AT        = _alt("AT", lexicon)
    P_ON_BEHALF = _alt("ON_BEHALF_OF", lexicon)
    P_FWD       = _alt("FORWARD_FULL", lexicon)
    P_FWD_MARK  = _alt("FORWARD_MARK", lexicon)
    P_ORIG      = _alt("ORIGINAL_MSG", lexicon)
    P_MAILTO    = _alt("MAILTO", lexicon)

    # ── Outlook 风格（键值成对成行）────────────────────────────
    OUTLOOK = re.compile(
        rf"(?:^-*\s*{P_ORIG}\s*-*\s*\n)?"                                 # Original message 包围线
        rf"(?:{P_SUBJ}\s*:[^\n]{{0,200}}\n)?"                             # Subject 前置（手机端乱序）
        rf"{P_FROM}\s*:\s*(?P<who>[^\n]{{1,120}}?(?:\n[^\n:]{{1,120}})?)\n"  # 值可折一行
        rf"(?:\[?{P_MAILTO}\s*:\S{{0,120}}\]?\s*\n"                       # mailto 续行
        rf"|{P_ON_BEHALF}\s+[^\n]{{0,120}}\n"                             # On Behalf Of 续行
        rf"|(?:{P_TO}|{P_CC}|{P_BCC})\s*:[^\n]{{0,300}}\n"                # To/Cc/Bcc 行
        rf"|(?!{P_FROM}\s*:|{P_SENT}\s*:|{P_DATE}\s*:|{P_SUBJ}\s*:)[^\n:]{{0,200}}\n){{0,40}}"  # 无键名折行续行
        rf"(?:{P_SENT}|{P_DATE})\s*:\s*(?P<date>[^\n]{{1,60}}(?:\n[^\n:]{{0,40}})?)"
        rf"[\s\S]{{0,2000}}?{P_SUBJ}\s*:\s*(?P<subj>[^\n]{{0,120}})[^\n]*",  # 吞掉本行剩余
        re.M | re.I,
    )

    # ── 无 SUBJECT 的移动端头：日期后 300 字符内须出现 TO/CC 锚定 ──
    OUTLOOK_NO = re.compile(
        rf"{P_FROM}\s*:\s*(?P<who>[^\n]{{1,120}}?)\s*\n"
        rf"(?:\[?{P_MAILTO}\s*:\S{{0,120}}\]?\s*\n"
        rf"|(?:{P_TO}|{P_CC}|{P_BCC})\s*:[^\n]{{0,300}}\n"
        rf"|(?!{P_FROM}\s*:|{P_SENT}\s*:|{P_DATE}\s*:)[^\n:]{{0,200}}\n){{0,12}}"
        rf"(?:{P_SENT}|{P_DATE})\s*:\s*(?P<date>[^\n]{{1,60}}(?:\n[^\n:]{{0,40}})?)"
        rf"[\s\S]{{0,300}}?(?:{P_TO}|{P_CC})\s*:[^\n]*",
        re.M | re.I,
    )

    # ── Apple/Gmail 风格（On <日期> [at 时间], <who> wrote:）────
    # 支持 "Jan 5, 2020" / "5 Jan 2020" / "Mon, Jan 5, 2020" / "2020-01-05" 等常见顺序
    _DATE_BODY = (
        rf"(?:(?:{month_class},?\s+)?{month_class}\.?\s+\d{{1,2}},?\s+\d{{4}}"
        rf"|(?:{month_class},?\s+)?\d{{1,2}}\s+{month_class}\.?,?\s+\d{{4}}"
        rf"|\d{{4}}[-/.]\d{{1,2}}[-/.]\d{{1,2}}"
        rf"|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}})"
    )
    APPLE = re.compile(
        rf"{P_ON}\s+(?P<date>{_DATE_BODY})"
        rf"(?:[,\s]+(?:{P_AT}\s+)?(?P<time>\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s*[AP]M)?))?"
        rf"[,\s]+(?P<who>[^\n]{{1,120}}?)\s+{P_WROTE}\s*:",
        re.M | re.I,
    )

    # ── 转发标记（Apple 引导 / Gmail-Outlook 虚线包围）───────────
    APPLE_FWD = re.compile(
        rf"{P_FWD_MARK}\s*:\s*\n+"
        rf"\s*{P_FROM}\s*:\s*(?P<who>[^\n]{{1,120}})\n"
        rf"(?:[^\n]*\n){{0,6}}?"
        rf"\s*(?:{P_DATE}|{P_SENT})\s*:\s*(?P<date>[^\n]{{1,80}})\n"
        rf"(?:(?:[^\n]*\n){{0,6}}?\s*{P_SUBJ}\s*:\s*(?P<subj>[^\n]{{0,120}})[^\n]*)?",
        re.M | re.I,
    )
    FWD = re.compile(
        rf"-{{4,}}\s*{P_FWD}\s*-{{4,}}\s*\n+"
        rf"\s*{P_FROM}\s*:\s*(?P<who>[^\n]{{1,120}})\n"
        rf"(?:[^\n]*\n){{0,6}}?"
        rf"\s*(?:{P_DATE}|{P_SENT})\s*:\s*(?P<date>[^\n]{{1,80}})\n"
        rf"(?:[^\n]*\n){{0,6}}?"
        rf"\s*{P_SUBJ}\s*:\s*(?P<subj>[^\n]{{0,120}})[^\n]*",
        re.M | re.I,
    )
    return [APPLE_FWD, FWD, OUTLOOK, OUTLOOK_NO, APPLE]


def compile_prefix_regex(lexicon):
    """生成连续回复/转发主题前缀剥离正则（如 'Re: Fwd: Re[2]: '）。"""
    p_pref = _alt("REPLY_ABBR", lexicon) + "|" + _alt("FORWARD_ABBR", lexicon)
    return re.compile(rf"^(?:\s*(?:{p_pref})(?:\[\d+\])?\s*[:：]\s*)+", re.I)
```

### 必须覆盖的**结构性**变体（与语言无关）

| 结构变体 | 模板要点 |
|---|---|
| 字段乱序（Subject 前置 / Subject 夹在 From 和 Date 之间） | Subject 前后都设为可选段 |
| 字段值折行（姓名折行 / 收件人列表折行 / 日期值折行） | 值组后允许一行无冒号续行；收件人列表单元数放宽（~40） |
| 无 Subject 的移动端头 | 用"日期后 300 字符内出现 TO/CC"锚定防误匹配 |
| 日期与 Subject 同行粘连（`…3:44 PMSubject: Re: …`） | 日期组后不强制换行 |
| Subject 值超长（>120 字符） | subj 组设上限 + `[^\n]*` 吞掉本行剩余——否则半句漏进楼层正文 |
| `mailto:` 续行 / `On Behalf Of` 行 | From 与日期之间的可选单元 |
| 锚定不足的转发标记（标记行单独存在） | 单独模式只用于"切掉尾巴"，防止成空楼层 |

### 命中去重（与语言无关）

```python
def find_quote_headers(text):
    """[(pos, end, {who,date,time,subject})]，按位置升序，重叠的丢弃后者。"""
    hits = []
    for rx in QUOTE_PATTERNS:
        for m in rx.finditer(text):
            g = m.groupdict()
            hits.append((m.start(), m.end(), {
                "who": clean_who(g.get("who") or g.get("who2") or ""),
                "date": (g.get("date") or "").strip(),
                "time": (g.get("time") or "").strip(),
                "subject": (g.get("subj") or "").strip(),
            }))
    hits.sort(key=lambda x: (x[0], -x[1]))
    out, last_end = [], -1
    for pos, end, meta in hits:
        if pos < last_end:
            continue
        out.append((pos, end, meta))
        last_end = end
    return out
```

## 清洗流水线（顺序敏感，全部语言无关；目标 = 消灭残留物，定义见 SKILL.md 工作流程第 2 步）

```
parser 输出
 → 字面量 \r\n / \n / \r 转真换行          # 必须最先
 → 二次实体转义还原 (unescape)
 → 残留标签剥离（含跨行属性）
 → 半截标签残段（/span>、b> 等，键名来自清洗目标语言——按需扩充）
 → 实体残段（quot; nbsp;）
 → 附件/图片占位符 → Markdown 归一化（图片 ![n](n)、附件 [n](n)），见下
 → 空值头标签壳（"FROM_KEY:\n" 这类值为空的行——键名来自标签绑定）
 → _tidy（合并空行）
```

**可选清理（不强制，语料里实际遇到才加）**：固定格式的页脚噪声——例如网关扫描脚注块（成对星号栏包围的固定文案）。写法上用其中最不易误伤的固定短语锚定（示例：`\*{10,} … scanned (by|for) … \*{10,}`），防止误删星号之间的真实内容。同理适用于"头单元格被吃空的抢救"类规则：先确认当前语料确实存在该形态再加。

### 附件/图片占位符：Markdown 归一化保留

不删除（位置本身携带信息），破损形态全归一（标签内折行/控制字符、双扩展名 `.doc.docx`、`@host` 内容标识、`[8]` 编号、`~` 前缀）；纯文本带附件（正文无占位符、附件表有文件）在正文末尾追加 `[name](name)` 列表。

```python
_SP = r"[\s\x00-\x1f\x7f]*"
EXT_ALTERNATION = r"jpe?g|png|gif|bmp|emz|wm[fs]|ics|vcf|pdf|docx?|xlsx?|pptx?"
IMG_EXT = r"jpe?g|png|gif|bmp|emz|wm[fs]"
_EXT = rf"(?:{_SP}\.{_SP}(?:{EXT_ALTERNATION}))+"
# 排除常见公共邮箱域名，避免正文内如 <alisa.doc@gmail.com> 被误判为带 @CID 的附件占位符
_PUBLIC_MAIL_DOMAINS = (
    r"(?:gmail|outlook|hotmail|yahoo|icloud|qq|163|126|live|msn|protonmail|proton|me|aol)"
    r"\.(?:com|net|org|cn|me|co\.[a-z]{2})"
)
# 注：与 scripts/check_corpus.py 的 P_ATTACH 保持完全同源定义
P_ATTACH = (
    r"<\s*~?\s*[A-Za-z0-9][A-Za-z0-9.\-]{0,60}(?:\[\d+\])?"
    + _EXT
    + _SP
    + rf"(?:@(?!{_PUBLIC_MAIL_DOMAINS}\s*>)[^\s>]{{0,80}})?"
    + _SP
    + r">\d{0,4}"
)
RE_ATTACH = re.compile(P_ATTACH, re.I)

def _norm_attach(mt):
    inner = mt.group(0)
    inner = inner[1:inner.rfind(">")]
    inner = re.sub(r"[\s\x00-\x1f\x7f]", "", inner).lstrip("~")
    inner = re.sub(r"\[\d+\]", "", inner).split("@")[0]
    if re.search(rf"\.(?:{IMG_EXT})$", inner, re.I):
        return f"![{inner}]({inner})"      # 图片
    return f"[{inner}]({inner})"           # 附件
```

`EXT_ALTERNATION` 与 `IMG_EXT` 仅为常见示例，附件类型**包含但不限于**上列后缀，按语料实际附件形态同步扩充（同步更新 `scripts/check_corpus.py` 中的同名常量）。若启用多模态 Parquet 双路产出，正文保留归一化占位符以维系上下文位置，实际内嵌图与附件内容按 [multimodal-schema.md](./multimodal-schema.md) 路由入库并通过 `多模态实体` 关联。

## 会话树构建（全部语言无关）

EML 先执行 [按完整内容区分 Message-ID 冲突版本](./eml.md)。以下楼层去重仅适用于无冲突且正文足够长的候选。附件不同时不得只按正文合并。

```python
# 楼层去重：导出工具把同一封邮件导出两份。判重不能依赖时间窗，原因：
# 1) 两份副本显示的时间可能不一致——客户端把秒截掉只保留到分钟（差为分钟级）；
# 2) 不同导出端按各自时区显示同一时刻——导出的 Date 只存本地化字符串，
#    时区信息在导出环节已丢，事后无法归一再比较，差可达数小时；
# 3) 任何固定时间窗两头不讨好：窗小漏判时区差形态，窗大会误伤"真实重发"。
# → 对无附件的普通文本使用作者和归一化后的完整正文。相同作者的长正文逐字一致时，
#   "真实重发"概率极低；时间仅用于决定保留哪份（保留最早），
#   被删副本的引用重定向到保留副本
seen, uniq, twin = {}, [], {}
for i in sorted(replies, key=lambda i: (ts, seq)):
    sig = (author, normalize(body), tuple(attachment_digests))
    if sig in seen:
        twin[i] = seen[sig]               # 被删副本的引用重定向到保留副本
        continue
    seen[sig] = i; uniq.append(i)

# 拓扑排序：父楼必须先于子楼；成环兜底视为回复主楼（消灭前向引用）
# 时间钳制：子楼 ts < 父楼 ts 时钳到父楼之后
```

### 引用ID 语义

- 楼1：`引用ID=0`，`引用人=主楼作者`；其余楼层 `0 ≤ 引用ID < 楼ID`（0=回复主楼，分支合法；**禁止前向引用**）。

## 不可恢复数据的降级规则

### 通用原则（强制：不编造、忠实呈现）

| 情形 | 处置 |
|---|---|
| 日期缺年份（引用头省略当年） | 置空，不编造 |
| 日期月份被截坏 | 置空，不编造 |
| 引用头关键字符被导出工具吃掉 | 保留现状，记录在案 |
| 正文只剩页脚噪声（纯图片邮件） | 论坛 JSONL 正文忠实保留不编造；图片本身按 [multimodal-schema.md](./multimodal-schema.md) 进入多模态 Parquet（未跑 OCR 时 `OCR文本` 置 `None`） |

### 语料特定示例（不强制，遇到才取用）

| 情形 | 处置 |
|---|---|
| 头单元格被吃空、正文开头回显完整头 | 从正文引用头抢救 FROM/DATE 填充自身元数据（部分导出工具存在此形态，并非每类数据源都有） |
| 解析失败但含四位年份+月份词 | 原文回退——视为待修的解析缺口，QC 上报；其余解析失败一律置空。合称时间三态：归一化 / 空 / 原文回退，后两态的分界规则按语料可解析形态自定义 |
