---
id: T13
title: Enrichment
mode: agent
status: done
features: [I3]
depends: [T11]
branch: t13-enrichment
---

# T13 Enrichment

## Goal
Every stored event carries its country, device, browser, OS, source and UTM tags. Ingest looks the country up from the IP in the DB-IP file before it discards the IP. The writer derives the rest from the user agent, the referrer and the URL. A site owner can then see where visitors come from and what they use, once the dashboard reads these columns.

## Context to read
- `docs/architecture/write-path.md`: "What `ingest` does per request" (steps 5-7), "What `writer` does per batch" (steps 2-3)
- `docs/architecture/data-model.md`: "ClickHouse (events)"; `docs/architecture/decisions.md` rows 4 (where enrichment happens), 14 (geo lookup), 47 and 48 (hand-written rules, parent-domain match)
- `docs/architecture/privacy.md`: "What is stored where"
- `docs/conventions.md` sections 2, 5 (the stream entry, "An unknown country is `ZZ`"), 6.3, 6.5, 7.2, 7.6
- Patterns, under `apps/backend/`: `src/mieru/ingest/bots.py` (rules as code, a parent-domain loop), `src/mieru/ingest/tracker.py` and `app.py` (a file loaded at startup through `asyncio.to_thread`, a warning when missing), `src/mieru/writer/enrich.py` (`to_row`)

## Scope
- **In:** the country lookup in ingest; the user-agent, source and UTM steps in the writer; a script that downloads the DB-IP file; the file in the image, checked in CI.
- **Out:** first-touch attributes from the session record (T14: until then each event gets the source of its own referrer, so page 2 of a multi-page visit is `Direct`); the "IP Geolocation by DB-IP" credit on the dashboard (T22, added to its row); versions of browsers and OS; city; mapping UTM spellings (`hn`, `HN`) to one source; cleaning the stored `referrer` (browsers send only the origin across sites by default).
- **Changed on purpose:** `tests/unit/writer/test_enrich.py::test_no_session_and_no_enrichment_yet` pinned T08's empty enrichment columns; it becomes `test_no_session_yet`, which keeps the session half. The contract test's expected row gets the enrichment. The pipeline test posts from an IP the test database maps, and checks the country there instead of `ZZ`.
- **Files allowed to change:**
  - `apps/backend/src/mieru/ingest/`: new `geo.py`; changed `pipeline.py`, `routes.py`, `app.py`
  - `apps/backend/src/mieru/writer/`: new `useragent.py`, `sources.py`; changed `enrich.py`
  - `apps/backend/pyproject.toml`, `apps/backend/uv.lock`, `apps/backend/Dockerfile`, `.dockerignore`, `.github/workflows/ci.yml`, `.env.example` (the `GEOIP_DB_PATH` comment), new `ops/fetch-geoip.sh`
  - Tests, under `apps/backend/tests/`: new `unit/ingest/test_geo.py`, `unit/writer/test_useragent.py`, `unit/writer/test_sources.py`; in `unit/writer/test_enrich.py` the one replaced test and new tests; in `unit/ingest/test_pipeline.py` the `run` helper and new tests; `unit/contracts/test_stream_entry.py`; new tests in `integration/ingest/test_event.py`; `integration/conftest.py`, `factories.py`, `e2e/test_pipeline.py`
  - Docs: `docs/architecture/{write-path,data-model,decisions,observability}.md`, `docs/conventions.md` (sections 1, 5, 6.3, 6.5), `ops/README.md`, `README.md`, `CLAUDE.md` ("Commands", "Working on a task")
  - Workflow, added in run 1 at the developer's request: `.claude/skills/task/SKILL.md`, `.claude/skills/task/spec-template.md`, `.claude/skills/status/SKILL.md` (the human-mode `build` line), `docs/workflow.md` (sections 3, 4, 5, 6, 10)

## Interfaces
- **Dependencies:** `maxminddb>=3.3.0` (Apache-2.0, reads MMDB files with a C extension); dev `mmdb-writer>=0.2.7` (MIT, writes the small test databases; it pulls `netaddr`, which has no type hints, so mypy gets an `ignore_missing_imports` override for `netaddr`).
- **`mieru.ingest.geo`:**
  - `UNKNOWN_COUNTRY = "ZZ"` moves here from `pipeline.py`.
  - `Geo(reader: maxminddb.Reader | None = None)`. `country(ip: str) -> str` gives the record's `country.iso_code`. An IPv4-mapped IPv6 address (`::ffff:198.51.100.7`) is looked up as IPv4. It gives `ZZ` when there is no reader, the string isn't an IP address, the address has no record, or the code isn't two letters `A-Z`. It never raises and never logs. `build_date -> date | None` is the file's build day (UTC, from `metadata().build_epoch`). `close()` closes the reader.
  - `open_geo(path: Path) -> Geo` opens the file with `MODE_MMAP_EXT`: memory-mapped and read by the C extension, about 3 µs a lookup. A missing file raises `FileNotFoundError`, a file that isn't a database raises `maxminddb.InvalidDatabaseError`.
- **`mieru.ingest.pipeline.process`** gains a keyword `geo: Geo`. It sets `cc=geo.country(ip)` after the salt check, so only kept events pay for the lookup. No other change to the order or the drops.
- **App and routes:** the lifespan opens `settings.geoip_db_path` (exists; default `data/dbip-country-lite.mmdb`, relative to the working directory: `apps/backend` locally, `/app` in the image) through `asyncio.to_thread`, as `state.geo`, closed on the way out. On `OSError`, `ValueError` or `InvalidDatabaseError` it logs a warning `geoip_unavailable` (`path`, `error_type`), uses `Geo()`, and serves: events don't need the country. `startup_complete` gains `geoip`: the build date as `YYYY-MM-DD`, or null. `event()` passes `state.geo`.
- **`mieru.writer.useragent`** (pure): `UserAgent(browser: str, os: str, device: Literal["desktop", "mobile", "tablet"])`, a frozen dataclass; `parse_user_agent(user_agent: str) -> UserAgent`. Ordered, case-sensitive token rules; the first match wins. No cache: the rules take microseconds, and a cache would keep raw user agents in the writer's memory.
  - Browser: `Edg/` `EdgA/` `EdgiOS/` `Edge/` Edge; `OPR/` `OPiOS/` `Opera` Opera; `SamsungBrowser/` Samsung Internet; `YaBrowser/` Yandex Browser; `Vivaldi/` Vivaldi; `FBAN/` `FBAV/` `FB_IAB/` Facebook; `Instagram` Instagram; `Firefox/` `FxiOS/` Firefox; `Chrome/` `CriOS/` Chrome; `Safari/`, or `iPhone`/`iPad`/`iPod` with `AppleWebKit/`, Safari; else `Other`.
  - OS: `Windows` Windows; `iPhone` `iPad` `iPod` iOS; `Macintosh` `Mac OS X` macOS; `Android` Android; `CrOS` ChromeOS; `Linux` Linux; else `Other`.
  - Device: `iPad` `Tablet` `Kindle` `Silk/`, or `Android` without `Mobi`, tablet; `Mobi` `iPhone` `iPod` `Opera Mini` mobile; else desktop.
- **`mieru.writer.sources`** (pure): `Source(source, utm_source, utm_medium, utm_campaign)`, a frozen dataclass of `str`; `classify_source(url: str, referrer: str) -> Source`; `DIRECT = "Direct"`; `KNOWN_SOURCES: dict[str, str]`.
  - UTM tags: the first `utm_source`, `utm_medium` and `utm_campaign` in the URL's query (`parse_qs`, so `+` and `%20` are spaces), stripped of spaces; `""` when absent or when the URL doesn't parse.
  - Source: a non-empty `utm_source`, as written. Else the referrer's host, lowercased, without one leading `www.`. No host (empty, not a URL) is `Direct`, and so is the page's own host, compared without `www.` too. A host that is a key of `KNOWN_SOURCES`, or has a parent domain that is one, gets its name; a host that is `google.<tld>`, `google.co.<cc>` or `google.com.<cc>`, or a subdomain of one, is `Google`; any other host is the source itself (`news.example`).
  - `KNOWN_SOURCES` holds at least: Bing (`bing.com`), DuckDuckGo, Yahoo (`yahoo.com`, `yahoo.co.jp`), Yandex (`yandex.ru`, `yandex.com`, `ya.ru`), Baidu, Ecosia, Brave Search (`search.brave.com`), Facebook (`facebook.com`, `fb.com`, `fb.me`), Instagram, X (`x.com`, `twitter.com`, `t.co`), LinkedIn (`linkedin.com`, `lnkd.in`), Reddit, Hacker News (`news.ycombinator.com`), YouTube (`youtube.com`, `youtu.be`), GitHub, Pinterest, TikTok, Telegram (`t.me`, `telegram.org`), ChatGPT (`chatgpt.com`, `chat.openai.com`), Perplexity (`perplexity.ai`), Wikipedia (`wikipedia.org`).
- **`to_row`** fills `source`, `utm_*`, `device`, `browser` and `os` from those two; `country` stays the entry's `cc`, `referrer` the raw `r`. The session columns stay as T08 left them. The stream entry doesn't change.
- **`ops/fetch-geoip.sh [out]`** (bash, `curl`, `gunzip`; out defaults to `apps/backend/data/dbip-country-lite.mmdb`, beside the script's repo): downloads `https://download.db-ip.com/free/dbip-country-lite-<YYYY-MM>.mmdb.gz` for the current UTC month, or the month before when that isn't out yet. It checks the result is an MMDB file over 1 MB, moves it into place only then, and prints the URL and the size. Any failure exits 1 and leaves an old file as it was.
- **Image:** CI runs the script before each image build (jobs `image` and `publish`). The runtime stage copies the file to `/app/data/dbip-country-lite.mmdb`, and `.dockerignore` lets that one file in. A build without the file fails. A smoke step opens it with `open_geo` and expects a two-letter code other than `ZZ` for `8.8.8.8`. The data is as fresh as the last image: every merge, and at least the monthly Dependabot PR.
- **Test helpers:** `make_geoip_db(path, networks: Mapping[str, str]) -> Path` in `tests/factories.py` writes an IPv6 database with IPv4 inside, each CIDR mapped to `{"country": {"iso_code": code}}`. A session fixture `geoip_db` in `tests/integration/conftest.py` maps `198.51.100.0/24` to `NL` and `2001:db8::/32` to `DE` (documentation ranges); the `settings` fixture points `geoip_db_path` at it. `203.0.113.0/24`, used by the privacy probe and the existing tests, stays unmapped, so they keep `ZZ`.
- **Logs** hold no IP, user agent or referrer. No new settings.

## Acceptance criteria
1. `Geo.country` gives the mapped code for an IPv4, an IPv6 and an IPv4-mapped IPv6 address, and `ZZ` for an unmapped, private or loopback address, a string that isn't an IP, a record with a missing or malformed code, and a `Geo()` with no file. `open_geo` raises for a missing file and for a file that isn't a database; `build_date` is the file's build day. (auto: `uv run --directory apps/backend pytest tests/unit/ingest/test_geo.py`)
2. Through the app, an event with `X-Real-IP: 198.51.100.7` reaches the stream with `cc` `NL`, and `2001:db8::1` with `DE`; a bot or an unknown site is still dropped. With `geoip_db_path` pointing at a missing file, ingest starts, logs `geoip_unavailable` with `path` and `error_type`, and the event has `ZZ`. `startup_complete` holds `geoip`. (auto: `uv run --directory apps/backend pytest tests/unit/ingest tests/integration/ingest -k country`)
3. `parse_user_agent` maps real user agents as the rules say: desktop Chrome, Firefox, Safari and Edge on Windows, macOS and Linux; Chrome OS; iPhone Safari, Chrome (`CriOS`) and Firefox (`FxiOS`); iPad Safari; Android Chrome on a phone and on a tablet; Firefox on an Android tablet; Samsung Internet; Opera; Yandex Browser; the Facebook and Instagram in-app browsers; an unknown agent (`MieruTest/1.0`) is `Other`, `Other`, desktop. (auto: `uv run --directory apps/backend pytest tests/unit/writer/test_useragent.py`)
4. `classify_source` reads the three UTM tags (encoded, repeated, empty, missing, a URL that doesn't parse), prefers `utm_source` to the referrer, names known hosts and their subdomains (`l.facebook.com`, `www.google.co.uk`, `en.wikipedia.org`), keeps an unknown host without `www.`, and gives `Direct` for no referrer, a referrer that isn't a URL, and the page's own host. Any URL and referrer give a `Source` without raising. (auto: `uv run --directory apps/backend pytest tests/unit/writer/test_sources.py`)
5. `to_row` fills every enrichment column from the entry, the row holds no user agent, and the contract test's row from the real ingest code carries the country, the UTM source and the parsed user agent. (auto: `uv run --directory apps/backend pytest tests/unit/writer/test_enrich.py tests/unit/contracts`)
6. The pipeline test's rows in ClickHouse have country `NL`, browser Chrome, OS macOS, device desktop and source `news.example`. (auto: `uv run --directory apps/backend pytest -m e2e`)
7. `ops/fetch-geoip.sh` downloads a file that `open_geo` opens, with a two-letter code for `8.8.8.8`, and the image built after it holds the file and passes the smoke step. (auto: the "Proof of done" commands)
8. Against the local app with the real file, a browser event from a public IP lands in ClickHouse with its country, device, browser, OS, source and UTM tags. (human: `ops/fetch-geoip.sh`; ingest shows `startup_complete` with `geoip`; an iPhone Safari `curl` with `X-Real-IP: 8.8.8.8`, `utm_source=newsletter&utm_medium=email` and a Google referrer gets `202` and `cc` `US` in `XRANGE events`; after the writer, the row reads `US mobile Safari iOS newsletter newsletter email`; the same post without `utm_source` gives source `Google`; with the file renamed, ingest warns `geoip_unavailable` and new events get `ZZ`)

## Tests to write
Test names in `test_geo.py` and the ingest country tests contain `country`, for the feature check.
- `tests/unit/ingest/test_geo.py` (1): lookups on a `make_geoip_db` file in `tmp_path`, `Geo()`, `open_geo` errors, `build_date`
- `tests/unit/ingest/test_pipeline.py` (2): `run` passes `Geo()` by default; new tests: the entry's `cc` comes from `geo`, a dropped event's result is unchanged
- `tests/integration/ingest/test_event.py` (2): the IPv4 and IPv6 country through the app; a missing file through `create_app(settings.model_copy(update=...))` with `capture_logs`
- `tests/unit/writer/test_useragent.py` (3): parametrized real user-agent strings
- `tests/unit/writer/test_sources.py` (4): parametrized UTM and referrer cases; a hypothesis test that any input gives a `Source`
- `tests/unit/writer/test_enrich.py` (5): `test_no_session_yet`; new `test_enrich_*` tests for each column group
- `tests/unit/contracts/test_stream_entry.py` (5): `geo` from a `make_geoip_db` file; the expected row's enrichment
- `tests/e2e/test_pipeline.py` (6): the IP in `198.51.100.0/24`, the enrichment columns in the `SELECT`

## Proof of done
From the repo root. The smoke check, as CI runs it in the image (`$SMOKE` below): `from pathlib import Path; from mieru.ingest.geo import open_geo; c = open_geo(Path('data/dbip-country-lite.mmdb')).country('8.8.8.8'); assert len(c) == 2 and c != 'ZZ', c; print(c)`.
- `ops/fetch-geoip.sh && (cd apps/backend && uv run python -c "$SMOKE")`: the URL and the size, then a code (`US`).
- `ops/fetch-geoip.sh /nonexistent/dir/x.mmdb; echo $?`: an error and `1`.
- `docker build -f apps/backend/Dockerfile -t mieru-app:t13 . && docker run --rm mieru-app:t13 python -c "$SMOKE"`: exit 0, and the code.

## Notes
- Build, 2026-11-28: the dependencies and the mypy override for `netaddr` went in before the tests, so the test helpers import `mmdb_writer` and the tests fail on the missing behaviour, not on a missing package.
- Tests (`test-writer`): every new test failed on the missing modules, the missing `geo=` keyword, or an assertion. Readings it fixed: `process`'s `geo` has no default, so `run_as` in `test_pipeline.py` passes `Geo()` too (one call changed); the contract test uses a mapped IP and a real iPhone Safari string instead of the privacy probe's values, so both sides' enrichment shows in its row; `build_date` is a property.
- Built: `geo.py`, `useragent.py`, `sources.py`, the wiring, the fetch script, the image and CI steps, and the docs. `pytest` 561 passed, e2e 1 passed, ruff, format and mypy clean. The fetch script got the 2026-11 file (8,515,063 bytes); the image built from it answers `US` for `8.8.8.8`, so the C extension loads on Linux.
- `Geo.country` passes an `ipaddress` object to the reader and catches `ValueError`, which covers a string that isn't an address, a scoped IPv6 address, and a lookup after `close()`.
- Review fix (must-fix): it now catches `maxminddb.InvalidDatabaseError` too. A file whose metadata reads but whose search tree is corrupt opens fine, and then each lookup raised an error naming the IP: a `500`, and the IP in the traceback log. Test: `test_country_of_a_file_with_a_corrupt_search_tree_is_zz`. `pytest` 562 passed, e2e 1 passed, ruff, format and mypy clean.
- Workflow change, 2026-11-28, the developer's choice after the build: an agent-mode task ends run 1 with a private lab over Claude's code in `docs/learn/`: the app, a data pane, a shell, Bruno and the SQL client running, a scenario per guarantee with a request, logs, a temporary `print`, `redis-cli` and `SELECT`, all proven on a stand. Specs drop "Test it yourself" and "Where to debug": the spec is for the agents and the record, and the lab is the developer's. The same day the developer cut the lab short (no code map, no `breakpoint()`) and asked for human-mode tutorials to take its shape too, plus the code they type. It goes in T13's commit, also the developer's choice, so this spec loses both sections, and criterion 8 carries its steps.

## Review
**Reviewer, 2026-11-28:** 1 must-fix, 0 should-fix, 6 nits.
1. [must-fix, fixed] `apps/backend/src/mieru/ingest/geo.py:44`: `country` caught only `ValueError`, so a file corrupt past its metadata raised `InvalidDatabaseError` with the IP in its message, which reached the log of a `500`. Now caught; test `test_country_of_a_file_with_a_corrupt_search_tree_is_zz`.
2. [nit, left] `apps/backend/src/mieru/ingest/app.py:62`: the comment says the two tasks stop first on the way out; `geo.close` (line 72) now runs before them, as its own comment says.
3. [nit, left] `apps/backend/src/mieru/ingest/app.py:73`: `build_date` runs outside `load_geo`'s fallback, so a file with an out-of-range `build_epoch` would stop the startup instead of giving `ZZ`.
4. [nit, left] `apps/backend/Dockerfile:47`: `COPY` keeps the file's mode; a file placed by hand with mode 600 is unreadable for uid 10001. Fix: `COPY --chmod=644`.
5. [nit, left] `ops/fetch-geoip.sh:57`: an `<out>` that is a directory gets the file inside it under its temporary name, with exit 0.
6. [nit, left] `ops/fetch-geoip.sh:47`: any curl failure (DNS, timeout) prints "no file for <month>", and the line is printed for the second month too.
7. [nit, left] `docs/features.json` (I3): the check's `-k "country or enrich"` doesn't select `test_useragent.py` or `test_sources.py`; `test_enrich.py` covers the rules only through `to_row`. Fix: name those two files in the check.

**Lab, 2026-11-28** (proven on a stand; nothing changed in the code):
8. [nit, left] `apps/backend/src/mieru/ingest/app.py:90` (`load_geo`): a file whose first third is corrupt still opens, logs `geoip=2026-11-01` and no warning, and every country is `ZZ`. Only CI's smoke step catches it. Fix: after opening, look up a known address and warn `geoip_unavailable` on `ZZ`. `write-path.md` and `ops/README.md` now say which failures warn and which don't.
9. [info] DB-IP's file aliases `::ffff:0:0/96` to its IPv4 tree, so the IPv4-mapped unwrap in `Geo.country` changes nothing for it; it matters for files without the alias, such as the test files.
10. [info] After pdb has been used in the writer, Ctrl+C opens `(Pdb)` instead of stopping it; `c` then stops it cleanly. The short lab uses `print` instead, so it no longer arises there.

**Verifier, 2026-11-28: NEED_HUMAN.** 1 pass (42 passed) · 2 pass (55) · 3 pass (34) · 4 pass (103) · 5 pass (21) · 6 pass (e2e 1) · 7 pass (the 2026-11 file, `US` locally and in `mieru-app:t13`; `/nonexistent/dir` exits 1) · 8 human: in run 2 · `pytest` 562 passed, ruff, format and mypy exit 0 · I3 feature check exit 0 (68 passed) · Scope clean · Test integrity clean.

**Verifier, 2026-11-28 (run 2): DONE.** 1 pass (42 passed) · 2 pass (55) · 3 pass (34) · 4 pass (103) · 5 pass (21) · 6 pass (e2e 1) · 7 pass (the 2026-11 file, 8,515,063 bytes; `US` locally and in `mieru-app:t13`; `/nonexistent/dir` exits 1) · 8 human: confirmed in run 2 · `pytest` 562 passed, ruff, format and mypy exit 0 · I3 feature check exit 0 (68 passed) · Scope clean · Test integrity clean.

**Done, 2026-11-28:** the developer followed the lab against the local app and confirmed criterion 8 with `/task T13`; final verdict DONE. I3 passes.
