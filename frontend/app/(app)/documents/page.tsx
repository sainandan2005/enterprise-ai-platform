"use client";

import { useCallback, useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { Button } from "@/components/ui/Button";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { Modal } from "@/components/ui/Modal";
import { Table, EmptyState, ErrorBanner, Spinner } from "@/components/ui/Table";
import {
  deleteDocument,
  fetchDocuments,
  fetchCurrentUser,
  reindexDocument,
  uploadDocument,
  ApiError,
} from "@/lib/api-client";
import type { DocumentRecord, User } from "@/lib/types";
import { formatBytes, formatDateTime, formatRelativeTime } from "@/lib/format";

/**
 * /(app)/documents — document management.
 *
 * List all uploaded documents in a data table, upload PDF/DOCX/Markdown/TXT
 * via file picker or drag-and-drop, inspect metadata in a modal, delete with
 * confirmation, and re-index against the current retrieval pipeline.
 */

const ACCEPTED_EXTENSIONS = [".pdf", ".docx", ".md", ".markdown", ".txt"];
const ACCEPT_ATTR = ACCEPTED_EXTENSIONS.join(",");

function isSupported(file: File): boolean {
  const name = file.name.toLowerCase();
  return ACCEPTED_EXTENSIONS.some((ext) => name.endsWith(ext));
}

export default function DocumentsPage() {
  const [documents, setDocuments] = useState<DocumentRecord[] | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const [metadataDoc, setMetadataDoc] = useState<DocumentRecord | null>(null);
  const [deleteDoc, setDeleteDoc] = useState<DocumentRecord | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [uploadFiles, setUploadFiles] = useState<File[]>([]);
  const [uploadMetadata, setUploadMetadata] = useState({
    title: "",
    department: "Engineering",
    country: "US",
    security_level: "Internal",
    allowed_roles: "",
  });
  const fileInputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const result = await fetchDocuments();
      setDocuments(result.documents ?? []);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load documents.",
      );
      setDocuments([]);
    }
  }, []);

  useEffect(() => {
    load();
    fetchCurrentUser()
      .then(setUser)
      .catch(() => setUser(null));
  }, [load]);

  const isAdmin = user?.role === "Administrator";
  const canUpload = user !== null && ["Administrator", "HR", "Finance", "Engineering"].includes(user.role ?? "");

  async function handleFilesSelected(files: FileList | File[]) {
    const list = Array.from(files);
    if (list.length === 0) return;

    const unsupported = list.filter((file) => !isSupported(file));
    if (unsupported.length > 0) {
      setUploadError(
        `Unsupported format: ${unsupported.map((f) => f.name).join(", ")}. Supported formats: PDF, DOCX, Markdown, TXT.`,
      );
      return;
    }

    const MAX_SIZE_MB = 50;
    const tooLarge = list.filter((file) => file.size > MAX_SIZE_MB * 1024 * 1024);
    if (tooLarge.length > 0) {
      setUploadError(
        `File too large: ${tooLarge.map((f) => f.name).join(", ")}. Maximum file size is ${MAX_SIZE_MB}MB.`,
      );
      return;
    }

    setUploadError(null);
    setUploadFiles(list);
  }

  async function confirmUpload() {
    setUploadError(null);
    setUploading(true);
    try {
      for (const file of uploadFiles) {
        const form = new FormData();
        form.append("file", file);
        if (uploadMetadata.title && uploadFiles.length === 1) {
          form.append("title", uploadMetadata.title);
        }
        form.append("department", uploadMetadata.department);
        form.append("country", uploadMetadata.country);
        form.append("security_level", uploadMetadata.security_level);
        form.append("allowed_roles", uploadMetadata.allowed_roles);
        
        await uploadDocument(form);
      }
      await load();
      setUploadFiles([]);
      setUploadMetadata({
        title: "",
        department: "Engineering",
        country: "US",
        security_level: "Internal",
        allowed_roles: "",
      });
    } catch (err) {
      setUploadError(
        err instanceof ApiError ? err.message : "Upload failed.",
      );
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    if (event.target.files) handleFilesSelected(event.target.files);
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragActive(false);
    if (event.dataTransfer.files) handleFilesSelected(event.dataTransfer.files);
  }

  async function handleDelete() {
    if (!deleteDoc) return;
    setBusyId(deleteDoc.id);
    try {
      await deleteDocument(deleteDoc.id);
      setDocuments((prev) => prev?.filter((d) => d.id !== deleteDoc.id) ?? null);
      setDeleteDoc(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to delete document.",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function handleReindex(document: DocumentRecord) {
    setBusyId(document.id);
    try {
      await reindexDocument(document.id);
      await load();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to re-index document.",
      );
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <span className="eyebrow">Documents</span>
          <h1 className="display-lg">Manage your knowledge base.</h1>
          <p className="max-w-xl text-sm leading-5 tracking-body-sm text-body">
            Upload PDF, DOCX, Markdown, or TXT files. The backend ingests,
            chunks, and indexes them for retrieval.
          </p>
        </div>
        {canUpload && (
          <>
            <Button
              variant="primary-sm"
              loading={uploading}
              onClick={() => fileInputRef.current?.click()}
            >
              Upload document
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPT_ATTR}
              multiple
              className="hidden"
              onChange={onFileChange}
            />
          </>
        )}
      </div>

      {/* Drop zone */}
      {canUpload && (
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={onDrop}
          onClick={() => fileInputRef.current?.click()}
          className={[
            "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-6 py-10 text-center transition-colors",
            dragActive
              ? "border-link bg-link-bg-soft/40"
              : "border-hairline-strong bg-canvas hover:bg-canvas-soft",
          ].join(" ")}
        >
          <p className="text-sm leading-5 tracking-body-sm text-ink">
            Drag and drop files here, or click to browse.
          </p>
          <p className="caption-mono">PDF · DOCX · MD · TXT</p>
        </div>
      )}

      {/* Upload Metadata Modal */}
      <Modal
        open={uploadFiles.length > 0}
        onClose={() => setUploadFiles([])}
        title="Upload Document Options"
      >
        <div className="flex flex-col gap-4 py-2">
          <p className="text-sm leading-5 tracking-body-sm text-body">
            You are about to upload {uploadFiles.length} file(s). Set their visibility and metadata below.
          </p>
          
          {uploadFiles.length === 1 && (
            <div className="flex flex-col gap-1.5">
              <label className="caption-mono uppercase text-ink">Title (Optional)</label>
              <input
                type="text"
                className="w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-ink outline-none focus:border-link"
                placeholder={uploadFiles[0].name}
                value={uploadMetadata.title}
                onChange={(e) => setUploadMetadata((prev) => ({ ...prev, title: e.target.value }))}
              />
            </div>
          )}

          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-1.5">
              <label className="caption-mono uppercase text-ink">Department</label>
              <select
                className="w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-ink outline-none focus:border-link"
                value={uploadMetadata.department}
                onChange={(e) => setUploadMetadata((prev) => ({ ...prev, department: e.target.value }))}
              >
                <option value="Engineering">Engineering</option>
                <option value="HR">HR</option>
                <option value="Finance">Finance</option>
                <option value="Legal">Legal</option>
                <option value="Sales">Sales</option>
                <option value="Marketing">Marketing</option>
              </select>
            </div>
            
            <div className="flex flex-col gap-1.5">
              <label className="caption-mono uppercase text-ink">Security Level</label>
              <select
                className="w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-ink outline-none focus:border-link"
                value={uploadMetadata.security_level}
                onChange={(e) => setUploadMetadata((prev) => ({ ...prev, security_level: e.target.value }))}
              >
                <option value="Public">Public</option>
                <option value="Internal">Internal</option>
                <option value="Confidential">Confidential</option>
                <option value="Restricted">Restricted</option>
              </select>
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="caption-mono uppercase text-ink">Allowed Roles (Comma separated)</label>
            <input
              type="text"
              className="w-full rounded-md border border-hairline bg-canvas px-3 py-2 text-sm text-ink outline-none focus:border-link"
              placeholder="e.g. Engineering, Administrator"
              value={uploadMetadata.allowed_roles}
              onChange={(e) => setUploadMetadata((prev) => ({ ...prev, allowed_roles: e.target.value }))}
            />
            <span className="text-xs text-mute">Defaults to your role; Administrator is always included.</span>
          </div>

          <div className="mt-4 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setUploadFiles([])} disabled={uploading}>
              Cancel
            </Button>
            <Button variant="primary" onClick={confirmUpload} loading={uploading}>
              Upload
            </Button>
          </div>
        </div>
      </Modal>


      {uploadError && <ErrorBanner message={uploadError} onRetry={() => setUploadError(null)} />}
      {error && <ErrorBanner message={error} onRetry={load} />}

      <Card level={2} padded={false}>
        <div className="px-6 pt-6">
          <CardHeader
            title="All documents"
            description={
              documents ? `${documents.length} file${documents.length === 1 ? "" : "s"}` : undefined
            }
            action={
              <Button variant="secondary-sm" onClick={load}>
                Refresh
              </Button>
            }
          />
        </div>
        {documents === null ? (
          <Spinner label="Loading documents…" />
        ) : documents.length === 0 ? (
          <div className="px-6 pb-6">
            <EmptyState
              title="No documents uploaded yet."
              description="Upload your first document to start asking questions grounded in your content."
            />
          </div>
        ) : (
          <Table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Status</th>
                <th>Size</th>
                <th>Chunks</th>
                <th>Uploaded</th>
                <th className="text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {documents.map((document) => (
                <tr key={document.id}>
                  <td className="max-w-[280px] truncate font-medium">
                    {document.title ?? document.filename}
                  </td>
                  <td>
                    <Badge tone={statusTone(document.status)}>
                      {document.status ?? "unknown"}
                    </Badge>
                  </td>
                  <td>{formatBytes(document.size_bytes)}</td>
                  <td>{document.chunk_count ?? "—"}</td>
                  <td>{formatRelativeTime(document.created_at)}</td>
                  <td>
                    <div className="flex justify-end gap-2">
                      <Button
                        variant="secondary-sm"
                        onClick={() => setMetadataDoc(document)}
                      >
                        Details
                      </Button>
                      {isAdmin && (
                        <>
                          <Button
                            variant="secondary-sm"
                            loading={busyId === document.id}
                            onClick={() => handleReindex(document)}
                          >
                            Reindex
                          </Button>
                          <Button
                            variant="danger"
                            onClick={() => setDeleteDoc(document)}
                          >
                            Delete
                          </Button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>

      {/* Metadata modal */}
      <Modal
        open={metadataDoc !== null}
        onClose={() => setMetadataDoc(null)}
        title="Document metadata."
        wide
      >
        {metadataDoc && (
          <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
            {[
              ["Filename", metadataDoc.filename],
              ["Document ID", metadataDoc.id],
              ["Status", metadataDoc.status],
              ["Content type", metadataDoc.content_type],
              ["Size", formatBytes(metadataDoc.size_bytes)],
              ["Chunks", metadataDoc.chunk_count?.toString()],
              ["Collection", metadataDoc.collection],
              ["Department", metadataDoc.department],
              ["Security level", metadataDoc.security_level],
              ["Tags", metadataDoc.tags?.join(", ")],
              ["Uploaded", formatDateTime(metadataDoc.created_at)],
              ["Indexed", formatDateTime(metadataDoc.indexed_at)],
              ["Last updated", formatDateTime(metadataDoc.updated_at)],
            ].map(([label, value]) => (
              <div key={label as string} className="flex flex-col gap-0.5">
                <dt className="caption-mono uppercase">{label}</dt>
                <dd className="break-all text-sm leading-5 tracking-body-sm text-ink">
                  {value || "—"}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Modal>

      {/* Delete confirmation modal */}
      <Modal
        open={deleteDoc !== null}
        onClose={() => setDeleteDoc(null)}
        title="Delete document."
        footer={
          <>
            <Button variant="secondary-sm" onClick={() => setDeleteDoc(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={busyId === deleteDoc?.id}
              onClick={handleDelete}
            >
              Delete
            </Button>
          </>
        }
      >
        <p className="text-sm leading-5 tracking-body-sm text-body">
          This permanently removes{" "}
          <span className="font-medium text-ink">
            {deleteDoc?.title ?? deleteDoc?.filename}
          </span>{" "}
          and all of its indexed chunks. This action cannot be undone.
        </p>
      </Modal>
    </div>
  );
}
