"""Reading a finished GibbsCluster run.

The fixtures are synthetic, but their *shape* is copied from a real run: a
timestamped subdirectory, one `.ds.out` per group count, and rows of
twenty-four whitespace-separated fields of which ten are literal labels.
That last detail is the whole reason this module exists -- the Streamlit
page counted twenty-four columns, found no match for its fourteen, and
displayed `0 1 2 ... 23` with the header line as the first row of data.
"""

import pytest

from veda.services import gibbs

#: A real header line. Note `o of`, `ip IP`, `sS Self`: each label is
#: printed next to the column it names, and `bgG` appears twice.
HEADER = ("G Gn  Num           Sequence       Core o of ip  IP il  IL dp  DP "
          "dl  DL Annotation sS   Self bgG bgG bgS bgScor cS cScore")


def row(group, num, peptide, core, offset, self_score, bg, bg_score, c_score):
    """One `.ds.out` line in the tool's real format, labels and all."""
    return (f"G  {group}    {num}  {peptide:>17} {core:>10} o  {offset} "
            f"ip -99 il -99 dp -99 dl -99    Peplist sS {self_score:6.3f} "
            f"bgG   {bg} bgS {bg_score:6.3f} cS {c_score:6.3f}")


ROWS = [
    row(0, 0, "AQVSRAWNVL", "AQVSRAWNV", 0, 2.615, 2, 0.230, 2.431),
    row(0, 1, "AVVSEDDFQHSSN", "VVSEDDFQH", 1, 13.210, 1, 8.296, 6.573),
    row(1, 2, "DPSKIQLPEDE", "DPSKIQLPE", 0, 18.331, 2, 4.310, 14.883),
]


@pytest.fixture
def run(tmp_path):
    """A GibbsCluster output folder: six solutions, six real logos.

    The logo names are the ones a real run leaves -- `gibbs.2g_group1`,
    not `gibbs_group1`. The difference is the whole point of the gallery:
    the first three solutions between them draw six logos whose cluster
    numbers are 1, 1, 1, 2, 2, 3.
    """
    folder = tmp_path / "gibbscluster"
    stamped = folder / "836591"
    (stamped / "res").mkdir(parents=True)
    (stamped / "logos").mkdir()
    (stamped / "cores").mkdir()
    for groups in (1, 2, 3, 4, 5, 10):
        (stamped / "res" / f"gibbs.{groups}g.ds.out").write_text(
            HEADER + "\n" + "\n".join(ROWS) + "\n")
        # The single-solution files sit beside them and are not solutions.
        (stamped / "res" / f"gibbs.{groups}g.out").write_text("ignored\n")
    for groups in (1, 2, 3):
        for cluster in range(1, groups + 1):
            png = stamped / "logos" / f"gibbs.{groups}g_group{cluster}-001.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(40))
    return folder


# --- finding the run ----------------------------------------------------------

def test_the_timestamped_subdirectory_is_where_the_output_is(run):
    assert gibbs.run_root(run).name == "836591"


def test_a_rerun_shows_the_run_the_user_just_did(run):
    """Re-running leaves the old folder behind; newest wins.

    Offering both would be more honest in the abstract and useless in
    practice -- the user asked for one run and got two folders.
    """
    import os
    import time
    older = gibbs.run_root(run)
    newer = run / "999999"
    (newer / "res").mkdir(parents=True)
    (newer / "res" / "gibbs.1g.ds.out").write_text(HEADER + "\n" + ROWS[0])
    os.utime(older, (time.time() - 600, time.time() - 600))
    assert gibbs.run_root(run).name == "999999"


def test_a_folder_that_does_not_exist_is_not_an_error(tmp_path):
    assert gibbs.run_root(tmp_path / "never_ran") is None
    assert gibbs.solutions(tmp_path / "never_ran") == []
    assert gibbs.logos(tmp_path / "never_ran") == []


def test_a_partial_run_with_no_timestamp_folder_still_reads(tmp_path):
    folder = tmp_path / "gibbscluster"
    folder.mkdir()
    (folder / "gibbs.1g.ds.out").write_text(HEADER + "\n" + ROWS[0] + "\n")
    assert len(gibbs.solutions(folder)) == 1


# --- the solutions ------------------------------------------------------------

def test_every_solution_is_offered_not_just_the_optimal_one(run):
    """Comparing the solutions is the work, so all of them are listed."""
    assert [s["groups"] for s in gibbs.solutions(run)] == [1, 2, 3, 4, 5, 10]


def test_ten_groups_sorts_after_two_not_before_it(run):
    """`gibbs.10g` sorts before `gibbs.2g` as a string.

    Sorted by the parsed group count, so the ten-cluster solution is last
    in the list instead of second.
    """
    names = [s["name"] for s in gibbs.solutions(run)]
    assert names.index("gibbs.10g.ds.out") > names.index("gibbs.2g.ds.out")


def test_the_single_solution_files_are_not_mistaken_for_solutions(run):
    assert all(s["name"].endswith(".ds.out") for s in gibbs.solutions(run))


# --- the twenty-four fields that are fourteen --------------------------------

def test_the_labels_are_dropped_and_the_documented_columns_are_left(run):
    page = gibbs.solution_page(gibbs.solutions(run)[0]["path"])
    assert page["columns"] == list(gibbs.DS_COLUMNS)


def test_the_header_line_is_not_a_row_of_data(run):
    """It is not commented, so `comment='#'` does not remove it.

    The Streamlit page read it as the first row, which is why its tables
    had one more row than the run had peptides.
    """
    page = gibbs.solution_page(gibbs.solutions(run)[0]["path"])
    assert page["total"] == len(ROWS)
    assert page["rows"][0]["Sequence"] == "AQVSRAWNVL"


def test_the_numeric_columns_come_back_as_numbers(run):
    row_one = gibbs.solution_page(gibbs.solutions(run)[0]["path"])["rows"][0]
    assert row_one["cScore"] == pytest.approx(2.431)
    assert row_one["Gn"] == 0
    assert isinstance(row_one["Gn"], int)


def test_a_constant_column_that_is_not_a_label_survives(run):
    """`Annotation` is `Peplist` on every row and must not be dropped.

    A label column is one whose header is also every one of its values --
    `bgG` under a header of `bgG`. `Peplist` under `Annotation` is not.
    """
    row_one = gibbs.solution_page(gibbs.solutions(run)[0]["path"])["rows"][0]
    assert row_one["Annotation"] == "Peplist"


def test_a_file_without_a_header_is_named_by_count_instead(tmp_path):
    """Thirteen columns is a run whose input carried no annotations."""
    path = tmp_path / "gibbs.1g.ds.out"
    path.write_text("# header commented out\n"
                    "0 0 AQVSRAWNVL AQVSRAWNV 0 -99 -99 -99 -99 "
                    "2.615 2 0.230 2.431\n")
    frame = gibbs.read_solution(path)
    assert list(frame.columns) == list(gibbs.DS_COLUMNS_NO_ANNOTATION)


def test_an_unrecognised_shape_gets_positional_names_not_guessed_ones(tmp_path):
    """A wrong header on a numeric column is worse than no header."""
    path = tmp_path / "gibbs.1g.ds.out"
    path.write_text("# no header\n1 2 3\n4 5 6\n")
    assert list(gibbs.read_solution(path).columns) == ["col1", "col2", "col3"]


def test_a_page_of_a_solution_reports_what_its_numbers_are_of(run):
    page = gibbs.solution_page(gibbs.solutions(run)[0]["path"],
                               offset=1, limit=1)
    assert (page["total"], page["offset"], page["limit"]) == (3, 1, 1)
    assert len(page["rows"]) == 1
    assert page["rows"][0]["Num"] == 1


# --- the logos ----------------------------------------------------------------

def test_the_logos_already_on_disk_are_listed_by_solution_then_cluster(run):
    found = gibbs.logos(run)
    assert [(i["groups"], i["cluster"]) for i in found] == [
        (1, 1), (2, 1), (2, 2), (3, 1), (3, 2), (3, 3)]
    assert all(i["size_bytes"] > 0 for i in found)


def test_three_logos_called_cluster_one_are_told_apart_by_their_solution(run):
    """The bug this guards: a gallery captioned from `cluster` alone shows
    three tiles reading "Cluster 1", each a different motif."""
    ones = [i for i in gibbs.logos(run) if i["cluster"] == 1]
    assert len(ones) == 3
    assert [i["solution"] for i in ones] == [
        "gibbs.1g.ds.out", "gibbs.2g.ds.out", "gibbs.3g.ds.out"]


def test_one_solutions_logos_are_the_gallery_the_page_asks_for(run):
    found = gibbs.logos(run, groups=2)
    assert [i["name"] for i in found] == ["gibbs.2g_group1-001.png",
                                          "gibbs.2g_group2-001.png"]


def test_a_solution_that_drew_no_logos_is_an_empty_gallery(run):
    """The fixture's 4g, 5g and 10g solutions exist with no logos, which is
    what a run interrupted partway through its formats looks like."""
    assert gibbs.logos(run, groups=5) == []


def test_a_logo_whose_name_has_no_solution_is_kept_not_dropped(run):
    """GibbsCluster does not write this name, but a file in the folder is
    not a reason to serve nothing: it keeps its cluster and sorts last."""
    (gibbs.run_root(run) / "logos" / "gibbs_group4-001.png").write_bytes(
        b"\x89PNG\r\n\x1a\n" + bytes(40))
    found = gibbs.logos(run)
    assert found[-1]["name"] == "gibbs_group4-001.png"
    assert (found[-1]["groups"], found[-1]["cluster"],
            found[-1]["solution"]) == (None, 4, None)


def test_a_logo_whose_solution_file_is_gone_still_reports_its_numbers(run):
    """A cleaned `res/` leaves the PNGs behind. They are still readable
    pictures, so they are still served -- without a solution name."""
    for out in (gibbs.run_root(run) / "res").glob("*.ds.out"):
        out.unlink()
    found = gibbs.logos(run, groups=2)
    assert [(i["groups"], i["cluster"], i["solution"]) for i in found] == [
        (2, 1, None), (2, 2, None)]


def test_a_run_whose_logos_folder_is_empty_lists_nothing(run):
    for png in (gibbs.run_root(run) / "logos").glob("*.png"):
        png.unlink()
    assert gibbs.logos(run) == []


def test_one_logo_resolves_by_name(run):
    path = gibbs.logo_path(run, "gibbs.2g_group1-001.png")
    assert path is not None and path.read_bytes().startswith(b"\x89PNG")


def test_a_name_that_is_not_there_is_not_an_error_but_a_none(run):
    assert gibbs.logo_path(run, "gibbs.9g_group9-001.png") is None


@pytest.mark.parametrize("name", [
    "../../../etc/passwd",
    "..%2f..%2fetc%2fpasswd",
    "/etc/passwd",
    "../836591_report.html",
    "..",
    "",
])
def test_a_name_cannot_climb_out_of_the_logos_folder(run, name):
    """The name arrives in a URL, so it is reduced to a basename and the
    result checked to be inside the folder before anything is opened."""
    assert gibbs.logo_path(run, name) is None


# --- clearing the last run without clearing the job manager -------------------

from veda.workers.gibbscluster_worker import _clear_previous_output


def test_the_previous_run_goes_but_the_status_file_stays(tmp_path):
    """The worker used to `rmtree` its whole output folder.

    That folder is the step's folder: `status.txt` is in it, and the job
    manager is writing that file while the worker runs -- it is how a
    client knows the run is going and, afterwards, how it knows the run
    finished. Deleting it mid-run left the panel reading a status file
    that no longer existed.
    """
    folder = tmp_path / "gibbscluster"
    (folder / "2836411" / "res").mkdir(parents=True)
    (folder / "2836411" / "res" / "gibbs.1g.ds.out").write_text("old\n")
    (folder / "gibbscluster.log").write_text("the last run\n")
    (folder / "status.txt").write_text("running:4242")

    _clear_previous_output(folder, keep={"gibbscluster.log", "status.txt",
                                         "STOP"})

    assert (folder / "status.txt").read_text() == "running:4242"
    assert (folder / "gibbscluster.log").exists()
    assert not (folder / "2836411").exists()


def test_an_input_filtered_into_the_folder_is_not_deleted(tmp_path):
    """Several steps have their input filtered into their own folder.

    `steps.prepare_input` writes `input_filtered.fasta` there before the
    runner is called, so a blanket delete of the folder takes the file the
    runner is about to read -- and the tool fails on a missing input, for a
    reason nothing on screen could explain.
    """
    folder = tmp_path / "gibbscluster"
    folder.mkdir(parents=True)
    prepared = folder / "input_filtered.fasta"
    prepared.write_text(">p\nACDEFGHIK\n")
    (folder / "stale_output.txt").write_text("from the last run")

    _clear_previous_output(folder, keep={"status.txt"},
                           keep_paths={prepared})

    assert prepared.read_text() == ">p\nACDEFGHIK\n"
    assert not (folder / "stale_output.txt").exists()


def test_a_folder_that_was_never_there_is_not_an_error(tmp_path):
    _clear_previous_output(tmp_path / "never", keep={"status.txt"})


# --- the tool's own ranking ---------------------------------------------------

def kld(run, text):
    """Write the KLD table a real run leaves in `images/`."""
    images = gibbs.run_root(run) / "images"
    images.mkdir(exist_ok=True)
    (images / "gibbs.KLDvsClusters.tab").write_text(text)


def test_a_solution_is_scored_by_the_sum_of_its_clusters(run):
    """One cluster at 5.078 looks like the winner until the two-cluster
    solution's 2.772 and 2.357 are added up. The matrix is zero-padded to
    the widest row, so the zeros have to be harmless."""
    kld(run, "\t1\t2\t3\n"
             "1\t5.077758\t0\t0\n"
             "2\t2.77199848652695\t2.35735051347305\t0\n"
             "3\t1.55277369345238\t1.731411375\t1.33291193154762\n")
    totals = gibbs.kld_by_groups(run)
    assert round(totals[1], 3) == 5.078
    assert round(totals[2], 3) == 5.129
    assert round(totals[3], 3) == 4.617


def test_the_best_solution_is_labelled_and_the_rest_are_still_offered(run):
    """A label, not a filter. Comparing the solutions is the work."""
    kld(run, "\t1\t2\n1\t5.077758\t0\n2\t2.772\t2.358\n")
    found = gibbs.solutions(run)
    assert [s["name"] for s in found][:3] == [
        "gibbs.1g.ds.out", "gibbs.2g.ds.out", "gibbs.3g.ds.out"]
    best = [s["groups"] for s in found if s["best"]]
    assert best == [2]


def test_a_solution_the_table_does_not_mention_has_no_score(run):
    kld(run, "\t1\n1\t5.077758\n")
    by_groups = {s["groups"]: s for s in gibbs.solutions(run)}
    assert by_groups[1]["kld"] is not None
    assert by_groups[10]["kld"] is None
    assert by_groups[10]["best"] is False


def test_a_run_that_left_no_table_still_offers_every_solution(run):
    """An older run, or one interrupted before it wrote `images/`. Losing
    the suggestion must not lose the solutions."""
    found = gibbs.solutions(run)
    assert len(found) == 6
    assert all(s["kld"] is None for s in found)
    assert not any(s["best"] for s in found)


def test_the_header_row_of_the_table_is_not_read_as_a_solution(run):
    """Its first field is a cluster number, not a group count, and the
    rest are cluster numbers rather than distances."""
    kld(run, "\t1\t2\n1\t5.0\t0\n2\t2.0\t2.5\n")
    assert set(gibbs.kld_by_groups(run)) == {1, 2}
