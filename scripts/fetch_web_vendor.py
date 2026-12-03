"""Download pinned frontend libraries for the web UI into `static/vendor/`.

Stores local copies of `marked`, `DOMPurify`, `KaTeX` (with its `.woff2` font files), and
`Mermaid` under `src/roundtable/web/static/vendor/` so the hub serves Markdown, math, and
diagram rendering completely offline.
"""

import re
import sys
from pathlib import Path

import httpx

VENDOR_DIR = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "roundtable"
    / "web"
    / "static"
    / "vendor"
)

MARKED_VERSION = "15.0.7"
DOMPURIFY_VERSION = "3.2.4"
KATEX_VERSION = "0.16.21"
MERMAID_VERSION = "11.4.1"

STATIC_FILES: dict[str, str] = {
    "marked.min.js": f"https://cdn.jsdelivr.net/npm/marked@{MARKED_VERSION}/marked.min.js",
    "purify.min.js": f"https://cdn.jsdelivr.net/npm/dompurify@{DOMPURIFY_VERSION}/dist/purify.min.js",
    "katex/katex.min.js": f"https://cdn.jsdelivr.net/npm/katex@{KATEX_VERSION}/dist/katex.min.js",
    "katex/katex.min.css": f"https://cdn.jsdelivr.net/npm/katex@{KATEX_VERSION}/dist/katex.min.css",
    "mermaid.min.js": f"https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/dist/mermaid.min.js",
}


def download_file(client: httpx.Client, url: str, dest: Path) -> bytes:
    """Download one vendor asset and verify it is not an HTML error page.

    Args:
        client: Shared HTTP client for downloading CDN bundles.
        url: Source CDN URL for the pinned asset.
        dest: Target path inside the local vendor directory.

    Returns:
        The raw bytes written to `dest`.

    Raises:
        httpx.HTTPError: The HTTP request failed or returned a non-success status.
        ValueError: The downloaded payload is empty or looks like an HTML page.
    """
    resp = client.get(url)
    resp.raise_for_status()
    data = resp.content
    if not data:
        raise ValueError(f"empty payload from {url}")
    head = data[:64].lstrip().lower()
    if head.startswith((b"<!doctype", b"<html")):
        raise ValueError(f"unexpected HTML error response from {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return data


def fetch_all(vendor_dir: Path = VENDOR_DIR) -> list[Path]:
    """Fetch all pinned JavaScript, CSS, and KaTeX font assets into `vendor_dir`.

    Args:
        vendor_dir: Root directory receiving the vendored files.

    Returns:
        Sorted list of every file path written under `vendor_dir`.

    Raises:
        httpx.HTTPError: A download fails.
        ValueError: A downloaded asset fails validation.
    """
    written: list[Path] = []
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for rel_path, url in STATIC_FILES.items():
            dest = vendor_dir / rel_path
            data = download_file(client, url, dest)
            written.append(dest)
            if rel_path == "katex/katex.min.css":
                font_names = sorted(
                    set(re.findall(r"url\(fonts/([^)]+\.woff2)\)", data.decode("utf-8")))
                )
                for font_name in font_names:
                    font_url = (
                        f"https://cdn.jsdelivr.net/npm/katex@{KATEX_VERSION}"
                        f"/dist/fonts/{font_name}"
                    )
                    font_dest = vendor_dir / "katex" / "fonts" / font_name
                    download_file(client, font_url, font_dest)
                    written.append(font_dest)
    return sorted(written)


def main() -> int:
    """Download all vendor assets and print a summary count and total size."""
    paths = fetch_all()
    total = sum(p.stat().st_size for p in paths)
    print(f"fetched {len(paths)} vendor files ({total} bytes) into {VENDOR_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
