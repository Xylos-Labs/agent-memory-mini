import assert from "node:assert/strict";
import http from "node:http";
import test from "node:test";

import {
  AgentMemoryClient,
  AgentMemoryError,
  ConnectionError,
  UnauthorizedError,
  createClient,
} from "../src/index.js";

// A mock `agent-memory serve`: same routes and auth shape, in memory.
async function startMockServer(t) {
  const notes = [];
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    const send = (status, body) => {
      res.writeHead(status, { "Content-Type": "application/json" });
      res.end(JSON.stringify(body));
    };
    if (url.pathname === "/health") return send(200, { status: "ok" });
    if (req.headers.authorization !== "Bearer test-token") {
      return send(401, { error: "unauthorized" });
    }
    if (req.method === "POST" && url.pathname === "/remember") {
      let raw = "";
      req.on("data", (chunk) => (raw += chunk));
      req.on("end", () => {
        const data = JSON.parse(raw || "{}");
        if (!data.text) return send(400, { error: "text is required" });
        const note = {
          id: `note${notes.length + 1}`,
          text: data.text,
          tags: data.tags || [],
          session: data.session || "default",
          timestamp: "2026-12-24T00:00:00+00:00",
        };
        notes.push(note);
        send(201, note);
      });
      return;
    }
    if (url.pathname === "/recall" || url.pathname === "/search") {
      const q = (url.searchParams.get("q") || "").toLowerCase();
      const limit = Number(url.searchParams.get("limit") || 5);
      return send(
        200,
        notes.filter((n) => n.text.toLowerCase().includes(q.split(" ")[0])).slice(0, limit)
      );
    }
    if (url.pathname === "/list") {
      const limit = Number(url.searchParams.get("limit") || 20);
      return send(200, [...notes].reverse().slice(0, limit));
    }
    if (url.pathname === "/count") return send(200, { count: notes.length });
    return send(404, { error: "not found" });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  return `http://127.0.0.1:${server.address().port}`;
}

test("remember, recall, search, list and count against a mock server", async (t) => {
  const baseUrl = await startMockServer(t);
  const client = createClient({ baseUrl, token: "test-token" });
  assert.deepEqual(await client.health(), { status: "ok" });
  const saved = await client.remember("Deploys go through the staging gate", {
    tags: ["ops"],
    session: "web",
  });
  assert.equal(saved.session, "web");
  await client.remember("Login bug fixed in auth");
  const hits = await client.recall("deploys");
  assert.equal(hits.length, 1);
  assert.match(hits[0].text, /staging gate/);
  const found = await client.search("login", { limit: 1 });
  assert.equal(found.length, 1);
  const listed = await client.list({ limit: 1 });
  assert.equal(listed[0].text, "Login bug fixed in auth");
  assert.deepEqual(await client.count(), { count: 2 });
});

test("401 becomes UnauthorizedError", async (t) => {
  const baseUrl = await startMockServer(t);
  const client = new AgentMemoryClient({ baseUrl, token: "wrong" });
  await assert.rejects(client.count(), (error) => {
    assert.ok(error instanceof UnauthorizedError);
    assert.equal(error.status, 401);
    return true;
  });
});

test("connection failure becomes ConnectionError naming serve", async () => {
  const client = createClient({
    baseUrl: "http://127.0.0.1:9",
    token: "x",
    fetch: async () => {
      throw new Error("ECONNREFUSED");
    },
  });
  await assert.rejects(client.recall("deploy"), (error) => {
    assert.ok(error instanceof ConnectionError);
    assert.match(error.message, /agent-memory serve/);
    return true;
  });
});

test("server errors keep their status and message", async () => {
  const client = createClient({
    baseUrl: "http://127.0.0.1:8765",
    token: "x",
    fetch: async () =>
      new Response(JSON.stringify({ error: "text is required" }), { status: 400 }),
  });
  await assert.rejects(client.remember("hello"), (error) => {
    assert.ok(error instanceof AgentMemoryError);
    assert.equal(error.status, 400);
    assert.match(error.message, /text is required/);
    return true;
  });
});

test("invalid arguments fail before any request", async () => {
  let called = false;
  const client = createClient({
    fetch: async () => {
      called = true;
      throw new Error("should not be called");
    },
  });
  await assert.rejects(client.remember("  "), TypeError);
  await assert.rejects(client.recall(""), TypeError);
  await assert.rejects(client.list({ limit: 0 }), TypeError);
  assert.equal(called, false);
  assert.throws(() => createClient({ baseUrl: "not a url" }), TypeError);
});
