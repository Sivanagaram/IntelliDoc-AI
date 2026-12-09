import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { Bot, MessageSquarePlus, PanelLeft, Send, Square, ThumbsDown, ThumbsUp, Trash2, User } from 'lucide-react';
import { errorMessage } from '@/shared/api/client';
import type { ChatMessage, ChatSessionDetail, Citation } from '@/shared/api/types';
import { useDebounce } from '@/shared/hooks/useDebounce';
import { cn } from '@/shared/lib/cn';
import { docTypeLabel, formatDateTime } from '@/shared/lib/format';
import { Button, Card, Dialog, EmptyState, ErrorState, Input, Sheet, Skeleton, Spinner, Textarea, toast } from '@/shared/ui';
import { useCreateSession, useDeleteSession, useDocumentPicker, useFeedback, useSession, useSessions, streamMessage } from '../api';
import { CitationList, MessageContent } from '../components/MessageContent';

interface Pending {
  user: string;
  assistant: string;
  citations: Citation[];
  streaming: boolean;
  error: string | null;
  stopped: boolean;
}

export function ChatPage() {
  const { sessionId } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const sessions = useSessions();
  const session = useSession(sessionId);
  const create = useCreateSession();
  const del = useDeleteSession();
  const feedback = useFeedback();
  const [input, setInput] = useState('');
  const [pending, setPending] = useState<Pending | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [votes, setVotes] = useState<Record<string, -1 | 1>>({});
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => () => abortRef.current?.abort(), []);
  // Switching sessions cancels an in-flight answer, except when we just created the session
  // for the message being streamed.
  const keepForRef = useRef<string | null>(null);
  useEffect(() => {
    if (sessionId && keepForRef.current === sessionId) {
      keepForRef.current = null;
      return;
    }
    abortRef.current?.abort();
    setPending(null);
  }, [sessionId]);
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'end' });
  }, [session.data?.messages.length, pending?.assistant]);

  const send = async (text: string, targetSession?: string) => {
    const content = text.trim();
    let sid = targetSession ?? sessionId;
    if (!content || pending?.streaming) return;
    if (!sid) {
      try {
        const s = await create.mutateAsync({ title: content.slice(0, 60) });
        sid = s.id;
        keepForRef.current = s.id;
        navigate(`/chat/${s.id}`, { replace: true });
      } catch (e) {
        toast.error(e, 'Could not start chat');
        return;
      }
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setInput('');
    setPending({ user: content, assistant: '', citations: [], streaming: true, error: null, stopped: false });
    const id = sid;
    try {
      await streamMessage(
        id,
        content,
        {
          onCitations: (citations) => setPending((p) => (p ? { ...p, citations } : p)),
          onToken: (delta) => setPending((p) => (p ? { ...p, assistant: p.assistant + delta } : p)),
          onError: (e) => setPending((p) => (p ? { ...p, error: e.message, streaming: false } : p)),
          onDone: (msg) => {
            qc.setQueryData<ChatSessionDetail>(['chat', 'session', id], (old) =>
              old
                ? {
                    ...old,
                    messages: [
                      ...old.messages,
                      { id: `local-${Date.now()}`, role: 'user', content, citations: [], created_at: new Date().toISOString() },
                      msg,
                    ],
                  }
                : old,
            );
            setPending(null);
            void qc.invalidateQueries({ queryKey: ['chat', 'session', id] });
            void qc.invalidateQueries({ queryKey: ['chat', 'sessions'] });
          },
        },
        controller.signal,
      );
      // Stream ended without a done event (e.g. connection dropped).
      setPending((p) => (p && p.streaming ? { ...p, streaming: false, error: p.error ?? 'The answer stream ended unexpectedly.' } : p));
    } catch (e) {
      if (controller.signal.aborted) setPending((p) => (p ? { ...p, streaming: false, stopped: true } : p));
      else setPending((p) => (p ? { ...p, streaming: false, error: errorMessage(e) } : p));
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void send(input);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void send(input);
    }
  };

  const vote = (m: ChatMessage, value: -1 | 1) =>
    feedback.mutate(
      { id: m.id, value },
      { onSuccess: () => setVotes((v) => ({ ...v, [m.id]: value })), onError: (e) => toast.error(e, 'Feedback failed') },
    );

  const sessionList = (
    <div className="flex h-full flex-col gap-2">
      <Button onClick={() => { setNewOpen(true); setDrawer(false); }} className="w-full">
        <MessageSquarePlus className="h-4 w-4" aria-hidden="true" /> New chat
      </Button>
      {sessions.isPending ? (
        <div className="space-y-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : sessions.error ? (
        <ErrorState error={sessions.error} onRetry={() => void sessions.refetch()} />
      ) : sessions.data.items.length === 0 ? (
        <p className="px-1 text-sm text-muted-foreground">No conversations yet.</p>
      ) : (
        <nav aria-label="Chat sessions">
          <ul className="space-y-0.5">
            {sessions.data.items.map((s) => (
              <li key={s.id} className="group flex items-center gap-1">
                <Link
                  to={`/chat/${s.id}`}
                  onClick={() => setDrawer(false)}
                  aria-current={s.id === sessionId ? 'page' : undefined}
                  className={cn('min-w-0 flex-1 rounded-md px-2 py-1.5 text-sm hover:bg-accent', s.id === sessionId && 'bg-accent font-medium')}
                >
                  <span className="block truncate">{s.title || 'Untitled chat'}</span>
                  <span className="block text-[11px] text-muted-foreground">
                    {s.document_ids.length ? `${s.document_ids.length} document(s)` : 'All documents'} · {formatDateTime(s.updated_at)}
                  </span>
                </Link>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-8 w-8 shrink-0 opacity-60 hover:opacity-100"
                  aria-label={`Delete chat ${s.title || 'Untitled'}`}
                  onClick={() =>
                    del.mutate(s.id, {
                      onSuccess: () => {
                        if (s.id === sessionId) navigate('/chat');
                      },
                      onError: (e) => toast.error(e),
                    })
                  }
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        </nav>
      )}
    </div>
  );

  const messages = session.data?.messages.filter((m) => m.role !== 'system') ?? [];

  return (
    <div className="flex h-[calc(100vh-7.5rem)] min-h-[28rem] gap-4">
      <aside className="hidden w-64 shrink-0 overflow-y-auto md:block">{sessionList}</aside>
      <Sheet open={drawer} onOpenChange={setDrawer} side="left" title="Conversations">
        {sessionList}
      </Sheet>

      <Card className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-2 border-b px-3 py-2">
          <Button variant="ghost" size="icon" className="md:hidden" aria-label="Show conversations" onClick={() => setDrawer(true)}>
            <PanelLeft className="h-4 w-4" aria-hidden="true" />
          </Button>
          <h1 className="min-w-0 flex-1 truncate font-semibold">{session.data?.title || (sessionId ? 'Chat' : 'New chat')}</h1>
          <span className="text-xs text-muted-foreground">
            Scope: {session.data ? (session.data.document_ids.length ? `${session.data.document_ids.length} selected document(s)` : 'all documents') : 'all documents'}
          </span>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-3 sm:p-4" aria-live="polite" aria-busy={pending?.streaming}>
          {sessionId && session.isPending && !pending ? (
            <div className="space-y-3">
              <Skeleton className="h-16 w-2/3" />
              <Skeleton className="ml-auto h-10 w-1/2" />
            </div>
          ) : sessionId && session.error && !pending ? (
            <ErrorState error={session.error} onRetry={() => void session.refetch()} />
          ) : messages.length === 0 && !pending ? (
            <EmptyState icon={<Bot className="h-8 w-8" />} title="Ask about your documents" description="Answers cite the passages they are based on. Click a citation to open it in the viewer." />
          ) : (
            <ul className="space-y-4">
              {messages.map((m) => (
                <MessageBubble key={m.id} message={m} vote={votes[m.id] ?? m.feedback ?? null} onVote={m.id.startsWith('local-') ? undefined : (v) => vote(m, v)} />
              ))}
              {pending && (
                <>
                  <MessageBubble message={{ id: 'pending-user', role: 'user', content: pending.user, citations: [], created_at: '' }} />
                  <li className="flex gap-3">
                    <Avatar role="assistant" />
                    <div className="min-w-0 flex-1 rounded-lg bg-muted px-3 py-2">
                      {pending.assistant ? (
                        <MessageContent content={pending.assistant} citations={pending.citations} />
                      ) : pending.streaming ? (
                        <span className="flex items-center gap-2 text-sm text-muted-foreground">
                          <Spinner className="h-4 w-4" label={null} /> {pending.citations.length ? `Reading ${pending.citations.length} source(s)…` : 'Searching documents…'}
                        </span>
                      ) : null}
                      <CitationList citations={pending.citations} />
                      {pending.stopped && <p className="mt-1 text-xs text-muted-foreground">Stopped.</p>}
                      {pending.error && (
                        <div role="alert" className="mt-2 flex flex-wrap items-center gap-2 text-xs text-destructive">
                          {pending.error}
                          <Button size="sm" variant="outline" onClick={() => void send(pending.user)}>
                            Retry
                          </Button>
                        </div>
                      )}
                    </div>
                  </li>
                </>
              )}
            </ul>
          )}
          <div ref={endRef} />
        </div>

        <form onSubmit={onSubmit} className="flex items-end gap-2 border-t p-3">
          <label htmlFor="chat-input" className="sr-only">
            Message
          </label>
          <Textarea id="chat-input" rows={2} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKeyDown} placeholder="Ask a question… (Enter to send, Shift+Enter for a new line)" className="min-h-[44px] flex-1 resize-none" />
          {pending?.streaming ? (
            <Button type="button" variant="outline" onClick={() => abortRef.current?.abort()} aria-label="Stop generating">
              <Square className="h-4 w-4" aria-hidden="true" /> Stop
            </Button>
          ) : (
            <Button type="submit" disabled={!input.trim() || create.isPending} aria-label="Send message">
              <Send className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
        </form>
      </Card>

      <NewChatDialog
        open={newOpen}
        onOpenChange={setNewOpen}
        onCreate={(document_ids) =>
          create.mutate(
            { document_ids: document_ids.length ? document_ids : undefined },
            {
              onSuccess: (s) => {
                setNewOpen(false);
                navigate(`/chat/${s.id}`);
              },
              onError: (e) => toast.error(e, 'Could not create chat'),
            },
          )
        }
        loading={create.isPending}
      />
    </div>
  );
}

function Avatar({ role }: { role: ChatMessage['role'] }) {
  return (
    <span className={cn('flex h-7 w-7 shrink-0 items-center justify-center rounded-full', role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-accent')} aria-hidden="true">
      {role === 'user' ? <User className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
    </span>
  );
}

function MessageBubble({ message: m, vote, onVote }: { message: ChatMessage; vote?: -1 | 1 | null; onVote?: (v: -1 | 1) => void }) {
  const isUser = m.role === 'user';
  return (
    <li className={cn('flex gap-3', isUser && 'flex-row-reverse')}>
      <Avatar role={m.role} />
      <div className={cn('min-w-0 max-w-[85%] rounded-lg px-3 py-2', isUser ? 'bg-primary text-primary-foreground' : 'flex-1 bg-muted')}>
        <span className="sr-only">{isUser ? 'You said:' : 'Assistant:'}</span>
        {isUser ? <p className="whitespace-pre-wrap break-words text-sm">{m.content}</p> : <MessageContent content={m.content} citations={m.citations} />}
        {!isUser && <CitationList citations={m.citations} />}
        {!isUser && onVote && (
          <div className="mt-1 flex gap-1" role="group" aria-label="Rate this answer">
            <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="Helpful" aria-pressed={vote === 1} onClick={() => onVote(1)}>
              <ThumbsUp className={cn('h-3.5 w-3.5', vote === 1 && 'fill-current text-primary')} aria-hidden="true" />
            </Button>
            <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="Not helpful" aria-pressed={vote === -1} onClick={() => onVote(-1)}>
              <ThumbsDown className={cn('h-3.5 w-3.5', vote === -1 && 'fill-current text-destructive')} aria-hidden="true" />
            </Button>
          </div>
        )}
      </div>
    </li>
  );
}

function NewChatDialog({ open, onOpenChange, onCreate, loading }: { open: boolean; onOpenChange: (o: boolean) => void; onCreate: (ids: string[]) => void; loading: boolean }) {
  const [scope, setScope] = useState<'all' | 'selected'>('all');
  const [q, setQ] = useState('');
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const docs = useDocumentPicker(useDebounce(q, 300), open && scope === 'selected');
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="New chat"
      description="Choose which documents the assistant may use."
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button loading={loading} disabled={scope === 'selected' && picked.size === 0} onClick={() => onCreate(scope === 'all' ? [] : [...picked])}>
            Start chat
          </Button>
        </>
      }
    >
      <fieldset className="space-y-2 text-sm">
        <legend className="sr-only">Scope</legend>
        <label className="flex items-center gap-2">
          <input type="radio" name="scope" checked={scope === 'all'} onChange={() => setScope('all')} /> All documents
        </label>
        <label className="flex items-center gap-2">
          <input type="radio" name="scope" checked={scope === 'selected'} onChange={() => setScope('selected')} /> Selected documents
        </label>
      </fieldset>
      {scope === 'selected' && (
        <div className="mt-3 space-y-2">
          <label htmlFor="doc-pick-q" className="sr-only">
            Filter documents
          </label>
          <Input id="doc-pick-q" type="search" placeholder="Filter documents…" value={q} onChange={(e) => setQ(e.target.value)} />
          <div className="max-h-60 overflow-y-auto rounded-md border">
            {docs.isPending ? (
              <div className="p-3">
                <Spinner />
              </div>
            ) : docs.error ? (
              <ErrorState error={docs.error} />
            ) : docs.data.items.length === 0 ? (
              <p className="p-3 text-sm text-muted-foreground">No processed documents found.</p>
            ) : (
              <ul className="divide-y">
                {docs.data.items.map((d) => (
                  <li key={d.id}>
                    <label className="flex items-center gap-2 px-3 py-2 text-sm">
                      <input
                        type="checkbox"
                        checked={picked.has(d.id)}
                        onChange={() =>
                          setPicked((s) => {
                            const n = new Set(s);
                            if (n.has(d.id)) n.delete(d.id);
                            else n.add(d.id);
                            return n;
                          })
                        }
                      />
                      <span className="min-w-0 flex-1 truncate">{d.filename}</span>
                      <span className="text-xs text-muted-foreground">{docTypeLabel(d.doc_type)}</span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <p className="text-xs text-muted-foreground">{picked.size} selected</p>
        </div>
      )}
    </Dialog>
  );
}
