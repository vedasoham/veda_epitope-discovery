import { useCallback, useEffect, useState } from "react";
import { api, ApiError, releaseLock } from "./lib/api";
import type { ProjectSummary, StepInfo, StepState } from "./lib/types";
import { Home } from "./pages/Home";
import { Step } from "./pages/Step";
import { Icons } from "./components/Icon";
import { ResourceMonitor } from "./components/ResourceMonitor";
import { Banner } from "./components/Banner";
import { HelpDot, Tooltip } from "./components/Tooltip";
import { HELP } from "./lib/help";
import { Sidebar } from "./components/Sidebar";

/**
 * The shell.
 *
 * Two places to be: the project list, or one project. There is no router
 * because there are no URLs to share -- a project is a folder on this
 * machine, and a link to one would be a link that only works here. State
 * in a variable says that honestly; a path in the address bar would not.
 *
 * What this holds is the frame the step panels hang in: the sidebar reading
 * real step states from the server, the project's name and folder, and the
 * way back to the list. `pages/Step.tsx` decides what one step looks like.
 */

type Route = { page: "home" } | { page: "project"; project: ProjectSummary };

/** How often the open project's lock is refreshed. See the effect below. */
const LOCK_HEARTBEAT_MS = 45_000;

export default function App() {
  const [route, setRoute] = useState<Route>({ page: "home" });

  if (route.page === "home") {
    return <Home onOpen={(project) => setRoute({ page: "project", project })} />;
  }
  return (
    <Workspace
      project={route.project}
      onLeave={() => setRoute({ page: "home" })}
    />
  );
}

function Workspace({
  project, onLeave,
}: { project: ProjectSummary; onLeave: () => void }) {
  const [steps, setSteps] = useState<StepState[]>([]);
  const [current, setCurrent] = useState<string | undefined>(
    project.next_step ?? undefined);
  const [catalogue, setCatalogue] = useState<StepInfo[]>([]);
  const [error, setError] = useState<string | null>(null);

  // The sidebar speaks labels ("2. NetMHCpan") because that is what the
  // project's own progress file records; the API speaks keys. The catalogue
  // is the only thing that knows the mapping, so it is asked once rather
  // than the mapping being written out here where it would drift.
  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const all = await api.get<StepInfo[]>("/steps");
        if (live) setCatalogue(all);
      } catch { /* the sidebar still works; the panel says why it cannot */ }
    })();
    return () => { live = false; };
  }, []);

  const currentKey = catalogue.find((s) => s.label === current)?.key;

  const load = useCallback(async () => {
    try {
      setSteps(await api.get<StepState[]>(`/projects/${project.id}/steps`));
      setError(null);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [project.id]);

  // See the note in pages/Home.tsx: the state updates are all past an
  // await, which this rule does not trace.
  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  // Keep the lock alive while this tab has the project open.
  //
  // The server treats a lock whose heartbeat is older than
  // LOCK_STALE_SECONDS (180) as abandoned, and `acquire_lock` refreshes as
  // well as claims. Nothing was refreshing it: a lock taken on open went
  // stale after three minutes, so a second tab -- or a second machine on
  // the same share -- could take a project somebody was actively running a
  // tool in, which is the one thing the lock exists to prevent. 45 s gives
  // four attempts inside the window, so a couple of failed requests on a
  // slow share do not drop the claim.
  useEffect(() => {
    const beat = () => { void api.post(`/projects/${project.id}/lock`).catch(() => {}); };
    const timer = setInterval(beat, LOCK_HEARTBEAT_MS);
    return () => { clearInterval(timer); };
  }, [project.id]);

  // Give the lock back when the tab goes away, not only when the user
  // clicks out of the project. `pagehide` rather than `unload`: it is the
  // event that still fires when a page is frozen into the back/forward
  // cache, and `unload` is ignored outright by some browsers for exactly
  // that reason.
  useEffect(() => {
    const drop = () => { releaseLock(project.id); };
    window.addEventListener("pagehide", drop);
    return () => { window.removeEventListener("pagehide", drop); };
  }, [project.id]);

  // Releasing the lock on the way out is the whole point of taking it. A
  // tab that closes without this leaves a lock behind, which is why the
  // server also expires them -- but the server's timeout is the backstop,
  // not the plan.
  const leave = async () => {
    try { await api.del(`/projects/${project.id}/lock`); } catch { /* going anyway */ }
    onLeave();
  };

  return (
    <div style={{ display: "flex", minHeight: "100vh", alignItems: "stretch" }}>
      <Sidebar
        steps={steps}
        current={current}
        onSelect={setCurrent}
        projectName={project.name}
        footer={
          <Tooltip content={HELP.shell.allProjects} side="right">
          <button
            type="button"
            className="veda-focus"
            onClick={() => void leave()}
            style={{
              display: "flex", alignItems: "center", gap: 6, width: "100%",
              background: "none", border: "1px solid var(--veda-line)",
              borderRadius: "var(--veda-radius-button)", padding: "0.4rem 0.6rem",
              font: "inherit", fontSize: "0.76rem", color: "var(--veda-muted)",
              cursor: "pointer",
            }}
          >
            <Icons.home size={14} /> All projects
          </button>
          </Tooltip>
        }
      />

      <main style={{
        flex: 1, minWidth: 0, padding: "1rem var(--veda-gutter)",
        display: "grid", gap: "1rem", alignContent: "start",
      }}>
        {/* Here rather than inside pages/Step.tsx, because "on every page"
            is a property of the shell. While each page rendered its own,
            the project pages simply did not, and nothing could notice. */}
        <Banner />

        <header style={{ display: "grid", gap: 2 }}>
          <Tooltip content={HELP.shell.project}>
            <h1 className="veda-page-title" tabIndex={0}
                style={{ margin: 0, cursor: "help", justifySelf: "start" }}>
              {project.name}
            </h1>
          </Tooltip>
          <Tooltip content={HELP.shell.directory}>
            <code className="veda-mono" tabIndex={0} style={{
              fontSize: "0.74rem", color: "var(--veda-muted)",
              cursor: "help", justifySelf: "start",
            }}>
              {project.directory}
            </code>
          </Tooltip>
        </header>

        {error && (
          <div role="alert" style={{
            background: "var(--veda-bad-bg)", border: "1px solid var(--veda-bad-line)",
            color: "var(--veda-bad-fg)", borderRadius: "var(--veda-radius-row)",
            padding: "0.55rem 0.7rem", fontSize: "0.8rem",
          }}>
            {error}
          </div>
        )}

        {currentKey ? (
          <Step
            key={currentKey}
            projectId={project.id}
            stepKey={currentKey}
            onProgressed={() => { void load(); }}
            onGoToStep={setCurrent}
          />
        ) : (
          <section className="veda-card" style={{ padding: "1rem", display: "grid", gap: "0.5rem" }}>
            <h2 className="veda-section-header" style={{
              display: "flex", alignItems: "center", gap: 6,
            }}>
              Pick a step <HelpDot content={HELP.shell.steps} />
            </h2>
            <p style={{
              margin: 0, fontSize: "0.82rem", color: "var(--veda-muted)",
              maxWidth: "var(--veda-measure)",
            }}>
              The sidebar is reading real state from this project's folder, so
              what it shows as finished really is on disk.
            </p>
          </section>
        )}

        <section style={{ display: "grid", gap: "0.5rem" }}>
          <h2 className="veda-section-header" style={{
            display: "flex", alignItems: "center", gap: 6,
          }}>
            This machine <HelpDot content={HELP.home.machine} />
          </h2>
          <ResourceMonitor path={project.directory} />
        </section>
      </main>
    </div>
  );
}
