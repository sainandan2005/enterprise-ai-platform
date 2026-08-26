/**
 * Shared API data contracts for the Enterprise AI Platform.
 *
 * These mirror the endpoints in specs/api-specification.md. Fields besides the
 * primary identifiers are kept intentionally permissive where the backend
 * schema is not yet frozen — the frontend never depends on them for logic.
 */

export interface ApiErrorBody {
  code: string;
  message: string;
}

export interface ApiEnvelope<T> {
  success: boolean;
  data: T | null;
  message: string | null;
  error?: ApiErrorBody;
}

/* ─── Auth ─── */

export interface User {
  id: string;
  email: string;
  full_name?: string;
  role?: string;
  is_active?: boolean;
  created_at?: string;
  last_login_at?: string;
  [key: string]: unknown;
}

export interface LoginResponse {
  access_token: string;
  refresh_token?: string;
  token_type?: string;
  expires_in?: number;
  user?: User;
}

/* ─── Chat ─── */

export interface Citation {
  document_id?: string;
  chunk_id?: string;
  title?: string;
  source?: string;
  page?: number | null;
  section?: string;
  score?: number;
  excerpt?: string;
  [key: string]: unknown;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  citations?: Citation[];
  created_at?: string;
  [key: string]: unknown;
}

export interface Conversation {
  id: string;
  title?: string;
  created_at?: string;
  updated_at?: string;
  message_count?: number;
  [key: string]: unknown;
}

export interface ChatHistoryResponse {
  conversations: Conversation[];
}

export interface ConversationDetailResponse {
  conversation: Conversation;
  messages: ChatMessage[];
}

/* ─── Documents ─── */

export type DocumentStatus =
  | "pending"
  | "processing"
  | "indexed"
  | "failed"
  | "reindexing"
  | string;

export interface DocumentRecord {
  id: string;
  filename: string;
  content_type?: string;
  size_bytes?: number;
  status?: DocumentStatus;
  chunk_count?: number;
  title?: string;
  department?: string;
  security_level?: string;
  tags?: string[];
  created_at?: string;
  updated_at?: string;
  indexed_at?: string;
  collection?: string;
  error?: string | null;
  metadata?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface DocumentListResponse {
  documents: DocumentRecord[];
  total?: number;
}

/* ─── Admin ─── */

export type HealthState = "healthy" | "degraded" | "unhealthy" | "unknown";

export interface ComponentHealth {
  name: string;
  status: HealthState | string;
  latency_ms?: number | null;
  detail?: string;
  [key: string]: unknown;
}

export interface SystemStatus {
  status?: HealthState | string;
  version?: string;
  uptime_seconds?: number;
  backend?: ComponentHealth;
  postgres?: ComponentHealth;
  qdrant?: ComponentHealth;
  neo4j?: ComponentHealth;
  components?: ComponentHealth[];
  [key: string]: unknown;
}

export interface CollectionInfo {
  name: string;
  vectors_count?: number;
  points_count?: number;
  status?: string;
  vector_size?: number;
  distance?: string;
  [key: string]: unknown;
}

export interface CollectionListResponse {
  collections: CollectionInfo[];
}

export interface UserListResponse {
  users: User[];
}

export interface LogEntry {
  timestamp?: string;
  level?: string;
  message?: string;
  service?: string;
  request_id?: string;
  [key: string]: unknown;
}

export interface LogListResponse {
  logs: LogEntry[];
  total?: number;
}

/* ─── Evaluation ─── */

export interface EvaluationMetric {
  name: string;
  value: number;
  [key: string]: unknown;
}

export interface EvaluationRun {
  id: string;
  name?: string;
  suite?: string;
  strategy?: string;
  status?: string;
  created_at?: string;
  completed_at?: string;
  metrics?: EvaluationMetric[] | Record<string, number>;
  [key: string]: unknown;
}

export interface EvaluationRunRequest {
  suite: string;
  strategies?: string[];
  description?: string;
}

export interface EvaluationRunResponse {
  run_id: string;
  status?: string;
  [key: string]: unknown;
}

export interface EvaluationResultsResponse {
  runs: EvaluationRun[];
}

export interface BenchmarkReport {
  id: string;
  name?: string;
  created_at?: string;
  summary?: string;
  results?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface BenchmarkListResponse {
  benchmarks: BenchmarkReport[];
}

/* ─── Health probes ─── */

export interface ServiceHealth {
  status: string;
  detail?: string;
  latency_ms?: number | null;
  [key: string]: unknown;
}
