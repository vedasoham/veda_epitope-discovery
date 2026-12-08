#!/usr/bin/env python
"""Screenshot every page of the VEDA app.

Drives Chrome over the DevTools Protocol. `chrome --headless --screenshot`
is not enough: the page is a React SPA that fetches its content after the
HTML has loaded, so a plain screenshot catches an empty `<div id="root">`,
and the flag that would wait -- `--virtual-time-budget` -- fast-forwards the
timers the app needs. CDP can wait for the app to actually finish, click its
way through the pipeline, and capture the full scroll height rather than one
viewport.

PORTED FROM THE STREAMLIT VERSION. The Chrome driver below (start/stop/
call/js/goto/wait_ready/click/shot) and `trim_bottom` carry over almost
unchanged -- they were written against the protocol, not against Streamlit.
Three things did change, and they are the whole of the difference:

  * There is no router. `pages/Step.tsx` is reached by clicking a sidebar
    row, not by a query string, so the step pages are captured by walking
    the sidebar inside one session rather than by navigating fourteen times.
    That is also faster and truer to what a user sees.

  * Readiness is a different question. Streamlit kept a status widget on
    screen while its script ran; here the signals are "#root has children",
    "nothing is in flight", "no panel is saying Loading", and "every Plotly
    figure has drawn an SVG". The in-flight count comes from a fetch
    wrapper installed before any application code runs.

  * The resource monitor never stops. It is fed by a WebSocket at ~2 s
    intervals, so page text never settles; the stability check measures the
    main column with `[aria-label="Machine resources"]` left out.

Needs Chrome and a WebSocket client. `websockets` comes with
uvicorn[standard], so it is in the app environment by construction;
`websocket-client`, which the Streamlit version used, does not -- it arrived
with pybiolib's dependency chain and leaves with it. Either will do.

    python tools/capture_screens.py --out screenshots

Assumes the app is already serving (see --url). Start it with:

    VEDA_PORT=8599 VEDA_OPEN=0 veda

or, from a checkout:

    .venv/bin/python -m uvicorn --factory veda.api.app:create_app \
        --host 127.0.0.1 --port 8599
"""

import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

#: The fourteen steps, in sidebar order. Only used to name files and to say
#: how many rows were expected; the rows themselves are read off the page.
STEP_LABELS = [
    "1. Upload & Filter", "2. NetMHCpan", "3. NetMHCIIpan", "4. GibbsCluster",
    "5. DeepLoc2", "6. DeepTMHMM", "7. Vaxign-ML", "8. AlgPred",
    "9. ToxinPred", "10. IL2Pred", "11. IL4Pred", "12. IFNEpitope",
    "13. Results", "14. Publication Figures",
]

#: Installed before any application script runs, so the counter exists by the
#: time React's first fetch goes out. XMLHttpRequest is not wrapped: the
#: client uses fetch everywhere (see web/src/lib/api.ts).
INFLIGHT_JS = """
(() => {
  window.__vedaInflight = 0;
  const real = window.fetch;
  window.fetch = function (...args) {
    window.__vedaInflight += 1;
    return real.apply(this, args).finally(() => { window.__vedaInflight -= 1; });
  };
})();
"""

#: Readiness. Returns "<state>|<size>", where size is the length of the main
#: column's text with the resource monitor excluded -- the caller waits for
#: that to stop changing, and the monitor would never let it.
READY_JS = """
(() => {
  const root = document.getElementById('root');
  if (!root || !root.firstElementChild) return 'empty|0';
  if ((window.__vedaInflight | 0) > 0) return 'fetching|0';

  const text = (() => {
    const main = document.querySelector('main') || root;
    let n = 0;
    Array.from(main.children).forEach(child => {
      if (child.querySelector('[aria-label="Machine resources"]')) return;
      if (child.matches('[aria-label="Machine resources"]')) return;
      n += (child.innerText || '').length;
    });
    return n;
  })();

  if (/Loading/i.test(root.innerText || '')) return 'loading|' + text;
  if (Array.from(document.images).some(i => !i.complete)) return 'images|' + text;
  // A Plotly container with no <svg class="main-svg"> has not drawn yet.
  const plots = Array.from(document.querySelectorAll('.js-plotly-plot'));
  if (plots.some(p => !p.querySelector('svg.main-svg'))) return 'plotting|' + text;
  return 'ready|' + text;
})()
"""

#: Motion is the enemy of a reproducible screenshot: the sidebar's next-step
#: dot pulses, cards have hover transitions, and the slide-over animates in.
#: Nothing is hidden -- unlike Streamlit, the app has no chrome of its own to
#: remove -- it is only held still.
STILL_CSS = """
*, *::before, *::after {
  animation: none !important;
  transition: none !important;
  caret-color: transparent !important;
}
"""


def ws_connect(url, timeout=90):
    """A WebSocket, from whichever client library is installed.

    `websockets` first: it comes with uvicorn[standard], so it is present
    wherever the app can run. `websocket-client` second, for a checkout that
    still has it.
    """
    try:
        from websockets.sync.client import connect
    except ImportError:
        pass
    else:
        return _Websockets(connect(url, max_size=None, open_timeout=timeout))

    try:
        import websocket  # websocket-client
    except ImportError:
        sys.exit("no WebSocket client: install `websockets` (it ships with "
                 "uvicorn[standard], so the app environment has it) or run "
                 "this with that environment's python.")
    return _WebsocketClient(
        websocket.create_connection(url, timeout=timeout, max_size=None))


class _Websockets:
    def __init__(self, conn):
        self.conn = conn

    def send(self, text):
        self.conn.send(text)

    def recv(self, timeout=90):
        return self.conn.recv(timeout=timeout)

    def close(self):
        self.conn.close()


class _WebsocketClient:
    def __init__(self, conn):
        self.conn = conn

    def send(self, text):
        self.conn.send(text)

    def recv(self, timeout=90):
        self.conn.settimeout(timeout)
        return self.conn.recv()

    def close(self):
        self.conn.close()


class Chrome:
    """A headless Chrome, spoken to over the DevTools Protocol."""

    def __init__(self, port=9333, width=1600, scale=2):
        self.port = port
        self.width = width
        self.scale = scale
        self.profile = Path(tempfile.mkdtemp(prefix="veda-shots-"))
        self.proc = None
        self.ws = None
        self._id = 0

    # --- lifecycle --------------------------------------------------------

    def start(self):
        binary = (shutil.which("google-chrome") or shutil.which("chromium")
                  or shutil.which("google-chrome-stable"))
        if not binary:
            raise RuntimeError("no Chrome or Chromium on PATH")
        self.proc = subprocess.Popen(
            [binary, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--hide-scrollbars", "--mute-audio",
             f"--remote-debugging-port={self.port}",
             f"--user-data-dir={self.profile}",
             f"--window-size={self.width},1200",
             "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        target = None
        for _ in range(60):
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{self.port}/json/list", timeout=1) as r:
                    tabs = json.load(r)
                target = next((t for t in tabs if t.get("type") == "page"), None)
                if target:
                    break
            except (urllib.error.URLError, OSError, json.JSONDecodeError):
                pass
            time.sleep(0.25)
        if not target:
            raise RuntimeError("Chrome never exposed a debuggable page")

        self.ws = ws_connect(target["webSocketDebuggerUrl"], timeout=90)
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call("Page.addScriptToEvaluateOnNewDocument",
                  {"source": INFLIGHT_JS})
        self.viewport(1200)

    def stop(self):
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)

    # --- protocol ---------------------------------------------------------

    def call(self, method, params=None):
        """One CDP command, and its result.

        Events arrive interleaved with replies on the same socket, so this
        reads until it sees the reply carrying its own id and drops anything
        else -- no event this script needs is only observable that way.
        """
        self._id += 1
        mid = self._id
        self.ws.send(json.dumps({"id": mid, "method": method,
                                 "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") != mid:
                continue
            if "error" in msg:
                raise RuntimeError(f"{method}: {msg['error']}")
            return msg.get("result", {})

    def js(self, expression):
        res = self.call("Runtime.evaluate", {
            "expression": expression, "returnByValue": True,
            "awaitPromise": True})
        return res.get("result", {}).get("value")

    def viewport(self, height):
        self.call("Emulation.setDeviceMetricsOverride", {
            "width": self.width, "height": int(height),
            "deviceScaleFactor": self.scale, "mobile": False})

    # --- pages ------------------------------------------------------------

    def goto(self, url, settle=0.6, timeout=90):
        self.call("Page.navigate", {"url": url})
        self.wait_ready(timeout=timeout)
        time.sleep(settle)

    def wait_ready(self, timeout=90, stable_for=3):
        """Block until the app has rendered and stopped changing.

        "Stopped changing" means the measured text length repeats across
        consecutive polls. A panel can report itself idle for one poll
        between two fetches -- the step detail, then its filter summary --
        so one reading is not enough.
        """
        deadline = time.time() + timeout
        last, repeats = None, 0
        while time.time() < deadline:
            state = self.js(READY_JS) or "none|0"
            status, _, size = str(state).partition("|")
            if status == "ready":
                if size == last:
                    repeats += 1
                    if repeats >= stable_for:
                        return True
                else:
                    repeats, last = 0, size
            else:
                repeats, last = 0, None
            time.sleep(0.4)
        return False

    def hold_still(self):
        self.js("""
        (() => {
          let s = document.getElementById('veda-shot-css');
          if (!s) { s = document.createElement('style'); s.id = 'veda-shot-css';
                    document.head.appendChild(s); }
          s.textContent = %s;
          return true;
        })()
        """ % json.dumps(STILL_CSS))

    def click(self, expression, timeout=20, settle=0.6):
        """Run a JS expression that returns an element, and click it.

        A real `.click()` is dispatched, which React picks up through its
        delegated listener. The expression is retried until the element
        exists, because a panel may still be fetching when we ask.
        """
        expr = """
        (() => {
          const el = (() => { %s })();
          if (!el) return false;
          el.scrollIntoView({block: 'center'});
          el.click();
          return true;
        })()
        """ % expression
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.js(expr):
                self.wait_ready()
                time.sleep(settle)
                return True
            time.sleep(0.4)
        return False

    def click_text(self, text, selector="button"):
        """Click the first `selector` whose rendered text contains `text`."""
        return self.click("""
          const want = %s;
          const norm = t => (t || '').replace(/\\s+/g, ' ').trim().toLowerCase();
          return Array.from(document.querySelectorAll(%s))
            .find(el => norm(el.innerText).includes(norm(want)));
        """ % (json.dumps(text), json.dumps(selector)))

    def content_height(self):
        """How tall the rendered page actually is, in CSS pixels.

        Measured through the descendants of #root rather than off the
        document: the shell is `min-height: 100vh` with a flex sidebar, so
        the document's own height answers with the viewport and the reading
        grows every time the viewport does. (In the Streamlit version this
        had to name two Streamlit containers; #root covers it here.)
        """
        return self.js("""
        (() => {
          const root = document.getElementById('root');
          if (!root) return 0;
          let bottom = 0;
          root.querySelectorAll('*').forEach(el => {
            const r = el.getBoundingClientRect();
            if (r.width > 0 && r.height > 0 && r.bottom > bottom) bottom = r.bottom;
          });
          return Math.ceil(bottom + window.scrollY);
        })()
        """) or 0

    def shot(self, path, max_height=12000):
        """Capture the whole page, not just the viewport."""
        # Growing the viewport can reflow the page taller -- a wrapped line
        # unwraps, a figure grid re-columns -- so measure again after each
        # resize and stop once it stops growing, rather than trusting one
        # reading. The figure grid makes this load-bearing: it is two
        # columns at 1213 px and one below that.
        height = 0
        for _ in range(4):
            metrics = self.call("Page.getLayoutMetrics")
            size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
            want = int(min(max(self.content_height(), size.get("height", 0), 700),
                           max_height)) + 48
            if want <= height:
                break
            height = want
            self.viewport(height)
            time.sleep(0.5)
        data = self.call("Page.captureScreenshot",
                         {"format": "png", "captureBeyondViewport": True})
        Path(path).write_bytes(base64.b64decode(data["data"]))
        # Put the viewport back, or the next page renders at this height.
        self.viewport(1200)
        return height


def trim_bottom(path, margin=64, floor=420, tol=14, scale=2):
    """Crop the dead space under the content.

    The measured height overshoots, because the shell is sized to the
    viewport and reports a bottom edge below the last real element.

    Finding the true bottom is not "the last non-white row". The page has a
    tinted, vertically graded sidebar beside a lighter main column, and the
    sidebar carries its own faint banding, so background rows are neither
    uniform nor equal to one another. Instead a background model is taken as
    the per-column median of the bottom slice of the image -- which is empty
    whenever there is anything to trim -- and a row counts as content where
    it departs from that model. If content reaches near the bottom the model
    would be polluted, but then there is nothing to crop and the function
    declines to act.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    with Image.open(path) as im:
        arr = np.asarray(im.convert("RGB")).astype(np.int16)
    h = arr.shape[0]
    if h <= floor:
        return None

    tail = arr[int(h * 0.94):, :, :]
    if tail.shape[0] < 8:
        return None
    bg = np.median(tail, axis=0)                       # (width, 3)
    rows = np.any(np.abs(arr - bg).max(axis=2) > tol, axis=1)

    idx = np.nonzero(rows)[0]
    if idx.size == 0:
        return None
    last = int(idx[-1])
    if last > h * 0.9:          # content runs to the bottom: nothing to trim
        return None
    cut = int(min(h, max(last + 1 + margin, floor)))
    if cut >= h:
        return None
    with Image.open(path) as im:
        im.crop((0, 0, im.width, cut)).save(path)
    return cut


def api_get(url, path, timeout=10):
    """One GET against the running app.

    The project list comes from the API rather than from the registry file,
    which is a change from the Streamlit version: the registry moved out of
    the checkout and into $VEDA_HOME in Phase 4, and reading it here would
    be a second copy of the rule for where it lives. The server already
    knows.
    """
    req = urllib.request.Request(f"{url.rstrip('/')}/api{path}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def release_lock(url, project_id, session, timeout=10):
    """Give the project's lock back.

    Opening a project takes a lock keyed to the browser session. Without
    this, the next person to open it is told it is held elsewhere until the
    lock goes stale -- which is exactly the complaint the lock exists to
    answer, arriving from the screenshot tool.
    """
    if not (project_id and session):
        return False
    req = urllib.request.Request(
        f"{url.rstrip('/')}/api/projects/{project_id}/lock", method="DELETE",
        headers={"X-VEDA-Session-Id": session})
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except (urllib.error.URLError, OSError):
        return False


def slugify(text):
    keep = [c.lower() if c.isalnum() else "-" for c in text]
    out = "".join(keep)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://127.0.0.1:8599")
    ap.add_argument("--out", default="screenshots")
    ap.add_argument("--project", default=None,
                    help="name or id of the project to open for the step "
                         "pages; defaults to the first one the API lists")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--scale", type=float, default=2)
    ap.add_argument("--port", type=int, default=9333)
    ap.add_argument("--steps-only", action="store_true",
                    help="skip the home page")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    try:
        health = api_get(args.url, "/health")
    except (urllib.error.URLError, OSError) as exc:
        return f"no app at {args.url}: {exc}\nStart it first -- see --help."
    print(f"app at {args.url}: {health.get('status', '?')}")

    projects = [p for p in api_get(args.url, "/projects")
                if p.get("status") != "archived"]
    wanted = args.project
    project = None
    if wanted:
        project = next((p for p in projects
                        if wanted in (p.get("id"), p.get("name"))), None)
        if project is None:
            return f"no project called {wanted!r}; the API lists " \
                   f"{[p.get('name') for p in projects]}"
    elif projects:
        project = projects[0]

    chrome = Chrome(port=args.port, width=args.width, scale=args.scale)
    written = []
    session = None
    try:
        chrome.start()
        print(f"chrome up on {args.port}; capturing into {out}/")

        def capture(name):
            chrome.hold_still()
            h = chrome.shot(out / f"{name}.png")
            trimmed = trim_bottom(out / f"{name}.png", scale=args.scale)
            written.append(f"{name}.png")
            tall = int((trimmed or h * args.scale) // args.scale)
            print(f"  ok    {name}.png  ({args.width}x{tall})")

        chrome.goto(args.url)
        session = chrome.js("sessionStorage.getItem('veda-session-id')")

        n = 1
        if not args.steps_only:
            capture(f"{n:02d}-home")
            n += 1
            # Creating a project is a panel rather than a page, and it has
            # two states worth a picture. By default it is a name and the
            # folder VEDA will make; the directory browser is behind
            # "Choose a folder myself", for a share or an adoption.
            if chrome.click_text("New project"):
                capture(f"{n:02d}-home-new-project")
                n += 1
                if chrome.click_text("Choose a folder myself"):
                    capture(f"{n:02d}-home-choose-folder")
                    n += 1
                else:
                    print("  skip  the folder browser: no button to open it")
            else:
                print("  skip  the new-project panel: no button to open it")
            chrome.goto(args.url)

        if project is None:
            print("  skip  step pages: the API lists no project")
            return 0 if written else "nothing captured"

        print(f"opening {project['name']}")
        opened = chrome.click("""
          const name = %s;
          const card = Array.from(document.querySelectorAll('article'))
            .find(a => (a.innerText || '').includes(name));
          if (!card) return null;
          return Array.from(card.querySelectorAll('button'))
            .find(b => (b.innerText || '').trim().toLowerCase() === 'open');
        """ % json.dumps(project["name"]), timeout=30)
        if not opened:
            return f"could not open {project['name']}: no Open button on its card"
        session = chrome.js("sessionStorage.getItem('veda-session-id')") or session

        rows = chrome.js("""
        Array.from(document.querySelectorAll(
          'nav[aria-label="Pipeline steps"] li button'))
          .map(b => (b.innerText || '').replace(/\\s+/g, ' ').trim())
        """) or []
        if len(rows) != len(STEP_LABELS):
            print(f"  warn  sidebar has {len(rows)} rows, expected "
                  f"{len(STEP_LABELS)}")

        for index, row in enumerate(rows):
            label = STEP_LABELS[index] if index < len(STEP_LABELS) else row
            if not chrome.click("""
              const want = %s;
              return Array.from(document.querySelectorAll(
                'nav[aria-label="Pipeline steps"] li button'))[%d];
            """ % (json.dumps(row), index), timeout=30):
                print(f"  skip  {label}: row would not click")
                continue
            chrome.wait_ready(timeout=180)
            name = f"{n:02d}-step-{slugify(label)}"
            capture(name)
            n += 1

            # Step 14's customizer is a slide-over, so it is the second
            # thing on that page worth a picture.
            if "Figures" in label and chrome.click_text("Customize"):
                capture(f"{n:02d}-figures-customizer")
                n += 1
                chrome.js("document.activeElement && document.activeElement.blur()")
                chrome.click_text("Close") or chrome.js("""
                  (() => { const e = new KeyboardEvent('keydown',
                     {key: 'Escape', bubbles: true});
                   document.dispatchEvent(e); return true; })()
                """)
    finally:
        chrome.stop()
        if project is not None and release_lock(args.url, project["id"], session):
            print(f"released the lock on {project['name']}")

    print(f"\n{len(written)} screenshot(s) in {out.resolve()}")
    return 0 if written else "nothing captured"


if __name__ == "__main__":
    sys.exit(main())
