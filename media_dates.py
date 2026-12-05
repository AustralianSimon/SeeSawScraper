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
        # EXIF offset tags, e.g. '+10:00', when the date carries a timezone
        offset = when.strftime('%z')
        offset = f'{offset[:3]}:{offset[3:]}'.encode() if offset else None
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
        if offset:
            for tag in (piexif.ExifIFD.OffsetTime, piexif.ExifIFD.OffsetTimeOriginal,
                        piexif.ExifIFD.OffsetTimeDigitized):
                exif['Exif'][tag] = offset
        try:
            exif_bytes = piexif.dump(exif)
        except Exception:
            # Existing EXIF that piexif can't re-encode: keep just the dates.
            dates = {piexif.ExifIFD.DateTimeOriginal: stamp,
                     piexif.ExifIFD.DateTimeDigitized: stamp}
            if offset:
                dates[piexif.ExifIFD.OffsetTimeOriginal] = offset
            exif_bytes = piexif.dump({'0th': {piexif.ImageIFD.DateTime: stamp}, 'Exif': dates})
        try:
            piexif.insert(exif_bytes, str(path))
        except Exception as exc:
            print(f'        WARN could not write EXIF to {path.name}: {type(exc).__name__} {exc}')
    ts = when.timestamp()
    os.utime(path, (ts, ts))
