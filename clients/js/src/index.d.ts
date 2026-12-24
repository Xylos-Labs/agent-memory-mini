/** Typed JS/TS client sketch for `agent-memory serve` (issue #278). */

export interface Note {
  id: string;
  text: string;
  session: string;
  tags: string[];
  timestamp: string;
  recorded_at?: string;
  [key: string]: unknown;
}

export interface ClientOptions {
  /** Default: "http://127.0.0.1:8765". */
  baseUrl?: string;
  /** Bearer token printed by `agent-memory serve` (or AGENT_MEMORY_TOKEN). */
  token?: string;
  /** Injectable fetch, mainly for tests. Default: global fetch. */
  fetch?: typeof fetch;
}

export interface RememberOptions {
  tags?: string[];
  session?: string;
}

export interface RecallOptions {
  limit?: number;
  semantic?: boolean;
}

export interface ListOptions {
  limit?: number;
}

export declare class AgentMemoryError extends Error {
  status: number | null;
  constructor(message: string, options?: { status?: number | null; cause?: unknown });
}

export declare class UnauthorizedError extends AgentMemoryError {}
export declare class ConnectionError extends AgentMemoryError {}

export declare class AgentMemoryClient {
  readonly baseUrl: string;
  constructor(options?: ClientOptions);
  remember(text: string, options?: RememberOptions): Promise<Note>;
  recall(query: string, options?: RecallOptions): Promise<Note[]>;
  search(query: string, options?: ListOptions): Promise<Note[]>;
  list(options?: ListOptions): Promise<Note[]>;
  count(): Promise<{ count: number }>;
  health(): Promise<{ status: string }>;
}

export declare function createClient(options?: ClientOptions): AgentMemoryClient;
