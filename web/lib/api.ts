const API_BASE = (process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000").replace(/\/$/, "");

export type DocType = {
  doc_type: string;
  count: number;
};

export type DocumentMeta = {
  id: number;
  title: string;
  filename: string;
  doc_type: string | null;
  ai_label: string | null;
  epstein: { count: number; llcs: string[] };
  tags: string[];
  has_pdf: boolean;
};

export type DocumentDetail = DocumentMeta & {
  content: string;
};

export type SearchHit = {
  doc_id: number;
  chunk_id: number;
  filename: string;
  ai_label?: string | null;
  doc_type?: string | null;
  snippet_html: string;
  summary: string;
  mentions: number;
  epstein_count: number;
  score: number;
};

export type RagResponse = {
  answer: string;
  sources: string[];
};

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });

  if (!res.ok) {
    const message = await res.text();
    throw new Error(message || res.statusText);
  }
  return (await res.json()) as T;
}

export async function fetchDocTypes(): Promise<DocType[]> {
  const data = await http<{ types: DocType[] }>(`/filters/doc-types`);
  return data.types;
}

export async function fetchDocuments(params: { docType?: string | null; epsteinOnly?: boolean }): Promise<DocumentMeta[]> {
  const search = new URLSearchParams();
  if (params.docType) search.set("doc_type", params.docType);
  if (params.epsteinOnly) search.set("epstein_only", "true");
  const suffix = search.toString() ? `?${search.toString()}` : "";
  const data = await http<{ documents: DocumentMeta[] }>(`/documents${suffix}`);
  return data.documents;
}

export async function fetchDocumentDetail(id: number): Promise<DocumentDetail> {
  return await http<DocumentDetail>(`/documents/${id}`);
}

export async function searchDocuments(query: string, docType?: string | null, topK = 30): Promise<SearchHit[]> {
  const search = new URLSearchParams({ query, top_k: String(topK) });
  if (docType) search.set("doc_type", docType);
  const data = await http<{ results: SearchHit[] }>(`/search?${search.toString()}`);
  return data.results;
}

export async function askRag(question: string, topK = 12): Promise<RagResponse> {
  return await http<RagResponse>(`/rag`, {
    method: "POST",
    body: JSON.stringify({ query: question, top_k: topK }),
  });
}

export function pdfUrl(docId: number): string {
  return `${API_BASE}/documents/${docId}/pdf`;
}
