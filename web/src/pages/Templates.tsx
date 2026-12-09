import {
  CheckCircle2,
  FileUp,
  Globe,
  Palette,
  Plus,
  RotateCcw,
  Star,
  Trash2,
  Upload,
} from "lucide-react";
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
import { ConfirmDialog } from "../components/ConfirmDialog";
import { Alert, Badge, Button, Empty, Field } from "../components/ui";

export default function TemplatesPage({ onChange }: { onChange: (s: Settings) => void }) {
  const [brands, setBrands] = useState<BrandTheme[]>([]);
  const [defaultBrandId, setDefaultBrandId] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [previewRole, setPreviewRole] = useState<"intro" | "content" | "closing">("intro");
  const [previewRev, setPreviewRev] = useState(0);

  // Importer state
  const [importName, setImportName] = useState("");
  const [setImportedDefault, setSetImportedDefault] = useState(false);
  const [gslidesUrl, setGslidesUrl] = useState("");
  const [dragging, setDragging] = useState(false);

  // Feedback & modal state
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ tone: "red" | "blue"; text: string } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<BrandTheme | null>(null);

  const pptxInputRef = useRef<HTMLInputElement | null>(null);
  const logoInputRef = useRef<HTMLInputElement | null>(null);

  const loadBrands = async (selectId?: string) => {
    try {
      const res = await api.brands();
      setBrands(res.brands || []);
      setDefaultBrandId(res.default_brand_id || "");
      if (selectId) {
        setSelectedId(selectId);
      } else if (!selectedId && res.brands?.length) {
        setSelectedId(res.default_brand_id || res.brands[0].id);
      } else if (selectedId && !res.brands?.some((b) => b.id === selectedId)) {
        setSelectedId(res.brands?.[0]?.id || "");
      }
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    }
  };

  useEffect(() => {
    loadBrands();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const selected = brands.find((b) => b.id === selectedId) || null;
  const defaultBrand = brands.find((b) => b.id === defaultBrandId) || null;

  const syncSettings = async () => {
    try {
      onChange(await api.settings());
    } catch {
      /* ignore */
    }
  };

  const handlePptxFile = async (file: File | undefined) => {
    if (!file) return;
    setMsg(null);
    setBusy("pptx");
    try {
      const created = await api.importBrandPptxUpload(file, {
        name: importName.trim() || undefined,
        set_as_default: setImportedDefault,
      });
      setImportName("");
      await loadBrands(created.id);
      if (setImportedDefault) await syncSettings();
      setPreviewRev((n) => n + 1);
      setMsg({
        tone: "blue",
        text: `Imported PowerPoint template "${created.name}"${setImportedDefault ? " and set as default" : ""}.`,
      });
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
      if (pptxInputRef.current) pptxInputRef.current.value = "";
    }
  };

  const handleGslidesImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!gslidesUrl.trim()) return;
    setMsg(null);
    setBusy("gslides");
    try {
      const created = await api.importBrandGslides({
        url_or_id: gslidesUrl.trim(),
        name: importName.trim() || undefined,
        set_as_default: setImportedDefault,
      });
      setGslidesUrl("");
      setImportName("");
      await loadBrands(created.id);
      if (setImportedDefault) await syncSettings();
      setPreviewRev((n) => n + 1);
      setMsg({
        tone: "blue",
        text: `Imported Google Slides template "${created.name}"${setImportedDefault ? " and set as default" : ""}.`,
      });
    } catch (e2) {
      setMsg({ tone: "red", text: (e2 as Error).message });
    } finally {
      setBusy("");
    }
  };

  const handleCreateManual = async () => {
    setMsg(null);
    setBusy("manual");
    try {
      const created = await api.createBrand({
        name: importName.trim() || `Custom Template ${brands.length + 1}`,
        card_layout: "left_accent",
        set_as_default: setImportedDefault,
      });
      setImportName("");
      await loadBrands(created.id);
      if (setImportedDefault) await syncSettings();
      setPreviewRev((n) => n + 1);
      setMsg({ tone: "blue", text: `Created blank brand template "${created.name}".` });
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
    }
  };

  const handleSetDefault = async (bid: string) => {
    setMsg(null);
    setBusy(`default:${bid}`);
    try {
      const updatedSettings = await api.saveSettings({ default_brand_id: bid });
      onChange(updatedSettings);
      setDefaultBrandId(bid);
      const bName = brands.find((b) => b.id === bid)?.name;
      setMsg({
        tone: "blue",
        text: bid
          ? `"${bName || "Template"}" is now the default template for all new renders.`
          : "Reset default template to standard Google Cloud styling.",
      });
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    const target = deleteTarget;
    setMsg(null);
    setBusy("delete");
    try {
      await api.deleteBrand(target.id);
      const next = brands.filter((b) => b.id !== target.id);
      setBrands(next);
      if (selectedId === target.id) setSelectedId(next[0]?.id || "");
      if (defaultBrandId === target.id) {
        setDefaultBrandId("");
        await syncSettings();
      }
      setDeleteTarget(null);
      setMsg({ tone: "blue", text: `Deleted template "${target.name}".` });
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
    }
  };

  const patchSelected = async (patch: Partial<BrandTheme>) => {
    if (!selected) return;
    setMsg(null);
    try {
      const updated = await api.updateBrand(selected.id, patch);
      setBrands((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
      setPreviewRev((n) => n + 1);
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    }
  };

  const handleUploadLogo = async (file: File | undefined) => {
    if (!selected || !file) return;
    setMsg(null);
    setBusy("logo");
    try {
      const updated = await api.uploadBrandLogo(selected.id, file);
      setBrands((prev) => prev.map((b) => (b.id === updated.id ? updated : b)));
      setPreviewRev((n) => n + 1);
      setMsg({ tone: "blue", text: `Updated logo watermark for "${updated.name}".` });
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
      if (logoInputRef.current) logoInputRef.current.value = "";
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Presentation Templates</h1>
          <p className="mt-0.5 text-xs text-zinc-500">
            Import brand templates natively from Microsoft PowerPoint or Google Slides, set your default template, and customize watermarks &amp; speaker badges.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex items-center gap-1.5 rounded-full border border-zinc-200 bg-white px-3 py-1 text-xs dark:border-zinc-700 dark:bg-zinc-900">
            <Star className="size-3.5 text-amber-500" />
            <span className="text-zinc-500">Default:</span>
            <span className="font-medium text-zinc-900 dark:text-zinc-100">
              {defaultBrand ? defaultBrand.name : "Standard Google Cloud"}
            </span>
          </div>
          {defaultBrandId && (
            <Button
              size="sm"
              variant="secondary"
              busy={busy === "default:"}
              icon={<RotateCcw className="size-3.5" />}
              onClick={() => handleSetDefault("")}
            >
              Use Standard
            </Button>
          )}
        </div>
      </div>

      {msg && (
        <div role="status" aria-live="polite">
          <Alert tone={msg.tone}>{msg.text}</Alert>
        </div>
      )}

      {/* Import Section */}
      <section className="card space-y-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold">Import or Create Template</h2>
            <p className="text-xs text-zinc-500">
              Extracts colors, typography, corner logo watermark, and clean cover/content/closing backdrops automatically.
            </p>
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-xs text-zinc-600 dark:text-zinc-300">
            <input
              type="checkbox"
              checked={setImportedDefault}
              onChange={(e) => setSetImportedDefault(e.target.checked)}
            />
            Set imported template as default
          </label>
        </div>

        <div className="grid gap-3 md:grid-cols-2">
          {/* Microsoft PowerPoint Upload */}
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              const f = e.dataTransfer.files?.[0];
              if (f) handlePptxFile(f);
            }}
            className={`space-y-3 rounded-xl border-2 border-dashed p-4 transition ${
              dragging
                ? "border-brand-500 bg-brand-50/50 dark:bg-brand-950/30"
                : "border-zinc-200 bg-zinc-50/60 dark:border-zinc-700 dark:bg-zinc-900/40"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                <FileUp className="size-4 text-brand-600 dark:text-brand-400" />
                Microsoft PowerPoint (.pptx, .potx, .thmx)
              </div>
              <Badge tone="zinc">100% Offline</Badge>
            </div>
            <p className="text-xs text-zinc-500">
              Drop a PowerPoint deck or template file here, or upload from disk. No Google account or Office app needed.
            </p>
            <input
              className="input text-xs"
              placeholder="Optional template name (defaults to filename)"
              value={importName}
              onChange={(e) => setImportName(e.target.value)}
            />
            <div className="flex flex-wrap gap-2">
              <input
                ref={pptxInputRef}
                type="file"
                accept=".pptx,.potx,.thmx"
                className="hidden"
                onChange={(e) => handlePptxFile(e.target.files?.[0])}
              />
              <Button
                type="button"
                size="sm"
                variant="primary"
                busy={busy === "pptx"}
                icon={<FileUp className="size-3.5" />}
                onClick={() => pptxInputRef.current?.click()}
              >
                Upload PowerPoint Template
              </Button>
              <Button
                type="button"
                size="sm"
                variant="secondary"
                busy={busy === "manual"}
                icon={<Plus className="size-3.5" />}
                onClick={handleCreateManual}
              >
                New Blank Template
              </Button>
            </div>
          </div>

          {/* Google Slides Import */}
          <form
            onSubmit={handleGslidesImport}
            className="flex flex-col justify-between space-y-3 rounded-xl border border-zinc-200 bg-zinc-50/60 p-4 dark:border-zinc-700 dark:bg-zinc-900/40"
          >
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-zinc-800 dark:text-zinc-200">
                  <Globe className="size-4 text-emerald-600 dark:text-emerald-400" />
                  Google Slides (URL or Presentation ID)
                </div>
                <Badge tone="green">Native Slides</Badge>
              </div>
              <p className="text-xs text-zinc-500">
                Paste any Google Slides presentation link or ID to extract its theme colors, backgrounds, fonts, and corner logo. No PowerPoint required.
              </p>
              <input
                className="input text-xs"
                placeholder="https://docs.google.com/presentation/d/…/edit"
                value={gslidesUrl}
                onChange={(e) => setGslidesUrl(e.target.value)}
              />
            </div>
            <div className="flex justify-start">
              <Button
                type="submit"
                size="sm"
                variant="primary"
                busy={busy === "gslides"}
                disabled={!gslidesUrl.trim()}
                icon={<Globe className="size-3.5" />}
              >
                Import Google Slides Template
              </Button>
            </div>
          </form>
        </div>
      </section>

      {/* Saved Templates Gallery */}
      {brands.length === 0 ? (
        <Empty icon={<Palette className="size-6" />} title="No brand templates yet">
          Upload a PowerPoint template (<code>.pptx</code>, <code>.potx</code>, <code>.thmx</code>) or import a Google Slides URL above to style your demo videos automatically.
        </Empty>
      ) : (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Saved Templates ({brands.length})</h2>
            <span className="text-xs text-zinc-500">
              Click any template to preview and customize, or set it as your default.
            </span>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {brands.map((b) => {
              const isSelected = b.id === selectedId;
              const isDefault = b.id === defaultBrandId;
              return (
                <div
                  key={b.id}
                  onClick={() => {
                    setSelectedId(b.id);
                    setPreviewRev((n) => n + 1);
                  }}
                  className={`card cursor-pointer overflow-hidden transition ${
                    isSelected
                      ? "ring-2 ring-brand-500 dark:ring-brand-400"
                      : "hover:border-zinc-300 dark:hover:border-zinc-700"
                  }`}
                >
                  <div className="relative aspect-video bg-zinc-100 dark:bg-zinc-950">
                    <img
                      src={brandPreviewUrl(b.id, "intro", previewRev)}
                      alt={`${b.name} cover preview`}
                      className="h-full w-full object-cover"
                      loading="lazy"
                    />
                    <div className="absolute top-2 left-2 flex flex-wrap gap-1">
                      <Badge tone={b.source_kind === "gslides" ? "green" : b.source_kind === "manual" ? "zinc" : "blue"}>
                        {b.source_kind}
                      </Badge>
                      {isDefault && <Badge tone="amber">Default</Badge>}
                    </div>
                  </div>
                  <div className="space-y-2.5 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <div className="truncate text-sm font-semibold">{b.name}</div>
                      <span className="flex shrink-0 items-center gap-1">
                        {[b.intro_bg_color || b.bg_color, ...(b.accent_colors || []).slice(0, 3)].map((hex, i) => (
                          <span
                            key={`${hex}-${i}`}
                            title={hex}
                            className="inline-block size-3 rounded-full border border-black/15"
                            style={{ backgroundColor: hex }}
                          />
                        ))}
                      </span>
                    </div>

                    <div className="flex items-center justify-between gap-2 pt-0.5" onClick={(e) => e.stopPropagation()}>
                      {isDefault ? (
                        <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                          <CheckCircle2 className="size-3.5" /> Active default
                        </span>
                      ) : (
                        <Button
                          size="sm"
                          variant="secondary"
                          busy={busy === `default:${b.id}`}
                          icon={<Star className="size-3.5" />}
                          onClick={() => handleSetDefault(b.id)}
                        >
                          Set Default
                        </Button>
                      )}

                      <Button
                        size="sm"
                        variant="danger"
                        icon={<Trash2 className="size-3.5" />}
                        onClick={() => setDeleteTarget(b)}
                      >
                        Delete
                      </Button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Selected Template Editor & Large Live Preview */}
      {selected && (
        <section className="card space-y-4 p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 pb-3 dark:border-zinc-800">
            <div className="flex items-center gap-2">
              <Palette className="size-4 text-brand-600 dark:text-brand-400" />
              <h2 className="text-sm font-semibold">Customize: {selected.name}</h2>
              <Badge tone="zinc">{selected.source_kind}</Badge>
              {defaultBrandId === selected.id && <Badge tone="green">Default</Badge>}
            </div>
            <div className="flex flex-wrap gap-2">
              {defaultBrandId !== selected.id && (
                <Button
                  size="sm"
                  variant="primary"
                  busy={busy === `default:${selected.id}`}
                  icon={<Star className="size-3.5" />}
                  onClick={() => handleSetDefault(selected.id)}
                >
                  Set as Default Template
                </Button>
              )}
              <Button
                size="sm"
                variant="danger"
                icon={<Trash2 className="size-3.5" />}
                onClick={() => setDeleteTarget(selected)}
              >
                Delete Template
              </Button>
            </div>
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            {/* Controls */}
            <div className="space-y-3.5">
              <div className="grid grid-cols-2 gap-2.5">
                <Field label="Template name">
                  <input
                    className="input text-xs"
                    value={selected.name}
                    onChange={(e) =>
                      setBrands((prev) =>
                        prev.map((b) => (b.id === selected.id ? { ...b, name: e.target.value } : b)),
                      )
                    }
                    onBlur={(e) => patchSelected({ name: e.target.value.trim() || selected.name })}
                  />
                </Field>
                <Field label="Card layout">
                  <select
                    className="input text-xs"
                    value={selected.card_layout}
                    onChange={(e) => patchSelected({ card_layout: e.target.value as CardLayout })}
                  >
                    <option value="template_backdrop">Template Backdrop</option>
                    <option value="classic">Classic Top Bar</option>
                    <option value="left_accent">Left Accent Stripe</option>
                    <option value="editorial">Centered Editorial</option>
                  </select>
                </Field>
              </div>

              <div className="grid grid-cols-3 gap-2.5">
                <Field label="Primary accent">
                  <div className="flex items-center gap-1.5">
                    <input
                      type="color"
                      className="h-8 w-9 cursor-pointer rounded border border-zinc-300 bg-transparent"
                      value={selected.accent_colors[0] || "#1A73E8"}
                      onChange={(e) =>
                        patchSelected({
                          accent_colors: [e.target.value, ...selected.accent_colors.slice(1)],
                          kicker_color: e.target.value,
                        })
                      }
                    />
                    <code className="text-[11px]">{selected.accent_colors[0]}</code>
                  </div>
                </Field>
                <Field label="Cover background">
                  <div className="flex items-center gap-1.5">
                    <input
                      type="color"
                      className="h-8 w-9 cursor-pointer rounded border border-zinc-300 bg-transparent"
                      value={selected.intro_bg_color || selected.bg_color}
                      onChange={(e) => patchSelected({ intro_bg_color: e.target.value })}
                    />
                    <code className="text-[11px]">{selected.intro_bg_color || selected.bg_color}</code>
                  </div>
                </Field>
                <Field label="Content background">
                  <div className="flex items-center gap-1.5">
                    <input
                      type="color"
                      className="h-8 w-9 cursor-pointer rounded border border-zinc-300 bg-transparent"
                      value={selected.bg_color}
                      onChange={(e) => patchSelected({ bg_color: e.target.value })}
                    />
                    <code className="text-[11px]">{selected.bg_color}</code>
                  </div>
                </Field>
              </div>

              {/* Watermark settings */}
              <div className="space-y-2.5 rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
                <div className="flex items-center justify-between gap-2">
                  <label className="flex cursor-pointer items-center gap-2 text-xs font-medium">
                    <input
                      type="checkbox"
                      checked={selected.watermark_enabled}
                      onChange={(e) => patchSelected({ watermark_enabled: e.target.checked })}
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
                    busy={busy === "logo"}
                    icon={<Upload className="size-3.5" />}
                    onClick={() => logoInputRef.current?.click()}
                  >
                    {selected.logo_file ? "Replace Logo" : "Upload Logo"}
                  </Button>
                </div>

                <div className="grid grid-cols-3 gap-2">
                  <Field label="Corner">
                    <select
                      className="input text-xs"
                      value={selected.watermark_position}
                      onChange={(e) =>
                        patchSelected({ watermark_position: e.target.value as WatermarkPosition })
                      }
                    >
                      <option value="bottom-right">Bottom Right</option>
                      <option value="top-right">Top Right</option>
                      <option value="bottom-left">Bottom Left</option>
                      <option value="top-left">Top Left</option>
                    </select>
                  </Field>
                  <Field label={`Opacity (${Math.round(selected.watermark_opacity * 100)}%)`}>
                    <input
                      type="range"
                      min={0.15}
                      max={1}
                      step={0.05}
                      value={selected.watermark_opacity}
                      onChange={(e) => patchSelected({ watermark_opacity: parseFloat(e.target.value) })}
                    />
                  </Field>
                  <Field label={`Size (${Math.round(selected.watermark_scale * 100)}%)`}>
                    <input
                      type="range"
                      min={0.05}
                      max={0.22}
                      step={0.01}
                      value={selected.watermark_scale}
                      onChange={(e) => patchSelected({ watermark_scale: parseFloat(e.target.value) })}
                    />
                  </Field>
                </div>

                <div className="flex flex-wrap gap-3 pt-1 text-xs text-zinc-600 dark:text-zinc-400">
                  <label className="flex cursor-pointer items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={selected.watermark_on_cards}
                      onChange={(e) => patchSelected({ watermark_on_cards: e.target.checked })}
                    />
                    Cards
                  </label>
                  <label className="flex cursor-pointer items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={selected.watermark_on_slides}
                      onChange={(e) => patchSelected({ watermark_on_slides: e.target.checked })}
                    />
                    Imported Slides
                  </label>
                  <label className="flex cursor-pointer items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={selected.watermark_on_live}
                      onChange={(e) => patchSelected({ watermark_on_live: e.target.checked })}
                    />
                    Live Web &amp; Terminal
                  </label>
                </div>
              </div>

              {/* Lower-third speaker badge */}
              <div className="space-y-2 rounded-xl border border-zinc-200 p-3 dark:border-zinc-800">
                <label className="flex cursor-pointer items-center gap-2 text-xs font-medium">
                  <input
                    type="checkbox"
                    checked={selected.lower_third_enabled}
                    onChange={(e) => patchSelected({ lower_third_enabled: e.target.checked })}
                  />
                  Lower-third speaker badge
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    className="input text-xs"
                    placeholder="Speaker name"
                    value={selected.speaker_name}
                    onChange={(e) =>
                      setBrands((prev) =>
                        prev.map((b) => (b.id === selected.id ? { ...b, speaker_name: e.target.value } : b)),
                      )
                    }
                    onBlur={(e) => patchSelected({ speaker_name: e.target.value })}
                  />
                  <input
                    className="input text-xs"
                    placeholder="Title / Team"
                    value={selected.speaker_title}
                    onChange={(e) =>
                      setBrands((prev) =>
                        prev.map((b) => (b.id === selected.id ? { ...b, speaker_title: e.target.value } : b)),
                      )
                    }
                    onBlur={(e) => patchSelected({ speaker_title: e.target.value })}
                  />
                </div>
                <select
                  className="input text-xs"
                  value={selected.lower_third_mode}
                  onChange={(e) => patchSelected({ lower_third_mode: e.target.value as LowerThirdMode })}
                >
                  <option value="intro_only">Show on opening card only</option>
                  <option value="all_segments">Show across all segments</option>
                </select>
              </div>
            </div>

            {/* Live Card Preview */}
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-zinc-600 dark:text-zinc-400">Live card preview</span>
                <div className="flex gap-1">
                  {(["intro", "content", "closing"] as const).map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => setPreviewRole(r)}
                      className={`rounded-md px-2.5 py-1 text-xs capitalize transition ${
                        previewRole === r
                          ? "bg-brand-600 text-white"
                          : "bg-zinc-100 text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300"
                      }`}
                    >
                      {r}
                    </button>
                  ))}
                </div>
              </div>
              <div className="overflow-hidden rounded-xl border border-zinc-200 bg-zinc-100 shadow-sm dark:border-zinc-700 dark:bg-zinc-950">
                <img
                  src={brandPreviewUrl(selected.id, previewRole, previewRev)}
                  alt={`${selected.name} ${previewRole} preview`}
                  className="aspect-video w-full object-cover"
                />
              </div>
              <div className="space-y-1 text-[11px] text-zinc-500">
                <div>
                  Fonts: <span className="font-medium text-zinc-700 dark:text-zinc-300">{selected.heading_font || "System"}</span> /{" "}
                  <span className="font-medium text-zinc-700 dark:text-zinc-300">{selected.body_font || "System"}</span>
                  {" · "}
                  Backdrops:{" "}
                  {[selected.intro_bg_file && "intro", selected.content_bg_file && "content", selected.closing_bg_file && "closing"]
                    .filter(Boolean)
                    .join(", ") || "synthetic"}
                </div>
                {selected.source_ref && (
                  <div className="truncate font-mono" title={selected.source_ref}>
                    Source: {selected.source_ref}
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>
      )}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title={`Delete "${deleteTarget?.name || "template"}"?`}
        body="This removes the saved brand template, its extracted logo, and its backdrop assets. Existing rendered MP4 videos are not affected."
        confirmLabel="Delete Template"
        busy={busy === "delete"}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}
