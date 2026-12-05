# SeeSawScraper

Downloads the photos, videos, and captions from your children's [Seesaw](https://web.seesaw.me) journals so you have a local copy.

It logs in to Seesaw as a family member using a headless Chromium browser (via [Playwright](https://playwright.dev/python/)), then uses the same API the web app uses to find every child on the account, every class each child is in, and every post in each class feed. It then saves each post to its own folder.

## Requirements

- Python 3.13+
- [uv](https://docs.astral.sh/uv/)
- A Seesaw **family member** account (email and password)

## Setup

```bash
uv sync
uv run playwright install chromium
cp env.example .env
```

Then edit `.env` and set your Seesaw login:

| Variable       | Default                 | Description                                         |
|----------------|-------------------------|-----------------------------------------------------|
| `SS_USER`      | *(required)*            | Seesaw family account email                         |
| `SS_PASS`      | *(required)*            | Seesaw family account password                      |
| `OUTPUT_DIR`   | `output`                | Where downloads are saved                           |
| `URL`          | `https://app.seesaw.me` | Seesaw base URL                                     |
| `PAGE_TIMEOUT` | `60000`                 | Page and API timeout, in milliseconds               |
| `IMAGE_IDLE`   | `200000`                | Timeout for each media download, in milliseconds    |
| `HEADLESS`     | `true`                  | Set to `false` to show the browser window           |

## Usage

```bash
uv run python main.py
```

The first run logs in and saves the browser session to `.session.json`. Later runs reuse it and skip the login (and any CAPTCHA). Delete that file to force a fresh login.

Runs are incremental: a post whose folder already exists is skipped, so you can re-run the script to pick up new posts.

### CAPTCHA

Seesaw sometimes shows a reCAPTCHA at login. The script waits up to 5 minutes for the login to complete. The browser runs headless by default, so if the login hangs, set `HEADLESS=false` in `.env`, re-run, and solve the CAPTCHA in the browser window. The session is saved afterwards, so you should only need to do this once, and you can then set `HEADLESS=true` again.

`diagnose_login.py` opens a visible browser, attempts the login, lists the page's interactive elements, and saves a screenshot to `landing_page.png`. Use it when Seesaw changes its login page and the selectors in `config.py` need updating.

## Output

```
output/
└── <Child Name>/
    └── 20260204_140749 <caption or tagged name>/
        ├── story.txt
        ├── media_001.jpg
        ├── media_002.mp4
        └── ...
```

- Folder names start with the post date (`yyyyMMdd_HHmmss`, local time), followed by the first 60 characters of the caption.
- `story.txt` holds the date, who the post is about, the class name, and the full caption.
- Each page of a multi-page post is saved as `media_NNN`, with the extension (`.jpg`, `.png`, `.gif`, `.mp4`, `.mov`, `.webm`) taken from the file type.

## Privacy

`.env` (credentials), `.session.json` (session cookies), and `output/` (your children's photos) are listed in `.gitignore`. Keep them out of version control.

## Notes

- This uses Seesaw's undocumented internal API, so it may break if Seesaw changes it.
- API requests send a fixed timezone offset of UTC+10 (`_tz_offset` in `main.py`).
- Only use it on accounts you have access to.
