# Upgrading to Bun 1.5

Upgrade with `bun upgrade`; then pin `packageManager` and `@types/bun` to the new version. Full list: bun.com/blog/bun-v1.5#upgrading-to-1-5. These are the ones agents hit, most likely first.

## Defaults that changed

- **`Bun.serve()` is production** unless `--hot`/`--watch`: no error page, minified HTML imports, no HMR. Dev scripts become `bun --hot server.ts`. `NODE_ENV=production` still picks `.env` files and still forces production. Several processes on one port need `reusePort: true`.
- **`bun build` is production** whatever `NODE_ENV` is; `--development` for dev builds. `--env` inlines `.env.production` even with `NODE_ENV=test`.
- **Async assertions need `await`**: `await expect(p).resolves…`, `.rejects`, async `toThrow`.
- **`vi.mock`/`jest.mock` are hoisted** above imports and the mock exports only what the factory returns (spread `await importOriginal()`); variables a factory reads need `vi.hoisted()`. `mock.module()` isn't hoisted. Mocks, spies and fake timers no longer leak between files.
- **`"vitest"` imports behave like Vitest**, not an alias of `bun:test`: first test parameter is the context, not `done`. Import from `bun:test` for the old behavior.
- **CSS targets 2023 browsers** (Chrome 111, Firefox 114, Safari 16.4): pass `--css-target` for older ones.
- **Top-level `await` that can never settle exits with code 13.** Replace `await new Promise(() => {})` keep-alives with a timer.
- **`bun check` is TypeScript 7.1** (default `target` es2026; new errors such as TS2344 in distributive conditionals). `incremental`/`composite` tsconfigs now write `tsconfig.bun-check.tsbuildinfo`.
- **`bun check`, `bun fmt`, `bun lint`, `bun compile` are built-ins**; a same-named script, file or binary still wins (`--no-script`).
- **JSX options from bunfig/flags/`Bun.build` override tsconfig.**
- **Bundled `import * as ns` objects are read-only**; `onResolve` `namespace` matches the importer's namespace.
- Executables from `bun build --compile` are bigger (`--trim`). Compressed output bytes differ (hashes, `bun pm pack` shasums change). `Intl` output follows CLDR 49 (update snapshots). The `"module-sync"` export condition is honored.
- Bun Shell: `A=1 cmd` sets `A` for that command only (use `export`); an unclosed quote is an error.
- `bun build` won't overwrite an input file without `--allow-overwrite`. `bun --cwd build server.ts` runs the file; ambiguous forms need `--cwd=dir`.
- `fetch()` sends unrecognized methods as written; `Bun.connect`/`net.connect` report real errno codes (`ENETUNREACH`), so check retry logic; `ca: []` trusts nothing.
- macOS/Linux: `\` is part of a file name in `require()`.
- Windows: no libuv; native addons beyond Bun's libuv subset (zeromq 6, deasync, koffi poll) end the process.
- `@types/bun`: `Bun.spawnSync().exitCode` is `number | null`.

## From 1.4.1–1.4.5 (if you skipped them)

- `Bun.Glob`, `--filter`, `workspaces`, `files`, `sideEffects`: `*(a)`, `!(a)`, `{1..3}` are patterns; literal parens need `[(]`.
- Package manager rejects unknown flags; `bun publish` needs `--tag` for prereleases; Linux installs only the host libc build (`--libc musl` for Alpine images built elsewhere); `--frozen-lockfile` fails when a direct dep is locked outside its range.
- TLS: fetch verifies the URL host, not `Host`; mTLS needs `requestCert: true`; several legacy root CAs were dropped.
- `fetch()` error codes are errno names (`ECONNREFUSED`); a refused proxy `CONNECT` rejects with `ERR_PROXY_TUNNEL`; mismatched `Content-Length` on stream bodies rejects; unhandled early rejections from `fetch()`/`Bun.write()` exit 1.
- npm `ws`: unhandled `'error'` is an uncaught exception. `WebSocket#close()` without a code reports 1005.
- `Bun.SQL`: `affectedRows` is a number, `uuid[]` returns arrays, binding `number[]`/objects/`Date` to `bytea` throws; `bun:sqlite` `db.run("a; b")` throws at the failing statement.
- `process.on()` twice with one function registers it twice; `+1n * 2n`, `BigInt("-")`, `(a?.b)(x)` on nullish `a` throw; `CallSite#getColumnNumber()` is 1-based.
- YAML is strict 1.2: `on:` parses as the string `"on"` (GitHub Actions files).
- Coverage percentages can drop (over-counting fixed).
