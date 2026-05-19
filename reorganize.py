#!/usr/bin/env python3
"""
reorganize.py — Reorganize audio files by metadata into Artist/Album/Title structure.

Usage:
    python reorganize.py <source> <output> [options]

Options:
    --dry-run       Preview changes without moving/copying any files
    --copy          Copy files instead of moving them (default: move)
    --overwrite     Overwrite existing files at the destination
    --log FILE      Write a summary log to FILE (default: reorganize.log)
    --no-log        Disable logging to file
"""

import argparse
import logging
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from mutagen import File as MutagenFile
from mutagen.mp3 import HeaderNotFoundError

# Audio extensions mutagen can handle
AUDIO_EXTENSIONS = {
    ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".mp4", ".aac",
    ".wma", ".wav", ".aiff", ".aif", ".ape", ".wv", ".mpc",
}

ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WHITESPACE = re.compile(r'\s+')


def safe_name(value: str, fallback: str = "Unknown") -> str:
    """Sanitize a metadata value for use as a file/folder name."""
    if not value or not value.strip():
        return fallback
    cleaned = ILLEGAL_CHARS.sub("_", value.strip())
    cleaned = WHITESPACE.sub(" ", cleaned)
    # Avoid names that are just dots or Windows reserved names
    cleaned = cleaned.strip(". ")
    if not cleaned:
        return fallback
    return cleaned[:100]  # cap length to avoid OS limits


def get_tag(tags, *keys: str, fallback: str = "") -> str:
    """Pull the first non-empty value from a list of tag key candidates."""
    for key in keys:
        val = tags.get(key)
        if val:
            # mutagen Easy* tags return lists; raw tags may return strings
            if isinstance(val, list):
                val = val[0]
            val = str(val).strip()
            if val:
                return val
    return fallback


def read_metadata(path: Path) -> dict | None:
    """
    Return a dict with artist, album, title for the given audio file.
    Returns None if the file can't be read or has no usable tags.
    """
    try:
        tags = MutagenFile(path, easy=True)
    except (HeaderNotFoundError, Exception):
        return None

    if tags is None:
        return None

    return {
        "artist": get_tag(tags, "artist", "albumartist", fallback=""),
        "album":  get_tag(tags, "album", fallback=""),
        "title":  get_tag(tags, "title", fallback=""),
    }


def build_dest_path(output_root: Path, meta: dict, source_path: Path) -> Path:
    """Construct the destination path from metadata."""
    artist = safe_name(meta["artist"], "Unknown Artist")
    album  = safe_name(meta["album"],  "Unknown Album")
    title  = safe_name(meta["title"],  source_path.stem)
    return output_root / artist / album / (title + source_path.suffix.lower())


def resolve_conflict(dest: Path) -> Path:
    """If dest already exists, append (1), (2), … until a free slot is found."""
    if not dest.exists():
        return dest
    stem, suffix, parent = dest.stem, dest.suffix, dest.parent
    counter = 1
    while True:
        candidate = parent / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def setup_logging(log_path: Path | None) -> logging.Logger:
    logger = logging.getLogger("reorganize")
    logger.setLevel(logging.DEBUG)

    fmt = logging.Formatter("%(levelname)-8s %(message)s")

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    console.setFormatter(fmt)
    logger.addHandler(console)

    if log_path:
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(message)s"))
        logger.addHandler(fh)

    return logger


def collect_audio_files(source: Path) -> list[Path]:
    return [
        p for p in source.rglob("*")
        if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
    ]


def run(args: argparse.Namespace) -> None:
    source = Path(args.source).resolve()
    output = Path(args.output).resolve()

    if not source.exists():
        print(f"ERROR: Source path does not exist: {source}")
        sys.exit(1)

    log_path = None
    if not args.no_log:
        log_path = Path(args.log) if args.log else output / "reorganize.log"

    # Create output dir now (even for dry-run, so the log can live there)
    if not args.dry_run:
        output.mkdir(parents=True, exist_ok=True)

    log = setup_logging(log_path if not args.dry_run else None)

    if args.dry_run:
        log.info("DRY RUN — no files will be moved or copied.")

    log.info(f"Source : {source}")
    log.info(f"Output : {output}")
    log.info(f"Mode   : {'copy' if args.copy else 'move'}")
    log.info("-" * 60)

    files = collect_audio_files(source)
    log.info(f"Found {len(files)} audio file(s).")

    stats = {"moved": 0, "skipped": 0, "no_tags": 0, "errors": 0}

    for path in files:
        meta = read_metadata(path)

        if meta is None:
            log.warning(f"NO TAGS  {path.name}")
            stats["no_tags"] += 1
            continue

        dest = build_dest_path(output, meta, path)

        if dest.exists() and not args.overwrite:
            dest = resolve_conflict(dest)

        rel_src  = path.relative_to(source) if path.is_relative_to(source) else path
        rel_dest = dest.relative_to(output) if dest.is_relative_to(output) else dest

        if args.dry_run:
            log.info(f"  WOULD {'COPY' if args.copy else 'MOVE'}  {rel_src}  →  {rel_dest}")
            stats["moved"] += 1
            continue

        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if args.copy:
                shutil.copy2(path, dest)
            else:
                shutil.move(str(path), dest)
            log.info(f"  OK  {rel_src}  →  {rel_dest}")
            stats["moved"] += 1
        except Exception as exc:
            log.error(f"  FAIL  {path.name}: {exc}")
            stats["errors"] += 1

    log.info("-" * 60)
    action = "Would process" if args.dry_run else "Processed"
    log.info(
        f"{action}: {stats['moved']}  |  "
        f"No tags: {stats['no_tags']}  |  "
        f"Errors: {stats['errors']}"
    )
    if log_path and not args.dry_run:
        log.info(f"Log written to: {log_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reorganize audio files into Artist/Album/Title folder structure.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("source", help="Root folder containing audio files to process")
    parser.add_argument("output", help="Root folder for reorganized output")
    parser.add_argument("--dry-run",   action="store_true", help="Preview without making changes")
    parser.add_argument("--copy",      action="store_true", help="Copy files instead of moving")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing destination files")
    parser.add_argument("--log",       metavar="FILE",      help="Path for the log file")
    parser.add_argument("--no-log",    action="store_true", help="Disable file logging")

    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
