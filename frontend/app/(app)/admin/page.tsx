"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { Select } from "@/components/ui/Input";
import { Table, EmptyState, ErrorBanner, Spinner } from "@/components/ui/Table";
import {
  fetchCollections,
  fetchGraphHealth,
  fetchLogs,
  fetchSqlHealth,
  fetchSystemStatus,
  fetchUsers,
  createUser,
  updateUser,
  resetPassword,
  ApiError,
} from "@/lib/api-client";
import { Modal } from "@/components/ui/Modal";
import { Input } from "@/components/ui/Input";
import type {
  CollectionInfo,
  ComponentHealth,
  LogEntry,
  SystemStatus,
  User,
} from "@/lib/types";
import { formatDateTime, formatNumber, formatRelativeTime, formatUptime } from "@/lib/format";

/**
 * /(app)/admin — administration dashboard.
 *
 * Sections, top to bottom:
 *   1. System health — backend, PostgreSQL, Qdrant, Neo4j status tiles.
 *   2. Collections — Qdrant collections with vector/point counts.
 *   3. Users — registered user list.
 *   4. Logs — structured log viewer with level filtering.
 */

const LOG_LEVELS = ["all", "debug", "info", "warning", "error", "critical"];

interface HealthTile {
  name: string;
  status: string;
  detail?: string;
  latencyMs?: number | null;
}

export default function AdminPage() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [collections, setCollections] = useState<CollectionInfo[] | null>(null);
  const [users, setUsers] = useState<User[] | null>(null);
  const [logs, setLogs] = useState<LogEntry[] | null>(null);
  const [logLevel, setLogLevel] = useState("all");
  const [statusExtras, setStatusExtras] = useState<HealthTile[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  
  // Tabs
  const [activeTab, setActiveTab] = useState<"health" | "users" | "logs">("health");

  // User Modals
  const [showCreateUser, setShowCreateUser] = useState(false);
  const [editUser, setEditUser] = useState<User | null>(null);
  const [resetPwdUser, setResetPwdUser] = useState<User | null>(null);
  
  const [userForm, setUserForm] = useState({ email: "", password: "", full_name: "", role: "Employee", department: "Engineering", country: "US" });
  const [editForm, setEditForm] = useState({ role: "", department: "", country: "", is_active: true });
  const [pwdForm, setPwdForm] = useState({ new_password: "" });
  const [actionLoading, setActionLoading] = useState(false);

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const [statusResult, collectionResult, userResult, logResult, sqlHealth, graphHealth] =
        await Promise.allSettled([
          fetchSystemStatus(),
          fetchCollections(),
          fetchUsers(),
          fetchLogs({ limit: 100 }),
          fetchSqlHealth(),
          fetchGraphHealth(),
        ]);

      if (statusResult.status === "fulfilled") setStatus(statusResult.value);
      if (collectionResult.status === "fulfilled")
        setCollections(collectionResult.value.collections ?? []);
      if (userResult.status === "fulfilled") setUsers(userResult.value.users ?? []);
      if (logResult.status === "fulfilled") setLogs(logResult.value.logs ?? []);

      const extras: HealthTile[] = [];
      if (sqlHealth.status === "fulfilled") {
        extras.push({
          name: "PostgreSQL probe",
          status: sqlHealth.value.status,
          detail: sqlHealth.value.detail,
          latencyMs: sqlHealth.value.latency_ms,
        });
      }
      if (graphHealth.status === "fulfilled") {
        extras.push({
          name: "Neo4j probe",
          status: graphHealth.value.status,
          detail: graphHealth.value.detail,
          latencyMs: graphHealth.value.latency_ms,
        });
      }
      setStatusExtras(extras);

      const anySuccess = [
        statusResult,
        collectionResult,
        userResult,
        logResult,
      ].some((r) => r.status === "fulfilled");
      if (!anySuccess) {
        setError("Unable to reach the administration API.");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load admin data.");
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    fetchLogs({ limit: 100, level: logLevel === "all" ? undefined : logLevel })
      .then((result) => setLogs(result.logs ?? []))
      .catch(() => setLogs([]));
  }, [logLevel]);

  async function handleRefresh() {
    setRefreshing(true);
    await loadAll();
    setRefreshing(false);
  }

  const healthTiles = useMemo<HealthTile[]>(() => {
    const tiles: HealthTile[] = [];

    // The backend returns { components: { postgresql: {...}, qdrant: {...}, ... } }
    // Map backend component keys to display labels.
    const componentKeyMap: Record<string, string> = {
      postgresql: "PostgreSQL",
      qdrant: "Qdrant",
      neo4j: "Neo4j",
      "embedding-service": "Embedding Service",
      "reranker-service": "Reranker Service",
    };

    // Always show a "Backend" tile based on overall status.
    tiles.push({
      name: "Backend",
      status: status?.status ?? "unknown",
    });

    // Read from the components dict (the actual backend shape).
    const components = status?.components;
    if (components && typeof components === "object" && !Array.isArray(components)) {
      // components is a dict like { postgresql: { status: "ok" }, ... }
      const componentDict = components as unknown as Record<string, Record<string, unknown>>;
      for (const [key, value] of Object.entries(componentDict)) {
        if (value && typeof value === "object") {
          tiles.push({
            name: componentKeyMap[key] ?? key,
            status: (value.status as string) ?? "unknown",
            detail: value.detail as string | undefined,
            latencyMs: value.latency_ms as number | undefined,
          });
        }
      }
    } else {
      // Fallback: try named top-level fields (backend, postgres, qdrant, neo4j).
      const fromComponent = (key: string, label: string, component?: ComponentHealth) => {
        tiles.push({
          name: label,
          status: component?.status ?? (status?.[key] as string | undefined) ?? "unknown",
          detail: component?.detail,
          latencyMs: component?.latency_ms,
        });
      };
      fromComponent("postgres", "PostgreSQL", status?.postgres);
      fromComponent("qdrant", "Qdrant", status?.qdrant);
      fromComponent("neo4j", "Neo4j", status?.neo4j);
    }

    // Merge any extra probe data (SQL/Graph health checks).
    for (const extra of statusExtras) {
      const match = tiles.find((t) =>
        extra.name.toLowerCase().includes(t.name.toLowerCase().split(" ")[0].toLowerCase()),
      );
      if (match && match.latencyMs === undefined) {
        match.latencyMs = extra.latencyMs;
      }
    }

    return tiles;
  }, [status, statusExtras]);

  async function handleCreateUser() {
    setActionLoading(true);
    try {
      await createUser(userForm);
      setShowCreateUser(false);
      setUserForm({ email: "", password: "", full_name: "", role: "Employee", department: "Engineering", country: "US" });
      loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create user");
    } finally {
      setActionLoading(false);
    }
  }

  async function handleEditUser() {
    if (!editUser) return;
    setActionLoading(true);
    try {
      await updateUser(editUser.id, editForm);
      setEditUser(null);
      loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update user");
    } finally {
      setActionLoading(false);
    }
  }

  async function handleResetPassword() {
    if (!resetPwdUser) return;
    setActionLoading(true);
    try {
      await resetPassword(resetPwdUser.id, pwdForm);
      setResetPwdUser(null);
      setPwdForm({ new_password: "" });
      alert("Password reset successfully");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reset password");
    } finally {
      setActionLoading(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <span className="eyebrow">Administration</span>
          <h1 className="display-lg">System Dashboard.</h1>
          <p className="max-w-xl text-sm leading-5 tracking-body-sm text-body">
            Manage system health, users, and logs.
          </p>
        </div>
        <Button variant="secondary-sm" loading={refreshing} onClick={() => {
          setRefreshing(true);
          loadAll().finally(() => setRefreshing(false));
        }}>
          Refresh all
        </Button>
      </div>

      <div className="flex gap-4 border-b border-hairline-strong pb-2">
        {(["health", "users", "logs"] as const).map((tab) => (
          <button
            key={tab}
            onClick={() => setActiveTab(tab)}
            className={`caption-mono uppercase px-2 py-1 transition-colors ${
              activeTab === tab
                ? "text-link border-b-2 border-link font-bold"
                : "text-mute hover:text-ink"
            }`}
          >
            {tab}
          </button>
        ))}
      </div>

      {error && <ErrorBanner message={error} onRetry={loadAll} />}


      {activeTab === "health" && (
        <>
          {/* ─── System health ─── */}
      <section className="flex flex-col gap-4">
        <div className="flex items-baseline justify-between">
          <h2 className="display-sm">System health.</h2>
          {status && (
            <div className="flex items-center gap-3">
              <Badge tone={statusTone(status.status)}>
                overall: {status.status ?? "unknown"}
              </Badge>
              {status.version && (
                <span className="caption-mono">v{status.version}</span>
              )}
              <span className="caption-mono">
                uptime {formatUptime(status.uptime_seconds)}
              </span>
            </div>
          )}
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {healthTiles.map((tile) => (
            <Card key={tile.name} level={2}>
              <div className="flex flex-col gap-2">
                <span className="eyebrow">{tile.name}</span>
                <div className="flex items-center gap-2">
                  <Badge tone={statusTone(tile.status)}>{tile.status}</Badge>
                  {tile.latencyMs != null && (
                    <span className="caption-mono">{tile.latencyMs} ms</span>
                  )}
                </div>
                {tile.detail && (
                  <p className="text-xs leading-4 text-mute">{tile.detail}</p>
                )}
              </div>
            </Card>
          ))}
        </div>
      </section>

      {/* ─── Collections ─── */}
      <section className="flex flex-col gap-4">
        <h2 className="display-sm">Qdrant collections.</h2>
        <Card level={2} padded={false}>
          {collections === null ? (
            <Spinner label="Loading collections…" />
          ) : collections.length === 0 ? (
            <div className="p-6">
              <EmptyState
                title="No collections found."
                description="Collections are created automatically when documents are indexed."
              />
            </div>
          ) : (
            <Table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Points</th>
                  <th>Vectors</th>
                  <th>Vector size</th>
                  <th>Distance</th>
                </tr>
              </thead>
              <tbody>
                {collections.map((collection) => (
                  <tr key={collection.name}>
                    <td className="font-medium">{collection.name}</td>
                    <td>
                      <Badge tone={statusTone(collection.status)}>
                        {collection.status ?? "unknown"}
                      </Badge>
                    </td>
                    <td>{formatNumber(collection.points_count)}</td>
                    <td>{formatNumber(collection.vectors_count)}</td>
                    <td>{collection.vector_size ?? "—"}</td>
                    <td>{collection.distance ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Card>
      </section>

        </>
      )}

      {activeTab === "users" && (
        <>
          {/* ─── Users ─── */}
      <section className="flex flex-col gap-4">
        <div className="flex items-center justify-between"><h2 className="display-sm">Users.</h2><Button variant="primary-sm" onClick={() => setShowCreateUser(true)}>Create User</Button></div>
        <Card level={2} padded={false}>
          {users === null ? (
            <Spinner label="Loading users…" />
          ) : users.length === 0 ? (
            <div className="p-6">
              <EmptyState title="No users registered." />
            </div>
          ) : (
            <Table>
              <thead>
                <tr>
                  <th>Email</th>
                  <th>Name</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Last login</th>
                  <th>Created</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => (
                  <tr key={user.id}>
                    <td className="font-medium">{user.email}</td>
                    <td>{user.full_name ?? "—"}</td>
                    <td>
                      <Badge tone={user.role === "admin" ? "violet" : "default"}>
                        {user.role ?? "user"}
                      </Badge>
                    </td>
                    <td>
                      <Badge tone={user.is_active === false ? "error" : "success"}>
                        {user.is_active === false ? "inactive" : "active"}
                      </Badge>
                    </td>
                    <td>{formatRelativeTime(user.last_login_at)}</td>
                    <td>{formatDateTime(user.created_at)}</td>
                    <td>
                      <div className="flex justify-end gap-2">
                        <Button variant="secondary-sm" onClick={() => {
                          setEditUser(user);
                          setEditForm({ role: user.role ?? "", department: typeof user.department === "string" ? user.department : "", country: typeof user.country === "string" ? user.country : "", is_active: user.is_active ?? true });
                        }}>Edit</Button>
                        <Button variant="danger" onClick={() => {
                          setResetPwdUser(user);
                        }}>Reset Pwd</Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
        </Card>
      </section>

        </>
      )}

      {activeTab === "logs" && (
        <>
          {/* ─── Logs ─── */}
      <section className="flex flex-col gap-4">
        <div className="flex items-end justify-between">
          <h2 className="display-sm">Logs.</h2>
          <div className="w-40">
            <Select
              label="Level"
              name="log-level"
              value={logLevel}
              onChange={(event) => setLogLevel(event.target.value)}
            >
              {LOG_LEVELS.map((level) => (
                <option key={level} value={level}>
                  {level}
                </option>
              ))}
            </Select>
          </div>
        </div>
        <Card level={2} padded={false}>
          {logs === null ? (
            <Spinner label="Loading logs…" />
          ) : logs.length === 0 ? (
            <div className="p-6">
              <EmptyState title="No log entries." />
            </div>
          ) : (
            <div className="max-h-[480px] overflow-y-auto rounded-md bg-primary p-4">
              <ul className="flex flex-col gap-1">
                {logs.map((log, index) => (
                  <li
                    key={`${log.timestamp ?? index}-${index}`}
                    className="code-text flex flex-wrap items-baseline gap-x-3 text-on-primary/90"
                  >
                    <span className="text-on-primary/50">
                      {log.timestamp
                        ? new Date(log.timestamp).toLocaleTimeString(undefined, {
                            hour12: false,
                          })
                        : "—"}
                    </span>
                    <span
                      className={[
                        "uppercase",
                        (log.level ?? "").toLowerCase() === "error"
                          ? "text-error-soft"
                          : (log.level ?? "").toLowerCase() === "warning"
                            ? "text-warning"
                            : "text-cyan",
                      ].join(" ")}
                    >
                      {(log.level ?? "info").slice(0, 5)}
                    </span>
                    {log.service && (
                      <span className="text-on-primary/50">[{log.service}]</span>
                    )}
                    <span className="min-w-0 break-words">{log.message}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      </section>
        </>
      )}

      {/* Create User Modal */}
      <Modal open={showCreateUser} onClose={() => setShowCreateUser(false)} title="Create User">
        <div className="flex flex-col gap-4 py-2">
          <Input label="Email" value={userForm.email} onChange={(e) => setUserForm({...userForm, email: e.target.value})} />
          <Input label="Password" type="password" value={userForm.password} onChange={(e) => setUserForm({...userForm, password: e.target.value})} />
          <Input label="Full Name" value={userForm.full_name} onChange={(e) => setUserForm({...userForm, full_name: e.target.value})} />
          <Select label="Role" value={userForm.role} onChange={(e) => setUserForm({...userForm, role: e.target.value})}>
            <option value="Employee">Employee</option>
            <option value="Administrator">Administrator</option>
            <option value="Engineering">Engineering</option>
            <option value="HR">HR</option>
            <option value="Finance">Finance</option>
          </Select>
          <Input label="Department" value={userForm.department} onChange={(e) => setUserForm({...userForm, department: e.target.value})} />
          <Input label="Country" value={userForm.country} onChange={(e) => setUserForm({...userForm, country: e.target.value})} />
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setShowCreateUser(false)}>Cancel</Button>
            <Button variant="primary" loading={actionLoading} onClick={handleCreateUser}>Create</Button>
          </div>
        </div>
      </Modal>

      {/* Edit User Modal */}
      <Modal open={!!editUser} onClose={() => setEditUser(null)} title="Edit User">
        <div className="flex flex-col gap-4 py-2">
          <Select label="Role" value={editForm.role} onChange={(e) => setEditForm({...editForm, role: e.target.value})}>
            <option value="Employee">Employee</option>
            <option value="Administrator">Administrator</option>
            <option value="Engineering">Engineering</option>
            <option value="HR">HR</option>
            <option value="Finance">Finance</option>
          </Select>
          <Input label="Department" value={editForm.department} onChange={(e) => setEditForm({...editForm, department: e.target.value})} />
          <Input label="Country" value={editForm.country} onChange={(e) => setEditForm({...editForm, country: e.target.value})} />
          <Select label="Status" value={editForm.is_active ? "true" : "false"} onChange={(e) => setEditForm({...editForm, is_active: e.target.value === "true"})}>
            <option value="true">Active</option>
            <option value="false">Inactive</option>
          </Select>
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setEditUser(null)}>Cancel</Button>
            <Button variant="primary" loading={actionLoading} onClick={handleEditUser}>Save</Button>
          </div>
        </div>
      </Modal>

      {/* Reset Password Modal */}
      <Modal open={!!resetPwdUser} onClose={() => setResetPwdUser(null)} title="Reset Password">
        <div className="flex flex-col gap-4 py-2">
          <Input label="New Password" type="password" value={pwdForm.new_password} onChange={(e) => setPwdForm({new_password: e.target.value})} />
          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setResetPwdUser(null)}>Cancel</Button>
            <Button variant="danger" loading={actionLoading} onClick={handleResetPassword}>Reset</Button>
          </div>
        </div>
      </Modal>

    </div>
  );
}
