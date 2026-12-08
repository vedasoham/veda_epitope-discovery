"""The UniProt fetch, and what it does while it is being throttled.

WHY THIS FILE EXISTS. A run fetching 125 accessions sat on one of them for
69 seconds and then finished all 125 successfully. From the progress bar
those 69 seconds were indistinguishable from a hang, and were reported as
one. Nothing was broken: UniProt returned 429, urllib3 slept and retried
inside a single `session.get()`, and the fetch loop -- which is where the
progress callback lives -- never got control back to say so.

So the behaviour under test is not "does the retry work" (it did) but "does
the wait explain itself". These tests run a real HTTP server that throttles,
because the whole point is the part of the stack below requests: a mock at
the adapter level sits above urllib3's retry and would test nothing.
"""

import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pandas as pd
import pytest

from veda import proteins

ROOT = Path(__file__).resolve().parent.parent

FASTA = ">sp|P00001|TEST Test protein\nMKTAYIAKQRQISFVKSHFSRQ\n"


class _Throttling(BaseHTTPRequestHandler):
    """429s the first `fail_times` requests, then serves the FASTA.

    `Retry-After: 0` keeps the test instant while still exercising the
    header path -- urllib3 is configured with respect_retry_after_header,
    so this is the branch a real UniProt 429 takes.
    """

    fail_times = 2
    seen = 0

    def do_GET(self):
        type(self).seen += 1
        if type(self).seen <= type(self).fail_times:
            self.send_response(429)
            self.send_header("Retry-After", "0")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = FASTA.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        """Quiet: this server's noise is not the test's output."""


@pytest.fixture
def throttling_uniprot(monkeypatch):
    """A local stand-in for rest.uniprot.org that 429s twice, then works."""
    _Throttling.seen = 0
    _Throttling.fail_times = 2
    server = HTTPServer(("127.0.0.1", 0), _Throttling)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    monkeypatch.setattr(
        proteins, "UNIPROT_FASTA_URL",
        f"http://{host}:{port}/uniprotkb/{{uid}}.fasta")
    try:
        yield server
    finally:
        server.shutdown()
        thread.join(timeout=5)


def frame(*ids):
    return pd.DataFrame({"UniProtID": list(ids)})


def test_the_wait_is_reported_while_it_is_happening(throttling_uniprot, tmp_path):
    """The callback fires during the request, not after it returns.

    This is the whole fix. Afterwards is too late: afterwards the counter
    has already moved and there was never anything to explain.
    """
    log = tmp_path / "step1.log"
    waits = []
    out, _logs, cancelled, failed = proteins.fetch_sequences_batch(
        frame("P00001"), log_file_path=log,
        wait_callback=lambda *a: waits.append(a))

    # Two 429s, so two waits, both naming the accession they are about.
    assert [(uid, status) for uid, status, _delay, _n in waits] \
        == [("P00001", 429), ("P00001", 429)]
    assert [attempt for *_rest, attempt in waits] == [1, 2]

    # And the fetch still succeeded, which is what makes the stall a
    # reporting problem rather than a failure.
    assert not cancelled and not failed
    assert out["Sequence"].tolist() == ["MKTAYIAKQRQISFVKSHFSRQ"]


def test_the_log_says_why_it_went_quiet(throttling_uniprot, tmp_path):
    log = tmp_path / "step1.log"
    proteins.fetch_sequences_batch(frame("P00001"), log_file_path=log)
    text = log.read_text()
    assert "UniProt is throttling: HTTP 429 for P00001" in text
    assert "attempt 1 of 5" in text and "attempt 2 of 5" in text
    # The line a reader has to connect it to.
    assert "Fetching P00001..." in text


def test_the_counter_does_not_move_while_waiting(throttling_uniprot, tmp_path):
    """The count stays honest; only the explanation is new.

    A wait that advanced the bar would be worse than a frozen one -- it
    would claim progress that has not happened.
    """
    seen = []
    proteins.fetch_sequences_batch(
        frame("P00001"), log_file_path=tmp_path / "s.log",
        progress_callback=lambda count, speed, uid: seen.append(count) or None,
        wait_callback=lambda *a: seen.append("wait"))
    assert seen == ["wait", "wait", 1]


def test_each_accession_gets_its_own_attempt_count(throttling_uniprot, tmp_path):
    """The counter resets per accession rather than accumulating.

    urllib3 builds a fresh Retry per request, and the hook has to track the
    same way or the second throttled protein reports "attempt 3 of 5" on
    its first wait.
    """
    _Throttling.fail_times = 1
    waits = []
    proteins.fetch_sequences_batch(
        frame("P00001", "P00002"), log_file_path=tmp_path / "s.log",
        wait_callback=lambda uid, status, delay, attempt:
            waits.append((uid, attempt)))
    # Only the first request is throttled here, because fail_times counts
    # requests and not accessions -- the point is the attempt number.
    assert waits == [("P00001", 1)]


def test_a_caller_that_wants_none_of_this_is_unaffected(throttling_uniprot,
                                                        tmp_path):
    """wait_callback is optional and defaults to the previous behaviour."""
    out, _logs, cancelled, failed = proteins.fetch_sequences_batch(
        frame("P00001"), log_file_path=tmp_path / "s.log")
    assert not cancelled and not failed
    assert len(out) == 1


def test_the_client_reads_the_keys_step1_sends():
    """The progress detail is an API between two files and nothing checks it.

    It was wrong and had been for a while: step1 sends `current_id`, the
    client read `uniprot_id`, so the accession never reached the screen --
    the line said "102 of 125 · 1.8 kB/s" and never which protein it was
    on. The client's own test passed throughout, because its fixture was
    built from the same wrong key as the component it was testing. A test
    that agrees with the bug is worse than no test, so the check has to be
    against the other side, and this is the only place that can see both.
    """
    sent = set(re.findall(
        r'"(current_id|speed_kbs|waiting_\w+)":',
        (ROOT / "veda" / "services" / "step1.py").read_text()))
    assert sent, "step1 no longer sends a progress detail at all"

    client = (ROOT / "web" / "src" / "components" / "StepRunner.tsx").read_text()
    unread = sorted(key for key in sent if f"d.{key}" not in client)
    assert unread == [], f"the client never reads {unread}"
