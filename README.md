# data-process · 图片交接工具

**[图片交接指南](HANDOFF.md)**　·　**[Image Store 存储规范](IMAGE_STORE.md)**　·　[下载含两份规范的仓库 ZIP](https://github.com/hezi-ywt/data-process/archive/refs/heads/main.zip)

[单独下载人工填表页](https://github.com/hezi-ywt/data-process/releases/download/v1.1.0/HANDOFF.html)　·　[下载 v1.1.0 工具包](https://github.com/hezi-ywt/data-process/releases/download/v1.1.0/data-process-v1.1.0.zip)　·　[版本和校验值](https://github.com/hezi-ywt/data-process/releases/tag/v1.1.0)

同一份文件只交一次。知道几个出处就保留几条，暂时查不到就保留原路径。工具在本机运行。**实际图片、索引和交接资料请通过双方约定的渠道发送，别传到这个公开仓库。**

| 我手里有什么 | 我需要交什么 |
| --- | --- |
| 手工选的图 | `images/` 原件和一份 [人工清单](templates/sources.csv)。[离线网页](https://github.com/hezi-ywt/data-process/releases/download/v1.1.0/HANDOFF.html) 可以自动列出文件名，不用装 Python。[看填表示例](examples/sources.csv) |
| 图包和旧索引 | 原包、原索引、字段对应关系。保留作品号、页号和链接，省去重填。 |
| 之前交过图，这次找到新出处 | 接收方确认的图片编号和新增出处。手填用 [补来源表](templates/links.csv)，程序用 `links.parquet`。[看示例](examples/links.csv) |
| 需要批量转码的原件 | 交复验通过的整个输出目录。图片用 TAR，索引、来源和处理记录用 Parquet。 |

每批附一份 [交接说明](templates/delivery.txt)。收图方按 [指南最后一节](HANDOFF.md#收到了怎么验怎么回) 核对并回执。

## 接入已有图库

先看 [Image Store 存储规范](IMAGE_STORE.md)。文档用同一批示例图讲解怎么从 TAR 里读取一张图、查回全部出处，以及怎么关联向量、标签和描述。接收独立图库时请保留原分片和索引。

离线交接请下载上面的仓库 ZIP，解压并打开 `HANDOFF.html`，第 8 节是完整存储规范。v1.1.0 发布附件保留原版工具和填表页。

## 想先试跑一次？

下载工具包并解压，在含 `pyproject.toml` 的目录打开终端。用 Python 3.12 的独立环境，首次安装需要下载依赖。下面的命令会在工具目录旁边创建两个新文件夹，使用三张纯色测试图和虚构来源。

```bash
python -m pip install .
data-process --version
python examples/make_demo.py ../demo-r1
data-process check ../demo-r1
data-process pack ../demo-r1 ../demo-out
data-process verify ../demo-out
```

最后一条应显示

```text
包校验通过。批次 demo-r1，版本 1.1.0。原件 3 个，唯一图 3 张，来源 4 行，待复核原件 0 个。
```

第一张图有两处来源，因此多出一行。打开 `demo-out/receipt.json` 可以核对数量。**处理真实批次时跳过示例生成**，按 [批量处理步骤](HANDOFF.md#批量处理怎么跑) 准备自己的原件和清单。

## 从 v1.0.0 升级

- `scan` 默认写 `sources.parquet`。手工填表可以用离线网页或 `scan --manual`。同一批只有一份工作清单。
- `mapping.parquet` 保存原件到成品的对应关系。仅有待复核项时生成 `review.parquet`，转码失败时生成 `failures.parquet`。读取旧版报告的脚本请更新文件名和字段类型。
- `verify` 也能复验 v1.0.0 交付包，旧包保持原样。工具只做本地校验和批内精确去重，不连接数据库。

## 维护与适用范围

单机批量处理会在内存中保存来源和对照关系，大规模任务请拆批。支持 JPEG、PNG、WebP、AVIF、GIF、BMP、TIFF，实际解码能力取决于 Pillow。已有标准分片直接交接，避免重复有损转码。

[转码规格](src/data_process/processing/profiles.py) · [转码实现](src/data_process/processing/standard.py) · [清单校验](src/data_process/manifest.py) · [分片读写](src/data_process/shards.py) · [命令入口](src/data_process/handoff.py)

运行 `python -m unittest discover -s tests/unit -q` 做本地测试。更新交接指南、存储规范或模板后，安装 `markdown-it-py` 并运行 `python tools/render_guide.py` 同步离线网页。
