import type { Environment } from 'vitest/environments';
import { builtinEnvironments } from 'vitest/environments';

/**
 * jsdom, but keep Node's fetch-related globals. jsdom's AbortSignal/FormData/Blob are not
 * accepted by Node's fetch (undici), which MSW intercepts; browsers have no such split.
 */
const KEEP = ['AbortController', 'AbortSignal', 'FormData', 'Blob', 'File', 'Request', 'Response', 'Headers', 'fetch', 'ReadableStream', 'TextEncoder', 'TextDecoder'] as const;

const env: Environment = {
  name: 'jsdom-node-fetch',
  transformMode: 'web',
  async setup(global, options) {
    const g = global as Record<string, unknown>;
    const saved = Object.fromEntries(KEEP.map((k) => [k, g[k]]));
    const inner = await builtinEnvironments.jsdom.setup(global, options);
    for (const k of KEEP) if (saved[k]) g[k] = saved[k];
    return inner;
  },
};

export default env;
