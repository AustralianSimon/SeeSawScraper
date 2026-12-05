"""SeeSaw journal scraper.

Run:    uv run python main.py
Setup:  uv run playwright install chromium
"""
import asyncio
import datetime
import json
import re
import sys
from pathlib import Path

# Ensure Unicode output works on Windows consoles
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from playwright.async_api import async_playwright, Page, BrowserContext

import config
from media_dates import MEDIA_EXTENSIONS, set_media_date

_SESSION_FILE = Path('.session.json')

# Written into a post's folder only once everything for that post has been saved.
# Posts without it are (re)downloaded on the next run.
DONE_MARKER = 'done.txt'


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def sanitize(name: str) -> str:
    """Strip characters illegal in Windows/Mac folder names."""
    name = re.sub(r'[<>:"/\\|?*\n\r\t]', '_', name)
    name = re.sub(r'\s+', ' ', name).strip().rstrip('.')
    return name[:120]


def post_datetime(item: dict) -> datetime.datetime:
    """The post's creation time in the TIMEZONE setting (default Australia/Brisbane).

    Used for the folder name, story.txt, EXIF dates and file modified times, so
    they always agree.
    """
    return datetime.datetime.fromtimestamp(item.get('create_date', 0), tz=config.timezone)


VIDEO_EXTENSIONS = {'.mp4', '.mov', '.webm'}


def media_type(path: Path | None) -> str | None:
    """'video' or 'image' for a downloaded file, from its extension; None if nothing downloaded."""
    if path is None:
        return None
    return 'video' if path.suffix.lower() in VIDEO_EXTENSIONS else 'image'


def find_video_urls(obj, key_path: str = '') -> list[tuple[str, str]]:
    """Find http URLs stored under any key mentioning 'video' in a post or page.

    Seesaw's video fields aren't confirmed yet, so these are only logged for now.
    Returns (key path, URL) pairs.
    """
    found: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            child_path = f'{key_path}.{key}' if key_path else str(key)
            if isinstance(value, str) and 'video' in str(key).lower() and value.startswith('http'):
                found.append((child_path, value))
            else:
                found.extend(find_video_urls(value, child_path))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            found.extend(find_video_urls(value, f'{key_path}[{i}]'))
    return found


# ─────────────────────────────────────────────────────────────────────────────
# Authenticated API helper
# ─────────────────────────────────────────────────────────────────────────────

_TZ_SECONDS = int(datetime.datetime.now(config.timezone).utcoffset().total_seconds())
_API_BASE = {'_bundle': 'me.see-saw.web_magiccam', '_tz_offset': str(_TZ_SECONDS)}


async def api_get(page: Page, path: str, params: dict | None = None) -> dict:
    url = f'{config.base_url}{path}'
    qp = {**_API_BASE, **(params or {})}
    resp = await page.request.get(url, params=qp, timeout=config.page_timeout)
    if not resp.ok:
        raise RuntimeError(f'API {resp.status} GET {path}')
    return await resp.json()


# ─────────────────────────────────────────────────────────────────────────────
# Login
# ─────────────────────────────────────────────────────────────────────────────

async def login(page: Page) -> None:
    print('Logging in …')
    await page.goto(config.base_url, timeout=config.page_timeout, wait_until='networkidle')

    # Already logged in (e.g. restored session)
    if config.pageElement['logged_in_indicator'] in page.url:
        print('  Already logged in.')
        return

    # Role selection screen — click "I'm a Family Member"
    print('  Clicking "I\'m a Family Member" …')
    await page.click(config.pageElement['family_member_btn'])
    await page.wait_for_timeout(1_000)

    # Fill credentials
    await page.wait_for_selector(config.pageElement['email_input'], timeout=config.page_timeout)
    await page.fill(config.pageElement['email_input'],    config.username or '')
    await page.fill(config.pageElement['password_input'], config.password or '')
    await page.click(config.pageElement['login_submit'])
    await page.wait_for_timeout(3_000)  # pause so CAPTCHA is visible before continuing

    # SeeSaw may present a reCAPTCHA challenge. With HEADLESS=false the user can solve it.
    if config.headless:
        print('\n  *** Waiting for login. If it hangs, a CAPTCHA may be showing: '
              'set HEADLESS=false in .env and re-run to solve it. ***\n')
    else:
        print('\n  *** If a CAPTCHA appears in the browser window, please solve it now. ***\n')
    await page.wait_for_url(
        config.pageElement['home_url_pattern'],
        timeout=300_000,  # 5 minutes for manual CAPTCHA solve
    )
    print('Logged in.')


# ─────────────────────────────────────────────────────────────────────────────
# Discovery — children & classes
# ─────────────────────────────────────────────────────────────────────────────

async def get_children(page: Page) -> list[dict]:
    data = await api_get(page, config.pageElement['api_user_info'])
    return [
        {
            'person_id':    c['person_id'],
            'display_name': c['display_name'],
            'attends_ids':  c.get('attends_ids', []),
        }
        for c in data['response'].get('children', {}).get('objects', [])
    ]


async def get_child_classes(page: Page, child_id: str) -> list[dict]:
    data = await api_get(page, config.pageElement['api_child_classes'], {'child_id': child_id})
    return [
        {'class_id': cls['class_id'], 'name': cls['name']}
        for cls in data['response'].get('objects', [])
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Feed pagination
# ─────────────────────────────────────────────────────────────────────────────

# Batch size for class_feed when ALL_IMAGES is on. With it off, the batch size
# and count come from RECENT_BATCH_SIZE and RECENT_BATCHES in .env (see config.py).
FULL_BATCH_SIZE = 100


async def get_all_feed_items(page: Page, child_id: str, class_id: str) -> list[dict]:
    """Return item objects from class_feed, following last_key pagination.

    Fetches every post when ALL_IMAGES is on, otherwise only the newest few batches.
    """
    items: list[dict] = []
    start_key: str | None = None
    batch_size = FULL_BATCH_SIZE if config.get_all_images else config.recent_batch_size
    batches = 0

    while True:
        params: dict = {'child_id': child_id, 'class_id': class_id, 'limit': str(batch_size)}
        if start_key:
            params['start_key'] = start_key

        data = await api_get(page, config.pageElement['api_class_feed'], params)
        batch = data['response']['items']
        objects = batch.get('objects', [])
        items.extend(objects)
        print(f'      page: +{len(objects)} items (running total: {len(items)})')

        batches += 1

        last_key = batch.get('last_key')
        if not last_key or last_key == start_key:
            break
        if not config.get_all_images and batches >= config.recent_batches:
            print('      Stopping after the newest posts (set ALL_IMAGES=1 to fetch everything).')
            break
        start_key = last_key

    return items


async def get_all_pages(page: Page, item_id: str, share_token: str) -> list[dict]:
    """Call item_v2 to get ALL pages for a multi-page post."""
    data = await api_get(page, config.pageElement['api_item_v2'], {
        'item_id':     item_id,
        'share_token': share_token,
    })
    return data['response']['item']['pages']['objects']


# ─────────────────────────────────────────────────────────────────────────────
# Media download
# ─────────────────────────────────────────────────────────────────────────────

async def download_media(page: Page, url: str, dest_stem: Path) -> Path | None:
    try:
        resp = await page.request.get(url, timeout=config.images_idle)
        if not resp.ok:
            print(f'        WARN {resp.status}: {url[:80]}')
            return None
        body = await resp.body()
        ct = resp.headers.get('content-type', '')
        # Determine extension from URL path (before the ::: signature) or content-type
        url_path = url.split(':::')[0].lower()
        if url_path.endswith('.mp4') or 'mp4' in ct or ('video/' in ct and 'webm' not in ct):
            ext = '.mp4'
        elif url_path.endswith('.webm') or 'webm' in ct:
            ext = '.webm'
        elif url_path.endswith('.mov') or 'quicktime' in ct:
            ext = '.mov'
        elif url_path.endswith('.png') or 'png' in ct:
            ext = '.png'
        elif url_path.endswith('.gif') or 'gif' in ct:
            ext = '.gif'
        else:
            ext = '.jpg'
        out = dest_stem.with_suffix(ext)
        # A retry can return a different file type; remove the old file for this page
        for old in dest_stem.parent.glob(f'{dest_stem.name}.*'):
            if old != out and old.suffix.lower() in MEDIA_EXTENSIONS:
                old.unlink()
        out.write_bytes(body)
        return out
    except Exception as exc:
        print(f'        WARN download failed: {exc}')
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Folder name
# ─────────────────────────────────────────────────────────────────────────────

def build_folder_name(item: dict) -> str:
    date_str = post_datetime(item).strftime('%Y%m%d_%H%M%S')

    # Caption text: prefer item.text, fall back to first page caption
    text = (item.get('text') or '').strip()
    if not text:
        pages = item.get('pages', {}).get('objects', [])
        if pages:
            text = (pages[0].get('caption') or '').strip()

    # Who the post is about (first entry in people_tags_summary)
    summary = item.get('people_tags_summary', {}).get('objects', [])
    about = summary[0].get('name', '') if summary else ''

    description = (text[:60] if text else about) or 'untitled'
    return sanitize(f'{date_str} {description}')


# ─────────────────────────────────────────────────────────────────────────────
# Story files
# ─────────────────────────────────────────────────────────────────────────────

def write_story_files(
    story_dir: Path,
    item_id: str,
    child_name: str,
    when: datetime.datetime,
    about: list[str],
    class_name: str,
    text: str,
    pages: list[dict],
) -> None:
    """Write story.txt (for reading) and story.json (for tools) for one post.

    Each entry in pages is {'page': n, 'caption': str, 'file': name or None},
    linking every page's caption to the media file downloaded for it.
    """
    lines = [
        f'Date:   {when.strftime("%d %B %Y %I:%M %p")}',
        f'About:  {", ".join(about)}',
        f'Class:  {class_name}',
    ]
    if text:
        lines += ['', text]
    for pg in pages:
        # Skip captions that only repeat the post text
        if pg['caption'] and pg['caption'] != text:
            label = pg['file'] or f'Page {pg["page"]}'
            lines += ['', f'{label}: {pg["caption"]}']
    (story_dir / 'story.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    story = {
        'source': 'seesaw',
        'id':    item_id,
        'child': child_name,
        'date':  when.isoformat(timespec='seconds'),
        'create_date': int(when.timestamp()),
        'about': about,
        'class': class_name,
        'text':  text,
        'pages': pages,
    }
    (story_dir / 'story.json').write_text(
        json.dumps(story, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def folder_post_id(folder: Path) -> str | None:
    """The Seesaw item_id of the post saved in a folder, if it can be read."""
    for name, read_id in (('story.json', lambda d: d['id']),
                          ('post.json',  lambda d: d['item']['item_id'])):
        path = folder / name
        if path.is_file():
            try:
                return read_id(json.loads(path.read_text(encoding='utf-8')))
            except (ValueError, KeyError, TypeError):
                pass
    return None


def index_post_folders(child_dir: Path) -> dict[str, str]:
    """Map item_id -> folder name for posts already saved under child_dir."""
    index: dict[str, str] = {}
    for folder in sorted(child_dir.iterdir()):
        if folder.is_dir():
            post_id = folder_post_id(folder)
            if post_id and post_id not in index:
                index[post_id] = folder.name
    return index


# ─────────────────────────────────────────────────────────────────────────────
# Per-class scraping
# ─────────────────────────────────────────────────────────────────────────────

async def scrape_class(
    page: Page,
    child_name: str,
    child_id: str,
    class_id: str,
    class_name: str,
    output_dir: Path,
) -> None:
    print(f'\n    ── {class_name} ──')
    child_dir = output_dir / sanitize(child_name)
    child_dir.mkdir(parents=True, exist_ok=True)

    print('      Fetching feed items …')
    raw_items = await get_all_feed_items(page, child_id, class_id)
    print(f'      {len(raw_items)} total posts.')

    # Which post owns which folder, from earlier runs and this one. A post keeps
    # its folder even if its caption is edited later, and two posts with the same
    # time and caption never share a folder.
    folder_by_id = index_post_folders(child_dir)
    id_by_folder = {name: pid for pid, name in folder_by_id.items()}

    for idx, obj in enumerate(raw_items, 1):
        item = obj['item']
        item_id    = item['item_id']
        share_token = item.get('share_token', '')
        num_pages  = item.get('num_pages', 1)
        when       = post_datetime(item)
        folder_name = folder_by_id.get(item_id)
        if folder_name is None:
            folder_name = build_folder_name(item)
            if id_by_folder.get(folder_name, item_id) != item_id:
                folder_name = sanitize(f'{folder_name} {item_id[-8:]}')
            folder_by_id[item_id] = folder_name
            id_by_folder[folder_name] = item_id

        story_dir = child_dir / folder_name
        if (story_dir / DONE_MARKER).exists():
            print(f'      [{idx}/{len(raw_items)}] skip: {folder_name}')
            continue

        print(f'      [{idx}/{len(raw_items)}] {folder_name}')

        # Fetch all pages (class_feed only carries the first)
        if num_pages > 1:
            try:
                pages = await get_all_pages(page, item_id, share_token)
            except Exception as exc:
                print(f'        WARN item_v2 failed ({exc}); using partial pages')
                pages = item.get('pages', {}).get('objects', [])
        else:
            pages = item.get('pages', {}).get('objects', [])

        story_dir.mkdir(exist_ok=True)

        # post.json: the raw API data, kept for reference and reprocessing
        (story_dir / 'post.json').write_text(
            json.dumps({'item': item, 'pages': pages}, indent=2, ensure_ascii=False),
            encoding='utf-8',
        )

        seen_urls: set[str] = set()
        for key_path, url in find_video_urls({'item': item, 'pages': pages}):
            if url not in seen_urls:
                seen_urls.add(url)
                print(f'        NOTE possible video field {key_path}: {url[:80]}')

        # Download one media file per page and stamp it with the post date
        all_ok = True
        page_entries: list[dict] = []
        for j, pg in enumerate(pages, 1):
            img_url = pg.get('composite_image_url', '')
            out = None
            if img_url:
                out = await download_media(page, img_url, story_dir / f'media_{j:03d}')
                if out:
                    set_media_date(out, when)
                    print(f'        [{j}/{len(pages)}] {out.name}')
                else:
                    all_ok = False
            page_entries.append({
                'page':    j,
                'caption': (pg.get('caption') or '').strip(),
                'file':    out.name if out else None,
                'type':    media_type(out),
            })

        summary = item.get('people_tags_summary', {}).get('objects', [])
        write_story_files(
            story_dir,
            item_id=item_id,
            child_name=child_name,
            when=when,
            about=[s['name'] for s in summary if s.get('name')],
            class_name=class_name,
            text=(item.get('text') or '').strip(),
            pages=page_entries,
        )

        if all_ok:
            (story_dir / DONE_MARKER).write_text('d', encoding='utf-8')
        else:
            print('        Some media failed; this post will be retried next run.')


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

async def main() -> None:
    if not config.username or not config.password:
        print('ERROR: Set SS_USER and SS_PASS in your .env file.')
        return

    output_dir = Path(config.output_dir)
    output_dir.mkdir(exist_ok=True)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=config.headless, slow_mo=50)

        # Restore saved session if available
        ctx_kwargs: dict = {'viewport': {'width': 1280, 'height': 900}}
        if _SESSION_FILE.exists():
            ctx_kwargs['storage_state'] = str(_SESSION_FILE)
            print(f'Restoring session from {_SESSION_FILE} …')

        ctx: BrowserContext = await browser.new_context(**ctx_kwargs)
        page = await ctx.new_page()
        page.set_default_timeout(config.page_timeout)

        await login(page)

        # Persist session so future runs skip login (and CAPTCHA)
        await ctx.storage_state(path=str(_SESSION_FILE))
        print(f'Session saved to {_SESSION_FILE}.')

        print('\nDiscovering children …')
        children = await get_children(page)
        if not children:
            print('No children found — check account or API response.')
            await browser.close()
            return
        print(f'Found {len(children)} child(ren).')

        for child in children:
            child_id   = child['person_id']
            child_name = child['display_name']
            print(f'\n── {child_name} ──')

            classes = await get_child_classes(page, child_id)
            if not classes:
                print('  No classes found.')
                continue

            for cls in classes:
                await scrape_class(
                    page,
                    child_name,
                    child_id,
                    cls['class_id'],
                    cls['name'],
                    output_dir,
                )

        print('\nDone.')
        await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
