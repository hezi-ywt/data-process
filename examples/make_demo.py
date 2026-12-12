"""Create local color swatches with fictional IDs matching the manual example."""
import argparse
from pathlib import Path

from PIL import Image

from data_process.manifest import read_manifest, save_manifest


def create(batch: Path):
    batch.mkdir(parents=True, exist_ok=False)
    images = batch / "images"
    (images / "山谷").mkdir(parents=True)
    Image.new("RGB", (20, 40), "red").save(images / "山谷/01.png")
    Image.new("RGBA", (29, 42), (15, 35, 140, 189)).save(images / "山谷/03.png")
    Image.new("RGB", (33, 41), "blue").save(images / "夜景.jpg")
    groups = read_manifest(Path(__file__).with_name("sources.csv"))
    save_manifest(batch / "sources.parquet", (row for rows in groups.values() for row in rows))
    print(f"已生成模拟批次 {batch}，共 3 个纯色图文件、4 行来源。请勿作为真实数据提交。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    try:
        create(parser.parse_args().batch)
    except FileExistsError:
        parser.error("目标已存在，请换一个新目录")
