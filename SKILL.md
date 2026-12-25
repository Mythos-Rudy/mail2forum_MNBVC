---
name: mail2forum-corpus
description: This skill should be used when converting email-export corpora (Gmail/Outlook HTML exports, .eml archives, mbox/PST dumps, or other mailbox exports) into standardized MNBVC forum-thread training corpora (JSONL with 主楼/回复楼层/引用链 structure) and optional linked multimodal corpora (Parquet with 12 standard columns for inline media and attachments), or when debugging quote-splitting, conversation merging, residue cleaning, or corpus QC issues in such pipelines. Built on https://github.com/wormtooth/DataClean-MNBVC for unified MNBVC output schemas and file-size splitting control. Source formats and languages may vary across users and datasets, while the output schemas and JSONL↔Parquet linkage contract remain strictly uniform. All quote-header keywords are abstract tags bound per corpus via references/lexicon.md; language-specific bindings live under references/ (e.g. references/lang-he.md) and are loaded only when needed.
---

# 邮件导出语料 → 论坛语料（JSONL）+ 多模态语料（Parquet）转换

将各类邮件导出语料转换为标准化的 **MNBVC 论坛语料（JSONL）**，并在邮件含内嵌媒体或附件时按**方案 B（双路分工 + 实体 ID 双向关联）**同步产出 **MNBVC 多模态语料（Parquet）**。

## 复用契约：输入可变，输出恒定

本 skill 面向不同使用者、不同邮件数据集复用，严格区分**可变适配层**与**恒定输出契约**：

- **可变部分（按各自数据源自行适配）**：
  - 源数据形态与目录组织（如 Gmail/Outlook HTML 导出、`.eml` 归档、`mbox`、`.msg`、企业邮箱转储等）；
  - 语种与词表绑定（按 [references/lexicon.md](./references/lexicon.md) 绑定引用头标签，必要时加载 `references/lang-<lang>.md`）；
  - 源编码检测、客户端特有噪声清理规则与附件解析后端（PDF/Office/音视频渲染或抽取工具）。
- **恒定部分（跨用户、跨数据源必须严格一致）**：
  1. **统一依赖基准（格式与分卷控制）**：所有转换脚本均基于 **[DataClean-MNBVC](https://github.com/wormtooth/DataClean-MNBVC)** 完成——复用其 `mnbvc.formats.forum`（`ForumCorpus` / `ForumMessage`）作为统一论坛输出模型，复用其 `mnbvc.utils.writer.SizeLimitedFileWriter` 作为统一 JSONL 文件大小分卷控制（≤ 500MB / 512MB）；运行前需克隆该仓库并配置 `PYTHONPATH=/path/to/DataClean-MNBVC`；
  2. **论坛语料 JSONL 格式**：严格对齐 MNBVC `ForumCorpus` / `DataCheck_MNBVC`（见 [references/schema.md](./references/schema.md)）；
  3. **多模态语料 Parquet 格式**（当语料含内嵌媒体或附件时）：严格对齐 MNBVC `MultiModelDataModel` 固定 12 表头，遵循同一 ≤ 512MB 分卷上限规范（见 [references/multimodal-schema.md](./references/multimodal-schema.md)）；
  4. **JSONL ↔ Parquet 双向关联键**：以**当前物理邮件自身信息**生成的稳定 `邮件ID` 为前缀构造层级 `实体ID`（`{mail_id}#inline`、`{mail_id}#att{k}`），脱离会话自增 `ID` 漂移；
  5. **统一质检门禁**：全量产物必须通过 [scripts/check_corpus.py](./scripts/check_corpus.py) 及 `DataCheck_MNBVC/check_data.py` 校验。

## 核心流水线（五阶段）

```
各类原始邮件（HTML导出 / .eml / mbox / 邮箱转储，输入适配层各自实现）
  → ①单邮件解析（头信息 + 正文清洗 + 稳定 邮件ID 生成 + 内嵌图/附件提取）
  → ②引用头切分（标签模板模式族 → 自身正文 + 被引用楼层；.eml/mbox 可优先利用 Message-ID/In-Reply-To）
  → ③会话归并（主题指纹 + 兜底归并）
  → ④会话树构建（去重、拓扑排序、时间钳制）
  → ⑤双路产出：
       ├─ 论坛语料 JSONL（全部会话文本与引用链，回复扩展字段写入 邮件ID 与 多模态实体 索引）
       └─ 多模态语料 Parquet（可选，含内嵌媒体/附件时产出；12 固定表头，实体ID 与 邮件ID 双向关联）
```

- 论坛语料 JSONL 格式与写入规范见 [references/schema.md](./references/schema.md)
- 多模态语料 Parquet 12 表头、`实体ID` 关联契约与全类型附件路由见 [references/multimodal-schema.md](./references/multimodal-schema.md)
- **词表标签体系**见 [references/lexicon.md](./references/lexicon.md)——所有引用头关键字（`FROM`/`SENT`/`SUBJECT`/`WROTE`/`ON_BEHALF_OF`/`FORWARD_FULL`/…）均为抽象标签，具体字面量由各语料绑定；可执行模板见 [references/patterns.md](./references/patterns.md)
- 质量校验方法见 [references/qa-checklist.md](./references/qa-checklist.md)，校验工具见 [scripts/check_corpus.py](./scripts/check_corpus.py)

## 工作流程

1. **输入适配与词表绑定**：
   - 对 EML 输入先按 [references/eml.md](./references/eml.md) 检查邮件头边界、日历 UID 和重复 Message-ID。可复用 [scripts/eml_adapter.py](./scripts/eml_adapter.py)。保留冲突版本和原始附件摘要，避免后续正文去重再次合并版本。
   - 先摸清当前数据源的物理形态（单文件 HTML / `.eml` / `mbox` / 附件存放方式与路径分隔符），将其适配为统一的中间邮件对象（发件人/收件人/抄送/时间/主题/正文/源文件相对路径/内嵌媒体/附件列表）；
   - 按 [references/lexicon.md](./references/lexicon.md) 为当前语料写 `LEXICON`（键名、转发/回复标记、月份字符类与词表）。语料含已收录语言时优先复用对应扩展文档（如 [references/lang-he.md](./references/lang-he.md)）；没有则从样本归纳新键名，沉淀为 `references/lang-<lang>.md` 并登记。
2. **残留物先取证成因，再分层修**。**残留物**：产物正文中不应存在的、非邮件作者书写的内容物——半截 HTML 标签（`b>`、`o:p>`）、实体转义残段（`quot;`、`&#123;`）、未归一化的附件/图片占位符、控制字符、固定格式页脚噪声等；均为导出工具或解析环节带进来的垃圾。出现残留物时有三种成因，修法完全不同：
    - **源数据中间态**（导出工具产生的字面量 `\n`、blockquote 深度控制字符等）——用"分步复刻"（每个清洗步骤后 dump 片段）+ 字符码位 dump 确认在哪一步形成，清洗正则针对"该步骤执行时的文本形态"设计。示例陷阱：字面量 `\n` 须最先转真换行；控制字符 `\s` 匹配不到，"容忍空白"的正则用 `[\s\x00-\x1f]*`；标签剥离后才成形的占位符，清理必须放在剥离之后
    - **解析器正则缺陷**——模式失配（字段顺序假设错误等）会让整个引用块留在正文；贪婪截断（subj 组长度上限截在词中间）会把半句漏进楼层正文。先对源文件单独重解析验证；修的是模式本身，**不要试图用加清洗规则来掩盖**
    - **校验脚本误报**——校验正则比解析器宽（如把邮箱地址当占位符）时，先 dump 命中上下文分辨真假，改校验不改语料
    三种成因共用同一取证手段：字符码位 dump（repr 肉眼分不清字面量换行/真换行/控制字符）+ 分步复刻 + 单文件重解析。
3. **引用头切分用"模式族 + 去重"**：按 `references/patterns.md` 的模板生成模式族，逐个覆盖结构性变体（字段乱序/值折行/无 Subject/同行粘连/Subject 超长行吞尾）。每次修一个 case，同时检查是否引入回归（如三字母前缀误伤单词）。
4. **会话归并两级**：先按主题指纹精确归并——指纹算法不固定，按当前语料的主题行格式自定义（示例：回复/转发前缀剥离 + NFKC 归一 + 大小写折叠，前缀标记来自词表的 `REPLY_ABBR`/`FORWARD_ABBR`）；无引用头的邮件按"主题+参与者相似度 + 限定时间窗"兜底归并，楼层扩展字段记录判定依据（`引用判定`）。
5. **会话树构建三件套**：楼层去重（签名=作者+正文归一，**不设时间窗**——导出副本的时间显示不可信，原因详见 `references/patterns.md`；被删副本引用重定向）；拓扑排序（父楼先于子楼，成环兜底视为回复主楼，**禁止前向引用**）；时间钳制（子楼早于父楼时钳到父楼之后）。
6. **双路标准化产出（依赖 `DataClean-MNBVC` 统一格式与分卷控制）**：
   - **论坛 JSONL**：基于 [DataClean-MNBVC](https://github.com/wormtooth/DataClean-MNBVC) 的 `mnbvc.formats.forum`（`ForumCorpus` / `ForumMessage`）构造记录（含顶层 `时间`、`扩展字段` 为 JSON 字符串，规范见 `references/schema.md`），统一通过 `mnbvc.utils.writer.SizeLimitedFileWriter` 按 ≤ 500MB/512MB 自动分卷写出（支持 `.jsonl` / `.jsonl.gz`）。每层楼回写 `源文件`（相对输入根目录、`/` 分隔符）与 `邮件ID`。
   - **多模态 Parquet（方案 B，含内嵌媒体或附件时启用）**：按 `references/multimodal-schema.md` 产出固定 12 表头 Parquet（显式 `pyarrow.schema`，沿用同一 ≤ 512MB 单卷上限，复用 `DataClean-MNBVC` 环境中的 `pyarrow`）。附件类型**包含但不限于** PDF、Word、PPT、表格、图片、音频、视频、网页/文本、压缩包与嵌套邮件等，按模态能力路由并过滤导出工具生成的图标噪声；以当前邮件的 `邮件ID` 为前缀生成层级 `实体ID`（`{mail_id}#inline`、`{mail_id}#att{k}`），并在 JSONL `多模态实体` 与 Parquet `扩展字段` 中双向回写关联。
7. **质量校验按 `references/qa-checklist.md`**：执行 `scripts/check_corpus.py`（支持单文件、目录、`.jsonl.gz` 分卷，传 `--parquet` 可联合校验多模态 Parquet 12 表头与 `实体ID` 双向对齐）+ `DataCheck_MNBVC/check_data.py` + 换种子多轮抽样，连续多轮全绿才收尾。
8. **不可恢复数据不编造**：日期缺年份/月份被吃掉 → 置空；引用头关键字符被吃掉 → 保留现状并记录；纯图片邮件文字不在 HTML 里 → 论坛 JSONL 忠实保留不编造，图片本身按方案 B 进入多模态 Parquet（未跑 OCR 时 `OCR文本` 置 `None`）；加密/损坏/暂不支持的附件在元数据记录跳过原因，不强行塞入脏数据。

## 语言相关扩展模块

本 skill 主体与具体语言无关。语言特定内容按语种收敛到 `references/` 下的按需扩展文档（`references/lang-<lang>.md`），用到哪个加载哪个：

| 扩展文档 | 内容 |
|---|---|
| [references/lang-he.md](./references/lang-he.md) | 希伯来语词表绑定、月份词表与缩写符、CP1255 双向乱码还原、希伯来特有清理规则 |

新语料语言的处理顺序：先按 [references/lexicon.md](./references/lexicon.md) 绑定标签（键名/标记/月份）；乱码方向与修复词表、本地缩写符等写入 `references/lang-<lang>.md` 并登记到上表。
