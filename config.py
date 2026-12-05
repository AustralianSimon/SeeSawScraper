from os import getenv
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def env_bool(name: str, default: bool) -> bool:
    value = getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() not in ('0', 'false', 'no', 'off')


# ALL_IMAGES on: page through each class feed to the very first post.
# Off (default): only fetch the newest few batches, like a few scrolls in the app.
get_all_images = env_bool('ALL_IMAGES', False)

# How much to fetch per class when ALL_IMAGES is off: RECENT_BATCHES batches of
# RECENT_BATCH_SIZE posts each (default 3 x 20 = the newest 60 posts).
recent_batch_size = max(1, int(getenv('RECENT_BATCH_SIZE') or 20))
recent_batches = max(1, int(getenv('RECENT_BATCHES') or 3))

headless = env_bool('HEADLESS', True)

# Timezone for post dates, folder names and EXIF. Pinned (rather than using the
# machine's clock) so a run in a UTC container gives the same results.
timezone = ZoneInfo(getenv('TIMEZONE') or 'Australia/Brisbane')

page_timeout = int(getenv('PAGE_TIMEOUT', 60000))
images_idle = int(getenv('IMAGE_IDLE', 200000))

base_url = getenv('URL', 'https://app.seesaw.me').rstrip('/')
username = getenv('SS_USER')
password = getenv('SS_PASS')
output_dir = getenv('OUTPUT_DIR', 'output')

pageElement = {
    # ── Login UI ──────────────────────────────────────────────────────────────
    # app.seesaw.me goes directly to #/login (role selection) — no landing "Log In" step
    'family_member_btn':  'button:has-text("Family Member")',
    'email_input':        'input[type="email"], input[name="email"]',
    'password_input':     'input[type="password"]',
    'login_submit':       'button:has-text("Family Member Sign In")',
    # ── Post-login URL guard ───────────────────────────────────────────────────
    'home_url_pattern':   '**/family/**',
    'logged_in_indicator': '#/family/',
    # ── SeeSaw REST API endpoints (relative paths) ─────────────────────────────
    'api_user_info':     '/api/person/parent/info',
    'api_child_classes': '/api/person/parent/child_classes',
    'api_class_feed':    '/api/person/parent/class_feed',
    'api_item_v2':       '/api/item_v2',
}