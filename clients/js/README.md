# agent-memory-mini JS/TS client (sketch)

A typed, zero-dependency client for `agent-memory serve`, covering
remember, recall, search, list and count. It uses the global `fetch`
(Node 18+ or a browser) and ships hand-written types in
`src/index.d.ts`, so TypeScript users get full typing with no build
step. **npm publishing is out of scope** - this is an in-repo sketch to
copy or import by path.

## Use

Start the server first; it prints a bearer token when none is set:

```bash
agent-memory serve            # http://127.0.0.1:8765
```

```js
import { createClient } from "./clients/js/src/index.js";

const memory = createClient({
  baseUrl: "http://127.0.0.1:8765", // default; configurable
  token: process.env.AGENT_MEMORY_TOKEN,
});

await memory.remember("Deploys go through the staging gate first", {
  tags: ["ops"],
  session: "web",
});
const hits = await memory.recall("deploy gate", { limit: 5 });
const found = await memory.search("login bug");
const newest = await memory.list({ limit: 20 });
const { count } = await memory.count();
```

## Errors

- `UnauthorizedError` - the server answered 401; check the token.
- `ConnectionError` - nothing answered at `baseUrl`; start
  `agent-memory serve` or fix the URL. The original error is on
  `error.cause`.
- `AgentMemoryError` - any other non-2xx answer, with `error.status`
  and the server message.
- `TypeError` - invalid arguments (empty text/query, non-positive
  limit, malformed `baseUrl`), raised before any request is sent.

## Tests

```bash
cd clients/js && npm test   # node --test against a mock serve
```

Created by Umesh Tharuka Malaviarachchi at Histic and Xylos Labs.
