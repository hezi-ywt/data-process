"""Manifest compatibility tests using synthetic, local-only data."""
from contextlib import redirect_stderr
import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

from data_process.manifest import LINKS, ORIGINAL, check, read_manifest, save_manifest, scan, write_csv


class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.batch = Path(tmp.name)
        self.csv = self.batch / "sources.csv"
        self.parquet = self.batch / "sources.parquet"
        self.key = "images/灰.png"
        (self.batch / "images").mkdir()
        (self.batch / self.key).write_bytes(b"only a byte checksum test")
        self.md5 = hashlib.md5(b"only a byte checksum test", usedforsecurity=False).hexdigest()

    def test_scan_default_and_conflicting_manifests(self):
        with self.assertRaisesRegex(ValueError, "没有来源清单"):
            check(self.batch)
        self.assertEqual(scan(self.batch), 1)
        row = check(self.batch)[self.key][0]
        self.assertEqual(row["orig_md5"], self.md5)
        self.assertEqual(row["post_id"], "")
        self.assertIsNone(row["seq"])
        with self.assertRaises(FileExistsError):
            scan(self.batch, manual=True)
        write_csv(self.csv, ["path"], [{"path": self.key}])
        with self.assertRaisesRegex(ValueError, "只保留一份"):
            check(self.batch)

    def test_scan_manual(self):
        self.assertEqual(scan(self.batch, manual=True), 1)
        self.assertTrue(self.csv.is_file())
        self.assertFalse(self.parquet.exists())
        self.assertEqual(check(self.batch)[self.key][0]["origin"], "manual")
        with self.assertRaises(FileExistsError):
            scan(self.batch)

    def test_existing_index(self):
        pq.write_table(pa.table({"foreign_key": [72], "path": [self.key]}), self.parquet)
        before = self.parquet.read_bytes()
        with redirect_stderr(io.StringIO()) as messages:
            row = check(self.batch)[self.key][0]
        self.assertIn("foreign_key", messages.getvalue())
        self.assertEqual(row["orig_md5"], self.md5)
        self.assertEqual(row["origin"], "manual")
        with self.assertRaises(FileExistsError):
            save_manifest(self.parquet, [row])
        self.assertEqual(before, self.parquet.read_bytes())

    def test_round_trip_both_formats(self):
        for links, fields in [(True, LINKS), (False, ORIGINAL)]:
            name = "links" if links else "raw"
            csv = self.batch / (name + ".csv")
            parquet = csv.with_suffix(".parquet")
            target = "ef" * 32 if links else self.key
            row = dict(origin="example", post_id="00028", seq=0, page_count=4,
                       orig_md5=self.md5, note="测试", **{fields[0]: target})
            write_csv(csv, fields, [row])
            expected = read_manifest(csv, links=links)
            save_manifest(parquet, expected[target], links=links)
            self.assertEqual(read_manifest(parquet, links=links), expected)
            with pq.ParquetFile(parquet) as data:
                schema = data.schema_arrow
                self.assertEqual(schema.names, fields)
                self.assertEqual(schema.field("post_id").type, pa.large_string())
                self.assertEqual(schema.field("seq").type, pa.int32())
                self.assertEqual(schema.field("page_count").type, pa.int16())
                self.assertEqual(schema.field("orig_md5").type, pa.binary(16))
                if links:
                    self.assertEqual(schema.field("img_sha256").type, pa.binary(32))
                group = data.metadata.row_group(0)
                self.assertTrue(all(not group.column(i).has_dictionary_page
                                    for i in range(group.num_columns)))
                actual = data.read().to_pylist()[0]
                self.assertEqual(actual["post_id"], "00028")
                self.assertEqual(actual["seq"], 0)
                self.assertIsNone(actual["uri"])

    def test_reject_wrong_id_and_missing_link_columns(self):
        pq.write_table(pa.table({"path": [self.key], "post_id": [123]}), self.parquet)
        with self.assertRaisesRegex(ValueError, "post_id"):
            check(self.batch)
        for fields in [["img_sha256", "origin"], ["origin", "uri"], ["img_sha256", "post_id"]]:
            with self.subTest(fields=fields):
                pq.write_table(pa.table({name: ["x"] for name in fields}), self.parquet)
                with self.assertRaisesRegex(ValueError, "补来源清单"):
                    read_manifest(self.parquet, links=True)

    def test_uri_only_link(self):
        pq.write_table(pa.table({"origin": ["manual"], "img_sha256": [bytes(32)],
                                 "uri": ["archive/old.png"]}), self.parquet)
        row = read_manifest(self.parquet, links=True)["0" * 64][0]
        self.assertEqual(row["post_id"], "")
        self.assertEqual(row["uri"], "archive/old.png")


if __name__ == "__main__":
    unittest.main()
