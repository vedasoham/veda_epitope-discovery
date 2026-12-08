import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Refusal, routes } from "./setup";
import { browse } from "./fixtures";
import { DirectoryPicker } from "../src/components/DirectoryPicker";
import { TooltipProvider } from "../src/components/Tooltip";

/** The sentence veda/services/bindmount.py sends. Kept whole on purpose. */
const COLON_PROBLEM =
  "This folder's path contains a colon, and Docker separates a bind mount's "
  + "source from its destination on colons -- so a container cannot be given "
  + "it at all. The tools that run in containers (Vaxign-ML, and DeepTMHMM in "
  + "local mode) will fail immediately with `invalid spec ... too many "
  + "colons`. A desktop \"Connect to Server\" mount is named after the "
  + "connection, which is where the colon usually comes from. Copy the "
  + "project to a folder on this machine and point the run at that.";

const FUSE_PROBLEM =
  "This folder is on a fuse.gvfsd-fuse mount (/run/user/1000/gvfs) that only "
  + "your own user can read. Docker resolves a bind mount as root, so a "
  + "container would be handed an empty directory -- which shows up as a tool "
  + "finding no sequences rather than as a permissions error.";

function show(path: string, extra: Record<string, any> = {},
              props: Record<string, any> = {}) {
  const stubs = routes({
    "GET /api/fs/quick-locations": () => [
      { label: "Home", path: "/home/u", kind: "local" },
      { label: "Data", path: "/data", kind: "local" },
      { label: "share", path: "/run/user/1000/gvfs/sftp:host=10.0.0.5",
        kind: "remote" },
    ],
    "GET /api/fs/browse": ({ url }: any) =>
      browse({ path: url.searchParams.get("path") ?? path }),
    "POST /api/fs/validate": ({ body }: any) => ({
      path: body.path, ok: true, problem: null,
    }),
    "GET /api/fs/container-check": ({ url }: any) => ({
      path: url.searchParams.get("path"), usable: true, problem: null,
      mount: "/", fstype: "ext4",
    }),
    ...extra,
  });
  const onChoose = vi.fn();
  render(
    <TooltipProvider>
      <DirectoryPicker initialPath={path} onChoose={onChoose} {...props} />
    </TooltipProvider>,
  );
  return { ...stubs, onChoose };
}

describe("choosing a folder", () => {
  it("draws a live disk bar from the server's own figures", async () => {
    show("/data");
    // 92% used: past the 85 attention mark, short of the 95 alarm, and the
    // bar has to be scaled on the disk's own thresholds rather than a
    // generic 0-100.
    //
    // Used before free, as on the machine tiles. This line used to read
    // "40.0 GB free of 500.0 GB", which puts the free figure where every
    // other reading in the app puts the consumed one.
    expect(await screen.findByText(/460\.0 GB used/)).toBeTruthy();
    expect(screen.getByText(/40\.0 GB free/)).toBeTruthy();
    expect(screen.getByText(/92(\.0)?%/)).toBeTruthy();
  });

  it("carries the server's low-space warning rather than inventing one", async () => {
    const warning = "4 GB free. A NetMHCpan run on 2,000 sequences writes "
      + "about 9 GB of JSON before it merges.";
    show("/data", {
      "GET /api/fs/browse": ({ url }: any) =>
        browse({ path: url.searchParams.get("path") ?? "/data",
                 space_warning: warning }),
    });
    expect(await screen.findByText(warning)).toBeTruthy();
  });

  it("refuses a colon path with Docker's real reason, before anything runs", async () => {
    show("/run/user/1000/gvfs/sftp:host=10.0.0.5", {
      "GET /api/fs/container-check": ({ url }: any) => ({
        path: url.searchParams.get("path"), usable: false,
        problem: COLON_PROBLEM,
        mount: "/run/user/1000/gvfs", fstype: "fuse.gvfsd-fuse",
      }),
    });
    expect(await screen.findByText(
      /Containerised steps cannot use this folder/)).toBeTruthy();
    expect(await screen.findByText(/contains a colon/)).toBeTruthy();
    expect(screen.getByText(/too many colons/)).toBeTruthy();
    expect(screen.getByText(/Copy the project to a folder on this machine/))
      .toBeTruthy();
  });

  it("warns about an unreadable FUSE mount but still lets it be chosen", async () => {
    // The point of the distinction: the colon kills the container outright,
    // the mount silently feeds it nothing. Both are warnings here because
    // the steps that do not use containers still work on such a folder.
    const { onChoose } = show("/run/user/1000/gvfs/share", {
      "GET /api/fs/container-check": ({ url }: any) => ({
        path: url.searchParams.get("path"), usable: false,
        problem: FUSE_PROBLEM,
        mount: "/run/user/1000/gvfs", fstype: "fuse.gvfsd-fuse",
      }),
    });
    expect(await screen.findByText(/handed an empty directory/)).toBeTruthy();
    const use = screen.getByRole("button", { name: "Use this folder" });
    expect(use.getAttribute("disabled")).toBeNull();
    await userEvent.click(use);
    expect(onChoose).toHaveBeenCalledWith("/run/user/1000/gvfs/share");
  });

  it("will not let an invalid folder be chosen at all", async () => {
    show("/etc", {
      "POST /api/fs/validate": ({ body }: any) => ({
        path: body.path, ok: false,
        problem: "VEDA cannot write there.",
      }),
    });
    expect(await screen.findByText("VEDA cannot write there.")).toBeTruthy();
    await waitFor(() => expect(
      screen.getByRole("button", { name: "Use this folder" })
        .getAttribute("disabled")).not.toBeNull());
  });

  it("marks folders that already hold results", async () => {
    show("/data");
    // Opening one adopts what is there. Saying so on the row is the only
    // place the user can see it before committing.
    expect(await screen.findByText("has results")).toBeTruthy();
  });

  it("filters as you type and opens the first match on Enter", async () => {
    const { calls } = show("/data");
    const filter = await screen.findByPlaceholderText(/Type to filter/);

    await userEvent.type(filter, "kleb");
    expect(screen.queryByText("listeria")).toBeNull();
    expect(screen.getByText("klebsiella")).toBeTruthy();

    await userEvent.type(filter, "{Enter}");
    await waitFor(() => expect(calls.some((c) =>
      c.path === "/api/fs/browse" &&
      c.method === "GET")).toBe(true));
  });

  it("shows the server's sentence when a folder cannot be read", async () => {
    show("/root", {
      "GET /api/fs/browse": () =>
        new Refusal(403, "Permission denied: /root"),
    });
    expect(await screen.findByText("Permission denied: /root")).toBeTruthy();
  });

  it("flags a network shortcut as a network shortcut", async () => {
    show("/data");
    expect(await screen.findByLabelText("network mount")).toBeTruthy();
  });
});
