---
name: bun-native
description: Bun 1.5 native API and toolchain reference so agents stop adding dependencies Bun already replaces. Use BEFORE adding any dependency to a Bun project, when auditing package.json for removable deps or upgrading Bun, and for type checking (tsc/tsgo → `bun check`), linting (eslint/oxlint → `bun lint`), formatting (prettier/biome → `bun fmt`), Vitest suites, native executables (`bun compile`), .d.ts builds, diffs, zip, images (sharp), browser automation, markdown, cron, PTY, JSON5/TOML/XML, ANSI width, globbing, HTTP/2, SQL/SQLite, profiling.
---

# Bun 1.5 native APIs and tooling — don't add a dependency Bun already ships

Rule: in a project that runs on Bun (bun in scripts, bun.lock, bunfig.toml, or the user says so), check this file **before** `bun add`. Target Bun ≥1.5 (`bun --version`; `bun upgrade`). Entries marked **(1.5)** are new in 1.5.0; the rest shipped during 1.4.x, so a host still on 1.4.0–1.4.4 can lack them: upgrade before debugging a missing API or a weird build. Upgrading a project to 1.5 changes defaults (production `Bun.serve`/`bun build`, awaited async `expect`): read [references/upgrading.md](references/upgrading.md) first.

## Dependency → native replacement

| You were about to add | Use instead |
|---|---|
| `typescript` for `tsc --noEmit`/`-b`/`--incremental`, tsgo, tsc-watch, tsc-files, fork-ts-checker | **`bun check`** (TS 7.1, `-i` incremental). Keep `typescript` where Next.js, ESLint JS plugins, ts-node, vite plugins or editors load its JS API. Whole-project JS emit in Node/Next.js/Vite repos: `tsrs` (see its skill). |
| tsup, unbuild, dts-bundle-generator, rollup-plugin-dts, `tsc --declaration` for a library | **`bun build --dts`** / **`bun build --library`** (1.5): bundle + `.d.ts` + a publishable `package.json` with `exports`/`types`/`files` |
| eslint, typescript-eslint, eslint-plugin-{react,react-hooks,import,unicorn,jsx-a11y,n,promise,jest,vitest}, oxlint, oxlint-tsgolint | **`bun lint`** (1.5): 1,048 rules, reads `eslint.config.*`/`.eslintrc.*`/`.oxlintrc.json`; `bun lint --doctor` names removable packages |
| prettier, oxfmt, @biomejs/biome (format), prettier plugins (tailwindcss, packagejson, svelte, sort-imports, organize-imports, jsdoc) | **`bun fmt`** |
| lint-staged, husky formatting hooks | `bun lint --staged --fix && bun fmt --staged` in `.git/hooks/pre-commit` |
| `tsc --noEmit && …` chains, npm-run-all typecheck+test | `bun --check src/index.ts`, `bun run --check dev`, `bun test --check`, `bun build --check` |
| vitest (the runner), `@vitest/*` fixtures/snapshots | **`bun test`** runs files that `import … from "vitest"` with no vitest installed (1.5): `vi.mock` hoisting, `vi.hoisted`, `test.extend` fixtures, `expect.poll/soft`, Jest/Vitest `.snap` files. Move `vitest.config.ts` options to bunfig `[test]`. Still install `jsdom`/`happy-dom` (`--environment`). No browser mode, `bench`, in-source tests, Chai chains, `vitest/config`. |
| pkg, @yao-pkg/pkg, nexe, postject | **`bun compile`** (1.5, experimental AOT machine code; host platform only) or `bun build --compile` (JIT, cross-compiles). See [build-and-compile.md](references/build-and-compile.md). |
| sharp, jimp, @squoosh | `Bun.Image` — `await Bun.file("p.jpg").image().resize(1024,1024,{fit:"inside"}).rotate(90).webp({quality:85}).write("out.webp")`. sharp-shaped, off the JS thread, a valid `Response` body. Encoders jpeg/png/webp everywhere, heic/avif macOS+Windows only; GIF/BMP/TIFF decode-only (TIFF fails on Linux). `.jpeg({maxBytes})` fits a size cap (1.5). Catch `e.code === "ERR_IMAGE_FORMAT_UNSUPPORTED"` → fall back to `.webp()`. Transforms: resize, rotate(90\|180\|270), flip, flop, modulate. Terminals: `.bytes()/.buffer()/.blob()/.toBase64()/.dataurl()/.write(path\|BunFile\|S3File\|fd)`. |
| puppeteer, playwright (scripting, not test suites) | `Bun.WebView` (experimental) — `await using view = new Bun.WebView({width:800,height:600}); await view.navigate(url); await view.click(sel); await view.evaluate("document.title"); await view.screenshot()`. Zero-dep on macOS (WKWebView); Linux/Windows drive an installed Chromium over CDP (`backend:"chrome"`, `BUN_CHROME_PATH`). Headless, native `isTrusted` input, one browser per process, `.cdp(method, params)` escape hatch. |
| marked, remark, markdown-it | `Bun.markdown` — `.html(src)` (GFM, UNSANITIZED), `.ansi(src)` for terminals, `.react(src, components?)`, `.render(src, {heading: …})`. `bun ./README.md` renders to the terminal. |
| node-cron, cron, croner | `Bun.cron` — in-process `using job = Bun.cron("*/5 * * * *", fn)`; OS-level (launchd/crontab/Task Scheduler) `await Bun.cron("./worker.ts", "30 2 * * MON", "title")` with `export default { async scheduled(controller) {…} }`; `Bun.cron.remove(title)`, `Bun.cron.parse(expr)`. Windows OS-level caps at 48 triggers. |
| node-pty | `Bun.spawn(["bash"], {terminal: {cols, rows, data(term, d){…}}})`; write via `proc.terminal.write()`; stdio become `null`. Reusable `new Bun.Terminal({…})`. **POSIX only.** |
| json5, jsonc-parser, strip-json-comments, ndjson | `Bun.JSON5` / `Bun.JSONC.parse` / `Bun.JSONL` (streaming `parseChunk()`) |
| @iarna/toml, smol-toml, fast-xml-parser, xml2js | `Bun.TOML` (TOML 1.1, parse + stringify) / `Bun.XML` |
| tar, tar-stream, adm-zip, jszip, archiver, yauzl, unzipper | `Bun.Archive` — tar and **zip** (1.5): `new Bun.Archive(files, {format: "zip"})`, `await new Bun.Archive(Bun.file("a.zip")).extract("./out")` (format detected; `password`, `encoding` options) |
| diff (jsdiff) | **`Bun.diff`** (1.5) — `lines`, `words`, `chars`, `arrays`, `hunks`, `createPatch`, `parsePatch`, `applyPatch`; jsdiff result shapes, 5–2,466× faster. `applyPatch` tolerates moved lines, mixed EOLs and Markdown fences; throws `ERR_PATCH_DOES_NOT_APPLY` with the reason. |
| p-props, promise-all-props | **`Promise.allKeyed({a, b})`** / `Promise.allSettledKeyed` (1.5) |
| fast-glob module maps, vite-plugin-glob outside Vite | **`import.meta.glob("./pages/*.ts", {eager, import})`** (1.5) in run/test/build/dev server; Vite suffixes `?inline`, `?init`, `?worker`, `?url` work at runtime |
| vite-plugin-wasm, manual `WebAssembly.compile(readFile)` | **`import source mod from "./x.wasm"`** (1.5) → `WebAssembly.Module` |
| url-loader/base64 bundler plugins | Loaders (1.5): `import font from "./f.woff2" with {type: "bytes"}`; `--loader .svg:dataurl`; `binary`, `base64`, `dataurl`, `copy`, `empty`, `local-css`, `global-css` |
| string-width, slice-ansi, wrap-ansi | `Bun.stringWidth()` / `Bun.sliceAnsi()` / `Bun.wrapAnsi()` |
| micromatch, picomatch, minimatch | `Bun.Glob` (extglob `!(…)` `@(…)`, ranges `{1..3}`; literal parens need `[(]`) |
| urlpattern-polyfill, path-to-regexp | `URLPattern` |
| pako, zlib/brotli/zstd wrappers | `CompressionStream`/`DecompressionStream` (gzip, deflate, deflate-raw, brotli, zstd; `{level}`) or `node:zlib`. 1.5's Rust codecs: gzip 5.7×, Brotli q11 30× faster than 1.4.0. |
| argon2, @node-rs/argon2 | `crypto.argon2Sync("argon2id", {message, nonce, parallelism, tagLength, memory, passes})` / async `crypto.argon2`; `Bun.password` for plain password hashing |
| undici `Agent`/`Dispatcher`, https-proxy-agent, agentkeepalive, per-client CA agents | `Bun.FetchSession` — own TLS/proxy/keep-alive/pool: `new SomeSdk({fetch: session.fetch})` or `fetch(url, {session})` |
| proxy-from-env | built into `fetch`: `NO_PROXY` wildcards/CIDR/`host:port`, `ALL_PROXY` fallback, `{proxy: false}` per request |
| spdy, http2-wrapper, `node:http2` server | `Bun.serve({tls, http2: true, fetch})` (same port as HTTP/1.1; no WebSockets/trailers/push over h2) |
| `stream.pipeline(res.body, createWriteStream())` | `await Bun.write("./big.tar.gz", await fetch(url))` (streams to disk) |
| dotenv, temp files for secret managers | `bun --env-file=<(op inject -i .env.tpl) app.ts` (pipes, FIFOs, `/dev/stdin`) |
| better-sqlite3 (UDFs, aggregates, hooks) | `bun:sqlite` `db.function()`, `db.aggregate()` (better-sqlite3 signatures), `db.onInsert/onUpdate/onDelete`; also `node:sqlite` |
| postgres.js / pg, camelcase-keys, pg-copy-streams | `Bun.SQL` — `new SQL({transform: SQL.camel})`, `` sql`COPY … FROM STDIN`.writable() `` / `.readable()`, `query.cancel()` |
| ioredis, redis | `Bun.redis` / `RedisClient` — `{buffer: true}` returns bytes (1.5), resubscribes after reconnect |
| ws (npm) | built-in `"ws"` is a port of ws 8.22.0 (`createWebSocketStream`, agents, `maxPayload`, `perMessageDeflate`) |
| concurrently, npm-run-all | `bun run --parallel build test`, `"build:*"`, `--filter '*'` |
| serve-static, express.static, send | `Bun.serve({routes: {"/static/*": {dir: "./public"}}})` |
| jest-retries, flaky-test helpers | `test("x", fn, {retry: 5})`, `{repeats: 20}`, `bun test --retry N` |
| 0x, clinic, v8-profiler | `bun --cpu-prof-md` / `--heap-prof-md` (agent-readable Markdown; work under `bun test` too) |
| npm-check-updates, depcheck, npm audit, changesets (publish only), patch-package (missing deps), CI cache scripts | `bun outdated`/`bun update`, `bun audit fix`, `bun publish -r`, `packageExtensions`, `bun pm fetch` + `bun install --offline` — see [runtime.md](references/runtime.md#package-manager) |
| `vm`/worker-per-tenant isolation | `Bun.ModuleGraph` (experimental; **not a security sandbox**) |

## Toolchain rules every task needs

```sh
bun check --no-script     # types: TS 7.1, every core; -i incremental; --no-follow-imports for named files only
bun lint --no-script      # lint: ESLint/oxlint configs; --type-aware, --fix, --staged, --changed
bun fmt --no-script       # format: Prettier-compatible; --check in CI, --staged before commit
bun test                  # bun:test or "vitest" imports; --check, --parallel, --isolate=modules
bun compile ./cli.ts      # AOT native executable (experimental); type errors fail the build
```

- **Same-named script wins.** `bun check`, `bun lint`, `bun fmt` and `bun compile` run a package.json script, file or binary of that name when one exists. In tools, CI and projects you don't control, pass `--no-script`.
- **Agent shells get XML.** With `AGENT=1`, `CLAUDECODE=1` or `REPL_ID=1` set (omp and Claude Code set them), `bun check` and `bun lint` print `<error file= line= code=>` / `<warning … rule=>` blocks even when piped. For tsc/ESLint-style lines: `env -u AGENT -u CLAUDECODE -u REPL_ID bun check --no-pretty`.
- **omp's `BUN_OPTIONS` breaks AOT binaries and `bun upgrade`.** omp shells export `BUN_OPTIONS=--preload=…`; an executable from `bun compile` then exits with `--preload can't be used with this executable`, and `bun upgrade` says it "does not take package names". Run them as `env -u BUN_OPTIONS ./app` / `env -u BUN_OPTIONS bun upgrade`.
- **No `bun check --watch`.** Use `bun --watch --check file.ts` or `bun test --watch --check`.
- **`bun format` is not `bun fmt`**: it runs your `format` script.

## Audit mode

To slim a Bun project's dependencies: read package.json, flag every dep in the table above (typescript, eslint, prettier, vitest, lint-staged, tsup included), confirm each call site is replaceable (API shapes differ; check options), replace, then `bun prune --check`, `bun prune && bun dedupe`, and prove nothing regressed with `bun check --no-script`, `bun lint --no-script`, `bun fmt --check --no-script` and `bun test`. Keep `typescript` when editors or ESLint JS plugins load it; pin it to `bun -p process.versions.typescript`.

## Look up the rest

- `bun check` / `bun lint` / `bun fmt` flags, config, exit codes, tsconfig rules → [references/toolchain.md](references/toolchain.md)
- `bun compile`, `bun build --compile`, bundler flags, `--dts`/`--library`, loaders, plugins, hardening → [references/build-and-compile.md](references/build-and-compile.md)
- fetch, `Bun.serve`, WebSockets, SQL/SQLite/Redis, `bun test`, package manager, runtime → [references/runtime.md](references/runtime.md)
- Upgrading to 1.5, or behavior changed after an upgrade → [references/upgrading.md](references/upgrading.md)
