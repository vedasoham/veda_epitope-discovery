"""Where an uploaded file is allowed to land.

Moved from `src/main.py` unchanged. It matters more under FastAPI than it
did under Streamlit, not less: an `UploadFile.filename` is a string from the
request body, and the framework does not sanitise it at all.
"""

import posixpath
from pathlib import Path

#: Read in 1 MiB pieces. Large enough that the syscall overhead disappears,
#: small enough that a 2 GB upload does not become 2 GB of resident memory.
CHUNK_BYTES = 1024 * 1024


def safe_path(upload_dir, filename):
    """Resolve an uploaded file's name to a path that cannot leave upload_dir.

    The name of an uploaded file is supplied by whoever made the request, not
    by the browser's file picker: Streamlit takes it straight from the
    multipart body (web/server/upload_file_request_handler.py) and applies
    only an extension check, which rejects a null byte and a wrong suffix but
    not a path. Two consequences, both verified against this Streamlit build:

      "../../../../tmp/x.fasta"  ->  escapes upload_dir
      "/etc/cron.d/x.fasta"      ->  ignores upload_dir entirely, because
                                     Path("/a") / "/b" is "/b"

    So the name is reduced to its basename and the result is then checked to
    be inside upload_dir before anything is written. Returns None for a name
    with no usable basename (".", "..", "" or a bare directory).
    """
    raw = str(filename or "")
    # Both separators: a name coming off the wire is not bound to this OS.
    base = raw.replace("\\", "/")
    base = posixpath.basename(posixpath.normpath(base))
    if base in ("", ".", "..", "/"):
        return None

    upload_dir = Path(upload_dir)
    candidate = (upload_dir / base).resolve()
    try:
        candidate.relative_to(upload_dir.resolve())
    except ValueError:
        # normpath+basename should make this unreachable; refuse rather than
        # trust that reasoning if the platform disagrees.
        return None
    return upload_dir / base


def write_stream(source, target, chunk_bytes=CHUNK_BYTES, progress=None):
    """Copy a file-like object to `target` without reading it all in first.

    `progress` is called with the running byte count. Returns the total.
    Streamlit's uploader hands over a fully buffered object, so this changes
    nothing there; FastAPI's `UploadFile` is a stream, and this is what keeps
    a multi-gigabyte FragPipe export off the heap.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with open(target, "wb") as out:
        while True:
            chunk = source.read(chunk_bytes)
            if not chunk:
                break
            if isinstance(chunk, str):
                chunk = chunk.encode("utf-8")
            out.write(chunk)
            written += len(chunk)
            if progress:
                progress(written)
    return written


class LocalFile:
    """A file already on disk, shaped like Streamlit's UploadedFile.

    Step 1 reads `.name`, `.size`, `.getvalue()` and `.getbuffer()` off
    whatever the uploader handed it. A file chosen out of the project's own
    folder is the same thing without the round trip through the browser, so
    it is presented the same way rather than making the step branch on where
    the bytes came from.

    The contents are read once, on first use, and kept -- the caller reads
    them more than once (parse, then write), and for a file on a network
    mount each read is a trip across the link.
    """

    __slots__ = ("path", "name", "_data")

    def __init__(self, path):
        self.path = Path(path)
        self.name = self.path.name
        self._data = None

    @property
    def size(self):
        try:
            return self.path.stat().st_size
        except OSError:
            return None

    def getvalue(self):
        if self._data is None:
            self._data = self.path.read_bytes()
        return self._data

    def getbuffer(self):
        return self.getvalue()

    def is_same_file(self, other):
        """True when writing to `other` would write onto this file itself."""
        try:
            return self.path.resolve() == Path(other).resolve()
        except (OSError, RuntimeError, ValueError):
            # ValueError: a name with a null byte in it, which never names
            # this file and must not take the write path down with it.
            return False
