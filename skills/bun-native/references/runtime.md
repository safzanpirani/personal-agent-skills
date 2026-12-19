# Runtime APIs, tests and package manager

## fetch

- Request body compression: `fetch(url, {method: "POST", body, compress: "gzip"})` (`br`, `zstd`, `{encoding, level}`).
- Proxies: `fetch(url, {proxy: {url, headers: {"Proxy-Authorization": "…"}}})`; `proxy: false` bypasses proxy env. `NO_PROXY` takes `*.internal.example.com, 10.0.0.0/8, fd00::/8, localhost:3000`; `ALL_PROXY` is the fallback; a refused `CONNECT` rejects with `ERR_PROXY_TUNNEL` (`.status`, `.headers`).
- `Bun.FetchSession` — its own TLS, proxy, keep-alive and pool, never shared:
  ```ts
  using session = new Bun.FetchSession({
    tls: { ca: await Bun.file("corp-ca.pem").text() },
    proxy: { url: "http://proxy.internal:8080" },
    keepAlive: { idleTimeout: 30, maxIdleSockets: 8 },
  });
  new SomeSdk({ fetch: session.fetch });   // bound
  await fetch(url, { session });           // per-request options override the session's
  ```
- HTTP/2 client `{protocol: "http2"}` (TLS only); h3 experimental (`--experimental-http3-fetch`, `protocol: "h3"`).
- `Bun.write(path, Response|Request|ReadableStream)` streams to disk. Unread bodies apply backpressure at 256 KiB and a discarded unread `Response` closes its connection: read or `body.cancel()` what you don't need.
- `fetch(url, {unix: "/tmp/app.sock"})` reuses connections. `localhost`/`*.localhost` resolve to loopback without the system resolver. TLS verifies the URL host, not a `Host` header (`tls: {servername}` to verify another name).
- Several addresses per host: Happy Eyeballs, 250 ms apart, remembers the winner (1.5; `BUN_CONFIG_CONNECT_ATTEMPT_DELAY_MS=0` restores parallel attempts).
- `fetch()` and `WebSocket` publish `undici:*` diagnostics channels (1.5), so tracing libraries see them.
- `Response.textStream()` → `ReadableStream<string>`. 204/205/304/HEAD bodies are `null`. `.json()` throws a real `SyntaxError`.

## Bun.serve

- **Production by default (1.5)** unless `--hot`/`--watch` (no error page, minified HTML imports). `NODE_ENV=development` does not turn development on; the `development` option still decides. `development: false` no longer implies `reusePort`.
- HTTP/2: `Bun.serve({tls: {key, cert}, http2: true, fetch})` on the HTTP/1.1 port (ALPN; h2c only with prior knowledge). `http1: false` → 505 for HTTP/1 clients. No WebSockets, trailers (gRPC) or push over h2. ~9× `node:http2` hello-world throughput. HTTP/3: `http3: true` (experimental).
- Static: `routes: {"/static/*": {dir: "./public"}}` — Content-Type, ETag/304, Range/206, `If-Range`, index.html, symlink-safe. A missing `Bun.file()` response is 404, unreadable 403.
- mTLS needs `requestCert: true` (`ca` alone no longer asks for a cert). `tls.setDefaultCACertificates()` also covers fetch, WebSocket, `Bun.connect`, `Bun.SQL`.
- Idle servers: 71–91% less CPU than 1.4.0; JIT code is freed when idle. `process.on("memoryPressure", lvl => …)`.
- HTML imports: `[serve.static] cssTarget` in bunfig; `development.allowedHosts` for tunnels (ngrok).

## WebSockets

- `ws.pause()`/`resume()`/`isPaused` give real TCP backpressure on the client, in `Bun.serve` handlers and in `ws`; `bufferedAmount` is real.
- `ServerWebSocket.binaryType = "blob"`; `websocket.error(error, ws)`; every handler optional.
- `new WebSocket(url, {proxy: {url, tls: {ca}}})`; failed connects fire `error` (`event.error.code`, e.g. `ECONNREFUSED`) then `close` 1006; `close()` without a code sends 1005; `terminate()` is immediate.
- npm `ws` (built-in port of 8.22.0): an `'error'` with no listener is an **uncaught exception** — add one to every socket; `'close'` gets `(code, reasonBuffer)`; `send()` throws while CONNECTING; default `maxPayload` 100 MiB; servers have no idle timeout or auto-ping.

## Bun.SQL, SQLite, Redis

- `Bun.SQL`: `` const q = sql`SELECT pg_sleep(30)`.execute(); q.cancel() `` (`ERR_POSTGRES_QUERY_CANCELLED`); arrays bind to Postgres arrays (`ANY(${[1,2,3]})`, `sql.array(v, "mood")` — pass a type); `new SQL({transform: SQL.camel})` (`pascal`, `kebab`, `toCamel`, `fromCamel`); `COPY … FROM STDIN`.writable()` / `TO STDOUT`.readable()` with backpressure; `result.columns`, `result.statement`, `affectedRows` (number); `sql.json(value)`; `channelBinding`, `tls.checkServerIdentity`, MySQL `foundRows`, libpq URL params; `tls: Bun.file("ca.pem")` = verify-full; `bun --hot` reuses connections. Connection-refused errors name the address. Reads `PGPASSWORD`/`MYSQL_PASSWORD`, not `PASSWORD`.
- `bun:sqlite`: `db.function()`, `db.aggregate()`, `db.onInsert/onUpdate/onDelete`, >65,535 params, `stmt.reader`, `stmt.readonly`; `db.run("a; b")` throws at the failing statement; `changes` counts only the statement's own rows. `node:sqlite` exists too. SQLite 3.54.1 (system SQLite on macOS).
- `Bun.redis`: `hget(k, f, {buffer: true})` → `Buffer` (78 commands, `send()` too); resubscribes and reselects the DB after reconnect (don't `subscribe()` in `onconnect`; `psubscribe` patterns aren't restored); distinct error codes (`WRONGPASS`, …); `increx()`, `tls.checkServerIdentity`; retries silent/busy servers up to ~4 min (lower `maxRetries` to fail sooner).

## bun test

- Vitest files run unchanged (1.5): import from `"vitest"` (no package needed) and get Vitest semantics there — test context as first parameter (not `done`), mocks cleared before each test, a function returned from `beforeEach` is teardown. `vi` has 45 functions: hoisted `vi.mock`/`jest.mock`, `vi.hoisted`, `importOriginal`, automock, `__mocks__/`, `vi.resetModules`, `test.extend`/`test.for`/`aroundEach`, `expect.soft`/`poll`, `vi.waitFor`, `toMatchFileSnapshot`, async fake timers, `vi.stubEnv`/`stubGlobal`. Reads Jest/Vitest `.snap` files.
- Not read: `vitest.config.ts`. Use bunfig:
  ```toml
  [test]
  environment = "happy-dom"   # or jsdom; per file: // @vitest-environment jsdom
  globals = "vitest"
  preload = ["./setup.ts"]    # setupFiles
  restoreMocks = true
  ```
- Async assertions (`.resolves`, `.rejects`, async `toThrow`) return promises: `await` them (1.5).
- `--parallel[=N]` (merged coverage/JUnit), `--isolate` (fresh globals per file), `--isolate=modules` (fresh modules, shared global, faster), `--shard=1/3`, `--timings=t.json --update-timings`, `--changed[=main]`, `--files-from list.txt`, `--check`, `--aot`, `--react-compiler`, `--cpu-prof`/`--heap-prof` (one file per worker), `--reporter-junit-suites=flat`.
- `test(name, fn, {retry, repeats})`, `--retry N`. A test file stuck in top-level `await` fails and names the await. Coverage no longer counts skipped branches: percentages can drop.

## Package manager

- Existing: `bun audit fix`, `bun dedupe`, `bun prune [--production|--check]`, `bun outdated`, `bun update '@types/*' --latest`, `bun add zod --filter api`, nested `overrides`, `--linker=isolated|hoisted`, `bun pm diff react@18 19`, `bun pm licenses`.
- Offline/CI: `bun pm fetch` (cache only), `bun install --offline` / `--prefer-offline`, `bun pm cache pack .ci/bun-cache.pack` / `unpack` / `prune [--max-age 7]`.
  ```dockerfile
  COPY package.json bun.lock ./
  RUN bun pm fetch
  COPY . .
  RUN bun install --offline --frozen-lockfile
  ```
- Publishing: `bun publish -r` / `-F "@acme/*"` (dependency order, skips private and published versions); prereleases need `--tag`; `--provenance` errors.
- Supply chain: `minimumReleaseAge = "3d"` + `minimumReleaseAgeExcludes`; deprecated deps warn and `bun add` prefers non-deprecated versions.
- package.json: `packageExtensions` (pnpm/Yarn format), `link:./dir` deps, `"selfContained"` workspaces (Electron), `"gypfile": false`.
- Flags: npm/Yarn/pnpm spellings translate (`--immutable`, `--save-dev`); **unknown flags error**. `bun add -d` moves a dep between groups. `--libc musl|glibc|'*'` (Linux installs only the host libc build). `--env-file` on every pm command; `bunx --cwd/--trust/-p`.
- Migrates Yarn Berry `yarn.lock` and `npm-shrinkwrap.json`. Retries back off 50→800 ms, honor `Retry-After`. Peer deps resolve pnpm-style. Git deps need Git ≥2.24.

## Runtime misc

- `Promise.allKeyed` / `Promise.allSettledKeyed` (1.5). `import.meta.glob` and Vite import suffixes (1.5). `import source m from "./x.wasm"` (1.5).
- `bun repl` (`-e`/`-p`); `--no-orphans`; `--no-env-file`; `--env-file` reads pipes/FIFOs/`/dev/stdin`.
- `Bun.ModuleGraph` (experimental, not a sandbox): `const g = new Bun.ModuleGraph({globals}); const app = await g.import("./app.ts"); await g.run(() => app.handle(req)); g.dispose()`.
- `Bun.gc(true)` returns memory to the OS. `Bun.secrets.set({…, persist: "local"})` on Windows.
- `node:diagnostics_channel` passes Node's tests; `node:zlib` zip API (`ZipFile`, `zipFiles()`); `util.diff()`; `node:perf_hooks` histograms; `node:tls` PSK/ML-DSA. `process.version` is v26.12.1.
- Speed priors from before 1.5 are stale: `structuredClone` up to 18×, `for…of` over a Map 6.9×, `JSON.stringify` of object arrays 2.3×, large `BigInt` 15×, typed-array sort 5×, `toLocaleString("en-US")` 57× (no need to cache `Intl.NumberFormat`), gzip 5.7×, `Bun.Image` PNG→WebP 6×, Windows file I/O 2.5–4.5× (no libuv).
- Typed import attributes: `import html from "./index.html" with {type: "text"}` is `string`; `with {type: "sqlite"}` is `Database`.
