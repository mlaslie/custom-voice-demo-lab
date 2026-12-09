import {
  AlertTriangle,
  Captions,
  Check,
  CheckCircle2,
  ChevronDown,
  Circle,
  Clapperboard,
  CloudUpload,
  Copy,
  Download,
  ExternalLink,
  FolderOpen,
  Image as ImageIcon,
  Languages,
  ListVideo,
  LogIn,
  Maximize2,
  Palette,
  PlugZap,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  api,
  chaptersDownloadUrl,
  effectiveWebAuthStatus,
  isAntigravitySidecarOnly,
  isWebAuthReady,
  qaSheetUrl,
  sendToAntigravity,
  subtitlesUrl,
  thumbnailUrl,
  videoUrl,
  webAuthAccountLabel,
  type BrandTheme,
  type GDriveStatus,
  type LanguageSpec,
  type Readiness,
  type Render,
  type Settings,
} from "../../api";
import DriveFolderModal, { type DriveDestination } from "../../components/DriveFolderModal";
import { JobStatus, useJob } from "../../components/hooks";
import { Alert, Badge, Button } from "../../components/ui";
import type { TabProps } from "../Project";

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

export default function RenderTab({ project: p, setProject, refresh, goto }: TabProps) {
  const [s, setS] = useState<Settings | null>(null);
  const [langs, setLangs] = useState<LanguageSpec[]>([]);
  const [brands, setBrands] = useState<BrandTheme[]>([]);
  const [defaultBrandId, setDefaultBrandId] = useState<string>("");
  const [targetLang, setTargetLang] = useState<string>(p.language || "en");
  const [translating, setTranslating] = useState(false);
  const [readiness, setReadiness] = useState<Readiness | null>(null);
  const [gdrive, setGdrive] = useState<GDriveStatus | null>(null);
  const [err, setErr] = useState("");
  const activeRes: "1080p" | "4k" = p.resolution || s?.default_resolution || "1080p";
  const baseLang = p.language || "en";
  const hasSavedLoc = targetLang === baseLang || Boolean(p.localizations?.[targetLang]);
  const selectedLangSpec = langs.find((l) => l.code === targetLang);
  const changeResolution = (resolution: "1080p" | "4k") => {
    setErr("");
    api.patchProject(p.id, { resolution }).then(setProject).catch((e) => setErr(e.message));
  };
  const changeBrand = (brand_id: string) => {
    setErr("");
    api.patchProject(p.id, { brand_id }).then(setProject).catch((e) => setErr(e.message));
  };
  const handleTranslate = async () => {
    if (targetLang === baseLang) return;
    setErr("");
    setTranslating(true);
    try {
      setProject(await api.translateProject(p.id, targetLang));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setTranslating(false);
    }
  };
  const job = useJob(() => {
    refresh();
    api.readiness(p.id).then(setReadiness).catch(() => {});
  });

  const refreshGdrive = useCallback(() => {
    api.gdriveStatus().then(setGdrive).catch(() => {});
  }, []);

  useEffect(() => {
    api.settings().then(setS).catch(() => {});
    api.languages().then(setLangs).catch(() => {});
    api.brands().then((b) => {
      setBrands(b.brands || []);
      setDefaultBrandId(b.default_brand_id || "");
    }).catch(() => {});
  }, []);
  useEffect(() => {
    api.readiness(p.id).then(setReadiness).catch(() => {});
  }, [p]);
  useEffect(() => {
    refreshGdrive();
    const timer = window.setInterval(refreshGdrive, 3500);
    return () => window.clearInterval(timer);
  }, [refreshGdrive]);
  useEffect(() => {
    api.jobs(p.id).then((js) => {
      const r = js.find((j) => j.kind === "render" && j.state === "running");
      if (r) job.start(Promise.resolve(r));
    });
  }, [p.id]);

  const steps = p.segments.filter((x) => x.type === "step");
  const needsWeb = p.scenario === "website" || p.scenario === "hybrid" || Boolean(p.base_url) || steps.length > 0;
  const authStatus = effectiveWebAuthStatus(p);
  const authOk = isWebAuthReady(authStatus);
  const authAccount = webAuthAccountLabel(p.web_auth);
  const authCheckLabel =
    authStatus === "confirm_account"
      ? `AGY Browser account confirmation needed${authAccount ? ` (${authAccount})` : ""}`
      : authStatus === "switching_account"
        ? "AGY Browser account switch in progress (complete sign-in)"
        : authStatus === "login_required"
          ? "AGY Browser sign-in required (sign in inside Browser pane)"
          : authStatus === "authenticated"
            ? `AGY Browser login verified (${authAccount || "authenticated"})`
            : authStatus === "not_needed"
              ? "AGY Browser login verified (not_needed · public site)"
              : "AGY Browser login check needed (unchecked)";
  const authFixLabel =
    authStatus === "confirm_account"
      ? "Confirm account in Browser tab"
      : authStatus === "switching_account" || authStatus === "login_required"
        ? "Complete sign-in in Browser tab"
        : "Browser tab";

  const checks = [
    {
      ok: !!s && !s.setup_needed,
      label: `Narrator voice: ${s?.profiles.find((v) => v.id === p.profile_id)?.name ?? s?.active?.name ?? "none"}`,
      fix: <Link className="underline" to="/voice-lab">Voice Lab</Link>,
    },
    {
      ok: (p.research?.length ?? 0) > 0 || Boolean(p.research_summary?.trim()),
      label: `Grounded technical research (${p.research?.length ?? 0} sources)`,
      soft: true,
    },
    {
      ok: p.segments.length > 0,
      label: "Script drafted",
      fix: <button type="button" className="underline" onClick={() => goto("script")}>Script</button>,
    },
    {
      ok: p.script_approved,
      label: "Script approved",
      fix: <button type="button" className="underline" onClick={() => goto("script")}>Approve on Script tab</button>,
    },
    ...(needsWeb
      ? [
          {
            ok: Boolean(p.web_capture_mode),
            label:
              p.web_capture_mode === "live_video"
                ? "Live demo mode: Live Data Entry (typing / selection + highlights)"
                : p.web_capture_mode === "screenshots"
                  ? "Live demo mode: Annotated Screenshots (key-state + highlights)"
                  : "Live demo mode not chosen yet (choose Live Data Entry or Annotated Screenshots)",
            soft: true,
          },
          {
            ok: authOk,
            label: authCheckLabel,
            fix: (
              <button type="button" className="underline" onClick={() => goto("rehearse")}>
                {authFixLabel}
              </button>
            ),
            soft: false,
          },
        ]
      : []),
    ...(steps.length
      ? [
          {
            ok: steps.every((x) => (x.frames?.length ?? 0) > 0),
            label: `Every web step has captured AGY Browser frames (${steps.filter((x) => (x.frames?.length ?? 0) > 0).length}/${steps.length})`,
            fix: <button type="button" className="underline" onClick={() => goto("rehearse")}>AGY Browser tab</button>,
          },
          {
            ok: (readiness?.missing_highlights?.length ?? 0) === 0,
            label:
              (readiness?.missing_highlights?.length ?? 0) === 0
                ? "Narrated live steps have highlight callouts"
                : `${readiness?.missing_highlights?.length} live step phase(s) missing highlight callouts`,
            fix: <button type="button" className="underline" onClick={() => goto("rehearse")}>Add highlights in Browser tab</button>,
            soft: true,
          },
        ]
      : []),
  ];
  const blocking = checks.filter((c) => !c.ok && !("soft" in c && c.soft));

  return (
    <div className="space-y-5">
      <div className="card p-5">
        <ul className="mb-4 space-y-2">
          {checks.map((c) => (
            <li key={c.label} className="flex flex-wrap items-center gap-2 text-xs sm:text-sm">
              {c.ok ? (
                <CheckCircle2 className="size-4 shrink-0 text-emerald-600" aria-hidden="true" />
              ) : "soft" in c && c.soft ? (
                <AlertTriangle className="size-4 shrink-0 text-amber-500" aria-hidden="true" />
              ) : (
                <Circle className="size-4 shrink-0 text-zinc-300" aria-hidden="true" />
              )}
              <span className={c.ok ? "" : "text-zinc-500"}>{c.label}</span>
              {!c.ok && "fix" in c && c.fix && (
                <span className="text-xs text-brand-700 dark:text-brand-100">· {c.fix}</span>
              )}
            </li>
          ))}
        </ul>

        {readiness?.warnings && readiness.warnings.length > 0 && (
          <div className="mb-4">
            <Alert tone="amber">{readiness.warnings[0]}</Alert>
          </div>
        )}

        <div className="mb-4 grid gap-4 sm:grid-cols-2">
          <fieldset className="space-y-2">
            <legend className="label">Video resolution</legend>
            <div className="flex flex-wrap gap-2">
              <label
                htmlFor="res-1080p"
                className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-300 px-3 py-2 text-xs sm:text-sm dark:border-zinc-700"
              >
                <input
                  type="radio"
                  id="res-1080p"
                  name="render-resolution"
                  value="1080p"
                  checked={activeRes === "1080p"}
                  onChange={() => changeResolution("1080p")}
                />
                <span>1080p · Full HD</span>
              </label>
              <label
                htmlFor="res-4k"
                className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-300 px-3 py-2 text-xs sm:text-sm dark:border-zinc-700"
              >
                <input
                  type="radio"
                  id="res-4k"
                  name="render-resolution"
                  value="4k"
                  checked={activeRes === "4k"}
                  onChange={() => changeResolution("4k")}
                />
                <span>4K · Ultra HD</span>
              </label>
            </div>
          </fieldset>

          <div className="space-y-2">
            <label htmlFor="dub-language" className="label inline-flex items-center gap-1.5">
              <Languages className="size-3.5" aria-hidden="true" /> Narration &amp; captions language
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <select
                id="dub-language"
                className="input !w-auto min-w-44 text-xs sm:text-sm"
                value={targetLang}
                onChange={(e) => setTargetLang(e.target.value)}
              >
                {(langs.length ? langs : [{ code: "en", iso639_2: "eng", name: "English", native_name: "English", thank_you_title: "", thank_you_sub: "" }]).map((l) => {
                  const saved = l.code === baseLang || Boolean(p.localizations?.[l.code]);
                  return (
                    <option key={l.code} value={l.code}>
                      {l.name} ({l.native_name}){l.code === baseLang ? " · Original" : saved ? " · Translated" : ""}
                    </option>
                  );
                })}
              </select>
              {targetLang !== baseLang && (
                <Button
                  size="sm"
                  variant="secondary"
                  busy={translating}
                  icon={<Languages className="size-3.5" />}
                  onClick={handleTranslate}
                >
                  {hasSavedLoc ? "Re-translate" : "Translate"}
                </Button>
              )}
            </div>
          </div>
          <div className="space-y-2">
            <label htmlFor="project-brand" className="label inline-flex items-center gap-1.5">
              <Palette className="size-3.5" aria-hidden="true" /> Brand theme &amp; watermark
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <select
                id="project-brand"
                className="input !w-auto min-w-52 text-xs sm:text-sm"
                value={p.brand_id || ""}
                onChange={(e) => changeBrand(e.target.value)}
              >
                <option value="">
                  Default ({brands.find((b) => b.id === defaultBrandId)?.name || "Google Cloud standard"})
                </option>
                <option value="none">None (Google Cloud standard)</option>
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name} ({b.source_kind})
                  </option>
                ))}
              </select>
              <Link className="text-xs text-blue-600 underline dark:text-blue-400" to="/templates">
                Manage templates
              </Link>
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="primary"
            icon={<Clapperboard className="size-4" />}
            busy={job.running}
            disabled={blocking.length > 0 || translating}
            onClick={() => {
              setErr("");
              job
                .start(api.render(p.id, false, activeRes, targetLang, targetLang !== baseLang && !hasSavedLoc))
                .catch((e) => setErr(e.message));
            }}
          >
            Render {activeRes === "4k" ? "4K" : "1080p"} {targetLang !== baseLang ? `(${selectedLangSpec?.name || targetLang.toUpperCase()}) ` : ""}MP4
          </Button>
          <span className="text-xs text-zinc-500">
            Same custom Gemini TTS voice across languages · automatic runaway-audio retry &amp; localized captions.
          </span>
        </div>
        {s && (
          <p className="mt-3 text-xs text-zinc-500">
            Output directory: <code>{s.output_dir}</code>
          </p>
        )}
      </div>

      {err && <Alert>{err}</Alert>}
      <JobStatus job={job.job} />

      {p.renders.map((r, i) => (
        <RenderCard
          key={`${r.file}-${r.created_at}`}
          projectId={p.id}
          projectName={p.name}
          render={r}
          index={i}
          gdrive={gdrive}
          onRefreshGdrive={refreshGdrive}
          onRefreshProject={refresh}
        />
      ))}
    </div>
  );
}

function RenderCard({
  projectId,
  projectName,
  render: r,
  index: i,
  gdrive,
  onRefreshGdrive,
  onRefreshProject,
}: {
  projectId: string;
  projectName: string;
  render: Render;
  index: number;
  gdrive: GDriveStatus | null;
  onRefreshGdrive: () => void;
  onRefreshProject: () => void;
}) {
  const [dlBusy, setDlBusy] = useState(false);
  const [downloadedPath, setDownloadedPath] = useState("");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [driveBusy, setDriveBusy] = useState(false);
  const [drivePending, setDrivePending] = useState(false);
  const [setupBusy, setSetupBusy] = useState(false);
  const [setupRequested, setSetupRequested] = useState(false);
  const [refreshingFolders, setRefreshingFolders] = useState(false);
  const [qaOpen, setQaOpen] = useState(r.qa_status !== "passed");
  const [qaBusy, setQaBusy] = useState(false);
  const [packOpen, setPackOpen] = useState(false);
  const [copiedChapters, setCopiedChapters] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [sheetLightbox, setSheetLightbox] = useState<{ src: string; title: string } | null>(null);
  const sheetDlgRef = useRef<HTMLDialogElement | null>(null);
  const [cardErr, setCardErr] = useState("");
  const prevConnected = useRef<boolean>(Boolean(gdrive?.connected));

  useEffect(() => {
    const dlg = sheetDlgRef.current;
    if (!dlg) return;
    if (sheetLightbox && !dlg.open) dlg.showModal();
    if (!sheetLightbox && dlg.open) dlg.close();
  }, [sheetLightbox]);

  useEffect(() => {
    const nowConnected = Boolean(gdrive?.connected);
    if (!prevConnected.current && nowConnected && setupRequested) {
      setSetupRequested(false);
      setPickerOpen(true);
    }
    prevConnected.current = nowConnected;
  }, [gdrive?.connected, setupRequested]);

  useEffect(() => {
    setRefreshingFolders(false);
  }, [gdrive?.updated_at]);

  useEffect(() => {
    if (!drivePending) return;
    const t = window.setInterval(onRefreshProject, 2500);
    return () => window.clearInterval(t);
  }, [drivePending, onRefreshProject]);

  useEffect(() => {
    if (r.drive_url) {
      setDrivePending(false);
      setPickerOpen(false);
    }
  }, [r.drive_url, r.drive_uploaded_at]);

  const filename = r.file.split("/").pop() || `${projectId}-demo.mp4`;
  const driveStatus = gdrive?.status ?? "not_installed";
  const driveConnected = driveStatus === "connected";

  const handleDownload = async () => {
    setCardErr("");
    setDlBusy(true);
    try {
      const out = await api.downloadLocal(projectId, i, { choose_location: true });
      if (!out.canceled && out.saved_to) {
        setDownloadedPath(out.saved_to);
      }
    } catch (e) {
      setCardErr((e as Error).message);
    } finally {
      setDlBusy(false);
    }
  };

  const handleInitiateDriveSetup = async () => {
    setCardErr("");
    setSetupBusy(true);
    try {
      let prompt: string;
      if (driveStatus === "not_installed") {
        prompt =
          `Please install and connect the official Google Drive (gdrive) plugin in Antigravity so I can push rendered videos from Voice Demo Studio. ` +
          `Show the Google Drive plugin card, and once I am signed in, sync my Google Drive folders via sync_gdrive_state (or POST /api/gdrive/state).`;
      } else if (driveStatus === "disabled") {
        prompt =
          `The Google Drive (gdrive) plugin is currently disabled in Antigravity. Please share the customization link so I can enable it, ` +
          `and once enabled and signed in, sync my Google Drive folders via sync_gdrive_state (or POST /api/gdrive/state).`;
      } else {
        prompt =
          `Please verify or initiate my Google Drive (gdrive) sign-in in Antigravity for Voice Demo Studio. ` +
          `If gdrive is not signed in yet, show the Google Drive sign-in card; if I am already signed in, fetch my Drive folders ` +
          `(gdrive readonly search --type folder --max 400 --json) and call sync_gdrive_state (or POST /api/gdrive/state) so Push to Google Drive unlocks.`;
      }
      const sent = await sendToAntigravity(prompt);
      if (!sent) {
        throw new Error("Open Voice Demo Studio inside Google Antigravity to install or sign in to Google Drive.");
      }
      setSetupRequested(true);
      onRefreshGdrive();
    } catch (e) {
      setCardErr((e as Error).message);
    } finally {
      setSetupBusy(false);
    }
  };

  const handleRefreshFolders = async () => {
    setCardErr("");
    setRefreshingFolders(true);
    try {
      const sent = await sendToAntigravity(
        `Refresh my Google Drive folder list for Voice Demo Studio: run \`gdrive readonly search --type folder --max 400 --json\` ` +
          `and persist the updated folder hierarchy via \`sync_gdrive_state\` (or \`POST /api/gdrive/state\`).`,
      );
      if (!sent) {
        setRefreshingFolders(false);
        throw new Error("Open Voice Demo Studio inside Google Antigravity to refresh Google Drive folders.");
      }
    } catch (e) {
      setRefreshingFolders(false);
      setCardErr((e as Error).message);
    }
  };

  const handleConfirmDriveUpload = async (dest: DriveDestination) => {
    setCardErr("");
    setDriveBusy(true);
    try {
      saveDriveFolderId(dest.folderId);
      const targetDesc =
        dest.folderId === "root" && !dest.newSubfolder
          ? `into My Drive root (folder_id="root")`
          : dest.newSubfolder
            ? `by creating new subfolder "${dest.newSubfolder}" inside parent folder_id="${dest.folderId}" (full path: "${dest.folderPath}")`
            : `into Google Drive folder "${dest.folderPath}" (folder_id="${dest.folderId}")`;

      const prompt =
        `Upload rendered MP4 #${i} ("${r.file}") for Voice Demo Lab project "${projectName}" (${projectId}) ${targetDesc} ` +
        `using the official Google Drive (gdrive) plugin. Once uploaded, record the shareable Drive URL, file ID, and drive_folder="${dest.folderPath}" ` +
        `on render index ${i} via record_render_drive_upload (or PATCH /api/projects/${projectId}/renders/${i}).`;

      const sent = await sendToAntigravity(prompt);
      if (!sent) {
        throw new Error("Open Voice Demo Studio inside Google Antigravity to push directly via the Google Drive plugin.");
      }
      setDrivePending(true);
      setPickerOpen(false);
    } catch (e) {
      setCardErr((e as Error).message);
    } finally {
      setDriveBusy(false);
    }
  };

  const setupButtonLabel =
    driveStatus === "not_installed"
      ? "Install Google Drive"
      : driveStatus === "disabled"
        ? "Enable Google Drive"
        : setupRequested
          ? "Verify Google Drive Sign-In"
          : "Sign in to Google Drive";

  const totalSecs = Math.max(0, Math.round(r.seconds));
  const durationText = `${Math.floor(totalSecs / 60)}:${String(totalSecs % 60).padStart(2, "0")}`;
  const qaStatus = r.qa_status || "pending";
  const qaSheets = r.qa_contact_sheets || [];
  const qaIssues = r.qa_issues || [];

  const handleRerunQa = async () => {
    setCardErr("");
    setQaBusy(true);
    try {
      await api.inspectRenderQa(projectId, i);
      onRefreshProject();
      setQaOpen(true);
    } catch (e) {
      setCardErr((e as Error).message);
    } finally {
      setQaBusy(false);
    }
  };

  const handleMarkQaPassed = async () => {
    setCardErr("");
    setQaBusy(true);
    try {
      await api.recordRenderQa(projectId, i, {
        status: "passed",
        summary: r.qa_summary || "Verified contact sheets and timing in Studio.",
      });
      onRefreshProject();
    } catch (e) {
      setCardErr((e as Error).message);
    } finally {
      setQaBusy(false);
    }
  };

  const handleCopyChapters = async () => {
    setCardErr("");
    try {
      const data = await api.renderChapters(projectId, i);
      await navigator.clipboard.writeText(data.text || "");
      setCopiedChapters(true);
      window.setTimeout(() => setCopiedChapters(false), 2000);
    } catch (e) {
      setCardErr((e as Error).message);
    }
  };

  const seekTo = (secs: number) => {
    const vid = videoRef.current;
    if (!vid) return;
    vid.currentTime = Math.max(0, secs);
    vid.play().catch(() => {});
  };

  return (
    <div className="card overflow-hidden">
      <video ref={videoRef} src={videoUrl(projectId, i)} crossOrigin="anonymous" controls preload="metadata" className="aspect-video w-full bg-black">
        {r.subtitles_vtt && (
          <track
            kind="captions"
            src={subtitlesUrl(projectId, i, "vtt")}
            srcLang={r.language || "en"}
            label={r.language_name || "English"}
            default
          />
        )}
      </video>
      <div className="space-y-2.5 px-4 py-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">{new Date(r.created_at * 1000).toLocaleString()}</span>
          <Badge tone={r.resolution === "4k" ? "violet" : "blue"}>
            {r.resolution === "4k" ? "4K" : "1080p"} · {r.width || (r.resolution === "4k" ? 3840 : 1920)}×{r.height || (r.resolution === "4k" ? 2160 : 1080)}
          </Badge>
          {r.language && r.language !== "en" && (
            <Badge tone="violet">
              <Languages className="size-3" aria-hidden="true" /> {r.language_name || r.language.toUpperCase()}
            </Badge>
          )}
          <Badge tone={qaStatus === "passed" ? "green" : qaStatus === "failed" ? "red" : "amber"}>
            {qaStatus === "passed" ? "QA Passed" : qaStatus === "failed" ? "QA Failed" : "QA Pending"}
          </Badge>
          {r.subtitles_vtt && (
            <Badge tone="zinc">
              <Captions className="size-3" aria-hidden="true" /> CC
            </Badge>
          )}
          <span className="text-zinc-500">
            {durationText} · {r.segments} segments
          </span>
          {r.drive_url && (
            <Badge tone="green">
              Synced to Drive{r.drive_folder ? ` (${r.drive_folder})` : ""}
            </Badge>
          )}
          <span className="min-w-0 flex-1 truncate text-right font-mono text-xs text-zinc-500" title={r.file}>
            {filename}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 pt-0.5">
          <Button
            size="sm"
            variant="primary"
            busy={dlBusy}
            icon={<Download className="size-3.5" />}
            onClick={handleDownload}
          >
            Download MP4
          </Button>
          {r.subtitles_vtt && (
            <a
              href={subtitlesUrl(projectId, i, "vtt", true)}
              download
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
            >
              .VTT
            </a>
          )}
          {r.subtitles_srt && (
            <a
              href={subtitlesUrl(projectId, i, "srt", true)}
              download
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
            >
              .SRT
            </a>
          )}
          {(r.chapters_file || (r.chapters && r.chapters.length > 0)) && (
            <Button
              size="sm"
              variant="secondary"
              icon={copiedChapters ? <Check className="size-3.5 text-emerald-600" /> : <Copy className="size-3.5" />}
              onClick={handleCopyChapters}
            >
              {copiedChapters ? "Copied Chapters" : "Copy Chapters"}
            </Button>
          )}
          {r.thumbnail_file && (
            <a
              href={thumbnailUrl(projectId, i, true)}
              download
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
            >
              <ImageIcon className="size-3.5" /> Thumbnail
            </a>
          )}
          {((r.chapters && r.chapters.length > 0) || r.thumbnail_file) && (
            <Button
              size="sm"
              variant="ghost"
              icon={<ListVideo className="size-3.5" />}
              onClick={() => setPackOpen((v) => !v)}
            >
              {packOpen ? "Hide Pack" : `Chapters (${r.chapters?.length || 0})`}
            </Button>
          )}

          {r.drive_url && (
            <a
              href={r.drive_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-medium text-emerald-800 transition hover:bg-emerald-100 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-200"
            >
              <ExternalLink className="size-3.5" /> Open in Google Drive
            </a>
          )}

          {(isAntigravitySidecarOnly() || driveConnected) && (
            <>
              <Button
                size="sm"
                variant={r.drive_url ? "ghost" : "secondary"}
                disabled={!driveConnected}
                icon={<CloudUpload className="size-3.5" />}
                onClick={() => setPickerOpen(true)}
                title={
                  driveConnected
                    ? "Choose a Google Drive folder graphically and upload this MP4"
                    : driveStatus === "not_installed"
                      ? "Google Drive plugin is not installed in Antigravity yet"
                      : driveStatus === "disabled"
                        ? "Google Drive plugin is disabled in Antigravity"
                        : "Sign in to Google Drive in Antigravity to enable uploads"
                }
              >
                {r.drive_url ? "Re-push to Google Drive" : "Push to Google Drive"}
              </Button>

              {!driveConnected && (
                <Button
                  size="sm"
                  variant="secondary"
                  busy={setupBusy}
                  icon={
                    driveStatus === "not_installed" || driveStatus === "disabled" ? (
                      <PlugZap className="size-3.5 text-brand-600 dark:text-brand-300" />
                    ) : (
                      <LogIn className="size-3.5 text-brand-600 dark:text-brand-300" />
                    )
                  }
                  onClick={handleInitiateDriveSetup}
                  className="border-brand-300 text-brand-700 hover:bg-brand-50 dark:border-brand-700 dark:text-brand-200 dark:hover:bg-brand-950/40"
                >
                  {setupButtonLabel}
                </Button>
              )}
            </>
          )}

          <Button size="sm" variant="ghost" icon={<FolderOpen className="size-3.5" />} onClick={() => api.reveal(projectId, i)}>
            Show in Finder
          </Button>

          <button
            type="button"
            onClick={() => setQaOpen((v) => !v)}
            className="ml-auto inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
          >
            <span>QA &amp; Sheets ({qaSheets.length})</span>
            <ChevronDown className={`size-3.5 transition ${qaOpen ? "rotate-180" : ""}`} aria-hidden="true" />
          </button>
        </div>

        {packOpen && ((r.chapters && r.chapters.length > 0) || r.thumbnail_file) && (
          <div className="grid gap-3 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3 sm:grid-cols-[1fr_220px] dark:border-zinc-800 dark:bg-zinc-900/40">
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="font-medium text-zinc-700 dark:text-zinc-300">Clickable MP4 Chapters</span>
                {r.chapters_file && (
                  <a
                    href={chaptersDownloadUrl(projectId, i)}
                    download
                    className="text-[11px] text-brand-600 underline dark:text-brand-400"
                  >
                    Download chapters.txt
                  </a>
                )}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(r.chapters || []).map((ch) => (
                  <button
                    key={`${ch.index}-${ch.timestamp}`}
                    type="button"
                    onClick={() => seekTo(ch.start)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-zinc-200 bg-white px-2 py-1 text-xs hover:border-brand-400 hover:bg-brand-50/40 dark:border-zinc-700 dark:bg-zinc-950 dark:hover:border-brand-500"
                  >
                    <code className="font-mono text-[11px] font-semibold text-brand-600 dark:text-brand-400">
                      {ch.timestamp}
                    </code>
                    <span className="text-zinc-800 dark:text-zinc-200">{ch.title}</span>
                  </button>
                ))}
              </div>
            </div>
            {r.thumbnail_file && (
              <div className="space-y-1">
                <span className="text-[11px] font-medium text-zinc-500">16:9 Branded Thumbnail</span>
                <a href={thumbnailUrl(projectId, i, true)} download className="block overflow-hidden rounded-lg border border-zinc-200 dark:border-zinc-700">
                  <img
                    src={thumbnailUrl(projectId, i)}
                    alt={`${projectName} thumbnail`}
                    className="aspect-video w-full object-cover"
                    loading="lazy"
                  />
                </a>
              </div>
            )}
          </div>
        )}

        {qaOpen && (
          <div className="space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3 dark:border-zinc-800 dark:bg-zinc-950/60">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">Post-Render QA Review</span>
                <Badge tone={qaStatus === "passed" ? "green" : qaStatus === "failed" ? "red" : "amber"}>
                  {qaStatus}
                </Badge>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Button size="sm" variant="secondary" busy={qaBusy} icon={<RefreshCw className="size-3.5" />} onClick={handleRerunQa}>
                  Re-run QA
                </Button>
                {qaStatus !== "passed" && (
                  <Button size="sm" variant="primary" busy={qaBusy} icon={<ShieldCheck className="size-3.5" />} onClick={handleMarkQaPassed}>
                    Mark Passed
                  </Button>
                )}
              </div>
            </div>

            {r.qa_summary && <p className="text-xs text-zinc-700 dark:text-zinc-300">{r.qa_summary}</p>}

            {qaIssues.length > 0 && (
              <ul className="space-y-1 rounded-lg border border-amber-200 bg-amber-50/70 p-2.5 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                {qaIssues.map((issue, idx) => (
                  <li key={idx}>{issue}</li>
                ))}
              </ul>
            )}

            {qaSheets.length > 0 ? (
              <div className="grid gap-2 sm:grid-cols-2">
                {qaSheets.map((_, sIdx) => {
                  const src = qaSheetUrl(projectId, i, sIdx);
                  return (
                    <button
                      key={sIdx}
                      type="button"
                      onClick={() => setSheetLightbox({ src, title: `Post-Render QA Contact Sheet #${sIdx + 1}` })}
                      className="group relative overflow-hidden rounded-lg border border-zinc-200 bg-zinc-900 text-left dark:border-zinc-700"
                    >
                      <img src={src} alt={`QA contact sheet ${sIdx + 1}`} className="w-full object-cover transition group-hover:opacity-90" />
                      <span className="absolute right-2 bottom-2 inline-flex items-center gap-1 rounded-md bg-black/75 px-2 py-0.5 text-[11px] font-medium text-white">
                        <Maximize2 className="size-3" /> Sheet {sIdx + 1}
                      </span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <p className="text-xs text-zinc-500">No QA contact sheets generated yet. Click Re-run QA to build MP4 midpoint sheets.</p>
            )}
          </div>
        )}

        {downloadedPath && (
          <Alert tone="blue">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="truncate">
                Saved to <code>{downloadedPath}</code>
              </span>
              <button
                type="button"
                onClick={() => api.reveal(projectId, i, true)}
                className="shrink-0 font-semibold underline"
              >
                Show in Finder
              </button>
            </div>
          </Alert>
        )}

        {setupRequested && !driveConnected && (
          <Alert tone="blue">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                Check the Antigravity chat pane to complete Google Drive{" "}
                {driveStatus === "not_installed" ? "installation & sign-in" : driveStatus === "disabled" ? "enablement" : "sign-in"}.
                Once signed in, click <strong>Verify Google Drive Sign-In</strong> to load your folders and unlock{" "}
                <strong>Push to Google Drive</strong>.
              </span>
            </div>
          </Alert>
        )}

        {drivePending && !r.drive_url && (
          <Alert tone="blue">
            Uploading MP4 to Google Drive via Antigravity — this card will display <strong>Open in Google Drive</strong>{" "}
            automatically once complete.
          </Alert>
        )}

        {cardErr && <Alert>{cardErr}</Alert>}
      </div>

      <DriveFolderModal
        open={pickerOpen && driveConnected}
        accountEmail={gdrive?.account_email || ""}
        folders={gdrive?.folders || []}
        filename={filename}
        busy={driveBusy}
        refreshing={refreshingFolders}
        initialFolderId={loadSavedDriveFolderId()}
        onClose={() => setPickerOpen(false)}
        onRefreshFolders={handleRefreshFolders}
        onConfirm={handleConfirmDriveUpload}
      />

      <dialog
        ref={sheetDlgRef}
        aria-label={sheetLightbox?.title || "QA Contact Sheet"}
        onClose={() => setSheetLightbox(null)}
        onClick={(e) => {
          if (e.target === sheetDlgRef.current) setSheetLightbox(null);
        }}
        className="m-auto max-h-[92vh] w-[min(94vw,72rem)] rounded-2xl border border-zinc-200 bg-white p-3 text-zinc-900 shadow-2xl backdrop:bg-black/65 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100"
      >
        {sheetLightbox && (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2 px-1">
              <span className="text-xs font-semibold">{sheetLightbox.title}</span>
              <Button type="button" size="sm" variant="ghost" onClick={() => setSheetLightbox(null)}>
                <X className="size-4" />
              </Button>
            </div>
            <img src={sheetLightbox.src} alt={sheetLightbox.title} className="max-h-[82vh] w-full rounded-xl object-contain" />
          </div>
        )}
      </dialog>
    </div>
  );
}
