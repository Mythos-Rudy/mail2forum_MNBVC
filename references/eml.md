# EML 转换中的边界情况

[输入适配函数](../scripts/eml_adapter.py) 只依赖 Python 标准库。以下示例从仓库根目录导入。转换器仍需负责 MIME 解码、引用切分和最终写出。

## 1. 邮件头

```python
from scripts.eml_adapter import read_headers

with path.open("rb") as stream:
    headers = read_headers(stream)
    sender = headers.get("From")
```

对 CRLF 和 LF 输入，只有不含任何字符的空行才结束邮件头。仅含空格或制表符的续行可能位于 From 之前。切勿用 `not line.strip()` 判断边界。修复后重新扫描之前因缺发件人而排除的源文件，避免复用旧索引中的误判。

## 2. 日历附件与链接

对 `text/calendar`、`application/ics` 或 .ics，先按 MIME 传输编码解码并保存原始字节和摘要，随后按字符集解码。

```python
from scripts.eml_adapter import calendar_text

display, count = calendar_text(decoded_text)
```

无 NUL 时文本原样返回。否则展开日历折行，仅对形如 `UID:...` 且值中含 NUL 的属性执行可逆编码。新值为 `x-nul-base64-` 加完整原值 UTF-8 字节的 URL 安全 Base64。记录编码数及原始附件摘要。这个值只用于展示，不能代替原始标识或原件摘要。带参数的异常 UID、其他字段含 NUL 或缺少日历边界时，捕获 ValueError 并记录原因、源文件和附件摘要，不要把二进制数据写入文本。

附件成功产出实体后再追加正文链接。如果正文只剩未关联的占位链接，单列复核并保留源文件路径。不要生成空壳实体或虚构正文。只含普通网页链接的邮件应保留。

## 3. 同一 Message-ID 的多份邮件

在切掉历史引用之前调用，单次输入仅包含同一数据源。

```python
from scripts.eml_adapter import resolve_message_ids

records, duplicates, conflicts = resolve_message_ids(rows)
for key, row in records.items():
    # 将 key 传入 multimodal-schema.md 中的 make_mail_id。
    # 没有 Message-ID 时使用原有路径回退逻辑。
    mail_id = make_mail_id(source, row["fn"], key if row["mid"] else "")
    protected = row["mid"] in conflicts
```

- 每行提供唯一相对路径 `fn`、统一格式的 `mid`（无则空串）、发件人 `author`、日期 `date`、主题 `topic`、收件人列表 `to/cc/bcc`、有序的引用 ID 列表 `refs`、完整正文 `text` 及有序的附件列表 `parts`。每个附件提供原始字节的 SHA-256 摘要 `sha`、`mime`、`name`、`inline` 与 `cid`。不存在的列表使用空列表。
- 仅对同一非空 ID 的多份记录比较完整内容。指纹包含附件摘要，因此日历的 UID、RECURRENCE-ID、SEQUENCE、时区和事件更新均可影响指纹。即使只是原始字节不同，也先保留两个版本，后续可另行判断语义是否等价。
- 签名一致的记录按路径排序保留一份，`duplicates` 返回被移除路径和保留路径对。冲突 ID 的每个版本使用独立键。相同输入换序时结果稳定；若增量导入首次发现冲突，需重新生成该组所有键和下游关联。
- 记录冲突组，跳过这些版本的二次正文去重。遇到指向冲突 ID 的引用时，检查是否可由其他明确引用定位。无法定位时记录歧义，不按输入顺序任选父楼。
