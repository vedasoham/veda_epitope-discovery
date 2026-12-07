"""VEDA — Vaccine Epitope Discovery & Analysis.

The half of the application that does not care whether anybody is looking at
it: the project registry, the filesystem questions, the tool runners, the
job manager, and the HTTP API over all of them.

Everything under `veda.services` is pure Python. No web framework, no
session, no global mutable state belonging to a project. Inputs are
arguments, failures are exceptions or returned reports, and progress is a
callback. That rule is enforced by a test, not remembered.

`veda.api` is the only part that knows about HTTP.
"""

__version__ = "0.1.0"
