"""Step 14: the numbers for the ten figures, and saving what was drawn.

These figures are downloaded and put into papers, which sets the standard
for what counts as a bug here. Two things get the most attention: that a
figure whose tool has not run is distinguishable from one whose tool found
nothing, and that a saved figure's filename is the server's to decide.
"""

import json

import pytest

from veda import figurespec


async def make_project(client, directory, name="Figured"):
    r = await client.post("/api/projects",
                          json={"name": name, "directory": str(directory)})
    assert r.status_code == 201, r.text
    return r.json()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def a_run(root):
    """Enough of a project for several figures to have real numbers."""
    write(root / "peptide.fasta",
          ">p1\nACDEFGHIK\n>p2\nACDEFGHIKL\n>p3\nMNPQRSTVWY\n")
    write(root / "netmhcpan/netmhc_results.json", json.dumps([
        {"protein_id": "prot1", "peptide": "ACDEFGHIK",
         "allele": "HLA-A02:01", "affinity": 120.0, "rank": 0.2,
         "level": "SB"},
        {"protein_id": "prot1", "peptide": "ACDEFGHIKL",
         "allele": "HLA-A02:01", "affinity": 900.0, "rank": 1.4,
         "level": "WB"},
        {"protein_id": "prot1", "peptide": "MNPQRSTVWY",
         "allele": "HLA-A02:01", "affinity": 20000.0, "rank": 8.0,
         "level": "NB"},
    ]))
    write(root / "deeploc2/results.csv",
          "Protein_ID,Localizations,Signals\n"
          "prot1,Cytoplasm,Signal peptide\n")


def panels(body):
    return {f["slug"]: f for f in body["figures"]}


# --- the bundle ---------------------------------------------------------------

async def test_one_request_returns_all_ten_figures(client, project_dir):
    created = await make_project(client, project_dir)
    a_run(project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/figures")).json()
    assert [f["slug"] for f in body["figures"]] == [
        f"fig{n}" for n in range(1, 11)]
    assert [f["number"] for f in body["figures"]] == list(range(1, 11))


async def test_a_tool_that_has_not_run_is_not_a_tool_that_found_nothing(
        client, project_dir):
    """The whole reason `has_data` exists. AlgPred with every peptide an
    allergen reports Non-Allergen: 0 and has_data true; AlgPred that never
    ran reports the same zero and has_data false."""
    created = await make_project(client, project_dir)
    a_run(project_dir)
    before = panels((await client.get(
        f"/api/projects/{created['id']}/figures")).json())
    assert before["fig7"]["has_data"] is False

    write(project_dir / "algpred/algpred/algpred_results.csv",
          "Subject,Prediction\np1,Allergen\np2,Allergen\n")
    after = panels((await client.get(
        f"/api/projects/{created['id']}/figures",
        params={"refresh": True})).json())
    assert after["fig7"]["has_data"] is True
    counts = {r["Category"]: r["Count"] for r in after["fig7"]["records"]}
    assert counts.get("Non-Allergen") == 0


async def test_the_counts_say_null_for_a_stage_that_has_not_run(
        client, project_dir):
    """Not zero. "No peptide survived" and "this has not happened" are
    different sentences and Figure 10 draws one of them."""
    created = await make_project(client, project_dir)
    a_run(project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/figures")).json()
    assert body["counts"]["Input"] == 3
    assert body["counts"]["Safety"] is None
    assert body["counts"]["Vaxign"] is None


async def test_the_class_two_cutoffs_are_not_the_class_one_cutoffs(
        client, project_dir):
    """The correctness fix the figure loader exists to protect: a class II
    peptide at rank 0.8 is a strong binder, and under class I's 0.5 it
    would be demoted to weak in a figure that goes into a paper."""
    created = await make_project(client, project_dir)
    write(project_dir / "peptide.fasta", ">p1\nACDEFGHIKLMNO\n")
    write(project_dir / "netmhciipan/netmhc_results.json", json.dumps([
        {"protein_id": "prot1", "peptide": "ACDEFGHIKLMNO",
         "allele": "DRB1_0101", "affinity": 90.0, "rank": 0.8,
         "level": "SB"},
    ]))
    body = (await client.get(
        f"/api/projects/{created['id']}/figures")).json()
    counts = {r["Category"]: r["Count"]
              for r in panels(body)["fig3"]["records"]}
    assert counts["Strong Binders"] == 1
    assert counts["Weak Binders"] == 0


async def test_each_figure_carries_the_defaults_its_customizer_opens_on(
        client, project_dir):
    created = await make_project(client, project_dir)
    a_run(project_dir)
    found = panels((await client.get(
        f"/api/projects/{created['id']}/figures")).json())

    one = found["fig1"]["defaults"]
    assert one["title"] == "Peptide Statistics: Uploaded vs Validated"
    assert (one["font_size"], one["bar_width"]) == (14, 0.6)
    assert (one["width"], one["height"]) == (800, 600)
    assert one["label_position"] == "inside"
    assert one["palette"] == "pastel1"

    four = found["fig4"]
    assert four["orientation"] == "h"
    assert (four["category_field"], four["value_field"]) == (
        "Peptide", "Allele_Count")
    assert four["defaults"]["max_bars"] == 50
    assert four["defaults"]["width"] == 1000

    six = found["fig6"]
    assert six["sort_by"] == "Antigenic_Score"
    assert six["defaults"]["font_size"] == 12
    assert six["defaults"]["label_position"] == "outside"

    # Figure 3's four binding classes have fixed colours, not the next four
    # pastels, because each one means something.
    assert found["fig3"]["defaults"]["colors"] == [
        "#AED6F1", "#F5B7B1", "#F9E79F", "#D7DBDD"]


async def test_the_export_block_declares_a_scale_that_matches_its_dpi(
        client, project_dir):
    """Streamlit named every PNG `_600dpi` and rasterised at scale 3, which
    is 300. The two are derived from each other now."""
    created = await make_project(client, project_dir)
    body = (await client.get(
        f"/api/projects/{created['id']}/figures")).json()
    export = body["export"]
    assert export["dpi"] == 600
    assert export["scale"] == export["dpi"] // export["base_dpi"]
    assert export["theme"] == "simple_white"
    assert export["font_family"] == "Arial"
    assert sorted(export["formats"]) == ["html", "png", "svg"]
    assert len(export["palettes"]["pastel1"]) == 9
    assert export["palettes"]["pastel1"][0] == "#fbb4ae"


# --- saving -------------------------------------------------------------------

async def test_the_server_names_the_file_not_the_client(client, project_dir):
    created = await make_project(client, project_dir)
    a_run(project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/figures/fig1",
        params={"format": "png"},
        files={"file": ("whatever-the-browser-called-it.png",
                        b"\x89PNG\r\n\x1a\n" + bytes(64), "image/png")})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "fig1_peptide_statistics_600dpi.png"
    assert (project_dir / "figures"
            / "fig1_peptide_statistics_600dpi.png").exists()
    assert not (project_dir / "figures"
                / "whatever-the-browser-called-it.png").exists()


async def test_all_three_formats_land_under_their_own_names(client,
                                                            project_dir):
    created = await make_project(client, project_dir)
    for fmt, payload in (("png", b"\x89PNG\r\n\x1a\n" + bytes(32)),
                         ("svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
                         ("html", b"<html><body>figure</body></html>")):
        r = await client.post(
            f"/api/projects/{created['id']}/figures/fig2",
            params={"format": fmt},
            files={"file": (f"x.{fmt}", payload, "application/octet-stream")})
        assert r.status_code == 201, r.text
    names = sorted(p.name for p in (project_dir / "figures").iterdir())
    assert names == ["fig2_peptide_lengths.html",
                     "fig2_peptide_lengths_600dpi.png",
                     "fig2_peptide_lengths_600dpi.svg"]


async def test_a_saved_figure_shows_up_on_its_panel_and_downloads_back(
        client, project_dir):
    created = await make_project(client, project_dir)
    a_run(project_dir)
    await client.post(
        f"/api/projects/{created['id']}/figures/fig3",
        params={"format": "svg"},
        files={"file": ("f.svg", b"<svg/>", "image/svg+xml")})

    found = panels((await client.get(
        f"/api/projects/{created['id']}/figures")).json())
    assert found["fig3"]["saved"] == ["fig3_mhc_binding_summary_600dpi.svg"]
    assert found["fig1"]["saved"] == []

    listing = (await client.get(
        f"/api/projects/{created['id']}/figures/saved")).json()
    assert listing["directory"] == "figures"
    assert [f["name"] for f in listing["files"]] == [
        "fig3_mhc_binding_summary_600dpi.svg"]

    r = await client.get(f"/api/projects/{created['id']}/figures/files/"
                         "fig3_mhc_binding_summary_600dpi.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert r.content == b"<svg/>"


async def test_an_unknown_slug_lists_the_ten_that_exist(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/figures/fig11",
        params={"format": "png"},
        files={"file": ("x.png", b"\x89PNG", "image/png")})
    assert r.status_code == 404
    assert "fig10" in r.json()["detail"]


async def test_an_unknown_format_is_refused_before_anything_is_written(
        client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/figures/fig1",
        params={"format": "pdf"},
        files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code == 422
    assert not (project_dir / "figures").exists()


async def test_an_empty_upload_writes_nothing(client, project_dir):
    created = await make_project(client, project_dir)
    r = await client.post(
        f"/api/projects/{created['id']}/figures/fig1",
        params={"format": "png"},
        files={"file": ("x.png", b"", "image/png")})
    assert r.status_code == 422
    assert "empty" in r.json()["detail"]


async def test_saving_twice_replaces_rather_than_accumulates(client,
                                                             project_dir):
    created = await make_project(client, project_dir)
    for payload in (b"<svg>first</svg>", b"<svg>second</svg>"):
        r = await client.post(
            f"/api/projects/{created['id']}/figures/fig1",
            params={"format": "svg"},
            files={"file": ("x.svg", payload, "image/svg+xml")})
        assert r.status_code == 201
    written = sorted(p.name for p in (project_dir / "figures").iterdir())
    assert written == ["fig1_peptide_statistics_600dpi.svg"]
    assert (project_dir / "figures" / written[0]).read_bytes() == (
        b"<svg>second</svg>")


@pytest.mark.parametrize("name", [
    "project_data.json",
    "..%2Fproject_data.json",
    "%2Fetc%2Fpasswd",
    "fig1_peptide_statistics.png",      # a real stem, wrong name
])
async def test_only_the_names_this_pipeline_produces_are_served(
        client, project_dir, name):
    created = await make_project(client, project_dir)
    a_run(project_dir)
    r = await client.get(
        f"/api/projects/{created['id']}/figures/files/{name}")
    assert r.status_code == 404
    assert b"root:" not in r.content


# --- the catalogue itself -----------------------------------------------------

def test_every_figure_the_loader_produces_has_a_spec():
    """A figure with numbers and no spec would never be drawn, and a spec
    with no numbers would draw an empty panel forever."""
    from veda.services import figures as figure_data
    assert sorted(s.slug for s in figurespec.ALL) == sorted(
        figure_data.FIGURE_SLUGS)


def test_no_two_figures_share_an_export_name():
    names = [name for spec in figurespec.ALL
             for name in spec.filenames.values()]
    assert len(names) == len(set(names))
    assert len(figurespec.SAVED_NAMES) == len(figurespec.ALL) * 3


async def test_a_finished_step_invalidates_the_cache_without_being_asked(
        client, project_dir):
    """The bundle is cached with no expiry, on a fingerprint of the files it
    was read from. If that did not work, a figure page would show the
    project as it was when it was first opened -- for as long as the server
    stayed up."""
    created = await make_project(client, project_dir)
    a_run(project_dir)
    url = f"/api/projects/{created['id']}/figures"

    first = panels((await client.get(url)).json())
    assert first["fig8"]["has_data"] is False

    # No refresh=true: a step finishing is the ordinary case.
    write(project_dir / "toxinpred/toxinpred/toxinpred_results.csv",
          "ID,Sequence,Prediction\np1,ACDEF,Non-Toxin\n")
    second = panels((await client.get(url)).json())
    assert second["fig8"]["has_data"] is True
    # ToxinPred's figure says "Non-Toxic", while its CSV says "Non-Toxin".
    counts = {r["Category"]: r["Count"] for r in second["fig8"]["records"]}
    assert counts["Non-Toxic"] == 1
    assert counts["Toxic"] == 0
