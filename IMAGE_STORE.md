# Image Store 图片存储规范

**拿到一套图库，先看 `store.json`，再看 `index/`。** 前者告诉你这是什么库，后者告诉你每张图在哪个包里、从哪个字节开始读。要查出处就拿图的 `img_sha256` 去查 `sources/`，一张图可以查到多行。

本文说明 `image-store-v1` 磁盘格式，对照 imgstore 0.5.0 与 data-process 1.1.0 的实际输出。只交原件、已有索引或新增出处，按 [图片交接指南](HANDOFF.md) 操作即可。接入已有图库、编写读写程序或复核交付包时再看下文。

## 交付包和图库怎么区分？

```text
delivery-r1/
├─ receipt.json       整批交付单
├─ mapping.parquet    原路径、成品编号、处理情况
├─ review.parquet     有待复核项才生成
└─ store/             图库从这里开始
   ├─ store.json
   ├─ inventory.parquet
   ├─ blocklist.parquet
   ├─ images/shard-000000.tar
   ├─ index/shard-000000.parquet
   ├─ sources/part-000000.parquet
   └─ posts/part-000000.parquet
```

**图 1　交付包外层用于交接，内层用于存图。** 用本工具打的包请交整个 `delivery-r1/`。已有独立图库可以直接交库根目录和说明，不用补造外层交付单。下文路径均相对图库根目录，根目录名称可以自定。

| 位置 | 一条记录代表什么 |
| --- | --- |
| `store.json` | 一座库。记录格式、版本、图片和分片数量。 |
| `inventory.parquet` | 一个受管文件。用它检查文件有没有少、有没有变。 |
| `blocklist.parquet` | 一条撤下记录。新库也要有这张表，可以为空。 |
| `images/` | 一个 TAR 存多张图。每个普通成员对应一份编码后的图片字节。 |
| `index/` | 每张唯一图一行，记录物理位置、尺寸和各类哈希。 |
| `sources/` | 每个出处一行。保留原站、作品号、页号、链接和原件 MD5。 |
| `posts/` | 可选。用站点和作品号找作品信息，包括总页数、标签和作者。 |

前六项构成基础结构。通用库允许 `sources/` 只有一张零行的标准表。**本工具打包时每张图至少保留一行来源**，未知来源用 `manual` 和原相对路径。遇到站点与作品号齐全的行时会生成 `posts/`。

## 怎样从一张图找到全部出处？

用仓库里的三张纯色示例图来看。`01.png` 在两个站点有记录，`03.png` 是同一组作品的第 3 页，`夜景.jpg` 只有人工整理路径。示例编号和来源均为虚构数据。

```text
原路径  images/山谷/01.png
  ↓  在 mapping 查到成品编号
成品图  img_sha256 = A
  ├─ index 行 0 → TAR 中的第 1 张图
  └─ sources 中的两行
     ├─ pixiv / 00801 / 页号 0
     └─ danbooru / 520 / 单图
```

**图 2　先定位图，再用图的编号查出处。** A、B、C 仅为示意，落盘时用完整的 32 字节编号。`origin` 和 `post_id` 两列一起关联作品表，避免把不同网站的同号帖子混起来。

| 成品图 | 来源表中的一行 | 在作品表中查到 |
| --- | --- | --- |
| A | pixiv · `00801` · `seq=0` | 共 3 页 |
| A | danbooru · `520` · 单图 | 总页数未知 |
| B | pixiv · `00801` · `seq=2` | 同一作品，共 3 页 |
| C | manual · `images/夜景.jpg` | 无对应帖子 |

这批共 **3 张唯一图、4 行来源、2 行作品**。遇到多页作品保留原页序，页号从 0 开始。只挑了第 1、3 页也保留 `0`、`2`，总页数为 `3`。单图的 `seq` 留空。作品号按文本保存，`00801` 的前导零要保留。

**以后找到 C 的出处怎么办？** 先核实成品编号，再按 [只补来源的交法](HANDOFF.md#只补来源怎么交) 提交。接收方可以在库里追加一份 `sources/part-*.parquet`，有新作品时追加作品记录，同步更新盘点表。原图和原有来源保留。已交付的包保持原样，避免原校验值失效。

imgstore 0.5.0 用 `img_sha256`、`origin`、`post_id`、`seq`、`uri` 五项一起识别重复来源。本工具按批内成品字节去重，保留通过清单检查的各条来源。跨批重复、冲突和纠错由接收方查库确认。

## 哪些文件按行对齐，哪些按编号查？

文件名中的 `000000` 是从 0 开始的六位编号。只看文件名前缀就能判断怎么读。

```text
按行对齐 · shard-000000
  主图 TAR 的第 k 个成员
  ├─ index 的第 k 行
  ├─ 同号缩略图的第 k 个成员
  ├─ 同号向量矩阵的第 k 行
  └─ 同号逐图特征的第 k 行

按键查找 · part-000000
  sources   → 用 img_sha256 查出处
  posts     → 用 origin 和 post_id 查作品
  captions  → 用 img_sha256 查描述
```

**图 3　`shard-` 同号同行，`part-` 按键关联。** `k` 从 0 开始，每个新分片重新计数。一个主图包有 800 张图，配套向量就有 800 行。它可以有 1,100 条来源，分散在多个 `part` 文件里。查来源要覆盖所有相关 `part`。

### 缩略图、向量、标签和描述放哪里？

```text
store/
├─ thumbs/
│  ├─ shard-000000.tar
│  └─ shard-000000.parquet
├─ embeddings/<模型版本>/
│  ├─ meta.json
│  └─ shard-000000.npy
├─ features/<特征版本>/
│  ├─ meta.json
│  ├─ vocab.parquet
│  └─ shard-000000.parquet
└─ captions/<描述批次>/
   ├─ meta.json
   └─ part-000000.parquet
```

这些层按需提供。当前 `data-process pack` 不生成它们。已有图库请整层保留。交付包生成后才拿到的附加资料，请放在包旁边并说明关联方式，由接收方挂载和更新盘点表。

- **缩略图**与主图逐张对齐。用 `img_sha256` 找原图，用 `thumb_sha256` 核缩略图本身。
- **向量**每个模型版本一个目录。每个 NPY 是形状为 `(M, D)` 的数值矩阵，`M` 是同号主图数量，`D` 是维度。`meta.json` 记录模型和权重版本、预处理、维度、数据类型与归一化方式。可用 float16，读取时以实际类型为准。只算了部分图片时，另附覆盖清单和关联键，避免把短矩阵误当作整片向量。
- **标签、分数、聚类或概念关系**按用途分目录。全量逐图表保留 `member_idx` 和 `img_sha256`，顺序与主图一致。只覆盖部分图片或每图有多条关系时用带 `img_sha256` 的 `part-*.parquet`。使用数字标签时附词表和版本，`vocab.parquet` 按需提供。
- **描述**按批次分目录，用 `meta.json` 记录生成方式、模型或人工标注版本。每条描述各占一行，同一张图可以有多个语言、用途或版本。

## 怎样写入和读取主图包？

### 图片身份与文件名

`img_sha256` 对入库的完整编码文件计算。通用库可以原样归档 `webp`、`png`、`jpg`、`avif`、`gif`、`bmp`、`tiff`。格式按文件实际内容判断，JPEG 和 TIFF 的后缀统一用 `jpg` 和 `tiff`。默认拒绝多帧，显式选择 `first_frame` 后按首帧解释。

本工具先把原件处理成单帧 `standard-webp-4k`，再对生成的 WebP 计算编号。动画只取第一帧并标记复核。`orig_md5` 永远指向转码前的原件。两份文件重编码后即使看起来很像，也要分别核对这两个值。

### TAR 的字节布局

每片是无压缩 POSIX `ustar`。文件名为 `<64 位小写十六进制 img_sha256>.<img_format>`，扁平存放，不带子目录、PAX 扩展或 GNU 长文件名头。禁止再把整片压成 `.tar.gz` 或 `.tar.zst`，否则原有偏移无法直接使用。

```text
offset - 512       512 字节成员头
offset             图片正文的第一个字节
offset + size      正文结束，补零到 512 的倍数
下一成员头         或包尾的两个全零块
```

**图 4　从索引直接读一张图。** 第一张图的 `offset` 为 512。正文只读 `size` 个字节。先核对前方包头的文件名与声明长度，再重算正文的 SHA-256。

- 成员为普通文件，`mode=0644`，`uid=gid=mtime=0`，用户和组名为空。头中 `[0,100)` 是文件名，`[124,136)` 是八进制长度，`[148,156)` 是校验和，计算时先把该字段当成 8 个空格。`[257,265)` 存放 `ustar\0` 和版本 `00`。
- 最后一个成员补齐后，追加 1,024 字节全零，再补到 10,240 字节的整数倍。默认每片最多 10,000 张，目标上限 3,000,000,000 字节。本工具写入前把包头、补齐、包尾都计入上限。
- 分片封口后，新增图片写到新编号。主图和同号索引成对交付。撤下记录按后文处理。

## 程序对接要读哪些字段？

### 库信息 store.json

| 字段 | 约定 |
| --- | --- |
| `spec`、`store_id` | 格式固定为 `image-store-v1`。库标识用于区分不同图库。 |
| `encode_profile`、`multiframe_policy` | 记录编码规格及多帧策略。原样归档可用空的编码规格。 |
| `canonical_pixel_prefix_hex` | 像素哈希的前缀字节，以十六进制存储。同一库保持不变。 |
| `created_at`、`updated_at`、`notes` | 创建时间、更新时间和说明。时间使用带时区的 ISO 8601 文本。 |
| `total_unique_images`、`total_shards` | 唯一图数和主图分片数。两者都能从索引复核。 |
| 写入程序和版本 | imgstore 使用 `imgstore_version`。本工具使用 `writer`、`writer_version`、`compatible_with`，另写 `total_sources`。兼容版本说明能用什么读取。 |

### Parquet 表怎么读？

以下各表按实际列顺序列出。**类型后带 `?` 表示值可为 null，列仍要保留。** `text` 代表 Arrow `large_string`，`text[]` 代表 `large_list<large_string>`。`utc` 代表 `timestamp[s, UTC]`，写入 Parquet 再读回时可能显示为毫秒。哈希按固定长度二进制存放，关闭二进制列字典编码。文件名或人工输入中才使用十六进制文本。

### 盘点表 · `inventory.parquet`

| 列名 | 类型 | 内容 |
| --- | --- | --- |
| `rel_path` | `text` | 相对库根目录的路径，用 / 分隔，表内唯一 |
| `layer` | `text` | 数据层名，例如 images、index、blocklist |
| `bytes` | `int64` | 整个文件的字节数 |
| `file_sha256` | `binary(32)` | 整个文件的 SHA-256 |

通用写入器按 `rel_path` 升序排列，最后原子更新盘点表。本工具 1.1.0 按文件生成顺序写入，读取时请按路径查找。盘点范围含 `blocklist.parquet` 和八个数据目录中的文件，包括层内的 `meta.json` 和词表。跳过以点开头或以 `.tmp` 结尾的文件，根目录 `store.json`、盘点表自身、锁和缓存不列入。交付包的 `receipt.json` 另行校验 `store.json` 和盘点表。

### 主图索引 · `index/shard-NNNNNN.parquet`

| 列名 | 类型 | 内容 |
| --- | --- | --- |
| `member_idx` | `int32` | 本片内连续的行号，从 0 开始 |
| `img_sha256` | `binary(32)` | 主图编码字节的 SHA-256，全库唯一 |
| `img_format` | `text` | 与成员后缀一致的小写格式名 |
| `encode_profile` | `text?` | 这张图采用的编码规格 |
| `offset` | `int64` | 正文起点，至少 512 且为 512 的倍数 |
| `size` | `int32` | 图片正文长度，单位为字节，必须为正 |
| `width` | `int32` | 按 EXIF 转正后的宽度 |
| `height` | `int32` | 按 EXIF 转正后的高度 |
| `has_alpha` | `bool` | 是否有透明通道或调色板透明信息 |
| `decode_truncated` | `bool` | 原件解码时是否截断，历史值须保留 |
| `pixel_sha256` | `binary(32)?` | 规范化 RGBA 像素哈希 |
| `phash` | `uint64?` | 感知哈希，用于查找相似候选 |
| `dhash` | `uint64?` | 差分哈希，用于查找相似候选 |

本工具严格解码，成品的 `decode_truncated` 为 false，后三个可选哈希未计算时留空。历史截断图不进入训练集。

### 来源表 · `sources/part-NNNNNN.parquet`

| 列名 | 类型 | 内容 |
| --- | --- | --- |
| `img_sha256` | `binary(32)` | 关联主图索引 |
| `origin` | `text?` | 来源站点或 manual |
| `post_id` | `text?` | 原站作品号，保留原字符串 |
| `seq` | `int32?` | 作品中的页号、序号或帧号 |
| `uri` | `text?` | 公开作品页、原包成员名或相对路径 |
| `orig_md5` | `binary(16)?` | 转码前原文件的 MD5 |

这是库内六列表。提交前的 `sources.parquet` 用 `path` 找原件。入库后，原路径和备注可在交付包的 `mapping.parquet` 回查，作品总页数放在 `posts/`。两份来源表不能直接互换。

### 作品表 · `posts/part-NNNNNN.parquet`

| 列名 | 类型 | 内容 |
| --- | --- | --- |
| `origin` | `text` | 来源站点 |
| `post_id` | `text` | 与站点合起来标识作品 |
| `title` | `text?` | 标题 |
| `artists` | `text[]?` | 作者列表 |
| `tags_copyright` | `text[]?` | 作品或系列标签 |
| `tags_character` | `text[]?` | 角色标签 |
| `tags_general` | `text[]?` | 常规标签 |
| `tags_meta` | `text[]?` | 元信息标签 |
| `tags_raw` | `text[]?` | 原始标签 |
| `rating` | `int8` | 0、1、2、3 对应 g、s、q、e，未知为 -1 |
| `rating_raw` | `text?` | 原站分级原文 |
| `score` | `int64?` | 原站分数 |
| `fav_count` | `int64?` | 收藏数 |
| `page_count` | `int16?` | 原作总张数，未知留空，已知时为正 |
| `parent_id` | `text?` | 父作品号 |
| `created_at` | `utc?` | 原站发布时间 |
| `fetched_at` | `utc?` | 采集时间 |

本工具为每个站点和作品号组合写一行，填入已知总页数，分级为 -1。原索引里额外的作者、标签或评分不会自动导入，交接时请保留原索引。

### 撤下表 · `blocklist.parquet`

| 列名 | 类型 | 内容 |
| --- | --- | --- |
| `img_sha256` | `binary(32)?` | 对应的主图编号 |
| `pixel_sha256` | `binary(32)?` | 已知的规范化像素哈希 |
| `orig_md5` | `binary(16)?` | 已知的原件 MD5 |
| `phash` | `uint64?` | 供进一步核对的感知哈希 |
| `reason` | `text` | 撤下原因 |
| `blocked_at` | `utc` | 登记时间 |

读取和导出前先检查撤下记录。已撤下成员可用 64 个零加 `.tombstone` 作为包头文件名，保留原长度，正文清零，其他成员偏移不变。收到此类库时保留原记录，由库维护方核查相关副本。新交付包的空表只反映本包状态。

### 缩略图索引 · `thumbs/shard-NNNNNN.parquet`

| 列名 | 类型 | 内容 |
| --- | --- | --- |
| `member_idx` | `int32` | 与主图同号同行 |
| `img_sha256` | `binary(32)` | 关联主图 |
| `thumb_format` | `text` | 缩略图格式 |
| `offset` | `int64` | 缩略图在对应缩略图包中的正文起点 |
| `size` | `int32` | 缩略图正文字节数 |
| `width` | `int32` | 缩略图宽度 |
| `height` | `int32` | 缩略图高度 |
| `thumb_sha256` | `binary(32)` | 缩略图编码字节的 SHA-256 |

### 描述表 · `captions/<批次>/part-NNNNNN.parquet`

| 列名 | 类型 | 内容 |
| --- | --- | --- |
| `img_sha256` | `binary(32)` | 关联主图 |
| `lang` | `text` | 语言，例如 zh 或 en |
| `kind` | `text` | 描述类型，例如 short 或 long |
| `variant` | `int16` | 同类型版本序号，从 0 开始 |
| `text` | `text` | 描述正文 |

### 可选的像素哈希怎样算？

只做文件去重时，使用 `img_sha256` 即可。比较不同编码的像素时，要先确认像素哈希采用相同的前缀和解码约定。前缀存在时把 `canonical_pixel_prefix_hex` 解码为字节。旧库缺少此字段时，默认前缀为 `b"anime-data-process:canonical-rgba-v1\0"`，末字节为零。

按库内多帧策略选择画面，按 EXIF 转正，转为 8 位 RGBA。这里不做 ICC 色域转换。完全透明的像素将 RGB 三个值清零。依次向 SHA-256 输入前缀字节、宽高各一个无符号 32 位大端整数、按行连续排列的 RGBA 字节。

兼容旧算法时，16 位单通道最大值超过 255 就取高字节，否则保留低字节。32 位整数模式最大值 `m` 超过 255 时使用 `值 × 255 // m`，否则保留原值。浮点模式在 `m > 1` 时乘 `255 / m`，否则乘 255。结果截到 0 至 255 并转为 8 位。`phash` 和 `dhash` 只用于寻找相似候选，不能单独决定合并。

## 拿到文件后怎么验？

### 收到本工具的完整交付包

安装方式见 [批量处理](HANDOFF.md#批量处理怎么跑)。在工具根目录运行下面的命令，路径指向含 `receipt.json` 的那一层。

```bash
data-process verify ../delivery-r1
```

想亲自对一遍字段，可以在两个新目录里复现上面的模拟批次。先运行下面三行，再在同一工作目录用 Python 运行后面的读取示例。

```bash
python examples/make_demo.py ../store-demo
data-process pack ../store-demo ../store-out
data-process verify ../store-out
```

```python
from pathlib import Path
from hashlib import sha256
import pyarrow.parquet as pq

root = Path("../store-out/store")
def read(path):
    return pq.ParquetFile(path).read().to_pylist()

rows = read(root / "index/shard-000000.parquet")
first = rows[0]
with (root / "images/shard-000000.tar").open("rb") as f:
    f.seek(first["offset"])
    data = f.read(first["size"])
assert sha256(data).digest() == first["img_sha256"]
links = [r for part in sorted((root / "sources").glob("part-*.parquet"))
         for r in read(part)]
for r in links:
    if r["img_sha256"] == first["img_sha256"]:
        print(r["origin"], r["post_id"], r["seq"])
```

应看到 `pixiv 00801 0` 和 `danbooru 520 None`。这里的 `None` 表示单图没有页号。这段示例只读模拟小批次的第一张图。大库请分批读取来源表，先检查撤下记录。

### 收到的是已有图库

`data-process verify` 只用于本工具生成的交付包。一般图库可能保存原始格式、带有非空撤下表或已经附上向量，不能据此要求重打包。接收方用兼容 `image-store-v1` 的读取程序逐项核对。

1. **对文件。** 核对格式和库标识，逐个核对盘点表中的路径、字节数和文件 SHA-256，检查有没有漏列的文件。主图 TAR 与同号索引要成对。
2. **对图片。** 检查分片内行号连续、全库图片编号唯一。按偏移核对每个成员的头和长度，再对正常成员重算图片 SHA-256。撤下图核对撤下表和占位状态。
3. **对出处。** 来源表里的图能在主图索引找到。有作品表时按站点和作品号核对页号及总页数。核查已知的原站编号和链接，缺失处单列。
4. **对附加层。** 同号缩略图和逐图特征检查行数及图片编号顺序。向量检查行数、维度、类型和生成时的行序依据。只看形状无法发现行被打乱。
5. **回执。** 分开报唯一图、来源、作品和待核对项。退回时给出库标识、相对路径、分片号、行号或图片编号。通过文件校验后仍需确认使用范围和撤下记录。

[返回图片交接指南](HANDOFF.md)　·　[查看本工具的写入与校验实现](src/data_process/shards.py)
