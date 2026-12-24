// Typed JS/TS client sketch for `agent-memory serve` (issue #278).
// Zero dependencies: uses the global fetch (Node 18+, browsers).
// Types live in index.d.ts next to this file.

export class AgentMemoryError extends Error {
  constructor(message, { status = null, cause = undefined } = {}) {
    super(message, cause ? { cause } : undefined);
    this.name = "AgentMemoryError";
    this.status = status;
  }
}

export class UnauthorizedError extends AgentMemoryError {
  constructor(message = "unauthorized: check the bearer token") {
    super(message, { status: 401 });
    this.name = "UnauthorizedError";
  }
}

export class ConnectionError extends AgentMemoryError {
  constructor(baseUrl, cause) {
    super(
      `cannot reach agent-memory serve at ${baseUrl} - is it running? ` +
        "(start it with `agent-memory serve`)",
      { cause }
    );
    this.name = "ConnectionError";
  }
}

function checkLimit(limit, fallback) {
  if (limit === undefined || limit === null) return fallback;
  if (!Number.isInteger(limit) || limit < 1) {
    throw new TypeError("limit must be a positive integer");
  }
  return limit;
}

function checkText(value, name) {
  if (typeof value !== "string" || !value.trim()) {
    throw new TypeError(`${name} must be a non-empty string`);
  }
  return value;
}

export class AgentMemoryClient {
  /**
   * @param {{ baseUrl?: string, token?: string, fetch?: typeof fetch }} [options]
   * baseUrl defaults to the local serve address; token is the bearer
   * token printed by `agent-memory serve` (or AGENT_MEMORY_TOKEN).
   */
  constructor(options = {}) {
    const baseUrl = options.baseUrl || "http://127.0.0.1:8765";
    let parsed;
    try {
      parsed = new URL(baseUrl);
    } catch {
      throw new TypeError(`baseUrl must be a valid URL, got ${JSON.stringify(baseUrl)}`);
    }
    this.baseUrl = parsed.href.replace(/\/$/, "");
    this.token = options.token || null;
    this.fetch = options.fetch || globalThis.fetch;
    if (typeof this.fetch !== "function") {
      throw new TypeError("no fetch available: pass options.fetch (Node 18+ has one built in)");
    }
  }

  async #request(path, init = {}) {
    const headers = { ...(init.headers || {}) };
    if (this.token) headers.Authorization = `Bearer ${this.token}`;
    let response;
    try {
      response = await this.fetch(`${this.baseUrl}${path}`, { ...init, headers });
    } catch (cause) {
      throw new ConnectionError(this.baseUrl, cause);
    }
    let body = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    if (response.status === 401) {
      throw new UnauthorizedError(body && body.error ? `unauthorized: ${body.error}` : undefined);
    }
    if (!response.ok) {
      const detail = body && body.error ? body.error : response.statusText;
      throw new AgentMemoryError(`agent-memory serve returned ${response.status}: ${detail}`, {
        status: response.status,
      });
    }
    return body;
  }

  /** Save a note. Returns the stored record. */
  async remember(text, options = {}) {
    checkText(text, "text");
    const payload = { text };
    if (options.tags !== undefined) payload.tags = options.tags;
    if (options.session !== undefined) payload.session = options.session;
    return this.#request("/remember", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  }

  /** Keyword recall, best match first. options: limit, semantic. */
  async recall(query, options = {}) {
    checkText(query, "query");
    const params = new URLSearchParams({
      q: query,
      limit: String(checkLimit(options.limit, 5)),
    });
    if (options.semantic) params.set("semantic", "true");
    return this.#request(`/recall?${params}`);
  }

  /** Substring search over note text, best match first. */
  async search(query, options = {}) {
    checkText(query, "query");
    const params = new URLSearchParams({
      q: query,
      limit: String(checkLimit(options.limit, 10)),
    });
    return this.#request(`/search?${params}`);
  }

  /** Newest notes first (server default limit 20). */
  async list(options = {}) {
    const params = new URLSearchParams({ limit: String(checkLimit(options.limit, 20)) });
    return this.#request(`/list?${params}`);
  }

  /** Total note count: { count: number }. */
  async count() {
    return this.#request("/count");
  }

  /** Liveness probe; needs no token. */
  async health() {
    return this.#request("/health");
  }
}

export function createClient(options = {}) {
  return new AgentMemoryClient(options);
}
