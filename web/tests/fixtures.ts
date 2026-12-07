import type { BrowseResponse, ProjectSummary, ResourceSample } from "../src/lib/types";

export function project(over: Partial<ProjectSummary> = {}): ProjectSummary {
  return {
    id: "p1",
    name: "Listeria surface",
    directory: "/data/listeria",
    status: "ongoing",
    created: "2026-11-01T09:00:00",
    modified: "2026-12-01T09:00:00",
    last_opened: "2026-12-06T09:00:00",
    finished_at: null,
    finished: false,
    archived: false,
    note: null,
    missing: false,
    steps_done: 3,
    steps_total: 12,
    has_results: true,
    next_step: "5. DeepLoc2",
    adopted: false,
    ...over,
  };
}

export function browse(over: Partial<BrowseResponse> = {}): BrowseResponse {
  return {
    path: "/data",
    parent: "/",
    entries: [
      { name: "listeria", path: "/data/listeria", is_project: true },
      { name: "klebsiella", path: "/data/klebsiella", is_project: false },
      { name: "scratch", path: "/data/scratch", is_project: false },
    ],
    truncated: false,
    space: {
      path: "/data",
      total_bytes: 500_000_000_000,
      used_bytes: 460_000_000_000,
      free_bytes: 40_000_000_000,
      percent: 92.0,
    },
    space_warning: null,
    ...over,
  };
}

export function sample(over: Partial<ResourceSample> = {}): ResourceSample {
  return {
    cpu_percent: 21.5,
    memory_percent: 54.0,
    memory_used_bytes: 8_600_000_000,
    memory_total_bytes: 16_000_000_000,
    process_memory_bytes: 420_000_000,
    process_percent: 2.6,
    cpu_temp_c: null,
    gpu_percent: null,
    vram_percent: null,
    gpu_name: null,
    disk: {
      path: "/",
      total_bytes: 500_000_000_000,
      used_bytes: 300_000_000_000,
      free_bytes: 200_000_000_000,
      percent: 60.0,
    },
    sampled_at: 1_765_000_000,
    ...over,
  };
}
