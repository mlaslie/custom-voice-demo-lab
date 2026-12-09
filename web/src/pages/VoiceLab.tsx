import {
  CheckCircle2,
  ChevronDown,
  Mic,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  Square,
  Trash2,
  Upload,
  Volume2,
  Wand2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  api,
  credentialProviderLabel,
  credentialSummaryLabel,
  hostAgentName,
  type AudioInputDevice,
  type Settings,
  type Voice,
} from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { HalVoiceMeter, type RemoteMicTelemetry } from "../components/HalVoiceMeter";
import { PacingControl } from "../components/PacingControl";
import PronunciationGlossary from "../components/PronunciationGlossary";
import { VerifyStatus } from "../components/VerifyStatus";
import { SAMPLE, VoicePicker } from "../components/VoicePicker";
import { playClip, stopClip, VoiceButton } from "../components/hooks";
import { Alert, Badge, Button, Field } from "../components/ui";

const CONSENT_PHRASE =
  "I am the owner of this voice and I consent to Google using this voice to create a synthetic voice model.";
const CALIBRATION_SCRIPT =
  "Welcome to today's product architecture walkthrough. Over the next few minutes, we'll explore how engineering teams design, evaluate, and ship reliable AI workflows from a single unified studio. Along the way, we'll compare real-world latency, throughput, and cost per task, review key security guardrails, and walk step by step through a live production deployment from start to finish.";
const DEFAULT_STYLE = "clear, warm, confident product-demo narrator; unhurried pace";
const DEVICE_STORAGE_KEY = "demolab_audio_device_id";

const DESIGN_PRESETS = [
  {
    label: "Warm Keynote Narrator",
    prompt:
      "A warm, articulate product keynote speaker in their late thirties with a clear neutral American accent, rich mid-range timbre, and composed confidence.",
  },
  {
    label: "Measured British Documentary",
    prompt:
      "A calm, authoritative British technical narrator with smooth resonance, crisp diction, and measured audiobook-style pacing.",
  },
  {
    label: "Energetic Cloud Architect",
    prompt:
      "An approachable, upbeat staff software engineer walking peers through a live cloud architecture demo with natural conversational warmth.",
  },
];

const REMIX_BASE_SUGGESTIONS = ["Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Zephyr"];

const STYLE_CHIPS = [
  {
    label: "Product Narrator",
    style: "clear, warm, confident product-demo narrator; unhurried pace",
  },
  {
    label: "Executive Briefing",
    style: "authoritative executive briefing, crisp and composed",
  },
  {
    label: "Developer Walkthrough",
    style: "energetic developer walkthrough, upbeat and conversational",
  },
];

type AddVoiceMode = "create" | "design" | "pair";
type RecTarget = "consent" | "sample" | null;

interface RecordedClip {
  b64: string;
  blob: Blob | null;
  secs: number;
}

function base64WavToBlob(b64: string): Blob {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Blob([bytes], { type: "audio/wav" });
}

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const raw = typeof reader.result === "string" ? reader.result : "";
      const comma = raw.indexOf(",");
      resolve(comma >= 0 ? raw.slice(comma + 1) : raw);
    };
    reader.onerror = () => reject(new Error("Could not read selected audio file."));
    reader.readAsDataURL(file);
  });
}

export default function VoiceLab({
  settings,
  onChange,
}: {
  settings: Settings | null;
  onChange: (s: Settings) => void;
}) {
  const [s, setS] = useState<Settings | null>(settings);
  const [msg, setMsg] = useState<{ tone: "red" | "blue"; text: string } | null>(null);
  const [busy, setBusy] = useState("");
  const [deliveryOpen, setDeliveryOpen] = useState(false);
  const [addVoiceOpen, setAddVoiceOpen] = useState(false);
  const [mode, setMode] = useState<AddVoiceMode>("create");
  const modeTabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  // Default Voice & Delivery state
  const [selectedProfileId, setSelectedProfileId] = useState(settings?.active_profile || settings?.profiles[0]?.id || "");
  const [voiceStyle, setVoiceStyle] = useState(settings?.active?.style ?? DEFAULT_STYLE);
  const [voiceSpeed, setVoiceSpeed] = useState(settings?.active?.speed ?? 1.0);
  const [voiceNote, setVoiceNote] = useState(settings?.active?.description ?? "");

  // Shared add-voice state
  const [keyId, setKeyId] = useState(settings?.keys[0]?.id ?? "");
  const [voiceName, setVoiceName] = useState("");
  const [description, setDescription] = useState("");

  // Replicate custom voice state
  const [storeRemote, setStoreRemote] = useState(true);
  const [consentClip, setConsentClip] = useState<RecordedClip | null>(null);
  const [sampleClip, setSampleClip] = useState<RecordedClip | null>(null);
  const [playingTarget, setPlayingTarget] = useState<RecTarget>(null);

  // Voice Design / Remix state
  const [designPrompt, setDesignPrompt] = useState("");
  const [baseVoice, setBaseVoice] = useState("");
  const [designStyle, setDesignStyle] = useState(DEFAULT_STYLE);

  // Local OS recording device + live HAL 9000 telemetry
  const [audioDevices, setAudioDevices] = useState<AudioInputDevice[]>([]);
  const [loadingDevices, setLoadingDevices] = useState(false);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>(() => {
    try {
      return localStorage.getItem(DEVICE_STORAGE_KEY) || "";
    } catch {
      return "";
    }
  });
  const [recTarget, setRecTarget] = useState<RecTarget>(null);
  const [testingMic, setTestingMic] = useState(false);
  const [liveTelemetry, setLiveTelemetry] = useState<RemoteMicTelemetry | null>(null);
  const [recElapsed, setRecElapsed] = useState(0);
  const activeCaptureRef = useRef(false);
  const pollingTimerRef = useRef<number | null>(null);
  const pollingInFlightRef = useRef(false);

  // Pair existing voice state
  const [pickedVoice, setPickedVoice] = useState<Voice | null>(null);
  const [pairStyle, setPairStyle] = useState(DEFAULT_STYLE);
  const [pairSpeed, setPairSpeed] = useState(1);

  // Delete confirmation modal state
  const [deleteTarget, setDeleteTarget] = useState<{
    id: string;
    name: string;
    canDeleteRemote: boolean;
  } | null>(null);

  const loadAudioDevices = async () => {
    setLoadingDevices(true);
    try {
      const res = await api.audioDevices();
      setAudioDevices(res.devices);
      setSelectedDeviceId((prev) => {
        const chosen =
          prev && res.devices.some((d) => d.id === prev)
            ? prev
            : res.recommended_id || res.devices[0]?.id || "";
        try {
          if (chosen) localStorage.setItem(DEVICE_STORAGE_KEY, chosen);
        } catch {
          /* ignore */
        }
        return chosen;
      });
    } catch {
      /* ignore */
    } finally {
      setLoadingDevices(false);
    }
  };

  const syncDeliveryFromSettings = (next: Settings, preferId?: string) => {
    const pid =
      preferId && next.profiles.some((v) => v.id === preferId)
        ? preferId
        : next.active_profile || next.profiles[0]?.id || "";
    setSelectedProfileId(pid);
    const prof = next.profiles.find((v) => v.id === pid) ?? next.active;
    if (prof) {
      setVoiceStyle(prof.style);
      setVoiceSpeed(prof.speed);
      setVoiceNote(prof.description);
    }
  };

  useEffect(() => {
    api
      .settings()
      .then((loaded) => {
        setS(loaded);
        syncDeliveryFromSettings(loaded);
        onChange(loaded);
      })
      .catch(() => {});
    loadAudioDevices().catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (settings) {
      setS(settings);
      syncDeliveryFromSettings(settings);
    }
  }, [settings]);

  const updateSettings = (next: Settings, preferId?: string) => {
    setS(next);
    syncDeliveryFromSettings(next, preferId);
    onChange(next);
  };

  useEffect(() => {
    if (!s?.keys.length) return;
    if (!keyId || !s.keys.some((k) => k.id === keyId)) {
      const preferred = s.active?.key_id && s.keys.some((k) => k.id === s.active?.key_id) ? s.active.key_id : s.keys[0].id;
      setKeyId(preferred);
    }
  }, [s?.keys, s?.active, keyId]);

  const stopPolling = () => {
    if (pollingTimerRef.current !== null) {
      window.clearInterval(pollingTimerRef.current);
      pollingTimerRef.current = null;
    }
    pollingInFlightRef.current = false;
  };

  useEffect(() => {
    return () => {
      stopPolling();
      stopClip();
      if (activeCaptureRef.current) {
        api.stopAudioCapture().catch(() => {});
        activeCaptureRef.current = false;
      }
    };
  }, []);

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

  const handleDefaultVoicePick = (pid: string) => {
    setSelectedProfileId(pid);
    const prof = s?.profiles.find((v) => v.id === pid);
    if (prof) {
      setVoiceStyle(prof.style);
      setVoiceSpeed(prof.speed);
      setVoiceNote(prof.description);
    }
  };

  const handleSaveDefaultDelivery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProfileId || !s) return;
    await run("save-delivery", async () => {
      let latest = s;
      if (selectedProfileId !== latest.active_profile) {
        latest = await api.activateProfile(selectedProfileId);
      }
      latest = await api.patchProfile(selectedProfileId, {
        style: voiceStyle,
        speed: voiceSpeed,
        description: voiceNote.trim(),
      });
      updateSettings(latest, selectedProfileId);
      setMsg({
        tone: "blue",
        text: `Saved default voice & delivery${latest.active ? ` (${latest.active.name} at ${latest.active.speed.toFixed(2)}×)` : ""}.`,
      });
    });
  };

  const handleToggleAddVoice = () => {
    setAddVoiceOpen((prev) => {
      const next = !prev;
      if (!next && testingMic) {
        stopPolling();
        setTestingMic(false);
        setLiveTelemetry(null);
        activeCaptureRef.current = false;
        api.stopAudioCapture().catch(() => {});
      }
      return next;
    });
  };

  const startPolling = () => {
    stopPolling();
    pollingTimerRef.current = window.setInterval(async () => {
      if (pollingInFlightRef.current) return;
      pollingInFlightRef.current = true;
      try {
        const st = await api.audioCaptureStatus();
        setLiveTelemetry({
          active: st.active,
          db: st.db,
          energy: st.energy,
          bands: st.bands,
          deviceName: st.device_name,
          digitalSilence: st.digital_silence,
          error: st.error,
        });
        setRecElapsed(Math.floor(st.elapsed));
        if (!st.active && st.error) {
          stopPolling();
          activeCaptureRef.current = false;
          setRecTarget(null);
          setTestingMic(false);
          setMsg({ tone: "red", text: st.error });
        }
      } catch {
        /* ignore transient poll failures */
      } finally {
        pollingInFlightRef.current = false;
      }
    }, 80);
  };

  const handleSelectDevice = async (nextId: string) => {
    setSelectedDeviceId(nextId);
    try {
      localStorage.setItem(DEVICE_STORAGE_KEY, nextId);
    } catch {
      /* ignore */
    }
    if (testingMic) {
      try {
        const st = await api.startAudioCapture(nextId, false);
        activeCaptureRef.current = true;
        setLiveTelemetry({
          active: st.active,
          db: st.db,
          energy: st.energy,
          bands: st.bands,
          deviceName: st.device_name,
          digitalSilence: st.digital_silence,
          error: st.error,
        });
      } catch (e) {
        setMsg({ tone: "red", text: (e as Error).message || "Could not switch recording device." });
      }
    }
  };

  const handleToggleTestMic = async () => {
    setMsg(null);
    if (testingMic) {
      stopPolling();
      setTestingMic(false);
      setLiveTelemetry(null);
      activeCaptureRef.current = false;
      await api.stopAudioCapture().catch(() => {});
      return;
    }
    stopClip();
    setPlayingTarget(null);
    try {
      const st = await api.startAudioCapture(selectedDeviceId, false);
      activeCaptureRef.current = true;
      setTestingMic(true);
      setRecElapsed(0);
      setLiveTelemetry({
        active: st.active,
        db: st.db,
        energy: st.energy,
        bands: st.bands,
        deviceName: st.device_name,
        digitalSilence: st.digital_silence,
        error: st.error,
      });
      startPolling();
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message || "Could not start live microphone test." });
    }
  };

  const stopRecording = async () => {
    const target = recTarget;
    stopPolling();
    setRecTarget(null);
    setLiveTelemetry(null);
    setBusy("stop-capture");
    try {
      const res = await api.stopAudioCapture();
      activeCaptureRef.current = false;
      if (!res.ok || !res.audio_b64) {
        setMsg({
          tone: "red",
          text: res.error || "No audio was captured from the selected microphone.",
        });
        return;
      }
      const clip: RecordedClip = {
        b64: res.audio_b64,
        blob: base64WavToBlob(res.audio_b64),
        secs: Math.max(1, Math.round(res.seconds)),
      };
      if (target === "consent") {
        setConsentClip(clip);
      } else if (target === "sample") {
        setSampleClip(clip);
      }
      if (res.digital_silence) {
        setMsg({
          tone: "red",
          text: `${res.device_name || "Selected device"} recorded digital silence (0 signal). Pick an active Recording Input Device above and re-record.`,
        });
      }
    } catch (e) {
      activeCaptureRef.current = false;
      setMsg({ tone: "red", text: (e as Error).message || "Failed to finalize recording." });
    } finally {
      setBusy("");
    }
  };

  const startRecording = async (target: "consent" | "sample") => {
    setMsg(null);
    if (recTarget) {
      await stopRecording();
      return;
    }
    stopClip();
    setPlayingTarget(null);
    setTestingMic(false);
    try {
      const st = await api.startAudioCapture(selectedDeviceId, true);
      activeCaptureRef.current = true;
      setRecTarget(target);
      setRecElapsed(0);
      setLiveTelemetry({
        active: st.active,
        db: st.db,
        energy: st.energy,
        bands: st.bands,
        deviceName: st.device_name,
        digitalSilence: st.digital_silence,
        error: st.error,
      });
      startPolling();
    } catch (e) {
      activeCaptureRef.current = false;
      setRecTarget(null);
      setMsg({ tone: "red", text: (e as Error).message || "Could not start microphone recording." });
    }
  };

  const togglePreviewClip = (target: "sample" | "consent") => {
    if (playingTarget === target) {
      stopClip();
      setPlayingTarget(null);
      return;
    }
    const clip = target === "sample" ? sampleClip : consentClip;
    if (!clip?.blob) return;
    setPlayingTarget(target);
    playClip(clip.blob, () => {
      setPlayingTarget((cur) => (cur === target ? null : cur));
    });
  };

  const handleFileUpload = (target: "consent" | "sample") => async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const b64 = await readFileAsBase64(file);
      const clip: RecordedClip = { b64, blob: file, secs: 0 };
      if (target === "consent") {
        setConsentClip(clip);
      } else {
        setSampleClip(clip);
      }
    } catch (err) {
      setMsg({ tone: "red", text: (err as Error).message });
    }
  };

  const handleCreateCustomVoice = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!keyId) {
      setMsg({ tone: "red", text: "Add an AI Studio or Google Cloud Agent Platform connection on the Auth tab first." });
      return;
    }
    if (!voiceName.trim()) {
      setMsg({ tone: "red", text: "Enter a name for your custom voice." });
      return;
    }
    if (!consentClip || !sampleClip) {
      setMsg({
        tone: "red",
        text: "Record (or upload) both the reference calibration sample and consent statement first.",
      });
      return;
    }
    await run("create-voice", async () => {
      const res = await api.createCustomVoice({
        key_id: keyId,
        name: voiceName.trim(),
        description: description.trim(),
        style: DEFAULT_STYLE,
        speed: 1.0,
        activate: true,
        store: storeRemote,
        source_audio_b64: sampleClip.b64,
        consent_audio_b64: consentClip.b64,
      });
      updateSettings(res.settings);
      setVoiceName("");
      setDescription("");
      setConsentClip(null);
      setSampleClip(null);
      setMsg({
        tone: "blue",
        text: storeRemote
          ? `Created and verified custom voice "${res.voice.name}".`
          : `Created and verified stateless custom voice "${res.voice.name}" (encrypted voicekey_ stored in OS keychain).`,
      });
    });
  };

  const handleDesignVoice = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!keyId) {
      setMsg({ tone: "red", text: "Add an AI Studio or Google Cloud Agent Platform connection on the Auth tab first." });
      return;
    }
    if (!voiceName.trim()) {
      setMsg({ tone: "red", text: "Enter a name for your designed voice." });
      return;
    }
    if (designPrompt.trim().length < 8) {
      setMsg({ tone: "red", text: "Describe the voice persona, accent, timbre, or remix edits." });
      return;
    }
    await run("design-voice", async () => {
      const res = await api.designCustomVoice({
        key_id: keyId,
        name: voiceName.trim(),
        prompt: designPrompt.trim(),
        base_voice: baseVoice.trim(),
        description: description.trim(),
        style: designStyle,
        speed: 1.0,
        activate: true,
      });
      updateSettings(res.settings);
      setVoiceName("");
      setDescription("");
      setDesignPrompt("");
      setBaseVoice("");
      setMsg({
        tone: "blue",
        text: `Designed and verified custom voice "${res.voice.name}" (${res.voice.id}).`,
      });
    });
  };

  const handlePairExisting = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!keyId || !pickedVoice) return;
    await run("pair-voice", async () => {
      const next = await api.addProfile({
        name: voiceName.trim() || pickedVoice.name,
        description: description.trim(),
        key_id: keyId,
        voice: pickedVoice.id,
        voice_name: pickedVoice.name,
        kind: pickedVoice.kind,
        voice_type: pickedVoice.voice_type,
        style: pairStyle,
        speed: pairSpeed,
        activate: true,
      });
      updateSettings(next);
      setVoiceName("");
      setDescription("");
      setPickedVoice(null);
      setMsg({ tone: "blue", text: `Saved narrator voice "${pickedVoice.name}".` });
    });
  };

  if (!s) return null;

  const findCred = (id: string) => s.keys.find((x) => x.id === id) ?? null;
  const modeItems: { key: AddVoiceMode; label: string; icon: typeof Mic }[] = [
    { key: "create", label: "Replicate Voice", icon: Mic },
    { key: "design", label: "Design / Remix Voice", icon: Wand2 },
    { key: "pair", label: "Pair Existing Voice", icon: Sparkles },
  ];

  const onModeKeyDown = (idx: number, e: React.KeyboardEvent<HTMLButtonElement>) => {
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % modeItems.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + modeItems.length) % modeItems.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = modeItems.length - 1;
    if (nextIdx !== -1) {
      e.preventDefault();
      setMode(modeItems[nextIdx].key);
      modeTabRefs.current[nextIdx]?.focus();
    }
  };

  const storedCustomVoiceIds = s.profiles
    .filter((p) => p.kind === "custom" && !p.stateless && p.voice.startsWith("voice_"))
    .map((p) => p.voice);

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Voice Lab</h1>
          <p className="mt-0.5 text-xs text-zinc-500">
            Replicate, design, remix, preview, and manage <code>gemini-3.8-flash-tts</code> voices across Google AI Studio and Google Cloud Agent Platform.
          </p>
        </div>
        <span className="rounded-lg border border-zinc-200 bg-white px-2.5 py-1 text-xs font-medium dark:border-zinc-800 dark:bg-zinc-900">
          Saved voices: <strong>{s.profiles.length}</strong>
        </span>
      </div>

      {msg && (
        <div role="status" aria-live="polite">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}

      {!s.keys.length && (
        <Alert tone="amber">
          Connect Google AI Studio or Google Cloud Agent Platform on the{" "}
          <Link to="/auth" className="font-semibold underline">
            Auth tab
          </Link>{" "}
          before creating or verifying voices.
        </Alert>
      )}

      {/* Saved Voices List */}
      <section className="card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <Volume2 className="size-4 text-brand-600" />
            Your Custom &amp; Saved Voices
          </h2>
          <span className="text-xs text-zinc-500">AI Studio &amp; Agent Platform</span>
        </div>

        <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
          {!s.profiles.length && (
            <div className="p-5 text-xs text-zinc-500">
              No voice profiles saved yet. Replicate your voice, design a custom persona, or pair a catalog voice below.
            </div>
          )}

          {s.profiles.map((v) => {
            const isDefault = v.id === s.active_profile;
            const cred = findCred(v.key_id);
            const vtype = v.stateless ? "stateless" : v.voice_type || (v.kind === "standard" ? "prebuilt" : "replicated");
            return (
              <div key={v.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold">{v.name}</span>
                    <Badge
                      tone={
                        vtype === "prompted"
                          ? "blue"
                          : vtype === "stateless"
                            ? "amber"
                            : v.kind === "custom"
                              ? "violet"
                              : "zinc"
                      }
                    >
                      {vtype === "prebuilt" ? "standard" : vtype}
                    </Badge>
                    {cred && (
                      <Badge tone={cred.provider === "agent_platform" ? "blue" : "zinc"}>
                        {cred.provider === "agent_platform" ? "Agent Platform" : "AI Studio"}
                      </Badge>
                    )}
                    <VerifyStatus profile={v} onChange={updateSettings} />
                    {isDefault ? (
                      <Badge tone="green">Default</Badge>
                    ) : (
                      <button
                        type="button"
                        onClick={() => run("activate", async () => updateSettings(await api.activateProfile(v.id)))}
                        className="rounded-md border border-zinc-300 px-2 py-0.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:text-zinc-200 dark:hover:bg-zinc-800"
                      >
                        Set Default
                      </button>
                    )}
                  </div>
                  <div className="truncate font-mono text-xs text-zinc-500">
                    {v.stateless ? "voicekey_ (OS keychain)" : v.voice} · {credentialSummaryLabel(cred)}
                    {v.stateless && v.expires_at
                      ? ` · expires ${new Date(v.expires_at * 1000).toLocaleDateString()}`
                      : ""}
                  </div>
                  {v.description && <p className="truncate text-xs text-zinc-500">{v.description}</p>}
                </div>

                <div className="flex items-center gap-1.5">
                  <VoiceButton text={SAMPLE} with={{ profile_id: v.id }} label="Play Sample" />
                  <Button
                    type="button"
                    size="sm"
                    variant="danger"
                    title="Delete voice"
                    onClick={() =>
                      setDeleteTarget({
                        id: v.id,
                        name: v.name,
                        canDeleteRemote: v.kind === "custom" && !v.stateless,
                      })
                    }
                    icon={<Trash2 className="size-3.5" />}
                  >
                    Delete
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Default Voice & Delivery (collapsible, collapsed by default) */}
      <section className="card overflow-hidden">
        <h2>
          <button
            type="button"
            aria-expanded={deliveryOpen}
            onClick={() => setDeliveryOpen((v) => !v)}
            className="flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left transition hover:bg-zinc-50/80 dark:hover:bg-zinc-800/40 sm:px-5"
          >
            <span className="flex min-w-0 items-start gap-2.5">
              <ChevronDown
                aria-hidden="true"
                className={`mt-0.5 size-4 shrink-0 text-zinc-500 transition-transform motion-reduce:transition-none ${
                  deliveryOpen ? "rotate-0" : "-rotate-90"
                }`}
              />
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                  Default Voice &amp; Delivery
                </span>
                <span className="mt-0.5 block text-xs text-zinc-500">
                  Configure your default narrator voice, delivery style, speed/pace, and usage guidance.
                </span>
              </span>
            </span>
            {s.active && (
              <Badge tone="green">
                {s.active.name} · {s.active.speed.toFixed(2)}×
              </Badge>
            )}
          </button>
        </h2>

        {deliveryOpen && (
          <div className="border-t border-zinc-200 p-4 dark:border-zinc-800 sm:p-5">
            {!s.profiles.length ? (
              <Alert tone="blue">
                No voice profiles yet. Expand <strong>Add Voice</strong> below to replicate, design, or pair a voice first.
              </Alert>
            ) : (
              <form onSubmit={handleSaveDefaultDelivery} className="space-y-4">
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Default voice to use">
                    <select
                      className="input"
                      value={selectedProfileId}
                      onChange={(e) => handleDefaultVoicePick(e.target.value)}
                    >
                      {s.profiles.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.name} ({v.kind === "custom" ? "Custom" : "Standard"})
                        </option>
                      ))}
                    </select>
                  </Field>

                  <div className="space-y-1.5">
                    <Field label="Delivery style">
                      <input
                        className="input"
                        value={voiceStyle}
                        onChange={(e) => setVoiceStyle(e.target.value)}
                        placeholder="clear, warm, confident product-demo narrator; unhurried pace"
                      />
                    </Field>
                    <div className="flex flex-wrap gap-1.5">
                      {STYLE_CHIPS.map((c) => (
                        <button
                          key={c.label}
                          type="button"
                          onClick={() => setVoiceStyle(c.style)}
                          className="rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-xs text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300 dark:hover:bg-zinc-800"
                        >
                          {c.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                <div className="rounded-xl border border-zinc-200 bg-zinc-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-950">
                  <PacingControl
                    label="Speed / Pace"
                    value={voiceSpeed}
                    onChange={setVoiceSpeed}
                    with={{
                      profile_id: selectedProfileId,
                      style: voiceStyle,
                    }}
                  />
                </div>

                <Field
                  label="When to use this voice (note / description)"
                  hint={`Helps ${hostAgentName()} decide automatically when to choose this voice profile.`}
                >
                  <textarea
                    className="input min-h-16"
                    value={voiceNote}
                    onChange={(e) => setVoiceNote(e.target.value)}
                    placeholder="Default voice for executive product demos, release briefings, and architecture walkthroughs."
                  />
                </Field>

                <div className="flex justify-end">
                  <Button
                    type="submit"
                    variant="primary"
                    busy={busy === "save-delivery"}
                    icon={<Save className="size-4" aria-hidden="true" />}
                  >
                    Save Default &amp; Delivery
                  </Button>
                </div>
              </form>
            )}
          </div>
        )}
      </section>

      {/* Add Voice: Replicate / Design & Remix / Pair Existing (collapsible, collapsed by default) */}
      <section className="card overflow-hidden">
        <h2>
          <button
            type="button"
            aria-expanded={addVoiceOpen}
            onClick={handleToggleAddVoice}
            className="flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left transition hover:bg-zinc-50/80 dark:hover:bg-zinc-800/40 sm:px-5"
          >
            <span className="flex min-w-0 items-start gap-2.5">
              <ChevronDown
                aria-hidden="true"
                className={`mt-0.5 size-4 shrink-0 text-zinc-500 transition-transform motion-reduce:transition-none ${
                  addVoiceOpen ? "rotate-0" : "-rotate-90"
                }`}
              />
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-zinc-900 dark:text-zinc-100">Add Voice</span>
                <span className="mt-0.5 block text-xs text-zinc-500">
                  Replicate your voice or Design a custom voice
                </span>
              </span>
            </span>
          </button>
        </h2>

        {addVoiceOpen && (
          <>
            <div className="border-t border-b border-zinc-200 px-4 pt-1 dark:border-zinc-800 sm:px-5">
              <div role="tablist" aria-label="Voice creation modes" className="studio-tablist">
                {modeItems.map((item, idx) => {
                  const Icon = item.icon;
                  const selected = mode === item.key;
                  return (
                    <button
                      key={item.key}
                      id={`voicelab-tab-${item.key}`}
                      ref={(el) => {
                        modeTabRefs.current[idx] = el;
                      }}
                      type="button"
                      role="tab"
                      aria-selected={selected}
                      tabIndex={selected ? 0 : -1}
                      onClick={() => setMode(item.key)}
                      onKeyDown={(e) => onModeKeyDown(idx, e)}
                      className="studio-tab"
                    >
                      <Icon className="size-3.5" aria-hidden="true" />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="space-y-4 p-4 sm:p-5">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Voice profile name *">
              <input
                name="voice_profile_name"
                className="input"
                value={voiceName}
                onChange={(e) => setVoiceName(e.target.value)}
                placeholder={
                  mode === "create"
                    ? "e.g. Executive Keynote Voice"
                    : mode === "design"
                      ? "e.g. Cloud Architecture Narrator"
                      : pickedVoice?.name || "My narrator voice"
                }
              />
            </Field>
            <Field label="Target credential / project">
              <select
                name="target_credential"
                className="input"
                value={keyId}
                onChange={(e) => {
                  setKeyId(e.target.value);
                  setPickedVoice(null);
                }}
                disabled={!s.keys.length}
              >
                {!s.keys.length && <option value="">No credentials saved</option>}
                {s.keys.map((k) => (
                  <option key={k.id} value={k.id}>
                    {credentialProviderLabel(k)} — {credentialSummaryLabel(k)}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          {mode === "create" && (
            <div role="tabpanel" aria-labelledby="voicelab-tab-create">
              <form method="post" onSubmit={handleCreateCustomVoice} className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field
                    label="Recording input device (local system)"
                    hint="Captures directly from the chosen OS microphone."
                  >
                    <div className="flex items-center gap-2">
                      <select
                        className="input"
                        aria-label="Recording input device"
                        value={selectedDeviceId}
                        disabled={recTarget !== null || (!audioDevices.length && loadingDevices)}
                        onChange={(e) => handleSelectDevice(e.target.value)}
                      >
                        {!audioDevices.length && <option value="">Detecting local microphones…</option>}
                        {audioDevices.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.name}
                            {d.recommended ? " (Recommended)" : ""}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={() => loadAudioDevices()}
                        disabled={loadingDevices || recTarget !== null}
                        title="Refresh local microphones"
                        className="inline-flex h-9 shrink-0 items-center gap-1 rounded-lg border border-zinc-300 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
                      >
                        <RefreshCw className={`size-3.5 ${loadingDevices ? "animate-spin" : ""}`} />
                        Refresh
                      </button>
                    </div>
                  </Field>

                  <Field
                    label="When to use this voice (optional)"
                    hint="Helps Antigravity decide automatically when to pick this voice."
                  >
                    <input
                      className="input"
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      placeholder="e.g. executive product demos and release briefings"
                    />
                  </Field>
                </div>

                <fieldset className="space-y-2">
                  <legend className="label">Voice storage mode</legend>
                  <div className="grid gap-2.5 sm:grid-cols-2">
                    <label
                      htmlFor="voice-store-stateful"
                      className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-xs transition ${
                        storeRemote
                          ? "border-brand-500 bg-brand-50/40 dark:bg-brand-700/15"
                          : "border-zinc-200 hover:border-brand-500/60 dark:border-zinc-800"
                      }`}
                    >
                      <input
                        type="radio"
                        id="voice-store-stateful"
                        name="voice_storage"
                        checked={storeRemote}
                        onChange={() => setStoreRemote(true)}
                        className="mt-0.5 size-3.5 shrink-0"
                      />
                      <span>
                        <span className="block font-semibold text-zinc-900 dark:text-zinc-100">
                          Project-stored (<code>voice_…</code> · Recommended)
                        </span>
                        <span className="mt-0.5 block text-zinc-500">
                          Saved in your AI Studio or Agent Platform project (1-year sliding TTL on use).
                        </span>
                      </span>
                    </label>

                    <label
                      htmlFor="voice-store-stateless"
                      className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-xs transition ${
                        !storeRemote
                          ? "border-brand-500 bg-brand-50/40 dark:bg-brand-700/15"
                          : "border-zinc-200 hover:border-brand-500/60 dark:border-zinc-800"
                      }`}
                    >
                      <input
                        type="radio"
                        id="voice-store-stateless"
                        name="voice_storage"
                        checked={!storeRemote}
                        onChange={() => setStoreRemote(false)}
                        className="mt-0.5 size-3.5 shrink-0"
                      />
                      <span>
                        <span className="block font-semibold text-zinc-900 dark:text-zinc-100">
                          Stateless keychain token (<code>voicekey_…</code>)
                        </span>
                        <span className="mt-0.5 block text-zinc-500">
                          Zero server-side biometric persistence; encrypted 7-day key saved in OS keychain.
                        </span>
                      </span>
                    </label>
                  </div>
                </fieldset>

                <div className="grid gap-3 md:grid-cols-2">
                  {/* Step 1: Reference calibration speech sample */}
                  <div className="flex flex-col justify-between gap-2 rounded-xl border border-zinc-200 p-3.5 dark:border-zinc-800">
                    <div className="space-y-2">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-semibold">1. Reference Calibration Sample</span>
                        {sampleClip ? (
                          sampleClip.secs > 0 && sampleClip.secs < 20 ? (
                            <span className="font-medium text-amber-600 dark:text-amber-400">
                              Recorded ({sampleClip.secs}s · 20s+ min recommended)
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 font-medium text-emerald-600 dark:text-emerald-400">
                              <CheckCircle2 className="size-3.5" /> Ready{sampleClip.secs ? ` (${sampleClip.secs}s)` : ""}
                            </span>
                          )
                        ) : (
                          <span className="text-zinc-500">Min 20s clear speech</span>
                        )}
                      </div>
                      <p className="text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">“{CALIBRATION_SCRIPT}”</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      <Button
                        type="button"
                        size="sm"
                        variant={recTarget === "sample" ? "danger" : "secondary"}
                        disabled={(recTarget !== null && recTarget !== "sample") || busy === "stop-capture"}
                        onClick={() => (recTarget === "sample" ? stopRecording() : startRecording("sample"))}
                        icon={recTarget === "sample" ? <Square className="size-3.5" /> : <Mic className="size-3.5" />}
                      >
                        {recTarget === "sample"
                          ? `Stop (${recElapsed}s / 20s+)`
                          : sampleClip
                            ? "Re-record Sample"
                            : "Record Sample"}
                      </Button>
                      {sampleClip?.blob && recTarget !== "sample" && (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          onClick={() => togglePreviewClip("sample")}
                          icon={playingTarget === "sample" ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
                        >
                          {playingTarget === "sample" ? "Stop" : "Play"}
                        </Button>
                      )}
                      <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800">
                        <Upload className="size-3.5" />
                        Upload WAV
                        <input
                          type="file"
                          accept="audio/*"
                          className="visually-hidden"
                          onChange={handleFileUpload("sample")}
                        />
                      </label>
                    </div>
                  </div>

                  {/* Step 2: Consent recording */}
                  <div className="flex flex-col justify-between gap-2 rounded-xl border border-zinc-200 p-3.5 dark:border-zinc-800">
                    <div className="space-y-2">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="font-semibold">2. Consent Statement</span>
                        {consentClip ? (
                          <span className="inline-flex items-center gap-1 font-medium text-emerald-600 dark:text-emerald-400">
                            <CheckCircle2 className="size-3.5" /> Ready{consentClip.secs ? ` (${consentClip.secs}s)` : ""}
                          </span>
                        ) : (
                          <span className="text-zinc-500">Required by Gemini</span>
                        )}
                      </div>
                      <p className="text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">“{CONSENT_PHRASE}”</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      <Button
                        type="button"
                        size="sm"
                        variant={recTarget === "consent" ? "danger" : "secondary"}
                        disabled={(recTarget !== null && recTarget !== "consent") || busy === "stop-capture"}
                        onClick={() => (recTarget === "consent" ? stopRecording() : startRecording("consent"))}
                        icon={recTarget === "consent" ? <Square className="size-3.5" /> : <Mic className="size-3.5" />}
                      >
                        {recTarget === "consent"
                          ? `Stop (${recElapsed}s)`
                          : consentClip
                            ? "Re-record Consent"
                            : "Record Consent"}
                      </Button>
                      {consentClip?.blob && recTarget !== "consent" && (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          onClick={() => togglePreviewClip("consent")}
                          icon={
                            playingTarget === "consent" ? <Pause className="size-3.5" /> : <Play className="size-3.5" />
                          }
                        >
                          {playingTarget === "consent" ? "Stop" : "Play"}
                        </Button>
                      )}
                      <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800">
                        <Upload className="size-3.5" />
                        Upload WAV
                        <input
                          type="file"
                          accept="audio/*"
                          className="visually-hidden"
                          onChange={handleFileUpload("consent")}
                        />
                      </label>
                    </div>
                  </div>
                </div>

                <HalVoiceMeter
                  telemetry={liveTelemetry}
                  recording={recTarget !== null}
                  testingMic={testingMic}
                  onToggleTestMic={handleToggleTestMic}
                />

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <p className="text-xs text-zinc-500">
                    Requires both the reference calibration sample and the spoken consent statement without background echo.
                  </p>
                  <Button
                    type="submit"
                    variant="primary"
                    busy={busy === "create-voice"}
                    disabled={!s.keys.length || recTarget !== null}
                    icon={<Plus className="size-4" />}
                  >
                    Create &amp; Verify Replicated Voice
                  </Button>
                </div>
              </form>
            </div>
          )}

          {mode === "design" && (
            <div role="tabpanel" aria-labelledby="voicelab-tab-design">
              <form method="post" onSubmit={handleDesignVoice} className="space-y-4">
                <div className="space-y-1.5">
                  <Field
                    label="Voice persona or remix prompt *"
                    hint="Describe age, accent, vocal timbre, and persona — or specify relative adjustments when a base voice is provided below."
                  >
                    <textarea
                      name="voice_design_prompt"
                      className="input min-h-24"
                      required
                      value={designPrompt}
                      onChange={(e) => setDesignPrompt(e.target.value)}
                      placeholder="A warm, confident product keynote narrator with a crisp mid-Atlantic accent, smooth baritone resonance, and calm authority."
                    />
                  </Field>
                  <div className="flex flex-wrap gap-1.5">
                    {DESIGN_PRESETS.map((preset) => (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => {
                          setDesignPrompt(preset.prompt);
                          if (!voiceName.trim()) setVoiceName(preset.label);
                        }}
                        className="rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-xs text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300 dark:hover:bg-zinc-800"
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <Field
                    label="Base voice to remix (optional)"
                    hint="Leave empty for a brand-new voice, or enter e.g. Puck, Kore, or voice_…"
                  >
                    <input
                      name="base_voice"
                      className="input font-mono"
                      autoCorrect="off"
                      autoCapitalize="none"
                      spellCheck={false}
                      list="remix-base-voices"
                      value={baseVoice}
                      onChange={(e) => setBaseVoice(e.target.value)}
                      placeholder="Optional (e.g. Puck)"
                    />
                    <datalist id="remix-base-voices">
                      {[...storedCustomVoiceIds, ...REMIX_BASE_SUGGESTIONS].map((vid) => (
                        <option key={vid} value={vid} />
                      ))}
                    </datalist>
                  </Field>

                  <Field label="Default delivery style">
                    <input
                      name="design_style"
                      className="input"
                      value={designStyle}
                      onChange={(e) => setDesignStyle(e.target.value)}
                    />
                  </Field>

                  <Field label="When to use this voice (optional)">
                    <input
                      name="design_description"
                      className="input"
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      placeholder="e.g. technical overviews"
                    />
                  </Field>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  <span className="text-xs text-zinc-500">
                    Generates a persistent <code>voice_…</code> profile via <code>gemini-3.8-flash-tts</code> Voice Design.
                  </span>
                  <Button
                    type="submit"
                    variant="primary"
                    busy={busy === "design-voice"}
                    disabled={!s.keys.length}
                    icon={<Wand2 className="size-4" />}
                  >
                    {baseVoice.trim() ? "Remix & Verify Voice" : "Design & Verify Voice"}
                  </Button>
                </div>
              </form>
            </div>
          )}

          {mode === "pair" && (
            <div role="tabpanel" aria-labelledby="voicelab-tab-pair">
              <form method="post" onSubmit={handlePairExisting} className="space-y-4">
                {keyId ? (
                  <VoicePicker
                    keyId={keyId}
                    value={pickedVoice?.id ?? ""}
                    onPick={(v) => {
                      setPickedVoice(v);
                      if (!voiceName.trim()) setVoiceName(v.name);
                    }}
                  />
                ) : (
                  <Alert tone="blue">
                    Connect AI Studio or Google Cloud Agent Platform in the Auth tab first to browse voices.
                  </Alert>
                )}

                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="When to use this voice">
                    <input
                      className="input"
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                      placeholder="Optional description for agents"
                    />
                  </Field>
                  <Field label="Delivery style">
                    <input className="input" value={pairStyle} onChange={(e) => setPairStyle(e.target.value)} />
                  </Field>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3">
                  {pickedVoice && (
                    <PacingControl
                      value={pairSpeed}
                      onChange={setPairSpeed}
                      with={{ key_id: keyId, voice: pickedVoice.id, style: pairStyle }}
                    />
                  )}
                  <Button
                    type="submit"
                    variant="primary"
                    className="ml-auto"
                    busy={busy === "pair-voice"}
                    disabled={!keyId || !pickedVoice}
                    icon={<Plus className="size-4" />}
                  >
                    Save Paired Voice
                  </Button>
                </div>
              </form>
            </div>
          )}
            </div>
          </>
        )}
      </section>

      <PronunciationGlossary canSpeak={!s.setup_needed} />

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete voice profile"
        body={`Remove "${deleteTarget?.name || ""}" from Voice Demo Studio? Existing rendered MP4 files remain on disk.`}
        checkboxLabel={
          deleteTarget?.canDeleteRemote
            ? "Also delete this custom voice from the linked AI Studio / Agent Platform project"
            : undefined
        }
        confirmLabel="Delete Voice"
        busy={busy === "delete-voice"}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={(deleteRemote) => {
          if (!deleteTarget) return;
          const id = deleteTarget.id;
          run("delete-voice", async () => {
            updateSettings(await api.deleteProfile(id, deleteRemote));
            setDeleteTarget(null);
            setMsg({ tone: "blue", text: "Voice deleted." });
          });
        }}
      />
    </div>
  );
}
