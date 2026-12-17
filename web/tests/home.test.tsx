import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Refusal, routes } from "./setup";
import { browse, project } from "./fixtures";
import { Home } from "../src/pages/Home";
import { TooltipProvider } from "../src/components/Tooltip";

function show(ui: React.ReactElement) {
  return render(<TooltipProvider>{ui}</TooltipProvider>);
}

const fsStubs = {
  "GET /api/fs/quick-locations": () => [
    { label: "Home", path: "/home/u", kind: "local" },
    { label: "Data", path: "/data", kind: "local" },
  ],
  // Echo the path asked for, as the real server does. A stub that always
  // answers with one folder would hide the picker losing track of where
  // it is, which is the bug this test is here to catch.
  "GET /api/fs/browse": ({ url }: any) => {
    const path = url.searchParams.get("path") ?? "/data";
    if (path === "/data") return browse();
    return browse({ path, parent: "/data", entries: [] });
  },
  "POST /api/fs/validate": ({ body }: any) => ({
    path: body.path, ok: true, problem: null,
  }),
  "GET /api/fs/container-check": ({ url }: any) => ({
    path: url.searchParams.get("path"), usable: true,
    problem: null, mount: "/", fstype: "ext4",
  }),
};

/**
 * The create form asks where VEDA would put the project, debounced, as the
 * name is typed. Echoing the name back through the same slug rule the server
 * uses keeps the assertion about what the page *shows* rather than about what
 * the stub happens to return.
 */
const suggestStub = {
  "GET /api/projects/default-directory": ({ url }: any) => {
    const name = url.searchParams.get("name") ?? "";
    const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "project";
    return { directory: `/opt/veda/data/projects/${slug}`,
             root: "/opt/veda/data/projects", name: slug, exists: false };
  },
};

describe("the project list", () => {
  it("opens a project: touch, lock, then hand it to the shell", async () => {
    const { calls } = routes({
      "GET /api/projects": () => [project()],
      "POST /api/projects/p1/touch": () => ({}),
      "POST /api/projects/p1/lock": () => ({}),
      ...fsStubs,
    });
    const onOpen = vi.fn();
    show(<Home onOpen={onOpen} />);

    await userEvent.click(await screen.findByRole("button", { name: "Open" }));

    await waitFor(() => expect(onOpen).toHaveBeenCalledOnce());
    // The lock must be taken before the shell is shown, not after: a second
    // tab that opens the same project in between would get no warning.
    const paths = calls.map((c) => c.path);
    expect(paths.filter((p) => p.startsWith("/api/projects/p1"))).toEqual([
      "/api/projects/p1/touch", "/api/projects/p1/lock",
    ]);
    expect(onOpen.mock.calls[0][0].name).toBe("Listeria surface");
  });

  it("offers Locate, not Open, for a project whose folder is gone", async () => {
    routes({
      "GET /api/projects": () => [project({ missing: true })],
      ...fsStubs,
    });
    show(<Home />);

    expect(await screen.findByText("folder missing")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Locate/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Open" })).toBeNull();
  });

  it("relocates a missing project to the folder the user picks", async () => {
    const { calls } = routes({
      "GET /api/projects": () => [project({ missing: true })],
      "POST /api/projects/p1/relocate": () => project(),
      ...fsStubs,
      "GET /api/fs/browse": ({ url }: any) => {
        const path = url.searchParams.get("path") ?? "/data";
        if (path === "/data/listeria") {
          return new Refusal(404, "No such folder: /data/listeria");
        }
        return browse({ path, parent: path === "/data" ? "/" : "/data",
                        entries: path === "/data" ? browse().entries : [] });
      },
    });
    show(<Home />);

    await userEvent.click(await screen.findByRole("button", { name: /Locate/ }));
    expect(await screen.findByText(/Where is/)).toBeTruthy();
    // Nothing has been deleted -- the page has to say so, because a missing
    // folder reads as lost work and the user's next move depends on it.
    expect(screen.getByText(/Nothing has been deleted/)).toBeTruthy();

    // The picker starts where VEDA last saw the project, and that is the one
    // path guaranteed not to work. It has to show the server's complaint and
    // still let the user go somewhere else, rather than dead-ending.
    expect(await screen.findByText(/No such folder/)).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: /Data/ }));
    await userEvent.click(await screen.findByText("klebsiella"));
    await userEvent.click(await screen.findByRole("button", { name: "This is it" }));

    await waitFor(() => {
      const post = calls.find((c) => c.path === "/api/projects/p1/relocate");
      expect(post?.body).toEqual({ directory: "/data/klebsiella" });
    });
  });

  it("shows the chip the precedence demands, not every true fact", async () => {
    // Missing wins over finished. Both are true; only one has an action.
    routes({
      "GET /api/projects": () => [
        project({ missing: true, finished: true, status: "finished" }),
      ],
      ...fsStubs,
    });
    show(<Home />);

    expect(await screen.findByText("folder missing")).toBeTruthy();
    expect(screen.queryByText("finished")).toBeNull();
  });

  it("counts steps on the chip when a project is part way through", async () => {
    routes({ "GET /api/projects": () => [project()], ...fsStubs });
    show(<Home />);
    expect(await screen.findByText("3 of 12")).toBeTruthy();
  });

  it("hides the search box below six projects and shows it at six", async () => {
    const five = [1, 2, 3, 4, 5].map((n) =>
      project({ id: `p${n}`, name: `Project ${n}` }));
    const { fetchMock } = routes({
      "GET /api/projects": () => five, ...fsStubs,
    });
    const first = show(<Home />);
    await screen.findByText("Project 1");
    expect(screen.queryByPlaceholderText("Search")).toBeNull();
    first.unmount();

    fetchMock.mockClear();
    routes({
      "GET /api/projects": () => [...five, project({ id: "p6", name: "Project 6" })],
      ...fsStubs,
    });
    show(<Home />);
    await screen.findByText("Project 6");
    expect(screen.getByPlaceholderText("Search")).toBeTruthy();
  });

  it("filters on name, folder and note", async () => {
    routes({
      "GET /api/projects": () => [
        project({ id: "a", name: "Alpha", directory: "/data/alpha" }),
        project({ id: "b", name: "Beta", directory: "/mnt/share/beta" }),
        project({ id: "c", name: "Gamma", directory: "/data/gamma",
                  note: "the pilot run" }),
        project({ id: "d", name: "Delta" }),
        project({ id: "e", name: "Epsilon" }),
        project({ id: "f", name: "Zeta" }),
      ],
      ...fsStubs,
    });
    show(<Home />);
    const box = await screen.findByPlaceholderText("Search");

    await userEvent.type(box, "share");
    expect(screen.getByText("Beta")).toBeTruthy();
    expect(screen.queryByText("Alpha")).toBeNull();

    await userEvent.clear(box);
    await userEvent.type(box, "pilot");
    expect(screen.getByText("Gamma")).toBeTruthy();
    expect(screen.queryByText("Beta")).toBeNull();
  });

  it("asks the server for archived projects only when asked to show them", async () => {
    const { calls } = routes({
      "GET /api/projects": ({ url }: any) =>
        url.searchParams.get("include_archived")
          ? [project(), project({ id: "p2", name: "Old run", archived: true,
                                  status: "archived" })]
          : [project()],
      ...fsStubs,
    });
    show(<Home />);
    await screen.findByText("Listeria surface");
    expect(screen.queryByText("Old run")).toBeNull();

    await userEvent.click(screen.getByRole("checkbox", { name: /show archived/ }));
    expect(await screen.findByText("Old run")).toBeTruthy();
    expect(calls.some((c) => c.path === "/api/projects")).toBe(true);
  });

  it("shows the server's refusal word for word", async () => {
    // The server writes its refusals for the person reading them. A client
    // that paraphrases ends up with two explanations that drift apart.
    const sentence =
      "Could not make /srv/veda/projects, where VEDA keeps the projects it "
      + "creates: Permission denied. Set $VEDA_DATA_DIR to a folder you can "
      + "write to, or choose a folder for this project yourself.";
    routes({
      "GET /api/projects": () => [],
      "POST /api/projects": () => new Refusal(400, sentence),
      ...fsStubs, ...suggestStub,
    });
    show(<Home />);

    await userEvent.click(await screen.findByRole("button", { name: /New project/ }));
    await userEvent.type(screen.getByPlaceholderText(/Listeria surface/), "Nested");
    await userEvent.click(await screen.findByRole("button", { name: "Create project" }));

    expect(await screen.findByText(sentence)).toBeTruthy();
  });

  it("says what a project is when there are none", async () => {
    routes({ "GET /api/projects": () => [], ...fsStubs });
    show(<Home />);
    expect(await screen.findByText(/A project is a name/)).toBeTruthy();
  });
});

/**
 * Creating a project is a name and nothing else.
 *
 * The folder used to be the user's to find, which meant a biologist starting
 * their first analysis was asked, before anything else, to decide where on a
 * lab machine gigabytes of tool output should live. VEDA picks the folder,
 * and these tests pin the two halves of that: the request carries no
 * directory at all, and the page says where the folder will be before it is
 * made.
 */
describe("creating a project", () => {
  const open = async () => {
    show(<Home />);
    await userEvent.click(await screen.findByRole("button", { name: /New project/ }));
    await userEvent.type(screen.getByPlaceholderText(/Listeria surface/),
                         "Listeria surface proteins");
  };

  it("sends a name and no directory, letting the server choose", async () => {
    const { calls } = routes({
      "GET /api/projects": () => [],
      "POST /api/projects": () => project(),
      ...fsStubs, ...suggestStub,
    });
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Create project" }));

    await waitFor(() => {
      const post = calls.find((c) => c.method === "POST"
                                  && c.path === "/api/projects");
      // Not `{ directory: "" }` and not the suggested path echoed back: the
      // server resolves it under the registry lock, so two tabs creating at
      // once cannot be handed the same folder.
      expect(post?.body).toEqual({ name: "Listeria surface proteins" });
    });
  });

  it("shows the folder it is about to make, named after the project", async () => {
    routes({
      "GET /api/projects": () => [],
      "POST /api/projects": () => project(),
      ...fsStubs, ...suggestStub,
    });
    await open();
    expect(await screen.findByText(
      "/opt/veda/data/projects/listeria-surface-proteins")).toBeTruthy();
  });

  it("asks the server for the path rather than working it out", async () => {
    // The slug rule and the -2 that avoids a folder already in use live on
    // the server. A client that built the path itself would promise one
    // folder and get another.
    const { calls } = routes({
      "GET /api/projects": () => [],
      ...fsStubs, ...suggestStub,
    });
    await open();
    await waitFor(() => {
      expect(calls.some((c) =>
        c.path === "/api/projects/default-directory")).toBe(true);
    });
  });

  it("still lets the folder be chosen, for a share or an adoption", async () => {
    const { calls } = routes({
      "GET /api/projects": () => [],
      "POST /api/projects": () => project(),
      ...fsStubs, ...suggestStub,
    });
    await open();
    await userEvent.click(
      screen.getByRole("button", { name: /Choose a folder myself/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Data/ }));
    await userEvent.click(await screen.findByText("klebsiella"));
    await userEvent.click(
      await screen.findByRole("button", { name: "Create here" }));

    await waitFor(() => {
      const post = calls.find((c) => c.method === "POST"
                                  && c.path === "/api/projects");
      expect(post?.body).toEqual({ name: "Listeria surface proteins",
                                   directory: "/data/klebsiella" });
    });
  });

  it("takes Enter in the name field as the whole gesture", async () => {
    const { calls } = routes({
      "GET /api/projects": () => [],
      "POST /api/projects": () => project(),
      ...fsStubs, ...suggestStub,
    });
    await open();
    await userEvent.keyboard("{Enter}");

    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST"
                            && c.path === "/api/projects")).toBe(true);
    });
  });

  it("will not create a project with no name", async () => {
    routes({ "GET /api/projects": () => [], ...fsStubs, ...suggestStub });
    show(<Home />);
    await userEvent.click(await screen.findByRole("button", { name: /New project/ }));
    const button = await screen.findByRole("button", { name: "Create project" });
    expect(button.hasAttribute("disabled")).toBe(true);
  });

  it("names the directory, not a folder, until something is typed", async () => {
    // The server's fallback slug is "project". Drawn as a path it reads as
    // a promise to make a folder called "project", which is not what
    // pressing Create with a name typed would do.
    routes({ "GET /api/projects": () => [], ...fsStubs, ...suggestStub });
    show(<Home />);
    await userEvent.click(await screen.findByRole("button", { name: /New project/ }));

    expect(await screen.findByText("/opt/veda/data/projects")).toBeTruthy();
    expect(screen.queryByText("/opt/veda/data/projects/project")).toBeNull();
  });
});

describe("what a project card says about itself", () => {
  it("names the step to come back to, rather than hiding it in a hover", () => {
    // Five cards for five projects differ only by name and path until
    // this line. It used to be in the Open button's title.
    routes({
      "GET /api/projects": () => [
        project({ id: "p1", name: "alpha", next_step: "6. DeepTMHMM" }),
      ],
      ...fsStubs,
    });
    show(<Home onOpen={() => {}} />);
    return waitFor(() =>
      expect(screen.getByText("6. DeepTMHMM")).toBeTruthy());
  });

  it("says nothing about a next step for a project it cannot find", () => {
    // A missing project offers Locate, not Open. Telling somebody which
    // step is next, for a folder that is not there, is an instruction they
    // cannot follow.
    routes({
      "GET /api/projects": () => [
        project({ id: "p1", name: "alpha", missing: true,
                  next_step: "6. DeepTMHMM" }),
      ],
      ...fsStubs,
    });
    show(<Home onOpen={() => {}} />);
    return waitFor(() => {
      expect(screen.getByRole("button", { name: /Locate/ })).toBeTruthy();
      expect(screen.queryByText("6. DeepTMHMM")).toBeNull();
    });
  });
});
