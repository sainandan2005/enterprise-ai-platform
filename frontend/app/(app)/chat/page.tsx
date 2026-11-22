"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import {
  deleteConversation,
  fetchChatHistory,
  fetchConversation,
  openChatStream,
  ApiError,
} from "@/lib/api-client";
import type { ChatMessage, Citation, Conversation } from "@/lib/types";
import { formatRelativeTime } from "@/lib/format";
import { Markdown } from "@/components/ui/Markdown";

/**
 * /(app)/chat — streaming chat surface.
 *
 * Layout: conversation list (left), message thread (center), citations panel
 * (right). The thread streams token-by-token from POST /chat/stream; when the
 * stream ends we collect any citation payload the backend attached (either as
 * a trailing `citations` SSE/NDJSON event or a `meta` frame).
 *
 * Stream parsing is tolerant: it accepts SSE (`data: {...}\n\n`) or NDJSON
 * lines, and each frame may carry `delta`/`token`/`content` text plus an
 * optional `citations` array.
 */

interface StreamFrame {
  type?: string;
  message?: string;
  delta?: string;
  token?: string;
  content?: string;
  citations?: Citation[];
  conversation_id?: string;
  done?: boolean;
}

const CITATION_MARKER = /[\[【][\s\u00a0\u202f]*source[\s\u00a0\u202f]*(\d+)[\s\u00a0\u202f]*[\]】]/gi;

/**
 * Sources the answer actually points at, one chip per document.
 *
 * `citations` is everything retrieval returned for the turn, so rendering it
 * whole lists documents the answer never used and repeats a document once per
 * chunk (three chips reading "Sainandan's Resume"). Only markers in the text
 * count here, and later chunks fold into the document already listed.
 */
function citedSources(content: string, citations?: Citation[]): Citation[] {
  if (!citations?.length || !content) return [];
  const seen = new Set<string>();
  const cited: Citation[] = [];
  for (const match of content.matchAll(CITATION_MARKER)) {
    const citation = citations[Number(match[1]) - 1];
    if (!citation) continue;
    const key = String(citation.document_id ?? citation.source ?? citation.title ?? match[1]);
    if (seen.has(key)) continue;
    seen.add(key);
    cited.push(citation);
  }
  return cited;
}

function extractText(frame: StreamFrame): string {
  // Only extract displayable text from delta/token/content frames.
  // Ignore meta, done, and error frames – these are handled separately.
  if (!frame.type || frame.type === "delta" || frame.type === "token") {
    return frame.delta ?? frame.token ?? frame.content ?? "";
  }
  return "";
}

async function* parseStream(body: ReadableStream<Uint8Array>): AsyncGenerator<StreamFrame> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    // SSE events are separated by double newlines.
    // Process all complete events in the buffer.
    let separatorIdx: number;
    while ((separatorIdx = buffer.indexOf("\n\n")) >= 0) {
      const event = buffer.slice(0, separatorIdx).trim();
      buffer = buffer.slice(separatorIdx + 2);

      if (!event) continue;

      // Handle multi-line SSE events (grab the data: line)
      const dataLine = event
        .split("\n")
        .find((l) => l.startsWith("data:"));
      const raw = dataLine ? dataLine.slice(5).trim() : event.trim();

      if (!raw || raw === "[DONE]") return;

      try {
        yield JSON.parse(raw) as StreamFrame;
      } catch {
        // Plain text fallback
        yield { delta: raw } satisfies StreamFrame;
      }
    }
  }

  // Flush any remaining data
  const tail = buffer.trim();
  if (tail) {
    const dataLine = tail.split("\n").find((l) => l.startsWith("data:"));
    const raw = dataLine ? dataLine.slice(5).trim() : tail;
    if (raw && raw !== "[DONE]") {
      try {
        yield JSON.parse(raw) as StreamFrame;
      } catch {
        yield { delta: raw } satisfies StreamFrame;
      }
    }
  }
}

let messageSeq = 0;
function nextId(): string {
  messageSeq += 1;
  return `local-${Date.now()}-${messageSeq}`;
}

export default function ChatPage() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [citations, setCitations] = useState<Citation[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    fetchChatHistory()
      .then((history) => setConversations(history.conversations ?? []))
      .catch(() => setConversations([]));
  }, []);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight });
  }, [messages]);

  const loadConversation = useCallback(async (conversationId: string) => {
    setError(null);
    try {
      const detail = await fetchConversation(conversationId);
      setActiveConversationId(conversationId);
      setMessages(detail.messages ?? []);
      const lastAssistant = [...(detail.messages ?? [])]
        .reverse()
        .find((m) => m.role === "assistant" && m.citations?.length);
      setCitations(lastAssistant?.citations ?? []);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load conversation.",
      );
    }
  }, []);

  function startNewChat() {
    abortRef.current?.abort();
    setActiveConversationId(null);
    setMessages([]);
    setCitations([]);
    setError(null);
  }

  async function handleDeleteConversation(conversationId: string) {
    try {
      await deleteConversation(conversationId);
      setConversations((prev) => prev.filter((c) => c.id !== conversationId));
      if (activeConversationId === conversationId) startNewChat();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to delete conversation.",
      );
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const question = input.trim();
    if (!question || streaming) return;

    setInput("");
    setError(null);
    setCitations([]);

    const userMessage: ChatMessage = {
      id: nextId(),
      role: "user",
      content: question,
    };
    const assistantMessage: ChatMessage = {
      id: nextId(),
      role: "assistant",
      content: "",
    };
    setMessages((prev) => [...prev, userMessage, assistantMessage]);
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const response = await openChatStream({
        message: question,
        ...(activeConversationId
          ? { conversation_id: activeConversationId }
          : {}),
      });

      const conversationHeader = response.headers.get("x-conversation-id");
      if (conversationHeader && !activeConversationId) {
        setActiveConversationId(conversationHeader);
      }

      for await (const frame of parseStream(response.body!)) {
        // meta frame: extract conversation ID and citations, but no text
        if (frame.type === "meta") {
          if (frame.conversation_id && !activeConversationId) {
            setActiveConversationId(frame.conversation_id);
          }
          if (Array.isArray(frame.citations) && frame.citations.length > 0) {
            const frameCitations = frame.citations as Citation[];
            setCitations(frameCitations);
            // Keep the message's own citations so its inline [Source N] chips
            // resolve to the right document instead of the panel's latest run.
            setMessages((prev) =>
              prev.map((message) =>
                message.id === assistantMessage.id
                  ? { ...message, citations: frameCitations }
                  : message,
              ),
            );
          }
          continue;
        }

        // done frame: backend sends {type: 'done'} — break out
        if (frame.type === "done") break;

        // error frame: show as error state, don't append to message
        if (frame.type === "error") {
          setError(frame.message ?? "An error occurred.");
          break;
        }

        // delta/token frame: append text to the assistant message
        // also handle legacy frames that carry conversation_id or citations
        if (frame.conversation_id && !activeConversationId) {
          setActiveConversationId(frame.conversation_id);
        }
        if (Array.isArray(frame.citations) && frame.citations.length > 0) {
          setCitations(frame.citations);
        }
        const text = extractText(frame);
        if (text) {
          setMessages((prev) =>
            prev.map((message) =>
              message.id === assistantMessage.id
                ? { ...message, content: message.content + text }
                : message,
            ),
          );
        }
      }

      // Refresh sidebar so the new/updated conversation appears.
      fetchChatHistory()
        .then((history) => setConversations(history.conversations ?? []))
        .catch(() => undefined);
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "The assistant failed to respond.";
      setError(message);
      setMessages((prev) =>
        prev.map((item) =>
          item.id === assistantMessage.id
            ? { ...item, content: item.content || message }
            : item,
        ),
      );
    } finally {
      setStreaming(false);
      abortRef.current = null;
    }
  }

  return (
    <div className="grid h-[calc(100vh-8rem)] grid-cols-1 gap-6 lg:grid-cols-[240px_minmax(0,1fr)_300px]">
      {/* Conversation list */}
      <Card level={1} padded={false} className="hidden overflow-hidden lg:block">
        <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
          <span className="eyebrow">History</span>
          <Button variant="secondary-sm" onClick={startNewChat}>
            New
          </Button>
        </div>
        <div className="h-full overflow-y-auto">
          {conversations.length === 0 ? (
            <p className="px-4 py-6 text-sm leading-5 tracking-body-sm text-mute">
              No conversations yet.
            </p>
          ) : (
            conversations.map((conversation) => (
              <div
                key={conversation.id}
                className={[
                  "group flex items-start justify-between gap-2 border-b border-hairline px-4 py-3",
                  conversation.id === activeConversationId
                    ? "bg-canvas-soft"
                    : "hover:bg-canvas-soft",
                ].join(" ")}
              >
                <button
                  onClick={() => loadConversation(conversation.id)}
                  className="min-w-0 flex-1 text-left"
                >
                  <p className="truncate text-sm leading-5 tracking-body-sm text-ink">
                    {conversation.title || "Untitled conversation"}
                  </p>
                  <p className="caption-mono mt-0.5">
                    {formatRelativeTime(conversation.updated_at ?? conversation.created_at)}
                  </p>
                </button>
                <button
                  aria-label="Delete conversation"
                  onClick={() => handleDeleteConversation(conversation.id)}
                  className="invisible text-mute hover:text-error group-hover:visible"
                >
                  ×
                </button>
              </div>
            ))
          )}
        </div>
      </Card>

      {/* Message thread */}
      <Card level={1} padded={false} className="flex min-w-0 flex-col overflow-hidden">
        <div className="border-b border-hairline px-6 py-3">
          <h1 className="display-sm">Ask the knowledge base.</h1>
        </div>

        <div ref={threadRef} className="flex-1 overflow-y-auto px-6 py-4">
          {messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 text-center">
              <p className="display-md">How can I help.</p>
              <p className="max-w-md text-sm leading-5 tracking-body-sm text-body">
                Ask a question about your uploaded documents. Answers stream in
                real time and cite their sources.
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-4">
              {messages.map((message) => {
                const cited = citedSources(message.content, message.citations);
                return (
                  <div
                    key={message.id}
                    className={
                      message.role === "user" ? "flex justify-end" : "flex justify-start"
                    }
                  >
                    <div
                      className={[
                        // Answers carry tables and code; a narrower bubble clips
                        // them, so only user prompts stay at the tighter width.
                        message.role === "user"
                          ? "max-w-[80%] whitespace-pre-wrap bg-primary text-sm leading-5 tracking-body-sm text-on-primary"
                          : "max-w-[94%] bg-canvas-soft text-ink shadow-level-1",
                        "rounded-md px-4 py-3",
                      ].join(" ")}
                    >
                      {message.role === "user" ? (
                        message.content
                      ) : message.content ? (
                        <Markdown content={message.content} citations={message.citations} />
                      ) : streaming ? (
                        <p>…</p>
                      ) : null}
                      {cited.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {cited.map((citation, index) => (
                            <Badge key={`${message.id}-${index}`} tone="info">
                              {citation.title ?? citation.source ?? `Source ${index + 1}`}
                            </Badge>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {error && (
            <p className="mt-4 rounded-sm bg-error-soft px-3 py-2 text-sm leading-5 text-error-deep">
              {error}
            </p>
          )}
        </div>

        <form
          onSubmit={handleSubmit}
          className="flex items-center gap-3 border-t border-hairline px-6 py-4"
        >
          <input
            value={input}
            onChange={(event) => setInput(event.target.value)}
            placeholder="Ask a question…"
            disabled={streaming}
            className="h-10 flex-1 rounded-sm border border-hairline bg-canvas px-3 text-sm leading-5 text-ink placeholder:text-mute focus:outline-none focus:ring-2 focus:ring-link/30"
          />
          <Button type="submit" variant="primary-sm" disabled={!input.trim()} loading={streaming}>
            Send
          </Button>
        </form>
      </Card>

      {/* Citations panel */}
      <Card level={1} padded={false} className="hidden overflow-hidden lg:block">
        <div className="border-b border-hairline px-4 py-3">
          <span className="eyebrow">Citations</span>
        </div>
        <div className="h-full overflow-y-auto px-4 py-3">
          {citations.length === 0 ? (
            <p className="py-4 text-sm leading-5 tracking-body-sm text-mute">
              Document references returned by the backend appear here.
            </p>
          ) : (
            <ul className="flex flex-col gap-3">
              {citations.map((citation, index) => (
                <li
                  key={`${citation.chunk_id ?? citation.document_id ?? index}`}
                  className="rounded-md bg-canvas-soft p-3 shadow-level-1"
                >
                  <p className="text-sm leading-5 font-medium tracking-body-sm text-ink">
                    {citation.title ?? citation.source ?? `Source ${index + 1}`}
                  </p>
                  <p className="caption-mono mt-1">
                    {[
                      citation.section,
                      citation.page != null ? `p. ${citation.page}` : null,
                      citation.score != null
                        ? `score ${Number(citation.score).toFixed(2)}`
                        : null,
                    ]
                      .filter(Boolean)
                      .join(" · ") || "reference"}
                  </p>
                  {citation.excerpt && (
                    <p className="mt-2 line-clamp-3 text-xs leading-4 text-body">
                      {citation.excerpt}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </Card>
    </div>
  );
}
