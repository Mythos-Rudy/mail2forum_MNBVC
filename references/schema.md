# 论坛语料输出 Schema（基于 DataClean-MNBVC `ForumCorpus`）

每行一条 JSON（UTF-8，`ensure_ascii=False`），一个会话树 = 一条记录。统一依赖 **[DataClean-MNBVC](https://github.com/wormtooth/DataClean-MNBVC)** 的 [`mnbvc/formats/forum.py`](https://github.com/wormtooth/DataClean-MNBVC/blob/main/mnbvc/formats/forum.py)（`ForumCorpus` / `ForumMessage`）与 [`mnbvc/utils/writer.py`](https://github.com/wormtooth/DataClean-MNBVC/blob/main/mnbvc/utils/writer.py)（`SizeLimitedFileWriter`）作为输出格式模型与文件大小分卷控制基准，并与 `DataCheck_MNBVC` 校验标准完全对齐。

> **跨数据源统一输出契约**：无论原始数据是 Gmail/Outlook HTML 导出、`.eml` 归档、`mbox` 还是其他邮箱转储，输出 JSONL 的顶层字段名、数据类型、时间格式与序列化方式必须严格遵守本规范，确保不同使用者产出的数据可直接合并与统一校验。
>
> **关键类型约束**：`回复[].扩展字段` 与 `元数据.扩展字段` 在最终 JSONL 中均为 **JSON 序列化后的字符串（`str`，`json.dumps(..., ensure_ascii=False)`）**，而非嵌套 JSON 对象。下方示例以结构化注释展示其解码后的键值约定。

```json
{
  "ID": 1,
  "主题": "（归一化后的会话主题；示例：剥离回复/转发前缀 Re:/Fwd: 后的主题）",
  "来源": "数据源描述",
  "时间": "20230126",
  "回复": [
    {
      "楼ID": "1",
      "回复": "该楼层自身正文（不含引用块、不含标签残片）",
      "扩展字段": "{\"回复人\":\"姓名（无姓名时回退邮箱）\",\"回复时间\":\"20230126 10:00:00\",\"引用ID\":\"0\",\"引用人\":\"主楼作者\",\"点赞数\":0,\"点踩数\":0,\"源文件\":\"Inbox!1/1 (428).html\"}"
    }
  ],
  "元数据": {
    "发帖时间": "20230126 10:00:00",
    "回复数": 1,
    "扩展字段": "{\"原文\":\"\",\"发件人\":\"姓名 <邮箱>\",\"收件人\":[\"姓名 <邮箱>\"],\"抄送\":[],\"暗送\":[],\"标签\":\"发件/收件[/语言...]\",\"源文件\":\"Inbox!1/1 (155).html\"}"
  }
}
```

### `回复[].扩展字段` 解码结构（`json.loads` 后）

```json
{
  "回复人": "姓名（无姓名时回退邮箱）",
  "回复时间": "YYYYMMDD HH:MM:SS",
  "引用ID": "0",
  "引用人": "被引用楼层的作者；楼1 = 主楼作者",
  "点赞数": 0,
  "点踩数": 0,
  "源文件": "相对输入根目录的源文件路径（如 Sent!11/1 (65).html、2021/msg_0042.eml、archive.mbox#12）",
  "邮件ID": "当前物理邮件的稳定唯一标识（可选，启用多模态关联时必填，生成规则见 multimodal-schema.md）",
  "多模态实体": [
    {
      "实体ID": "mail_archive_a1b2c3d4e5f60718#att1",
      "类别": "attachment",
      "文件名": "example.pdf",
      "路径": "Sent!11/1 (65)_files/example.pdf",
      "类型": "pdf",
      "md5": "原始文件32位小写md5"
    }
  ],
  "引用判定": "（仅兜底归并的楼层有）主题+参与者归并（原因，得分 N）"
}
```

> 当语料为纯文本邮件（无内嵌媒体且无附件）时，`多模态实体` 可省略或置为 `[]`；当某附件无法解析被跳过时，可保留该条记录并补充 `"状态": "skipped"` 与 `"原因"`（详见 [multimodal-schema.md](./multimodal-schema.md)）。

### `元数据.扩展字段` 解码结构（`json.loads` 后）

```json
{
  "原文": "可选：主楼正文（默认置空以避免与楼1重复；仅下游要求从元数据读主楼时回填）",
  "发件人": "姓名 <邮箱>",
  "收件人": ["姓名 <邮箱>"],
  "抄送": [],
  "暗送": [],
  "标签": "发件/收件[/语言...]",
  "源文件": "Inbox!1/1 (155).html"
}
```

## 字段规则

| 字段 | 类型 | 规则 |
|---|---|---|
| `ID` | `int` | 会话自增整型 ID（对齐 `ForumCorpus.id`） |
| `主题` | `str` | 归一化后的会话主题 |
| `来源` | `str` | 数据源标识（如邮箱导出批次名） |
| `时间` | `str` | 顶层 MNBVC 标准时间字段，格式 `YYYYMMDD`。优先取 `元数据.发帖时间[:8]`；若发帖时间不可解析，按任务约定回退为批次日期（或 `""`，需在校验阶段说明） |
| `楼ID` | `str` | 连续字符串 `"1".."N"`，按引用拓扑+时间升序；`回复[0]` 为主楼 |
| `回复[].扩展字段` | `str` | JSON 序列化字符串（`ensure_ascii=False`），不可直接输出 `dict` |
| `回复时间` | `str` | 归一化 `YYYYMMDD HH:MM:SS`；不可解析且信息不足 → `""`（不编造）。可选示例策略：解析失败但含年份+月份词的值原文回退（作为解析缺口信号，QC 上报），分界规则按语料自定义 |
| `引用ID` | `str` | 楼1 恒为 `"0"`；其余 `0 ≤ int(引用ID) < int(楼ID)`（0=回复主楼，分支合法；**禁止前向引用**） |
| `引用人` | `str` | 被引用楼层的作者；楼1 = 主楼作者；作者缺失时 `"未知"` |
| `源文件` | `str` | 相对输入根目录、`/` 分隔符（兼容 HTML 路径、`.eml` 路径或 `mbox#序号` 等定位）。虚拟楼层（从引用抢救的）与引用者同路径——同路径即"物理上只有一封邮件" |
| `邮件ID` | `str` | 可选（启用多模态 Parquet 关联时必填）：基于当前物理邮件信息确定性生成的唯一标识（如 `{source}_{sha1[:16]}`），跨重跑稳定，不随会话自增 `ID` 漂移 |
| `多模态实体` | `list` | 可选（该邮件含内嵌图或附件并产出多模态 Parquet 时必填）：列出该楼层关联的全部 Parquet `实体ID`（`{mail_id}#inline` / `{mail_id}#att{k}`）及文件元数据，与 [multimodal-schema.md](./multimodal-schema.md) 双向对应 |
| `元数据.扩展字段` | `str` | JSON 序列化字符串（`ensure_ascii=False`），不可直接输出 `dict`；`原文` 字段默认置空 `""` 避免与 `回复[0]` 冗余，如需兼容只读 `元数据.扩展字段.原文` 的下游再回填 |
| `标签` | `str` | `发件\|收件`（主楼发件人是否为邮箱主人）+ 语言标签；正文过短无法判定语言时只给方向标签 |
| `回复数` | `int` | 与 `回复` 数组长度一致（去重后，含楼1主楼） |

## 依赖 DataClean-MNBVC 的统一格式与分卷写入规范

所有使用者统一基于 [DataClean-MNBVC](https://github.com/wormtooth/DataClean-MNBVC) 完成模型校验与文件大小控制，避免各自手写分卷导致体积超限或字段漂移：

```bash
git clone https://github.com/wormtooth/DataClean-MNBVC.git
pip install -r DataClean-MNBVC/requirements.txt
# 运行转换脚本时将 DataClean-MNBVC 加入 PYTHONPATH
PYTHONPATH=/path/to/DataClean-MNBVC python your_convert_script.py
```

- **模型构造**：导入 `from mnbvc.formats.forum import ForumCorpus, ForumMessage`，构造后调用 `corpus.model_dump(by_alias=True)` 确保字段名与类型严格合规；
- **统一文件大小控制**：导入 `from mnbvc.utils.writer import SizeLimitedFileWriter`，单文件上限默认 **500MB**（硬上限 512MB），自动切分 `000000.jsonl`、`000001.jsonl`…（支持 `.jsonl.gz` 压缩）；建议惰性打开 writer，无有效记录时不生成空文件；
- **编码检测**：原始导出文件编码不明时，优先使用 `charset_mnbvc` 检测后再解码。

## 产线附加文件（可选）

- `corpus/check_report.txt`：QC 校验结果（可通过 `scripts/check_corpus.py --report` 生成）
- 样本抽取：按楼层长度分层抽样（>N 楼 1 条 / 2~N 楼 5 条 / 单回复 10 条 / 无回复 10 条），每条记录按 `源文件` 字段把源邮件复制到 `corpus/<样本名>/<ID>/`，便于人工核对
