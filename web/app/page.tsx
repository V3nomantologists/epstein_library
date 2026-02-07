'use client';

import { useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "../components/Badge";
import { LoadingDots } from "../components/LoadingDots";
import { SectionCard } from "../components/SectionCard";
import {
  askRag,
  fetchDocTypes,
  fetchDocumentDetail,
  fetchDocuments,
  pdfUrl,
  searchDocuments,
  type DocumentDetail,
  type DocumentMeta,
  type DocType,
  type SearchHit,
} from "../lib/api";

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function highlightText(text: string, query: string): string {
  if (!query.trim()) return escapeHtml(text);
  const patterns = Array.from(new Set([query, ...query.split(/\s+/).filter(Boolean)])).sort((a, b) => b.length - a.length);

  let marked = text;
  for (const pat of patterns) {
    const safe = pat.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    try {
      const regex = new RegExp(safe, "gi");
      marked = marked.replace(regex, (m) => `%%MARK%%${m}%%END%%`);
    } catch (e) {
      continue;
    }
  }

  const escaped = escapeHtml(marked);
  return escaped.replace(/%%MARK%%/g, '<mark class="bg-amber-200 rounded px-0.5">').replace(/%%END%%/g, "</mark>");
}

export default function Page() {
  const [docTypes, setDocTypes] = useState<DocType[]>([]);
  const [documents, setDocuments] = useState<DocumentMeta[]>([]);
  const [selectedDocId, setSelectedDocId] = useState<number | null>(null);
  const [docDetail, setDocDetail] = useState<DocumentDetail | null>(null);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const detailCache = useRef<Map<number, DocumentDetail>>(new Map());

  const [filters, setFilters] = useState<{ docType: string | null; epsteinOnly: boolean }>({
    docType: null,
    epsteinOnly: false,
  });
  const [hasPdfOnly, setHasPdfOnly] = useState(false);
  const [minEpsteinCount, setMinEpsteinCount] = useState(0);
  const [tagFilter, setTagFilter] = useState("");

  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchHit[]>([]);
  const [searching, setSearching] = useState(false);
  const [debounceTimer, setDebounceTimer] = useState<NodeJS.Timeout | null>(null);

  const [ragQuestion, setRagQuestion] = useState("");
  const [ragTopK, setRagTopK] = useState(12);
  const [ragAnswer, setRagAnswer] = useState<string>("");
  const [ragSources, setRagSources] = useState<string[]>([]);
  const [ragLoading, setRagLoading] = useState(false);
  const [ragConfidence, setRagConfidence] = useState("–");

  const [workspaceName, setWorkspaceName] = useState("");
  const [savedWorkspaces, setSavedWorkspaces] = useState<
    { name: string; query: string; filters: { docType: string | null; epsteinOnly: boolean }; ragTopK: number }[]
  >([]);

  const [pinnedIds, setPinnedIds] = useState<number[]>([]);
  const [showTour, setShowTour] = useState(false);
  const [themeDim, setThemeDim] = useState(false);

  const readerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchDocTypes()
      .then(setDocTypes)
      .catch((err) => console.error(err));
    if (typeof window !== "undefined") {
      const storedWorkspaces = window.localStorage.getItem("workspaces");
      if (storedWorkspaces) setSavedWorkspaces(JSON.parse(storedWorkspaces));
      const storedPins = window.localStorage.getItem("pinnedDocs");
      if (storedPins) setPinnedIds(JSON.parse(storedPins));
      const storedTheme = window.localStorage.getItem("themeDim");
      if (storedTheme === "true") setThemeDim(true);
    }
  }, []);

  useEffect(() => {
    setLoadingDocs(true);
    fetchDocuments({ docType: filters.docType, epsteinOnly: filters.epsteinOnly })
      .then((docs) => {
        setDocuments(docs);
        if (!docs.length) {
          setSelectedDocId(null);
          setDocDetail(null);
          return;
        }
        setSelectedDocId((prev) => {
          if (prev && docs.some((d) => d.id === prev)) return prev;
          return docs[0]?.id ?? null;
        });
      })
      .catch((err) => console.error(err))
      .finally(() => setLoadingDocs(false));
  }, [filters]);

  useEffect(() => {
    if (!selectedDocId) return;
    const cached = detailCache.current.get(selectedDocId);
    if (cached) {
      setDocDetail(cached);
      return;
    }
    setLoadingDetail(true);
    fetchDocumentDetail(selectedDocId)
      .then((detail) => {
        setDocDetail(detail);
        detailCache.current.set(detail.id, detail);
      })
      .catch((err) => console.error(err))
      .finally(() => setLoadingDetail(false));
  }, [selectedDocId]);

  const filteredDocuments = useMemo(() => {
    return documents.filter((d) => {
      if (hasPdfOnly && !d.has_pdf) return false;
      if (minEpsteinCount > 0 && d.epstein.count < minEpsteinCount) return false;
      if (tagFilter && !d.tags.some((t) => t.toLowerCase().includes(tagFilter.toLowerCase()))) return false;
      return true;
    });
  }, [documents, hasPdfOnly, minEpsteinCount, tagFilter]);

  const selectedDoc = documents.find((d) => d.id === selectedDocId) || null;
  const docCount = filteredDocuments.length;
  const epsteinDocs = filteredDocuments.filter((d) => d.epstein.count > 0).length;
  const pinnedDocs = filteredDocuments.filter((d) => pinnedIds.includes(d.id));

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (!filteredDocuments.length) return;
      const idx = filteredDocuments.findIndex((d) => d.id === selectedDocId);
      if (e.key === "ArrowDown") {
        e.preventDefault();
        const next = filteredDocuments[(idx + 1 + filteredDocuments.length) % filteredDocuments.length];
        if (next) selectDoc(next.id);
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        const prev = filteredDocuments[(idx - 1 + filteredDocuments.length) % filteredDocuments.length];
        if (prev) selectDoc(prev.id);
      }
      if (e.key === "Enter" && selectedDocId) {
        readerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [filteredDocuments, selectedDocId]);

  const activeHighlight = useMemo(() => searchQuery.trim(), [searchQuery]);

  const highlightedContent = useMemo(() => {
    if (!docDetail) return "";
    return highlightText(docDetail.content, activeHighlight);
  }, [docDetail, activeHighlight]);

  const handleSearch = async () => {
    if (!searchQuery.trim()) return;
    setSearching(true);
    try {
      const results = await searchDocuments(searchQuery.trim(), filters.docType || undefined, 50);
      setSearchResults(results);
    } catch (e) {
      console.error(e);
    } finally {
      setSearching(false);
    }
  };

  useEffect(() => {
    if (debounceTimer) clearTimeout(debounceTimer);
    if (!searchQuery.trim()) return;
    const t = setTimeout(() => {
      handleSearch();
    }, 500);
    setDebounceTimer(t);
    return () => clearTimeout(t);
  }, [searchQuery, filters.docType]);

  const handleAsk = async () => {
    if (!ragQuestion.trim()) return;
    setRagLoading(true);
    try {
      const res = await askRag(ragQuestion.trim(), ragTopK);
      setRagAnswer(res.answer);
      setRagSources(res.sources);
      setRagConfidence(res.sources.length >= 3 ? "High" : res.sources.length === 2 ? "Medium" : "Low");
    } catch (e) {
      console.error(e);
    } finally {
      setRagLoading(false);
    }
  };

  const selectDoc = (docId: number) => {
    setSelectedDocId(docId);
    readerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const saveWorkspace = () => {
    const name = workspaceName.trim() || `Workspace ${savedWorkspaces.length + 1}`;
    const newList = [...savedWorkspaces, { name, query: searchQuery, filters, ragTopK }];
    setSavedWorkspaces(newList);
    if (typeof window !== "undefined") window.localStorage.setItem("workspaces", JSON.stringify(newList));
  };

  const loadWorkspace = (name: string) => {
    const ws = savedWorkspaces.find((w) => w.name === name);
    if (!ws) return;
    setSearchQuery(ws.query);
    setFilters(ws.filters);
    setRagTopK(ws.ragTopK);
  };

  const togglePin = (id: number) => {
    setPinnedIds((prev) => {
      const exists = prev.includes(id);
      const next = exists ? prev.filter((p) => p !== id) : [...prev, id];
      if (typeof window !== "undefined") window.localStorage.setItem("pinnedDocs", JSON.stringify(next));
      return next;
    });
  };

  const nextDoc = () => {
    if (!filteredDocuments.length) return;
    const idx = filteredDocuments.findIndex((d) => d.id === selectedDocId);
    const next = filteredDocuments[(idx + 1 + filteredDocuments.length) % filteredDocuments.length];
    if (next) selectDoc(next.id);
  };

  const prevDoc = () => {
    if (!filteredDocuments.length) return;
    const idx = filteredDocuments.findIndex((d) => d.id === selectedDocId);
    const prev = filteredDocuments[(idx - 1 + filteredDocuments.length) % filteredDocuments.length];
    if (prev) selectDoc(prev.id);
  };

  const exportSelected = () => {
    if (!selectedDoc) return;
    const detail = docDetail || detailCache.current.get(selectedDoc.id);
    const rows = [
      ["id", "title", "filename", "doc_type", "epstein_count", "tags", "content"],
      [
        selectedDoc.id,
        selectedDoc.title,
        selectedDoc.filename,
        selectedDoc.doc_type ?? "",
        selectedDoc.epstein.count,
        selectedDoc.tags.join(";"),
        detail?.content?.slice(0, 500)?.replace(/\n/g, " ") ?? "",
      ],
    ];
    const csv = rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${selectedDoc.filename || "doc"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const copyAnswer = async () => {
    if (!ragAnswer) return;
    await navigator.clipboard.writeText(ragAnswer);
  };

  const previewFor = (doc: DocumentMeta) => {
    const detail = detailCache.current.get(doc.id);
    if (detail?.content) return `${detail.content.slice(0, 160)}...`;
    if (doc.ai_label) return doc.ai_label;
    return doc.title;
  };

  const toggleTheme = () => {
    setThemeDim((prev) => {
      const next = !prev;
      if (typeof window !== "undefined") window.localStorage.setItem("themeDim", String(next));
      return next;
    });
  };

  return (
    <main className={`px-5 py-8 sm:px-8 lg:px-12 ${themeDim ? "bg-slate-900 text-slate-100" : ""}`}>
      <div className="mb-8 flex flex-col gap-4 rounded-3xl border border-white/70 bg-white/85 p-7 shadow-card backdrop-blur-sm lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-start gap-5">
          <div className="logo-mark">EL</div>
          <div className="space-y-2">
            <p className="text-xs uppercase tracking-[0.24em] text-slate-500">Corpus Research</p>
            <h1 className="text-4xl font-semibold text-ink sm:text-5xl">Epstein Library</h1>
            <p className="max-w-3xl text-base text-slate-700 sm:text-lg leading-relaxed">
              An editorial-inspired workspace for searching, triaging, and reading the corpus with semantic search, filters, and RAG answers.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs uppercase tracking-[0.18em] text-slate-600">
          <Badge label="Semantic" tone="accent" />
          <Badge label="RAG" tone="muted" />
          <Badge label="PDF" tone="neutral" />
          <button className="text-xs font-semibold uppercase tracking-[0.18em] text-accent" onClick={toggleTheme}>
            {themeDim ? "Light" : "Dim"} mode
          </button>
        </div>
      </div>

      <SectionCard title="Quick search" kicker="Filters" variant="paper">
        <div className="flex flex-col gap-3 text-sm text-slate-800">
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-12">
            <div className="lg:col-span-6">
              <label className="block text-xs uppercase tracking-[0.2em] text-slate-500">Query</label>
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search names, companies, places..."
                className="w-full"
              />
            </div>
            <div className="lg:col-span-3">
              <label className="block text-xs uppercase tracking-[0.2em] text-slate-500">Doc type</label>
              <select
                value={filters.docType || ""}
                onChange={(e) => setFilters((f) => ({ ...f, docType: e.target.value || null }))}
                className="w-full"
              >
                <option value="">All types</option>
                {docTypes.map((t) => (
                  <option key={t.doc_type} value={t.doc_type}>
                    {t.doc_type} ({t.count})
                  </option>
                ))}
              </select>
            </div>
            <div className="lg:col-span-2 flex items-end gap-2">
              <label className="flex items-center gap-2 text-xs uppercase tracking-[0.15em] text-slate-600">
                <input
                  type="checkbox"
                  checked={filters.epsteinOnly}
                  onChange={(e) => setFilters((f) => ({ ...f, epsteinOnly: e.target.checked }))}
                  className="h-4 w-4"
                />
                Epstein-only
              </label>
            </div>
            <div className="lg:col-span-1 flex items-end justify-end">
              <button className="primary w-full" onClick={handleSearch} disabled={searching}>
                {searching ? "Searching" : "Search"}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 text-xs text-slate-700">
            <div className="space-y-1">
              <label className="block text-[11px] uppercase tracking-[0.18em] text-slate-600">Has PDF</label>
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input type="checkbox" checked={hasPdfOnly} onChange={(e) => setHasPdfOnly(e.target.checked)} /> Only with PDF
              </label>
            </div>
            <div className="space-y-1">
              <label className="block text-[11px] uppercase tracking-[0.18em] text-slate-600">Min Epstein</label>
              <input
                type="number"
                min={0}
                value={minEpsteinCount}
                onChange={(e) => setMinEpsteinCount(Number(e.target.value) || 0)}
                className="w-full"
              />
            </div>
            <div className="space-y-1">
              <label className="block text-[11px] uppercase tracking-[0.18em] text-slate-600">Tag contains</label>
              <input value={tagFilter} onChange={(e) => setTagFilter(e.target.value)} className="w-full" />
            </div>
            <div className="space-y-1">
              <label className="block text-[11px] uppercase tracking-[0.18em] text-slate-600">Workspace</label>
              <div className="flex gap-2">
                <input
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                  placeholder="Name"
                  className="w-full"
                />
                <button className="primary" onClick={saveWorkspace}>Save</button>
              </div>
              {savedWorkspaces.length > 0 && (
                <div className="flex flex-wrap gap-2 pt-1">
                  {savedWorkspaces.map((ws) => (
                    <button
                      key={ws.name}
                      className="rounded-full bg-haze px-3 py-1 text-xs font-semibold text-ink"
                      onClick={() => loadWorkspace(ws.name)}
                    >
                      {ws.name}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs text-slate-700 md:grid-cols-4">
            <div className="rounded-xl border border-fog bg-white/90 p-3 shadow-sm card-hover">
              <div className="text-[11px] uppercase tracking-[0.18em] text-slate-600">Docs loaded</div>
              <div className="text-2xl font-semibold text-ink">{docCount}</div>
            </div>
            <div className="rounded-xl border border-fog bg-white/90 p-3 shadow-sm card-hover">
              <div className="text-[11px] uppercase tracking-[0.18em] text-slate-600">Epstein signals</div>
              <div className="text-2xl font-semibold text-ink">{epsteinDocs}</div>
            </div>
            <div className="rounded-xl border border-fog bg-white/90 p-3 shadow-sm card-hover">
              <div className="text-[11px] uppercase tracking-[0.18em] text-slate-600">Top K</div>
              <div className="text-2xl font-semibold text-ink">{ragTopK}</div>
            </div>
            <div className="rounded-xl border border-fog bg-white/90 p-3 shadow-sm card-hover">
              <div className="text-[11px] uppercase tracking-[0.18em] text-slate-600">Results shown</div>
              <div className="text-2xl font-semibold text-ink">{searchResults.length}</div>
            </div>
          </div>
        </div>
      </SectionCard>

      <div className="mt-6 grid grid-cols-12 gap-6">
        <div className="col-span-12 lg:col-span-7 space-y-5">
          <SectionCard title="Search results" kicker="Results" variant="paper">
            <div className="space-y-3">
              {searching && (
                <div className="text-sm text-slate-600">
                  <LoadingDots />
                </div>
              )}
              {!searching && searchResults.length === 0 && (
                <p className="text-sm text-slate-700">No results yet. Run a query to see matching chunks.</p>
              )}
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {searchResults.map((r) => (
                  <div key={r.chunk_id} className="rounded-2xl border border-white/80 bg-white/95 p-4 shadow-card card-hover">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-lg font-semibold text-ink">{r.ai_label || r.filename}</div>
                        <div className="text-[11px] uppercase tracking-[0.18em] text-slate-500">{r.filename}</div>
                      </div>
                      <div className="flex flex-col items-end gap-1 text-xs text-slate-600">
                        <Badge label={`${r.mentions} mentions`} tone="muted" />
                        <Badge label={`Epstein ${r.epstein_count}`} tone={r.epstein_count > 0 ? "accent" : "neutral"} />
                      </div>
                    </div>
                    <div
                      className="mt-3 rounded-xl border border-fog bg-white/80 p-3 text-sm leading-relaxed text-slate-800"
                      dangerouslySetInnerHTML={{ __html: r.snippet_html || r.summary }}
                    />
                    <div className="mt-3 flex justify-between items-center">
                      <button className="text-xs font-semibold uppercase tracking-[0.18em] text-accent underline" onClick={() => selectDoc(r.doc_id)}>
                        Open in reader
                      </button>
                      <button className="text-[11px] uppercase tracking-[0.16em] text-slate-600" onClick={() => togglePin(r.doc_id)}>
                        {pinnedIds.includes(r.doc_id) ? "Unpin" : "Pin"}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </SectionCard>

          <SectionCard title="Ask the corpus" kicker="RAG" variant="paper">
            <div className="space-y-3">
              <textarea
                value={ragQuestion}
                onChange={(e) => setRagQuestion(e.target.value)}
                placeholder="e.g., Which LLCs mention flights?"
                rows={3}
                className="w-full"
              />
              <div className="flex items-center justify-between text-sm text-slate-600">
                <label className="flex items-center gap-2">
                  <input
                    type="range"
                    min={3}
                    max={40}
                    value={ragTopK}
                    onChange={(e) => setRagTopK(Number(e.target.value))}
                  />
                  Top K: {ragTopK}
                </label>
                <button className="primary" onClick={handleAsk} disabled={ragLoading}>
                  {ragLoading ? "Thinking..." : "Ask"}
                </button>
              </div>
              {ragAnswer && (
                <div className="space-y-2 rounded-xl border border-slate-200 bg-white/95 p-3 text-sm text-slate-800 card-hover">
                  <div className="flex items-center justify-between">
                    <div className="font-semibold text-ink">Answer</div>
                    <div className="flex gap-2 text-xs text-slate-600">
                      <span className="rounded-full bg-haze px-3 py-1">Confidence: {ragConfidence}</span>
                      <button className="underline" onClick={copyAnswer}>Copy</button>
                    </div>
                  </div>
                  <div className="prose prose-sm" dangerouslySetInnerHTML={{ __html: ragAnswer.replace(/\n/g, "<br/>") }} />
                  {ragSources.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
                      Sources:
                      {ragSources.map((s) => (
                        <span key={s} className="rounded-full bg-haze px-2 py-1">{s}</span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </SectionCard>
        </div>

        <div className="col-span-12 lg:col-span-5 space-y-4 lg:sticky lg:top-6 self-start">
          <SectionCard
            title={selectedDoc ? selectedDoc.title : "Live reader"}
            kicker="Reader"
            variant="paper"
            actions={
              selectedDoc ? (
                <div className="flex gap-2 text-xs">
                  <button className="underline" onClick={prevDoc}>Prev</button>
                  <button className="underline" onClick={nextDoc}>Next</button>
                  <button className="underline" onClick={() => togglePin(selectedDoc.id)}>
                    {pinnedIds.includes(selectedDoc.id) ? "Unpin" : "Pin"}
                  </button>
                  <button className="underline" onClick={exportSelected}>Export</button>
                </div>
              ) : null
            }
          >
            <div ref={readerRef} className="space-y-3">
              {!selectedDoc && <p className="text-sm text-slate-700">Select a document to read.</p>}
              {selectedDoc && (
                <>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-slate-700">
                    {selectedDoc.doc_type && <Badge label={selectedDoc.doc_type} tone="muted" />}
                    {selectedDoc.tags.map((t) => (
                      <Badge key={t} label={t} tone="neutral" />
                    ))}
                    <Badge
                      label={`Epstein mentions ${docDetail?.epstein.count ?? selectedDoc.epstein.count}`}
                      tone={(docDetail?.epstein.count ?? selectedDoc.epstein.count) > 0 ? "accent" : "neutral"}
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-3 text-sm text-slate-700">
                    <div className="text-xs text-slate-600">{selectedDoc.filename}</div>
                    {docDetail?.has_pdf && (
                      <a
                        href={pdfUrl(selectedDoc.id)}
                        target="_blank"
                        rel="noreferrer"
                        className="primary inline-block text-white"
                      >
                        Open PDF
                      </a>
                    )}
                    {docDetail?.epstein.llcs.length ? (
                      <div className="text-xs text-slate-600">LLCs: {docDetail.epstein.llcs.join(", ")}</div>
                    ) : null}
                  </div>
                  <div className="max-h-[60vh] overflow-y-auto rounded-xl border border-slate-200 bg-white/90 p-4 text-sm leading-relaxed text-slate-800 scroll-light">
                    {docDetail ? (
                      <div dangerouslySetInnerHTML={{ __html: highlightedContent }} />
                    ) : (
                      <div className="flex items-center gap-2 text-slate-600"><LoadingDots /> Loading document...</div>
                    )}
                  </div>
                </>
              )}
            </div>
          </SectionCard>

          <SectionCard title="Case files" kicker={loadingDocs ? "Loading" : "Documents"} variant="paper">
            {loadingDocs && <LoadingDots />}
            {!loadingDocs && filteredDocuments.length === 0 && (
              <p className="text-sm text-slate-700">No documents found for this filter.</p>
            )}
            {!loadingDocs && filteredDocuments.length > 0 && (
              <div className="grid grid-cols-1 gap-3">
                {filteredDocuments.map((doc) => (
                  <button
                    key={doc.id}
                    className={`rounded-2xl border border-white/80 bg-white/98 p-4 text-left shadow-card card-hover ${
                      selectedDocId === doc.id ? "ring-2 ring-accent/60" : ""
                    }`}
                    onClick={() => selectDoc(doc.id)}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="space-y-1">
                        <div className="text-lg font-semibold text-ink">{doc.title}</div>
                        <div className="text-[11px] uppercase tracking-[0.18em] text-slate-500">{doc.filename}</div>
                        {doc.doc_type && <div className="text-xs text-slate-600">{doc.doc_type}</div>}
                        <div className="text-xs text-slate-600 line-clamp-2">{previewFor(doc)}</div>
                      </div>
                      <div className="flex flex-col items-end gap-1 text-xs text-slate-600">
                        <Badge label={`Epstein ${doc.epstein.count}`} tone={doc.epstein.count > 0 ? "accent" : "neutral"} />
                        {doc.tags.length > 0 && <Badge label={doc.tags.join(" • ")} tone="muted" />}
                        <span
                          className="text-[11px] uppercase tracking-[0.16em] text-accent cursor-pointer"
                          onClick={(e) => {
                            e.stopPropagation();
                            togglePin(doc.id);
                          }}
                        >
                          {pinnedIds.includes(doc.id) ? "Unpin" : "Pin"}
                        </span>
                      </div>
                    </div>
                    <div className="mt-3 flex items-center justify-between text-xs text-slate-700">
                      <span className="rounded-full bg-haze px-3 py-1 text-slate-700">{doc.has_pdf ? "PDF available" : "Text only"}</span>
                      <span className="text-[11px] uppercase tracking-[0.18em] text-accent">Open in reader</span>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </SectionCard>

          {pinnedDocs.length > 0 && (
            <SectionCard title="Pinned" kicker="Shortlist" variant="paper">
              <div className="flex flex-col gap-2">
                {pinnedDocs.map((d) => (
                  <div key={d.id} className="flex items-center justify-between text-sm">
                    <div className="flex items-center gap-2">
                      <Badge label="Pinned" tone="muted" />
                      <button className="underline" onClick={() => selectDoc(d.id)}>
                        {d.title}
                      </button>
                    </div>
                    <button className="text-xs text-slate-600" onClick={() => togglePin(d.id)}>Remove</button>
                  </div>
                ))}
              </div>
            </SectionCard>
          )}
        </div>
      </div>

      {showTour && (
        <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-sm flex items-center justify-center">
          <div className="max-w-xl rounded-2xl bg-white p-6 shadow-card text-slate-800">
            <h4 className="text-xl font-semibold text-ink mb-2">Quick tour</h4>
            <ul className="list-disc pl-5 space-y-1 text-sm">
              <li>Search on the left; results open in the right-hand live reader.</li>
              <li>Use ↑/↓ to move selection, Enter to focus the reader. Pin docs to shortlist them.</li>
              <li>Ask RAG questions; adjust Top K and see source list with confidence hint.</li>
            </ul>
            <div className="mt-4 flex justify-end gap-2 text-sm">
              <button className="underline" onClick={() => setShowTour(false)}>Close</button>
            </div>
          </div>
        </div>
      )}

      <button
        className="fixed bottom-6 right-6 rounded-full bg-accent px-4 py-2 text-sm font-semibold text-white shadow-lg"
        onClick={() => setShowTour(true)}
      >
        Tour
      </button>
    </main>
  );
}
