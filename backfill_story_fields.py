"""Add the 'source' and page 'type' fields to story.json files written before they existed.

main.py skips posts that have a done.txt, so older story.json files never get
these fields. This adds them in place, in the same order main.py writes them:
'source': 'seesaw' first, and each page's 'type' ('image', 'video', or null when
the page has no file) after its 'file'. Fields that are already there are left
alone, so it's safe to run more than once.

Run:    uv run python backfill_story_fields.py [folder] [--dry-run]
        folder defaults to OUTPUT_DIR from .env (or 'output')
"""
import argparse
import json
import sys
from pathlib import Path

import config
from main import media_type


def add_fields(story: dict) -> tuple[dict, list[str]]:
    """The story with any missing fields added, and the names of what was added."""
    added: list[str] = []
    if 'source' not in story:
        story = {'source': 'seesaw', **story}
        added.append('source')

    pages = story.get('pages')
    if isinstance(pages, list):
        new_pages = []
        for pg in pages:
            if isinstance(pg, dict) and 'type' not in pg:
                file = pg.get('file')
                kind = media_type(Path(file)) if file else None
                new_pg = {}
                for key, value in pg.items():
                    new_pg[key] = value
                    if key == 'file':
                        new_pg['type'] = kind
                new_pg.setdefault('type', kind)
                pg = new_pg
                if 'type' not in added:
                    added.append('type')
            new_pages.append(pg)
        story['pages'] = new_pages
    return story, added


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('folder', nargs='?', help='folder to scan (default: OUTPUT_DIR)')
    parser.add_argument('--dry-run', action='store_true',
                        help='show what would change without writing any files')
    args = parser.parse_args()

    root = Path(args.folder) if args.folder else Path(config.output_dir)
    if not root.is_dir():
        print(f'ERROR: {root} is not a folder.')
        return 1

    updated = current = 0
    unreadable: list[Path] = []
    for path in sorted(root.rglob('story.json')):
        try:
            story = json.loads(path.read_text(encoding='utf-8'))
        except ValueError as exc:
            print(f'  WARN unreadable {path}: {exc}')
            unreadable.append(path)
            continue
        if not isinstance(story, dict):
            unreadable.append(path)
            continue
        story, added = add_fields(story)
        if not added:
            current += 1
            continue
        updated += 1
        print(f'{path.parent.relative_to(root)}: add {", ".join(added)}')
        if not args.dry_run:
            path.write_text(json.dumps(story, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    verb = 'Would update' if args.dry_run else 'Updated'
    print(f'\n{verb} {updated} story.json file(s); {current} already had both fields.')
    if unreadable:
        print(f'Skipped {len(unreadable)} unreadable file(s).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
