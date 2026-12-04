# T23: unified right sidebar with collapsible sections

For the README, web UI section:

- Folded **Tasks** and **Asks** directly into the right sidebar (`#settings-panel`) alongside **Roster**, **Session Controls**, and **Limits** (`src/roundtable/web/static/index.html`, `src/roundtable/web/static/app.js`), eliminating separate competing slide-out drawers.
- Clicking any sidebar section header collapses or expands that section, with collapse state and sidebar visibility persisted in browser `localStorage` (`rt:sidebar-collapsed`, `rt:sidebar-open`).
- The top-bar **Tasks** and **Asks** badge buttons reveal and expand their section inside the sidebar when hidden/collapsed, or collapse it when already expanded.
