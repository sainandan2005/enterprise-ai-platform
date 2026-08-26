"use client";

/**
 * REST client for the Enterprise AI Platform backend.
 *
 * All requests are plain fetch calls against `${API_BASE_URL}/api/v1`.
 * Authentication uses a JWT bearer token read from a secure cookie set by the
 * Next.js route handlers (`/api/auth/*`). The client never talks to the
 * backend without `/api/v1` prefixing.
 */

import { API_V1 } from "@/lib/config";
import type { ApiEnvelope } from "@/lib/types";

const TOKEN_COOKIE_RE = /(?:^|;\s*)eai_access_token=([^;]+)/;

/** Read the JWT from the document cookie (httpOnly fallback handled server-side). */
export function getAccessToken(): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(TOKEN_COOKIE_RE);
  return match ? decodeURIComponent(match[1]) : null;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  /** Skip automatic Authorization injection (e.g. login). */
  unauthenticated?: boolean;
  /** Internal: the request already went through one refresh replay. */
  _replayed?: boolean;
}

/**
 * Perform a JSON request and unwrap the standard response envelope.
 * Returns the raw `data` payload on success; throws ApiError otherwise.
 */
async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, headers = {}, unauthenticated } = options;

  const requestHeaders: Record<string, string> = {
    Accept: "application/json",
    ...headers,
  };

  if (body !== undefined && !(body instanceof FormData)) {
    requestHeaders["Content-Type"] = "application/json";
  }

  if (!unauthenticated) {
    const token = getAccessToken();
    if (token) requestHeaders["Authorization"] = `Bearer ${token}`;
  }

  const response = await fetch(`${API_V1}${path}`, {
    method,
    headers: requestHeaders,
    body:
      body === undefined
        ? undefined
        : body instanceof FormData
          ? body
          : JSON.stringify(body),
    credentials: "include",
  });

  const isJson = response.headers
    .get("content-type")
    ?.includes("application/json");
  const payload = isJson ? await response.json().catch(() => null) : null;

  // Access token expired (60 min): try one silent refresh, then replay the
  // original request once. Prevents random 401s mid-session.
  if (response.status === 401 && !unauthenticated && !options._replayed) {
    const refreshed = await fetch("/api/auth/refresh", {
      method: "POST",
      credentials: "include",
    }).catch(() => null);
    if (refreshed?.ok) {
      return request<T>(path, { ...options, _replayed: true });
    }
  }

  if (!response.ok) {
    const errBody = (payload as ApiEnvelope<never> | null)?.error;
    throw new ApiError(
      response.status,
      errBody?.code ?? "INTERNAL_SERVER_ERROR",
      errBody?.message ?? `Request failed with status ${response.status}.`,
    );
  }

  if (payload && typeof payload === "object" && "success" in payload) {
    const envelope = payload as ApiEnvelope<T>;
    if (envelope.success) {
      return (envelope.data ?? ({} as T)) as T;
    }
    throw new ApiError(
      response.status,
      envelope.error?.code ?? "INTERNAL_SERVER_ERROR",
      envelope.error?.message ?? "The request did not succeed.",
    );
  }

  return payload as T;
}

/* ─── Auth ─── */

export interface LoginCredentials {
  email: string;
  password: string;
}

export function loginRequest(credentials: LoginCredentials) {
  return request<import("@/lib/types").LoginResponse>("/auth/login", {
    method: "POST",
    body: credentials,
    unauthenticated: true,
  });
}

export function refreshRequest() {
  return request<import("@/lib/types").LoginResponse>("/auth/refresh", {
    method: "POST",
  });
}

export function logoutRequest() {
  return request<null>("/auth/logout", { method: "POST" });
}

export function fetchCurrentUser() {
  return request<import("@/lib/types").User>("/auth/me");
}

/* ─── Chat ─── */

export function fetchChatHistory() {
  return request<import("@/lib/types").Conversation[]>("/chat/history").then(
    (rows) => ({
      conversations: Array.isArray(rows) ? rows : [],
    }),
  );
}

export function fetchConversation(conversationId: string) {
  return request<import("@/lib/types").ChatMessage[]>(
    `/chat/history/${conversationId}`,
  ).then((rows) => ({
    messages: Array.isArray(rows) ? rows : [],
  }));
}

export function deleteConversation(conversationId: string) {
  return request<null>(`/chat/${conversationId}`, { method: "DELETE" });
}

/**
 * Open a streaming chat request to POST /chat/stream.
 *
 * The backend streams response chunks (SSE-style or NDJSON lines depending on
 * deployment); the caller consumes the returned ReadableStream. Returns the
 * raw fetch Response so callers can read headers (e.g. x-conversation-id).
 */
export async function openChatStream(input: {
  message: string;
  conversation_id?: string;
}): Promise<Response> {
  const token = getAccessToken();
  const response = await fetch(`${API_V1}/chat/stream`, {
    method: "POST",
    headers: {
      Accept: "text/event-stream, application/x-ndjson, application/json",
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(input),
    credentials: "include",
  });

  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const errBody = (payload as ApiEnvelope<never> | null)?.error;
    throw new ApiError(
      response.status,
      errBody?.code ?? "INTERNAL_SERVER_ERROR",
      errBody?.message ?? `Chat stream failed with status ${response.status}.`,
    );
  }
  if (!response.body) {
    throw new ApiError(response.status, "INTERNAL_SERVER_ERROR", "Empty stream.");
  }
  return response;
}

/* ─── Documents ─── */

export function fetchDocuments() {
  return request<import("@/lib/types").DocumentRecord[]>("/documents").then(
    (documents) => ({
      documents: Array.isArray(documents) ? documents : [],
      total: Array.isArray(documents) ? documents.length : 0,
    }),
  );
}

export function fetchDocument(documentId: string) {
  return request<import("@/lib/types").DocumentRecord>(
    `/documents/${documentId}`,
  );
}

export function uploadDocument(form: FormData) {
  return request<import("@/lib/types").DocumentRecord>("/documents", {
    method: "POST",
    body: form,
  });
}

export function deleteDocument(documentId: string) {
  return request<null>(`/documents/${documentId}`, { method: "DELETE" });
}

export function reindexDocument(documentId: string) {
  return request<import("@/lib/types").DocumentRecord>(
    `/documents/${documentId}/reindex`,
    { method: "POST" },
  );
}

/* ─── Admin ─── */

export function fetchSystemStatus() {
  return request<import("@/lib/types").SystemStatus>("/admin/status");
}

export function fetchCollections() {
  return request<import("@/lib/types").CollectionInfo[]>(
    "/admin/collections",
  ).then((rows) => ({ collections: Array.isArray(rows) ? rows : [] }));
}

export function fetchUsers() {
  return request<import("@/lib/types").User[]>("/admin/users").then((rows) => ({
    users: Array.isArray(rows) ? rows : [],
  }));
}

export function createUser(data: any) {
  return request<null>("/admin/users", {
    method: "POST",
    body: JSON.stringify(data),
    headers: { "Content-Type": "application/json" },
  });
}

export function updateUser(userId: string, data: any) {
  return request<null>(`/admin/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
    headers: { "Content-Type": "application/json" },
  });
}

export function resetPassword(userId: string, data: any) {
  return request<null>(`/admin/users/${userId}/reset-password`, {
    method: "POST",
    body: JSON.stringify(data),
    headers: { "Content-Type": "application/json" },
  });
}

export function fetchLogs(params?: { limit?: number; level?: string }) {
  const query = new URLSearchParams();
  if (params?.limit) query.set("limit", String(params.limit));
  if (params?.level) query.set("level", params.level);
  const suffix = query.toString() ? `?${query.toString()}` : "";
  return request<import("@/lib/types").LogEntry[]>(`/admin/logs${suffix}`).then(
    (rows) => ({ logs: Array.isArray(rows) ? rows : [], total: Array.isArray(rows) ? rows.length : 0 }),
  );
}

export function fetchSqlHealth() {
  return request<import("@/lib/types").ServiceHealth>("/sql/health");
}

export function fetchGraphHealth() {
  return request<import("@/lib/types").ServiceHealth>("/graph/health");
}

export function fetchHealth() {
  return request<import("@/lib/types").ServiceHealth>("/health");
}

/* ─── Evaluation ─── */

export function runEvaluation(
  input: import("@/lib/types").EvaluationRunRequest,
) {
  // Map frontend field names to backend EvaluationRequest schema
  return request<Record<string, unknown>>(
    "/evaluation/run",
    {
      method: "POST",
      body: {
        name: input.suite ?? "benchmark",
        config_overrides: {
          ...(input.strategies?.length
            ? { retrieval_strategy: input.strategies[0] }
            : {}),
          ...(input.description ? { description: input.description } : {}),
        },
      },
    },
  );
}

export function fetchEvaluationResults() {
  return request<import("@/lib/types").EvaluationRun[]>(
    "/evaluation/results",
  ).then((rows) => ({ runs: Array.isArray(rows) ? rows : [] }));
}

export function fetchBenchmarks() {
  return request<{ runs?: Record<string, unknown>[] }>(
    "/evaluation/benchmarks",
  ).then((payload) => {
    const runs = payload?.runs ?? [];
    // Map evaluation runs to BenchmarkReport shape for the benchmark cards
    const benchmarks: import("@/lib/types").BenchmarkReport[] = runs.map(
      (run: Record<string, unknown>) => ({
        id: run.id as string,
        name: (run.suite as string) ?? (run.name as string) ?? "Benchmark",
        created_at: run.created_at as string,
        summary: `Strategy: ${run.strategy ?? "default"} · Status: ${run.status ?? "completed"}${run.latency_ms ? ` · ${run.latency_ms}ms` : ""}`,
        results: (run.metrics ?? {}) as Record<string, unknown>,
      }),
    );
    return { benchmarks };
  });
}
