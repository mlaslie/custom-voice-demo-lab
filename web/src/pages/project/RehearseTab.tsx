import {
  ArrowDown,
  ArrowLeftRight,
  ArrowUp,
  Camera,
  CheckCircle2,
  FastForward,
  Globe,
  KeyRound,
  LogIn,
  Maximize2,
  MousePointerClick,
  Pencil,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserCheck,
  X,
} from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import {
  api,
  checkUrl,
  effectiveWebAuthStatus,
  frameUrl,
  hostAgentName,
  hostDisplayName,
  inEmbeddedHost,
  isMcpAppHost,
  newAction,
  sendToHostAgent,
  webAuthAccountLabel,
  type Action,
  type ActionOp,
  type HighlightBox,
  type Project,
  type Segment,
  type StepFrame,
  type SwitchPlan,
  type WebAuthStatus,
} from "../../api";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Alert, Badge, Button, Empty, Field } from "../../components/ui";
import type { TabProps } from "../Project";

const OPS: { op: ActionOp; label: string; needs: ("selector" | "value" | "seconds")[]; valueHint?: string }[] = [
  { op: "goto", label: "Go to", needs: ["value"], valueHint: "/path or full URL" },
  { op: "click", label: "Click", needs: ["selector"] },
  { op: "fill", label: "Type", needs: ["selector", "value"], valueHint: "text to type" },
  { op: "press", label: "Press key", needs: ["value"], valueHint: "Enter, Tab, Escape…" },
  { op: "hover", label: "Hover", needs: ["selector"] },
  { op: "highlight", label: "Highlight", needs: ["selector"] },
  { op: "verify", label: "Verify text", needs: ["value"], valueHint: "expected text on page" },
  { op: "scroll", label: "Scroll", needs: ["selector"] },
  { op: "wait_for", label: "Wait for", needs: ["selector", "value", "seconds"], valueHint: "…or visible text" },
  { op: "wait", label: "Pause", needs: ["seconds"] },
];

const AUTH_STATUS_BADGE: Record<WebAuthStatus, { label: string; tone: "green" | "amber" | "zinc"; summary: string }> = {
  authenticated: {
    label: "Signed In",
    tone: "green",
    summary: "Signed in inside the built-in Browser pane",
  },
  not_needed: {
    label: "Public Site",
    tone: "green",
    summary: "Public website — no sign-in required for browser capture.",
  },
  confirm_account: {
    label: "Confirm Account",
    tone: "amber",
    summary: "Confirm that the active account shown in the built-in Browser pane is the one you want recorded.",
  },
  login_required: {
    label: "Sign-In Required",
    tone: "amber",
    summary: "Sign in inside the built-in Browser pane, then click I'm Signed In — Verify Session.",
  },
  switching_account: {
    label: "Switching Account",
    tone: "amber",
    summary: "Switch accounts or log in with your target credentials in the Browser pane, then verify.",
  },
  unchecked: {
    label: "Unchecked",
    tone: "zinc",
    summary: "Run a 3-layer preflight check to detect login gates or confirm the active browser identity.",
  },
};

const AUTH_WALL_LABELS: Record<string, string> = {
  idp_blocked: "IdP / SSO Gate",
  login_url: "Login Redirect",
  dom_login_form: "Login Form",
  http_auth: "HTTP Auth",
};

function statusBadgeIcon(status: WebAuthStatus) {
  if (status === "authenticated" || status === "not_needed") {
    return <ShieldCheck className="size-3" aria-hidden="true" />;
  }
  if (status === "confirm_account") return <UserCheck className="size-3" aria-hidden="true" />;
  if (status === "switching_account") return <RefreshCw className="size-3" aria-hidden="true" />;
  if (status === "login_required") return <LogIn className="size-3" aria-hidden="true" />;
  return <ShieldAlert className="size-3" aria-hidden="true" />;
}

export default function RehearseTab({ project: p, setProject, goto }: TabProps) {
  const [err, setErr] = useState("");
  const [sent, setSent] = useState("");
  const [lightbox, setLightbox] = useState<{ src: string; caption: string } | null>(null);
  const [editingFrame, setEditingFrame] = useState<{ segId: string; stepTitle: string; frame: StepFrame } | null>(null);
  const lightboxRef = useRef<HTMLDialogElement | null>(null);

  useEffect(() => {
    const dlg = lightboxRef.current;
    if (!dlg) return;
    if (lightbox && !dlg.open) dlg.showModal();
    if (!lightbox && dlg.open) dlg.close();
  }, [lightbox]);

  const steps = p.segments.filter((s) => s.type === "step");
  const showWebPanel = p.scenario !== "slides" || Boolean(p.base_url) || steps.length > 0;
  const capturedCount = steps.filter((s) => (s.frames?.length ?? 0) > 0).length;
  const inHost = inEmbeddedHost();

  if (!showWebPanel) {
    return (
      <Empty icon={<MousePointerClick className="size-6" aria-hidden="true" />} title="No live website steps">
        This project is a slides-only demo, so no live browser steps are required.
        <div className="mt-4">
          <Button type="button" variant="primary" onClick={() => goto("render")}>Go to Render</Button>
        </div>
      </Empty>
    );
  }

  const notifySent = (msg: string) => {
    setSent(msg);
    window.setTimeout(() => setSent((cur) => (cur === msg ? "" : cur)), 4500);
  };

  return (
    <div className="space-y-4">
      {!p.base_url && (
        <Alert tone="amber">Set the target website URL under &ldquo;Brief &amp; voice&rdquo; first.</Alert>
      )}
      <div role="status" aria-live="polite">{sent && <Alert tone="blue">{sent}</Alert>}</div>
      <div role="alert">{err && <Alert>{err}</Alert>}</div>

      <BrowserSessionCard
        project={p}
        setProject={setProject}
        inHost={inHost}
        capturedCount={capturedCount}
        stepsCount={steps.length}
        onError={setErr}
        onSent={notifySent}
        onPreviewImage={(src, caption) => setLightbox({ src, caption })}
      />

      {steps.length === 0 ? (
        <div className="card space-y-3 p-5 text-center">
          <div className="mx-auto inline-flex rounded-2xl bg-brand-50 p-3 text-brand-600 dark:bg-brand-700/25 dark:text-brand-100">
            <MousePointerClick className="size-6" aria-hidden="true" />
          </div>
          <h3 className="text-sm font-semibold">No live step actions drafted yet</h3>
          <p className="mx-auto max-w-md text-xs text-zinc-500">
            You can verify login and confirm your browser account above right now. Live step actions will populate here
            once the narration script is written.
          </p>
          <div className="flex flex-wrap justify-center gap-2 pt-1">
            <Button type="button" variant="primary" size="sm" onClick={() => goto("script")}>
              Continue to Script
            </Button>
            <Button type="button" variant="secondary" size="sm" onClick={() => goto("render")}>
              Render
            </Button>
          </div>
        </div>
      ) : (
        <>
          {steps.map((s, n) => (
            <StepActions
              key={s.id}
              n={n}
              s={s}
              pid={p.id}
              onSaved={setProject}
              onPreviewImage={(src, caption) => setLightbox({ src, caption })}
              onEditFrame={(frame) => setEditingFrame({ segId: s.id, stepTitle: s.title || `Step ${n + 1}`, frame })}
            />
          ))}
          <div className="flex justify-end">
            <Button type="button" variant="primary" onClick={() => goto("render")}>Continue to Render</Button>
          </div>
        </>
      )}

      <dialog
        ref={lightboxRef}
        aria-label={lightbox?.caption || "Captured browser snapshot"}
        onClose={() => setLightbox(null)}
        onClick={(e) => {
          if (e.target === lightboxRef.current) setLightbox(null);
        }}
        className="m-auto max-h-[90vh] w-[min(92vw,64rem)] rounded-2xl border border-zinc-200 bg-white p-3 text-zinc-900 shadow-2xl backdrop:bg-black/60 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100"
      >
        {lightbox && (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2 px-1">
              <span className="truncate text-xs font-medium text-zinc-600 dark:text-zinc-300">{lightbox.caption}</span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                aria-label="Close snapshot preview"
                onClick={() => setLightbox(null)}
              >
                <X className="size-4" aria-hidden="true" />
              </Button>
            </div>
            <img
              src={lightbox.src}
              alt={lightbox.caption}
              className="max-h-[80vh] w-full rounded-xl object-contain"
            />
          </div>
        )}
      </dialog>

      <EditFrameModal
        pid={p.id}
        target={editingFrame}
        onClose={() => setEditingFrame(null)}
        onSaved={(updated) => {
          setProject(updated);
          setEditingFrame(null);
          notifySent("Frame updated.");
        }}
        onError={setErr}
      />
    </div>
  );
}

function BrowserSessionCard({
  project: p,
  setProject,
  inHost,
  capturedCount,
  stepsCount,
  onError,
  onSent,
  onPreviewImage,
}: {
  project: Project;
  setProject: (p: Project) => void;
  inHost: boolean;
  capturedCount: number;
  stepsCount: number;
  onError: (msg: string) => void;
  onSent: (msg: string) => void;
  onPreviewImage: (src: string, caption: string) => void;
}) {
  const [authBusy, setAuthBusy] = useState(false);
  const [savingTarget, setSavingTarget] = useState(false);
  const [targetSavedNote, setTargetSavedNote] = useState("");
  const [switchDialogOpen, setSwitchDialogOpen] = useState(false);
  const [switchPlan, setSwitchPlan] = useState<SwitchPlan | null>(null);
  const [targetInput, setTargetInput] = useState(p.web_auth?.target_account ?? "");
  const [targetDirty, setTargetDirty] = useState(false);

  const targetInputId = useId();
  const targetHintId = useId();
  const authStatus = effectiveWebAuthStatus(p);
  const agentName = hostAgentName();
  const hostName = hostDisplayName();
  const browserRunnerDesc = isMcpAppHost()
    ? "Claude Desktop's built-in browser"
    : "Antigravity's built-in `browser` subagent";

  useEffect(() => {
    if (!targetDirty) setTargetInput(p.web_auth?.target_account ?? "");
  }, [p.web_auth?.target_account, targetDirty]);

  useEffect(() => {
    let cancelled = false;
    api
      .webAuthPlan(p.id)
      .then((res) => { if (!cancelled) setSwitchPlan(res.switch_plan); })
      .catch(() => { if (!cancelled) setSwitchPlan(null); });
    return () => { cancelled = true; };
  }, [p.id, p.base_url, p.web_auth?.target_account]);

  const sendHostPrompt = async (prompt: string, confirmationText: string) => {
    onError("");
    if (!inHost) {
      onSent(`Open Voice Demo Studio inside ${hostName} to run this in the built-in Browser pane.`);
      return false;
    }
    try {
      const ok = await sendToHostAgent(prompt);
      if (!ok) {
        onSent(`Ask ${agentName} in chat to run this in the built-in Browser pane.`);
        return false;
      }
      onSent(confirmationText);
      return true;
    } catch (e) {
      onError((e as Error).message);
      return false;
    }
  };

  const runAuthAction = async (fn: () => Promise<void>) => {
    setAuthBusy(true);
    onError("");
    try {
      await fn();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setAuthBusy(false);
    }
  };

  const saveTargetAccount = async (raw: string, announce: boolean) => {
    const trimmed = raw.trim();
    setSavingTarget(true);
    onError("");
    try {
      const updated = await api.setWebAuth(p.id, authStatus, { target_account: trimmed });
      setProject(updated);
      setTargetInput(updated.web_auth?.target_account ?? trimmed);
      setTargetDirty(false);
      if (announce) {
        const msg = trimmed ? `Expected account saved: ${trimmed}` : "Expected account cleared.";
        setTargetSavedNote(msg);
        window.setTimeout(() => setTargetSavedNote((cur) => (cur === msg ? "" : cur)), 3500);
      }
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setSavingTarget(false);
    }
  };

  const handleConfirmAccount = () =>
    runAuthAction(async () => {
      const trimmed = targetInput.trim();
      const updated = await api.confirmWebAuth(p.id, trimmed);
      setProject(updated);
      setTargetDirty(false);
      const acct = webAuthAccountLabel(updated.web_auth) || trimmed;
      if (inHost) {
        const prompt =
          `Confirmed that active browser account${acct ? ` (${acct})` : ""} is correct for Web UI demo project ` +
          `"${p.name}" (${p.id}). Please do a quick check on ${p.base_url || "the target page"} if needed and move ` +
          `right on to researching, authoring, capturing step frames, and rendering the demo.`;
        await sendToHostAgent(prompt).catch(() => false);
      }
      onSent(acct ? `Confirmed account (${acct}) — moving on to demo.` : "Account confirmed and ready.");
    });

  const executeSwitchAccount = (clearStepFrames: boolean) =>
    runAuthAction(async () => {
      const trimmed = targetInput.trim();
      const res = await api.switchWebAuth(p.id, {
        target_account: trimmed,
        clear_step_frames: clearStepFrames,
      });
      setProject(res.project);
      setSwitchPlan(res.switch_plan);
      setTargetDirty(false);
      if (inHost && res.switch_plan?.agent_instructions) {
        const prompt =
          `Switch browser account / log out for demo project "${p.name}" (${p.id})` +
          `${clearStepFrames ? " (captured step frames cleared)" : ""}.\n\n` +
          `${res.switch_plan.agent_instructions}`;
        const ok = await sendToHostAgent(prompt).catch(() => false);
        if (ok) {
          onSent(`Account switch instructions sent to ${agentName} chat.`);
          return;
        }
      }
      const modeLabel =
        res.switch_plan?.strategy === "idp_account_chooser" ? "Account Chooser" : "Origin Storage Wipe";
      onSent(`Switch prepared (${modeLabel}). Sign in inside the built-in Browser pane, then verify.`);
    });

  const targetClause = targetInput.trim() ? ` Expected account / project: "${targetInput.trim()}".` : "";
  const loginActionUrl = p.web_auth?.login_url || switchPlan?.action_url || p.base_url || "";
  const badgeMeta = AUTH_STATUS_BADGE[authStatus];
  const detectedAccount = p.web_auth?.detected_account || "";
  const detectedOrgOrProject = p.web_auth?.detected_org_or_project || "";
  const accountHint = p.web_auth?.account_hint || "";
  const checkedUrl = p.web_auth?.checked_url || "";
  const authWallKind = p.web_auth?.auth_wall_kind || "";
  const authWallLabel = authWallKind ? AUTH_WALL_LABELS[authWallKind] || authWallKind : "";
  const activeAccountSummary = webAuthAccountLabel(p.web_auth);
  const needsSignInResume = authStatus === "login_required" || authStatus === "switching_account";

  const previewShot = p.web_auth?.preview_shot || "";
  const rawPreviewUrl = previewShot ? checkUrl(p.id, previewShot) : "";
  const previewSrc = rawPreviewUrl
    ? `${rawPreviewUrl}${rawPreviewUrl.includes("?") ? "&" : "?"}t=${Math.round(p.web_auth?.updated_at || 0)}`
    : "";

  return (
    <section className="card space-y-4 p-4" aria-labelledby="browser-session-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <KeyRound className="size-4 shrink-0 text-brand-600" aria-hidden="true" />
            <h2 id="browser-session-heading" className="text-sm font-semibold">
              Browser Session &amp; Account Control
            </h2>
            <Badge tone={badgeMeta.tone}>
              {statusBadgeIcon(authStatus)}
              {badgeMeta.label}
            </Badge>
            {authWallLabel && <Badge tone="zinc">{authWallLabel}</Badge>}
          </div>
          <p className="text-xs text-zinc-500">
            {authStatus === "authenticated" && activeAccountSummary
              ? `${badgeMeta.summary} (${activeAccountSummary}).`
              : badgeMeta.summary}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {authStatus !== "not_needed" && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={authBusy}
              onClick={() =>
                runAuthAction(async () => {
                  setProject(await api.setWebAuth(p.id, "not_needed"));
                  onSent("Marked as public site (no login required).");
                })
              }
            >
              Public Site (No Login)
            </Button>
          )}
          {authStatus !== "unchecked" && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={authBusy}
              onClick={() =>
                runAuthAction(async () => {
                  setProject(await api.forgetLogin(p.id));
                  onSent("Browser session check reset to Unchecked.");
                })
              }
            >
              Reset
            </Button>
          )}
        </div>
      </div>

      {(authStatus === "confirm_account" || needsSignInResume) && (
        <Alert tone="amber">
          {authStatus === "confirm_account" ? (
            <span>
              Active browser session detected{activeAccountSummary ? `: ${activeAccountSummary}` : ""}.
              {p.web_auth?.target_account
                ? ` Expected account is "${p.web_auth.target_account}". Confirm below to continue or switch accounts.`
                : " Confirm below to use this session or switch accounts first."}
            </span>
          ) : authStatus === "switching_account" ? (
            <span>
              Account switch in progress
              {p.web_auth?.target_account ? ` for "${p.web_auth.target_account}"` : ""}. Complete login in the
              built-in Browser pane, then click <strong>I&apos;m Signed In — Verify Session</strong>.
            </span>
          ) : (
            <span>
              Login wall detected{authWallLabel ? ` (${authWallLabel})` : ""}. Sign in inside the built-in Browser
              pane, then click <strong>I&apos;m Signed In — Verify Session</strong>.
            </span>
          )}
        </Alert>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950/60">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500">
            Identity &amp; Session Details
          </h3>

          <dl className="space-y-1.5 text-xs">
            {detectedAccount && (
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <dt className="text-zinc-500">Detected account</dt>
                <dd className="font-medium text-zinc-900 [overflow-wrap:anywhere] dark:text-zinc-100">
                  {detectedAccount}
                </dd>
              </div>
            )}
            {(detectedOrgOrProject || (!detectedAccount && accountHint)) && (
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <dt className="text-zinc-500">{detectedOrgOrProject ? "Workspace / Project" : "Account hint"}</dt>
                <dd className="font-medium text-zinc-900 [overflow-wrap:anywhere] dark:text-zinc-100">
                  {detectedOrgOrProject || accountHint}
                </dd>
              </div>
            )}
            {(checkedUrl || p.base_url) && (
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <dt className="text-zinc-500">Checked URL</dt>
                <dd className="font-mono text-zinc-700 [overflow-wrap:anywhere] dark:text-zinc-300">
                  {checkedUrl || p.base_url}
                </dd>
              </div>
            )}
            {p.web_auth?.login_url && p.web_auth.login_url !== checkedUrl && (
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <dt className="text-zinc-500">Login URL</dt>
                <dd className="font-mono text-zinc-700 [overflow-wrap:anywhere] dark:text-zinc-300">
                  {p.web_auth.login_url}
                </dd>
              </div>
            )}
            {authWallLabel && (
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <dt className="text-zinc-500">Auth wall</dt>
                <dd className="font-medium text-amber-800 dark:text-amber-300">
                  {authWallLabel} <span className="font-mono text-zinc-500">({authWallKind})</span>
                </dd>
              </div>
            )}
          </dl>

          {p.web_auth?.notes && (
            <p className="rounded-lg border border-zinc-200 bg-white px-2.5 py-2 text-xs text-zinc-600 [overflow-wrap:anywhere] dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-300">
              {p.web_auth.notes}
            </p>
          )}

          <form
            className="space-y-1.5 border-t border-zinc-200 pt-3 dark:border-zinc-800"
            onSubmit={(e) => {
              e.preventDefault();
              void saveTargetAccount(targetInput, true);
            }}
          >
            <label htmlFor={targetInputId} className="label">Expected account / project (optional)</label>
            <p id={targetHintId} className="text-xs text-zinc-500">
              Guards against recording under the wrong account or Cloud project during preflight checks.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <input
                id={targetInputId}
                name="target_account"
                type="text"
                value={targetInput}
                aria-describedby={targetHintId}
                placeholder="e.g. alice@company.com or my-gcp-project"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                enterKeyHint="done"
                className="input min-w-0 flex-1 !py-1.5 text-xs"
                onChange={(e) => {
                  setTargetInput(e.target.value);
                  setTargetDirty(true);
                }}
                onBlur={() => {
                  if (targetDirty && targetInput.trim() !== (p.web_auth?.target_account ?? "")) {
                    void saveTargetAccount(targetInput, false);
                  } else {
                    setTargetDirty(false);
                  }
                }}
              />
              <Button type="submit" size="sm" variant="secondary" busy={savingTarget}>Save</Button>
            </div>
            <div role="status" aria-live="polite" className="text-xs text-emerald-700 dark:text-emerald-400">
              {targetSavedNote}
            </div>
          </form>
        </div>

        <div className="flex flex-col justify-between gap-3 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950/60">
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500">Preflight Browser Snapshot</h3>
              {previewSrc && (
                <button
                  type="button"
                  onClick={() =>
                    onPreviewImage(
                      previewSrc,
                      `Preflight snapshot — ${checkedUrl || p.base_url || p.name} (${badgeMeta.label})`,
                    )
                  }
                  className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline dark:text-brand-400"
                >
                  Full size <Maximize2 className="size-3" aria-hidden="true" />
                </button>
              )}
            </div>

            {previewSrc ? (
              <button
                type="button"
                onClick={() =>
                  onPreviewImage(
                    previewSrc,
                    `Preflight snapshot — ${checkedUrl || p.base_url || p.name} (${badgeMeta.label})`,
                  )
                }
                className="group block w-full overflow-hidden rounded-xl border border-zinc-200 bg-zinc-100 text-left dark:border-zinc-800 dark:bg-zinc-900"
              >
                <img
                  src={previewSrc}
                  alt={`Browser session preflight view for ${checkedUrl || p.base_url || p.name} (${badgeMeta.label})`}
                  className="aspect-video w-full object-cover transition group-hover:scale-[1.02]"
                />
              </button>
            ) : (
              <div className="flex aspect-video w-full flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-zinc-300 bg-white/70 px-4 text-center text-xs text-zinc-500 dark:border-zinc-700 dark:bg-zinc-900/50">
                <Globe className="size-5 text-zinc-400" aria-hidden="true" />
                <span>No preflight snapshot saved yet.</span>
                <span>Run Probe / Re-check Session to capture a 16:9 verification frame.</span>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t border-zinc-200 pt-3 dark:border-zinc-800">
            {authStatus === "confirm_account" && (
              <Button
                type="button"
                size="sm"
                variant="primary"
                busy={authBusy}
                icon={<ShieldCheck className="size-3.5" aria-hidden="true" />}
                onClick={handleConfirmAccount}
              >
                Confirm &amp; Continue Demo
              </Button>
            )}

            {needsSignInResume && (
              <Button
                type="button"
                size="sm"
                variant="primary"
                busy={authBusy}
                icon={<CheckCircle2 className="size-3.5" aria-hidden="true" />}
                onClick={() =>
                  void sendHostPrompt(
                    `I logged in inside the built-in Browser pane for Web UI demo project "${p.name}" (${p.id}) at ` +
                      `${p.base_url || "the target website"}.${targetClause} Please run a quick verification check in ` +
                      `${browserRunnerDesc} (confirm login succeeded + capture detected_account and a 16:9 screenshot ` +
                      `via record_web_auth(status="authenticated", ...)) and then move right on to the demo.`,
                    `Quick check & demo continuation sent to ${agentName} chat.`,
                  )
                }
              >
                I&apos;m Logged In — Quick Check &amp; Continue
              </Button>
            )}

            {needsSignInResume && loginActionUrl && (
              <Button
                type="button"
                size="sm"
                variant="secondary"
                disabled={authBusy}
                icon={<LogIn className="size-3.5" aria-hidden="true" />}
                onClick={() => {
                  const target = targetInput.trim();
                  void sendHostPrompt(
                    `Open the sign-in URL (${loginActionUrl}) in ${browserRunnerDesc} for demo ` +
                      `project "${p.name}" (${p.id})${target ? ` so I can sign in as "${target}"` : ""}, and wait for ` +
                      `me to finish signing in.`,
                    `Opened login instructions in ${agentName} chat.`,
                  );
                }}
              >
                Open Login in Browser Pane
              </Button>
            )}

            <Button
              type="button"
              size="sm"
              variant={authStatus === "unchecked" ? "primary" : "secondary"}
              disabled={authBusy}
              icon={<Globe className="size-3.5" aria-hidden="true" />}
              onClick={() =>
                void sendHostPrompt(
                  `Launch ${browserRunnerDesc} to ${p.base_url || "the target website"} prior to starting Web UI demo ` +
                    `project "${p.name}" (${p.id}).${targetClause} Check if I am logged in: if logged out, leave the ` +
                    `Browser pane on the login screen, call record_web_auth(status="login_required", ...), and wait for ` +
                    `me to log in; if already logged in, extract detected_account and detected_org_or_project, capture a ` +
                    `16:9 screenshot, call record_web_auth(status="confirm_account", ...), and ask me to confirm whether ` +
                    `that account is correct before moving on to the demo.`,
                  `Browser launch & login check sent to ${agentName} chat.`,
                )
              }
            >
              {authStatus === "unchecked" ? "Launch Browser & Check Login" : "Re-check Session"}
            </Button>

            <Button
              type="button"
              size="sm"
              variant="secondary"
              busy={authBusy}
              icon={<ArrowLeftRight className="size-3.5" aria-hidden="true" />}
              onClick={() => (capturedCount > 0 ? setSwitchDialogOpen(true) : void executeSwitchAccount(false))}
            >
              Switch Account / Log Out…
            </Button>
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-200 px-3.5 py-3 dark:border-zinc-800">
        <div className="space-y-0.5">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Camera className="size-4 text-brand-600" aria-hidden="true" />
            Captured Browser Frames ({capturedCount}/{stepsCount} steps)
          </div>
          <p className="text-xs text-zinc-500">
            {stepsCount > 0
              ? "The built-in browser runs each step live and captures crisp 1080p before, during, and result frames."
              : "Step frames will appear here once step segments are written into your script."}
          </p>
        </div>
        {stepsCount > 0 &&
          (inHost ? (
            <Button
              type="button"
              size="sm"
              variant="primary"
              icon={<Sparkles className="size-3.5" aria-hidden="true" />}
              onClick={() =>
                void sendHostPrompt(
                  `Execute the web steps for demo project "${p.name}" (${p.id}) in ${browserRunnerDesc} ` +
                    `(verifying the active browser session first if needed) and save before/during/result ` +
                    `screenshots with record_step_frames (using path or image_b64).`,
                  `Step capture instruction sent to ${agentName} chat.`,
                )
              }
            >
              Capture Steps in Browser
            </Button>
          ) : (
            <span className="text-xs text-zinc-500">Ask {agentName} in chat to capture web steps.</span>
          ))}
      </div>

      <ConfirmDialog
        open={switchDialogOpen}
        title="Switch browser account"
        body={
          targetInput.trim()
            ? `Switch the built-in Browser session to "${targetInput.trim()}" for ${p.base_url || "this site"}?`
            : `Log out or switch the active account in the built-in Browser pane for ${p.base_url || "this site"}?`
        }
        confirmLabel="Switch Account"
        cancelLabel="Cancel"
        checkboxLabel={`Also clear captured step frames (${capturedCount} step(s)) so screenshots from different accounts aren't mixed`}
        defaultChecked={true}
        danger={false}
        busy={authBusy}
        onCancel={() => setSwitchDialogOpen(false)}
        onConfirm={(clearFrames) => {
          setSwitchDialogOpen(false);
          void executeSwitchAccount(clearFrames);
        }}
      />
    </section>
  );
}

function StepActions({
  n,
  s,
  pid,
  onSaved,
  onPreviewImage,
  onEditFrame,
}: {
  n: number;
  s: Segment;
  pid: string;
  onSaved: (p: Project) => void;
  onPreviewImage: (src: string, caption: string) => void;
  onEditFrame: (frame: StepFrame) => void;
}) {
  const [acts, setActs] = useState<Action[]>(s.actions);
  const [dirty, setDirty] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => {
    if (!dirty) setActs(s.actions);
  }, [s.actions, dirty]);

  const change = (next: Action[]) => {
    setActs(next);
    setDirty(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      onSaved(await api.patchSegment(pid, s.id, { actions: next }));
      setDirty(false);
    }, 650);
  };
  const upd = (i: number, b: Partial<Action>) =>
    change(acts.map((a, j) => (j === i ? { ...a, ...b, ...(b.selector !== undefined ? { target: b.selector } : {}) } : a)));
  const frames = s.frames ?? [];

  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-zinc-100 px-4 py-2.5 dark:border-zinc-800">
        <Badge tone="amber">Step {n + 1}</Badge>
        <span className="text-sm font-medium">{s.title || "Untitled step"}</span>
        {frames.length > 0 ? (
          <Badge tone="green">
            <CheckCircle2 className="size-3" aria-hidden="true" /> {frames.length} frame{frames.length === 1 ? "" : "s"}
          </Badge>
        ) : (
          <Badge>Awaiting capture</Badge>
        )}
        {dirty && <span className="text-xs text-zinc-400">saving…</span>}
      </div>

      <div className="space-y-4 p-4">
        <p className="text-xs italic text-zinc-500">“{s.narration || "No narration"}”</p>

        <div className="space-y-2">
          {acts.length === 0 && <p className="text-xs text-zinc-500">No actions specified yet.</p>}
          {acts.map((a, i) => {
            const meta = OPS.find((o) => o.op === a.op) ?? OPS[1];
            return (
              <div
                key={i}
                className="flex flex-wrap items-center gap-1.5 rounded-xl border border-zinc-200 p-2 dark:border-zinc-800"
              >
                <span className="w-4 text-center text-xs text-zinc-400">{i + 1}</span>
                <select
                  aria-label={`Step ${n + 1} action ${i + 1} type`}
                  className="input !w-28 !py-1 text-xs"
                  value={a.op}
                  onChange={(e) => upd(i, { op: e.target.value as ActionOp })}
                >
                  {OPS.map((o) => <option key={o.op} value={o.op}>{o.label}</option>)}
                </select>
                {meta.needs.includes("selector") && (
                  <input
                    aria-label={`Step ${n + 1} action ${i + 1} target`}
                    className="input !w-auto min-w-36 flex-1 !py-1 font-mono text-xs"
                    value={a.selector || a.target || ""}
                    placeholder="Target button / element"
                    onChange={(e) => upd(i, { selector: e.target.value })}
                  />
                )}
                {meta.needs.includes("value") && (
                  <input
                    aria-label={`Step ${n + 1} action ${i + 1} value`}
                    className="input !w-auto min-w-28 flex-1 !py-1 text-xs"
                    value={a.value}
                    placeholder={meta.valueHint}
                    onChange={(e) => upd(i, { value: e.target.value })}
                  />
                )}
                {meta.needs.includes("seconds") && (
                  <input
                    aria-label={`Step ${n + 1} action ${i + 1} seconds`}
                    className="input !w-16 !py-1 text-xs"
                    type="number"
                    min={0}
                    value={a.seconds || ""}
                    placeholder="secs"
                    onChange={(e) => upd(i, { seconds: Number(e.target.value) })}
                  />
                )}
                {(a.op === "wait_for" || a.op === "wait") && (
                  <button
                    type="button"
                    aria-label="Fast-forward this wait behind a banner"
                    aria-pressed={a.ff}
                    title="Fast-forward this wait behind a banner"
                    onClick={() => upd(i, { ff: !a.ff })}
                    className={`rounded-lg p-1.5 ${a.ff ? "bg-brand-600 text-white" : "text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800"}`}
                  >
                    <FastForward className="size-3.5" aria-hidden="true" />
                  </button>
                )}
                <div className="flex">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    aria-label={`Move action ${i + 1} up`}
                    disabled={i === 0}
                    onClick={() => {
                      const x = [...acts];
                      [x[i - 1], x[i]] = [x[i], x[i - 1]];
                      change(x);
                    }}
                  >
                    <ArrowUp className="size-3.5" aria-hidden="true" />
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    aria-label={`Move action ${i + 1} down`}
                    disabled={i === acts.length - 1}
                    onClick={() => {
                      const x = [...acts];
                      [x[i + 1], x[i]] = [x[i], x[i + 1]];
                      change(x);
                    }}
                  >
                    <ArrowDown className="size-3.5" aria-hidden="true" />
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    aria-label={`Delete action ${i + 1}`}
                    onClick={() => change(acts.filter((_, j) => j !== i))}
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                  </Button>
                </div>
              </div>
            );
          })}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            icon={<Plus className="size-3.5" aria-hidden="true" />}
            onClick={() => change([...acts, newAction()])}
          >
            Add action
          </Button>
        </div>

        {frames.length > 0 && (
          <div className="grid gap-2 sm:grid-cols-3">
            {frames.map((f) => {
              const src = frameUrl(pid, f.file);
              const caption = f.caption || f.ff_what || `${s.title || `Step ${n + 1}`} (${f.phase})`;
              const tone = f.phase === "result" ? "green" : f.phase === "ff" ? "amber" : "blue";
              const weightVal = typeof f.weight === "number" ? f.weight : 1.0;
              return (
                <div
                  key={f.id}
                  className="group relative overflow-hidden rounded-xl border border-zinc-200 dark:border-zinc-800"
                >
                  <button
                    type="button"
                    onClick={() => onPreviewImage(src, caption)}
                    className="block w-full text-left"
                  >
                    <img
                      src={src}
                      alt={f.caption || f.phase}
                      className="aspect-video w-full object-cover transition group-hover:scale-[1.02]"
                    />
                  </button>
                  <div className="flex items-center justify-between gap-1 bg-zinc-50 px-2.5 py-1 text-xs dark:bg-zinc-900">
                    <div className="flex min-w-0 items-center gap-1">
                      <Badge tone={tone}>{f.phase}</Badge>
                      {f.highlight ? (
                        <Badge tone="green">HL</Badge>
                      ) : f.phase !== "ff" ? (
                        <Badge tone="amber" title="Add a highlight box around the narrated option or output">No HL</Badge>
                      ) : null}
                      {(f.live_entry || f.clip) && (
                        <Badge tone="violet">{f.clip ? "Clip" : f.live_entry?.kind || "Live"}</Badge>
                      )}
                      {Math.abs(weightVal - 1.0) >= 0.05 && (
                        <span className="rounded bg-zinc-200 px-1 py-0.2 text-[10px] font-medium tabular-nums text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                          {weightVal.toFixed(1)}×
                        </span>
                      )}
                      <span className="truncate text-zinc-500">{f.caption || f.ff_what || f.file}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => onEditFrame(f)}
                      title="Edit frame phase, weight, or spotlight highlight"
                      aria-label={`Edit frame ${f.caption || f.phase}`}
                      className="shrink-0 rounded p-1 text-zinc-500 hover:bg-zinc-200/70 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-zinc-100"
                    >
                      <Pencil className="size-3" aria-hidden="true" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

function EditFrameModal({
  pid,
  target,
  onClose,
  onSaved,
  onError,
}: {
  pid: string;
  target: { segId: string; stepTitle: string; frame: StepFrame } | null;
  onClose: () => void;
  onSaved: (p: Project) => void;
  onError: (msg: string) => void;
}) {
  const dlgRef = useRef<HTMLDialogElement | null>(null);
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);

  const [phase, setPhase] = useState<StepFrame["phase"]>("during");
  const [weight, setWeight] = useState<number>(1.0);
  const [caption, setCaption] = useState("");
  const [ffWhat, setFfWhat] = useState("");
  const [ffElapsed, setFfElapsed] = useState<number>(20);
  const [hl, setHl] = useState<HighlightBox | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const dlg = dlgRef.current;
    if (!dlg) return;
    if (target) {
      setPhase(target.frame.phase);
      setWeight(typeof target.frame.weight === "number" ? target.frame.weight : 1.0);
      setCaption(target.frame.caption || "");
      setFfWhat(target.frame.ff_what || "");
      setFfElapsed(target.frame.ff_elapsed || 20);
      setHl(target.frame.highlight ? { ...target.frame.highlight } : null);
      if (!dlg.open) dlg.showModal();
    } else if (dlg.open) {
      dlg.close();
    }
  }, [target]);

  const toNorm = (e: React.PointerEvent<HTMLDivElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0 || rect.height <= 0) return null;
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    return { x, y };
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target) return;
    setBusy(true);
    try {
      const updated = await api.patchStepFrame(pid, target.segId, target.frame.id, {
        phase,
        weight: Math.max(0.1, Number(weight) || 1.0),
        caption: caption.trim(),
        ff_what: phase === "ff" ? ffWhat.trim() : ffWhat.trim(),
        ff_elapsed: phase === "ff" ? Math.max(0, Number(ffElapsed) || 0) : Number(ffElapsed) || 0,
        highlight: hl,
      });
      onSaved(updated);
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!target) return;
    setBusy(true);
    try {
      const updated = await api.deleteStepFrame(pid, target.segId, target.frame.id);
      onSaved(updated);
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dlgRef}
      aria-label="Edit step frame"
      onClose={onClose}
      onClick={(e) => {
        if (!busy && e.target === dlgRef.current) onClose();
      }}
      className="m-auto w-[calc(100%-2rem)] max-w-2xl rounded-2xl border border-zinc-200 bg-white p-0 text-zinc-900 shadow-2xl backdrop:bg-black/60 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-100"
    >
      {target && (
        <form onSubmit={handleSave} className="space-y-4 p-5">
          <div className="flex items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold">Edit Step Frame · {target.stepTitle}</h2>
              <p className="text-xs text-zinc-500">Drag across the preview below to set or adjust a spotlight callout box.</p>
            </div>
            <button type="button" onClick={onClose} className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800">
              <X className="size-4" />
            </button>
          </div>

          <div
            ref={canvasRef}
            onPointerDown={(e) => {
              const pt = toNorm(e);
              if (!pt) return;
              dragStartRef.current = pt;
              setHl({ x: pt.x, y: pt.y, w: 0.04, h: 0.04, label: hl?.label || caption || "" });
            }}
            onPointerMove={(e) => {
              if (!dragStartRef.current) return;
              const pt = toNorm(e);
              if (!pt) return;
              const x = Math.min(dragStartRef.current.x, pt.x);
              const y = Math.min(dragStartRef.current.y, pt.y);
              const w = Math.max(0.03, Math.abs(pt.x - dragStartRef.current.x));
              const h = Math.max(0.03, Math.abs(pt.y - dragStartRef.current.y));
              setHl((prev) => ({ x: Number(x.toFixed(3)), y: Number(y.toFixed(3)), w: Number(w.toFixed(3)), h: Number(h.toFixed(3)), label: prev?.label || "" }));
            }}
            onPointerUp={() => {
              dragStartRef.current = null;
            }}
            className="relative cursor-crosshair select-none overflow-hidden rounded-xl border border-zinc-200 bg-black dark:border-zinc-700"
          >
            <img
              src={frameUrl(pid, target.frame.file)}
              alt={target.frame.caption || target.frame.phase}
              draggable={false}
              className="aspect-video w-full object-contain"
            />
            {hl && (
              <div
                style={{
                  left: `${hl.x * 100}%`,
                  top: `${hl.y * 100}%`,
                  width: `${hl.w * 100}%`,
                  height: `${hl.h * 100}%`,
                }}
                className="pointer-events-none absolute rounded-md border-2 border-brand-500 bg-brand-500/15 ring-2 ring-amber-400/70"
              >
                {hl.label && (
                  <span className="absolute -top-5 left-0 truncate rounded bg-brand-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                    {hl.label}
                  </span>
                )}
              </div>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Phase">
              <select className="input text-xs" value={phase} onChange={(e) => setPhase(e.target.value as StepFrame["phase"])}>
                <option value="before">before (narration)</option>
                <option value="during">during (narration)</option>
                <option value="ff">ff (silent fast-forward)</option>
                <option value="result">result (after narration)</option>
              </select>
            </Field>
            <Field label={`Timing weight (${weight.toFixed(1)}×)`}>
              <input
                type="range"
                min={0.1}
                max={3.0}
                step={0.1}
                value={weight}
                onChange={(e) => setWeight(Number(e.target.value))}
                className="mt-2 w-full"
              />
            </Field>
            <Field label="Caption">
              <input className="input text-xs" value={caption} onChange={(e) => setCaption(e.target.value)} placeholder="Visible screen description" />
            </Field>
          </div>

          {phase === "ff" && (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Fast-forward banner label">
                <input className="input text-xs" value={ffWhat} onChange={(e) => setFfWhat(e.target.value)} placeholder="Running evaluation suite…" />
              </Field>
              <Field label="Simulated elapsed seconds">
                <input type="number" min={0} className="input text-xs" value={ffElapsed} onChange={(e) => setFfElapsed(Number(e.target.value))} />
              </Field>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <div className="min-w-0 flex-1">
              <Field label="Spotlight callout label (optional)">
                <input
                  className="input text-xs"
                  value={hl?.label || ""}
                  disabled={!hl}
                  onChange={(e) => hl && setHl({ ...hl, label: e.target.value })}
                  placeholder={hl ? "e.g. Deploy endpoint button" : "Drag on preview to draw spotlight"}
                />
              </Field>
            </div>
            {hl && (
              <Button type="button" size="sm" variant="ghost" className="mt-4" onClick={() => setHl(null)}>
                Clear Spotlight
              </Button>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-200 pt-3 dark:border-zinc-800">
            <Button type="button" size="sm" variant="danger" busy={busy} icon={<Trash2 className="size-3.5" />} onClick={handleDelete}>
              Delete Frame
            </Button>
            <div className="flex gap-2">
              <Button type="button" size="sm" variant="secondary" disabled={busy} onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" size="sm" variant="primary" busy={busy}>
                Save Frame
              </Button>
            </div>
          </div>
        </form>
      )}
    </dialog>
  );
}
