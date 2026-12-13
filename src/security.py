"""Input/export safety helpers: upload limits + spreadsheet formula injection."""
from pathlib import Path

import pandas as pd

MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB default upload cap


def sanitize_cell(value):
    """Prefix text cells starting with = + - @ (after whitespace) with a quote.

    Prevents spreadsheet formula injection when a value (e.g. a name or
    note) is opened in Excel/LibreOffice. Numbers are untouched.
    """
    if isinstance(value, str) and value:
        stripped = value.lstrip(" \t\r\n")
        if stripped[:1] in ("=", "+", "-", "@") or value[:1] in ("\t", "\r"):
            return "'" + value
    return value


def sanitize_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or len(df.columns) == 0:
        return df
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object:
            out[col] = out[col].map(sanitize_cell)
    return out


def check_upload(filename, size_bytes, allowed_exts, max_bytes=MAX_UPLOAD_BYTES):
    """Return an error string, or None if the upload is acceptable.

    Path-traversal guard: names containing separators or '..' are rejected
    outright — upload names are never used as filesystem paths by callers.
    """
    if not filename:
        return "No file selected (incomplete)."
    _name = str(filename)
    if "/" in _name or "\\" in _name or ".." in _name:
        return "Invalid file name (path-like names are not allowed). (incomplete)"
    ext = Path(str(filename)).suffix.lower().lstrip(".")
    allowed = {str(e).lower().lstrip(".") for e in allowed_exts}
    if ext not in allowed:
        return (f"File type '.{ext}' is not allowed. "
                f"Allowed: {', '.join(sorted(allowed))}. (incomplete)")
    try:
        size = int(size_bytes)
    except (TypeError, ValueError):
        size = 0
    if size > int(max_bytes):
        return (f"File is {size / 1024 / 1024:.1f} MB, above the "
                f"{int(max_bytes) / 1024 / 1024:.0f} MB limit. Split the file and upload again. (incomplete)")
    return None


def check_local_http_url(url):
    """Return `url` if it is an http(s) loopback URL without credentials.

    Test harnesses poll the local Streamlit server with urllib; allowing
    only loopback http(s) keeps file:/custom schemes, remote hosts and
    credential-embedded URLs out (bandit B310).
    """
    from urllib.parse import urlparse

    parsed = urlparse(str(url))
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(
            f"only http(s) URLs are allowed, got scheme {parsed.scheme!r}: {url!r}")
    if parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError(
            f"only loopback hosts are allowed, got {parsed.hostname!r}: {url!r}")
    if parsed.username or parsed.password:
        raise ValueError(f"URLs with embedded credentials are not allowed: {url!r}")
    return str(url)


def check_embedded_media(source):
    """Reject .xlsx uploads containing embedded media parts (xl/media/*).

    openpyxl Pillow-decodes embedded images while loading a workbook, so
    listing the zip parts (no decode) is the safe gate. `source` may be
    bytes, a file-like/UploadedFile, or a filesystem path. Returns an
    error string, or None if acceptable. Non-zip input (e.g. .csv data)
    returns None — the parser reports those errors itself.
    """
    import io
    import zipfile

    data = None
    if isinstance(source, (bytes, bytearray, memoryview)):
        data = bytes(source)
    elif isinstance(source, (str, Path)):
        try:
            data = Path(source).read_bytes()
        except OSError:
            return None
    else:
        getvalue = getattr(source, "getvalue", None)
        if callable(getvalue):
            data = getvalue()
        elif callable(getattr(source, "read", None)):
            try:
                pos = source.tell()
            except Exception:
                pos = None
            try:
                data = source.read()
            except Exception:
                data = None
            if pos is not None:
                try:
                    source.seek(pos)
                except Exception:
                    pass
    if not isinstance(data, (bytes, bytearray)):
        return None
    try:
        names = zipfile.ZipFile(io.BytesIO(bytes(data))).namelist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    media = [n for n in names if n.startswith("xl/media/")]
    if media:
        shown = ", ".join(media[:3]) + (" ..." if len(media) > 3 else "")
        return (f"Embedded media is not allowed ({shown}). "
                "Remove images from the workbook and upload again. (incomplete)")
    return None
