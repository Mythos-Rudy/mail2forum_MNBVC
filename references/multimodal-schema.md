# 多模态语料输出规范（Parquet）与论坛语料关联契约

当邮件语料包含**内嵌媒体（图片等）或附件**时，采用 **双路分工产出（方案 B）**：

- **论坛语料（JSONL）**：基于 [DataClean-MNBVC](https://github.com/wormtooth/DataClean-MNBVC)（`ForumCorpus` + `SizeLimitedFileWriter`）承载全部邮件会话的文本、楼层拓扑与引用链（见 [schema.md](./schema.md)）；
- **多模态语料（Parquet）**：承载含内嵌媒体的邮件及全部可转多模态的附件，严格对齐 MNBVC `MultiModelDataModel` / `expected_fields`（12 个固定表头），沿用同一 ≤ 512MB 分卷上限控制，并直接复用 `DataClean-MNBVC/requirements.txt` 中的 `pyarrow` 依赖；
- **输出恒定原则**：不同使用者的原始数据目录、导出工具（HTML 导出 / `.eml` / `mbox` / `.msg` / 企业归档等）、附件命名与语种均可能不同，但**最终产出的 JSONL 字段结构、Parquet 12 表头及二者间的关联键规范必须完全一致**。

---

## 一、Parquet 12 表头规范（严格对齐 `DataCheck_MNBVC`）

单文件硬上限 **512MB**（建议按 450MB 切卷，命名如 `<stem>_000000.parquet`、`000001.parquet`…）。

| # | 表头列名 | PyArrow 精确类型 | Pydantic 类型 | 约束与填写规则 |
|---|---|---|---|---|
| 1 | `实体ID` | `string` (`pa.string()`) | `Union[str, None]` | 必填非空；以当前邮件唯一标识为前缀的层级 ID（见第二节） |
| 2 | `块ID` | `int64` (`pa.int64()`) | `Union[int, None]` | 同一 `实体ID` 内从 `0` 递增的整数；**禁止填 `None`**（防 pandas 读成 `float64/NaN` 导致校验失败） |
| 3 | `时间` | `string` (`pa.string()`) | `str` | **不可为 `None`**；格式 `YYYYMMDD`，取所属邮件的日期（不可解析时按批次约定回退或置 `""`） |
| 4 | `扩展字段` | `string` (`pa.string()`) | `str` | **不可为 `None`**；JSON 序列化字符串（`ensure_ascii=False`），记录邮件反向关联键与附件元数据 |
| 5 | `文本` | `string` (`pa.string()`) | `Union[str, None]` | 文本块内容、或文档/表格附件原生提取的文本；纯图片/音频块置 `None` |
| 6 | `图片` | `binary` (`pa.binary()`) | `Any` | 原始图片 `bytes`（内嵌图、图片附件、或分页文档渲染图）；非图片块置 `None` |
| 7 | `OCR文本` | `string` (`pa.string()`) | `Union[str, None]` | 对 `图片` 列做 OCR 得到的文本；未跑 OCR 或非图片块置 `None` |
| 8 | `音频` | `binary` (`pa.binary()`) | `Any` | 原始音频 `bytes`；非音频块置 `None` |
| 9 | `STT文本` | `string` (`pa.string()`) | `Union[str, None]` | 对 `音频` 列做语音转写得到的文本；未转写或非音频块置 `None` |
| 10 | `块类型` | `string` (`pa.string()`) | `str` | **不可为 `None`**；标识当前块模态（建议统一枚举：`"文本"` / `"图片"` / `"图文"` / `"表格"` / `"音频"`） |
| 11 | `md5` | `string` (`pa.string()`) | `str` | **不可为 `None`**；本行主内容的 32 位小写 MD5（`图片`/`音频` 优先对原始 `bytes` 计算，纯文本块对 `文本.encode("utf-8")` 计算） |
| 12 | `页ID` | `int64` (`pa.int64()`) | `Union[int, None]` | 分页附件填真实页码 `1..P`（表格按 sheet 编号 `1..S`）；无分页概念（内嵌图/单图/音频）**统一填 `0`，禁止填 `None`** |

> **写出硬性要求**：必须显式构造 `pyarrow.schema`（严格使用 `pa.string()`、`pa.int64()`、`pa.binary()`）后通过 `pa.Table.from_pydict(..., schema=MULTIMODAL_SCHEMA)` 写出，**禁止**依赖 pandas 自动推断类型（否则易生成 `large_string`、`large_binary` 或 `double`，导致 `DataCheck_MNBVC` 报类型不匹配）。

---

## 二、以当前邮件为唯一标识的 `实体ID` 与 JSONL 双向关联设计

### 为什么不能直接用论坛 `ID` 做主键？

论坛 JSONL 的顶层 `ID` 是会话归并后的自增整数（`1, 2, 3...`），重跑或合并多批次数据时会发生 **ID 漂移**；且同一封邮件可能同时携带多个多页文档附件（如 2 个 PDF），若多个附件共用同一个 `实体ID`，它们的 `页ID=1, 2...` 会互相冲突。

因此采用 **“邮件稳定标识 `邮件ID` + 层级 `实体ID`”** 机制：

### 1. 生成当前邮件的唯一标识 `邮件ID`（`mail_id`）

`邮件ID` 完全由**当前物理邮件自身信息**确定性生成，不受重跑顺序或会话合并结果影响：

```python
import hashlib

# EML 输入先按 references/eml.md 消解冲突，message_id 传入消解后的键。
def make_mail_id(source: str, src_rel_path: str,
                 message_id: str = "", sender: str = "",
                 date_str: str = "", subject: str = "") -> str:
    """生成稳定、纯 ASCII、无路径分隔符的邮件唯一标识。
    - 有 RFC Message-ID（.eml / mbox 等）时优先基于 (source, message_id) 哈希；
    - 无 Message-ID（HTML 导出等）时基于当前邮件定位与头信息 (source, src_rel_path, sender, date_str, subject) 哈希。
    """
    if message_id.strip():
        raw = f"{source}|mid|{message_id.strip().lower()}"
    else:
        norm_path = src_rel_path.replace("\\", "/").strip()
        raw = f"{source}|mail|{norm_path}|{sender.strip().lower()}|{date_str.strip()}|{subject.strip()}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    safe_src = "".join(c if (c.isalnum() or c in "-_") else "_" for c in source)[:32] or "mail"
    return f"{safe_src}_{digest}"
```

### 2. 层级 `实体ID` 命名规则（前缀即邮件标识）

| 多模态来源 | `实体ID` 格式 | `页ID` 语义 | `块ID` 语义 |
|---|---|---|---|
| 当前邮件正文本身 + 正文内嵌媒体（图片等） | `{mail_id}#inline` | 恒为 `0` | 按正文段落与内嵌图出现顺序 `0, 1, 2...` |
| 当前邮件的第 `k` 个附件（`k = 1, 2, ...`） | `{mail_id}#att{k}` | 分页文档填 `1..P`；表格填 sheet 号 `1..S`；单图/音频填 `0` | 该附件内块序 `0, 1, 2...` |
| 压缩包/嵌套邮件附件内展开的第 `m` 个子文件 | `{mail_id}#att{k}_{m}` | 同上 | 同上 |

**核心收益**：
1. **前缀反查零成本**：任意 Parquet 行取 `实体ID.split("#")[0]` 即得所属 `邮件ID`；
2. **一封邮件带多个多页附件不撞页**：`{mail_id}#att1` 与 `{mail_id}#att2` 各自独立维护 `页ID = 1..P`；
3. **同一文件多次转发仍按当前邮件独立标识**：转发邮件 A 与 B 各自拥有 `{mail_id_A}#att1` 和 `{mail_id_B}#att1`，同时双方 `扩展字段.附件md5` 相同，下游既能精确回溯每一封邮件语境，也能按 `附件md5` 自行去重。

### 3. JSONL ↔ Parquet 双向关联字段

- **论坛 JSONL 侧**（写入对应物理邮件楼层的 `回复[].扩展字段`）：
  ```json
  {
    "邮件ID": "mail_archive_a1b2c3d4e5f60718",
    "源文件": "Sent!11/1 (65).html",
    "多模态实体": [
      {
        "实体ID": "mail_archive_a1b2c3d4e5f60718#att1",
        "类别": "attachment",
        "文件名": "Ashkenazi_letter.pdf",
        "路径": "Sent!11/1 (65)_files/Ashkenazi_letter.pdf",
        "类型": "pdf",
        "md5": "d41d8cd98f00b204e9800998ecf8427e"
      }
    ]
  }
  ```
  - 纯文本邮件（无内嵌图、无附件）可保留 `"邮件ID"` 并将 `"多模态实体"` 省略或置为 `[]`；
  - 虚拟引用楼层（从正文引用块抢救、无独立物理邮件文件）不单独生成 `多模态实体`。

- **多模态 Parquet 侧**（写入每行 `扩展字段` JSON 字符串）：
  ```json
  {
    "邮件ID": "mail_archive_a1b2c3d4e5f60718",
    "来源": "mail_archive",
    "源文件": "Sent!11/1 (65).html",
    "发件人": "Gabi <gabi.ashkenazi@gmail.com>",
    "收件人": ["Itay A <itay_ashkenazi@walla.com>"],
    "发送时间": "20110721 23:51:13",
    "主题": "[panmaz] ...",
    "类别": "attachment",
    "附件名": "Ashkenazi_letter.pdf",
    "附件路径": "Sent!11/1 (65)_files/Ashkenazi_letter.pdf",
    "附件类型": "pdf",
    "附件md5": "d41d8cd98f00b204e9800998ecf8427e",
    "forum_id": 102,
    "楼ID": "2"
  }
  ```
  - **稳定主键为 `邮件ID` + `实体ID`**；`forum_id` 与 `楼ID` 作为当次批次的便捷辅助索引（重跑后以 `邮件ID` 为准）。

---

## 三、附件类型路由与降级策略（包含但不限于）

不同数据源的邮件附件形态多样，**包含但不限于**：PDF、Word、演示文稿、电子表格、图片、音频、视频、网页/电子书/纯文本、压缩包、嵌套邮件、日程/名片以及其他二进制文件。转换器应**按内容模态能力路由**，而非写死少数扩展名：

| 模态类别 | 典型格式（**包含但不限于**） | Parquet 映射规则 |
|---|---|---|
| **图片类** | `.jpg`/`.jpeg`/`.png`/`.gif`/`.bmp`/`.webp`/`.tif`/`.tiff`/`.heic`/`.svg` 等（含正文内嵌图） | 原始字节写入 `图片`（矢量/特殊格式可先栅格化为 PNG/JPEG）；可选 OCR 写入 `OCR文本`；`文本=None`、`页ID=0`、`块类型="图片"` |
| **分页文档 / 演示类** | `.pdf`、`.doc`/`.docx`/`.rtf`/`.odt`、`.ppt`/`.pptx`/`.pps`/`.ppsx`/`.odp`/`.key`、`.epub` 等 | 按页拆分（`页ID=1..P`）：每页渲染图写入 `图片`，原生可提取文字写入 `文本`（扫描件可选 OCR 写入 `OCR文本`），`块类型="图文"`（仅有图无原生文字时 `"图片"`，仅抽文字时 `"文本"`） |
| **表格 / 结构化文本类** | `.xls`/`.xlsx`/`.ods`/`.csv`/`.tsv`、`.txt`/`.md`/`.html`/`.xml`/`.json`、`.ics`/`.vcf` 等 | 表格按 sheet 拆行（`页ID=1..S`，`扩展字段` 记 `sheet_name`）转为 Markdown/CSV 写入 `文本`（`块类型="表格"`）；纯文本/HTML 清洗后写入 `文本`（`页ID=0`，`块类型="文本"`）；若同步渲染页面图也可一并填 `图片` |
| **音频类** | `.mp3`/`.wav`/`.m4a`/`.aac`/`.ogg`/`.flac`/`.amr`/`.wma` 等 | 原始字节写入 `音频`；可选语音转写写入 `STT文本`；`页ID=0`、`块类型="音频"` |
| **视频类** | `.mp4`/`.mov`/`.avi`/`.mkv`/`.webm` 等 | 视任务能力：抽关键帧进 `图片` + 抽音轨进 `音频`（`页ID` 记片段/帧序号）；超出当前产线能力时走下方降级策略 |
| **容器 / 嵌套类** | `.zip`/`.rar`/`.7z`/`.tar.gz`、嵌套 `.eml`/`.msg` 等 | 安全展开（须设最大展开体积、文件数与嵌套深度上限防 zip bomb），子文件递归套用上表并命名为 `{mail_id}#att{k}_{m}`；不展开时走下方降级策略 |
| **噪声图与不可解析附件（过滤 / 降级）** | 导出工具自动生成的类型图标（如 `img_pdf.png`/`img_doc.png`/`img_xls.png`/`img_pptx.png`）、1×1 追踪像素、Word VML 重复回退图；加密/损坏/专有二进制（`.exe`/`.bin`/`.dwg` 等） | 1. **噪声图/导出图标**：直接过滤，不入库、不写入 `多模态实体`；<br>2. **不可解析或暂不支持的附件**：**不编造、不丢溯源**——不写空壳脏行进 Parquet，在 JSONL `多模态实体`（或产线跳过清单）中保留 `文件名`/`类型`/`md5` 并标明 `"状态": "skipped"` 与 `"原因"` |

---

## 四、Parquet 写出参考骨架（显式 Schema + 512MB 分卷）

```python
import pyarrow as pa
import pyarrow.parquet as pq
from pathlib import Path

MULTIMODAL_SCHEMA = pa.schema([
    pa.field("实体ID", pa.string()),
    pa.field("块ID", pa.int64()),
    pa.field("时间", pa.string()),
    pa.field("扩展字段", pa.string()),
    pa.field("文本", pa.string()),
    pa.field("图片", pa.binary()),
    pa.field("OCR文本", pa.string()),
    pa.field("音频", pa.binary()),
    pa.field("STT文本", pa.string()),
    pa.field("块类型", pa.string()),
    pa.field("md5", pa.string()),
    pa.field("页ID", pa.int64()),
])

class SizeLimitedParquetWriter:
    """按体积上限（< 512MB）自动分卷写出 MNBVC 多模态 Parquet。"""
    def __init__(self, output_dir, stem="mail_mm", max_mb=450, row_group_rows=2000):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.stem = stem
        self.max_bytes = int(max_mb * (1 << 20))
        self.row_group_rows = row_group_rows
        self.buf, self.buf_bytes = [], 0
        self.file_idx, self.writer, self.cur_path = 0, None, None

    def _open_next(self):
        if self.writer is not None:
            self.writer.close()
        self.cur_path = self.output_dir / f"{self.stem}_{self.file_idx:06d}.parquet"
        self.file_idx += 1
        self.writer = pq.ParquetWriter(self.cur_path, MULTIMODAL_SCHEMA, compression="snappy")

    def write_row(self, row: dict):
        self.buf.append(row)
        self.buf_bytes += (
            len(row.get("图片") or b"")
            + len(row.get("音频") or b"")
            + len((row.get("文本") or "").encode("utf-8"))
        )
        if len(self.buf) >= self.row_group_rows or self.buf_bytes >= 64 * (1 << 20):
            self.flush()

    def flush(self):
        if not self.buf:
            return
        if self.writer is None:
            self._open_next()
        elif self.cur_path.exists() and self.cur_path.stat().st_size + self.buf_bytes >= self.max_bytes:
            self._open_next()
        cols = {f.name: [r.get(f.name) for r in self.buf] for f in MULTIMODAL_SCHEMA}
        self.writer.write_table(pa.Table.from_pydict(cols, schema=MULTIMODAL_SCHEMA))
        self.buf.clear()
        self.buf_bytes = 0

    def close(self):
        self.flush()
        if self.writer is not None:
            self.writer.close()
            self.writer = None
```

---

## 五、校验命令

```bash
# 1. 使用 DataCheck_MNBVC 校验多模态 Parquet（必须传 --use_pyarrow）
python <DataCheck_MNBVC路径>/check_data.py --dataset <parquet输出目录> --use_pyarrow

# 2. 使用本 skill 校验脚本联合校验论坛 JSONL 与多模态 Parquet（12 表头 + 实体ID 双向对齐）
python scripts/check_corpus.py <forum_jsonl目录> --parquet <parquet输出目录>
```
