"""Stamp post dates onto photos that were downloaded before dating was added.

Walks a folder of downloaded posts and, for each post folder, writes the post's
date into every media file the same way main.py does for new downloads: EXIF
dates for JPEGs, and the file modified time for every media file.

The date comes from the folder's story.json if it has one, otherwise from the
'yyyyMMdd_HHmmss' at the start of the folder name.

Run:    uv run python backfill_dates.py [folder] [--dry-run]
        folder defaults to OUTPUT_DIR from .env (or 'output')
"""
import argparse
import datetime
import json
import re
import sys
from pathlib import Path

import config
from media_dates import MEDIA_EXTENSIONS, set_media_date

_FOLDER_DATE = re.compile(r'^(\d{8}_\d{6})(?:\s|$)')


def post_date(folder: Path) -> tuple[datetime.datetime, str] | None:
    """The post date for a folder, and where it came from, or None if unknown."""
    story = folder / 'story.json'
    if story.is_file():
        try:
            date = json.loads(story.read_text(encoding='utf-8'))['date']
            when = datetime.datetime.fromisoformat(date)
            if when.tzinfo is None:  # story.json written before dates had a timezone
                when = when.replace(tzinfo=config.timezone)
            return when, 'story.json'
        except (ValueError, KeyError, TypeError) as exc:
            print(f'  WARN unreadable date in {story}: {exc}; trying folder name')
    match = _FOLDER_DATE.match(folder.name)
    if match:
        try:
            when = datetime.datetime.strptime(match.group(1), '%Y%m%d_%H%M%S')
            return when.replace(tzinfo=config.timezone), 'folder name'
        except ValueError:
            pass
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('folder', nargs='?', help='folder to scan (default: OUTPUT_DIR)')
    parser.add_argument('--dry-run', action='store_true',
                        help='show what would be stamped without changing any files')
    args = parser.parse_args()

    if args.folder:
        root = Path(args.folder)
    else:
        root = Path(config.output_dir)
    if not root.is_dir():
        print(f'ERROR: {root} is not a folder.')
        return 1

    folders = stamped = 0
    undated: list[Path] = []
    for folder in sorted([root, *(p for p in root.rglob('*') if p.is_dir())]):
        media = sorted(f for f in folder.iterdir()
                       if f.is_file() and f.suffix.lower() in MEDIA_EXTENSIONS)
        if not media:
            continue
        found = post_date(folder)
        if not found:
            undated.append(folder)
            continue
        when, source = found
        folders += 1
        print(f'{folder.relative_to(root) if folder != root else folder}: '
              f'{when:%Y-%m-%d %H:%M:%S %z} (from {source}), {len(media)} file(s)')
        for f in media:
            if not args.dry_run:
                set_media_date(f, when)
            stamped += 1

    verb = 'Would stamp' if args.dry_run else 'Stamped'
    print(f'\n{verb} {stamped} file(s) in {folders} post folder(s).')
    if undated:
        print(f'Skipped {len(undated)} folder(s) with media but no date '
              f'(no story.json and the name doesn\'t start with yyyyMMdd_HHmmss):')
        for folder in undated:
            print(f'  {folder}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
