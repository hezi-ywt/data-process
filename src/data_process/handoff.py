"""Local-only commands. Never upload media or modify an existing store."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

import pyarrow.parquet as pq
from PIL import __version__ as pillow_version, features

from . import __version__
from .hashing import sha256_file
from .manifest import (ORIGINAL, SOURCE, check, original_md5, read_manifest,
                       save_manifest, save_table, scan, table_schema)
from .processing import ProcessingProfile, WebpStandardImageProcessor
from .processing.audit import describe_error
from .shards import StoreWriter, verify_store


MAPPING = [*ORIGINAL, "img_sha256", "status", "issues"]
REVIEW = ["path", "img_sha256", "issues"]
FAILURES = ["path", "reason", "action"]


def _files(version: str, reviews: int) -> list[str]:
    files = ["store/store.json", "store/inventory.parquet"]
    if version == "1.0.0":
        return files + ["mapping.csv", "review.csv", "failures.csv"]
    if version != __version__:
        raise ValueError(f"不支持交付单版本 {version}，请使用对应版本复验")
    return files + ["mapping.parquet"] + (["review.parquet"] if reviews else [])


def _report(dest: Path, name: str, fields: list[str], legacy: bool):
    if legacy:
        with (dest / (name + ".csv")).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != fields:
                raise ValueError(f"旧版 {name}.csv 的表头不匹配")
            rows = list(reader)
        for row in rows:
            for key in ("img_sha256", "orig_md5"):
                if key in row:
                    row[key] = bytes.fromhex(row[key])
            for key in ("seq", "page_count"):
                if key in row:
                    row[key] = int(row[key]) if row[key] else None
            for key in ("post_id", "issues"):
                if key in row:
                    row[key] = row[key] or None
        return rows
    with pq.ParquetFile(dest / (name + ".parquet")) as source:
        if source.schema_arrow != table_schema(fields):
            raise ValueError(f"{name}.parquet 的列名或类型不匹配")
        return source.read().to_pylist()


def pack(batch: Path, dest: Path) -> dict:
    batch, dest = batch.resolve(), dest.resolve()
    if dest.is_relative_to(batch):
        raise ValueError("请选批次目录外的新目录，避免原件和交付包混在一起")
    groups = check(batch)
    dest.mkdir(parents=True, exist_ok=False)
    mapping, review, failed = [], [], []
    profile = ProcessingProfile()
    # Local processor audits carry absolute input paths. Export only relative
    # paths, status, action codes and hashes, never the private raw audit.
    with TemporaryDirectory() as work, StoreWriter(dest / "store", batch.name) as writer:
        temp = Path(work)
        processor = WebpStandardImageProcessor(profile, temp, audit_directory=temp / "audit")
        for path, rows in groups.items():
            # Recheck the bytes actually given to the codec after staging.
            staged = temp / ("original" + Path(path).suffix)
            shutil.copyfile(batch / path, staged)
            if original_md5(staged) != rows[0]["orig_md5"]:
                raise ValueError(f"读取期间文件发生变化，请重新检查 {path}")
            try:
                result = processor.process(staged)
            except Exception as error:
                info = describe_error(error)
                failed.append(dict(path=path, reason=info["code"], action=info["suggested_action"]))
                continue
            sources = [{key: (None if row[key] == "" else row[key]) for key in SOURCE} for row in rows]
            for source in sources:
                source["uri"] = source["uri"] or path
            digest = writer.add(result.file.path, sources)
            result.file.path.unlink()
            if digest != result.sha256:
                raise ValueError(f"输出校验不一致 {path}")
            codes = "|".join(issue.code for issue in result.issues)
            if result.requires_review:
                review.append(dict(path=path, img_sha256=digest, issues=codes))
            for row in rows:
                mapping.append(dict(row, img_sha256=digest, issues=codes,
                                    status="review" if result.requires_review else "ok"))
        if failed:
            save_table(dest / "failures.parquet", FAILURES, failed)
            example = failed[0]
            raise ValueError(f"{len(failed)} 个原件处理失败，见 failures.parquet。"
                             f"首个为 {example['path']}（{example['reason']}）。"
                             "请核对原件，换新输出目录重跑。本次请勿提交")
        if review:
            save_table(dest / "review.parquet", REVIEW, review)
        save_table(dest / "mapping.parquet", MAPPING, mapping)
    verify_store(dest / "store")
    receipt = dict(version=__version__, batch=batch.name, encode_profile=profile.profile_id,
                   pillow=pillow_version, libwebp=features.version("webp"),
                   input_files=len(groups), unique_images=writer.image_count,
                   source_rows=writer.source_count, review_files=len(review), failed_files=0,
                   checksums={name: sha256_file(dest / name) for name in
                              _files(__version__, len(review))})
    with (dest / "receipt.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2, ensure_ascii=False)
    return receipt


def verify(dest: Path) -> dict:
    if any(p.is_symlink() or p.is_junction() for p in dest.rglob("*")):
        raise ValueError("交付目录不应包含链接或目录联接")
    if not (dest / "receipt.json").is_file():
        raise ValueError("缺少 receipt.json，请找交付人确认是否打包成功或传输完整")
    receipt = json.loads((dest / "receipt.json").read_text(encoding="utf-8"))
    expected = set(_files(receipt["version"], receipt["review_files"]))
    legacy = receipt["version"] == "1.0.0"
    if set(receipt["checksums"]) != expected:
        raise ValueError("交付单与文件清单不匹配")
    for name in expected:
        if sha256_file(dest / name) != receipt["checksums"][name]:
            raise ValueError(f"交付文件校验失败 {name}")
    items = _report(dest, "mapping", MAPPING, legacy)
    reviews = _report(dest, "review", REVIEW, legacy) if legacy or receipt["review_files"] else []
    if legacy and _report(dest, "failures", FAILURES, True):
        raise ValueError("交付包存在未解决的失败记录")
    if not legacy and ((dest / "failures.parquet").exists() or
                       (not receipt["review_files"] and (dest / "review.parquet").exists())):
        raise ValueError("发现交付单未列出的异常记录，请核实是否混入其他批次")
    by_path = {}
    for row in items:
        key = row["path"]
        if (not key or not key.startswith("images/") or key != key.strip()
                or any(c in key for c in "\t\r\n\\:\x00")
                or any(part in ("", ".", "..") for part in key.split("/"))):
            raise ValueError("原件对照表需要 images/ 下的相对路径")
        identity = (row["orig_md5"], row["img_sha256"], row["status"], row["issues"])
        if not all(identity[:2]) or by_path.setdefault(key, identity) != identity:
            raise ValueError(f"同一原件的哈希缺失或处理结果不一致 {key}")
    if any(r["status"] not in ("ok", "review") for r in items):
        raise ValueError("原件处理状态不明")
    marked = {(r["path"], r["img_sha256"], r["issues"]) for r in items if r["status"] == "review"}
    if (len(reviews) != receipt["review_files"] or
            marked != {(r["path"], r["img_sha256"], r["issues"]) for r in reviews}):
        raise ValueError("待复核记录与原件对照表不一致")
    info = json.loads((dest / "store/store.json").read_text(encoding="utf-8"))
    if not (info["store_id"] == receipt["batch"]
            and info["total_unique_images"] == receipt["unique_images"] == len({r["img_sha256"] for r in items})
            and info["total_sources"] == receipt["source_rows"] == len(items)
            and len(by_path) == receipt["input_files"]
            and len({r["path"] for r in items if r["status"] == "review"}) == receipt["review_files"]
            and receipt["failed_files"] == 0):
        raise ValueError("交付单与清单统计不一致")
    verify_store(dest / "store")
    # A complete set of hashes alone would not catch swapped source rows.
    expected_links = Counter((r["img_sha256"], r["origin"], r["post_id"], r["seq"],
                              r["uri"] or r["path"], r["orig_md5"]) for r in items)
    pages = {(r["origin"], r["post_id"]): r["page_count"]
             for path in (dest / "store/posts").glob("part-*.parquet")
             for r in pq.ParquetFile(path).read().to_pylist()}
    for r in items:
        if r["post_id"] and pages[(r["origin"], r["post_id"])] != r["page_count"]:
            raise ValueError("作品页数与原件对照表不一致")
    for path in (dest / "store/sources").glob("part-*.parquet"):
        for r in pq.ParquetFile(path).read().to_pylist():
            key = (r["img_sha256"], r["origin"], r["post_id"], r["seq"], r["uri"], r["orig_md5"])
            expected_links[key] -= 1
    if any(expected_links.values()):
        raise ValueError("来源和成品编号与原件对照表不一致")
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="图片交接工具，所有操作都在本地进行")
    parser.add_argument("--version", action="version", version=__version__)
    subs = parser.add_subparsers(dest="action", required=True)
    for command, help_text in [
        ("scan", "扫描原件，默认创建 sources.parquet"), ("check", "核对图片、来源和原件 MD5"),
        ("pack", "生成新的标准分片交付包"), ("verify", "复验本工具生成的交付包"),
        ("check-links", "核对补来源清单，不查询数据库"),
    ]:
        sub = subs.add_parser(command, help=help_text)
        sub.add_argument("path", type=Path)
        if command == "scan":
            sub.add_argument("--manual", action="store_true", help="为人工填表生成 sources.csv")
        if command == "check-links":
            sub.add_argument("--out", type=Path, help="另存正式补来源清单，如 links.parquet")
        if command == "pack":
            sub.add_argument("dest", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "scan":
            n = scan(args.path, manual=args.manual)
            name = "sources.csv" if args.manual else "sources.parquet"
            print(f"已列出 {n} 个文件。请在 {name} 补上已知来源，再运行 check。")
        elif args.action in ("check", "check-links"):
            links = args.action == "check-links"
            groups = read_manifest(args.path, links=True) if links else check(args.path)
            if links and args.out:
                save_manifest(args.out, (r for rows in groups.values() for r in rows), links=True)
                print(f"已另存规范字段到 {args.out}，请另行保留原始索引和额外列。")
            n = sum(map(len, groups.values()))
            unknown = sum(not r["post_id"] and not r["uri"] for rows in groups.values() for r in rows)
            print(f"清单通过。{len(groups)} 个目标，{n} 行来源，其中 {unknown} 行只有人工整理路径。")
            print("尚未核对库内图片或来源真实性。" if links else "尚未解码图片或执行入库。")
        else:
            info = pack(args.path, args.dest) if args.action == "pack" else verify(args.path)
            print(f"包校验通过。批次 {info['batch']}，版本 {info['version']}。"
                  f"原件 {info['input_files']} 个，唯一图 {info['unique_images']} 张，"
                  f"来源 {info['source_rows']} 行，待复核原件 {info['review_files']} 个。")
            if info["review_files"]:
                suffix = "csv" if info["version"] == "1.0.0" else "parquet"
                print(f"请随包保留 review.{suffix}，标记项单独复核。")
        return 0
    except FileExistsError as error:
        print(f"已存在，保留原文件。请改用新路径 {error.filename}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, csv.Error, RuntimeError) as error:
        print(f"未通过。{error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
