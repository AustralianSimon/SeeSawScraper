"""SeeSaw journal scraper.

Run:    uv run python main.py
Setup:  uv run playwright install chromium
"""
import asyncio
import datetime
import re
import sys
from pathlib import Path

# Ensure Unicode output works on Windows consoles
if sys.stdout.encoding and sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

from playwright.async_api import async_playwright, Page, BrowserContext

import config

_SESSION_FILE = Path('.session.json')


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def sanitize(name: str) -> str:
    """Strip characters illegal in Windows/Mac folder names."""
    name = re.sub(r'[<>:"/\\|?*\n\r\t]', '_', name)
    name = re.sub(r'\s+', ' ', name).strip().rstrip('.')
    return name[:120]


def ts_to_str(unix_ts: float) -> str:
    """Unix timestamp → 'yyyyMMdd_HHmmss' in local time."""
    return datetime.datetime.fromtimestamp(unix_ts).strftime('%Y%m%d_%H%M%S')


def ts_to_readable(unix_ts: float) -> str:
    """Unix timestamp → human-readable local date string for story.txt."""
    return datetime.datetime.fromtimestamp(unix_ts).strftime('%d %B %Y %I:%M %p')


# ─────────────────────────────────────────────────────────────────────────────
# Authenticated API helper
# ─────────────────────────────────────────────────────────────────────────────

_API_BASE = {'_bundle': 'me.see-saw.web_magiccam', '_tz_offset': '36000'}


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

# Batch sizes for class_feed. With ALL_IMAGES off, fetch RECENT_BATCHES batches
# of RECENT_BATCH_SIZE posts (the newest posts, roughly a few scrolls in the app).
FULL_BATCH_SIZE = 100
RECENT_BATCH_SIZE = 20
RECENT_BATCHES = 3


async def get_all_feed_items(page: Page, child_id: str, class_id: str) -> list[dict]:
    """Return item objects from class_feed, following last_key pagination.

    Fetches every post when ALL_IMAGES is on, otherwise only the newest few batches.
    """
    items: list[dict] = []
    start_key: str | None = None
    batch_size = FULL_BATCH_SIZE if config.get_all_images else RECENT_BATCH_SIZE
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
        if not config.get_all_images and batches >= RECENT_BATCHES:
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
        out.write_bytes(body)
        return out
    except Exception as exc:
        print(f'        WARN download failed: {exc}')
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Folder name
# ─────────────────────────────────────────────────────────────────────────────

def build_folder_name(item: dict) -> str:
    date_str = ts_to_str(item.get('create_date', 0))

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

    existing = {d.name for d in child_dir.iterdir() if d.is_dir()}

    print('      Fetching feed items …')
    raw_items = await get_all_feed_items(page, child_id, class_id)
    print(f'      {len(raw_items)} total posts.')

    for idx, obj in enumerate(raw_items, 1):
        item = obj['item']
        item_id    = item['item_id']
        share_token = item.get('share_token', '')
        num_pages  = item.get('num_pages', 1)
        folder_name = build_folder_name(item)

        if folder_name in existing:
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

        story_dir = child_dir / folder_name
        story_dir.mkdir(exist_ok=True)

        # story.txt
        summary = item.get('people_tags_summary', {}).get('objects', [])
        about    = ', '.join(s['name'] for s in summary if s.get('name'))
        text     = (item.get('text') or '').strip()
        date_str = ts_to_readable(item.get('create_date', 0))
        lines    = [
            f'Date:   {date_str}',
            f'About:  {about}',
            f'Class:  {class_name}',
        ]
        if text:
            lines += ['', text]
        (story_dir / 'story.txt').write_text('\n'.join(lines), encoding='utf-8')

        # Download one media file per page
        for j, pg in enumerate(pages, 1):
            img_url = pg.get('composite_image_url', '')
            if img_url:
                out = await download_media(page, img_url, story_dir / f'media_{j:03d}')
                if out:
                    print(f'        [{j}/{len(pages)}] {out.name}')

        existing.add(folder_name)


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
