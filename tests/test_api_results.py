"""The result-viewing endpoints: the MHC table, its summary, and the logos.

What these pin, beyond the happy paths:

* **The index never blocks the request.** The first call to `/results`
  starts a build and answers `indexing: true`. A client polls. That costs
  one extra round trip on a file that indexes in half a second and is the
  difference between a slow page and a server that looks hung on a file ten
  times the size.
* **The index is not written into the repository, or into the user's home
  by accident.** It goes beside the result file, and the fallback goes under
  the app directory the test was given -- which is the same rule the project
  registry follows, and for the same reason.
* **A name in a URL cannot name a file outside the folder it is for.**
"""

import asyncio
import json

import pytest

from veda.services import resultsdb


async def make_project(client, directory, name="Viewed"):
    r = await client.post("/api/projects",
                          json={"name": name, "directory": str(directory)})
    assert r.status_code == 201, r.text
    return r.json()


def hits(*rows):
    return [{"protein_id": p, "peptide": q, "allele": a,
             "affinity": aff, "rank": rank, "level": lvl}
            for p, q, a, aff, rank, lvl in rows]


SAMPLE = hits(
    ("P1", "AAAAAAAAA", "HLA-A01:01", 12.5, 0.10, "SB"),
    ("P1", "AAAAAAAAA", "HLA-B07:02", 980.0, 3.40, ""),
    ("P1", "CCCCCCCCC", "HLA-A01:01", 140.0, 1.20, "WB"),
    ("P2", "DDDDDDDDD", "HLA-A01:01", 44.0, 0.40, "SB"),
    ("P2", "EEEEEEEEE", "HLA-B07:02", 300.0, 1.90, "WB"),
)

HEADER = ("G Gn  Num           Sequence       Core o of ip  IP il  IL dp  DP "
          "dl  DL Annotation sS   Self bgG bgG bgS bgScor cS cScore")
DS_ROW = ("G  0    0         AQVSRAWNVL  AQVSRAWNV o  0 ip -99 il -99 "
          "dp -99 dl -99    Peplist sS  2.615 bgG   2 bgS  0.230 cS  2.431")


def write_netmhc(project_dir, step_key="netmhcpan", records=SAMPLE):
    folder = project_dir / step_key
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "netmhc_results.json").write_text(json.dumps(records))
    return folder


def write_gibbs(project_dir, logos=((1, 1), (2, 1), (2, 2))):
    """A finished run. `logos` is (solution's group count, cluster) pairs,
    spelled the way GibbsCluster spells them: `gibbs.2g_group1-001.png`."""
    stamped = project_dir / "gibbscluster" / "836591"
    (stamped / "res").mkdir(parents=True)
    (stamped / "logos").mkdir()
    for groups in (1, 2, 3):
        (stamped / "res" / f"gibbs.{groups}g.ds.out").write_text(
            HEADER + "\n" + DS_ROW + "\n")
    for groups, cluster in logos:
        png = stamped / "logos" / f"gibbs.{groups}g_group{cluster}-001.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(40))
    return stamped


async def settled(client, url, tries=50, **params):
    """A page, once the index is built. Polls, as a client would.

    Not a sleep of a fixed length: the build is fast, and a test that waits
    a flat half second for it is a test that is slow on every machine to
    cover one that is slow on none.
    """
    for _ in range(tries):
        r = await client.get(url, params=params)
        if r.status_code != 200 or not r.json().get("indexing"):
            return r
        await asyncio.sleep(0.02)
    pytest.fail(f"{url} never finished indexing")


# --- which steps have a table at all -----------------------------------------

async def test_a_step_that_does_not_predict_binding_says_so(client, project_dir):
    project = await make_project(client, project_dir)
    r = await client.get(f"/api/projects/{project['id']}/steps/deeploc2/results")
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "NetMHCpan" in detail and "NetMHCIIpan" in detail


async def test_an_unknown_step_is_a_404_that_lists_the_real_ones(
        client, project_dir):
    project = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/algpred2/results")
    assert r.status_code == 404
    assert "This build has" in r.json()["detail"]


async def test_a_raghava_step_has_no_binding_table_either(client, project_dir):
    """Steps 8-12 run and produce a CSV, but not peptide/allele binding.
    The viewer is for the two MHC steps and says so."""
    project = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/algpred/results")
    assert r.status_code == 400
    assert "8. AlgPred" in r.json()["detail"]


async def test_a_step_that_has_not_run_says_run_it_first(client, project_dir):
    project = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/netmhcpan/results")
    assert r.status_code == 404
    assert "Run it first" in r.json()["detail"]


# --- the index does not block the request -------------------------------------

async def test_the_first_call_starts_the_index_and_says_it_is_building(
        client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    first = await client.get(url)
    assert first.status_code == 200
    body = first.json()
    assert body["indexing"] is True
    assert body["rows"] == []
    # The columns are known before any row is: a client can draw the table
    # head and its loading state from the first response.
    assert body["columns"] == list(resultsdb.COLUMNS)
    assert (await settled(client, url)).json()["indexing"] is False


async def test_polling_does_not_start_a_second_build_of_the_same_file(
        client, project_dir, monkeypatch):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    builds = []
    real = resultsdb.ensure

    def counted(*args, **kwargs):
        builds.append(args[0])
        return real(*args, **kwargs)

    monkeypatch.setattr(resultsdb, "ensure", counted)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    await asyncio.gather(*(client.get(url) for _ in range(5)))
    await settled(client, url)
    assert len(builds) == 1


async def test_a_rerun_is_not_served_the_previous_runs_rows(
        client, project_dir):
    """Run the step again and the table must show the new run.

    The index is remembered by result path, and a finished build used to be
    handed back whenever no current index was found -- which is precisely
    the state a re-run leaves behind. The rows that came back were the
    previous run's, under the new run's heading: a different allele
    selection, the same table, nothing on screen saying so. That is the
    failure this file exists to make impossible, so it is pinned here and
    not left to the one in the router.
    """
    project = await make_project(client, project_dir)
    folder = write_netmhc(project_dir)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    first = await settled(client, url)
    assert [row["peptide"] for row in first.json()["rows"]][:1] == ["AAAAAAAAA"]

    # The step runs again over a different allele selection. A real re-run
    # rewrites the result file; the size changes, so the index is stale.
    again = hits(("P9", "WWWWWWWWW", "H-2-Kd", 9.0, 0.05, "SB"))
    (folder / "netmhc_results.json").write_text(json.dumps(again))

    rows = (await settled(client, url)).json()["rows"]
    assert [row["peptide"] for row in rows] == ["WWWWWWWWW"]
    assert [row["allele"] for row in rows] == ["H-2-Kd"]


async def test_a_rerun_that_cleaned_up_its_index_is_not_a_500(
        client, project_dir):
    """The same re-run, with the index deleted rather than outdated.

    NetMHCpan's own cleanup pass keeps the tool's output -- the JSON, the
    stats, the log -- and sweeps the rest of the folder, and the index is
    not one of the files it keeps. So this is what a re-run actually looks
    like on disk, and handing back the remembered path meant opening a file
    that was no longer there: `sqlite3.OperationalError: unable to open
    database file`, surfacing in the panel as a bare 500 under a run that
    had just succeeded.
    """
    project = await make_project(client, project_dir)
    folder = write_netmhc(project_dir)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    await settled(client, url)

    again = hits(("P9", "YYYYYYYYY", "H-2-Db", 7.0, 0.07, "SB"))
    (folder / "netmhc_results.json").write_text(json.dumps(again))
    (folder / "netmhc_results.sqlite").unlink()

    answer = await settled(client, url)
    assert answer.status_code == 200, answer.text
    assert [row["peptide"] for row in answer.json()["rows"]] == ["YYYYYYYYY"]


async def test_an_index_that_cannot_be_written_says_the_results_are_safe(
        client, project_dir, monkeypatch):
    """A full disk is about the cache, not about the run.

    507 and not 500, and the sentence says the results are still on disk,
    because the thing that failed is derived state the user can delete and
    rebuild -- and because somebody reading "could not index" after an
    overnight run needs to know in the same breath that the run survived.
    """
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(resultsdb, "ensure", full)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    answer = await settled(client, url)
    assert answer.status_code == 507
    detail = answer.json()["detail"]
    assert "netmhc_results.json" in detail
    assert "still on disk" in detail


async def test_a_failed_build_is_retried_rather_than_remembered(
        client, project_dir, monkeypatch):
    """The failure is not cached. A file that fails once is tried again.

    The remembered task is popped before its result is read, so a transient
    failure -- a disk that was full for a minute -- does not leave the
    table permanently broken for the life of the server process.
    """
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    calls = []
    real = resultsdb.ensure

    def once(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == 1:
            raise ValueError("a half-written file")
        return real(*args, **kwargs)

    monkeypatch.setattr(resultsdb, "ensure", once)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    first = await settled(client, url)
    assert first.status_code == 500
    assert "a half-written file" in first.json()["detail"]

    rows = (await settled(client, url)).json()["rows"]
    assert [row["peptide"] for row in rows][:1] == ["AAAAAAAAA"]
    assert len(calls) == 2


async def test_the_index_lands_beside_the_results_not_in_the_app_dir(
        client, project_dir, app_dir):
    project = await make_project(client, project_dir)
    folder = write_netmhc(project_dir)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    await settled(client, url)
    assert (folder / "netmhc_results.sqlite").is_file()
    assert not list(app_dir.rglob("*.sqlite"))


async def test_the_result_file_is_never_rewritten_by_viewing_it(
        client, project_dir):
    project = await make_project(client, project_dir)
    folder = write_netmhc(project_dir)
    before = (folder / "netmhc_results.json").read_bytes()
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    await settled(client, url)
    assert (folder / "netmhc_results.json").read_bytes() == before


# --- paging, filtering, sorting ----------------------------------------------

async def test_a_page_says_what_its_numbers_are_of(client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    body = (await settled(client, url, limit=2, level="SB")).json()
    assert body["total"] == 5
    assert body["matched"] == 2
    assert len(body["rows"]) == 2


async def test_an_empty_level_is_reported_as_nb(client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    url = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    body = (await settled(client, url, level="nb")).json()
    assert body["matched"] == 1
    assert body["rows"][0]["peptide"] == "AAAAAAAAA"


async def test_a_sort_column_that_does_not_exist_is_refused_with_the_list(
        client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/netmhcpan/results",
        params={"sort": "affinity; DROP TABLE hits"})
    assert r.status_code == 422
    assert "Sortable columns" in r.json()["detail"]


async def test_an_unknown_binding_level_explains_nb(client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/netmhcpan/results",
        params={"level": "strong"})
    assert r.status_code == 422
    assert "NB" in r.json()["detail"]


async def test_the_page_size_has_a_ceiling(client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/netmhcpan/results",
        params={"limit": 100000})
    assert r.status_code == 422


# --- the facets ---------------------------------------------------------------

async def test_the_facets_are_what_the_filters_should_offer(
        client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    base = f"/api/projects/{project['id']}/steps/netmhcpan/results"
    await settled(client, base)
    body = (await client.get(base + "/facets")).json()
    assert {f["name"]: f["count"] for f in body["levels"]} == {
        "SB": 2, "WB": 2, "NB": 1}
    assert [f["name"] for f in body["alleles"]] == [
        "HLA-A01:01", "HLA-B07:02"]
    assert body["n_peptides"] == 4 and body["n_proteins"] == 2


# --- the summary --------------------------------------------------------------

async def test_the_summary_says_where_its_numbers_came_from(
        client, project_dir):
    project = await make_project(client, project_dir)
    write_netmhc(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/netmhcpan/results/summary")
    ).json()
    assert body["source"] == "scan"
    assert body["n_peptides"] == 4
    assert body["n_sb"] == 2


async def test_a_summary_of_a_run_that_has_not_happened_is_not_a_404(
        client, project_dir):
    """The step panel has to render before the step has ever been run.

    Zeros with `source: none` say "nothing here yet"; a 404 would make the
    client decide what to draw from an error.
    """
    project = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/netmhcpan/results/summary")
    ).json()
    assert body["source"] == "none"
    assert body["n_peptides"] == 0


async def test_each_mhc_step_reports_its_own_cutoffs(client, project_dir):
    """Class II's thresholds are not class I's, and the response says so."""
    project = await make_project(client, project_dir)
    write_netmhc(project_dir, "netmhcpan")
    write_netmhc(project_dir, "netmhciipan")
    base = f"/api/projects/{project['id']}/steps"
    one = (await client.get(base + "/netmhcpan/results/summary")).json()
    two = (await client.get(base + "/netmhciipan/results/summary")).json()
    assert one["cutoffs"] == {"strong": 0.5, "weak": 2.0}
    assert two["cutoffs"] == {"strong": 1.0, "weak": 5.0}


# --- GibbsCluster -------------------------------------------------------------

async def test_every_clustering_solution_is_offered(client, project_dir):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/solutions")).json()
    assert [s["groups"] for s in body["solutions"]] == [1, 2, 3]


async def test_a_solution_table_has_the_documented_columns(client, project_dir):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/solutions/"
        "gibbs.2g.ds.out")).json()
    assert body["groups"] == 2
    assert body["columns"][:4] == ["Gn", "Num", "Sequence", "Core"]
    assert body["total"] == 1
    assert body["rows"][0]["Sequence"] == "AQVSRAWNVL"


async def test_a_solution_that_is_not_there_lists_the_ones_that_are(
        client, project_dir):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/solutions/"
        "gibbs.9g.ds.out")
    assert r.status_code == 404
    assert "gibbs.2g.ds.out" in r.json()["detail"]


async def test_asking_another_step_for_solutions_is_refused(
        client, project_dir):
    project = await make_project(client, project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/netmhcpan/solutions")
    assert r.status_code == 400
    assert "GibbsCluster" in r.json()["detail"]


async def test_the_logo_gallery_gives_a_url_per_cluster(client, project_dir):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/logos")).json()
    assert [(i["groups"], i["cluster"]) for i in body["images"]] == [
        (1, 1), (2, 1), (2, 2)]
    assert body["images"][0]["url"].endswith(
        "/logos/gibbs.1g_group1-001.png")
    assert body["solutions"] == ["gibbs.1g.ds.out", "gibbs.2g.ds.out",
                                 "gibbs.3g.ds.out"]


async def test_every_logo_names_its_solution_the_way_the_api_does(
        client, project_dir):
    """Two of these three are "cluster 1". The solution is what separates
    them, so it has to be the same string `/solutions` gave the page."""
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/logos")).json()
    assert [i["solution"] for i in body["images"]] == [
        "gibbs.1g.ds.out", "gibbs.2g.ds.out", "gibbs.2g.ds.out"]
    assert set(i["solution"] for i in body["images"]) <= set(
        body["solutions"])


async def test_the_gallery_narrows_to_one_solution(client, project_dir):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/logos",
        params={"solution": "gibbs.2g.ds.out"})).json()
    assert body["solution"] == "gibbs.2g.ds.out"
    assert [i["cluster"] for i in body["images"]] == [1, 2]
    assert len(body["solutions"]) == 3


async def test_a_gallery_asked_for_a_solution_that_is_not_there_says_so(
        client, project_dir):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/logos",
        params={"solution": "gibbs.9g.ds.out"})
    assert r.status_code == 404
    assert "gibbs.1g.ds.out" in r.json()["detail"]


async def test_the_url_in_the_gallery_actually_serves_the_png(
        client, project_dir):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/logos")).json()
    r = await client.get(body["images"][0]["url"])
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG")


async def test_a_run_with_no_logos_is_an_empty_gallery_not_an_error(
        client, project_dir):
    """Seq2Logo not having run is the normal state of every past project."""
    project = await make_project(client, project_dir)
    write_gibbs(project_dir, logos=())
    body = (await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/logos")).json()
    assert body["images"] == []
    assert len(body["solutions"]) == 3


@pytest.mark.parametrize("name", [
    "..%2F..%2F836591_report.html",
    "%2Fetc%2Fpasswd",
    "..%2F..%2F..%2Fetc%2Fpasswd",
])
async def test_a_logo_name_cannot_name_a_file_outside_the_logos_folder(
        client, project_dir, name):
    project = await make_project(client, project_dir)
    write_gibbs(project_dir)
    r = await client.get(
        f"/api/projects/{project['id']}/steps/gibbscluster/logos/{name}")
    assert r.status_code == 404
    assert b"PNG" not in r.content
