import { CheckCircle2, FileUp, FolderOpen, Globe, Palette, Plus, Save, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  api,
  brandPreviewUrl,
  type BrandTheme,
  type CardLayout,
  type LowerThirdMode,
  type Settings,
  type WatermarkPosition,
} from "../api";
import { Alert, Badge, Button, Field } from "../components/ui";

export default function SettingsPage({ onChange }: { onChange: (s: Settings) => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [outputDir, setOutputDir] = useState("");
  const [defaultRes, setDefaultRes] = useState<"1080p" | "4k">("1080p");
  const [audience, setAudience] = useState("");
  const [thankYouSub, setThankYouSub] = useState("Thanks for watching.");
  const [ttsModel, setTtsModel] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ tone: "red" | "blue"; text: string } | null>(null);

  // Brand themes state
  const [brands, setBrands] = useState<BrandTheme[]>([]);
  const [defaultBrandId, setDefaultBrandId] = useState<string>("");
  const [selectedBrandId, setSelectedBrandId] = useState<string>("");
  const [previewRole, setPreviewRole] = useState<"intro" | "content" | "closing">("intro");
  const [previewRev, setPreviewRev] = useState(0);
  const [gslidesUrl, setGslidesUrl] = useState("");
  const [importName, setImportName] = useState("");
  const [brandBusy, setBrandBusy] = useState("");
  const [brandMsg, setBrandMsg] = useState<{ tone: "red" | "blue"; text: string } | null>(null);
  const pptxInputRef = useRef<HTMLInputElement | null>(null);
  const logoInputRef = useRef<HTMLInputElement | null>(null);

  const hydrate = (next: Settings) => {
    setS(next);
    onChange(next);
    setOutputDir(next.output_dir);
    setDefaultRes(next.default_resolution || "1080p");
    setAudience(next.audience);
    setThankYouSub(next.thank_you_subtitle ?? "Thanks for watching.");
    setTtsModel(next.tts_model);
    setDefaultBrandId(next.default_brand_id || "");
  };

  const loadBrands = async (selectId?: string) => {
    try {
      const res = await api.brands();
      setBrands(res.brands || []);
      setDefaultBrandId(res.default_brand_id || "");
      if (selectId) {
        setSelectedBrandId(selectId);
      } else if (!selectedBrandId && res.brands?.length) {
        setSelectedBrandId(res.default_brand_id || res.brands[0].id);
      }
    } catch {
      /* ignore */
    }
  };

  useEffect(() => {
    api.settings().then((loaded) => hydrate(loaded)).catch(() => {});
    loadBrands();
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

  const selectedBrand = brands.find((b) => b.id === selectedBrandId) || null;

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

  const handlePptxImport = async (file: File | undefined) => {
    if (!file) return;
    setBrandMsg(null);
    setBrandBusy("pptx");
    try {
      const created = await api.importBrandPptxUpload(file, { name: importName.trim() || undefined });
      setImportName("");
      await loadBrands(created.id);
      setPreviewRev((n) => n + 1);
      setBrandMsg({ tone: "blue", text: `Imported PowerPoint template "${created.name}".` });
    } catch (e) {
      setBrandMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBrandBusy("");
      if (pptxInputRef.current) pptxInputRef.current.value = "";
    }
  };

  const handleGslidesImport = async () => {
    if (!gslidesUrl.trim()) return;
    setBrandMsg(null);
    setBrandBusy("gslides");
    try {
      const created = await api.importBrandGslides({
        url_or_id: gslidesUrl.trim(),
        name: importName.trim() || undefined,
      });
      setGslidesUrl("");
      setImportName("");
      await loadBrands(created.id);
      setPreviewRev((n) => n + 1);
      setBrandMsg({ tone: "blue", text: `Imported Google Slides template "${created.name}".` });
    } catch (e) {
      setBrandMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBrandBusy("");
    }
  };

  const handleCreateManualBrand = async () => {
    setBrandMsg(null);
    setBrandBusy("manual");
    try {
      const created = await api.createBrand({
        name: importName.trim() || `Custom Brand ${brands.length + 1}`,
        card_layout: "left_accent",
      });
      setImportName("");
      await loadBrands(created.id);
      setPreviewRev((n) => n + 1);
      setBrandMsg({ tone: "blue", text: `Created brand theme "${created.name}".` });
    } catch (e) {
      setBrandMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBrandBusy("");
    }
  };

  const patchSelectedBrand = async (patch: Partial<BrandTheme>) => {
    if (!selectedBrand) return;
    setBrandMsg(null);
    try {
      const updated = await api.updateBrand(selectedBrand.id, patch);
      setBrands((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
      setPreviewRev((n) => n + 1);
    } catch (e) {
      setBrandMsg({ tone: "red", text: (e as Error).message });
    }
  };

  const handleUploadLogo = async (file: File | undefined) => {
    if (!selectedBrand || !file) return;
    setBrandMsg(null);
    setBrandBusy("logo");
    try {
      const updated = await api.uploadBrandLogo(selectedBrand.id, file);
      setBrands((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
      setPreviewRev((n) => n + 1);
      setBrandMsg({ tone: "blue", text: "Brand logo updated." });
    } catch (e) {
      setBrandMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBrandBusy("");
      if (logoInputRef.current) logoInputRef.current.value = "";
    }
  };

  const handleSetDefaultBrand = async (bid: string) => {
    setBrandMsg(null);
    try {
      const latest = await api.saveSettings({ default_brand_id: bid });
      hydrate(latest);
      setBrandMsg({
        tone: "blue",
        text: bid ? "Default brand theme updated." : "Default reset to standard Google Cloud styling.",
      });
    } catch (e) {
      setBrandMsg({ tone: "red", text: (e as Error).message });
    }
  };

  const handleDeleteBrand = async (bid: string) => {
    setBrandMsg(null);
    try {
      await api.deleteBrand(bid);
      const next = brands.filter((b) => b.id !== bid);
      setBrands(next);
      if (selectedBrandId === bid) setSelectedBrandId(next[0]?.id || "");
      if (defaultBrandId === bid) setDefaultBrandId("");
      setBrandMsg({ tone: "blue", text: "Brand theme removed." });
    } catch (e) {
      setBrandMsg({ tone: "red", text: (e as Error).message });
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <p className="mt-0.5 text-xs text-zinc-500">
          Configure output path, resolution, audience, TTS model, and custom Brand Themes imported from PowerPoint or Google Slides.
        </p>
      </div>

      {msg && (
        <div role="status" aria-live="polite">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-4">
        {/* Output Path, Resolution & Audience */}
        <section className="card space-y-4 p-4 sm:p-5">
          <h2 className="text-sm font-semibold">Output Path, Resolution &amp; Audience</h2>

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

      {/* Custom Brand Themes & Watermarks */}
      <section className="card space-y-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <Palette className="size-4 text-blue-600 dark:text-blue-400" />
              Brand Themes &amp; Watermarks
            </h2>
            <p className="mt-0.5 text-xs text-zinc-500">
              Import directly from a Microsoft PowerPoint template (<code>.pptx</code>, <code>.potx</code>, <code>.thmx</code>) offline or natively from a Google Slides URL/ID.
            </p>
          </div>
          {defaultBrandId && (
            <Button size="sm" variant="secondary" onClick={() => handleSetDefaultBrand("")}>
              Reset Default to Standard
            </Button>
          )}
        </div>

        {brandMsg && <Alert tone={brandMsg.tone}>{brandMsg.text}</Alert>}

        {/* Importers */}
        <div className="grid gap-3 rounded-xl border border-zinc-200 bg-zinc-50/60 p-3.5 sm:grid-cols-2 dark:border-zinc-800 dark:bg-zinc-900/40">
          <div className="space-y-2">
            <div className="text-xs font-medium text-zinc-700 dark:text-zinc-300">Import from PowerPoint (100% local)</div>
            <input
              className="input text-xs"
              placeholder="Optional brand name (defaults to filename)"
              value={importName}
              onChange={(e) => setImportName(e.target.value)}
            />
            <div className="flex flex-wrap gap-2">
              <input
                ref={pptxInputRef}
                type="file"
                accept=".pptx,.potx,.thmx"
                className="hidden"
                onChange={(e) => handlePptxImport(e.target.files?.[0])}
              />
              <Button
                type="button"
                size="sm"
                variant="secondary"
                busy={brandBusy === "pptx"}
                icon={<FileUp className="size-3.5" />}
                onClick={() => pptxInputRef.current?.click()}
              >
                Upload .pptx / .potx / .thmx
              </Button>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                busy={brandBusy === "manual"}
                icon={<Plus className="size-3.5" />}
                onClick={handleCreateManualBrand}
              >
                Blank Theme
              </Button>
            </div>
          </div>

          <div className="space-y-2">
            <div className="text-xs font-medium text-zinc-700 dark:text-zinc-300">Import from Google Slides (native)</div>
            <div className="flex gap-2">
              <input
                className="input text-xs"
                placeholder="https://docs.google.com/presentation/d/…"
                value={gslidesUrl}
                onChange={(e) => setGslidesUrl(e.target.value)}
              />
              <Button
                type="button"
                size="sm"
                variant="primary"
                busy={brandBusy === "gslides"}
                disabled={!gslidesUrl.trim()}
                icon={<Globe className="size-3.5" />}
                onClick={handleGslidesImport}
              >
                Import
              </Button>
            </div>
          </div>
        </div>

        {/* Saved brands strip */}
        {brands.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {brands.map((b) => {
              const active = b.id === selectedBrandId;
              const isDef = b.id === defaultBrandId;
              return (
                <button
                  key={b.id}
                  type="button"
                  onClick={() => {
                    setSelectedBrandId(b.id);
                    setPreviewRev((n) => n + 1);
                  }}
                  className={`flex items-center gap-2 rounded-lg border px-3 py-1.5 text-xs transition ${
                    active
                      ? "border-blue-500 bg-blue-50 text-blue-900 dark:border-blue-400 dark:bg-blue-950/40 dark:text-blue-200"
                      : "border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
                  }`}
                >
                  <span className="flex items-center gap-0.5">
                    {(b.accent_colors || []).slice(0, 3).map((hex, i) => (
                      <span
                        key={`${hex}-${i}`}
                        className="inline-block size-2.5 rounded-full border border-black/15"
                        style={{ backgroundColor: hex }}
                      />
                    ))}
                  </span>
                  <span className="font-medium">{b.name}</span>
                  <Badge tone="zinc">{b.source_kind}</Badge>
                  {isDef && <Badge tone="green">Default</Badge>}
                </button>
              );
            })}
          </div>
        )}

        {/* Selected brand editor + live preview */}
        {selectedBrand && (
          <div className="grid gap-4 rounded-xl border border-zinc-200 p-4 lg:grid-cols-2 dark:border-zinc-800">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="font-medium text-sm">{selectedBrand.name}</div>
                <div className="flex gap-1.5">
                  {defaultBrandId !== selectedBrand.id && (
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={<CheckCircle2 className="size-3.5" />}
                      onClick={() => handleSetDefaultBrand(selectedBrand.id)}
                    >
                      Set Default
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={<Trash2 className="size-3.5" />}
                    onClick={() => handleDeleteBrand(selectedBrand.id)}
                  >
                    Delete
                  </Button>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <Field label="Card layout">
                  <select
                    className="input text-xs"
                    value={selectedBrand.card_layout}
                    onChange={(e) => patchSelectedBrand({ card_layout: e.target.value as CardLayout })}
                  >
                    <option value="template_backdrop">Template Backdrop</option>
                    <option value="classic">Classic Top Bar</option>
                    <option value="left_accent">Left Accent Stripe</option>
                    <option value="editorial">Centered Editorial</option>
                  </select>
                </Field>
                <Field label="Primary accent">
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      className="h-8 w-10 cursor-pointer rounded border border-zinc-300 bg-transparent"
                      value={selectedBrand.accent_colors[0] || "#1A73E8"}
                      onChange={(e) =>
                        patchSelectedBrand({
                          accent_colors: [e.target.value, ...selectedBrand.accent_colors.slice(1)],
                          kicker_color: e.target.value,
                        })
                      }
                    />
                    <code className="text-xs">{selectedBrand.accent_colors[0]}</code>
                  </div>
                </Field>
              </div>

              {/* Watermark controls */}
              <div className="space-y-2 rounded-lg border border-zinc-200/80 p-3 dark:border-zinc-800">
                <div className="flex items-center justify-between">
                  <label className="flex items-center gap-2 text-xs font-medium">
                    <input
                      type="checkbox"
                      checked={selectedBrand.watermark_enabled}
                      onChange={(e) => patchSelectedBrand({ watermark_enabled: e.target.checked })}
                    />
                    Corner logo watermark
                  </label>
                  <input
                    ref={logoInputRef}
                    type="file"
                    accept="image/png,image/svg+xml,image/jpeg,image/webp"
                    className="hidden"
                    onChange={(e) => handleUploadLogo(e.target.files?.[0])}
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    busy={brandBusy === "logo"}
                    icon={<Upload className="size-3.5" />}
                    onClick={() => logoInputRef.current?.click()}
                  >
                    {selectedBrand.logo_file ? "Replace Logo" : "Upload Logo"}
                  </Button>
                </div>

                <div className="grid grid-cols-3 gap-2">
                  <Field label="Corner">
                    <select
                      className="input text-xs"
                      value={selectedBrand.watermark_position}
                      onChange={(e) =>
                        patchSelectedBrand({ watermark_position: e.target.value as WatermarkPosition })
                      }
                    >
                      <option value="bottom-right">Bottom Right</option>
                      <option value="top-right">Top Right</option>
                      <option value="bottom-left">Bottom Left</option>
                      <option value="top-left">Top Left</option>
                    </select>
                  </Field>
                  <Field label={`Opacity (${Math.round(selectedBrand.watermark_opacity * 100)}%)`}>
                    <input
                      type="range"
                      min={0.15}
                      max={1}
                      step={0.05}
                      value={selectedBrand.watermark_opacity}
                      onChange={(e) => patchSelectedBrand({ watermark_opacity: parseFloat(e.target.value) })}
                    />
                  </Field>
                  <Field label={`Size (${Math.round(selectedBrand.watermark_scale * 100)}%)`}>
                    <input
                      type="range"
                      min={0.05}
                      max={0.22}
                      step={0.01}
                      value={selectedBrand.watermark_scale}
                      onChange={(e) => patchSelectedBrand({ watermark_scale: parseFloat(e.target.value) })}
                    />
                  </Field>
                </div>
              </div>

              {/* Lower-third speaker badge */}
              <div className="space-y-2 rounded-lg border border-zinc-200/80 p-3 dark:border-zinc-800">
                <label className="flex items-center gap-2 text-xs font-medium">
                  <input
                    type="checkbox"
                    checked={selectedBrand.lower_third_enabled}
                    onChange={(e) => patchSelectedBrand({ lower_third_enabled: e.target.checked })}
                  />
                  Lower-third speaker badge
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    className="input text-xs"
                    placeholder="Speaker name"
                    value={selectedBrand.speaker_name}
                    onChange={(e) =>
                      setBrands((prev) =>
                        prev.map((b) => (b.id === selectedBrand.id ? { ...b, speaker_name: e.target.value } : b)),
                      )
                    }
                    onBlur={(e) => patchSelectedBrand({ speaker_name: e.target.value })}
                  />
                  <input
                    className="input text-xs"
                    placeholder="Title / Team"
                    value={selectedBrand.speaker_title}
                    onChange={(e) =>
                      setBrands((prev) =>
                        prev.map((b) => (b.id === selectedBrand.id ? { ...b, speaker_title: e.target.value } : b)),
                      )
                    }
                    onBlur={(e) => patchSelectedBrand({ speaker_title: e.target.value })}
                  />
                </div>
                <select
                  className="input text-xs"
                  value={selectedBrand.lower_third_mode}
                  onChange={(e) => patchSelectedBrand({ lower_third_mode: e.target.value as LowerThirdMode })}
                >
                  <option value="intro_only">Show on opening card only</option>
                  <option value="all_segments">Show across all segments</option>
                </select>
              </div>
            </div>

            {/* Live card preview */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-zinc-600 dark:text-zinc-400">Live card preview</span>
                <div className="flex gap-1">
                  {(["intro", "content", "closing"] as const).map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => setPreviewRole(r)}
                      className={`rounded px-2 py-0.5 text-xs capitalize ${
                        previewRole === r
                          ? "bg-blue-600 text-white"
                          : "bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300"
                      }`}
                    >
                      {r}
                    </button>
                  ))}
                </div>
              </div>
              <div className="overflow-hidden rounded-lg border border-zinc-200 bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-950">
                <img
                  src={brandPreviewUrl(selectedBrand.id, previewRole, previewRev)}
                  alt={`${selectedBrand.name} ${previewRole} preview`}
                  className="aspect-video w-full object-cover"
                />
              </div>
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-zinc-500">
                <span>Fonts: {selectedBrand.heading_font || "System"} / {selectedBrand.body_font || "System"}</span>
                <span>·</span>
                <span>Backdrops: {[selectedBrand.intro_bg_file && "intro", selectedBrand.content_bg_file && "content", selectedBrand.closing_bg_file && "closing"].filter(Boolean).join(", ") || "synthetic"}</span>
              </div>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
