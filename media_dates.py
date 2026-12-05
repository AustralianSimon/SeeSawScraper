"""Stamp a post's date onto media files (EXIF for JPEGs, modified time for all)."""
import datetime
import os
from pathlib import Path

import piexif

# File types the scraper downloads.
MEDIA_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.mp4', '.mov', '.webm'}


def set_media_date(path: Path, when: datetime.datetime) -> None:
    """Stamp the post date onto a downloaded media file.

    JPEGs get DateTimeOriginal, DateTimeDigitized and DateTime written into their
    EXIF without re-encoding the image. Every file (including PNG, GIF and video,
    which have no EXIF) also gets its modified time set to the post date.
    """
    if path.suffix.lower() in ('.jpg', '.jpeg'):
        stamp = when.strftime('%Y:%m:%d %H:%M:%S').encode()
        try:
            exif = piexif.load(str(path))
        except Exception:
            exif = {}
        for ifd in ('0th', 'Exif', 'GPS', 'Interop', '1st'):
            exif.setdefault(ifd, {})
        exif.setdefault('thumbnail', None)
        exif['0th'][piexif.ImageIFD.DateTime] = stamp
        exif['Exif'][piexif.ExifIFD.DateTimeOriginal] = stamp
        exif['Exif'][piexif.ExifIFD.DateTimeDigitized] = stamp
        try:
            exif_bytes = piexif.dump(exif)
        except Exception:
            # Existing EXIF that piexif can't re-encode: keep just the dates.
            exif_bytes = piexif.dump({
                '0th': {piexif.ImageIFD.DateTime: stamp},
                'Exif': {piexif.ExifIFD.DateTimeOriginal: stamp,
                         piexif.ExifIFD.DateTimeDigitized: stamp},
            })
        try:
            piexif.insert(exif_bytes, str(path))
        except Exception as exc:
            print(f'        WARN could not write EXIF to {path.name}: {type(exc).__name__} {exc}')
    ts = when.timestamp()
    os.utime(path, (ts, ts))
