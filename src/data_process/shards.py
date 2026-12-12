"""Offline image-store-v1 writer and verifier for standard WebP deliveries."""
from __future__ import annotations

import hashlib
import io
import json
import tarfile
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from PIL import Image

from . import __version__

PROFILE = "standard-webp-4k"
MAX_IMAGES = 10_000
MAX_BYTES = 3_000_000_000
TEXT, SHA, INT = pa.large_string(), pa.binary(32), pa.int32()
TIME = pa.timestamp("s", tz="UTC")


def _schema(required, optional=None):
    return pa.schema([pa.field(k, v, nullable=False) for k, v in required.items()] +
                     [pa.field(k, v) for k, v in (optional or {}).items()])


INVENTORY = _schema(dict(rel_path=TEXT, layer=TEXT, bytes=pa.int64(), file_sha256=SHA))
INDEX = pa.schema([
    ("member_idx", INT, False), ("img_sha256", SHA, False), ("img_format", TEXT, False),
    ("encode_profile", TEXT), ("offset", pa.int64(), False), ("size", INT, False),
    ("width", INT, False), ("height", INT, False), ("has_alpha", pa.bool_(), False),
    ("decode_truncated", pa.bool_(), False), ("pixel_sha256", SHA),
    ("phash", pa.uint64()), ("dhash", pa.uint64()),
])
SOURCES = _schema(dict(img_sha256=SHA), dict(origin=TEXT, post_id=TEXT, seq=INT,
                                             uri=TEXT, orig_md5=pa.binary(16)))
POSTS = pa.schema([
    ("origin", TEXT, False), ("post_id", TEXT, False), ("title", TEXT),
    *((key, pa.large_list(TEXT)) for key in
      ("artists", "tags_copyright", "tags_character", "tags_general", "tags_meta", "tags_raw")),
    ("rating", pa.int8(), False), ("rating_raw", TEXT), ("score", pa.int64()),
    ("fav_count", pa.int64()), ("page_count", pa.int16()), ("parent_id", TEXT),
    ("created_at", TIME), ("fetched_at", TIME),
])
BLOCKLIST = pa.schema([
    ("img_sha256", SHA), ("pixel_sha256", SHA), ("orig_md5", pa.binary(16)),
    ("phash", pa.uint64()), ("reason", TEXT, False), ("blocked_at", TIME, False),
])


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _write(path, schema, rows):
    path.parent.mkdir(exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path,
                   compression="zstd", use_dictionary=False)


def _inventory_entry(root, path):
    rel = path.relative_to(root).as_posix()
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").digest()
    return dict(rel_path=rel, layer=rel.split("/")[0].split(".")[0],
                bytes=path.stat().st_size, file_sha256=digest)


def _geometry(data):
    with Image.open(io.BytesIO(data), formats=["WEBP"]) as image:
        _require(image.n_frames == 1 and min(image.size) <= 4096, "Expected standard WebP")
        image.load()
        return dict(width=image.width, height=image.height, has_alpha="A" in image.getbands())


def _ceil(n, block):
    return (n + block - 1) // block * block


class StoreWriter:
    """Create a fresh delivery. Only a complete delivery gets an inventory."""

    def __init__(self, root: Path, store_id: str):
        _require(store_id.strip(), "Missing store_id")
        self.root = Path(root)
        self.store_id = store_id
        self.image_count = self.source_count = 0
        self._seen = set()
        self._posts = {}
        self._sources = []
        self._index = []
        self._inventory = []
        self._shard = self._part = 0
        self._tar = None
        self._active = False

    def __enter__(self):
        self.root.mkdir(parents=True)
        (self.root / "images").mkdir()
        self._active = True
        return self

    def _record(self, path):
        self._inventory.append(_inventory_entry(self.root, path))

    def _flush_sources(self):
        if self._sources:
            path = self.root / "sources" / f"part-{self._part:06}.parquet"
            _write(path, SOURCES, self._sources)
            self._record(path)
            self._part += 1
            self._sources.clear()

    def _close_shard(self):
        if self._tar is None:
            return
        self._tar.close()
        self._tar = None
        stem = f"shard-{self._shard:06}"
        self._record(self.root / "images" / (stem + ".tar"))
        index = self.root / "index" / (stem + ".parquet")
        _write(index, INDEX, self._index)
        self._record(index)
        self._index.clear()
        self._shard += 1

    def _store(self, data, digest):
        geometry = _geometry(data)
        size = len(data)
        required = 512 + _ceil(size, 512) + 1024
        _require(size < 2**31 and _ceil(required, 10240) <= MAX_BYTES, "Oversize WebP")
        if self._tar and (len(self._index) >= MAX_IMAGES or
                          _ceil(self._tar.offset + required, 10240) > MAX_BYTES):
            self._close_shard()
        if self._tar is None:
            path = self.root / "images" / f"shard-{self._shard:06}.tar"
            self._tar = tarfile.open(path, "x", format=tarfile.USTAR_FORMAT)
        member = tarfile.TarInfo(digest.hex() + ".webp")
        member.size = size
        member.mode = 0o644
        offset = self._tar.offset + 512
        self._tar.addfile(member, io.BytesIO(data))
        self._index.append(dict(member_idx=len(self._index), img_sha256=digest,
                                img_format="webp", encode_profile=PROFILE, offset=offset,
                                size=size, decode_truncated=False, **geometry))
        self._seen.add(digest)
        self.image_count += 1

    def add(self, webp: Path, sources: list[dict]) -> str:
        _require(self._active, "StoreWriter is closed or a previous write failed")
        self._active = False  # A caught write error must not leave a sealable store.
        _require(sources, "Each image needs at least one source row")
        data = Path(webp).read_bytes()
        digest = hashlib.sha256(data).digest()
        if digest not in self._seen:
            self._store(data, digest)
        for source in sources:
            row = source.copy()
            pages = row.pop("page_count")
            origin, post = row["origin"], row["post_id"]
            if pages is not None:
                _require(origin and post and 0 < pages <= 32767, "Invalid page_count or post")
            if origin and post:
                key = origin, post
                old = self._posts.get(key)
                _require(old is None or pages is None or old == pages,
                         f"Conflicting page_count for {key}")
                self._posts[key] = old or pages
            if row["orig_md5"] is not None:
                row["orig_md5"] = bytes.fromhex(row["orig_md5"])
            self._sources.append(dict(img_sha256=digest, **row))
            self.source_count += 1
            if len(self._sources) >= 50_000:
                self._flush_sources()
        self._active = True
        return digest.hex()

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            if exc_type is not None:
                return
            _require(self._active and self.image_count, "Empty or incomplete store")
            self._close_shard()
            self._flush_sources()
            rows = []
            part = 0
            for (origin, post), pages in self._posts.items():
                rows.append(dict(origin=origin, post_id=post, page_count=pages, rating=-1))
                if len(rows) == 50_000 or part * 50_000 + len(rows) == len(self._posts):
                    path = self.root / "posts" / f"part-{part:06}.parquet"
                    _write(path, POSTS, rows)
                    self._record(path)
                    part += 1
                    rows.clear()
            path = self.root / "blocklist.parquet"
            _write(path, BLOCKLIST, [])
            self._record(path)
            now = datetime.now(timezone.utc).isoformat()
            meta = dict(spec="image-store-v1", store_id=self.store_id, compatible_with="imgstore 0.5.0",
                        writer="data-process-handoff", writer_version=__version__, encode_profile=PROFILE,
                        canonical_pixel_prefix_hex=b"anime-data-process:canonical-rgba-v1\0".hex(),
                        created_at=now, updated_at=now, multiframe_policy="reject", notes="",
                        total_unique_images=self.image_count, total_shards=self._shard,
                        total_sources=self.source_count)
            (self.root / "store.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
            tmp = self.root / "inventory.parquet.tmp"
            _write(tmp, INVENTORY, self._inventory)
            tmp.replace(self.root / "inventory.parquet")
        finally:
            self._active = False
            if self._tar is not None:
                self._tar.close()


def _read(path, schema):
    table = pq.ParquetFile(path).read()
    # Parquet stores Arrow timestamps at millisecond or finer precision.
    expected = pa.schema([f.with_type(pa.timestamp("ms", tz="UTC"))
                          if f.type == TIME else f for f in schema])
    _require(table.schema == expected, f"Unexpected schema: {path.name}")
    return table.to_pylist()


def _verify_shard(tar_path, index_path, seen):
    rows = _read(index_path, INDEX)
    length = tar_path.stat().st_size
    _require(0 < len(rows) <= MAX_IMAGES and length <= MAX_BYTES, f"Invalid shard: {tar_path}")
    with tar_path.open("rb") as stream:
        for i, row in enumerate(rows):
            digest = row["img_sha256"]
            member = tarfile.TarInfo.frombuf(stream.read(512), "ascii", "strict")
            _require(member.isfile() and member.name == digest.hex() + ".webp" and
                     member.size == row["size"] and 0 < member.size <= length - stream.tell() and
                     row["offset"] == stream.tell() and row["member_idx"] == i and
                     row["img_format"] == "webp" and row["encode_profile"] == PROFILE and
                     row["decode_truncated"] is False, f"Index mismatch: {tar_path} #{i}")
            data = stream.read(member.size)
            _require(digest not in seen and hashlib.sha256(data).digest() == digest,
                     f"Duplicate or incorrect image digest: {member.name}")
            _require(all(row[k] == v for k, v in _geometry(data).items()),
                     f"Incorrect image dimensions or alpha: {member.name}")
            seen.add(digest)
            stream.seek(_ceil(stream.tell(), 512))
        _require(length == _ceil(stream.tell() + 1024, 10240) and not any(stream.read()),
                 f"Unexpected TAR trailer: {tar_path}")


def verify_store(root: Path) -> None:
    """Check a newly generated handoff store, raising ValueError on any mismatch."""
    root = Path(root)
    try:
        meta = json.loads((root / "store.json").read_text(encoding="utf-8"))
        _require(meta["spec"] == "image-store-v1" and meta["store_id"].strip() and
                 meta["encode_profile"] == PROFILE, "Invalid store metadata")
        inventory = _read(root / "inventory.parquet", INVENTORY)
        files = {}
        for layer in ("images", "index", "sources", "posts"):
            folder = root / layer
            _require(not folder.is_symlink(), f"Linked directory: {layer}")
            files[layer] = sorted(folder.iterdir()) if folder.exists() else []
            stem = "shard" if layer in ("images", "index") else "part"
            suffix = ".tar" if layer == "images" else ".parquet"
            for i, path in enumerate(files[layer]):
                _require(path.name == f"{stem}-{i:06}{suffix}", f"Unexpected file: {path}")
        paths = [root / "blocklist.parquet"] + [p for group in files.values() for p in group]
        _require(len(paths) == len(inventory), "Inventory count mismatch")
        by_name = {row["rel_path"]: row for row in inventory}
        for path in paths:
            _require(path.is_file() and not path.is_symlink(), f"Missing or linked file: {path}")
            entry = _inventory_entry(root, path)
            _require(by_name.get(entry["rel_path"]) == entry, f"Inventory mismatch: {path}")
        _require(not _read(paths[0], BLOCKLIST), "Expected an empty delivery blocklist")
        _require(0 < len(files["images"]) == len(files["index"]) == meta["total_shards"],
                 "Shard count mismatch")
        seen = set()
        for tar, index in zip(files["images"], files["index"], strict=True):
            _verify_shard(tar, index, seen)
        _require(len(seen) == meta["total_unique_images"], "Image count mismatch")
        posts = {}
        for path in files["posts"]:
            for row in _read(path, POSTS):
                key = row["origin"], row["post_id"]
                pages = row["page_count"]
                _require(key not in posts and (pages is None or pages > 0), f"Invalid post: {key}")
                posts[key] = pages
        linked, referenced = set(), set()
        count = 0
        for path in files["sources"]:
            for row in _read(path, SOURCES):
                linked.add(row["img_sha256"])
                count += 1
                key = row["origin"], row["post_id"]
                if all(key):
                    referenced.add(key)
                    pages, seq = posts[key], row["seq"]
                    _require(seq is None or (seq >= 0 and (pages is None or seq < pages)),
                             f"Invalid source page: {key}")
        _require(linked == seen and count == meta["total_sources"], "Source coverage mismatch")
        _require(referenced == posts.keys(), "Post coverage mismatch")
    except ValueError:
        raise
    except Exception as error:
        raise ValueError(f"Invalid store {root}: {error}") from error
