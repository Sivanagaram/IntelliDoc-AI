import { authorizedFetch, getFreshAccessToken, toApiError, tokenUrl, type QueryParams } from './client';

export interface SSEMessage {
  event: string;
  data: string;
  id?: string;
}

/**
 * Incremental parser for the text/event-stream format. Feed it decoded text chunks of any
 * size; complete events (terminated by a blank line) are returned in order.
 */
export class SSEParser {
  private buffer = '';
  private event = '';
  private data: string[] = [];
  private id: string | undefined;

  feed(chunk: string): SSEMessage[] {
    this.buffer += chunk;
    const out: SSEMessage[] = [];
    // Normalise CRLF / CR line endings.
    this.buffer = this.buffer.replace(/\r\n?/g, '\n');
    let nl: number;
    while ((nl = this.buffer.indexOf('\n')) >= 0) {
      const line = this.buffer.slice(0, nl);
      this.buffer = this.buffer.slice(nl + 1);
      const msg = this.line(line);
      if (msg) out.push(msg);
    }
    return out;
  }

  /** Flush a trailing event that was not followed by a blank line. */
  end(): SSEMessage[] {
    const out: SSEMessage[] = [];
    if (this.buffer) {
      const msg = this.line(this.buffer);
      this.buffer = '';
      if (msg) out.push(msg);
    }
    const last = this.dispatch();
    if (last) out.push(last);
    return out;
  }

  private line(line: string): SSEMessage | null {
    if (line === '') return this.dispatch();
    if (line.startsWith(':')) return null; // comment / keep-alive
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'event') this.event = value;
    else if (field === 'data') this.data.push(value);
    else if (field === 'id') this.id = value;
    return null;
  }

  private dispatch(): SSEMessage | null {
    if (this.data.length === 0 && !this.event) return null;
    const msg: SSEMessage = { event: this.event || 'message', data: this.data.join('\n') };
    if (this.id !== undefined) msg.id = this.id;
    this.event = '';
    this.data = [];
    return msg;
  }
}

export function parseData<T>(raw: string): T | string {
  try {
    return JSON.parse(raw) as T;
  } catch {
    return raw;
  }
}

/** Map of event name → handler receiving the JSON-decoded data. */
export type SSEHandlers<E> = { [K in keyof E]?: (data: E[K]) => void };

export interface StreamOptions<E> {
  body?: unknown;
  query?: QueryParams;
  signal?: AbortSignal;
  handlers: SSEHandlers<E>;
}

/**
 * POST and consume a text/event-stream response (fetch + ReadableStream), e.g. chat answers.
 * Resolves when the stream ends; rejects with ApiError for non-2xx and AbortError on abort.
 */
export async function postStream<E>(path: string, opts: StreamOptions<E>): Promise<void> {
  const res = await authorizedFetch(path, {
    method: 'POST',
    body: opts.body,
    query: opts.query,
    signal: opts.signal,
    headers: { Accept: 'text/event-stream' },
  });
  if (!res.ok) throw await toApiError(res);
  if (!res.body) throw new Error('Streaming is not supported by this browser');

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  const parser = new SSEParser();
  const emit = (msgs: SSEMessage[]) => {
    for (const m of msgs) {
      const h = opts.handlers[m.event as keyof E];
      if (h) (h as (d: unknown) => void)(parseData(m.data));
    }
  };
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (opts.signal?.aborted) throw new DOMException('The stream was aborted', 'AbortError');
      if (done) break;
      emit(parser.feed(decoder.decode(value, { stream: true })));
    }
    if (opts.signal?.aborted) throw new DOMException('The stream was aborted', 'AbortError');
    emit(parser.feed(decoder.decode()));
    emit(parser.end());
  } finally {
    reader.cancel().catch(() => {});
  }
}

export interface EventSourceOptions<E> {
  handlers: SSEHandlers<E>;
  query?: QueryParams;
  /** Event names after which the stream is closed for good (e.g. "done"). */
  terminalEvents?: (keyof E & string)[];
  /** Called on connection errors; `willRetry` is false once retries are exhausted. */
  onError?: (willRetry: boolean) => void;
  maxRetries?: number;
  /** Factory for tests. */
  createEventSource?: (url: string) => EventSource;
}

/**
 * GET EventSource with `?access_token=` (EventSource cannot send headers). Reconnects with
 * exponential backoff and a freshly refreshed token. Returns a close function.
 */
export function openEventStream<E>(path: string, opts: EventSourceOptions<E>): () => void {
  const { handlers, query, terminalEvents = [], onError, maxRetries = 5 } = opts;
  const make = opts.createEventSource ?? ((url: string) => new EventSource(url));
  let es: EventSource | null = null;
  let closed = false;
  let attempts = 0;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const close = () => {
    closed = true;
    if (timer) clearTimeout(timer);
    es?.close();
    es = null;
  };

  const connect = async () => {
    const token = await getFreshAccessToken();
    if (closed) return;
    es = make(tokenUrl(path, query, token));
    es.onopen = () => {
      attempts = 0;
    };
    for (const name of Object.keys(handlers) as (keyof E & string)[]) {
      es.addEventListener(name, (ev) => {
        attempts = 0;
        const h = handlers[name];
        if (h) (h as (d: unknown) => void)(parseData((ev as MessageEvent<string>).data));
        if (terminalEvents.includes(name)) close();
      });
    }
    es.onerror = () => {
      if (closed) return;
      es?.close();
      es = null;
      attempts += 1;
      const willRetry = attempts <= maxRetries;
      onError?.(willRetry);
      if (willRetry) {
        timer = setTimeout(() => void connect(), Math.min(1000 * 2 ** (attempts - 1), 15_000));
      } else {
        closed = true;
      }
    };
  };

  void connect();
  return close;
}
