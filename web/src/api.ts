import { App as McpExtApp, applyDocumentTheme, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";

export type Scenario = "slides" | "website" | "terminal" | "hybrid";
export type WebCaptureMode = "" | "live_video" | "screenshots";
export type LiveEntryKind = "type" | "select" | "click" | "hover" | "scroll";
export type Resolution = "1080p" | "4k";
export type SegType = "card" | "slide" | "step" | "terminal";
export type ActionOp =
  | "goto" | "click" | "fill" | "press" | "hover" | "scroll" | "wait" | "wait_for" | "highlight" | "unhighlight" | "verify";

export interface DemolabEmbedConfig {
  mode: "mcp-app";
  apiBase: string;
  ipcToken: string;
  initialRoute?: string;
}

declare global {
  interface Window {
    __DEMOLAB_EMBED__?: DemolabEmbedConfig;
    sidecar?: {
      conversationId?: string | null;
      agent?: {
        sendMessage: (message: string, convId?: string) => Promise<unknown>;
        startConversation: (message: string, title?: string) => Promise<unknown>;
      };
    };
  }
}

// Capture Antigravity Sidecar token on initial load so SPA route transitions keep authenticating requests.
const SIDECAR_TOKEN_KEY = "demolab_sidecar_token";
function resolveSidecarToken(): string {
  if (typeof window === "undefined" || isMcpAppHost()) return "";
  const fromUrl = new URLSearchParams(window.location.search).get("token") || "";
  if (fromUrl) {
    try { sessionStorage.setItem(SIDECAR_TOKEN_KEY, fromUrl); } catch { /* ignore */ }
    return fromUrl;
  }
  try { return sessionStorage.getItem(SIDECAR_TOKEN_KEY) || ""; } catch { return ""; }
}
const INITIAL_SIDECAR_TOKEN = typeof window !== "undefined" && !window.__DEMOLAB_EMBED__ ? resolveSidecarToken() : "";

export function isMcpAppHost(): boolean {
  return typeof window !== "undefined" && window.__DEMOLAB_EMBED__?.mode === "mcp-app";
}

export function isAntigravitySidecarOnly(): boolean {
  if (typeof window === "undefined" || isMcpAppHost()) return false;
  if (window.sidecar?.agent) return true;
  const sp = new URLSearchParams(window.location.search);
  return Boolean(INITIAL_SIDECAR_TOKEN || sp.get("conversationId"));
}

/** True whenever Studio runs inside an embedded host (Antigravity Sidecar or Claude Desktop MCP App). */
export function inEmbeddedHost(): boolean {
  return isMcpAppHost() || isAntigravitySidecarOnly();
}

export const inAntigravitySidecar = inEmbeddedHost;

export function hostDisplayName(): string {
  return isMcpAppHost() ? "Claude Desktop" : "AGY Sidecar";
}

export function hostAgentName(): string {
  return isMcpAppHost() ? "Claude" : "Antigravity";
}

type RouteListener = (route: string) => void;
const routeListeners = new Set<RouteListener>();
export function onEmbeddedRouteChange(fn: RouteListener): () => void {
  routeListeners.add(fn);
  return () => {
    routeListeners.delete(fn);
  };
}

function routeFromArgsOrResult(obj: Record<string, unknown> | undefined | null): string {
  if (!obj) return "";
  if (typeof obj.route === "string" && obj.route.trim()) return obj.route.trim();
  const page = typeof obj.page === "string" ? obj.page.trim() : "";
  const pid = typeof obj.project_id === "string" ? obj.project_id.trim() : "";
  if (page === "setup" || page === "auth" || page === "voice-lab" || page === "templates" || page === "settings") {
    return `/${page}`;
  }
  if (pid) return `/projects/${pid}`;
  return "";
}

let mcpAppInstance: McpExtApp | null = null;
let mcpReadyPromise: Promise<void> | null = null;

if (typeof window !== "undefined" && window.__DEMOLAB_EMBED__?.mode === "mcp-app") {
  try {
    const app = new McpExtApp({ name: "Voice Demo Studio", version: "0.14.0" }, {}, { autoResize: true });
    app.ontoolinput = (params) => {
      const r = routeFromArgsOrResult(params?.arguments as Record<string, unknown> | undefined);
      if (r) routeListeners.forEach((fn) => fn(r));
    };
    app.ontoolresult = (result) => {
      const sc = (result as { structuredContent?: Record<string, unknown> } | undefined)?.structuredContent;
      const r = routeFromArgsOrResult(sc);
      if (r) routeListeners.forEach((fn) => fn(r));
    };
    app.onhostcontextchanged = (ctx) => {
      if (ctx.theme === "dark" || ctx.theme === "light") {
        applyDocumentTheme(ctx.theme);
        document.documentElement.classList.toggle("dark", ctx.theme === "dark");
      }
      if (ctx.styles?.variables) {
        applyHostStyleVariables(ctx.styles.variables);
      }
    };
    mcpAppInstance = app;
    mcpReadyPromise = app
      .connect()
      .then(() => {
        const ctx = app.getHostContext();
        if (ctx?.theme === "dark" || ctx?.theme === "light") {
          applyDocumentTheme(ctx.theme);
          document.documentElement.classList.toggle("dark", ctx.theme === "dark");
        }
        if (ctx?.styles?.variables) {
          applyHostStyleVariables(ctx.styles.variables);
        }
      })
      .catch(() => {});
  } catch {
    mcpAppInstance = null;
  }
}

function resolveApiUrl(url: string): string {
  if (isMcpAppHost() && window.__DEMOLAB_EMBED__?.apiBase && url.startsWith("/")) {
    return `${window.__DEMOLAB_EMBED__.apiBase.replace(/\/$/, "")}${url}`;
  }
  return url;
}

function withTokenQuery(url: string, includeIpcInQuery = false): string {
  const full = resolveApiUrl(url);
  if (isMcpAppHost()) {
    if (!includeIpcInQuery) return full;
    const ipc = window.__DEMOLAB_EMBED__?.ipcToken || "";
    if (!ipc) return full;
    const sep = full.includes("?") ? "&" : "?";
    return `${full}${sep}ipc_token=${encodeURIComponent(ipc)}`;
  }
  const token = resolveSidecarToken() || INITIAL_SIDECAR_TOKEN;
  if (!token) return full;
  const sep = full.includes("?") ? "&" : "?";
  return `${full}${sep}token=${encodeURIComponent(token)}`;
}

export async function sendToHostAgent(message: string): Promise<boolean> {
  if (isMcpAppHost() && mcpAppInstance) {
    try {
      if (mcpReadyPromise) await mcpReadyPromise;
      const res = await mcpAppInstance.sendMessage({
        role: "user",
        content: [{ type: "text", text: message }],
      });
      return !res?.isError;
    } catch {
      return false;
    }
  }
  if (!window.sidecar?.agent) return false;
  if (window.sidecar.conversationId) {
    await window.sidecar.agent.sendMessage(message, window.sidecar.conversationId);
  } else {
    await window.sidecar.agent.startConversation(message, "Voice Demo Studio");
  }
  return true;
}

export const sendToAntigravity = sendToHostAgent;

export interface Action {
  op: ActionOp;
  selector: string;
  target?: string;
  value: string;
  seconds: number;
  ff: boolean;
  what: string;
  label: string;
}

export interface HighlightBox {
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
}

export interface LiveEntry {
  kind: LiveEntryKind;
  text: string;
  option: string;
  target_box?: HighlightBox | null;
  cursor_from?: number[] | null;
}

export interface StepFrame {
  id: string;
  file: string;
  clip?: string;
  phase: "before" | "during" | "ff" | "result";
  caption: string;
  weight?: number;
  highlight: HighlightBox | null;
  zoom_to: HighlightBox | null;
  live_entry?: LiveEntry | null;
  ff_what: string;
  ff_elapsed: number;
}

export interface TerminalHighlight {
  lines: number[];
  pattern: string;
  label: string;
}

export interface TerminalBlock {
  command: string;
  output: string;
  prompt: string;
  cwd: string;
  window_title: string;
  lang: string;
  exit_code: number;
  type_command: boolean;
  highlights: TerminalHighlight[];
}

export interface LanguageSpec {
  code: string;
  iso639_2: string;
  name: string;
  native_name: string;
  thank_you_title: string;
  thank_you_sub: string;
}

export interface LocalizedScript {
  language: string;
  language_name: string;
  segments: Record<string, {
    segment_id: string;
    title: string;
    narration: string;
    after_narration: string;
  }>;
  thank_you_title: string;
  thank_you_sub: string;
  updated_at: number;
}

export interface Segment {
  id: string;
  type: SegType;
  title: string;
  kicker: string;
  sub: string;
  bullets: string[];
  slide: number | null;
  narration: string;
  actions: Action[];
  actions_at: "during" | "after";
  after_narration: string;
  frames: StepFrame[];
  terminal?: TerminalBlock | null;
  citations: string[];
  notes: string;
  approved: boolean;
}

export interface Source {
  id: string;
  kind: "url" | "repo" | "pptx" | "pdf" | "gslides" | "text" | "session";
  label: string;
  ref: string;
  text: string;
  slide_count: number;
  slide_offset: number;
  files: string[];
  images: string[];
}

export interface ResearchItem {
  id: string;
  title: string;
  source_type: "docs" | "blog" | "video" | "slide" | "webpage" | "code" | "context";
  url_or_path: string;
  summary: string;
  verified_claims: string[];
  added_at: number;
}

export type WebAuthStatus =
  | "unchecked"
  | "authenticated"
  | "confirm_account"
  | "login_required"
  | "switching_account"
  | "not_needed";

export interface WebAuth {
  status: WebAuthStatus;
  checked_url: string;
  account_hint: string;
  detected_account?: string;
  detected_org_or_project?: string;
  target_account?: string;
  auth_wall_kind?: string;
  login_url?: string;
  preview_shot?: string;
  user_confirmed?: boolean;
  verified_at?: number;
  notes: string;
  updated_at: number;
}

export interface SwitchPlan {
  provider: string;
  strategy: "idp_account_chooser" | "origin_storage_wipe" | string;
  base_url: string;
  hostname: string;
  action_url: string;
  target_account: string;
  cleared_step_frames: boolean;
  clear_storage_script: string;
  agent_instructions: string;
}

export interface SetWebAuthOptions {
  checked_url?: string;
  account_hint?: string;
  detected_account?: string;
  detected_org_or_project?: string;
  target_account?: string | null;
  auth_wall_kind?: string;
  login_url?: string;
  clear_step_frames?: boolean;
  confirm_override?: boolean;
  notes?: string;
}

export function effectiveWebAuthStatus(p: Pick<Project, "web_auth" | "has_login">): WebAuthStatus {
  if (p.web_auth?.status) return p.web_auth.status;
  return p.has_login ? "authenticated" : "unchecked";
}

export function isWebAuthReady(status: WebAuthStatus): boolean {
  return status === "authenticated" || status === "not_needed";
}

export function webAuthAccountLabel(auth?: Partial<WebAuth> | null): string {
  if (!auth) return "";
  if (auth.detected_account && auth.detected_org_or_project) {
    return `${auth.detected_account} · ${auth.detected_org_or_project}`;
  }
  return auth.detected_account || auth.account_hint || auth.detected_org_or_project || "";
}

export interface Readiness {
  ready: boolean;
  blockers: string[];
  warnings: string[];
  voice_ready: boolean;
  script_approved: boolean;
  has_research: boolean;
  research_count: number;
  step_count: number;
  web_auth_status: WebAuth["status"];
  web_capture_mode?: WebCaptureMode;
  web_capture_mode_required?: boolean;
  missing_step_frames: { segment_id: string; title: string }[];
  missing_highlights?: { segment_id: string; title: string; phase: string }[];
}

export interface ChapterItem {
  index: number;
  segment_id: string;
  title: string;
  start: number;
  end: number;
  timestamp: string;
}

export interface PronunciationEntry {
  term: string;
  spoken: string;
  case_sensitive: boolean;
  brand_id: string;
}

export interface Check { segment_id: string; index: number; ok: boolean; error: string; shot: string }
export interface Render {
  file: string;
  created_at: number;
  seconds: number;
  segments: number;
  resolution?: Resolution;
  width?: number;
  height?: number;
  language?: string;
  language_name?: string;
  brand_id?: string;
  brand_name?: string;
  drive_file_id?: string;
  drive_url?: string;
  drive_folder?: string;
  drive_uploaded_at?: number;
  qa_status?: "pending" | "passed" | "failed";
  qa_summary?: string;
  qa_issues?: string[];
  qa_contact_sheets?: string[];
  qa_reviewed_at?: number;
  subtitles_vtt?: string;
  subtitles_srt?: string;
  chapters_file?: string;
  thumbnail_file?: string;
  chapters?: ChapterItem[];
}

export interface RenderQaReport {
  project_id: string;
  render_index: number;
  mp4_file: string;
  web_capture_mode?: WebCaptureMode;
  qa_status: "pending" | "passed" | "failed";
  qa_gate_required?: boolean;
  automated_checks_clean: boolean;
  errors: string[];
  warnings: string[];
  highlight_coverage?: { highlighted: number; total: number; percent: number };
  visual_match_summary?: {
    checked_step_spans: number;
    matched_spans: number;
    unmatched_spans: number;
    live_motion_spans: number;
  };
  span_count: number;
  contact_sheets: string[];
}

export interface GDriveFolder {
  id: string;
  name: string;
  parent_id: string;
  shared?: boolean;
}

export interface GDriveStatus {
  status: "not_installed" | "disabled" | "needs_auth" | "connected";
  installed: boolean;
  disabled: boolean;
  connected: boolean;
  account_email: string;
  folders: GDriveFolder[];
  updated_at: number;
}

export type ProjectFilterStatus = "active" | "archived" | "all";
export type ProjectBulkAction = "archive" | "unarchive" | "delete";

export interface Project {
  id: string;
  name: string;
  scenario: Scenario;
  language?: string;
  web_capture_mode?: WebCaptureMode;
  base_url: string;
  goal: string;
  brief: string;
  audience: string;
  instructions: string;
  resolution: "" | Resolution;
  brand_id?: string;
  profile_id: string;
  speed: number;
  voice_id: string;
  voice_style: string;
  sources: Source[];
  research_summary: string;
  research: ResearchItem[];
  web_auth: WebAuth;
  segments: Segment[];
  slides: string[];
  localizations?: Record<string, LocalizedScript>;
  script_approved: boolean;
  has_login: boolean;
  archived?: boolean;
  archived_at?: number;
  checks: Check[];
  renders: Render[];
  updated_at: number;
}

export interface RenderDetail extends Render {
  index: number;
  size_bytes?: number;
}

export interface ProjectSummary {
  id: string;
  name: string;
  scenario: Scenario;
  language?: string;
  localizations?: string[];
  web_capture_mode?: WebCaptureMode;
  base_url: string;
  goal: string;
  resolution?: "" | Resolution;
  profile_id?: string;
  archived?: boolean;
  archived_at?: number;
  updated_at: number;
  script_approved: boolean;
  segments: number;
  renders: number;
  renders_detail?: RenderDetail[];
  sources: number;
  research_count: number;
  web_auth_status: WebAuthStatus;
  web_auth_account?: string;
}

export type AuthProvider = "aistudio" | "agent_platform";
export type AuthMode = "api_key" | "adc" | "service_account" | "express_key";
export type VoiceTypeKind = "prebuilt" | "replicated" | "prompted" | "stateless";

export interface ApiKey {
  id: string;
  name: string;
  provider?: AuthProvider;
  auth_mode?: AuthMode;
  project_id?: string;
  location?: string;
  quota_project_id?: string;
  service_account_email?: string;
  hint: string;
  created_at: number;
}

export interface GcpAdcStatus {
  available: boolean;
  credential_type: string;
  default_project: string;
  quota_project: string;
  account_hint: string;
  gcloud_projects: string[];
  active_gcloud_config: string;
  error: string;
}

export interface AddCredentialInput {
  name?: string;
  provider: AuthProvider;
  auth_mode: AuthMode;
  key?: string;
  project_id?: string;
  location?: string;
  quota_project_id?: string;
  service_account_json?: string;
}

export function credentialProviderLabel(k?: ApiKey | null): string {
  if (!k) return "Missing credential";
  if (k.provider === "agent_platform") {
    if (k.auth_mode === "adc") return "Agent Platform · ADC";
    if (k.auth_mode === "service_account") return "Agent Platform · Service Account";
    return "Agent Platform · API Key";
  }
  return "AI Studio";
}

export function credentialSummaryLabel(k?: ApiKey | null): string {
  if (!k) return "missing credential";
  if (k.provider === "agent_platform") {
    if (k.auth_mode === "adc") {
      return `${k.name} (ADC · ${k.project_id || "default"} · ${k.location || "global"})`;
    }
    if (k.auth_mode === "service_account") {
      return `${k.name} (SA · ${k.project_id || "default"} · ${k.location || "global"})`;
    }
    const projPart = k.project_id ? `${k.project_id} · ` : "";
    return `${k.name} (${projPart}••••${k.hint})`;
  }
  return `${k.name} (••••${k.hint})`;
}

export interface VoiceProfile {
  id: string;
  name: string;
  description: string;
  key_id: string;
  voice: string;
  voice_name: string;
  kind: "custom" | "standard";
  voice_type?: VoiceTypeKind;
  stateless?: boolean;
  expires_at?: number;
  style: string;
  speed: number;
  verified_at: number;
  verify_error: string;
}

export interface Voice {
  id: string;
  name: string;
  kind: "custom" | "standard";
  voice_type?: VoiceTypeKind;
  stateless?: boolean;
  expires_at?: number;
  locale: string;
}
export interface KeyVoices {
  custom: Voice[]; standard: Voice[]; standard_total: number; multilingual: number;
  locales: { code: string; count: number }[];
}

export interface Settings {
  keys: ApiKey[];
  profiles: VoiceProfile[];
  active_profile: string;
  active: VoiceProfile | null;
  active_provider?: "" | AuthProvider;
  setup_needed: boolean;
  key_source: "env" | "env_agent_platform" | "keychain";
  tts_model: string;
  output_dir: string;
  default_resolution: Resolution;
  audience: string;
  thank_you_subtitle?: string;
  default_brand_id?: string;
  fake_gemini: boolean;
}

export type BrandSourceKind = "manual" | "pptx" | "potx" | "thmx" | "gslides";
export type CardLayout = "classic" | "left_accent" | "editorial" | "template_backdrop";
export type WatermarkPosition = "bottom-right" | "top-right" | "bottom-left" | "top-left";
export type LowerThirdMode = "intro_only" | "all_segments";

export interface BrandTheme {
  id: string;
  name: string;
  source_kind: BrandSourceKind;
  source_ref: string;
  bg_color: string;
  intro_bg_color: string;
  closing_bg_color: string;
  text_color: string;
  intro_text_color: string;
  closing_text_color: string;
  sub_color: string;
  kicker_color: string;
  footer_color: string;
  accent_colors: string[];
  heading_font: string;
  body_font: string;
  card_layout: CardLayout;
  show_top_bar: boolean;
  show_dots: boolean;
  logo_file: string;
  watermark_enabled: boolean;
  watermark_position: WatermarkPosition;
  watermark_opacity: number;
  watermark_scale: number;
  watermark_on_cards: boolean;
  watermark_on_slides: boolean;
  watermark_on_live: boolean;
  intro_bg_file: string;
  content_bg_file: string;
  closing_bg_file: string;
  backdrop_has_logo: boolean;
  lower_third_enabled: boolean;
  speaker_name: string;
  speaker_title: string;
  lower_third_mode: LowerThirdMode;
  created_at: number;
  updated_at: number;
}

export interface AudioInputDevice {
  id: string;
  name: string;
  backend: string;
  recommended?: boolean;
}

export interface AudioDevicesResponse {
  devices: AudioInputDevice[];
  recommended_id: string;
}

export interface AudioCaptureTelemetry {
  active: boolean;
  recording: boolean;
  session_id: string;
  device_id: string;
  device_name: string;
  elapsed: number;
  db: number;
  energy: number;
  bands: number[];
  digital_silence: boolean;
  error: string;
}

export interface AudioCaptureStopResult {
  ok: boolean;
  seconds: number;
  audio_b64: string;
  peak_db: number;
  digital_silence: boolean;
  device_name: string;
  error: string;
}

export interface PreviewWith { project_id?: string; profile_id?: string; key_id?: string; voice?: string; style?: string; speed?: number }

export interface Job {
  id: string; project_id: string; kind: string; state: "running" | "done" | "error"; progress: number;
  message: string; log: string[]; result: Record<string, unknown> | null; error: string;
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const h: Record<string, string> = { ...(extra || {}) };
  if (isMcpAppHost()) {
    const ipc = window.__DEMOLAB_EMBED__?.ipcToken || "";
    if (ipc) h["X-Demolab-Token"] = ipc;
    return h;
  }
  const token = resolveSidecarToken() || INITIAL_SIDECAR_TOKEN;
  if (token) h["X-Sidecar-Token"] = token;
  return h;
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: authHeaders() };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    init.headers = authHeaders({ "Content-Type": "application/json" });
  }
  const r = await fetch(withTokenQuery(path), init);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { msg = (await r.json()).detail ?? msg; } catch { /* not json */ }
    const d = msg as unknown as { errors?: string[] };
    throw new Error(typeof msg === "string" ? msg : d.errors ? d.errors.join("\n") : JSON.stringify(msg));
  }
  return r.headers.get("content-type")?.includes("json") ? r.json() : (r.blob() as Promise<T>);
}

function setWebAuthReq(id: string, status: WebAuthStatus, account_hint?: string, notes?: string): Promise<Project>;
function setWebAuthReq(id: string, status: WebAuthStatus, opts: SetWebAuthOptions): Promise<Project>;
function setWebAuthReq(
  id: string,
  status: WebAuthStatus,
  optsOrHint: string | SetWebAuthOptions = "",
  notes = "",
): Promise<Project> {
  const payload: Record<string, unknown> = { status };
  if (typeof optsOrHint === "string") {
    payload.account_hint = optsOrHint;
    payload.notes = notes;
  } else {
    for (const [key, value] of Object.entries(optsOrHint)) {
      if (value !== undefined) payload[key] = value;
    }
  }
  return req<Project>("POST", `/api/projects/${id}/web-auth`, payload);
}

export const api = {
  settings: () => req<Settings>("GET", "/api/settings"),
  uiState: () => req<{ route: string; updated_at: number }>("GET", "/api/ui-state"),
  saveSettings: (s: Partial<Settings>) => req<Settings>("PUT", "/api/settings", s),
  chooseOutputDir: () => req<{ canceled: boolean; path: string }>("POST", "/api/settings/choose-output-dir"),
  models: () => req<{ name: string; display?: string; methods: string[] }[]>("GET", "/api/models"),
  preview: (text: string, w: PreviewWith = {}) => req<Blob>("POST", "/api/voice/preview", { text, ...w }),
  testClip: async (text: string, w: PreviewWith) => {
    const r = await fetch(withTokenQuery("/api/voice/preview"), {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ text, ...w }),
    });
    if (!r.ok) { let m = `${r.status}`; try { m = (await r.json()).detail ?? m; } catch { /* not json */ } throw new Error(m); }
    return { blob: await r.blob(), seconds: Number(r.headers.get("X-Seconds")), wpm: Number(r.headers.get("X-Words-Per-Minute")) };
  },
  adcStatus: () => req<GcpAdcStatus>("GET", "/api/gcp/adc-status"),
  addKey: (name: string, key: string) =>
    req<{ key: ApiKey; custom_voices: number; standard_voices?: number; settings: Settings }>("POST", "/api/keys", {
      name,
      provider: "aistudio",
      auth_mode: "api_key",
      key,
    }),
  addCredential: (b: AddCredentialInput) =>
    req<{ key: ApiKey; custom_voices: number; standard_voices?: number; settings: Settings }>("POST", "/api/keys", b),
  verifyKey: (id: string) =>
    req<{ ok: boolean; custom_voices: number; standard_voices: number }>("POST", `/api/keys/${id}/verify`),
  deleteKey: (id: string) => req<Settings>("DELETE", `/api/keys/${id}`),
  keyVoices: (id: string, locale = "", q = "") =>
    req<KeyVoices>("GET", `/api/keys/${id}/voices?locale=${encodeURIComponent(locale)}&q=${encodeURIComponent(q)}`),
  createCustomVoice: (b: {
    key_id: string;
    name: string;
    description?: string;
    style?: string;
    speed?: number;
    activate?: boolean;
    store?: boolean;
    source_audio_b64: string;
    consent_audio_b64: string;
  }) => req<{ voice: Voice; settings: Settings }>("POST", "/api/custom-voices", b),
  designCustomVoice: (b: {
    key_id: string;
    name: string;
    prompt: string;
    base_voice?: string;
    description?: string;
    style?: string;
    speed?: number;
    activate?: boolean;
  }) => req<{ voice: Voice; settings: Settings }>("POST", "/api/custom-voices/design", b),
  addProfile: (b: Omit<VoiceProfile, "id" | "verified_at" | "verify_error" | "speed"> & { speed?: number; activate?: boolean }) => req<Settings>("POST", "/api/profiles", b),
  patchProfile: (id: string, b: Partial<VoiceProfile>) => req<Settings>("PATCH", `/api/profiles/${id}`, b),
  deleteProfile: (id: string, deleteRemote = false) =>
    req<Settings>("DELETE", `/api/profiles/${id}${deleteRemote ? "?delete_remote=true" : ""}`),
  activateProfile: (id: string) => req<Settings>("POST", `/api/profiles/${id}/activate`),
  verifyProfile: (id: string) => req<{ ok: boolean; error: string; settings: Settings }>("POST", `/api/profiles/${id}/verify`),
  audioDevices: () => req<AudioDevicesResponse>("GET", "/api/audio/devices"),
  startAudioCapture: (device_id = "", record = true) =>
    req<AudioCaptureTelemetry>("POST", "/api/audio/capture/start", { device_id, record }),
  audioCaptureStatus: () => req<AudioCaptureTelemetry>("GET", "/api/audio/capture/status"),
  stopAudioCapture: () => req<AudioCaptureStopResult>("POST", "/api/audio/capture/stop"),

  projects: (status: ProjectFilterStatus = "all") =>
    req<ProjectSummary[]>("GET", status === "all" ? "/api/projects" : `/api/projects?status=${status}`),
  createProject: (b: {
    name: string;
    scenario?: Scenario;
    web_capture_mode?: WebCaptureMode;
    base_url?: string;
    goal?: string;
    brief?: string;
    instructions?: string;
    target_account?: string;
  }) => req<Project>("POST", "/api/projects", b),
  bulkProjects: (project_ids: string[], action: ProjectBulkAction) =>
    req<{ action: ProjectBulkAction; affected: string[]; count: number }>("POST", "/api/projects/bulk", {
      project_ids,
      action,
    }),
  project: (id: string) => req<Project>("GET", `/api/projects/${id}`),
  patchProject: (id: string, b: Partial<Project>) => req<Project>("PATCH", `/api/projects/${id}`, b),
  deleteProject: (id: string) => req("DELETE", `/api/projects/${id}`),

  putSegments: (id: string, segs: Segment[]) =>
    req<{ project: Project; warnings: string[]; seconds: number }>("PUT", `/api/projects/${id}/segments`, segs),
  reloadDecks: (id: string) => req<Project>("POST", `/api/projects/${id}/decks/reload`),
  patchSegment: (id: string, sid: string, b: Partial<Segment>) =>
    req<Project>("PATCH", `/api/projects/${id}/segments/${sid}`, b),
  patchStepFrame: (id: string, sid: string, fid: string, b: Partial<StepFrame>) =>
    req<Project>("PATCH", `/api/projects/${id}/segments/${sid}/frames/${fid}`, b),
  deleteStepFrame: (id: string, sid: string, fid: string) =>
    req<Project>("DELETE", `/api/projects/${id}/segments/${sid}/frames/${fid}`),
  approve: (id: string, approved: boolean) => req<Project>("POST", `/api/projects/${id}/approve`, { approved }),

  setWebAuth: setWebAuthReq,
  confirmWebAuth: (id: string, target_account = "") =>
    req<Project>("POST", `/api/projects/${id}/web-auth/confirm`, { target_account }),
  switchWebAuth: (
    id: string,
    opts: { target_account?: string; clear_step_frames?: boolean; notes?: string } = {},
  ) => req<{ project: Project; switch_plan: SwitchPlan }>("POST", `/api/projects/${id}/web-auth/switch`, opts),
  webAuthPlan: (id: string) =>
    req<{ switch_plan: SwitchPlan; probe_heuristics: unknown }>("GET", `/api/projects/${id}/web-auth/plan`),
  forgetLogin: (id: string, clearTarget = false) =>
    req<Project>("DELETE", `/api/projects/${id}/login${clearTarget ? "?clear_target=true" : ""}`),
  readiness: (id: string) => req<Readiness>("GET", `/api/projects/${id}/readiness`),

  languages: () => req<LanguageSpec[]>("GET", "/api/languages"),
  translateProject: (id: string, language: string) =>
    req<Project>("POST", `/api/projects/${id}/localizations/translate`, { language }),
  deleteLocalization: (id: string, lang: string) =>
    req<Project>("DELETE", `/api/projects/${id}/localizations/${encodeURIComponent(lang)}`),
  runTerminalSegment: (id: string, sid: string, opts: { command?: string; cwd?: string; timeout?: number } = {}) =>
    req<Project>("POST", `/api/projects/${id}/segments/${sid}/terminal/run`, opts),

  render: (
    id: string,
    force = false,
    resolution: "" | Resolution = "",
    language = "",
    auto_translate = false,
  ) => req<Job>("POST", `/api/projects/${id}/render`, { force, resolution, language, auto_translate }),
  jobs: (id: string) => req<Job[]>("GET", `/api/projects/${id}/jobs`),
  job: (jid: string) => req<Job>("GET", `/api/jobs/${jid}`),
  reveal: (id: string, i: number, downloaded = false) =>
    req<{ file: string }>("POST", `/api/projects/${id}/renders/${i}/reveal${downloaded ? "?downloaded=true" : ""}`),
  downloadLocal: (
    id: string,
    i: number,
    opts: { dest_dir?: string; dest_file?: string; choose_location?: boolean } = { choose_location: true },
  ) =>
    req<{ canceled: boolean; saved_to: string; filename: string }>(
      "POST",
      `/api/projects/${id}/renders/${i}/download`,
      opts,
    ),
  patchRender: (id: string, i: number, b: { drive_file_id?: string; drive_url?: string; drive_folder?: string }) =>
    req<Project>("PATCH", `/api/projects/${id}/renders/${i}`, b),
  inspectRenderQa: (id: string, i: number) =>
    req<RenderQaReport>("POST", `/api/projects/${id}/renders/${i}/qa/inspect`),
  recordRenderQa: (
    id: string,
    i: number,
    b: { status: "passed" | "failed" | "pending"; summary?: string; issues?: string[] },
  ) => req<Project>("POST", `/api/projects/${id}/renders/${i}/qa/record`, b),
  gdriveStatus: () => req<GDriveStatus>("GET", "/api/gdrive/status"),

  brands: () => req<{ default_brand_id: string; brands: BrandTheme[] }>("GET", "/api/brands"),
  createBrand: (b: Partial<BrandTheme> & { name: string; set_as_default?: boolean }) =>
    req<BrandTheme>("POST", "/api/brands", b),
  updateBrand: (id: string, b: Partial<BrandTheme>) =>
    req<BrandTheme>("PATCH", `/api/brands/${id}`, b),
  deleteBrand: (id: string) => req<{ ok: boolean }>("DELETE", `/api/brands/${id}`),
  importBrandPptxUpload: (file: File, opts: { name?: string; speaker_name?: string; speaker_title?: string; set_as_default?: boolean } = {}) => {
    const fd = new FormData();
    fd.append("file", file);
    if (opts.name) fd.append("name", opts.name);
    if (opts.speaker_name) fd.append("speaker_name", opts.speaker_name);
    if (opts.speaker_title) fd.append("speaker_title", opts.speaker_title);
    if (opts.set_as_default) fd.append("set_as_default", "true");
    return req<BrandTheme>("POST", "/api/brands/import/pptx-upload", fd);
  },
  importBrandGslides: (b: { url_or_id: string; name?: string; speaker_name?: string; speaker_title?: string; set_as_default?: boolean }) =>
    req<BrandTheme>("POST", "/api/brands/import/gslides", b),
  uploadBrandLogo: (id: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<BrandTheme>("POST", `/api/brands/${id}/logo`, fd);
  },

  pronunciations: () =>
    req<{ entries: PronunciationEntry[]; presets: PronunciationEntry[] }>("GET", "/api/pronunciations"),
  savePronunciations: (entries: PronunciationEntry[]) =>
    req<{ entries: PronunciationEntry[]; presets: PronunciationEntry[] }>("PUT", "/api/pronunciations", { entries }),
  testPronunciation: (b: { text: string; brand_id?: string; project_id?: string; entries?: PronunciationEntry[] }) =>
    req<{ original: string; spoken: string; matches: { term: string; spoken: string }[] }>(
      "POST",
      "/api/pronunciations/test",
      b,
    ),
  renderChapters: (id: string, i: number) =>
    req<{ chapters: ChapterItem[]; text: string; file: string }>("GET", `/api/projects/${id}/renders/${i}/chapters`),
};

export const brandAssetUrl = (bid: string, asset: string) =>
  withTokenQuery(`/api/brands/${bid}/assets/${encodeURIComponent(asset)}`, true);
export const brandPreviewUrl = (bid: string, role: "intro" | "content" | "closing" = "intro", v = 0) =>
  withTokenQuery(`/api/brands/${bid}/preview?role=${role}&v=${v}`, true);
export const chaptersDownloadUrl = (pid: string, i: number) =>
  withTokenQuery(`/api/projects/${pid}/renders/${i}/chapters?download=1`, true);
export const thumbnailUrl = (pid: string, i: number, download = false) =>
  withTokenQuery(`/api/projects/${pid}/renders/${i}/thumbnail${download ? "?download=1" : ""}`, true);

export const slideUrl = (pid: string, n: number) => withTokenQuery(`/api/projects/${pid}/slides/${n}`, true);
export const frameUrl = (pid: string, name: string) => withTokenQuery(`/api/projects/${pid}/frames/${encodeURIComponent(name)}`, true);
export const checkUrl = (pid: string, name: string) => withTokenQuery(`/api/projects/${pid}/checks/${encodeURIComponent(name)}`, true);
export const videoUrl = (pid: string, i: number) => withTokenQuery(`/api/projects/${pid}/renders/${i}/video`, true);
export const videoDownloadUrl = (pid: string, i: number) => withTokenQuery(`/api/projects/${pid}/renders/${i}/video?download=1`, true);
export const subtitlesUrl = (pid: string, i: number, fmt: "vtt" | "srt" = "vtt", download = false) =>
  withTokenQuery(`/api/projects/${pid}/renders/${i}/subtitles?fmt=${fmt}${download ? "&download=1" : ""}`, true);
export const qaSheetUrl = (pid: string, i: number, sheetIdx: number) =>
  withTokenQuery(`/api/projects/${pid}/renders/${i}/qa/sheets/${sheetIdx}`, true);

export const newAction = (op: ActionOp = "click"): Action =>
  ({ op, selector: "", target: "", value: "", seconds: 0, ff: false, what: "", label: "" });

export const newSegment = (type: SegType): Segment => ({
  id: "seg_" + Math.random().toString(16).slice(2, 12),
  type,
  title: "",
  kicker: "",
  sub: "",
  bullets: [],
  slide: type === "slide" ? 0 : null,
  narration: "",
  actions: [],
  actions_at: "during",
  after_narration: "",
  frames: [],
  terminal: type === "terminal"
    ? { command: "", output: "", prompt: "$", cwd: "", window_title: "", lang: "bash", exit_code: 0, type_command: true, highlights: [] }
    : null,
  citations: [],
  notes: "",
  approved: false,
});

/** ~130 words per minute at 1.0x over a whole video (pauses included). */
export const speakSeconds = (text: string, speed = 1) => (text.trim() ? text.trim().split(/\s+/).length / 2.2 / speed : 0);

let regionNames: Intl.DisplayNames | null = null;
try {
  if (typeof Intl !== "undefined" && "DisplayNames" in Intl) {
    regionNames = new Intl.DisplayNames(["en"], { type: "language" });
  }
} catch {
  regionNames = null;
}

export function localeName(code: string): string {
  if (!code) return "Multilingual";
  const [lang, region = ""] = code.split("-");
  try { return regionNames?.of(`${lang}-${region.toUpperCase()}`) ?? code; } catch { return code; }
}
