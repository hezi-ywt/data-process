"""Parquet and manual CSV manifests for originals and provenance updates."""
from __future__ import annotations

import csv
import hashlib
import errno
from pathlib import Path
import re
import sys
from urllib.parse import parse_qsl, urlsplit

import pyarrow as pa
import pyarrow.parquet as pq

SOURCE = ["origin", "post_id", "seq", "page_count", "uri", "orig_md5"]
ORIGINAL = ["path", *SOURCE, "note"]
LINKS = ["img_sha256", *SOURCE, "note"]
_TYPES = {"seq": pa.int32(), "page_count": pa.int16(),
          "orig_md5": pa.binary(16), "img_sha256": pa.binary(32)}
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif", ".bmp", ".tif", ".tiff"}


def original_md5(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()


def image_paths(batch: Path) -> dict[str, Path]:
    base = batch.resolve()
    folder = base / "images"
    if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
        raise ValueError("请在批次目录下建一个 images 文件夹，放入原件")
    result = {}
    for path in folder.rglob("*"):
        if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(folder):
            raise ValueError(f"请移除链接或目录联接 {path.name}")
        if path.is_dir():
            continue
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            raise ValueError(f"请把非图片或暂不支持的文件移出 images，发现 {path.name}")
        key = path.relative_to(base).as_posix()
        if any(c in key for c in ("\n", "\r", "\t", "\\", ":")) or key != key.strip():
            raise ValueError(f"请简化图片路径 {key!r}")
        result[key] = path
    if not result:
        raise ValueError("images 里没有图片")
    return result


def write_csv(path: Path, columns: list[str], rows) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def save_manifest(path: Path, rows, *, links: bool = False) -> None:
    """Write normalized source records without modifying any existing file."""
    if path.suffix.lower() != ".parquet":
        raise ValueError("正式清单请使用 .parquet 扩展名")
    save_table(path, LINKS if links else ORIGINAL, rows)


def table_schema(fields: list[str]) -> pa.Schema:
    return pa.schema([(name, _TYPES.get(name, pa.large_string())) for name in fields])


def save_table(path: Path, fields: list[str], rows) -> None:
    """Write normalized source or processing rows with consistent field types."""
    schema = table_schema(fields)

    def encode(row):
        item = {key: None if row.get(key) == "" else row.get(key) for key in fields}
        for key in ("orig_md5", "img_sha256"):
            if item.get(key) is not None:
                item[key] = bytes.fromhex(item[key])
        if item.get("post_id") is not None and not isinstance(item["post_id"], str):
            raise ValueError("post_id 请用文本保存，避免丢失前导零")
        return item

    table = pa.Table.from_pylist([encode(row) for row in rows], schema=schema)
    with path.open("xb") as stream:
        pq.write_table(table, stream, compression="zstd", use_dictionary=False)


def _candidates(batch):
    return [p for p in (batch / "sources.parquet", batch / "sources.csv")
            if p.exists() or p.is_symlink()]


def scan(batch: Path, *, manual: bool = False) -> int:
    existing = _candidates(batch)
    if existing:
        raise FileExistsError(errno.EEXIST, "已有来源清单，请保留一份", str(existing[0]))
    files = image_paths(batch)
    rows = [dict(path=name, origin="manual", orig_md5=original_md5(files[name]))
            for name in sorted(files)]
    if manual:
        write_csv(batch / "sources.csv", ORIGINAL, rows)
    else:
        save_manifest(batch / "sources.parquet", rows)
    return len(rows)


def _validate_uri(value: str) -> None:
    if not value:
        return
    if "://" in value:
        url = urlsplit(value)
        if url.scheme not in {"https", "http"} or not url.hostname or url.username is not None:
            raise ValueError("uri 请填公开作品页或相对路径")
        for key, _ in parse_qsl(url.query, keep_blank_values=True):
            if re.search(r"token|secret|pass(word)?|signature|credential|cookie|^sig$|^key$|^auth", key, re.I):
                raise ValueError("uri 含疑似凭据，请换成公开作品页")
    elif any(v in value.split("/") for v in ("..", ".", "")) or "\\" in value or ":" in value:
        raise ValueError("uri 请填相对路径或公开作品页")


def normalize(row: dict, *, links: bool) -> dict:
    for key, value in row.items():
        if value is None or key is None:
            raise ValueError("列数不对，请核对逗号和引号")
        if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) or value != value.strip():
            raise ValueError(f"{key} 含首尾空白或疑似表格公式")
    if links and not re.fullmatch("[0-9a-f]{64}", row["img_sha256"]):
        raise ValueError("img_sha256 请填接收方确认的 64 位小写十六进制值")
    if not links and not row["path"]:
        raise ValueError("缺少 path")
    if row["orig_md5"] and not re.fullmatch("[0-9a-f]{32}", row["orig_md5"]):
        raise ValueError("orig_md5 请填 32 位小写十六进制值，未知留空")
    row["origin"] = row["origin"] or ("manual" if not links else "")
    if not row["origin"]:
        raise ValueError("请填写来源名 origin")
    if not (row["post_id"] or row["uri"]) and (row["origin"] != "manual" or links):
        raise ValueError("已知来源请带 post_id 或 uri")
    if links and row["origin"] == "manual" and not row["uri"]:
        raise ValueError("补充人工来源请带可追溯的 uri")
    _validate_uri(row["uri"])
    for field in ("seq", "page_count"):
        if row[field]:
            if not re.fullmatch("[0-9]+", row[field]):
                raise ValueError(f"{field} 请填非负整数")
            row[field] = int(row[field])
        else:
            row[field] = None
    seq, count = row["seq"], row["page_count"]
    if count is not None and not 1 <= count <= 32767:
        raise ValueError("page_count 应为 1 至 32767")
    if (seq is not None or count is not None) and not row["post_id"]:
        raise ValueError("填写页信息时请保留 post_id")
    if seq is not None and (count is None or count == 1 or seq >= count):
        raise ValueError("多图请填作品总张数 page_count，seq 从 0 到总数减 1，单图留空")
    if count is not None and count > 1 and seq is None:
        raise ValueError("多图缺少页号 seq")
    return row


def _columns(names, links):
    if not names or len(names) != len(set(names)):
        raise ValueError("请检查清单表头是否为空或有重名列")
    if links:
        if not {"img_sha256", "origin"}.issubset(names) or not {"post_id", "uri"}.intersection(names):
            raise ValueError("补来源清单需要 img_sha256、origin 和 post_id 或 uri")
    elif "path" not in names:
        raise ValueError("原件清单至少需要 path 列")
    fields = LINKS if links else ORIGINAL
    extra = [name for name in names if name not in fields]
    if extra:
        print(f"请核对原索引。额外列 {extra!r} 只保留在原文件，不会写入标准表。"
              "如有出处，请先对应到 origin、post_id、seq、page_count、uri，再随包附上原索引。",
              file=sys.stderr)
    return [key for key in fields if key in names]


def _records(path, links):
    if path.is_symlink() or not path.is_file():
        raise ValueError("请使用普通 CSV 或 Parquet 文件")
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            columns = _columns(reader.fieldnames, links)
            for raw in reader:
                if None in raw or None in raw.values():
                    raise ValueError(f"{path.name} 第 {reader.line_num} 行列数不对，请核对逗号和引号")
                yield reader.line_num, {key: raw[key] for key in columns}
    elif path.suffix.lower() == ".parquet":
        with pq.ParquetFile(path) as source:
            columns = _columns(source.schema_arrow.names, links)
            n = 0
            for chunk in source.iter_batches(columns=columns):
                for raw in chunk.to_pylist():
                    n += 1
                    yield n, raw
    else:
        raise ValueError("清单扩展名请用 .csv 或 .parquet")


def _text(key, value):
    if value is None:
        return ""
    if key in ("orig_md5", "img_sha256"):
        if isinstance(value, bytes):
            if len(value) != _TYPES[key].byte_width:
                raise ValueError(f"{key} 二进制长度不对")
            return value.hex()
        if isinstance(value, str):
            return value.lower()
    if key in ("seq", "page_count") and type(value) is int:
        return str(value)
    if not isinstance(value, str):
        if key == "post_id":
            raise ValueError("post_id 请用文本保存，避免丢失前导零")
        raise ValueError(f"{key} 类型不对，请使用文本或规范中的字段类型")
    return value


def read_manifest(path: Path, *, links: bool = False) -> dict[str, list[dict]]:
    grouped, counts, occupied, seen = {}, {}, {}, set()
    fields = LINKS if links else ORIGINAL
    for number, raw in _records(path, links):
        try:
            row = normalize({k: _text(k, raw.get(k)) for k in fields}, links=links)
            target = row["img_sha256" if links else "path"]
            key = (row["origin"], row["post_id"])
            seq, count = row["seq"], row["page_count"]
            if row["post_id"]:
                if counts.setdefault(key, count) != count:
                    raise ValueError("同一作品的 page_count 不一致")
                if occupied.setdefault((*key, seq), target) != target:
                    raise ValueError("同一作品同一页对应多个文件，请核实页号或区分版本")
            exact = (target, *key, seq, row["uri"])
            if exact in seen:
                raise ValueError("来源行重复，请合并备注后保留一行")
            seen.add(exact)
            grouped.setdefault(target, []).append(row)
        except ValueError as error:
            raise ValueError(f"{path.name} 第 {number} 行，{error}") from error
    if not grouped:
        raise ValueError("清单为空")
    return grouped


def check(batch: Path) -> dict[str, list[dict]]:
    candidates = _candidates(batch)
    if not candidates:
        raise ValueError("没有来源清单，请先运行 scan，或放入 sources.parquet 或 sources.csv")
    if len(candidates) > 1:
        raise ValueError("同时发现 sources.parquet 和 sources.csv，请把备用清单移到批次目录外，只保留一份")
    files = image_paths(batch)
    groups = read_manifest(candidates[0])
    missing = groups.keys() - files.keys()
    extra = files.keys() - groups.keys()
    if missing or extra:
        raise ValueError(f"清单找不到图片 {sorted(missing)[:3]}，图片缺少清单行 {sorted(extra)[:3]}")
    for path, rows in groups.items():
        digest = original_md5(files[path])
        for row in rows:
            if row["orig_md5"] and row["orig_md5"] != digest:
                raise ValueError(f"{path} 的 orig_md5 与原件不符，请核对是否被换图或重新压缩")
            row["orig_md5"] = digest
    return groups
