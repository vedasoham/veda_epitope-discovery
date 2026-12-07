"""Serving the built client from the same origin as the API.

WHY THIS IS WORTH TESTING AT ALL
--------------------------------
It is a four-line mount, and three things about it can break silently.

The mount is at "/", so if it is registered before the routers it swallows
the whole API and every endpoint returns index.html with a 200. A client
would then show a blank page and the server would look healthy.

`/api/...` for an endpoint that does not exist has to stay a JSON 404. If
the static mount answers it, every typo in a client fetch comes back as an
HTML page, and `api.ts` reports "Unexpected token '<'" instead of the
server's own sentence.

And a checkout with no bundle has to say which of the two things to do.
A bare 404 at "/" on a server that is running perfectly is the kind of
thing that costs an afternoon.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from veda.api.app import create_app


def built(folder):
    """A `dist/` as Vite leaves it: an index and a hashed asset."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(
        "<!doctype html><html><head><title>VEDA</title>"
        "<script type='module' src='/assets/index-abc123.js'></script>"
        "</head><body><div id='root'></div></body></html>")
    assets = folder / "assets"
    assets.mkdir()
    (assets / "index-abc123.js").write_text("console.log('veda')")
    (assets / "index-abc123.css").write_text(":root{--veda-teal:#00796b}")
    return folder


@pytest.fixture
async def served(app_dir, tmp_path):
    """A client against an app that has a built bundle behind it."""
    app = create_app(app_dir=app_dir, web_dist=built(tmp_path / "dist"))
    async with AsyncClient(transport=ASGITransport(app=app),
                           base_url="http://testserver") as client:
        yield client


@pytest.fixture
async def unbuilt(app_dir, tmp_path):
    app = create_app(app_dir=app_dir, web_dist=tmp_path / "nothing-here")
    async with AsyncClient(transport=ASGITransport(app=app),
                           base_url="http://testserver") as client:
        yield client


# --- with a bundle -----------------------------------------------------------

async def test_the_root_is_the_page(served):
    r = await served.get("/")
    assert r.status_code == 200
    assert "<div id='root'></div>" in r.text
    assert r.headers["content-type"].startswith("text/html")


async def test_the_hashed_assets_are_served(served):
    js = await served.get("/assets/index-abc123.js")
    assert js.status_code == 200
    assert js.text == "console.log('veda')"
    css = await served.get("/assets/index-abc123.css")
    assert css.status_code == 200
    assert "--veda-teal" in css.text


async def test_the_api_still_answers_under_the_page(served):
    """The mount is at "/" and is registered last. Registered first, it
    would answer for every endpoint with a 200 and an HTML body."""
    r = await served.get("/api/health")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert "version" in r.json()


async def test_a_missing_endpoint_is_still_json(served):
    """Not a page.

    `api.ts` reads `detail` out of the body to show the server's own
    sentence. An HTML 404 there surfaces to the user as a JSON parse error
    about an unexpected '<'.
    """
    r = await served.get("/api/no-such-thing")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert "detail" in r.json()


async def test_the_openapi_document_is_under_the_api_prefix(served):
    assert (await served.get("/api/openapi.json")).status_code == 200


async def test_an_unknown_page_is_a_404_and_not_the_app(served):
    """The client has no router, deliberately -- see App.tsx. So there is no
    deep link to fall back for, and pretending otherwise would turn every
    mistyped URL into a blank page instead of a 404."""
    r = await served.get("/not-a-page")
    assert r.status_code == 404


# --- without one -------------------------------------------------------------

async def test_a_checkout_with_no_bundle_says_what_to_do(unbuilt):
    r = await unbuilt.get("/")
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert "npm run build" in detail and "npm run dev" in detail
    # And the path it looked in, because the usual cause is an installed
    # copy whose bundle went somewhere else.
    assert "nothing-here" in detail


async def test_the_api_works_without_a_bundle(unbuilt):
    """Only the page is missing. Everything a script or a test drives is
    unaffected, which is also how the whole suite runs."""
    assert (await unbuilt.get("/api/health")).status_code == 200
    assert (await unbuilt.get("/api/steps")).status_code == 200
