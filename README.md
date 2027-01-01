# beatport-collector

Export your Beatport purchase history to a CSV, match tracks against your local
music files, build playlists, and fill in missing tags from the Beatport catalog.

## The problem

Over the years I bought thousands of tracks on Beatport. The site shows your purchases
but gives you no portable, structured export. I wanted to take that list
elsewhere — feed it into a music player, match against local files, build smart
playlists, fill in the tags my rips are missing, or just have a durable offline
record.

## What it does

| | |
|---|---|
| **Export** | Pages your whole purchase history to a CSV |
| **Match** | Matches purchases to local files, 13 strategies, ISRC first |
| **Playlists** | Monthly/yearly `.m3u`, plus Rekordbox XML |
| **Tag enrichment** | Fills missing `genre`/`date`/`album`/BPM/key/label/ISRC + cover art from the Beatport catalog |
| **Safe writes** | Temp copy → verify → atomic replace. No backups, no half-written files |

Works with MP3, WAV, AIFF, FLAC and M4A. Tags are written as **ID3v2.3** for MP3/WAV/AIFF
(foobar2000, Serato, Rekordbox, Traktor and Windows Explorer all read it reliably),
Vorbis comments for FLAC, and MP4 atoms for M4A.

## Requirements

- [Blood](https://github.com/anomalyco/blood) `0.0.30`
- Clang 16+
- A Beatport account

## Setup

```bash
git clone https://github.com/ccombe/beatport-collector.git
cd beatport-collector
blood build -o dist/beatport-collector
```

Copy `.env.example` to `.env` and fill in your Beatport username and password:

```bash
cp .env.example .env
```

### Credentials

Only the Beatport login is required. Everything else is optional, and **a source
without a credential is skipped, not failed** — the tool behaves exactly as if
that source did not exist, so there is nothing to configure if you do not want
it.

| Variable | Required | What it buys you |
|---|---|---|
| `BP_USERNAME` / `BP_PASSWORD` | **yes** | Beatport catalog search, purchase export, enrichment |
| `BP_TOKEN` | no | Store access token from a logged-in browser session; only the `cart` command needs it (see below) |
| `DISCOGS_TOKEN` | no | Second fallback for tracks Beatport does not carry |

**Beatport** — your normal [beatport.com](https://beatport.com) login. Used for
the purchase export and for every catalog lookup.

**Discogs** (optional) — a free personal access token:

1. Sign in at [discogs.com](https://www.discogs.com) (a free account is enough)
2. Open [Developer Settings](https://www.discogs.com/settings/developers)
3. Click **Generate token** and copy it into `.env` as `DISCOGS_TOKEN`

It raises Discogs' limit from 25 to 60 requests/minute and is what lets the
tool fall back to Discogs when Beatport has nothing. Discogs is also the only
source here that can supply **genre** for those tracks. Nothing is written to
Discogs; it is read-only.

```bash
# .env
BP_USERNAME=you@example.com
BP_PASSWORD=...
DISCOGS_TOKEN=                       # optional, leave blank to skip Discogs
```

Without a token, enrichment still runs and simply tries fewer sources — you lose
Discogs-sourced genre/date/album on hard tracks, nothing else.

### Where tags come from, in order

Each file is offered to each source until one places it. The first source with a
confident match wins, so earlier rows are preferred:

1. **Beatport** — genre, date, album, BPM, key, label, ISRC, cover art
2. **MusicBrainz** — no key needed. Release, date, label only; never genre,
   because its genre data is too sparsely populated to trust
3. **Discogs** — needs `DISCOGS_TOKEN`. Adds genre and cover art for tracks
   Beatport delists or never carried

Sources 2 and 3 are fallbacks for the tracks Beatport does not have, which in a
real library is a stubborn few percent: delisted releases, bootleg reuploads, and
tracks that only ever existed as a SoundCloud upload. Those often cannot be
placed by any source and are reported as `no-match` — that is a real answer, not
a bug, and retrying will not change it.

## Usage

Run commands using the built native binary (`./dist/beatport-collector`, or
`dist\beatport-collector.exe` on Windows).

### Export purchase history

```bash
./dist/beatport-collector download
./dist/beatport-collector resume path/to/partial.csv   # continue a partial run
```

Output: `beatport_library_YYYYMMDD_HHmmss.csv`

### Download a cart (basket)

```bash
./dist/beatport-collector cart --list                          # your carts: id, name, markers
./dist/beatport-collector cart                                 # the default cart
./dist/beatport-collector cart --main                          # the main cart (named "cart")
./dist/beatport-collector cart --cart-name "2026 Catch up" --output basket.csv
./dist/beatport-collector cart --cart-id 235126572 --output basket.csv
```

Downloads the cart's direct tracks **plus every track of every release in
it** (traversed via `/catalog/releases/{id}/tracks/`), de-duplicated by
track id, to the same CSV columns as the purchase export (Purchase Date is
blank). Release lookups are paced `--delay` seconds apart (default 2.0);
a cart with many releases takes a few minutes.

**Cart token required.** The carts endpoints (`/v4/my/carts/...`) are not
in Beatport's public spec and answer `403` to a username/password login
token (`app:docs`) — only a store token (`app:prostore`, application 197)
may read them. Get one from your logged-in browser session (it expires in
~10 minutes, so run `cart` promptly, and prefer the env var over `--token`
so the token stays out of shell history and process lists):

1. Log in at beatport.com and open any page (e.g. your cart).
2. DevTools Console:
   `(await fetch('/api/auth/session').then(r=>r.json())).token.accessToken`
3. `BP_TOKEN=<token> ./dist/beatport-collector cart --main --output basket.csv`

Selectors: none = the default cart; `--main` = the cart named `cart`
(these differ once another cart is set as default); `--cart-name` is
case-insensitive. A `403` prints these instructions and exits 2.

### Match local files to purchases

```bash
./dist/beatport-collector catalog /path/to/music        # build a reusable SQLite index
./dist/beatport-collector scan /path/to/music --csv purchases.csv
```

Matching priority (first hit wins):

1. **ISRC** — exact, most reliable
2. Album + artist + title
3. Album + title
4. Artist + title
5. Title alone
6. Album + title-prefix
7. Artist + title-prefix
8. Titles with spaces removed (`bbc 1` vs `bbc1`)
9. Album-substring + title + artist overlap
10. Condensed + album-substring
11. Album-substring + title-prefix either way
12. Album-substring + fuzzy title (Levenshtein)
13. Album-substring + title-contains either way

Output: `beatport_matched_YYYYMMDD_HHmmss.csv` with a `Local File Path` column.

### Build playlists

```bash
./dist/beatport-collector playlist beatport_matched_20260524_123456.csv
./dist/beatport-collector playlist matched.csv --rekordbox   # also Rekordbox XML
```

Writes `playlists/2025-03.m3u`, `playlists/2025.m3u`, …

## Fill in missing tags

Find files with missing or junk tags:

```bash
./dist/beatport-collector scan-tags /path/to/music --output sparse.json
```

`sparse.json` lists only the files that need work, with absolute paths.

### Three ways to run it

**1. Look first, then write** (safest — nothing is touched until you approve)

```bash
./dist/beatport-collector batch sparse.json --progress dryrun.jsonl
./dist/beatport-collector batch sparse.json --progress dryrun.jsonl --apply
```

The dry run resolves every match and logs it. The second command reuses those
matches, so no re-searching.

If you would rather keep the two steps as separate commands — say you want the
dry run's log to be the thing you approve from — `apply` does the same job
explicitly:

```bash
./dist/beatport-collector apply dryrun.jsonl --progress apply_progress.jsonl
```

It reuses the matches already in `dryrun.jsonl` and fetches each unique track's
details once, caching them to `--cache` so a second run costs no API calls.
`batch --apply` is the same thing with the batch manifest still in hand; use
whichever you find clearer.

**2. Stream** (recommended for large libraries)

```bash
./dist/beatport-collector batch sparse.json --progress run.jsonl --apply-now
```

Looks up, matches and writes **one file at a time**. The first file is tagged as
soon as it resolves instead of after the whole library is analysed. This is the
mode to use on thousands of tracks.

**3. Single files**

```bash
./dist/beatport-collector enrich track1.mp3 "track2.flac" --limit 5
```

### Useful flags

| flag | default | what it does |
|---|---|---|
| `--apply` | off | Write tags (default is dry-run) |
| `--apply-now` | off | Stream: look up + write per file, no analysis phase |
| `--chunk-size N` | 50 | Files per commit; bounds how much a crash costs |
| `--max-failures N` | 15 | Stop after N consecutive failures (circuit breaker) |
| `--overwrite` | off | Replace existing non-junk tags too |
| `--force` | off | `enrich`/`batch`: process files even when genre/date/album are already present |
| `--fields F` | all | `enrich`/`batch`/`apply`: only write these frames, e.g. `--fields genre,album` |
| `--json` | off | `enrich`/`batch`/`apply`/`scan`: results as JSON on stdout instead of prose |
| `--quiet` | off | Suppress human progress output (implied by `--json`) |
| `--art-overwrite` | off | Also replace existing cover art |
| `--delay S` | 2.0 | Delay between searches (politeness) |
| `--workers N` | 4 | Worker threads (up to 10) |
| `--allow-drives L` | `C` | Drives a writing run may touch, e.g. `--allow-drives G` |

### Machine-readable output & exit codes

`enrich`, `batch`, `apply` and `scan` take `--json` (one JSON object per
result on stdout, plus a summary line) and `--quiet` (no human progress;
implied by `--json`). Per-file `batch` records live in the `--progress`
JSONL file either way. Exit codes: `0` clean, `1` misuse (bad argv),
`2` if any file failed (error, verify-failed, stuck, stopped-early).
A no-match is a completed run, not a failure — it exits 0.

### doctor

```bash
./dist/beatport-collector doctor [--json]
```

Offline environment check (no network): runtime, dependencies,
Beatport credentials present (never printed), Discogs token present, and
the drive-guard default. Exits 0 when everything is set, 2 otherwise.

### Resuming and durability

Every finished file is appended to `--progress` as it completes, so:

- **Rerunning the same command resumes** — it skips anything already logged.
- **A crash costs at most the files in flight**, never the whole run.
- Track details are cached to disk (`--cache`, default `track_cache.json`) as
  they are fetched, so a crash during a long apply does not discard the lookups.
- If too many files fail in a row (expired token, API down), the run **stops**
  instead of marking your whole library as errored. Fix the cause and rerun the
  same command to carry on.

Appending per record is what makes all of the above true. A script that buffers
its output and writes once at the end loses every record it already paid for the
moment it is interrupted, which is the opposite of this section. Reuse
`batch_runner.append_result` and `batch_runner.load_done` rather than
re-implementing either.

## Working with foobar2000

This tool is designed to sit alongside [foobar2000](https://www.foobar2000.org/),
and the split of responsibilities matters:

- **foobar2000 (via an MCP server) reads playlists.** Use it to answer "what's in
  this playlist?", "which of these tracks still need tags?", to get file paths, and
  to drive selection. The `enrich` command accepts `file://` URIs straight from a
  foobar playlist.
- **This tool writes the tags.** All tag writing goes through the pure-Blood
  tag engine (`src/audio_tags.blood`) here, so every write is verifiable. There
  is no tag-writing path through MCP.

Because foobar caches tag state in memory, **reload information from files**
(option: *File → Reload information from files*) in foobar and Explorer after a
run to see the new tags. Pausing playback first avoids files being held open
mid-write.

Writes are additive: existing legitimate tags are never touched. Values that are
really junk — promo URLs (`myfreemp3.vip`, `electronicfresh.com`), trailing `128`
bitrates, doubled mix names — count as missing and get replaced.

Wrong-but-present tags (e.g. a whole compilation tagged `Various`) need an
explicit retarget: `enrich --force --overwrite --fields genre,album` re-searches
by artist/title (album is never used for lookup) and rewrites only the named
frames, leaving title/artist alone unless you name them too.

## How the writes are kept safe

1. Copy the original to a temp file **in the same directory**.
2. Write all tag changes to the temp copy only.
3. Verify the temp copy: every planned value reads back, no pre-existing tag or
   cover is lost, audio length unchanged.
4. Only then `os.replace()` the temp over the original (atomic).

If verification fails, the temp copy is deleted and **the original is never
touched** — the file is reported as `verify-failed` so you can see it. No `.bak`
files are created.

Two details worth knowing:

- **Which drives you may write to.** `enrich`, `batch` and `apply` take
  `--allow-drives`, defaulting to `C` only. Any path on another drive — including
  one whose drive cannot be identified, such as a relative or UNC path — is
  refused, so an authorised run on one library cannot quietly become standing
  permission to write another. Dry-runs are ungated on purpose, so a dry-run still
  reports the work waiting on `G:`.
- **Retries.** Cloud and virtual drives (Google Drive, Dropbox) hold file
  handles transiently, which makes an atomic replace fail with "file in use".
  Those are retried with backoff rather than treated as errors.
- **No data loss for a format preference.** The tool prefers ID3v2.3 for
  compatibility, but if writing at v2.3 would drop a tag the file already had
  (e.g. a v2.4-only frame), the file keeps its original revision instead of
  losing data.

## Rate limits

Beatport publishes no numeric limits; their developer agreement governs. Treat
`429` as "back off". The client:

- spaces searches ~2s + jitter apart
- enforces a 0.5s minimum gap between *any* two API calls, shared across all
  workers and runs
- bounds each request by wall clock, so a slow response can't pin a worker
- retries `429`/5xx with exponential backoff, honouring `Retry-After`
- abandons a task that wedges, so one bad file can't stop the batch

MusicBrainz is used as a fallback when Beatport has nothing (release, date and
label only — never genre/BPM/key), and is separately rate-limited to 1 req/s.

Discogs, when `DISCOGS_TOKEN` is set, is tried after MusicBrainz for whatever is
still missing. Their limit is 60 requests/minute — a moving average over 60
seconds, per source IP — and is paced to match, with backoff on `429`. A
descriptive `User-Agent` is mandatory there; generic agents are blocked.

Discogs matches pass three gates: artist agreement, title equality after
cleaning, and the file's audio length against the release tracklist. All three
exist because a looser search returned real wrong answers — an indie rock track
for a techno edit, a record *label* for an artist, and an instrumental accepted
for its own original. Genres are only taken from releases Discogs files as
`Electronic`, because Discogs describes the physical release and a digital track
can inherit the genre of the vinyl it appeared on.

## Development

```bash
blood check                                # typecheck, ownership, and effects
blood lint                                 # soundness and style lints
blood test                                 # unit, fixture, and parity tests
blood build -o dist/beatport-collector     # standalone native binary
```

`fixtures/discogs/*.json` are golden fixtures captured from the live Discogs API
and verified directly by `src/core_tests.blood`.

See [docs/adr/0001-blood-language-migration.md](docs/adr/0001-blood-language-migration.md)
for the Blood architecture, pure-Blood audio tagger, and migration caveats.

### What CI enforces

`master` requires a PR and the green `Blood check, lint, test & build` check
(`.github/workflows/ci.yml`), which runs:

1. `blood check`
2. `blood lint`
3. `blood test`
4. `blood build -o dist/beatport-collector`

### Layout

Dependencies flow one way, top to bottom. `matching.blood` has no I/O at all,
which is what lets the in-memory and SQLite matchers share one implementation of
the text rules without importing each other.

```
src/
  main.blood         host capabilities + AWS-LC TLS wiring
  cli.blood          argv parsing, per-command handlers, progress output
  config.blood       constants, URLs, `.env` loading (`config.dotenv`)
  paths.blood        Windows <-> WSL <-> file:// URI conversion, drive guard
  csv_io.blood       RFC 4180 CSV reading/writing (`csv`)
  types.blood        structs for API payloads and CSV rows
  http_client.blood  transport: bearer auth, backoff, artwork fetch
  session.blood      OAuth login against Beatport API v4
  api.blood          purchase-history and cart paging (tracks + releases)
  catalog_api.blood  catalog search + track details + oldest/duration/title gates
  musicbrainz.blood  fallback lookups when Beatport has nothing (no key)
  discogs.blood      second fallback, adds genre (needs DISCOGS_TOKEN)
  matching.blood     pure text normalisation + the purchase-row query model
  catalog.blood      SQLite catalog (`bsqlite`), 13 strategies in SQL
  scanner.blood      in-memory index, 13 strategies in Blood, scan drivers
  playlist.blood     .m3u + Rekordbox XML
  audio_tags.blood   pure-Blood MP3/WAV/AIFF/FLAC/M4A tag & duration engine
  backends.blood     tag container adapters (ID3 / Vorbis / MP4) & junk checks
  tagger.blood       plan -> temp copy -> verify -> atomic replace
  enrich.blood       search waterfall, per-file enrichment
  batch_runner.blood resumable batch/apply orchestration, cache, circuit breaker
  *_tests.blood      unit, fixture, and parity tests
```

## Troubleshooting

**"verify failed, original untouched"** — the write would have lost an existing
tag or cover, so it was refused. The file is unchanged. This is deliberate; look
at the file's existing tags before forcing it.

**A run stopped early** — too many consecutive failures. Check your `.env`
credentials and that the API is reachable, then rerun the same command.

**A file is skipped as `no-match` or `ambiguous`** — Beatport has no confident
match (bootleg reuploads, delisted tracks). These need a human or a better
filename; retrying will not help. Delisted tracks return `403`.

**Nothing changed after a run** — reload information from files in foobar and
Explorer; both cache tags in memory.

## Future idea: ID3v2 purchase-date tagging

Writing the purchase date directly into each file's tags would make the data
portable — it stays with the file regardless of where it's played. A user-defined
`TXXX` frame would do it, purely additively. Caveats: not all players display
`TXXX` frames, re-downloaded files lose the tag, and it would need per-container
handling (Vorbis for FLAC, atoms for M4A).

## License

Private project — no licence granted.
