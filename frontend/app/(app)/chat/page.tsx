"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/Button";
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
 * Layout: one framed workspace — conversation list (left, collapsible),
 * message thread (always shown), sources panel (right, collapsible and closed
 * by default; splits what the answer cited from the rest of the retrieval
 * set). Panes are flat and divided by hairlines rather than stacked as
 * separate cards. The thread streams token-by-token from POST /chat/stream;
 * when the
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

function citationKey(citation: Citation): string {
  return String(
    citation.document_id ?? citation.source ?? citation.title ?? citation.chunk_id ?? "unknown",
  );
}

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
    const key = citationKey(citation);
    if (seen.has(key)) continue;
    seen.add(key);
    cited.push(citation);
  }
  return cited;
}

/** One entry per document, keeping its best-scoring chunk. */
function uniqueDocuments(citations: Citation[]): Citation[] {
  const byDocument = new Map<string, Citation>();
  for (const citation of citations) {
    const key = citationKey(citation);
    const current = byDocument.get(key);
    if (!current || Number(citation.score ?? 0) > Number(current.score ?? 0)) {
      byDocument.set(key, citation);
    }
  }
  return [...byDocument.values()];
}

/**
 * Icon-only panel toggle, in the manner of the ChatGPT/Claude rail handles.
 * The chevron points where the panel will go: a closed left panel points right
 * to slide in, an open one points left to slide away, and the right panel
 * mirrors that.
 */
function PanelToggle({
  side,
  open,
  label,
  onClick,
}: {
  side: "left" | "right";
  open: boolean;
  label: string;
  onClick: () => void;
}) {
  const pointsRight = side === "right" ? open : !open;
  return (
    <button
      type="button"
      onClick={onClick}
      aria-expanded={open}
      aria-label={`${open ? "Hide" : "Show"} ${label}`}
      title={`${open ? "Hide" : "Show"} ${label}`}
      className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-mute transition-colors hover:bg-canvas-soft-2 hover:text-ink"
    >
      <svg
        width="14"
        height="14"
        viewBox="0 0 16 16"
        fill="none"
        aria-hidden
        className={pointsRight ? "" : "rotate-180"}
      >
        <path
          d="M6.5 3.5 11 8l-4.5 4.5"
          stroke="currentColor"
          strokeWidth="1.4"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </button>
  );
}

function SourceList({
  label,
  citations,
  hint,
  muted = false,
}: {
  label: string;
  citations: Citation[];
  hint: string;
  muted?: boolean;
}) {
  return (
    <section className={muted ? "opacity-90" : ""}>
      <p className="eyebrow pb-2">{label}</p>
      {citations.length === 0 ? (
        <p className="text-xs leading-4 text-mute">{hint}</p>
      ) : (
        <ul className="flex flex-col">
          {citations.map((citation, index) => (
            <li
              key={`${citationKey(citation)}-${index}`}
              className="border-t border-hairline py-3 first:border-t-0 first:pt-0"
            >
              <p className="text-sm leading-5 font-medium tracking-body-sm text-ink">
                {citation.title ?? citation.source ?? `Source ${index + 1}`}
              </p>
              <p className="caption-mono mt-0.5">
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
                <p className="mt-1.5 line-clamp-3 text-xs leading-4 text-body">
                  {citation.excerpt}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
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

  try {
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
  } finally {
    // Release the HTTP stream when the consumer stops early (done/error frame,
    // Stop, New chat, conversation switch, or unmount) or the read aborts.
    try {
      await reader.cancel();
    } catch {
      // Already closed or aborted.
    }
    try {
      reader.releaseLock();
    } catch {
      // Lock already released.
    }
  }
}

let messageSeq = 0;
function nextId(): string {
  messageSeq += 1;
  return `local-${Date.now()}-${messageSeq}`;
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (typeof error === "object" &&
      error !== null &&
      (error as { name?: string }).name === "AbortError")
  );
}

export default function ChatPage() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [citations, setCitations] = useState<Citation[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [showHistory, setShowHistory] = useState(true);
  const [showCitations, setShowCitations] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stoppedNotice, setStoppedNotice] = useState(false);
  const threadRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const refreshHistory = useCallback(() => {
    fetchChatHistory()
      .then((history) => setConversations(history.conversations ?? []))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    refreshHistory();
  }, [refreshHistory]);

  useEffect(() => {
    threadRef.current?.scrollTo({ top: threadRef.current.scrollHeight });
  }, [messages]);

  // Abort an in-flight generation if the user navigates away from the chat.
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
    };
  }, []);

  const loadConversation = useCallback(async (conversationId: string) => {
    // Switching threads must not let a previous stream write into the new one.
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    setStoppedNotice(false);
    setError(null);
    try {
      const detail = await fetchConversation(conversationId);
      setActiveConversationId(conversationId);
      setMessages(detail.messages ?? []);
      const lastAssistant = [...(detail.messages ?? [])]
        .reverse()
        .find((m) => m.role === "assistant");
      setCitations(lastAssistant?.citations ?? []);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Failed to load conversation.",
      );
    }
  }, []);

  function startNewChat() {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    setStoppedNotice(false);
    setActiveConversationId(null);
    setMessages([]);
    setCitations([]);
    setError(null);
  }

  function stopGeneration() {
    const controller = abortRef.current;
    if (!controller) return;
    controller.abort();
    setStreaming(false);
    setStoppedNotice(true);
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

    // Abort any previous stream that is still winding down (e.g. right after
    // Stop) before starting a new one.
    abortRef.current?.abort();

    setInput("");
    setError(null);
    setCitations([]);
    setStoppedNotice(false);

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
    setMessages((prev) => [
      // Drop an empty assistant placeholder left by an interrupted generation.
      ...prev.filter((message) => !(message.role === "assistant" && !message.content)),
      userMessage,
      assistantMessage,
    ]);
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;
    // Only the active, non-aborted stream may mutate the thread. This keeps a
    // stopped or superseded stream from writing into a new chat.
    const isActive = () => abortRef.current === controller && !controller.signal.aborted;

    try {
      const response = await openChatStream(
        {
          message: question,
          ...(activeConversationId
            ? { conversation_id: activeConversationId }
            : {}),
        },
        { signal: controller.signal },
      );

      if (!isActive()) return;

      const conversationHeader = response.headers.get("x-conversation-id");
      if (conversationHeader && !activeConversationId) {
        setActiveConversationId(conversationHeader);
      }

      for await (const frame of parseStream(response.body!)) {
        if (!isActive()) break;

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
          setMessages((prev) => {
            const assistant = prev.find((message) => message.id === assistantMessage.id);
            if (!assistant || assistant.content) return prev;
            return prev.filter((message) => message.id !== assistantMessage.id);
          });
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
    } catch (err) {
      // Aborts come from Stop, New chat, switching conversations, or unmount:
      // they are not errors, and must never write into an abandoned thread.
      if (controller.signal.aborted || isAbortError(err)) {
        if (abortRef.current === controller) {
          // Drop an empty assistant placeholder left by an immediate Stop.
          setMessages((prev) => {
            const assistant = prev.find((item) => item.id === assistantMessage.id);
            if (!assistant || assistant.content) return prev;
            return prev.filter((item) => item.id !== assistantMessage.id);
          });
        }
        return;
      }
      if (abortRef.current !== controller) return;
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
      if (abortRef.current === controller) {
        abortRef.current = null;
        setStreaming(false);
        if (controller.signal.aborted) {
          // Covers aborts that end the loop without throwing (e.g. Stop
          // between frames): never leave an empty assistant bubble behind.
          setMessages((prev) => {
            const assistant = prev.find((item) => item.id === assistantMessage.id);
            if (!assistant || assistant.content) return prev;
            return prev.filter((item) => item.id !== assistantMessage.id);
          });
        }
        // Pick up the newly created/updated conversation in the sidebar, even
        // when the user stopped generation part-way through.
        refreshHistory();
      }
    }
  }

  // The panel splits what the answer leaned on from the rest of the retrieval
  // set, and folds repeated chunks of one document into a single entry.
  const lastAnswer = [...messages]
    .reverse()
    .find((message) => message.role === "assistant" && message.content);
  const citedInAnswer = citedSources(lastAnswer?.content ?? "", citations);
  const citedKeys = new Set(citedInAnswer.map(citationKey));
  const retrievedOnly = uniqueDocuments(
    citations.filter((citation) => !citedKeys.has(citationKey(citation))),
  );
  const activeConversation = conversations.find((c) => c.id === activeConversationId);
  const title = activeConversation?.title || "New conversation";

  return (
    <div className="flex h-[calc(100vh-7rem)] overflow-hidden rounded-lg bg-canvas shadow-level-2 sm:h-[calc(100vh-8rem)]">
      {/* Conversation list */}
      {showHistory && (
        <aside className="hidden w-[248px] shrink-0 flex-col border-r border-hairline bg-canvas-soft lg:flex">
          <div className="flex h-14 items-center justify-between border-b border-hairline pl-4 pr-2">
            <span className="eyebrow">History</span>
            <PanelToggle
              side="left"
              open
              label="history"
              onClick={() => setShowHistory(false)}
            />
          </div>
          <div className="p-3">
            <Button variant="secondary-sm" fullWidth onClick={startNewChat}>
              New chat
            </Button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
            {conversations.length === 0 ? (
              <p className="px-2 py-3 text-xs leading-4 text-mute">
                No conversations yet.
              </p>
            ) : (
              conversations.map((conversation) => {
                const current = conversation.id === activeConversationId;
                return (
                  <div
                    key={conversation.id}
                    className={[
                      "group relative rounded-sm transition-colors",
                      current ? "bg-canvas shadow-level-1" : "hover:bg-canvas-soft-2",
                    ].join(" ")}
                  >
                    <button
                      onClick={() => loadConversation(conversation.id)}
                      className="flex w-full flex-col items-start gap-0.5 px-3 py-2 pr-8 text-left"
                    >
                      <span className="w-full truncate text-sm leading-5 tracking-body-sm text-ink">
                        {conversation.title || "Untitled conversation"}
                      </span>
                      <span className="caption-mono">
                        {formatRelativeTime(conversation.updated_at ?? conversation.created_at)}
                      </span>
                    </button>
                    <button
                      aria-label="Delete conversation"
                      onClick={() => handleDeleteConversation(conversation.id)}
                      className="absolute right-1.5 top-1.5 hidden h-6 w-6 items-center justify-center rounded-full text-mute hover:bg-canvas-soft-2 hover:text-error group-hover:flex"
                    >
                      ×
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </aside>
      )}

      {/* Message thread */}
      <section className="flex min-w-0 flex-1 flex-col bg-canvas">
        <header className="flex h-14 shrink-0 items-center gap-2 border-b border-hairline px-4 sm:px-6">
          {!showHistory && (
            <span className="hidden lg:block">
              <PanelToggle
                side="left"
                open={false}
                label="history"
                onClick={() => setShowHistory(true)}
              />
            </span>
          )}
          <h1 className="min-w-0 truncate text-sm leading-5 font-medium tracking-body-sm text-ink">
            {title}
          </h1>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <Button variant="secondary-sm" onClick={startNewChat} className="lg:hidden">
              New chat
            </Button>
            {!showCitations && (
              <PanelToggle
                side="right"
                open={false}
                label="sources"
                onClick={() => setShowCitations(true)}
              />
            )}
          </div>
        </header>

        <div ref={threadRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-6">
          <div className="mx-auto flex h-full w-full max-w-[760px] flex-col gap-6">
            {messages.length === 0 ? (
              <div className="flex flex-1 flex-col items-center justify-center gap-3 text-center">
                <svg width="24" height="24" viewBox="0 0 18 18" fill="none" aria-hidden>
                  <path d="M9 1.5 17 16.5H1L9 1.5Z" fill="#171717" />
                </svg>
                <p className="display-md">How can I help.</p>
                <p className="max-w-sm text-sm leading-5 tracking-body-sm text-body">
                  Ask a question about your uploaded documents. Answers stream in
                  real time and cite their sources.
                </p>
              </div>
            ) : (
              messages.map((message) => {
                const cited = citedSources(message.content, message.citations);
                if (message.role === "user") {
                  return (
                    <div key={message.id} className="flex justify-end">
                      <div className="max-w-[85%] whitespace-pre-wrap rounded-lg bg-canvas-soft-2 px-4 py-2.5 text-sm leading-5 tracking-body-sm text-ink">
                        {message.content}
                      </div>
                    </div>
                  );
                }
                return (
                  <div key={message.id} className="min-w-0">
                    {message.content ? (
                      <Markdown content={message.content} citations={message.citations} />
                    ) : streaming ? (
                      <span className="flex items-center gap-1 py-1" aria-label="Thinking">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-hairline-strong" />
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-hairline-strong [animation-delay:150ms]" />
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-hairline-strong [animation-delay:300ms]" />
                      </span>
                    ) : null}
                    {cited.length > 0 && (
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-hairline pt-3">
                        <span className="eyebrow mr-1">Sources</span>
                        {cited.map((citation, index) => (
                          <span
                            key={`${message.id}-${index}`}
                            className="rounded-full border border-hairline bg-canvas-soft px-2 py-0.5 text-xs leading-4 text-body"
                          >
                            {citation.title ?? citation.source ?? `Source ${index + 1}`}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )}
            {error && (
              <p className="rounded-sm bg-error-soft px-3 py-2 text-sm leading-5 text-error-deep">
                {error}
              </p>
            )}
            {stoppedNotice && !error && (
              <p role="status" className="text-xs leading-4 text-mute">
                Generation stopped.
              </p>
            )}
          </div>
        </div>

        <div className="shrink-0 border-t border-hairline px-4 py-3 sm:px-6">
          <form
            onSubmit={handleSubmit}
            className="mx-auto flex w-full max-w-[760px] items-center gap-2 rounded-lg border border-hairline bg-canvas p-1.5 shadow-level-1 transition-colors focus-within:border-hairline-strong"
          >
            <input
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="Ask a question…"
              disabled={streaming}
              aria-label="Ask a question"
              className="h-8 min-w-0 flex-1 bg-transparent px-2 text-sm leading-5 tracking-body-sm text-ink placeholder:text-mute focus:outline-none"
            />
            {streaming ? (
              <button
                type="button"
                onClick={stopGeneration}
                aria-label="Stop generating"
                title="Stop generating"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary text-on-primary transition-colors hover:bg-ink/90"
              >
                <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden>
                  <rect x="4" y="4" width="8" height="8" rx="1.2" fill="currentColor" />
                </svg>
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                aria-label="Send"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary text-on-primary transition-colors hover:bg-ink/90 disabled:cursor-not-allowed disabled:bg-hairline-strong"
              >
                <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden>
                  <path
                    d="M8 12.5v-9M4 7.5 8 3.5l4 4"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              </button>
            )}
          </form>
        </div>
      </section>

      {/* Sources panel: cited first, then the rest of the retrieval set */}
      {showCitations && (
        <aside
          aria-label="Sources"
          className="fixed inset-y-0 right-0 z-40 flex w-[88vw] max-w-[340px] shrink-0 flex-col border-l border-hairline bg-canvas-soft shadow-level-4 lg:static lg:inset-auto lg:z-auto lg:w-[320px] lg:max-w-none lg:shadow-none"
        >
          <div className="flex h-14 items-center justify-between border-b border-hairline pl-4 pr-2">
            <span className="eyebrow">Sources</span>
            <PanelToggle
              side="right"
              open
              label="sources"
              onClick={() => setShowCitations(false)}
            />
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            {citations.length === 0 ? (
              <p className="text-xs leading-4 text-mute">
                Sources for the last answer appear here.
              </p>
            ) : (
              <div className="flex flex-col gap-6">
                <SourceList
                  label={`Cited · ${citedInAnswer.length}`}
                  citations={citedInAnswer}
                  hint="The answer has not cited a source yet."
                />
                <SourceList
                  label={`Retrieved · ${retrievedOnly.length}`}
                  citations={retrievedOnly}
                  hint="Nothing else was retrieved."
                  muted
                />
              </div>
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
