import csv
import hashlib
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from data_process.handoff import main, pack, verify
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
        table = pq.read_table(self.dest / "mapping.parquet")
        self.assertEqual(table.schema.field("img_sha256").type, pa.binary(32))
        self.assertEqual(table.schema.field("orig_md5").type, pa.binary(16))
        self.assertEqual(table.schema.field("seq").type, pa.int32())
        self.assertEqual(table.schema.field("page_count").type, pa.int16())
        self.assertEqual(table.to_pylist()[0]["post_id"], "00801")
        self.assertEqual(table.to_pylist()[0]["seq"], 0)
        self.assertFalse(list(self.dest.rglob("*.csv")))
        self.assertFalse((self.dest / "review.parquet").exists())
        self.assertFalse((self.dest / "failures.parquet").exists())
        text = str(table.to_pylist())
        self.assertIn("人工整理", text)
        self.assertNotIn(str(self.batch), text)
        sources = pq.read_table(self.dest / "store/sources/part-000000.parquet").to_pylist()
        self.assertEqual(sources[0]["post_id"], "00801")
        self.assertEqual(sources[0]["seq"], 0)
        self.assertIsNone(sources[1]["seq"])
        self.assertEqual(sources[2]["uri"], "images/second.png")
        self.assertEqual(len(sources[2]["orig_md5"]), 16)
        (self.dest / "mapping.parquet").write_text("changed", encoding="utf-8")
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
        with self.assertRaisesRegex(ValueError, "failures.parquet"):
            pack(self.batch, self.dest)
        self.assertEqual(pq.read_table(self.dest / "failures.parquet")["path"].to_pylist(), ["images/broken.jpg"])
        self.assertFalse(list(self.dest.rglob("*.csv")))
        with self.assertRaisesRegex(ValueError, "缺少 receipt"):
            verify(self.dest)
        self.assertFalse((self.dest / "receipt.json").exists())
        self.assertFalse((self.dest / "store/inventory.parquet").exists())

    def test_review_animation(self):
        Image.new("RGB", (40, 30), "red").save(
            self.images / "test.gif", save_all=True, append_images=[Image.new("RGB", (40, 30), "blue")])
        scan(self.batch)
        self.assertEqual(pack(self.batch, self.dest)["review_files"], 1)
        self.assertEqual(verify(self.dest)["review_files"], 1)
        path = self.dest / "review.parquet"
        self.assertIn("animation_first_frame", pq.read_table(path).to_pylist()[0]["issues"])
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "review.parquet"):
            verify(self.dest)

    def test_changed_mapping_with_updated_checksum(self):
        scan(self.batch)
        pack(self.batch, self.dest)
        mapping = self.dest / "mapping.parquet"
        before = pq.read_table(mapping)
        pq.write_table(before.set_column(1, "origin", pa.array(["other"], type=pa.large_string())), mapping)
        path = self.dest / "receipt.json"
        receipt = json.loads(path.read_text(encoding="utf8"))
        receipt["checksums"]["mapping.parquet"] = hashlib.sha256(mapping.read_bytes()).hexdigest()
        path.write_text(json.dumps(receipt), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "来源和成品编号"):
            verify(self.dest)

    def test_bad_path_even_when_uri_known(self):
        rows = [dict(path="images/中文.png", origin="example", uri="https://example.org/art")]
        write_csv(self.batch / "sources.csv", ORIGINAL, rows)
        pack(self.batch, self.dest)
        mapping = self.dest / "mapping.parquet"
        before = pq.read_table(mapping)
        path = self.dest / "receipt.json"
        receipt = json.loads(path.read_text(encoding="utf8"))
        for invalid in [None, "images/../private.png", "C:/example.png"]:
            bad = before.set_column(0, "path", pa.array([invalid], type=pa.large_string()))
            pq.write_table(bad, mapping)
            receipt["checksums"][mapping.name] = hashlib.sha256(mapping.read_bytes()).hexdigest()
            path.write_text(json.dumps(receipt), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "相对路径"):
                verify(self.dest)

    def test_links_export(self):
        root = Path(__file__).resolve().parents[2]
        src = root / "examples/links.csv"
        out = self.batch / "links.parquet"
        self.assertEqual(main(["check-links", str(src), "--out", str(out)]), 0)
        self.assertEqual(read_manifest(src, links=True), read_manifest(out, links=True))
        self.assertEqual(main(["check-links", str(out)]), 0)

    def test_parquet_pack(self):
        self.assertEqual(main(["scan", str(self.batch)]), 0)
        self.assertTrue((self.batch / "sources.parquet").is_file())
        result = pack(self.batch, self.dest)
        self.assertEqual(verify(self.dest), result)
        self.assertFalse(list(self.batch.parent.rglob("*.csv")))
        (self.dest / "failures.parquet").touch()
        with self.assertRaisesRegex(ValueError, "异常记录"):
            verify(self.dest)

    def test_examples(self):
        root = Path(__file__).resolve().parents[2]
        self.assertEqual(len(read_manifest(root / "examples/sources.csv")), 3)
        self.assertEqual(len(read_manifest(root / "examples/links.csv", links=True)), 1)
        for name in ["sources", "links"]:
            with (root / "templates" / (name + ".csv")).open(encoding="utf-8-sig") as f:
                self.assertEqual(len(list(csv.reader(f))), 1)
