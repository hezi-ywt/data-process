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
from .manifest import ORIGINAL, SOURCE, check, original_md5, read_manifest, scan, write_csv
from .processing import ProcessingProfile, WebpStandardImageProcessor
from .processing.audit import describe_error
from .shards import StoreWriter, verify_store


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
        write_csv(dest / "failures.csv", ["path", "reason", "action"], failed)
        write_csv(dest / "review.csv", ["path", "img_sha256", "issues"], review)
        write_csv(dest / "mapping.csv", [*ORIGINAL, "img_sha256", "status", "issues"], mapping)
        if failed:
            raise ValueError(f"{len(failed)} 个原件处理失败，见 failures.csv。本次未封包，请勿提交")
    verify_store(dest / "store")
    receipt = dict(version=__version__, batch=batch.name, encode_profile=profile.profile_id,
                   pillow=pillow_version, libwebp=features.version("webp"),
                   input_files=len(groups), unique_images=writer.image_count,
                   source_rows=writer.source_count, review_files=len(review), failed_files=0,
                   checksums={name: sha256_file(dest / name) for name in
                              ("mapping.csv", "review.csv", "failures.csv",
                               "store/store.json", "store/inventory.parquet")})
    with (dest / "receipt.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2, ensure_ascii=False)
    return receipt


def verify(dest: Path) -> dict:
    if any(p.is_symlink() or p.is_junction() for p in dest.rglob("*")):
        raise ValueError("交付目录不应包含链接或目录联接")
    receipt = json.loads((dest / "receipt.json").read_text(encoding="utf-8"))
    expected = {"mapping.csv", "review.csv", "failures.csv", "store/store.json", "store/inventory.parquet"}
    if receipt["version"] != __version__ or set(receipt["checksums"]) != expected:
        raise ValueError("交付单版本或文件清单不匹配")
    for name in expected:
        if sha256_file(dest / name) != receipt["checksums"][name]:
            raise ValueError(f"交付文件校验失败 {name}")
    with (dest / "mapping.csv").open(encoding="utf-8-sig", newline="") as stream:
        items = list(csv.DictReader(stream))
    info = json.loads((dest / "store/store.json").read_text(encoding="utf-8"))
    if not (info["store_id"] == receipt["batch"]
            and info["total_unique_images"] == receipt["unique_images"] == len({r["img_sha256"] for r in items})
            and info["total_sources"] == receipt["source_rows"] == len(items)
            and len({r["path"] for r in items}) == receipt["input_files"]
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
        if r["post_id"] and pages[(r["origin"], r["post_id"])] != (
                int(r["page_count"]) if r["page_count"] else None):
            raise ValueError("作品页数与 mapping.csv 不一致")
    for path in (dest / "store/sources").glob("part-*.parquet"):
        for r in pq.ParquetFile(path).read().to_pylist():
            key = (r["img_sha256"].hex(), r["origin"], r["post_id"] or "",
                   "" if r["seq"] is None else str(r["seq"]), r["uri"],
                   (r["orig_md5"] or b"").hex())
            expected_links[key] -= 1
    if any(expected_links.values()):
        raise ValueError("来源和成品编号与 mapping.csv 不一致")
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="图片交接工具，所有操作都在本地进行")
    parser.add_argument("--version", action="version", version=__version__)
    subs = parser.add_subparsers(dest="action", required=True)
    for command, help_text in [
        ("scan", "扫描原件，创建 sources.csv"), ("check", "核对图片、来源和原件 MD5"),
        ("pack", "生成新的标准分片交付包"), ("verify", "复验本工具生成的交付包"),
        ("check-links", "核对只补来源的 CSV 格式，不查询数据库"),
    ]:
        sub = subs.add_parser(command, help=help_text)
        sub.add_argument("path", type=Path)
        if command == "pack":
            sub.add_argument("dest", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "scan":
            n = scan(args.path)
            print(f"已列出 {n} 个文件。请在 sources.csv 补上已知来源，再运行 check。")
        elif args.action in ("check", "check-links"):
            links = args.action == "check-links"
            groups = read_manifest(args.path, links=True) if links else check(args.path)
            n = sum(map(len, groups.values()))
            unknown = sum(not r["post_id"] and not r["uri"] for rows in groups.values() for r in rows)
            print(f"清单通过。{len(groups)} 个目标，{n} 行来源，其中 {unknown} 行只有人工整理路径。")
            print("尚未核对库内图片或来源真实性。" if links else "尚未解码图片或执行入库。")
        else:
            info = pack(args.path, args.dest) if args.action == "pack" else verify(args.path)
            print(f"包校验通过。原件 {info['input_files']} 个，唯一图 {info['unique_images']} 张，"
                  f"来源 {info['source_rows']} 行，待复核原件 {info['review_files']} 个。")
            if info["review_files"]:
                print("请附 review.csv 交接，标记项单独复核。")
        return 0
    except FileExistsError as error:
        print(f"已存在，保留原文件。请改用新路径 {error.filename}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, csv.Error, RuntimeError) as error:
        print(f"未通过。{error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
