"""Build script that compiles the web UI's Tailwind stylesheet ahead of time.

Reads `src/roundtable/web/static/input.css`, scans the static HTML and JavaScript files in that
directory, and writes minified CSS to `src/roundtable/web/static/app.css` via `pytailwindcss`.
"""

import sys
from pathlib import Path

import pytailwindcss

STATIC_DIR = (
    Path(__file__).resolve().parent.parent / "src" / "roundtable" / "web" / "static"
)


def build_css(static_dir: Path = STATIC_DIR) -> Path:
    """Compile the Tailwind CSS bundle for the web UI into a single minified stylesheet.

    Args:
        static_dir: Directory containing `input.css` and receiving `app.css`.

    Returns:
        Path to the generated `app.css` file.

    Raises:
        FileNotFoundError: `input.css` does not exist inside `static_dir`.
        subprocess.CalledProcessError: The Tailwind CLI exits with a non-zero status.
    """
    input_css = static_dir / "input.css"
    output_css = static_dir / "app.css"
    if not input_css.is_file():
        raise FileNotFoundError(f"missing Tailwind input stylesheet: {input_css}")
    pytailwindcss.run(
        [
            "--cwd",
            str(static_dir),
            "-i",
            input_css.name,
            "-o",
            output_css.name,
            "--minify",
        ],
        auto_install=True,
    )
    return output_css


def main() -> int:
    """Build `app.css` and print its byte size."""
    out = build_css()
    print(f"built {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
