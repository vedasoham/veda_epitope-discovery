import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../lib/api";
import type { ProjectSummary } from "../lib/types";
import { Banner } from "../components/Banner";
import { DirectoryPicker } from "../components/DirectoryPicker";
import { Icons } from "../components/Icon";
import { ProjectCard } from "../components/ProjectCard";
import { ResourceMonitor } from "../components/ResourceMonitor";
import { HelpDot, Tooltip } from "../components/Tooltip";
import { HELP } from "../lib/help";

/**
 * The home page.
 *
 * SEARCH_THRESHOLD is carried from the Streamlit version and is a real
 * decision, not a magic number: below six projects a search box is noise
 * that pushes the cards down the page, and above six scanning them stops
 * working. Six is where the two cross.
 */
const SEARCH_THRESHOLD = 6;

type Mode =
  | { kind: "list" }
  | { kind: "create" }
  | { kind: "locate"; project: ProjectSummary };

export function Home({ onOpen }: { onOpen?: (project: ProjectSummary) => void }) {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [query, setQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [mode, setMode] = useState<Mode>({ kind: "list" });
  const [newName, setNewName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    try {
      const params = new URLSearchParams();
      if (showArchived) params.set("include_archived", "true");
      setProjects(await api.get<ProjectSummary[]>(
        `/projects${params.toString() ? `?${params}` : ""}`));
      setError(null);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally {
      setLoading(false);
    }
  }, [showArchived]);

  // Fetching on mount is what an effect is for: the registry is the
  // external system. The lint rule cannot see that the state updates all
  // happen after an await, so it is silenced here rather than worked around.
  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void reload(); }, [reload]);

  // Filtering happens here rather than on the server: the list is small,
  // and a round trip per keystroke would make the box feel worse than
  // useless on a slow link.
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter((p) =>
      p.name.toLowerCase().includes(q) ||
      p.directory.toLowerCase().includes(q) ||
      (p.note ?? "").toLowerCase().includes(q));
  }, [projects, query]);

  const open = async (project: ProjectSummary) => {
    try {
      await api.post(`/projects/${project.id}/touch`);
      await api.post(`/projects/${project.id}/lock`);
      onOpen?.(project);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  };

  const create = async (directory: string) => {
    try {
      const created = await api.post<ProjectSummary>("/projects", {
        name: newName.trim(), directory,
      });
      setMode({ kind: "list" });
      setNewName("");
      await reload();
      if (created.adopted) {
        setError(null);
      }
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  };

  const relocate = async (project: ProjectSummary, directory: string) => {
    try {
      await api.post(`/projects/${project.id}/relocate`, { directory });
      setMode({ kind: "list" });
      await reload();
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  };

  return (
    <div style={{
      padding: `1rem var(--veda-gutter)`, display: "grid", gap: "1rem",
      // Ten per cent narrower than the window, centred. The home page has
      // no sidebar -- it is the one page that runs edge to edge -- so on a
      // wide monitor the banner and the cards stretched the full span and
      // the page had no margin at all. Everything else on the page keeps
      // its own measure; this only takes the outer edge in.
      maxWidth: "none", width: "90%", marginInline: "auto",
    }}>
      <Banner />

      {error && (
        <div role="alert" style={{
          background: "var(--veda-bad-bg)", border: "1px solid var(--veda-bad-line)",
          color: "var(--veda-bad-fg)", borderRadius: "var(--veda-radius-row)",
          padding: "0.55rem 0.7rem", fontSize: "0.8rem",
          display: "flex", gap: 8, alignItems: "flex-start",
        }}>
          <Icons.error size={15} style={{ flexShrink: 0, marginTop: 1 }} />
          <span style={{ flex: 1 }}>{error}</span>
          <Tooltip content={HELP.home.dismiss}>
            <button type="button" onClick={() => setError(null)}
                    className="veda-focus"
                    style={{ background: "none", border: "none", cursor: "pointer",
                             color: "inherit", font: "inherit" }}>
              dismiss
            </button>
          </Tooltip>
        </div>
      )}

      {mode.kind === "create" && (
        <section className="veda-card" style={{ padding: "0.9rem", display: "grid", gap: "0.7rem" }}>
          <h2 className="veda-section-header">
            New project <HelpDot content={HELP.home.newProject} />
          </h2>
          <label style={{ display: "grid", gap: 4 }}>
            <span className="veda-eyebrow" style={{
              display: "inline-flex", alignItems: "center", gap: 5,
            }}>
              Name <HelpDot content={HELP.home.name} />
            </span>
            <input
              autoFocus
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="Listeria surface proteins"
              className="veda-focus"
              style={{
                font: "inherit", fontSize: "0.85rem", padding: "0.35rem 0.55rem",
                border: "1px solid var(--veda-line)",
                borderRadius: "var(--veda-radius-button)", color: "var(--veda-text)",
              }}
            />
          </label>
          <span className="veda-eyebrow" style={{
            display: "inline-flex", alignItems: "center", gap: 5,
          }}>
            Where its data lives <HelpDot content={HELP.home.folder} />
          </span>
          <DirectoryPicker
            onChoose={(path) => void create(path)}
            onCancel={() => setMode({ kind: "list" })}
            confirmLabel="Create here"
          />
        </section>
      )}

      {mode.kind === "locate" && (
        <section className="veda-card" style={{ padding: "0.9rem", display: "grid", gap: "0.7rem" }}>
          <h2 className="veda-section-header" style={{
            display: "flex", alignItems: "center", gap: 6,
          }}>
            Where is “{mode.project.name}” now?
            <HelpDot content={HELP.home.relocate} />
          </h2>
          <p style={{ margin: 0, fontSize: "0.8rem", color: "var(--veda-muted)",
                      maxWidth: "var(--veda-measure)" }}>
            VEDA last saw it at <code className="veda-mono">{mode.project.directory}</code>.
            Nothing has been deleted — a share mounted somewhere else, a renamed
            folder or an unplugged drive all look like this.
          </p>
          <DirectoryPicker
            initialPath={mode.project.directory}
            onChoose={(path) => void relocate(mode.project, path)}
            onCancel={() => setMode({ kind: "list" })}
            confirmLabel="This is it"
          />
        </section>
      )}

      {mode.kind === "list" && (
        <>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h2 className="veda-page-title" style={{ flex: 1 }}>Projects</h2>
            {projects.length >= SEARCH_THRESHOLD && (
              <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Icons.search size={14} style={{ color: "var(--veda-muted)" }} />
                <span style={{ position: "absolute", width: 1, height: 1,
                               overflow: "hidden", clip: "rect(0 0 0 0)" }}>
                  Search projects
                </span>
                <Tooltip content={HELP.home.search}>
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search"
                  className="veda-focus"
                  style={{
                    font: "inherit", fontSize: "0.8rem", padding: "0.3rem 0.55rem",
                    border: "1px solid var(--veda-line)",
                    borderRadius: "var(--veda-radius-button)", color: "var(--veda-text)",
                  }}
                />
                </Tooltip>
              </label>
            )}
            <Tooltip content={HELP.home.showArchived}>
              <label style={{ display: "flex", alignItems: "center", gap: 5,
                              fontSize: "0.76rem", color: "var(--veda-muted)" }}>
                <input
                  type="checkbox"
                  checked={showArchived}
                  onChange={(e) => setShowArchived(e.target.checked)}
                  className="veda-focus"
                />
                show archived
              </label>
            </Tooltip>
            <Tooltip content={HELP.home.newProject}>
            <button
              type="button"
              className="veda-focus"
              onClick={() => setMode({ kind: "create" })}
              style={{
                display: "inline-flex", alignItems: "center", gap: 5,
                background: "var(--veda-grad-primary)", color: "#fff", border: "none",
                borderRadius: "var(--veda-radius-button)", padding: "0.4rem 0.95rem",
                font: "inherit", fontWeight: 650, fontSize: "0.8rem",
                boxShadow: "var(--veda-shadow-primary)", cursor: "pointer",
              }}
            >
              <Icons.plus size={15} /> New project
            </button>
            </Tooltip>
          </div>

          {loading && <p className="veda-eyebrow">Reading the registry…</p>}

          {!loading && shown.length === 0 && (
            <div className="veda-card" style={{ padding: "1.4rem", textAlign: "center" }}>
              <p style={{ margin: 0, color: "var(--veda-muted)", fontSize: "0.85rem" }}>
                {query
                  ? "No project matches that."
                  : "No projects yet. A project is a name and a folder — " +
                    "point one at a folder that already has results and it " +
                    "adopts them."}
              </p>
            </div>
          )}

          <div style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(19rem, 1fr))",
            gap: "0.9rem",
          }}>
            {shown.map((project) => (
              <ProjectCard
                key={project.id}
                project={project}
                onOpen={(p) => void open(p)}
                onLocate={(p) => setMode({ kind: "locate", project: p })}
              />
            ))}
          </div>
        </>
      )}

      <section style={{ display: "grid", gap: "0.5rem" }}>
        <h2 className="veda-section-header" style={{
          display: "flex", alignItems: "center", gap: 6,
        }}>
          This machine <HelpDot content={HELP.home.machine} />
        </h2>
        <ResourceMonitor path="/" />
      </section>
    </div>
  );
}
