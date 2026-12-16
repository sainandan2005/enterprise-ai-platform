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
import { redirectToLogin } from "@/lib/auth";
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

function createAbortError(): DOMException {
  return new DOMException("The request was aborted.", "AbortError");
}

let refreshInFlight: Promise<boolean> | null = null;

async function performRefresh(): Promise<boolean> {
  try {
    const response = await fetch("/api/auth/refresh", {
      method: "POST",
      credentials: "include",
    });
    if (response.ok) return true;
    // A 401/403 means the refresh token itself was rejected, so the session
    // cannot be recovered. Clear the page state via a login redirect. Other
    // failures (5xx/network) are transient: keep cookies and surface an error.
    if (response.status === 401 || response.status === 403) {
      redirectToLogin();
    }
    return false;
  } catch {
    return false;
  }
}

/**
 * Exchange the httpOnly refresh cookie for a new access token.
 *
 * Concurrent 401 responses share a single refresh request. Resolves true when
 * the session was refreshed and the caller should replay its request once.
 * Callers that pass an AbortSignal can stop waiting without cancelling the
 * shared refresh other requests may depend on.
 */
function refreshSession(signal?: AbortSignal): Promise<boolean> {
  if (signal?.aborted) return Promise.reject(createAbortError());
  if (!refreshInFlight) {
    refreshInFlight = performRefresh().finally(() => {
      refreshInFlight = null;
    });
  }
  const pending = refreshInFlight;
  if (!signal) return pending;
  return new Promise<boolean>((resolve, reject) => {
    const onAbort = () => reject(createAbortError());
    signal.addEventListener("abort", onAbort, { once: true });
    pending.then(
      (refreshed) => {
        signal.removeEventListener("abort", onAbort);
        resolve(refreshed);
      },
      (error) => {
        signal.removeEventListener("abort", onAbort);
        reject(error);
      },
    );
  });
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  /** Skip automatic Authorization injection (e.g. login). */
  unauthenticated?: boolean;
  /** Optional abort signal forwarded to fetch (and to a refresh replay). */
  signal?: AbortSignal;
  /** Internal: the request already went through one refresh replay. */
  _replayed?: boolean;
}

/**
 * Perform a JSON request and unwrap the standard response envelope.
 * Returns the raw `data` payload on success; throws ApiError otherwise.
 */
async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, headers = {}, unauthenticated, signal } = options;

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
    signal,
  });

  const isJson = response.headers
    .get("content-type")
    ?.includes("application/json");
  const payload = isJson ? await response.json().catch(() => null) : null;

  // Access token expired (60 min): try one silent refresh, then replay the
  // original request once. Prevents random 401s mid-session.
  if (response.status === 401 && !unauthenticated && !options._replayed) {
    const refreshed = await refreshSession(signal);
    if (refreshed) {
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

interface ChatStreamInput {
  message: string;
  conversation_id?: string;
}

interface ChatStreamOptions {
  /** Abort signal used to cancel the request and its response reader. */
  signal?: AbortSignal;
}

async function fetchChatStream(
  input: ChatStreamInput,
  signal?: AbortSignal,
): Promise<Response> {
  const token = getAccessToken();
  return fetch(`${API_V1}/chat/stream`, {
    method: "POST",
    headers: {
      Accept: "text/event-stream, application/x-ndjson, application/json",
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(input),
    credentials: "include",
    signal,
  });
}

/**
 * Open a streaming chat request to POST /chat/stream.
 *
 * If the access token has expired, refreshes the session once and replays the
 * request (same shared refresh logic as `request()`). Forwards the caller's
 * AbortSignal so generation can be cancelled from the UI. The backend streams
 * SSE/NDJSON chunks; the caller consumes the returned ReadableStream.
 */
export async function openChatStream(
  input: ChatStreamInput,
  options: ChatStreamOptions = {},
): Promise<Response> {
  const { signal } = options;
  let response = await fetchChatStream(input, signal);

  if (response.status === 401) {
    const payload = await response.json().catch(() => null);
    const refreshed = await refreshSession(signal);
    if (!refreshed) {
      const errBody = (payload as ApiEnvelope<never> | null)?.error;
      throw new ApiError(
        401,
        errBody?.code ?? "AUTHENTICATION_FAILED",
        errBody?.message ?? "Chat stream failed with status 401.",
      );
    }
    response = await fetchChatStream(input, signal);
  }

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

export interface CreateUserPayload {
  email: string;
  password: string;
  full_name: string;
  role: string;
  department: string;
  country: string;
}

export interface UpdateUserPayload {
  role?: string;
  department?: string;
  country?: string;
  is_active?: boolean;
}

export interface ResetPasswordPayload {
  new_password: string;
}

export function createUser(data: CreateUserPayload) {
  return request<null>("/admin/users", {
    method: "POST",
    body: data,
  });
}

export function updateUser(userId: string, data: UpdateUserPayload) {
  return request<null>(`/admin/users/${userId}`, {
    method: "PATCH",
    body: data,
  });
}

export function resetPassword(userId: string, data: ResetPasswordPayload) {
  return request<null>(`/admin/users/${userId}/reset-password`, {
    method: "POST",
    body: data,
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
