# ADR 0001: Migrate `beatport-collector` from Python to Blood

- **Status**: Accepted
- **Date**: 2027-01-01
- **Toolchain**: Blood `0.0.30`

## Context

`beatport-collector` previously ran only as a Python 3.13+ CLI depending on
`requests`, `python-dotenv`, `mutagen`, `argcomplete`, and SQLite (`sqlite3`),
requiring separate Windows (`.venv`) and WSL (`.venv-wsl`) virtualenvs.

Blood `0.0.30` ships:
- compile-time ownership and effect checking (`needs { ... }`, `fails { ... }`)
- first-party packages for HTTP (`http`), audited AWS-LC crypto & TLS
  (`crypto.awslc`, `tls.awslc`), SQLite 3 (`bsqlite`), RFC 4180 CSV (`csv`),
  and `.env` parsing (`config`)
- native standalone executables with zero runtime dependencies.

## Decision

1. **Port all 20 modules (including the uncommitted `cart` command) to Blood**
   under [`src/`](../../src/) with manifest [`package.blood`](../../package.blood)
   and locked dependencies in [`package.lock`](../../package.lock).
2. **Replace `mutagen` with a pure-Blood audio metadata engine** in
   [`src/audio_tags.blood`](../../src/audio_tags.blood) and
   [`src/backends.blood`](../../src/backends.blood):
   - MP3 (`ID3v2.3` / `ID3v2.4`, MPEG frame & Xing/VBRI duration)
   - WAV (RIFF `id3 ` / `ID3 ` chunk — never corrupting byte-0 `RIFF` magic;
     `fmt ` + `data` duration)
   - AIFF/AIFC (FORM `ID3 ` chunk; `COMM` IEEE-754 80-bit duration)
   - FLAC (`STREAMINFO` duration, `VORBIS_COMMENT`, `PICTURE`, preserving audio
     frames verbatim)
   - M4A/MP4 (`mvhd` duration, `moov.udta.meta.ilst`, `tmpo`,
     `----:com.apple.iTunes:*`, `covr`, and `stco`/`co64` offset shifting when
     `moov` grows before `mdat`)
3. **Preserve the safety invariants**:
   - Additive-only writes with junk replacement (`promo-domain`, `url`,
     `trailing-bpm`, `doubled-mix`).
   - Verify-replace protocol in [`src/tagger.blood`](../../src/tagger.blood)
     (same-directory temp copy, verify frames/pictures/duration within 0.5s,
     atomic `rename` with retry backoff).
   - Drive allow-list defaulting to `C:` in [`src/paths.blood`](../../src/paths.blood).
   - Per-record JSONL append + write-through atomic track cache + failure
     circuit breaker in [`src/batch_runner.blood`](../../src/batch_runner.blood).
   - 13-strategy matching parity between `bsqlite`
     ([`src/catalog.blood`](../../src/catalog.blood)) and in-memory
     ([`src/scanner.blood`](../../src/scanner.blood)).
4. **Use pure byte/UTF-8 scanning instead of regexes** in
   [`src/matching.blood`](../../src/matching.blood) and
   [`src/backends.blood`](../../src/backends.blood) for guaranteed linear-time
   behavior and backreference/lookbehind parity.
5. **Replace the legacy Python implementation**: `src/beatport_collector/`,
   `tests/` (except `fixtures/discogs/`, moved to
   [`fixtures/discogs/`](../../fixtures/discogs/)), `pyproject.toml`, `uv.lock`,
   `.python-version`, `mutation-baseline.json`, `scripts/check_mutation_baseline.py`,
   and `.github/workflows/mutation.yml` were removed after committing the `cart`
   command to `master` so its history remains recoverable in git.

## Trade-offs & Caveats

- **Pre-alpha language**: Blood `0.x` has no backward-compatibility guarantees
  before 1.0; `package.blood` pins `toolchain: "0.0.30"`.
- **Sequential batch execution**: `batch_runner.blood` executes items
  sequentially rather than across a `ThreadPoolExecutor` watchdog pool; polite
  API rate limiting and per-record durability are preserved.
- **Native OAuth redirects**: Blood `0.0.30`'s `http.ClientFetchConfig` does
  not yet expose a `max_redirects = 0` knob, so live OAuth login against
  Beatport's `/auth/o/authorize/` redirect should be verified carefully (passing
  a browser-session `BP_TOKEN` for `cart` works directly without OAuth).
- **Audio coverage**: `audio_tags.blood` handles standard ID3v2.3/2.4,
  RIFF/FORM ID3 chunks, FLAC blocks, and MP4 `ilst` atoms; exotic ID3 encodings
  or compressed frames beyond standard tags should be verified on a copy before
  running `--apply` on a large library.
