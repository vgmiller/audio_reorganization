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

# Matches leading track numbers like "01 - ", "3. ", "12 ", "Track 04 - "
TRACK_PREFIX = re.compile(r'^(?:[Tt]rack\s+)?(\d{1,3})\s*[\.\-\s]\s*')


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


def extract_track_number(title: str) -> tuple[str | None, str]:
    """
    If the title starts with a track number prefix, return (number_str, clean_title).
    Otherwise return (None, title) unchanged.
    """
    m = TRACK_PREFIX.match(title)
    if m:
        return m.group(1), title[m.end():].strip()
    return None, title


def read_metadata(path: Path) -> dict | None:
    """
    Return a dict with artist, album, title, tracknumber for the given audio file.
    Returns None if the file can't be read or has no usable tags.
    title is already stripped of any leading track-number prefix.
    extracted_tracknum holds the number pulled from the title (or None).
    """
    try:
        tags = MutagenFile(path, easy=True)
    except (HeaderNotFoundError, Exception):
        return None

    if tags is None:
        return None

    raw_title = get_tag(tags, "title", fallback="")
    extracted_tracknum, clean_title = extract_track_number(raw_title)

    return {
        "artist":             get_tag(tags, "artist", fallback=""),
        "albumartist":        get_tag(tags, "albumartist", fallback=""),
        "album":              get_tag(tags, "album", fallback=""),
        "title":              clean_title,
        "tracknumber":        get_tag(tags, "tracknumber", fallback=""),
        "compilation":        get_tag(tags, "compilation", fallback=""),
        "discnumber":         get_tag(tags, "discnumber", fallback=""),
        "extracted_tracknum": extracted_tracknum,
    }


def sync_metadata(source: Path, dest: Path, patches: dict[str, str]) -> None:
    """
    Copy every mutagen easy-tag from source onto dest, then apply patches.
    Called after every file operation so metadata transfer is explicit rather
    than relying on shutil.copy2 alone.
    Non-easy fields (artwork, private atoms, etc.) are covered by the byte-level copy.
    patches maps easy-tag key → value string; only non-empty values are written.
    """
    try:
        src = MutagenFile(source, easy=True)
        dst = MutagenFile(dest, easy=True)
        if src is None or dst is None:
            return

        for key in list(dst.keys()):
            del dst[key]

        for key, value in src.items():
            try:
                dst[key] = value
            except Exception:
                pass

        for key, value in patches.items():
            if value:
                dst[key] = [value] if not isinstance(value, list) else value

        dst.save()
    except Exception:
        pass  # non-fatal; file is still reorganized correctly


# albumartist values that signal a compilation regardless of individual track artists
VARIOUS_ARTISTS = {"various artists", "va", "v/a", "various", "various artist"}


def is_compilation(metas: list[dict]) -> bool:
    """
    Return True if the album represented by metas should be treated as a compilation.
    Three signals, any one is sufficient:
      1. Any track has a compilation=1 tag
      2. albumartist is a known "Various Artists" string
      3. More than one distinct track artist appears on the album
    """
    if any(m.get("compilation") == "1" for m in metas):
        return True
    for m in metas:
        if m.get("albumartist", "").lower().strip() in VARIOUS_ARTISTS:
            return True
    artists = {m["artist"].lower() for m in metas if m["artist"]}
    return len(artists) > 1


def build_dest_path(output_root: Path, meta: dict, source_path: Path, compilation: bool = False) -> Path:
    """Construct the destination path from metadata.

    Regular:     <output>/<Artist>/<Album>/<Title>.ext
    Compilation: <output>/<Album>/<Artist> - <Title>.ext
    """
    album = safe_name(meta["album"], "Unknown Album")
    title = safe_name(meta["title"], source_path.stem)
    ext   = source_path.suffix.lower()

    if compilation:
        artist   = safe_name(meta["artist"], "Unknown Artist")
        filename = f"{artist} - {title}"[:150]
        return output_root / album / (filename + ext)

    artist = safe_name(meta["artist"], "Unknown Artist")
    return output_root / artist / album / (title + ext)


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

    if not args.dry_run:
        output.mkdir(parents=True, exist_ok=True)

    log = setup_logging(log_path if not args.dry_run else None)

    if args.dry_run:
        log.info("DRY RUN — no files will be moved or copied.")

    log.info(f"Source : {source}")
    log.info(f"Output : {output}")
    log.info(f"Mode   : {'copy' if args.copy else 'move'}")
    log.info("-" * 60)

    # --- Pass 1: read all metadata and group by album ---
    files = collect_audio_files(source)
    log.info(f"Found {len(files)} audio file(s). Reading metadata...")

    tagged:   list[tuple[Path, dict]] = []
    no_tag:   list[Path]              = []

    for path in files:
        meta = read_metadata(path)
        if meta is None:
            no_tag.append(path)
        else:
            tagged.append((path, meta))

    for path in no_tag:
        log.warning(f"NO TAGS  {path.name}")

    # Group by normalized album name so we can check artist diversity per album
    albums: dict[str, list[tuple[Path, dict]]] = {}
    for path, meta in tagged:
        key = meta["album"].lower() or "__no_album__"
        albums.setdefault(key, []).append((path, meta))

    compilation_albums: set[str] = set()
    for key, entries in albums.items():
        if is_compilation([m for _, m in entries]):
            compilation_albums.add(key)
            album_display = entries[0][1]["album"] or key
            log.info(f"  COMPILATION detected: {album_display}")

    log.info("-" * 60)

    # --- Pass 2: process files ---
    stats = {"moved": 0, "no_tags": len(no_tag), "errors": 0}

    for path, meta in tagged:
        album_key  = meta["album"].lower() or "__no_album__"
        compilation = album_key in compilation_albums
        dest = build_dest_path(output, meta, path, compilation=compilation)

        if dest.exists() and not args.overwrite:
            dest = resolve_conflict(dest)

        rel_src  = path.relative_to(source) if path.is_relative_to(source) else path
        rel_dest = dest.relative_to(output) if dest.is_relative_to(output) else dest

        extracted = meta["extracted_tracknum"]
        patches   = {}
        if extracted and not meta["tracknumber"]:
            patches["tracknumber"] = extracted
        if meta["discnumber"]:
            patches["discnumber"] = meta["discnumber"]

        if args.dry_run:
            tag_note = f"  [will set tracknumber={extracted}]" if "tracknumber" in patches else ""
            log.info(f"  WOULD {'COPY' if args.copy else 'MOVE'}  {rel_src}  →  {rel_dest}{tag_note}")
            stats["moved"] += 1
            continue

        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if args.copy:
                shutil.copy2(path, dest)
            else:
                shutil.move(str(path), dest)
            sync_metadata(path if args.copy else dest, dest, patches)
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
