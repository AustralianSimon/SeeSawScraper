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
| `ALL_IMAGES`   | `0`                     | Set to `1` to download every post, not just the newest |
| `RECENT_BATCH_SIZE` | `20`               | Posts per batch when `ALL_IMAGES` is off            |
| `RECENT_BATCHES` | `3`                   | Batches per class when `ALL_IMAGES` is off          |
| `TIMEZONE`     | `Australia/Brisbane`    | Timezone for post dates, folder names, and EXIF     |

## Usage

```bash
uv run python main.py
```

The first run logs in and saves the browser session to `.session.json`. Later runs reuse it and skip the login (and any CAPTCHA). Delete that file to force a fresh login.

Runs are incremental: when everything for a post has been saved, the script writes a `done.txt` marker into its folder, and posts with a marker are skipped next time. A post with a failed download has no marker, so it's retried on the next run.

### Recent posts vs. everything

By default the script fetches only the newest 60 posts in each class (3 batches of 20, roughly a few scrolls in the app), which is enough to catch up on new posts. Change `RECENT_BATCHES` and `RECENT_BATCH_SIZE` to fetch more or fewer. Set `ALL_IMAGES=1` to go back through each class's whole history. Do that for your first run.

### How posts are found

The script doesn't scroll the page. It calls the internal API the Seesaw web app uses:

1. `/api/person/parent/info` lists the children on the account.
2. `/api/person/parent/child_classes` lists each child's classes.
3. `/api/person/parent/class_feed` returns a class's posts in batches, newest first. Each batch has a `last_key` bookmark that fetches the next batch, which is what scrolling does in the app.
4. `/api/item_v2` fetches the remaining pages of multi-page posts.

### CAPTCHA

Seesaw sometimes shows a reCAPTCHA at login. The script waits up to 5 minutes for the login to complete. The browser runs headless by default, so if the login hangs, set `HEADLESS=false` in `.env`, re-run, and solve the CAPTCHA in the browser window. The session is saved afterwards, so you should only need to do this once, and you can then set `HEADLESS=true` again.

`diagnose_login.py` opens a visible browser, attempts the login, lists the page's interactive elements, and saves a screenshot to `landing_page.png`. Use it when Seesaw changes its login page and the selectors in `config.py` need updating.

## Output

```
output/
└── <Child Name>/
    └── 20260204_140749 <caption or tagged name>/
        ├── story.txt
        ├── story.json
        ├── post.json
        ├── done.txt
        ├── media_001.jpg
        ├── media_002.jpg
        └── ...
```

- Folder names start with the post date (`yyyyMMdd_HHmmss`, in `TIMEZONE`), followed by the first 60 characters of the caption. A post keeps its folder even if its caption is edited later.
- `story.txt` is the readable version: the date, who the post is about, the class name, the caption, and each page's caption labelled with its file (e.g. `media_002.jpg: We went to the garden`).
- `story.json` holds the same information in a fixed structure for other tools, with each page's caption linked to its file:
  ```json
  {
    "source": "seesaw",
    "id": "a1b2c3…",
    "child": "Child Name",
    "date": "2026-02-04T14:07:49+10:00",
    "create_date": 1770178069,
    "about": ["Everyone"],
    "class": "Kindy B",
    "text": "Hello kindy",
    "pages": [
      {"page": 1, "caption": "", "file": "media_001.jpg", "type": "image"},
      {"page": 2, "caption": "We went to the garden", "file": "media_002.jpg", "type": "image"}
    ]
  }
  ```
  `id` is Seesaw's post ID, `create_date` the post time as a Unix timestamp, `file` is `null` if that page's media didn't download, and `type` is `image` or `video` (from the file's type; `null` with no file).
- `post.json` holds the raw data Seesaw returned for the post. Its fields can change whenever Seesaw changes its API, so tools should read `story.json` instead.
- Each page of a post is saved as `media_NNN`, with the extension (`.jpg`, `.png`, `.gif`, `.mp4`, `.mov`, `.webm`) taken from the file type.
- `done.txt` marks a post as fully downloaded.

### Dates on photos

Each downloaded file is stamped with the post's date and time, so photo apps sort it correctly:

- JPEGs get `DateTimeOriginal`, `DateTimeDigitized`, and `DateTime` written into their EXIF data, plus the matching `OffsetTime` tags (e.g. `+10:00`). This doesn't re-encode the image, so there's no quality loss.
- Every file, including PNGs, GIFs, and videos (which have no EXIF), also gets its file modified time set to the post date.

Times use the `TIMEZONE` setting (default `Australia/Brisbane`), not the computer's clock, so running the script in a UTC container or on a machine in another timezone gives the same dates and folder names.

#### Dating photos downloaded earlier

Photos downloaded before dating was added have no EXIF dates. `backfill_dates.py` stamps them in place:

```bash
uv run python backfill_dates.py --dry-run      # show what would change
uv run python backfill_dates.py                # stamp everything under OUTPUT_DIR
uv run python backfill_dates.py /path/to/photos  # or any other folder
```

It looks in every subfolder of the folder you give it. For each folder that has media files, the date comes from its `story.json`, or failing that from the `yyyyMMdd_HHmmss` at the start of the folder name. That means it also works on post folders you've moved out of `output/`, as long as they keep their names. Folders with media but no date are listed and left alone. It's safe to run more than once.

#### Adding new story.json fields to earlier downloads

`story.json` files written before `source` and the pages' `type` were added don't have them, because finished posts aren't downloaded again. `backfill_story_fields.py` adds them in place:

```bash
uv run python backfill_story_fields.py --dry-run        # show what would change
uv run python backfill_story_fields.py                  # update everything under OUTPUT_DIR
uv run python backfill_story_fields.py /path/to/photos  # or any other folder
```

It finds every `story.json` under the folder, adds `"source": "seesaw"` and each page's `type` (from its file's extension, `null` with no file), and leaves fields that are already there alone. Media files aren't touched. It's safe to run more than once.

### Videos

The script currently saves each page's `composite_image_url`. For a video page this is probably a still image rather than the video. Seesaw's video fields haven't been confirmed yet: the script logs any URL it finds under a field with "video" in its name (`NOTE possible video field …`), and `post.json` keeps the full data so video downloads can be added.

### For tools reading the output

- Identify posts by `story.json`'s `source` + `id`, not the folder name. A class-wide post (e.g. tagged "Everyone") is saved under every child in the class, each copy with the same `id`.
- Import the files `story.json` lists, not everything in the folder.
- A folder without `done.txt` is unfinished: the download is in progress, or a page keeps failing.
- Media files' modified times are set to the post date, so they don't show when a file was last downloaded. Use the change time (ctime) or size to detect changes instead.

## Privacy

`.env` (credentials), `.session.json` (session cookies), and `output/` (your children's photos) are listed in `.gitignore`. Keep them out of version control.

## Notes

- This uses Seesaw's undocumented internal API, so it may break if Seesaw changes it.
- API requests send the `TIMEZONE` setting's current UTC offset to Seesaw (`_tz_offset` in `main.py`).
- Only use it on accounts you have access to.
