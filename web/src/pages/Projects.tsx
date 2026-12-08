import {
  AlertTriangle,
  Archive,
  ArchiveRestore,
  BookOpenCheck,
  CloudUpload,
  Download,
  ExternalLink,
  Film,
  FolderOpen,
  Globe,
  Layers,
  Play,
  Plus,
  Presentation,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserCheck,
  X,
} from "lucide-react";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  api,
  hostAgentName,
  inAntigravitySidecar,
  isAntigravitySidecarOnly,
  isMcpAppHost,
  sendToHostAgent,
  subtitlesUrl,
  videoUrl,
  type GDriveStatus,
  type ProjectFilterStatus,
  type ProjectSummary,
  type RenderDetail,
  type Scenario,
  type Settings,
  type WebCaptureMode,
} from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import DriveFolderModal, { type DriveDestination } from "../components/DriveFolderModal";
import { Alert, Badge, Button, Empty, Field } from "../components/ui";

const SCENARIO_BADGE: Record<Scenario, { label: string; tone: "blue" | "amber" | "violet" | "green" }> = {
  slides: { label: "Slides", tone: "blue" },
  website: { label: "Live Web", tone: "amber" },
  terminal: { label: "Terminal", tone: "green" },
  hybrid: { label: "Hybrid", tone: "violet" },
};

type ResFilter = "all" | "4k" | "1080p";

const STATUS_OPTIONS: { value: ProjectFilterStatus; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "archived", label: "Archived" },
  { value: "all", label: "All" },
];

const DRIVE_FOLDER_ID_KEY = "demolab_drive_folder_id";
function loadSavedDriveFolderId(): string {
  try {
    return localStorage.getItem(DRIVE_FOLDER_ID_KEY) || "root";
  } catch {
    return "root";
  }
}
function saveDriveFolderId(v: string) {
  try {
    localStorage.setItem(DRIVE_FOLDER_ID_KEY, v || "root");
  } catch {
    /* ignore */
  }
}

function formatDuration(secs: number): string {
  const s = Math.max(0, Math.round(secs));
  return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

function formatMiB(bytes?: number): string {
  if (!bytes || bytes <= 0) return "";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function renderWebAuthBadge(p: ProjectSummary) {
  if (p.scenario !== "website" && p.scenario !== "hybrid" && !p.base_url) return null;
  const st = p.web_auth_status;
  if (st === "confirm_account") {
    return (
      <Link to={`/projects/${p.id}?tab=rehearse`} className="inline-flex max-w-full hover:opacity-85" title="Confirm browser account">
        <Badge tone="amber">
          <UserCheck className="size-3 shrink-0" aria-hidden="true" />
          <span className="max-w-44 truncate">Confirm{p.web_auth_account ? ` · ${p.web_auth_account}` : " Account"}</span>
        </Badge>
      </Link>
    );
  }
  if (st === "login_required") {
    return (
      <Link to={`/projects/${p.id}?tab=rehearse`} className="inline-flex hover:opacity-85" title="Sign in inside AGY Browser">
        <Badge tone="amber">
          <ShieldAlert className="size-3 shrink-0" aria-hidden="true" />
          Sign-In Needed
        </Badge>
      </Link>
    );
  }
  if (st === "switching_account") {
    return (
      <Link to={`/projects/${p.id}?tab=rehearse`} className="inline-flex hover:opacity-85" title="Account switch in progress">
        <Badge tone="amber">
          <RefreshCw className="size-3 shrink-0" aria-hidden="true" />
          Switching Account
        </Badge>
      </Link>
    );
  }
  if (st === "authenticated" && p.web_auth_account) {
    return (
      <Link to={`/projects/${p.id}?tab=rehearse`} className="inline-flex max-w-full hover:opacity-85" title="Active browser session">
        <Badge tone="green">
          <ShieldCheck className="size-3 shrink-0" aria-hidden="true" />
          <span className="max-w-44 truncate">Signed In · {p.web_auth_account}</span>
        </Badge>
      </Link>
    );
  }
  return null;
}

export default function Projects({ settings }: { settings: Settings | null }) {
  const nav = useNavigate();
  const [list, setList] = useState<ProjectSummary[] | null>(null);
  const [gdrive, setGdrive] = useState<GDriveStatus | null>(null);
  const [statusFilter, setStatusFilter] = useState<ProjectFilterStatus>("active");
  const [query, setQuery] = useState("");
  const [resFilter, setResFilter] = useState<ResFilter>("all");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkDeleteOpen, setBulkDeleteOpen] = useState(false);
  const [webDemoOpen, setWebDemoOpen] = useState(false);
  const [webDemoName, setWebDemoName] = useState("");
  const [webDemoUrl, setWebDemoUrl] = useState("");
  const [webDemoMode, setWebDemoMode] = useState<WebCaptureMode>("live_video");
  const [webDemoGoal, setWebDemoGoal] = useState("");
  const [webDemoAccount, setWebDemoAccount] = useState("");
  const [webDemoBusy, setWebDemoBusy] = useState(false);
  const [playingKey, setPlayingKey] = useState("");
  const [err, setErr] = useState("");
  const [toast, setToast] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<{ id: string; name: string } | null>(null);
  const [driveTarget, setDriveTarget] = useState<{ project: ProjectSummary; render: RenderDetail } | null>(null);
  const [driveBusy, setDriveBusy] = useState(false);
  const [refreshingFolders, setRefreshingFolders] = useState(false);

  const selectAllRef = useRef<HTMLInputElement | null>(null);
  const lastClickedIdRef = useRef<string | null>(null);
  const shiftKeyRef = useRef(false);
  const webDemoDlgRef = useRef<HTMLDialogElement | null>(null);
  const webDemoTitleId = useId();

  useEffect(() => {
    const dlg = webDemoDlgRef.current;
    if (!dlg) return;
    if (webDemoOpen && !dlg.open) dlg.showModal();
    if (!webDemoOpen && dlg.open) dlg.close();
  }, [webDemoOpen]);

  const load = useCallback(() => {
    api
      .projects("all")
      .then((res) => {
        setList(res);
        setErr("");
        const existing = new Set(res.map((p) => p.id));
        setSelectedIds((prev) => {
          let changed = false;
          const next = new Set<string>();
          prev.forEach((id) => {
            if (existing.has(id)) next.add(id);
            else changed = true;
          });
          return changed ? next : prev;
        });
      })
      .catch((e) => setErr(e.message));
  }, []);

  const refreshGdrive = useCallback(() => {
    api.gdriveStatus().then(setGdrive).catch(() => {});
  }, []);

  useEffect(() => {
    load();
    refreshGdrive();
    const id = setInterval(() => {
      if (document.visibilityState === "visible") {
        load();
        refreshGdrive();
      }
    }, 4000);
    return () => clearInterval(id);
  }, [load, refreshGdrive]);

  useEffect(() => {
    setRefreshingFolders(false);
  }, [gdrive?.updated_at]);

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast((cur) => (cur === msg ? "" : cur)), 4000);
  };

  const askAgy = async (prompt: string) => {
    await sendToHostAgent(prompt);
    showToast(`Sent prompt to ${hostAgentName()} chat.`);
  };

  const handleCreateWebDemo = async (e: React.FormEvent) => {
    e.preventDefault();
    const rawUrl = webDemoUrl.trim();
    if (!rawUrl) {
      setErr("Enter the target Web UI URL for the demonstration.");
      return;
    }
    const normalizedUrl = /^https?:\/\//i.test(rawUrl)
      ? rawUrl
      : /^(localhost|127\.0\.0\.1)(:|\/|$)/i.test(rawUrl)
        ? `http://${rawUrl}`
        : `https://${rawUrl}`;
    const derivedTitle =
      webDemoName.trim() ||
      (() => {
        try {
          return `${new URL(normalizedUrl).hostname} Walkthrough`;
        } catch {
          return "Web UI Walkthrough";
        }
      })();
    const goalText = webDemoGoal.trim() || `Walk through key workflows on ${normalizedUrl}.`;
    const acctText = webDemoAccount.trim();

    setWebDemoBusy(true);
    setErr("");
    try {
      const created = await api.createProject({
        name: derivedTitle,
        scenario: "website",
        web_capture_mode: webDemoMode || "live_video",
        base_url: normalizedUrl,
        goal: goalText,
        brief: goalText,
        ...(acctText ? { target_account: acctText } : {}),
      });
      const browserDesc = isMcpAppHost()
        ? "Claude Desktop's built-in browser"
        : "Antigravity's built-in `browser` subagent";
      const modeDesc =
        webDemoMode === "screenshots"
          ? "Annotated Screenshots mode (`web_capture_mode='screenshots'`: crisp key-state screenshots with spotlight highlights on every narrated option or output)"
          : "Live Data Entry mode (`web_capture_mode='live_video'`: live typing, option selection, cursor motion/ripples, or clips, with spotlight highlights on every narrated option or output)";
      const prompt =
        `Run a Web UI demonstration for project "${created.name}" (${created.id}) at ${normalizedUrl} using ${modeDesc}. ` +
        `Goal: ${goalText}${acctText ? ` Expected account/org: "${acctText}".` : ""}\n\n` +
        `Prior to starting the demo, launch ${browserDesc} to ${normalizedUrl}: ` +
        `if not logged in, leave the Browser pane on the login screen so I can log in, then do a quick check once I'm logged in; ` +
        `if already logged in, ask me to confirm whether the currently logged-in account is correct (record_web_auth -> confirm_web_auth), ` +
        `do a quick check, and then move on to researching, authoring, capturing step frames with mandatory highlight callouts, rendering, ` +
        `and completing mandatory post-render visual QA (inspect_render_qa -> record_render_qa) before returning the final video.`;
      await sendToHostAgent(prompt).catch(() => false);
      setWebDemoOpen(false);
      setWebDemoName("");
      setWebDemoUrl("");
      setWebDemoMode("live_video");
      setWebDemoGoal("");
      setWebDemoAccount("");
      nav(`/projects/${created.id}?tab=rehearse`);
    } catch (e2) {
      setErr((e2 as Error).message);
    } finally {
      setWebDemoBusy(false);
    }
  };

  const counts = useMemo(() => {
    const all = list?.length ?? 0;
    const archived = list?.filter((p) => Boolean(p.archived)).length ?? 0;
    return { active: all - archived, archived, all };
  }, [list]);

  const filtered = useMemo(() => {
    if (!list) return null;
    const q = query.trim().toLowerCase();
    return list.filter((p) => {
      const isArchived = Boolean(p.archived);
      if (statusFilter === "active" && isArchived) return false;
      if (statusFilter === "archived" && !isArchived) return false;
      const renders = p.renders_detail ?? [];
      if (resFilter !== "all") {
        const hasRes = renders.some((r) => (r.resolution || "1080p") === resFilter);
        if (!hasRes) return false;
      }
      if (!q) return true;
      const hay = `${p.name} ${p.goal} ${p.base_url} ${renders.map((r) => r.file).join(" ")}`.toLowerCase();
      return hay.includes(q);
    });
  }, [list, statusFilter, query, resFilter]);

  const visibleIds = useMemo(() => (filtered ?? []).map((p) => p.id), [filtered]);
  const selectedProjects = useMemo(
    () => (list ?? []).filter((p) => selectedIds.has(p.id)),
    [list, selectedIds],
  );
  const selectedActiveIds = useMemo(
    () => selectedProjects.filter((p) => !p.archived).map((p) => p.id),
    [selectedProjects],
  );
  const selectedArchivedIds = useMemo(
    () => selectedProjects.filter((p) => Boolean(p.archived)).map((p) => p.id),
    [selectedProjects],
  );
  const visibleSelectedCount = useMemo(
    () => visibleIds.filter((id) => selectedIds.has(id)).length,
    [visibleIds, selectedIds],
  );
  const allVisibleSelected = visibleIds.length > 0 && visibleSelectedCount === visibleIds.length;
  const someVisibleSelected = visibleSelectedCount > 0 && !allVisibleSelected;

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someVisibleSelected;
    }
  }, [someVisibleSelected]);

  const handleStatusChange = (nextStatus: ProjectFilterStatus) => {
    setStatusFilter(nextStatus);
    setSelectedIds(new Set());
    lastClickedIdRef.current = null;
  };

  const toggleSelectOne = (id: string, shiftKey = false) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      const shouldSelect = !next.has(id);
      if (shiftKey && lastClickedIdRef.current && visibleIds.includes(lastClickedIdRef.current)) {
        const a = visibleIds.indexOf(lastClickedIdRef.current);
        const b = visibleIds.indexOf(id);
        if (a !== -1 && b !== -1) {
          const [start, end] = a < b ? [a, b] : [b, a];
          for (let i = start; i <= end; i += 1) {
            if (shouldSelect) next.add(visibleIds[i]);
            else next.delete(visibleIds[i]);
          }
          lastClickedIdRef.current = id;
          return next;
        }
      }
      if (shouldSelect) next.add(id);
      else next.delete(id);
      lastClickedIdRef.current = id;
      return next;
    });
  };

  const toggleSelectAllVisible = () => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allVisibleSelected) {
        visibleIds.forEach((id) => next.delete(id));
      } else {
        visibleIds.forEach((id) => next.add(id));
      }
      return next;
    });
  };

  const runBulkAction = async (ids: string[], action: "archive" | "unarchive" | "delete") => {
    if (ids.length === 0) return;
    setBulkBusy(true);
    setErr("");
    try {
      const res = await api.bulkProjects(ids, action);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        ids.forEach((id) => next.delete(id));
        return next;
      });
      load();
      const noun = res.count === 1 ? "project" : "projects";
      if (action === "archive") showToast(`Archived ${res.count} ${noun}.`);
      else if (action === "unarchive") showToast(`Restored ${res.count} ${noun} to Active.`);
      else showToast(`Deleted ${res.count} ${noun}.`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBulkBusy(false);
    }
  };

  const handleToggleSingleArchive = async (p: ProjectSummary) => {
    setErr("");
    try {
      const targetArchived = !p.archived;
      await api.patchProject(p.id, { archived: targetArchived });
      setSelectedIds((prev) => {
        if (!prev.has(p.id)) return prev;
        const next = new Set(prev);
        next.delete(p.id);
        return next;
      });
      load();
      showToast(targetArchived ? `Archived "${p.name}".` : `Restored "${p.name}" to Active.`);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const handleSaveAs = async (projectId: string, renderIdx: number) => {
    setErr("");
    try {
      const out = await api.downloadLocal(projectId, renderIdx, { choose_location: true });
      if (!out.canceled && out.saved_to) {
        showToast(`Saved MP4 to ${out.saved_to}`);
      }
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const handleDriveClick = async (project: ProjectSummary, render: RenderDetail) => {
    setErr("");
    if (gdrive?.connected) {
      setDriveTarget({ project, render });
      return;
    }
    const status = gdrive?.status ?? "not_installed";
    const prompt =
      status === "not_installed"
        ? `Please install and connect the official Google Drive (gdrive) plugin in Antigravity so I can push rendered videos from Voice Demo Studio, then sync Drive folders via sync_gdrive_state.`
        : status === "disabled"
          ? `The Google Drive (gdrive) plugin is disabled in Antigravity. Please share its link so I can enable it, then sync folders via sync_gdrive_state.`
          : `Please verify my Google Drive (gdrive) sign-in in Antigravity and sync Drive folders via \`gdrive readonly search --type folder --max 400 --json\` + \`sync_gdrive_state\`.`;
      const sent = await sendToHostAgent(prompt);
      if (!sent) {
        setErr("Open Voice Demo Studio inside Google Antigravity to upload directly to Google Drive.");
        return;
      }
      showToast("Check Antigravity chat to connect Google Drive and load folders.");
    };

    const handleRefreshFolders = async () => {
      setRefreshingFolders(true);
      const sent = await sendToHostAgent(
        `Refresh my Google Drive folder list for Voice Demo Studio: run \`gdrive readonly search --type folder --max 400 --json\` ` +
          `and persist via \`sync_gdrive_state\`.`,
      );
      if (!sent) {
        setRefreshingFolders(false);
        setErr("Open Voice Demo Studio inside Google Antigravity to refresh Google Drive folders.");
      }
    };

    const handleConfirmDriveUpload = async (dest: DriveDestination) => {
      if (!driveTarget) return;
      setDriveBusy(true);
      setErr("");
      try {
        saveDriveFolderId(dest.folderId);
        const { project, render } = driveTarget;
        const targetDesc =
          dest.folderId === "root" && !dest.newSubfolder
            ? `into My Drive root (folder_id="root")`
            : dest.newSubfolder
              ? `by creating subfolder "${dest.newSubfolder}" inside folder_id="${dest.folderId}" ("${dest.folderPath}")`
              : `into Google Drive folder "${dest.folderPath}" (folder_id="${dest.folderId}")`;
        const prompt =
          `Upload rendered MP4 #${render.index} ("${render.file}") for Voice Demo Lab project "${project.name}" (${project.id}) ` +
          `${targetDesc} using the official Google Drive (gdrive) plugin, then record the URL and folder via ` +
          `record_render_drive_upload (project_id="${project.id}", render_index=${render.index}).`;
        const sent = await sendToHostAgent(prompt);
      if (!sent) {
        throw new Error("Open Voice Demo Studio inside Google Antigravity to push to Google Drive.");
      }
      setDriveTarget(null);
      showToast("Started Google Drive upload in Antigravity.");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setDriveBusy(false);
    }
  };

  const voiceLabel = (profileId?: string) =>
    settings?.profiles.find((v) => v.id === profileId)?.name || settings?.active?.name || "Default voice";

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Projects &amp; Generated Videos</h1>
          <p className="mt-0.5 text-xs text-zinc-500">
            Browse completed 1080p and 4K videos, launch live Web UI or slide demos, inspect scripts, or push to Google Drive.
          </p>
        </div>

        <Button
          type="button"
          size="sm"
          variant="primary"
          icon={<Globe className="size-3.5" aria-hidden="true" />}
          onClick={() => setWebDemoOpen(true)}
        >
          New Web UI Demo
        </Button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div
          className="inline-flex rounded-lg border border-zinc-200 bg-white p-0.5 dark:border-zinc-800 dark:bg-zinc-900"
          role="group"
          aria-label="Filter by project status"
        >
          {STATUS_OPTIONS.map((opt) => {
            const active = statusFilter === opt.value;
            const count = counts[opt.value];
            return (
              <button
                key={opt.value}
                type="button"
                aria-pressed={active}
                onClick={() => handleStatusChange(opt.value)}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  active
                    ? "bg-brand-600 text-white shadow-sm"
                    : "text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
                }`}
              >
                <span>{opt.label}</span>
                {list !== null && (
                  <span
                    className={`rounded-full px-1.5 py-0.2 text-[10px] tabular-nums ${
                      active
                        ? "bg-white/20 text-white"
                        : "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300"
                    }`}
                  >
                    {count}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-zinc-400" aria-hidden="true" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search videos or topics…"
              aria-label="Filter generated video projects"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              className="input w-44 !py-1.5 !pl-8 text-xs sm:w-52"
            />
          </div>

          <div
            className="inline-flex rounded-lg border border-zinc-200 bg-white p-0.5 dark:border-zinc-800 dark:bg-zinc-900"
            role="group"
            aria-label="Filter by resolution"
          >
            {(["all", "4k", "1080p"] as const).map((r) => (
              <button
                key={r}
                type="button"
                aria-pressed={resFilter === r}
                onClick={() => setResFilter(r)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  resFilter === r
                    ? "bg-brand-600 text-white shadow-sm"
                    : "text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
                }`}
              >
                {r === "all" ? "All res" : r === "4k" ? "4K" : "1080p"}
              </button>
            ))}
          </div>
        </div>
      </div>

      {settings?.setup_needed && (
        <Alert tone="amber">
          <div className="flex items-center gap-2">
            <AlertTriangle className="size-4 shrink-0" />
            <span>
              Connect Google AI Studio or Google Cloud Agent Platform in{" "}
              <Link className="font-semibold underline" to="/auth">
                Auth
              </Link>{" "}
              and configure a voice in{" "}
              <Link className="font-semibold underline" to="/voice-lab">
                Voice Lab
              </Link>{" "}
              before drafting or rendering.
            </span>
          </div>
        </Alert>
      )}
      <div role="status" aria-live="polite">{toast && <Alert tone="blue">{toast}</Alert>}</div>
      <div role="alert">{err && <Alert>{err}</Alert>}</div>

      {((filtered && filtered.length > 0) || selectedIds.size > 0) && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-200 bg-white px-3.5 py-2 shadow-xs dark:border-zinc-800 dark:bg-zinc-900">
          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex min-h-8 cursor-pointer items-center gap-2.5 text-xs font-medium text-zinc-700 select-none dark:text-zinc-200">
              <input
                ref={selectAllRef}
                type="checkbox"
                className="checkbox-custom"
                checked={allVisibleSelected}
                disabled={visibleIds.length === 0 || bulkBusy}
                onChange={toggleSelectAllVisible}
              />
              <span>
                {selectedIds.size > 0
                  ? `${selectedIds.size} project${selectedIds.size === 1 ? "" : "s"} selected`
                  : `Select all (${visibleIds.length})`}
              </span>
            </label>
            {selectedIds.size > 0 && (
              <button
                type="button"
                disabled={bulkBusy}
                onClick={() => setSelectedIds(new Set())}
                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
              >
                <X className="size-3" aria-hidden="true" /> Clear
              </button>
            )}
          </div>

          {selectedIds.size > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              {selectedActiveIds.length > 0 && (
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  busy={bulkBusy}
                  icon={<Archive className="size-3.5" aria-hidden="true" />}
                  onClick={() => void runBulkAction(selectedActiveIds, "archive")}
                >
                  Archive ({selectedActiveIds.length})
                </Button>
              )}
              {selectedArchivedIds.length > 0 && (
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  busy={bulkBusy}
                  icon={<ArchiveRestore className="size-3.5" aria-hidden="true" />}
                  onClick={() => void runBulkAction(selectedArchivedIds, "unarchive")}
                >
                  Unarchive ({selectedArchivedIds.length})
                </Button>
              )}
              <Button
                type="button"
                size="sm"
                variant="danger"
                busy={bulkBusy}
                icon={<Trash2 className="size-3.5" aria-hidden="true" />}
                className="bg-red-600 text-white hover:bg-red-700 dark:hover:bg-red-700"
                onClick={() => setBulkDeleteOpen(true)}
              >
                Delete ({selectedIds.size})
              </Button>
            </div>
          )}
        </div>
      )}

      {list && list.length === 0 && (
        <Empty icon={<Presentation className="size-6" />} title="No generated demos yet">
          <p>Ask {hostAgentName()} in chat or start a narrated demo from a live Web UI or slide deck.</p>
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            <Button
              type="button"
              variant="primary"
              size="sm"
              icon={<Globe className="size-3.5" aria-hidden="true" />}
              onClick={() => setWebDemoOpen(true)}
            >
              New Web UI Demo
            </Button>
            {inAntigravitySidecar() && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                icon={<Sparkles className="size-3.5" aria-hidden="true" />}
                onClick={() => askAgy("Create a narrated demo video from the slides in this session using Voice Demo Lab.")}
              >
                Start Slide Demo in {hostAgentName()}
              </Button>
            )}
          </div>
        </Empty>
      )}

      {filtered && filtered.length === 0 && list && list.length > 0 && (
        <div className="card space-y-2 p-6 text-center text-xs text-zinc-500">
          <p>
            {query.trim() || resFilter !== "all"
              ? "No projects match the current filter."
              : statusFilter === "archived"
                ? "No archived projects."
                : "No active projects right now."}
          </p>
          {!query.trim() && resFilter === "all" && statusFilter === "active" && counts.archived > 0 && (
            <div>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                icon={<Archive className="size-3.5" aria-hidden="true" />}
                onClick={() => handleStatusChange("archived")}
              >
                View Archived ({counts.archived})
              </Button>
            </div>
          )}
        </div>
      )}

      <div className="grid gap-3 md:grid-cols-2">
        {filtered?.map((p) => {
          const scen = SCENARIO_BADGE[p.scenario || "slides"] ?? SCENARIO_BADGE.slides;
          const isSelected = selectedIds.has(p.id);
          const allRenders = p.renders_detail ?? [];
          const shownRenders =
            resFilter === "all"
              ? allRenders
              : allRenders.filter((r) => (r.resolution || "1080p") === resFilter);

          return (
            <article
              key={p.id}
              className={`card flex flex-col gap-3 p-4 transition ${
                isSelected
                  ? "border-brand-500 ring-2 ring-brand-500/20 dark:border-brand-500"
                  : p.archived
                    ? "opacity-90"
                    : ""
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex min-w-0 items-start gap-2.5">
                  <label
                    className="-m-1.5 inline-flex min-h-7 min-w-7 cursor-pointer items-center justify-center p-1.5"
                    onPointerDown={(e) => {
                      shiftKeyRef.current = e.shiftKey;
                    }}
                  >
                    <input
                      type="checkbox"
                      className="checkbox-custom"
                      checked={isSelected}
                      aria-label={`Select ${p.name}`}
                      onChange={() => {
                        const withShift = shiftKeyRef.current;
                        shiftKeyRef.current = false;
                        toggleSelectOne(p.id, withShift);
                      }}
                    />
                  </label>
                  <div className="min-w-0">
                    <Link
                      to={`/projects/${p.id}`}
                      className="block truncate text-sm font-semibold leading-snug hover:text-brand-600 dark:hover:text-brand-400"
                    >
                      {p.name}
                    </Link>
                    <p className="mt-0.5 truncate text-xs text-zinc-500">
                      {p.segments} segment{p.segments === 1 ? "" : "s"} · Voice: {voiceLabel(p.profile_id)}
                    </p>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  {p.archived && (
                    <Badge tone="zinc">
                      <Archive className="size-3 shrink-0" aria-hidden="true" /> Archived
                    </Badge>
                  )}
                  <Badge tone={scen.tone}>{scen.label}</Badge>
                  {p.web_capture_mode === "live_video" && <Badge tone="violet">Live Entry</Badge>}
                  {p.web_capture_mode === "screenshots" && <Badge tone="zinc">Screenshots</Badge>}
                  <button
                    type="button"
                    onClick={() => void handleToggleSingleArchive(p)}
                    className="rounded-md p-1 text-zinc-400 transition hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
                    title={p.archived ? "Restore to Active" : "Archive project"}
                    aria-label={p.archived ? `Unarchive ${p.name}` : `Archive ${p.name}`}
                  >
                    {p.archived ? (
                      <ArchiveRestore className="size-4" aria-hidden="true" />
                    ) : (
                      <Archive className="size-4" aria-hidden="true" />
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget({ id: p.id, name: p.name })}
                    className="rounded-md p-1 text-zinc-400 transition hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/40"
                    title="Delete project"
                    aria-label={`Delete ${p.name}`}
                  >
                    <Trash2 className="size-4" aria-hidden="true" />
                  </button>
                </div>
              </div>

              {shownRenders.length > 0 ? (
                <div className="space-y-2">
                  {shownRenders.map((r) => {
                    const key = `${p.id}:${r.index}`;
                    const isPlaying = playingKey === key;
                    const fname = r.file.split("/").pop() || `${p.id}.mp4`;
                    const is4k = (r.resolution || "1080p") === "4k";
                    const dims = `${r.width || (is4k ? 3840 : 1920)}×${r.height || (is4k ? 2160 : 1080)}`;
                    const sizeText = formatMiB(r.size_bytes);

                    return (
                      <div
                        key={key}
                        className="space-y-2 rounded-xl border border-zinc-200 bg-zinc-50/70 p-2.5 dark:border-zinc-800 dark:bg-zinc-950"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="min-w-0 space-y-0.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <span
                                className={`text-xs font-semibold ${
                                  is4k ? "text-brand-600 dark:text-brand-400" : "text-zinc-800 dark:text-zinc-200"
                                }`}
                              >
                                {is4k ? "4K" : "1080p"} · {dims}
                              </span>
                              <span className="text-xs text-zinc-500">
                                {formatDuration(r.seconds)}
                                {sizeText ? ` · ${sizeText}` : ""}
                              </span>
                              {r.qa_status === "passed" && (
                                <Badge tone="green">QA Passed</Badge>
                              )}
                              {r.qa_status === "failed" && (
                                <Badge tone="red">QA Failed</Badge>
                              )}
                              {r.drive_url && (
                                <span className="text-xs font-medium text-emerald-600 dark:text-emerald-400">
                                  Synced to Drive
                                </span>
                              )}
                            </div>
                            <div className="truncate font-mono text-xs text-zinc-500" title={r.file}>
                              {fname}
                            </div>
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => setPlayingKey(isPlaying ? "" : key)}
                              className="inline-flex items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
                            >
                              <Play className="size-3" /> {isPlaying ? "Hide" : "Play"}
                            </button>
                            <button
                              type="button"
                              onClick={() => handleSaveAs(p.id, r.index)}
                              className="inline-flex items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
                            >
                              <Download className="size-3" /> Save As
                            </button>
                            {r.drive_url ? (
                              <a
                                href={r.drive_url}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 rounded-lg border border-emerald-300 bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-800 hover:bg-emerald-100 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200"
                              >
                                <ExternalLink className="size-3" /> Drive
                              </a>
                            ) : (
                              (isAntigravitySidecarOnly() || gdrive?.connected) && (
                                <button
                                  type="button"
                                  onClick={() => handleDriveClick(p, r)}
                                  className="inline-flex items-center gap-1 rounded-lg bg-brand-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-brand-700"
                                >
                                  <CloudUpload className="size-3" /> Drive
                                </button>
                              )
                            )}
                            <button
                              type="button"
                              onClick={() => api.reveal(p.id, r.index)}
                              className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-zinc-500 hover:bg-zinc-200/70 dark:hover:bg-zinc-800"
                              title="Show in Finder"
                              aria-label="Show in Finder"
                            >
                              <FolderOpen className="size-3.5" />
                            </button>
                          </div>
                        </div>

                        {isPlaying && (
                          <video
                            src={videoUrl(p.id, r.index)}
                            crossOrigin="anonymous"
                            controls
                            autoPlay
                            className="aspect-video w-full rounded-lg bg-black"
                          >
                            {r.subtitles_vtt && (
                              <track
                                kind="captions"
                                src={subtitlesUrl(p.id, r.index, "vtt")}
                                srcLang="en"
                                label="English"
                                default
                              />
                            )}
                          </video>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="rounded-xl border border-dashed border-zinc-200 p-3 text-xs text-zinc-500 dark:border-zinc-800">
                  No MP4 rendered yet.{" "}
                  <Link to={`/projects/${p.id}?tab=render`} className="font-medium text-brand-600 underline dark:text-brand-400">
                    Open Render tab
                  </Link>
                </div>
              )}

              <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-zinc-500">
                <div className="flex flex-wrap items-center gap-2">
                  {p.script_approved ? <Badge tone="green">Approved</Badge> : p.segments ? <Badge tone="amber">In review</Badge> : <Badge>Draft</Badge>}
                  {renderWebAuthBadge(p)}
                  <span className="inline-flex items-center gap-1"><Layers className="size-3.5" aria-hidden="true" />{p.segments}</span>
                  {p.research_count > 0 && (
                    <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                      <BookOpenCheck className="size-3.5" aria-hidden="true" />{p.research_count}
                    </span>
                  )}
                  <span className="inline-flex items-center gap-1"><Film className="size-3.5" aria-hidden="true" />{p.renders}</span>
                </div>
                <Link
                  to={`/projects/${p.id}`}
                  className="font-medium text-brand-600 hover:underline dark:text-brand-400"
                >
                  Open Workspace →
                </Link>
              </div>
            </article>
          );
        })}
      </div>

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete project"
        body={`Delete "${deleteTarget?.name || ""}"? Its script, slides, and audio cache are removed; rendered MP4 videos remain on disk.`}
        confirmLabel="Delete Project"
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (!deleteTarget) return;
          const id = deleteTarget.id;
          api
            .deleteProject(id)
            .then(() => {
              setDeleteTarget(null);
              setSelectedIds((prev) => {
                if (!prev.has(id)) return prev;
                const next = new Set(prev);
                next.delete(id);
                return next;
              });
              load();
            })
            .catch((e) => setErr((e as Error).message));
        }}
      />

      <ConfirmDialog
        open={bulkDeleteOpen}
        title={`Delete ${selectedIds.size} project${selectedIds.size === 1 ? "" : "s"}`}
        body={`Delete ${selectedIds.size} selected project${selectedIds.size === 1 ? "" : "s"}? Their scripts, slides, and audio caches will be permanently removed; rendered MP4 videos remain on disk.`}
        confirmLabel={`Delete ${selectedIds.size} Project${selectedIds.size === 1 ? "" : "s"}`}
        busy={bulkBusy}
        onCancel={() => setBulkDeleteOpen(false)}
        onConfirm={() => {
          const ids = Array.from(selectedIds);
          setBulkDeleteOpen(false);
          void runBulkAction(ids, "delete");
        }}
      />

      {driveTarget && (
        <DriveFolderModal
          open={Boolean(driveTarget && gdrive?.connected)}
          accountEmail={gdrive?.account_email || ""}
          folders={gdrive?.folders || []}
          filename={driveTarget.render.file.split("/").pop() || `${driveTarget.project.id}.mp4`}
          busy={driveBusy}
          refreshing={refreshingFolders}
          initialFolderId={loadSavedDriveFolderId()}
          onClose={() => setDriveTarget(null)}
          onRefreshFolders={handleRefreshFolders}
          onConfirm={handleConfirmDriveUpload}
        />
      )}

      <dialog
        ref={webDemoDlgRef}
        aria-labelledby={webDemoTitleId}
        {...({ closedby: "any" } as Record<string, string>)}
        onCancel={(e) => {
          e.preventDefault();
          if (!webDemoBusy) setWebDemoOpen(false);
        }}
        onClick={(e) => {
          if (!webDemoBusy && e.target === webDemoDlgRef.current) setWebDemoOpen(false);
        }}
        className="w-[calc(100%-2rem)] max-w-lg rounded-2xl border border-zinc-200 bg-white p-0 text-zinc-900 shadow-xl dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-100"
      >
        <form onSubmit={handleCreateWebDemo} className="space-y-4 p-5">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h2 id={webDemoTitleId} className="text-base font-semibold tracking-tight">
                Start Web UI Demonstration
              </h2>
              <p className="mt-0.5 text-xs text-zinc-500">
                Launches the built-in browser first so you can log in or confirm the active account before the demo begins.
              </p>
            </div>
            <button
              type="button"
              disabled={webDemoBusy}
              aria-label="Close Web UI demo dialog"
              onClick={() => setWebDemoOpen(false)}
              className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 dark:hover:bg-zinc-800"
            >
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>

          <Field label="Target Web UI URL *">
            <input
              type="text"
              inputMode="url"
              required
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              className="input font-mono text-xs"
              placeholder="https://console.cloud.google.com or http://localhost:3000"
              value={webDemoUrl}
              onChange={(e) => setWebDemoUrl(e.target.value)}
            />
          </Field>

          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Demo title (optional)">
              <input
                type="text"
                className="input text-xs"
                placeholder="e.g. Cloud Run Deployment Demo"
                value={webDemoName}
                onChange={(e) => setWebDemoName(e.target.value)}
              />
            </Field>
            <Field label="Expected account / org (optional)" hint="Flags mismatches during pre-demo check.">
              <input
                type="text"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                className="input text-xs"
                placeholder="e.g. alice@company.com"
                value={webDemoAccount}
                onChange={(e) => setWebDemoAccount(e.target.value)}
              />
            </Field>
          </div>

          <fieldset className="space-y-1.5">
            <legend className="label">Live demo capture mode *</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              <label
                className={`flex cursor-pointer items-start gap-2 rounded-xl border p-2.5 text-xs transition ${
                  webDemoMode === "live_video"
                    ? "border-brand-500 bg-brand-50/70 dark:border-brand-500 dark:bg-brand-950/30"
                    : "border-zinc-200 hover:bg-zinc-50 dark:border-zinc-700 dark:hover:bg-zinc-800/50"
                }`}
              >
                <input
                  type="radio"
                  name="web-demo-mode"
                  value="live_video"
                  checked={webDemoMode === "live_video"}
                  onChange={() => setWebDemoMode("live_video")}
                  className="mt-0.5"
                />
                <span>
                  <span className="block font-semibold text-zinc-900 dark:text-zinc-100">Live Data Entry</span>
                  <span className="mt-0.5 block text-[11px] text-zinc-500">
                    Shows live typing, option selection, cursor motion &amp; click ripples, with spotlight highlights.
                  </span>
                </span>
              </label>
              <label
                className={`flex cursor-pointer items-start gap-2 rounded-xl border p-2.5 text-xs transition ${
                  webDemoMode === "screenshots"
                    ? "border-brand-500 bg-brand-50/70 dark:border-brand-500 dark:bg-brand-950/30"
                    : "border-zinc-200 hover:bg-zinc-50 dark:border-zinc-700 dark:hover:bg-zinc-800/50"
                }`}
              >
                <input
                  type="radio"
                  name="web-demo-mode"
                  value="screenshots"
                  checked={webDemoMode === "screenshots"}
                  onChange={() => setWebDemoMode("screenshots")}
                  className="mt-0.5"
                />
                <span>
                  <span className="block font-semibold text-zinc-900 dark:text-zinc-100">Annotated Screenshots</span>
                  <span className="mt-0.5 block text-[11px] text-zinc-500">
                    Crisp key-state screenshots with spotlight highlights and smooth transitions.
                  </span>
                </span>
              </label>
            </div>
          </fieldset>

          <Field label="What should the Web UI demo walk through?">
            <textarea
              className="input min-h-20 text-xs"
              placeholder="Describe the workflow, screens, or features to demonstrate…"
              value={webDemoGoal}
              onChange={(e) => setWebDemoGoal(e.target.value)}
            />
          </Field>

          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" size="sm" variant="secondary" disabled={webDemoBusy} onClick={() => setWebDemoOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              size="sm"
              variant="primary"
              busy={webDemoBusy}
              icon={<Plus className="size-3.5" aria-hidden="true" />}
            >
              Launch Browser &amp; Start Demo
            </Button>
          </div>
        </form>
      </dialog>
    </div>
  );
}
