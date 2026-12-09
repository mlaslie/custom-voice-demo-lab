import { BookOpen, Plus, Save, Sparkles, Trash2, Volume2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type BrandTheme, type PronunciationEntry } from "../api";
import { Alert, Badge, Button } from "./ui";

export default function PronunciationGlossary({ canSpeak = true }: { canSpeak?: boolean }) {
  const [entries, setEntries] = useState<PronunciationEntry[]>([]);
  const [presets, setPresets] = useState<PronunciationEntry[]>([]);
  const [brands, setBrands] = useState<BrandTheme[]>([]);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState<{ tone: "red" | "blue"; text: string } | null>(null);

  // Quick-add row
  const [newTerm, setNewTerm] = useState("");
  const [newSpoken, setNewSpoken] = useState("");
  const [newCase, setNewCase] = useState(false);
  const [newBrand, setNewBrand] = useState("");

  // Live tester
  const [sample, setSample] = useState("Deploy the gRPC service using kubectl and verify the ADK agent.");
  const [previewSpoken, setPreviewSpoken] = useState("");
  const [previewMatches, setPreviewMatches] = useState<{ term: string; spoken: string }[]>([]);
  const [audioUrl, setAudioUrl] = useState("");

  useEffect(() => {
    api.pronunciations().then((r) => {
      setEntries(r.entries || []);
      setPresets(r.presets || []);
    }).catch(() => {});
    api.brands().then((r) => setBrands(r.brands || [])).catch(() => {});
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => {
      if (!sample.trim()) {
        setPreviewSpoken("");
        setPreviewMatches([]);
        return;
      }
      api.testPronunciation({ text: sample, entries }).then((res) => {
        setPreviewSpoken(res.spoken);
        setPreviewMatches(res.matches || []);
      }).catch(() => {});
    }, 150);
    return () => window.clearTimeout(t);
  }, [sample, entries]);

  useEffect(() => () => {
    if (audioUrl) URL.revokeObjectURL(audioUrl);
  }, [audioUrl]);

  const addRow = () => {
    if (!newTerm.trim() || !newSpoken.trim()) return;
    setEntries((prev) => [
      ...prev,
      { term: newTerm.trim(), spoken: newSpoken.trim(), case_sensitive: newCase, brand_id: newBrand },
    ]);
    setNewTerm("");
    setNewSpoken("");
    setNewCase(false);
    setDirty(true);
    setMsg(null);
  };

  const loadPresets = () => {
    const existing = new Set(entries.map((e) => e.term.toLowerCase()));
    const toAdd = presets
      .filter((p) => !existing.has(p.term.toLowerCase()))
      .map((p) => ({ term: p.term, spoken: p.spoken, case_sensitive: Boolean(p.case_sensitive), brand_id: "" }));
    if (!toAdd.length) {
      setMsg({ tone: "blue", text: "All built-in tech presets are already in your glossary." });
      return;
    }
    setEntries((prev) => [...prev, ...toAdd]);
    setDirty(true);
    setMsg({ tone: "blue", text: `Added ${toAdd.length} tech pronunciation presets. Click Save Glossary to persist.` });
  };

  const handleSave = async () => {
    setBusy("save");
    setMsg(null);
    try {
      const res = await api.savePronunciations(entries);
      setEntries(res.entries || []);
      setDirty(false);
      setMsg({ tone: "blue", text: `Saved ${res.entries.length} pronunciation entries.` });
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
    }
  };

  const handleSpeakTest = async () => {
    if (!sample.trim()) return;
    setBusy("speak");
    setMsg(null);
    try {
      if (dirty) {
        const res = await api.savePronunciations(entries);
        setEntries(res.entries || []);
        setDirty(false);
      }
      const blob = await api.preview(sample);
      if (audioUrl) URL.revokeObjectURL(audioUrl);
      const url = URL.createObjectURL(blob);
      setAudioUrl(url);
      const a = new Audio(url);
      a.play().catch(() => {});
    } catch (e) {
      setMsg({ tone: "red", text: (e as Error).message });
    } finally {
      setBusy("");
    }
  };

  return (
    <section className="card space-y-4 p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <BookOpen className="size-4 text-brand-600 dark:text-brand-400" />
            Pronunciation Glossary &amp; Acronym Dictionary
          </h2>
          <p className="mt-0.5 text-xs text-zinc-500">
            Rewrites technical acronyms and product names exclusively at Gemini TTS synthesis time while preserving exact spelling on slides, terminal output, and captions.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" icon={<Sparkles className="size-3.5" />} onClick={loadPresets}>
            Load Tech Presets
          </Button>
          <Button
            size="sm"
            variant="primary"
            busy={busy === "save"}
            disabled={!dirty}
            icon={<Save className="size-3.5" />}
            onClick={handleSave}
          >
            Save Glossary
          </Button>
        </div>
      </div>

      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

      {/* Add new term */}
      <div className="grid gap-2 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3 sm:grid-cols-[1fr_1fr_auto_auto_auto] dark:border-zinc-800 dark:bg-zinc-900/40">
        <input
          className="input text-xs font-mono"
          placeholder="Written term (e.g. kubectl)"
          value={newTerm}
          onChange={(e) => setNewTerm(e.target.value)}
        />
        <input
          className="input text-xs"
          placeholder="Spoken pronunciation (e.g. kube control)"
          value={newSpoken}
          onChange={(e) => setNewSpoken(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              addRow();
            }
          }}
        />
        <select
          className="input text-xs"
          value={newBrand}
          onChange={(e) => setNewBrand(e.target.value)}
          title="Scope"
        >
          <option value="">All templates</option>
          {brands.map((b) => (
            <option key={b.id} value={b.id}>
              {b.name}
            </option>
          ))}
        </select>
        <label className="flex cursor-pointer items-center gap-1.5 px-1 text-xs text-zinc-600 dark:text-zinc-300" title="Match exact casing">
          <input type="checkbox" checked={newCase} onChange={(e) => setNewCase(e.target.checked)} />
          Aa
        </label>
        <Button size="sm" variant="secondary" disabled={!newTerm.trim() || !newSpoken.trim()} icon={<Plus className="size-3.5" />} onClick={addRow}>
          Add
        </Button>
      </div>

      {/* Existing entries */}
      {entries.length > 0 && (
        <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
          {entries.map((entry, idx) => (
            <div
              key={`${entry.term}-${idx}`}
              className="grid items-center gap-2 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs sm:grid-cols-[1fr_1fr_auto_auto_auto] dark:border-zinc-800 dark:bg-zinc-950"
            >
              <input
                className="input !h-7 font-mono text-xs"
                value={entry.term}
                onChange={(e) => {
                  const v = e.target.value;
                  setEntries((prev) => prev.map((x, j) => (j === idx ? { ...x, term: v } : x)));
                  setDirty(true);
                }}
              />
              <input
                className="input !h-7 text-xs"
                value={entry.spoken}
                onChange={(e) => {
                  const v = e.target.value;
                  setEntries((prev) => prev.map((x, j) => (j === idx ? { ...x, spoken: v } : x)));
                  setDirty(true);
                }}
              />
              <select
                className="input !h-7 text-xs"
                value={entry.brand_id || ""}
                onChange={(e) => {
                  const v = e.target.value;
                  setEntries((prev) => prev.map((x, j) => (j === idx ? { ...x, brand_id: v } : x)));
                  setDirty(true);
                }}
              >
                <option value="">Global</option>
                {brands.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
              <label className="flex cursor-pointer items-center gap-1 text-zinc-500" title="Case-sensitive">
                <input
                  type="checkbox"
                  checked={entry.case_sensitive}
                  onChange={(e) => {
                    const v = e.target.checked;
                    setEntries((prev) => prev.map((x, j) => (j === idx ? { ...x, case_sensitive: v } : x)));
                    setDirty(true);
                  }}
                />
                Aa
              </label>
              <button
                type="button"
                aria-label={`Remove ${entry.term}`}
                className="rounded p-1 text-zinc-400 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/40"
                onClick={() => {
                  setEntries((prev) => prev.filter((_, j) => j !== idx));
                  setDirty(true);
                }}
              >
                <Trash2 className="size-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Live rewrite & voice tester */}
      <div className="space-y-2 rounded-xl border border-zinc-200/80 bg-zinc-50/50 p-3 dark:border-zinc-800 dark:bg-zinc-900/30">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-medium text-zinc-700 dark:text-zinc-300">Test pronunciation rewrite</span>
          {canSpeak && (
            <Button
              size="sm"
              variant="secondary"
              busy={busy === "speak"}
              disabled={!sample.trim()}
              icon={<Volume2 className="size-3.5" />}
              onClick={handleSpeakTest}
            >
              Speak Test
            </Button>
          )}
        </div>
        <input
          className="input text-xs"
          value={sample}
          onChange={(e) => setSample(e.target.value)}
          placeholder="Type a test sentence containing technical terms…"
        />
        <div className="rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs dark:border-zinc-800 dark:bg-zinc-950">
          <div className="text-[11px] font-medium text-zinc-500">Sent to Gemini TTS (on-screen &amp; captions keep original):</div>
          <div className="mt-0.5 text-zinc-900 dark:text-zinc-100">{previewSpoken || sample}</div>
          {previewMatches.length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1">
              {previewMatches.map((m, k) => (
                <Badge key={`${m.term}-${k}`} tone="blue">
                  {m.term} → {m.spoken}
                </Badge>
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
