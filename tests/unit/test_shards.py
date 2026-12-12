"""Synthetic, offline round-trip checks for the external delivery writer."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import pyarrow.parquet as pq

from data_process import shards


class TestShards(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "store"
        self.image = Path(temp.name) / "one.webp"
        Image.new("RGBA", (6, 8), (255, 0, 0, 128)).save(self.image)
        self.source = dict(origin="example", post_id="001", seq=0, page_count=2,
                           orig_md5="a" * 32, uri="one.png")
        self.manual = dict(origin="manual", post_id=None, seq=None, page_count=None,
                           orig_md5=None, uri="folder/a.png")

    def test_repeat_image_and_split_shard(self):
        with patch.object(shards, "MAX_IMAGES", 1), shards.StoreWriter(self.root, "demo") as writer:
            digest = writer.add(self.image, [self.source])
            self.assertEqual(digest, hashlib.sha256(self.image.read_bytes()).hexdigest())
            self.assertEqual(digest, writer.add(self.image, [self.manual]))
            Image.new("RGB", (7, 9)).save(self.image)
            writer.add(self.image, [dict(self.source, seq=1, uri="two.png")])
            self.assertEqual((writer.image_count, writer.source_count), (2, 3))
        shards.verify_store(self.root)
        self.assertEqual(len(list((self.root / "images").glob("*.tar"))), 2)
        posts = pq.read_table(self.root / "posts").to_pylist()
        self.assertEqual([(r["post_id"], r["page_count"]) for r in posts], [("001", 2)])
        rows = pq.read_table(self.root / "sources").to_pylist()
        self.assertEqual(rows[0]["orig_md5"].hex(), self.source["orig_md5"])
        self.assertEqual(rows[0]["img_sha256"], rows[1]["img_sha256"])

    def test_no_seal_on_error(self):
        with self.assertRaises(ValueError):
            with shards.StoreWriter(self.root, "demo"):
                pass
        self.assertFalse((self.root / "inventory.parquet").exists())
        with self.assertRaises(FileExistsError):
            with shards.StoreWriter(self.root, "demo"):
                pass
        with self.assertRaises(ValueError):
            with shards.StoreWriter(self.root.parent / "other", "other") as writer:
                writer.add(self.image, [self.source])
                with self.assertRaises(ValueError):
                    writer.add(self.image, [dict(self.source, page_count=3)])

    def test_corruption(self):
        with shards.StoreWriter(self.root, "demo") as writer:
            writer.add(self.image, [self.manual])
        shards.verify_store(self.root)
        path = self.root / "images/shard-000000.tar"
        with path.open("r+b") as stream:
            stream.seek(512)
            stream.write(b"bad")
        with self.assertRaisesRegex(ValueError, "Inventory mismatch"):
            shards.verify_store(self.root)
        self.refresh_inventory(path)
        with self.assertRaisesRegex(ValueError, "image digest"):
            shards.verify_store(self.root)

    def test_unlinked_source(self):
        with shards.StoreWriter(self.root, "demo") as writer:
            writer.add(self.image, [self.manual])
        path = self.root / "sources/part-000000.parquet"
        rows = pq.read_table(path).to_pylist()
        rows[0]["img_sha256"] = bytes(32)
        shards._write(path, shards.SOURCES, rows)
        self.refresh_inventory(path)
        with self.assertRaisesRegex(ValueError, "Source coverage"):
            shards.verify_store(self.root)

    def refresh_inventory(self, path):
        inventory = self.root / "inventory.parquet"
        rows = pq.read_table(inventory).to_pylist()
        for row in rows:
            if row["rel_path"] == path.relative_to(self.root).as_posix():
                row.update(shards._inventory_entry(self.root, path))
        shards._write(inventory, shards.INVENTORY, rows)


if __name__ == "__main__":
    unittest.main()
