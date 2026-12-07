# VEDA — frontend

React + TypeScript, built by Vite, talking to the FastAPI backend in
`../veda`. One origin: Vite proxies `/api` in development and the API serves
the built files in production, so the client's API base is the string `/api`
in both and there is no environment switch to get wrong.

## Running it

```bash
# terminal 1 — the API
cd .. && .venv/bin/python -m uvicorn --factory veda.api.app:create_app \
         --host 127.0.0.1 --port 8611

# terminal 2 — the page
npm run dev          # http://localhost:5173
```

`VEDA_API` overrides the proxy target if the API is somewhere other than
`http://127.0.0.1:8611`.

```bash
npm test             # vitest, jsdom, no server needed
npm run typecheck    # tsc -b over src and tests
npm run build        # typecheck, then a production bundle into dist/
npm run lint         # oxlint
```

`dist/` is **tracked in git**, so that installing VEDA from a clone needs no
Node.js (decision 28.3, closed in Phase 5 — see `../CUTOVER.md`). It is not
rebuilt automatically, and a stale bundle is a page that disagrees with the
source while every test passes. Rebuild and commit it when the client
changes in a way somebody is meant to see:

```bash
npm run build && git add dist
```

## Layout

| Path | What is in it |
| --- | --- |
| `src/styles/theme.css` | Every design token. Colours, gradients, shadows, radii, motion, layout. Light and dark. Nothing else defines a colour. |
| `src/lib/thresholds.ts` | Per-metric warn/hot thresholds and per-metric bar scales. The server sends readings; this decides what counts as hot. |
| `src/lib/api.ts` | `fetch` wrapper, the session id, and `socketUrl`. |
| `src/lib/types.ts` | Mirrors `veda/api/schemas.py`. A field renamed there is a break here. |
| `src/lib/format.ts` | Bytes, percentages, temperatures, relative times, short paths. |
| `src/lib/glossary.ts` | The terms the tooltips explain. |
| `src/components/` | The pieces: tooltip, banner, resource monitor, icons, sidebar, directory picker, project card. |
| `src/pages/Home.tsx` | The project list, creating a project, relocating a missing one. |
| `src/App.tsx` | The shell: project list, or one project. |
| `tests/` | Vitest. `setup.ts` holds the fetch router and the WebSocket stand-in. |

## Three decisions worth knowing before changing anything

**The session id is in `sessionStorage`, not `localStorage`.** Two tabs must
be two sessions, because that is what makes the project lock do its job. In
`localStorage` they would be one session and a second tab would silently be
told it already holds the lock.

**Server refusals are shown word for word.** The backend writes its
messages for the person reading them — why Docker cannot be given a folder
with a colon in its path, why a folder more than one level below an existing
one is refused. A client that paraphrases ends up with two explanations that
drift apart. `api.ts` extracts `detail` and the components render it.

**An absent sensor is omitted, never shown as "N/A".** A laptop with no GPU
gains nothing from two tiles that say N/A forever; it loses the glance value
of the tiles that do say something. `ResourceMonitor` drops any tile whose
value is `null`.

**Figures are built as data, drawn in the browser.** `lib/plotspec.ts` turns
`(records, options)` into a Plotly spec and touches nothing else: no fetch,
no DOM, no library. That is what makes "restyle with no server round trip"
testable — two specs can be compared, and a test can assert that no request
happened between them. `lib/plotly.ts` is the only module that imports
plotly.js, and it imports it dynamically, so the nine pages that draw
nothing do not pay 1.2 MB for the one that does.

## Layout, continued

| Path | What is in it |
| --- | --- |
| `src/lib/plotspec.ts` | A figure's whole appearance as a pure function. No I/O. |
| `src/lib/plotly.ts` | The only place plotly.js is imported. Draw, purge, rasterise, and the self-contained HTML export. |
| `src/components/StepRunner.tsx` | The run controls for any step, built from the server's description of it. |
| `src/components/FiguresPanel.tsx` | Step 14: the grid, the toolbar, saving into the project. |
| `src/components/FigureCustomizer.tsx` | The right-hand slide-over: sixteen controls for one figure. |
| `src/components/ResultsPanel.tsx` | Step 13: three KPI cards, the per-tool table, streaming downloads. |
| `src/pages/Step.tsx` | One step's panel. Switches once, by step, for the results views. |
