from os import getenv
from dotenv import load_dotenv

load_dotenv()

get_all_images = bool(getenv('ALL_IMAGES', 0))

headless = getenv('HEADLESS', 'true').strip().lower() not in ('0', 'false', 'no', 'off')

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