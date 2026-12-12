# data-process · 图片交接工具

**先看 [图片数据交付规范](HANDOFF.md)**。版本 `v1.0.0`。人工整理、已有索引、补来源、批量转码四种交法共用一套来源字段。

[下载离线规范和清单生成器](https://github.com/hezi-ywt/data-process/releases/download/v1.0.0/HANDOFF.html)　·　[下载 v1.0.0 完整包](https://github.com/hezi-ywt/data-process/releases/download/v1.0.0/data-process-v1.0.0.zip)　·　[版本说明与校验值](https://github.com/hezi-ywt/data-process/releases/tag/v1.0.0)

## 人工整理

只需下载上面的 `HANDOFF.html`，用浏览器打开即可。网页内含三份空白模板、两份填写示例和离线清单生成器。选择 `images` 目录后，页面会读取相对路径并生成可下载的 CSV，无需上传图片。

| 要做的事 | 文件 |
| --- | --- |
| 交原件与已知出处 | [原件清单](templates/sources.csv) · [填写示例](examples/sources.csv) |
| 给库内已有图追加出处 | [补来源表](templates/links.csv) · [填写示例](examples/links.csv) |
| 说明本批的用途、数量、例外和补交范围 | [交接说明](templates/delivery.txt) |

示例全部使用虚构数据。实际原件、索引和凭据请通过约定的交付渠道传递，勿发送至仓库或公开问题区。

## 批量处理

用 Python 3.12 在独立环境中安装。以下命令从工具根目录运行，原件放在相邻目录 `../valley-r1/images/`。

```bash
python -m pip install .
data-process --version
data-process scan ../valley-r1
```

打开 `../valley-r1/sources.csv` 补充已知出处。如果已经有符合格式的清单，直接开始核对。

```bash
data-process check ../valley-r1
data-process pack ../valley-r1 ../delivery-r1
data-process verify ../delivery-r1
```

演示批次包含 3 张测试图、4 行来源。按示例填写后，成功复验会显示以下结果。

```text
包校验通过。原件 3 个，唯一图 3 张，来源 4 行，待复核原件 0 个。
```

只补来源可以运行 `data-process check-links examples/links.csv` 试读示例，再换成自己的清单。此命令检查格式，库内是否存在和来源是否可靠需接收方核对。

## 适用范围

- 适合用单机处理分批交付的原件。收集路径、来源行和哈希需要内存，较大的数据集请按批次分开处理。
- 输入目录只放图片与子目录。扩展名支持 JPEG、PNG、WebP、AVIF、GIF、BMP 和 TIFF，能否解码取决于本机 Pillow 编解码器。已有标准分片原样交接。
- 输出新目录，保留原件。只在当前批次按成品字节去重，保留每条来源。查看 `review.csv` 和 `failures.csv` 处理例外。
- `verify` 适用于本版工具生成的交付包，检查传输完整性和分片关联。接收方仍需检查来源、撤下记录与用途限制。工具全程在本地处理，不连接服务或数据库。

## 维护

- [固定转码规格](src/data_process/processing/profiles.py) · [转码实现](src/data_process/processing/standard.py)
- [清单校验](src/data_process/manifest.py) · [分片写入与验证](src/data_process/shards.py) · [命令入口](src/data_process/handoff.py)
- 本地测试运行 `python -m unittest discover -s tests/unit -v`。测试按需生成纯色小图，无需下载数据集。
- 更新 `HANDOFF.md` 或模板后，安装 `markdown-it-py` 并执行 `python tools/render_guide.py`，同步离线 HTML。
