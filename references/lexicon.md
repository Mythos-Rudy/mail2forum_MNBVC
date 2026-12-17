# 引用头词表（标签体系）

模式正则里**不出现任何具体语言的字面量**，全部用标签占位。每个语料按下面的表把标签绑定到实际字符（大小写不敏感、每标签可绑多个同义词）。

> **词条写法契约**：所有标签词条均**不带末尾冒号 `:`**，冒号由 `patterns.md` 的模板统一拼接 `\s*:`；词条内若含正则元字符（如 `.`、`/`），由 `_alt()` 统一做 `re.escape()`，无需手工转义。

| 标签 | 语义 | 英文语料示例 | 其他语料示例 |
|---|---|---|---|
| `FROM` | 发件人键 | `From` | `מאת`（希伯来）、`De`（西）、`Da`（意） |
| `TO` | 收件人键 | `To` | `אל`、`Para`、`A` |
| `CC` | 抄送键 | `Cc` | `עותק`、`CC` |
| `BCC` | 暗送键 | `Bcc` | `עותק מוסתר` |
| `DATE` | 日期键 | `Date` | `תאריך`、`Data`、`Enviado el` |
| `SENT` | 发送时间键（Outlook 风格，常与 DATE 同位） | `Sent` | `נשלח` |
| `SUBJECT` | 主题键 | `Subject` | `נושא`、`Asunto`、`Ogg`、`Ogg.` |
| `WROTE` | 引用动词（Apple/Gmail 风格收尾，不带冒号） | `wrote` | `כתב/ה`、`כתב`、`כתבה` |
| `ON_DATE` | 引用日期引导词 | `On` | `בתאריך` |
| `AT` | 引用时间引导词 | `at` | `בשעה` |
| `ON_BEHALF_OF` | 代发续行标记（Outlook `On Behalf Of` 行） | `On Behalf Of` | `בשם`、`En nombre de` |
| `FORWARD_FULL` | 转发完整标记 | `Forwarded message` | `הודעה שהועברה` |
| `FORWARD_MARK` | 转发引导标记（不带冒号） | `Begin forwarded message` | `תחילת ההודעה שהועברה` |
| `FORWARD_ABBR` | 转发缩写（主题前缀，不带冒号） | `Fw`、`Fwd` | `הועבר`、`העברה` |
| `REPLY_ABBR` | 回复缩写（主题前缀，不带冒号） | `Re` | `תשובה`、`השב` |
| `ORIGINAL_MSG` | "原始邮件"标记 | `Original Message` | `הודעה מקורית`、`Messaggio originale` |
| `MAILTO` | 邮箱续行前缀（不带冒号） | `mailto` | `mailto`（通用） |

配套两类**日期配置**（不属标签，但同样由语料自定义）：

- `MONTH_CLASS`：月份词字符类（英文 `[A-Za-z]+`、希伯来 `[א-ת׳״']+`、法语含变音符 `[A-Za-zÀ-ÿ]+` 等）
- `MONTH_TABLE`：月份词 → 月号（全称/缩写/前缀变体，见各语言扩展文档 `references/lang-<lang>.md`）

绑定格式（Python dict，直接传入 `patterns.md` 的 `compile_quote_patterns(LEXICON, MONTH_CLASS)`）：

```python
LEXICON = {
    "FROM":          ["From"],
    "TO":            ["To"],
    "CC":            ["Cc"],
    "BCC":           ["Bcc"],
    "DATE":          ["Date"],
    "SENT":          ["Sent"],
    "SUBJECT":       ["Subject"],
    "WROTE":         ["wrote"],
    "ON_DATE":       ["On"],
    "AT":            ["at"],
    "ON_BEHALF_OF":  ["On Behalf Of"],
    "FORWARD_FULL":  ["Forwarded message"],
    "FORWARD_MARK":  ["Begin forwarded message"],
    "FORWARD_ABBR":  ["Fw", "Fwd"],
    "REPLY_ABBR":    ["Re"],
    "ORIGINAL_MSG":  ["Original Message"],
    "MAILTO":        ["mailto"],
}
MONTH_CLASS = r"[A-Za-zÀ-ÿ]+"
MONTH_TABLE = {"jan": 1, "january": 1, ...}
```

`compile_quote_patterns(lexicon, month_class)` 按 `patterns.md` 的模板生成可直接编译执行的模式族；`compile_prefix_regex(lexicon)` 由 `REPLY_ABBR` 与 `FORWARD_ABBR` 生成主题前缀剥离正则（同样支持连续前缀如 `Re: Fwd: Re[2]:`）。
