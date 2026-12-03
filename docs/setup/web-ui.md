# Web UI setup and CSS rebuild guide

`roundtable-hub` serves a browser UI at `/ui/` alongside the terminal human client (`roundtable`). Both clients use the same stateless HTTP endpoints (`GET /status`, `GET /human/events`, `POST /human/line`), so you can inspect the transcript or run commands from either client at any time.

## Opening the web UI

1. Start the hub:
   ```sh
   uv run roundtable-hub
   ```
2. Open `http://127.0.0.1:8765/ui/` in your browser (or the port passed to `--port`).
3. Pass `--no-web` to `roundtable-hub` if you want the hub to serve MCP and CLI routes only.

## Rebuilding the Tailwind CSS bundle

`src/roundtable/web/static/app.css` is precompiled and committed so the hub needs no Node.js installation or internet access at runtime. If you edit classes in `src/roundtable/web/static/index.html`, `src/roundtable/web/static/app.js`, or `src/roundtable/web/static/input.css`, rebuild `app.css` with:

```sh
uv run --with pytailwindcss python scripts/build_web_css.py
```

On its first run, `pytailwindcss` downloads the standalone `tailwindcss` binary into its package cache (`auto_install=True`).
