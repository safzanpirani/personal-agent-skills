# Executables and bundling

## `bun compile` — AOT to machine code (1.5, experimental)

`bun compile ./server.ts` (long form `bun build --compile --aot`; `Bun.build({entrypoints, compile: {aot: true, outfile}})`) type checks with `bun check`, then compiles the whole program, npm packages included, to a native executable. Types guide code generation (struct-like layouts, direct loads) but never throw: a value that breaks its type takes a slower path and gives the same result as `bun run`. Without an entry point it compiles package.json `bin`, then `module`, `main`, `index.*`; `bun compile <pkg>` compiles an installed package's CLI.

Upstream numbers (Linux x64): startup 2.3–4.7× faster than Bun's JIT (Express 22 ms vs 78 ms), ~40% less memory; Claude Code moved to it (−40% memory and CPU). Warmed-up JIT still wins on untyped code, `eval`, `new Function` (Express 11%, Fastify 20% slower after warm-up); compare with `--no-aot`. Measured on this Mac (arm64, 1.5.0): hello world 55 MB, 36.5 MB with `--trim`; the same file via `bun build --compile` is 139 MB.

Constraints:
- **Host platform only.** Cross-compile (`--target=bun-linux-x64`, `bun-linux-arm64`) needs `bun build --compile` (JIT).
- Type errors fail the build. Preview with `bun check --aot <entry>` (`--explain` too); `bun run --aot` runs the same checks then runs from source; `bun test --aot` compiles tests and imports.
- Production by default (`--development` to opt out). The executable does not read `.env` or `bunfig.toml` unless `--compile-autoload-dotenv` / `--compile-autoload-bunfig`.
- `import()`, `require()`, `new Worker()` only load what was built in; `--aot-allow-code-from-disk` lifts that (larger, slower). Files read with `node:fs`/`Bun.file()` need `--asset <path>`.
- Builtins can't be monkeypatched and the module loader can't be hooked: OpenTelemetry auto-instrumentation, macros, breakpoints don't work. `--compile-inspector` allows a debugger.
- Any `--preload` (including from `BUN_OPTIONS`, which omp shells set) makes the executable exit with `--preload can't be used with this executable`; run it with `env -u BUN_OPTIONS`.
- `child_process.fork("./worker.js")` runs that file; use `fork(process.argv[1])` to restart the program.

Flags:
- `--explain` lists slow-path lines worst first with a fix each (`json`, `guards`, `trim`, `allocations` reports).
- `--trim` drops Bun/Node APIs the program never calls (`ERR_FEATURE_REMOVED` names how to keep one; `--explain=trim` shows why each was kept); `--trim-locales=en,de-AT`. Trimmed executables skip bunfig unless `--compile-autoload-bunfig`.
- `--no-compile-runtime` writes only the program (0.6 MB hello world); run with the same Bun version: `bun --aot-program-file ./hello.aot`.
- `--aot-record-order` + `BUN_AOT_ORDER_OUT`, then `--aot-order=<file>` lays code out by a recorded startup (Linux; 1.67 s → 0.69 s cold start on a large CLI).
- `--sourcemap=external` keeps locations out of the binary; `--obfuscate` empties function/class names and writes `<outfile>.map`; `--no-compile-function-source`.
- `--aot-harden=proof-checks,bounds-checks`, `--aot-huge-heap`, `--compile-in-place` (only runs on the building machine).
- `import type { int32 } from "bun"` is a 4-byte integer in compiled code; the build fails if a value can't be proven to fit.

Libraries can ship an `"aot"` export condition pointing at the `.aot.ts` that `bun build --dts`/`--library` writes, so `bun compile` sees their types. Next.js, Nuxt, Astro and SvelteKit apps compile too (bun.com/docs/compiler/libraries).

## `bun build --compile` — JIT executables

Bundles JS plus the runtime; cross-compiles; 1.5 executables are larger (pass `--trim`).
- `--bytecode` (defaults to `--format=cjs`; top-level `await` needs `--format=esm`), `--bytecode-depth=N`, byte-identical cross-compiled bytecode.
- Profile-guided layout:
  ```sh
  bun build --compile --bytecode --format=esm ./cli.ts --outfile myapp
  BUN_BYTECODE_ORDER_OUT=myapp.order ./myapp --help
  bun build --compile --bytecode --format=esm --bytecode-order=myapp.order ./cli.ts --outfile myapp
  ```
  `--compile-jit-policy <n>` + `Bun.unsafe.setJITPolicy(1)` once interactive.
- `--asset ./dir` embeds files (read via `node:fs` under `/$bunfs/`); `new Worker(new URL("./w.ts", import.meta.url))` and `Bun.Glob.scan()` on embedded dirs work.
- `--compile-exec-argv="…"` bakes runtime flags in.

## Hardening

`--disallow-code-generation-from-strings` makes `eval`/`new Function` throw, including Workers. `=strict` also blocks `node:vm`, `data:` imports, source-returning plugins, the inspector, and any code not in your program (a compiled binary runs only its own code). Bake in with `--compile-exec-argv="--disallow-code-generation-from-strings=strict"`. `--no-ffi-cc` / `--no-addons` disable `bun:ffi` `cc()` and native addons.

## Bundler (`bun build` / `Bun.build`)

- **Production by default (1.5)** whatever `NODE_ENV` is, even with `--watch`; `--development` / `development: true` for dev builds (React Fast Refresh and `react-jsxdev` need it). Minify stays opt-in (`--production` sets both). `--env` inlines `.env.production` values; `--define` beats them.
- **Types (1.5):** `--dts` (needs `--outdir`; implies `--check`) writes one `.d.ts` per reached source file plus `index.aot.ts`; imports are rewritten to `./area.js` for `nodenext`. `--library` (default `--outdir dist`) also writes a `package.json` with `main`/`module`/`types`/`exports` (with an `"aot"` condition)/`files`; ESM default, `--format=cjs` too. Then `cd dist && bun publish`.
- **Loaders (1.5):** `binary`/`with {type: "bytes"}` → `Uint8Array`, `base64`, `dataurl`, `copy`, `empty`, `local-css`, `global-css`; `--loader .svg:dataurl`. The longest extension picks the loader.
- **Options (1.5):** `--css-target chrome80,safari14` (default now Chrome/Edge 111, Firefox 114, Safari 16.4), `--keep-names`, `--drop-labels=DEV`, `--legal-comments`, `--jsx-runtime=preserve`, `--line-limit`, `--tsconfig-raw`, `--preserve-symlinks`, `--abs-paths`, `--input-sourcemaps`, glob entry points (`"./pages/**/*.ts"`), `--allow-overwrite` (refuses to overwrite inputs otherwise).
- **Plugins (1.5):** `build.resolve(spec, {kind, resolveDir})`, `pluginData`, `resolveDir` for virtual modules, `args.with`, returned `errors` (fail the build) / `warnings`, `onDispose()`. `onResolve` `namespace` matches the importer's namespace (esbuild semantics).
- Tree-shaking through `export * as`, dynamic `import()` and CJS default imports: Effect/Zod −79%. Escape hatches keep all exports (`Object.keys(ns)`, spread, computed keys).
- `--splitting` merges chunks that always load together; `--min-chunk-size=16384` for browsers; browser builds get `<link rel="modulepreload">` (`--no-module-preload`); with `--target bun` a `require()`d ESM file is its own chunk (`--no-split-require`). `[hash9]`…`[hash13]`.
- Existing: `--react-compiler`, `optimizeImports`, `feature("FLAG")` from `bun:bundle` + `--feature`, in-memory `files: {…}`, `--metafile-md` (agent-readable graph), TC39 decorators, `Bun.build({tsconfig})`, `jsxImportSource: "solid-js"`.
- JSX options from bunfig/flags/`Bun.build` now override tsconfig (1.5). Bundled `import * as ns` objects are read-only (`--deprecated-namespace-object-setters` for the old behavior).
