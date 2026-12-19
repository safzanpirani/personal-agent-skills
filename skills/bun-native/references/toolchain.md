# bun check, bun lint, bun fmt

All three are built in: nothing to install, and each reads the config files of the tool it replaces. Each runs a same-named package.json script when one exists; pass `--no-script` in automation.

## Type checking: `bun check`

Native port of typescript-go that reports what `tsc` from **TypeScript 7.1** reports (`bun -p process.versions.typescript` → `7.1.2` on 1.5.0; no option to stay on 7.0). Matches tsc on all 14,132 TS test configurations Bun runs. Up to 3.7× faster than tsc 7.1 at about a third of the memory. Needs neither the `typescript` package nor a tsconfig (`lib.*.d.ts` are built in). Uses every core. Never writes JS or `.d.ts` (use `bun build --dts` for declarations). No language server.

```sh
bun check                         # project from nearest tsconfig.json (walks upward)
bun check src/index.ts            # that file + its imports, still using the nearest tsconfig
bun check --no-follow-imports src/index.ts      # load the project, report only the named files
bun check --no-follow-imports @changed-files.txt # file list (pre-commit, gradual migration)
bun check -i                      # incremental: re-check only what a change affects (Playwright: 9 ms unchanged)
bun check -p packages/server      # or -p tsconfig.test.json
bun check -b                      # follow references like tsc -b; nothing prebuilt
bun check .                       # no tsconfig above cwd: every TS file below, each with its nearest tsconfig
bun check --strict false --noUncheckedIndexedAccess --target es2022   # any tsc option, overrides tsconfig (also with -b)
bun check --aot src/cli.ts        # also report what bun compile would reject (experimental)
```

Flags: `--pretty`/`--no-pretty`, `--all` (above 50 errors identical ones are grouped), `--threads N` (e.g. 4 on shared CI), `--timing`, `-f/--force` (ignore saved incremental state; use it on untrusted code), `--runExternalCode` (lets tsconfig `contentMappers` check `.vue`/`.svelte`), `--cwd`, `--no-script`. **No `--watch`.**

Incremental state: `-i`, or a tsconfig with `incremental`/`composite`, writes `tsconfig.bun-check.tsbuildinfo` next to the tsconfig. Add `*.tsbuildinfo` to `.gitignore`.

Exit codes: 0 clean (`✓ No type errors in N files`), 1 on any error, **1 on an empty run** (`Nothing to check` / TS18003). Errors go to stdout, the summary to stderr.

Output modes:
- TTY: code frame + related-declaration note. Piped: one line per error in `tsc --pretty false` format, so tsc problem matchers keep working.
- Agent mode (`AGENT=1`/`CLAUDECODE=1`/`REPL_ID=1`): XML blocks, no colors, even when piped:
  ```
  <error file="src/bad.ts" line="1" column="14" code="TS2322">
  Type 'string' is not assignable to type 'number'.
  <source>…</source>
  </error>
  Found 1 error in 1 file, checked 2 files [28.73ms]
  ```
- GitHub Actions: `::error file=…,line=…` annotations automatically.
- Missing `@types/bun` (with `"types": ["bun"]`) stops the run with TS2688 and a `bun add -d @types/bun` note.

`--check` on other commands — type check first; on error exit 1 and nothing runs or is written:

| Instead of | Use |
|---|---|
| `tsc --noEmit && bun src/index.ts` | `bun --check src/index.ts` / `bun run --check src/index.ts` |
| `tsc --noEmit && npm run dev` | `bun run --check dev` (a script, `.bin` executable or shell script checks the whole project) |
| `tsc --noEmit && bun test` | `bun test --check` |
| `tsc --noEmit && bun build` | `bun build --check ./src/index.ts --outdir out`; `Bun.build({…, check: true, throw: false})` gives `BuildMessage`s starting `TSxxxx` |
| tsc-watch | `bun --watch --check src/index.ts`, `bun test --watch --check` |
| dev server + tsc | `bun --check index.html` (checks the page's `<script src>` once) |

`--filter`/`--parallel` check the whole project once before the first script. `--check` misses `new Worker("./w.ts")` targets, computed `import()`, `require()` in TS, spawned processes and `--preload` files; plain `bun check` covers them if tsconfig includes them.

Config: there is **no `[check]` in bunfig** — `tsconfig.json` only. TS 7 rules apply:
- `strict` is on by default; default `target` is `es2026`; `types` is empty → list packages (`"types": ["bun"]`) and install `@types/bun`, else `Cannot find name 'Bun'`.
- Side-effect imports are checked: `import "./x.css"` → TS2882 unless a `.d.ts` declares `declare module "*.css" {}`.
- **Removed options stop the run before checking**: `moduleResolution: node|node10|classic` (use `bundler`/`nodenext`), `baseUrl` (TS5102; prefix each `paths` entry with `./`), `target: es5`, `module: amd|umd|system`, `downlevelIteration`, `outFile`, `esModuleInterop: false`, `alwaysStrict: false`.
- No tsconfig: `bun init` defaults (ESNext, `module: Preserve`, `moduleResolution: bundler`, strict, skipLibCheck, allowJs, `jsx: react-jsx`, verbatimModuleSyntax, noEmit).
- References-only tsconfig (`"files": []` + `references`) is followed.
- Unsupported: language-service `plugins` (ignored), Yarn PnP (`nodeLinker: node-modules`).
- 7.1 can add errors 7.0 lacked (e.g. TS2344 inside a distributive conditional type). Reporting slightly more than tsc (cross-file errors tsc drops) is intended.

`"check": "bun check"` in package.json loops forever on Bun older than 1.4.3; name the script `typecheck` on mixed-version teams. Editors (no LSP): `bun add -d typescript@$(bun -p process.versions.typescript)`, then "Use Workspace Version"; redo after each Bun upgrade.

CI: `bun install --frozen-lockfile && bun check --no-script` (or `-b`, or `bun test --check`).

## Linting: `bun lint` (1.5)

1,048 rules: ESLint core, typescript-eslint, unicorn, React/React Hooks/React Compiler, Vitest, Jest, `bun:test`, `bun`, import, jsx-a11y, oxc, Next.js, Markdown, promise, n, JSON, react-perf, Prettier. On Effect with `recommendedTypeChecked` it matched 10,653 of ESLint's 10,656 problems at the same line/column in 0.64 s vs ESLint's 36.9 s; 1.6–5.1× faster than oxlint.

- **No config:** ESLint + typescript-eslint recommended rules plus `bun:test` rules, rules of hooks when `react` is in package.json. Likely bugs are errors; unused code and style are warnings.
- **Existing config:** reads `eslint.config.*`, `.eslintrc.*`, `.oxlintrc.json`, `oxlint.config.ts` and behaves like that tool (messages, exit codes, formatters, `eslint-disable` comments). With an ESLint config, `@typescript-eslint`, `react`, `react-hooks`, `import`, `prettier`, `json`, `markdown` and part of `n` run natively; other plugins load from `node_modules` and run as JS on several threads; Vue/Svelte/custom languages go to the project's `eslint`.
- **Type-aware:** `--type-aware` enables the 62 rules that need types (`no-floating-promises`, …) using `bun check`'s checker in-process (no `typescript`/`oxlint-tsgolint`). Add `--type-check` to report type errors in the same run.

```sh
bun lint                          # cwd
bun lint --fix src                # safe fixes only; --fix-suggestions / --fix-dangerously for the rest
bun lint --staged --fix           # staged files; --changed[=ref] for files differing from the default branch
bun lint --rule 'no-console: error' --rule 'unicorn/*: off'
bun lint --doctor                 # config in use, rules native vs JS, packages you can remove
bun lint --explain prefer-const   # a rule's docs in the terminal; --rules lists them
bun lint -f json -o out.json src  # ESLint formatters
bun lint --quiet --max-warnings 0 # CI gate on warnings
```

Exit codes: 0 when only warnings; 1 on errors (or more warnings than `--max-warnings`); **2** when a JS plugin rule needs more type information than it gets. Agent shells get XML `<warning file= line= column= rule= fixable=>` blocks. GitHub Actions gets annotations.

`bunfig.toml` (`bun lint --init` adds it):
```toml
[lint]
typeAware = true
plugins = ["./lint/plugin.js"]

[lint.rules]
"no-console" = "warn"
"eqeqeq" = ["error", "smart"]
"unicorn/*" = "off"
```

Limits: JS-plugin rules run at JS speed with basic type info; ESLint's deprecated formatting rules (`semi`, `quotes`, `indent`) don't run; no language server. Migration: `"lint": "eslint ."` → `"lint": "bun lint"`, then `bun lint --doctor` and uninstall what it lists. Guides: bun.com/guides/lint/migrate-from-eslint, …/migrate-from-oxlint.

## Formatting: `bun fmt`

Prettier port (JS/TS printer from oxc_formatter). Byte-identical to Prettier 3.9.9 on 9,648 of its 9,731 formatting tests. Prettier's repo `--check`: 50 ms vs 9.8 s; 2.8–4.2× faster than oxfmt.

Languages: JS, TS, JSX, Flow, CSS, SCSS, Less, HTML, Vue, Svelte, Angular, LWC, MJML, JSON, JSONC, JSON5, YAML, TOML (only without a Prettier config), Markdown, MDX, GraphQL, Handlebars; embedded `<script>`/`<style>`, Markdown code blocks, `` css`…` ``/`` html`…` ``/`` graphql`…` `` templates. Astro goes to the project's Prettier when the Astro plugin is configured. A Prettier plugin that only adds a language no longer stops other files from formatting.

| Command | Behavior |
|---|---|
| `bun fmt [files\|dirs\|globs]` | Write in place, list changed files, exit 0 |
| `bun fmt -c` / `--check` | Write nothing; exit 1 if any file needs formatting |
| `bun fmt -l` / `--list-different` | Names only; exit 1 if any |
| `bun fmt --stdin-filepath src/x.ts < x.ts` | Format stdin; the path picks the language |
| `cmd \| bun fmt --parser typescript` | stdin without a path |
| `bun fmt --staged` | Format and re-stage staged files; a file with staged+unstaged changes → exit 2 with a `git stash --keep-index` hint |
| `bun fmt --changed[=ref]` | Files differing from the default branch or ref |
| `bun fmt --init` | Create a commented `[fmt]` section in bunfig.toml |
| `bun fmt --doctor [-f json]` | Config in use, native vs plugin files, packages you can uninstall |
| `bun fmt --debug-check` | Fail if formatting would change meaning |
| `bun fmt --list-files` | Files that would be formatted |

More flags via `bun fmt --help --all`: `--ignore-pattern`, `--ignore-path`, `--with-node-modules`, `-u/--ignore-unknown`, `--allow-unsupported`, `--threads N`, `--config <file>`, `--no-config`, `--no-editorconfig`, every Prettier option as a flag, Bun extras `--sort-imports`, `--sort-tailwindcss`, `--sort-package-json`, `--jsdoc`. Prettier compat: `-w`, `--plugin`, pragmas, ranges; `--cache*` accepted and ignored. oxfmt compat: `--flavor prettier|oxfmt`. **No `--lsp`, no `--migrate`.**

Exit codes: 0 clean; 1 `--check`/`-l` found files; **2** on syntax errors, unsupported Prettier plugins (`--allow-unsupported` to proceed), staged/unstaged conflicts.

Config sources: `.prettierrc*`, `prettier.config.*`, package.json `"prettier"`, `overrides`, `.prettierignore`, `// prettier-ignore`; `.oxfmtrc.json(c)`, `oxfmt.config.ts`; `.editorconfig`; `bunfig.toml [fmt]` (nearest, walking upward). Precedence: CLI flags > `[fmt]` > Prettier/oxfmt config > `.editorconfig`. `plugins` stay in the Prettier/oxfmt config.

```toml
[fmt]
printWidth = 100
semi = false
singleQuote = true
sortImports = true        # groups, sorts, merges duplicate imports; side-effect imports never move
sortTailwindcss = true    # uses the project's tailwindcss v3/v4
sortPackageJson = true
jsdoc = true
ignorePatterns = ["vendor/", "**/*.gen.ts"]

[[fmt.overrides]]
files = ["*.test.ts"]
options = { printWidth = 120 }

[fmt.sortImports]          # defaults
groups = ["builtin", "external", ["internal", "subpath"], ["parent", "sibling", "index"], "style", "unknown"]
internalPattern = ["~/", "@/", "#"]

[fmt.sortTailwindcss]
stylesheet = "./src/app.css"   # v4; v3: config = "tailwind.config.js"
functions = ["clsx", "tw"]
```

Skipped automatically: `node_modules`, `.gitignore` entries, `.git/info/exclude`, `*.min.js`, `*.min.css`, lockfiles (unless named). It formats `package.json`. With `endOfLine: "auto"` TOML keeps CRLF. Migration: `"format": "prettier --write ."` → `"format": "bun fmt"`; CI `bun fmt --check --no-script`. Editors (no LSP): pipe through `bun fmt --stdin-filepath <path>`.
