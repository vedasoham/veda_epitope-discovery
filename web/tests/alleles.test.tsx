/**
 * The allele picker, and the species boxes above it.
 *
 * WHAT THESE TESTS ARE GUARDING
 * -----------------------------
 * Which alleles were ticked decides the entire MHC analysis, so the thing
 * worth holding is that the picker can reach every allele the build offers
 * and never invents its own idea of which ones belong to a species.
 *
 * It could not reach them before. The picker asked for `/alleles/mhc1`
 * with no parameters, got the server's default first 500, and searched
 * inside those 500 in the browser -- so all 671 non-human class I alleles
 * and 2,415 of the 2,915 human ones were unreachable, and a search for a
 * mouse allele answered "No allele matches that". Several tests here exist
 * only to stop that coming back, which is why they assert on what was
 * *asked for* rather than only on what was drawn.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { AlleleField } from "../src/components/AlleleField";
import { TooltipProvider } from "../src/components/Tooltip";
import { routes } from "./setup";

/** The nine the pipeline was built around, in the order the server sends
 *  them: biggest first. Counts are the real ones. */
const MHC1_SPECIES = [
  { name: "Human", count: 2915 },
  { name: "Monkey", count: 415 },
  { name: "Chimpanzee", count: 105 },
  { name: "Bovine", count: 86 },
  { name: "Pig", count: 53 },
  { name: "Mouse", count: 6 },
  { name: "Dog", count: 3 },
  { name: "Equine (Horse)", count: 2 },
  { name: "Gorilla", count: 1 },
];

const BY_SPECIES: Record<string, string[]> = {
  Human: ["HLA-A01:01", "HLA-A02:01"],
  Mouse: ["H-2-Db", "H-2-Kb"],
  Dog: ["DLA-88*001:01"],
  Gorilla: ["Gogo-B0101"],
};

/** 320 of them, which is past the 300 the list draws, so the rows on
 *  screen are a page of the match rather than the whole of it. That is the
 *  case "select all" has to get right, and the one the real Human group --
 *  2,915 alleles -- is in. */
const MANY = Array.from({ length: 320 },
  (_, i) => `HLA-A${String(i + 1).padStart(3, "0")}:01`);

/** Stands in for the server: filters by species and query the way
 *  `alleles.search` does, so a test that over-filters in the browser
 *  shows up as a wrong request rather than as a right-looking list. */
function allelesRoute(asked: URL[], groups = BY_SPECIES) {
  return ({ url }: { url: URL }) => {
    asked.push(url);
    const wanted = url.searchParams.getAll("species");
    const q = (url.searchParams.get("q") ?? "").toLowerCase();
    const limit = Number(url.searchParams.get("limit") ?? 500);
    const names = wanted.length ? wanted : Object.keys(groups);
    let found = names.flatMap((n) => groups[n] ?? []);
    if (q) found = found.filter((a) => a.toLowerCase().includes(q));
    return {
      mhc_class: "mhc1", species: MHC1_SPECIES,
      alleles: found.slice(0, limit), total: 12651, offered: 3586,
      matched: found.length, truncated: found.length > limit,
      gap_note: null,
    };
  };
}

function show(onChange: (next: string[]) => void = () => {},
              value: string[] = []) {
  return render(
    <TooltipProvider>
      <AlleleField mhcClass="mhc1" label="Alleles"
                   value={value} onChange={onChange} />
    </TooltipProvider>,
  );
}

/** The picker with the selection wired back in, which is what the bulk
 *  buttons need: `show()` passes a fixed `value`, so what "select all"
 *  chose would never come back on screen. */
function Controlled({ start = [] }: { start?: string[] }) {
  const [value, setValue] = useState<string[]>(start);
  return (
    <TooltipProvider>
      <AlleleField mhcClass="mhc1" label="Alleles"
                   value={value} onChange={setValue} />
    </TooltipProvider>
  );
}

/** `as HTMLButtonElement` cannot sit on a line of its own. */
const button = (name: string) =>
  screen.getByRole("button", { name }) as HTMLButtonElement;

/** Tick a species and wait for its alleles. Every test that wants rows
 *  goes through this, because the picker offers nothing until one is
 *  ticked -- which is itself the first thing tested below. */
async function tick(name: string) {
  const box = await screen.findByRole("checkbox", {
    name: new RegExp(name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) });
  await userEvent.click(box);
}

describe("the species boxes", () => {
  it("offers every species the build groups alleles into", async () => {
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    show();
    for (const { name } of MHC1_SPECIES) {
      await waitFor(() => expect(
        screen.getByRole("checkbox", { name: new RegExp(name.replace(
          /[.*+?^${}()|[\]\\]/g, "\\$&")) })).toBeTruthy());
    }
  });

  it("puts the count in the label, which is what makes the list navigable", async () => {
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    show();
    // "Gorilla (1)" tells somebody what they are about to be shown.
    await waitFor(() => expect(screen.getByText("(1)")).toBeTruthy());
    expect(screen.getByText("(2,915)")).toBeTruthy();
  });

  it("takes the species from the server, not from a list of its own", async () => {
    // The grouping is `config.NETMHCPAN_SPECIES_ALLELES` and nowhere else.
    // A client with its own copy would disagree with the run.
    routes({
      "GET /api/alleles/mhc1": ({ url }: { url: URL }) => ({
        mhc_class: "mhc1",
        species: [{ name: "Narwhal", count: 7 }],
        alleles: [], total: 1, offered: 1, matched: 0, truncated: false,
        gap_note: null, _: url,
      }),
    });
    show();
    await waitFor(() => expect(
      screen.getByRole("checkbox", { name: /Narwhal/ })).toBeTruthy());
    expect(screen.queryByRole("checkbox", { name: /Human/ })).toBeNull();
  });

  it("offers no alleles at all until a species is ticked", async () => {
    // The Streamlit rule, kept: `available_alleles` started empty there and
    // only grew as species were ticked. Choosing an allele means choosing
    // an animal first.
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    // Wait for the server's answer to have landed before asserting that no
    // alleles are on screen. The species boxes come back in that same
    // answer, so they are the signal. Without this the test passed on an
    // empty list that simply had not loaded yet -- which it did, silently,
    // when the rule was removed to check that it bites.
    await screen.findByRole("checkbox", { name: /Gorilla/ });
    expect(screen.getByText("Tick a species above to choose its alleles."))
      .toBeTruthy();
    expect(screen.queryByText("HLA-A01:01")).toBeNull();
    expect(screen.queryByText("H-2-Db")).toBeNull();
  });

  it("does not ask the server for a list it will not draw", async () => {
    // The request still happens -- the species, their counts, the
    // offered/total line and the class II gap note all come back in it --
    // but it asks for the smallest list the endpoint will give.
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await waitFor(() => expect(asked.length).toBeGreaterThan(0));
    expect(asked[0].searchParams.getAll("species")).toEqual([]);
    expect(asked[0].searchParams.get("limit")).toBe("1");
  });

  it("empties the list again when the last species is unticked", async () => {
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    show();
    await tick("Mouse");
    await waitFor(() => expect(screen.getByText("H-2-Db")).toBeTruthy());
    await tick("Mouse");
    await waitFor(() => expect(screen.queryByText("H-2-Db")).toBeNull());
    expect(screen.getByText("Tick a species above to choose its alleles."))
      .toBeTruthy();
  });

  it("asks the server for the species that was ticked", async () => {
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await tick("Mouse");
    await waitFor(() => expect(
      asked.at(-1)!.searchParams.getAll("species")).toEqual(["Mouse"]));
  });

  it("unions two, because tick boxes mean more than one", async () => {
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await tick("Mouse");
    await tick("Dog");
    await waitFor(() => expect(
      asked.at(-1)!.searchParams.getAll("species")).toEqual(["Mouse", "Dog"]));
    await waitFor(() => expect(screen.getByText("H-2-Db")).toBeTruthy());
    expect(screen.getByText("DLA-88*001:01")).toBeTruthy();
    expect(screen.queryByText("HLA-A01:01")).toBeNull();
  });

  it("reaches an allele no page of the list would reach", async () => {
    // The gorilla case: one allele, behind 2,915 human ones. This is the
    // whole reason the filter exists rather than being a convenience.
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await tick("Gorilla");
    await waitFor(() => expect(screen.getByText("Gogo-B0101")).toBeTruthy());
  });

  it("ticks every species in one go", async () => {
    // The other half of the pair. Nine boxes is a lot of clicks to reach
    // the whole offered list, and the whole offered list is a reasonable
    // thing to want -- it is what the offered/total line above counts.
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await screen.findByRole("checkbox", { name: /Gorilla/ });
    await userEvent.click(screen.getByRole("button", { name: "tick all" }));
    await waitFor(() => expect(
      asked.at(-1)!.searchParams.getAll("species"))
      .toEqual(MHC1_SPECIES.map((sp) => sp.name)));
    // Nothing left to tick, so the link that would do nothing is gone.
    expect(screen.queryByRole("button", { name: "tick all" })).toBeNull();
    expect(screen.getByRole("button", { name: "untick all" })).toBeTruthy();
  });

  it("unticks everything in one go, back to offering nothing", async () => {
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await tick("Mouse");
    await tick("Dog");
    await userEvent.click(screen.getByRole("button", { name: "untick all" }));
    await waitFor(() => expect(
      asked.at(-1)!.searchParams.getAll("species")).toEqual([]));
    expect(screen.getByText("Tick a species above to choose its alleles."))
      .toBeTruthy();
  });
});

describe("searching the alleles", () => {
  it("waits for a species before it will search anything", async () => {
    // Enabled, it would take what somebody typed and answer with the same
    // empty list, which reads as a broken search rather than as the
    // species boxes being the step before it.
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    show();
    const box = await screen.findByLabelText("Search alleles");
    expect((box as HTMLInputElement).disabled).toBe(true);
    await tick("Mouse");
    await waitFor(() => expect(
      (screen.getByLabelText("Search alleles") as HTMLInputElement).disabled)
      .toBe(false));
  });

  it("searches on the server, over everything the species offers", async () => {
    // Not over the few hundred already on screen. That was the bug: the
    // picker held 500 of 3,586 and searched inside them.
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await tick("Mouse");
    await waitFor(() => expect(screen.getByText("H-2-Db")).toBeTruthy());
    await userEvent.type(screen.getByLabelText("Search alleles"), "Kb");
    await waitFor(() => expect(asked.at(-1)!.searchParams.get("q")).toBe("Kb"));
    await waitFor(() => expect(screen.queryByText("H-2-Db")).toBeNull());
    expect(screen.getByText("H-2-Kb")).toBeTruthy();
  });

  it("sends the species and the search together", async () => {
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    show();
    await tick("Human");
    await userEvent.type(screen.getByLabelText("Search alleles"), "A02");
    await waitFor(() => {
      const last = asked.at(-1)!;
      expect(last.searchParams.getAll("species")).toEqual(["Human"]);
      expect(last.searchParams.get("q")).toBe("A02");
    });
  });

  it("says when the list it drew is not the whole answer", async () => {
    routes({
      "GET /api/alleles/mhc1": ({ url }: { url: URL }) => ({
        mhc_class: "mhc1", species: MHC1_SPECIES,
        alleles: ["HLA-A01:01"], total: 12651, offered: 3586,
        matched: 2915, truncated: true, gap_note: null, _: url,
      }),
    });
    show();
    await tick("Human");
    // 300 of 2,915 with nothing saying so is how somebody concludes an
    // allele is not offered.
    await waitFor(() => expect(screen.getByText(/of 2,915/)).toBeTruthy());
  });

  it("draws an allele once even where the build lists it twice", async () => {
    // Five of the class II DRB1s appear twice in `config`. Two identical
    // rows and two checkboxes for one allele is a picker that looks wrong
    // and collides on its React keys.
    routes({
      "GET /api/alleles/mhc1": ({ url }: { url: URL }) => ({
        mhc_class: "mhc1", species: MHC1_SPECIES,
        alleles: ["DRB1*01:10", "DRB1*01:10", "DRB1*01:11"],
        total: 11069, offered: 1280, matched: 3, truncated: false,
        gap_note: null, _: url,
      }),
    });
    show();
    await tick("Human");
    await waitFor(() => expect(
      screen.getAllByText("DRB1*01:10").length).toBe(1));
  });
});

describe("selecting in bulk", () => {
  it("offers nothing to select until a species is ticked", async () => {
    // The gate is the whole selection, not just the list: a "select all"
    // button with nothing ticked either does nothing or quietly means
    // every species, and both are worse than its absence.
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    render(<Controlled />);
    await screen.findByRole("checkbox", { name: /Gorilla/ });
    expect(screen.queryByRole("button", { name: /^Select all/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Clear selection" }))
      .toBeNull();
  });

  it("chooses every allele of the ticked species", async () => {
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    render(<Controlled />);
    await tick("Mouse");
    await userEvent.click(
      await screen.findByRole("button", { name: "Select all 2" }));
    await waitFor(() => expect(screen.getByText("2 chosen")).toBeTruthy());
  });

  it("says how many it would choose before it is clicked", async () => {
    // The number is the cost: 320 alleles is sixteen passes of twenty.
    // Finding that out after the click is finding it out too late.
    routes({ "GET /api/alleles/mhc1": allelesRoute([], { Human: MANY }) });
    render(<Controlled />);
    await tick("Human");
    await waitFor(() => expect(
      screen.getByRole("button", { name: "Select all 320" })).toBeTruthy());
  });

  it("takes the whole match, not only the rows on screen", async () => {
    // This is the one that matters. The list draws 300 of the 320, and
    // Streamlit's "Select All Visible" meant the whole filtered list
    // because its dropdown held the whole filtered list. Taking the drawn
    // 300 here would be the same silent truncation the species boxes exist
    // to undo -- 20 alleles missing from a run, with nothing saying so.
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked, { Human: MANY }) });
    render(<Controlled />);
    await tick("Human");
    await userEvent.click(
      await screen.findByRole("button", { name: "Select all 320" }));
    await waitFor(() => expect(screen.getByText("320 chosen")).toBeTruthy());
    expect(asked.at(-1)!.searchParams.get("limit")).toBe("20000");
  });

  it("asks with the species and the search it is showing", async () => {
    // "All" has to mean the filter as it stands. A request that dropped
    // the species would select 3,586 alleles from a page showing six.
    const asked: URL[] = [];
    routes({ "GET /api/alleles/mhc1": allelesRoute(asked) });
    render(<Controlled />);
    await tick("Mouse");
    await userEvent.type(await screen.findByLabelText("Search alleles"), "Kb");
    await userEvent.click(
      await screen.findByRole("button", { name: "Select all 1" }));
    await waitFor(() => expect(screen.getByText("1 chosen")).toBeTruthy());
    const last = asked.at(-1)!;
    expect(last.searchParams.getAll("species")).toEqual(["Mouse"]);
    expect(last.searchParams.get("q")).toBe("Kb");
    expect(screen.getByRole("button", { name: "Remove H-2-Kb" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Remove H-2-Db" })).toBeNull();
  });

  it("adds to the selection instead of replacing it", async () => {
    // Narrowing the search, taking all of those, narrowing it differently
    // and taking all of those is how a set gets built out of two allele
    // families. A replace would throw the first half away in silence.
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    render(<Controlled start={["Gogo-B0101"]} />);
    await tick("Mouse");
    await userEvent.click(
      await screen.findByRole("button", { name: "Select all 2" }));
    await waitFor(() => expect(screen.getByText("3 chosen")).toBeTruthy());
    expect(screen.getByRole("button", { name: "Remove Gogo-B0101" }))
      .toBeTruthy();
  });

  it("does not choose the same allele twice where the build lists it twice", async () => {
    routes({
      "GET /api/alleles/mhc1": ({ url }: { url: URL }) => ({
        mhc_class: "mhc1", species: MHC1_SPECIES,
        alleles: ["DRB1*01:10", "DRB1*01:10", "DRB1*01:11"],
        total: 11069, offered: 1280, matched: 3, truncated: false,
        gap_note: null, _: url,
      }),
    });
    render(<Controlled />);
    await tick("Human");
    await userEvent.click(
      await screen.findByRole("button", { name: "Select all 3" }));
    // Three matched, two alleles. Running one of them twice costs a pass
    // of the tool and changes no result.
    await waitFor(() => expect(screen.getByText("2 chosen")).toBeTruthy());
  });

  it("clears the selection and leaves the filter alone", async () => {
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    render(<Controlled />);
    await tick("Mouse");
    await userEvent.click(
      await screen.findByRole("button", { name: "Select all 2" }));
    await waitFor(() => expect(screen.getByText("2 chosen")).toBeTruthy());
    await userEvent.click(
      screen.getByRole("button", { name: "Clear selection" }));
    await waitFor(() => expect(screen.getByText("0 chosen")).toBeTruthy());
    // Species still ticked, list still drawn: clearing the selection is
    // not starting over.
    expect((screen.getByRole("checkbox", { name: /Mouse/ }) as HTMLInputElement)
      .checked).toBe(true);
    expect(screen.getByText("H-2-Db")).toBeTruthy();
  });

  it("goes quiet once it would do nothing", async () => {
    // Pressing a live button and watching nothing happen is the same
    // complaint as a Run button that never enables.
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    render(<Controlled />);
    await tick("Mouse");
    const all = await screen.findByRole("button", { name: "Select all 2" });
    expect(button("Select all 2").disabled).toBe(false);
    await userEvent.click(all);
    await waitFor(() => expect(
      button("Select all 2").disabled).toBe(true));
  });

  it("stays live while the list is only a page of the match", async () => {
    // 300 of 320 drawn: every row on screen being ticked says nothing
    // about the twenty behind them.
    routes({ "GET /api/alleles/mhc1": allelesRoute([], { Human: MANY }) });
    render(<Controlled />);
    await tick("Human");
    const all = await screen.findByRole("button", { name: "Select all 320" });
    await userEvent.click(all);
    await waitFor(() => expect(screen.getByText("320 chosen")).toBeTruthy());
    expect(button("Select all 320").disabled).toBe(false);
  });

  it("stops the chosen chips short of a wall", async () => {
    // 320 remove buttons is not a way to remove one. The count above and
    // the list below are what is left, and both work.
    routes({ "GET /api/alleles/mhc1": allelesRoute([], { Human: MANY }) });
    render(<Controlled />);
    await tick("Human");
    await userEvent.click(
      await screen.findByRole("button", { name: "Select all 320" }));
    await waitFor(() => expect(screen.getByText("320 chosen")).toBeTruthy());
    expect(screen.getAllByRole("button", { name: /^Remove / }).length).toBe(24);
    expect(screen.getByText(/and 296 more/)).toBeTruthy();
  });
});

describe("a picker opened on a step that has already run", () => {
  it("does not say nothing is chosen under six chips that are", async () => {
    // The panel seeds itself from the run's own record, so a finished
    // NetMHCpan step opens with its six mouse alleles already chosen and
    // no species ticked. The list box said only "Tick a species above to
    // choose its alleles."
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    show(() => {}, ["H-2-Db", "H-2-Dd", "H-2-Kb", "H-2-Kd", "H-2-Kk",
                    "H-2-Ld"]);
    await waitFor(() => expect(screen.getByText("Mouse")).toBeTruthy());
    expect(screen.getByText(/The 6 above are chosen/)).toBeTruthy();
    expect(screen.queryByText(
      "Tick a species above to choose its alleles.")).toBeNull();
  });

  it("still says what to do when nothing is chosen", async () => {
    routes({ "GET /api/alleles/mhc1": allelesRoute([]) });
    show();
    await waitFor(() => expect(screen.getByText("Mouse")).toBeTruthy());
    expect(screen.getByText(
      "Tick a species above to choose its alleles.")).toBeTruthy();
  });
});
