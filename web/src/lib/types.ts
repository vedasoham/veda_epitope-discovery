/** Mirrors veda/api/schemas.py. A field renamed there is a break here. */

export interface DiskInfo {
  path: string;
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
  percent: number;
}

export interface ResourceSample {
  cpu_percent: number | null;
  memory_percent: number | null;
  memory_used_bytes: number | null;
  memory_total_bytes: number | null;
  process_memory_bytes: number | null;
  process_percent: number | null;
  cpu_temp_c: number | null;
  gpu_percent: number | null;
  vram_percent: number | null;
  gpu_name: string | null;
  disk: DiskInfo | null;
  sampled_at: number;
}

export type ProjectStatus = "ongoing" | "finished" | "archived";

export interface ProjectSummary {
  id: string;
  name: string;
  directory: string;
  status: ProjectStatus;
  created: string | null;
  modified: string | null;
  last_opened: string | null;
  finished_at: string | null;
  finished: boolean;
  archived: boolean;
  note: string | null;
  /** The folder is gone. A state with an action (relocate), not an error. */
  missing: boolean;
  steps_done: number;
  steps_total: number;
  has_results: boolean;
  next_step: string | null;
  adopted: boolean;
}

export interface ProjectDetail extends ProjectSummary {
  statuses: Record<string, string>;
  space: DiskInfo | null;
  space_warning: string | null;
  lock: Record<string, unknown> | null;
  held_elsewhere: boolean;
}

export interface DirEntry {
  name: string;
  path: string;
  is_project: boolean;
}

export interface BrowseResponse {
  path: string;
  parent: string | null;
  entries: DirEntry[];
  truncated: boolean;
  space: DiskInfo | null;
  space_warning: string | null;
}

export interface QuickLocation {
  label: string;
  path: string;
  kind: string;
}

export interface ContainerCheck {
  path: string;
  usable: boolean;
  problem: string | null;
  mount: string | null;
  fstype: string | null;
}

export interface ValidateResponse {
  path: string;
  ok: boolean;
  problem: string | null;
}

export type StepStatus =
  | "idle" | "running" | "finalizing" | "completed"
  | "failed" | "stopped" | "stale";

export interface StepState {
  label: string;
  status: "done" | "active" | "pending" | "view";
}

export interface JobState {
  job_id: string | null;
  project_id: string;
  step_key: string;
  status: StepStatus;
  stopping: boolean;
  started_at: number | null;
  elapsed: number | null;
  error: string | null;
  progress: {
    phase: string | null;
    completed: number | null;
    total: number | null;
    parts: number | null;
    pct: number | null;
  };
  source: "live" | "file" | "healed";
  gate_reason: string | null;
}
