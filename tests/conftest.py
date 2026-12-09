"""Shared fixtures for the API tests.

The one rule that matters here: **every test gets its own `app_dir`.**
`projects.load_state(app_dir=None)` resolves to the real `~/.veda` state
file, so a test that forgets would not fail -- it would quietly overwrite
the user's actual project list. That has happened once already, in the
Streamlit tree, which is why `create_app` takes the argument at all.

`$VEDA_DATA_DIR` is the second half of the same rule, and it is autouse
because there is no argument to forget. `POST /projects` with no directory
makes a folder, and the default is `data/` in this checkout: a suite without
this fixture would not fail either, it would leave folders named after test
fixtures sitting in the source tree, mixed in with real run output.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from veda.api.app import create_app


@pytest.fixture
def app_dir(tmp_path):
    """Kept out of the way of tests that list `tmp_path` itself.

    The folder-browser tests assert on exactly what is in a directory, so
    the registry's own state folder must not be a sibling of their
    fixtures.
    """
    d = tmp_path / ".veda_state" / "app"
    d.mkdir(parents=True)
    return d


@pytest.fixture(autouse=True)
def data_root(tmp_path, monkeypatch):
    """Where this test's VEDA-made project folders go. See the module note.

    Returned rather than only set, because the tests about project creation
    assert on what lands in it. Not created: `config.data_root` promises
    that importing config or drawing a page makes no folder, and a fixture
    that created it would hide a `create` that failed to.
    """
    root = tmp_path / "veda-data"
    monkeypatch.setenv("VEDA_DATA_DIR", str(root))
    return root


@pytest.fixture
def browsable(tmp_path):
    """An empty folder with nothing of the harness's in it."""
    d = tmp_path / "browse_root"
    d.mkdir()
    return d


@pytest.fixture
def project_dir(tmp_path):
    d = tmp_path / "runs" / "a_project"
    d.mkdir(parents=True)
    return d


@pytest.fixture
def app(app_dir, tmp_path):
    # `web_dist` points at nothing on purpose. The default is the repo's own
    # `web/dist/`, so without this the suite would behave differently on a
    # machine where somebody had run `npm run build` -- a static mount at
    # "/" would be present in one run and absent in the next. The tests that
    # care about serving the client build their own folder.
    return create_app(app_dir=app_dir, web_dist=tmp_path / "no-client")


@pytest.fixture
async def client(app):
    """An httpx client speaking straight to the ASGI app, no socket.

    The lifespan hook runs, because the startup recovery scan and the
    shutdown stop-everything are both behaviour worth having under test.
    """
    from contextlib import AsyncExitStack
    from fastapi import FastAPI

    async with AsyncExitStack() as stack:
        await stack.enter_async_context(_lifespan(app))
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport,
                               base_url="http://veda.test") as c:
            yield c


def _lifespan(app):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def run():
        async with app.router.lifespan_context(app):
            yield

    return run()


@pytest.fixture(autouse=True)
def _clear_fs_cache():
    """Nothing is remembered across tests.

    `fsinfo` caches "does this exist" and "which steps have output" for ten
    seconds. A test that writes a file and then asks about it would
    otherwise get the answer from before the write -- and only sometimes,
    depending on how fast the suite ran.
    """
    from veda.services import fsinfo
    fsinfo.invalidate()
    yield
    fsinfo.invalidate()
