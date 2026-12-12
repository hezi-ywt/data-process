"""CSV input for an original batch or a provenance-only update."""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlsplit

SOURCE = ["origin", "post_id", "seq", "page_count", "uri", "orig_md5"]
ORIGINAL = ["path", *SOURCE, "note"]
LINKS = ["img_sha256", *SOURCE, "note"]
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


def scan(batch: Path) -> int:
    files = image_paths(batch)
    rows = [dict(path=name, origin="manual", orig_md5=original_md5(files[name]))
            for name in sorted(files)]
    write_csv(batch / "sources.csv", ORIGINAL, rows)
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


def read_manifest(path: Path, *, links: bool = False) -> dict[str, list[dict]]:
    grouped, counts, occupied, seen = {}, {}, {}, set()
    if path.is_symlink():
        raise ValueError("请使用普通 CSV 文件")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = LINKS if links else ORIGINAL
        if reader.fieldnames != fields:
            raise ValueError("请按模板保留表头 " + ",".join(fields))
        for raw in reader:
            try:
                row = normalize(raw, links=links)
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
                raise ValueError(f"{path.name} 第 {reader.line_num} 行，{error}") from error
    if not grouped:
        raise ValueError("清单为空")
    return grouped


def check(batch: Path) -> dict[str, list[dict]]:
    files = image_paths(batch)
    groups = read_manifest(batch / "sources.csv")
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
