# audio_reorganization

Reorganizes a folder of audio files into a clean `Artist / Album / Title` hierarchy using each file's embedded metadata.

## Features

- Supports MP3, FLAC, OGG, Opus, M4A, AAC, WMA, WAV, AIFF, APE, and more
- Detects compilation albums automatically and uses a flat `Album / Artist - Title` structure instead
- Strips leading track numbers from filenames (e.g. `01 - `) while preserving or backfilling the `tracknumber` tag
- Explicitly syncs all metadata tags to the destination file — nothing is lost in the copy
- Conflict-safe: duplicate destination filenames get `(1)`, `(2)`, etc. appended rather than overwriting
- Dry-run mode to preview all changes before committing
- Writes a log file after every real run

## Requirements

Python 3.11+ and the `mutagen` library:

```
pip install mutagen
```

## Usage

```
python reorganize.py <source> <output> [options]
```

### Arguments

| Argument | Description |
|---|---|
| `source` | Root folder containing the audio files to process (searched recursively) |
| `output` | Root folder where the reorganized files will be placed |

### Options

| Option | Description |
|---|---|
| `--dry-run` | Preview what would happen without moving or copying anything |
| `--copy` | Copy files to the output instead of moving them (keeps originals) |
| `--overwrite` | Overwrite files that already exist at the destination |
| `--log FILE` | Write the log to a specific path (default: `<output>/reorganize.log`) |
| `--no-log` | Disable log file output |

### Examples

```
# Preview what would happen
python reorganize.py "C:\Music\Unsorted" "C:\Music\Organized" --dry-run

# Copy files (keeps originals intact)
python reorganize.py "C:\Music\Unsorted" "C:\Music\Organized" --copy

# Move files for real
python reorganize.py "C:\Music\Unsorted" "C:\Music\Organized"
```

## Output structure

**Regular albums** are organized by artist, then album:

```
Organized/
  Dream Theater/
    The Astonishing/
      The Birth of Innocence.m4a
      A Savior in the Square.m4a
```

**Compilation albums** (detected automatically) are organized by album only, with the track artist prepended to the filename:

```
Organized/
  Now That's What I Call Music! 1/
    A-ha - Take On Me.m4a
    Tears for Fears - Everybody Wants to Rule the World.m4a
```

## Compilation detection

An album is treated as a compilation if any of the following are true:

1. Any track has a `compilation = 1` metadata tag
2. The `albumartist` tag is a variant of "Various Artists" (`VA`, `V/A`, etc.)
3. More than one distinct artist appears across the album's tracks

Albums that don't meet any of these criteria but should be treated as compilations will need to be handled manually after the script runs.
