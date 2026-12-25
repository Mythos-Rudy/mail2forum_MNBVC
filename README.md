# mail2forum-corpus Skill

面向 AI Coding Agent 与数据清洗工程师的 **邮件导出语料 → MNBVC 论坛语料（JSONL）+ 多模态语料（Parquet）** 标准化转换 Skill（语言无关架构）。

统一依赖 **[DataClean-MNBVC](https://github.com/wormtooth/DataClean-MNBVC)** 提供 MNBVC 标准输出格式模型与文件大小分卷控制，使不同使用者面对不同邮件数据源（Gmail/Outlook HTML 导出、`.eml` 归档、`mbox`、`.msg`、企业邮箱转储等）时，**输入适配可变，最终输出格式与质检标准严格一致**。

---

## 核心特性

- **输入可变，输出恒定**：不同数据源按各自结构做输入适配与词表绑定，产出统一遵循 MNBVC `ForumCorpus`（JSONL）与 `MultiModelDataModel`（Parquet 12 表头）。
- **依赖 DataClean-MNBVC 统一底座**：
  - 论坛语料模型复用 `mnbvc.formats.forum`（`ForumCorpus` / `ForumMessage`）；
  - JSONL 单卷体积控制复用 `mnbvc.utils.writer.SizeLimitedFileWriter`（≤ 500MB / 512MB 自动切卷，支持 `.jsonl` / `.jsonl.gz`）；
  - 多模态 Parquet 沿用同一 ≤ 512MB 分卷上限规范与 `DataCheck_MNBVC` 校验标准。
- **方案 B 双路分工 + 邮件级唯一标识关联**：
  - 全部邮件会话文本与引用拓扑进入论坛 JSONL；
  - 含内嵌媒体或附件（**包含但不限于** PDF、Word、PPT、表格、图片、音频、视频、网页/文本、压缩包与嵌套邮件等）的内容按模态路由进入多模态 Parquet；
  - 基于当前物理邮件自身信息生成稳定 `邮件ID`，衍生层级 `实体ID`（`{mail_id}#inline`、`{mail_id}#att{k}`），实现 JSONL ↔ Parquet 双向关联且免疫重跑会话 ID 漂移。
- **语言无关的词表标签体系**：引用头关键字全部抽象为标签（`FROM`/`SENT`/`SUBJECT`/`WROTE` 等），新语种通过 `references/lang-<lang>.md` 按需扩展。
- **开箱即用的六项质检脚本**：`scripts/check_corpus.py` 支持 `.jsonl` / `.jsonl.gz` 分卷及 `--parquet` 联合校验（12 表头 + `实体ID` 双向对齐）。

---

## 目录结构

```text
.
├── README.md                           # 仓库说明与快速上手
├── SKILL.md                            # Agent Skill 主入口（复用契约、五阶段流水线、工作流程）
├── references/
│   ├── schema.md                       # 论坛语料 JSONL 输出规范（依赖 DataClean-MNBVC）
│   ├── multimodal-schema.md            # 多模态 Parquet 12 表头、邮件ID/实体ID 双向关联、全模态附件路由
│   ├── lexicon.md                      # 语言无关的引用头抽象标签词表体系
│   ├── patterns.md                     # 引用头模式族模板、清洗流水线、会话树构建规则
│   ├── qa-checklist.md                 # 语料 QC 清单、排查方法论与看门狗规范
│   └── lang-he.md                      # 按需语言扩展模块示例：希伯来语
└── scripts/
    ├── eml_adapter.py                  # EML 头部、日历 UID 和 Message-ID 冲突处理
    └── check_corpus.py                 # 六项自动校验脚本（论坛 JSONL + 可选多模态 Parquet 联检）
```

---

## 前置依赖

1. **安装核心输出与分卷依赖（[DataClean-MNBVC](https://github.com/wormtooth/DataClean-MNBVC)）**：
   ```bash
   git clone https://github.com/wormtooth/DataClean-MNBVC.git
   pip install -r DataClean-MNBVC/requirements.txt
   ```
   运行转换脚本时，将 `DataClean-MNBVC` 加入 `PYTHONPATH`：
   ```bash
   PYTHONPATH=/path/to/DataClean-MNBVC python your_convert_script.py
   ```
2. **推荐辅助依赖**：
   - `charset_mnbvc`：原始邮件编码自动检测；
   - `DataCheck_MNBVC`：MNBVC 官方语料合规终检工具。

---

## 作为 Agent Skill 安装使用

将本仓库克隆（或软链接）到你所用 Agent 的 Skill 发现目录（目录名建议与 `SKILL.md` 中的 `name: mail2forum-corpus` 一致）：

```bash
# 方式 1：项目级（Antigravity / 通用 .agents 规范）
git clone <本仓库URL> .agents/skills/mail2forum-corpus

# 方式 2：Claude Code / 兼容 .claude 规范
git clone <本仓库URL> .claude/skills/mail2forum-corpus
```

加载后，当向 Agent 提出“将某批邮件导出数据转换为 MNBVC 论坛语料 / 多模态 Parquet 语料”或排查引用切分、残留物、会话归并问题时，Agent 会自动按 `SKILL.md` 渐进式加载对应 `references/` 文档并执行校验。

---

## 质量校验命令

```bash
# 1. 仅校验论坛语料 JSONL（支持单文件、目录及 .jsonl.gz 分卷）
python scripts/check_corpus.py <forum_jsonl_dir> --report check_report.txt

# 2. 联合校验论坛 JSONL + 多模态 Parquet（12 表头、512MB 上限及 邮件ID/实体ID 双向对齐）
python scripts/check_corpus.py <forum_jsonl_dir> --parquet <multimodal_parquet_dir> --report check_report.txt

# 3. 使用 MNBVC 官方校验工具终检
python <DataCheck_MNBVC路径>/check_data.py --dataset <forum_jsonl_dir>
python <DataCheck_MNBVC路径>/check_data.py --dataset <multimodal_parquet_dir> --use_pyarrow
```

---

## EML 输入适配

参考 [EML 处理说明](references/eml.md) 将 `scripts/eml_adapter.py` 接入转换程序。三个标准库函数分别负责读取折行邮件头、处理日历 UID 中的 NUL、区分同一 Message-ID 的不同版本。仓库根目录运行 `python -m unittest discover -s tests -v` 可验证合成样例，无需邮箱文件。

## 新增语种扩展

处理非英文邮件语料时：
1. 参考 [references/lexicon.md](./references/lexicon.md) 绑定引用头标签与月份配置；
2. 参考 [references/lang-he.md](./references/lang-he.md) 新增 `references/lang-<lang>.md`（收录词表绑定、月份词表、乱码还原与特有清理规则）；
3. 在 [SKILL.md](./SKILL.md) 的「语言相关扩展模块」表格中登记即可。
