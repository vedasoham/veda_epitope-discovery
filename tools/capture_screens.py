#!/usr/bin/env python
"""Screenshot every page of the VEDA app.

Streamlit renders over a websocket after the HTML has loaded, so
`chrome --headless --screenshot` captures a blank page: the flag that would
wait, `--virtual-time-budget`, fast-forwards the timers the websocket needs
and the app never connects. This drives Chrome over the DevTools Protocol
instead, which can wait for the app to actually finish rendering, click the
home page's buttons, and capture the full scroll height rather than one
viewport.

Needs only Chrome and `websocket-client`, both already present in the
veda-ui environment -- no Playwright or Selenium install.

    python tools/capture_screens.py --out screenshots

Assumes the app is already serving (see --url). Start it with:

    streamlit run src/main.py --server.port 8599 --server.address 127.0.0.1 \
        --server.headless true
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
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import websocket  # websocket-client
except ImportError:
    sys.exit("websocket-client is required: it ships in the veda-ui env, so "
             "run this with that environment's python.")

STEP_LABELS = [
    "1. Upload & Filter", "2. NetMHCpan", "3. NetMHCIIpan", "4. GibbsCluster",
    "5. DeepLoc2", "6. DeepTMHMM", "7. Vaxign-ML", "8. AlgPred",
    "9. ToxinPred", "10. IL2Pred", "11. IL4Pred", "12. IFNEpitope",
    "13. Results", "14. Publication Figures",
]

#: Readiness probe. Streamlit keeps a status widget on screen while the script
#: is executing, so its absence plus a non-trivial amount of rendered text is
#: the signal that a page is done. Text length is reported so the caller can
#: also wait for it to stop changing -- a page that is still streaming charts
#: is "not running" between reruns.
READY_JS = """
(() => {
  const app = document.querySelector('[data-testid="stAppViewContainer"]');
  if (!app) return 'no-app|0';
  if (document.querySelector('[data-testid="stStatusWidget"]')) return 'running|0';
  const n = (app.innerText || '').length;
  const imgs = Array.from(document.querySelectorAll('img, .js-plotly-plot'));
  const pending = imgs.filter(e => e.tagName === 'IMG' && !e.complete).length;
  if (pending) return 'images|' + n;
  return 'ready|' + n;
})()
"""

#: Hide the floating "Deploy"/menu chrome and the running indicator so the
#: screenshots show the app rather than Streamlit's own toolbar.
HIDE_CHROME_CSS = """
[data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stStatusWidget"], footer, #MainMenu { display: none !important; }
"""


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

        self.ws = websocket.create_connection(target["webSocketDebuggerUrl"],
                                              timeout=90, max_size=None)
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call("Emulation.setDeviceMetricsOverride", {
            "width": self.width, "height": 1200, "deviceScaleFactor": self.scale,
            "mobile": False})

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

    # --- pages ------------------------------------------------------------

    def goto(self, url, settle=1.0, timeout=90):
        self.call("Page.navigate", {"url": url})
        self.wait_ready(timeout=timeout)
        time.sleep(settle)

    def wait_ready(self, timeout=90, stable_for=3):
        """Block until the app has rendered and stopped changing.

        "Stopped changing" means the rendered text length repeats across
        consecutive polls: a Streamlit page can briefly report itself idle
        between reruns while fragments are still filling in.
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

    def hide_chrome(self):
        self.js("""
        (() => {
          let s = document.getElementById('veda-shot-css');
          if (!s) { s = document.createElement('style'); s.id = 'veda-shot-css';
                    document.head.appendChild(s); }
          s.textContent = %s;
          return true;
        })()
        """ % json.dumps(HIDE_CHROME_CSS))

    def click_text(self, text, timeout=20):
        """Click the first button whose label contains `text`.

        Buttons are found by their rendered text because Streamlit does not
        put the widget key in the DOM. A real `.click()` is dispatched, which
        React picks up through its delegated listener.
        """
        expr = r"""
        (() => {
          const want = %s;
          // innerText reflects text-transform, and the theme uppercases
          // button labels, so compare case-insensitively.
          const norm = t => (t || '').replace(/\s+/g, ' ').trim().toLowerCase();
          const b = Array.from(document.querySelectorAll('button'))
            .find(el => norm(el.innerText).includes(norm(want)));
          if (!b) return false;
          b.scrollIntoView({block: 'center'});
          b.click();
          return true;
        })()
        """ % json.dumps(text)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.js(expr):
                self.wait_ready()
                time.sleep(0.6)
                return True
            time.sleep(0.4)
        return False

    #: The two blocks Streamlit sizes to their contents. Everything above
    #: them -- stAppViewContainer, stMain, and the body itself -- is sized to
    #: the viewport, so asking the document how tall it is answers with the
    #: window: 1200, always. Measuring those instead is why captures used to
    #: come out at whatever height the page happened to be when asked, and
    #: why the same page gave 1719 one run and 935 the next.
    CONTENT_BLOCKS = ("stMainBlockContainer", "stSidebarContent")

    def content_height(self):
        """How tall the rendered page actually is, in CSS pixels.

        The blocks themselves are measured through their descendants, not
        directly: the sidebar's container is stretched to the window like
        everything above it, so asking it its height answers with the
        viewport and the reading grows every time the viewport does.
        """
        return self.js("""
        (() => {
          const names = %s;
          let bottom = 0;
          names.forEach(name => {
            const root = document.querySelector(`[data-testid="${name}"]`);
            if (!root) return;
            root.querySelectorAll('*').forEach(el => {
              const r = el.getBoundingClientRect();
              if (r.width > 0 && r.height > 0 && r.bottom > bottom) {
                bottom = r.bottom;
              }
            });
          });
          return Math.ceil(bottom + window.scrollY);
        })()
        """ % json.dumps(list(self.CONTENT_BLOCKS))) or 0

    def shot(self, path, max_height=9000):
        """Capture the whole page, not just the viewport."""
        # Growing the viewport can reflow the page taller -- a wrapped line
        # unwraps, a chart re-draws -- so measure again after each resize and
        # stop once it stops growing, rather than trusting one reading.
        height = 0
        for _ in range(4):
            metrics = self.call("Page.getLayoutMetrics")
            size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
            want = int(min(max(self.content_height(), size.get("height", 0), 700),
                           max_height)) + 48
            if want <= height:
                break
            height = want
            self.call("Emulation.setDeviceMetricsOverride", {
                "width": self.width, "height": height,
                "deviceScaleFactor": self.scale, "mobile": False})
            time.sleep(0.5)
        data = self.call("Page.captureScreenshot",
                         {"format": "png", "captureBeyondViewport": True})
        Path(path).write_bytes(base64.b64decode(data["data"]))
        # Put the viewport back, or the next page renders at this height.
        self.call("Emulation.setDeviceMetricsOverride", {
            "width": self.width, "height": 1200,
            "deviceScaleFactor": self.scale, "mobile": False})
        return height


def trim_bottom(path, margin=64, floor=420, tol=14, scale=2):
    """Crop the dead space under the content.

    The measured height overshoots, because Streamlit's app container is sized
    to the viewport and reports a bottom edge below the last real element.

    Finding the true bottom is not "the last non-white row". The page has a
    tinted, vertically graded sidebar beside a white main column, and the
    sidebar carries its own faint vertical banding, so background rows are
    neither uniform nor equal to one another. Instead a background model is
    taken as the per-column median of the bottom slice of the image -- which
    is empty whenever there is anything to trim -- and a row counts as content
    where it departs from that model. If content reaches near the bottom the
    model would be polluted, but then there is nothing to crop and the
    function declines to act.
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


def first_project_id(app_dir="."):
    """The project to screenshot the step pages against.

    Read straight from the registry rather than passed in, so the script
    works with no arguments right after the app has been used.
    """
    path = Path(app_dir) / ".veda_projects.json"
    try:
        data = json.loads(path.read_text())
        for rec in data.get("projects", []):
            if rec.get("status") != "archived":
                return rec.get("id")
    except Exception:
        pass
    return None


def project_lock(project_id, app_dir="."):
    """The lock file inside a project's own folder, or None if not found."""
    try:
        data = json.loads((Path(app_dir) / ".veda_projects.json").read_text())
        for rec in data.get("projects", []):
            if rec.get("id") == project_id:
                return Path(rec.get("directory", "")) / ".veda_lock.json"
    except (OSError, ValueError):
        pass
    return None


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
                    help="id of the project to open for the step pages; "
                         "defaults to the first one in the registry")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--scale", type=float, default=2)
    ap.add_argument("--port", type=int, default=9333)
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    chrome = Chrome(port=args.port, width=args.width, scale=args.scale)
    written = []
    try:
        chrome.start()
        print(f"chrome up on {args.port}; capturing into {out}/")

        # --- home page, and each of its three panels ---------------------
        home = f"{args.url}/?view=home"
        # In the order the home page shows them.
        panels = [
            (None, "01-home"),
            ("New Run", "02-home-new-run"),
            ("Open a Run", "03-home-open-a-run"),
            ("View Results", "04-home-view-results"),
        ]
        for click, name in panels:
            chrome.goto(home)
            chrome.hide_chrome()
            if click and not chrome.click_text(click):
                print(f"  skip  {name}: no '{click}' button (nothing to open?)")
                continue
            chrome.hide_chrome()
            h = chrome.shot(out / f"{name}.png")
            trimmed = trim_bottom(out / f"{name}.png", scale=args.scale)
            written.append(f"{name}.png")
            print(f"  ok    {name}.png  ({args.width}x{(trimmed or h*args.scale)//args.scale})")

        # --- every step page ---------------------------------------------
        project_id = args.project or first_project_id()
        if not project_id:
            print("  skip  step pages: no project in the registry")
            return 0
        lock = project_lock(project_id)
        for i, label in enumerate(STEP_LABELS, start=5):
            # Each navigation opens a fresh Streamlit session against the same
            # server, so the page before this one still holds the project's
            # lock and its PID is still alive -- which put an "also open in
            # another window" warning down the sidebar of every step shot.
            # The lock is this capture's own, so it goes.
            if lock is not None and lock.exists():
                lock.unlink()
            qs = urllib.parse.urlencode({"p": project_id, "step": label})
            name = f"{i:02d}-step-{slugify(label)}"
            chrome.goto(f"{args.url}/?{qs}", timeout=180)
            chrome.hide_chrome()
            h = chrome.shot(out / f"{name}.png")
            trimmed = trim_bottom(out / f"{name}.png", scale=args.scale)
            written.append(f"{name}.png")
            print(f"  ok    {name}.png  ({args.width}x{(trimmed or h*args.scale)//args.scale})")
    finally:
        chrome.stop()
        lock = project_lock(args.project or first_project_id())
        if lock is not None and lock.exists():
            lock.unlink()

    print(f"\n{len(written)} screenshot(s) in {out.resolve()}")
    return 0 if written else 1


if __name__ == "__main__":
    sys.exit(main())
