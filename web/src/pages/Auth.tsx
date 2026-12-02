import {
  CheckCircle2,
  Cloud,
  Eye,
  EyeOff,
  FileJson,
  KeyRound,
  Lock,
  RefreshCw,
  ShieldCheck,
  Terminal,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";
import {
  api,
  credentialProviderLabel,
  type ApiKey,
  type AuthMode,
  type AuthProvider,
  type GcpAdcStatus,
  type Settings,
} from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Alert, Badge, Button, Field } from "../components/ui";

const GCP_LOCATIONS = [
  "global",
  "us",
  "eu",
  "us-central1",
  "us-east4",
  "europe-west4",
  "asia-northeast1",
];

export default function Auth({
  settings,
  onChange,
}: {
  settings: Settings | null;
  onChange: (s: Settings) => void;
}) {
  const [s, setS] = useState<Settings | null>(settings);
  const [provider, setProvider] = useState<AuthProvider>("aistudio");
  const [adcStatus, setAdcStatus] = useState<GcpAdcStatus | null>(null);
  const [loadingAdc, setLoadingAdc] = useState(false);

  // AI Studio form state
  const [keyLabel, setKeyLabel] = useState("");
  const [secret, setSecret] = useState("");
  const [showKey, setShowKey] = useState(false);

  // Google Cloud Agent Platform form state
  const [agpMode, setAgpMode] = useState<Exclude<AuthMode, "api_key">>("adc");
  const [agpLabel, setAgpLabel] = useState("");
  const [projectId, setProjectId] = useState("");
  const [location, setLocation] = useState("global");
  const [quotaProjectId, setQuotaProjectId] = useState("");
  const [saJson, setSaJson] = useState("");
  const [saFilename, setSaFilename] = useState("");
  const [expressKey, setExpressKey] = useState("");
  const [showExpressKey, setShowExpressKey] = useState(false);

  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ tone: "red" | "blue"; text: string } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ApiKey | null>(null);

  const refreshAdc = async () => {
    setLoadingAdc(true);
    try {
      const st = await api.adcStatus();
      setAdcStatus(st);
      if (st.default_project) {
        setProjectId((prev) => prev || st.default_project);
      }
    } catch {
      /* ignore */
    } finally {
      setLoadingAdc(false);
    }
  };

  useEffect(() => {
    api
      .settings()
      .then((loaded) => {
        setS(loaded);
        onChange(loaded);
        if (loaded.active_provider === "agent_platform") {
          setProvider("agent_platform");
        }
      })
      .catch(() => {});
    refreshAdc().catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (settings) setS(settings);
  }, [settings]);

  const updateSettings = (next: Settings) => {
    setS(next);
    onChange(next);
  };

  const run = async (name: string, fn: () => Promise<void>) => {
    setBusy(name);
    setMsg(null);
    try {
      await fn();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
    }
  };

  const handleAddAiStudioKey = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!secret.trim()) return;
    await run("add-aistudio", async () => {
      const label = keyLabel.trim() || "AI Studio Key";
      const res = await api.addKey(label, secret.trim());
      updateSettings(res.settings);
      setKeyLabel("");
      setSecret("");
      setShowKey(false);
      setMsg({
        tone: "blue",
        text: `Verified & saved "${res.key.name}" to OS keychain (${res.custom_voices} custom voice${res.custom_voices === 1 ? "" : "s"} found).`,
      });
    });
  };

  const handleSaFilePick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const raw = await file.text();
      setSaJson(raw);
      setSaFilename(file.name);
      try {
        const parsed = JSON.parse(raw) as { project_id?: string };
        if (parsed.project_id && !projectId.trim()) {
          setProjectId(parsed.project_id);
        }
      } catch {
        /* server validates JSON on submit */
      }
    } catch (err) {
      setMsg({ tone: "red", text: (err as Error).message });
    }
  };

  const handleAddAgentPlatform = async (e: React.FormEvent) => {
    e.preventDefault();
    await run("add-agp", async () => {
      const cleanProj = projectId.trim();
      const cleanLoc = location.trim() || "global";
      const defaultName =
        agpMode === "adc"
          ? `Agent Platform (${cleanProj || "ADC"})`
          : agpMode === "service_account"
            ? `Agent Platform SA (${cleanProj || "GCP"})`
            : `Agent Platform Key${cleanProj ? ` (${cleanProj})` : ""}`;

      const res = await api.addCredential({
        name: agpLabel.trim() || defaultName,
        provider: "agent_platform",
        auth_mode: agpMode,
        project_id: cleanProj,
        location: cleanLoc,
        quota_project_id: quotaProjectId.trim(),
        service_account_json: agpMode === "service_account" ? saJson.trim() : "",
        key: agpMode === "express_key" ? expressKey.trim() : "",
      });
      updateSettings(res.settings);
      setAgpLabel("");
      setSaJson("");
      setSaFilename("");
      setExpressKey("");
      setShowExpressKey(false);
      setMsg({
        tone: "blue",
        text: `Verified & connected "${res.key.name}" (${res.custom_voices} custom, ${res.standard_voices ?? 0} standard voices available).`,
      });
    });
  };

  if (!s) return null;

  const aiStudioCount = s.keys.filter((k) => (k.provider || "aistudio") === "aistudio").length;
  const agpCount = s.keys.filter((k) => k.provider === "agent_platform").length;

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Authentication</h1>
        <p className="mt-0.5 text-xs text-zinc-500">
          Connect Google AI Studio or Google Cloud Agent Platform for Gemini 3.8 Flash TTS narration, custom voice replication, and Voice Design.
        </p>
      </div>

      {msg && (
        <div role="status" aria-live="polite">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}

      {s.key_source === "env" && (
        <Alert tone="blue">
          <code>$GEMINI_API_KEY</code> is set in the environment and overrides saved AI Studio keychain keys.
        </Alert>
      )}
      {s.key_source === "env_agent_platform" && (
        <Alert tone="blue">
          <code>$GOOGLE_GENAI_USE_VERTEXAI</code> and <code>$GOOGLE_CLOUD_PROJECT</code> are active in the environment for Agent Platform ADC.
        </Alert>
      )}

      {/* Saved Connections Across Both Providers */}
      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <KeyRound className="size-4 text-brand-600" /> Saved Credentials &amp; Connections ({s.keys.length})
          </h2>
          <span className="inline-flex items-center gap-1.5 text-xs text-zinc-500">
            <Lock className="size-3.5" /> Secrets stored in OS Keychain · Never sent to chat
          </span>
        </div>

        <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {!s.keys.length && (
            <div className="p-4 text-xs text-zinc-500">
              No credentials saved yet. Choose <strong>AI Studio</strong> or <strong>Google Cloud Agent Platform</strong> below to connect.
            </div>
          )}
          {s.keys.map((k) => {
            const usedCount = s.profiles.filter((v) => v.key_id === k.id).length;
            const isAgp = k.provider === "agent_platform";
            return (
              <div key={k.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium">{k.name}</span>
                    <Badge tone={isAgp ? "blue" : "violet"}>{credentialProviderLabel(k)}</Badge>
                  </div>
                  <div className="truncate font-mono text-xs text-zinc-500">
                    {isAgp ? (
                      <>
                        {k.project_id ? `project=${k.project_id}` : "express"} · location={k.location || "global"}
                        {k.service_account_email ? ` · ${k.service_account_email}` : ""}
                        {k.auth_mode === "express_key" && k.hint ? ` · ••••${k.hint}` : ""}
                      </>
                    ) : (
                      <>••••••••{k.hint}</>
                    )}{" "}
                    · {usedCount} voice{usedCount === 1 ? "" : "s"}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    busy={busy === `verify:${k.id}`}
                    icon={<ShieldCheck className="size-3.5" />}
                    onClick={() =>
                      run(`verify:${k.id}`, async () => {
                        const r = await api.verifyKey(k.id);
                        setMsg({
                          tone: "blue",
                          text: `Verified "${k.name}" (${r.custom_voices} custom, ${r.standard_voices} standard voices).`,
                        });
                      })
                    }
                  >
                    Verify
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="danger"
                    disabled={usedCount > 0}
                    title={usedCount > 0 ? "Delete voices using this credential in Voice Lab first" : "Remove credential"}
                    icon={<Trash2 className="size-3.5" />}
                    onClick={() => setDeleteTarget(k)}
                  >
                    Delete
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Parent Provider Selector: AI Studio vs Google Cloud Agent Platform */}
      <fieldset className="space-y-2">
        <legend className="text-xs font-semibold">Add Connection — Select Provider</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          <label
            htmlFor="auth-provider-aistudio"
            className={`flex cursor-pointer items-start gap-3 rounded-xl border p-4 transition ${
              provider === "aistudio"
                ? "border-brand-500 bg-brand-50/40 dark:bg-brand-700/15"
                : "border-zinc-200 bg-white hover:border-brand-500/60 dark:border-zinc-800 dark:bg-zinc-900"
            }`}
          >
            <input
              type="radio"
              id="auth-provider-aistudio"
              name="auth_provider"
              value="aistudio"
              checked={provider === "aistudio"}
              onChange={() => setProvider("aistudio")}
              className="mt-0.5 size-4 shrink-0"
            />
            <span className="space-y-1">
              <span className="flex items-center gap-2">
                <span className="text-sm font-semibold">Google AI Studio</span>
                <Badge tone={aiStudioCount > 0 ? "green" : "zinc"}>
                  {aiStudioCount > 0 ? `${aiStudioCount} Saved` : "API Key"}
                </Badge>
              </span>
              <span className="block text-xs text-zinc-500">
                Gemini API keys paired directly with your AI Studio custom and catalog voices.
              </span>
            </span>
          </label>

          <label
            htmlFor="auth-provider-agp"
            className={`flex cursor-pointer items-start gap-3 rounded-xl border p-4 transition ${
              provider === "agent_platform"
                ? "border-brand-500 bg-brand-50/40 dark:bg-brand-700/15"
                : "border-zinc-200 bg-white hover:border-brand-500/60 dark:border-zinc-800 dark:bg-zinc-900"
            }`}
          >
            <input
              type="radio"
              id="auth-provider-agp"
              name="auth_provider"
              value="agent_platform"
              checked={provider === "agent_platform"}
              onChange={() => setProvider("agent_platform")}
              className="mt-0.5 size-4 shrink-0"
            />
            <span className="space-y-1">
              <span className="flex items-center gap-2">
                <span className="text-sm font-semibold">Google Cloud Agent Platform</span>
                <Badge tone={agpCount > 0 ? "green" : "blue"}>
                  {agpCount > 0 ? `${agpCount} Saved` : "ADC · IAM · Key"}
                </Badge>
              </span>
              <span className="block text-xs text-zinc-500">
                Enterprise Google Cloud project via Application Default Credentials, Service Account JSON, or API key.
              </span>
            </span>
          </label>
        </div>
      </fieldset>

      {provider === "aistudio" ? (
        <form
          method="post"
          aria-labelledby="add-aistudio-heading"
          onSubmit={handleAddAiStudioKey}
          className="card space-y-3 p-4 sm:p-5"
        >
          <h2 id="add-aistudio-heading" className="text-sm font-semibold">
            Add AI Studio API Key
          </h2>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Connection label">
              <input
                name="aistudio_label"
                className="input"
                value={keyLabel}
                onChange={(e) => setKeyLabel(e.target.value)}
                placeholder="e.g. Production AI Studio"
              />
            </Field>
            <Field
              label="Gemini API key *"
              className="sm:col-span-2"
              hint={
                <>
                  Create a key at{" "}
                  <a
                    href="https://aistudio.google.com/apikey"
                    target="_blank"
                    rel="noreferrer"
                    className="underline"
                  >
                    aistudio.google.com/apikey
                  </a>
                  .
                </>
              }
            >
              <div className="flex gap-2">
                <input
                  name="aistudio_api_key"
                  className="input font-mono"
                  type={showKey ? "text" : "password"}
                  required
                  autoComplete="off"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={secret}
                  onChange={(e) => setSecret(e.target.value)}
                  placeholder="AIza…"
                />
                <Button
                  type="button"
                  variant="secondary"
                  aria-pressed={showKey}
                  onClick={() => setShowKey((v) => !v)}
                  icon={showKey ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                >
                  {showKey ? "Hide" : "Show"}
                </Button>
              </div>
            </Field>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <span className="text-xs text-zinc-500">
              Only the connection label and last four characters appear after saving.
            </span>
            <Button
              type="submit"
              variant="primary"
              busy={busy === "add-aistudio"}
              icon={<CheckCircle2 className="size-4" />}
            >
              Verify &amp; Save to Keychain
            </Button>
          </div>
        </form>
      ) : (
        <form
          method="post"
          aria-labelledby="add-agp-heading"
          onSubmit={handleAddAgentPlatform}
          className="card space-y-4 p-4 sm:p-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 id="add-agp-heading" className="flex items-center gap-2 text-sm font-semibold">
                <Cloud className="size-4 text-brand-600" /> Connect Google Cloud Agent Platform
              </h2>
              <p className="text-xs text-zinc-500">
                Supports <code>gemini-3.8-flash-tts</code>, custom voice replication, Voice Design/Remix, and catalog voices on your Google Cloud project.
              </p>
            </div>
          </div>

          <fieldset className="space-y-2">
            <legend className="label">Credential method</legend>
            <div className="grid gap-2.5 sm:grid-cols-3">
              <label
                htmlFor="agp-mode-adc"
                className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-xs transition ${
                  agpMode === "adc"
                    ? "border-brand-500 bg-brand-50/40 dark:bg-brand-700/15"
                    : "border-zinc-200 hover:border-brand-500/60 dark:border-zinc-800"
                }`}
              >
                <input
                  type="radio"
                  id="agp-mode-adc"
                  name="agp_mode"
                  value="adc"
                  checked={agpMode === "adc"}
                  onChange={() => setAgpMode("adc")}
                  className="mt-0.5 size-3.5 shrink-0"
                />
                <span>
                  <span className="block font-semibold text-zinc-900 dark:text-zinc-100">
                    Application Default (ADC)
                  </span>
                  <span className="mt-0.5 block text-zinc-500">
                    Uses local <code>gcloud</code> ADC or Workload Identity.
                  </span>
                </span>
              </label>

              <label
                htmlFor="agp-mode-sa"
                className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-xs transition ${
                  agpMode === "service_account"
                    ? "border-brand-500 bg-brand-50/40 dark:bg-brand-700/15"
                    : "border-zinc-200 hover:border-brand-500/60 dark:border-zinc-800"
                }`}
              >
                <input
                  type="radio"
                  id="agp-mode-sa"
                  name="agp_mode"
                  value="service_account"
                  checked={agpMode === "service_account"}
                  onChange={() => setAgpMode("service_account")}
                  className="mt-0.5 size-3.5 shrink-0"
                />
                <span>
                  <span className="block font-semibold text-zinc-900 dark:text-zinc-100">
                    Service Account JSON
                  </span>
                  <span className="mt-0.5 block text-zinc-500">
                    Encrypted in OS keychain; zero CLI dependency.
                  </span>
                </span>
              </label>

              <label
                htmlFor="agp-mode-express"
                className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-xs transition ${
                  agpMode === "express_key"
                    ? "border-brand-500 bg-brand-50/40 dark:bg-brand-700/15"
                    : "border-zinc-200 hover:border-brand-500/60 dark:border-zinc-800"
                }`}
              >
                <input
                  type="radio"
                  id="agp-mode-express"
                  name="agp_mode"
                  value="express_key"
                  checked={agpMode === "express_key"}
                  onChange={() => setAgpMode("express_key")}
                  className="mt-0.5 size-3.5 shrink-0"
                />
                <span>
                  <span className="block font-semibold text-zinc-900 dark:text-zinc-100">
                    Agent Platform API Key
                  </span>
                  <span className="mt-0.5 block text-zinc-500">
                    Express Mode or Cloud API key in OS keychain.
                  </span>
                </span>
              </label>
            </div>
          </fieldset>

          {agpMode === "adc" && adcStatus && (
            <div
              role="status"
              className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3.5 py-2.5 text-xs ${
                adcStatus.available
                  ? "border-emerald-200 bg-emerald-50/70 text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200"
                  : "border-amber-200 bg-amber-50/70 text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200"
              }`}
            >
              <div className="flex items-center gap-2">
                <Terminal className="size-4 shrink-0" />
                {adcStatus.available ? (
                  <span>
                    <strong>ADC detected</strong> ({adcStatus.credential_type || "credentials"}
                    {adcStatus.account_hint ? ` · ${adcStatus.account_hint}` : ""}). Quota header{" "}
                    <code>x-goog-user-project</code> binds automatically to your chosen project.
                  </span>
                ) : (
                  <span>
                    <strong>ADC not detected yet.</strong> Run{" "}
                    <code>gcloud auth application-default login</code> in a terminal, then click Refresh.
                  </span>
                )}
              </div>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                busy={loadingAdc}
                onClick={() => refreshAdc()}
                icon={<RefreshCw className="size-3.5" />}
              >
                Refresh ADC
              </Button>
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Connection label">
              <input
                name="agp_label"
                className="input"
                value={agpLabel}
                onChange={(e) => setAgpLabel(e.target.value)}
                placeholder="e.g. Enterprise Agent Platform"
              />
            </Field>

            <Field
              label={agpMode === "express_key" ? "Google Cloud project ID (optional)" : "Google Cloud project ID *"}
              hint="Target project with aiplatform.googleapis.com enabled."
            >
              <input
                name="agp_project_id"
                className="input font-mono"
                required={agpMode !== "express_key"}
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                list="gcp-projects-list"
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                placeholder="my-gcp-project-id"
              />
              <datalist id="gcp-projects-list">
                {(adcStatus?.gcloud_projects ?? []).map((p) => (
                  <option key={p} value={p} />
                ))}
              </datalist>
            </Field>

            <Field
              label="Location"
              hint="Custom voices (voice_…) resolve via global."
            >
              <input
                name="agp_location"
                className="input font-mono"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                list="gcp-locations-list"
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="global"
              />
              <datalist id="gcp-locations-list">
                {GCP_LOCATIONS.map((loc) => (
                  <option key={loc} value={loc} />
                ))}
              </datalist>
            </Field>
          </div>

          {agpMode === "adc" && (
            <Field
              label="Quota / billing project override (optional)"
              hint="Defaults to the Google Cloud project ID above so user ADC credentials work without extra CLI flags."
            >
              <input
                name="agp_quota_project"
                className="input font-mono"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={quotaProjectId}
                onChange={(e) => setQuotaProjectId(e.target.value)}
                placeholder={projectId.trim() || "Same as project ID"}
              />
            </Field>
          )}

          {agpMode === "service_account" && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="label !mb-0">Service Account JSON key *</span>
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-2.5 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800">
                  <FileJson className="size-3.5" />
                  {saFilename ? `Loaded: ${saFilename}` : "Load .json file…"}
                  <input
                    type="file"
                    accept=".json,application/json"
                    className="visually-hidden"
                    onChange={handleSaFilePick}
                  />
                </label>
              </div>
              <textarea
                name="agp_sa_json"
                aria-label="Service Account JSON key"
                className="input min-h-28 font-mono text-xs"
                required
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={saJson}
                onChange={(e) => setSaJson(e.target.value)}
                placeholder='{"type": "service_account", "project_id": "...", "private_key": "...", "client_email": "..."}'
              />
              <p className="text-xs text-zinc-500">
                Validated locally and saved directly to your OS keychain. Only <code>client_email</code> and{" "}
                <code>project_id</code> are shown after saving.
              </p>
            </div>
          )}

          {agpMode === "express_key" && (
            <Field
              label="Agent Platform API key *"
              hint="Express Mode or Google Cloud API key authorized for Agent Platform endpoints."
            >
              <div className="flex gap-2">
                <input
                  name="agp_express_key"
                  className="input font-mono"
                  type={showExpressKey ? "text" : "password"}
                  required
                  autoComplete="off"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={expressKey}
                  onChange={(e) => setExpressKey(e.target.value)}
                  placeholder="AQ.… or AIza…"
                />
                <Button
                  type="button"
                  variant="secondary"
                  aria-pressed={showExpressKey}
                  onClick={() => setShowExpressKey((v) => !v)}
                  icon={showExpressKey ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                >
                  {showExpressKey ? "Hide" : "Show"}
                </Button>
              </div>
            </Field>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <span className="text-xs text-zinc-500">
              Verifies Voices API access on Agent Platform before saving.
            </span>
            <Button
              type="submit"
              variant="primary"
              busy={busy === "add-agp"}
              icon={<CheckCircle2 className="size-4" />}
            >
              Verify &amp; Save Connection
            </Button>
          </div>
        </form>
      )}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Remove saved credential"
        body={`Remove "${deleteTarget?.name || ""}" from Voice Demo Studio and your OS keychain?`}
        confirmLabel="Remove Credential"
        busy={busy === "delete-key"}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (!deleteTarget) return;
          const id = deleteTarget.id;
          run("delete-key", async () => {
            updateSettings(await api.deleteKey(id));
            setDeleteTarget(null);
            setMsg({ tone: "blue", text: "Credential removed." });
          });
        }}
      />
    </div>
  );
}
