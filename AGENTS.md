# AGENTS.md

Navigation pointers for agents working in this repo. Not prose — each line names
a thing you cannot get by looking at the code.

## Commands

- **Blood (`package.blood`, toolchain `0.0.30`)**: `blood check`, `blood lint`, `blood test`, `blood build -o dist/beatport-collector`.
- Run `./dist/beatport-collector doctor --json` for offline environment/credential checks.
- See `docs/adr/0001-blood-language-migration.md` for the Blood architecture, pure-Blood audio tagger, and migration caveats.

## Conventions & invariants

- **Blood conventions**: `pub` on exported items/fields, `priv` on internal helpers. Use `//`/`///` comments only, one statement per line, no trailing `;`, no `let mut`, no `impl Type` blocks (inherent methods are `fn Type.name(...)`). Keep effects explicit via `needs { ... }` and `fails { ... }`.
- **TLS backend**: `package.blood` uses audited AWS-LC (`crypto.awslc` + `tls.awslc`) wired in `src/main.blood`. Do not swap in `crypto.Unaudited` / `tls.Unaudited` outside tests.
- **Pure scanning**: `src/matching.blood` and `src/backends.blood` use linear-time byte/UTF-8 scanning rather than regexes so lookbehind/backreference behavior stays deterministic and O(n).
- **Golden Discogs fixtures**: `fixtures/discogs/*.json` are captured from the live API and tested directly in `src/core_tests.blood`. Do not hand-edit them to "fix" a failure.

## Writing tags

- **Writes to `G:` need `--allow-drives`.** Default is `{"C"}`; `G:` is a ~20k-file cloud library. `paths.path_allowed` denies any path whose drive cannot be identified, so a relative or UNC path is *not* allowed by default. Only `enrich --apply`, `batch --apply`/`--apply-now`, and `apply` are gated; dry-runs are ungated on purpose.
- **Long runs must append per record.** `batch_runner.append_result` and `batch_runner.load_done` are the pattern — reuse them rather than buffering results in memory.
- **Verify-replace**: `src/tagger.blood` writes to a same-directory temp copy, verifies planned values, pre-existing frame/picture counts, and audio duration (within 0.5s), then atomically renames over the original.
- **A truncated title is identity, not decoration** — it blocks matching forever. Only ever *extend or close* one, never replace it.
- **Another session may be writing this library.** Check for file drift before running `--apply` against a shared drive.
- **foobar2000 serves cached tags.** Reload information from files in foobar after a write.

## Environment traps

- **CRLF phantom diffs.** `.gitattributes` pins LF. Check `git diff --stat` from WSL after any Windows-side edit.
- **Git over UNC checkouts fails (`dubious ownership`).** Run git commands from WSL.
- **Native OAuth redirect knob.** Blood `0.0.30`'s `http.ClientFetchConfig` does not yet expose `max_redirects = 0`; browser `BP_TOKEN` for `cart` bypasses OAuth directly.

## Vocabulary

`CONTEXT.md` holds the domain terms the code uses (purchase row, cart, catalog track, match, enrichment, junk value, oldest-pick, duration match, verify-replace). Use those names.
