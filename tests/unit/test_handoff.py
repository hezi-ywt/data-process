import csv
import hashlib
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow.parquet as pq
from PIL import Image

from data_process.handoff import pack, verify
from data_process.manifest import ORIGINAL, check, read_manifest, scan, write_csv


class HandoffTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.batch = Path(tmp.name) / "valley-r1"
        self.dest = Path(tmp.name) / "out"
        self.images = self.batch / "images"
        self.images.mkdir(parents=True)
        self.pic = self.images / "中文.png"
        Image.new("RGBA", (20, 30), (50, 35, 25, 80)).save(self.pic)

    def test_originals_and_update(self):
        scan(self.batch)
        with self.assertRaises(FileExistsError):
            scan(self.batch)
        self.assertEqual(len(check(self.batch)), 1)
        self.pic.write_bytes(b"new file")
        with self.assertRaisesRegex(ValueError, "orig_md5"):
            check(self.batch)
        self.pic.rename(self.images / "changed.png")
        with self.assertRaisesRegex(ValueError, "找不到"):
            check(self.batch)

    def test_one_image_multiple_sources(self):
        shutil.copyfile(self.pic, self.images / "second.png")
        rows = [dict(path="images/中文.png", origin="pixiv", post_id="00801", seq=0, page_count=3),
                dict(path="images/中文.png", origin="danbooru", post_id="520"),
                dict(path="images/second.png", origin="manual", note="人工整理")]
        write_csv(self.batch / "sources.csv", ORIGINAL, rows)
        result = pack(self.batch, self.dest)
        self.assertEqual((result["input_files"], result["unique_images"], result["source_rows"]), (2, 1, 3))
        self.assertEqual(verify(self.dest), result)
        text = (self.dest / "mapping.csv").read_text(encoding="utf-8-sig")
        self.assertIn("人工整理", text)
        self.assertNotIn(str(self.batch), text)
        sources = pq.read_table(self.dest / "store/sources/part-000000.parquet").to_pylist()
        self.assertEqual(sources[0]["post_id"], "00801")
        self.assertEqual(sources[0]["seq"], 0)
        self.assertIsNone(sources[1]["seq"])
        self.assertEqual(sources[2]["uri"], "images/second.png")
        self.assertEqual(len(sources[2]["orig_md5"]), 16)
        (self.dest / "mapping.csv").write_text("changed", encoding="utf-8")
        with self.assertRaises(ValueError):
            verify(self.dest)

    def test_reject_bad_page_or_duplicate(self):
        r = dict(path="images/中文.png", origin="pixiv", post_id="8")
        for seq, count in [(1, 1), (3, 3), (-1, 2), ("", 3), (0, ""), (0, 33000)]:
            with self.subTest(seq=seq, count=count), TemporaryDirectory() as tmp:
                file = Path(tmp) / "test.csv"
                write_csv(file, ORIGINAL, [dict(r, seq=seq, page_count=count)])
                with self.assertRaises(ValueError):
                    read_manifest(file)
        for i, rows in enumerate([[r, r], [r, dict(r, path="images/x.jpg")],
                                  [dict(r, uri="https://example.org/?token=secret")],
                                  [dict(r, uri="../file")], [dict(r, note="=A1")]]):
            file = self.batch / f"bad-{i}.csv"
            write_csv(file, ORIGINAL, rows)
            with self.assertRaises(ValueError):
                read_manifest(file)

    def test_no_success_receipt_for_bad_media(self):
        (self.images / "broken.jpg").write_bytes(b"not an image")
        scan(self.batch)
        with self.assertRaisesRegex(ValueError, "failures.csv"):
            pack(self.batch, self.dest)
        self.assertIn("broken.jpg", (self.dest / "failures.csv").read_text(encoding="utf-8-sig"))
        self.assertFalse((self.dest / "receipt.json").exists())
        self.assertFalse((self.dest / "store/inventory.parquet").exists())

    def test_review_animation(self):
        Image.new("RGB", (40, 30), "red").save(
            self.images / "test.gif", save_all=True, append_images=[Image.new("RGB", (40, 30), "blue")])
        scan(self.batch)
        self.assertEqual(pack(self.batch, self.dest)["review_files"], 1)
        self.assertIn("animation_first_frame", (self.dest / "review.csv").read_text(encoding="utf-8-sig"))

    def test_changed_mapping_with_updated_checksum(self):
        scan(self.batch)
        pack(self.batch, self.dest)
        mapping = self.dest / "mapping.csv"
        mapping.write_bytes(mapping.read_bytes().replace(b"manual", b"other"))
        path = self.dest / "receipt.json"
        receipt = json.loads(path.read_text(encoding="utf8"))
        receipt["checksums"]["mapping.csv"] = hashlib.sha256(mapping.read_bytes()).hexdigest()
        path.write_text(json.dumps(receipt), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "来源和成品编号"):
            verify(self.dest)

    def test_examples(self):
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(len(read_manifest(root / "examples/sources.csv")), 3)
        self.assertEqual(len(read_manifest(root / "examples/links.csv", links=True)), 1)
        for name in ["sources", "links"]:
            with (root / "templates" / (name + ".csv")).open(encoding="utf-8-sig") as f:
                self.assertEqual(len(list(csv.reader(f))), 1)
