"""Is Docker usable here, and is the DeepTMHMM image already pulled?

Advisory only. It decides what Step 6 tells the user; it never decides
whether a run is allowed. The worker re-checks Docker itself and fails with
its own message, so a wrong answer here costs a misleading caption.

Moved out of main.py, where it was `@st.cache_data(ttl=30)`. The cache is
reimplemented here as a plain dict with a timestamp, because the TTL is the
point -- the probe shells out twice and Step 6 redraws on every keystroke --
and because `st.cache_data` ties it to a Streamlit session.
"""

import shutil
import subprocess
import time

import config

#: Seconds to trust a reading. Long enough that typing in the page does not
#: shell out, short enough that starting Docker is noticed while the user is
#: still looking at the step.
TTL_SECONDS = 30

#: Docker can block for a long time against a wedged daemon; the page cannot.
PROBE_TIMEOUT = 15

_cache = {}


class Readiness:
    """Whether Docker answered, and what it said about the image."""

    __slots__ = ("ok", "reason", "image_present", "image_size", "checked_at")

    def __init__(self, ok, reason, image_present=False, image_size=None):
        self.ok = ok
        self.reason = reason
        self.image_present = image_present
        self.image_size = image_size
        self.checked_at = time.time()

    def __iter__(self):
        """Unpacks as the old 4-tuple, so existing call sites keep working."""
        return iter((self.ok, self.reason, self.image_present,
                     self.image_size))

    def as_dict(self):
        return {"ok": self.ok, "reason": self.reason,
                "image_present": self.image_present,
                "image_size": self.image_size}


def _probe(image_prefix):
    if not shutil.which("docker"):
        return Readiness(False, "No 'docker' binary on PATH.")
    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT)
    except Exception as exc:
        return Readiness(False, f"Could not run docker: {exc}")
    if info.returncode != 0:
        detail = (info.stderr or "").strip().splitlines()
        return Readiness(
            False, detail[-1][:200] if detail else "Docker daemon not reachable.")

    image_present, image_size = False, None
    try:
        # Repository, not tag: biolib tags the image with a version UUID that
        # changes whenever DTU republishes the app.
        images = subprocess.run(
            ["docker", "images", "--format", "{{.Repository}}\t{{.Size}}",
             image_prefix],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT)
        for line in (images.stdout or "").strip().splitlines():
            if line.strip():
                image_present = True
                parts = line.split("\t")
                image_size = parts[1] if len(parts) > 1 else None
                break
    except Exception:
        pass

    return Readiness(True, f"Docker {info.stdout.strip()}",
                     image_present, image_size)


def deeptmhmm_readiness(image_prefix=None, ttl=TTL_SECONDS, force=False):
    """Cached probe. Returns a Readiness, which also unpacks as a 4-tuple."""
    image_prefix = image_prefix or config.TMHMM_LOCAL_IMAGE_PREFIX
    cached = _cache.get(image_prefix)
    if cached and not force and time.time() - cached.checked_at < ttl:
        return cached
    result = _probe(image_prefix)
    _cache[image_prefix] = result
    return result


def clear_cache():
    _cache.clear()
