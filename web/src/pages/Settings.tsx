import { FolderOpen, Palette, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type BrandTheme, type Settings } from "../api";
import { Alert, Button, Field } from "../components/ui";

export default function SettingsPage({ onChange }: { onChange: (s: Settings) => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [brands, setBrands] = useState<BrandTheme[]>([]);
  const [outputDir, setOutputDir] = useState("");
  const [defaultRes, setDefaultRes] = useState<"1080p" | "4k">("1080p");
  const [defaultBrandId, setDefaultBrandId] = useState("");
  const [audience, setAudience] = useState("");
  const [thankYouSub, setThankYouSub] = useState("Thanks for watching.");
  const [ttsModel, setTtsModel] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ tone: "red" | "blue"; text: string } | null>(null);

  const hydrate = (next: Settings) => {
    setS(next);
    onChange(next);
    setOutputDir(next.output_dir);
    setDefaultRes(next.default_resolution || "1080p");
    setDefaultBrandId(next.default_brand_id || "");
    setAudience(next.audience);
    setThankYouSub(next.thank_you_subtitle ?? "Thanks for watching.");
    setTtsModel(next.tts_model);
  };

  useEffect(() => {
    api.settings().then((loaded) => hydrate(loaded)).catch(() => {});
    api.brands().then((res) => setBrands(res.brands || [])).catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (s && !s.setup_needed) {
      api
        .models()
        .then((m) => setModels(m.filter((x) => x.methods.includes("generateContent")).map((x) => x.name)))
        .catch(() => {});
    }
  }, [s?.setup_needed]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!s) return null;

  const handleBrowseOutput = async () => {
    setMsg(null);
    setBusy("browse");
    try {
      const r = await api.chooseOutputDir();
      if (!r.canceled && r.path) {
        setOutputDir(r.path);
      }
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("save");
    setMsg(null);
    try {
      const latest = await api.saveSettings({
        output_dir: outputDir.trim() || s.output_dir,
        default_resolution: defaultRes,
        default_brand_id: defaultBrandId,
        audience,
        thank_you_subtitle: thankYouSub.trim() || "Thanks for watching.",
        tts_model: ttsModel.trim() || s.tts_model,
      });

      hydrate(latest);
      setMsg({
        tone: "blue",
        text: "Settings saved.",
      });
    } catch (e2) {
      setMsg({ tone: "red", text: (e2 as Error).message });
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <p className="mt-0.5 text-xs text-zinc-500">
          Configure your output path, default video resolution, default presentation template, default audience, and text-to-speech model.
        </p>
      </div>

      {msg && (
        <div role="status" aria-live="polite">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-4">
        <section className="card space-y-4 p-4 sm:p-5">
          <h2 className="text-sm font-semibold">Output Path, Resolution &amp; Defaults</h2>

          <Field label="Output path" hint="Rendered MP4 videos and frame caches are saved here.">
            <div className="flex gap-2">
              <input
                className="input font-mono"
                value={outputDir}
                onChange={(e) => setOutputDir(e.target.value)}
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
              />
              <Button
                type="button"
                variant="secondary"
                busy={busy === "browse"}
                icon={<FolderOpen className="size-4" />}
                onClick={handleBrowseOutput}
              >
                Browse…
              </Button>
            </div>
          </Field>

          <fieldset className="space-y-2">
            <legend className="label">Default video resolution</legend>
            <div className="flex flex-wrap gap-3">
              <label
                htmlFor="default-res-1080p"
                className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-300 px-3 py-2 text-xs dark:border-zinc-700"
              >
                <input
                  type="radio"
                  id="default-res-1080p"
                  name="default-resolution"
                  value="1080p"
                  checked={defaultRes === "1080p"}
                  onChange={() => setDefaultRes("1080p")}
                />
                <span>1080p · Full HD (1920×1080)</span>
              </label>
              <label
                htmlFor="default-res-4k"
                className="flex cursor-pointer items-center gap-2 rounded-lg border border-zinc-300 px-3 py-2 text-xs dark:border-zinc-700"
              >
                <input
                  type="radio"
                  id="default-res-4k"
                  name="default-resolution"
                  value="4k"
                  checked={defaultRes === "4k"}
                  onChange={() => setDefaultRes("4k")}
                />
                <span>4K · Ultra HD (3840×2160)</span>
              </label>
            </div>
          </fieldset>

          <Field
            label="Default presentation template"
            hint="Applied automatically to new renders unless overridden per project. Import or customize templates in the Templates tab."
          >
            <div className="flex flex-wrap items-center gap-2">
              <select
                className="input !w-auto min-w-60 text-xs sm:text-sm"
                value={defaultBrandId}
                onChange={(e) => setDefaultBrandId(e.target.value)}
              >
                <option value="">Standard Google Cloud styling</option>
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name} ({b.source_kind})
                  </option>
                ))}
              </select>
              <Link
                to="/templates"
                className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:hover:bg-zinc-800"
              >
                <Palette className="size-3.5" />
                Open Templates
              </Link>
            </div>
          </Field>

          <Field
            label="Default audience for video"
            hint="Shapes narration depth, tone, and how much background context each script includes."
          >
            <textarea
              className="input min-h-16"
              value={audience}
              onChange={(e) => setAudience(e.target.value)}
            />
          </Field>

          <Field
            label="Closing Thank-You slide subtitle"
            hint="Shown on the auto-appended closing Thank you card when a script does not define its own ending card."
          >
            <input
              name="thank_you_subtitle"
              className="input"
              value={thankYouSub}
              onChange={(e) => setThankYouSub(e.target.value)}
              placeholder="Thanks for watching."
            />
          </Field>

          <div className="space-y-1.5">
            <Field
              label="Text-to-speech model"
              hint="Synthesizes voice narration across AI Studio and Google Cloud Agent Platform."
            >
              <input
                name="tts_model"
                className="input font-mono"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={ttsModel}
                onChange={(e) => setTtsModel(e.target.value)}
                list="models"
              />
            </Field>
            <div className="flex flex-wrap gap-1.5">
              {["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview"].map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setTtsModel(m)}
                  className="rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 font-mono text-xs text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-300 dark:hover:bg-zinc-800"
                >
                  {m}
                </button>
              ))}
            </div>
          </div>
          <datalist id="models">
            {models.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </section>

        <div className="flex justify-end">
          <Button type="submit" variant="primary" busy={busy === "save"} icon={<Save className="size-4" />}>
            Save Settings
          </Button>
        </div>
      </form>
    </div>
  );
}
