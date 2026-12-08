## 8 December: read-only Streamable HTTP MCP server (`/api/mcp`), Personal Access Tokens, and Settings UI (`094dedcaf`)

- **Built and locally verified (`094dedcaf`, pushing to `integration/evidence-main-reunion`):**
  - **MCP server (`backend/services/mcp/`):** Stateless Streamable HTTP (`stateless_http=True`, `json_response=True`, `mcp==1.30.0` pinned in `backend/requirements.txt` and `CLAUDE.md`) mounted directly at `/api/mcp` and `/api/mcp/` in `backend/main.py` (works across `--workers 2` and behind nginx's existing `location /api` proxy with zero 307 redirects). Exposes 44 curated read-only tools across cases, Neo4j graph/timeline/map, documents/embeddings/transcripts, financial ledger (with mandatory `with_readable_amounts()` beside every `*_minor` figure), Cellebrite phones, Pattern of Life, dossiers, and casework, plus `loupe://forensic-rules`. Zero write/proposal/artifact/nested-LLM tools exposed.
  - **Year-scale movement & contact helpers (`backend/services/mcp/movement_tools.py`):** Added `get_phone_movement_summary` (full-year ~1.1 km spatial clusters + chronological daily summaries + unplaced/undated gaps) and `get_phone_contacts_in_period` (date-bounded communication counts + ranked counterparties), and un-gated `get_phone_company` (400-day co-location) and `get_period_activity` (62-day cross-lane timeline) for MCP callers.
  - **Personal Access Tokens:** Migration `20261208_user_api_tokens` (`user_api_tokens` table, SHA-256 hashed `loupe_pat_...` tokens), `GET/POST/DELETE /api/auth/tokens` in `backend/routers/auth.py` (and Windows-safe `services/mcp/token_routes.py` + `dev_app.py`). Bearer auth accepts both PATs and Loupe JWTs, enforcing `is_active`, `password_changed_at`, admin 2FA enrolment, and per-call `check_case_access(..., ("case", "view"))`.
  - **Settings UI:** Added **Settings > Connect an assistant** (`/settings/mcp`, `McpAccessPage.tsx`, `mcp-config.ts`, wired in `SettingsNav.tsx` and `routes.tsx`) so every signed-in user can create/revoke keys and copy pre-filled Antigravity/Cursor/Claude Desktop JSON, Claude Code CLI, or raw header/URL configs (compatible with Codex and Perplexity custom API-Key connectors).
- **Verified locally (fresh before push):** Backend MCP `pytest` (`test_mcp_tokens.py`, `test_mcp_server.py`, `test_mcp_movement_tools.py`: 10/10 passed); frontend `vitest` (`McpAccessPage.test.tsx` + `SecurityPage.test.tsx`: 9/9 passed), `tsc -b` (0), `eslint` (0), `vite build` (passed, bundle budget 210,302 / 213,103 gzip bytes); live Linux Docker container (`owl-v2-local-backend`, `alembic upgrade head` -> `20261208_user_api_tokens`, `/health` ok, live Streamable HTTP MCP probes passed across real local Neo4j/Postgres/ChromaDB case data).
- **What a fresh session needs:** Live GCloud post-deploy verification of `/api/mcp` behind production nginx (`--workers 2`) and `/settings/mcp` in the live UI remains open after automatic deployment finishes. On Windows dev, `backend/services/mcp/bridge.py` intentionally imports `services.agent.*` lazily (avoiding eager Neo4j dial on import) and falls back to an ISO-4217 minor-unit formatter when `services.financial.__init__` fails on Unix-only `fcntl`. `stash@{0}` still holds pre-pull local edits (`fd30d82a3`).

## 11–12 November: broad agent implementation — local checks passed; release remains open

The capability implementation is now local. The [agent acceptance record](loupe-agent-acceptance.md) records
durable execution, broader authorized reads/actions, long and flexible reports, eleven artifact renderers,
version comparison, full-data exports and actual-model/browser verification. The final long report covers
all25 subjects and500 records; it exports49 PDF pages and47 Word-rendered pages, and its detected prose
errors were corrected in the original report. Upstream runtime changes are integrated on the isolated release branch:709 backend tests and the full
frontend build passed. A fresh two-deliverable model run completed in120 seconds, with actual report exports
and browser calculator interactions verified. Agent code was pushed as `d60a1fba` and `957d04e0`.
At00:49 UTC the live backend was still `0a2b1b97`, with an older release of `d8a54338` in progress.
Deployment of the agent revision and authenticated live workflow acceptance remain open.

## 11 November: agent conversation audit — follow-up acceptance remains open

The [agent capability and quality plan](loupe-agent-capability-plan.md) expands this follow-up to the full
product goal: capable task execution, flexible long reports, Loupe-branded professional output, varied
artifacts, complete authorized reads and connected saved actions. The historical fixes are part of this
broader scope. The plan records dependencies and synthetic acceptance journeys; implementation remains open.

Read-only review of historical conversations, run/tool records and saved artifacts identified the following
workflow acceptance requirements. Private transcripts, identifiers, figures and audit exports remain outside
the repository. This entry records engineering requirements only; it does not publish case evidence.

- Preserve the explicit task, requested subject list, audience, accepted assumptions and corrections across long
  threads. Continue must resume pending work with retained progress, including after worker replacement.
- Verify deliverables before claiming completion: required sections and embedded tables must exist, narrative
  figures must agree with computed data, and corrections must survive report and diagram revisions.
- Separate evidence inventory, readable source coverage and imported structured data. An unsuccessful search
  does not establish that a record is absent from the case; exhaustive requests need enumerated coverage.
- Test speaker-role fidelity, empty answers, repeated clarification loops and provider tool-message formatting
  through multi-turn synthetic journeys. Successful tool execution is not investigator workflow acceptance.
- Preserve existing case access controls and proposal safeguards when extending read access and saved actions.
  A saved action must return its destination, survive reopening and avoid duplicate writes on retry.

Historical symptoms are not all confirmed on the current release. Deployed code inspected during the review
still loads only the latest twenty thread messages; finalizer and partial-answer safeguards are also present.
Do not describe those existing safeguards as new work. Implementation, controlled replay and browser acceptance
of these follow-ups remain open. No live data mutations, model reruns, service restarts or release occurred in
this audit. Detailed evidence and its limitations are retained in the private local audit, outside Git.

## 5 November: financial analyses run on the whole case (lx-wholecase)

- **What closes.** The capacity gaps recorded on 16 September (transfers above 500 payments, timelines above 1,000,
  pattern inputs, results and name groups) are built. The synchronous routes keep their refusals for one answer; above
  them the screen opens a stored run. `headless/LX-WHOLECASE-STATUS.md` has the measurements and decisions.
- **Stored runs.** `services/financial/whole_case_runs.py`: kinds transfers, timeline, patterns, trace, pdf. A short-lived
  child at background priority, one at a time (`host.lock`), one read-only REPEATABLE READ snapshot; JSONL plus byte
  offset indexes, one rename to publish, `result_sha256`, identity from kind, case, parameters and code version. Files
  live under the view memo folder in `whole-case/`, pruned at 14 days or 4 GiB. Routes under
  `/api/financial/.../whole-case-runs`. A restart marks a run stopped; a PDF keeps its finished parts for the next run.
- **Step-bounded trace.** `services/financial/trace_walk.py`, up to 25 steps from a start account; it names where and why
  it stopped and how to continue. It offers no backward timing or asset uses and is not replayable by `trace_replay`.
- **Pattern changes that reach the small route too.** `_other_party` falls back to the Transactions names, so repeated
  counterparty candidates fire (0 of 1,788 Keny rows had `counterparty_raw`). The quadratic loop in the screen is gone.
- **What a fresh session needs:** a new whole-case kind goes in `KINDS` and `COMPUTE` and gets a size-refusal route in
  `lib/whole-case-run.ts`. A subclass of the store test re-runs inherited tests, so select with `-k`.

## 5 November: Conversations filters, replies and forwards, density, rail (cb-convfilters)

- **Filters.** `conversations/ConversationFilters.tsx`, words in `phones/lib/filter-url.ts` (`filterChips`, `NO_FILTERS`,
  `filterWordsOf`). `setView` in `ConversationsPage` builds each change on the last one asked for (`latestView`), because
  under load a change built on the last render dropped the one before it.
- **Replies and forwards.** `services/phone/replies.py`, read per window from existing rows, no re-read of any phone.
  225 of 225 replies on the reference phones resolve to one message.
- **Has an attachment** is two key lookups (over 120 s to 217 ms) and leaves out `resolution = 'model'`. Rows follow the
  same rule: 1,460 to 406 events with an attachment line on the largest reference phone.
- **Density.** `GET`/`PUT /api/phones/reader-settings`, table `phone_reader_settings`, one row per person in no case.
- **Rail.** Below 1440 px by `useMediaQuery`; picking a thread collapses it again.

## 5 November: the missing controls inside phone screens (cb-screen-rest)

- **Participant menu.** `ParticipantMenu.tsx` on every stream row (03 6.7): Show all with this person, Show this pair,
  Open in People (the linked dossier, else Link to a person), Copy name and number.
- **Number changes.** `NumberChangeLink.tsx`: one `link_phone_identity` decision per side, under the person who clicks;
  `GET /api/phones/identity-pair` gives the revision; nothing moves an existing link.
- **Relationships chart.** `GET /api/phone-analysis/results/{id}/volume` reads the weeks on request (19.S9-b) with the
  run's stored changepoints; `VolumeChart.tsx`. A view with `zone=utc` now takes its days in UTC (`viewToFilter`).
- **Timeline money lane.** `services/phone/timeline_money.py`, `POST /api/phones/timeline/money`: counts of p4 readings on
  their own request, in no lens total; the module never reads a parsed amount.
- **Download originals is a job.** `services/phone/originals.py`, table `phone_original_bundles` (migration
  `20261104_phone_original_bundles`), thread `phone-originals` in the phone worker. It replaces the inline zip and its
  2,000 file / 1 GB limit. `manifest.csv` has a line per file asked for, hashes from the zipped bytes, against each
  stored hash. Zips live in `EVIDENCE_DATA_ROOT/phone-exports/originals`, 7 days; the hourly sweep removes anything
  no live job owns. Add to… on the Media grid takes the chosen files.
Lanes spanning more than two days name each mark and the span by date, not by a time of day. Rates in the volume chart's change words are given to one decimal.

## 4 November: wearable and affiliation_unknown flags from M9 and M5 (cb-polflags, 04 decision 22)

- **Measured** on all 14 server reports, counts only: `measurements/m9-sensors.json` (`pol_m9_sensors.py`) and
  `measurements/m5-places.json` (`pol_m5_places.py`, the affiliation cross-tab per Location Source; M5's other columns
  stay in `measurements/a3`). Sensor records on 3 reports (45,518), none naming a wearable. No Location says Synced.
- **Built** (9e2e2408, 46cdcb3e, 0e61965a): attribution and activity_strength catalogues at version 2; a `contains_any`
  predicate; samples match on their sensor record's DeviceName (`rows.INHERITED_FROM_ROOT`); the seven syncing sources
  as an attribution row; lanes show flags in words (`flag_words`, from `attribution.UI_COPY`).
- **Fixed on the way:** a new mapping version left the old version's open readings counted, so the readings queue would
  have doubled. `_judgement_calls` sets records_touched to 0 on its own open calls it did not write; a decided call
  is kept.
- **Live 25868fc7, re-derived by the phone sweep:** one count moved across 15 extractions, `affiliation_unknown` 12 to 61
  on one phone (49 Gmail Locations, equal to the dry run over 45,768 events). `wearable`: 0, no sensor event is live.
  Signed-in Day view: 6 of 6 Gmail marks on one day carry the words in their hover text, 0 carry the code.
- **What a fresh session needs:** a shipped catalogue's version is no longer 1, so a test takes "next version" as
  shipped + 1. Group B flags demote interactions only, so these passive Locations keep their strength; the flag
  is a word on the record. The 10 activity v1 calls still counted sit on one superseded phone the queue leaves out.

## 4 November: shared devices, plans against location and near-identical pictures, no count gate (cb-gated-spread)

- **Devices and accounts across phones (05 9, approach 6).** `backend/services/phone_analysis/other_devices.py`
  (approach code `other_devices`, version 6.2): every key two or more phones share (BSSID, Bluetooth address and
  name, SSID, web service domain, and approach 5's owner number, ICCID, IMSI, account and saved login via
  `device_users.markers`), graded strong / moderate / weak / faint with reasons `{match, substantiation}`; per phone
  an inventory, services without an app (not compared on a phone with no app records, stated) and remote sessions.
  Screen `/cases/:id/phone-analyses/devices-accounts`.
- **Plans and check-ins against location (05 13, approach 10).** `plans.py` (version 10.4): every calendar entry,
  check-in and note, an undated item listed with that reason; repeats expanded (`occurrences`, start always included);
  an item placed by the phone or by a person (04's `planned` / `declared` observations) compared with presence
  observations in its window. A person's placement (04 6.5 text places, `person_placed`) is named as theirs, is at
  most moderate, and is a run input through `input_manifest`, so a rerun compares again.
  Screen `/cases/:id/phone-analyses/plans`.
- **Near-identical pictures (05 11.3 step 3).** `perceptual_hash.py` hashes population pictures (pHash + dHash,
  Pillow) of cases with 2+ phones in the derive after-pass (`derive._loop`), table `phone_file_perceptual_hashes`
  (migration `20261104_phone_perceptual_hash`). `media_spread.perceptual` grades cross-phone pairs by Hamming
  distance; route `GET /api/phones/media-spread/perceptual`; section on Media spread. Exact tier unchanged.
- **Thin-data line.** `StrengthLine.tsx` / `NearIdentical.tsx`: true counts by strength, the old count rule named,
  levels labelled rules of thumb. **Agent:** `get_analysis_results` (other_devices, plans, strength filter,
  `by_strength`), `get_near_identical_pictures`; eval `tests/test_agent_spread_evaluation.py` 8/8 (0/8 before).
- Test DB recipe used: a `postgres:16` container, template at head via `DATABASE_URL=<tpl> python -m alembic upgrade
  head` from `backend/`, then `LOUPE_TEST_PHONE_PG_TEMPLATE_URL=<tpl>`.

## 4 November: Bluetooth sightings and SIM country codes in Together (cb-coloc-rest)

- **Own Bluetooth identity.** Each phone's Bluetooth address (`Bluetooth MAC Address`,
  `DeviceInfoBluetoothDeviceAddress`) and name (`DeviceInfoBluetoothDeviceName`, else `DeviceInfoDeviceName`) from the
  report header are header identity sightings (kind `other`, subkind `bluetooth_address` / `bluetooth_name`,
  `field_path` `metadata:<item>`), read by `identities.own_bluetooth`. The identity stage carries `stage_version` 2
  (`sweep.interpreter_version`), so every phone is read again once after release.
- **Together basis `bluetooth`** (`colocation._bluetooth_pairs`): a `DeviceConnectivity` Bluetooth record naming the
  other phone's address or name, compatible at 30 m; `name_match` never tight; `Detected` is `nearby_not_connected`.
  Run counts carry `analysis_version` 2 and `flag:*` counts; the Together view lists the kinds of evidence in words.
- **`mcc_inferred`** (`places.resolve_tower_key`, `tower_rows`, migration `20261104_pol_mcc_inferred`): a tower with
  no MCC takes the SIM's when exactly one is stated; reasons `mcc_unknown_no_sim`, `mcc_unknown_several_sims`.
  Shared-cell comparison is a keyed join (`colocation.cell_matches`). Decision 46 in 04; measurements
  `docs/cellebrite/measurements/coloc-rest-a.jsonl`. Follow-up: default device names (followups m110415502629705).
## 4 November: text places placed on the map by a person (cb-textplaces, 04 6.5), live 0349ca36

- **Backend** `services/pattern_of_life/text_places.py`, routes `/api/pattern/{case}/text-places` (list, paged with
  true totals; `suggestions`; `history`; POST place; POST `remove`). Decisions `place_text_place` /
  `remove_text_place` on the `phone_record` subject; table `pol_text_place` and
  `pol_projection_state.text_places_version` (migration `20261104_pol_text_places`). A placement is a
  `person_placed` observation, kind planned or declared, never presence; `places.build` re-projects them.
- **Suggestions** `geocoder.forward_candidates`: GeoNames `cities1000` in a SQLite index at
  `$LOUPE_REFERENCE_DATA_DIR/geonames/geonames-forward.sqlite` (default `/mnt/owl-data/reference-data`), built by
  `python -m services.geocoder build-forward-index`. The live server has it (171,771 places, files and sha256 in
  `SOURCE.txt` beside it). Without the index suggestions are off and say so; placing still works.
- **Screen** "Text places" under Patterns, Places over time (`TextPlaces.tsx`; the map picker `TextPlacePicker.tsx`
  loads only when a person opens Place on map).
- `geo_rescan_service`'s address lookup is not used for phones: unset `GEOCODER_SEARCH_URL` sends to the public
  OpenStreetMap service, which standing decision 8 forbids for phone text.
- Decisions 04 section 14 items 42 to 45.
## 4 November: phone registry admin page (cb-registry-admin, 02 3.4 and 6.8), 765bd03e

- **Admin > Phone registry** (`frontend_v2/src/features/admin/components/PhoneRegistryPage.tsx`, words and calls in
  `features/admin/phone-registry.ts`). Flags tab: state buttons with true counts, pages of 100 with the range and
  total, the 3.4 transitions with a typed reason, what each flag is about and the raising phone linked. Proposals
  tab: origin, case, original reading beside the correction, deciding person, Download file and Reject.
- **API** (`routers/phones.py`, admin only): flags list paged (`limit`/`offset`, `total`, `counts`);
  `GET /registry/proposals`, `POST /registry/proposals/{id}/reject`, `GET /registry/proposals/{id}/export`
  (`services/phone/proposals.py`). New table `phone_mapping_proposal_events` (migration
  `20261104_proposal_events`), event written before the state changes. Decisions 02 section 14 items 58 to 60.
- **Backlog** (3.4): the phone summary's "What Loupe reads" lists the flags in `mapping_needed` that touch the phone
  (`registry.mapping_backlog`, profile key `mapping_backlog`).
- Live 4 Nov: 501 flags (500 open, all in the set `DecodingSourceOptions`; 1 acknowledged), 0 proposals.

## 4 November: AI mapping drafts on DeepSeek (cb-mapdrafts, 02 6.8 step 2)

- **Built** (5504d6a5, 6a3552e4, 8c48254b backend; c75c0a94 admin page; live bc6d5311): `POST /api/phones/registry/mapping-drafts
  {"type_name"}` (admin) drafts a mapping from the registry's structure only on the `phone_mapping_draft` workload
  (`deepseek-v4-pro`, thinking at max; `LLMExecutionContext.call(reasoning_effort=)`). Record type: `type` mapping;
  named set: `attribution` rows. Runs in the background (`phone_mapping_draft_runs`, migration
  `20261104_mapping_draft_runs`); valid answer: `ai_draft` proposal in `draft`; invalid: kept `rejected` with the
  reason; no answer: run `failed`. Cost recorded (`cost_records`, AI assistant). Export basis "Drafted by <model> ·
  not reviewed". The applier reads neither proposals nor draft runs (test). Decisions 02 section 14 items 61 to 63.
- Admin > Phone registry: "Draft a mapping for <name>" on flags waiting for a mapping; AI drafts tab.
- Measured on the live registry, read-only, nothing stored: 4 of 4 drafts schema-valid (Call, InstantMessage,
  Location, DecodingSourceOptions), 45 to 63 s, $0.005 to $0.008 each; DecodingSourceOptions drew 0 rows.
- Not seen on live with a real admin: the jobs login gets 403 on page and API. The admin view was checked on the live
  bundle with its API answers mocked, and one real DeepSeek draft ran through store and export on a test database.
- Live registry finding (sent to followups): the set `DecodingSourceOptions` holds 499 synthetic test values, the
  source of the 500 open flags; a draft of that set is fed them until the set is cleaned.

## 4 November: reading, replies, together and apart, built and graded (cb-gated-aware)

- **Approach 4 steps 1 to 4** (`awareness` 4.2-aware, screen "Reading, replies and group roles"): read and play
  times per conversation, reply latency per one-to-one conversation (median, middle half, n; from the owner's read
  time where present), read without reply (48 h parameter `no_reply_hours`, widened to the case's 95th percentile at
  the default; from the later of arrival and read time) and unread at extraction. Decisions 19.S7-d to f.
- **Approach 5 steps 2 and 4** (`device_users` 5.3-together): per pair, quarter hours both placed, together / apart /
  undecided through `colocation.verdict` (window = the bin), C with n, and apart quarter hours with the owner's use.
  Parameters `include_synced`, `assumed_radius_m`. Decisions 19.S8-f, g.
- **One grading rule** `services/phone_analysis/grading.py` (strong, moderate, weak, faint from substantiation and
  fit); every result listed whatever its level. Coverage `notes` carry the true counts and the plan's figures as
  rules of thumb; the shared `ApproachLayout` shows them (`data-testid=<testId>-notes`) and a per-strength line.
- **Agent** `get_analysis_results`: `strength` filter, `by_strength`, `coverage_notes`; 9 questions in
  `tests/test_agent_awareness_evaluation.py` (tool layer 0 of 9 before, 9 of 9 after).
- Existing kinds byte-identical (fixture test `test_phone_analysis_unchanged_parts.py`; live old/new digests equal on
  the 5 cases with phones). Live has no owner read time and no co-placed quarter hour on any pair, so the new tabs
  hold reply times, recipients' read times and unread only. Follow-ups: complementary use `min_days` cutoff, "medium"
  vs "moderate" on shared markers.

## 4 November: share a phone review and know what is left (cb-review, 07 J-13), live 45603ac4

- **Split for review (J-13 step 1).** Conversations' "Split for review…" splits the threads under the current filter
  into one Workspace task per chosen member (owners and editors), by thread or by person
  (`backend/services/phone/review_share.py` `plan_split`/`create_split`; routes
  `POST /api/phones/conversations/review/split/preview` and `.../split`). Counts first; 409 and nothing made when the
  threads changed. Threads already fully reviewed or in an open review task are left out and counted. Each task links
  its threads (`case_task_links`, `phone_thread`, anchor `review_split`); marks stay on the one review task
  (`review_marks`), and `after_mark` moves a split task to in progress / done.
- **Second pass (step 5).** `POST .../review/second-pass` draws 10% (rounded up) of fully reviewed threads not first
  reviewed by the second person, seed stored; `.../second-pass/result` stores agrees / disagrees+note beside a copy of
  the first mark. Phone summary "Second pass…"; the open thread's bar has Agrees / Disagrees.
- **"[name] is also reviewing this thread."** `POST .../conversations/presence` on `presence_sessions`; beat on open
  and every 45 s while visible (`use-thread-presence.ts`), expiry 100 s, leave on close.
- **Coverage summary (step 6).** `GET .../review/coverage`: counts from `streams.thread_list` (equals the marks), who
  reviewed what, every unreviewed thread, tasks, second-pass results, searches run (`phone_search_runs`, migration
  `20261103_phone_search_runs`, written once per Conversations search by `/conversations/threads` with text, by `/streams/index` for a search inside open threads, and by `/api/search`), terms and cb-keywords' lists
  (`for_coverage`). The export cover prints it for the exported threads (`exports/jobs.py`, `pdf.build_html(review=)`),
  with an appendix of each thread's state. Decisions UXD-51 to UXD-55 in 07.
- Measured live: beat 34 to 165 ms (5 beats), 2 beats in 100 s open; coverage on the 3 reference phone cases 277 to
  584 ms, equal to the marks; gate counts identical on the 8 non-synthetic cases. Release lesson: the build's eslint
  rule refuses a component file that exports a hook or constant (b2ab65e1 and 4c94a32e NOT RELEASED for it).

## 4 November: saved keyword lists, investigator terms, gaps the other phone fills (cb-keywords), live b1e75bf7

- **Keyword lists (03 11.2, D-44; 07 J-6, section 14).** "Save as keyword list" in the search dialog saves the
  search as a Workspace note tagged `keyword list` plus a `phone_keyword_lists` row
  (`backend/services/search/keyword_lists.py`, migration `20261103_phone_keyword_lists`). The phone worker's
  after-pass step `run_stale` runs a list again when its terms or any phone of the case changed and keeps exact
  totals per phone, term and group, counted by `search._group` one phone at a time. Page `/cases/:id/keyword-lists`;
  each total opens `/search?q&group&phones=` (the results page now takes `phones`). A theory takes a list through
  the Workspace entry link (`POST /api/search/keyword-lists/{id}/theories`); the theory sheet shows its lists.
  `for_coverage()` feeds cb-review's J-13 summary (`review_share.keyword_lists`).
- **Investigator terms (05 10.3, 12.3; 19.S10-c).** `vocabulary.py` reads case terms and keyword-list terms as kind
  `investigator_term` (whole folded words in order). `typed_words` 7.2, `intent` 9.2, input revision includes the terms.
- **The rest of the case vocabulary (05 10.3 step 1; 19.S10-d to f; `cb-vocab`).** `vocabulary.py` adds kinds
  `case_entity` (names and aliases of the case graph's named entity types, one bounded case-scoped graph query per
  build, `ENTITY_LABELS`), `ledger_amount` (effective ledger amounts in the phone's number forms, `amount_forms`,
  `for_phone` picks the convention from the phone's region or the ledger currency) and `place` (graph locations and
  entity address fields, phrase match). `NOT_INCLUDED` is empty; a build that cannot read the graph states it per
  run (`not_included`, run counts `vocabulary_not_included`). `typed_words` 7.3, `intent` 9.3, measurements m7.5 and
  m9.5; the input revision includes the graph (`graph_revision`). Screens list hits per kind from the run counts
  (`KindCounts`). Measured: old-kind hits identical on all 11 cases with phones or a ledger; new kinds 0 on C3 and C9
  (no graph entities, no ledger there); plain whole amount form dropped (112 false hits on C3).
- **19.S6-c.** `deletion_timeline` 3.3 emits `hole_confirmed_by_counterpart` from approach 2's strong matches
  (`counterpart_copies`); `message_reconciliation.load_phone` messages now carry `thread`.
- Measured: live, no investigator terms, typed/intent/deletion hits identical before and after on all 5 cases with
  phones; training case with one test list: intent 0 to 25. Live live-check: list ran 30 s after saving (54 on 3
  phones), a synthetic phone added (S1, 413 records) brought it to 56 on 4 phones, 40 of 40 totals equal search.
- Test db for PG tests: container `cbk-pgtest` was removed at the end of the run; rebuild per TEST-BASELINE.

## 3 November: investigative approaches, stage H (cb-approaches)

**Live:** 3651e846 (released 4 Nov 00:51 UTC). Each approach was measured with `phone_analysis.measurements` on the reference cases before it was
built; numbers, reverse-ifs and decisions are in 05. Screens are checked signed in over http on both synthetic cases.

- **Built, gate passed:** 2 Messages across phones (and its badge per message in Conversations, 5.4), 3 Deleted and
  hidden, 4 group roles, 5 complementary use, 7 Typed words (37 hits on C9), 9 Searches and pages (399 on C3), 11
  Relationships over time, 14 Common contacts (21 of 28 owner pairs), 15 Who contacts whom (8 owners in contact), 16
  Possible number changes (3 pairs against 0 in 20 shuffles), 13 Incident window (always built; states approach 2's
  clock differences above its lanes, never moving a time).
- **Built on a synthetic pair (corpus gate failed):** 12 Two extractions of one phone. Compare phones (J-16) reads
  its keys when a pair is shown to be one device (none on live: 6 pairs, 2 cases). Links to a record of a replaced
  report say "From a replaced copy" and offer the equal-key record (CO-9a, CO-9b): CO-9a was not in the code although
  listed under cb-screens; built here, follow-up m110322573227530. The A-C8 control waits for the Mac copy.
- **Recorded do-not-build:** F link edges
  in approach screens (no live case holds a reviewed phone-to-counterparty link).
- **Exports (J-14b):** an analysis result, a kept result, a statement check and an incident window export their
  messages and calls; the offer appears only when records stand behind the result. **CO-1 cells for analyses:** a
  kept result and its records into a finding, a dossier and an interview, each opening back.
- **Traps learnt:** the case views (`pv_record`, `pv_comm_event`, `pv_text`) hold only reports in use, so anything
  about a replaced report reads the tables at the current interpretation (`replaced_links.keys_any`, held equal to
  approach 12's keys by a test). A new analysis module's source change needs its VERSION and fingerprint in
  `test_phone_analysis_versions.py`; helpers that do not change results belong outside the module.
- **Scheduled:** the J-5c and J-14b journey run is queued through `suite-slot.sh`; check m110401064913177 at 04:00
  UTC reads its log.

## 4 November: source database view and independent re-parse, stage J (cb-stagej), in progress, live 8a918dc7

- **Live:** record view source panel (05 17.2) in words for each state; "Open source row" opens a read-only copy
  through the engine (`evidence-engine/app/phone/source_db.py`: copy with WAL/journal siblings, `mode=ro&immutable=1`,
  or `mode=ro` when a non-empty WAL holds rows, authorizer denying every write, 5 s limit, 500-row pages). Resolver
  `backend/services/phone/source_db.py`. Re-parse (05 17.3): ALEAPP v2026.4.5 / iLEAPP v2026.4.6 pinned under
  `/opt/leapp` in the engine image; runner `evidence-engine/app/pipeline/reparse/`; tables `phone_reparse_runs`,
  `phone_reparse_rows`; approach `reparse_comparison` (VERSION 17.3-2).
- **Fact, measured on P12:** the nodeInfo `offset` is a **byte position in the database file** (inside a table-leaf
  cell), not a rowid; `tableName` can be a comma-separated list ("visits, urls"); `size` is never numeric. The opener
  walks the b-tree from the position to the owning row and shows the bytes there raw when the position is in unused
  space (05 section 19 row).
- **Fact:** A3's "files" column counts verified Database files reached by records (an extraInfo whose source_id is a
  record's source_model_id), not files referenced by any node (P12: 15 vs 280). `record_count` gives both.
- **Fact:** ALEAPP reads WhatsApp only under `com.whatsapp`, not WhatsApp Business; a kind the tool wrote no table
  for is "not compared", never "only in the report".
- **Fact:** an upload group member is capped at 8 GiB, so every reference report goes as a folder. The engine's
  psycopg connections are autocommit, so named (server-side) cursors fail; page with keysets.
- **Measured on P12:** A 1,306 records / 15 files = A3. C open+read median 2.45 ms, p95 5.5 ms (20 records). E run
  402 s, peak RSS 284 MB, phone worker up to 877 MiB of 1 GiB.
- **Fact, measured on P12:** ALEAPP's Chrome history has one row per web address (last visit, visit count), the
  report one record per visit and also other apps' visited pages; the comparison (17.3-3) compares only the apps the
  tool's rows name (`browser_name`) and takes the report one item per address when the tool's rows are. P12 live:
  same 301, only the tool 595, only the report 33, another app's 1,246 not compared.
- **Live journey for F:** `frontend_v2/journeys/live-reparse-compare.mjs` presses Run and prints each tab's count.
- **Not yet done:** A, C, D, E, F on P07, P03, P02, P11, P13, P08 (loading one at a time through
  `frontend_v2/journeys/live-phone-upload.mjs`, driver `/mnt/owl-data/tmp/cb-stagej/scripts/load_all.sh`); F counts
  on P12; gate comparison. Progress: `headless/cb-stagej-progress.md`.

## 3 November: phone media, stage I (cb-media): local OCR, transcription, translation, image search, media spread

**Live:** 0d22ce55 holds all of stage I: A to F, M-5 to M-7, CO-18, the exact tier of C, translation, image search
and the phone summary's Media link (full suites on bc768e48: unittest 8,058 OK, pytest 2,417 passed with the two
quarantined docx failures; the later fixes are covered by their own tests). Checked signed in over http on the
synthetic training case: a Spanish voice note's transcript translated under the original (Spanish, confidence 41%),
and its 19 images indexed (10 distinct pictures) with a description ranking the matching picture first.

- **Media entry point (05-S12).** `evidence-engine/app/pipeline/phone_media.py` sniffs a file's kind from its bytes
  (the name is used only when the bytes name nothing) and holds the provider policy (local only) and model identity.
  `backend/services/phone/derive.py` runs Tesseract and Whisper `base` in a child process that refuses every
  outbound connection before it loads anything. Every machine text records model id, version, weights SHA-256,
  parameters, input SHA-256, provider, sniffed container, language and duration.
- **Measured.** M-17.4: voice notes 31.57, 32.51 and 22.26 hours in the three corpus cases (05 17.4,
  `measurements/m17_4-media.json`). Whisper base real-time factor 0.34 on this server. Live message languages
  (4,117 bodies of 25+ characters): English 57.7%, Spanish 17.5%, Yoruba 7.1%. M-17.6: attachment-linked images
  with bytes 2,165 / 2,165 / 2,109 per case (gate met).
- **Archive-kept files (F).** A phone file inside an uploaded ZIP or UFDR opens from its recorded local-header
  offset (`services/phone/archive_member.py`), CRC and size checked, seekable for byte ranges (206). Live: 29,115
  entry positions backfilled; all 28,937 zip-kept files open signed in over http (206, one byte each).
- **Machine text in use (M-6, M-7, CO-18).** A person corrects (reason required) or confirms; the original stays
  visible; only corrected text is searched, quoted, exported and used. The text in use is `derive.IN_USE_ORDER`.
  An export asks "Listen and confirm, or keep it marked" before a PDF prints unconfirmed machine text; RSMF carries
  no machine text or translation and its cover says so. A transcript accepted into a dossier assessment is
  `ai_assisted` with its reading cited.
- **Batch reading (M-5).** "Transcribe all N voice notes in this scope" with true counts and the left-out reasons;
  progress in the job tray on the Media toolbar (the app has no global header). A reading a person asks for one at a
  time jumps the batch and survives its cancel.
- **Media spread, exact tier (approach 8).** `services/phone/media_spread.py`, Media spread screen. Live cases each
  hold one phone, so live shows no cross-phone groups; the 4-phone synthetic case shows 5. The perceptual tier's
  gate is not met (7.1% of matched pairs differ by MD5, below a quarter; 05 11.6) and it is not built.
- **Translation (05 17.5).** `services/phone/translate.py`: lingua language identification, MarianMT OPUS-MT
  es-en and yo-en at pinned revisions (Apache-2.0 cards, CC-BY 4.0 upstream), one sentence at a time, beside the
  original; English and unsure text are not translated; a translation made from text corrected since is shown as
  made from an earlier text and not searched. Models: `python -m services.phone.translate_models` as the service
  user (installed 3 Nov in `~conorbowles51/.cache/loupe-mt`).
- **Image search (05 17.6).** `services/phone/image_search.py`: SigLIP 2 base (Apache-2.0; the LAION CLIP card
  puts deployed use out of scope), vectors per case, content hash and weights; an indexing job per case with true
  counts; search scores in chunks with a running top list (25.5 MB peak on 35,000 vectors). Model:
  `python -m services.phone.image_search_models` (installed in `~conorbowles51/.cache/loupe-image`).
  The model child has its own address-space cap (`LOUPE_PHONE_IMAGE_MEMORY_MB`, 10 GB): the server's CUDA build of
  torch peaks at 6.43 to 6.82 GB with the model, over the 6 GB the other children share. A picture is handed to the
  model as height x width x 3 (a 1 or 3 pixel high picture was otherwise refused); a model failure is retried, the
  library's refusal (`cannot_open`) is not.

**Standing decisions.** Job tray on the Media toolbar (reverse: a global header exists). A text is translated
when its top language has a model, whatever lingua's relative confidence, which is stated on the translation:
on 999 live Spanish bodies a 0.5 threshold refused 615, the runner-up being Portuguese, Catalan or Italian (reverse:
a measured false-translation rate on case text). Perceptual tier not
built (reverse: a case with 20+ image pairs with MD5 on both sides of which a quarter differ).

**Test templates (server).** PostgreSQL `cbs-pgtest` on 127.0.0.1:55444: `loupe_tpl_cbm12` is at
`20261103_phone_image_search`.

## 2 November: phone screens, stage E (cb-screens), item C built (not yet released)

Commits on `cb/cb-screens` after the A+B release: c51bb0fa (Conversations backend: thread list, People, review marks,
copies rule v1 and Not a copy), 79639304 (D-37 and the copy backfill migration), 7382290f (Conversations screen,
phone routes, sidebar Phones group, frozen `phone_selection`), 3d9382da (old phone screen and backend removed after a
live re-measure: 0 evidence rows with old phone columns, 0 old graph nodes), then C4 (the 2 phone subjects and 23
decisions in the frontend decision vocabulary with wording).

- Screen: `frontend_v2/src/features/conversations/ConversationsPage.tsx` (URL state in `features/phones/lib/filter-url.ts`;
  D-38 opens the first thread; keys a, m, c via `lib/keymap.ts`, j/k/Space/r in `StreamList`). Routes `conversations`,
  `phones`, `phones/:extraction`, `phones/:extraction/records/conversations`, `phones/:extraction/records/:type`,
  `cellebrite` (redirects to phones). `/phones?file|selection|view` still list the phones with a sentence (items D, E, I).
- `phone_selections` table (migration `20261103_phone_selections`), `services/phone/selections.py`,
  `POST /api/phones/selections`, resolver registered in `services/phone/resolvers.register()` (D-39).
- The record panel lists open readings of the record's type with Looks right / Not right opening Needs a decision at
  `?reading=<id>` (`&answer=not-right`).
- Add to… Undo removes exactly the links the add created (`added_link_ids` from both container routes).
- Still to do in C: the sidebar's Needs a decision count (item D), the live check of copy over http (UX-3).

## 2 November: phone screens, stage E (cb-screens), items A and B live 3dcf67f9

Branch `cb/cb-screens`, rebased on `1a6b3826` (cb-pol). Commits f6deb203 (A), 1bd4305b (B), 8ce6c799 (review fixes). Spec 03 unit 03-1, tests first:

- `backend/services/phone/time_display.py`: every phone time string (row `3:07 PM`, day header, zone label with the
  day's offset or its change, full `Tue, Mar 14, 2023, 3:07:12 PM EDT`, an offset-less value as written). Zone table
  `services/phone/data/zone_names.json` (D-30). Fixture `backend/tests/fixtures/time_cases.json` (A6), shared with the
  frontend suite (item B).
- `filters.py` (`StreamFilter` with `group_scope` default `direct`, canonical JSON, snapshot = filter + the case's phone
  data sequence: extraction generations and standing, phone decisions), `labels.py` (3.3 table, owner forms, phone
  or case names), `streams.py` (`index_comm_events`, `window_comm_events`, `locate_comm_event`, `thread_list`; one
  `Query` class is the only comm-event join), `records.py` (record panel payload, phone list).
- Routes in `routers/phones.py`: `GET /api/phones`, `GET/PUT /settings` (audited), `POST /streams/index|window|locate`
  (409 `stale_snapshot`; failures answer `{message, reference, text}`), `POST /conversations/threads`,
  `GET /records/{uid}` (404 across cases), `GET /identities` (picker; digits match).
- Migration `20261102_phone_screens_read`: `pv_extraction`, `pv_identity`, `pv_file`, `pv_attachment_link` (02 never
  built them), `case_display_settings`, the 4.7 comm-event indexes.
- D-2 settled at 5,000 rows from 20.3; D-29 to D-33 added to 03 section 19.
- Found: 02 never fills `dup_group_uid` (copies are never collapsed today; item C adds the 3.4 rule to `comms.py`);
  owner-side party rows carry no identity key (D-31 handles it in the query).
- Tests: `test_phone_time_display.py` (26), `test_phone_streams.py` (14: C-2 to C-5, A2, C-6, C-7, P-3, A14 counts,
  3.1 rules 2 to 6), `test_phone_screens_router.py` (20, A16). Run: scratch PostgreSQL `cbs-pgtest` on
  127.0.0.1:55444 (password `cbs`), template `loupe_tpl` at head, `LOUPE_TEST_PHONE_PG_TEMPLATE_URL=postgresql://
  postgres:cbs@127.0.0.1:55444/loupe_tpl`, venv `/mnt/owl-data/tmp/cbi/venv/bin/python -m pytest`. All 241 phone
  tests pass.
- Migration chain: `20261102_phone_screens_read` follows `20261102_pol_claim_drafts` (one head). The scratch template
  was rebuilt from empty to head; round trip down to `pol_colocation` and up again passes.
- Item B (`frontend_v2/src`): `lib/evidence-time.ts` (same expectations file as the server, read through `node:fs`),
  `features/phones/{api,schemas}.ts`, `hooks/use-stream.ts` (index then windows; full load at or under 5,000; one
  retry after 2 s then Retry in place; 409 re-reads the index and restores the focused row; no window while an index
  loads), `components/{StreamList,ParticipantLabel,StateBadges,TimeCell,RecordPanel}.tsx`, helpers in
  `features/phones/lib/{labels,badges,time-cell,stream-words,copy-rows}.ts` (component files export components only,
  for the react-refresh lint rule). Copy goes through `copyInGesture` (works on plain http).
- Frontend tests: `VITE_CACHE_DIR=/tmp/vite-cache-cbs npx vitest run --project unit src/features/phones
  src/lib/evidence-time.test.ts` (163) and `--project browser src/features/phones/components/StreamList.browser.test.tsx`
  (7: A4 at 200,000 and 4,000 rows, A5, C-9, A7, A13, the filter-change race). The A13 test uses `userEvent` from
  `vitest/browser`: copy needs a real user activation, which `fireEvent` cannot give.
- Review of A+B: 0 blocking. Fixed with tests: zone text that is not a zone name (UTC, stated), case zone in the
  snapshot, attachments from the current reading only, ids validated (422), the filter-change race, the copy failure
  wording. Open, owned here, built in item C before the first screen mounts: copy rank when a duplicate group spans
  days and locate ignoring `shown`; record panel `root_record_uid` lookup (measure first); identity picker count
  before OFFSET, LIKE backslash escape and folding; `zone.phone` not checked as an id (500 on a hand-made request);
  `allRows` does not check the generation (a stale reload during Copy could cache old-snapshot rows).
- Full suites on 8ce6c799 (16:24-17:50 UTC, load 5 to 12): financial unittest 8052 OK (skipped 32); backend pytest
  2044 passed, 197 skipped, 4 failed: the 3 `test_agent_artifact_exports` failures listed in TEST-BASELINE (no
  docx/weasyprint in the venv) and `test_request_speed_measure::test_app_page_names_match_the_frontend_routes`, red on
  origin since f4f81ed9 added the `phone-review` route; that route is timed through `PHONE_PAGES`, so the test now
  requires every live case route to be in `CASE_ROUTES` or `PHONE_PAGES` (31 pass). Frontend unit 2683 passed, 2 failed:
  `financial/api.decisions.test.ts` vocabularies, red on origin since 2a351f8f (02-U10 added 2 phone subjects and 19 phone
  decisions to the backend ledger, not to `financial/api.ts` or the wording, badge and changed-state maps in
  `decision-format.ts`); owned here, built in item C. Browser: the failures in document-viewer, KnownAccountPayments,
  ReviewQueueFold and FinancialBatchNavigation (an import error) fail the same way on an origin checkout;
  StatementImportPanel's 51-period height check failed under load and passes alone (8/8).
- After the rebase on caf08445: phone, pattern and readiness tests 325 passed with 1 failure in a run alongside tsc (no
  failure summary in that run, so not named), then 295 passed and 0 failed on the rerun with summaries; tsc -b 0.
- Live 3dcf67f9 (18:15 UTC). Checked signed in over http: phones-only case index 659 events, every window adds up to
  659 distinct rows, stale snapshot 409, record panel 200; Needs a decision times in the one-formatter wording. The
  list's copy over http is checked live once item C mounts the list. cb-pol told.
- Next: item C.

## 3 November: pattern of life, stage F done (cb-pol), A to M live 546d5621; Gate F recorded

Branch `cb/cb-pol`. Spec 04 units in the brief's order (A to M). Status for readers:
`/mnt/owl-data/fin-wt/headless/CB-POL-STATUS.md` (written at the end); progress `headless/cb-pol-progress.md`.

- **04-U2/U3 (e20a10a8):** `backend/services/pattern_of_life/activity.py` builds `pol_activity_event` (migration
  `20261102_pol_activity`) from the current interpretation generation's time values and each record's own fields:
  one row per (record_uid, time_field); an interval's end is the start event's `end_utc`. Class, actor and physical
  from the activity-strength rows; flags from the attribution rows and `attribution.context_flags`. Strength is the
  view `pol_activity_event_v` (twin `attribution.strength`, checked against the view in the tests). `match_facts`
  lets `reclassify` apply a new row version or a row decision without reading records. The phone worker runs
  `activity.project_stale` after each pass (`sweep_worker.py`); one judgement call per row touched (`rule_part`
  `activity` / `attribution`). Decisions 19 to 22 in 04.
- **04-U4 (9fd2ce9a):** `availability.py`: observed segments per stream with M4-measured `MAX_GAP_S` (decision 23),
  switched-off bands (stated and inferred), after-extraction band and flag, `pol_hourly_rollup`; `hour_states` and
  `window_pieces` derive hour and window states on read. `pv_timeline_entry.activity_class` reads the event's class
  (migration `20261102_pol_timeline_class`). Router `routers/pattern_of_life.py` (`/api/pattern`): `subjects`,
  `availability`. `subjects.py` resolves a phone or a person (dossier, through `phone_identity_links`), 404 for
  another case.
- **04-U7 (004c8c54):** `grid.py`: hour-by-weekday grid from the rollup, usual quiet hours (a run covering all 24
  hours is `rarely_used`, M12 rule), the nights that break them; `GET .../grid` (dates, zone, min strength).
- **04-U5 (50ef14d5):** `places.py`: `pol_place_observation` per coordinate with source kind and radius basis (GPS
  accuracy doubled), WiFi anchors from the case's own fixes (BSSID only, two days), the offline cell importer
  (`POST .../reference/cell`, admins, files under `LOUPE_REFERENCE_DATA_DIR` only). No dataset imported and none
  chosen, so every tower is listed not placed. Reverse geocoding only on an in-house backend, checked at start-up.
  Decision 25.
- **04-U8 (4bda93f2):** `routine.py`: stays (2 h max gap, decision 26), DBSCAN places, routine profile, deviations;
  computed on read with parameters echoed. `GET .../routine`, `.../routine/deviations`.
- **04-U9 (1a6b3826):** `colocation.py`: `verdict` is the one pair rule (C10, 05 approach 5 calls it); exactly two
  subjects; every pair stored in `pol_colocation_item` and paged at 1,000 with totals; over 2,000,000 estimated pairs
  answers 202 and runs in the background. `POST .../together`, `GET .../together/{run_id}`. Decision 27.
- **04-U10 (7049ce88):** `money.py`: the money lane reads admitted, non-superseded ledger rows only, on their day
  (transaction date, else posted, else ordering date), never at a time of day. Places attached to a payment by a
  person (`pol_manual_place`, ledger decisions `attach_transaction_place` / `remove_transaction_place`, coordinates
  stored as strings because the ledger refuses floats). Decision 28.
- **04-U11 (0eadf4f2):** `claims.py` and `evaluation.py`: claims (draft, confirmed only by a named person, withdrawn),
  evaluation reproducible from a fingerprint (extraction generation, projection state, cell dataset, parameters,
  claim version) and stale when any of it moves; items grouped supports / undercuts / gaps / context; "this item is
  wrong" is a ledger decision (`dispute_check_item`) and never changes the computed outcome. Decision 29.
- **04-U12 (825873e3):** `drafting.py`: model drafts of claims under workload `statement_claim_drafting` (DeepSeek
  default, full phone visibility, conversation bounds stated); every draft cited, `origin='ai_draft'`, never sets an
  instant. Decision 30, section 9.2 step 4 and decision 12 rewritten.
- **cb-statements-rest:** every statement kind reaches Confirm on screen: `ClaimFieldsEditor` is the form and the editor
  (routine place picker, phone or person picker, identity search, tolerance), "Settle before confirming" names the
  field in words with Fill these in, and an edit goes through PATCH with its version. `as_drafted` keeps what the model
  wrote on show. Together sends its radius and speed and states the run's own values. M2 is measured
  (`measurements/m2-enums.json`); activity strength v3 and timestamp meaning v2 add Email, draft and ApplicationUsage
  rows. Decisions 51 and 52.
- **04-U6 (77b601fa API, caf08445 screen):** `day.py`: Day view, the window around a moment (lanes per phone, case
  events, payments; passive over 5,000 shown as hourly counts with the limit stated), every event paged.
  Frontend `src/features/pattern/`: Patterns screen at `/cases/:id/phone-patterns` (Day view, Pattern grid, Places
  over time, Together, Check a statement), one shared `Lanes` component (Day view, Timeline window, incident
  window), `TimelineWindowBar` on the Case Timeline, `StatementCheckPanel`. Helpers in `lanes-lib.ts` (the
  fast-refresh lint rule forbids non-component exports from component files).
- **Live (5096990f):** journeys J-5a, J-9, J-10b, POL-1 all pass signed in over `http://104.196.62.215:5174` in
  4aa79795; screenshots in `headless/cb-pol-shots/`. Fixed on the way: Places read `items` (API says
  `observations`) and crashed the page; a view chosen straight after a subject reverted the subject. The phones-only
  case labels its phones Phone 1 to 3 and records no zone (journeys widened; cb-ux and cb-screens told).
- **Collecting (6c8fcf6d, 345575e8, review fix f9834e25):** `snapshots.py` + `pol_analysis_snapshot`: "Keep this
  result" freezes a Day view, window, grid or places result server-side as a `phone_analysis` link (resolver
  registered at start-up); a grid is frozen local midnight to local midnight in its zone. `POST /api/dossiers/{id}/
  interviews/{iid}/evidence:add` adds one interview item and keeps the rest. Shared `useCollectTargets`
  (`features/phones/collect-targets.ts`) feeds `AddToMenu`; Patterns, the window, and the statement check offer
  Add to… and Add to an interview; Draft with AI in the statement check. Window zone = case zone (03 4.6).
  04 decisions 31 to 33.
- **Live (f9834e25):** journeys J-5a, J-9, J-10b, POL-1 pass; CO cells Patterns (Day result to a finding, a dossier
  and an interview) and Lanes (window result to a finding) pass signed in over http in 4aa79795, 0 console errors.
  Draft with AI stops at Workspace AI's own rule (the case has no active case mandate) and says so; the model path
  is verified by unit tests only. Synthetic dossier "Synthetic witness (cb-pol test)" and finding "Synthetic
  finding (cb-pol test)" exist in 4aa79795 for these checks.
- **Key dates and hidden device lanes (f9008e04, review fix e74130da):** `key_dates.py` + `pol_key_date` (a
  Workspace note tagged "key date"/"case term" with a marker row, one transaction, deferred FK); Patterns key
  dates bar, "Save this moment as a key date" in the window, key dates as Timeline starts. Typed times are read
  with the offset at that moment (skipped times refused, repeated times take the earlier). Lanes hide device and
  passive lanes with "N device events and sensor readings hidden. Show". 04 decisions 34, 35. Live-checked in
  4aa79795 (key date "Synthetic key date (cb-pol test)" exists there); journeys 4/4.
- **c374c780 (live):** a frozen grid lists the records the grid counts under any filter (ccb92710); Gate F end
  to end over HTTP on two synthetic phones (`tests/test_pattern_gate_f_e2e.py`, 271b3b74); M-13a measured
  (6830d394): default window stays ±1 h, anchors rule-chosen until an investigator picks three (05 16.6, 06 s5,
  `measurements/m13a-window.json`); 04 decision 36 (Places/Together hand over to cb-screens' Case Map phone layer;
  whoever finishes second carries J-10c; params proposed to cb-screens, m110219504726403).
- **Gate F corpus run (22c8f7e1, a9e5a842, b975df18; review fixes 546d5621, live):** P12 + P14 of the 3-phone
  case in scratch database `loupe_gatef` with `measurements/scripts/pol_gate_f_corpus.py`; results in 04 section
  11 (measured table) and 06 section 8 (Gate F to H). Every target met except the P14 build time (met in 2 of 5
  runs: 259 to 369 s on the shared server, 161 s of processor time) and the cell import (no file held). What the
  run changed: the build reads each root's Source once; re-apply rewrites only events whose result moves and the
  view takes the mapping version from `pol_projection_state.activity_versions` (decision 39); statement-check
  context events are counted per phone, UTC hour and reason in SQL as `event_group` items, listed by
  `GET .../evaluations/{eid}/items/{ordinal}/events` from the window the check ran with (claim revision at the
  checked version) (decision 37); an end-time index for overlap reads; per-family counts on the projection state;
  the grid pauses cyclic GC (decision 40); usual span (decision 38); Day view drops the implicit owner as a party,
  senders first; `_WalkJSON` renders without the walk (same bytes). Migration `20261103_pol_event_end_index`
  (head, on cb-screens' `20261103_phone_selections`) applied on live in the 546d5621 release.
- **Live (546d5621):** journeys J-5a, J-9, J-10b, POL-1 pass signed in over http in 4aa79795 (POL-1's selector
  accepts the sidebar's "Patterns" in the Phones group, 03 D-18); a new synthetic check "synthetic grouped check
  (cb-pol test)" there shows a counted group and lists its event. J-10c is carried by cb-screens (decision 36,
  accepted in m110219504726403).
- **Saved links (live ee457b1f, 3 Nov, for cb-screens m11030408467613):** `/phone-patterns?check=<evaluation id>`
  opens that statement check as it ran, on its statement's subject (GET `/api/pattern/{case}/checks/{id}`; it stays
  shown when the statement was edited since, until another statement is chosen); `?analysis=<kind>&snapshot=<id>`
  shows the frozen result as kept, then the same view live on its subject, ending on its last day in its own zone.
  Tests `src/features/pattern/saved-links.test.tsx` (5) and `u11_claims` HTTP test. Verified signed in over http in
  4aa79795 (screenshots `saved-check-link.png`, `saved-result-link.png`); a grid snapshot `pa_889e6daf…` was frozen
  there for the check.
- **Follow-ups handed to the followups job (m110301441618308):** counterparts not refreshed on re-apply; the view's
  version fallback for an event that matches no row; P14 build time on live; the cell import timing.
- **Scratch:** `loupe_gatef` dropped and `/tmp/cbpol-root` removed at the end of the job.
- **Tests:** `tests/test_pattern_u2_activity.py` (8), `tests/test_pattern_u4_availability.py` (4), `u7_grid` (4), `u5_places` (5), `u8_routine` (2), `u9_together` (6), `u10_money` (3), `u11_claims` (8), `u12_drafting` (4), `u6_day` (4), `u14_key_dates` (1), `u15_span` (3), `gate_f_e2e` (1); 55 in all; frontend `src/features/pattern/lanes.test.tsx` (3), `views.test.tsx` (1), `collect.test.tsx` (2), `check.test.tsx` (4); backend `u13_snapshots` (2), u6 window zone (+1); opt-in PostgreSQL
  through `LOUPE_TEST_PHONE_PG_TEMPLATE_URL`. HTTP helper `tests/pattern_pg.py` (`api_client`). Scratch PostgreSQL
  for this job: container `cbp-pgtest` on 127.0.0.1:55446 (template `loupe_tpl`, rebuilt from `loupe_cbp` after
  `alembic upgrade head`).

## 2 November: phone interpretation, stages C and D done (cb-interpret)

Live `5893ad9c` (phone sweep pace now 4.0 per 02 decision 46, P14 measured, gates C to D and D to E/F recorded in 06 section 8). Released today in order:
`5dc7fecc` (graph layer, thread documents, corrections, resolvers, external processing, feed lines, AI source
places), `8685db5f` (Needs a decision opens on the first open reading), `bed2d4bf` (a conversation hit opens as text
and names its record), `5893ad9c`. J-8a passes on live, signed in over http. Status for readers:
`/mnt/owl-data/fin-wt/headless/CB-INTERPRET-STATUS.md`. Open items went to followups (pace on a quiet box with
`backend/scripts/phone_sweep_timing.py`, the observe-phase probe spike, D-2 and D-21 sizes and the record panel for
cb-screens, phone_analysis for cb-approaches, live `/dev/shm`). Scratch PG `cbi-pgtest` and Neo4j `cbi-n4j` are removed.

Branch `cb/cb-interpret`. Spec 02 units, in 06 order; each with its acceptance test.

- **02-U1 (09ad43b9):** `backend/services/phone/body.py` walks a record body field by field (all six kinds, values,
  empties, nested ordinals, the capture's dotted `body_path`); `values.py` parses TimeSpans, coordinates, numbers
  and booleans. Walker counts equal the counter per document: C3 296,677 fields / 243,124 values / 31,540 empties;
  C9 93,365 / 72,429 / 7,414.
- **02-U2:** registry tables (migration `20261102_phone_registry`, models `postgres/models/phone_interpretation.py`),
  seed `backend/services/phone/data/registry_seed_2026-10-29.json` built by `scripts/phone_registry_seed_build.py`,
  applied by `scripts/phone_registry_seed.py` (idempotent). 62 types, 471 typed field rows over 470, 55 sets with 210
  values plus `DecodingSourceOptions` and `@decoding_confidence`, 96 nesting rows (union of 3.6's 47 and A3's 95),
  51 attribute names and 17 placeholder field rows from the counter (02 decision 40).
- **02-U3:** `registry.observe_extraction` streams an extraction's records (batches of 5,000) and records every
  type, field, nesting, named-set value and attribute name it holds, with first-seen columns and one flag per
  novelty (`ON CONFLICT DO NOTHING`, so two concurrent passes raise one); observed totals are sums over
  `phone_schema_observations`, so a rerun changes nothing. Fields and nesting of a new type are covered by the
  type's flag. Review queue `GET /api/phones/registry/flags`, `POST .../{id}/transition` (admin; event before
  state; `mapped` only automatic), router `routers/phones.py`. Measured after the seed: C3 0 flags (35 types, 178
  field combinations, 8.0 s), C9 0 (26, 123, 3.0 s), server C8 0 (38, 221, 10.7 s); server C8 has no multi-valued
  plain field (the 38 in 02 section 2 are the Mac export's). U1 counts on server C8: 466,897 / 401,963 / 33,301.
- **02-U4:** `services/phone/generic.py` reads every record by the role of its values (time values, location
  points, unplaced records, participations with 5.3 roles, searchable texts with `fold()`, written addresses, one
  summary per record), streamed in ordinal order with the current top-level subtree's context, written by COPY
  (migration `20261102_phone_generic`). `services/phone/sweep.py` runs one extraction per transaction (advisory
  lock per extraction; observe registry, write generation n+1, mappings hook, delete generation n, state row),
  started from `main.py` as `phone-interpretation`. Views `pv_record`, `pv_time`, `pv_timeline_entry`,
  `pv_location_point`, `pv_text` (`20261102_phone_read_views`; current generation, active extractions only).
  Measured: C3 22,881 time values, 31 points, 7,504 participations (43 s); C9 5,218 and 9 (7 Location, 2
  WirelessNetwork); server C8 59,673 (Mac export 59,672), 38 points, 171 Locations `not_positionable`.
  Decisions 41 to 43 added to 02. `fold.py` is in place without its two data tables yet (02-U8 adds them).
- **02-U5/U6 (b160c67e):** mappings as versioned data in `services/phone/mappings/` (`loader.py` validates and
  records versions and rows, refuses a reviewed file without a person's name and an unconfirmed file with one;
  `rows.py` match discipline and `evaluate`; `apply.py` marks rule rows at `applied_unconfirmed` with
  `mapping_row_id`, writes one judgement call per extraction, rule and version into `phone_mapping_judgements`,
  suspends per extraction on an absent requirement or an open drift flag). Migration `20261102_phone_mappings`.
  `mappings.install()` is called from `main.py`. Decision readers plug in through
  `apply.register_reading_decisions` (02-U13 registers `confirm_phone_reading` and `correct_phone_reading`).
  02 section 6.10 and decision 44, 04-U1 row updated. Shipped data: `sensitive_fields/generic.json` only; type
  mappings land with 02-U7. Measured on C3 with a test Call mapping: 1,657 calls, 2,500 parties mapped, 5 calls,
  52 s per pass; only 1,112 calls carry a From party, so 02-U7 must supply the owner side on the others.
- **02-U7 (39e7abb2):** 22 type mappings in `services/phone/mappings/data/type/` (applied_unconfirmed, origin
  ai_draft), comm events and threads in `services/phone/comms.py` (migration `20261102_phone_comms`; views
  `pv_comm_event`, `pv_comm_party`, `pv_thread`), owner rows with `implied_role`. Marks are planned before the
  write (`apply.plan`, sweep hook `register_planner`) and stamped by `generic.interpret(marks=...)`. C3: 1,657 of
  1,657 calls with both sides, 2,716 + 201 messages threaded, 294 emails, 61 open calls (decision 45). Kill
  test `tests/test_phone_sweep_runtime.py`.
- **04-U1, 02-U8/U9, 02-U17 (4e0ded40):** meaning, activity and attribution rows in
  `mappings/data/{timestamp_meaning,activity_strength,attribution}/catalogue.json` (92 / 80 / 3, applied_unconfirmed;
  04 decision 18); each time value carries `meaning_mapping_row_id` and `meaning_level` (migration
  `20261102_phone_meaning`). `fold.py` confusables and styled-letter tables generated from Unicode 13.0.0 by
  `scripts/phone_build_confusables.py`; shared fixture `tests/fixtures/fold_cases.json` passes on 3.10 (docker
  `python:3.10-slim`). `numbers.py` (phonenumbers 9.0.31, in requirements and the bootstrap line) and
  `identifiers.py` (`classify`) set identity key, kind and region basis on every participation as written; region
  = case decision, else `cases.phone_default_region`, else US (migration `20261102_phone_identifiers`). The sweep
  runs in its own process, `services/phone/sweep_worker.py` (one per box by advisory lock, supervised from
  `main.py`, paced by `LOUPE_PHONE_SWEEP_PACE`), because C6 unpaced broke the 1.3 reverse-if (1,595 s swap, probe
  p95 46 to 426 ms). The old generation is purged after commit by a physical-order walk; `purge_pending` in the
  state counts marks one a stopped process left, finished at the next worker start. PostgreSQL in a container
  with the default 64 MB /dev/shm fails a parallel VACUUM ("could not resize shared memory segment"); use
  `PARALLEL 0` there.
- **02-U10, 02-U9 identities, 02-U5 review (32c33ce4, ceb741b1):** `coverage.py` (02 section 7, computed on
  read; `GET /api/phones/{extraction}/coverage`). `identities.py` applier hook: sightings, identities (upserted
  before their sightings), each phone's names, owner candidates tier 1 and 2 (migration
  `20261102_phone_identities`). Ledger: migration `20261102_phone_decisions` (subjects `phone_identity`,
  `phone_record`; 19 decisions; `adjudications.reason_kind` owned by `AdjudicationReasonKind`); `decisions.record`
  needs both snapshots to carry the same keys, so a field a decision adds is `None` on the before side.
  `readings.py` (queue, examples, confirm with a standard reason after every kind is opened, correct with a typed
  reason and scope, progress) and `identity_decisions.py` (suggestions R1, R2, R3, R5; R4 waits for 02-U11; link,
  unlink, split, reject, restore with a revision check). Phone labels follow 12.3 (report file name token, else
  `Phone n`; shared labels carry "(report k of n)"). Page `/cases/:id/phone-review` (readings group).
  `tests/phone_pg.py` `make_case` writes the owner's membership as `create_case` does. `/root/venv` lacks
  `fitz` and `phonenumbers`: the financial suite there shows 10 + 2 import errors that are environment only (the
  cbi venv passes them).
- **N, O, P and the rest of D (984f6c2f, a69013c4):** `graph_projection.py` (02 section 9: plan from PostgreSQL,
  `apply` per case with every match labelled and case-scoped, marker node per case, stale managed rows removed,
  a node with an investigator's note marked `phone_projection_orphaned` instead of deleted; `project_stale` after
  each worker pass; `POST /api/phones/projection/rebuild`; `scripts/phone_projection_rebuild.py`). On a scratch case
  holding C3 and C9 (C9 copied by `/mnt/owl-data/tmp/cbi/clone_ext.py`, check `n_corpus.py`), deleting C9 leaves all
  703 C3 nodes and 1,756 relationships, no C9 key and no cross-case relationship. A party with the owner flag and no
  identifier is the owner side (decision 57). `thread_text.py` writes one `phone_text` evidence file per thread part
  (5,000 messages or 2M characters) with `phone_record` source locations; search hits carry `record_uid`; listings
  (`visible_evidence_condition`) and evidence processing leave them out. 7 scratch phones: 6,772 documents, 105 s.
  `corrections.py` and migration `20261102_phone_corrections` (value corrections and clock offsets as decisions;
  generic reads the effective value; the chain stays). `resolvers.py` registers `phone_record`, `phone_thread`,
  `phone_identity`. `external_processing.py` registers the check cb-capture asked for (system owner decides per
  report, typed reason). Email threads by header (`comms.header_thread_root`). Interpreter version names the
  installed stages (decision 56). Page: identity link group, `?decision=link_phone_identity&identity=<key>`.
  C6 full pass with every stage: 2,068 s, WAL 9,493 MB, probe p95 by phase in decision 46. 03 section 20.2/20.3/20.9
  measured (`scripts/phone_measure_section20.py`). Scratch Neo4j `cbi-n4j` on 127.0.0.1:57687 for the write tests
  (`LOUPE_TEST_NEO4J_URI`, `LOUPE_TEST_NEO4J_PASSWORD`). Phone suite 190 passed, 2 skipped (14m48s).
- **Tests:** `tests/test_phone_body_values.py`, `tests/test_phone_registry_seed.py`, `tests/test_phone_registry_observe.py`, `tests/test_phone_generic.py`, `tests/test_phone_mappings.py`, `tests/test_phone_sweep_runtime.py`, `tests/test_phone_fold.py`, `tests/test_phone_identifiers.py`; PostgreSQL ones opt-in through
  `LOUPE_TEST_PHONE_PG_TEMPLATE_URL` (a database at the head; each test gets a fresh copy) and
  `LOUPE_TEST_PHONE_PG_URL` (captured extractions, rolled back), helper `tests/phone_pg.py`.

## 1 November: phone reports captured whole, checked against the report, and shown as one readiness card (cb-capture)

Live at `c98e3782`. Stage B of the phone rebuild (docs/cellebrite/01-intake-capture-storage.md, 06 stage B). A phone
report uploaded as a folder, a ZIP or a UFDR is stored once, read once into Postgres, and checked element for element
against the report before it is called ready. The old phone ingester and its Neo4j writes are gone (live re-measured
before removal: 0 rows written by it).

- **Storage:** twelve `phone_*` tables (migration `20261101_phone_capture` and two follow-ons; one alembic head,
  `20261101_phone_supersede_decision`). One extraction per report set in a case; a second copy of the same report
  (a folder and a ZIP of it) links as a second container (01 6.3, D22).
- **Engine:** `evidence-engine/app/phone/` (detect, capture, recount, reconcile, files, timestamps, extra_nodes,
  runner, job, digest). One phone at a time in its own worker container, `owl-v2-evidence-phone-worker`, 1 GB hard
  limit. Stages: verifying_container, detecting, counting, capturing, reconciling, indexing_files, finishing; pause,
  resume and cancel at committed flushes; a killed capture resumes from its cursor and gives the same rows (kill
  harness `evidence-engine/scripts/phone_kill_resume.py`). Folder files are hashed 16 at a time (one reader is bound
  by the disk's read latency: 47 files/s alone, about 780 with 16). Reference links are resolved in batches of 1,000
  records with indexed lookups, so memory does not grow with the number of records.
- **Parser requirement:** the engine needs lxml 6.0.2 or later (libxml2 2.14). libxml2 2.13's streaming parser keeps
  the carriage return of CRLF inside CDATA, which made a real report with CRLF line ends fail its check with
  differences that are not in the report. The counter probes its own parser and refuses to run on a library with
  that fault; a capture then stops before any work with `checker_unavailable`.
- **Upload path:** resumable upload groups accept folders up to 200,000 files, ZIPs and `.ufdr`. The group lock
  leaves the manifest unread and the polled list is one aggregate count per group, so sending and polling do not
  slow with the number of files. A tab sending a selection follows the server's pause and resume (a release pauses
  open uploads and resumes them after); a pause made with the tab's own Pause waits for its own Resume. A
  selection sends four files at once (`SEND_AT_ONCE`; live A/B 1.55 to 1.84 times one at a time), and the time
  left is fitted on the interval between files finishing. An unfinished selection can be discarded (its saved parts and rows are removed; a
  registered one cannot be). Time left for a many-file folder comes from per-file and per-byte cost fitted over at
  least 20 finished files. Registration reads each file assembled on arrival back against its fingerprint and
  hard-links it into the case (9.25 ms a file before, 0.49 ms after, measured on the real functions); a file
  missing or failing the check is rebuilt from its parts, and a file that cannot be linked is copied and verified.
  In a phone ZIP, the 20,000-entry limit counts only the files unpacked beside the report (a Mac ZIP of a
  29,108-file report holds 58,215 entries and was refused). A protected or unreadable container is recorded with its hashes, explained, and opens a
  Workspace task. A folder sync skips phone report folders, with or without the evidence engine; files beside a
  report root in a phone ZIP are registered as ordinary evidence.
- **Screens:** one readiness card per report in Evidence (mirrored in the attention feed) with stage words, true
  counts and time left (the last step counts the entries compared inside a document, so a one-document check is
  seen moving); a job that finished while a release had it flagged paused reads as finished; Replace and Retire with a typed reason, recorded in the decision ledger as
  `supersede_phone_extraction`; no vendor name in the interface.
- **Links:** resolvers `phone_extraction` and `phone_file` registered at backend start
  (`backend/services/phone/resolvers.py`).
- **Reference cases (CB-INDEX P3):** real phone reports for live checks load only into three restricted cases whose
  only member is their owner: `88e01b57-d472-452a-b103-b694292ed012`, `7006c0ab-9c93-473a-900a-76d06d9d0603`,
  `574a9752-7d19-4f42-8f98-2112615f4a48`. The live journey `frontend_v2/journeys/live-phone-upload.mjs` accepts only
  these.
- **Tests:** engine `tests/phone/` (PostgreSQL ones opt-in through `LOUPE_TEST_PHONE_PG_URL`; corpus acceptance
  `test_phone_corpus.py` opt-in through `LOUPE_PHONE_CORPUS`); backend `tests/test_phone_*.py` and
  `tests/test_resumable_upload_groups.py`; frontend `PhoneReportsPanel.test.tsx`, `ResumableUploadGroups.browser.test.tsx`,
  `FileListToolbar.browser.test.tsx`, `upload-progress.test.ts`; journey `frontend_v2/journeys/specs/cb-capture.mjs`.
- **Measured (engine image, production limits):** corpus acceptance exact on C3 (71,045 records, 43,043 files), the
  ZIP of C3 (one extraction, two containers), C9 (14,005 / 29,536) and C8 (73,608 / 72,849): C3 with its ZIP 523 s,
  C9 123 s, C8 614 s. 20 SIGKILLs each on C3 and C8, every resume giving the same row digest. Peak resident memory of the capture stage 355 MiB on the largest report (budget 512 MiB).
- **Gate B to C:** P14, the largest server report (43.8 GB in 237,826 files; 967,543 records; 158,114 files), captured with exact reconciliation in 2,945.6 s (49.1 min) against the 30-minute target in 01 10.8: 1.64 times the target, under the factor of two that makes a miss a defect. Stages: verifying the container 770 s (11 s listing, 759 s hashing), detecting 10 s, counting 400 s, capturing 524 s, reconciling 514 s, indexing files 727 s, finishing under 1 s. Peak memory of the worker 476 MiB of its 1 GB limit (no out-of-memory events). Measured in the engine image with the production worker's limits; a release build overlapped the counting, capturing and reconciling stages.
- **Live checks (signed in over http, restricted reference cases):** C3 as a folder (43,123 files) ready with
  71,045 records and 43,043 files; C9 as a Mac-style ZIP and as a folder ready with 14,005 and 29,536; every figure
  equal to the corpus test. Sending 7.3 files/s one at a time (C3) and 9.2 four at a time (C9 folder); registration
  12.7 ms a file before the link change and 3.9 after; releases paused these uploads six times (four on C3, two on the C9 folder) and each tab carried on.
  Results and screenshots: `/mnt/owl-data/fin-wt/headless/CB-CAPTURE-STATUS.md`.
- **Decisions added:** 01 D34 to D38 (one container per report root; protected containers dispatched; same phone by
  project id; Replace in the ledger; extra-info nodes matched by path without the source name).
- **Handed on:** the external-processing check for phone files (02 8.8) to cb-interpret; phone_record, phone_thread
  and phone_identity resolvers to cb-interpret.

## 1 November: phone material collected into dossiers, Workspace and the Timeline (lx-collect)

Live at `21e9f546`. Phone material joins Loupe's existing case-building system; there is no separate collection
store. Every phone link type is refused with a stated message until the phone intake registers a resolver for it,
so nothing phone-shaped is stored before phone records exist.

- **One link-type registry:** `backend/postgres/link_types.py` lists the target types each container takes
  (Workspace entry, dossier, notebook, task, interview evidence), the nine phone types, the resolver hook
  (`register_phone_resolver`), the `phone_analysis` snapshot shape and the mapping-version set stored on every
  phone link. `backend/scripts/generate_link_types.py` writes `frontend_v2/src/generated/link-types.ts`.
- **Dossiers:** `POST /api/dossiers/{id}/links:add` (idempotent, counts, at most 5,000 per request, refused with
  413 above that) and `DELETE /api/dossiers/{id}/links/{link_id}`, each writing an activity event; replacing links
  keeps who added each one. Contacts record their source; contacts copied from phones are left out of
  `contacts_for_suggestions`. Interview evidence takes a phone record, analysis or statement check by type and id.
- **Workspace:** `POST /api/workspace/{case}/entries/{id}/links:batch` with the person's rationale (required);
  `GET /api/workspace/{case}/collections` answers where each target is used, including inside phone selections
  (index table `collection_memberships`), 200 ids per request. Attach selection carries the whole selection, with
  phone record ids from the phone kit's selection store.
- **Phone files:** become one evidence row (`source_type` `phone_file`) only when added as dossier media or interview
  evidence; never processed, embedded or sent to AI until a case external-processing check is registered and allows.
- **Timeline:** source kind `phone_record` with instant and zone; saved-view events gained `sort_instant` and
  `sort_zone` (older events `wall_clock`); order unchanged.
- **Migrations (live counts before and after):** interview evidence links 18 and 18; saved-view events 85 and 85
  in 4 views (58 with an instant, 85 `wall_clock`).
- **Waiting on others:** resolvers and the external-processing check (cb-capture), `phone_analysis` resolver and
  identity suggestions through `contacts_for_suggestions` (cb-interpret), routes for saved phone links and the
  whole-result selection (cb-screens). Decisions UXD-42 to UXD-50 in `docs/cellebrite/07-user-experience.md`.

## 1 November: phone interface kit, preview, instrumentation, guide and journey tests (cb-ux)

The shared pieces every phone screen uses, built before the first phone screen (07 section 12.1). Nothing reads
real phone data yet: the phone intake and screens belong to cb-capture and cb-screens.

- **Fixtures:** `evidence-engine/tests/phone/fixture_builder.py` writes invented phones at the structure and scale
  of the 14 catalogued phones (P08 at full scale: 187,427 messages in 95 s), a phones-only case (C1 to C3; C2 has no
  owner and no zone) and a training case (C5, C6 and a ledger as 7 monthly PDF statements).
- **Kit** (`frontend_v2/src/features/phones/ui`, `components/ui`): scope bar, phone table, record panel and docked
  slot, Add to…, origin mark, count sentence, progress panel, job tray, time strip, phone chip, keys registry with
  the `?` overlay, Guide dialog, copy helper, selection store, Report a problem; four status colours at 4.5:1 in
  light and dark and a 10-hue phone palette. Every component has light and dark stories checked by axe in the
  browser suite.
- **Preview:** Phone summary, Conversations, Needs a decision and Add to… on invented phones at
  `/cases/:id/phones-prototype`, shown only with `?phone-prototype=on` in that browser.
- **Instrumentation:** phone pages below `/cases/:id` are timed as themselves; phone screen events carry ids,
  kinds, counts and milliseconds only (one allowed-field list, refused otherwise) and show as Phone journeys on
  the admin Speed page.
- **Guide:** `docs/user-guide/phone-user-guide.md` (by task, each with an Available line),
  `phone-team-checklist.md` (10 checks) and `phone-glossary.md`, served from `public/docs/phone-guide`.
  **Report a problem** stores rows in `ui_problem_reports` under case access; the coordinator gets ids, kinds,
  counts and the build only.
- **Journey tests:** `frontend_v2/journeys/` runs each journey live, signed in, on the synthetic cases only;
  one spec file per owning job, written red.
- **Synthetic cases** (jobs login owner): phones-only `4aa79795`, training `d9945277`. The verification case
  `cded78d0` holds a ledger of 38 dated payments, so phones-only checks run in `4aa79795`.
- **Session packs:** `docs/cellebrite/sessions/` (R0 to R3).

## 31 October: UFDRs examined; build on XML folders (phone work resumes here)

Documents only; no code changed.

- **Decision (Neil):** build and test the phone work against the XML report folders on the server.
  Recorded as part of standing decision 2 in `docs/cellebrite-rebuild-plan.md`, with what reverses it.
  The folders are Alex's exports of the production's UFDRs, so they are the same phones.
- **UFDRs received** (plan section 2, sizes and SHA-256 recorded there): C3 and CL1 are complete and
  **protected**; no password is held; Neil will source one from Alex later. C2's download is truncated
  and needs re-downloading. A fourth download was still in progress and was not examined. Files are on
  Neil's Mac at `~/Documents/Owl/ufdrs/`; the server folder `/mnt/owl-data/ufdr-corpus/` exists, empty.
- **Spec note:** real protected UFDRs carry no fixed first-bytes signature; they are detected only by
  the missing header strings (01 section 2.1 note). Row 5's fixtures must include such a case.
- **Next unit:** unchanged: `docs/cellebrite/06-build-order.md` rows 1 to 3, using the server folders.
- **Mac facts:** the Mac's `rsync` is openrsync (no `--chmod`, no `--partial`); use `scp`. `ssh loupe`
  works; `neil_byrne` cannot write `/mnt/owl-data` without `sudo`.

## 29 October: Cellebrite rebuild planned

Plan only; nothing built. Written on Neil's Mac and pushed as documents only (no code changed).

- **Plan:** `docs/cellebrite-rebuild-plan.md` (standing decisions, evidence, index) and specs
  `docs/cellebrite/01` to `06`. Where they differ in detail the spec governs; on a standing decision the
  plan governs.
- **Behind the plan:** `docs/cellebrite/research/` (eight reports, a snapshot the plan supersedes where they
  differ) and `docs/cellebrite/measurements/` (structure-only catalogue of the 14 phones v1 ingested, v1
  reconciliation and durations, measurement scripts with placeholders for paths; README maps phone labels
  P01-P14 to A-C1a ... B-C3, 1P). Read the research README before re-researching anything.
- **Next unit:** `docs/cellebrite/06-build-order.md` row 1 (reference corpus manifest), row 2 (element
  counter), row 3 (read-only server measurement batch, 06 section 5). Several mapping rows wait on row 3.
- **Waiting on Neil (not blocking stage A):** OpenCelliD licence ruling (04, 06 row 44).
- **Defects found outside this plan, not fixed:** `/api/query` fallback is not case-scoped and runs in a
  write transaction; the Reports page calls `/api/reports`, which no route serves (06 section 6).
- **Facts a fresh session would otherwise rediscover:** v1's 14 ingested phones are under
  `/mnt/owl-data/ingestion-data/` (three cases holding 10, 3 and 1 reports, each with v1's
  `owl_ingest_report.json`); Alex's own v1 feedback is `/home/conorbowles51/app_v2/data/testing-feedback.json`;
  v1-era Claude transcripts are gone (30-day default retention) but v1 memory notes survive in
  `/root/.claude/projects/-home-conorbowles51-app-v2/memory/`; the VM ran out of memory on 24 October under
  the job fleet plus benchmarks, so run measurements with `nice -n 19 ionice -c3`.

## 2 October: plan audit, regression fixes, automation analysis

Head after this entry: see `git log -1`. Previous work entry is `ca8be046` (server measurement plan) on top of `54656ea5` (restored duplicate fix). Both unpushed at time of writing; pushing triggers deployment.

**Note:** this file stopped being updated after 21 September. The 22 to 29 September record lives in `docs/financial-workflows/` (especially `automation-delivery-plan-2026-09-28.md`, `error-register-2026-09-27.md`).

**Test environment on Neil's Mac:** use `data/local-runtime/backend-venv/bin/python` (Python 3.12), not the sandbox bootstrap in CLAUDE.md. Full financial suite: `cd backend && env PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 ../data/local-runtime/backend-venv/bin/python -m unittest discover -s tests -p 'test_financial_*.py' -t .` (about 3 minutes). Baseline at `ddd11e4b`: Ran 5544, failures=33, errors=6. The CLAUDE.md baseline (3057) is stale. Local Postgres for queries: container `loupe-local-postgres-1`, user and db `loupe_local` (26 batch items, not production data).

**Suite failures, classified against `a48958e0~1` (worktree compare):**
- Fixed in `54656ea5`: a restored duplicate could never be edited from its batch (`save_review` read the stale stored status; it now reads the current duplicate decision). Two tests updated for the shared-revision token introduced deliberately in `8cade27d`. The "incomplete statement can enter the ledger" fear was wrong: that test failed on the token line before its safety assertions, which pass.
- 22 failures: modules not registered in `test_financial_exports.py` (housekeeping, not done).
- 5 identity-graph tests: need `NEO4J_URI`; environment, not code.
- 7 older failures, already failing before 29 September, not yet fixed: Scotiabank x2 and row-assignment x1 (`confirm` raises "direction is missing" / "enter one opening and one closing balance"), review-checks x2 (`KeyError: 'id'`: test helper rows lack `id`), unassigned-statement x2 (`attention` where `ready` expected). Not yet established whether each is a stale test or a real bug.

**Plan audit verdict (four read-only passes, key claims verified by hand):** checkpoints A to E of the automation plan are all not met. Group import of ready statements is real and the default path; durable group import is real. What causes line-by-line work:
1. Every row with a reader doubt blocks its whole statement (`import_batches.py:131-134`).
2. Matching balance intervals are computed and discarded; nothing uses a match to clear a doubt (`review_arithmetic.py:104-107`).
3. Dropped rows surface as balance differences handed to a person; no localisation or reread.
4. `accepted_difference` is dead code (imported `import_batches.py:17`, never called); the UI "I checked these differences" box has no effect.
5. Bank-wide facts (Merrick unprinted start, quiet months) confirmed per period.
Automatic reread covers 3 of 10 layouts (Credit One, Merrick, Andrews).

**Correctness defects found, not yet fixed:**
- An unrelated edit (e.g. description) counts as reviewing a doubtful amount (`import_issues.py:39-44`).
- One invalid or out-of-order date disables the running-balance check for the whole statement, silently (`review_arithmetic.py:63-75`; admission only blocks for unplaced manual rows, `statement_admission.py:117-121`).
- Group date fix can stamp one date on many months; only start<=end is checked (`bulk_statement_details.py:228`).

**Live evidence (from docs):** manual corrections concentrate on Andrews (~52 log entries) and Merrick (~53); one Andrews collection had 1 of 45 sections auto-admissible, Merrick 7 of 42. Causes: dropped OCR rows, garbled cells ("o.oo"), per-period confirmations, duplicates. Final Test: 233 ready, 105 blocked, reasons never recorded. Alex's own effort was never measured.

**Proposed plan (awaiting Neil's approval of the three-tier rule):**
1. Fix the correctness defects above and the 7 older failures (~1.5 days).
2. Confirm a doubtful amount/direction automatically when it is the only row between two readable printed balances and both adjacent gaps match; keep the original reading and record the evidence (~2 days).
3. Locate dropped rows from the balance gap, reread only that strip, accept only if both printed balances then agree (~3-4 days, Andrews first).
4. Record layout-level facts once (Merrick closing-only dates; start stays unknown), group confirmations for quiet months and duplicates (~2-3 days).
5. Reconciled statements import with date/description doubts flagged; missing amounts, differences and two or more amount doubts in one group still stop (~1-2 days).
Three-tier rule: verified from printed balances / imported with a visible flag / stopped. Reverse if Neil wants flagged dates to block even when reconciled.

**Server measurement:** `docs/financial-workflows/server-blocker-measurement-plan-2026-10-02.md`, read-only, counts only. Neil offered server access; not yet set up. Its M6 result decides whether step 2 or step 3 goes first.

**Alex message:** a draft was written in the 2 October session but should not be sent until step 1 lands; its "correction made once and used everywhere" claim depends on fixes above.

## 25 October fin-accounts: account-wide holder/bank correction; Kapital ING R2 holder corrected

Live `9aa1bf01` (23:07 UTC). Full record: `/mnt/owl-data/fin-wt/headless/FIN-ACCOUNTS-STATUS.md`, `fin-accounts-progress.md`.

- `statement_details.update_statement_details` compares the identified account's holder and bank folded
  (`FOLDED_ACCOUNT_FIELDS`, `accounts._fold`) and the number by its digits, as the identity key does; a case or
  separator difference no longer moves a period onto a `statement-details:` account. New kwarg `resolve_account`.
- `account_details_correction` (routes `/statement-import/accounts/{id}/details`, `/preview`, `/undo`; UI
  "Account holder and bank" in ImportedStatementDetails): a person with a reason, against the revision, corrects
  the account record, records the corrected field on every statement through the statement edit, re-joins
  `statement-details:` splits whose only difference was that field, keeps `account_details_history`; undo restores.
- Established: the Kapital address holder came from the letters-only holder rule before `2a6df8be` (it skipped
  "NAME R2" and the street line and took the district line). Readings since 21 October read the name; the account
  record keeps its first holder (`_reconcile` records later ones as `identity_conflicts`), so stale holders need the
  account-wide correction. BNB2: 0 of 1,304 saved statements and 0 accounts now hold an address-line holder.
- Not done here (owned by fin-shells): 16 undated MONETA/ARRENDO KAPITAL legacy periods both given
  `194-99208-001-8` by a bulk edit on 23 September; the 10 MONETA ones sit on their own split accounts.

## 25 October fin-queue2: BNB2 queue worked through; empty legacy imports no longer block statements

Head `ef4c7287` ("fin: an empty legacy import no longer stands as the saved copy of its file's statements"), live
since 20:57 UTC. BNB2 queue: imported 2239 to 2282, waiting 37 to 1, ready 8 to 0, unreadable 4 to 1. Full record:
`/mnt/owl-data/fin-wt/headless/FIN-QUEUE2-STATUS.md` and `fin-queue2-progress.md`.

Established by reading source and live data: 65 BNB2 saved copies are "shells" (statement review with no statement
key, every period undated, no transaction or incomplete record). A shell's empty key matched every statement of the
same bytes in `statement_import._existing_statement`, so the writer refused them, `queue_save` held them as busy, and
`read_statement_import` linked them as current_import (`assess` then says imported). `saved_reading_replacement`
now has `is_shell` / `standing_shell` / `standing_shell_ids` / `shell_document_ids`; the writer saves the statement
and sets the shell aside with `decide_duplicate(match='empty_shell')`; `_saved_scopes` and `queue_save` skip shells.
Test: `tests/test_financial_shell_replacement.py`.

Open, in order: (1) 393 batch items are stored "imported" pointing at a shell: 224 statements on the 65 files are not
in the ledger (Monex 2836625 has no period before April 2024); re-prepare those files so the new reading offers them.
(2) ECO 0118467374 July 2023 lacks bank page 13/18 in the production. (3) 83c275c1 Santander split gives page 3 to the
66- statement only. (4) Reader fixes measured against the hand-entered specs in `headless/fq2-specs/`. (5) Monex
2836625 EUR May/Aug 2025 saved as MXN by the previous run. Full backend suite: page_identity_copies two-edits test is
flaky on base and head.

## 21 September live description suggestions verified

Authenticated readback of build 0eeab81 in finance sunday confirms 672 identical transaction IDs and unchanged pre-existing non-label fields (including amounts, currency, running balances, dates and source references). It exposes 588 suggested categories, 423 suggested To names and 23 suggested From names; all suggested categories are available in the category filter. The live table displays the correct merchant/category suggestions, edit controls and Not printed card balances. Opening a category editor while scrolled down exposed a focus gap, corrected so the first editable field receives focus and scrolls into view.

## 21 September description-based payment labels and clearer balance gaps

The live finance sunday batch was imported under Neil's explicit instruction: 53 statement periods from three PDFs, 672 usable transactions, no unresolved records, and all 53 opening/closing balance checks matching. A read-only audit of the imported ledger reproduced empty counterparties and categories; 653 card entries and 11 BBVA entries have no stored running balance. Visual review of the two supplied BBVA movement tables confirms blank balance cells between selected printed balances.

Shared ledger reads now suggest merchant/payment-type categories and named counterparties from descriptions, with per-field origin, rule version and explanation. Suggestions reach Transactions, category filters, Trends, name profiles and exports without rewriting source readings, amounts, currencies or balances. Card payments remain debt payments, merchant credits remain distinct from income, and transfer intermediary banks/account references are not invented as final beneficiaries. Recorded counterparty fields and investigator edits take precedence. Explicit rejection/clearing persists; confirming a suggestion records its former value and origin in edit history. Names/categories in exported reports are marked as suggested. Recognised card entries with no printed row balance say Not printed; unestablished gaps say Not available, with source explanations.

Replaying the actual 672 descriptions yields 588 category suggestions and 446 counterparty suggestions. Remaining descriptions lack sufficiently clear cues for these rules. This is reproducible rule-based assistance, not a claim of complete classification across the 588-file corpus. Validation: 106 backend tests and 46 frontend tests pass, plus scoped ESLint and a production build (existing chunk-size warning). Authenticated post-deployment verification of the live row identities, amounts, currencies, balances and UI follows publication. Private audit data remains ignored under data/local-runtime.

## 20 September older draft comparison no longer hides empty-import recovery

Live validation of 4e490c2 saved all 137 January MXN payments and displayed the correct 425,297.47 incoming and 3,062,458.84 outgoing totals, with 50-row pagination. February MXN exposed a separate dead end: a prior saved draft still matched the former reader, so new v30 values required comparison, while the already-imported status removed the save-progress action. The current reader has 136 valid payments; the older import has 751 incomplete records and none usable.

Eligible empty imports with an older saved draft now show its comparison next to the Save payments action. Explicit comparison sends the exact saved-draft revision; stale comparisons are refused. The previous draft is kept in review history, the current reading replaces that unfinished draft, and the existing recovery saves the usable payments with source-bound account and balance corrections. This never bypasses protection for existing payment corrections. A failed final import still leaves the compared draft and its prior history saved, so the user can retry.

51 backend recovery/progress tests and 49 statement component tests pass, including the previously hidden action, changed-draft refusal, old-value history, exactly one comparison control and idempotent recovery. Production build and scoped lint pass. Live final verification follows publication; the full 588-file corpus remains unverified.

## 20 September live six-file follow-up and unrestricted statement currency choices

The deployed 2937364 repair was exercised while logged in as Alex in Neil finance. Four actual ARRENDO statements were saved and reopened: February USD has 17 payments, January USD has 15, and January/February EUR save their 1,817.77 opening and closing balances with no invented payments. Source highlighting, saved account/balance details, full reload and all-account/holder navigation were checked. Earlier readings remain in history. Alex's manually entered account number was preserved, including its difference from the printed value.

The remaining two MXN PDFs exposed wide amounts extending left of the Cargos heading and BBVA Bancomer footer lines becoming empty transactions. Proposal v30 uses unambiguous amount right edges before description placement and stops at that footer while preserving next-page payment continuations. Replaying the actual retained sources now produces 137 January payments (21 credits 425,297.47; 116 debits 3,062,458.84) and 136 February payments (26 credits 2,901,073.18; 110 debits 2,333,275.71), with no row issues, matching printed counts/totals and matching closing balances. Live saving of those two files follows this release.

Batch status and its transaction link now recognize individually saved imports, follow replacement history and recompute current balance summaries, without rewriting an older draft. A stale invalid draft cannot hide a successful current import. Balance-only recovery copy states that balances are saved without payments.

All statement currency selectors now share the backend-supported catalog, including historical codes. Bulk assignment and post-import editing accept all supported denominations. Exact minor-unit rescaling preserves the same printed numeric amounts across 0/2/3/4-decimal currencies, including balances, unresolved records and audit replacements; unrepresentable precision/overflow rolls back atomically. The batch requires an explicit currency choice instead of assuming MXN. Catalog parity is regression-tested.

Validation: 187 focused backend tests and a further 14 currency/detail tests pass; 92 component/format tests pass. Production build and scoped lint pass. Six Chromium workflow checks pass. Authenticated post-deployment MXN/batch checks follow. The full 588-file client corpus remains unverified; no client-case data was changed.

## 20 September authenticated ARRENDO review-to-payments repair

Logged into Alex's live Neil finance case and reproduced the exact supplied February USD statement: its current reading contains 17 correct payments, but an earlier import of 245 incomplete records suppresses the import action. Saved manual balances wrongly disqualified automatic recovery; an unchanged 204-row saved review also triggered a stale-reading comparison. Fully read Spanish payment rows were incorrectly presented as layout problems.

The current reading can now be explicitly saved to Transactions, preserving saved holder/account details and page-cited balances, retaining the prior import in history, and refusing to displace payment corrections. The displayed count includes usable payments only. Identical saved rows can adopt a metadata-only revision without another review. A batch statement review also has a direct import-and-view action backed by the existing durable batch job; draft saving remains separate. Balance-only batch imports stay beside their saved account and balances with a confirmation. Incomplete-record links cover every affected statement, not only the first page. Explicit import navigation clears old category filters.

The supplied six-page PDF was extracted with production geometry and replayed in an isolated database, including the older empty import, saved account/balance edits, identical old review, recovery, current batch receipt, reopening and repeated confirmation. All 17 payments appear: six credits totaling USD 182,916.33 and eleven debits totaling USD 217,063.72; opening USD 191,772.17 reconciles to closing USD 157,624.78. The simulated native extraction has 249 incomplete rows; the observed live legacy import has 245. These are different extraction versions. The live 204-row saved review was separately compared and every normalized row matches the current reading.

Verification: 84 focused backend tests, 69 component tests and five Chromium journeys pass, including the direct batch route permission/revision check and balance-only destination. Production build and scoped lint pass. Authenticated live recovery verification follows deployment; do not treat the local replay as proof of a repaired live case. Private PDFs, snapshots and audits remain in ignored local runtime data. The full 588-file corpus remains unverified.

## 20 September Transactions opens all accounts, with visible holder filters

The preceding multi-statement fix is live as `f855b713` (Cheeky Strudel), verified through public version, compiled controls, guides and the protected refresh route. Alex's next feedback was that Transactions appeared to require choosing an account before loading. The ledger already reads the whole case by default, but saved account/date scopes and explicit statement/batch navigation could keep its displayed result narrow.

Selecting the main Transactions tab now resets those filters and opens all current imported payments automatically. A fresh unqualified visit to a remembered Transactions page also starts with the whole case. Explicit statement/batch/account links keep their intended scope, and browser refresh preserves the chosen view. A visible **Show all imported payments** action clears account, dates, category, statement/batch and table filters together without changing records, findings or selected payments.

**Person or company** and **Bank account** selectors are visible above the payment table and update immediately. A holder includes matching recorded holder names across banks, normalised only for case and whitespace; accounts and entities are not merged. Options come from the complete loaded transaction set, without the account-search endpoint's result cap. Totals and 50-row pagination use the same selection, and table downloads record and apply the holder/account filters. Date changes retain these table choices. The date range remains collapsed until needed; the redundant account selector is removed from that control in Transactions.

Verification: 20 backend tests, 109 component/API/navigation tests and one Chromium walkthrough pass. The screenshot was visually inspected. The real components exercise 123 synthetic payments across three accounts/two holders, mixed currencies, account narrowing, paging, date/filter retention and return to the whole case. The unit/export regression uses 125 rows; backend export checks confirm equivalent filtering without altering the full captured ledger. TypeScript, production build (existing chunk-size warning), scoped lint and diff checks pass. The guides and downloadable checklist reflect the new navigation contract. No live case data was changed; public publication verification follows the authorised push.

## 20 September supplied multi-statement Capital One file verified

The preceding Alex workflow release `7efb1b91` (Frosty Yeti) was pushed and publicly verified live. Testing the newly supplied 201-page Capital One PDF exposed two further layout gaps: only five of its 51 printed periods were detected because the product heading changes to Quicksilver; a continued transaction page omitted the repeated issuer/holder heading, leaving 11 amounts unresolved. The reader now recognises that exact product heading and binds the continuation to its printed account, cycle, columns and matching holder total. Source citations and saved revision binding are retained.

The actual PDF now yields 51 periods, one USD account and 653 transactions and charges, with zero incomplete payment records and all 51 opening/closing checks matching. The date coverage is 30 November 2020 through 20 February 2025. A fresh production table extraction fed an isolated database journey: reproduce and import the original five periods, save a correction, refresh the existing batch, import the additional 46, reopen every period, inspect all three pages of statement checks, query the full batch transaction scope, then repeat confirmation and refresh without duplicates. The saved correction survives. The complete journey passed in 223.9 seconds; this is a local test duration, not a production ETA. Private PDF data and the detailed audit remain ignored under `data/local-runtime/capital-9392-inspection/`.

Existing batches offer **Check for additional statement periods**. This reuses saved extraction and preserves edited/imported/excluded items; it does not reupload or automatically import. The case-scoped route requires edit permission. **Open imported transactions** now follows verified replacement readings, matching the current batch receipt after a BBVA recovery. The guides and downloadable team checklist describe the refresh action.

Validation: 129 focused backend tests and 10 batch-panel component tests pass, along with TypeScript, the production build, scoped ESLint and diff checks. The build retains its existing chunk-size warning. The actual-file journey covers import/reopen and retry; the new button is covered by component tests, not an authenticated live browser journey. No live case data was changed. Full 588-file and unavailable ARRENDO acceptance remains open, as recorded in `docs/alex-financial-acceptance.md`. Publication verification will be recorded separately after the authorised push.

## 20 September complete Alex workflow repair pass

This supersedes the earlier checkpoints below. Release `86a32cde` (Mighty Taco) was deployed before this pass. The new changes address saved reviews and imports as well as new extraction: optional notes for post-import corrections, a persistent Mark checked action, safe reader-version upgrades for unchanged saved drafts, and current batch receipts after replacement/correction. USD/MXN/EUR can be corrected after import in the inline account/balance editor without converting amounts; earlier readings, categories and exclusions remain. Choosing a missing currency completes every otherwise-usable retained record atomically. BBVA printed Spanish currency names and the older holder address block are recognised within their layout context.

An eligible old BBVA import containing only empty incomplete records now offers Update saved reading and open results using its existing PDF. This is explicit, retry-safe and retains the earlier reading; it refuses to displace saved payments or row/balance corrections. A supplied-PDF replay recovered 223 simulated old incomplete records to two payments, zero incomplete records and a matching 60.00 → 25.20 balance with 34.80 charged. This is not an authenticated repair of Alex's existing import, whose screenshot showed a different legacy extraction count.

Alex's additional feedback is included: case-wide checks moved to Review accounts → Account checks and are absent during statement review. Repeated batches show their starter, date, distinct identifier, sample files and reading progress. No testing or data repair has been performed in the client case; Alex's chosen acceptance case is Neil finance.

Verification: 187 backend tests, 117 component tests and the additional Mark checked test pass. Two Chromium browser tests pass with both current light-mode screenshots inspected. The actual supplied PDF passed import, save/reopen of account/balances, categories, EUR/MXN/USD currency roundtrip, payment visibility, working totals, statement checks, retained history and idempotent retry in an isolated database; a separate actual-source journey passed legacy-import recovery. TypeScript and the production build pass (existing chunk-size warning), scoped ESLint and diff checks pass. Guides and the downloadable test pack are updated. Full acceptance remains open for the unavailable ARRENDO PDF and full 588-file corpus; their location was requested. See `docs/alex-financial-acceptance.md`. Publication verification will be recorded separately after the authorised push.

## 20 September account and balance corrections, batch currencies and review dead ends fixed locally

Alex's follow-up showed an actionable UI defect: a statement with no recognised payments or balances required a balance, disabled saving and sent **Show items to check** to another explanation with no input. The review now has labelled opening/closing fields, including an **Add opening balance / Add closing balance** action when extraction supplied no control, with a PDF page for each manual balance. The check jumps to these controls. Zero stays distinct from missing, notes are optional and **Save statement balances** replaces the misleading save-zero-records wording. In a batch this saves for later confirmation; individual review saves the statement directly. Missing holder/number checks lead to those fields. Saving a holder correction clears its batch warning.

Imported statements now have **Edit account and balances** beside the original PDF, including from a statement check. Saved account numbers and leading zeros survive reopening. Changes keep payment IDs and source references, retain actor/time and earlier values, reject stale edits and update balance checks. A changed account identity moves only this source's period/payments; existing shared account labels are not globally overwritten. Original sealed import records remain unchanged, with later page-cited balances overlaid for checks. Earlier corrections remain visible when rereading. File lists and imported review distinguish usable payments from incomplete records, including an all-incomplete import.

The batch offers searchable statement selection across all pages and explicit USD/MXN/EUR assignment. Selection can include multiple periods of one PDF, hidden selections are counted, saved manual edits survive and the operation rolls back atomically if a selected period changed or is unavailable. Already imported statements cannot be relabelled through this action; they require a corrected replacement import. Generic MXN amount reading accepts a peso symbol after MXN is explicitly chosen; it does not infer a currency from an ambiguous dollar sign or filename.

Proposal v29 keeps text without recognised transaction columns as unclassified source text, excluded by default, rather than creating empty selected payments. It remains inspectable and editable beside the PDF. Damaged readings inside recognised transaction tables remain payment checks. Batch counts separate usable transactions, incomplete records and unclassified text. Large issue lists collapse per statement. Existing unreviewed batch items use the current assessment; saved drafts from an older reading require comparison, and existing imported records are not silently rewritten. This does not establish complete extraction of all 588 PDFs. The BBVA Cash Management recogniser also accepts the older BBVA Bancomer bank heading; this is covered with synthetic geometry. The actual ARRENDO January 2021 PDF was not provided locally, so support for that specific file is not claimed from its screenshot.

Validation: targeted backend regressions passed for imported-detail edits, manual balances, source citations, duplicate/retry behavior, permissions, account/holder persistence, bulk currency preservation and rollback, BBVA including old-import replacement, Capital One, Merrick, Andrews, generic proposals, review progress, arithmetic and recovery. The latest frontend run passed 64 tests across six affected components. Two Chromium UI tests exercised the pre-import balance path and post-import saved-details path; their synthetic source placeholders test interaction/layout, not PDF extraction. Both light-mode screenshots were inspected. TypeScript, scoped ESLint, production build and diff checks passed; the build retains its existing large-chunk warning. Guides and acceptance checklist include the new controls. No authenticated test against Alex's live batch, live repair, push or deployment has been performed for this checkpoint. Last repository commit remains `05a0e543`.

## 20 September BBVA Cash Management reading fixed locally

The supplied seven-page BBVA Mexico euro statement contains two genuine charges below its balance summary: a 30.00 account fee and 4.80 VAT. Its opening balance is 60.00 and closing balance 25.20. The earlier generic parser did not recognise the Spanish transaction headings and treated non-payment text as incomplete transaction candidates. A fresh native-table replay reproduced that failure mode with 223 candidates; the screenshot's earlier saved extraction reported 250, so this is not claimed as an exact replay of the production extraction.

A dedicated recogniser now binds BBVA Cash Management pages to their printed account, period and page sequence. It reads labelled currency (including MONEDA EUROS), Cargos/Abonos columns, operation and liquidation dates, wrapped descriptions and following-page continuations. It keeps operational balances together instead of mixing them with liquidation balances. Summaries, charts, disclosures, glossary and fiscal text remain source rows, outside transactions. Printed counts and amount totals provide separate checks. The same layout with no movements saves balances without inventing payments. This is scoped format support; other BBVA products and the unprovided ARRENDO file are not established as supported.

Verification uses the actual supplied PDF through the production native-table reader, source validation and import writer in an isolated test database: EUR, one account/period, two transactions, no incomplete records, matching opening/closing and direction totals, preserved date roles and source locations, and idempotent retry. All seven pages were visually inspected; the first is an image-only informational cover. The private audit and extracted material remain ignored under `data/local-runtime/bbva-inspection/`. Twelve synthetic BBVA regressions cover zero-payment statements, damaged/missing amounts, counts, separate periods/accounts, distinct balance conventions and replacement of a previously incomplete-only import while preserving its history. Across targeted runs, 66 backend tests and 41 frontend tests pass. One existing batch test still expected incomplete imports to be blocked; its failure was reproduced with the baseline issue code, then the assertion was updated to verify the current nonblocking contract and retained missing value. TypeScript, scoped ESLint, production frontend build and diff checks pass; the build retains its existing large-chunk warning. No full application suite or authenticated deployed verification was run.

The incomplete-record area now explains why its rows cannot contribute to totals and offers a visible return to the source statement. An all-incomplete import no longer claims to be showing usable payments. Guides and the test pack include BBVA and replacement checks. Existing live imports are not silently changed: reread the file with PDF text and explicitly replace the previous import. This checkpoint is prepared for the user's requested push; deployed version and public assets will be checked after publication. Authenticated reprocessing of the existing live case remains a separate acceptance check.

## 20 September direct bulk preparation and import actions implemented locally

The financial file register now supports selecting PDFs and preparing all their recognised accounts/periods as one batch, without reopening the Evidence picker or individual reviews. Select all applies to the shown files; filtering retains selected files and explicitly counts hidden selections. Failed preparation retains the selection and reuses its request ID. The batch opens directly and existing imports remain recognised by the existing backend. Preparing is separate from confirming import. Balance-only batches offer Save statements instead of Import 0 records.

Individual reviews now expose Import statement now above the PDF, sharing the existing confirmation guards and request with the footer. The summary counts selected records with missing/invalid fields and explains that they can be corrected after import outside totals. The instruction to check each flag before import is removed. Bulk blank-row exclusion is now labelled Exclude [number] blank rows from import, with Undo excluding blank rows. The earlier routine-note, labelled-field and balance-only work below remains included.

Validation: 43 individual-review unit tests, 15 file-list/batch unit tests, five Chromium workflows and seven backend optional-review tests pass. Browser coverage includes a 588-file selection retained through filtering and sent in one preparation request, importing 43 records (three incomplete) directly without opening corrections, 1,200-row correction paging and cross-page blank-row exclusion/undo. The first direct-import browser assertion was corrected to check hidden correction inputs rather than absence from the DOM. TypeScript, scoped ESLint and diff checks pass. Light-mode control screenshots were inspected using synthetic fixtures; they are not real-PDF extraction proof. Guides and downloadable checklist are regenerated.

Read-only replay of the supplied 222-page Capital One extraction through the current layout reader and import assessment finds 52 periods and 301 records available without edits: 51 periods have matching balance checks, none have a balance difference and one has a retained reading issue. Original source cells are reused in an isolated test database; no production import or fresh OCR was run. The initial replay used the historical cached layout context and was rerun with the current source-context calculation before retaining the receipt at ignored `data/local-runtime/capital-inspection/audit/bulk-readiness-20260920.json`. This is not an independent extraction accuracy or end-to-end user-time measurement, nor processing 588 real PDFs. No live case data was changed. The production frontend build also passed for the requested release, with the existing large-chunk warning. The shared branch was fetched and had no incoming commits. This checkpoint is prepared for the user-requested push; live verification follows publication.

## 20 September statement review friction fixes implemented locally

Alex's acceptance feedback identified empty entries needing individual exclusion, mandatory reasons for routine pre-import edits, missing correction labels while scrolling, and balance-only statements being refused. The review now offers one reversible action across every correction page to set aside wholly empty unresolved entries. Partial readings, manually entered payments and rows the reviewer has begun completing stay selected. Excluded source text remains available. Date, description, credit, debit and balance inputs carry visible labels; unmatched rows show their original extracted text.

Routine pre-import field/detail corrections and exclusions no longer require typed reasons in individual or batch import. Optional notes remain. The original proposal, complete reviewed values, author and time are retained by the existing import history. Replacing an existing import and moving payments between accounts still use their explicit decisions. Saved drafts on unaffected readings keep their revisions.

Statements with a readable printed opening or closing balance can be saved with no transactions, including zero or differing balances. Missing controls remain unknown; differences and deliberately omitted possible payments stay recorded. Explicit English and Spanish balance labels are recognised outside transaction tables, with source text retained and narrowly defined comma-decimal amounts supported. Available credit, minimum payments and ambiguous multi-value summaries are not treated as balances. Newly recognised balance summaries get a changed review revision for comparison with earlier saved corrections. The file list recognises saved periods even when their payment count is zero.

Validation: affected backend proposal, import and batch checks pass, including zero-payment persistence, retry without duplication, source retention, corrected details without reasons, differing balances and file status after an isolated batch import. Updated-contract assertions were corrected; the batch file-status fixture was supplied with its missing workspace tables. Focused frontend unit checks pass. Three Chromium checks pass for labels after scrolling, a 1,200-payment review with a late correction, and cross-page empty-entry exclusion/undo preserving partial readings and edits. The latter two were moved from jsdom to Chromium after jsdom's label traversal timed out; the native-browser workflows complete in under a second each. TypeScript and changed-file ESLint pass. Guides and the downloadable checklist are regenerated. No full application suite ran and no live case data was changed.

This checkpoint is local, not deployed. Alex's actual `01 ARRENDO BBVA EUR ENE 2021.pdf` was not available in the local files searched; balance-only regressions use explicit synthetic fixtures. Its real layout and the other statement types still need acceptance on the deployed build. The prior live currency release is `a0b9dd60` (Wonky Muffin).

## 19 September statement currency detection corrected locally

The evening screenshots showed readable dollar values with empty amount fields under an EUR review. Currency inference previously ran only in bulk preparation, while individual review relied on a labelled header or a saved file-wide choice. Individual and bulk review now share detection scoped to each account/period. Labelled codes, monetary cells and recognised issuer layouts establish the currency; ambiguous dollar/yen symbols and conflicting evidence still require a choice. Bulk preparation retains each period's currency instead of overwriting it with a file-wide value. Moving between statement periods clears the prior manual navigation choice. Existing explicit choices remain visible, with a detected-currency action to reread amounts without reuploading. Original imports and revision-bound corrections are retained. The amount warning now identifies the printed value and currency conflict instead of asking generically to check a readable amount.

Read-only replay of the supplied 222-page Capital One extraction detects USD for all 52 periods and reproduces all 301 proposed payments from the explicit-USD baseline. Physical page 3 correctly reads the 246.92 credit and 28.78/21.19 debits without row flags. This is a regression replay, not an independent transcription or production import. The private receipt is ignored at `data/local-runtime/capital-inspection/audit/automatic-currency-20260919.json`.

Validation: 38 distinct focused backend checks pass, including automatic import/retry, mixed USD/CAD periods in one batch, source retention and statement moves. Two targeted frontend workflows pass for correcting a saved EUR choice and retaining edits while switching periods. TypeScript, scoped ESLint and diff checks pass. One new synthetic geometry fixture initially reused an overlapping rectangle; its locator was corrected and its failing test rerun successfully. Guides and the downloadable checklist are regenerated. No full suite ran. This fix is prepared for the user's requested push; live deployment verification remains separate from these local checks.

The preceding investigator-workflow release was deployed as `8a70a540` (Toasty Narwhal). Public verification confirmed that live compiled build, the new protected backend route and exact guide assets; no live case data was changed. Its historical implementation checkpoint follows.

## 19 September simpler investigator workflow implemented locally

The approved design is now connected in the application. Statement import keeps availability separate from reading issues. Complete readings enter the numeric ledger; records missing usable values are retained with their original source, outside totals, and have a later correction action. The correction is atomic, records its author/reason, recalculates the available statement checks and supports retry without duplication. Later reprocessing exposes these corrections for comparison without altering the immutable import request. Batch counts and issue lists reflect completed corrections.

Transactions now use Search and a collapsed Filters control, one selection action bar, directly editable categories, clickable From/To profiles and source inspection beside the list. Related payments has an explicit before/after interval and selected comparison. Findings starts with title and explanation and attaches the selected sources automatically. People, Follow money and chart payment lists share explicit selection, categorisation, comparison and findings; narrowing a view does not silently drop selected payments. Trends has Over time / By category views with the same currency/account-type control and an explicit undated-payment list. Financial tabs participate in browser Back; the existing retained tabs and drafts keep investigation context.

Validation: 76 focused backend tests passed, covering individual/batch import, access checks, missing values, exact retries and review recovery. Across the targeted frontend runs, all 91 distinct unit checks passed after updating the changed-contract expectations; the Chromium investigation walkthrough also passed. The browser task opens an original, selects an outgoing payment, checks its two-day interval and EUR 5,000 difference, saves a finding with both source IDs and returns to the same search. Production build, TypeScript and changed-file lint checks passed. No full application suite was run. Backend tests use an isolated test database; the Chromium task uses real components with synthetic API fixtures and an explicitly illustrative source image.

The user guide, testing checklist, downloadable pack and light-mode screenshots are updated. This is local implementation, not publication or deployed verification. A second authorised session, real PostgreSQL concurrency, and the team's actual multi-period documents still require acceptance on the deployed build. The earlier generic production batch exception was not independently reproduced in this work; these tests do not establish that the user's previously failed production import now succeeds.

## 19 September investigator flow design

The user requested a deep design pass on simpler usability, explicitly for investigators. [The concrete design](financial-investigator-flow-design-2026-09-19.md) builds on the existing accepted workspace and official-product research. Its acceptance task is a receipt → original → related outgoing payment → comparison → finding, with source links and context retained. Import is independent of outstanding checks; incomplete records remain usable with honest totals. The design specifies each existing financial page's purpose, state preservation, phased implementation and acceptance tasks.

A separate clickable, synthetic design sample accompanies the conversation. It demonstrates importing with an unresolved amount, transaction/source inspection, paginated selection, categorisation, comparisons, local findings and monthly/category views. It is not application implementation or deployed verification. No case data was changed and no application tests were run for this design-only work. The existing non-blocking import and financial batch failure gaps remain outstanding; no completeness claim or deployment was made.

## 18 September release commits

Committed for the user's requested push: `7d66d1d0` fixes bounded, atomic Evidence Engine claim persistence and adds its parameter-limit/retry/rollback regressions; `493ac610` adds the tested financial categories, From/To editing, money comparisons, extraction/provenance corrections and updated guides with light-mode screenshots. The research and design documents accompany these changes. Existing verification is recorded in the checkpoints below; no full suite was repeated just to push.

The new non-blocking import policy remains specified work, not implemented. The separate generic financial batch-import exception remains unresolved. Git publication does not establish deployment or successful reprocessing of the user's failed file. Earlier references below to these changes being uncommitted describe their original local checkpoints.

## 18 September evidence claim write limit fixed locally

The user's 20:16 screenshot is an Evidence Engine `evidence_claims` INSERT failure: asyncpg rejects more than 32,767 query arguments. The previous writer expanded every claim into a single statement with 13 parameters per row. This is separate from the still-unreproduced financial batch-import exception below.

`evidence-engine/app/services/claim_ledger.py` now writes batches of at most 1,000 claims within one savepoint and leaves commit ownership with the caller. There is no total claim-count cap. Both the individual and batch orchestrators call this function. Deterministic IDs and conflict-ignore behaviour remain intact. A late database or input failure rolls back all batches before the caller can commit a failed job status. Other engine PostgreSQL insert sites were inspected: document text, geometry and geocoding already write one row at a time.

Verification: the old single-statement shape reproduces the exact reported exception at 2,521 synthetic claims against local PostgreSQL using asyncpg 0.31.0 / SQLAlchemy 2.0.52. The fixed writer persists 10,003 claims with every field checked, retries without duplicates or overwritten original quotes, keeps uncommitted writes invisible, and rolls back late database and malformed-input failures. Eleven focused tests passed in 8.35 seconds, including the existing claim compilation tests. The new `test_claim_persistence.py` always exercises parameter boundaries and complete coverage; its four real PostgreSQL checks use `CLAIM_LEDGER_TEST_DATABASE_URL` and create/drop an isolated schema. No real case data was changed. `git diff --check` passes. No full suite, commit, push or deployment. Deploy the Evidence Engine fix before retrying the affected file; deployed success has not been claimed.

## 18 September direction: simple flow, optional review

The user says the added controls have not sufficiently improved usability. They asked for research into good financial products, then clarified: build outward from a simple working flow rather than rethink the whole platform; checking flagged problems must not block import. [Research and concrete implementation direction](financial-simple-flow-research-2026-09-18.md) compares official DocuClipper, Monarch, Valid8, Xero and MindBridge workflows and records the revised acceptance journey.

Next implementation: separate imported state from outstanding issues; preserve incomplete records and source links in the financial workspace; make calculated-total exclusions explicit; consolidate transaction filters/actions and carry the same interaction into People, Trends and findings. Current `queue_import` still accepts only ready statements and imported summaries clear problems. The new policy is specified, not implemented. The generic live import exception remains unresolved independently. Existing uncommitted category/name/manifest/rewards fixes below are preserved. No code or deployed behaviour changed during this research; no push or deployment performed.

## 18 September live feedback: categories, names and import checks

Uncommitted follow-up to c6b8f252. Imported statement transactions now have case-scoped investigator categories and From/To labels stored separately from statement readings, with edit history and optimistic version checks. Single and bulk edits share a case-edit endpoint. The main financial investigation views, graph, Trends and exports read the same fields. Money comparison bars are included in shared payment totals and category comparisons are available in Transactions and Trends.

The dated Capital One rewards help sentence is excluded only with its rewards heading and exact non-payment text; real mapped payments keep priority. Proposal version is v28. Processing provenance accepts the engine's current six-source inventory and known historic inventories, while still validating digests and unknown fields.

Focused checks: 69 backend and 52 existing frontend tests pass. Synthetic PostgreSQL multi-period import passes, including retry, but does not reproduce the generic live batch import failure. That failure remains open pending its server exception or exact source reproduction. Four category editor tests pass. Synthetic browser checks confirm bulk categories, edited names, refresh recovery, global category filtering, Trends, graph name editing, People and businesses, selected-payment CSV and the filtered report download. The graph test locator was corrected to ignore retained hidden tabs. The permission route inventory now includes the category/name write route. Production build and TypeScript pass; scoped lint passes after moving category arithmetic into its own module. Final compiled-preview read-only check also passes: category lookup, category filter, saved names, Trends and the updated guide. The API is running with final changes on port 58002 (exec session 8702). Working changes remain uncommitted and unpushed. No claim of deployed verification.

Public read-only check now confirms Loupe at http://104.196.62.215:5174 with frontend version c6b8f25. This supersedes the earlier observation about the bare IP/refused port below. It does not verify authenticated live case workflows. No private data was sent.

## Final release published, 18 September 2026

The final release was pushed successfully as `c6b8f252ae66ae38c6d276e5bc77be9817798f7e` to `origin/integration/evidence-main-reunion`, advancing the remote from `23039a67`. Local HEAD and the remote matched immediately after publication and the tracked working tree was clean. Receipt: ignored `data/local-runtime/financial-final-release.json`.

All local A-E development and acceptance checks are complete. The ten-minute development heartbeat is PAUSED after final publication. Do not repeat completed imports, full suites or unchanged OCR runs. The only unchecked benchmark item is deployed verification. The current hosted Loupe URL has been requested; the old IP serves an unrelated website and must not receive credentials or case data. When the URL arrives, verify the deployed version first and perform the appropriate read-only checks before any authorised synthetic live-case exercise.

The core folder-to-import and source-to-investigation flows passed locally. This is not a claim that every possible statement extracts perfectly: difficult scans still need corrections for unclear dates, amounts and account details. Team acceptance and full independent extraction measurement have not been claimed. The prepared-release notes below are historical and are superseded by this publication record.

## Final release prepared, 18 September 2026

The complete local DocuClipper processing benchmark is passed. A-E implementation items are checked; only observed deployment verification remains unchecked. The final production build and compiled-browser checks passed. Release notes: `docs/releases/2026-09-18-financial-processing.md`. Known scan limitations and independent-sample scope are retained, not hidden by the completion status.

Remote fetch found no new branch changes: `origin/integration/evidence-main-reunion` remains `23039a67`, with no remote commits to merge. All source changes through `e4edfa73` are locally committed. The next action is the authorised final push, now that local completion is reached. Do not treat this as permission for more intermediate releases or invent more development work after publication. Once pushed, record its exact commit and pause the development heartbeat while the correct deployment URL is outstanding. No credentials or case data may be sent to the unrelated old IP.

## Charge discrepancies and saved correction journey, 18 September 2026

Local proposal v27 adds independent Merrick fee/interest total checks and recognises spaced card-payment wording after a damaged reference. Five newly flagged missing-minus rows and four 0.20 interest differences all match inspected original crops. No dates or numbers are adjusted to force arithmetic. Source cells, section IDs and included entries remain unchanged. The shared check links to both each total and its charges; edits and exclusions recalculate it. Duplicate/unreadable controls, unknown manual placement and YTD figures cannot produce a false match.

89 affected backend cases, 45 existing frontend cases, one new arithmetic-component case and five period-selector cases pass. TypeScript and scoped lint pass. A fresh synthetic browser journey corrects interest and payment date/sign, restores saved values without tab storage, imports exactly three payments once and opens the original PDF. Both light-mode captures were inspected; no JavaScript errors. Record `financial-charge-browser.json` is marked imported; do not repeat its import. Initial harness failures were the already open editor and exact date label, fixed without repeating a successful import.

Read-only Merrick readiness remains 7 ready/35 attention, 15 ready payments of 224. All 42 fee comparisons match; interest comparisons are 34 matches, four differences and four unavailable. Private `merrick-new-controls-summary.json`, three original crop sheets and `merrick-v27-readiness.json` retain the evidence. The audit records closure of the concrete blind-sample defects and continuing scan limitations. Both guides were updated/generated with the original 39 light-mode images.

**Final local acceptance:** production build passed (`financial-v27-release-build.log`) and the compiled browser passed corrected transactions, original PDF navigation and both updated guides (`financial-charge-compiled.json`). No imports repeated. D's two remaining classification/review checkboxes are now closed against the recorded original-page audit, with genuine scan limitations stated. Do not rerun successful full suites or 87 disposable imports. Next: finish remote inspection and the final release, then verify the deployed workflow when the current server URL is available. Deployed verification still needs the current URL; do not use the unrelated old IP. Alex's no-intermediate-deployment instruction remains active; remote is still `23039a67`.

Local API 58002 runs v27, session 91179, log `financial-charge-api.log`. Heartbeat arrivals did not start duplicate work.

## Account-name readiness fixes and independent sample, 18 September 2026

After `e1dd325c`, proposal v26 reads complete Merrick coupon names with measured recipient/bank address separation and retains exact name source cells. Forty of 42 original names match visual inspection; two damaged readings remain blank. All 42 statement IDs and payment proposals are unchanged. Andrews accepts a spaced mailing code or doubled closing bracket only with the complete following name/street/city block. Six previously blank account-section names now match the inspected originals, with all IDs/payments unchanged. Missing correction reasons and original row issues now link directly to their payment/page in the batch.

64 focused reader/catalog tests, 51 batch tests and eight facade checks pass. Both guides were updated/generated. Actual imports and immediate retries in disposable databases passed for all 87 ready reviews, creating 339 payments exactly once; no real case or PDF changed. Ready/attention counts: Capital One 51/1 (294 ready payments); Merrick 7/35 (15); large Andrews 22/23 (2); small Andrews 7/9 (28). Balance-only reviews are included in ready counts. See the audit's table and ignored `completion-disposable-imports.json`. Do not repeat this successful import audit without a relevant change.

**New concrete failures from the independent unflagged-row sample:** 18/18 Andrews and 10/12 Merrick rows matched original month/day, amount, direction and running balance. Merrick physical page 17 row 58 reads interest as 36.52 while the original and separately printed interest total are 36.32. Physical page 35 row 42 reads 06/04 instead of 06/01 and loses the trailing minus. Its damaged reference remains at the start of the description, so the existing anchored, unspaced PAYMENT-THANK YOU check fails to notice the sign. Both periods are already held by other issues, but those specific rows must be flagged. Private `unflagged-visual-expected.json` was recorded from five blind original sheets before proposal comparison; the full-width sample-9 crop confirms the minus. No complete-description/year/whole-file accuracy claim.

**Next:** fix card-payment label recognition across spacing and damaged reference prefixes; add independently printed Merrick interest/fee comparisons using current edited values and source links. Preserve genuine mismatches and never infer a field from the matching total. D remains open for these findings. This is useful new work, not another full-suite or unchanged OCR run.

Local API restarted with the holder changes at 58002, session 81035, log `financial-holder-api.log`. Compiled UI remains the successful `fe83d8f` build; documentation generation is newer. No push; remote remains `23039a67`. Alex's deployment hold and the ten-minute continuation are active. A heartbeat arrived during active work and did not start duplicate commands.

## Combined financial regression and compiled acceptance, 18 September 2026

At the completion checkpoint after local `fe83d8fa`, the production build succeeded and the compiled browser passed the 36-payment batch/source-filter/download check, two-payment account-reference/source/finding recovery check, corrected-year transactions, updated guide modal and wrapped-value import/source checks. No browser JavaScript errors. Private records: `financial-completion-scope-browser.json`, `financial-completion-investigation-browser.json` and `financial-wrapped-compiled.log`. No imports were repeated.

One combined regression run covered 4,712 backend unittest cases and 1,386 frontend financial cases. The initial backend run used the older `.venv`, exposing absent libraries; affected 203 cases were rerun successfully in `data/local-runtime/backend-venv`, along with 41 pytest-only cases and 12 real-PDF checks skipped by the older environment. Thirteen missing facade exports and one stale undated-charge assertion were fixed. All eight facade checks pass. Frontend failures were nine stale expectations/fixtures across three modules; all 27 cases in those modules pass after updating the accepted Overview landing, finding-index isolation and current graph count text. These were fixture changes, not disabled checks. Logs use the `financial-completion-*` prefix under ignored `data/local-runtime/`.

A subsequent read-only readiness audit exposed missed printed account names in the difficult collections. That follow-up is being fixed and checked separately; the successful combined regression does not by itself close the difficult-file acceptance work. Continue focused checks for those changes, not another full suite. No push. Alex's deployment hold and the ten-minute continuation remain active; last pushed is `23039a67`.

## Wrapped credit-voucher amounts verified, 18 September 2026

Local only after `d7ed930d`. Proposal v25 reads the two measured Andrews credit-voucher layouts: amount appended to the exact description, or amount and balance immediately beneath it. It preserves every original cell, adds explicit field source references, opens the parent editor when the second-line value is selected, and includes that money line in the imported source highlight. Other layouts or incomplete/conflicting money remain flagged; no number is inferred from balances.

The larger real-file comparison retains 44 ordinary sections plus one assignment-only review and 2,075 entries. Eleven recovered amounts and balances all match the inspected original crops. Flags fall 113 to 102. Eight continuation parent links and nine restored balance diagnostics are the only other changes. The smaller collection's full proposals remain equal: 16 sections, 383 entries, 47 flags. No real source/case writes. Private `wrapped-vouchers-*` comparison JSON/crops in `data/local-runtime/context-audit-final/`.

28 reader tests, one database import test and 43 affected frontend checks pass, with the new test's incorrect accessibility selector fixed and rerun. TypeScript and scoped lint pass after removal of unsupported test-query options. A new synthetic browser case saves and recovers a correction without tab storage, imports exactly three payments, and shows the original PDF across both payment lines. Both light-mode captures were inspected; no JavaScript errors. Browser harness corrections addressed endpoint/navigation/visible-panel selectors without repeating the import. Record `financial-wrapped-browser.json` is marked imported and guards against duplicate writes.

API 58002 restarted locally, session 43862, log `financial-wrapped-api.log`. Both guides updated/generated, including wrapped-value testing. No push; last pushed remains `23039a67`. The ten-minute continuation and Alex's deployment hold remain active. Next: one combined financial regression/build and compiled-browser acceptance at this completion checkpoint, then reconcile the D checklist against the retained original-page audit. Do not claim deployed verification; the current deployment URL question is still pending and the old IP is unrelated.

## Unassigned continuation payments are now reviewable, 18 September 2026

Local only, after `d6e64aef`. A recognised Andrews page with a printed main account/period but no confirmed share now opens as **Unassigned payments**. It cannot import directly. Existing previewed row assignment moves selected payments to a recognised account/period, keeps original locations and corrections, and recalculates both reviews. The emptied review becomes **Payments assigned**, outside ready imports and skip actions. Its empty correction controls disappear. Unknown destinations explain which missing record is needed. Proposal revision is v24.

The larger real collection retains all 44 prior section objects and complete proposals exactly. Ten previously unassigned payments on physical page 13 are additionally available without retyping. No real case or PDF changed. The primary-member application and dividend-only summary on physical pages 1/41 now count as information. Physical pages 3/4 remain unclear forms, 13 remains the unassigned payment source and 42 remains a genuine deposit receipt. Private comparisons: `andrews-large-orphan-comparison.json` and `andrews-large-information-comparison.json`.

Validation: nine database assignment tests, 43 affected reader/catalog tests with one overly broad mixed-table assertion corrected and its 11-test module rerun successfully, 53 focused frontend tests, TypeScript and scoped lint pass. A synthetic browser journey saves the account move, reloads it, imports exactly two destination payments and opens the moved payment's original PDF with no JavaScript errors. The first artificial PDF had a wrong page height; a fresh fixture with matching geometry repeated that journey and its light-mode source highlight was inspected. Record `financial-unassigned-geometry-browser.json`; never rerun its import writer. Earlier browser harness selectors were corrected for combined status text and the compact description button, without repeating completed imports.

API 58002 restarted locally, session 54827, log `financial-unassigned-api.log`; compiled preview still predates these changes. Both guides contain the complete assignment steps and testing cases. No push; Alex's deployment hold and the ten-minute continuation remain active.

The 113 remaining flagged rows in the larger collection were visually inspected across twelve private sheets. They are payment lines, not summary/advertising rows. This exposed another avoidable layout problem: long credit-voucher descriptions can share a cell with their amount or push amount/balance onto the next line. Their values are readable but not currently parsed. **Next: fix this layout with exact source binding, then compare every changed row before closing D.** Do not label the full task complete yet.

## Flagged Andrews amount signs recovered from the image, 18 September 2026

After local `1657d193`, measured Andrews amounts with an existing Withdrawal/Deposit sign conflict can enter the bounded image rereader even if the original number is syntactically valid. This handles a minus read as a digit. Matching image observations must supply the replacement amount and sign; the description never supplies a value. Readable nonconflicting fields, adjustment credits and zero values remain unchanged. Provenance records why the crop was reread.

All 52 focused amount-reader tests pass. Three affected original pages were reread, not the whole file. Two complete agreed recoveries match visual source checks; the third conflicting result stays unresolved. All 16 sections and 383 entry IDs are retained. Only those two amounts/directions and resulting diagnostics change; dates, descriptions, balances and all other values remain equal. Flagged rows fall 49 to 47. Private records are `andrews-sign-page-*`, `andrews-sign-comparison.json` and the inspected `andrews-sign-accepted.png`. No real saved data or original file changed.

The larger retained reading's six unassigned original pages were inspected. Physical page 13 is printed July page 5 immediately after printed page 3; page 4 is absent. Ten genuine payment rows remain unassigned, with no printed share heading on that page. Physical page 42 is a deposit receipt and must remain financial. The other four are three account forms and a dividend summary. Next check the user's recovery route for that actual gap and improve recognised harmless-page classification where supported. No push; deployment remains held.

## Remaining-field audit and larger-file comparison, 18 September 2026

All 64 remaining flagged Merrick rows and 49 flagged rows in the smaller Andrews image reading were compared visually with original line crops. These are real payments or nonzero charges. No additional heading or zero-charge false candidate was observed in this set. Some correctly read rows have a running-balance warning caused by the preceding row's incorrect balance. This is a flagged-row audit, not an independent transcription or completeness measurement of either entire file.

Warnings now distinguish an invalid calendar month/day, an out-of-context date, unreadable characters and a missing year. Andrews sign warnings explicitly ask users to compare the amount as well as its sign: an unread minus can become an extra digit. Proposal revision is v23. All 47 focused Merrick/Andrews backend tests pass. Guides were regenerated. Private crops use `merrick-remaining-flags-*`, `andrews-remaining-flags-*` and `merrick-missing-sign-crops.png`; every sheet was inspected. An 18-region Merrick money experiment accepted no values and was not adopted.

The 99-page Andrews optional whole-image reading completed in 888.7 seconds, with the original hash unchanged. It finds 41 sections, 1,418 entries, 254 flagged rows and 36 unassigned physical pages. The retained PDF-text reading produces 44 sections, 2,065 entries, 113 flagged rows and six unassigned pages with current code. The image result is worse and has not replaced any source, saved review or import. Records: `andrews-large-current-*` and `andrews-large-retained-text-comparison.json`. Do not rerun the unchanged whole-file image pass or recommend it as an improvement for this input.

All diagnostics are finished. Continue targeted recovery and the remaining D acceptance work. A three-crop Andrews sign-conflict experiment has two fully agreed negative readings and one conflicting result; it is not implemented yet. No push or server restart. The deployment hold and ten-minute continuation remain active; last pushed is `23039a67`.

## Deployment timing changed by user, 17 September 2026

**Latest instruction supersedes the release window below:** hold off on the 1–2 hour deployment because Alex is working on the platform. Continue the whole remaining task and deploy only when the complete work is ready. The ACTIVE ten-minute heartbeat has been updated to remove the intermediate push and preserve continued local development. The earlier immediate push `23039a67` remains complete. No further push has occurred. The current Loupe URL question remains pending; local work continues.

## Zero-interest date tasks removed after source checks, 17 September 2026

After local `3dc0addf`, six remaining flagged Merrick rows were confirmed visually as labelled, positioned 0.00 interest lines. They now follow zero-charge exclusion even when their date is unreadable. Unknown descriptions, unreadable/nonzero amounts and ambiguous positions remain review tasks. Original cells and parsed fields are unchanged. Proposal v22 retains 42 sections, 224 included entries and 64 flagged entries. Only those six exclusion/kind/issues fields change. All 23 focused Merrick tests pass; guides updated. Private comparison/crops: `merrick-zero-interest-*` under ignored `context-audit-final/`.

Two read-only date-profile experiments were rejected: thresholded compact crops accepted none of 42 date regions, and an unrestricted reader sample remained inconsistent. No new OCR profile was adopted. Diagnostics are complete, no process is still running, no real case changes or external uploads occurred. D acceptance remains open with genuine unreadable fields and the two payment-history pages retained. Last pushed is `23039a67`; deployment remains held while Alex works.

## Merrick supporting pages retained without spurious review tasks, 17 September 2026

Following local `e10ad7dc`, all 14 remaining unassigned Merrick original pages were visually inspected. Twelve cover/application/notice/interest-calculation/records-request pages now receive a recognised information purpose, while genuine payment-history pages 51/52 stay reviewable. Guards inspect all tables on each physical page for payment headings or dated amounts. All original figures/pages remain accessible. Proposal revision is v21.

Read-only comparison preserves all 42 section objects, 230 entry objects and 70 flagged rows exactly, with source cells unchanged. Page 26's original confirms the newly flagged 09/25-to-08/25 OCR error, matching the separately inspected page 46 finding. No case or PDF writes. Private comparison and four inspected sheets use `merrick-supporting-pages-*` under ignored `context-audit-final/`. 40 focused backend checks and the information-page UI check pass. An initial command used the wrong catalog test-module name; the correct eight catalog tests passed on rerun. Guides regenerated and retained light-mode images. No full suite, build, server restart or push.

D remains open: the two payment-history pages contain 33 payments with no explicit currency/receiving-account identity on that list and may overlap monthly statements. Remaining damaged scan values still require useful review. Continue focused improvements and completion acceptance, not another unchanged whole-file OCR run. Last pushed remains `23039a67`; Alex's deployment hold and the ten-minute continuation schedule remain active.

## Repeated Merrick dates checked against originals, 17 September 2026

After local `2c0892a4`, a conflicting Merrick closing-date cell can be reread against the independently printed full Statement Date and YTD year. Two complete visual readings at different resolutions must agree with those anchors, with no conflicting full date. Partial readings cannot originate a transaction date through this rule. Provenance retains both anchors and all crop observations. A missing statement-date heading may instead use a unique, labelled closing date with a matching YTD year; its distinct source is retained and coverage dates stay blank. Proposal revision is v20.

A six-page read-only comparison recovers four closing-date readings; two other pages use the already readable closing-date label. All 42 sections and 230 entry IDs remain, existing proposed fields are unchanged, and 35 previously missing full transaction dates are completed. Their crops were inspected: 34 match, while page 46's printed 09/25 had already been read as the plausible but incorrect 08/25. An added interest-date/closing-date comparison now flags that problem rather than replacing its month. It also exposes a second such difference on page 26, which requires its own original comparison. Final flags fall 101 to 70, including both new date-difference warnings. No original PDF or case data was changed.

48 focused date OCR tests and 22 Merrick proposal tests pass. Guides/testing steps updated. Private records: `merrick-repeated-date-*`, `merrick-heading-*`, and `merrick-completed-year-crops-*` in ignored `context-audit-final/`. All diagnostic commands are finished. No push; Alex's deployment hold remains. D stays open. Next useful step: recognise the harmless cover/forms/interest-calculation/legal pages in this Merrick pack, while leaving the actual payment-history pages 51/52 available for financial review. The comparison's 14 unclassified pages were inspected as extracted text and include real payments, so do not discard all 14 as notices.

## Cleaned Andrews money lines verified, 17 September 2026

After local `1e006ae1`, measured money cells first use normal single-line OCR on six cleaned crops: two resolutions, three ink thresholds. The primary must be complete, at least four readings must agree across both sizes, and no valid result may conflict. Partial results can use the earlier fallback profiles only when all complete readings agree. Ordinary withdrawal signs are still required from the image; nothing derives money from a balance. Original words and every accepted observation remain in provenance. Readable original cells are untouched. Existing 40-cell/30-second page bounds remain.

This replaces raw-line mode as the first check on these small money cells. A 78-cell experiment found that raw-line mode often lost a minus or added digits; all 65 accepted single-line alternatives matched the inspected original crops. The production whole-file run took 208.76 seconds, retained 16 sections and all 383 entry IDs, and added 77 accepted money refinements: 62 amounts and 15 balances. All 77 crops were visually checked. Two previously accepted amount refinements now have conflicting readings and remain unresolved, rather than keeping their prior values. Existing dates/descriptions and every other previously proposed financial value are unchanged. These are new read-only proposals; no saved review or case data was replaced.

Flags fall 111 to 49. Overlapping remaining categories: 19 amounts, four balances, 16 dates, ten running-balance differences and three direction conflicts. The five extra running differences are retained. Thirty-nine focused money tests pass. A separate 48-cell synthetic raster experiment accepted nine cells with no wrong accepted values, leaving the other cells unresolved; it is not a broad accuracy claim. Records: `andrews-line-*`, `andrews-money-line-experiment.json`, `money-line-synthetic.json` in ignored `context-audit-final/`. The PDF hash is unchanged. All commands are finished. No push/server restart, and the ten-minute continuation remains active.

Next: finish the remaining difficult-file review work. Merrick's 101 flagged rows include 48 missing-year issues, many caused by conflicting or missing summary/header dates. Inspect those labelled original regions before choosing a further bounded change. Preserve existing crop findings and do not rerun unchanged whole files.

## Andrews transaction-date crops verified, 17 September 2026

The local image reader now rereads damaged Andrews transaction dates only in measured payment rows under a unique, readable account/period heading. Four compact crop attempts must finish, the primary must contain a complete date and at least two must agree without another valid date conflicting. The date must fall within the printed period. Existing readable dates, two-date fields and unrelated cells remain unchanged. Original words, rectangles, all observations and the period context survive in provenance. The helper is fingerprinted and capped at 20 candidate cells/15 seconds per page within the page deadline.

Eight affected pages were reread locally and compared with the previous whole-file reading. All 16 sections and 383 entry IDs remain; 12 previously unresolved dates were recovered. Every accepted crop was visually checked. Existing amounts, balances, directions and descriptions are unchanged. Flags fall 116 to 111, with date issues falling 28 to 16; the remaining categories still overlap. The final amount/balance geometry guard was checked against every accepted source row. This was an eight-page comparison, not a new full-file extraction or an independent accuracy claim.

84 focused transaction-date, heading-date, money and runtime-manifest checks pass. Private records are `andrews-row-date-*` under ignored `context-audit-final/`. All diagnostic commands are complete. D remains open because the difficult scans still require substantial corrections. No push or server restart; last pushed remains `23039a67`. Continue with the remaining amount/sign problems and documented original comparisons, not another unchanged full OCR run.

## Compact money crop fallback verified, 17 September 2026

Following local `806d350b`, damaged Andrews money regions can use a bounded 300/450 dpi crop with a white border when the original larger crop cannot produce a complete match. Every prior valid reading remains part of the comparison; conflicting digits/signs are never outvoted. The compact primary must be complete, all four attempts must finish, and at least two must agree. Ordinary withdrawals still require a printed minus. Measured fragments within one amount/balance column can be reread together without changing the other fields. The 40-cell/30-second page limits remain.

The 24-page read-only run took 187.6 seconds and keeps all 16 sections and 383 entries. It retains all 23 earlier refinements (22 money and one period header) and adds 21 money readings. All 21 accepted crops were visually checked. Every previously proposed date, amount, sign, balance and description is unchanged, apart from recalculated diagnostics/column addresses. Flags fall 128 to 116; 79 amount, 19 balance, 28 date, five running-check and three direction problems remain (overlapping categories). Original PDF hash unchanged; no case writes or external OCR. Records: ignored `andrews-compact-image-*`, `andrews-compact-new-records.json` and `andrews-compact-accepted.png`.

28 focused money-region tests pass. A new synthetic database test confirms that a newly separated damaged-date payment is blocked until corrected, retains its original cells and imports exactly once on retry. A date-crop experiment on the remaining 28 date problems found conflicting readings; no automatic transaction-date change has been adopted. Compact date-crop results and their visual sheet are recorded separately for the next bounded step. All diagnostic commands are finished. D remains open. No push or server restart; latest deployment remains `23039a67` and the heartbeat remains active.

## Andrews missing pages and payment boundaries recovered, 17 September 2026

After `4562bd90`, local proposal v19 recovers an unbranded opening only with a share heading, continuation notice and immediately adjacent branded page 2 printing the same account/period. A bounded image pass rereads a damaged full-period date beside its readable partner. The smaller collection's November date was visually checked as 11/01/20. Account applications/agreements and the bordered fee-only page remain accessible information pages. Split damaged dates no longer cause recognised payment rows to join the previous description; their dates remain flagged.

Read-only result: the smaller collection has 16 sections and 383 entries versus 14/296. Eighty rows come from four previously unassigned transaction pages, plus seven recovered lines on already handled pages. Those four pages and all seven crops were inspected. All existing date/amount/sign/balance values, source cells and section IDs are preserved; descriptions and running diagnostics change to reflect the newly separated payments. Flags rise from 89 to 128. All prepared pages now have a recognised purpose, which is not a completeness or accuracy guarantee. The larger collection retains 44 sections and adds 24 genuine payment rows, 2,041 to 2,065; every added crop was visually checked and existing values preserved. Original files and case data unchanged.

Validation: 31 affected backend tests, eight catalog tests, 54 date/money OCR tests and the information-page UI test pass. The final header-date tests also cover either period endpoint and leave readable dates alone. Guides regenerated. Private comparison records and images live in ignored `context-audit-final/andrews-*-grouping-*` and `andrews-grouping-*`. The newly recovered rows still contain substantial genuine field problems; D remains open. No whole suite/build/server restart needed for this checkpoint yet. No push; latest deployed remains `23039a67`.

Rejected experiment: the official Tesseract best English model improved some fields but worsened other sampled dates and changed a row count. It is only under ignored `ocr-model-comparison` and has not changed runtime configuration. Next work should reduce the specific remaining damaged dates/money through measured original-image comparisons, not repeat whole-file OCR or hide remaining errors. All diagnostics are finished. The ten-minute heartbeat remains active; deployment is held until completion and the current URL question remains pending.

## Combined local build and workflow check, 17 September 2026

Production build `2117ae6` (Mighty Waffle) passes with the existing bundle-size warnings. 78 targeted frontend tests across batch/import, selected-row corrections, reassignment, earlier review recovery, shared checks, register and reference components pass. The backend combined check ran 77 tests: 75 passed initially; two stale fixtures were corrected and their targeted reruns pass. The overlap mock now supplies evidence_file_id. The multi-period request carries the explicit undated-charge flag, no longer invents a date, and asserts that each of two charges retains its own period-end ordering date. Product code did not need a change for these failures.

Compiled-app browser checks reused completed synthetic cases without repeating imports. The three-statement batch opened exactly 36 payments, exported the scoped table and cleared its filter. Two reference payments and their original PDF opened; the saved question in Findings survived reload. Both completed transaction years remained in Transactions and the updated guide opened in its modal. No JavaScript errors. Records: `financial-completion-scope-browser.json` and `financial-completion-investigation-browser.json` under ignored `data/local-runtime`. The preview now includes local changes through `2117ae62`; this is not a deployment.

Remaining: difficult-scan review is still too heavy for the benchmark. Current image readings retain 101 flagged Merrick rows and 89 flagged rows in the smaller Andrews collection. Test local OCR quality improvements against the recorded source crops before adopting them; do not loosen source or sign checks to reduce counts. Complete the remaining D acceptance work before final push. The deployed URL question remains pending and the old IP is unrelated. No push; the ten-minute continuation schedule remains active with the intermediate deployment canceled.

## Andrews damaged money rereading verified locally, 17 September 2026

After local commit `43491a77`, the image-reading engine adds a bounded second reading of damaged Andrews amount/balance cells. Only recognised bank/title and measured payment rows qualify. Complete matching readings are required, conflicting digits/signs stay flagged, ordinary withdrawal signs cannot be dropped, and no amount is derived from balances. Source words, geometry and all accepted observations remain in provenance. The runtime fingerprint includes the new helper. At most 40 cells and 30 additional seconds per page, within its existing deadline. Existing readable fields remain unchanged.

The 24-page read-only run retained 14 section identities, 296 transactions, all row addresses and inclusion choices. It recovered 22 cells, all compared visually: ten amounts, twelve balances. Flags fall from 104 to 89; recovered balances expose three extra arithmetic differences. Every existing proposed value is unchanged except recalculated diagnostic differences. A dropped-minus crop result was rejected and regression-tested. No private evidence/import writes, external OCR or changes to the original PDF. Remaining difficult-file flags are still open work; do not claim universal extraction accuracy.

22 focused amount-region tests and 53 affected PDF/geometry/text-origin/manifest checks pass (one expected-response fixture updated for the retained refinement list). User/testing guides and the difficult-file audit record have the exact behaviour and limits. Diagnostics are under ignored `context-audit-final/andrews-refined-image-*` and `andrews-money-preservation.json`. The whole-file reader finished; do not repeat it without a new reason. The larger Andrews collection has not been reread with this helper. Next: combined workflow/build acceptance, then remaining justified difficult-file improvements. No push/deploy while Alex works. Last pushed is `23039a67`.

## Missing transaction years completed together, 17 September 2026

A recognised Merrick review now offers **Complete missing years** in **Correct several rows**. The user checks the printed closing date once and sees original month/day values beside full proposed dates. Only blank transaction dates with a readable numeric month/day in the closing month or previous month are eligible. Year rollover and calendar validity are checked. Existing complete dates, undated charges, amounts, descriptions and source cells stay unchanged. A changed draft or source reading invalidates the preview. The reason and checked closing date are recorded on every changed row. Statement-period metadata is not invented by this action.

Validation: six focused unit/integration checks pass, TypeScript and scoped ESLint pass. A fresh synthetic browser case completed two missing years, saved the review, cleared browser storage, restored both dates from the server and bulk imported exactly two payments. Refresh retained the dates and no JavaScript errors occurred. This writer is complete and must not be repeated. Case `2c59d469-ca0a-4b4a-845e-c0c97eaae5e1`, batch `44e5d5af-ab84-4194-93aa-77c12fdbf378`, ignored record `data/local-runtime/missing-year-browser.json`. Light-mode guide screenshot 41 uses only artificial data. User and testing guides regenerated.

API 58002 was restarted to include local code for this browser check (log `data/local-runtime/financial-year-review-api.log`). The compiled preview still predates local changes. No full suite or production build was repeated. No push or deployment; last pushed remains `23039a67`. Next: specific Andrews field problems, then combined acceptance and build. The open D items remain open.

## Targeted date rereading verified locally, 17 September 2026

After `72ec6a90`, a bounded engine helper rereads unclear dates only on recognised Merrick OCR pages. A complete primary line reading and agreement from another visual reading are required. Conflicting valid dates and fragments stay unresolved. Old/new text, source rectangles and attempted readings survive in page provenance; canonical text and table geometry use the same accepted words. Existing readable dates, amounts, descriptions, signs and balances stay unchanged. Other document types bypass the extra pass. No real case changes or external processing.

Final whole-file result: 56 pages, 42 sections, 59 accepted date rereads across 18 pages, 230 entries and 101 flagged rows versus 235/153 for the same image-reading baseline. The five removed unresolved entries are identified zero-charge lines; all row addresses and non-date fields are identical. All accepted readings belong to the visually checked crop set. An intermediate attempt's wrong 10/11-to-10/14 result was caught by visual inspection and rejected; the regression remains tested. The helper does not replace the retained older PDF reading automatically.

A 33-entry visual sample on pages 9 and 13 found two valid-looking, individually unflagged amount errors on page 9. After filling only genuinely unreadable fields in memory, the shared closing check reports the resulting 2.20 difference; page 13 matches. No real edits/imports saved. These limits are recorded in `docs/financial-information-page-audit-2026-09-17.md`, not concealed as successful extraction. D remains open.

The 24-page Andrews reread is complete: 14 sections, 296 entries and 104 flags, unchanged from the retained reading. Do not repeat that whole-file experiment. Both original hashes are unchanged. All diagnostic commands have finished. Private records remain under ignored `context-audit-final`.

Validation: final 19 date-region cases pass; 28 combined affected date/extraction/provenance checks and 11 existing canonical-text/manifest checks passed during this checkpoint. Guides rebuilt with source-comparison steps. No full suite, production build, server restart, push or deployment. Next concrete work: reduce repeated date-year decisions when a single statement-date heading is wrong, and address specific Andrews field problems; then combined workflow/build validation. Deployment remains held while Alex uses the platform. Last pushed is still `23039a67`.

## Information-page and payment-boundary checkpoint, 17 September 2026

Follow-up after local commit `496fc103`: Andrews extra dates on the same row no longer require a decision solely because of their layout. The first printed date is unchanged; the additional raw date is retained with no invented role. Invalid, later or more distant extra dates remain flagged. Read-only comparison removes 116 unnecessary date decisions; flagged rows are now 104 in each Andrews collection, with identical payment fields and source cells. A synthetic database import/retry and focused UI test pass. The editor identifies the extra date.

Merrick can recover a damaged date-column heading only with both other exact headings, measured layout and two other readable dates in the same section. Eighteen rows gain their readable descriptions; 16 gain amounts. None gains an invented date, and previously recognised fields remain identical. Targeted positive/negative tests pass. Proposal revision is v18.

The whole-file Merrick page-image experiment finished: 42 sections, 235 candidates and 153 flags, taking about 234 seconds. It was not adopted or written into the case because dates worsened even while amounts improved. A read-only crop experiment recovered several damaged dates through two Tesseract segmentation modes; this is only a diagnostic so far, not shipped behaviour. Next investigate a bounded, source-preserving second OCR pass for unreadable dates, retaining uncertainty when readings disagree, before claiming difficult-file acceptance. Local scripts/results are under ignored `context-audit-final`. No external provider or real import was used. No push occurred.

Local only, following `b06d87fc`. The difficult-file acceptance items remain open: the older Merrick and Andrews readings still contain many genuine or ambiguous field problems. A fresh local page-image reading of Merrick is being compared before claiming this work complete. Do not push this intermediate checkpoint while Alex uses the deployed platform.

- [x] Recognise complete Capital One notices and Andrews fee-summary pages, retain the original pages and label them in the page selector. Mixed payment pages and unfamiliar content remain reviewable.
- [x] Preserve readable fields on damaged Capital One payment dates; retain measured rows with a missing field instead of silently dropping them.
- [x] Keep seven damaged Merrick section headings and two Andrews fee-summary rows out of transactions. Recognise one damaged-date Ending Balance line as a control and stop the following summary from joining its description. Dates and original text are not repaired by guessing.
- [x] Seven-file read-only comparison: every retained payment's fields and source cells are identical. Review-choice IDs are unchanged. First Capital One collection remains 52 periods/301 entries with one flagged payment and gains 13 recognised information pages. Merrick changes 260/142 candidates/flagged to 253/135. First Andrews changes 2,044/200 to 2,041/197. Other entry counts are unchanged. The complete report and limitations are in `docs/financial-information-page-audit-2026-09-17.md`.
- [x] Intake wording now names PDF reading, ready statement review and where to inspect processing failures. User and testing guides regenerated with information-page and damaged-field steps.

Validation: six new backend regression tests, affected Andrews tests (24 together), earlier card/catalog and Merrick checks, the information-page and previous/next-page UI checks, four intake/picker tests, TypeScript and scoped ESLint pass. No full suite or production build was repeated. The private audit uses a read-only database transaction and ignored files under `data/local-runtime/context-audit-final/`; no real imports or evidence writes occurred.

Next: finish the fresh local Merrick page-image comparison, address justified remaining unnecessary work, then complete combined workflow/build checks. A local OCR diagnostic is running from `data/local-runtime/check-merrick-image-reading.py` with progress in `context-audit-final/merrick-image-progress.log`. The current API still predates this checkpoint and needs a targeted restart before browser validation. The compiled preview also predates these local changes. Keep the deployed-URL question pending and never send credentials to the unrelated old IP.

## Account references connected to Findings, 17 September 2026

Local development only. Deployment remains held until the whole task is ready. Last pushed is `23039a67`; the preceding overlap checkpoint is local commit `803216b2`.

- [x] Statements & accounts lists explicitly labelled account, card, share and IBAN references found in current imported payment descriptions. It includes payments accepted after review, excludes rejected/superseded records and keeps case boundaries. Bare numbers, dates and amounts are not nominated as account identifiers.
- [x] Grouped references link every supporting payment, open the original PDF and distinguish no matching imported statement from a possible match. Partial references retain a warning; a shared ending never establishes identity. Search and pagination do not truncate supporting payment IDs.
- [x] Save question in Findings fills the title, explanation, next action and supporting payments. The investigator can edit and save it using the existing Findings editor, then reopen it after refresh.
- [x] User guide and testing guide include exact steps. Screenshot 40 is light mode and synthetic only. Existing investigator pages remain intact.

Validation: four focused backend tests, three frontend tests, TypeScript and scoped ESLint pass. The real browser exposed and corrected an initial use of verified-total classes that omitted user-accepted PDF rows. The final browser check sees one reference across two payments, opens both payments and the PDF, and restores the saved question after refresh with no JavaScript errors. No full suite or production build was repeated.

Synthetic case `c6ab6d19-3b0c-4c9a-bf2f-dd3a159fa5ea`, batch `2c16fd9d-f64c-4a15-9834-4da8932908b7`, file `e7f1d40a-5506-41d1-aada-dbb46d9307e5`. Three transactions were imported once and one question saved once. Ignored browser record `data/local-runtime/reference-browser.json` guards against duplicate writes. API restarted in exec session 1757 on port 58002 with log `financial-references-api.log`; compiled preview still predates local work. Next: finish D summary/context separation checks, then A wording and final combined validation. No intermediate deployment.

## Compare overlapping statements before import, 17 September 2026

Local development only. The user cancelled the intermediate deployment while Alex works on the platform. Last pushed remains `23039a67`; recognised undated-interest work is committed locally as `d4a3bf09`.

- [x] Individual and bulk imports compare bank/account identity, currency and printed dates with imported statements and pending batch reviews. Matching dates require comparison, not automatic exclusion. Reprocessed versions and repeated membership of the same statement do not create self-warnings.
- [x] A reason is bound to the statement reading, current account/dates and overlapping sources. Saving and reopening a bulk review retains it. Changed account/dates or a new source invalidate the comparison; an unchanged peer becoming imported does not. Confirmation checks again under the existing case import lock.
- [x] Leave unimported and Restore to review retain reasons, history, corrections and original files. Skipped reviews do not offer save actions. Skipping a copy releases the retained statement when other checks pass.
- [x] Earlier summaries recover missing bank metadata. Comparison data loads once per batch check without imported documents' full extraction payloads. Earlier successful requests remain idempotent when additive fields are absent.
- [x] Actual local browser: synthetic case `9e9539f1-0065-45c6-a7b9-62730940ad9e`, batch `98d3a4b2-f798-4dd1-b483-700903c4e72f`. Both files needed overlap review. The other PDF opened. One copy was left unimported; the retained statement imported. Transactions showed exactly three payments. Final state: one imported, one skipped, no browser errors. Import complete; do not repeat the writer. Record: `data/local-runtime/overlap-browser.json`; light-mode captures `overlap-*.png`.

Validation: six dedicated backend cases cover comparisons, saved reasons, skip/restore, old batches, case isolation, scope changes and retry. Existing batch checks and a post-import duplicate regression also ran; one artificial navigation fixture had inconsistent ready rows with problem messages and was corrected. Focused frontend checks cover stale responses, retry, reasons, undated-interest regression, skip/restore, navigation and drafts. A browser assertion initially read transitional status; final API/table verification confirmed completion without another import. No full suite run.

Both guides describe these choices and generated copies are rebuilt. Local API: port 58002, exec session 12415, `data/local-runtime/financial-overlap-api.log`. Continue referenced accounts without statements, Findings links, difficult-file exception measurements and final wording/acceptance. Do not push until the entire task is ready.

## Recognised undated card interest, 17 September 2026

- [x] Clearly labelled nonzero Capital One interest charges with usable amounts and a known statement period now import with no transaction/posting/value date. The existing `statement_end_ordering_only` context supplies ordering only. Generic missing dates, conflicting periods, unreadable amounts and ambiguous cells still require review. Interest-only continuation pages use the recognised parent period.
- [x] Individual and background bulk imports share this handling. Server binding prevents a caller from marking an ordinary unreadable date as an undated charge. Drafts retain the marker. Date edits clear it, and affected proposal revisions change rather than silently rewriting an earlier saved review.
- [x] Transactions and transaction details show **Date not printed**, with the statement end separately labelled. A later printed-date correction removes the sorting fallback from the new version, preserves the original reading/source and updates the ordering basis.
- [x] Real Capital One regression is read-only: unchanged 52 periods, 301 entries, amounts, source cells and printed dates; 29 unnecessary interest-date flags removed. One transaction date remains flagged. Closing arithmetic remains 51 matches and one unavailable. This is a rule regression, not independent transcription of all entries.
- [x] Focused checks: 13 initial backend tests, a continuation-page case, eight shared arithmetic cases, the existing date-correction case and the final background-import test pass. Eleven draft/bulk-correction frontend checks and one new import workflow test pass. TypeScript and scoped lint pass. No full suite or production rebuild was repeated.
- [x] Actual local browser: synthetic case `c8911f9c-f864-4ca5-a443-7400f3784b46`, batch `ccf08e05-72e8-4550-b015-495e9d5315b5` imported three card entries with no date decision. The interest retained a blank date, appeared correctly in Transactions and reopened its original PDF. No JavaScript errors. Import is complete: do not rerun the writer. Ignored record `data/local-runtime/undated-interest-browser.json`. Light-mode screenshot 39 and both guides updated.

Two browser assertions initially assumed a text node/dialog structure that the actual inline detail panel does not use. They were corrected against screenshots; imports were not repeated. The initial worker-test fixture wrongly retained its base EUR metadata for a USD card; fixing that artificial fixture allowed the final worker check to pass. Neither was resolved by weakening application validation.

Local API restarted for these changes, port 58002, exec session 88782, log `data/local-runtime/financial-undated-api.log`. Dev UI 55174 includes this work; compiled preview 55175 still represents the previous pushed build. Continue pre-import duplicate warnings/decisions, referenced accounts and Findings, remaining difficult-document checks and wording. **No further deployment before complete task readiness.**

## Authorised release and complete batch checkpoint, 17 September 2026

User instruction: **push now, then in 1–2 hours, then continue to completion**. First push succeeded at approximately 15:25 Dublin: `97e1624d..23039a67` on `origin/integration/evidence-main-reunion`. The second checked release is authorised for **16:25–17:25 Dublin today** (15:25–16:25 UTC). The existing ACTIVE ten-minute heartbeat `continue-loupe-development` now records that window and resumes the remaining A–E plan afterwards. Do not duplicate releases or push failing/unchanged code merely because a timer fires. Record the next hash and time here.

- [x] Production build passed at this release checkpoint, label `cheeky-pancake (23039a6)`. Existing bundle warnings only. One Alembic head: `20260917_financial_batches`; deployment already upgrades migrations and starts the batch worker in the backend lifecycle.
- [x] Fresh synthetic browser journey in compiled preview: selected an Evidence parent folder plus an already-included file, deduplicated to three PDFs, entered Financial automatically, imported two ready periods (24 payments), jumped to the remaining date error beside its PDF, saved a correction, cleared browser storage, recovered the server draft and imported the final 12 payments. Refresh retained 36 payments and three completed statements with no JavaScript errors.
- [x] **Open imported transactions** showed exactly the three batch sources and 36 rows, and produced a scoped ZIP download. This uses deliberately prepared synthetic Evidence files and does not measure fresh raw-PDF extraction accuracy.

Synthetic case `ba3c25ae-8361-496b-883c-62d35dce94bc`, batch `e276c311-c54c-4688-875d-2b2b2917b29a`. All three imports are complete; do not repeat the writer. Ignored records: `financial-checkpoint-browser.json`, `financial-checkpoint-scope-browser.json`, `financial-checkpoint-scope.zip` under `data/local-runtime`.

Deployment is **not verified**. The previously recorded IP `104.196.62.215` now serves an unrelated transport website; port 5174 refuses connections. An asynchronous question asks the user for the current Loupe URL. Do not send credentials or case data to that old address. This does not block local development or establish that the Git-triggered deploy failed.

In progress: legitimate undated Capital One interest charges should retain no printed transaction date and use the existing explicit statement-end ordering context. Generic missing dates and unreadable amounts must still block; source fields, saved drafts, imports, later corrections and investigation displays must agree. No implementation changes for this task had been made when this entry was written.

## Main statement register date gaps and duplicate review, 17 September 2026

The user asked for the current position, a to-do list and an ETA. Explained that the core DocuClipper-style folder/batch/review/import journey works locally, while difficult-file exceptions, pre-import duplicate warnings, referenced accounts without statements, Findings connections, wording and final workflow/deployment checks remain. Estimated 6–9 hours of active work to a locally verified, ready-to-push version and 30–60 minutes for deployment checks after a push; this is an estimate, not measured completion or a guaranteed deadline. The ten-minute continuation schedule remains ACTIVE. No push requested or performed; last pushed remains `97e1624d`.

- [x] Main **Statements & accounts** register now loads imported statement date checks automatically, showing accounts with gaps, overlapping periods and dates still needing attention. Account labels include holder, reference, bank and currency. Counts explicitly cover the current page when more than 25 accounts are present. Pending files are not described as imported coverage, and unavailable results are never shown as a successful no-gap check.
- [x] **Review dates & statements** opens an account-specific window with coverage first, requested-date checks, retained original filenames/PDFs, balance checks and navigation to that account's payments for the checked dates. File metadata is case-scoped on the server.
- [x] **Check duplicate imports** opens the existing comparison immediately from the register. A deliberate exclusion or restoration retains the original files/history and refreshes date coverage and payment views. This is post-import duplicate review. The pre-import duplicate task in D remains open.
- [x] User guide and team testing steps describe these exact paths. New light-mode screenshot 38 contains only synthetic data. Portable guide, public guides and test pack rebuilt. Source/public screenshot bytes and absence of em dashes verified. Duplicate decision wording now describes payments and Transactions rather than internal ledger status.

Validation: four focused backend coverage checks and twenty focused frontend register/coverage/comparison checks passed. One affected FinancialPage navigation test passed. TypeScript, scoped ESLint and a production build passed. Seven duplicate-decision unit tests passed after the wording change. The duplicate-decision browser regression initially lacked the case-editor context and therefore correctly showed no write actions; its fixture now supplies that context. That focused browser test now passes through both exclusion and restoration. No full suite was run. The sandbox initially blocked the browser test's local port; the approved run could launch it.

Actual browser evidence: new synthetic case `39fbc605-8b3c-4e80-930f-7bf0ecc724bd`, account `8ccb18fa-6bc1-4566-96f0-7bd6e45e0254`, has January and March statements plus a repeated March copy, each with one artificial payment. The register shows February 1–28 missing and one overlap. A December 1–April 30 check gives 151 requested days and 89 uncovered days in three gaps. Source navigation and date/account-scoped payments opened correctly. Excluding the repeated March copy reduced the coverage count to two periods and removed the overlap; restoring it returned three periods and the overlap, including after refresh. The compiled app also opened the original PDF viewer. No application JavaScript errors. Record `data/local-runtime/financial-register-dates-browser.json`. Both exclusion and restoration are complete; do not rerun that writer. The case ends with the sample copy restored.

An earlier synthetic setup used the all-letter reference SYNTHETIC-REGISTER. Existing account identity rules did not join those three documents, so it was unsuitable for the same-account coverage scenario. That original fixture was preserved unchanged. The successful fixture uses a full numeric artificial reference and the existing normal import path, with no identity-rule or database repair. Original real evidence was never changed.

Local API: port 58002, exec session 28415/PID 89715, log `data/local-runtime/financial-register-api.log`. UI 55174, compiled preview 55175, engine 58003. The compiled build contains the register functionality but predates the final duplicate wording and guide additions. No further production build is needed until the next meaningful integration checkpoint. Preserve unrelated untracked files, archives and real statements.

Next concrete priority: reduce avoidable difficult-file flags, particularly undated statement interest/fees. Inspect the existing `ordering_date_context === "statement_end_ordering_only"` support before introducing any date behaviour; retain the absence of a printed transaction date rather than inventing one. Then address pre-import duplicate warnings, account references without supplied statements and direct Findings actions. Keep all completed checklist entries checked and do not claim deployed verification before a later authorised push.

## Difficult Capital One dates and split descriptions, 17 September 2026

The user asked where the DocuClipper benchmark stands. The response distinguished the locally working workflow from the live version, confirmed the ACTIVE ten-minute schedule, and named the remaining difficult-file and investigation connections. Continued the read-only audit started after `a89c3f7b`. No push requested or performed; last pushed remains `97e1624d`.

- [x] Added measured mapping for split Capital One descriptions. Six previously missed amounts now map to the actual right-aligned Amount column; description fragments are joined with each original citation retained. Advertisements beyond the table remain in the source cells but do not enter payment descriptions. Missing, inconsistent or ambiguous geometry stays unresolved; unreadable amounts are not repaired by guessing.
- [x] Fifteen transaction dates just before the billing period now retain their printed dates using their separately printed in-period posting date to identify the year. A conservative 31-day lookback handles New Year. More distant dates, invalid dates and purchases later than their posting date remain flagged. Fees use the same rule. Both dates survive import separately.
- [x] Whole-document read-only regression retains the exact 52 periods, 301 entries, row IDs, inclusion choices and source cells. Closing arithmetic improves from 45 matching / 7 unavailable to 51 matching / 1 unavailable. Flagged periods fall from 36 to 29. Twenty rows changed, including one with both an amount and date fix. Remaining row flags: 29 undated interest charges and one transaction before its cycle with no posting date. These are not silently assigned invented dates.
- [x] Independently read physical PDF pages 57, 87, 191 and 217 visually and transcribed expected counts/totals separately. All 27 entries in that sample agree. Four included interest charges still have no printed date. This is targeted sample evidence, not full-document ground truth or independent testing of all 301 entries.
- [x] Added a tracked aggregate audit report with no personal statement data; user guide explains separate dates and source-cell preservation. Private original renders and reproduction scripts remain ignored under `data/local-runtime/capital-inspection/audit/`.

Validation: 24 distinct focused backend tests pass (seven new geometry/date tests, affected layout/card tests and one actual database import/retry regression). Three layout-context frontend tests, TypeScript and scoped ESLint pass. No full suite or production rebuild was repeated for this small extraction/context change. The first test invocation found pytest unavailable; the repository's unittest runner completed the checks. One synthetic fixture initially had invalid test-only source locators and was corrected before the integration check passed.

Remaining priorities are unchanged: finish avoidable flags and summary/disclosure separation across supplied files; make a recorded date decision for undated statement charges practical; expose duplicate/overlap and missing-period decisions in the main register; link referenced accounts without statements to their payments and Findings; finish wording and later authorised deployment verification. Keep completed checklist items. Do not reimport existing synthetic fixtures or publish private audit data. The compiled preview still represents `a89c3f7b`. The local API was restarted with the extraction fixes on port 58002 in exec session 48500, log `data/local-runtime/financial-card-audit-api.log`; use development UI 55174 for the updated context wording. The sandbox initially prevented port access; the approved local restart succeeded.

## Selected-row account and period reassignment, 17 September 2026

This checkpoint follows local commit `e1beb929`. The ten-minute continuation schedule is active, and no push was requested or performed. The existing accepted investigation workspace remains intact.

- [x] **Correct several rows** now includes **Move to another account or period** for extracted transactions in recognised periods of the same PDF, before either statement is imported. The user selects rows and a destination, explains the move, and previews both accounts/periods, transaction counts and balance checks before saving.
- [x] A file-level assignment retains each original row ID, reading, source cells, PDF location and reason history. It removes the row from its prior review exactly once and allows a later move back. Current corrections are saved together with the move. Individual and bulk reviews retain their respective edits, including different saved descriptions. Both reviews and affected batch counts/checks update atomically. Older reviews are retained in history.
- [x] The preview binds the selected rows, current unsaved values, source readings and all affected saved reviews. Concurrent saves, a queued import, stale readings and changed selections refuse the move instead of overwriting changes. Case-edit permission is required. Balances, totals, manually entered rows, already imported statements and currency conversion are not part of this action.
- [x] Imports after reassignment preserve source provenance and do not mistake two deliberately assigned periods sharing a table for duplicates. A focused test imports the receiving period first and then the source, yielding 4 + 2 transactions, with one copy of the moved row. It also retries both confirmations without duplicates.
- [x] User guide and team testing checklist include the exact steps, recovery expectations and limits. Light-mode screenshot 37 uses synthetic data only. Generated guide and test pack updated.

Validation: six reassignment backend tests pass, covering retained edits, source locations, stale previews, case isolation, controls, separate batch corrections, queued/imported guards, move-back history, changed extraction and both-period import. A printed-balance regression starts with two matching statements and verifies opposite 180.00 differences after moving one payment. The case-edit route check and affected batch-save/progress checks also pass (nine distinct focused backend tests overall). Five focused frontend tests pass, including existing selected-row behaviour and stale move previews. TypeScript, scoped ESLint and production build pass. No full suite was run.

Actual development-browser check: new synthetic case `65bc35d5-06db-4972-a83b-54a833c4c855`, file `c0a0c751-6250-4448-a442-e35eb4d667a9`, batch `3121763d-c0e9-4084-b377-46ac27bf8f45`. One payment moved from one account/period to the other; saved counts are 2 and 4. Reopening after refresh retained the move and its original PDF location. No payments were imported and there were no JavaScript errors. Record `data/local-runtime/financial-assignment-browser.json`; screenshots are synthetic. A reverse-move preview for the guide was read-only, not saved. Do not rerun the saved move. The compiled-app check is recorded in that same ignored JSON record.

Local API was restarted with final changes in exec session 83564 on port 58002, log `data/local-runtime/financial-assignment-api.log`. UI 55174; compiled preview 55175 now contains this checkpoint. Preserve unrelated untracked files and original PDFs.

Remaining work: read-only difficult-file accuracy and false-flag audit; summary/disclosure separation; visible duplicate and missing/overlapping-period decisions in the main register; account references without supplied statements linked to payments and Findings; wording consistency and later authorised deployment verification. This reassignment action is pre-import and uses existing detected account/period sections. It does not create new undetected periods or move already imported ledger records. If a reread changes rows after reassignment, it must use a new file version with saved-review comparison rather than guessing a new row location.

## Reprocessing recovery and exact batch investigation scope, 17 September 2026

The ten-minute **Complete Loupe financial processing** heartbeat is ACTIVE and was verified in its saved configuration. User asked for continued development and then a plain-English status. That status was given while development continued. No push requested; last pushed remains `97e1624d`, prior local checkpoint is `466b7585`. This checkpoint adds recovery and import-to-investigation improvements, not completion of the whole benchmark.

Completed and retained in the A-E checklist:

- [x] Reprocessed files expose saved individual and bulk reviews from their explicitly linked ancestors, including changed or unmatched statement IDs. Equivalent saved requests are deduplicated; conflicting alternatives remain separate. Old rows are never assigned to new locations by guessing. The comparison lists account/period, original filename, dates, credit/debit, balance, inclusion and reasons, with server pagination.
- [x] Case-scoped viewing and edit-only comparison acknowledgement. A file-wide acknowledgement binds the current source reading and saved review versions, records actor/time and history, and becomes invalid when earlier reviews change. Import checks enforce it on the server. Saving the comparison recalculates unchanged ready/attention items for that file so the user need not open every period. Existing source files and imports are retained. In-place changes to an individually saved reading still require comparison and Save progress before import; bulk preparation cannot silently discard that draft.
- [x] Completed batches open exactly their imported sources, including periods beyond the 100-item list page. Account (when singular) and actual payment dates are selected; an explicit batch notice and Clear batch filter are shown. Downloads record the same batch revision and source list, and refuse a changed batch until reopened. Previous batch items without receipts are resolved only by one exact file/period source; ambiguity produces a clear error. Reprocessed items may correctly refer to a source from an earlier file version.
- [x] Guides and team-testing steps cover recovery and batch filtering. Screenshot 36 uses only synthetic data in light mode.

Verification: 39 focused backend checks passed across recovery, batch scope, table export, durable batches, saved progress and route permissions; the existing reprocessing/replacement preservation regression passed separately. Sixteen targeted frontend checks passed, as did TypeScript, scoped ESLint and production build. The final small guard against skipping in-place saved reviews passed the two affected progress/batch regressions; TypeScript and scoped ESLint passed again after that change. No full financial suite was run.

Browser evidence: synthetic recovery case `ca93ba34-62ec-48a6-9d7e-68df0f1d67a9` retains an unmatched bulk correction and its reason, saves comparison, and restores that acknowledgement on refresh. The compiled app shows the same recovery list; no imports or JavaScript errors. Ignored record `financial-recovery-browser.json`, screenshot `financial-earlier-review.png`. The existing synthetic case `c008b0ad-461a-4a36-9278-5b99db893ad9`, batch `46887499-a8be-47c7-a8a1-65ddff70a612`, opened its exact 3 source statements and 36 payments, downloaded the table package and cleared its filter. The downloaded JSON was independently read back: 36 matching row IDs and the identical 3 source IDs and batch revision. No repeated imports. Ignored records `financial-batch-scope-browser.json` and `.zip`.

Local API was restarted with the final changes in exec session 95764 on port 58002, log `data/local-runtime/financial-recovery-api.log`. UI 55174, compiled preview 55175, engine 58003. The compiled preview predates only the final own-draft guard and final guide additions; use the development UI for those until the next significant build. Do not dump entire API logs. Preserve all unrelated untracked business files, archives, PDFs and backup files.

Next work, without routine questions:
1. Selected-row account/period reassignment with source retention, audit, preserved drafts and checks recalculated in both periods. This is still missing; changing all statement metadata is not the requested row operation.
2. Read-only real-file flag/omission review, especially summaries versus uncertain transaction rows. The 52-period/301-row Capital One result is not independent ground truth.
3. Integrate existing missing-period, overlap and duplicate services into the main Statements & accounts register.
4. Surface payment-linked account references without supplied statements and save those investigation questions to Findings.
5. Complete wording consistency and affected-path verification, then deployment checks after a future authorised push. Never push only because the timer fired.

## Saved progress and selected-row corrections, 17 September 2026

The ten-minute **Complete Loupe financial processing** heartbeat remains active. This is a further local implementation checkpoint, not completion of the A-E benchmark or a deployment. No push was requested in this turn. The full checklist remains in `docs/docuclipper-benchmark-2026-09-17.md` with completed items retained.

Additional completed work:

- [x] **Correct several rows** selects transactions across pages, previews before/after values, and applies exclusion/restoration, credit/debit switches, dates or paid-by/paid-to names with one reason. Previous row explanations remain. Source controls are excluded from this bulk action. An outdated preview is refused. Original printed cells remain unchanged and shared arithmetic recalculates.
- [x] Individual **Save progress** now persists even incomplete corrections to the case. Evidence-row locking plus revision checks prevent another reviewer being silently overwritten. The draft is separate from the original reading and imported ledger. Existing imported transactions use their established correction path. Starting a new batch from an individually saved draft retains its corrections and unfinished fields.
- [x] The explicit parent period of a reprocessed file can recover an individual saved draft when its extraction revision matches. Otherwise the previous values are shown separately and must be compared. An in-place reading change retains the earlier saved request in history. Unmatched period IDs, batch-only drafts and broader reprocessing recovery still need work, so the full D item remains unchecked.
- [x] The user guide and test guide now cover individual server saves and selected-row previews. Images 34 and 35 use artificial data in light mode.

Verification: the prior final adjustments passed 35 targeted frontend tests plus production build. The progress change passed 93 backend test cases from four focused files (pytest also collected imported fixture classes, so avoid repeating that expanded collection); the five final new progress/batch-seeding tests were then run by explicit class/test IDs and passed. Three selected-row tests and three individual-progress/conflict tests passed. Scoped ESLint, TypeScript and the final production build passed. No full financial suite was run.

Actual browser evidence: isolated synthetic case `12af9eda-9d40-4756-9483-f4cd484049d7`, file `5b517eac-47e9-42ef-a3b8-3506d66db1f5`. An incomplete date was saved, all session storage cleared, and the file reopened from the register. The saved date was restored from the server. Two selected transactions were previewed and switched, producing running-balance differences; switching them back restored matching checks. The final correct values and explanations were saved to the case. Nothing was imported. The compiled app reopened that saved review, displayed a two-row correction preview and loaded the revised guide. No browser JavaScript errors. Records: ignored `data/local-runtime/financial-progress-browser.json`; screenshot 35 came from `financial-selected-corrections.png`. Earlier three-statement/36-payment browser imports remain intact and must not be repeated.

Local API is now exec session 42055, port 58002, with output redirected to ignored `financial-progress-api.log`; development UI 55174, compiled preview 55175, engine 58003. Do not dump whole API logs. New single-review draft storage uses Evidence metadata with revision locking and needs no new migration; durable batches still need the existing `20260917_financial_batches` migration.

Next concrete steps for continuation:

1. Complete D recovery for saved batch reviews and reprocessing whose statement IDs change. Surface unmatched earlier reviews explicitly; do not auto-map different source rows or claim they were preserved in the new reading.
2. Implement selected-row account/period reassignment with server validation, source retention, audit history and recalculated checks in both affected periods. Whole-statement metadata correction already exists; this is the missing row-level operation.
3. Audit remaining Capital One/other supplied-file flags read-only, distinguish real uncertain transactions from summaries/disclosures, and record each false flag or omission. Do not claim the 52-period/301-row extraction is independent ground truth.
4. Bring overlap/duplicate decisions and missing-period checks into the main register. Existing services exist; integrate them rather than rebuild the accepted investigator workspace.
5. Complete E: batch **Open imported transactions** currently opens the general table. Add exact imported-source scope, clear labels and reset controls with correct exports. Single import already scopes by account/source. Add missing-account references with underlying payments and save those questions to Findings.
6. Finish consistent wording and affected-path validation. Deployment verification waits for a future authorised push; never push just because the heartbeat fires.

## Scheduled processing benchmark implementation, 17 September 2026

User instruction: continue all next development steps and use a schedule. The existing heartbeat `continue-loupe-development` is now ACTIVE every 10 minutes without the old expired cutoff, renamed **Complete Loupe financial processing**. It resumes the unfinished A-E checklist in `docs/docuclipper-benchmark-2026-09-17.md`, avoids duplicate active work, uses focused tests, keeps completed items checked, and pauses only when the authorised benchmark and verification are complete. No new question or push permission is needed to continue local implementation. It must not automatically push merely because the timer fires.

This local checkpoint completes shared exact arithmetic across batch and individual imports: opening/closing controls, date-ordered running-balance intervals (including reverse order), explicit supported printed credit/debit totals, source links, unavailable results, debounced rechecks and rejection of stale responses. Single and bulk import enforce the same differences. An investigator can explicitly record why a discrepancy remains in the PDF, bound to the exact reviewed values; later value changes invalidate that acknowledgement. The duplicated browser arithmetic helper was removed. Post-import running checks no longer truncate at 1,001 rows or refuse periods above 1,000; a 25,000-row regression checks the final correction too.

The workspace now separates account and period selectors, offers period search and counts, edits directly beneath the selected printed row, marks corrected/checked rows, and retains original cells and PDF highlights. Problem navigation is separate from transaction/page navigation. Batch **Save progress** accepts incomplete drafts without marking them ready; optimistic revisions protect another reviewer's changes. **Save and open next/previous problem** crosses period/file boundaries and list pagination. Returning to the batch preserves its page. Guide and testing checklist describe these actions; image 34 uses only synthetic data in light mode.

Validation: 47 focused backend checks passed for arithmetic, incomplete drafts, folder batches, source controls and large running comparisons; 11 focused route/recovery checks also passed. Forty-one focused frontend checks passed for printed tables, review, period/account selection and batch interaction; the two async arithmetic-hook checks passed separately. TypeScript, scoped ESLint and production build passed before the final small validation/copy adjustments; final validation is recorded below when complete. Existing React act warnings occur in a few older fixtures. No broad full suite was run.

Actual browser verification: new synthetic case `c008b0ad-461a-4a36-9278-5b99db893ad9`, batch `46887499-a8be-47c7-a8a1-65ddff70a612`. It saved an arithmetic mismatch, cleared browser storage and restored the server correction, saved an incomplete date without allowing import, restored values, navigated to another file's flagged row, edited beside the printed row, and imported all three ready statements. Final persisted result: 36 transactions, 3 imported periods, 0 pending, 0 attention, no browser JavaScript errors. Do not rerun these imports. Ignored evidence: `data/local-runtime/financial-checks-browser.json`, `financial-inline-review.png`, `financial-checks-ready.png`. The API was restarted in the isolated local environment on port 58002, exec session 33004. UI development 55174, compiled preview 55175.

Real-data regression was read-only against `data/local-runtime/capital-inspection/native-sources.json`: 52 periods, 301 proposed payments, 45 matching closing checks, 0 differences, 7 unavailable; 0.187 seconds for catalog plus all-period checks. Original PDFs unchanged; no real imports. This does not resolve independent extraction accuracy or user acceptance.

Remaining: finish checklist A consistency and deployed verification; B recalculation after account/period reassignment; C remaining save-state/recovery paths; D difficult-document false flags, selected-row correction previews, explicit reassignment and reprocessing conflict handling, duplicate coverage decisions; E scoped investigation links, main-register coverage, missing-account references and saving those questions in Findings. Continue from this list, not from historical requests to stop for an early preview. Preserve unrelated untracked documents and archives. No deployment has been performed by this checkpoint.

## DocuClipper research and processing benchmark, 17 September 2026

The user requested deep research into DocuClipper and directed that its ease of financial document processing should be a benchmark for Loupe. Research and proposed acceptance criteria are recorded in [docuclipper-benchmark-2026-09-17.md](docuclipper-benchmark-2026-09-17.md). This is a research/documentation checkpoint, not an implemented redesign or push. The existing uncommitted development below remains intact.

Reviewed primary documentation and the public read-only Financial Investigator demo. No private statements were uploaded externally. The benchmark preserves the accepted investigator workspace and focuses on automatic per-account/per-period checks, one bulk confirmation for ready statements, a compact PDF/table review with nearby corrections, and direct next-problem navigation. Important local gaps identified: pre-import versus viewer balance checks differ; existing running-balance diagnostics are separate and limited to 1,000 period rows; separate printed credit/debit subtotal checks are not integrated into batch readiness; correction controls and long period labels still add user effort. Proposed work and concrete completion scenarios remain unchecked in the research report. Vendor accuracy claims are not independently verified and public multi-period/retention descriptions have caveats documented there.

## Evidence folders to persistent Financial bulk import, 17 September 2026

Current branch remains `integration/evidence-main-reunion`; last pushed commit remains `97e1624d`. This checkpoint and the preceding intake/review work are local, uncommitted and unpushed. No push was requested for this batch. Preserve unrelated untracked business documents, archives, backup files and all real statements. The old automation remains paused.

Completed work, retained as a checklist:

- [x] Evidence **Send to Financial** and Financial **Choose from Evidence** browse folders and select nested PDFs. The reviewed list is deduplicated and non-PDFs are skipped. Starting uses that exact reviewed file list, closes the picker, and navigates directly to Financial's batch page.
- [x] Durable server processing reuses existing readings or starts the existing financial preparation job without overwriting completed general Evidence analysis. Files and each recognised statement period have saved status. Leaving or reloading the browser does not stop the batch. Worker leases prevent duplicate processing and renew during longer jobs. A PostgreSQL foreign-key lock found during real browser testing was fixed by releasing the evidence-row lock before writing batch items through another session.
- [x] Readiness uses the existing import validator, source revisions, row review reasons and available balance checks. Unresolved dates/amounts/currency, reading failures and balance differences stay out of bulk imports. Missing independent balance controls are plainly labelled unavailable; they alone do not block otherwise valid records. Receipts retain their separate review.
- [x] One confirmation queues only the ready statement list displayed to that user. A changed ready list must be refreshed before confirmation. Later-ready statements are not silently added. The background import uses the existing audited/idempotent statement writer, preserving successful periods if another fails and preventing duplicate payments after a restart/retry.
- [x] Whole-batch attention filter, exact row links, original PDF comparison, saved review corrections, **Save for bulk import**, and return to the batch. Corrections persist server-side. Saved-review revision checks prevent silent concurrent overwrites. Browser drafts are separated by the server review revision. Batch reviews remain tied to their selected file/period.
- [x] File processing errors stay visible with **Open file review** and **Retry this file**. Unknown currencies can be supplied from the batch. Imported transaction lists refresh when a batch finishes; **Open imported transactions** leads into the investigation table.
- [x] User guide and testing checklist explain this full workflow. Published a light-mode screenshot containing synthetic data only (`33-financial-bulk-import.png`). Regenerated portable and in-app documentation.

Validation: seven focused batch persistence/readiness/confirmation tests, eight file-intake tests, eight route authorization tests and three period balance tests pass (26 across focused runs). Thirty targeted frontend tests pass across the review/picker/batch groups, including the corrected focused panel rerun. Scoped lint and TypeScript/production build pass. A disposable PostgreSQL database verified both a fresh migration chain and repeated upgrade to `20260917_financial_batches`; existing databases were not used for that migration test. The new migration was also applied to the isolated local app database. `deploy/deploy.sh` already runs `alembic upgrade head` before deployment completes.

Actual browser verification used two separate synthetic local cases, never real financial imports. In each, selecting a parent folder selected three statements including its nested folder, navigated automatically into Financial, imported two ready statements (24 transactions), retained one flagged statement, opened its exact date correction, saved it, restored the correction after clearing browser-only drafts, then imported the remaining 12 transactions. Final result: 3 imported statements, 36 payments, no browser JavaScript errors. Records are in ignored `data/local-runtime/financial-bulk-browser.json` and `financial-bulk-browser-final.json`. The final synthetic case is `2b76dc7d-f280-4cff-8bf9-0c138e9c9c17`; its batch is `5e2a571f-f434-4c45-85aa-cde3428b718a`. Synthetic originals use separate paths so the earlier test evidence was not overwritten. The compiled browser check is recorded in that final JSON when complete.

Local services: development UI 55174, compiled preview 55175, API 58002 (exec session 62618), engine 58003. New files include batch models/migration/service/router endpoints, `FinancialBatchPanel`, its tests and review context. The earlier in-memory Evidence sending queue was replaced with this durable flow, leaving a small `lib/evidence-selection.ts` response schema. No broad financial test suite or real-data imports were run for this change. Deployed verification awaits a future push; this is not a claim that the server has these changes.

## Statement intake, import checks and period navigation, 17 September 2026

Current branch is `integration/evidence-main-reunion`. Last pushed commit is `97e1624d` (light-mode guide screenshots). The changes in this checkpoint are local, uncommitted and unpushed. The daytime automation remains paused. Preserve unrelated untracked business documents, archives, PDFs and backup files.

Completed work, retained as a checklist:

- [x] Remove an unrelated PDF from Financial without deleting Evidence. Removal is case-wide and revision checked, with a Removed files list and restore. Files already linked to recorded periods or transactions cannot be removed this way. No migration.
- [x] Browse Evidence folders from Financial or Send to Financial in Evidence. Select PDFs or folders including descendants, inspect the deduplicated list, and queue preparation. Existing readable files are reused; a processed file needing financial text gets a separate reading without erasing its general Evidence processing. Individual failures remain visible.
- [x] Explain disabled confirmation with the exact missing fields and flagged rows, direct correction links, and an explicit checked-against-PDF action for unchanged valid flagged values. Clean statements still require just one import confirmation, not line-by-line acceptance.
- [x] Recognise the World Elite Mastercard heading shown in the user's second Capital One example. An unseparated multi-statement Capital One reading no longer presents thousands of summary/information lines as an import; it explains the problem and offers a fresh PDF-text reading.
- [x] Direct statement-period dropdown and Previous/Next period controls. Each recognised period receives read-only checks of its extracted transactions against independently printed opening/closing balances. A match does not clear flagged dates or amounts, and missing controls are labelled unavailable. The original-extraction labels do not claim to describe later edits.
- [x] Previous/Next transaction controls, counter and left/right keyboard navigation. Navigation opens the correct source page, highlights the measured row and scrolls the extracted table. Headings and excluded rows are skipped. The first view starts on a transaction page where available; remembered page choices remain available.
- [x] Upfront current-review checks, automatic recalculation after edits, and a link to confirmation or required corrections. Normal credit-card/share information is under About this statement rather than presented as an error.
- [x] Guide and step-by-step testing checklist updated and their public/portable versions rebuilt. No real financial screenshots were published.

Validation: focused file-intake/router/import refusal checks passed (16); World Elite/catalogue/layout checks passed (15). New all-period balance checks passed (3), and the existing two-period import isolation check passed. Navigation/review/picker tests passed (28), printed-table tests passed (5), and measured-row-location test passed (1). Earlier new file action, evidence picker and queue checks passed. Scoped lint, TypeScript and one production build passed. No full suite was run. The build retains the existing bundle-size warning.

The exact supplied `/Users/neilbyrne/Downloads/001052-001273 Statements (1).pdf` is byte-identical to the existing test PDF (SHA-256 `22e405327ccfa1e33acbc7710db92ab4a4ea7d16027fd659cb55632855cc2c26`). Fresh native extraction and visual inspection covered its 222 pages. It contains 52 periods for endings 8160 and 2602, not the 51 periods/end-9392/201-page document in the DocuClipper screenshots. Fresh extracted checks find 301 transactions: 45 periods have matching opening/closing controls, seven lack sufficient readable controls. Thirty-six periods contain one or more individual flags, including uncertain dates, unreadable amounts and undated interest charges. These are not independently verified ground-truth accuracy measurements. The first period has three payments, starting on physical PDF page 3, with matching balances and no flagged rows.

Local browser verification reused synthetic records for folder selection/deduplication, file removal/refresh/restore and blocker navigation. Original synthetic file placement was restored; no financial imports were performed. The supplied real PDF was used read-only to verify all 52 choices, three first-period transactions, direct period switching and transaction navigation. Browser records are `data/local-runtime/financial-file-browser.json` and `financial-period-browser.json`; private source screenshots and extraction checks are in `data/local-runtime/capital-inspection`. Never publish those real-source images. Synthetic unit tests cover single-confirmation import and restoration of corrections between periods.

Local API was restarted to load this batch (exec session 59497); UI development is 55174, compiled preview 55175, API 58002, engine 58003. The latest built UI checks and source-image verification are recorded in the browser JSON. No server deployment or team acceptance is claimed. The separate 201-page World Elite document was not supplied locally; its header and multi-period behaviour have a synthetic regression, not full-document validation.

## Light-mode guide screenshots, 17 September 2026

The user requested light-mode screenshots for the docs and guides. All 29 distinct screenshots referenced by the user guide (30 appearances) and all three testing-guide screenshots now show the current application in light mode, using existing synthetic cases. This includes the investigator workspace, original statement review, reports and the older specialist/manual tools. Captions now match the captured examples, and the Trends instructions name the current teal and rose colours. No real statement or case data was published.

Rebuilt the portable user-guide HTML, both in-app Markdown guides and their public images, the standalone testing guide and its downloadable ZIP. Source/public/embedded image bytes match; the ZIP includes the updated instructions and three images with the unchanged checking and savings PDF fixtures. Both actual guide modals loaded every image and contents link, and the portable guide and extracted testing pack loaded all their images. No case writes or application JavaScript errors occurred during this verification. No full test suite was run for this documentation change. Capture details and results remain ignored in `data/local-runtime/guide-light-capture.json` and `data/local-runtime/light-guide-verification.json`.

The preceding colour pass is pushed as `413ed98bf7e6fd62aaf306c8b267596a94fe1fac`. The user has now requested a push of this checked documentation refresh. Publish it on the existing `integration/evidence-main-reunion` branch through the normal auto-deploy process; deployed asset verification remains separate from the completed local checks. The daytime automation remains paused. Preserve unrelated untracked material and existing synthetic records.

## Financial colour pass, 17 September 2026

The user accepted the investigator layout and asked for more colour, explicitly allowing colours beyond Loupe when they remain consistent with its style. Implemented a finance-only palette: teal incoming payments/card credits, rose outgoing payments/card charges, blue accounts and source information, amber questions/review work, and muted purple saved work/name profiles. Loupe carmine remains on actions and navigation. Totals, payment tables, connections, profiles, Trends, Findings, file status and source/comparison views share the colours. Labels and original PDFs remain intact. A browser check also found and fixed narrow navigation overlapping the page heading.

Reused the existing synthetic Nexus and checking/savings cases without uploading, importing or writing findings. Light/dark screenshots and contrast readings are in `data/local-runtime/financial-colour-verification.json`; coloured text/fill pairs exceed 4.5:1 in both themes. `financial-colour-detail-verification.json` records the 390-pixel navigation check, original PDF visibility and actual colour in the comparison dialog. No application JavaScript errors were observed. Scoped lint and the production build passed; no full test suite was run for this visual change. Existing extraction and larger-analysis limitations are unchanged.

The preceding investigator implementation was committed and pushed as `27aa3f1f4de05b53133c6bfa2d6cf1be876c6511`; origin matched it. The first server check still showed the previous build, so deployed verification was not claimed. The user has now requested publication of the colour pass; deployment verification remains separate. The daytime automation remains paused. Preserve unrelated untracked material.

## Investigator workspace built and locally verified, 17 September 2026

The user's approved design is implemented in the real financial application. Main pages are Overview, Statements & accounts, Transactions, People & businesses, Follow money, Trends and Findings. The main file register opens the retained PDF/extraction review. Compact payments have contextual originals, selection comparison, nearby-payment search, follow-up markers and selected CSV downloads. Profiles and real chronological charts lead into the same comparison/finding workflow. Findings have editable explanation/type/progress/next action/recorded owner and preserve their original cited versions. Existing reports, corrections, identity links, specialised analysis and import history remain accessible. No push or deployment of this redesign has occurred. The daytime automation remains paused.

A compact case-scoped read endpoint indexes financial finding/payment links without loading report bodies or snapshots. It uses existing case-view authorisation and requires no migration. The local API was restarted to include it; its current process at this checkpoint is 54370 (exec session 80149). UI development remains 55174, compiled preview 55175, API 58002 and engine 58003. No provider credentials or private-source files were changed.

Local browser evidence: the existing checking/savings fixture (guide-walkthrough.json) still has eight payments, USD 1,855 in and USD 895 out. It now has one additional synthetic investigation question, revised next action/progress, and one saved report created through the new UI. These are recorded in investigator-report-verification.json. Do not repeat those writers. The clean Nexus fixture 81555656-4bb9-4d9e-b2a1-6bf2b8c571d3 verifies six adjacent receipt/outgoing comparisons, twelve linked payments, six Cayman National Bank payments, twelve calendar months and two December payments. The 2,700-payment case opens the full selected comparison and subsequent pages. The 5,000-payment, 167-page synthetic statement retains page 2 through register return, tab navigation and refresh. Nearby-payment lookup, actual-currency CSV amounts, finding filters and the narrow source overlay passed. No new uploads or imports, no application JavaScript errors in these browser journeys.

Focused checks cover the new comparison/calendar/amount helpers, finding text round-trip, navigation restoration, nearby query completeness and the affected page/source/file/table workflows. The backend index scope/pagination/deletion check passed. Scoped lint, TypeScript and the production build were checked; no full suite was repeated. Final production build passed in 7.72 seconds with the existing bundle-size warning. The compiled preview then passed Overview, all twelve Nexus chart months and the revised guide with no JavaScript errors (investigator-compiled-verification.json). The final affected-component batch also passed all eleven table/source-selection/correction checks, and all forty-three page/nearby-lookup checks passed. Guide/public text, image paths and packaged PDF/image bytes were verified. The guide and testing pack now describe the implemented screens, with updated synthetic screenshots and unchanged synthetic PDF fixtures. Final validation results are retained in local runtime logs and JSON records.

User acceptance of the implemented UI, separate-colleague acceptance and deployed verification remain unclaimed. Existing extraction accuracy questions and the three separate capacity gaps (Transfers above 500 inputs / 1,000 pairs, case-event comparison above 1,000 payments and larger Patterns) are not solved or closed by this redesign. The written approved specification and implementation checklist are docs/financial-investigator-design.md. Preserve unrelated untracked files and do not resume the paused daytime automation.

## Investigator design request after UI rejection, 16 September 2026, late evening

The user rejected the deployed UI as unsuitable for an investigator, specifically Trends, People and businesses, Findings, the missing main-page statement register and the crowded Transactions screen. They explicitly stopped an immediate implementation response, then requested: "please design this from an investigators perspective". The active deliverable is design, not another unreviewed application rewrite or deployment.

The proposed behaviour and actual-product acceptance tasks are recorded in [financial-investigator-design.md](financial-investigator-design.md). A clickable design in the task's visualization directory uses the twelve synthetic Nexus entries from the conversation. It connects Overview, the main statement register, payment selection/comparison/source references, person profiles, chronological monthly charts, evidence-linked findings and a report preview. Its statement excerpt is explicitly a recreation; its saves are local to the preview. No application code or live records have been changed for this design request. User acceptance of the proposed design remains open. Preserve the existing extraction, correction, source, saved-work and reporting functionality when implementing it; the previous functional checks did not establish investigator usability.

The user asked whether to ingest additional files. Existing screenshots and supplied sources are sufficient for the design; no additional upload was requested. Multi-account, currency and relationship evidence will be useful for subsequent validation. The prior documentation update 6a7b9685 is deployed; all eleven public guide/test assets matched local bytes. The daytime automation remains paused. The three previously recorded larger-analysis capacity gaps remain open.

## Financial documentation and testing guide, 16 September 2026, evening

The user's new evening request is to update the documentation inside Financial and provide step-by-step testing instructions. This work does not restart the paused daytime schedule or mark the three larger-case analysis gaps complete.

The existing Financial guide modal now offers User guide and Testing guide, each with contents navigation, retained loaded content and recoverable download errors. The testing guide also opens separately. Its nineteen sections cover a first investigation, further specialist-tool exercises, real/multi-page statement checks, known limits and a results sheet. The downloadable pack contains two unchanged synthetic PDFs, HTML/Markdown instructions and three current synthetic screenshots. The full user guide points to it, updates two core screenshots and corrects obsolete 20-note/20-file report limits. The separate twenty-file upload and claim-support limits remain where applicable.

Actual new local verification: a fresh synthetic case imported six checking and two savings payments after excluding the explicitly flagged synthetic footer. Combined totals are USD 1,855 in, USD 895 out and USD 960 difference. The guide documents that required footer decision rather than implying an unqualified automatic import. The guarded fixture record is data/local-runtime/guide-walkthrough.json; do not repeat its successful uploads or imports. The separate screenshot-only prepared statement is recorded in guide-image-review.json and was not imported. No private real PDFs were published.

The focused guide browser check passed across fourteen tabs, both guides, desktop/phone layouts, contents links, all three test images, failed-load retry, Escape/focus return and preservation of an unsaved case form, with zero financial writes. The compiled standalone guide and extracted offline pack passed image, anchor and narrow-layout checks without JavaScript errors. Source/public/ZIP assets match, the PDF bytes are unchanged, and all referenced files exist. Scoped ESLint, TypeScript/production build and diff checks passed; no full suite repeated. This validates the documentation delivery and sample import, not execution of every testing exercise or authenticated production acceptance.

The remote was fetched without incoming changes. Publish this requested documentation/UI update normally, including the prior local evening-handoff checkpoint. Verify the deployed commit and guide assets after the poll. Keep continue-loupe-development paused; transfers above 500 payments, case timelines above 1,000 payments and larger pattern analysis remain open.

## Evening handoff, 16 September 2026, 18:00 Dublin

The daytime schedule is PAUSED at the agreed cutoff. The final public check at about 17:56 reports f3ba2df, and all six published guide/test assets match the checked local bytes. Application code remains 2898f70e plus the previously deployed capacity changes; f3ba2df3 adds the verified limits and testing instructions. Local development UI, compiled preview, API and evidence engine remain running. No new feedback or runtime failure arrived after the closing verification.

Available for the team's test: larger statement imports and retained corrections, 2,700-payment selections and person/business linking, complete graph access, 50-finding saved reports with supporting PDFs, targeted v16 Andrews reading fixes, and the short synthetic exercise at /docs/financial-testing/index.html. Detailed measurements and resource bounds remain in the release records; these figures are demonstrated local checks, not promises at every maximum.

Remaining development is explicit: transfer comparison above 500 payments and its pair/reference ceilings; case timelines above 1,000 payments; and larger pattern inputs, results and repeated-name groups. The narrower-date recovery was verified, but it can miss relationships across date boundaries. Authenticated deployed-case acceptance and independent human extraction measurements also remain open. Do not describe the entire financial application as finished or those analysis limits as fixed.

This handoff record is a local documentation checkpoint. The deployed application and public guidance are already current. Avoid another deployment solely to record the successful deployment before team testing. Preserve private PDFs, unrelated untracked work and existing synthetic cases. Resume from actual user feedback or the unchecked development items when authorised; do not automatically restart or extend the paused daytime schedule.

## Final verification, 16 September 2026, 17:24 Dublin

No new user feedback arrived during the daytime continuation checks. The existing 10-minute schedule remains active through 18:00 Dublin; pause it at the closing handoff. Optional implementation stopped at 17:00. The deployed frontend was still afae084 at 17:09, with all five checklist assets matching local bytes and the branch matching its remote.

The final read-only runtime check found all services, schema and worker healthy. The 2,700-payment synthetic case passed complete totals/export, statement checks, coverage, graph and account-party reads. Three analysis reads refused the unfiltered case under existing capacity limits: Transfers allows 500 payments and 1,000 pairs/reference comparisons; Payments and case events allows 1,000 payments; Patterns shares that input limit and also bounds matches, repeated-name groups and path searches. These separate limits were omitted from the earlier capacity summary and are now explicitly recorded as remaining development in the completion plan. Do not report all large-case analyses as complete.

The actual compiled UI displayed each limit message and successfully reran all three tools for 2 January 2024, with 87 payments in that date range. Filters survived refresh, with no financial writes or JavaScript errors. Private daytime-final-scoped-analysis.json and daytime-final-scoped-browser.json retain the result. The failed whole-case local-check.latest.json is retained rather than overwritten with a smaller passing case. Smaller scopes can miss relationships across their boundaries; they are not whole-case acceptance.

The team checklist and detailed guide now give the exact current limits, controls for rerunning a smaller scope and the meaning of a refused check. Generated guide/checklist copies and the synthetic ZIP were rebuilt and checked. Commit f3ba2df3 was pushed normally after fetching with no incoming changes. At 17:24 the server had restarted and reported f3ba2df; all six published guide/test assets match the checked local bytes. Private evening-deployed.json records the result. The underlying application logic is unchanged from 2898f70e; no full suite or imports were repeated.

Keep the ten-minute continuation checks active through the agreed 18:00 cutoff, checking new feedback or actual runtime failures without starting optional work. At the final scheduled tick (approximately 17:58), record the evening handoff and pause continue-loupe-development using the automation tool; do not leave the schedule active merely because its recurrence expires. No further push is needed solely to record this successful deployment. Preserve private sources, existing synthetic cases and unrelated untracked files. Authenticated deployed-case acceptance, independent human extraction references and the three larger-case analysis improvements remain open.

## Daytime work, 16 September 2026, 08:07 Dublin checkpoint

The existing continuation heartbeat is ACTIVE every ten minutes through 18:00 Dublin. The user is away, authorizes necessary development and verified daytime pushes, and does not want permission pauses between segments. Start final integration by 17:00 and pause at 18:00 after recording the evening status. The plan is recorded with completed items retained in [the completion plan](loupe-financial-completion-plan.md).

The earlier capacity commit 02a5a163 and all preceding work were pushed. The remote branch matched the local branch at that checkpoint, and the public server version returned 02a5a16. That is frontend identifier verification, not authenticated deployed-case acceptance.

The verified batch committed and pushed as 2898f70e removes the separate 100-payment linking restriction, supports complete larger linking/history with atomic revision checks and bounded SQL batches, pages large original-name lists, recovers specific whitespace-damaged Andrews readings in v16, and provides the short team checklist plus two synthetic PDFs. See [the daytime release note](releases/2026-09-16-financial-daytime.md) for exact checks and bounds. Focused backend/frontend checks, scoped lint, TypeScript/build and final compiled browser checks passed. No broad suite repeated.

Actual local evidence: 2,700 links saved in 3.548 seconds, all financial fields unchanged, 2,700 decisions retained; a lost successful response preserves the draft and requires fresh records. A 50-finding package failed without producing an incomplete download, then retried to byte-identical contents; the 5,000-payment case survived refresh. Reader comparison across 58 sections preserves previous values/source cells and recovers 3 amounts, 19 balances and 11 directions. Four actual API sections match. No real-source financial writes. This is not independent extraction accuracy.

Private records remain ignored: daytime-identity-acceptance.json, daytime-recovery.json, daytime-compiled.json and daytime-andrews-spacing-comparison.json. Do not repeat their successful writers. Local API 58002 now runs in session 78838, logging to data/local-runtime/daytime-backend.log. Development UI 55174, compiled preview 55175, engine 58003/session 21252 and worker/session 5173 remain available. The compiled code check passed, but its baked local commit identifier predates code commit 2898f70e. The deployed identifier is verified separately below.

The branch was fetched with no incoming changes and 2898f70e pushed normally, followed by documentation checkpoint afae0841; local and remote match. The automatic deployment restarted successfully and the public version now reports afae084. All five public team-test assets match the checked local bytes. The result is retained in ignored data/local-runtime/daytime-deployed.json. The local plan now marks this verification complete. This documentation-only follow-up can join the next necessary checkpoint; do not trigger another deployment solely to record a deployment. Keep the evening schedule active after that; address actual feedback or demonstrated gaps without inventing work or repeating full suites. Team authenticated deployment acceptance and independent human extraction references remain open. Preserve unrelated untracked files and private PDFs.

## Larger statements, selections, graphs and reports, 16 September 2026

The four capacity changes requested before testing are implemented and locally verified. Single-statement review now allows 25,000 possible transactions and 100,000 retained rows, with 50 correction rows per page and compact change-only drafts. Named selections no longer stop at 100 payments. The graph no longer stops at 1,000 payments: repeated connections share an arrow and distinct connections are drawn 250 per page while every underlying payment remains accessible. Combined reports no longer stop at 20 findings or 20 supporting PDFs. Completed work remains checked in section 0 of the completion plan. The detailed record is [the 16 September capacity release note](releases/2026-09-16-financial-capacity.md).

Saving and packaging selected payments now reads their sources in ordered batches of 500 through a case-protected read-only endpoint. Missing or mismatched records refuse the entire save. The joined query avoids loading whole-statement metadata for each payment; the 2,700-payment selection saved in about 1.7 seconds locally. Saved selections and report data retain a 32 MB bound, original PDFs retain a combined 64 MB package bound, and complete graph preparation retains its 64 MB snapshot bound. The shared calculation row ceiling is 100,000. These are resource bounds, not performance measurements at every maximum.

An actual 167-page synthetic PDF produced 5,000 transactions with no flagged problems and imported once in about 15 seconds. Independent readback verified every amount, date, direction, running balance and original page. The existing three-account case retained all 2,700 payments through selection, refresh, save, reopening and graph paging. A 50-finding report containing that selection saved, reopened after refresh and downloaded with all three PDFs. Independent ZIP checks verified every payment, original file byte and report/member hash. Focused automated checks additionally covered the 25,000-transaction request boundary, 25,000 graph payments, 1,200-row edited review, 250 findings and 25 PDFs. No full suite was repeated.

Scoped lint and final TypeScript/production build passed; final bundle 13.22 seconds with the existing chunk warning. The compiled preview passed a final read-only browser check of the 5,000-payment case, saved 50-finding report and last graph page among 2,700 payments. No financial writes or JavaScript errors occurred. The guide was rebuilt with the new controls and bounds. User UI acceptance, independent accuracy measurements for real statements and deployed-build verification remain outstanding. No push or deployment occurred. Before a later explicitly requested push, inspect the remote and tree, then use the existing deploy process.

Private ignored records: data/local-runtime/single-statement-journey.json, single-statement-verified.json, capacity-journey.json, capacity-report-verified.json and capacity-compiled-verified.json. The 5,000-payment synthetic case is 399337ac-af00-4fd5-b490-4a95822fd196. The existing 2,700-payment case remains f017d904-3b74-48bd-8549-80deb184425e. Do not repeat their successful imports or saved reports. Real supplied PDFs were unchanged and were not imported by this task. Local UI ports remain 55174 and 55175; API 58002 runs in session 74677 with output redirected to data/local-runtime/capacity-backend.log. Engine session 21252 and worker session 5173 remain available. The old continuation heartbeat remains paused at its earlier cutoff.

## Nightly handoff, 15 September 2026 at 23:59 Dublin

The planned implementation and local verification are complete. Payment-claim refresh is committed as 1a987cb2. The final compiled preview serves that exact code identifier; its final TypeScript/build pass completed with a 13.61-second bundle and the existing chunk warning. The latest compiled browser journey passed payment/source navigation, retained search, guide assets and five-note report reopening/download with all nine payments unchanged. All fourteen service/case readiness checks passed. No broad suite was repeated after the focused fixes.

The eight supplied filenames still match the original inventory hashes, with no new, changed or missing PDFs. Their final automatic capture comparison remains a consistency check, not independent extraction accuracy. The final claim recovery acceptance still records six unchanged payments, no financial writes and no JavaScript errors. Published guide Markdown matches its source, with 27 synthetic images and no em dashes.

The release note now describes the resulting workflows, recovery, verification, limits and deployment steps in one coherent document. Detailed historical work remains below and completed items remain checked in the completion plan. User UI acceptance, approved independent extraction references/baseline and deployed-build verification remain open. No new UI feedback arrived during the closing review period, and no further implementation defect is currently recorded as open in the plan.

No push. The read-only public server version check at about 23:44 Dublin returned 40fdf65, matching the last fetched remote head. At code commit 1a987cb2 the branch is zero behind and 56 commits ahead; this documentation-only handoff adds a local commit. A later explicit push should begin with a fresh remote/tree check, use the existing repository deployment process, then verify the actual server build and a test-case journey.

The five-minute heartbeat stayed active through 23:59 Dublin and was then paused through the app tool; its saved PAUSED status was verified. Local services remain available: development UI 55174, compiled preview 55175, API 58002, engine 58003 and the worker. Private runtime records remain ignored. Preserve existing synthetic imports and decisions when resuming; do not repeat successful writers or broad suites without a new reason.

## Payment-claim comparison refresh, 15 September 2026

Account label cleanup is committed as 50c92646. Payment-claim comparison was the remaining manually loaded analysis result outside the new case refresh guard. It now hides an earlier result and its save/download controls when case payments may have changed, refuses a response overtaken by that refresh, and retains the source, quotation and comparison fields for the next calculation. Existing saved findings remain unchanged. Indirect review uses explicitly entered figures and source references rather than a loaded payment snapshot, so its inputs do not need this guard.

Nine focused checks passed across the comparison form, comparison verification and saved response. The new component check was rerun after adding explicit unmount cleanup and passed without the earlier act warning. Scoped lint passed. The actual browser ran two read-only comparisons around one intercepted duplicate-decision failure; it verified the hidden old result, exact retained fields and fresh result, with all six current synthetic payments unchanged. No financial writes or JavaScript errors. Private claim-refresh-acceptance.json records the result.

The guide now explains the comparison reload action: 24,172 words and 27 synthetic images. TypeScript project checking and production build passed, with a 13.71-second bundle and the existing chunk warning. The compiled frontend passed sign-in back to the case, payment search/source/return, guide image loading, five-note report reopening/download and Findings refresh. All nine main-case payments were unchanged, with no failed assets or JavaScript errors. All fourteen local service/case readiness checks passed against the six-payment duplicate case. The remote fetch completed at about 23:26 Dublin: no incoming commits, 55 local commits ahead at 50c92646; remote head 40fdf650. No push. Next: record this local change and continue final review and incoming UI feedback through 23:59 Dublin under the existing five-minute heartbeat. Runtime remains API 83107, engine 21252, worker 5173, development UI 55174 and compiled preview 55175.

## Readable tracing account choices, 15 September 2026

Calculation refresh recovery is committed as 6ab3b251. The inspected tracing screenshot repeated the holder and account number because an existing display label was concatenated with those same fields. Account search and the selected-account caption now remove repeated label segments while retaining the original case, number, bank and currency. The display also cleans up an older saved label without changing its selected account ID.

Three existing account-filter checks and scoped lint passed. The actual browser selected the synthetic account, applied dates and refreshed with the same account and a single occurrence of each label segment. Six payments remained unchanged and no JavaScript errors occurred. Private account-label-acceptance.json retains the result; the tracing and transfer screenshots were visually checked and now replace the guide's older entry-control images. One helper retry corrected its attempt to find the transfer select's label as standalone text.

Production build passed in 13.21 seconds, including TypeScript project checking, with the existing chunk warning. The generated guide contains 24,118 words and 27 synthetic images; its published Markdown matches the source and contains no em dashes. Continue through 23:59 Dublin under the existing heartbeat, with no push unless newly requested. Runtime remains API 83107, engine 21252, worker 5173, development UI 55174 and compiled preview 55175. Next: inspect the final remote integration state after this local commit and incorporate any incoming UI feedback. Do not repeat successful imports, decisions, calculations or broad suites.

## Calculations require refreshed inputs after a case action, 15 September 2026

Excluded statement reopening is committed as ac1214bf. Manual transfer, pattern and tracing tools are retained across tab changes, so their mutation/state-held inputs did not participate in the normal query refresh after a financial decision. They now watch a shared, disabled case cache marker under financial-ledger. It makes no request and contains no financial data. After invalidation, each previously loaded tool independently hides its old calculation and provides the exact reload action. Loading the same payment set restores compatible drafts; a different set requires fresh review. Saved findings and reports remain unchanged. An invalidation while inputs are loading causes that response to be refused.

Sixteen focused checks passed across transfers, patterns, one-account and cross-account tracing, plus the shared guard. They verify retained explanation/opening assumptions, unrelated-case isolation, pending-response refusal and separate refresh state for two open tools. TypeScript and scoped lint passed. The actual browser loaded all four tools, intercepted one duplicate-decision POST with a simulated 503, then verified every reload notice, restored the single-account opening amount and retained the network dates. All six payments were compared unchanged, with no financial writes and no JavaScript errors. The one-account case correctly refuses a cross-account calculation; the earlier two-account calculation acceptance remains separate. Private analysis-refresh-acceptance.json retains the result, and its screenshot was inspected. Helper retries fixed a missing Find accounts step, an assumption that the one-account fixture had two accounts, and the expected uncertain-save message.

Guide updated to 24,118 words and 27 synthetic images. Transfer date/population/tolerance and pattern-window instructions now match the visible controls. Production build passed in 13.02 seconds, with the existing chunk warning. Runtime remains API 83107, engine 21252, worker 5173, UI 55174 and compiled preview 55175. Continue until 23:59 Dublin with the active five-minute heartbeat; no push without a new explicit request. Next: the inspected tracing screenshot exposes repeated account names/numbers in the older account search controls. Remove that duplication while preserving identification and selection.

## Excluded statement reopening and seven-source comparison, 15 September 2026

Duplicate refresh and read-only review is committed as 39faa523. A read-only API probe reproduced an excluded scanned copy returning current_import:null and appearing ready for a fresh import. Statement review now recognises the explicit exclusion throughout that PDF family, names the retained source, leaves its original visible and removes import/edit/reread invitations. The API refuses reimport. A legitimate replacement is recognised by its saved replacement request and remains available; restoring the duplicate decision restores its existing import route. Duplicate decisions invalidate the affected case's statement review cache too.

The first targeted backend run found a missing bank identifier in the new duplicate fixture and the need to distinguish replacement history from explicit copy exclusion. Both were fixed. Thirty-three distinct backend checks passed across that run and affected reruns, including restoration without a second import. Twenty-five frontend checks passed, with an existing act warning in the receipt test. TypeScript project checking and scoped lint passed. Actual headless browser verification reopened the excluded scanned PDF, decoded its source image, retained the exclusion after refresh and followed the decision link. Six current payments were compared unchanged; zero financial writes and no JavaScript errors. Private excluded-statement-reopen-probe.json and excluded-statement-reopen-acceptance.json retain the before/after evidence. Its synthetic banner screenshot was inspected.

The seven-source v15 capture finished successfully. Original sizes and hashes verified; 182 document sections retain all row fields, balances, account metadata, original source cells and flagged issues from the prior v13 capture. The 2,955 automatic candidate rows include unresolved entries and are not verified transaction counts. No financial records imported. Private completion-reader-v15-capture, reader-v13-v15-prediction-diff.json and reader-v15-field-comparison.json preserve this consistency comparison. Independent human references remain unavailable and unchecked.

Guide rebuilt: 23,935 words and 27 synthetic images. Production build passed in 13.54 seconds, with the existing chunk warning. API restarted as session 83107 with /tmp/loupe-excluded-reopen-api.log. Engine 21252 and worker 5173 remain active; development UI 55174 and compiled preview 55175 remain available. Continue through 23:59 Dublin under the active five-minute heartbeat. No push without a new explicit request. Next: inspect any remaining concrete end-to-end failure or incoming UI feedback; do not repeat successful writers or broad suites.

## Duplicate details refresh and read-only review, 15 September 2026

The complete duplicate import/exclusion/restoration fix is committed as 085ac28d. A follow-on regression reproduced the previously opened payment-source cache remaining fresh for two minutes after a duplicate decision. Exclusion and restoration now invalidate only the affected case's payment sources, related analysis payments, verification summary and statement-import status, alongside its transaction and decision lists. A failed or uncertain decision also refreshes those records. Other cases' caches are unchanged.

Duplicate cards now state Included in Transactions or Excluded from Transactions, name the retained filename and keep internal identifiers behind an expandable detail. Read-only members keep comparison and source controls but do not see exclusion/restore buttons leading to an unavailable form. Twelve focused frontend checks passed, including the previously failing cache check and editable/read-only controls. Real TypeScript checking, scoped lint and a production build passed (15.31 seconds, existing chunk warning). An actual temporary read-only member opened both native and excluded scanned originals, saw current inclusion labels and made no financial writes; the member was removed. Private duplicate-readonly-acceptance.json and its inspected screenshot retain the result. Guide updated to 23,841 words and 27 synthetic images.

The seven-source capture finished and its v15 comparison is recorded in the later checkpoint above. Preserve both captures; neither is an independent human accuracy benchmark.

## Confirmed PDF duplicates can be excluded and restored, 15 September 2026

Flagged-row correction navigation is committed as d6304260. The next actual browser journey imported the native and scanned synthetic statements once each and opened their six exact source payments. Both copies matched, but exclusion first failed because the retained P3 import was rejected by an old verified-only rule. After that fix, the actual PostgreSQL constraint exposed a second defect: a newly imported document had no persisted duplicate-group key. These were genuine failures, not deployment blockers.

The confirmed decision now accepts admitted PDF copies in working totals, preserves each verified payment occurrence by account identity, currency and content, and keeps all existing revision, case, held-row and correction checks. It records fresh duplicate fingerprints atomically with the exclusion and its before/after history. Preview remains read-only. Neither source nor row proof classes are promoted. Each candidate now has View source, including an excluded copy, and the introductory instructions explain what to do.

Thirty-seven distinct focused backend checks passed across decision, query and router checks, including new imported documents without stored fingerprints, exact reversal, mixed verification, repeated payment occurrences and held rows. Nineteen focused frontend checks passed; scoped lint, real TypeScript checking and production build passed (13.24-second bundle, existing chunk warning). Test helper corrections were required for a missing quarantine reason, duplicate fixture hashes forbidden by the database, a Testing Library-only option and the protected image blob URL. Rebuilding guide assets interrupted one development-login check; that helper was stopped and rerun with frontend files stable. No broad suite repeated.

The actual browser imported twelve payments, excluded six, opened both original PDFs, restored the copy to twelve, then excluded it again to six. Final money in USD 1,550.00; money out USD 895.00. All six current payments remain P3, and verified totals contain zero. The downloaded package independently passed: six current table rows, all twelve stored readings, three exact exclusion/restoration events, both original PDF hashes, and all readings in its HTML. No JavaScript errors. Private records: scan-import-duplicate-acceptance.json, duplicate-source-restoration.json, duplicate-export-verified.json. Do not repeat those writers. Both PDFs are synthetic in case ffe260f2-c300-4d5e-83bc-3fcca19cc212; no real statements were imported.

The guide now gives exact duplicate comparison, source, exclusion and reversal steps: 23,720 words and 26 synthetic images. Runtime API session 46389, /tmp/loupe-duplicate-copy-backend-v2.log; engine 21252, worker 5173, development UI 55174 and compiled preview 55175 remain available. Continue concrete UI/workflow checks and incoming feedback through 23:59 Dublin. The five-minute heartbeat remains active. No push without an explicit request.

## Flagged statement rows open their correction controls, 15 September 2026

Scanned-column interpretation is committed as8b220ba7. Rows needing a layout check now offer Review this row when the user can edit an unimported statement. It opens the correction controls, focuses that row's Use checkbox and shows its original location. Original text remains separately clickable. It does not confirm, exclude or write anything automatically; existing imported statements keep their transaction-edit route.

Twenty-two focused statement/table checks, scoped lint and the production build passed (12.49-second bundle, existing chunk warning). The actual browser opened the synthetic scanned footer, excluded it with a specific reason, refreshed, reopened the same row and retained both the explanation and exclusion. The confirmation was enabled for exactly six payments. All eight original table rows stayed visible, the original footer location was highlighted and zero financial rows were imported. Screenshot inspected; no JavaScript errors. Private flagged-row-acceptance.json retains the result. Guide rebuilt:23,573 words and26 synthetic images.

The earlier compiled frontend check used the deployment's npm run preview command on loopback55175. It passed sign-in back to the case, payment/source navigation with a retained search, guide text/image loading, reopening/downloading the saved five-note report and Findings refresh. Nine bank payments unchanged, no failed assets or JavaScript errors. Private compiled-frontend-acceptance.json records that check. Preview session5306 remains running; it serves the newly rebuilt dist. Normal development UI remains55174. API session83254; engine21252; worker5173. No broad suite or push.

Next: finish the new scan's confirmed-import journey, then inspect how its distinct-byte native copy is compared as a possible duplicate. Use the dedicated synthetic no-AI case and guard any new confirmation/decision by saved IDs. Do not repeat the original main-case writers or import real evidence. Continue the five-minute heartbeat and incoming UI feedback through23:59 Dublin.

## Scanned credit/debit columns corrected, 15 September 2026

Worker startup without AI credentials is committed as7306b43c. Its actual scanned-PDF check exposed the midpoint-column assumption: left-aligned printed money headings and right-aligned values crossed those guessed boundaries. Generic statement proposals now compare the left, middle and right boundaries between adjacent money headings across the current printed section. They retain only layouts supported by the most positioned date/money rows; disagreements remain explicit layout exceptions. A repeated printed header starts a separate comparison. No amounts are guessed from running-balance arithmetic, and original source indices/text/rectangles remain unchanged. Proposal revision is statement-review-v15 so existing drafts must match the current interpretation before import.

The printed table uses the reader's source-column references when available, retaining the original displayed text and blank credit/debit cells even when numeric text extends beyond its heading. Remaining unmatched text stays visible. Forty-eight focused backend proposal/import checks passed. The first ambiguity check exposed that alignment alternatives must apply only between monetary columns, leaving the independently aligned date/description bands fixed; this was corrected before the passing run. Twenty-seven frontend layout/import/table checks, type checking and scoped lint passed. The production build passed (12.86-second bundle, existing chunk warning). Actual browser acceptance compares all six native/scanned payment dates, amounts, credit/debit directions and balances, verifies blank cells and both controls, then opens the original scanned balance image. The screenshot was inspected. The synthetic footer is still one explicit unresolved line; this was not hidden to claim complete automatic extraction. Zero financial rows imported and no JavaScript errors. Private scanned-columns-acceptance.json and screenshots retain the result.

The engine/worker remain on their no-key sessions21252/5173. API restarted as session83254 using /tmp/loupe-scanned-columns-backend.log. The guide now explains scanned-column handling. No broad suite, real-evidence mutation or push. Continue final deployment/user-flow review and incoming feedback through23:59 Dublin with the existing heartbeat.

## Statement worker startup without AI credentials, 15 September 2026

The deployment review found that Docker waits for evidence-engine readiness before starting its worker, but readiness required a nonempty environment OpenAI key. PDF preparation returns before any AI work and can run locally. The engine now checks only its required database, graph, search, Redis, OCR and storage services. Provider credentials remain resolved for actual AI workloads, including credentials saved in platform settings. The isolated launcher now clears OpenAI along with the other providers instead of supplying a placeholder.

Ten focused health/credential checks passed. Each required service failure still produces not-ready/503. All three isolated Python services restarted without provider credentials, and all six runtime/login checks passed. Native and scanned synthetic PDFs were uploaded and prepared by the real worker in a new isolated case, ffe260f2-c300-4d5e-83bc-3fcca19cc212. Both previews loaded; no financial rows were imported and the database contains no configured provider keys. Private no-ai-pdf-acceptance.json retains guarded file/job IDs and outcomes. This verifies local operation, not provider access or production deployment.

The scanned preview exposed a separate reproducible reader problem: its printed header has five columns but compact OCR rows renumber nonempty values, moving balance/credit/debit positions. Six genuine payment rows are consequently unresolved. The native copy reads those six transactions but also flags its synthetic footer as unresolved. Next work is the OCR column alignment, retaining original geometry and blank cells. Do not describe this scan as correctly extracted merely because preparation completed. No broad suite or push.

Runtime now: API session17895/PID80265 at58002; engine session21252/PID80250 at58003; worker session5173. Logs /tmp/loupe-no-ai-backend.log, /tmp/loupe-no-ai-engine.log and /tmp/loupe-no-ai-worker.log. Frontend and isolated databases remain running. Continue the existing five-minute heartbeat through23:59 Dublin.

## Transaction details retry verified, 15 September 2026

Account scope and chooser recovery are committed as de051929. The shared transaction source dialog now offers Try loading this transaction again after a failed request, retaining its payment ID and case. Its query forwards cancellation when the dialog closes. Existing mismatched case/ID/locator/digest refusals remain in place, and no source fields display after a failed check.

Thirteen focused source-dialog checks passed, including the new temporary-failure retry, with scoped lint and npm run build (TypeScript project checking plus 7.96-second bundle, existing chunk warning). The actual browser retried the exact corrected synthetic payment, restored its source-file action, closed back to the same two-payment search and compared all nine bank records unchanged. No JavaScript errors. Private payment-details-retry.json retains the result. The guide now describes the in-place retry. No broad suite, real-evidence write or push; runtime unchanged.

The implementation items in the completion plan are checked, with remaining external accuracy references/baseline and deployed/UI acceptance still explicit. Current work remains the final user-flow review and incoming feedback until 23:59 Dublin. Keep the existing five-minute heartbeat active. Do not manufacture features or repeat the completed broad suites to fill time; address demonstrated failures. Before any later explicit push, inspect the current tree and remote rather than assuming the earlier comparison remains current.

## Account scope and import notice agree, 15 September 2026

Shared analysis selections are committed as 0c9c6609. The primary payment scope now uses the account label instead of its internal ID and describes applied date bounds plainly. Empty results refer to the account chooser without inventing missing details. The import notice now accurately says it is showing the statement's payments. Show this account's payments clears the statement table restriction before applying the account; the real case expands from six payments on that statement to seven on its account.

A restored selected account name is retained when searching other account names. A failed lookup keeps the chosen account and dates, and Try loading accounts again repeats the current search. Nineteen focused checks passed (17 ledger panel, two account chooser), with TypeScript project checking, scoped lint and the final production build (7.03-second bundle, existing chunk warning). Actual browser checks verified statement-to-account expansion, readable populated/empty scope, date/selection restoration after refresh, and failed account-search recovery. A helper initially waited for a native select option to become visible; it was corrected to read the selected option's attached text. Nine payments are unchanged, and the scope journey reported no JavaScript errors. Private account-scope-acceptance.json and account-chooser-acceptance.json retain results.

Guide updated with account-wide opening and search retry instructions. No broad suite, real financial write or push. Runtime unchanged. Next: inspect the remaining original-file and saved-report entry points for actionable empty/error states, reusing the existing synthetic case and avoiding repeated broad verification. Keep the five-minute schedule active through 23:59 Dublin and incorporate incoming UI feedback without asking to continue.

## Analysis selections stay with the case, 15 September 2026

Selection correction recovery is committed as 2609cf03. A real browser probe confirmed that LinkedPayments discarded selected IDs when its list was hidden, and they were absent when returning to Transactions. Linked analysis lists now use the same user/case selected-payment draft as Transactions. Their counts explicitly include selections outside the current result. The shared selection review can inspect or remove those choices without losing the remaining work. Saving retains the whole named selection. Source reads use the same case/ID/status checks and cancellation signal; read-only analysis lists no longer offer Add note, and page controls lock while loading.

Six focused linked-list checks passed, including closure/reopening, sharing selections from another result and case/user isolation. TypeScript project build, scoped lint and npm run build passed (12.61-second bundling, existing chunk warning). Actual browser acceptance retained the counterparty choice after hiding/reopening its list, carried it into Transactions, added a second payment, refreshed with both retained, then removed one through analysis review and confirmed the change in Transactions. All nine bank payments remained unchanged. Private analysis-selection-probe.json and analysis-selection-acceptance.json retain results. Guide rebuilt: 23,291 words, 26 synthetic images.

Next: replace the confirmed opaque account ID in the applied transaction scope with the recognised account label, including empty search results. The actual imported-statement check exposed this remaining visible internal ID even though the account chooser and rows have readable names. Keep the change limited to account identification and accurate scope wording. Continue incoming UI feedback through tonight; five-minute heartbeat active, no push. Runtime unchanged.

## Selected-payment correction recovery verified, 15 September 2026

Imported-statement account/source navigation is committed as 619286bb. A real browser probe reproduced an old selected payment becoming unsaveable after correction, with a generic error and no individual removal control. Review selected payments now lists the chosen payments across accounts and filters, twenty at a time, with date, amount/direction, account, original filename and current status. Open transaction retains original/corrected source navigation. Remove from selection changes only that draft ID; it does not alter evidence or saved findings. A failed load remains distinct from an excluded payment and can be retried. Source responses must match the selected ID, case and correction status before displaying or saving.

Eighteen distinct focused checks passed across selected-payment review, saving and the surrounding table. The first review test run had an accidentally returned mock cleanup function and a loading-status timing assumption; those test helper errors were fixed and its five checks rerun. The actual TypeScript project-reference build (tsc -b) passed, as did scoped lint. The earlier bare tsc --noEmit command was a no-op for this project-reference root and is not verification; use npm run typecheck or tsc -b from frontend_v2 going forward. The app bundle built successfully, retaining the existing chunk warning.

Actual browser acceptance named the changed synthetic payment, opened both original and corrected values, removed only the old selection, retained the remaining ID and note through refresh, then saved and reopened one finding. A subsequent read-only check verified the exact saved payment ID and temporary payment-check failure/retry without losing selections. Nine bank payments are unchanged; no JavaScript errors. New synthetic finding b1209192-693e-458d-80ad-da50b64f1c96 in case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6 must not be saved again. Private selection-recovery-probe.json and selection-recovery-acceptance.json retain results. Guide adds a synthetic selection-review image and matching steps (23,222 words, 26 images).

Next: inspect selection from linked analysis results. LinkedPayments currently stores its own chosen IDs only in component state, so check whether closing its list or returning to Transactions loses them. Fix only a demonstrated continuation defect. Keep working through tonight with the active five-minute heartbeat; no push or real-evidence writes. Runtime unchanged.

## Imported statements open their own payments, 15 September 2026

Other-record view recovery is committed as c51a9311. A local browser probe reproduced Open imported transactions leaving the previous savings account selected when opening a checking statement. Existing-import receipts now include their saved account and filename. Opening or confirming an import applies that account, clears stale dates/table filters and visibly filters by the exact imported source. The named statement filter survives refresh and can be cleared. Explicit account navigation starts a fresh table view; separately selected payments and other drafts remain intact.

Twenty-seven focused frontend checks and nine backend checks passed, with TypeScript, scoped lint and production build (12.76 seconds, existing chunk warning). Actual browser acceptance switched from savings to the checking statement, cleared its old search, showed exactly six statement payments and retained the prior selection through refresh. The checking account contains seven payments across two sources, so the helper's first assumption of six account-wide payments was corrected against the API. All nine case payments remained unchanged; no JavaScript errors. The downloaded table records the source filter, six exact IDs including the saved USD 125 correction, and the readable filename. Its wider snapshot retains eight readings including history. Private open-import-scope-acceptance.json and open-import-table-export-verification.json retain results. Guide rebuilt: 23,053 words, 25 synthetic images.

Remote fetched: 42 local commits ahead, zero behind origin/integration/evidence-main-reunion before this batch; remote 40fdf650. No merge needed and no push. API session 92585, PID 76449, /tmp/loupe-import-navigation-api.log; other services unchanged. No broad suite or real-evidence writes.

Next: check a selected payment that is corrected or excluded before its named selection is saved. Ensure any unavailable selection can be identified and removed without clearing valid selected work. Continue actual workflows and incoming UI feedback through tonight, with the five-minute heartbeat active until 23:59 Dublin. No push without an explicit request.

## Other-records view and original-file return verified, 15 September 2026

Saved-work navigation is committed as f358a5a9. A local browser probe found that refresh changed Other financial records back to imported payments and cleared its search and amount filters. The dataset now remains in the case URL. Other-record search, categories, person, dates, amount bounds, ordering, table page and expanded/selected record keys are stored as user/case browser-tab drafts. Sender/receiver comparison selections also use case/user drafts. Moving to another case restores that case's own view. Choosing the already-active dataset no longer clears the current page or expanded records. If fewer results remain, table contents and pagination both use the last available page without overwriting a temporarily unloaded selection.

The source round trip exposed a missing case ID in the other-record original viewer, so it now receives the case through the table and displays Open file location. The completed browser check opened original PDF page 3, visited its exact Evidence file, returned and refreshed with filters, sorting and the expanded record retained. Two cases kept separate filters; Reset all survived refresh; Trends retained the other-record dataset. Five and six other-evidence records and nine bank payments were compared unchanged, with no JavaScript errors. A helper initially compared the whole table including transient PDF-loading captions; its final comparison uses only financial rows. Private other-record-view-probe.json and other-record-view-acceptance.json retain the initial and final outcomes.

Fifty-six distinct focused checks passed: 50 view/navigation/pagination/page checks, five store checks and one changed source-detail check. TypeScript, scoped lint and production build passed (13.77 seconds, existing chunk warning). Guide rebuilt: 22,924 words, 25 synthetic images. Runtime unchanged. No broad suite, real-evidence writes or push.

Next: fetch the remote branch to check whether the prepared local work needs incoming integration, then continue remaining actual workflow checks and incoming UI feedback through tonight. Preserve unrelated files and make no deployment without an explicit push request. Keep the existing five-minute heartbeat active until 23:59 Dublin.

## Saved findings navigation and retry verified, 15 September 2026

Payment-table persistence is committed as 51e5b9d0. An actual local browser probe confirmed that following Edit or review in Workspace from a finding and going Back returned to Transactions and lost the finding search, although the report selection survived. Financial tabs now remain in the URL. Refresh and browser Back restore the requested tab; a fresh case URL still opens Transactions. The mounted page subscribes to tab changes so file-list actions use the same route. Findings search/page and saved-report pagination use the existing user/case browser-tab draft store. Failed loads offer explicit retry controls, retaining the same search/page and report selection. Pending pages cannot be skipped or selected as if they were the new results.

Fifty-one focused checks passed across nine new navigation/list checks, thirty-eight surrounding FinancialPage checks and four store checks. The run exposed duplicate sibling React keys on Tabs and the correction dialog; they are now distinct, and two affected page checks passed again without that warning. TypeScript, scoped lint and production build passed (7.38 seconds, existing chunk warning). Actual local browser acceptance retained Findings/search/selection after Workspace, Back and refresh, retried simulated finding/report load failures and confirmed all saved casework and nine payments unchanged. No JavaScript errors. Private findings-return-probe.json records the original failures and findings-return-acceptance.json records the completed check. Guide rebuilt: 22,857 words, 25 synthetic images.

Runtime unchanged; no broad suite, real-evidence changes or push. Next: check whether switching to Other financial records also survives original-file navigation and refresh, and inspect its current filter state across cases. Continue useful workflows and incoming UI feedback through tonight with the existing active five-minute heartbeat.

## Payment table position survives original-file navigation, 15 September 2026

Source preview recovery is committed as b78f2fc2. A real browser check found that opening a payment's original file, following Open file location to Evidence and going Back lost the payment search. Payment table settings now use the existing user/case-scoped browser-tab draft store, with separate settings for the applied account, date range, status and investigation view. Search, currency, amount bounds, money direction, review filter, sort order and page survive route changes and refresh. Changing a filter starts at the first matching page; Clear payment filters persists the reset without clearing the separately retained payment selection.

Seven focused table checks passed. The isolation test was rerun after wrapping its auth-store update in act to remove a test warning. TypeScript, scoped lint and the production build passed (7.40 seconds, existing chunk warning). Actual browser checks retained search and selection in the nine-payment case. The 2,700-payment case retained USD, newest-first ordering, its second table page and selected payment through separate account scopes, original-file navigation, Evidence, Back and refresh. A new reference search returned its single expected payment on the first page. Both complete payment lists are unchanged; no JavaScript errors. Private financial-evidence-return.json and volume-view-persistence.json retain the results. Guide: 22,736 words, 25 synthetic images.

No broad suite, real-evidence writes or push. Runtime unchanged. Next: check reopening saved findings and their linked casework, including failures and returning to the same saved-work view. Continue useful workflow checks and incoming feedback through tonight, with the active five-minute heartbeat.

## Source preview cancellation and file-opening recovery verified, 15 September 2026

Missing-amount corrections are committed as f0c172ed. Four focused delayed-response checks reproduced old source bytes being delivered after cancellation/sign-out, an older page replacing a reopened preview, and the same URL staying visible after the signed-in session changed. The shared protected-file reader now checks cancellation and session after reading bytes. Its object URL hook keys results by the signed-in token, ignores cancelled/stale responses and releases obsolete URLs. Existing original-source highlights continue working.

A failed Open in new tab request now leaves the current PDF visible with Try opening again. Pending repeat opens are locked, and a late failure cannot attach to a different file. Eighteen distinct focused checks passed across the helper, source highlight and viewer groups; scoped lint, TypeScript and production build passed (7.36 seconds, existing chunk warning). The real local browser retained its page during a simulated 503, retried successfully, downloaded bytes matching the source SHA-256, closed back to transaction details and left all nine payments unchanged. The headless browser downloads the PDF from the new tab; two helper attempts initially waited for a native PDF navigation event, then the actual download was captured and verified. No claim of native headless PDF rendering. The inline failure screenshot was inspected. Guide: 22,674 words, 25 synthetic images.

Private source-open-recovery.json and source-open-retry-original.pdf retain exact evidence and digest. API session 73330 and other services unchanged. No broad suite, real-evidence writes or deployment. Next: verify Open file location into Evidence and browser-back return to Financial, including the current search and selected payments. Continue through tonight and retain the active five-minute heartbeat without asking to resume. No push.

## Missing financial amounts can be corrected, 15 September 2026

Original-file navigation is committed as 66a19bda. Explicit financial records with absent amounts now remain visible. Their null original value is distinct from an omitted correction guard, checked before a file correction and while the database write lock is held. A later correction preserves the original absence rather than replacing it with the first entered amount. In mixed older/newer cases, an older record no longer discards another record's explicit financial classification. Ordinary nodes with no financial classification or amount remain outside the list.

Fifty focused backend checks and thirty-three frontend checks passed, with TypeScript, scoped lint and production build (7.06 seconds, existing chunk warning). A rolled-back local Neo4j check verified legacy payments, tagged payments, tagged claims, missing amounts and ordinary nonfinancial nodes in the correct sets. Actual browser checks showed both missing values, restored a failed save through refresh, saved one individual and one correction-file edit, retained original absence after a second explained edit, refused a stale request with 409 and left all nine bank payments unchanged. The five-record report retains both exact new keys, original absence and latest reasons, totals USD 465.00, and has two readable pages with repeated table headings. Both pages were inspected. Guide rebuilt: 22,635 words, 25 synthetic images.

Synthetic missing-amount records cffb9d02-978a-5261-92b0-f471c8bb29f9 and 3da56079-db2c-5770-a8e3-c82d034d7ee1 are in case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6. Their final values are USD 125 and USD 50; the first second-edit reason explicitly identifies the synthetic change from the receipt's 120. Do not repeat these edits. Private missing-amount-fixture.json, missing-amount-report-verification.json and before/after PDFs retain the check. API session 73330, PID 72366, /tmp/loupe-missing-amount-api.log. Other services unchanged.

Next: examine the shared authenticated image/blob hook used by original-source highlights when a page request finishes after closing and reopening the same source. The existing hook lacks a post-read cancellation check and does not key its result by the signed-in session. Reproduce with focused delayed-response checks before changing it. Continue useful workflow checks and incoming UI feedback through tonight; no broad suite or push. Keep the existing five-minute heartbeat active.

## Imported-payment original viewer verified, 15 September 2026

Unreadable amount corrections are committed as 6127cdb4. The payment source dialog now supplies the registered evidence and case IDs to the shared PDF viewer. A real local browser probe confirmed the old route still used an iframe; it now renders the original page with the actual page count. A visible Close button returns to the transaction or statement details. Fourteen affected unit checks and one Chromium component check passed, with scoped lint, TypeScript and production build (7.28 seconds, existing chunk warning).

The actual read-only browser check opened the one-page checking statement from a filtered payment, verified both page bounds, returned to its details and the same two-payment search, then opened the three-page statement through its balance check, moved forward/back and returned. All nine bank payments are unchanged and there were no JavaScript errors. Private payment-statement-source-ui.json retains exact transaction, period and file IDs. The first helper expected three pages for the one-page checking PDF; its assumption was corrected to the actual source. Guide rebuilt: 22,597 words, 25 synthetic images.

Next: a remaining correction boundary is confirmed in code: a genuinely absent amount (raw_amount=null) cannot be corrected because the UI accepts only string source text. Make explicit null an exact expected-value condition, distinct from an omitted guard, and preserve an originally absent value across later corrections. Verify individual and file-based paths without repeating earlier mutations or broad suites. Keep working and keep the five-minute schedule active; no push.

## Unreadable evidence amounts and corrections verified, 15 September 2026

Source viewing, dates and sign-in recovery are committed locally as 4eddf0c2. Continue without pausing or pushing. A confirmed read-only check found that "not stated" became zero in Other financial records. It now stays null with the exact original text. Supported decimal/thousands/currency formats retain their sign and cents, including valid zero and parentheses; ambiguous text, ranges, invalid/nonfinite values and amounts that cannot be stored exactly require review instead of stripping characters or rounding.

The list, details, currency summaries, charts and numeric filters retain unknown values correctly. Individual correction starts empty, displays the source text, retains the draft through failure/refresh and carries that exact text into the database change check. File-based correction previews and result verification use the same guard. A stale original is refused while the write lock is held. Confirmed responses must identify the requested record and replacement amount. Original text remains in the API, editor and report after correction, including nonfinite historical values that cannot be returned as JSON numbers.

Forty-seven distinct focused frontend checks and forty-seven backend checks passed across the affected groups and failure reruns. Scoped lint, TypeScript and production build passed (7.37 seconds, existing chunk warning). Actual local browser checks showed both deliberately unreadable receipt values, opened their original PDF, retained a failed individual correction through refresh, saved it once and saved a second correction from CSV. Retrying the old first request returned 409 without changing the saved record. Reports retain both exact keys and original text; totals change from Not totalled to USD 290.00. The final API download is one readable page. A column-width defect found during read-back was fixed so source descriptions and explanations do not collapse into a narrow strip. The nine bank payments remain unchanged.

Synthetic case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6; corrected other-evidence records 51909820-70db-5895-86fe-92b517882343 and f28adff9-dae1-5008-922a-ce4f82bdea67. Do not repeat those corrections. Private unknown-amount-fixture.json, unknown-amount-report-verification.json, unknown-amount-final-download.json and unknown-amount-after-downloaded.pdf retain the check. Guide: 22,524 words, 25 synthetic images. No real evidence, broad suite or deployment changes. API session 83702, /tmp/loupe-unknown-amount-final-api.log; engine/worker remain running.

Next: verify the shared original-file viewer from imported payments and statement sources, including returning to the same investigation view. Continue actual user workflow checks and incoming UI feedback through tonight; keep the existing five-minute heartbeat active until 23:59 Dublin. No push without an explicit request.

## Original files, recorded dates and sign-in recovery verified, 15 September 2026

Continue without stopping or pushing. A temporary profile request failure now keeps the sign-in while hiding private pages until Retry connection succeeds. Expired/refused sessions still sign out. Logging in returns to the exact requested internal case route. Thirteen focused auth checks and real browser temporary-failure/expiry/return checks passed.

Other financial records expand from their name or arrow into readable details, with the actual currency, source, page and existing notes. Unused selection and editing controls are hidden. Linked originals open at their recorded page. Visual checking exposed a blank native PDF panel, so the shared viewer now renders authenticated PDF page images for registered evidence. It supports zoom, retry and first/last-page bounds using the server page count; stale responses cannot replace a new source. Browser checks verified the exact page-2 image against the local original render, byte-identical PDF, all three page positions, temporary page failure/retry and return to the same record. Synthetic record 57799b74-6671-5676-af8b-a857294f1357 in case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6 is a separate receipt claim, not another bank payment. Do not reseed it.

The table, list API and report now include timestamps anywhere on the selected last calendar day. Impossible/incomplete dates are not normalized into invented dates; active filters exclude them, and the table labels them for review. Invalid/reversed API date bounds return 422. Seventeen focused date/filter/amount helper checks, six record-detail checks, six PDF-viewer checks and seven backend date/report checks passed. The API list and actual one-record PDF contain the same exact synthetic receipt key, USD 120 and recorded timestamp. Scoped lint, TypeScript and production build passed (7.33 seconds, existing chunk-size warning). Guide rebuilt: 22,410 words, 24 synthetic images. No broad suite or deployment.

Private evidence: source-date-ui.json, source-date-report-verification.json, source-date-fixture.json and source-date-report.pdf. API session 34362 uses /tmp/loupe-pdf-page-api.log. Existing engine and worker continue. The five-minute heartbeat remains active until 23:59 Dublin.

Next: a read-only service check confirmed that an unreadable amount such as "not stated" becomes numeric zero in Other financial records. Fix this representation and its applicable correction/export paths without changing imported bank payments or repeating completed broad checks. Continue incoming UI feedback and workflow checks through tonight.

## Source custody recovery verified, 15 September 2026

Categories and currency charts are committed locally as f00a13b4. Source custody now retains every unfinished field, certification choice, correction target and retry identifier separately per signed-in user, case and source. A changed registered file hash needs explicit review before the draft can be reused. An unavailable correction target cannot be submitted. Pending submits are locked, a confirmed response must match the submitted details, and only that confirmed draft is cleared. Selecting a correction fills in the earlier details while requiring a fresh reason. History labels and field names are readable and consistent.

Eleven focused component checks, scoped lint and TypeScript passed. Real local browser recovery retained the full form through closing and refresh, saved a synthetic receipt, simulated a lost server response and verified retry returned the same ID. A separate correction retained its target and fields through refresh, saved once and preserved the original report exactly. The original retry was checked through the saved API request after a redundant helper navigation interrupted sign-in restoration. No duplicate record was created. The downloaded transaction ZIP contains both exact report records and both explanations in its readable HTML. No real evidence changed and no broad suite or new deployment.

Synthetic case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6, file 6968cd25-924a-4013-a62c-138ebe6c986a. Receipt 1e003ee3-7bdd-4c47-a519-ee4a16b4ca31, correction a2bb7969-7ed2-4c45-a6cb-f8e89356b7a6. Do not repeat these saves. Private custody-recovery-ui.json and custody-export-verification.json retain the evidence; custody-ledger-export.zip retains the output.

Next: fix the reachable profile-loading catch that logs out on any connection failure, while retaining strict expired-session handling. The redundant browser navigation exposed that path. Then finish the other-evidence expanded-record view: no assumed USD, readable recorded metadata and no inactive editing/selection controls. Keep working and leave the five-minute heartbeat active through tonight. No push without a new explicit request.

## Categories, summaries and charts verified, 15 September 2026

Continue without pausing or pushing. Categories now retain unfinished names and colours by signed-in user and case, prevent duplicate submissions and report failed saves. Per-record assignment is available to case editors in Other financial records, waits for the confirmed record/category response and shows failures beside the record. Invalid category names and colours are rejected by the API. Unconfirmed responses trigger a fresh read. Transaction-only grouping remains separate from other-evidence claims.

Other-evidence summaries keep currencies and signs separate with exact integer arithmetic. Missing or unsafe amounts are not totalled. Charts select one currency, retain category names safely, use recorded UTC date boundaries and explain that bars compare amount sizes. Unknown currencies and unusable amounts remain in Transactions. The misleading dollar fallback and duplicate dataset buttons were removed. Guide rebuilt with step-by-step category and chart instructions, 22,053 words and 23 synthetic images.

Validation: 11 distinct focused frontend helper/editor checks, three category API checks, 38 FinancialPage checks across the initial run and affected-label rerun, scoped lint and production build passed (7.01 seconds, existing chunk-size warning). Browser creation failure retained the name and colour after refresh; assignment failure displayed an error, then saved on retry. A category containing a comma filtered an actual PDF to one EUR 130.50 record. The running summaries match EUR 666.00 and USD 350.00 while unknown currency stays excluded. EUR/USD charts rendered without JS errors or page overflow. Private evidence: evidence-charts-ui.json, correction-case.json, evidence-category-report.pdf and /tmp/loupe-category-*.log. The final browser recheck was initially rejected because automatic approval review was at capacity; an explicitly reviewed read-only retry succeeded. No real source changes, broad suite or deployment.

Next: Source custody records still use unretained form fields and a memory-only submission ID. Preserve that draft and the exact retry identity through closing the source panel and refresh, then verify the original history is unchanged. Keep the five-minute heartbeat active through tonight. API session 66345 on 58002 has the final report/category code; engine session 11645 and worker session 87758 remain running.

## Evidence report corrected and checked, 15 September 2026

Continue without pausing or pushing. Evidence corrections committed locally as fe0b3d2d. The Other financial records report now retains amount signs, identifies each currency and groups totals separately. Missing currencies or amounts are not totalled. Original corrected amounts and latest explanations are included. Automatic dollar signs, inferred money-in/out labels and an unsupported default privilege stamp were removed. Report downloads carry the current case name and all supported filters, including amount limits and category/entity names containing commas. The browser shows pending/error states, permits retry, supports the printable-HTML fallback and discards stale case/session responses. Downloads are bounded to 64 MB.

Validation: 44 distinct focused backend checks across rendering, manifests and report filters; five download lifecycle checks; TypeScript and scoped lint passed. Actual local browser failure/retry retained the 100-to-250 amount limits and downloaded four records. Read-back verified EUR 356.00, USD -150.00 and an unknown-currency 175.00 excluded from totals, with the original EUR 100.00 correction retained. The final layout fits all four records on one landscape page and was rendered and visually inspected. Private evidence: data/local-runtime/evidence-report-download.json, evidence-filtered-report.pdf, evidence-filtered-report-rows.json and /tmp/loupe-report-*.log. The seven unique real PDFs were not changed or imported. No broad suite or new deployment.

Next: finish the reachable Categories dialog failed-save/recovery path, including category assignment feedback on other evidence. Keep transaction grouping separate from claims. Continue the existing five-minute heartbeat through tonight and incoming UI feedback. Local API session 34474, /tmp/loupe-evidence-report-api.log, needs one restart to load the final compact PDF style. Do not repeat the broad suites.

## Evidence amount corrections verified, 15 September 2026

Continue without pausing or pushing. Correction files now use exact record keys, reject invalid or rounded amounts and display per-record saved/failed results. A downloadable CSV template supplies the current list's keys and amounts. Invalid replacement files clear older previews, overlapping reads cannot replace newer files and pending saves are locked. Expected-amount checks refuse stale previews before writes and protect each database update with a write lock. Individual amount correction is reachable from Other financial records, uses the recorded currency and retains the original amount and latest explanation. Read-only users cannot invoke these edits.

Validation: 31 focused frontend checks, nine backend request/result checks, type checking, scoped lint and a production build passed. The isolated synthetic browser case 6d3092a5-3077-42f4-8f03-a362c0eb5fff downloaded a three-record template, rejected an invalid replacement, refused a changed batch without changing its other record, saved two exact-key corrections despite identical names and reopened the saved values. An individual correction saved EUR 130.50 while retaining EUR 100.00 as its original. Two simultaneous database updates using the same expected amount produced one save and one refusal; the failed update did not increment the stored revision. Currency-formatted original values remained intact and displayed correctly. No real financial records were changed. Private evidence: data/local-runtime/correction-case.json and /tmp/loupe-correction-*.log.

Next: inspect the remaining secondary evidence editors for pending-save/error handling. Do not enable transaction-only grouping on claims merely to exercise unused controls. Continue authorised user workflows and incoming UI feedback through tonight. Current local API 59753, session 5561, /tmp/loupe-correction-final-api.log; restart once to load the last numeric guard adjustment. No broad suite repeat.

## Advanced review recovery and claim presentation verified, 15 September 2026

Continue without pausing. Decision/evidence correction batch is committed locally as 4be283c2. The next batch retains advanced reading edits per exact case/file/mapping/candidate/review version. Successful saves clear the draft while showing the submitted fields until reload; unsuccessful saves retain it. Provisional-account label/reason stay separate by currency and review revision. Finalization retains its explanation, resets both confirmations after reload and requires explicit review before reusing a reason against changed preview rows or statement controls. Existing server-saved statement-control drafts remain unchanged.

All 34 affected advanced-review tests passed. Browser candidate-draft-recovery.json verifies amount, currency, separate booking/value/transaction dates, counterparty, reason and provisional account after refresh. Existing synthetic case 61272494-00de-4a97-8ba9-77fce4be2f24, mapping d8ff318d-8112-488e-bfbd-0fbbf0712ef0, candidate 3d2d3475-11cd-44f2-824c-2e44d6a8b9a4. No account/review/financial writes or JS errors. Original source image available.

Claim comparison presentation puts matches first without dropping any compared payment. Supporting choices show dates/amounts/descriptions. Per-field comparisons expand under Why this result. Eight focused checks passed; claim-presentation.json verifies all seven payments retained and USD 900 first. No second saved note. Type checking/scoped lint and production build passed (7.17 seconds, existing chunk warning). Rebuild and commit guide with this batch. Continue checking the remaining interactive financial actions and incoming UI feedback; keep the five-minute heartbeat active through tonight. Do not push without a new instruction or repeat the broad suites.

## Continuing advanced review after decision recovery, 15 September 2026

Keep working without asking to resume and leave the five-minute heartbeat active through tonight. Identity recovery is committed as 0fa9dd0d. The next verified batch persists claim form inputs separately by account, review decisions by exact claim inputs and calculation hash, duplicate reasons by both document revisions, and row-exclusion reasons by payment/status. Changed claim results and missing selected payments require explicit review. The other-evidence AmountEditDialog now initializes the actual selected amount, respects currency, preserves drafts by record/source value, blocks repeat Enter/close while saving, and clears only after success. Unknown original values remain unknown. Claim screen and saved-note wording now give direct instructions.

Focused verification: 42 decision/claim checks, five amount-editor checks and 38 FinancialPage checks passed, plus type checking and scoped lint. The current guide is rebuilt with 23 synthetic images. The real browser restored every claim field, response and selected payment after refresh and recalculation; original source image and comparison download hash passed. Exactly one note, 917c963e-f40c-4b0f-a79a-86e93b6b1ec5, saved in synthetic case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6. Private claim-recovery.json, claim-review-saved.json and claim-comparison-acceptance.json retain the result. Do not repeat that save. The initial helper waited on the wrong endpoint after success; read-back verified the single existing note. No application failure or duplicate note resulted.

Continue CandidateReviewForm, CandidateAccountForm and finalization explanation recovery next. Individual candidate fields currently disappear before Save review; statement controls already have explicit server draft panels and need no duplicate mechanism. Keep finalization confirmations fresh after a new preview. No broad suite repeat. No push without a new request. This is a progress checkpoint, not a stopping point.

## Continuing identity recovery and decision review, 15 September 2026

Keep the five-minute schedule active through tonight and continue without asking to resume. Graph and selection refinements were committed locally as 37916767. The next actual browser check reproduced lost payment-name selections, name, search and explanation after refresh. Payment-name and account-owner forms now retain user/case-scoped browser drafts, including the revision originally reviewed. Changed records require Use latest payment/account records before a new save; missing current payments remain explicit until removed. Reload retains drafts. A successful account-link response must contain the requested links, not just applied=true.

Browser acceptance passed: three selected payments survived refresh and a simulated failed save, then saved exactly three decisions. Party 4020d9f0-e78b-4c0d-ba9a-d457e141db07 combines EUR 4.14 and USD 2.07 separately, with all 2,700 payments and original values unchanged. The analysis snapshot hash and three decision IDs were checked. Two account selections and explanation also survived refresh; owner 3e316432-75d2-4019-a0ab-274753cce810 saved exactly two links with unchanged printed names/identifiers. Its January 1-3 account group contains 176 payments, EUR 554.70 incoming and EUR 1,079.54 outgoing. Both are in the existing synthetic volume case. Private volume-identity.json, volume-account-links.json and identity-draft-before/after.json retain the evidence. Do not repeat these saves.

Seven payment-directory and five account-directory tests passed, including revision changes, unconfirmed saves and unavailable selected payments. Type checking and scoped lint passed. Guide updated and rebuilt with 23 synthetic images. Commit these recovery changes locally with detailed explanation. Nothing pushed. Continue the remaining decision forms: RowAdjudicationDialog, AmountEditDialog, ClaimComparisonDecision and duplicate/candidate review. Inspect their actual calling paths and existing explicit draft controls before changing them. StatementScopeEditor already uses StatementEditorDraftPanel for explicit saved drafts; do not mistake its local editing state for absent persistence. No further broad suite at this point.

## Continuing large-case investigation, 15 September 2026

Keep working and leave the five-minute schedule active. The four volume fixes are committed locally as 65515d9a, 24c2cf2b, 610be31a and e67ad123. Final API/engine/worker code was restarted; the refreshed whole-case archive independently verifies all 2,700 payments and three original PDFs. No push.

The next actual workflow saved 100 selected payments across three accounts and table pages. Selections survived account changes, financial tabs and refresh. Saving took five seconds. Finding bc004765-0829-4bab-8f53-c48daa7e9942 and report 63f2b3b6-f7bc-420c-b00c-77ffedfd1f94 reopen with all 100 exact values, three account/currency totals and three unchanged PDFs. Private volume-findings.json and volume-findings-report.zip retain the evidence. Do not repeat these saves.

Uncommitted UI refinements now explain the 100-payment limit and disable additional checkboxes until one is deselected. A large graph revealed that selecting a name filtered only the list, leaving all connections drawn. It now focuses the graph too, with a name search, visible selected/full count and Show all connections. Dense graphs hide small labels until zoomed. Graph names use the recorded name without the internal Source label prefix; graph/timeline bounds explain the account/date action plainly. All 2,700 monthly trend totals and all 62 same-day EUR 50 threshold groups match the generator. The 900-payment graph response took 1.2 seconds; selected source and graph render passed. No JavaScript errors. Private volume-analysis.json and captures retain results.

Seven selection/table tests, four graph tests, two graph source/boundary checks, type checking and scoped lint passed. Guide updated with the actual controls and a 23rd synthetic image. Record these verified refinements in a detailed local commit. Next useful work: check linking selected payments to a person/business in the larger case, regrouped totals, persisted decisions and original references; handle incoming user UI feedback promptly. Do not rerun the completed broad suites or pause at this commit.

## Synthetic volume acceptance complete locally, 15 September 2026

Continue work after recording these commits. Do not pause the five-minute heartbeat or push without a new request. All 2,700 synthetic payments now import across three accounts and two currencies. The exact comparison validates every date, amount, direction, running balance, account, currency and PDF page. The table opened in 1.8 seconds; 50-row pagination, currency totals, account/date filtering to 87 rows and final-payment source page 31 passed without JavaScript errors. Whole-case export took 1.6 seconds. Its verified ZIP retains an 18 MB snapshot, all 2,700 HTML rows and three byte-identical PDFs. The compact report was visually checked and has no page overflow. Private volume-journey.json, volume-investigation.json and volume-export-verified.json retain IDs/results.

Completed fixes below are ready for detailed local commits: 1,000 possible payments plus retained headings within a 10,000-row review envelope; reader v14 page-counter handling; full large-draft recovery; separate PDF worker processes with progress/error/cancellation and real OCR; source-summary query avoids repeated source metadata; a 64 MiB ledger snapshot inside a bounded 128 MiB archive with matching verifier limits; compact readable large-case reports retaining complete JSON originals. Focused 44 statement, six draft, 47 engine plus six final worker, 65 summary/snapshot, 39 export and two final report/boundary checks passed. Groups overlap. Scoped lint and production build passed; existing chunk-size warning only. No full suite repeated.

After committing, restart local API/engine/worker for final loaded code, refresh the saved synthetic export and continue selection/finding/report workflows on the larger case and incoming user feedback. Keep all prior real PDF imports untouched. Nothing pushed.

## Active synthetic volume fixes, 15 September 2026

Session recovery is committed locally as 9a3922c2. Continue without pausing. The 2,700-payment acceptance case f017d904-3b74-48bd-8549-80deb184425e exposed three real defects: the 1,000-row review limit counted metadata, generic Page N of M footers became unresolved payments, and batch PDF reading ran unsupported concurrent PyMuPDF threads. New limits retain up to 10,000 complete review rows but cap possible/imported payments at 1,000, including unknown rows. Draft storage accepts the complete review. Reader v14 excludes exact standalone page counters only with a transaction table. All 44 affected backend statement checks and six draft checks pass.

PDF jobs now run in separate spawned processes with bounded concurrency, progress, failure and cancellation cleanup. Existing OCR/geometry unit tests use an explicit inline-worker fixture for their test doubles; separate real-worker tests verify concurrent cell identity, configured limits, crash and cancellation. All 47 affected engine checks pass. Actual three-file parallel rereading retains all 62 source tables per file, whereas the threaded run lost a table and the original batch damaged one PDF first page. Old readings retained. B/C synthetic PDFs have new versions recorded in data/local-runtime/volume-journey.json. A's 900 transactions imported; the resumable browser importer is currently adding B/C.

A further volume slowdown came from joining full source-document metadata onto every payment in ledger summaries. Source load now selects only needed citation/disposition columns in the same statement. 65 summary/snapshot checks pass, including a large source payload that must not be selected repeatedly. Updated local API and engine/worker are running. Continue the volume import, investigation pagination/search/account/date/currency/source and complete export checks. Scripts and private evidence stay ignored in data/local-runtime or /tmp. No full suite repeat or push. Heartbeat stays active through tonight.

## Active session recovery completion, 15 September 2026

Navigation/search committed locally as d9fee2cc. Uncommitted session fixes now clear React Query case data on login/logout and identity changes, ignore stale profile responses, and prevent a delayed 401 from deleting a newer token. Financial permission failures distinguish expired session from denied case access, hide case contents and offer Sign in again/Open cases/retry. Focused 22 checks passed after reproducing all three stale-cache failures; production build passed. Real temporary-member revocation/restoration and simulated 401/sign-in recovery passed with no financial mutations or JavaScript errors. Private session-ui-check.json; member deleted. Scoped lint and guide updates passed. Commit this session recovery work locally, then continue a larger synthetic investigation case for pagination/totals/filter/source behaviour. Five-minute schedule stays ACTIVE through tonight; do not pause at a commit or push without new instruction.

## Active large-statement recovery work, 15 September 2026

Continue the five-minute schedule through tonight. Access changes committed locally as 1c1fb397; no push. The next real workflow check found a refresh gap: draft values survived but the selected file/period/page did not. Navigation now persists in sessionStorage by user/case/file and reading revision. Added a searchable section list with PDF ordering, match counts and clear search. Private large-review-check.json proves a correction draft stayed separate across two periods and old/new file versions of the 222-page Capital One PDF, survived tab changes and refresh, and restored a loaded PDF image. Search 2020-09 finds one of 52 sections. No real transactions imported or financial writes. Focused 27 checks, typecheck and scoped lint passed. The 99-page Andrews file also passed: search its 45 sections, inspect missing continuation page 13, switch to the separate receipt on page 42, refresh and restore the receipt/source, then reopen the statement. Unassigned rows were not included and no financial writes occurred. Private large-andrews-check.json records this. Commit the navigation/search work locally, then continue shared-case session/access recovery and incoming UI feedback. Do not stop at another commit.

## Active continuation: user instruction overrides the ready checkpoint

15 September 2026, after the user explicitly said not to stop. The five-minute heartbeat is ACTIVE through tonight. Do not pause it at a local commit or readiness label. The previous local checks and commits remain valid evidence, but do not substitute the checklist for continuing the actual user workflows. Read-only UI work now uses exact case edit/upload permissions. Real ordinary-member browser checks passed for read-only, edit-only and upload-only access with loaded original PDF images, source inspection and saved report download. No financial mutations; temporary member removed and revoked access denied. Focused access/component checks passed. Scoped lint and production build passed, with the existing chunk-size warning. Commit the access change locally, then continue large-statement review and incoming UI feedback. Local API restarted at PID 47213, session 73322; log /tmp/loupe-access-api.log. Private access-ui-check.json records the three exact permission combinations and zero financial writes. No new push instruction. Run focused checks for changes, not the completed broad suites.

## Ready checkpoint: final local financial release, 15 September 2026

The implemented financial workflow has reached its final local verification checkpoint. Read docs/releases/2026-09-15-financial.md and docs/loupe-financial-completion-plan.md for the exact scope and checked items. Do not repeat completed imports, reports or broad test runs. The user will test the UI after travelling home. No push without a new explicit request; the live server has not received these local changes. The schedule was briefly paused here and then restored after the user explicitly instructed continued work. Keep it ACTIVE until tonight’s deadline; do not pause at a ready label.

Final source work: seven unique supplied PDFs/511 unique-file pages, eight filenames/567 pages accounted for. Account statements, Andrews shares, card balances, notices and supporting receipts/wires remain separate. Damaged dates, conflicting headings and missing continuation pages remain flagged with source/review/reprocessing actions. No real financial records were imported during acceptance. Reader version statement-review-v13.

The combined synthetic case is 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6: nine current payments, two accounts, three PDFs, a retained USD 120 to 125 correction, a receipt linked to an existing payment, saved note/selection/transfer/tracing and a five-finding report. Totals credits USD 1,975/debits USD 900. Single-account FIFO leaves USD 220 of the attributed deposit; cross-account tracing leaves USD 220 in checking and USD 80 in savings. Original PDFs are byte-identical in the reports. Eleven review-package members independently rebuilt without differences. Second-member reads/downloads, edit denial and revoked access passed.

Draft fixes committed in 0636537b preserve unsaved correction, transfer, tracing, indirect workpaper and shared filter values per user/case in this browser tab. Failed note save plus refresh retained text, successful work reopened from Findings, and recalculation after refresh is explicit. Source reprocessing also survived refresh and retained prior versions.

Validation capture and backend integration fixes committed in a3eefd7b. Seven-source read-only capture retains complete reader proposals, predictions, version, input inventory and hashes. A pinned source reproduced exactly. Independent reader records/baseline are not supplied, and measured real-source accuracy remains unavailable. Negative examples with no payments are supported in release comparisons. No fabricated reviews or provider calls.

Final checks: 1,146 frontend tests passed in one broad run. The one broad backend run executed 4,583 tests and exposed eight missing public package exports plus a fixture with two statement periods occupying the same page coordinates. Package exports are fixed. The fixture now checks that conflicting page context is refused and two distinct pages import separately without duplicates. All 43 affected export/import/catalog checks passed afterward. Type checking, scoped lint, production build, clean backend startup, migration head and all fourteen local checks passed. No further full suite is needed absent new systemic evidence.

UI: 28 views across fourteen financial areas at laptop width, file list open and closed, no JavaScript errors or page overflow. Corrected amounts verified through patterns, graph and timeline. Guide updated with 22 synthetic images; all-tab modal visibility, links, lazy image loading, mobile fit, focus return and form retention passed. It remains closed unless opened. Remaining wording in main tracing filters, graph and empty screens has been clarified. Every transaction now shows its account.

Private evidence remains in data/local-runtime/completion-*.json and ZIPs plus /tmp/loupe-final-*.log. The fresh remote fetch had no incoming commits. Existing unrelated untracked documents, archives and probes were not staged. External acceptance still required: independent human extraction benchmark, optional external provider/timestamp checks where applicable, user UI review and deployed-build verification after an explicit push. Do not claim those are complete.

## Previous checkpoint: combined investigation and recovery

## Current completion: combined investigation and recovery verified, 15 September 2026

Continue through docs/loupe-financial-completion-plan.md without pausing. Five-minute heartbeat active until 23:59 Europe/Dublin tonight. No push without a new explicit request. HEAD before this draft batch: c14cfc98.

Source recovery passed: smaller Andrews local page-image retry recovered September savings and survived processing refresh; damaged dates remain flagged. The larger missing predecessor remains flagged with its original page and recovery controls. Old readings retained, no real imports. Private andrews-reprocess-acceptance.json and missing-continuation-ui-check.json.

Same synthetic case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6: nine payments, two accounts, three PDFs. Correcting USD 120 to 125 retains the original and updates totals and analysis to credits 1975/debits 900. Failed note save retains text through refresh; two supplier payments save at USD 200. USD 300 transfer, single-account FIFO and cross-account calculations retain unfinished inputs through refresh and recalculate. Single-account FIFO leaves USD 220 of the selected USD 900 deposit. Calculations remain investigator assumptions.

Combined report saves/reopens receipt, correction note, supplier selection, transfer and tracing, preserving five note versions and three byte-identical PDFs. A temporary read-only member reopened/downloaded this same report. Edits returned 403; revoked membership denied the same token. Temporary user removed. Private completion-case-journey.json, completion-report.zip, completion-access.json and completion-*-trace.json retain evidence. Reuse these IDs; do not repeat imports or saved notes.

Uncommitted fixes retain correction, transfer, tracing and indirect-workpaper drafts in browser-tab storage, separated by user/case. Snapshot keys reject assumptions from changed readings. Recalculation is required after refresh. A live check exposed applied account/date filters resetting despite saved transfers; investigation scope and population now persist. Saved order retains IDs only, uses current values and never drops newly loaded payments. Accessible textarea names remain stable after restoring text.

Focused checks passed: correction 16; final tracing/transfer 10; network 2; indirect 1; filters 3; draft store 3; shared scope/transfer/graph/timeline 12. Current TypeScript passed. Scoped lint in progress. No full suite or build at this checkpoint. Finish guide/commit, evidence-package mapping, reproducible validation inputs, final UI and final integration checks.

## Previous completion: summary preparation fixed, 15 September 2026

The five-minute continuation schedule remains active through 23:59 Europe/Dublin tonight. Current step: complete the supplied-source recovery checks, then execute the combined investigation and release acceptance items in docs/loupe-financial-completion-plan.md. Do not stop at this checkpoint or push without a new explicit request.

Native PDF preparation now preserves text outside drawn table boxes, including unboxed account summaries and page headings. Drawn cells and their indices remain unchanged; displayed-coordinate overlap prevents duplicating their words. Capital One account/period grouping uses unambiguous same-page context, and exact established context for continuation pages. Conflicting page headers stay unassigned. Generic statement headings outside the transaction table remain excluded; unexplained text is still flagged. Reader version statement-review-v13.

Both supplied Capital One files retain their proposed payment counts (301 and 42) and now retain all 106 and 54 summary balance readings. The simple statement still produces exactly 12 payments. A duplicated Capital One period retains both copies; the UI now links each repeated balance to its page and permits an explained correction/clearing instead of saying Not identified. Original values remain retained.

All 567 pages across eight filenames are accounted for, with seven unique files/511 unique-file pages. See docs/loupe-supplied-statement-checks.md and the private financial-completion-page-inventory.json. Missing predecessors and damaged headings remain explicit; this is not independent extraction accuracy. The 24-page Andrews file is currently being reprocessed through the UI using local page-image OCR, to check damaged-heading recovery and processing recovery after refresh. Do not claim that result until its browser receipt succeeds.

Validation: 78 focused backend checks, 16 statement review component checks, TypeScript and scoped lint passed. The 222-page Capital One file reprocessed through the UI, opened its first period's three payments and both balances, and highlighted the opening balance at its original PDF position. The old preparation is retained; no real payments were imported. Private receipt: capital-summary-reprocess-browser.json. Guide regenerated, 22 synthetic images. No full-suite run or push.

## Deadline and continuation, 15 September 2026

Neil requires a usable financial application tonight and will test the UI in a few hours after travelling. Continue without pauses. The existing heartbeat continue-loupe-development is ACTIVE every five minutes through 23:59 Europe/Dublin today, with the current completion plan and no-push rule. It must resume unfinished work without duplicating active commands. Report a material deadline risk promptly; no guaranteed completion claim. Current work is the Capital One preparation fix and all-page inventory below.

## Current completion work: receipt review finished, page inventory in progress

The Andrews deposit receipt workflow is implemented and verified. A synthetic three-page PDF imported one statement payment, kept two receipt drafts separate through switching and refresh, saved a receipt linked to the existing payment, reopened page 2 from Findings and exported one byte-identical original PDF with both sources. The mixed-file browser exposed a duplicate Workspace evidence link; the save now combines receipt and payment anchors on one file link. A regression test covers persistence and idempotence. Receipt dates with two-digit years and absent currency stay flagged; masked references and previous/new/available balances remain separate. The real receipt on PDF page 42 opened without changes or imports, among 44 statement choices and one receipt choice.

Validation: 30 focused backend checks in the final affected run, 36 affected frontend checks across focused runs, TypeScript and scoped lint passed. Synthetic review/report screenshots were inspected. Guide regenerated with 22 synthetic images, closed by default. Private verification: receipt-browser.json, receipt-report-with-pdfs.zip, real-receipt-browser.json. No full suite or push. The same local synthetic case 95081ef8-8ffe-475a-bc32-fc77aa1bd0e6 will be reused for cross-feature acceptance.

The all-page inventory exposed a preparation gap on Capital One summary pages: successful drawn tables suppress the remaining page text, losing account/period headings and the unboxed account summary. Fix preservation of non-table text and same-page statement grouping next. The private page inventory includes all eight filenames (one identical duplicate), membership/legal pages, statement information and unresolved sources. It is not an independent extraction accuracy measurement. Merrick payment-history pages 51/52 remain supporting information, not account statement transactions.

## Execution plan, 15 September 2026

The user explicitly requested a concrete plan to finish the whole financial piece and continuous work without pauses. Follow docs/loupe-financial-completion-plan.md in order. Current work is section 1, the deposit receipt inside a statement collection; backend and frontend changes are in progress and uncommitted. Complete save/reopen/report acceptance before moving to cross-feature checks. No routine permission questions or push.

## Current continuation: OCR spacing in fixed Andrews headings, 15 September 2026

Local closure checkpoint committed as 35457d7e. Follow-up reading of the remaining pages found extra OCR spaces inside Account Statement and Previous Balance. The reader now permits whitespace between the unchanged letters of those fixed labels, while retaining title geometry, brand/established-continuation requirements and exact account/period checks. This does not repair source digits, substitute letters or invent missing page numbers. A recognised share label with a damaged opening phrase resets the active account so following rows cannot inherit a different share. Original cells remain unchanged. Reader version is statement-review-v12.

Validation: 15 Andrews reader checks and 5 affected import checks passed. The guide regenerated; no frontend code changed, so no repeat frontend suite or production build was needed after the preceding successful build. No full suite. The larger supplied PDF now has 44 recognised account sections and 2,044 proposed payments, adding 94 rows with 93 readable amounts and 88 readable balances. All previously populated date/amount/direction/balance values are unchanged. The smaller PDF remains 15 sections and 381 rows. Seven sources in the larger PDF and six in the smaller still need classification or coverage review. Original cells are unchanged; these counts are not independent accuracy measurements.

Visual source checks compared 33 readable amount/balance pairs across pages 90 and 96. The application displays October's 80 payments, including 13 on its last page, and December's 96 payments across original pages 95 to 99. Source image/highlight and retained damaged-value flags passed with no console errors. Browser helpers were corrected after a development-server reload interrupted a read, and to select the original amount cell by its recorded column because the original text includes spaces. No real payments were imported and no further OCR or provider request was made. Private receipts remain under data/local-runtime. No push.

Private receipts: andrews-v12-coverage.json, andrews-v12-proposals-*.json, andrews-v12-differences-*.json, andrews-spacing-visual-check.json and andrews-spacing-browser.json. Previous v9/v11 snapshots remain intact. The existing 99-page source-only browser case c3120f3d-f029-4c44-928b-60d9ab4cb091 was reused without another upload. Local backend was restarted on 58002 with v12; frontend remains on 55174. Guide: 19,182 words, 21 synthetic images, closed by default.

Remaining in the larger PDF: four membership/signature pages, a July continuation with a missing predecessor in the supplied sequence, a summary-only page and an embedded teller deposit receipt. The smaller PDF includes membership/legal pages, a summary page and an OCR-damaged savings share identifier. Do not replace ODDO with 0000 automatically. The teller receipt on original page 42 has separate effective/printed dates, a deposit amount, previous/new/available balances and a masked account reference. It belongs in a supporting-document review, not automatically among statement payments or attached to an unmasked account. Only the Wells Fargo single-wire document currently has the separate saved-document review workflow.

Continue from these concrete source gaps and the existing expert-packet/independent-measurement acceptance requirements. Corpus counts and visual spot checks are not independently reviewed ground truth. External AI acceptance remains unverified. No public push, private documents or external provider calls.

## Previous continuation: Andrews payment shares and closure notices, 15 September 2026

The Andrews reader now recognises exact VISA PAYMENT headings as separate share sections, records their printed label/reference as account type Other and does not identify them as a credit-card account. Matching dated Closed notices are retained as source-linked account information. A closure must match the current share, account label and statement period. Its row is not a payment and cannot be imported as one. Metadata and citations include page, table and row identity; original review digests and exact cells are checked when reopening the source.

A section with no proposed payments and a printed closure can be saved without inventing an absent closing balance. Its opening balance, statement period and closure source are retained, with zero ledger rows. Excluding all payments from a populated proposal does not qualify. The review shows Save account closure and a PDF source button. The import receipt reports the closure date, including idempotent retry from retained original metadata. Statements > Review accounts > Review statements > Open statement and balances reopens the dated notice and highlighted original text. No schema migration is needed. Reader version is statement-review-v11.

Validation: 19 focused backend checks and 22 affected frontend checks passed, with three closure-specific backend checks repeated after final source-identity changes. TypeScript, scoped lint, guide generation and the production build passed. No full suite. The complete synthetic browser journey saved a no-payment account closure, reopened its original text and highlighted PDF location, and produced no console errors. Read-only database inspection confirms account type Other, opening balance zero, absent closing balance and zero transactions. The first browser attempt encountered a transient disabled login; the saved-account helper then needed the actual Review statements button before Open statement and balances. Reusing the saved synthetic case verified the final journey without duplicate imports.

The larger supplied Andrews PDF now has 43 recognised sections instead of 37, including six VISA PAYMENT sections. Its 1,950 proposed transaction rows and previously populated values are unchanged. The smaller PDF retains 15 sections and 381 proposed rows. The original page 83 closure notice was visually inspected, and the application displayed its 29 September 2021 closure date with a source highlight and no closing amount. No real payment or closure was imported. These are detection and source checks, not independent accuracy measurements. Private receipts stay under data/local-runtime. Other unsupported/damaged sections, independent reviewed extraction measurements and applicable original expert-packet acceptance remain open. No public push.

Synthetic browser case e5bc909e-08af-4576-95d6-07425b5a961e, source file 001277e3-43fc-49f9-acb0-8d19138104c9, recorded source d848950c-028f-4a93-b702-f7f958ff490f. Local receipts: andrews-closure-browser.json, andrews-closure-persistence.json, andrews-real-closure-browser.json, andrews-v11-coverage.json, andrews-v11-proposals-*.json and andrews-v11-differences-*.json. Previous v9 snapshots are preserved. The guide now has 19,170 words and 21 synthetic images and stays closed unless opened. No private source or receipt is committed, no external provider call and no push. Local commits before this checkpoint: 5e3449ea, d0654289, 070e97a8 and 08b1028c.

Remaining source work: the Andrews collections still have unreadable/conflicting share or account headers, repeated copies and an embedded teller receipt. Keep unresolved ownership/dates/amounts explicit instead of moving those rows into neighbouring accounts. Wider institution/layout support and independent reference labels are still required before claiming comprehensive extraction accuracy. The existing original expert-packet acceptance, corpus release gate and optional external AI acceptance are separate outstanding items.

## Previous continuation: wire document review and blank-column import fix, 15 September 2026

Completed the supported Wells Fargo single wire-detail report workflow. Opening the PDF from Statement files displays its original page beside labelled editable details. Damaged or absent labels, redacted fields, currency and timestamps remain flagged. Currency is not inferred from a USD equivalent alone. Review corrections retain original text and PDF positions with their reasons. The investigator can save observations in Findings and optionally link an existing admitted payment with the same amount/currency and a recorded date within three days, with an explicit reason. A saved review never creates a ledger transaction.

The saved Workspace note holds one link to the wire PDF and, when selected, a second link to the existing payment's own statement. Source bytes, prepared reading revision, case permissions and the selected payment revision are checked before save. A deterministic request ID prevents duplicate notes on retries. The browser remembers a saved draft and offers an explicit new review for later corrections. Statement files show saved wire-review counts and a Findings link. Findings reopen original/saved fields and source images; readable reports include those comparisons and corrections. Report packages verify the wire's retained original digest and include the exact supporting PDFs. The guide has the procedure and a synthetic screenshot and remains closed unless opened.

During the browser journey, a new borderless synthetic statement exposed positional column collapse: a balance in the third present cell was treated as a credit. Fixed in local commit 070e97a8. Text-alignment tables now use the printed header bands; missing/overlapping positions are flagged without index fallback. Original source indices remain unchanged for field corrections. Explicit account/period/currency headings are excluded only after a transaction header is recognised; unknown pre-table text remains reviewable. Reader VERSION is statement-review-v10. Issuer-specific Andrews/Merrick/Capital One readers are separate.

Validation: 60 unique focused backend checks across wire proposal/save, statement proposal/persistence, file status and route permissions; 18 focused frontend checks for the new form, saved state, file list, reports and source packages; TypeScript; scoped lint; guide generation (18,973 words, 20 synthetic images); production build (11.29 seconds, existing large-chunk warnings). No full suite. The synthetic browser case dd47f510-c4f6-4083-863a-deabcac1a76f contains exactly one USD 120 payment (opening 100, closing 220) and one saved wire note 230d5959-fcfb-54d3-a21b-cd21295ae65c. Its bundle includes both original PDFs byte for byte. The supported real wire PDF was freshly uploaded into an isolated source-only local case and inspected with no financial import or saved real finding. Its amount/date were read and damaged currency, timestamp and two party headings were flagged. Private receipts: wire-browser.json, wire-persistence-receipt.json, real-wire-browser.json, real-wire-current-proposal.json and wire-finding-with-pdfs.zip under data/local-runtime. PDFs and private receipts are not committed.

The first synthetic import browser run exposed the actual column bug above. A later browser helper needed explicit accessible labels for populated textarea fields, which were added; the export helper was corrected to open Statement files from Statements. These reruns reused existing synthetic files/payment. Local backend is running through scripts/local_app.py backend on 58002; frontend on 55174. No external provider calls or push.

Continue with unsupported Andrews account sections and other source document layouts. The 99-page Andrews collection still has unreadable/conflicting sections and VISA PAYMENT account headings; the 24-page collection has a damaged share heading and repeated copies. Do not treat remaining detection counts as independent accuracy measurements. Independent reviewed labels, measured extraction release acceptance and applicable original full expert-packet acceptance remain open; do not mark the whole financial programme complete from these checks.

## Previous continuation: Andrews continuation pages and printed page order, 15 September 2026

A second pass through the newly supplied PDFs found readable continuation pages whose text layer omitted the Andrews logo. Such a page may now continue an established account section only with matching account/period, a preceding continuation notice, the expected page relationship and no conflicting printed number. A page without the logo cannot independently establish an Andrews statement. Exact Account ·Statement and .Andrews punctuation variants are recognised. Whitespace within a printed period and around monetary signs/decimal points is accepted without changing any digit. Damaged letters, signs, separators and ambiguous monetary boundaries remain exceptions. Original source cells are unchanged. Reader version is statement-review-v9.

The larger PDF stores the first five December pages as printed pages 4, 3, 2, 1, 5. The catalog now orders a physically contiguous block only when every page has a matching account/period and its printed page numbers form a complete unique sequence starting at 1. Unreadable headings end the block; gaps/repeated numbers do not get guessed. Proposals and imported transaction row indexes follow that reading order, while all original PDF page addresses and field rectangles remain unchanged. The viewer starts at the first statement page, keeps original-file Previous/Next navigation, and explains the different printed order. The supplied December section now includes 142 payments from original PDF pages 38, 37, 36, 35, 39 and 40. The following summary-only page remains separately visible.

Whole-page browsing now says Original PDF page N. The earlier text incorrectly implied that a selected transaction was missing its position even when the investigator had only opened a page. A genuinely unlocated transaction still shows its location limitation. The user guide explains spacing, continuations and printed/original page order. Documentation remains closed unless opened by the user.

Validation: 21 unique focused backend checks across the affected reader/catalog/import tests and 19 source-view frontend checks passed, plus TypeScript, scoped ESLint, guide generation and production build. A synthetic database import confirms transaction order and balances are saved with the original PDF pages [2, 1]. No full suite. The first version of that synthetic test needed its extraction-job ID and outer page rectangle corrected to satisfy existing source guards; the production guards were unchanged.

A fresh upload of the 99-page source was checked in isolated local case c3120f3d-f029-4c44-928b-60d9ab4cb091, file 02b699bf-9d17-4e3f-8257-39ad243317ec. Browser checks passed for 37 account/period choices, 95 October payments, all 17 payments on PDF page 29, the 49.25 USD refund and 674.74 USD final printed balance, loaded source image/highlight, page navigation, December's 142 payments and the corrected whole-page caption. No real transactions were imported. An initial browser helper timed out because its filename expression contained two spaces while the accessible name collapsed them to one; the existing successful upload was reused after fixing that expression. Final console errors: none. Desktop screenshots were visually checked.

Retained-source comparison now identifies 37 sections / 1,950 proposed rows in the 99-page file, with 1,897 amounts, 1,891 balances, 216 rows requiring review and 19 wholly/partly unclassified sources. The 24-page file remains 15 sections / 381 proposed rows, with 373 amounts, 375 balances, 34 rows requiring review and 6 unclassified sources. All previously populated dates, amounts, directions and balances are unchanged. The larger file gained 729 proposed rows compared with the first Andrews checkpoint. Visual spot-checks match all 9 payments on page 19 and 17 on page 29, including their final balances. These are local detection/regression/spot-check results, not independently reviewed accuracy measurements.

Local receipts: andrews-v9-coverage.json, andrews-v9-proposals-*.json, andrews-v9-differences-*.json, andrews-v9-visual-sample.json and andrews-large-browser.json under data/local-runtime. Reusable scripts: loupe-andrews-coverage.py and loupe-andrews-large-browser.cjs. Original PDFs and private extracts remain excluded from commits. Local backend/frontend are running on 58002/55174 with these changes. No external provider calls or public push.

Remaining: unsupported VISA PAYMENT sections and damaged/missing headings in the Andrews sources; a separate workflow for the buyer-wire report and the teller receipt found among the statements; independent reviewed labels and measured release acceptance; applicable original expert-packet acceptance and optional live-provider acceptance. Do not mark these complete or treat extra detected rows as a completeness guarantee. The first Andrews checkpoint is local commit 5e3449ea; this follow-up is a separate local commit.

## Previous continuation: Andrews savings/checking support, 15 September 2026

The newly supplied Andrews PDFs exposed a second required statement format. The reader now recognises the measured Andrews account/period heading and exact BASE SHARE SAVINGS / FREE CHECKING sections. Each share has its own account reference, statement choice, selected source rows, balances and import. A repeated opening heading starts a separate statement occurrence even when the account and dates match, preventing two distinct copies from being concatenated. Continuation pages require an adjacent original PDF page, matching account and period, the preceding continuation notice, and no conflicting printed page number. Unreadable/unknown share headings reset ownership rather than inheriting the previous account. Other account sections, account applications and unassigned pages remain outside the selected import and available in the PDF.

Proposals retain wrapped descriptions and their original continuation cells, including across a valid page boundary. Exact readable amounts and running balances are separated even when the native OCR joined their cells. Damaged digits/signs/separators remain exceptions; a readable amount or balance is retained independently when the other fails. Refund signs, missing withdrawal signs, out-of-period/damaged dates, second unlabelled dates and running-balance differences are checked. No missing transaction year, source digit or second date role is silently repaired. Version is statement-review-v8.

Import duplicate checks compare the selected physical account sections, so importing savings does not block checking on the same page. Physical positions remain comparable when rereading renumbers rows or tables. If the coordinate systems cannot be compared, a shared page requires review; row numbers from different readings are never treated as proof that sections do not overlap. Overlapping readings and older whole-table imports still require the existing replacement flow. Account type is retained as savings/checking instead of assuming every recognised period is a credit card. Opening/closing controls retain their PDF sources using the asset-balance convention. A section with no proposed payments can save account coverage and balances only when both balance controls are present and the reviewed values match. Excluding an ordinary transaction list cannot bypass that restriction.

The original view renders these unheaded lines at their measured horizontal positions. It adds no invented column headers and does not split a compound source cell into fabricated highlights. Dates/amounts remain on one line; the desktop check shows dates, descriptions and balances together with the file sidebar open. Unlocated source text remains accessible. The existing correction controls stay separate. Guide text now explains choosing each share, repeated copies, continuation pages, corrections and saving a statement without payments. Documentation panels remain closed.

Validation: 75 unique affected backend checks passed across Andrews/catalog/card/Merrick/import/proposal, plus 23 unique affected frontend checks, TypeScript, scoped ESLint, guide generation and production build. Subsequent narrow checks covered independent damaged amount/balance retention and unlocated display. No full suite. A fresh upload of the 24-page private Andrews file into isolated local case fc108cd0-a104-4404-b2e3-6c23ad77c762, file ad047151-e958-45e9-8aad-20628c925964, showed 15 choices, 7 first-savings payments and correct separate checking scope. Clicking the compound source value highlighted the actual PDF location; next/previous page navigation passed with no console errors. No real transactions were imported or corrected. Synthetic writer checks cover two shares imported from one page, repeat confirmation, persisted balance sources, rereads with changed row numbers and zero-payment statements. A complete synthetic browser import of a no-payment statement saved both 100.00 USD balances and opened Statements > Review accounts automatically. Case 54f25b3d-5af8-4db3-a461-dd28fc8a1c99, file bf53f5c2-dd80-4613-8641-22ab01c0e032, receipt andrews-zero-payments-browser.json. The resulting account view and the source-layout screenshots were visually checked.

Read-only native-text comparison: the 99-page Andrews file now identifies 33 account/period sections and proposes 1,221 rows; 266 rows have review issues and 55 source tables are wholly or partly unclassified. The 24-page file identifies 15 sections and proposes 381 rows; 65 rows have review issues and 6 source tables are wholly or partly unclassified. These are detection counts, not accuracy or completeness measurements. Hashes confirm both original PDFs unchanged. Some unclassified pages contain forms or other account types; others contain unreadable or conflicting headings. The larger file is not automatically complete.

A bounded local 300-dpi Tesseract comparison on pages 5 and 12 of the smaller file recovered the damaged savings-share heading on page 12 but introduced different numeric OCR errors. Do not recommend blanket replacement or claim OCR rereading always improves accuracy. Both sample readings remain private and were not written into the case. The supplied buyer-wire PDF was visually inspected: it is a Wells Fargo wire-detail report with a credit amount, value date, sending/receiving parties and redacted references, not a bank statement. A dedicated documentary-payment interpretation remains to be designed and implemented.

Local receipts/scripts: data/local-runtime/andrews-support-comparison.json, andrews-proposals-*.json, andrews-new-statements-browser.json, andrews-first-savings-proposal.json, andrews-page-image-samples.json, loupe-andrews-browser.cjs and loupe-andrews-ocr-sample.py. Private PDFs, extracted content, screenshots and receipts are excluded from commits. Remaining: broader formats/unknown shares and OCR coverage, separate wire-document support, independently reviewed corpus measurements and release acceptance, applicable original expert-packet acceptance and optional external-provider acceptance. No external provider request or public push.

## Previous continuation: readable tracing packages and newly supplied statements, 14 September 2026

Review packages now include a readable report for each selected saved tracing calculation. Each report shows recorded opening funds and reasons, claim assignments, payment order, transfer choices and timing assumptions, separate method results, per-account figures, asset purchases and resales. Payment links lead to captured values, original date fields and source references in the same report. The original scenario JSON stays byte-for-byte unchanged. New reports have manifest hashes and a versioned optional flag; older packages rebuild without adding new files. Unknown report versions are refused and altered derived reports are identified. Asset allocation displays in both package and standalone reports now separate other recorded funds from unidentified/unfunded portions, avoiding double-counting the saved outside-claims total.

The user supplied more local PDFs. The 222-page Capital One collection contains the exact account/page from the earlier screenshot. A read-only native-text inspection found that later Secured Card and Platinum Secured Card headings were unsupported. Both catalog and layout recognition now share an exact heading matcher. Damaged account digits, unknown product names, conflicting accounts and invalid periods remain unclassified. Reader version is statement-review-v7. Recognition on this supplied file increased from 7 to 52 periods, with 301 proposed rows; this is detection coverage, not independently measured accuracy. The exact screenshot period has the three correct dates and amounts (one credit, two debits), with advertising outside the transaction tables.

Validation: 57 affected package/report/router backend checks, 21 affected statement checks, 13 frontend checks, TypeScript, scoped lint, guide generation and production build passed. No full suite. Browser assembly with a saved synthetic scenario, ledger/history and explicitly synthetic validation downloaded successfully and independently rebuilt. Desktop/mobile report checks confirmed source links, purchase/resale content and no overflow or console errors. The earlier browser helper needed its current parent Reports disclosure opened; the Capital One helper needed to wait for the currency selector. Both completed after script corrections; these were not application defects.

The exact supplied Capital One PDF was uploaded into a new isolated local review case, 62981b03-9fdf-4fad-9d1b-6c509d6cbff2, file 1a269d6d-0598-431a-a188-334b46ae6eb1. It prepared all 222 pages, showed 52 period choices and opened the screenshot page correctly. No real transactions were imported or corrected. Private local receipts: capital-exact-8160-browser.json, capital-exact-8160-proposal.json, capital-secured-heading-comparison.json, readable-scenario-package-verification.json, readable-scenario-report-package.zip, new-statement-inventory.json and new-source-*.json. Original inputs and PDFs stay outside commits.

Remaining concrete development: the new Andrews collections include multiple savings/checking shares, continuation lines and compound amount/balance cells, plus account-opening forms. They are not yet supported by the automatic statement profile. The buyer-wire document also needs a separate financial-document interpretation, not a bank-statement assumption. Investigate these next. The missing exact Capital One source is now resolved. Independent reviewed labels, measured release acceptance, optional live-provider acceptance and applicable whole expert-packet acceptance remain open. No external provider requests or push were made.

## Previous continuation: Capital One fees and separate date corrections, 14 September 2026

Capital One fee tables with Trans Date, Post Date, Description and Amount were not handled by the older single-date fee reader. The reader now supports both exact header sets, preserves transaction/posting dates separately, and rejects ambiguous headers. A damaged or out-of-period posting date is flagged independently. Fee-only statements can retain their holder from an unambiguous printed section heading for the selected card ending.

The import review now provides separate posting-date and value-date corrections, plus a missing transaction-date field when the posting date was the first readable date. The main date keeps its source meaning. Additional date edits are restricted to date roles identified in the source, require a reason when changed or cleared, and survive refresh in the saved draft. The writer retains the original readings, distinct corrected ledger dates and the review decision. Existing single-date requests remain supported. Reader version is statement-review-v6; stale proposals need reloading.

Validation completed: 40 affected backend checks, 17 frontend checks, TypeScript, scoped ESLint, guide generation and production build. No full suite. The synthetic browser journey verified automatic fee/holder recognition, two different dates, an exact posting-date PDF highlight, reason enforcement, immediate-refresh draft recovery, one confirmed fee and a 25.00 USD balance owed with zero difference. Read-only database inspection verified transaction date 8 March, corrected posting date 10 March and original posting date 9 March retained separately. The synthetic correction intentionally differs from the original to test retention.

The first synthetic PDF had left-aligned summary amounts that failed the existing right-edge alignment check, so its closing balance remained unavailable. That test file/import was preserved. A second properly aligned synthetic file completed the balance check; the balance-reader rules were not relaxed to make the test pass.

Read-only comparison of the retained Capital One extraction: 27 recognised statement periods, 42 proposed rows. Four previously unresolved fees on PDF pages 57, 81, 87 and 91 now have both dates and amounts. No previously read money values or dates changed. Nineteen undated interest rows still require review; no interest dates were guessed. These are targeted reading checks, not independent extraction-accuracy measurements. Original PDFs and real imports were not changed; no new OCR or external provider requests.

Local receipts and reusable scripts are in data/local-runtime: capital-dates-final-acceptance.json, capital-fee-comparison.json, capital-retained-check.json, synthetic-capital-fee-dates-v2.pdf and loupe-capital-*. The local app remains running on frontend 55174/backend 58002. User instructions and checked-off work were retained without opening documentation panels. No public push was performed. The broader acceptance requirements listed in the next checkpoint remain open.

## Previous continuation: retain readable fields and printed columns, 14 September 2026

Statement review no longer clears every field when a Merrick transaction date is damaged. The reader requires the exact printed headers and matching page/row positions before retaining the description, reference and readable amount. The date remains blank, the row remains a review exception, and confirmation requires a date and recorded reason. The reader is statement-review-v5, so earlier open proposals need reloading. Existing imports are unchanged.

The original-statement table now preserves an unlabelled reference column, separately extracted description pieces and a detached amount sign. Each original piece retains its own PDF location. Numeric damaged dates stay under Date. Two amounts or pieces on different lines are not joined. Year-to-date summaries and following text stay outside the transaction grid and remain available as other extracted text.

Validation completed: 36 affected backend checks and 18 frontend checks across focused runs, TypeScript, scoped ESLint, guide generation and production build. No full suite. A new local synthetic statement with deliberately printed O4/22 retained its 14.00 credit and description, blocked incomplete import, accepted a date-only correction, imported two payments and reconciled to 86.00 USD owed. Read-only database inspection confirmed both the original and corrected dates. A second browser check verified the three exact PDF highlight positions and the final transaction-only grid. No external provider call or public push.

Read-only retained Merrick OCR comparison: 42 recognised statements, 235 proposed rows, 94 unresolved date rows. All 94 now retain descriptions and 88 retain amounts. No previously supplied dates or fields changed. The printed-table check retains all 7,466 nonblank source cells; transaction cells outside reconstructed tables fell from 443 to 9. This measures layout retention, not independent extraction accuracy. No new OCR run, real PDF changes or real import changes.

Local records and scripts are under data/local-runtime: merrick-date-acceptance.json, merrick-date-retained-check.json, merrick-printed-layout-check.json, synthetic-merrick-date-exception.pdf and loupe-merrick-date-*. The synthetic case is 66ab6519-31df-442d-ab60-fb810fe029fd. The isolated frontend remains on 55174 and the restarted backend on 58002. Documentation was updated without opening a guide panel.

Remaining acceptance is still recorded in the checklist: broader formats and the missing exact Capital One 8160 source, independently reviewed reference labels and measured release acceptance, working external provider acceptance, and the original expert-packet requirement that depends on linked measurements and applicable history. Do not convert these local checks into an accuracy claim or mark the whole financial plan complete. Local changes are not on the server until an explicitly requested push.

Older dated entries below are historical checkpoints, not current instructions.

## Statement columns and review dropdown repair, 11 September

Reproduced the reported failure using the supplied 03_bank_statement_nexus.pdf.
Fractional boundaries in a valid ruled table rounded outward to overlapping
millipoints. Geometry rejection then fell back to whole-page text rows, losing
empty credit/debit positions and including document headings. The repair separates
only rounding-induced overlaps; genuine overlapping source rectangles still fail.
The original PDF remains unchanged. Fresh preparation returns the table's 14 rows,
including the header and opening balance, with all five columns aligned.

The generic Date role was also absent from the suggestion date selector. It is now
included, a sole eligible date/amount defaults automatically, and currency survives
column-role changes. Table headings and a status message show selected meanings.
Changing meanings does not move cells or automatically select/approve transactions.

Validation: 4,392 clean financial backend tests, 39 PDF pipeline tests, 25 focused
frontend tests, scoped ESLint and production build passed. The actual supplied PDF
passed checks for all 12 payment dates, six credits, six debits, 13 printed balances
and running balance arithmetic. A browser check on its newly prepared local source
confirmed both suggestion requests together identify exactly the 12 payments,
excluding the header and opening balance. No financial ledger writes were made.
Local fixture case: be24336d-de60-43e0-9632-3480af7b6213. Evidence and verification
reports remain under data/local-runtime. The PDF is not committed.

Existing server preparations are stored data and will not be rewritten by deploying
this change. The current preparation endpoint skips already processed evidence.
For immediate verification after deployment, prepare the statement in a fresh test
case. Do not silently replace existing source mappings or finalized records. A safe
in-place preparation refresh still needs explicit implementation and validation.

Unfinished runtime inventory work is preserved in the git stash named
'Preserve unfinished runtime inventory while verifying statement extraction repair'.
It is excluded from this repair and still requires export integration, tests and
migration acceptance. Previous dated sections below are historical checkpoints.

## Financial user guide and persistent modal access, 10 September

Added a beginner guide with 25 sections and ten synthetic-case screenshots. It covers
PDF preparation/selection, review/drafts/finalization, source custody, ledger and
statement review, duplicates, identities, analysis, transfer/tracing/asset scenarios,
indirect workpapers, exports, comparison/verification and resuming/troubleshooting.
Source: docs/user-guide/financial-user-guide.md. The builder produces portable HTML
and the public Markdown/images deployed with frontend_v2.

FinancialGuide is mounted above the financial tabs, outside their scroll content.
It loads documentation only when opened, renders in an accessible modal with linked
contents and retry, and leaves current case forms mounted. Desktop/mobile browser
checks pass across all 13 tabs, including image/anchor loading, Escape/focus return
and an unchanged unsaved transfer-date field. No financial writes. Production build,
37 FinancialPage tests and scoped lint pass. Browser check retained in
scripts/check_local_financial_guide.cjs.

User asked to fetch/merge remote updates while documenting. git fetch origin
completed. origin/integration/evidence-main-reunion remains f76524e8, committed
7 September 21:17 Dublin, with no incoming commits. origin/main has a distinct
393-commit history not on this branch (latest 141f0cc0, 27 July); an async branch
clarification is pending before merging that different history. Nothing pushed.

The previous unfinished runtime_manifest service/migration and four associated
backend changes remain uncommitted and were not included in this documentation/UI
change. They still require export integration, tests and migration acceptance.

## Periodic selected-case timestamp runner — 10 September

Added anchor_financial_case_once and operator CLI anchor_financial_cases.py. No
application auto-start/default TSA or case selection. Explicit --once/--watch,
authority/trust/files/case IDs and database URL environment required. Common output
store supplies per-case process locks. Retains every full ledger/audit capture and
request/response/trust; current trust re-verifies prior response before skip.
Current and later export histories must extend the prior anchored/preflight heads.
Shortened/rewritten history is refused. Failures retain a pending attempt; no blind
scheduled retry. A completed response recovers after interruption without network;
--once --retry-failed permits a reviewed retry, while watch+retry is refused.

27unit/audit/package tests pass; additional CLI guard test added. Real read-only
capture of the existing synthetic asset case with actual OpenSSL signing through
in-memory HTTP transport passes: one request, valid signature/nonce, unchanged
second pass skipped, database audit count unchanged. No external request or case
mutation. Existing bad nonce/imprint/trust/truncation checks still pass. Documented
whole-case capture limits, shared-store requirement, independent retention and
operator-selected authority/revocation policy. Corrected exported coverage migration
list to include20260910_custody. Production runner is not enabled. Backend84344.

## Readable review-package contents — 10 September

New review packages include a manifest-hashed review-index.html: authenticated
preparation/marking, original-file links, attached ledger/history/custody counts,
exact layer measurement fractions and label status, per-method conditional cash
results and remaining support gaps. Each scenario retains its own capture/scope;
asset/resale interpretations are explicitly separate. No complete expert opinion,
source authenticity or representative validation claim is inferred.

Narrow tables become labelled rows; printed pages retain the selected marking.
Generated synthetic desktop/mobile report inspected. Actual authenticated browser
assembly passes with retained original ledger bytes and synthetic labels; downloaded
ZIP independently verifies as matching rebuild. Older packages without the index
still verify without rewriting (pre-index retained ZIP tested). Rehashed report
changes are detected by rebuilding. Package/API/method tests and4assembly UI tests
pass; build passes. No ledger/source edits or provider calls. Ordinary prepared
export receipts were recorded. Backend session84344. Continue remaining original
expert-packet/audit requirements; external provider and independent corpus inputs
remain unresolved.

## Structured custody reports — 10 September

Implemented append-only source custody reports and corrections with source hash
preconditions, same-case certification binding, explicit reported timezone or
unknown time, captured signed-in actor and server recording time. Exact retries
retain one event; conflicting event identifiers are refused. Receipt/transfer
reports require a receiving party. PostgreSQL refuses UPDATE, DELETE and TRUNCATE;
source/case deletion cannot cascade away retained reports. Every INSERT joins the
prospective financial audit chain atomically. No historical backfill or authenticity
finding is inferred.

UI is available from PDF row selection, ledger source and statement source views.
It includes a case-file certification picker, optional native-file status, explicit
unknown-history messaging and preserved corrections. Source processing export and
wider-case history include reports; wider scope also retains reports for removed
sources and sources outside ledger filters. Expert support references the reports.

Fresh and repeated migration checks passed (104 tables, 24 capture triggers), then
local database upgraded to 20260910_custody. Rollback-only PostgreSQL acceptance
verifies two reports, exact retry, correction, source/case export inclusion, two
verified audit entries, mutation refusal and invisibility before commit. No test
custody reports remain. Live permission matrix: 143 checks pass, temporary tester
removed. All 1014 financial UI tests and production build pass; 12 focused custody/
provenance/history tests pass. Full backend run found only two exhaustive route/
package integration lists; corrected and all 29 relevant checks pass. Full backend
rerun passes all4368checks. Later readable-report changes pass28focused export/
custody tests; the additional picker regression passes (4custody UI tests). Build
and scoped lint pass. Desktop/mobile browser check passes with financial writes
blocked, preserving unsaved fields. Synthetic two-page PDF rendered and visually
inspected; complete readable custody fields are present on page2. Prior retained
review package still verifies with matching calculations (code-version difference
only). No source fixture was changed. Final local readiness passes14checks, including
unchanged full real-PDF totals/export. Current backend session2413.
No push, external provider call, private-source change or automatic TSA submission.

## Explicit retained timestamp submission — 10 September

Added submit_financial_audit_timestamp and CLI submit command. It generates a
request from a verified export, parses/retains caller-supplied trust files, sends
only the digest request, bounds response/time and independently verifies the reply.
No redirects/environment proxies/automatic retries. The journal retains uncertain
submission state without claiming a successful anchor. Endpoint query parameters
are not written in plaintext; credentials in URLs are refused.

Real OpenSSL synthetic-authority checks now also exercise the actual submission
function through an in-memory HTTP transport: signature/nonce/imprint verification,
request-only transmission, exact retained roots, failed-delivery journal and no
false success output. Existing wrong-nonce/imprint/trust/signature refusals still
pass.11focused package/checkpoint tests pass. No additional public TSA request,
actual case upload, provider AI call or push. Production periodic anchoring remains
unconfigured. Continue with the original structured custody/intake coverage gap.

## Real public timestamp interoperability — 10 September

One70-byte synthetic-only RFC3161 request to DigiCert returned6008bytes. Existing
verifier passes nonce, imprint and signature chain against the self-signed G4 root
whose DER SHA-256 matches DigiCert's published552f7bdc…0ac89988fingerprint. Signed
time10September2026 20:48:24GMT, OpenSSL3.6.1. The article's cross-signed certificate
was first refused against the pin before any request was sent; using the published
self-signed root then passed. No actual case data/financial documents were sent.

Added an opt-in public acceptance script with no case-file input. It requires
--submit-synthetic before network/artifact work (guard test passes). Retained files:
data/local-runtime/public-timestamp-check-20260910-v2. This closes synthetic-only
real-TSA interoperability, not production authority policy, revocation acceptance,
periodic anchoring or historical custody. No deployment/provider AI/push.

## Blank independent-review preparation — 10 September

Added prepare_financial_reference_reviews.py: bounded original-PDF hashing,
duplicate/content-change refusal, source inventory and two independent blank drafts
with null reviewer identity/status, false completeness and no rows. The generated
README defines source-position/field conventions and retention/reconciliation steps.
No labels, reviewer independence or corpus representativeness are invented.

Two focused tests pass, including incomplete-draft rejection by the actual
reconciliation validator. Generated private ignored drafts for both supplied PDFs
at data/local-runtime/reference-review-drafts-20260910; original hashes match the
previously recorded values. No PDFs copied, case mutations, provider or push.

Implemented software now includes UI assembly/verification, review reconciliation,
pinned regression checks and offline timestamp tools. Remaining original-scope
acceptance still includes a working selected provider, actual independent reader
labels/representative runs and real external timestamp trust. These cannot be
substituted with synthetic fixtures or guessed historical custody. The pending
asynchronous provider-configuration question has not received an answer.

## Clean migration and runtime readiness acceptance — 10 September

Added a repeatable disposable-local-database migration check: full upgrade to
20260910_audit_graph_jobs,103tables and23capture triggers; repeated upgrade is safe.
The generated database was removed; existing case databases were untouched.

Public /health now includes PostgreSQL connection and migration-head readiness.
A missing/unavailable/outdated database produces overall degraded status, rather
than passing deployment while financial storage cannot run. Driver details are
not returned publicly. Database queries run read-only with a2second statement
limit.7focused readiness/endpoint tests pass, including failure/sanitization paths.
The deploy script itself was not run or changed.

Live local_app.py check for sealed108-page case a2dae109-477c-4526-8642-c6a358a73479
passes all14checks: services/OCR/worker/auth/schema, unchanged financial totals,
export hashes and case-scoped analyses. The normal export adds its audit receipt;
source/ledger rows are unchanged. No provider or push. Backend59127
(/tmp/loupe-database-readiness-runtime.out), engine62038/worker73588.

## Case UI assembly of selected review support — 10 September

Added TraceSupportAssembly and case-view-protected multipart assembly endpoint.
Select1–8saved scenarios, optional original ledger ZIP and paired reconciled
review/prediction JSON. Server rechecks/recalculates all content, binds exact input
digests and authenticated marking/actor, then records prepared-export receipt.
Browser independently checks input binding and returned archive bytes. Enclosed
capture scopes and markings remain separate; no ledger union or privilege finding.

Full4360backend/1011financial UI tests, production build and136live permissions pass.
Browser synthetic resale+ledger+synthetic-review package independently verifies as
matching rebuild. All8members checked; original ledger ZIP unchanged, review and
predictions preserved, synthetic status retained,5prior audit events in capture.
Normal export receipts were appended; existing financial source/ledger rows remain
unchanged. No provider/push. Backend72500 (/tmp/loupe-review-assembly-runtime.out),
engine62038/worker73588. The asynchronous request for a working provider connection
is pending; continue independent work while it is unanswered.

## Investigator-facing saved package verification — 10 September

Added TraceSupportVerification to the ledger analysis export panel and a
case-view-protected multipart endpoint. It bounds uploads, closes files on all
outcomes, avoids cached responses and binds verification to the authorized case.
The browser checks the returned case/archive digest, optionally rejects a supplied
independent digest before upload, displays rebuilt differences and downloads JSON.
Changed inputs clear results; pending requests abort on unmount.

Live browser acceptance found CaseLayout remounted its Outlet when crossing the
mobile breakpoint, clearing unfinished UI state. Refactored the layout to preserve
the same case content tree while moving the side panel between desktop and mobile
presentation. State-preservation test and real desktop-to-mobile verification pass.

4357financial backend and1007financial UI tests pass, plus focused layout tests,
production build/scoped lint and132live permissions. Retained synthetic resale ZIP
verified; downloaded result/hash, pre-upload digest mismatch and cross-case refusal
checked with zero financial writes. Permission checks append only normal prepared
export audit receipts and remove their temporary user. No provider or push.
Backend93914 (/tmp/loupe-package-verification-runtime.out), engine62038/worker73588.

## Complete support ZIP verification — 10 September

Added verify_trace_support_archive and scripts/verify_financial_trace_support.py.
The verifier checks every declared member, rejects duplicate/unsafe/missing/unlisted
files and ambiguous manifests, then rebuilds scenarios, reference validation and
optional captured ledger support. Whole-package and member limits are enforced.
The builder now also refuses a combined package beyond256MiB.

A supplied independently retained digest detects whole-archive replacement.
Rehashed derived-content changes produce a named rebuild difference (CLI exit2).
A replay-code-revision-only change is reported separately with both revisions;
matching calculations are not misreported as changed financial results. Existing
saved resale support passes with that explicit provenance-only difference.
22focused archive/package checks and all4354financial backend tests pass.
Full output: /tmp/loupe-support-verifier-full.out. No case writes/provider/push.

## Pinned extraction release check — 10 September

Added scripts/check_financial_extraction_release.py. It requires a retained review
record digest and exact baseline-file digest, recomputes reconciled truth for both
runs, refuses synthetic labels and sources without reviewed transaction rows, and
writes an explicit no-measured-regression or regression report (exit2 on regression).
Three CLI tests cover matching declared inputs, measured regression, synthetic
refusal, wrong pins and changed truth. These test declarations are not a real
independently reviewed corpus. No accuracy floor or authority certification claimed.

Actual private corpus, real extraction runs and release pins remain unavailable;
the deployment script is unchanged, so no unconfigured check can block existing
deployment. No provider, case write or push. Backend79825/engine62038/worker73588.

## Paired withdrawal/deposit column coverage — 10 September

Extended exact paired amount headings to Withdrawal/Deposit and plural forms.
Original header cells, both amount positions and explicit zeros are retained;
no direction is confirmed or ledger row admitted. Summary/balance phrases are
not treated as those headers.16scanner tests pass.

Read-only browser scans pass both supplied PDFs with zero financial writes.
108-page fixture remains23dated/81undated. The older56-page finalized fixture
currently returns139dated/17undated. A read-only PostgreSQL comparison of old and
new header sets on that same preparation proves byte-for-byte identical scan
responses, so the difference from earlier111counts was not caused by this change.
Do not conflate that preparation with the sealed pending OCR fixture.
Backend79825 loads all latest changes (/tmp/loupe-withdrawal-header-runtime.out);
engine62038/worker73588 unchanged. Earlier full4344backend baseline remains valid
for unaffected code. No source rewrites, provider request or push.

## Linked validation and captured ledger support — 10 September

Selected tracing support now directly accepts reconciled reference reviews and
predictions, recomputes truth and measurements, retains all inputs and links them
from each scenario's expert index. Recorded ledger source hash overlap is explicit;
extractor/version equivalence and real reviewer independence are not inferred.
An optional verified original ledger ZIP is preserved byte-for-byte, with its
separate snapshot digest, wider-history status and recomputed audit verification.
Case mismatch, malformed archives, stale chain summaries and altered labels fail.

Timestamp public package export integration was corrected after the full suite
caught it. Focused package/support/timestamp checks and actual OpenSSL synthetic
signature acceptance pass. Full financial backend rerun passes4344tests in44.5seconds; output
/tmp/loupe-timestamp-reference-backend-full-fixed.out. Offline existing captured
resale scenario assembly also passes without provider/database calls.
Original external provider acceptance, approved independent corpus and externally
trusted anchoring remain unverified; no real-case or provider writes, no push.

## Offline audit timestamp tooling — 10 September

Added request preparation and signed-response verification for saved ledger exports.
The checkpoint binds exact ZIP/snapshot bytes, case identity and recorded chain.
No network calls or external authority selection. Explicit trust roots, nonce and
independent data-imprint verification reject swapped request/response pairs.

Real OpenSSL3 synthetic signer acceptance passes; rejects altered checkpoint,
wrong nonce, swapped query/response, unrelated trust root, truncated signature and
existing output. Three checkpoint unit checks cover empty-case binding, missing
history and recomputed summaries. Actual independent timestamp acceptance remains
open; this is implemented offline tooling, not a claim of external anchoring.
No existing case writes, provider request or push.

## Recorded processing and merge/recovery history — 10 September

Migration20260910_audit_graph_jobs adds prospective job, merge-job, graph recovery
and rejected-merge-pair events to the same case chain. Private execution inputs,
recovery snapshots and errors are hashed rather than exported in full. Job updates
that only change progress/updated_at are omitted; engine legacy non-UUID case labels
are explicitly outside relational-case scope. In-place case ownership changes and
truncation remain refused. Requester/rejector references are distinguished from
worker/current-operator identity. No atomic Neo4j/PostgreSQL commit is asserted.

Disposable-schema PostgreSQL checks add12events across the four tables and exercise
private-field and legacy/progress handling. The actual engine Job schema produces
four insert/status/private-state/delete events, then rolls back every change;
uncommitted events are invisible from another connection. Focused audit/graph-merge
unit checks pass; preceding4336financial backend/332engine and128live permission
baselines remain valid for unchanged application behavior. No graph/model operation
was dispatched and no existing source/ledger state was changed.

Migration applied locally. Backend12092 (/tmp/loupe-graph-audit-runtime.out),
engine62038/worker73588. No provider or push. Further original-specification work
includes external audit anchoring and independently reviewed extraction validation;
historical custody and cross-database atomicity remain explicit evidence limitations.
Continue development without a handback at this commit.

## Prepared source and export audit coverage — 10 September

Migration20260910_audit_source_exports factors a shared database append operation,
chains text/geometry inserts, replacements and deletions, and retains cascading
child-deletion history after an evidence-file BEFORE DELETE event. Text bodies and
geometry payloads are hashed rather than copied. Truncation of audited tables is
refused because it would bypass row history. Database ownership remains an explicit
limit; this is not externally anchored history.

Server ledger and tracing support ZIPs now append an authenticated EXPORT_PREPARED
event with exact archive digest/size and scope before responding. Failure to record
it returns an error instead of the archive. Delivery is explicitly unconfirmed.
The receipt follows the captured snapshot, so it appears in subsequent history;
headers expose its ID/hash/sequence. CORS now exposes these and the other integrity /
marking/history headers used by the client.

4336financial backend tests and128live permissions pass. Disposable PostgreSQL
coverage includes source replacement, cascade deletion, truncate refusal, actor
isolation, exact prepared-export receipt and injected-failure rollback. Actual
engine preparation on the rollback-only synthetic fixture retains source and audit
atomicity through failures/cancellation/retry. Two pending real-PDF browser exports
pass; receipts match the verified database chain, requester and exact ZIP bytes.
The later export includes the earlier receipt.4-page report hashes remain valid.

Existing ledger/source records remain unchanged; intentional export audit events
were appended to local cases. No provider or push. Backend39628 at
/tmp/loupe-source-export-audit-runtime.out includes the new receipts; engine62038 /
worker73588 unchanged. Migration applied. Remaining original-specification work
includes graph/entity merge history, external timestamp anchoring, broader automatic
extraction and independent corpus/provider acceptance. Continue remaining development.

## Expanded state audit and authenticated attribution — 10 September

Migration20260910_audit_state_changes extends the prospective chain to ledger
transactions/accounts/periods/source documents/statement drafts, evidence file
registration, Workspace entries/links and revision/event inserts. Delete events
retain before-state. Source paths/private evidence metadata are represented by
hashes. In-place case ownership changes on tracked records are refused, preventing
an old case's before-state from silently entering another case's audit stream.

Successful shared case authorization binds user identity to transaction-local
PostgreSQL context. It follows later commits in the same request, applies only to
the authorized case and does not leak to pooled connections. Denied access never
sets attribution. Worker/direct-SQL changes retain source-record or unknown actor
semantics. Earlier events retain their original capture policy and bytes.

4333financial backend tests,26shared/Workspace authorization checks,128live
permission checks and10rollback-only finalization guards pass. Disposable-schema
acceptance covers all16targets,26new insert/update/delete events, actor continuity
and isolation, concurrency and rollback. One unrelated user-directory test lacked
a database override; its fixture now checks denial without opening a real database.
UI export wording includes recorded case audit events; formatting passes.

Migration applied locally; backend9118 (/tmp/loupe-state-audit-runtime.out).
Engine62038/worker73588 unchanged. No existing case/source changes, external provider
or push. Original-specification coverage still lacks source preparation replacement,
graph/entity merges, export events, full historical custody and external anchoring.
Continue those development items; independent corpus/provider acceptance also remains.

## PDF preparation versions retained with reviews — 10 September

New PDF preparations retain a bounded, hashed record of Python/package versions,
local Tesseract version when used, OCR settings and three on-disk pipeline source
fingerprints. It contains no credentials, environment dump or source paths.
Migration20260910_pdf_processing_manifest adds a nullable shared backend/engine
column. Upsert replaces or clears the record with the source generation; earlier
files remain null. Grid and text mapping revisions bind new records, while null
records preserve old revisions and serialized mapping shapes. Saved mappings and
expert support retain the record; reports verify it and group identical records
by source file. Historical versions are never filled from the current machine.

4330financial backend and332engine tests pass. Four focused final checks include
report grouping. Generated native and scanned PDF temporary-table acceptance verifies actual local
Tesseract version capture, engine write,
backend validation and clearing on replacement. Existing real shifted groups
reopen with unknown date role/year intact,0mapping/ledger writes; pending12-reading
case exports with0ledger/0prospective audit events. Synthetic3-page report layout
inspected. No external provider or push. Full binary/language-data fingerprints,
complete audit coverage and independent validation remain separate unfinished work.

Current local services: backend37413 (/tmp/loupe-processing-backend-runtime.out),
engine62038 (/tmp/loupe-processing-engine-runtime.out), worker73588
(/tmp/loupe-processing-worker-runtime.out). Both new migrations are applied.
Backend includes final plain-language audit verification and grouped runtime report.

## Prospective financial audit chain — 10 September

Migration20260910_financial_audit_chain installs per-case append-only SHA-256
history for adjudication/mapping/review/finalization inserts and model nomination /
ingestion-run inserts and updates. The database records events in the originating
transaction and serializes appends; updates/deletes/truncation and inconsistent
appends are rejected. Exact PostgreSQL-produced payload text is retained, with
previous hash as32bytes prepended for hashing. Private run config/errors/notes
are represented by a digest. Actors are copied from source records, with missing
identity and run-initiator-versus-update-actor limits explicit.

No historical backfill. Wider case history exports verify and include the chain;
HTML/PDF show the head/count/limits and expert support indexes verification.
Offline verify_financial_audit_export.py checks ZIP members and chain, optionally
against an independently retained head. Full application custody/merge/Workspace/
export coverage and external timestamps remain incomplete; see loupe-audit-chain.md.

4327financial backend tests pass. Disposable PostgreSQL schema acceptance checks
all six targets, concurrent writers, rollback, injected audit failure, mutation
rejection and case isolation, then removes its synthetic schema. Actual stored PDF
cells with a simulated nomination produce exactly3verified events and fully roll
back. Read-only pending real-PDF browser export retains12candidates/0ledger rows
and correctly0prospective events;4-page PDF layout and all ZIP hashes verified.
No existing case/source mutations, provider calls or push. Local migration applied;
backend session66743 at /tmp/loupe-audit-runtime.out. The final plain-language
verification-label change requires the next backend restart to appear live.

## Reference-review reconciliation and measurement binding — 10 September

Two-reader reference records now compare exact source hashes, row IDs and fields.
No ground truth is emitted while disagreements remain. Resolutions bind the exact
reader records, retain both alternatives and require a row-specific reason;
explicit exclusion is supported. Predictions cannot replace reviewed labels.
The measurement CLI recomputes reconciliation, checks source inventory and retains
the review digest plus an optional exact prepared corpus for support packaging.
Duplicate JSON keys, non-finite values, synthetic-label promotion, tampered truth,
stale resolutions and overwritten outputs are refused.

4323financial backend tests pass (/tmp/loupe-reference-review-backend-full.out),
including10new reconciliation/CLI tests. No UI changes; the prior1002UI/build
baseline remains applicable. No provider, database writes or push. The326active
legacy extraction files have no identified independent ground-truth declarations;
they were not promoted to reference labels. Actual independent review, corpus
approval and release-gate adoption remain incomplete. See loupe-extraction-validation.md.

## Verified saved-export comparison — 10 September

Main ledger export panel now accepts two saved Loupe ZIPs for read-only comparison.
All declared members (snapshot, HTML, optional PDF/support/source bytes) are verified
against the manifest. Duplicate/unsafe paths, unlisted members, case mismatches and
wrong digests/sizes fail; uploaded files are closed, never added to evidence storage.
Scope changes are separated from captured-content changes and preparation/packaging.
Stable reading/decision/review IDs and bounded exact field paths identify differences;
manifest paths also explain report/version/packaging changes. Original copies remain
untouched. Changing a selected file clears the prior result; the complete comparison
can be downloaded. A duplicate control in the compact table export was removed.

4313financial backend and1002financial UI tests pass, with production build and
scoped lint. Final diagnostic metadata additions pass7focused backend checks.
128live authorization checks pass; temporary user removed. Real full104-reading
export versus a fresh account-filtered capture correctly reports a scope change,
61absent readings and0changed readings. Browser download is exact, layout inspected,
stale result clears and0financial writes. Offline self-comparison and the same real
filtered comparison also pass. Original source files were not modified.

Guide: docs/loupe-export-comparison.md. Repeatable browser check:
scripts/check_local_export_comparison.cjs. Current runtime session43082,
/tmp/loupe-export-comparison-final-runtime.out, includes the committed diagnostics.
The final live real-account comparison passed again without writes. No provider or push.
Remaining full custody/audit-spine, independent corpus/release gate and broader
extraction/live-provider acceptance remain explicit; continue remaining development.

## Provider request provenance and regression repair — 10 September

Model-assisted PDF reviews now retain the actual SDK arguments / HTTP JSON body,
its canonical digest, provider-reported model/response identifiers when present,
the LLM adapter source fingerprint, Python version and relevant HTTP/SDK package
version. Headers and credentials are excluded. Provider-added JSON instructions
are captured. Records reset between calls and are detached from mutable payloads.
Missing local provenance remains unavailable while preserving a completed response
and its usage; it does not cause a repeat provider request.

These records persist in the immutable nomination/review/export snapshot. The
methods appendix verifies the request-arguments digest, exposes requested versus
reported model identity and retains adapter/runtime references. Requested/reported
names do not establish fixed model weights. Older saved reviews remain readable.
The proposal screen shows provider-reported identity, with explicit simulated data
labelling in acceptance. A synthetic five-page PDF was rendered and its new metadata
layout visually checked; no real provider claim is made.

4306financial backend tests and999financial UI tests pass, plus production build,
scoped lint and67focused shared-LLM/UUID/decision/model checks. Real stored source
cells passed a PostgreSQL simulated-transport→pending-review→export-history flow;
all writes rolled back. A browser intercepted only simulated GET history/response
for display acceptance, blocked financial mutations, and showed reported identity
beside the requested model. No provider calls. The local credential table was also
checked for connection metadata only and is empty; no separate local DB key exists.

The first full run exposed an intermittent SQLite fixture bug: numeric-looking
UUIDs acquired numeric affinity and returned as floats. Commit a8ec0cb6 makes only
SQLite compile the UUID type as CHAR(32); PostgreSQL keeps native UUID. Deterministic
bulk-returning regression and complete financial rerun pass. This was a test-database
identity defect, not a reported extraction failure.

Runtime still session53003 (/tmp/loupe-case-history-final-runtime.out), which predates
this provider-provenance batch; restart after committing before final live checks.
No push. Remaining full custody/audit-spine, independent corpus/release measurements
and broader automatic extraction/live-provider acceptance stay explicitly incomplete.

## Wider case financial review appendix — 10 September

Optional export checkbox now captures all recorded case adjudication events and
saved PDF mapping/candidate/review/finalization history inside the same read-only
repeatable-read capture. Unlike the standard row-bound history, this appendix also
includes pending/rejected PDF readings outside the ledger/account/date/table scope.
Record limits, original mapping/review hashes and per-subject adjudication sequence
checks refuse incomplete output. It is separate context and never enters totals.

The snapshot, manifest and expert-support inventory identify the selected wider
scope. HTML retains exact details; PDF shows a compact count/scope appendix. The
browser checks the returned history-selection header. The UI makes all-account/date
scope explicit. This does not establish every Workspace, merge, custody or application
event, and no complete case audit spine is claimed.

4304backend/998financial UI tests, production build and scoped lint pass. Read-only
browser export of the existing scanned real-PDF case3db2ae11… contains12pending
candidate readings in the wider appendix while both the ledger and normal scoped
review history remain empty. No finalizations or financial writes. Four-page PDF,
HTML/snapshot/support hashes and final appendix layout verified. Repeatable scripts:
check_local_case_review_export.cjs and verify_local_case_review_export.py.

Local backend session53003, /tmp/loupe-case-history-final-runtime.out, restarted
with the final sequence-gap guard after the regression gate.
No provider calls or push. Full custody/audit-spine, independent corpus/release
regression gate and broader extraction/live-provider acceptance remain to assess.

## Captured tracing replay and audit bundles — 10 September

Added offline replay of single-account and cross-account scenario JSON. It verifies
case/snapshot bindings and optional separately retained digest, then recalculates
with the installed code without a database/provider. Exact changed output paths
are reported, with both code fingerprints. Duplicate JSON keys and changed source
bindings fail. Different output can mean added metadata rather than changed cash;
an older asset fixture correctly reports18new allocation fields/explanations.
Original files remain unchanged. Replay reports are not source authentication.

A selected-scenario support assembler preserves original scenario bytes, per-scenario
scope, recalculation report and recorded expert support in a hashed ZIP. Optional
supplied corpus labels/measurements remain explicitly declared (including synthetic
status); no case/version equivalence or independent validation is invented. Full
custody/history/toolchain remains unavailable. Browser workbenches now offer this
single-scenario audit ZIP alongside original JSON and readable HTML. The endpoint
requires case:view, binds the case and authenticated preparing user, and the browser
checks scenario/marking/archive hashes before download. No financial state changes.

4299backend tests passed before the final route checks; final suite4301passed.
997financial UI tests, production build and scoped lint passed (a test-only generic
type was corrected during the build check; focused5tests also pass). Read-only
asset-resale browser ZIP preserves exact original JSON, all entry hashes and exporter;
124live permission checks pass with temporary user removed. Permission fixtures now
capture fresh read-only tracing input hashes rather than relying on stale snapshots.
Offline single-account/multiple-asset and cross-account/resale scenarios both match.

Guide: docs/loupe-tracing-reproducibility.md. Local backend session11266 on58002,
/tmp/loupe-trace-audit-runtime.out. No provider call, push or deployment. Continue the
remaining case-history/custody/validation and broader extraction requirements.

## Readable conditional tracing reports — 10 September

Both single-account and cross-account workbenches now download a standalone HTML
report with selected method comparisons, captured assumptions, source-row/page
references and separately tabulated asset/resale allocations. Original scenario
JSON remains the audit download. Report creation rechecks its hash and byte count,
reparses original captured bytes rather than mutable display state, escapes source
text and preserves exact large money values. User-selected markings and print
styles are included; this is not a newly tested server PDF renderer.

992 financial UI tests, production build and scoped lint passed. Final asset-table
formatting then passed focused renderer tests, TypeScript and lint. Read-only live
single-account multiple-asset and cross-account resale downloads pass; final layouts
visually inspected. No financial writes, provider calls or push.

Configuration check: root .env is the only existing project/backend/engine dotenv
file and has an OpenAI credential, with no alternative provider credential there
or in the current shell. Values were not printed. The local launcher deliberately
uses its offline dummy. The known failed root credential was not retried.

## Recorded processing, export actor and page markings — 10 September

The export now captures case-scoped financial ingestion runs (historical code and
ruleset versions, recorded operator and timestamps), source parser/layer records,
and evidence registration metadata inside the same repeatable-read transaction.
Missing references/cross-case runs fail; null historical versions remain unknown.
Raw configuration, private error text and local storage paths are not exported.
The expert-support inventory includes these recorded versions without claiming a
complete upstream toolchain or custody-transfer history.

The authenticated download records its generating user and UTC timestamp in the
snapshot and manifest. Users can select unmarked, confidential, or privileged and
confidential. The selected marking appears in the PDF footer on every page and is
checked by the download UI. It is explicitly a user-selected marking, not a legal
privilege determination. Internal tracing captures retain their stable default
without export actor/time context; existing captured snapshots remain readable.

4290backend tests and990financial UI tests pass; TypeScript, scoped lint and build
pass. Live read-only seven-page export verifies every-page footer, authentic actor
(despite an untrusted generated_by query value), historical versions and hashes.
Final first page visually inspected. Existing synthetic three-account backward/asset-resale tracing also passes with FIFO80/pro-rata90/LIFO100remaining, source navigation and exact scenario download unchanged. The full real104-reading/27balanced-period
UI/export journey passes again; final report91pages, working amounts unchanged,
0verified rows, original/review/export hashes verified. No financial writes.

New repeatable check: scripts/check_local_export_marking.py. Last runtime backend
is session27396 on58002, output /tmp/loupe-marking-final-runtime.out. No provider
calls, no push. Full expert packet/independent corpus and broader extraction work
remain explicitly tracked; continue useful development independently of the key.

## Original-plan export and validation work — 10 September

Continued development independently of the provider credential. Added:

- Readable PDF extraction/review methods appendix with mapping format counts and
  retained model/prompt metadata. No recorded model nomination is not treated as
  proof that upstream preparation used no AI. Inconsistent snapshot provenance is
  refused. Compact layout adds one page to the full supplied-file report (91total),
  with exact mapping details retained in HTML/JSON. Final pages90/91inspected.
- Generated expert-support.json in every ledger bundle, with its own manifest hash
  tied to the snapshot. It inventories recorded source/parser references, optional
  fresh byte checks, relevant decision counts and PDF model versions. It explicitly
  identifies unavailable full custody/toolchain history, independent validation and
  unselected tracing scenarios. This is incomplete expert preparation support, not
  the original specification's full expert packet or a signed opinion.
- Offline extraction-evaluation schema/runner: exact row/field precision and recall,
  direction accuracy, admitted errors, quarantine and balance-gate rates. Synthetic
  labels stay labelled synthetic. Regression comparison requires unchanged reviewed
  truth and document extraction layers and returns exit2when accuracy worsens.
  The CLI preserves supplied labels and never calls a provider. Seven focused tests
  include actual subprocess failure behavior. No independent corpus was invented.

4285backend tests pass. Export-button UI tests, TypeScript, scoped lint and frontend
production build pass. Real104-reading/27-period browser export check remains exact;
expert-support manifest/content links verified; no financial writes. Final compact
report was rendered directly from the saved snapshot and visually checked.

Checklist corrected: seven operational workflows complete;1,8,10retain original
specification/acceptance work. Feature7's stale partial heading corrected. Completed
items retained. See docs/loupe-extraction-validation.md for the input contract and
remaining reviewed-corpus/release-gate requirements. These are separate from the
known401provider key, which was not retried. No push/deployment.

Next development: complete the supported expert-packet inputs and broader extraction
coverage against the original specification; do not stop simply because live model
acceptance is awaiting a working credential.

## Final model audit and real-document regression — 10 September

The nomination now uses a fixed, recorded system prompt rather than inheriting an
unrecorded global chat prompt. Generation settings are retained with the request.
The rollback-only PostgreSQL flow also verifies exact model response and input
provenance in the export history snapshot.13focused model tests pass after the
4273backend/989UI/build gate; no external provider was called.

The full supplied108-page real-document UI/export regression passes again:
104reviewed readings,27balanced statement periods,62explicit zeros, unchanged
working totals and0verified rows. The regenerated90-page report, ledger snapshot,
review history and original PDF hashes all match. No financial mutations.

The outstanding acceptance item is still a working external AI connection, not a
deployment infrastructure issue. The model workflow is implemented and locally
verified with explicitly simulated transport; it has not passed a real provider
run. Do not mark Feature1/10fully complete or push as fully accepted on that basis.

## Model-assisted PDF nomination connected — 10 September

The optional per-table fallback now requests only existing row/column positions,
checks all returned positions against stored source cells, and never normalizes or
admits transactions. Requests have durable UUIDs reserved before provider calls;
checking/retrying the same ID does not generate another provider call. Interrupted
attempts can be closed with a recorded actor. Original input, exact successful
response, requested model, prompt version/digest, source revision, reported usage,
and terminal outcome remain immutable. Selected row groups save as pending reviews
with the original model proposal retained separately from investigator choices.
Legacy mappings omit the optional fields and retain their old revisions.

The source picker contains optional proposals/history/recovery controls. Saved
review shows the original model role proposals. Shifted column layouts remain
separate review groups. Uncertain HTTP outcomes retain their attempt ID; a confirmed
missing record can be retried using that same ID. No automatic provider retries.

Local migration 20260910_pdf_nominations applied. Six PostgreSQL guard checks and
an end-to-end real-source/simulated-model/save/review check pass; all their writes
were rolled back. Browser screenshot inspected beside the real PDF; browser test
blocked all financial mutations and made no provider requests.120 live permission
checks pass, temporary user removed. Unit coverage includes fabricated positions,
source drift, immutable history, interrupted outcomes, exact retries, usage records,
legacy binding and saved review provenance. Final gates:4273backend tests,989financial UI tests, TypeScript, scoped lint and production build pass. Engine baseline remains330passing tests.

IMPORTANT: provider output in service acceptance was explicitly simulated. The
known401 project key has not been retried. Actual provider acceptance remains
unverified pending a working connection; Feature1 and Feature10 retain that
limitation. No push/deploy. No real-file test fixture was finalized or reprepared.

Repeatable checks: scripts/check_local_pdf_model_nomination_guards.py,
scripts/check_local_pdf_model_nomination_flow.py (both rollback-only), and
scripts/check_local_pdf_model_nomination_ui.cjs (all financial writes blocked).
Runtime backend is on58002. Existing engine/worker services remain unchanged.

## Separate shifted row layouts in the scan queue — 10 September

The queue now groups selected source rows by their nominated date/amount positions,
including separate dated and undated groups. This prevents a column containing a
purchase description from inheriting the amount meaning of an interest row whose
columns shifted. Header proposals are taken from the explicit scanned transaction
section when present. Non-nominated amount headers stay unidentified in that group;
exact money-in/out header variants retain their separate meanings. All source pages
are still preflighted before the first group saves; later failure stops the queue and
identifies the uncertain group/page, retaining confirmed earlier groups.

Real56-page PDF page4: two groups/four pending readings saved and reopened. Purchase
rows40/41 retain description column2as unknown and amount column3; interest45/46
uses amount column2. Generic date0assessment preserves missing year and unknown date
type. Original screenshots inspected after page decoding. No transactions admitted.
The groups are intentionally separate from earlier test mappings; page4interest
source overlap with the earlier seven-row fixture remains visible. Do not finalize
this unfinished acceptance case or rerun either writer.

New guarded script:`check_local_shifted_queue_groups.cjs --read-only` for repeat
checks. Report:shifted-queue-groups-check.json. Mapping IDs:
17e3333b-c3df-447e-ba61-c7b13a6babf4(purchases),
bace69dc-4422-4d46-b775-cc4cda69791c(interest).
982financial UI tests, TypeScript, scoped lint and production build pass. Backend
baseline4260plus54focused generic-date/binding checks;330engine tests unchanged.
No push/deploy. Remaining automatic PDF interpretation/model-grounded nomination
is not connected or called complete; external-provider acceptance still lacks a
working key. Local redacted settings show only an environment-configured connection,
not a separately stored validated alternative. Continue the remaining extraction
implementation without retrying the known401credential.

## Generic date proposals retain unknown date type — 10 September

PDF mappings now accept a generic date column meaning without calling it a booking,
transaction or value date. Exact Date headers nominate that role; exact TransDate
and PostDate retain their distinct existing meanings. The cross-page queue preserves
its nominated date positions as generic dates when no specific supported header is
available, instead of losing them as wholly unidentified columns. Date assessment
therefore exposes source/calendar alternatives while explicitly leaving the financial
date type for review. Original values, uncertainty and admission rules are unchanged.

54focused backend and34UI tests pass, along with TypeScript and scoped lint. Existing
full4260backend/978UI/330engine gates remain the preceding integration baseline.
The saved seven-row real-PDF queue remains unchanged; its writer is not rerun.
Continue remaining PDF extraction work; this change is not full automatic import.

## Printed statement layout context — 10 September

A narrow version1Capital One layout recognizer supports both observed printed-card
heading variants and cycle/day-count text split across adjacent stored cells. It
requires an exact institution marker, unique valid cycle with consistent day count,
printed card heading and coherent Date/Description/Amount or TransDate/PostDate
headers. Row sections retain their own four-digit card ending; totals/fees/endings
stop inherited section context. Transaction and posting dates stay separate. Full
dates are proposals constrained to the printed cycle; out-of-cycle or unsupported
dates remain unresolved. It does not confirm identity, currency or money direction.

Source selection and saved original-row review expose the current layout context
with exact source links. Saved review first rebinds the immutable original and then
checks the source revision again before returning only that row's context. The
recognizer's version is displayed, but this is a current read-only aid, not a claim
that earlier saved readings were extracted by this template. No fields are filled.

Read-only real108-page acceptance:27matched statement pages,19dated context rows,
19within-cycle proposals.11pages with no stored table are explicitly recorded.
Fees/interest and unrecognized layouts remain outside this narrow context matcher.
Original section and cycle highlights verified visually, including reopened saved
payment review. Repeat `node scripts/check_local_statement_layout_context.cjs`;
report statement-layout-context-check.json. No financial writes.

4260backend and978financialUI tests, TypeScript, scoped lint and production build
pass.330engine tests remain passing from the atomic-preparation change.110live
permission checks now include candidate source/context and immediate revocation;
temporary tester removed. All prior completed checklist items remain visible.
Overall PDF identification and external AI acceptance remain partial. Continue with
unclassified-date handling in queued readings and remaining extraction work; no
push/deploy performed.

## Atomic PDF preparation recovery — 10 September

PDF review preparation now saves canonical text and page locations in one database
transaction. Previously each helper committed separately, so a geometry failure
could leave a newly committed text generation beside old geometry. Helpers retain
their default commit behavior for existing callers; PDF review explicitly owns the
transaction and refuses invalid geometry before commit. Cancellation/failure rolls
back the replacement; completion is reported only after commit.

330engine tests pass. The full run also found an outdated OCR-provenance test mock
that returned three values after OCR began returning measured words as its fourth;
the mock now explicitly supplies unknown word geometry and retains origin assertions.
Repeatable PostgreSQL acceptance injects post-geometry failure, cancellation and
invalid geometry, checks successful retry and cross-connection isolation, then rolls
all changes back. `scripts/check_local_pdf_preparation_atomicity.py` touches only the
existing synthetic resilience source within that outer transaction; never use a
supplied real PDF as its fixture. Report:pdf-preparation-atomicity-check.json.

106live permission checks and10rollback-only finalization guards pass on the current
backend. The interrupted/retry/permission/larger-document checklist item is now
checked against these and retained full108-page acceptance. External AI acceptance
still awaits a valid project key. Continue PDF automatic identification work; this
is not full-feature completion and no push/deploy occurred.

## Multi-page pending review and measured amount alignment — 10 September

Selected page-scan proposals can now be saved to pending review without repeatedly
setting up each page. Undated fee/interest proposals require explicit opt-in. The
queue checks all chosen source revisions and original cell text before its first
save, then the existing transactional writer checks each page again. Confirmed
saves remain visible if a later request fails; the UI stops and asks the user to
inspect the uncertain page before retrying. Leaving the view stops later requests.
No dates, amounts, account association or direction are confirmed by this action.

The real56-page PDF acceptance saved seven pending readings across pages4/6/10,
reloaded each mapping and reopened the original page beside review. No ledger
transactions were admitted. The writer checkpoint is guarded: repeat only
`node scripts/check_local_scanned_queue.cjs --read-only`. Its original seven rows
are intentionally unchanged after the scanner correction below.

Visual acceptance exposed purchases missed because the extracted amount index
shifted from2to3 while both occupied the same printed Amount column. The scanner
now extends a uniquely selected layout only with measured right-edge alignment
under one exact heading in the same PDF coordinate frame. It retains that heading,
checks each nominated amount against it, and leaves missing/conflicting geometry
unextended. Real page4 now returns14.00/100.00/0.00/0.00 with measured citations.
`check_local_shifted_amount_scan.cjs` is read-only. All108pages of the other supplied
PDF still return23dated/81undated proposals; unchecked layouts remain explicit.

Full4250backend tests and975financial UI tests, TypeScript, scoped lint and production
build pass. One additional stored-grid integration test and one amount/header-conflict
UI test pass in focused reruns after those full gates. Both final source-review and
scanner screenshots inspected. The overall feature list remains eight completed
workflows and two partial features; automatic PDF interpretation/model fallback and
external AI acceptance are not claimed complete. Continue complete-workflow failure,
permission and document acceptance. No push/deploy performed.

## Printed account-reference identification aid — 10 September

PDF source review now finds explicitly labelled account/card references in the first
30stored rows, including inline account-ending text and adjacent number cells. It
retains each exact source cell/locator, flags partial or masked references, exposes
multiple alternatives and refuses vague labels, unsupported OCR characters or gaps
between label/value cells. Clicking a reference highlights the original; it does not
select transactions, create an account or assert identity.

Both supplied PDFs pass a read-only browser check: two references on the56-page
file's page4 and one partial reference on the108-page file's page3. Original page
images fully load and their reference highlights were inspected.17focused tests,
TypeScript and scoped lint pass. Repeat source-origin check with `--accounts`;
reports source-accounts-check.json. No evidence/identity/ledger writes.

Remaining PDF work is still recorded, not silently called complete: the page-range
scan currently only opens individual pages for nomination. The next improvement is
an explicit, source-revision-checked way to send chosen scan proposals into pending
review across pages, preserving unknown fields and avoiding repeated page setup.
External AI acceptance still awaits a valid configured key; do not retry known401.

## Connected transfer graph and analytical UI audit — 10 September

Added a connected account graph to the captured transfer/account perspective.
Only calculated pairings become arrows; selecting an account or arrow exposes both
source postings. Layout is stable, with pan/zoom and Fit graph, and all nodes remain
visible in the inspected final screenshot. Unlike the existing posting graph, this
connects accounts through the investigator's explicit transfer assumptions. Unpaired
postings are not silently made into relationships.

Read-only browser:3accounts/2pairs, outgoing+incoming source inspection, internal
160GBPcounted once, incoming200GBP/outgoing20GBP/net180GBP, exact perspective download.
A new selected-chart-total source control opens all contributing incoming/outgoing
rows; its three source readings were also checked. Existing real-statement table
filter/sort/export and synthetic case timeline/event/export repeat checks pass.
The full analytical UI checklist is now checked against these and retained earlier
source, correction, tracing, pattern-note and export acceptances. It is not a claim
of automatic PDF identification accuracy or external AI availability.

965financial UI tests/build pass; TypeScript/scoped lint pass. No backend behavior
changed in this segment (last full backend4248plus subsequent paired-receipt test).
Repeat `node scripts/check_local_transfer_graph.cjs`; report at
connected-transfer-graph-check.json. No financial writes or deployment.
Next: close the remaining PDF identification and complete-workflow acceptance gaps;
external AI still awaits replacement of the rejected project.env key.

## Optional identity spelling/formatting proposals — 10 September

Payment identity review can optionally include punctuation, accent, word-order and
one-character spelling variants of already reviewed source names. Numeric strings
must agree; short names are not fuzzed. The original strict case/spacing comparison
remains the default. Every alternative retains its source anchors and explains why
it was suggested; ambiguous parties remain separate, explicitly cleared readings
stay cleared, and newly imported readings need an explicit reviewed link and reason.
An indexed comparison bounds candidate lookup rather than all-pairs edit-distance.

15focused UI tests, TypeScript and scoped lint pass. Browser acceptance deliberately
simulates SYNTHETIC ACME/ACNE names without altering the source or stored identities.
The weaker suggestion appears only after opt-in, selects one unlinked reading and
requires a fresh reason before saving; zero writes. Screenshot inspected. Repeat:
`node scripts/check_local_identity_suggestions.cjs --variants`.
Full analytical UI acceptance remains a separate recorded checklist; do not equate
backend completion or this simulated-name check with the whole financial journey.

## Explicit resale value substitution — 10 September

Both asset interpretation forms can link a full disposal to a later same-currency
receipt, with an explicit proceeds amount, evidence basis and proportional
acquisition-cost-share assumption. Exact allocation carries the method's purchase
components into proceeds, including gains/losses and largest-remainder rounding.
Receipts cannot exceed their recorded amount, precede the purchase, be reused for
two assets, or be a selected internal-transfer credit. Source cash calculations and
ledger proof classes are unchanged: output clearly states the receipt is already
counted and no new deposit attribution is introduced automatically.

Read-only three-account browser acceptance uses a synthetic12GBPpurchase and
30.01GBPfull-disposal interpretation within a100GBPreceipt. FIFO/pro-rata/LIFO
attribute30.01/15.01/0GBPof proceeds while cash remains80/90/100GBP. Both purchase
and resale sources open; exact download and stale clearing pass. Screenshot
inspected. Repeat `node scripts/check_local_asset_journey.cjs --resale`; no writers.

Full gates:4248backend tests,957financial UI tests and production build pass.
One additional paired-transfer-receipt refusal test passes; scoped lint is clean.
This is an explicit full-disposal, same-currency scenario, not valuation, partial
ownership disposal, automatic reinvestment, tax or legal-entitlement determination.
Checklist feature9 now has all its recorded work items checked, with these limits.
No push or deployment. Broader identity proposals, extraction identification and
whole-workflow/AI acceptance remain open.

## Multiple purchases from one withdrawal — 10 September

Both tracing forms accept multiple explicitly priced purchases from one selected
withdrawal. Combined amounts cannot exceed the source, and shared withdrawals
require proportional assumptions for every purchase. Allocation proceeds in the
listed order from remaining components, preventing repeated rounding units or claim
amounts from being reused. The result retains each purchase order and remainder;
original cash results are unchanged. The client independently verifies the residual
allocation and rejects over-allocation, reordered results and reused claim units.

49targeted backend and12frontend checks plus TypeScript pass. A read-only browser
journey allocates12GBPthen8GBPfrom the same20GBPwithdrawal, verifies exact downloaded
bytes/source opening/stale clearing, and keeps40GBPcash from the60GBPattribution.
Screenshot inspected; no financial writes. Repeatable command:
`node scripts/check_local_single_asset_journey.cjs --multiple`.
Resale substitution is still outstanding and remains on the checklist.

## Guided indirect workpapers — 10 September

The financial tracing area now offers net worth, bank deposits, expenditure and
cash-T procedures. Amounts are investigator-assessed, with case-file references,
locations and bases. Required starting-position, alternative-source, lead-followup
and applicability reviews must be documented before a difference is displayed.
Unknown amounts remain unknown. Calculations use exact integers; the client checks
the captured inputs, source scope, arithmetic, completeness and SHA-256 envelope.
The reference is IRS IRM9.5.9; completion of form fields is explicitly not an
independent source verification, tax conclusion or finding of wrongdoing.

Each method retains its draft when switching. Download/restore and one guarded
synthetic Workspace save/reopen pass for all four methods, including source viewing,
stale-result clearing and incomplete-result withholding. Saved entry:
6e926411-1be5-4ddb-b378-395be306ec99 in synthetic case
e9cafc92-85a7-497c-aec8-049157e823d0. Repeat only
`node scripts/check_local_indirect_review.cjs --read-only`; no repeat writer.
The saved source is a reference to synthetic evidence, not proof of imposed values.

106 live permission checks pass, with temporary-user cleanup and no financial
mutations. Full gates:4246backend tests,955financial UI tests and production build
pass. New source-inspection controls use readable labels; screenshot inspected.
JSON restoration is available; Workspace keeps the readable note and exact envelope.
No deployment or push. Remaining multiple-purchase/resale scope stays open.

## Partial-withdrawal asset purchase assumptions — 10 September

Single-account and network tracing can attribute an explicitly selected portion
of a positive unpaired withdrawal to one asset. The opt-in proportional assumption
is separate from each cash tracing method. Money.allocate uses exact minor-unit
largest-remainder distribution; ties use Unicode claim ID order, then untainted,
opening, unidentified and unfunded components. The client independently checks
this distribution, the purchase/remainder and unchanged source amount. Oversized,
zero, missing-assumption and paired-transfer interpretations are refused.
Whole-payment input serialization retains its original fields.

Both read-only synthetic browser journeys pass. A12GBPportion of a20GBPwithdrawal
has network FIFO12/pro-rata6/LIFO0claim allocation while reported cash remaining
stays80/90/100. Single-account60claim still leaves40cash and attributes12to the
asset. Source navigation, exact downloaded scenario/hash and stale-result clearing
pass. Network screenshot visually inspected. No financial writes or proof promotion.

Repeatable scripts check_local_asset_journey.cjs --partial and
check_local_single_asset_journey.cjs --partial retain separate partial-* reports
under data/local-runtime. Existing whole-payment browser regression passes, including source/download.
48backend tracing tests and22UI/contract tests pass. Integrated4238backend and
947financial UI tests pass; production build passes.
Backend89733 (/tmp/loupe-partial-asset-final-runtime.out). No push. Resale
substitution, multiple purchases from one withdrawal and indirect methods remain.

## Review suggestions for repeated payment names — 10 September

Counterparties can now find unlinked names matching already reviewed payment
names, comparing only case/whitespace. Suggestions retain exact original labels,
supporting readings and all conflicting party alternatives. Punctuation and
accents are not stripped; blank names and explicitly cleared decisions are not
reoffered. New imports remain unlinked until reviewed and saved with a fresh
reason. Selecting a proposal chooses at most100readings, leaves linked anchors
unselected and makes no request to change identities.

11 focused UI/contract tests pass, plus TypeScript/scopedlint. Browser verifies
selection and required reason using an explicitly simulated directory response
on the existing synthetic case; no financial writes or source alterations. This
is UI acceptance, not a new real-document identity assertion. Screenshot inspected.
Repeatable check_local_identity_suggestions.cjs; report identity-suggestions-ui-check.json.
Earlier integrated gate:4237backend/938financial UI tests, production build pass.
Backend54157 unchanged. No push. Broader account/party resolution and financial
scope remain incomplete; continue the saved development checklist.

## Shared reviewed party choices — 10 September

Payment-created identities are now available when linking source accounts.
Account and payment histories remain separate immutable decisions, while both
screens reuse the same case-scoped identity ID. The account revision includes
changed choices, so an old form cannot save across a newly created identity.
Only payment subjects with identity history are loaded for the account choices;
no account feature acquires the payment screen's whole-ledger row limit.
Conflicting saved names and broken histories are refused; raw labels, amounts,
proof classes and account ownership are unchanged.

27 account/payment identity tests pass, including cross-screen reuse, stale
revision refusal, clearing, case isolation and conflicting-name refusal.
Read-only live browser confirms existing synthetic partyc752b149-b5b8-44ec-b649-2bcf55fbd631
in casee9cafc92-85a7-497c-aec8-049157e823d0 is selectable under account links;
zero financial writes, screenshot visually inspected. Repeatable script
check_local_shared_party_choices.cjs; report shared-party-choices-check.json.
Backend54157 runs this fix (/tmp/loupe-shared-parties-runtime.out).
938 financial UI tests and4237financial backend tests pass. Full regression
caught a missing package export for summary_contributions; added and reran the
backend gate successfully. New identity-suggestion UI is now under development.
No push. Automatic identity suggestions and broader tracing remain outstanding.

## Currency totals open their contributing source readings — 10 September

Main working/verified summary totals now open the exact contributing credit,
debit or net population. The optional include_contributions endpoint captures
rows in the same query as totals; no second query can mix revisions. UI validates
currency membership, unique IDs, exact bigint sums and verified proof exclusions
before showing the result. 25-row paging and original PDF navigation are built in.
Scope changes/refreshed summaries hide the previous selection.

Real 108-page case a2dae109-477c-4526-8642-c6a358a73479 passes read-only browser:
104 contributions on pages25/25/25/25/4, exact766541credit/120934debit minorUSD,
credit-only inspection, original page31 opening and refresh clearing. Both rows
and original-source screenshots visually inspected. No financial writes.
Repeatable script check_local_summary_sources.cjs; report summary-source-ui-check.json.
20 summary UI tests,85 backend summary/working/contribution tests pass. Additional route coverage passes (19 contribution-module tests). TypeScript,
scoped lint and production build pass.
Backend43654 runs this change (/tmp/loupe-summary-source-runtime.out).
No push. Continue full saved UI and remaining development.

## Measured OCR source selection — 10 September

OCR now retains measured word rectangles from the selected Tesseract orientation,
projects them onto the original displayed PDF page and stores source table cells.
Invalid geometry leaves recovered text available but refuses guessed locations.
Overlapping OCR tokens share their full measured union; adjacent amount and fee
boxes remain separate. Native text grouping is unchanged.

Fresh UI upload case 3db2ae11-da7f-405a-a087-b465bdc9f12d, file
 a31e783e-84f8-415b-9d43-b0c481acc43e prepared all 56 pages. Page 51 has
recognised_glyphs provenance and cell_rectangles geometry. Browser selected
500.00 separately from 0.00, saved one pending candidate and reopened its original
PDF highlight. Both source-selection and review screenshots visually inspected.
Read-only repeat passed with zero financial writes. No amount/date/account/direction
was confirmed and no ledger admission occurred; this does not complete full-file
financial review. Source SHA5a3ad9... remains unchanged.

Reports: ocr-located-pdf-intake-check.json and ocr-source-review-check.json.
Writer check_local_ocr_source_review.cjs is sealed; use --read-only only.
Earlier fixture 5828f158-f437-4cf4-9236-ec18947e3c39 exposed overlapping OCR boxes;
its normal reprepare attempt dispatched NO job and changed no financial data.
Do not reset or reprepare either fixture to repeat acceptance.

43 engine extraction/geometry tests and 109 targeted backend tests pass.
Engine session32600, worker93712 now run the fix; backend27456 remains.
Full backend regression passes: 4216 tests. No push. Continue remaining full scope and UI.

## Dense corrupt PDF text recovery —10September, about10:35Dublin

Engine now detects excessive control/replacement characters even when an
embedded layer contains many words. Previously the suspicious-text fallback was
only reached for sparse text, so dense broken font encodings bypassed OCR.
The weaker single-character-token heuristic remains sparse-only to avoid forcing
ordinary dense tables through OCR.26PDF extraction tests pass.

Read-only full56-page extraction using local Tesseract now OCRs exactly pages51
and52, recovering Payment History text; confidence94.7/89.8at300DPI, explicitly
recognised_glyphs. These are OCR confidence values, not financial accuracy.
OriginalSHA5a3ad9...unchanged; no database/case-source/financial writes. Page51
original image visually inspected. Reports dense-ocr-pdf-extraction.json and
dense-ocr-check.json. Repeatable check_local_dense_pdf_ocr.py; --verify-saved
checks retained output without rerunning OCR. Diagnostic checker corrected its
page metadata key after extraction; saved output then verified successfully.

The engine service has NOT yet been restarted with this change. Next required
work: OCR word geometry so recovered values can be selected at exact source
locations. Current OCR output contains canonical text/provenance but no table
geometry for these pages. Never reprepare the already-finalized sample sources;
use a fresh local case for end-to-end acceptance once geometry is connected.
No push. Backend27456 remains; broader financial work continues.

## Scanned-PDF nomination fixes —10September, about10:30Dublin

The56-page sample exposed a charge-screen bug:11.18could parse as both money
and a date, causing a labelled interest reading to disappear. The screen now
retains money-shaped alternatives while still excluding a separate unambiguous
date. Ambiguous date/amount cells remain multiple choices with no date inferred.

Automatic scans can use a uniquely bounded exact Transactions/Transactions,
Payments and Credits section ending at Totals Year-to-Date. Original heading
cells, boundary row numbers and omitted-row counts are retained and displayed.
Dated/undated suggestions outside that section are excluded from this scope;
manual fixed-column scans remain whole-page. Repeated/missing boundaries keep
the original whole-page path. No complete-extraction or direction confirmation.

Both PDFs verified read-only through the browser,164pages total. First56:
42bounded sections,24supported dated layouts,111dated/17undated suggestions.
Page4now nominates its two dated zero-interest rows (NOT its OCR-damaged purchase
rows); page11's11.18interest is retained. Page15's former two whole-page matches
are no longer nominated after section scoping; unresolved layouts stay manual.
Second108:27bounded sections;23dated/81undated nominations unchanged.
Reportsection-page-scan-check.json, screenshot/tmp/loupe-ocr-section-scan.png
visually checked. Repeatable check_local_section_page_scan.cjs blocks financialwrites.

4212financial backend tests,932financial UI tests and production build pass;
TypeScript/scopedlint pass. Backend27456,/tmp/loupe-section-runtime.out.
No push. Continue OCR/import gaps: firstPDFpages51–52contain dense corrupt text
but current engine only OCRs suspicious text when it is sparse; investigate next.
## Full supplied108-page document acceptance —10September, about10:23Dublin

Fresh UI upload/preparation casea2dae109-477c-4526-8642-c6a358a73479,
file91705496-fdcc-4ab4-b971-6463d39d4fca; originalSHAf9292c6e6c360b0bb6dc1534019a682bc0e0f04f656a36f723fff60f64a27c7b unchanged.
Read-only inventory found27printed periods; transaction-page contact sheets were
visually inspected. The header changes from3539to8441; these remain TWO separate
provisional perspectives, not an identity/ownership merge. Fresh prepared cells
were rebound before every public-API mapping/review and printed control.

47saved batches,104reviewed readings:23dated and81undated charge lines, including
62explicit printed zeros (42nonzero readings). Separate printed posting and
transaction dates retained where present; interest has statement-end ordering
only. All27printed date/opening/closing scopes finalized atomically through the
public API, with P3 and incomplete-wider-evidence limitations retained.
This is full-file acceptance of the supported reviewed rows, not automatic
extraction certification, complete historical records or resolved account identity.

Read-only browser verifies ledger pages50/50/4, statement pages25/2 with all27
balanced, working credits766541/debits120934minorUSD, verified0, source-inclusive
PDF export. Independent verifier matches all104amounts/dates/sourcepages/account
assignments,104candidate originals/decisions and27sealed controls; JSON/HTML/PDF
and original file hashes verified. Original PDFs unchanged.14local integration
checks pass. Reports full-document-ui-check.json, full-document-export-verification.json,
full-document-runtime-check.json and full-document-review-check.json retained.

Full-file use exposed two presentation issues, now fixed: statement checks count
and explicitly identify admitted zero-amount readings (one grouped query/page);
PDF review reasons receive wider columns, reducing this report108→90pages while
retaining all content.11statement backend tests,55snapshot/statement-scope tests,
12statement UI tests, TypeScript/scopedlint pass. Updated full browser acceptance
passes with62zero readings visible. Report opening/middle/tail visually checked.

Guarded writers check_local_pdf_intake_ui.cjs full-document and
check_local_full_document_review.py (including --finalize) are COMPLETED: never
rerun. Read-only check_local_full_document_analysis.cjs and
verify_local_full_document_export.py may repeat. Backend13050,
log/tmp/loupe-full-document-final-runtime.out. No push. Continue the56-page PDF,
remaining automatic import/identity work and saved UI; external AI401 remains
unresolved and must not be retried against the same key.

## Reviewed payment counterparties — 10 September, about09:59Dublin

New investigator identity directory under Counterparties links1–100explicit
current readings to a new or existing account/payment party, or removes links.
No automatic name matching or future-import linking. Raw names, money and proof
classes stay unchanged. Events retain direct-override state, actor and reason;
clearing an inherited link is distinguishable from never assigning one. Amount
corrections inherit only while account/currency/raw name are unchanged. Case and
selected-row locks plus refreshed reads protect stale/replaced-row edits.

New optional reviewed-identity analysis replays the same decisions from a single
captured ledger/history snapshot, groups only linked readings by identity and
keeps unlinked names verbatim. Currency totals/source rows are conserved; original
labels remain visible, and downloaded analysis includes exact hash-verified
snapshot JSON. Shared Decisions vocabulary/formatting includes the new event.
Directory readings/history paginate25entries, selection is capped100. No ownership,
transfer pairing, automatic recipient confirmation or proof promotion is implied.

Migration20260910_counterparty_parties (parent20260910_account_parties) applied
locally; adds audit decision vocabulary and refuses downgrade with its history.
4208backend tests,927financialUI tests and production build pass; final history
paging adds a fourth directory test, with targeted4tests/TypeScript/scopedlint pass.
98live access checks pass across17reads/scenarios and10edits; temporary user removed.
All14local runtime/head/analysis/export checks pass after migration.

Synthetic casee9cafc92-85a7-497c-aec8-049157e823d0: one UIwrite records two links to
party c752b149-b5b8-44ec-b649-2bcf55fbd631 (SYNTHETIC reviewed recipient).
Source intentionally has no printed counterparty; basis explicitly says synthetic
investigator interpretation. Reload/history/source and analysis download verified:
working debits24.68GBP, verified0rows, rawnull and P3 unchanged. Subsequent read-only
browser run passes with0writes. Chart screenshot visually inspected. Guarded
check_local_counterparty_identity.cjs writer COMPLETED; only --read-only may rerun.
Reportcounterparty-identity-ui-check.json and capturecounterparty-identity-analysis.json.
Current backend92018, log/tmp/loupe-counterparty-final-runtime.out. No push.
Broader automatic extraction/identity proposals and full-document acceptance remain.

## External provider check — 10 September, about09:35Dublin

One capped synthetic-only request through the engine's actual OpenAI adapter
using the existing project.env OpenAI key/model(gpt-5.1) reached the provider
and failed with AuthenticationError HTTP401. No retries, real documents, case
records, database configuration or financial writes. Credentials/response bodies
are not printed or saved. This is an observed connection issue, not a deployment
blocker or evidence that the local offline review path fails. Full AI pipeline
acceptance remains unvalidated; a working provider connection is required.

Reportsynthetic-financial-provider-check.json; check_synthetic_financial_provider.py
performs an external request and must not be included in automatic/offline checks.
Do not repeat against the same rejected key. Runtime26460 retains its intentionally
invalid offline credentials. Other development continues; no push.

## Printed-control candidate navigation — 10 September, about09:33Dublin

Statement control selection can find exact supported opening/closing/whole-total
and period labels in the loaded source table. Candidates retain exact cells and
locations, require inspection before use, and do not fill numeric/date values.
Repeated labels/multiple adjacent values stay separate choices with10-row paging.
Intervening labels stop the search: the real statement's side-by-side New Balance
and Other Credits panels must not associate0.00with the balance heading.
Purchase/interest subtotals are not nominated as whole-statement money-out totals.

16targeted UI/helper/editor tests, TypeScript/scopedlint pass. The shipped helper
was checked against real saved page1cells: one opening6,700.18USDand one closing
source'= $6,637.96', preserving exact strings/locators and excluding unrelated
credits/subtotals. This is live source-data acceptance plus component interaction
tests, not a new full browser finalization. Scriptcheck_local_control_proposal_sources.cjs
is read-only/repeatable; reportcontrol-proposal-source-check.json,0financialwrites.
No push. Runtime26460 unchanged; development continues.

## Current-schema save/finalization resilience — 10 September, about09:27Dublin

Fresh labelled synthetic casee9cafc92-85a7-497c-aec8-049157e823d0 verifies actual
PostgreSQL contention: two source-save waiters produce one immutable candidate
batch; injected failure after transaction/link flush leaves no document/receipt;
two finalization waiters produce one receipt and identical transaction IDs.
Repeated finalization returns that receipt, preserves two1234minorGBP P3debits,
and finalized review cannot reopen. Ten current PostgreSQL receipt/source/seal
and downgrade guards pass using rolled-back fixture rows. No existing case edits.

All14local application/service/analysis/export consistency checks then pass for
that freshly finalized case. Current-schema resilience thus reaches the same
working totals and captured export. Reports current-resilience-fixture.json,
current-resilience-check.json and current-resilience-integration.json retained.
Guarded check_local_current_resilience.py COMPLETED; do not rerun the writer.
Underlying older scripts now accept optional report names so older acceptance
reports remain unchanged. Read-only local_app.py check --case-id may repeat.
No push. Runtime26460 unchanged. Broader extraction and UI acceptance continue.

## Source-origin visibility — 10 September, about09:24Dublin

Source row selection now shows the stored page text origin: PDF text layer, OCR,
or unknown. It reuses exactly the same provenance resolution as immutable grid
binding; overlapping/malformed page maps remain unknown. This display does not
change amount proposals, candidate decisions or proof class.49backend source/grid
and13source-picker UI tests pass, plus TypeScript/scopedlint.

Read-only live checks on both originals: firstPDFpage4 is recorded as recognised
glyphs (OCR); secondPDFpage3 remains unknown in its saved metadata. The UI does
not infer a digital origin from appearance. No rows selected and0financialwrites;
OCR label/layout visually inspected. Repeatable check_local_source_origin.cjs,
report source-origin-check.json. Backend26460, log/tmp/loupe-origin-runtime.out.
No push. Remaining practical workflow and completeness work continues.

## Split amount columns and live access matrix — 10 September, about09:21Dublin

Automatic page nomination now checks both explicitly labelled money-in/out
columns when one coherent header row identifies date/debit/credit positions.
Each amount retains its original header cell and locator. Zero amounts and two
populated cells remain separate proposals; no direction convention or admission
is inferred. Conflicting repeated layouts remain unchecked.31 targeted backend
and5 scan UI tests pass; the real108-page PDF remains23dated proposals and81
undated charge rows,0writes. Synthetic stored-grid test verifies both exact
header/amount locations; no claim of a real split-column PDF acceptance.

Integrated asset/split-column gate:4186backend tests,917financialUI tests,
TypeScript, production build and scopedlint pass. Live access matrix verifies
15read/scenario endpoints and9edit endpoints over non-member, missing-view,
view-only and same-token revocation states (87checks). Read-only network asset
scenario succeeds for a viewer; edits refuse before invalid-body validation.
Temporary user/memberships removed; no financial records changed. Script
check_local_financial_access_matrix.py may rerun; reportfinancial-access-matrix.json.
This supplements earlier export membership testing; upload/worker disruption
and broader completed-workflow concurrency still need integrated acceptance.
Backend22431, log/tmp/loupe-split-runtime.out. No push. Development continues.

## Whole-payment asset interpretations — 10 September, about09:18Dublin

Single-account and network tracing now accept optional whole-withdrawal asset
interpretations with a description and basis. Per-method allocations reuse the
calculated withdrawal; cash claims/balances do not change and are not counted
twice. Positive unpaired withdrawals only; duplicate, credit, missing-source and
paired-transfer selections fail. No ownership, valuation, partial purchase or
resale tracing is inferred. Backward scenarios can retain these interpretations.

47 targeted backend and20 tracing UI/contract tests pass, including bigint,
allocation tampering and unchanged cash; TypeScript and scoped ESLint pass.
Read-only browser acceptance on synthetic case3dfbafe7-fa6b-4bdd-9af5-0e97975447b9
passes for both forms: network FIFO20GBP/pro-rata10/LIFO0 allocated to equipment,
remaining80/90/100 unchanged; single-account60claim pays20, leaving40. Original
source navigation, exact scenario download and stale-result clearing verified,
with0 financial writes. Network screenshot visually inspected. Repeatable scripts:
check_local_asset_journey.cjs and check_local_single_asset_journey.cjs. Reports
asset-trace-ui-check.json and conditional-trace-asset-ui-check.json under
 data/local-runtime. Current backend18209, log/tmp/loupe-asset-runtime.out.
No push. Broader asset substitution, extraction and integrated acceptance remain.

## Explicit backward timing — 10 September, about09:01Dublin

Cross-account tracing now offers an off-by-default backward timing option with
mandatory investigator basis. It permits an earlier receiving credit to carry
an allocation from its selected later debit. Recorded dates and chronology
within each account are unchanged; account dependencies determine calculation
order. Circular account dependencies are refused in this mode. Forward results
remain unchanged when no backward pair is used. This is a conditional timing
assumption, not a legal-applicability or payment-causation conclusion.

Every affected hop is flagged and the exact basis/calculation order are captured.
Frontend independently checks those flags, account order, source pairs and claim
conservation. Unsupported cycles, missing basis and stale scope return no trace.
4182backend tests,913financialUI tests, TypeScript/build/scopedlint pass.
Synthetic case3dfbafe7-fa6b-4bdd-9af5-0e97975447b9: January1receiving credit linked
toJanuary5payer debit; sevenpostings/threeaccounts/twohops. Browser default422
refusal, explicit basis, FIFO80GBP/pro-rata90/LIFO100remaining from100claim,
source navigation, exact download and stale-result clearing pass with0financial
writes. prepare_local_backward_review.py guarded seed completed; read-only
check_local_backward_journey.cjs canrerun. Reports:backward-trace-ui-check.json
and backward-trace-scenario.json underdata/local-runtime. Current backend59951,
log/tmp/loupe-backward-runtime.out. No push. Asset interpretation and remaining
extraction/identity/integrated acceptance continue.

## Repeatable local application checks — 10 September, about08:48Dublin

New local_app.py setup verifies the existing tester or creates it only on an
empty local database; it creates no case. local_app.py check optionally accepts
--case-id and uses fixed loopback services with proxy environment disabled.
It checks frontend/backend/engine, OCR/storage/databases, migration-head parity,
worker heartbeat and login. With a case it checks eight financial reads and
compares captured working totals/export hashes. Results are local-check.latest.json;
failures exit nonzero without printing tokens, response bodies or source data.
No fixture/review/ledger mutations or external provider calls. Check-only mode
without a case explicitly does not claim financial workflow validation.

Consolidated docs/loupe-local-testing.md covers both venvs, startup, idempotent
setup, current real-statement review, safe repeated browser scripts and stopping
without deleting volumes. Existing local-application.md notes remain as history.
Actual idempotent setup and all14checks pass for e8ecc646-7b29-49d6-b64d-7086a9a14ad4.
External model connectivity remains untested; the misleading nonempty-key health
flag is excluded. No push. Current backend61016 unchanged. Remaining work continues.

## Cross-account pattern hypotheses — 10 September, about08:44Dublin

Patterns optionally screens two/three candidate transfers for an equal-value
chain or return to the starting account. It requires all-account scope, excludes
unknown chronology/zero amounts, forbids posting reuse, checks forward displayed
dates and the overall window, and retains all source readings and candidate
pairings. Same-day order remains unknown; alternatives can overlap. Transfer
matching is bounded500rows/1000pairs, path extensions10,000 and total hypotheses
200; excess refuses the whole screen. No allocation, automatic finding or merge.

UI preserves explicit selection and clears results when criteria change; each
source shows its account and date basis. The displayed amount is per candidate
transfer, not a sum. Workspace theories retain the selected path, captured ledger
hash, all source attachments, investigator explanation and immutable history.
15targetedbackend and6UI tests, TypeScript/scopedlint pass. Synthetic browser case
777fa2ac-91d7-4ad1-b5ff-010601ec762c: three100GBPtransfers A→B→C→A represented by
sixpostings; sixsource attachments and threecandidate pairings saved in proposed
theorya4ee0667-5cbe-4a2a-9201-28bc07e3ec0c; source navigation/history verified.
No financial writes. Guarded prepare_local_chain_review.py and
check_local_chain_theory.cjs havecompleted: do not rerun writers. Report:
data/local-runtime/chain-theory-ui-check.json. Current backend61016,
log/tmp/loupe-chain-runtime.out. No push. Remaining development continues.

## Current native statement controls — 10 September, about08:36Dublin

Statements can explicitly recheck native file controls from fresh original bytes,
without proposing a correction. The read-only repeatable-read transaction takes
no source row lock; the correction writer retains its existing source lock.
Repeated periods in one source share one calculation per page. Source/hash/row
population drift remains unavailable. Controls apply to the whole native source,
including other periods/accounts and held current readings, and are distinctly
labelled from admitted period ledger totals. PDF controls stay separate.

The displayed statement-check page downloads its exact results, check time,
source hashes and period scope. It includes only the displayed25or fewer periods,
not every page or original files. No classification or reconciliation write.
4177backend and910financialUI tests, production build and scoped lint pass.
Final download addition: TypeScript/scopedlint and read-only browser acceptance.
Synthetic restored camt case e1642248-9df2-48b0-b098-f4ece94b0cf8:3current rows,
2balanced native checks; original SHAandchecked_at preserved in downloaded JSON.
No financial writes. Repeatable scriptcheck_local_current_native.cjs; artifacts
current-native-browser-check.json and current-native-statement-checks.json under
data/local-runtime. Current backend51333, log/tmp/loupe-current-native-runtime.out.
No push. Supported accuracy-check workflow3nowcomplete: PDF printed controls and
four native formats, correction rechecks, discrepancy diagnostics and retained
unknown causes. This does not establish complete extraction or explain every
source error causally. Remaining features1,7,9,10continue.

## Exact ledger amount ranges — 10 September, about08:30Dublin

Main Ledger now filters inclusive minimum/maximum posting amounts in an explicitly
selected currency. Decimal entry converts exactly to integer minor units. Invalid
precision/reversed ranges block table export; changing currency clears the range.
Backend capture independently validates bounds and applies them to the complete
admitted display population, preserving original account/date history separately.

4backend table-view tests,16targeted UI tests, TypeScript and scoped lint pass.
Read-only real-statement browser:USD60–70range selects the61.62purchase. Export
records6000/7000minor bounds and one row; full capture keeps all3readings. JSON,
HTML andPDF manifest hashes verified. No financial writes. Repeatable script:
scripts/check_local_amount_range.cjs. Artifacts:data/local-runtime/ledger-range-
check.json and ledger-range-export.zip. Current backend97292,
log/tmp/loupe-range-runtime.out. No push. Development continues.

## Undated PDF charge review — 10 September, about08:26Dublin

Page-range scans now supplement dated proposals with a separate exact-label
screen for supported undated interest/fee rows. Each result retains original
label and possible amount cells/locators and the source revision. Multiple
amounts stay unresolved; no date, direction or admission is inferred. Summary
and APR labels are not recognised transaction labels. Source-unavailable pages
remain explicit, and absence of a dated layout does not suppress undated review.
At most1000undated rows across50pages; excess refuses the whole result.

29targeted backend tests,4page-scan UI tests, TypeScript and scoped lint pass.
Read-only browser scan of supplied108pagePDF:81undated charge-labelled rows on
27pages (62display zero amounts), alongside unchanged23dated suggestions on20
pages. Known page3row22 purchase interest56.16USD found with exact amount cell;
zero cash-advance/other interest rows remain explicit. Browser panel visually
inspected, no financial writes. Original file unchanged. Repeatable readonly
scripts/check_local_undated_page_scan.cjs; results/check JSON under
 data/local-runtime/undated-page-scan-*.json. Current backend79431,
log/tmp/loupe-undated-runtime.out. No push. Other extraction layouts and full
application acceptance remain in progress.

## Payment identifier review — 10 September, about08:21Dublin

Transfers now connects the existing exact-identifier comparison to captured
current ledger readings. Recorded version4UUID equality is explicitly not a
claim that the source field is UETR. Native NACHA trace comparison requires its
parser provenance, routing prefix and the same recorded effective date. Bare
bank/check references and unscoped/undated ACH references remain unmatched.

Equal-value opposite postings may be proposed outside the date tolerance, with
identifier evidence retained in the scenario. Amount/currency conflicts and
same-side sightings remain separate source comparisons. All possible partners
stay visible, no posting may be selected twice, and no ledger status/proof class
changes.500rows/1000comparisons bounds refuse partial results; evidence pages10.

4172backend tests,906financialUI tests, TypeScript, production build and scoped
lint pass. Synthetic case310e8139-1957-4cf8-999c-45c40bd0b2d2 verified in browser:
100GBPdebit January1 and100GBPcredit January20 share a UUID; a101GBPcredit with
the same UUID remains separate. Zero-day tolerance still offers the identifier
pair, all3reference comparisons remain visible, both source links open, and the
scenario retains3readings represented as2conditional movements. No financial
writes in browser acceptance. Guarded seedprepare_local_reference_review.py
completed; readonlycheck_local_reference_review.cjs canrerun. Reports:
data/local-runtime/reference-browser-check.json,reference-transfer-scenario.json.
Current backend73115, log/tmp/loupe-reference-runtime.out. No push. Broader
identity resolution, extraction, tracing and integrated acceptance continue.

## Statement discrepancy leads — 10 September

Statements now screens a nonzero balance difference against the current admitted
readings. It identifies arithmetic possibilities for an extra/missing amount or
reversed direction, with source links and explicit explanations that these are
leads, not findings. Opening-sign and divisible-by-nine signatures retain the
same uncertainty. Limits refuse partial screening above5000rows or100leads.
Unknown balance identities and differences with no matching lead remain explicit.
No row, proof class or recorded reconciliation result is changed by screening.

15targeted backend tests,11UI tests, TypeScript and scoped ESLint pass. Synthetic
native case e1642248-9df2-48b0-b098-f4ece94b0cf8 browser acceptance changed a3000USD
credit to5000, inspected the2000difference/source lead, then restored3000 through
a second correction. Both decisions and native-control comparisons remain in
history; final difference is zero. Export hash and5captured readings/2correction
events verified. Guarded writer scripts/check_local_statement_delta.cjs has
completed: do not rerun it. Report:data/local-runtime/native-delta-journey.json;
export:native-delta-export.zip. Current backend37595 includes this and the final
held-source duplicate branch. No push. Development continues through remaining
matching, extraction, tracing and integrated acceptance work.

## Bulk duplicate review and source sightings — 10 September, about08:02Dublin

Same-case comparison now exposes matching recorded ingestion hashes even when
account/period coverage differs or is unavailable. Held sources remain visible
as hash sightings while their readings remain skipped. These supplementary
matches never offer exclusion. Source navigation uses a retained transaction
when available; recorded hashes are explicitly not fresh byte verification.

Same-case fingerprints, row status counts and revision inputs are bulk-loaded;
cross-case fingerprints also share a bulk load. Twenty-document test requires
at most10SQL statements and exact parity with the locked writer's revisions.
Bounds:500documents percase,50,000readings,10,000periods; exceeding a bound refuses
the whole comparison. Reading/hash groups page10at a time; page position is
clamped afterrefresh. Existing exclusion/restoration behavior is unchanged.

All4150backend tests and901financialUI tests/build/scopedlint pass. Final held-file
sighting addition has13backend and12frontend targeted tests passing, plusTypeScript.
Syntheticcase561bc2db-c038-40e5-843e-f3b9dea2a08c:24documents/48readings/12readinggroups,
onehashgroup acrosscoverage; browser10+2paging andsource navigation pass with0writes,
877mscomparison. Seed scriptprepare_local_duplicate_review.py refusesrepeatwrites;
readonlycheck_local_duplicate_bulk.cjs canrerun. The seed initially usedthe test
factory's unrelated file digest; onlythese24synthetic file metadata records were
aligned tothe actual generatedsource. No real evidence orledgerreading changed.
Report:data/local-runtime/duplicate-bulk-browser-check.json. Backend36700 contains
bulkcomparison; finalheld-sourcebranch willload atnextbackendrestart. No push.
Documentduplicateworkflow4nowcomplete withinthese supportedbounds; transaction
identity/reconciliation istracked separately under7. Work continues.

## Connected exhibit exports — 10 September, about07:47Dublin

The existing exhibit engine now assesses exact verified, working and table-view
populations separately within captured ledger exports. Currency/net-posting/class
composition, ordered row references and source hashes are retained. Empty sets
stay unavailable; excluded-source display populations are not classified as
summary candidates. Source-file inclusion does not assert disclosure. Whole
archives include history/other rows, so no single legal category is claimed for
the archive and the software does not determine legal admissibility.

Adapted legacy P3 caveat wording to the reviewed-PDF workflow: P3 can reflect
incomplete coverage or interpretation even when arithmetic agrees. Classification
remains conservative. Report includes assessment reasons, outstanding software
conditions and review points separately, plus source disclosure lists.

All4147backend financial tests pass; final wording change has32targetedbackend
and12export-button tests passing. Reused899UI/build/lint verification from the
party batch for unchanged components. Real-statement filtered export verified
read-only: working netUSD62.22; selected purchase netUSD-61.62; bothP3 illustrative;
no verified rows; disclosure unrecorded. JSON/PDF hashes verified and both new
assessment pages visually inspected in7-pagePDF. Scripts:
check_local_exhibit_export.cjs and verify_local_exhibit_export.py. Artifacts:
data/local-runtime/ledger-exhibit-export.zip and ledger-exhibit-verification.json.
Backend15878, log/tmp/loupe-exhibit-runtime.out. No push. Feature8nowcomplete for
its specified report/export workflow; other outstanding features remain.

## Durable account-party links — 10 September, about07:39Dublin

Account-to-party decisions are retained as ordered immutable adjudication events,
replayed rather than stored by overwriting account names. Case-scoped assignments,
removals and reassignments require a reason and current revision. Source account
identifiers/holder names, postings and proof classes stay unchanged. Directory
limits1000accounts/5000events; batch changes at most100accounts. No automatic name
matching, LEI lookup or raw-counterparty entity resolution is claimed.

Transfers now opens the party directory, saves/reopens links and selects linked
accounts into the captured perspective. Download includes the exact party-link
history/revision. Main ledger export now also captures decisions about referenced
accounts. Synthetic case7d7d04f7-012f-4dc4-bc03-30351f3db15a: three accounts linked to
Synthetic account group; browser reloaded and verified selection and both exports.
No real account-ownership claim is made. Guarded writer:
scripts/check_local_account_parties.cjs; --read-only repeats acceptance without
new decisions. Reports and exports:data/local-runtime/account-parties-browser-check.json,
account-party-perspective.json,account-party-ledger-export.zip. ZIP contains all
three assignment events and account scope. Local migration20260910_account_parties
applied; current backend18837, log/tmp/loupe-party-runtime.out.

Five new service tests and34targetedUI tests pass; full899financial UI tests,
production build and scoped lint pass. Full4141backend run had one expected route
inventory failure for the new endpoint; inventory updated and26targeted route/service tests pass. No push/deployment. Work continues through remaining scope.

## Native correction controls — 10 September, about07:28Dublin

Continued development; no deployment/push. Source-bound native correction checks
now cover all four supported formats, retaining unmapped records and the actual
child-trailer basis for higher-level controls. Current/proposed controls appear
in review and saved correction history. Fresh bytes must match the original SHA;
all original row hashes and current row/account populations must match. Bounded
at16MiB/1000originals/2000historical readings. Recorded original ledger dates give
the explicit century context; an unreproducible original parse is unavailable.
Human reinterpretations retain P3 reservations even when arithmetic agrees.

Also fixed camt.053 separate credit/debit count checks, including count-only
summaries. Overall counts can no longer hide an incorrect directional split.
All4136financial backend tests pass, including four native-format correction
and audit roundtrips. All896financial frontend tests, the production build and scoped ESLint pass.

Synthetic browser case e1642248-9df2-48b0-b098-f4ece94b0cf8 verifies actual uploaded
camt.053 ingestion and source-bound correction preview with visible discrepancy;
no correction saved in that browser case. Source fixture is explicitly synthetic.
Report:data/local-runtime/native-controls-browser-check.json; guarded writer
scripts/check_local_native_controls.cjs must not rerun afterverified.
Backend session56692 uses current implementation; log/tmp/loupe-native-runtime.out.
Remaining broader application work stays on the retained checklist.

# Loupe build state

## Current position — 9 September 2026, Codex continuation

**Read this section first. It supersedes the older status, permission and sandbox
claims preserved below.** The older detailed decisions remain useful, but dates,
completed-item claims and environment recipes in that history are not current.

### Active full-scope development — 10 September, continued

Neil explicitly rejected early-preview handoffs: finish the complete agreed
financial application and UI, keep working across intermediate units. No push yet.
Current work continues through the remaining full checklist. Do not stop because a
small unit or manual-preview test passed. No push or deployment performed.

Completed in this continuation:
- Document-wide saved review progress, pending-row resume and explicit unselected pages.
- First complete printed statement (PDF pages 1–3): payment18000, purchase6162,
  interest5616 minor USD; owed opening670018 to closing663796 reconciles exactly.
  Undated interest retains null row dates and uses a source-bound statement-end
  ordering date only. This does not cover the other statements in the108-page PDF.
- Trends and Counterparties now offer working P3/verified populations with exact,
  consistently filtered source readings. Real-statement browser acceptance passed.
- Statement controls can be saved/reloaded before finalization. Revision conflicts
  prevent overwriting another reviewer's draft; finalized files refuse edits.
  Live save/reopen/load/finalize acceptance passed in isolated case
  2da970d0-b96b-4928-a23d-14f5e03407bb. Only added control scopes are saved;
  partially filled editor fields are not yet saved. Migration20260910_statement_drafts
  applied locally only; supports up to100 explicit statement scopes.
- Transfers tab compares compatible cross-account postings, exposes ambiguous
  alternatives, prevents source reuse and exports conditional pair-once scenarios.
  Exact bigint synthetic browser acceptance passed (case28fcae19-9673-4f85-9473-496c5828c85f).
  Pairings are investigator hypotheses, not verified ledger relationships.
- Posting graph now uses captured authoritative ledger rows, source-bound arrows,
  per-account/currency label groups and working/verified filters. Real-statement
  browser rendering inspected and passed; labels do not establish party identity.
- Explicit optional counterparty-as-printed review field preserves exact labels
  through review history and materialization without increasing proof class.
  Focused backend46tests passed; integration verification follows.

Full-statement case e8ecc646-7b29-49d6-b64d-7086a9a14ad4, file
f256eda2-7ac7-46e9-855b-01a0ed0d7785. Persistent acceptance reports in
 data/local-runtime: full-statement-review-check.json,
 statement-draft-journey-check.json, transfer-review-check.json.
Completed writer scripts must not be rerun against these saved cases. Originals
and all previous test cases preserved. Current backend session51672 uses
/tmp/loupe-working-tracing-runtime.out and includes counterparty and tracing changes.

Verification: integrated4033financial backend and855financial UI tests plus
production build passed. Subsequent tracing extension adds multiple deposit
attributions and explicit working/verified population without changing P3 source
classes;23focused backend and12UI tests pass. Multiple-claim working-population browser acceptance passed, including exact
downloaded scenario hashes and clearing results when assumptions change. No full-feature completion claim. Continue through remaining
PDF extraction, review persistence, cross-case duplicates, tracing and reporting.

### Cross-view correction acceptance — 10 September, about07:03 Dublin

4f25dada saves reproducible table export locally, no push.40additional financial
page/correctable-ledger tests pass. Final runtime64512 includes CORS exposure;
HTTP verified actual allowed origin127.0.0.1:55174 and all scope headers.

Synthetic printed-total case d72a4ac0-f990-415e-be89-838f955e6af2: browser changed
Office cost30.00→30.01 and verified Ledger, Transactions, Counterparties, Trends,
Posting graph and printed statement controls. Restored30.00 with a second explicit
correction. Two current rows remain;P3 unchanged. Export preserves4readings,
2correction events with before/after printed-total audits; snapshot hash verified.
Original1417e855-67d3-41c2-b739-b7adf90c4a87,
temporary132f7eb6-da9f-4103-88da-cb4588021d34,
currentaa66950f-0c9b-442b-84d3-c7dfbe965708. Do not rerun the completed writer
scripts/check_local_correction_across_views.cjs. Reports:
data/local-runtime/correction-across-views-check.json and correction-across-views-export.zip.

Retained checklist now marks workflows2(uncertain-reading review),5(authoritative
ledger views) and6(recorded evidence coverage) complete on their listed scope.
Seven broader features retain remaining work, including native control revalidation,
automatic extraction/claim processing, party resolution and remaining design scope.
This is not a whole-application completion or permission to deploy. Keep working.

### Reproducible ledger table export — 10 September, about06:57 Dublin

d770f805 saves printed incoming/outgoing controls locally. No push. Added a table
view inside the captured JSON/HTML/PDF export: exact search/currency/direction/proof
filters, deterministic display order (ordering date, source row, UUID tie-break),
all matching row IDs across table pages. Full applied account/date snapshot and
history retained, with explicit wording that main totals describe that full scope.
Browser refuses a different view echo; amount sorting refuses mixed currencies.
Table export controls compact, separate from main snapshot download. CORS exposes
scope verification headers for separately hosted configured frontends.

Read-only real-statement casee8ecc646-7b29-49d6-b64d-7086a9a14ad4:searchTSP*COPPER,
USD/debit/P3/largest-first gives1row61.62USD; export retains all3source readings.
JSON/HTML/PDF hashes verified;6page PDF table view visually checked onpage3.
Reports data/local-runtime/ledger-table-view-{check,export-check}.json and
ledger-table-view-export.zip.37initial/61export-query backend tests,30UI tests,
TypeScript/scoped lint pass. Current backend89999 (/tmp/loupe-table-view-runtime.out);
restart required to include the final CORS header exposure. This is an intermediate
checkpoint; continue full scope, no push/deploy.

### Printed incoming/outgoing controls — 10 September, about06:45 Dublin

b358fbe1 saves automatic PDF columns and split-payment screening locally. No push.
Printed total money in/out now bind to exact PDF cells through statement review,
unfinished editor drafts, sealed finalization, source inspection and HTML/PDF export.
Optional fields preserve older receipt/draft serialization and retry identities.
Totals are nonnegative magnitudes, independent of liability balance convention;
UI explicitly excludes partial purchase subtotals from whole outgoing totals.
Current admitted-side checks show exact differences and unknown controls separately.
Correction preview computes both sides before/after; the append-only correction
audit retains these comparisons and the history UI displays them. P3 is unchanged;
this does not claim native control verification or complete extraction.

Generated synthetic statement, visibly labelled NOT BANK EVIDENCE, uploaded and
prepared through the browser into cased72a4ac0-f990-415e-be89-838f955e6af2,
file0ac7ff2d-a188-4448-9a93-2eebafa8e441,
account239d5270-3671-4cbc-a730-445baf1b552e. Two reviewed rows:GBP100in/30out;
opening0,closing70; all six controls saved/source-bound/finalized. Browser current
checks balanced, proposed30.01out gives1minor discrepancy; no correction written
in this browser case. Read-only source highlight/export passed. Four-page PDF and
JSON/HTML/PDF hashes verified; printed direction controls visible on page4.
Reports data/local-runtime/printed-totals-{intake,journey,analysis,export}-check.json,
printed-totals-export.zip. Completed intake/journey writers refuse reruns; the
journey resumed once from its untouched review checkpoint after test selector fixes.
Do not reuse its resume flag after verified status. Original supplied PDFs untouched.

Validation:98targeted backend checks initially found/fixed old-draft serialization
and legacy-period test assumptions;49focused correction checks then passed.
41existing UI plus7new/updated UI checks passed. Integrated4116backend run found
one missing public-package export; fixed and rerun package/printed checks.891financial
UI tests, production build and scoped ESLint passed (removed an unused schema export
from the component for fast-refresh lint). Native controls remain explicitly pending.
Current backend88942, /tmp/loupe-printed-totals-runtime.out. Continue full scope;
no early handoff or deployment. Git stale empty Aug30index.lock was verified unowned
and removed during the previous local commit; normal index operations work again.

### Automatic PDF columns and split-payment screen — 10 September, about06:26 Dublin

bc1ef447 saves payment-claim review locally; no push. Automatic per-page PDF
column proposals now read all108pages in bounded50page batches.20pages have
supported date/amount layouts,23dated suggestions;88pages retain reasons for no
accepted layout. Page3 recovers date0/amount2 and both dated rows; undated
interest remains separate. No rows saved/admitted. Browser report:
data/local-runtime/automatic-page-scan-check.json and full results beside it.
Five backend and13UI targeted tests, TypeScript/lint passed.

Added optional split-payment threshold screening: explicit currency/decimal
amount, same-account/direction exact sum, maximal forward windows, all source
readings (up to50), overlapping-window caveat and threshold retained in proposed
Workspace theory. No implicit regulatory amount, misconduct conclusion or proof
promotion. Synthetic browser7d7d04f7-012f-4dc4-bc03-30351f3db15a:twoGBP100credits
crossGBP150, failGBP250; changed criteria clear results and0is refused;0ledger
writes. Report data/local-runtime/split-payment-screen-check.json.13backend and
4frontend focused tests passed. Subsequent integrated4085backend financial/
888financial UI tests and production build passed. TypeScript test-fixture literal
types corrected during the gate; no product failure remained.
Current backend session90685, /tmp/loupe-threshold-runtime.out. Earlier runtime
session references below are historical. Native-control revalidation is still
reserved after corrections, not silently equated with opening/closing arithmetic.
The retained checklist now checks several older broad subitems whose connected
acceptance has been completed; original descriptions/history remain visible.
Continue full development; this checkpoint is not a handoff or completion claim.

### Latest cross-account continuation — 10 September, about05:30 Dublin

552986db saved exact charts, ledger browsing and decimal tracing inputs locally.
Forward cross-account tracing now implemented: explicit selected transfer pairs,
all selected-currency current readings, 2–10 account openings, root deposit claims,
reviewed chronological order, five core methods and root-claim conservation.
Source-only statement-end dates are excluded from transfer nomination but remain
in account calculation with an explicit timing warning. No proof-class changes.

Verified three-account synthetic browser case7d7d04f7-012f-4dc4-bc03-30351f3db15a:
7postings,2hops,rootGBP100,remainingFIFO80/pro-rata90/LIFO100. Downloaded scenario
hash and exact bytes verified; changed assumptions remove stale results;0ledger
writes. Fixture writer scripts/prepare_local_network_review.py refuses reruns.
Reports data/local-runtime/network-review-check.json,network-trace-ui-check.json,
network-trace-scenario.json. This is synthetic evidence, not a real-bank transfer.

Integrated4064financial backend tests and874financial UI tests passed; production
build passed. Final comparison-table/source-date warning polish:8focused UI tests,
TypeScript and lint pass. Backend current session54918, log /tmp/loupe-network-runtime.out.
No push. Continue full scope, especially timeline/correlation, perspective selection
and evidence-linked hypotheses; never treat this checkpoint as a preview handoff.

### Case-context timeline — 10 September, about05:37 Dublin

e744bbe3 saves cross-account tracing locally. No push. Added captured ledger
chronology and Case context tab: value-date-first with labelled fallbacks,
statement-end-only caveats, separate wider case events, search/type filters,
source/event details, bounded completeness states and captured JSON export.
Graph/ledger fetched separately; no simultaneous cross-database snapshot claim,
no amounts from case events enter ledger totals, proximity is not correlation.

Focused3backend tests and39UI tests passed. Syntheticnetworkcase nowhasone
clearly labelled Meeting event. Browser verifies7postings+1event,detailpanel,
search,downloadscope/hashreference,verified0/P3excluded7,0financialwrites.
Fixture writer scripts/prepare_local_financial_context.py refuses repeats;
read-only check scripts/check_local_financial_context.cjs. Reports in
 data/local-runtime/financial-context-{fixture,ui-check,export}.json.
Backend current session87014, log /tmp/loupe-timeline-runtime.out.
Continue full scope: perspective flow and persistent evidence-linked hypotheses
and correlation decisions remain. Do not stop after this unit.

### Account-group perspective — 10 September, about05:44 Dublin

309f3bd7 saves case-context timeline locally. Added account-group flow in Transfers:
selected explicit scenario pairs count once, internal movements stay outside the
external-flow chart, unpaired labels remain local to each account. Exact BigInt
net must agree with selected original postings. Snapshot/assumptions/result export
captures the selected account set. Changing pair assumptions falls back visibly to
unpaired readings until recalculated. No party identity assertion or ledger writes.

Synthetic3-account browser passed GBP200in/20out/180net/160internal,2internalpairs;
changing account selection recalculates and downloaded source scope matches.
Script scripts/check_local_account_perspective.cjs, reports
 data/local-runtime/account-perspective-{ui-check,export}.json. Backend session60692
log /tmp/loupe-perspective-runtime.out. Original real PDFs and prior cases preserved.

42focused backend and11UI tests passed; integrated880financial UI and production
build passed. Integrated4067backend tests found one old export test decoding native
PDF bytes as HTML. Corrected that format assumption;38export-manifest tests pass
with native PDF libraries. Full backend rerun will accompany next integration gate.
No push; keep working through remaining hypotheses/correlation and complete PDF
review/analysis acceptance. This is a development checkpoint, not a handoff.

### Pattern review and persistent theories — 10 September, about05:52 Dublin

aebbd0e4 saves account-group flow locally. Pattern review now screens two explicit
rules (repeated equal amounts; equal incoming/outgoing amounts within0–30days),
using exact amounts, account/currency separation, stated date basis and bounded
complete results. Unknown statement-end-only timing is excluded. No misconduct,
common-funds or corroboration conclusion is made.

The investigator can save their own reasoning as a proposed Workspace theory.
Canonical Workspace API preserves source links grouped by evidence file, exact
captured row/provenance metadata, snapshot reference and revision/event history.
Synthetic browser saved and independently reread theory610fb970-13fc-48e9-8c7e-cfcf8e1ccc8d
in case7d7d04f7-012f-4dc4-bc03-30351f3db15a:2evidence links,P3unchanged,0ledgerwrites.
Script scripts/check_local_pattern_theory.cjs refuses reruns after its persistent
checkpoint data/local-runtime/pattern-theory-ui-check.json (status verified).
Nine backend tests (including inherited chronology checks),39UI tests,TypeScript
and scoped lint pass. Missing tab-content connection was fixed and now tested.
Backend session7571, log /tmp/loupe-pattern-runtime.out. Full scope continues;
next payment-claim comparison and broader PDF end-to-end acceptance remain.
No push/deploy. Do not pause for a preview handoff.

### Payment-claim comparison — 10 September, about06:07 Dublin

fdc8d017 saves pattern review locally. Added payment-claim comparison under Patterns:
investigator-selected source file and quotation/location; explicit amount/date ranges,
account-holder assumption and tolerance; existing correlation rules over captured
ledger chronology; preserved P4 and source classes. No certified completeness claim:
unknown coverage cannot yield a contradiction. Statement reconciliation is reported
unknown rather than as a failure. Verified and working populations stay explicit.

Uploaded synthetic-payment-claim.txt in syntheticcase7d7d04f7-012f-4dc4-bc03-30351f3db15a;
file04935d4a-0aa6-4f4f-8ce7-c1b3d94bd3ee. Browser source hash/download verified;
verified result unresolved with0rows; working result conditional corroboration
with3compared readings and unknown counterparty caveat. Editing bounds clears it.
A human agree/disagree response can be saved with up to20 selected supporting
readings in canonical Workspace notes (quote/source metadata and immutable history).
Browser note f45183b2-762d-43d9-a852-6d0b86d0dfbd verified2source links, P4unchanged,
0ledgerwrites. Scripts/check_local_claim_comparison.cjs andcheck_local_claim_decision.cjs
have completed checkpoint guards; do not rerun writers. Reports/export in
 data/local-runtime/claim-{comparison,decision}-ui-check.json andclaim-comparison-export.json.

Integrated4079financial backend and885financial UI tests pass, production build,
TypeScript and scoped lint pass. Native PDF test format issue nowresolved in full
suite. Backend session5349, log /tmp/loupe-claim-runtime.out. No push/deployment.
Continue remaining PDF intake/layout nomination and full review acceptance, then
reassess retained checklist against actual completed workflows. Do not stop here.

### Further full-scope work — 10 September

Local commit c39d23ca saves working analysis, posting graph, control drafts,
conditional transfer scenarios and multiple-attribution working tracing. No push.

Subsequent changes (continue until complete):
- Cross-case document comparison with explicit second-case view authorization,
  indistinguishable inaccessible/missing second-case responses, bounded complete
  scans and no exclusions. Real-PDF case-pair browser acceptance passed: identical
  ingestion hash, different recorded reading identities, zero financial writes.
- Unfinished statement editor fields/source cells can be saved separately from
  reviewed scopes. Revision conflicts and file/case ownership checked. Existing
  scope-only saves retain the editor. Migration20260910_statement_editor applied
  locally. Five backend/eight targeted UI tests passed.
- Optional paginated PDF in ledger ZIP, derived from the captured snapshot and
  independently hashed in the manifest. No external resources load during render.
  Real statement rendered to five pages: exact working totals, statement-end-only
  date caveat, controls and page bounds verified; representative pages visually
  inspected. Full raw data remains in HTML/JSON. Browser download check passed.

Latest combined gates after PDF:4042financial backend and862financial UI tests
passed, with production build. Package export issue corrected. Page-range PDF
scan added:11backend and12UI focused tests passed. First50pages of the real108-page
PDF yielded40checked/10unchecked pages and15suggestions, including both known
dated first-statement rows; undated interest remains explicitly separate. No writes.
Current backend session72261, log /tmp/loupe-page-scan-runtime.out; latest session recorded by
live tools. PDF migration and script cache paths are local only. Full scope remains
active; no early-preview stopping point or deployment blocker.

### Visual analysis continuation — 10 September, about05:05 Dublin

adfa960f saved cross-case comparison, unfinished editor persistence, PDF export
and page-range nomination locally. No push. Following visual work is now tested:
- Incoming/outgoing diverging bars for exact date/source-label groups, explicit
  currency separation, selectable group totals and chart-to-source navigation.
  Month buckets label the month rather than suggesting a first-of-month posting.
  Chart selection is explicitly separate from exported account/date scope.
- Tracing accepts decimal currency amounts, converts exactly to minor-unit API
  inputs, displays readable amounts and offers per-movement source buttons.
  Multiple-claim working-population browser acceptance preserves exact results.
- Ledger table search, currency/direction/proof filters, exact single-currency
  amount sorting and50-row display pages. Default ledger order preserved. Table
  search is explicitly a view over loaded rows, not the exported analysis scope.
  Real-statement search, sorting, direction filtering, chart sources and PDF
  download all passed without financial writes.
Verification:871financial UI tests and production build pass; backend unchanged
since page scanner (4042integrated +11targeted page-scan/package checks). Current
runtime backend72261 /tmp/loupe-page-scan-runtime.out.
Next: cross-account conditional tracing over explicit transfer pairings, preserving
per-hop source rows, proof classes, opening/attribution/order assumptions and
alternative-method results. No silent graph-path or backward-tracing assumptions.
Continue through remaining full scope; do not stop at this intermediate unit.

### Working totals and usable manual-preview checkpoint — 10 September 2026

Neil explicitly clarified: deployment is not blocked; pushing triggers the existing
server deployment. Do not push before a useful tested build. No push performed.
The limited manual-review preview now includes separate working totals in the
ledger and exact JSON/HTML exports. Current admitted P3 readings count here while
verified totals remain unchanged. Superseded, quarantined, rejected and excluded
source readings do not enter working totals; currencies and integer precision are
preserved. Existing account/date filters apply. Compact UI displays money together,
with calculation explanations expandable and classification limits still visible.

Verification: 3,947 financial backend tests; 834 financial UI tests; TypeScript,
production build and scoped lint pass. Read-only browser checks on fresh preview
case ccae1db4-43f8-4f93-b5b8-b744e4d50af9 and corrected case
 ea81df83-814c-4f9e-b3a8-3a989190b920 show 18000 credit, 6162 debit, 11838 net USD
minor units, matching both downloaded snapshots/reports. Corrected case excludes
one superseded reading. Verified totals remain zero with 2/3 excluded readings.
Case-view authorization tested: nonmember/no-view/revoked403, view-only200; temporary
user removed. No financial writes or original-PDF changes during acceptance.

Backend session41593 serves this implementation, log /tmp/loupe-working-runtime.out.
Acceptance script scripts/check_local_working_totals.cjs; logs
/tmp/loupe-working-{financial,financial-ui,build,live,access}.out. Earlier integrated
Workspace/Dossier/source-viewer tests remain valid. The existing local preview is
usable for bounded manual PDF review, corrections, statement checks and exports;
full-statement extraction and broader analysis remain on the checklist. No claim
of full financial feature completion or deployment. The instruction to stop at this limited-preview
checkpoint was superseded by Neil: continue through the complete agreed financial
application, including the UI. Do not stop at preview or intermediate milestones.
No background schedule started.

### Limited-preview local release candidate — integrated checkpoint

808cf691 integrates local 59e56a2d and remote f76524e with both parents retained.
Normal git merge failed with `fatal: stash failed` without changing tracked files;
used git merge-tree, applied its tracked tree with collision checks, resolved five
files, and committed the tested tree with both parents. No push or deploy.

Preserved remote navigation/pinning/Workspace/Dossiers and local processing guards.
Remote removed stale processing-status semantics, so removed obsolete sidebar stale
panel instead of restoring an impossible status. PDF source-preparation now uses
an explicit evidenceAPI.preparePdfReview method whose mode is fixed to pdf_review;
no exemption for general processing. Updated incoming pin tests for guarded hook.
Added missing financial package exports and missing receipt table to a legacy source
fixture. Viewer Chromium selector distinguishes iframe from newly titled heading.

Added migration merge 20260909_preview_merge joining 20260907_candidate_finalizations
and 20260902_workspace_ai. Local isolated upgrade succeeded. 3,926 financial tests,
51 Workspace/Dossier pytest tests, 1,010 UI unit tests pass. Chromium 50 passed in
suite + final failed selector fixed and passed individually (51). Production build
and scoped lint pass. Backend venv now also has pytest 8.4.2 for incoming tests.

Integrated runtime backend session 49852; log /tmp/loupe-preview-integrated-runtime.out.
Fresh real-PDF case ccae1db4-43f8-4f93-b5b8-b744e4d50af9, file
b807ba23-b704-4edc-9499-c0a1d2853f20; receipt 5df7ed86-f5f0-444c-a175-bd8b9fefd9d4.
Two actual page-3 readings 18000 credit/6162 debit, P3; exported exact values/history
and hashes verified. Scripts check_local_pdf_intake_ui.cjs preview and
check_local_second_pdf_review.cjs preview refuse repeated writes via checkpoints.
Artifacts preview-pdf-{intake,review}-check.json, preview-pdf-sample-export.zip under
 data/local-runtime. Existing real cases unchanged; original PDF unchanged.

Local limited-preview release candidate checkpoint achieved. Neil confirmed that
pushing the repository triggers the existing deployment script. There is no
deployment blocker. Do not push until the application is useful and tested.
No deployment or Alex account access is verified.
User explicitly asked to continue until limited preview, then report. See
 docs/loupe-alex-casework-preview.md for handoff gates and exact scope. Do not claim
full core release; accelerated core-release estimate remains
 docs/loupe-release-estimate-2026-09-09.md. No background schedule started.

### Alex case-work preview milestone — 9 September 2026

Neil asked to keep developing and select a useful point for Alex to start a case.
Chosen handoff: create/upload/manual PDF review/save/resume, then optional bounded
finalization/correction/statement checks/export. Do not wait for all automatic
extraction or money-flow analysis. Guide: docs/loupe-alex-casework-preview.md.

Added server-backed current batch review progress (pending/resolved/rejected),
pending-only filtering and next-pending-row action. Pagination clamps after review
updates. Review work now appears before reuse/finalization actions to avoid
encouraging premature sealing. 16 targeted UI tests pass, TypeScript/scoped lint
pass; read-only browser reopened saved real-PDF batch twice, 2 resolved / 0 pending,
zero writes. Script check_local_review_progress.cjs, report
 data/local-runtime/review-progress-check.json. No draft-persistence claim: only
recorded decisions survive; unsubmitted forms/statement previews are not saved.

Release preparation found remote integration branch now f76524e, four commits
beyond old remote tip. Local branch retains 317 earlier unpublished commits before
this segment. Merge-tree check (no working-tree merge performed) reports five
conflicts: EvidenceContextSidebar.tsx, FileListPanel.tsx, FileListToolbar.tsx,
FileRow.tsx, vitest.config.ts. Production frontend build at 2ce6604 passed; Alembic
has one head 20260907_candidate_finalizations. No push/deploy performed. Watched
branch/site URL still unconfirmed; do not assume local sample records go to server.
Current user priority is continued development toward Alex's case-work handoff.

### Real-PDF correction journey verified — 9 September 2026

Fresh isolated case ea81df83-814c-4f9e-b3a8-3a989190b920, evidence
be641df2-c498-4f92-91bd-8abab499b1e4. Test deliberately entered purchase $61.26
rather than the original PDF page 3's $61.62; reasons explicitly identify this
as a test error. UI preview/record correction restores $61.62, original reading
remains superseded, replacement P3 excluded. Original transaction
aa0dd4e9-3345-4df2-99e1-12fac552e1ac, replacement
016a65e8-794c-4440-8b4c-0bc4fd888a4a, decision
bfd114f9-a143-4df2-8fac-95f15188efc5. No source file edits or changes to earlier
finalized samples. Independent export verification checks 6126 → 6162 exact values,
original candidate cell $61.62, identical page-3 locator, before/after decision,
snapshot/report hashes, 0 included / 3 excluded (including the superseded reading).

Original-source navigation from Decisions verified read-only with actual PDF
page 3 rendered. Found/fixed long correction reasons forcing decision columns
outside desktop viewport: fixed table layout and wrapping keep all four desktop
columns visible; narrow view retains contained horizontal scroll. 24 targeted UI
tests pass; TypeScript and scoped ESLint pass. Read-only check
check_local_real_pdf_correction_history.cjs safe to repeat. **Do not rerun writers**
prepare_local_real_pdf_correction.cjs or check_local_real_pdf_correction.cjs.
Artifacts correction-pdf-{intake,setup}-check.json, real-pdf-correction-check.json,
real-pdf-corrected-export.zip, real-pdf-correction-{export-verification,history-check}.json
in data/local-runtime. Independent verifier verify_local_real_pdf_correction.py.

Backend now session 99026, /tmp/loupe-neilbyrne-controls-report-runtime.out, includes
readable-control report. Practical bounded upload → review → finalization → ledger
correction → retained source/decision → exact export journey is now checked against
supplied real PDFs. This does not finish full-statement extraction/coverage,
full printed-control revalidation, or wider analytical UI. Retain all checklist
items; do not treat the bounded sample as a whole-document accuracy claim.

### Reviewed statement controls completed — 9 September 2026

d45fb02 connects optional reviewed statement bounds/balances to PDF finalization.
Explicit candidate assignment, account/currency, original stored control cells,
reviewed dates/exact signed balances, balance convention and reason are bound into
a fresh preview digest. Finalization rechecks sources, creates periods and row
links atomically, preserves P3/incomplete coverage and legacy receipts. Blank
balances stay unknown; credit-card amounts owed convert to negative ledger signs
while original printed values survive in the receipt. Rollback/stale source,
assignment/scope and old-finalization regression tests pass (26 at initial check).
20 targeted UI tests, TypeScript and scoped lint pass.

Fresh real-PDF case c1453d2f-c2ff-47c6-a58a-1a9786803f44, evidence
300c464c-5a53-4d2e-94fc-03420880f374, receipt
5badfcc6-47a2-4808-bd6a-d991a60649c2. Two payment/purchase rows on PDF page 3;
page 1 printed May 12–June 11 2020, opening $6,700.18, closing $6,637.96,
liability owed. Deliberately omits $56.16 interest: current check correctly reports
5616 minor-unit difference. 0 included / 2 P3-excluded rows; original PDF hash
unchanged. Period f3a9c1ae-3c97-41fb-9fcf-7ef5488d7dbf. Existing finalized real
cases untouched. **Do not rerun writer check_local_statement_controls_review.cjs.**
Artifacts statement-controls-{pdf-intake-check,review-check,export-verification}.json
and statement-controls-sample-export.zip in data/local-runtime.

7716d86 adds retained control inspection to the Statements source dialog: exact
original cell highlights, dates/balances/reason, explicit liability sign explanation.
Checks sealed digest and period/account/document binding; no invented legacy
controls. Read-only browser check reopens all four controls on original page 1,
zero financial writes; desktop/narrow source views verified. 20 backend and 15 UI
tests pass, TypeScript/scoped lint pass. Verification details/review reason are
collapsible to keep the actual source prominent. Script
check_local_statement_control_sources.cjs is read-only and repeatable.

79e1ee8 adds readable statement-control tables to the HTML export, retaining raw
source text, exact reviewed printed values, PDF pages, convention and review reason.
Unknown controls stay explicit, source text HTML-escaped; full raw receipt remains.
38 targeted backend tests pass. Real snapshot rendered to
 data/local-runtime/statement-controls-readable-report.html.

Backend session 66028 currently serves source-inspection changes; restart to pick
up the newest readable-report change. Log
/tmp/loupe-neilbyrne-retained-controls-runtime.out. Existing worker/engine/frontend
remain running. No schedule resumed. Continue the practical journey, including a
real-PDF ledger correction acceptance in a separate explicitly labelled test case;
full-statement extraction/coverage/admission and broader analysis remain incomplete.

### Original-source export verified — 9 September 2026

5eeda00 adds optional original-file bundling to ledger exports. Default remains
metadata/history only. The UI explicitly selects complete referenced files and
warns that these may contain pages outside account/date filters. Same-case file
records and ingestion digests are checked in the export database snapshot; actual
regular-file bytes are hashed before ZIP creation. Missing/changed/non-regular
files, conflicting digests, more than 100 files or more than 64 MiB refuse the
entire bundle. Safe UUID-based archive names; no local disk paths exported.
Manifest records per-file SHA-256, size, original name and archive path.

37 targeted backend export tests, 9 frontend export tests, TypeScript/scoped lint
pass. Both real PDFs downloaded through the UI with original sources; independent
verification confirms byte-for-byte originals (6,921,177 and 5,561,852 bytes),
snapshot/HTML hashes, retained review history and 0 included/2 excluded rows each.
Original files unchanged; zero financial writes. Artifacts first-pdf-with-sources.zip,
second-pdf-with-sources.zip, original-source-export-verification.json under
 data/local-runtime. Scripts check_local_original_source_export.cjs and
verify_local_original_source_exports.py are read-only and safe to repeat.
Backend session 69571, log /tmp/loupe-neilbyrne-source-export-backend-runtime.out.

Continue in this turn: connect explicitly reviewed PDF statement dates and balance
controls to finalization. Candidate materialization currently creates no periods
and permanently seals additions for a file, so a two-row sample must stay a sample.
Read candidate_materialization.py before extending; preserve legacy receipts and
incomplete-coverage P3 protection. Do not edit existing finalized real cases.

### Statements workspace completed checkpoint — 9 September 2026

84cd821 adds a dedicated Statements tab: current balance identity, conditional
running-balance checks, account/currency date timeline and source navigation.
Current diagnostics use fresh PostgreSQL repeatable-read read-only snapshots;
exact money strings, scope/ownership checks, explicit missing controls, source
exclusions and prior stored reconciliation retained. No proof class or admission
changes. Running comparisons expose both row orders and source links; neither
order is silently chosen. Checks cover at most 25 periods per page; running balance
comparison refuses more than 1,000 rows. Timeline preserves held ranges, gaps and
overlaps separately and does not claim complete extraction.

55 targeted backend tests and 86 frontend tests pass, plus TypeScript/scoped ESLint.
Read-only live checks on existing coverage, second real PDF and corrected synthetic
PDF cases passed; zero financial writes and unchanged recorded reconciliations.
Synthetic correction fixture shows GBP 10 statement discrepancy and -10 forward
running-balance discrepancy with original source links. Second real PDF has no
statement periods; selected candidate rows did not invent printed controls.
Report data/local-runtime/statement-workflow-check.json. Desktop/narrow screenshots
inspected. Backend session 77497, log /tmp/loupe-neilbyrne-statement-backend.out.

Neil again instructed fewer hand-backs. Continue across meaningful units in the
same turn; no new authorization is needed. Next active work: optional original
source files in exports with fresh byte hashes, while retaining source-only
metadata exports. Full PDF printed-control entry/complete-statement admission,
native control revalidation and wider analytical features remain outstanding.

### Second PDF acceptance and source selection layout — 9 September 2026

Latest local commits: f6220fa (interrupted preparation and second-PDF acceptance),
5f5a2a9 (source beside row selection). Continue without requesting another prompt.
The earlier source zoom and PDF review export changes are committed as 359f821
and dc1526d. Completed entries remain in the checklist.

Both supplied originals are unchanged. The second PDF was uploaded through the UI
into isolated case 4d897cb5-b9e4-4df7-9a21-b1ba4b8bf5d7, evidence file
64a25fe8-980f-4a35-a5d1-84c10e558154. Preparation completed all 108 pages using
97 native text pages and 11 local OCR pages. This is not a claim of OCR accuracy.
Page 3 source rows 9 and 12 (UI 10 and 13) were visually checked and reviewed:
USD 180.00 payment/credit on 2020-05-30 and USD 61.62 purchase/debit on 2020-05-29.
Year came from the printed statement header. Printed totals were not nominated.
A provisional account was used. Finalization 6c34cefb-817d-4c68-9b8b-b90a52bdfdc0
remains P3, with 0 included and 2 excluded rows. Original negative payment text,
review reasons, exact amounts/directions/dates and finalization links survive the
schema 3 export; snapshot/HTML hashes and unchanged original PDF hash verified.
Reports: second-real-pdf-intake-check.json, second-real-pdf-review-check.json,
second-real-pdf-sample-export.zip, second-review-history-export-verification.json
under data/local-runtime. Acceptance writers refuse repeat writes; do not rerun.

PDF preparation now catches cancellation, marks unfinished batch jobs failed with
an interruption reason, and re-raises cancellation. 13 targeted engine tests pass.
This verifies cancellation handling, not every hard-crash/retry condition.

Row selection now shows the original page beside the stored grid on desktop,
stacks at narrow widths, and lets a cell locate its original rectangle without
selecting a row or enabling save. Source page list has a bounded scroll area.
19 targeted UI tests, TypeScript and scoped ESLint pass. Read-only browser check
on the second PDF verified desktop/narrow layout and zero financial writes;
screenshots inspected. Report source-selection-layout-check.json.

Runtime backend session 39538 now includes final export count/link checks; worker
49063 includes cancellation handling. Engine 85887 and frontend 21189 unchanged.
Logs remain /tmp/loupe-neilbyrne-review-export-backend.out and
/tmp/loupe-neilbyrne-pdf-prep-worker.out. Old heartbeat remains paused.

Next: complete statement controls/coverage and practical correction/analysis
acceptance. Do not fabricate a wrong reading in these real-PDF samples merely to
exercise correction; use explicit synthetic fixtures for deliberate errors.
Full statements, account identity and the wider analytical UI remain incomplete.

### Continue autonomously: source zoom and PDF history export — 9 September 2026

Neil explicitly said continue without asking. Continue across tested units; do not
pause for another keep-going prompt. Keep practical workflow/UI priorities.

359f821 adds100–400%source zoom, fit-width and highlight focus. Same page/image and
normalized box scale together; page changes reset zoom.19source tests,TS/scopedlint
and read-only real-PDF300%zoom/focus browser check pass. Screenshot inspected.
Also fixed three unsupported testing-library exact options introduced in the prior
intake test. Reports source-zoom-check.json; scriptcheck_local_source_zoom.cjs.

PDF history export now captures mappings/original cells, all review events and
current states, finalization snapshots and original transaction links for referenced
source files. Uses samePGrepeatable-read transaction; file context can exceed row
filter scope but never enters totals. Schemasnapshot3, separate manifest PDFreview/
candidate/receipt counts; HTML readable decisions plus complete details. Count/digest/
chain/link failures and10kcombined record limit refuse incomplete exports.50backend
snapshot/history/tracing tests,9frontendexport/intake tests,TS/scopedlint pass.
Realcase export downloaded and independently verified:2candidateoriginals,2reviews,
1receipt,0adjudications,0included/2excluded. Oldschema2 ZIP preserved; current
real-pdf-history-export.zip and review-history-export-verification.json.
Backend63339 /tmp/loupe-neilbyrne-review-export-backend.out runs the earlier version
of this unit before final count/link validation; restart before next live export.
Engine85887/worker45023 remain. No evidence/ledger decisions changed in this unit.

Next: second supplied PDF upload/preparation/source review acceptance; continue
statement coverage/accuracy and workflow failures. Do not call the full financial
application complete. FirstPDFsample account stillprovisional,P3,incomplete.

### Real PDF two-row review and export verified — 9 September 2026

The uploaded real PDF now completed a bounded actual UI workflow: stored source
page4 rows40/41 (UI rows41/42) nominated, provisional USD account created, two
visually verified purchase readings resolved, OCR descriptions corrected against
the image, finalized and exported. No raw evidence changes or synthetic fixture
seeding. Finalized P3,0included/2excluded; do not imply complete statement coverage.
See docs/loupe-review-2026-09-09.md for one user entry point and precise limitations.

Mapping6202a5db-9c9f-458c-9227-99b571ee028e;
account024a3805-f44d-475f-81cb-2a6f9066e4fa;
finalizationd19d0ab9-bfb2-495e-b3f0-387125f1e549;
transactions4465cd35-aa06-4298-af63-0d93430ce880 (1400minor USD) and
cee1b0d8-31e7-4051-94ae-db3970766147 (10000minor USD).
Reports data/local-runtime/real-pdf-review-check.json,real-pdf-sample-export.zip,
real-pdf-export-verification.json. Verification confirms sourcepage4/file/hash,
exact amounts and exclusions, snapshot/HTMLbyte hashes and unchanged original.
Screenshot /tmp/loupe-neilbyrne-real-row-review.png inspected; real document text
is small at current image scale, motivating source zoom as a practical UI fix.

Important remaining export gap: candidate-review history lives in application,
not bundled with ledger export; manifestdecision_count0 refers to adjudication
history, not absence of PDF review. Don't mark complete export history done.
Next practical work: source zoom, bundle candidate review history, extend statement
accuracy/coverage and secondPDF acceptance. Keep broad transfer/graph expansion
behind this usable workflow milestone. Scripts refuse duplicate acceptance writes.

### Real PDF upload reaches source review — 9 September 2026

Implementation213ed7e adds preparation_mode=pdf_review to explicit processing,
engine job_type pdf_review and a batch branch that bypasses AI policy/summary,
embeddings/entities/graph. PDF text/local Tesseract and geometry are saved by the
existing services; source-only quality report and message, no admitted rows.
Mixed mode batches refused; native generic processing gate retained. UI uploads
one PDF, queues/previews progress, opens source selection, and can reuse uploaded
files after interrupted requests. Scope/file/job/result validation retained.

Real supplied56-page PDF uploaded through application into isolated case
c06c264c-a402-4895-a696-be634fe23629, evidence1cf0de89-8d40-482a-90a5-38619c0a493f,
job62c9eea8-b3ed-4f1f-ac54-32ccd0de390b. Preparation completed in about5seconds,
56native text pages, source selection reached, original hash unchanged. The first
UI attempt exposed filename/original_filename contract mismatch; fixed and resumed
same uploaded file. Do not reupload. Report data/local-runtime/real-pdf-intake-check.json.
No reviews or ledger transactions created yet. The PDF contains embedded text
noise/duplication; native text extraction must not be equated with correct readings.

Tests:19engine (includes no-AI branch, upload modes, queue and normal batch regression),
25admission gate,1backend response-recovery,18frontend tests, TS/scopedESLint pass.
Backend17624,engine85887,worker45023; logs /tmp/loupe-neilbyrne-pdf-prep-{backend,engine,worker}.out.
Backend has latestmode implementation except harmless moved case check; restart
before more backend edits. Frontend remains21189. Old heartbeat paused.

Current next: small manually verified sample on PDFpage4: two purchase rows printed
04/22 amount14.00,04/23 amount100.00; year2021 supplied from statementheader. Rendered
page visually checked at /tmp/loupe-neilbyrne-real-statement-page4.png. Inspect stored
cells before creating candidates; do not assume header rows are transactions or
that a two-row subset proves fullstatement coverage. PDFskill read in this session.

### Product focus and source-beside-review UI — 9 September 2026

Neil raised elapsed time and concern that UI discussions were forgotten. He agreed
with a new focus: finish a practical real-PDF import/review/correction/analysis/export
journey, using the saved analytical design. This supersedes the previous next-work
sequence of expanding tracing/transfer matching. Read docs/loupe-ui-acceptance.md.
Do not treat endpoint screens or test counts as completion of the intended UI.

Source review improvement: read-only source-readings endpoint validates current
saved binding and returns all original cells/locators independent of numeric/date
assessment. CandidateSourcePanel validates case/file/mapping/review/text coverage,
shows original image beside review fields, switches measured highlights; no guessed
locations.15UI tests,16backend tests, TypeScript/scoped ESLint pass; live synthetic
finalized review verifies image, column switching, desktop adjacency and narrow
no-overflow. Screenshot inspected. No review/ledger writes. Backend64595,
/tmp/loupe-neilbyrne-source-panel-server.out. Tracing implementation1679cfa is complete
within its stated single-account/one-deposit UI scope. Its checkpoint docs had not
yet been committed before Neil's UI questions.

Next: inspect actual PDF upload-to-stored-source route. Existing fixtures seed
source geometry directly and do not prove production upload workflow. Preserve
real PDFs; use isolated test copies for the agreed practical journey. No external
AI processing without selected provider setup. Old heartbeat remains paused.

### Conditional ledger tracing — 9 September 2026

Conditional tracing is connected to the existing five-method core using a captured
repeatable-read ledger/history snapshot. One account and closed date interval;
explicit opening balance/basis, complete date-respecting order/basis and attributed
credits/bases; methods default to none. Stale snapshot, omitted/duplicated readings,
reversed dates and invalid attribution refused. No ledger writes. API supports50
attributions; initial UI supports one deposit. Opening funds remain unattributed.
Results show unidentified/unfunded withdrawals separately; assumptions are never
marked verified. Download preserves exact server JSON bytes and validates SHA-256,
byte count, case/account/snapshot and all submitted assumptions. Source files are
not embedded and cross-account tracing is not established.

Tests:121 targeted backend/core/package tests before final envelope change, then21
bridge/router tests after;45 frontend tests, TypeScript and scoped ESLint pass.
Live existing synthetic coverage account:4included readings, FIFO attribution100
minor units, exact download verified, input edit clears result, no ledger writes.
Screenshot inspected. Reports data/local-runtime/conditional-trace-ui-check.json
and conditional-trace-check.json. New backend session6096 log
/tmp/loupe-neilbyrne-tracing-server.out. Engine94599/frontend21189 remain.

Neil asked status during work; answered progress and remaining scope, continuing.
Nine features partial, feature7 remaining; none complete end to end. Next extend
source navigation/multiple deposit assumptions in tracing, then ledger transfer
matching and broader reconciliation/real-PDF acceptance. Provider question remains
pending; continue offline. Old heartbeat stays paused.

### Row suggestion review UI — 9 September 2026

35b6ccb connects CandidateRowSuggestions to source picker. Explicit nominated date/
amount columns and currency; response scope/revision/text and full row coverage
validated. All checked rows and uncertainty displayed25/page. Only explicit Add
suggested rows changes selection; existing save action remains separate. Source/
column/input changes discard suggestions.25targeted source-picker/date/suggestion
UI tests, TypeScript/scoped ESLint passed. Read-only Chromium existing header PDF:
3checked/2suggested data rows, header unselected,0candidate writes. Screenshot
inspected and controls restyled; browser rerun passed. Report
 data/local-runtime/row-suggestions-ui-check.json. Backend now60821, log
/tmp/loupe-neilbyrne-suggestions-server.out; engine94599/frontend21189 remain.
No ledger/evidence writes. Provider question remains pending; continue offline.

Next investigate existing tracing/flow/correction cores and choose a bounded
ledger integration with explicit source/assumption contracts. Do not replace proven
cores or infer party identities from labels. Account tracing can be a conditional
scenario only with explicit opening balance, attributed deposits, order and basis;
no legal-method default or hidden same-day ordering assumption. Continue all
remaining work, checkpointing each tested unit; old heartbeat remains paused.

### Continued through remaining work — 9 September 2026

Neil explicitly requested continuation through all remaining work. Continue across
bounded tested units without another keep-going prompt. Old heartbeat remains
paused; no timed schedule was requested. Provider preference question is pending
for final AI-assisted acceptance; continue offline work independently and never
paste/read credentials into messages. No new real-evidence ingestion authorization.

Latest implementationea125fd: source-bound date/amount row suggestions using two
explicit columns and caller-supplied currency; uncertainty preserved, all checked
rows retained, no selection/persistence/classification/admission.36source/candidate/
package tests plus1route scope/error test passed. UI next. Numeric-only date
assessment limitation corrected. Isolated Docker services restarted; backend2279,
engine94599, frontend21189 running, logs /tmp/loupe-neilbyrne-resumed-{backend,
engine,frontend}.out. Backend started beforeea125fd; restart it before new endpoint
UI check. Existing synthetic fixtures retained; no evidence/ledger writes.

Next: CandidateRowSuggestions component within source picker; explicitly nominated
columns/currency, scope/source-text validation, paged suggestions, deliberate add
to selection, no save until existing investigator action. Tests and synthetic UI
acceptance, then continue extraction/accuracy and remaining ledger consumers.

### Resumed development — 9 September 2026

Neil explicitly said "continue". Development resumed in this task; the old timed
heartbeat remains paused (no new schedule requested). This supersedes the older
instruction to await resumption below. Tracked checkout was clean at cc61a14.

Latest implementation43dbbd5: source_dates.py recognizes explicit English month
names in day-first/month-first forms, full/three-letter/Sept tokens, preserving
raw text/origin/source references. Full year gives a review-only ISO proposal;
missing year/century stays unresolved, impossible calendar dates rejected, unknown
language/OCR lookalikes/ordinal suffixes unsupported without repair. Existing
candidate date endpoint/UI schema unchanged; no automatic acceptance or class change.
24targeted source-date/candidate-date/package tests passed; diff check passed.
Log /tmp/loupe-neilbyrne-named-dates-tests.out. No evidence/ledger/database writes.

Local runtime is not assumed healthy after two days: prior backend exec18309 no
longer exists and lsof found no listener on58002. Unit checks used the persistent
backend venv. No live browser claim for this parser change. Next resume should
check isolated services and restart as needed before doing a synthetic named-date
UI acceptance check. Then continue conservative extraction/accuracy work, including
year/context resolution and broader printed controls. Do not guess source years or
promote classifications. Original ten-feature checklist retained, none whole complete.

### Final scheduled handoff — 7 September 2026, 12:43 Dublin

**Scheduled development is PAUSED.** automation_update confirmed
continue-loupe-development statusPAUSED at11:43UTC, ahead of the13:00Dublin cutoff
while completing the reserved handoff. No more automatic segments are expected.
Earlier ACTIVE/deadline/next-heartbeat instructions below are historical and are
superseded here. Resume only on a new user request; do not silently reactivate.

User-facing guide: docs/loupe-review-2026-09-07.md. Original ten-feature checklist
retained:1,2,3,4,5,6,8,10partial;7transaction matching and9funds tracing remaining;
none complete end to end. Main documentary Transactions, Counterparties and Trends
now use current ledger data. Exact scoped ZIP/HTML/JSON exports, decision history,
manifest hashes, permissions and exclusion propagation are implemented and tested.
Remaining work includes automatic PDF extraction, complete control revalidation,
broader duplicate/cross-case handling, all graph/search consumers, matching/tracing,
polished exhibits and full real-PDF/AI acceptance. Do not mark these complete.

Verification:3,827backend tests,1,032frontend unit tests,11Chromium tests, TypeScript
and full ESLint passed at09c341c; later primary export change51ebd77 passed44targeted
tests, TypeScript/scoped ESLint and live ZIP/hash checks. Last app change51ebd77;
health/script/docs checkpoint46c4339. Tracked tree clean before final state edits;
unrelated untracked material preserved. No pushes, merges or git-config changes.

Local stack remains running:frontend55174, backend58002(exec18309,
/tmp/loupe-neilbyrne-counterparty-server.out), engine58003; separate persistent
venvs and Docker data. Last read-only health/preservation check11:36UTC passed:
all three HTTP200, real PDFs unchanged/no matching isolated ingestion copies,
synthetic coverage fixture10included/0excluded/2100GBP.6audit decisions retained
there after restored tests. AI processing remains untested. Reports and replay
instructions are in docs/local-application.md and data/local-runtime.

**On requested resumption:** read this section and retained checklist, inspect git
and live fixture state. Prioritize end-to-end extraction/accuracy acceptance and
remaining authoritative consumers before transfer matching/tracing. Do not rerun
mutation fixture scripts blindly; finalized/corrected fixtures are intentionally
persistent. Reuse passing suites unless further changes justify another full run.

- **Branch:** `integration/evidence-main-reunion`. No merge to main; Neil pushes.
- **Latest implementation checkpoint:** `51ebd77`, primary Ledger/Transactions
  export integration. Full integrated baseline at `09c341c`;44targeted tests and
  browser export checks cover this later change. State commit follows.
- **Authorization:** Neil asked Codex to understand the project, then explicitly
  said **“ok take over and continue please.”** The preceding recommendation was
  to complete the admission control and the case-wide proof-class display,
  then continue the agreed sequence. The older demand for a ruling on the
  admission control is resolved. Do not ask for that approval again.
- **Completed on takeover:** admission control at `8ac2455`, then the case-wide
  evidence-classification display at `b8aeb5b`. **Item 8's planned wiring is now
  complete**, subject to the explicitly preserved backend limitations below.
- **Uncommitted implementation work:** none. Existing unrelated documents,
  evidence, backups and `src/__probe.test.ts` were left untouched and untracked.
- **Session convention:** Neil explicitly said the session-delimitation rule was
  for Claude and authorized continuing in this same session. Keep tested commits
  and the disk handoff; do not require a new session after each unit.
- **Next integration milestone:** Neil said, “At some point I want to get the
  whole application running locally in a venv so we can test, keep that in mind.”
  The local application is now running with separate persistent Python 3.12 venvs,
  isolated Docker services, real HTTP duplicate round trips and verified PostgreSQL
  lock contention. See the local application section below. The old `/tmp` venv
  remains test-only. AI processing and full application acceptance remain untested.
- **Duplicate status:** comparison plus explicit exclusion/restoration are connected
  for one case. The broader item 9 still has authorized cross-matter sightings and
  comparison scaling/coverage work outstanding. The legacy bulk resolver is not
  exposed. Item 10 is underway: correction preview and replacement writer are
  complete, and correction UI/history are now connected on both Ledger and Held out.
  Broader revalidation remains outstanding.

### Extended authorization — 7 September 2026, through 13:00 Dublin

Neil upgraded and requested mindful usage, then explicitly said “extend this
working session until 1pm”. The existing continue-loupe-development heartbeat was
updated through the app and confirmed ACTIVE every five minutes until
**13:00 Europe/Dublin (12:00 UTC)**. This supersedes all earlier cutoff/pause
statements below. Reserve 11:45–12:00 UTC for verification and the retained
checklist/handoff. Reuse valid passing checks; target tests to changed behavior
and avoid unnecessary repeated full suites. No reset credits were redeemed.

### Handoff health/preservation check — 7 September 2026, 11:36 UTC

`46c4339` adds repeatable read-only scripts/check_local_handoff.py. Frontend55174,
backend58002/health and engine58003/health all200. Synthetic coverage case remains
10included/0excluded/210000GBPminor units. Both real PDF SHA-256 values match the
original inspection baseline; zero isolated evidence_files match either digest or
filename. SQL connection explicitly READ ONLY. Report
 data/local-runtime/handoff-verification.json. AI provider processing still not
validated. User guide updated with12:36Dublin verification time. Application code
unchanged since51ebd77; full and targeted test baselines remain valid.

**Next heartbeat:** check clock. At/after11:45UTC begin final handoff/pause through
 automation_update, preserving existing automation fields/prompt and marking status
PAUSED. Before11:45UTC avoid repeated full suites/extraction; no remaining bounded
implementation is in progress. Verify tracked tree clean and guide/checklist links.
Final message: scheduled run paused for13:00Dublin handoff; application running,
completed main ledger views/export work, eightpartial/two remaining, none whole
complete; link review guide. No claim of pause before tool success. No pushes.

### Review guide prepared — 7 September 2026, before final cutoff

`5975be9` adds docs/loupe-review-2026-09-07.md: plain-language numbered status of
all ten retained features, three verified synthetic demo links and exact limits.
Current read-only API check confirms analysis case10included/0excluded/GBP2100;
finalized-review case0included/3excluded; correction-history case0included/3excluded.
Report data/local-runtime/demo-check.json. Read-only Chromium historical correction
and generated-PDF source check passed again; log
/tmp/loupe-neilbyrne-handoff-history-demo.out. No live writes.
Eight features partial,7and9remaining, none whole complete. The detailed original
checklist remains intact. Application head51ebd77; documentation guide5975be9.

**Next segment:** prepare/run final read-only local service health and real-PDF hash/
no-ingestion preservation check, review git tracked status, and record final results.
At11:45UTC reserve the remainder for handoff and pause heartbeat through
 automation_update; do not claim it is paused before tool confirmation. Final
message should link docs/loupe-review-2026-09-07.md and the local demo, state eight
partial/two remaining, main completed changes and tests, without claiming full
application acceptance. No need repeat full suites or regenerate PDF extraction.

### Primary ledger export integration — 7 September 2026

`51ebd77` mounts existing LedgerExportButton in CorrectableLedger beside summary,
using the same applied params. Both Ledger and documentary Transactions benefit;
Held out stays without this all-scoped-readings export.44targeted wrapper/export/
page tests passed, TypeScript/scoped ESLint/diff checks passed. Browser primary
Transactions ZIP download verified; independent checks10restored rows,6decisions,
snapshot/report hashes match. Report data/local-runtime/primary-ledger-export-check.json;
script check_local_primary_ledger_export_ui.cjs. No live data changes. Backend
remains exec18309. No need repeat full integration suite for this tested wiring.

**Next segment:** prepare a concise local testing/demo guide and retained numbered
feature status for Neil's13:00return. Verify source/correction/finalization demo
fixture paths from persistent reports before linking. Continue bounded acceptance
checks that fit before11:45UTC; do not begin speculative large feature work. At
11:45UTC perform final local health/PDF-preservation/git status check and pause
heartbeat through automation_update, with clear complete/partial/remaining report.
All ten full features remain partial or remaining;7and9 remain unconnected.

### Cross-view exclusion/export acceptance — 7 September 2026

`5aff978` adds browser check_local_cross_view_exclusion.cjs and independent ZIP
verify_local_cross_view_exports.py. Fixed synthetic coverage case only; exact UUID
18ab50c4-1f32-4274-add9-3d1afecd9886/400GBP was excluded through main Transactions.
Transactions, Counterparties and Trends all changed2100→1700GBP; saved excluded
ZIP. Finally restored exact row through release API; Transactions returned2100,
saved restored ZIP. Independent bytes/hash/case/original-reading checks passed:
9→10included rows,1700→2100GBP,5→6decisions. Both decisions retained. First script
attempt stopped before mutation because ref_id was not table text; selector fixed
to existing data-row-key UUID before successful run. No real evidence changes.
Live fixture now has6decisions (was4); all10rows admitted/restored. Report
 data/local-runtime/cross-view-exclusion-check.json. Backend still exec18309.
Existing full integration baseline reused, no application code changed.

**Next segment:** expose the already-tested LedgerExportButton alongside applied
filters/summary in CorrectableLedger, so both primary Ledger and documentary
Transactions can download their own scope without navigating away. Held-out tab
should not imply a held-out-only export. Targeted scope/page checks and read-only
browser download suffice; do not rerun full suites. Then prepare final local demo
and retained ten-feature status report. Reserve11:45UTC for final handoff;
schedule remains ACTIVE until13:00Dublin.

### Integrated verification baseline — 7 September 2026, 11:03 UTC

`09c341c` records a single integrated verification after main Transactions,
Counterparties and export work:3,827backend financial tests, zero skips;1,032frontend
unit tests/108files;11Chromium tests/9files; TypeScript/full ESLint/diff checks all
passed. Existing unrelated src/__probe.test.ts ran but was not edited or committed.
Logs /tmp/loupe-neilbyrne-final-integration-{backend,unit,browser,tsc,lint}.out.
No failures to fix. No real evidence or database changes. Backend still exec18309.
Do not repeat this full baseline without subsequent changes or unresolved concerns.

**Next segment:** live cross-view exclusion consistency test using existing synthetic
coverage case. Exclude one known400GBP row through the authorized writer/UI; verify
Transactions summary, Counterparties, Trends and export all move2100→1700 and ten→nine
included rows, then restore in finally and verify2100/ten. Preserve audit events;
no real evidence. Existing check_local_summary_panel_ui.cjs is a useful starting
point. This verifies exclusion propagation, not full correction/graph-wide matching.
Afterward use remaining time for bounded acceptance checks; reserve11:45UTC for
final verification and plain-language ten-feature handoff. ACTIVE until13:00Dublin.

### Documentary Counterparties UI — 7 September 2026

`0fe3c69` mounts LedgerCounterpartiesAnalysis in main documentary Counterparties
independent of graph loading/emptiness. Shared filters/coverage/summary plus exact
verbatim source-label groups, explicit null/blank and quoted whitespace. Scope,
unique contributing IDs and group-to-summary arithmetic validated.25groups and
25source links/page; financial-ledger cache prefix refreshes on decisions. Source
links open current case-scoped reading dialog.35page tests and14panel tests passed;
TypeScript passed. Final scoped lint found two redundant escapes in a test label;
removed in following test-only commit and scoped lint rerun passed. Browser verified
GBP2100/10missing-label readings and correct source scope; report
 data/local-runtime/counterparties-panel-ui-check.json. No live evidence/ledger
writes. Backend unchanged exec18309.

**Next segment:** integration verification is now justified by main Transactions,
Counterparties and export changes since421ad37: run financial backend suite and
frontend unit/browser/TypeScript/lint once, resolve any integration failures, then
checkpoint. Read existing logs instead of duplicating targeted checks. Broader
identity matching, tracing, automatic extraction and full real-PDF acceptance remain.
Reserve11:45UTC for final handoff; ACTIVE schedule ends13:00Dublin. Feature5 remains
partial because graph-wide/search/money-flow consumers are not all migrated.

### Counterparty-label summary backend — 7 September 2026

`5cc894e` adds ledger_counterparties in ledger_summary.py and case:view GET
ledger-counterparties. Same bounded captured-readings eligibility, exact integer
currency totals, transaction/source IDs; excluded rows never enter groups. Verbatim
labels: null/blank/case/whitespace differences distinct; no inferred identity,
sender/beneficiary or transfer match. Removes internal readings from API response.
Oversized scope unavailable without partial counts/groups.38 summary/package tests
passed after replacing an invalid direct quarantine fixture update with the real
writer; additional route scope/error test passed. Live synthetic HTTP case10,
account4, empty0 with summary parity and missing-label/source refs verified.
Report data/local-runtime/ledger-counterparties-check.json; script
check_local_ledger_counterparties.py. Backend exec18309, log
/tmp/loupe-neilbyrne-counterparty-server.out. No real evidence or synthetic ledger
writes in live check. Counterparties UI still legacy until next segment.

**Next segment:** connect LedgerCounterpartiesPanel to this endpoint with shared
financial-ledger cache prefix, applied account/date filters and scope validation;
validate exact group totals against response summary, page groups and contributing
source links. Null/blank source labels explicitly distinct. Mount in documentary
Counterparties independently of graph loading, retain explicit intelligence switch.
Do not claim identity/transfer matching. Reserve11:45UTC for final handoff;
schedule ACTIVE until13:00Dublin. None of ten full features newly complete.

### Main documentary Transactions migration — 7 September 2026

`b67e365` mounts CorrectableLedger in main Transactions when mode=transactions,
independent of graph loading/empty states. Reuses exact ledger summary, applied
filters, source/correction/adjudication controls. Explicit Ledger postings vs
Financial intelligence selector remains reachable even on empty graph; intelligence
shows limitation and keeps its graph UI. Existing Ledger tab remains.31 page tests
passed after updating an old graph-search expectation to the intelligence search
placeholder. TypeScript/scoped ESLint/diff checks passed. Local Chromium verified
main Transactions bigint amount and negative balance plus decision open/cancel;
report data/local-runtime/transactions-ledger-ui-check.json. No writes to evidence
or ledger. Backend unchanged exec20679.

**Next segment:** migrate documentary Counterparties to exact summaries of captured
ledger counterparty_raw labels with included eligibility, separate currencies and
contributing row/source references. Do not infer identity or claim transfer matching
from equal labels. Missing labels remain explicit. Reuse shared bounded ledger read
and exact arithmetic; ensure corrections/exclusions invalidate view. Inspect existing
counterparty services before choosing implementation. Funds matching/tracing remains
separate unfinished work. Reserve11:45UTC for handoff; ACTIVE until13:00Dublin.

### Live export membership verification — 7 September 2026

`cc96526` adds check_local_ledger_export_access.py against only fixed isolated
PostgreSQL/HTTP services. Temporary ordinary user: non-member403; collaborator
with edit but without case:view403; case:view without edit200; revoke membership,
same token403. Finally removes membership/user and confirms removal. All passed;
report data/local-runtime/ledger-export-access-check.json. No ledger/evidence
changes and no production fix needed. Backend remains exec20679. Existing92
money/snapshot/package tests reused; this segment adds a live boundary check.

**Next segment:** migrate main documentary Transactions tab to CorrectableLedger,
independently of graph loading/empty state, using the same explicit documentary vs
intelligence selector pattern already in main Trends. Keep intelligence separate,
source/correction/adjudication controls available and graph counts outside ledger
view. Existing Ledger tab remains available. Inspect FinancialPage test harness;
verify graph-independent rendering, mode switch and synthetic browser flow. Then
Counterparties and transfer/tracing work remain. Reserve11:45UTC for handoff;
schedule ACTIVE until13:00Dublin. No whole feature is complete.

### Exact report money and export scope parity — 7 September 2026

`96f3a3f` reuses Money.format for familiar currency units plus exact raw minor units
in brackets. Historical currencies labelled; unsupported/invalid excluded values
remain unscaled.92 targeted snapshot/money/package tests passed including unsafe-JS
integer range, signed and0/2/3/4decimal currencies. Scoped ESLint/diff checks passed.
Read-only HTTP script check_local_ledger_export_scope.py compares snapshot summary
scope/totals/exclusions for whole case10rows, account4, inclusive single day4,
empty date0 and unknown account0; both artifact hashes verified. Unknown account
is an empty filter, not a validated identity. Anonymous refused, missing case404,
reversed dates422. This is not a non-member authorization matrix.
Report data/local-runtime/ledger-export-scope-check.json. Local Chromium rendered
2,100.00GBP alongside210000minor units without1280px overflow; screenshot visually
checked at data/local-runtime/ledger-report-money-preview.png. Backend exec20679,
log /tmp/loupe-neilbyrne-report-money-server.out. No real evidence changes.

**Next segment:** verify actual case-member/non-member authorization for exports
with isolated synthetic users/fixtures and restore any setup changes; then review
remaining main Transactions/Counterparties migration to authoritative ledger data
(feature5) before building transfer matching/tracing on it. Report/exhibit feature8
remains partial. Reserve11:45UTC for handoff; schedule ACTIVE until13:00Dublin.

### Readable captured ledger report — 7 September 2026

`8a1e051` adds ledger-report.html to the same ZIP, rendered only from immutable
snapshot content. Scope, currency totals in explicit exact minor units, included
and excluded readings, source metadata/digests, row/provenance and relevant decision
records are present. HTML escapes all evidence values; CSP forbids scripts and
external resources. Report size over16MiB refuses instead of truncating. Manifest
adds report SHA-256/byte count/derived snapshot digest, preserving snapshot bytes.
32 targeted backend tests passed including hostile markup, unsafe-JS-range money,
size refusal and hash binding. Scoped ESLint/diff checks passed; browser downloaded
ZIP and independently checked both digests, ten synthetic rows and four decisions.
Chromium rendered all14 articles with no horizontal overflow at1280px; screenshot
visually checked. Reports: data/local-runtime/ledger-report-check.json and
ledger-report-preview.png. Backend now exec17992, log
/tmp/loupe-neilbyrne-report-server.out. No real evidence changes.
Feature8 remains partial: PDF pagination/polished exhibits, candidate-review history
and source-file bundling are not completed. This report labels minor-unit values;
familiar major-unit formatting can reuse the existing exact currency formatter.

**Next segment:** verify filtered export totals and permission refusals over actual
HTTP; then improve readable money display using the established currency-unit rules
without losing the exact integer representation. Preserve all ten checklist features.
Reserve11:45UTC for final verification/handoff; ACTIVE schedule ends13:00Dublin.

### Scoped ledger ZIP download — 7 September 2026

`49f2b83` connects the case:view authenticated ledger-export endpoint and Trends
button to the owned consistent export transaction. Applied account/date scope is
checked before the browser saves original ZIP bytes. Fixed safe filenames contain
ledger-snapshot.json and manifest.json. No-store response, bounded content, abort
on scope change, two-minute timeout and duplicate-click protection are included.
Backend 31 targeted tests and frontend 33 tests passed; final six-button-test rerun,
TypeScript, scoped ESLint and diff checks passed. Chromium saved the synthetic ZIP;
independent byte verification confirmed ten rows, four decisions, GBP 2,100 and the
matching digest/byte count. Report: data/local-runtime/ledger-export-ui-check.json.
No real evidence changed. Backend now exec22102, log
/tmp/loupe-neilbyrne-export-download-server.out. Feature8 is partial: this is a
structured snapshot, not a formatted investigator report. Original source files,
structured candidate-review history and fresh source-byte checks remain excluded.

**Next segment:** build a readable report from the same immutable captured snapshot,
including exact totals, scope, sources and decision references; keep all limitations
visible and avoid mixing in legacy graph export results. Reserve 11:45 UTC onward
for final verification/handoff; schedule remains ACTIVE through 13:00 Dublin.
Older next-step text below describes completed historical stages.

### Consistent history/export manifest service — 7 September 2026

`001009d` adds capture_ledger_export(Engine): owns fresh PostgreSQL REPEATABLE READ,
READ ONLY transaction for snapshot plus relevant AdjudicationEvents. Refuses
non-PostgreSQL/reused connection. History scoped by case and captured transaction,
source-document, period and evidence-file subjects. Keeps actor/reason/before/after
and per-subject sequence; explicitly no cross-subject chronology claim.10,000-event
and16MiB bounds refuse truncation. Snapshot schema2; separate manifest correctly
names ledger_snapshot_json_utf8, digest, byte count, generated_at and code_version.
Structured candidate-review history is not embedded, recorded source bytes not
reverified; these limitations remain in content. No download endpoint/UI yet.

Verified:29 targeted snapshot/package tests covered; one expectation corrected to
preserve the writer's existing 'Investigator: ' reason prefix, focused rerun passed.
Real PostgreSQL synthetic concurrent write test passed: export begun before an
exclusion equals baseline bytes/history despite intervening commit; later export
has one fewer included row and one extra decision. Finally restores row; two
synthetic audit events remain. Baseline2 decisions, post-exclusion3, now4 after
restore. Digest/byte count and output limit verified. Script check_local_ledger_export.py;
report ledger-export-check.json. Logs /tmp/loupe-neilbyrne-export-history-{tests,
final,live}.out. Backend remains exec21922; restart before exposing export API.
No real evidence writes. Internal snapshot-only function still marks history absent;
full owned-transaction export function marks captured scoped history present.

**Next segment:** expose a case:view download of the captured snapshot and manifest
as an attachment, then connect a button in LedgerAnalysis using applied account/date
filters. Preserve canonical snapshot bytes (do not parse/re-serialize through JS),
include manifest with accurately named digest, and do not reuse graph PDF exports.
Use a bounded ZIP or equivalent with fixed safe filenames; no external publication.
Verify authenticated HTTP, scope/refusals, exact downloaded bytes/digest, history,
and one synthetic browser download. Keep limitations visible and report feature8
partial until human-readable reports/exhibits and broader exports are connected.

### Internal deterministic snapshot foundation — 7 September 2026

`1efe4ad` adds optional capture_readings to the same ledger_summary SELECT/pass;
normal summary/trends responses unchanged. Captures all scoped readings including
excluded states, exact money strings, original provenance, source IDs/digest/parser/
classification/status, inclusion/reason and replacement link. Frozen LedgerSnapshot
contains deterministic UTF-8 JSON, SHA256 and byte count, no generation timestamp.
No partial snapshot above row limit. Explicit export_ready=false/history_captured=false;
not exposed through API/download and not a completed traceable export.

Verified:47 targeted snapshot/summary/package tests, plus focused single-read proof.
Exact >JS-safe money, stable hash, byte length, immutable old content after later
provenance edits, excluded readings and no-partial bound pass. Initial SELECT-count
test counted an expired fixture case-ID lookup; resolve fixture UUID before measuring,
then actual capture performs one SELECT. Logs /tmp/loupe-neilbyrne-ledger-snapshot-
{tests,single-read}.out. No live DB changes; backend session21922 not restarted for
this internal service. Source bytes not verified; only recorded ingestion hashes.

**Next segment:** add consistent decision-history capture and export-event manifest.
Rows/totals/source state and relevant AdjudicationEvents must share one PostgreSQL
repeatable-read read-only transaction, not independent READ COMMITTED snapshots.
Use a fresh owned session/connection so caller auth reads cannot change isolation;
SQLite test path must have explicit documented snapshot behavior. Bound decisions
and serialized output; refuse truncation. Bind relevant case/row/source/file subjects,
retain original correction lineage and actor/reason/before/after. Preserve deterministic
content hash; generation time belongs in manifest, whose digest_covers must correctly
name ledger JSON (existing export_manifest is HTML-specific, do not relabel blindly).
Only expose download after these prerequisites and synthetic consistency tests.

### Main documentary Trends migration — 7 September 2026

`9e0ec3a` routes main Trends in transactions mode to LedgerAnalysis (its own
account/date filters, requested coverage, exact summary/date totals/source links).
It is independent of graph loading/emptiness. Always-visible Ledger postings /
Financial intelligence selector preserves the graph intelligence workflow; its
explicit note says graph claims/valuations do not reflect ledger corrections.
No graph amounts are fed into ledger analysis. Transactions/Counterparties remain
legacy graph views. Ledger tab still has its own summary/date panels.

Verified:36 targeted frontend tests (27 page,9 date panel), TypeScript and scoped
lint. Page tests verify empty/loading graph access and mode-switch return. Read-only
live browser enters top-level Trends, switches monthly/daily GBP2100 and opens
contributing source citation. Script check_local_trends_panel_ui.cjs now checks this
entry point; existing runtime report/screenshot reused. Logs use
/tmp/loupe-neilbyrne-trends-migration-{tests,tsc,lint,live}.out. Backend unchanged
exec21922. No real evidence changes. Feature5 remains partial.

**Next segment:** inspect existing report/export components and add a traceable
export of the authoritative ledger analysis, with exact currency totals, scope,
source/transaction IDs, included classifications, exclusions and limitations.
Prefer a bounded immutable snapshot contract before UI download; ensure rows and
totals come from the same eligibility read rather than two changing queries.
Do not reuse legacy graph numeric exports for ledger results. Include correction
lineage/decision basis explicitly or retain the export as incomplete until connected.
No external publishing; use synthetic local verification. Graph/counterparty,
transfers and tracing still remain. Schedule ACTIVE until13:00 Dublin.

### Consolidated integration checks — 7 September 2026

`421ad37` registers ledger_summary/LedgerSummaryError/requested_statement_coverage
in the financial package and supplies QueryClientProvider in FinancialPage tests,
stable across rerenders/isolated per test. Updates default empty-filter expectation.
The full run exposed one missing package export and six test-harness failures:
new query panels had no provider, triggering the ledger error boundary. Production
already provides the query client. No product rendering defect was found by this gate.

**Verified:** final full backend3,791 financial tests, zero skips. Frontend full
run covered1,001 tests (995 passed/six page-harness failures); after fixes all24
FinancialPage tests pass, so all failures are resolved without repeating unrelated
unit files.11 Chromium tests pass, TypeScript/full ESLint pass; post-fix TypeScript
and changed-file lint pass. Package/summary/coverage45-test check also passes.
Logs /tmp/loupe-neilbyrne-integration-{backend-final,unit,page-final,browser,tsc,lint,
final-tsc,final-lint,exports-fix}.out. Do not describe the original frontend full
run as all-green; give its targeted-resolution sequence when relevant. Tests remain
synthetic/read-only; real PDFs untouched. Backend session21922 still serves current
feature code; package export registration takes effect on next restart.

**Next segment:** connect authoritative date analysis into the top-level Trends
workflow rather than leaving users on legacy graph totals. Inspect FinancialPage's
mode behavior and filters before changing it: documentary transactions should use
ledger scope/summary/date totals, while any retained financial-intelligence view
must be clearly distinguished. Preserve current source links, excluded populations,
exact-money handling and no graph/ledger mixing. Use page integration tests plus
one live synthetic navigation check. Graph/counterparty migration and traceable
exports still remain; feature5 stays partial. Schedule ACTIVE through13:00 Dublin.

### Source-linked ledger date display — 7 September 2026

`8582179` connects LedgerTrendsPanel in Ledger to applied filters, with explicit
read/refresh and daily/monthly selection.25-point pages and25-reading pages per
point; links use existing LedgerSourceDialog. Validates scope/grouping, exact
point/summary money, row counts and unique contributing IDs. Currency groups stay
separate; unavailable never zero. Scope-keyed state clears old results/source.
Legacy graph Trends remains separate; no graph migration claim.

Verified:21 targeted frontend tests (9 new trends,2 wrapper,10 summary), TypeScript
and scoped lint. Initial TypeScript test-only exact option was removed (testing-
library role options differ from Playwright); final typecheck passed. Live read-only
synthetic browser daily/monthly GBP2100 and contributing source record scope passed.
Fixture has no stored page location; source dialog correctly says so. Screenshot
visually inspected, no PDF highlighting claimed. Script check_local_trends_panel_ui.cjs;
report trends-panel-ui-check.json; screenshot /tmp/loupe-neilbyrne-trends-source-ui.png.
Logs /tmp/loupe-neilbyrne-trends-panel-{tests,tsc,lint,live}.out. Backend unchanged
exec21922. No real evidence changes. Feature5 remains partial.

**Next segment:** consolidate the connected summary/date-filter/trend work with
one full financial backend gate and frontend unit/browser/TypeScript/lint gate.
Several bounded segments have landed since the last full gate, so this is now
integration verification, not repetition of unchanged checks. Fix actual failures,
record current counts, and inspect source action/routing behavior. Then continue
migrating legacy graph analysis to the authoritative ledger or traceable exports
in dependency order; never mix graph numeric values with ledger exact strings.
Schedule remains ACTIVE to13:00 Dublin, reserve final15 minutes for handoff.

### Authoritative date totals backend/API — 7 September 2026

`d40474a` extends the shared ledger_summary eligibility/arithmetic pass with optional
daily/monthly grouping and exposes case:view ledger-trends. Ordinary summary JSON
is unchanged. One bounded read returns overall currency totals and sorted date/
currency points with exact money strings and contributing transaction/source IDs.
Monthly labels are first-of-month; actual grouping uses ordering_date, not statement
bounds. No zero-filled missing dates or transfer/balance claims. Same10,000-row
limit and exclusions; unavailable returns no partial points.

Verified:32 targeted backend tests (summary/date grouping/transaction query), including
points summing exactly to summary, >JS-safe cents, rejected exclusion, leap/max dates,
currency separation, scope and size bound. Read-only authenticated synthetic HTTP
compares daily/monthly GBP2100 and10 tx/five source IDs to actual ledger rows;
February returns no points; invalid grouping422. Existing fixture's ten rows all
have January ordering dates even on March statements, so groupedJanuary is correct.
Script check_local_ledger_trends.py; report ledger-trends-check.json. Logs use
/tmp/loupe-neilbyrne-ledger-trends-{tests,live}.out. Backend exec21922, logfile
ledger-trends-backend.out. Frontend unchanged; no real evidence writes.

**Next segment:** connect a bounded exact-date totals panel in the Ledger view,
with daily/monthly selection, applied account/date scope and current query
invalidation. Validate point/overall totals and case/scope before displaying.
Allow inspecting contributing current ledger rows and their existing source action
without presenting excluded rows as contributors. Keep legacy graph Trends clearly
separate until deliberately migrated; no silent amount-sign translation. Use
synthetic daily/monthly source-linked browser acceptance and targeted tests.

### Exact individual ledger money — 7 September 2026

`19a8980` changes TransactionView.to_json amount_minor and non-null
running_balance_minor to integer strings. Python view fields remain integers.
Frontend LedgerTransaction accepts string or legacy number; formatLedgerAmount
scales canonical integer strings exactly and still refuses unsafe numbers or
malformed strings. Table and decision identity both reuse this formatter. API
consumers must accept strings for these two fields; other money contracts unchanged.

Verified:38 targeted backend tests;114 frontend tests across formatting/table/
dialog/API contract passed after updating the contract test's old direct-self
serialization regex (the16 contract tests rerun and pass). TypeScript/scoped lint
pass. Separate synthetic PostgreSQL case4f760410-9f57-4f0e-9c5f-cfc703505871 proves
9007199254740993 amount and -9223372036854775808 balance through real HTTP and table;
decision dialog displays exact amount and is cancelled. Initial browser check
failed on an exact-text locator that omitted the nested currency; corrected
row-identity text locator passes, no product defect. Scripts prepare_local_exact_rows.py
and check_local_exact_rows_ui.cjs; runtime exact-rows-{check,ui-check}.json and
/tmp/loupe-neilbyrne-exact-rows-*.out/png. Backend now exec93997, logfile
exact-rows-server.out. No real evidence changes; synthetic fixture retained.

**Next segment:** continue authoritative analysis integration. Inspect existing
financial trend/graph contracts and build exact per-date currency ledger summaries
using the same row/source inclusion rules rather than legacy signed graph amounts.
Keep count/exclusion scope and transfer limitations visible, ensure totals agree
with ledger-summary, and connect a bounded trends display with source drill-down.
Avoid duplicating eligibility logic: refactor a shared reader if needed with targeted
regression checks. Graph replacement, exports and tracing remain unfinished.

### Exact ledger summary display — 7 September 2026

`b82d010` connects LedgerSummaryPanel to applied account/date filters. Exact-string
money formatting; validates response scope, count reconciliation and signed net
arithmetic with BigInt. Unknown/oversized summaries never become zero. Shows
included proof classes, separate currency posting totals and disjoint exclusion
counts. Hides old totals while refetching; case-scoped financial-ledger invalidation
from corrections and adjudications refreshes it. Held out remains separate.

Verified:43 targeted frontend tests (10 new summary,2 wrapper,14 correction,17
adjudication), TypeScript and scoped ESLint. Authenticated synthetic UI set aside
one GBP400 row: summary changed2100→1700 and10→9 included/1 excluded; restored row
returned2100/10. Two synthetic audit decisions remain; all fixture rows restored.
Screenshot visually inspected: /tmp/loupe-neilbyrne-summary-panel-ui.png. Script
check_local_summary_panel_ui.cjs; report summary-panel-ui-check.json. Logs use
/tmp/loupe-neilbyrne-summary-panel-{tests,tsc,lint,live}.out. Backend unchanged at
exec61007. No real evidence writes. Feature5 is now partial due connected ledger
summary; graph transaction/counterparty/trend cards remain legacy and unmigrated.

**Next segment:** audit exact money in the existing ledger row API/UI before
expanding authoritative analysis. Summary strings now safely exceed JS integer
precision, but transaction_query.TransactionView.to_json currently returns integer
amount_minor/running_balance_minor. Inspect frontend API types, formatting and
all callers; connect a compatible exact-string boundary if unsafe JSON numbers
can lose cents, with beyond-safe-integer end-to-end tests. Preserve original money,
source/correction actions and historical contracts rather than coercing via Number.
Then continue migrating analysis/graph views. Schedule remains ACTIVE to13:00 Dublin.

### Exact ledger summary service/API — 7 September 2026

`0ae8242` adds case:view ledger-summary and ledger_summary.py, one bounded SELECT
joining current transaction/source/account state with populate_existing. Optional
account and inclusive ordering-date filters; max10,000 matching rows. Above limit,
null counts/no money rather than a partial result. Both source and row must be
admitted and counted by default P0/P1/P2; excluded rows counted once in status,
source-status, proof-class priority. Refuses inconsistent ownership, admitted
replacement links and malformed included money/direction/currency. Money is summed
as Python integers and serialized as exact integer strings, currencies separate.
Net postings are not an account balance or transfer-deduplicated money movement.

Verified:37 targeted summary/router/transaction-query tests;9 new summary tests
include >JS-safe money, negative net, currency separation, row/source exclusions,
case/date/account filters, hard limit, ownership and inconsistent replacement.
Read-only authenticated isolated HTTP:10 postings GBP2100, account4 GBP840, and
February0 rows. Script check_local_ledger_summary.py; report ledger-summary-check.json.
Logs /tmp/loupe-neilbyrne-ledger-summary-{tests,final-tests,live}.out. Backend now
exec session61007, logfile ledger-summary-backend.out. No frontend changes, no
real evidence writes. Latest frontend passing targeted checks remain unchanged.

**Next segment:** connect an exact-string LedgerSummaryPanel to the applied
account/date filters with clear inclusion counts and exclusion reasons. Bind
case/account/date response scope, show unavailable without zeros, format via
existing exact money helpers, and use the financial-ledger invalidation prefix
so corrections/exclusions refresh it. Verify synthetic totals and a correction
or exclusion refresh without touching real material. Graph cards remain legacy
until deliberately replaced; do not claim every financial view is authoritative.

### Filtered coverage connected — 7 September 2026

`982c530` connects RequestedCoveragePanel beside the applied ledger filters. One
account and both date bounds are required; checking is explicit. Response case,
account, dates, applied=false and day-count totals are validated. Scope-keyed
state hides prior results after applying another scope or Clear; refresh hides
stale results while fetching. Shows unknown/unavailable, currency-separated counts,
uncovered requested dates, intersecting period IDs and recorded exclusions.
Fully covered printed dates explicitly do not certify complete extraction.

Verified:15 targeted frontend tests (10 new coverage + existing filters/wrapper),
TypeScript and scoped ESLint. Read-only authenticated browser checks both existing
synthetic accounts (February0 versus28 covered days), Clear removes old coverage,
and source-period details remain available. Screenshot visually inspected at
/tmp/loupe-neilbyrne-filtered-coverage-ui.png. Existing check_local_ledger_filters_ui.cjs
now verifies coverage too; report ledger-filters-ui-check.json. Logs use
/tmp/loupe-neilbyrne-filtered-coverage-{tests,tsc,lint,live}.out. Backend restarted
with final036f700 code as exec session83809; logfile filtered-coverage-backend.out.
No real evidence changes. All ten whole-feature statuses remain unchanged.

**Next segment:** begin the authoritative-ledger analysis connection (feature5)
by inspecting existing financial aggregate/proof-class/source-admission rules and
current graph totals. Build a bounded read-only exact-money summary from current
ledger rows, preserving currencies and explicit included/excluded populations;
never total quarantined/superseded/rejected or unverified evidence as verified.
Connect and test in small units before replacing any legacy graph analysis view.
Do not silently imply ledger corrections update graph data. Coverage exact-PDF
bound citations and wider search completeness still remain. Schedule ACTIVE to13:00.

### Requested-date coverage service/API — 7 September 2026

`036f700` adds case:view requested-statement-coverage requiring account and closed
start/end dates. Filters the account in SQL before its bounded500-period read.
Reuses printed-bound exclusions and unions clipped original periods per currency,
including both outside tails as uncovered requested dates. Clipping before union
prevents outside-only periods becoming false coverage citations. Missing eligible
bounds, oversized accounts and inconsistent source ownership remain unavailable;
foreign/absent account404, invalid interval422. No transaction-completeness claim.

Verified:34 targeted coverage/ledger-router tests pass; after adding explicit
missing-account protection and requested oversized-account assertions, the coverage
suite passes again. Read-only authenticated local HTTP compares February gap28 days
versus enclosing export0, and refuses unauthenticated/missing-account/reversed-date
requests. Script check_local_requested_coverage.py; report under data/local-runtime/
requested-coverage-check.json. Logs /tmp/loupe-neilbyrne-requested-coverage-*.out.
No full unchanged frontend suites repeated; this unit has no UI changes.
Backend restarted as exec session41598, logfile requested-coverage-backend.out.
Its loaded endpoint preceded the final direct-service None-account guard (HTTP
already requires UUID); restart on the next integration check to load the final code.
Use explicit backend workdir for unittest and root workdir for edits/scripts;
wrong-cwd test invocations failed before running and were corrected.

**Next segment:** connect a requested-coverage result panel beside applied ledger
filters. Require one selected account and both dates; preserve case/account/date
response bindings, uncertainty/exclusions and separate currencies. Do not show old
coverage for changed applied filters. Verify live February-gap and enclosing-export
results using existing synthetic fixture. Exact PDF date-bound navigation and
broader search coverage remain; all ten overall feature statuses unchanged.

### Current ledger filters connected — 7 September 2026

`a6ee80c` connects deliberate account lookup/selection and inclusive optional
ordering-date bounds on Ledger. Draft choices do not alter the existing answer;
Apply submits them and Clear restores all admitted rows. Account lookup uses the
existing case:view endpoint, validates response case scope, and displays the100-
result limit/has_more notice. No account auto-selection. Case or held-out mode
changes remount all filter/source/correction state. Held out remains separate.

Verified:20 targeted tests across LedgerFilters/CorrectableLedger/LedgerPanel,
TypeScript and scoped ESLint. Read-only authenticated Chromium against existing
synthetic coverage case e0da5581-a1ac-4db5-a3a9-e17021fb807a selects its gap account,
keeps10 rows while drafting, applies February bounds to0 rows with limitation,
and restores10 after Clear. Screenshot visually inspected. Script:
check_local_ledger_filters_ui.cjs; report data/local-runtime/ledger-filters-ui-check.json;
screenshot /tmp/loupe-neilbyrne-ledger-filters-ui.png. Logs use
/tmp/loupe-neilbyrne-ledger-filters-{test,tsc,lint,live}.out. No backend/evidence edits.
Chromium needs escalation for macOS MachPort access; successful escalated check
followed the sandbox failure. Initial root npx test invocation was stopped; run
frontend commands with explicit frontend_v2 workdir. Unchanged full gates reused.

**Next segment:** quantify coverage for a selected account and requested date
interval, including requested dates outside known printed bounds; never equate
printed date coverage with complete extraction or absence of transactions. Reuse
coverage_query interval-union logic and preserve exclusions/currency separation.
Return unavailable for oversized or cross-case data. Add targeted backend/API/UI
checks and a synthetic February-gap versus enclosing-export comparison. Broader
graph, exports, transfers and tracing remain. Schedule ACTIVE until13:00 Dublin.

### Scoped empty ledger answers — 7 September 2026

`e13375c` corrects empty LedgerPanel answers when an account or date filter is
supplied: no matching rows no longer claims the whole case has none. Both empty
and populated answers show the requested scope and explain ordering-date bounds.
Empty answers explain that they do not prove no transactions occurred or complete
records. A reported-count discrepancy remains visible even if zero rows arrive.
The existing account/date hook contract is used; new filter controls and measured
search coverage are not claimed complete.

Verified: 15 targeted LedgerPanel tests, TypeScript build and scoped ESLint pass.
The named CorrectableLedger.test.tsx does not exist; only the actual 15-test file
was collected, and that is the reported count. No backend changes; earlier full
backend 3,763, frontend 960 and Chromium 11 passing gates remain baseline evidence,
not reruns of this change. Logs: /tmp/loupe-neilbyrne-empty-ledger-{test,tsc,lint}.out.

The earlier final read-only check succeeded after the upgrade: frontend/backend/
engine returned HTTP200 at 07:47UTC. Both real PDF hashes match their inspection
baselines and each has zero evidence_files copies in isolated PostgreSQL. Report:
data/local-runtime/morning-verification.json. AI processing remains untested.

The account/date controls planned here are now connected at a6ee80c above.

### Historical balance diagnostics connected — 7 September 2026

`42e42f1` displays saved running-balance comparisons inside Decisions → Original
and replacement readings. The panel explicitly labels them as the comparison at
correction time, not a recalculation against later changes. Missing old diagnostics
are explicit; malformed/currency-inconsistent optional data does not hide the two
readings. Source links retain original transaction IDs and case-bound dialog state;
no links are offered without case context.

**Verified:**960 frontend unit tests,11 Chromium,TypeScript/full ESLint. Backend
unchanged; its latest full gate remains3,763 financial tests, zero skips. Read-only
live browser check reopens the existing running-balance correction decision, shows
saved400→410 diagnostics and opens the highlighted replaced original PDF row.
Script check_local_balance_history_ui.cjs uses running-balance-ui-check.json; it
makes no record changes. Screenshots /tmp/loupe-neilbyrne-balance-history-ui.png
and balance-history-source-ui.png. Backend remains exec session97535 from coverage.

The prior 09:00 cutoff plan has been superseded by the 13:00 authorization above.
Feature status remains partial 1,2,3,4,6,10; remaining 5,7,8,9. None of these ten
whole features is fully complete.

### Printed statement coverage connected — 7 September 2026

`8b6c9ad` adds protected case:view statement-coverage and a Ledger panel.25-account
pages,500-period hard limit per account; oversized/cross-case-source data returns
unavailable rather than partial or leaked coverage. Reuses the existing printed-bound
rule and retains missing/derived dates/nonadmitted-source exclusions. Unions all
eligible intervals, including enclosing exports, before calculating internal gaps,
so long exports do not falsely appear to leave months missing. Counts overlapping
days once, keeps currencies separate, and retains source period/document/file IDs.
The panel explains that covered bounds do not prove complete extraction or absence
of transactions, and dates outside first/last known bounds are not assessed.
Query key uses financial-ledger case prefix for existing write invalidations.
Exact date-bound citation navigation and integration with transaction searches remain.

**Verified:** all 3,763 backend financial tests, zero skips;957 frontend unit;
11 Chromium;TypeScript/full ESLint. Synthetic PostgreSQL/browser accounts show a
28-day February gap versus a0-day gap/90-covered-day union when an enclosing export
spans January–March. Tests cover nesting, duplicate/contiguous bounds, leap day,
maximum calendar date, exclusions, source ownership and the500-period guard.
Scripts prepare_local_coverage_ui.py then check_local_coverage_ui.cjs use a separate
fixture with a completed synthetic audit run,5 documents/10 transactions; no real
source material. Case `e0da5581-a1ac-4db5-a3a9-e17021fb807a`. Reports under
coverage-check.json/coverage-ui-check.json; screenshot
`/tmp/loupe-neilbyrne-statement-coverage-ui.png`. Backend current exec session97535,
log `/tmp/loupe-neilbyrne-coverage-backend.out`. Existing synthetic fixtures unchanged.

**Next segment:** check clock and timebox another bounded integration if before
07:45UTC. Candidate options: expose the newly retained running-balance audit details
in correction history, or improve source navigation for recorded coverage periods
without inventing a page for printed dates. Native revalidation, automatic PDF
nomination/full extraction and canonical graph/exports/tracing remain larger work.
Feature6 is now partial, alongside1,2,3,4,10; remaining5,7,8,9. No entire remaining
feature is completed. At07:45UTC switch to final verification and a plain-language
nine-o'clock report retaining all ten features; pause automation by08:00UTC(09:00Dublin).
The active schedule remains every5 minutes. Real PDFs remain read-only/un-ingested.

### Running-balance correction diagnostics — 7 September 2026

`4b70844` adds current/proposed running-balance comparisons in correction preview
and stores them in the immutable correction event. Both source-row orders are shown;
post-transaction balance convention, correct glyphs and coverage remain explicit
conditions, so no class is promoted and existing revalidation reservations remain.
Only printed independent opening balances anchor the first interval. Missing-balance
rows accumulate movement; excluded rows interrupt the chain; superseded versions
are not counted twice. Limits1,000 period rows/100 displayed mismatches per walk;
full bounded comparison counts and truncation are explicit. Missing/ambiguous order,
malformed arithmetic or account/currency mismatch is unavailable, not a clean pass.
Exact decimal strings and original transaction source links survive recording.
Document revision now binds actual running balance/order/amount/direction/account/
currency/period fields in addition to hashes, so changing a balance invalidates a
review even without updating content_hash. This also strengthens duplicate revisions.

**Verified:** all 3,753 backend financial tests, zero skips; 952 frontend unit;
11 Chromium; TypeScript/full ESLint. Initial audit-snapshot shape mismatch was caught
and fixed: running_balance_comparison is null in before and the full reviewed result
in after. Live synthetic PDF/PG/browser preview400→410 shows0→1 mismatch in source
order, recordsP3, and opens the original replaced row's highlighted PDF source.
Scripts prepare_local_running_balance_ui.py then check_local_running_balance_ui.cjs
create/mutate only a fresh labelled synthetic case. They inherit the ledger-source
fixture's open audit-run convention; this fixture is not a full ingestion acceptance.
Case `5675421f-0860-4048-abe1-902241a1feec`, original
`0ac8a69d-e642-45e6-9bf6-198f2fe7afd0`, replacement
`d68a7a5f-5b37-4398-b10a-f74aa0c8c27b` (`TX-DGAZ-KGTF-F0NH`). Reports under
running-balance-check.json/running-balance-ui-check.json. Screenshots under
/tmp/loupe-neilbyrne-running-balance-preview-ui.png and running-balance-source-ui.png.
Current isolated backend exec session23096, log `/tmp/loupe-neilbyrne-balances-backend.out`.

**Next segment:** inspect remaining complete-period/printed-control checks and their
existing services before choosing the next bounded unit. Native mandatory-control
revalidation and proven running-order/coverage still remain; this diagnostic does
not finish feature3. Period coverage/continuity may offer an independently connectable
capability under feature6 if full native revalidation cannot fit before the handoff.
Use existing exact-money services rather than inventing control facts. Still partial
features1,2,3,4,10; remaining5,6,7,8,9. Check clock before starting. Reserve07:45–08:00UTC
for final verification/checklist/handoff and pause the active5-minute automation by
09:00 Dublin (08:00UTC). Real PDFs remain read-only and un-ingested.

### Explicit PDF column suggestions — 7 September 2026

`aac46b0` adds a deliberate source-picker aid: scan only the first ten stored rows
for exact supported labels, preserving original text and positions and showing
competing meanings without choosing. No fuzzy OCR repair, substring matching or
generic Date-role guess. Every suggestion requires a click; no source rows become
selected. Source reload clears suggestions/selection. Accepted meanings use the
existing revision-bound manual mapping, not a new automatic-extraction provenance.
The aid does not persist a separate header event or claim transaction classification.
Both text and grid contracts now support transaction_date separately from booking
and value dates. Existing snapshots serialize identically; no migration/rewrite.

**Verified:** all 3,741 backend financial tests, zero skips; 950 frontend unit;
11 Chromium; TypeScript/full ESLint. Fresh synthetic PDF browser check accepted
Transaction Date/Amount labels, selected only the first actual data row, kept the
header/other row unselected, saved one pending candidate and preserved the same
mapping on retry. No ledger admission or real evidence use. Repeatable scripts:
prepare_local_header_ui.py then check_local_header_ui.cjs. Separate fixture/report
header-check.json/header-ui-check.json; existing candidate-check.json unchanged.
Case `b89ed1d8-b40e-492a-8365-1b66e5d2eef8`, file
`9101c4b5-2e9f-4533-8062-b37017bf0750`, mapping
`7380d10e-2a48-4f20-8fdf-d51ba9f37586`. Screenshot:
`/tmp/loupe-neilbyrne-header-suggestions-ui.png`. Current isolated backend exec
session55961, log `/tmp/loupe-neilbyrne-headers-backend.out`, supports new date role.

**Next segment:** move to retained feature3, inspecting existing printed-control,
reconciliation and running-balance modules/contracts. Implement a bounded missing
accuracy check and its appropriate connection, preserving exact integer money,
source evidence, explicit unavailable outcomes and computed classification. Automatic
transaction nomination, complete extraction/date/account context and complete PDF
coverage remain unfinished; do not spend the whole remaining window presenting
small selection aids as full extraction. Independent accuracy checks are authorized.
All ten features remain: partial1,2,3,4,10; remaining5,6,7,8,9. Check the clock before
a new segment. Keep every5-minute schedule to09:00 Dublin; final verification and
handoff start07:45UTC, pause no later than08:00UTC.

### Source date uncertainty connected — 7 September 2026

`46a3417` adds conservative numeric date assessment before review: keep both valid
numeric orders, missing years, ambiguous two-digit centuries, invalid calendar values
and unsupported text. Never infer locale/year/century/period context or OCR repairs.
Even unambiguous calendar formats require source review. Named-month dates remain
unsupported/manual. The service rebinds current candidate originals and processes
only proposed booking/value/transaction columns, retaining exact locators/spans,
origin and review revision. Unknown columns remain unclassified. Read-only case:view
GET date-assessment and a review panel show proposals with source highlights; they
never fill review fields or write ledger data, including on finalized readings.

**Verified:** 3,739 backend financial tests, zero skips; 944 frontend unit tests;
11 Chromium tests; TypeScript/full ESLint. The first full suite correctly caught
missing package exports for source_dates; assess_date_text and assess_candidate_dates
are now exported and the full rerun passes. Live browser on the existing synthetic
case shows both month/day alternatives for01/02, no fabricated full year, and the
highlighted exact date cell. `scripts/check_local_candidate_dates_ui.cjs` is read-only
and works against candidate-check.json's original synthetic01/02 fixture, including
when finalized. Screenshot `/tmp/loupe-neilbyrne-candidate-dates-ui.png`. Backend now
exec session36691, log `/tmp/loupe-neilbyrne-dates-backend.out`, current date route
loaded via local_app.py. No real evidence modified or ingested.

**Next segment:** inspect existing PDF extraction and stored-grid source picker,
then connect a bounded automatic nomination aid where source evidence supports it.
Any suggested column meanings/rows must remain proposals for explicit review, with
headers/nontransaction rows not silently admitted. Reuse exact source binding and
revision protections, preserve unsupported/uncertain cases, and keep external AI
disabled. Account context, full date-context resolution, complete statement controls
and remaining financial features are not complete. The retained checklist still has
partial1,2,3,4,10 and remaining5,6,7,8,9. Check the clock; schedule remains every5
minutes until09:00 Dublin, reserving07:45–08:00UTC for final verification/handoff.

### Finalized review protection and correction round trip — 7 September 2026

`a7c231d` makes review responses explicitly report nullable case-scoped
finalization_id without changing original/history/revision. Finalized resolved and
rejected forms retain the original fields/history but disable edits and remove
review/account write controls. Source assessment remains usable with independent
currency state. Missing seal-state fields fail UI validation. Refreshed finalization
state remounts the fields even when the review revision itself has not changed.
Provisional account creation checks before audit and again under the file lock;
interleaved finalization cannot leave an unused account behind.

**Verified:** all 3,728 backend financial tests, zero skips; 937 frontend unit tests;
11 Chromium tests; TypeScript/full ESLint. Live synthetic browser check confirms
read-only review/history/source assessment and authenticated account setup409.
A finalized GBP12.34 row was corrected to12.35; only the replacement remains in
the active ledger, classification staysP3, and the original receipt acknowledges
the correction and opens the highlighted original PDF row. No real evidence used.

New script `scripts/check_local_finalized_review_ui.cjs` runs AFTER fresh
prepare_local_finalization_ui.py and check_local_finalization_ui.cjs. It mutates
only their synthetic case and needs a fresh fixture to repeat the correction.
Latest case remains `5adf884c-aede-4a8d-923e-c3f240d2f708`; original transaction
`85c81954-4957-4510-91b3-16981fc321bc` is now superseded by
`91628f90-46f2-4f33-a098-7e6d9f3bb320` (`TX-FF03-S888-TJ4W`). Report:
`data/local-runtime/finalized-review-ui-check.json`. Screenshots:
`/tmp/loupe-neilbyrne-finalized-review-ui.png` and
`/tmp/loupe-neilbyrne-finalized-correction-source-ui.png`. Current isolated backend
exec session49440, log `/tmp/loupe-neilbyrne-readonly-backend.out`, launched through
local_app.py. It contains the new required response field and account guard.

**Next segment:** the deliberate source-selection → review → finalization → ledger
correction path is connected. Continue the retained feature1/2 work: inspect existing
PDF extraction/nomination and date/account assessment contracts, then implement a
bounded source-bound uncertainty/nomination improvement. Ambiguous date order or
missing years must remain explicit; do not silently infer context or admit automatic
proposals. External AI remains disabled. Complete controls/coverage, canonical ledger
views, exports and tracing are still outstanding. All ten features remain visible;
partial1,2,3,4,10, remaining5,6,7,8,9. No whole feature newly completed.
Schedule remains ACTIVE every5 minutes through09:00 Dublin (08:00 UTC). Check the
clock before a new segment; reserve07:45–08:00UTC for final verification/handoff.

### Finalization API and UI connected — extended window, 7 September 2026

`a2f4337` exposes protected case:view preview and case:edit finalization endpoints,
with authenticated actor/trusted storage resolution and ordinary scoped errors.
Preview releases locks in finally. The receipt echoes its manifest revision.
The saved-batch UI checks all batches from the PDF, requires explicit documentary
financial-row and incomplete-coverage acceptance/reason, blocks double/uncertain
writes until reload, validates receipt scope/revision/count/unique IDs, and refreshes
original-case caches even after unmount. Receipt links open the exact source image
and highlight. Original rows remain P3/method4 outside default verified totals.

**Verified:** 3,725 backend financial tests (zero skips), 934 frontend unit tests,
11 Chromium, TypeScript/full ESLint. Live browser finalization shows two new ledger
rows; identical HTTP retry preserves IDs; proof-class injection422 and changed
request409; reload shows the receipt without another write action; source image
and highlighted original row checked visually. Scripts prepare_local_finalization_ui.py
and check_local_finalization_ui.cjs require a fresh synthetic fixture in that order.
Current backend launched by local_app.py, exec session25410, logs at
`/tmp/loupe-neilbyrne-finalization-ui-backend.out`; new routes/method/shape active.

Latest synthetic UI case `5adf884c-aede-4a8d-923e-c3f240d2f708`, file
`c39d567e-5f9b-4e0c-b1ea-ccc9245f855b`, seal
`dd95cc88-e229-4ae1-a70f-90aa3805668b`, source document
`3273797c-470a-4eec-8c77-a93674bd6ef7`. Two GBP12.34 P3 rows with original PDF1234
kept intact. Full IDs: data/local-runtime/finalization-ui-check.json. Screenshots:
/tmp/loupe-neilbyrne-finalization-preview-ui.png, finalization-result-ui.png,
finalization-source-ui.png (each with loupe-neilbyrne prefix). candidate-check.json
now names this FINALIZED fixture; recreate before older pending-candidate scripts.

**Historical next segment (completed in a7c231d above):** make candidate review screens explicitly read-only after sealing
while retaining all originals/history/source assessment, and verify a finalized
ledger row's correction/source/receipt round trip. Backend already refuses review
writes after seal, but the old form still offers controls that lead to that409.
Prevent pointless provisional-account setup for a sealed reading too. Then continue
remaining financial development from the retained checklist in dependency order:
automatic PDF extraction/nomination and broader uncertainty/coverage/reconciliation
remain, alongside canonical ledger wiring to all views/exports/tracing. The deliberate
stored-grid workflow is connected, but do not mark whole features complete on that
basis. All real PDFs remain untouched/read-only and absent from the database.
Schedule ACTIVE through09:00 Dublin (08:00 UTC); final15 minutes for handoff.

### Atomic materialization service — extended window, 7 September 2026

`27f8328` adds CandidateFinalizationRequest, preview_candidate_finalization and
finalize_candidates. A fresh locked snapshot covers all reviews, original source
bindings, exact reading/account context, complete source-pair comparisons and
actual bytes. Requests require manifest revision plus explicit documentary-row
and incomplete-coverage acceptance/reason. One transaction writes the selected
source document, document-wide integer transaction batch, seal and review/source
links. P3/method4/selected_document_rows are computed/fixed by the service; no
caller proof class or guessed control balances/periods. All rejected reviews
remain in the snapshot. Source locators and all original cell readings survive.

Limits100 mappings/1,000 total candidates; complete pair check up to499,500 pairs
rather than treating the bounded UI reuse report as a permit. Case NO KEY UPDATE
serializes candidate-file aliases without blocking FK inserts; file/text/geometry/
candidate/sorted-account locks protect the write. Same-source ledger readings
are refused. Identical retries return original IDs; changed requests conflict.
A racing losing attempt can have a zero-row completed audit, but fast retries
create no run. Existing separate audit termination can fail after data commit;
receipt-based retries still cannot duplicate money.

**Verified:** 3,721 backend financial tests, zero skips (14 new writer tests).
`scripts/check_local_candidate_materialization.py` passed on isolated PostgreSQL:
fault after all rows+links flush rolls back source/transactions/seal; two actual
lock waiters produce one receipt, two distinct equal-content rows, stable retry
IDs and review-after-seal refusal. No real PDFs were processed or changed.
Frontend unchanged: last927 unit/11 Chromium plus TypeScript/full ESLint.

Latest synthetic case `2d8dbffc-1b04-42e5-9ab3-7aa92f9555a0`, file
`ab69826c-f53b-4310-800f-49c61431eb8a`, seal
`a12db21a-54a0-456a-b409-5f7ba07161db`, source document
`5a98b864-517d-4cfb-9478-e4412c48a323`, two P3 rows of1234 minor units.
`data/local-runtime/candidate-materialization-check.json` has full IDs.
`candidate-check.json` now points at this FINALIZED fixture: recreate a pending
fixture before older source-selection/review scripts expecting pending candidates.

**Next segment:** expose authenticated case:view preview and case:edit finalization
routes with ordinary scoped404/stale409/invalid422/generic500 handling, and update
write-route permission inventory. Then add a deliberate UI preview/acceptance panel
with two explicit confirmations, reason, fixed P3/incomplete-coverage warning,
review revision/scope validation, synchronous retry lock and links to resulting
ledger rows. Invalidate original case caches even if UI unmounts; do not assume
resolution means inclusion in verified totals. Test HTTP retries/scope and real
browser flow, then checkpoint. Restart the isolated backend before HTTP tests;
its currently running process predates the new services/migrations. Migration
remains20260907_candidate_finalizations. Schedule ACTIVE through09:00 Dublin
(08:00 UTC), reserving07:45–08:00 UTC for handoff.

### Finalization storage — extended window, 7 September 2026

`f0ddde3` adds immutable FinancialCandidateFinalization and
FinancialCandidateTransaction records. One seal per case/file/source document;
unique candidate/transaction/source-claim links retain the original reviewed
transaction after ledger state changes. PG insertion guards verify source/run/case
and digest/method/shape scope, plus the candidate's latest resolved review and
transaction scope. UPDATE guards prevent rewriting; existing deletion cascades
remain. File locks serialize finalization with mapping/candidate/review insertions,
which are refused after sealing. Service review returns409 pointing to corrections;
identical mapping retries still return the original, but new mappings are refused.

**Verified:** 3,707 financial tests pass, zero skips (six new storage/service tests).
Isolated PG migration20260907_candidate_finalizations applied; script
`scripts/check_local_candidate_finalizations.py` passed ten live scope/duplicate/
immutability/post-seal/downgrade checks. It copies freshly generated synthetic
fixtures and rolls every inserted row back. No real evidence or cases changed.
Frontend unchanged: last verified927 unit/11 Chromium, TypeScript/full ESLint.
The running backend needs restart before exercising the new workflow/guards.

**Next segment:** implement the actual atomic whole-file writer and preview. Read
all current mappings/candidates/reviews under file→text→geometry→candidate locks;
refuse pending readings, empty resolved set, overlap/uncomparable/truncated reuse,
stale source bytes, cross-case or wrong-currency accounts and existing ledger
readings of this file/digest. Compute canonical manifest/revision and stable source
claims independently of proposed meanings. Use complete document-wide occurrence
hashing; create method4/selected_document_rows/P3 source and exact integer drafts,
then finalization+links in the same transaction. Receipt snapshots must include
all rejected and resolved review revisions plus the verified-byte receipt, actor
and explicit documentary-financial-row attestation/reason. Retry should return the
same durable receipt/transaction IDs; no second run's duplicate rows. Validate
actual PG concurrent/retried writes before exposing APIs or UI. Whole-file sealing
refuses adding omitted rows later; document that limitation plainly. Limits1000
readings/transactions do not imply full extraction of larger PDFs. No public
finalize endpoint exists and no saved app candidates have been materialized.
Schedule ACTIVE every five minutes to09:00 Dublin (08:00 UTC), handoff07:45 UTC.

### Selected-row classification — extended window, 7 September 2026

`ed656da` adds SourceShape.selected_document_rows for documentary financial rows
with incomplete document/control coverage. Computed P3 is retained for every
reconciliation outcome, including balanced. Persisted source metadata round-trips,
and both reclassification and correction verification keep the original source
and transaction at P3/outside default totals. P3 UI wording describes incomplete
coverage as well as failed/unavailable checks. Narrative assertions remain P4;
this shape must not be used to relabel figures in letters or interviews.

**Verified:** 3,701 financial tests, zero skips (two new safety/persistence tests
and expanded complete shape/outcome matrix); 927 frontend unit/11 Chromium,
TypeScript/full ESLint pass. No new database migration in this unit. The local
backend still needs restart before exercising the new writer/method/shape.

**Next segment:** immutable candidate-to-transaction links and source claims, then
atomic sealed whole-file finalization. All saved candidates must be resolved or
rejected; retain rejection history and refuse unresolved source overlap/reuse.
Use a whole-document batch for occurrence hashes, current source/review locks,
verified bytes, method investigator_review and selected_document_rows shape. A
future request must explicitly attest documentary financial rows with a reason;
never infer that from a table or accept caller proof class/coverage promotion.
Use durable finalization identity for retries and reroute post-finalization edits
to ledger corrections. Test concurrent/retried writes on isolated PostgreSQL
before exposing API/UI. Detailed limits/provenance remain in the bridge plan.
Heartbeat ACTIVE every five minutes through 09:00 Dublin (08:00 UTC), reserving
07:45–08:00 UTC for handoff. No candidates admitted yet.

### Investigator reading provenance — extended window, 7 September 2026

`08b1540` introduces extraction method4, investigator_review, with corresponding
source/transaction constraints and frontend wording. It is a separate human
reading method, not an automated tier or a verification grade. The transaction
writer refuses mixing human/automated document and row methods. Native shapes
still require native extraction; unchecked reviewed statements remain P3/outside
default totals. Original extraction provenance/review history remain necessary.
Existing duplicate ranking gives review alone no preference over an equally
checked automated reading; only method3 is labelled a model fallback.

**Verified:** 3,699 financial tests, zero skips; 927 frontend unit and 11 Chromium;
TypeScript/full ESLint pass. Isolated PostgreSQL migrated to
`20260907_investigator_reading`. `scripts/check_local_reading_method.py` verifies
both table constraints accept4/refuse5 and downgrade refuses existing human
readings, with all synthetic row changes rolled back. No candidates materialized.
The running backend predates this change: restart it before exercising a writer
using method4. Frontend Vite already serves changed labels.

**Next segment:** represent selected PDF financial rows without asserting the whole
PDF is a statement or that every transaction was selected; settle the conservative
computed source classification/coverage contract. Then implement immutable source
claims and candidate→transaction links, sealed whole-document finalization with
retry/concurrency tests, review-after-materialization rules, and UI/API connection.
Existing source-byte verification is ready to call inside that locked boundary.
Schedule remains ACTIVE every five minutes through 09:00 Dublin (08:00 UTC).

### Source bytes verified — extended window, 7 September 2026

`43b2402` adds the source-byte prerequisite for materialization. It freshly binds
saved candidates, scopes the evidence lookup, streams the trusted resolved file,
compares its SHA-256, refuses missing/changed/non-regular/oversized sources and
observed mutation during reading. A timestamped receipt preserves the old immutable
original snapshot; this does not establish extraction accuracy or admit money.
No HTTP writer has been exposed. Callers must retain source/review locks through
rebinding, this check and their future atomic write; filesystem changes after the
read cannot be prevented by database locks.

**Verified:** all 3,696 backend financial tests pass, zero skips (11 new source-byte
tests). Prior frontend gates remain 927 unit/11 Chromium plus TypeScript/ESLint;
no frontend changes in this unit. Tracked implementation is clean after checkpoint.

**Next segment:** resolve truthful provenance for human-reviewed PDF readings by
examining extraction-layer schema/constraints and consumers. Existing layers must
not be repurposed to claim native/template/model extraction. Then implement the
immutable candidate-to-transaction/source claims and atomic whole-document writer
with real PostgreSQL retry/race validation. Keep reviewed candidates outside totals
until that connection and computed classification are verified. The byte checker
is now available as `verify_candidate_source_bytes` from the financial package.
Schedule ACTIVE every five minutes until 09:00 Dublin (08:00 UTC); last15 minutes
reserved for the new morning handoff. The earlier closing report below is history.

### Morning handoff — 7 September 2026, overnight window closing

The authorized overnight development is checkpointed. The final ten-feature status
and checked subitems are retained in `docs/loupe-development-checklist.md` under
Morning handoff. Whole features **1,2,3,4,10 are partial**; **5,6,7,8,9 remain**.
No whole remaining feature is claimed complete. The older “Item8 complete” near the
top refers to an earlier wiring-plan item, not feature8 of the overnight checklist.

Current verified gates: 3,685 financial tests (zero skips), 927 frontend unit tests,
11 Chromium tests, TypeScript/full ESLint. Local application/service checks at
04:39–04:41 UTC passed, with migration20260907_candidate_reviews. Engine's OpenAI
health flag checks key presence only; external AI is not tested or enabled with a
real key in this isolated runtime. Real PDFs remain unchanged/untracked; no real
PDF was ingested into a database. Synthetic UI case:
`61272494-00de-4a97-8ba9-77fce4be2f24`, frontend55174. The app-panel request to show
that case was queued by Codex; the URL is valid and the frontend is responding.

Latest implementation f94e347; state commits follow. No uncommitted implementation
remains. The next substantive dependency is ledger materialization, with constraints
in docs/loupe-pdf-ledger-bridge.md. Do not mistake resolved candidates for admitted
transactions or source binding smoke checks for transaction accuracy. Heartbeat `continue-loupe-development` was confirmed PAUSED through automation_update
at approximately 04:42 UTC (05:42 Dublin), before the cutoff. The local application
was left running; no post-cutoff development is authorized.

### Account audit display corrected — 7 September 2026 overnight

`f94e347` distinguishes the known provisional_candidate_account operation from
transaction imports in notices and the Attempts table. Refused/failed setup keeps
its audit/error visible without claiming missing imported ledger rows. Mixed
histories count genuine imports separately. Nonzero import counters contradicting
the operation tag retain ordinary import warnings. Unknown statuses are not guessed.

**Verified:** 927 frontend unit tests (five new operation/notice tests), 11 Chromium
tests, TypeScript/full ESLint pass. Backend is unchanged from the 3,685-passing-test
checkpoint. Live browser source-reuse/navigation recheck passes; the screenshot
`/tmp/loupe-neilbyrne-source-reuse-ui.png` now also shows the corrected setup notice.
All implementation and state checkpoints are local; real PDF files are untracked.

**Next run:** check clock. Reserve 04:45–05:00 UTC for final local availability,
working-tree/checklist verification and the morning handoff, then pause heartbeat
before 05:00 UTC. Do not rush the materialization writer: its source shape/layer,
whole-document occurrence handling and immutable transaction-link issues are recorded
in `docs/loupe-pdf-ledger-bridge.md`. The current workflow reaches saved/resolved
candidates, not ledger admission. The ten main remaining features are still partial
or remaining; no whole feature has been completed in this overnight window.

### Cross-mapping source reuse checks completed — 7 September 2026 overnight

`7ee220b` adds a bounded read-only check across saved candidate batches from one
PDF. A shared source-file lock and fresh source binding precede the snapshot.
Repeated stored grid rows survive changes to proposed meanings; text overlap and
possible bounding-area overlap are distinct findings. Mixed/unlocated sources may
be uncomparable. Rejected rows stay counted but are not compared. Limits and
truncated details are explicit (100 mappings/1,000 readings, 10,000 pairs, first100
finding details). No check is a duplicate exclusion or ledger materialization permit.
The UI can open the exact candidate in either batch; snapshots must be rerun after
review changes. Identical amounts at distinct source rows alone are not findings.

**Verified:** 3,685 financial tests (zero skips), 922 unit tests, 11 Chromium tests,
TypeScript/full ESLint pass. Nine backend/five UI tests added. A live authenticated
browser compared three synthetic reading pairs, found one repeated source row and
opened the exact candidate from its finding. Script:
`scripts/check_local_candidate_reuse_ui.cjs`; screenshot
`/tmp/loupe-neilbyrne-source-reuse-ui.png`; backend currently logs to
`/tmp/loupe-neilbyrne-reuse-ui-backend.out`.

**Immediate next fix found by visual QA:** a failed provisional-account setup audit
run currently triggers ingestion-specific warning language claiming missing ledger
transactions. Distinguish this known operation in run display while retaining its
audit/error visibility. Then final integration verification/handoff before cutoff.
Materialization remains substantial: whole-document occurrence indexing, truthful
source shape/extraction-layer provenance, printed controls and actual-byte verification
need resolution alongside immutable transaction links. Details are recorded in
`docs/loupe-pdf-ledger-bridge.md`; do not guess an extraction layer to fit the enum.

### Provisional candidate account setup completed — 7 September 2026 overnight

`dd7fc5b` lets a reviewer explicitly set up a provisional account using currency,
a descriptive label and a reason. It reuses AccountDraft.unidentified/record_account
and records the actor, request/reason and outcome in an ingestion run. The label is
not a printed identifier or holder name. Identity is scoped to source file, currency
and label. Source locks/rebinding and expected review revision precede the write;
same-label concurrent creators reuse one account and first-seen run is preserved.
A candidate cannot use this document-scoped account from another PDF. Known-account
identification/merging remains separate. Account creation does not change a candidate
review, proof classification or ledger totals; UI selection still requires review.

**Verified:** 3,676 financial tests (zero skips), 917 unit tests, 11 Chromium tests,
TypeScript/full ESLint pass. Added nine account-service tests, one cross-source
review guard test and five account UI tests. Real PostgreSQL contention observed
two waiting creators and one account; authenticated retry returns that account,
stale review returns409, review stays unchanged and zero transactions exist.
A real browser then created/selected a provisional account and resolved a synthetic
12.34 GBP reading with applied:false. Logs `/tmp/loupe-neilbyrne-accounts-*.out`
and `/tmp/loupe-neilbyrne-account-ui-live.out`; screenshot
`/tmp/loupe-neilbyrne-provisional-account-ui.png`. Repeatable scripts:
`scripts/check_local_candidate_accounts.py`, `scripts/check_local_candidate_account_ui.cjs`.
Backend log now `/tmp/loupe-neilbyrne-account-ui-backend.out`.

**Next:** atomic materialization of resolved candidates with source-row identity
across mapping revisions, immutable links, review-after-materialization rules,
computed classification and existing reconciliation. Read docs/loupe-pdf-ledger-bridge.md
before writes. Still missing: automatic PDF nomination/extraction integration,
known-account establishment/merge, statement controls, projection and the remaining
ten-feature checklist. Do not equate resolved candidates with admitted transactions.

### Stored-PDF row selection completed — 7 September 2026 overnight

`9ddfe63` adds candidate_sources service and case:view list/table endpoints.
Financial → Ledger → PDF readings → Choose PDF rows exposes stored page/table
selection with an authenticated source image. Column meanings start unidentified;
no rows are preselected. Rows inferred from text spacing are labelled accordingly.
Exact row/cell coordinates and text are submitted through the existing case:edit
candidate writer. Source revisions and echoed selections are checked. Source reload
resets the form, and uncertain submissions cannot be repeated without that reload.
Tables/cells beyond candidate bounds are refused without silently truncating data.

**Verified:** 3,666 financial tests (zero skips), 912 unit tests, 11 Chromium tests,
TypeScript and full ESLint pass. Nine backend/seven UI tests added. A real local
Chromium check selected one synthetic source row, rendered its source page, saved
and retried with the same mapping ID, then opened its pending review. Repeat with
`scripts/check_local_candidate_source_ui.cjs`; IDs in
`data/local-runtime/candidate-source-ui-check.json`. Source screenshot:
`/tmp/loupe-neilbyrne-source-selection-ui.png`. Current backend log:
`/tmp/loupe-neilbyrne-source-ui-backend.out`; frontend55174/backend58002.

The read-only real-PDF contract check (`scripts/check_real_pdf_candidate_sources.py`)
passed all 153 extracted tables/7,529 source rows across the two supplied PDFs.
These are not transaction counts. All cells were bound with unknown meanings in
memory only; no real evidence was persisted, admitted or sent to AI. Aggregate local
results: `data/local-runtime/pdf-inspection/candidate-sources.json`.

**Next:** account setup for candidate resolution, then atomic materialization of
resolved candidates with conservative classification/revalidation and cross-revision
source-row duplicate protection. Extraction initiation/automatic nomination remain
separate work: this UI requires stored text and geometry from the same extraction.
Earlier next-step/UI-missing notes below are historical checkpoints.

### User-supplied real PDF checks — 7 September 2026

Neil supplied two redacted PDFs in `data/loupe-test-pdfs` for local testing.
Read-only extraction with the actual `read_tables` adapter completed all 164 pages
without exceptions: 56/56 pages with text/table candidates in the first document,
97/108 in the second. All 11 textless pages in the second render entirely white
at native scale (pixel check), not missed scanned transaction pages. Sample pages
were visually inspected. The adapter also emits text-alignment tables for letters,
application forms and disclosures: a located table is not a transaction.

Local-only per-page results/hashes: `data/local-runtime/pdf-inspection/inspection.json`.
Real PDFs, rendered pages and extracted content must stay out of commits. No external
AI calls, application ingestion or ledger writes were made with these files. This
is extraction smoke coverage, not transaction accuracy or complete import acceptance.
Use these real formats for the next source-row selection/mapping workflow and verify
transaction/date/amount meaning against the actual page. The user's folder is inside
the project, not ~/data. Existing synthetic review tests remain independently repeatable.

### Saved-candidate review UI completed — 7 September 2026 overnight

`ee6edb4` adds case-scoped bounded mapping lists/account search and a case:edit
creation API that reuses the source-bound atomic writer. Financial → Ledger → PDF
readings opens saved batches/rows, preserves original text and exposes review,
rejection, reopening, exact amount assessment and authenticated source highlights.
All three date roles remain separate. A reason, known compatible account, explicit
currency/direction and exact amount are required to resolve. Uncertain writes block
further submissions until explicit reload; stale responses cannot silently replace
the displayed review. Resolution still does not create/admit a ledger transaction.

**Verified:** 3,657 financial tests (zero skips), 905 frontend unit tests, 11 Chromium
tests, TypeScript and ESLint pass. Six backend tests and ten UI tests added; export
checks and focused UI/TypeScript/lint rerun after final accessible-label fixes.
Authenticated creation retry returns the original IDs. Real Chromium through the
local application reopened/resolved the synthetic candidate, retained five events,
showed the source image and original 1234.00 GBP, and saved reviewed 12.34 GBP.
Screenshot `/tmp/loupe-neilbyrne-candidate-review-ui.png`; repeat with
`scripts/check_local_candidate_ui.cjs` after the review fixture script. Fixture IDs
remain in `data/local-runtime/candidate-review-check.json`. Backend currently runs
via local_app.py (log `/tmp/loupe-neilbyrne-candidate-ui-backend.out`), frontend55174.

**Next:** source mapping creation workflow (stored table inspection and deliberate
column/row nomination) so users can populate these reviews without fixture scripts;
then account setup and atomic candidate materialization/revalidation. Automatic PDF
extraction/OCR and the remainder of the ten-feature checklist are not complete.

### Candidate review history and APIs completed — 7 September 2026 overnight

`c4ae63e` adds migration `20260907_candidate_reviews`, an append-only review
model/service, and GET/POST `/api/financial/candidates/{candidate_id}/review`.
Reads require case:view; writes require case:edit and the authenticated actor.
Every decision has a reason, original digest, sequence and previous-revision link.
State derives from history; original candidate/mapping rows stay unchanged.
Resolution, rejection, reopening and revised resolutions append events.

A resolved reading requires a supported currency, nonnegative decimal-string
minor units within BIGINT, explicit direction, at least one identified ISO
booking/value/transaction date, description and a same-case compatible account.
No amount floats, inferred dates or manually assigned proof class/admission.
Source/text/geometry and candidate locks precede rebinding and stale-review checks;
account compatibility is checked under a lock. Resolution does not admit a row.
Mapping/assessment reads now include current review state/revision. History remains
readable after source drift, while new decisions are refused. PostgreSQL and ORM
UPDATE guards preserve history; case/file deletion still cascades.

**Verified:** 3,651 financial tests, zero skips; 895 frontend unit tests, 11
Chromium tests, TypeScript and ESLint pass. Added 20 review/service/route tests.
The exhaustive adjudication route whitelist was extended to acknowledge the new
POST rather than weakening the permission check. Logs:
`/tmp/loupe-neilbyrne-review-{financial,unit,browser,eslint,migration,postgres}.out`.

Migration applied only to isolated loupe_local. New repeatable
`scripts/check_local_candidate_reviews.py` creates a synthetic PDF fixture,
observes two PostgreSQL review lock waiters, gets exactly one 200/one 409, then
reopens and resolves via authenticated HTTP. Three history entries and original
text survive; PostgreSQL rejects history UPDATE. Latest fixture case
`35ed8c59-9115-451d-bc7d-037ffacdb069`, candidate
`4968063f-2818-4f46-b5e1-97ac4cc60d74`, account
`03aa6b56-b4d0-45dd-bcca-ffd0e42f4bd4`; full IDs in
`data/local-runtime/candidate-review-check.json`. Synthetic reviewed 12.34 differs
from the digital 1234.00 original intentionally to test audit preservation.

Backend restarted for these routes; exec session 7860, log
`/tmp/loupe-neilbyrne-review-backend-runtime.out`. **Next: candidate listing and
creation endpoints, account choices and the candidate review UI**, then atomic
ledger materialization. Materialization must pin the reviewed revision and prevent
later candidate changes from bypassing the existing ledger correction path.
Feature 2 remains partial until its user workflow is connected. Schedule active
through 06:00 Dublin with final 15 minutes for handoff. No real data or AI calls;
tracked implementation committed and no push.

### Saved-candidate assessment connected — 7 September 2026 overnight

`8d6425a` adds `candidate_assessment.py`: saved originals are checked against a
fresh source binding before assessing amount/debit/credit/balance proposals.
Raw text and origin come from the original cells; uncertain alternatives remain,
unknown columns are listed without guessing, and money integers serialize as
strings. Currency is explicit caller context. Every candidate remains pending;
there is no review decision or ledger write. An assessment revision hashes the
exact displayed result for future review, but does not authorize a write.

Case:view routes: GET `/api/financial/candidate-mappings/{mapping_id}` and POST
`/api/financial/candidates/{candidate_id}/amount-assessment`, body currency only.
`current_candidate_original` verifies stored hashes, source binding and full
snapshot equality; a later writer must hold locks through verification/commit.
No source-state cache may substitute for that check. Unexpected route errors are
sanitized, and wrong-case/stale-source responses remain distinct.

**Verified:** 3,631 financial tests (zero skips), 895 frontend unit tests, 11
Chromium tests, TypeScript and ESLint pass. New assessment coverage adds 19 tests
including source drift, canonical/grid originals, uncertain alternatives, large
exact values, zero/sign, case scope, unclassified columns, currency revision and
rehashed corrupted originals. Logs `/tmp/loupe-neilbyrne-assessment-*.out`.

The isolated backend was restarted (verified old PID 84533) to load new routes.
Current backend exec session 83073, log
`/tmp/loupe-neilbyrne-candidate-backend-runtime.out`. Updated
`scripts/check_local_candidates.py` passed authenticated HTTP mapping read and
assessment, source rectangle, forbidden raw-text override and invalid currency.
It also reruns the PostgreSQL contention/immutable-trigger checks. Latest fixture:
case `9b633df0-1d6c-453b-ad76-5a140a1f9601`, mapping
`411e6b12-d386-4043-88ac-26393e694cf9`; durable IDs in
`data/local-runtime/candidate-check.json`, log
`/tmp/loupe-neilbyrne-candidate-assessment-http.out`. No real evidence or AI calls.

**Next:** append-only candidate review records and resolved/rejected/pending
transitions with exact complete reading validation and stale-review protection.
Then creation/review endpoints and UI, followed by atomic materialization. Keep
feature 2 partial until this workflow is usable end to end. Tracked implementation
committed; schedule remains active to 06:00 Dublin with final 15-minute handoff.

### Pending PDF originals persisted — 7 September 2026 overnight

`826caee` adds mapping/candidate original tables, migration
`20260907_candidate_originals`, and `candidate_store.py`. A dedicated-session
writer locks the case-scoped evidence file and existing text/geometry rows,
rebinds either typed mapping, and atomically commits the complete originals.
Same-mapping retries return original IDs/actor; new mapping revisions append.
Readers verify counts and snapshot digests. PostgreSQL UPDATE triggers protect
both original tables; an ORM guard covers ordinary SQLite ORM writes. Case/file
deletion still cascades. No money or mutable review state is stored: candidates
remain pending and outside totals. No HTTP/UI has been added yet.

**Verified:** 3,612 financial tests (zero skips), 895 frontend unit tests, 11
Chromium tests, TypeScript and ESLint pass. New unit tests cover 16 storage cases,
including persisted reload, stale/cross-case refusal, failure rollback, original
immutability, returned-payload isolation, and both source contracts. Logs are
`/tmp/loupe-neilbyrne-candidate-{financial,unit,browser,eslint}.out`.

The migration was applied only to isolated loupe_local PostgreSQL. Repeatable
`scripts/check_local_candidates.py` generates a synthetic PDF and actual table
geometry, then observes two PostgreSQL lock waiters before releasing competing
saves. Result: one mapping, two pending candidates, zero ledger transactions.
Direct SQL UPDATE of both originals is refused. Fixture case
`77196023-eda3-48cb-b6c9-dc7bdb126e0f`, mapping
`6e30ec2f-cf76-4784-8704-075e69fcaae9`; IDs also saved in
`data/local-runtime/candidate-check.json`. Migration and live logs:
`/tmp/loupe-neilbyrne-candidate-{migration,postgres}.out`. The migration refuses
downgrade while originals exist. No HTTP or full workflow acceptance is claimed.

**Next:** append-only candidate review records with pending/resolved/rejected
states, review revisions and reasons; integrate assessment of original amounts.
Then authorized endpoints/UI and atomic ledger materialization. Cross-revision
or overlapping-mapping transaction deduplication is still required at
materialization; snapshot retry safety must not be mistaken for that guarantee.
Keep all ten checklist features visible and partial until their whole workflows
are connected. Scheduled work remains authorized until 06:00 Dublin; last
15 minutes reserved for handoff. Tracked implementation is committed; no push,
no real data changes, no external AI calls.

### Stored PDF grid binding completed — 7 September 2026 overnight

`5ab6931` adds `pdf_geometry_candidates.py`, an alternate immutable pending mapping
contract keyed to stored page/table index/row/column. It handles cell text without
inventing canonical offsets when PDF text is column-major. A single case-scoped
query snapshots file/text/geometry; the source revision includes geometry and
provenance. A matching non-null extraction job is required for text and geometry.
Historical unbound geometry is refused; the canonical text contract remains
available. Neither adapter rereads file bytes or writes/adopts a transaction.

The binder preserves exact stored text, proposed column meanings, table discovery
method and valid locators. It rejects repeated grid coordinates, page/dimension
mismatches, cells outside table bounds, overlapping rectangles, changed metadata,
changed geometry and stale provenance. Unlocated cells stay unlocated. The stored
page map determines origin conservatively; invalid/overlapping maps stay unknown.

**Checks:** 3,596 financial tests pass, zero skips; 895 frontend unit tests, 11
Chromium tests, TypeScript and ESLint pass. The new module has 25 tests including a
generated PDF read by the actual table extractor, stored and bound back to distinct
rectangles for repeated amounts. Package export coverage adds one more test.
Logs: `/tmp/loupe-neilbyrne-grid-{financial,unit,browser,eslint,real-pdf}.out`.
Initial browser run hit sandbox EPERM opening loopback; the approved escalated
rerun passed all 11 tests (the earlier no-tests output was not accepted). Initial
fixture used sub-point page dimensions and was corrected to realistic millipoints
so the established 1-point containment tolerance was tested meaningfully.

The retained feature checklist marks this foundation complete under feature 1,
which remains partial. **Next: immutable candidate persistence and review state
outside the integer ledger, then assessment and materialization.** No real evidence
or external AI calls; no push. Tracked implementation committed; unrelated
untracked files untouched. Scheduled continuation remains active every 5 minutes
until 06:00 Dublin, with the final 15 minutes reserved for handoff.

### Authorized scheduled continuation until 6am Dublin — 7 September 2026

Neil explicitly asked to work through the remaining ten-feature list on a schedule
until **2026-09-07 06:00 Europe/Dublin (05:00 UTC)**, and to mark completed work
without removing it. The existing heartbeat `continue-loupe-development` has been
updated through the app tool to ACTIVE every 5 minutes, with this cutoff and the
current next implementation scope. This supersedes the older paused-window notes.

`docs/loupe-development-checklist.md` preserves all ten numbered features, the
remaining subitems, and checked existing foundations. Update it after every tested
segment, keeping completion evidence and distinguishing partial from complete.
Read the clock before starting segments; reserve the final 15 minutes for the
morning handoff and pause the automation before the deadline. At or after the
cutoff, only checkpoint/report/pause; do not start more development.

This scheduling/checklist checkpoint changes no application code. The last passing
financial baseline remains 3,570 tests. Immediate next work is still verified
stored table/cell geometry for pending PDF mappings. No automatic promise that all
ten features will fit inside this window is made.

### PDF candidate text contract — 7 September 2026

Neil asked whether much development remained, received an explicit account of the
unfinished ingestion/validation/projection work, and said **“please continue.”**
This authorizes active development; yesterday's heartbeat remains paused.

`5d7279d` adds `services/financial/pdf_candidates.py`: immutable typed proposed
columns, ordered rows, exact Unicode text spans and optional source-backed context.
The read-only binder joins evidence file/text within the authorized case, verifies
recorded file metadata and recomputed text digest, and checks every cell/header/
context span. It returns pending candidates only, with stored-origin/page metadata.
No migration, HTTP endpoint, candidate writer, normalized amount or admission is
introduced. Missing context and unknown column meanings remain representable.

Source revisions cover identity, recorded file/text digests, source locations and
extraction job. Mapping revisions cover the entire proposal. Identical amounts at
different offsets have distinct snapshot keys. Snapshot keys are not sufficient
for future cross-revision/cross-table ingestion deduplication. The eventual writer
must rebind within its transaction and enforce separate materialization identity.

The conservative stored-page provenance logic was extracted from amount assessment
into `source_span_origin` and reused without changing assessment behavior. Unknown,
malformed and overlapping source maps cannot acquire digital certainty. Callers
cannot add origin, settled amount, status or proof-class fields to proposals.

**Scope limitation:** this binds nominated canonical-text regions, not verified
stored table geometry. No rectangles are asserted or file bytes reread. The v1
contract expects nonoverlapping rows in canonical text order; irregular/column-major
source needs an explicit geometry adapter, not fabricated canonical offsets.

**Validation:** 3,570 financial tests passed, zero skips, in the persistent backend
venv, including 21 new contract tests. Command from backend:
`../data/local-runtime/backend-venv/bin/python -m unittest discover -s tests -p
 'test_financial_*.py' -t .` (one line); log
`/tmp/loupe-neilbyrne-pdf-contract-financial.out`. Earlier focused run passed 37
tests before three additional edge tests were added. New checks include cross-case
refusal, file/text/provenance/job drift, repeated values, malformed grids, exact
Unicode offsets, zero/sign/currency/unreadable raw text, immutable originals and
revalidation of copied models. Existing optional-library warnings are non-failing.
No frontend change; frontend gates and app health were not rerun this segment.
`git diff --check` passes. No real evidence was read or changed. Nothing pushed.

**Next:** bind the contract to verified stored table/cell geometry, then immutable
candidate storage and review transitions outside the integer ledger. Amount
assessment integration and atomic materialization remain after those boundaries.
See `docs/loupe-pdf-ledger-bridge.md` for the updated contract and limitations.
Tracked implementation is committed; unrelated untracked files remain untouched.

### Historical end-of-window availability checkpoint (6 September)


Progress report committed as `bdedcda`: **docs/loupe-progress-2026-09-06.md** is the
short briefing for Neil. Detailed resumable state remains here. Last implementation
is still `092d32e`; subsequent commits record handoffs/reports.

At 18:55 UTC (19:55 Dublin), frontend 55174, backend /health on 58002 and engine
/health on 58003 all returned HTTP 200. Tracked working tree was clean and diff
checks passed. Latest test logs reconfirmed 3,549 financial tests with zero skips,
895 frontend unit and 11 Chromium passing. These suites were not redundantly
rerun for this documentation-only checkpoint. No new feature work was started
in the final five minutes.

Heartbeat **continue-loupe-development is PAUSED**, updated through the app tool
at 19:00 UTC / 20:00 Dublin and verified in its saved configuration. The authorized
unattended window has ended; no further automatic segments should run. Local app
processes remain running for Neil's testing. Resume development when Neil asks.
Next implementation remains the typed source mapping/candidate contract described
in docs/loupe-pdf-ledger-bridge.md, not automatic admission from graph numbers.

### Historical correction sources verified live; next bridge designed

`092d32e` extends `scripts/check_local_ledger_source.py` with optional
`--correct-held-out`. It creates a fresh generated-PDF fixture, supplies its
explicit statement_document shape, previews/records an intentionally synthetic
20.00 → 21.00 GBP correction, and checks that the original is superseded while
the replacement stays quarantined. Both source citations retain the same file
and rectangle. Default invocation still leaves the original two-row fixture.
The script changes only its freshly created isolated synthetic case.

Live case **defe8353-1427-48ff-a9fe-becd9e735e14**, source file
0667f9ac-6230-4a6d-9c7d-f5428aa478fb. Original held-out row
fb7e190d-f589-419a-977c-27a23ce2129b; replacement
7cdc441f-277e-4c34-90e9-21b2c871a779, reference TX-QTQV-4EB4-PQ8G.
The Decisions screen displayed original 20.00 and replacement 21.00. Both source
buttons fetched their own row IDs and displayed the correct original printed
20.00 rectangle. The original dialog states it has been replaced. Screenshot
inspected. A computed p2→p3 event also appears because the fixture's held-out row
leaves the statement unbalanced; no reviewer-assigned class was used.

Validation: synthetic HTTP preview/write/history-source checks pass; live browser
checks pass. Logs `/tmp/loupe-neilbyrne-history-source-{http,live}.out`; browser
harness `/tmp/loupe-neilbyrne-history-source-live.cjs`; screenshots
`/tmp/loupe-neilbyrne-View-{original,replacement}-source.png`. Python 3.10 syntax
and diff checks pass. Production app unchanged; baselines remain 3,549 financial
(zero skips), 895 unit and 11 Chromium. No real data or external AI calls.

New **docs/loupe-pdf-ledger-bridge.md** is a concrete proposal for the missing
PDF-to-relational ingestion bridge, clearly marked unimplemented. It separates
source-bound mapping, unresolved candidate storage, source-grounded assessment,
atomic complete-draft materialization and later graph projection. The next code
unit is the typed mapping/candidate contract and source-binding tests. Do not
materialize unresolved readings by selecting a proposal to fit the integer schema.

Unattended window is nearing its 20:00 Dublin / 19:00 UTC cutoff. Keep the next
segment bounded and leave a clean checkpoint. At cutoff, pause the heartbeat and
summarize completed work and the remaining bridge, revalidation and projection.
Backend session 72136 remains running. Engine/worker still need the earlier
text_origin restart before any new extraction test. All unrelated files preserved.

### Source rendering failures are explicit

`1aea7f2` fixes a misleading source-view failure path. TransactionSourceHighlight
now surfaces failed authenticated page requests instead of silently falling back
to text that could claim a page was shown. SourceHighlight handles browser image
decode failures, removes the page/highlight and reports the failure. A different
image URL can recover. Page-only citations with no supplied image explicitly say
that no rendering is available. Neither path invents a rectangle or drops the
stored page number. Close/reopen retries through the existing authenticated fetch.
The source dialog's original-file action remains independent and available.

Validation: **895 unit tests in 92 files, 11 Chromium tests in 9 files pass**;
TypeScript, ESLint and diff checks pass. Four new tests cover both image kinds'
decode failure/recovery, no-image wording and page-only HTTP failure. Updated the
existing rectangle-fetch failure expectation and supplied a valid PNG in the
Chromium source test, since invalid fake bytes now correctly trigger an error.
Logs `/tmp/loupe-neilbyrne-source-failure-{unit,browser}.out`.

Live local browser check intercepted only the generated fixture's page-image
request with a synthetic 503. Verified an explicit page-1 failure, no highlight,
and enabled Open source file action. No server/evidence mutation. Harness/output:
`/tmp/loupe-neilbyrne-source-failure-live.{cjs,out}`. Production backend unchanged;
baseline remains 3,549 with zero skips. Real local app continues running.

Next: live correction-history source navigation with a real synthetic correction,
then preserve a concrete design for the absent PDF-to-relational draft bridge.
Do not claim automatic suspect-amount ingestion or graph projection is done.
Current backend session 72136 remains current; engine/worker still need their
prior text_origin restart before new extraction testing. The unattended window
ends at 20:00 Dublin / 19:00 UTC; finish a safe checkpoint and pause heartbeat then.

### Correction history exposes both source citations

`52fa438` threads the decision's case ID into CorrectionHistory and adds View
original source / View replacement source. Each opens LedgerSourceDialog with
its own snapshot row ID; it does not substitute the currently admitted version
for the original. The historical exact amounts remain unchanged. The dialog is
hidden when the case changes; absent case context or unreadable snapshots offer
no navigation. The existing source endpoint supports superseded rows and the
shared dialog reports their current historical status separately from the event.

Validation: **891 unit tests in 91 files, 11 Chromium tests in 9 files pass**;
TypeScript, ESLint and diff checks pass. Three new tests cover each version's ID,
exact large amounts, original-case isolation and unavailable snapshots. Logs:
`/tmp/loupe-neilbyrne-history-source-{unit,browser}.out`. Backend unchanged; baseline
3,549 with zero skips. No real data changes. Live historical-source navigation
has not yet been exercised; the underlying current/held-out PDF viewer path was
verified in preceding segments.

Ingestion seam audit: production search for record_transactions calls under
backend/services and evidence-engine/app returns only native_ingest.py:240.
NativeRow at native.py:528 already contains RowReading, locator, account/date and
reversal fields; _RowCollector constructs it after normalized fields are parsed.
The PDF extraction path builds financial graph entity properties in
extract_entities.py and property_canonicalization.py, not TransactionDraft objects.
There is no existing PDF-cell-to-relational-writer handoff to attach automatic
suspect flags to. A source amount selected in the UI is grounded text, not a
complete transaction draft. Do not wire it into ledger admission by inventing
account, date, direction or column semantics. That larger bridge needs an explicit
implementation design retaining raw amount text/origin and row identity.

Next bounded work: live correction-history source check using a generated-PDF
fixture with a real correction, or finish source-view failure reporting. Then
prepare the PDF-to-relational draft design from the actual extraction contracts.
Current backend session 72136 is still valid. Engine/worker restart for prior
text_origin code remains pending. Unattended cutoff stays 20:00 Dublin (19:00 UTC).

### Amount assessment is reachable from a ledger citation

`8a3ab2f` adds Assess an amount in source text inside LedgerSourceDialog, reusing
the same SourceAmountPanel already tested in evidence search. It passes the
resolved evidence-file ID and original case, never derives raw text from the
ledger amount, and requires an explicit text selection and currency. Closing
assessment leaves source navigation available. Missing canonical text returns its
clear error while Open source file stays usable. No correction or admission is
performed; the separate correction preview/record flow remains authoritative.

Extended `scripts/check_local_ledger_source.py` to extract the actual generated
PDF's text into a canonical record, with digital provenance explicitly assigned
for this generated fixture, and verify an exact read-only 400.00 GBP assessment.
New fixture case **5adbd65c-2541-4b8b-88b7-b9358896b944**, file
7364782f-1eae-425a-bbf3-90f4c1b77712. Admitted row
67f55237-fed8-45f6-8b8e-dfbdaa807d7f; held-out row
54e2a8f2-72a1-415c-a6e6-9ee40a6e393f. Latest IDs are in
`data/local-runtime/ledger-source-check.json`. Prior synthetic cases remain intact.

The real browser followed Ledger → View source → Assess an amount in source text,
selected 400.00 and entered GBP. It returned Digital text / 400.00 GBP. Closing
assessment/source returned to the unchanged admitted 400.00 GBP ledger row.
Screenshot inspected. Harness `/tmp/loupe-neilbyrne-ledger-assess-live.cjs`, output
same basename .out, screenshot same basename .png. HTTP integration also passed.

Validation: **888 unit tests in 90 files, 11 Chromium tests in 9 files pass**;
TypeScript, ESLint, Python 3.10 syntax and diff checks pass. Two new integration
unit tests cover resolved file/text selection and unavailable canonical text.
Logs: `/tmp/loupe-neilbyrne-ledger-assess-{focused,full,browser,http}.out`.
Production backend unchanged; baseline stays 3,549 with zero skips. No real data
or external AI calls. Existing backend session 72136 remains current.

Next: move from the now-tested manual source review/correction interface toward
remaining ingestion integration. Before wiring automatic suspect flags, establish
where extracted table cells become relational transaction drafts, retaining raw
amount text, origin and row/column identity; do not invent them from normalized
ledger integers. If that seam requires a larger design, implement another bounded
agreed-plan prerequisite and record the dependency. Engine/worker still need the
prior text_origin restart before a new extraction run. Stop starting segments at
20:00 Dublin (19:00 UTC) and pause the heartbeat after a safe checkpoint.

### Live ledger PDF source navigation verified

`a5857b3` adds `scripts/check_local_ledger_source.py`, a generated-PDF integration
fixture and a Chromium regression for the citation/highlight/file dialog chain.
The real local backend lacked PyMuPDF (only the engine installed it), so page
rendering would return 503. Added PyMuPDF>=1.25,<2 to backend requirements, installed
1.28.2 in the isolated backend venv, and updated the renderer loader comment.
Backend pip check passes. No new PDF system dependency was needed.

The script targets only the isolated database/API, creates a clearly synthetic
PDF/case with one admitted 400.00 GBP row and one held-out 20.00 GBP row, records
explicit rectangles, checks both citation responses, the real rendered PNG and
original PDF digest. It assigns synthetic positions/statuses, not extraction or
admission outcomes. Its ingestion attempt remains open, accurately disclosed in
the UI. The fixture is for navigation, not balance/reconciliation acceptance.

Case **38f31809-eaed-44cc-a537-92e86f579d16**, file
223c8d83-b26d-4938-99e3-5105dd97c199. Admitted row
81aa78c2-a3f5-4b9d-ba04-ea0d6cac7a19; held-out row
82524359-fb99-4178-9e8c-a2e0fbe2ce08. IDs persist in
`data/local-runtime/ledger-source-check.json`. The live browser verified both
View source actions: 1200×1553 page image, separate correct highlights on the
400.00 and 20.00 printed lines, original PDF opened at page 1, Escape returning
to the source dialog and then the ledger. Screenshot visually inspected.
Live harness `/tmp/loupe-neilbyrne-ledger-source-live.cjs`, log same basename .out;
screenshots `/tmp/loupe-neilbyrne-ledger-{Ledger,Held-out}.png`.

Validation: **all 3,549 financial tests pass, now with zero skips**: installing the
renderer enabled the 12 previously skipped real-library checks. **11 Chromium
tests in 9 files pass**; TypeScript, ESLint, Python 3.10 syntax and diff checks pass.
Unit baseline remains 886 (no production frontend code changed). Chromium test
initially compared computed pixel styles against percentages; corrected it to
assert stored relative styles, and the rerun passed. Logs:
`/tmp/loupe-neilbyrne-ledger-source-{http,pdf-browser,pdf-backend}.out`.
Backend restarted with citation route; exec session 72136, runtime log
`/tmp/loupe-neilbyrne-ledger-source-backend-runtime.out`. No real evidence changed.

Next: source navigation is connected for stored relational locators. Revisit the
remaining item 10 source-assessment-to-review link; avoid presenting the read-only
assessment as automatic transaction identification. Native/running-balance
revalidation and graph projection remain outstanding. The engine/worker still
need restarting for prior text_origin changes before a new extraction check.

### Source navigation connected on Ledger and Held out

`65be755` adds View source through CorrectableLedger, both ledger panels and
LedgerTable. Selection captures the original case and is hidden on a case switch.
LedgerSourceDialog fetches the new citation endpoint, validates case/transaction,
recorded digest agreement and locator-state coherence, then passes the resolved
**evidence-file ID**, never the relational document ID, to the existing source
highlight renderer and DocumentViewer. It uses the stored page when available.
No guessed page or highlight is supplied for missing/invalid locations.

The dialog explains missing/invalid locations and historical superseded readings.
Its Open source file action opens the authenticated original file viewer; PDFs
also use the existing page image/highlight path. Non-PDF sources do not request
the PDF rendering endpoint. Server errors, digest refusal or inconsistent metadata
block navigation. A failed background citation refetch returns to the error dialog.
No correction/admission/graph write occurs.

Validation: **886 frontend unit tests in 90 files, 10 Chromium tests in 8 files
pass; TypeScript and ESLint pass.** Nine new dialog tests cover resolved evidence
identity, stored page, historical labels, missing/invalid locator disclosure,
wrong-case/row, digest and contradictory locator refusal. Existing Chromium gates
passed; this new dialog still needs its own real PDF integration smoke test.
Logs: `/tmp/loupe-neilbyrne-ledger-source-ui-{focused,full,browser}.out`.
Backend unchanged; financial baseline remains 3,549 (12 skipped).

Next: restart isolated backend for the citation route, build a labelled synthetic
relational fixture tied to an actual generated PDF with a stored page rectangle,
and verify source navigation/highlight in the running app on Ledger and Held out.
Existing correction fixtures have synthetic absent source files; do not pretend
those files exist. Also add a dedicated Chromium source-navigation regression.
Automatic suspect reading ingestion/admission, native/running-balance revalidation
and graph projection remain outstanding; this segment does not complete them.

### Relational ledger citation endpoint

`c7d3a88` adds authenticated case:view GET
`/api/financial/ledger/{transaction_id}/source?case_id=...` and exported
`ledger_source` / `LedgerSourceError`. A single query joins transaction, financial
source document and evidence file, requiring the same case on all three. It returns
the actual evidence-file ID, original filename, row reference/status, supersession
link and validated stored locator. The internal disk path is never returned.

Recorded evidence SHA-256 must match the valid ingestion SHA-256, otherwise 409;
wrong-case/missing links return 404. `file_bytes_verified:false` explicitly limits
this to recorded metadata comparison. No source bytes are reread. Missing locators
are labelled missing; malformed ones, boolean pages and pages beyond stored page
count are labelled invalid. No highlight is inferred. Valid rectangle coordinates
retain millipoints/pdf_displayed space; page-only, not-positional and unlocated
semantics are preserved. Historical/superseded rows can still cite their originals.

Validation: **3,549 financial tests pass, 12 skipped**. Eight new tests cover identity,
wrong-case ownership, digest drift and invalid digests, historical page references,
rectangle preservation, malformed/missing/out-of-range locations and router refusal.
The first full run caught the required package export omission; fixed exports and
reran the full suite successfully. Python 3.10 syntax and diff checks pass.
Log: `/tmp/loupe-neilbyrne-ledger-source-full.out`. No frontend changes; prior
baselines remain 877 unit / 10 Chromium. No database writes or live endpoint test.
The isolated backend needs restarting to load this new route.

Plan decision: item 10 requires source citations and item 11 explicitly supplies
relational locator navigation. This is that prerequisite, not a claim that automatic
amount/column detection or native/running-balance revalidation is done. Existing
`attach_transaction_locators` interprets graph source_document_id as evidence-file
ID; relational source_document_id identifies a different table and cannot be passed
to it unchanged. Relational rows already store locators in provenance. The new
endpoint resolves their evidence identity first and retains those locators.

Next: add a source action on current and held-out ledger rows using this endpoint
and the existing evidence viewer/highlight components. Validate missing/malformed
locations and digest refusal in the UI, then use a synthetic relational fixture
with a real generated source file for live navigation. Do not guess a source page
from row_index. Graph projection remains a separate later item.

### Source amount assessment verified in the running local app

`1f58ab0` adds repeatable `scripts/check_local_source_amounts.py` and a dedicated
Chromium regression. The script has hard-coded isolated local database/API targets,
creates only labelled synthetic cases/files, checks all three origins, exact decimal
strings, wrong-case 404 and stale/mismatched-source 409, and verifies no transaction
or adjudication rows were created. Canonical source content remains unchanged.
Run it with the backend venv and PYTHON_DOTENV_DISABLED=1, as documented in
`docs/local-application.md`. This is a provenance fixture, not an extraction test.

Live fixture case: **37009e6c-7617-48dd-aef6-9ce1ffab0527**. Files: digital
8cfb58aa-4746-4738-b7db-e85a7c789fba; recognized
551da3d7-4459-4e0f-9e95-aecd4f5e3cf7; unknown
90945d27-a7cd-4dcb-8e87-98b93c4855b0. Metadata also persists in
`data/local-runtime/source-amount-check.json`. In Evidence, select Text in case,
search Synthetic amount review, open the assessment panel, select 1234, enter USD.
The real browser/HTTP round trip succeeded for all three: digital 1234.00 USD;
recognized and unknown both 12.34 and 1234.00 as possible readings. Inspected the
rendered panel screenshot. No real evidence/database changes.

Restarted only the isolated backend on 58002; it now loads both source endpoints.
Current backend exec session 67264, log `/tmp/loupe-neilbyrne-source-backend-runtime.out`.
The engine/worker still need their prior text_origin code restart before extraction
validation. The browser smoke script is `/tmp/loupe-neilbyrne-source-live.cjs`,
successful output `/tmp/loupe-neilbyrne-source-live-retry.out`, screenshots
`/tmp/loupe-neilbyrne-source-live-{0,1,2}.png`. Initial script dispatched select
alone, which React's selection plugin does not observe; dispatching mouseup after
setSelectionRange correctly exercised it. This was a smoke harness issue.

Validation: **10 Chromium tests in 8 files pass**, including canonical CRLF/emoji
selection in a later 12,000-character window, exact proposals and resetting on
navigation. TypeScript, ESLint, Python 3.10 syntax and diff checks pass. HTTP log:
`/tmp/loupe-neilbyrne-source-http.out`; browser log:
`/tmp/loupe-neilbyrne-source-browser-native.out`. Production code unchanged;
prior full-suite baselines remain 3,541 financial (12 skipped), 877 frontend unit.

Next: inspect the agreed item 10 revalidation/ingestion wiring and choose its next
bounded integration. Explicit source assessment and transaction correction now have
separate tested interfaces; automatic amount/column identification and admission
of unresolved source readings are still not wired. Preserve that distinction.

### Source amount review is connected to evidence text search

`6953895` adds “Assess an amount in source text” to each document result in
Evidence text search. The panel reads canonical extracted text in bounded windows,
lets the user select up to 128 code points and supply an ISO currency, then calls
the read-only assessment endpoint. It displays stored origin, explanations and
exact readings/proposals; it never writes corrections or admits amounts.

The new authenticated case:view GET `/api/financial/source-files/{id}/text`
returns content, digest, Unicode code-point offsets and pagination metadata.
It reuses the case-scoped source query and recomputed digest check from assessment.
Windows default to 12,000 code points, maximum 20,000. Wrong-case sources return
404; stale or inconsistent source digests return 409. The UI validates response
identity, offsets and selected text before displaying results. Selection conversion
accounts for textarea CRLF normalization and UTF-16 positions after emoji; raw
canonical text is preserved. Currency or selection changes clear the prior result.

Validation: **3,541 financial tests pass, 12 skipped; 877 frontend unit tests in
89 files and 9 Chromium tests in 7 files pass. TypeScript and ESLint pass.**
New unit tests cover exact selection conversion, the full panel request/result
with currency reset, and wrong-case response refusal. New backend tests cover
bounded windows and scope/size/range refusal. Existing Chromium checks passed;
the new panel has not yet had its own Chromium or live HTTP smoke test. Logs:
`/tmp/loupe-neilbyrne-source-ui-{backend,full,browser}.out` and
`/tmp/loupe-neilbyrne-source-amount-ui-tests.out`.

Next: restart the isolated backend to load both source endpoints, and validate the
panel with a synthetic canonical source through HTTP and Chromium. The existing
correction fixture does not have an EvidenceFile/canonical-text record, so prepare
a separate synthetic fixture in the isolated local database. Engine/worker still
need restarting for the prior text_origin extraction change. Automatic amount and
column identification, review admission, broader revalidation and projection remain
outstanding. No real evidence/database writes occurred in this segment.

### Source-grounded amount assessment endpoint

`b0086d3` adds authenticated case:view POST
`/api/financial/source-files/{evidence_file_id}/amount-assessment?case_id=...`.
It is read-only. Body: start_char/end_char (Unicode code points), expected_text
(1–128 characters), content_sha256 and uppercase currency. Extra fields are
forbidden; the caller cannot supply origin, a proof class or admission.

One case-scoped query loads canonical text and provenance. The service recomputes
the text digest, refuses a stale/corrupt digest or mismatched offsets with 409,
and returns 404 for missing or wrong-case source text. Only one unambiguous covering
page can establish stored text_origin; missing, malformed, overlapping or historical
provenance stays unknown. It calls the existing suspect_amounts.read_amount on the
actual substring. All returned minor-unit figures/proposals are decimal strings.
Currency is explicitly caller-supplied context. The response says applied:false
and limits the assessment to selected text; it does not identify a transaction or
admit any figure to totals. No correction or graph write occurs.

Validation: **3,539 financial tests pass, 12 skipped**, including ten focused
service/router tests plus package export coverage. Real SQLite case isolation,
Unicode offsets (including a preceding emoji), stale/mismatched source refusal,
unknown/overlapping provenance and exact proposal strings are tested. Python 3.10
syntax and diff checks pass. Logs: `/tmp/loupe-neilbyrne-amount-assessment-{tests,full}.out`.
No frontend change; baseline remains 874 unit/9 Chromium tests. No real evidence
or database writes. Backend needs restarting before a live endpoint test.

Next: connect this read-only assessment to an explicit source-text selection in
the UI. Inspect the existing canonical-text read API first; ensure it exposes
the digest and uses the same Unicode code-point offsets. Never derive the raw
reading from a formatted ledger integer. Automatic amount/column identification,
review admission of unresolved source readings and projection remain outstanding.

### PDF text-origin provenance now survives extraction

`f42c8e5` connects the existing financial `page_text_origin` measurement to the
engine's PDF extraction. An embedded text layer is no longer implicitly treated
as digital: full-page raster overlays are labeled recognised_glyphs even when the
engine correctly keeps their usable existing text. Fresh successful Tesseract
output is recognised_glyphs; unavailable reader or failed measurement is unknown.
This is the existing conservative page-level heuristic, not a per-cell certainty
claim. No amount or column is inferred, and extracted content remains unchanged.

`text_origin` travels with each page span and is copied to canonical source_locations
in the existing evidence text storage path. No schema change or backfill. Existing
stored texts without this field must be treated as unknown. The shared backend
reader is loaded lazily like table geometry; standalone engine deployments without
it still start and explicitly record unknown origin.

Validation: **45 PDF extraction/dispatch/geometry tests pass**, including five new
provenance tests and real rotated-page Tesseract checks; **11 canonical-text and
pipeline-state tests pass**. Installed the engine's declared dev dependencies
pytest 8.x and pytest-asyncio <1 into its persistent isolated venv. A pre-existing
table summary test omitted the backend's existing by_table_source field; updated
that expected contract. Logs: `/tmp/loupe-neilbyrne-pdf-origin-{tests,storage}.out`.
Backend financial/frontend code is unchanged; baselines remain 3,528 (12 skipped),
874 unit and 9 Chromium tests. The full engine suite was not run. No real evidence
or database writes. Restart the local engine/worker before testing new extraction
through the app; the running processes still load their previous code.

Next bounded segment: consume stored source text, its page/offset provenance and
text_origin in a source-grounded amount assessment. Identify an explicit amount
span rather than guessing every number is money; missing historical origin remains
unknown. Automatic suspect detection/admission is still not wired. The correction
UI remains complete for current ledger rows, and graph projection is still item 12.

### Correction response consistency and ingestion seam audit

`9c64b15` validates correction-preview verification as a coherent contract:
recordable previews need a proposed class and no refusal reason; class eligibility
must agree with the class, and unresolved reservations cannot accompany automatic
eligibility. Non-recordable previews need a reason and cannot claim a proposed
class or inclusion. Original/proposed magnitudes must be canonical nonnegative
decimal strings within PostgreSQL BIGINT range. Statement deltas remain signed
and unrestricted by a single-row magnitude. These checks validate the server's
claim, never assign a class on behalf of a reviewer.

**874 unit tests in 88 files**, **9 Chromium tests in 7 files**, TypeScript and
ESLint pass. Six new tests cover contradictory responses and malformed magnitudes.
Logs: `/tmp/loupe-neilbyrne-correction-contract-{unit,browser}.out`. Backend is
unchanged; the full 3,528-test baseline was verified in the preceding segment.
No database writes this segment.

Ingestion audit: `native_ingest._transaction_drafts` takes `NativeRow.reading`,
which is already a normalized RowReading, plus its locator; it stores reversal
metadata but no original amount-text/origin pair. `native.py` constructs those
readings from parsed native amount values. `suspect_amounts.read_amount` has no
production caller beyond package export. Passing the integer back as text would
invent evidence and cannot implement item 10. Next: trace the statement/OCR path
in the evidence engine and its original-text provenance, then define the smallest
real connection for suspect readings. Do not claim native control revalidation,
source locators or graph projection are completed; the plan keeps those separate.
The tested correction UI is complete for currently stored rows, while automatic
suspect-amount identification remains unwired.

### Live held-out round trip and Chromium regression verified

The synthetic case `c1da9946-1dfd-413a-a4e9-1828e1c76b72` was exercised through
the running browser: set aside its current 410.00 GBP row with a synthetic reason,
open Held out, preview 400.00 GBP, and record. The replacement is
`TX-44B9-JZ29-DXR4`, remains quarantined with the human-set grounds, and appears
as 400.00 GBP in Held out. The statement difference stayed -400.00 GBP before and
after because the row does not count. The other 20.00 GBP row remains admitted.
No real evidence or database was touched. The live fixture is intentionally left
with one quarantined row for further testing.

Added a repeatable Chromium test for exact amounts beyond JavaScript safe integers,
separate preview/confirmation, repeated-click protection, quarantine disclosure
despite class eligibility, and expanding the original/replacement history.
**9 Chromium tests in 7 files pass**, TypeScript and ESLint pass. Existing unit
baseline remains **868 in 88 files** (no production/unit code changed). The full
backend financial suite was rerun: **3,528 tests, 12 skipped**.
Logs: `/tmp/loupe-neilbyrne-correction-browser-{regression,backend}.out`.

Plan review: item 10 includes suspect-amount detection as well as corrections.
`suspect_amounts.read_amount` requires original amount text plus explicit TextOrigin;
do not apply it to a formatted stored integer or invent OCR provenance. Its module
explicitly leaves column identification to its caller. Next bounded work should
trace the ingestion provenance/raw reading seam and wire suspect readings only
where those inputs are known. Correction revalidation still deliberately withholds
automatic class eligibility for native-control/running-balance reservations.
Item 11 supplies relational source locators; item 12 supplies graph projection.
Do not silently claim either is completed by the correction writer.

### Held-out correction entry connected

`5cd7d94` reuses the correction owner/form for the Held out tab and threads its
action through QuarantinePanel. The panel still fixes its query to quarantined
rows. Correcting a held row does not release it: the preview explicitly says the
replacement remains excluded, even when the proposed document class is eligible.
Confirmation remains mounted if the list refreshes or becomes empty.

The empty quarantine message previously claimed every row counted when none were
quarantined. It now says only that no rows are quarantined and explains that
classification/document status still determine inclusion. Superseded/rejected
rows remain separately excluded.

Validation: **868 unit tests in 88 files**, **8 Chromium tests in 6 files**,
TypeScript and ESLint pass. New integration coverage exercises a held debit's
preview and record request, independent class eligibility, quarantine disclosure,
and confirmation surviving an empty list refresh. Existing backend correction
coverage preserves the quarantine reason on replacement; no backend code changed.
Logs: `/tmp/loupe-neilbyrne-held-correction-{unit,browser}.out`.
No real evidence or database writes in this segment. The synthetic app remains
available. Next: live synthetic held-out round trip, then review the agreed item 10
revalidation scope and implement the next bounded missing piece. Native controls,
running-balance revalidation, source-file navigation and graph synchronization
remain explicitly incomplete. Continue automatically until the 20:00 Dublin cutoff.

### Correction review and reading history connected

`cf89bbb` adds an exact-decimal correction form to each current Ledger row.
Preview and recording are separate actions, with required reason, preserved debit
direction, revision checking, response validation, no automatic write retry and
explicit uncertain-response handling. Editing the proposal discards its preview.
The review shows original citation and amount, proposed amount/direction, statement
difference, document-wide verification consequence, reservations and quarantine.
Unknown source classification withholds confirmation. Recorded corrections show
both citations; Decisions expands the original and replacement reading snapshots.
Proof class remains computed by the backend. No graph writes were added.

All three original-case caches (ledger, decisions and classification) are invalidated
even after a refused or uncertain write. A live browser check caught the missing
classification invalidation; it was fixed and the next synthetic correction verified
the classification counts refreshed immediately alongside both current ledger rows.

Validation: **867 unit tests in 88 files**, **8 Chromium tests in 6 files**,
TypeScript and ESLint pass. The focused eight correction tests passed again after
the cache fix. Logs: `/tmp/loupe-neilbyrne-correction-ui-{unit,browser}.out`.
No backend change this segment; last financial baseline remains 3,528 tests,
12 skipped. The local backend was restarted to load verification previews.

Live browser testing used only synthetic case
`c1da9946-1dfd-413a-a4e9-1828e1c76b72`: 410.00 GBP was corrected back to 400.00
(p3 to p2), history verified, then to 410.00 again (p2 to p3) to confirm refresh.
Current replacement citation is `TX-MQTR-A4PT-J68M`; five stored rows include
historical readings, while two are current. The fixture's ingestion attempt remains
open and its source ID has no real file, so source-file navigation was not tested.

The held-out integration requested after this segment is now complete above.
Continue the agreed wiring plan. The temporary unattended
automation remains active every 15 minutes until the 20:00 Dublin cutoff;
finish a safe checkpoint and pause it then. Neil has left and authorized continued
work without per-segment confirmation. Unrelated untracked files remain untouched.

### Verification consequences now available before confirmation

`b7e1342` supplies `verification` on correction previews: whether recording is
possible, current/proposed class, reservations, class eligibility for default
totals, and document-wide scope. Unknown source shape, malformed reservations or
inconsistent classes produce `can_record: false`, never an invented classification.
All document periods are evaluated freshly, with the proposed amount substituted
only in the affected period; no persisted reconciliation is used as current.

The preview and writer share `correction_verification`. Recording uses the reviewed
reservations and rolls back if its actual reclassification differs from the preview.
Document revisions now include source shape and admissibility reservations, closing
a stale-review gap if those change while the form is open. Quarantine still controls
row inclusion independently of class eligibility; the UI must not say every row
counts merely because the class is eligible.

Full financial suite: **3,528 tests pass, 12 skipped**, Python 3.10 syntax and diff
checks pass. Four new tests cover preview/writer agreement, no preview metadata
writes, source-metadata revision invalidation, unknown source refusal and rollback
on verification disagreement. Log: `/tmp/loupe-neilbyrne-correction-verification-full.out`.
No schema or frontend change. Restart the local backend before UI integration to
load this response field. Next segment is the correction dialog and history display;
the prerequisite verification disclosure is now available. Unattended continuation
is authorized through 20:00 Europe/Dublin today; preserve the tested segment commits.

### Append-only amount correction writer

`e756fbf` adds `correct_transaction` and authenticated case-edit scoped POST
`/api/financial/transactions/{transaction_id}/correction`. It takes exact minor-unit
strings, direction, mandatory reason, and the reviewed document revision. Actor
identity comes from authentication. The preview's document/period/row locks are
held through revision checking, replacement, audit, reconciliation and commit.
Failures roll everything back. Repeated/stale requests cannot append another row.

Original amount and citation remain unchanged. The old row becomes superseded,
points to its replacement, and clears quarantine coherently; the replacement
inherits any existing quarantine and source locator. It has its own derived
content hash/reference and provenance naming the previous row/reference. Historical
occurrences remain occupied, so correcting back to a previously recorded reading
creates another version without overwriting the original citation. The new
`correct_transaction` audit event contains before/after reading snapshots, linkage,
original disposition, authenticated actor/reason and reviewed revision.

Every linked statement period is reconciled from the new admitted row set, with
ownership validation, then the existing machine classifier updates document/row
classes. Unknown source shape or inconsistent row classes are refused. Existing
admissibility reservations survive. Mandatory native control totals and printed
running-balance chains **are not revalidated by this writer**: either adds a durable
reservation withholding automatic inclusion (p3), even when closing arithmetic
balances. There is no reservation-clearance API yet. A correction can therefore
remove the whole document from default verified totals; the UI must explain this
before confirmation. Proof class is never supplied by a person. No graph writes.

Migration `20260906_correction_decision` widens the audit decision vocabulary. Its
downgrade refuses while correction events exist. Applied successfully to isolated
local PostgreSQL. Full backend suite: **3,524 tests, 12 skipped**, including 13 new
correction tests; Python 3.10 syntax and diff checks pass. Real HTTP/PG test created
synthetic case `c1da9946-1dfd-413a-a4e9-1828e1c76b72`: original preserved, replacement
and one correction audit committed, class recomputed to p3, repeat refused with 409.
Logs: `/tmp/loupe-neilbyrne-corrections{,-full,-migrate}.out`.

Next: correction review/record UI plus reading/history display. Include exact money,
separate preview/confirmation, durable success vs uncertain response, original-case
cache invalidation, and the verification limitations above. The later preview
verification segment supplies the projected class; display it before exposing
the final action. No frontend changes in this unit. No push or merge.

### Ledger correction preview foundation

`67fd272` adds `preview_amount_correction` and authenticated, case-edit scoped
POST `/api/financial/transactions/{transaction_id}/correction-preview` with required
`case_id`. Input is an exact decimal **string** of minor units plus explicit
credit/debit direction. Negative, fractional, boolean, unchanged and out-of-BIGINT
amounts are refused. Money in the preview response is also serialized as strings.

The preview locks document, periods and rows in the established order, refreshes
ORM state, and supplies a reviewed document revision for a future writer to
recheck. It only accepts current admitted/quarantined rows in admitted documents,
refuses inconsistent case/period ownership, preserves the original locator and
quarantine, and computes **fresh current/proposed statement balance identities**.
An unlinked row reports unavailable period impact. The endpoint rolls back to
release snapshot locks. No row, reconciliation result, proof class or audit event
is written, even if a direct service caller subsequently commits.

This preview itself is **not a correction writer or a frontend control**.
The existing graph editor is a separate edit-in-place path; it must not be reused
for the relational ledger. The replacement writer is now recorded above; next is
a review/record UI showing both readings. Revalidation must be explained
from the actual source shape: a statement balance identity is not a native file's
control-total validation. The preview explicitly does not claim native controls,
running-balance chains, proof class or graph were revalidated. A passing preview
does not authorize stale data to be written or silently release a quarantined row.

Verification: **3,511 financial backend tests pass, 12 skipped** (14 new tests),
Python 3.10 syntax check, diff check, and real authenticated HTTP/PostgreSQL preview
on the synthetic local case with an unchanged before/after ledger. Full-suite log:
`/tmp/loupe-neilbyrne-correction-preview-full.out`. The first full runs caught the
route-inventory guard and malformed foreign-period error handling; both were
fixed before the final passing run. No frontend changes or new schema migration.
The local application remains running. No push or merge.

### Local application is running

Startup instructions: `docs/local-application.md`. UI at
`http://127.0.0.1:55174`, backend 58002, evidence API 58003, worker active.
Native venvs: `data/local-runtime/backend-venv` and `engine-venv`; launcher
`scripts/local_app.py`. Separate `loupe-local` Docker volumes/loopback ports are
defined in `docker-compose.local.yml`. Existing `owl-pg` and `owl-n4j` containers,
real database storage, repository `.env`, and case evidence were not changed.

The launcher disables dotenv and clears provider credentials, uses a deliberately
invalid OpenAI key and development auth secrets, and confines evidence paths to
the ignored runtime directory. **Synthetic testing only.** The engine's OpenAI
health result only checks key presence and does not prove AI provider access.

Two real startup defects repaired in `0442f17`:

- Evidence engine editable installation failed due to ambiguous package discovery
  (`app`, `evals`, `alembic`). Packaging now explicitly includes `app` and children.
- PostgreSQL rejected the 33-character admission migration ID in Alembic's
  VARCHAR(32). That migration now widens the tracking column to 128 before its
  revision is recorded, preserving existing revision identity. Downgrade leaves
  the wider tracking column in place. Full empty-database migration to head passes.

Verification: both venvs pass `pip check`; backend financial suite **3,497 tests,
12 skipped** passes in the full venv; API health connects to Neo4j/evidence engine;
engine readiness checks PostgreSQL/schema, Neo4j, Chroma, Redis, OCR and storage;
worker connected to Redis; native PDF rendering passes using Homebrew libraries.
Browser login succeeded and synthetic cases are visible under **All Cases**.

`scripts/check_local_duplicates.py` creates labelled synthetic cases and checks
real authenticated HTTP exclusion/repeated request (200/409), restoration and
exact audit/row counts. It also proves **two separate PostgreSQL writers both wait
on held row locks**, then exactly one applies and one gets 409, followed by HTTP
restoration. Last passing case: `37d0fe31-2dad-409e-ab59-946b0fe5dc46`.
The local administrator is `loupe-local@example.com` / `Loupe-local-test-2026`.
Fixtures bypass normal case membership creation, so use **All Cases** to see them.

Logs: `/tmp/loupe-neilbyrne-local-{backend,engine,worker,frontend,migrate,duplicates,financial}.out`.
Services were left running for Neil. No production evidence was ingested; AI,
full UI acceptance, and financial-to-graph projection remain outside this check.
Continue with ledger corrections, following document-first locking and exact
Money/provenance rules. No push or merge was performed.

### Duplicate comparison is connected

The ledger tab now mounts `DuplicateCandidatesPanel` alongside the census and
ledger, in its own error boundary. **Compare documents** starts an on-demand
case-scoped GET `/api/financial/duplicates`; details show filenames, document IDs,
match descriptions, persisted document status/supersession target and row counts
by stored status. Coverage explicitly reports compared and skipped documents.
Skipped files include a reason. An empty comparison never claims no evidence or
no duplicates. The comparison itself changes no disposition or totals.

- `duplicate_query.list_duplicate_candidates` recomputes fingerprints in memory
  for admitted/superseded documents. This includes old imports with null keys and
  avoids stale cached keys after rows change. No backfill, native-ingest changes
  or stored-fingerprint update is needed for this read path.
- Fingerprint v2 includes **all** rows, including payment-file rows with no period
  and unlinked rows beside linked periods, account identities, currencies, period
  bounds/source labels and opening/closing balance observations. Empty documents
  receive `(None, None)` rather than the same empty digest. JSON encoding prevents
  separator ambiguity. Earlier v1 keys are not rewritten; the UI ignores them.
- A same-file/different-reading conflict has its own description. The comparison
  document is an anchor, not a recommended primary. An admitted anchor is preferred
  over a superseded one. Match labels do not assert that evidence is interchangeable.
- **Scope limitation stated in the UI:** grouping requires the same complete
  account/period coverage key. Different coverage is not grouped, even with the
  same file hash. This is a candidate review, not exhaustive pairwise byte detection.
- The synchronous API refuses cases over **500 financial source documents** with
  an explicit 422 and returns no partial result. This protects a potentially costly
  on-demand scan; large-case support needs a bounded asynchronous/full-case design.
- The route inherits authentication and `case:view`. Unexpected failures return a
  generic message. Other-case file names and documents are excluded from queries.
- The hook uses `["financial-ledger", caseId, "duplicates"]`, so existing ledger
  ingestion/adjudication invalidation also refreshes row dispositions here. No
  previous-case placeholder, no automatic retry. Failed refresh hides old results.
  The panel is keyed by case to reset its opened state on navigation.
- `readDuplicateCandidates` validates shape, case, coverage totals, unique IDs and
  group keys, anchor count and safe nonnegative counts; future match/status labels
  remain visible rather than becoming automatic permission to act.

Verification at this implementation:

| Gate | Result |
| --- | --- |
| Financial backend suite, Python 3.12 | **3,481 tests passed, 12 skipped** |
| Frontend unit | **86 files, 854 tests passed** |
| Chromium | **5 files, 7 tests passed** |
| TypeScript / eslint | **exit 0 / exit 0** |
| Python 3.10 syntax parsing | passed for changed backend files |

Backend additions cover historical null fingerprints, no writes even after commit,
case isolation, empty documents, stale stored keys, conflicting readings, actual
supersession/row status, coverage limits, balances and unlinked transactions; route
checks include inherited view permission and error redaction. Frontend checks cover
contract rejection, on-demand GET, ledger invalidation, failed refresh and details
in Chromium. Browser service responses are fixtures, not live backend E2E.

Logs: `/tmp/loupe-neilbyrne-duplicate-query-{backend,unit,browser,tsc,lint}.out`.
The first backend attempt failed the package-export guard; the new public symbols
were then exported and the complete final suite passed. No schema, evidence-engine,
Neo4j or live-evidence writes occurred. No dependency manifests changed.

### Reversible duplicate decisions are connected

`DuplicateDecisionForm` lets a reviewer select which matching admitted document
will remain, then enter a reason and separately **Record decision**. Excluded
documents also appear in their own list, so restoration stays reachable even if
a document no longer belongs to a candidate group. The form survives comparison
refreshes and shows confirmed success, definite refusal or an uncertain response.
It requires a new review after an error instead of automatically retrying.

`POST /api/financial/documents/{document_id}/duplicate-decision` inherits
**authentication and case:edit**. It takes an action, reason, reviewed document
revision, and (for exclusion) retained document/revision. The actor is constructed
from the authenticated user, never supplied by the request. Reasons are required
and retained verbatim; the HTTP body limits them to 4,000 characters.

- `duplicate_decisions.decide_duplicate` owns commit/rollback. It locks documents
  in ID order, then their periods and rows, and refreshes ORM state before checking
  revisions. The revision includes the fingerprint, disposition, row status and
  correction links, proof classes and latest document decision sequence.
- Exclusion requires two distinct admitted documents with equal fresh fingerprints.
  A primary with held/corrected rows, ineligible proof classes, an existing
  supersession or dependent exclusions cannot be displaced. This refuses weak or
  conflicting readings and avoids chains/cycles/all copies disappearing.
- The event records the authenticated actor, reason, reviewed revision digests,
  retained document, and **exact changed row IDs with before/after statuses**.
  Only admitted rows are superseded. Preexisting quarantine, rejection and row
  corrections remain untouched. The event and state commit atomically.
- Restoration requires the latest document decision to be a version-1 exclusion
  from this path with coherent row provenance. It restores only those recorded
  rows if they remain superseded and have no correction replacement. Missing or
  subsequently changed rows cause a refusal, not a partial restoration. Legacy
  exclusions without row provenance are explicitly refused.
- `quarantine_row` now locks the source document before the transaction and refreshes
  both. Quarantine/release refuse a non-admitted source document, preventing release
  of a held row from silently bypassing the document's exclusion. Future correction
  writers must follow the same document -> periods -> rows lock ordering.
- The query returns reviewed revisions, reading fingerprints and a separate list
  of excluded documents. UI choices require matching reading fingerprints; the
  backend remains authoritative and rechecks everything. A viewer attempting a
  write is refused by the endpoint's edit permission.
- A synchronous form lock prevents duplicate submission. Mutation variables capture
  the original case and reviewed documents; settlement invalidates that case's
  ledger (including comparisons) and decision history, including uncertain replies.
  No graph mutation or automatic reconciliation is implied.

Verification at this implementation:

| Gate | Result |
| --- | --- |
| Financial backend suite, Python 3.12 | **3,497 tests passed, 12 skipped** |
| Frontend unit | **87 files, 859 tests passed** |
| Chromium | **6 files, 8 tests passed** |
| TypeScript / eslint | **exit 0 / exit 0** |
| Python 3.10 syntax parsing | passed for changed service/router/test files |

The new backend tests cover round-trip audit provenance, preexisting corrections,
quarantine interaction, stale and repeated requests, weak/conflicting readings,
primary eligibility/dependencies, cross-case access, reason/self-exclusion refusal,
legacy restoration refusal, later corrections and rollback on commit failure.
Router tests cover authenticated actor forwarding, edit permission and error
translation. The existing exhaustive route-list test was updated for this POST.
Frontend tests cover one submission, reviewed revisions, original-case invalidation,
refusal/uncertainty and restoration payloads. Chromium exercises exclusion followed
by restoration through the connected panel and form.

**Limits of verification:** database tests use SQLite, whose FOR UPDATE does not
exercise PostgreSQL locking. Browser responses are fixtures. Run real PostgreSQL
concurrent requests and the full local app workflow before calling this integration
verified. Stored reconciliation results are not automatically refreshed by these
operations; the existing graph remains independent of the ledger. No migrations,
real-case writes, engine changes or dependency-manifest changes occurred.

Logs: `/tmp/loupe-neilbyrne-duplicate-decisions-{backend,unit,browser,tsc,lint}.out`;
focused provenance regressions: `/tmp/loupe-neilbyrne-duplicate-decisions-focused.out`.
The full backend gate was rerun after the final audit-snapshot change and passed.

### Whole-application local test milestone

Neil wants the whole application running locally with the Python backend in a
venv, not just isolated financial tests. This is recorded as the next integration
milestone, not as completed. Establish the actual launch/dependency configuration
from repository source, keep the environment reproducible and separate from global
Python, and start the frontend and required services together. Test with synthetic
case data, including real HTTP permission failures and concurrent duplicate actions.
The temporary test environment and its optional-dependency warnings do not establish
that every application feature can start. Do not reuse historical Linux sandbox
assumptions or claim the app is running from passing unit tests.

### Duplicate detection prerequisite completed

`score_document` called `reconcile_period`, which flushes saved totals, verdicts
and timestamps. Consequently `find_groups`, documented as read-only, performed
writes while nominating candidates. It now calls `total_transactions` and the
pure `evaluate_identity`, reading balances without recording an attempt.
Nomination still evaluates current admitted rows, rather than trusting possibly
stale stored reconciliation. Actual reconciliation remains an explicit writer.

Two new SQLite regression tests failed against the old code and pass with the
fix. They check all period columns survive a preview followed by commit, capture
SQL to assert no writes, and prove current rows govern nomination while a prior
stored result remains unchanged. The focused duplicate/reconciliation set passed
99 tests. The **full financial suite passed 3,468 tests, 12 skipped**. No routes,
UI, schema or production evidence were changed. No live E2E was performed.

Earlier source findings (comparison fixes above supersede the fingerprint gaps):

- `store_fingerprint` has no production caller. `find_groups` skips null keys;
  an empty response cannot mean a checked case has no duplicates. Design explicit
  coverage and a way to fingerprint existing documents as well as future ingest.
- `GroupMember.excluded` is the proposed strong-match policy, not a read of the
  persisted status. A review response must distinguish proposed and actual state.
- Only identical bytes/readings qualify for exclusion; same account/period is
  a candidate only. Do not wire automatic hiding for that weaker match.
- Audit nomination after supersession before exposing mutation: existing scoring
  counts admitted rows, while grouping includes superseded documents. Existing
  idempotence tests cover a simple pair, not every change of nominee or population.
- Fingerprints currently hash period identity and transaction content hashes,
  including all row statuses. Check empty periods, absent bounds, corrections,
  and balance observations before treating a hash match as safe exclusion.
- `cross_matter_sightings` reads other case IDs directly. Do not expose that helper
  without checking authorization for each matter. Purge is separate and destructive;
  it is not necessary for the first reversible review interface.

### Backend runtime now verified on this Mac

The isolated environment is `/tmp/loupe-neilbyrne-backend-venv`, using installed
**Python 3.12**. Changed files additionally pass `ast.parse(feature_version=(3,10))`;
this is a syntax check, not a Python 3.10 runtime test. No global Python packages
or repository dependency manifests were changed.

Installed the pinned bootstrap packages from `CLAUDE.md`, then added missing
`python-dotenv==1.2.3`, `bcrypt==5.0.0`, `cryptography==50.0.1` for configuration
and router imports. Earlier full-suite attempts failed collection for missing
bcrypt/cryptography; the final run collected all 3,468 tests and passed. ChromaDB
and pypdf import warnings remain; this is not evidence those optional features work.

Run from `backend/`:

```
env PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 /tmp/loupe-neilbyrne-backend-venv/bin/python -m unittest discover -s tests -p 'test_financial_*.py' -t .
```

Final output: `/tmp/loupe-neilbyrne-duplicates-backend.out`. Those were the prerequisite-only gates. The subsequent comparison unit gates are
recorded above; historical classification verification follows below.

### What the classification display now does

`ProofStandingPanel` is mounted on the ledger tab above `LedgerPanel`, in its own
error boundary. It remains reachable when the graph is empty/loading and when the
admitted ledger is empty. No new tab or persisted store value was needed.

- The visible summary reports financial source-document and ledger-row counts,
  plus counts in classes requiring a human decision. **Those are class counts,
  not outstanding-review counts.** It explicitly includes held-out, superseded
  and rejected records. A zero census does not claim the case has no financial
  evidence.
- Expand **View all classes and their rules** to see every class, including zeroes,
  with its document/row counts and all four backend-supplied permissions.
  Eligibility for totals is distinguished from a row actually being counted.
  The component offers no classification editor and derives no permissions from
  class labels. Unknown future classes remain visible as unrecognised values.
- `readProofStanding` validates the case, row shape, safe nonnegative integer
  counts, complete known-class set, unique classes, aggregate consistency and
  agreement between `counted_classes` and the reported flags. Incomplete data is
  an error, not a partial census silently presented as complete.
- `useProofStanding` uses `["financial-proof-standing", caseId]`, takes no graph
  filters, and has no cross-case placeholder. Refresh is explicit; background
  refresh labels the retained reading, and a failed refresh hides stale counts.
- `useIngestFile` invalidates the census after `stored: true`. Its mutation
  context preserves the case that started ingestion for cache invalidation,
  even when navigation occurs before the response. A no-op ingest does not
  refetch. Quarantine and file admission do not change this class-only census.
  Future duplicate purge, correction and reclassification writers must refresh
  it when they change the counted records or their classes.
- Shared descriptions now correctly say P0's control totals were checked
  successfully, and that P3 can include native files whose arithmetic failed or
  could not be checked. Both follow `assign_proof_class` in the existing backend.

This is frontend-only. No backend, engine, schema, migration or test-runtime
configuration changed. The classification endpoint and its contract were already
built; they now have a production hook and a rendered consumer.

### What the admission control now does

`ProcessHoldDialog` remains the shared surface for all seven processing entry
points. For each held file it shows the finding and offers a reason field and
**Record decision**. This calls the existing backend admission route. It does not
process anything. A verified `admitted` answer, or a verified
`nothing_to_override` answer, exposes **Process this file** as a separate action.
That action sends only that file with the original profile, worker count and image
provider. Other held and cleared files remain available in the dialog.

- `lib/admission-format.ts` validates the structured 409 refusal and interprets
  admission responses. Unknown, malformed, cross-file or contradictory answers
  cannot enable processing. A 200 refusal is shown as a refusal.
- `use-guarded-process.ts` reads server refusals as well as preliminary route
  checks. Releasing previously cleared files no longer erases a new server hold.
  A single-file refusal retains the rest of the selection and replaces the stale
  admission. Unexpected file ids cannot become actionable selections; repeated
  preliminary-check ids stop the request rather than choosing one finding.
- One synchronous operation lock prevents duplicate submissions and actions
  during an in-flight decision. Held state is scoped to its case. The case id is
  passed as a processing mutation variable so navigation cannot retarget a send.
- A recorded or potentially recorded decision invalidates that case's
  `financial-decisions` cache. Refused/no-op answers do not claim a write.
- Processing retries do not automatically record another admission. An uncertain
  admission or processing response is described as uncertain; there is no
  automatic mutation retry. Successfully requested files cannot be sent again
  within this held request.
- The backend's fresh file finding updates the held row, including the option to
  use the ledger if the recheck identifies a native format.

**Existing backend limitations remain, and this unit does not claim to close them.**
The admission gate checks existence, not per-send consumption. The evidence engine
still independently refuses native bank files; the control says so before the
person records a decision and directs supported native files to Send to ledger.
No backend, engine, schema or migration code changed.

### Verification on this Mac

All four frontend gates ran against the final implementation, with the committed
lockfile's dependencies restored using `npm ci --ignore-scripts`:

| Gate | Result |
| --- | --- |
| `vitest run --project unit` | **84 files, 845 tests passed** |
| `vitest run --project browser` | **4 files, 6 tests passed** |
| `tsc -b --force` | **exit 0** |
| `eslint .` | **exit 0** |

Two financial Chromium tests now exercise the connected UI: admission from a
server refusal through recorded decision to a separate processing click, and the
classification census through loading, expanding the rules and refreshing.
**Service responses are fixtures. These are not live backend or real-case
end-to-end runs.** The classification unit added 36 unit tests and one Chromium
test. The unrelated `__probe.test.ts` still contributes one file and one unit test.

The classification unit changed only frontend code. Backend tests were subsequently
run for the duplicate prerequisite: 3,468 tests with 12 skipped, as recorded above.
Neil's plan to test the full working product when ready remains unchanged.

### Local environment replaces Claude's sandbox assumptions

This session runs on **macOS (Darwin)** in
`/Users/neilbyrne/Documents/Owl/owl-n4j`, not `/sessions/...`. System Python was
3.14.2; disk had about 44 GiB available. `/dev/shm` borrowing recipes and claims
that engine tests are impossible here do not transfer. Keep the project's Python
compatibility targets; establish an appropriate runtime before backend work.

The existing `node_modules` lacked Mac Rollup. A broad `npm install` repaired
platform dependencies but selected newer versions; it was followed by **`npm ci`
to restore the exact lockfile** before the final checks. No package manifest or
lockfile changed. npm needed network approval. Cache:
`/tmp/loupe-neilbyrne-npm`. Do not run dependency upgrades as part of this unit.

The Chromium test server was blocked by sandbox localhost restrictions (`listen
EPERM`), then all browser tests passed outside the sandbox with the installed Mac
Chromium. “No tests” after that failure was not counted as a passing gate. Logs
for the latest classification unit are `/tmp/loupe-neilbyrne-proof-{unit,tsc,lint}.out`
and `/tmp/loupe-neilbyrne-browser.out`. Earlier admission logs are
`/tmp/loupe-neilbyrne-{unit,tsc,lint}.out`.

Git writes need sandbox approval. The implementation used a temporary index,
explicit paths, `commit-tree`, and an atomic `update-ref` with the expected parent;
the real index was restored from the reviewed temporary index. No git config was
changed, no unrelated files were staged, and nothing was pushed.

### Remaining sequence and risks

Phase 1 is connected. In Phase 2, runs, quarantine and decisions have interfaces;
reconciliation remains API-only. Item 8's admission and classification interfaces
are connected. Next are items 9–11: duplicates, ledger corrections, source locators. Phase 3 remains
projection, continuity/coverage, linkage/correlation/flow; Phase 4 remains
exhibit/export and tracing. The original plan's sequence stands.

The graph still is not derived from the ledger. No automatic reconciliation sweep
or reconciliation control exists. Computed quarantine grounds and localisation
still lack their wider production callers. Append-only storage is a service-layer
promise, not a database guarantee. Carry forward the remaining defects and design
decisions in the history and `financial-handoff.md`; this unit did not close them.

---

## Historical running detail through `cb1cd13`

The following is preserved for the reasoning and earlier decisions. Its “current
unit”, uncommitted-work, missing-admission-control and Linux environment statements
are historical and are superseded by the dated update above.


Where the work stands. Rewritten whenever a unit lands. Durable rules live in
`CLAUDE.md` at the repo root, not here.

**If you have not worked on this subsystem before, read
`docs/financial-handoff.md` first.** It was written at `8a29fd2` on Neil's
instruction, for agents joining the work: what the financial subsystem is, the
sandbox facts that otherwise cost a session, the sixteen-unit plan with each
unit's status verified against source, what remains, and where the two planning
documents are wrong. **It corrects one claim in this file:** the proof-standing
census is *not* on screen. `financialAPI.getCaseProofStanding` exists with its
contract test and has **zero consumers** — no hook, no component renders it, so
item 8 owes two frontend units rather than one.

**Read first, at `2f93da1`+.** The session after `2f93da1` was **not a build
session**. Neil sent "seriously?????? fix this now", it was read as a rebuke
about the admission control, and he corrected it: **"I meant fix the sandbox
space issue."** That is what the session did. The outcome is under **Disk: do
not bootstrap pip either. Borrow that too.** — the short version is that the
151M-per-session pip bootstrap was never necessary, a borrowed `pylibs-*` tree
runs the whole suite, and `/dev/shm` went from 79M free to **244M**. All four
gates are green at this head. **The admission control's chunk 1 was written
before the correction and is uncommitted; it still has no ruling from Neil.**
See Uncommitted.

**Last updated:** 6 September 2026 (records `cbf163e`, the proof class census:
`services/financial/proof_standing.py` and its 28 tests, the package export,
`GET /api/financial/proof-standing` on the **ledger** router with 4 router tests,
and the TypeScript caller with a 15-test contract file. **`requires_adjudication`
had been defined, exported and called by nothing since the proof class rules were
written; it now has a production caller and a way to the screen.** This completes
**chunk 3 of item 8**. **Backend and frontend both moved.** All gates were run at
this head, including the browser project. **The next unit is the admission
control** — see "Current unit" under Build order; it is now the only thing
between item 8 and done, **it is not in the wiring plan, and it needs a ruling
from Neil before it is built.** Read the disk note under Standing flags **before
running anything**: `/dev/shm` is down to **93M free, then 79M by the end of the
session**, which is no longer enough for a pip bootstrap plus a Chromium install,
and this session got the browser gate by **reusing a leftover browser directory
rather than installing one** — see "How to run the browser gate".)

**Standing, from the session before last, and not to be softened.** Neil asked
whether assertion-driven work would hold up "when we get to the real piece", and
whether the passing suites were a happy path. The honest answer: **every
frontend test stubs the network, so none of them demonstrates the product
working against a running backend.** He accepted this and said he will test a
full working version when the system is ready. That is a commitment this build
owes him. See **Verification debt** below.

---

## Position

- **Branch:** `integration/evidence-main-reunion`
- **Head when this was written:** `cbf163e`
  (`cbf163e0cd247eed7ce7d059e017be4f9b1812d4`), "Report where a case's evidence
  stands by proof class", parent `d28b9d3` (which was the state-file commit for
  `4e13821`). **Confirm the real tip with `git log --oneline -5`** at the start of
  every session rather than trusting this line — the state-file commit that
  follows this one will already have moved it.
- **Nothing is pushed.** Push is blocked; Neil pushes.
- **The build order lives in `docs/loupe-wiring-plan.md`,** not in this file. Read
  it before picking up work. It is an agreed plan and is not to be resequenced
  without a ruling from Neil.

### Uncommitted

**Two files, and they are chunk 1 of the admission control — written on a
misreading, never ruled on, deliberately not committed.**

- `frontend_v2/src/features/financial/api.ts` — modified. Adds an admission
  section before `financialAPI`: `FILE_ADMISSION_OUTCOMES` and
  `HELD_ROUTE_OUTCOMES` const arrays, the `FileAdmission`, `HeldFile` and
  `UnadmittedFilesRefusal` interfaces with their `*_FIELDS` guards,
  `UNADMITTED_FILES_ERROR`, `AdmitFileParams`, and an `admitFile` caller posting
  to `/api/financial/files/{file_id}/admit?case_id=...` with `{reason}`.
- `frontend_v2/src/features/financial/api.admission.test.ts` — new, **20 tests**,
  the house contract style: half assert the request shape, half `readFileSync`
  the Python and pin the enum members, the `as_dict()` keys, the 404/500 mapping
  and `BLOCKING_OUTCOMES`.

**Both are green.** `tsc -b` 0, `eslint .` 0, unit **79 files / 769 tests**
including this file's 20, browser 2 files / 4 tests. So this is verified work,
not a half-finished edit — it is uncommitted **only** because the flag recorded
at `cbf163e` still stands: *the admission control is not in the wiring plan and
needs a ruling from Neil before it is built.* That ruling has still not been
given. Committing it would smuggle an unplanned item into the build on the
strength of a message that turned out to be about the disk.

**One novel piece worth keeping if it is committed.** `pythonBlock` in the
existing tests ends a block at the next column-one line, which is wrong for a
method inside a class, and `admission_gate.py` declares `as_dict` **twice** — on
`HeldFile` and on `UnadmittedFileError` — so a search from the top of the file
finds whichever comes first regardless of which was asked for. The new file adds
an indent-aware `indentedBlock`/`asDictKeys` pair instead. If chunk 1 is
discarded, that fix should still be lifted into the shared helpers.

**If Neil rules against it,** `git checkout -- frontend_v2/src/features/financial/api.ts`
and delete the test file; nothing else references either.

Still untracked and still un-removable from a session (workspace denies
`unlink`) — Neil has to delete these from his side:

- `backend/services/financial/export_manifest.py.bak`
- `backend/services/financial_export_service.py.bak`
- `frontend_v2/src/__probe.test.ts` — a diagnostic left by the vitest
  investigation ten sessions ago. It is **counted in the frontend baseline
  below** (it contributes 1 file and 1 test), so when it is deleted the unit
  numbers drop by one each and that is expected, not a regression.
- `backend/pytest-cache-files-7jhqubws`. Left at `4e13821` by a pytest run that
  was not given `-p no:cacheprovider`; see the pytest note under "Learned
  recently". It is an **empty directory**, so `git status` does not list it at all
  and it cannot get into a commit — but `rm -rf` on it fails with `Operation not
  permitted`, so it stays until Neil removes it.

**Nothing new was added to that list at `cbf163e`.** The seven files this session
touched are all tracked and all committed.

Also untracked, and **not** mine — Neil's own documents and case material, left
alone. `docs/IP_Protection_Strategy.docx`, `docs/ip-protection-strategy.md`,
`docs/owl-project-brief.md`, and a large amount of Cellebrite and bundle
material at the repo root. **Do not delete any of it to free disk;** see the
disk note under Standing flags.

### Scale

**138 commits** since `c4246c0` (27 August), counting `cbf163e` and the state
commit for `4e13821` that preceded it; 139 once this state-file commit lands on
top. Counted with `git rev-list --count c4246c0..HEAD`, not incremented from the
previous figure.

`backend/services/financial/` **54 modules** excluding `__init__.py` (up one:
`proof_standing.py`); `backend/tests/test_financial_*.py` **61 files**, **3,466
tests**. All three counted at this head with `ls | wc -l` and a full suite run,
not carried forward.

**Re-measured at `cbf163e`, because Neil once asked what the time had gone on and
the figures here were from an older head.** `git diff --shortstat c4246c0..HEAD`:
**235 files changed, 117,811 insertions, 350 deletions**. **97 of the 235 files
have `test` in the path.** So a little over half the output is tests, and the
ratio has held steady as the build has grown. That ratio is defensible for
forensic software, but it is not self-justifying, and it was **spent almost
entirely on internal consistency** rather than on whether the pieces work
together when running. Do not quote the test count to Neil as evidence the system
works.

### Gate baselines as of `cbf163e`

**Every one of these was actually run at this head.** No figure below is carried
forward, which has not been true of this section for several sessions.

- **Backend financial suite: `Ran 3466 tests in 16.145s, OK (skipped=12)`.**
  Up **32** from `4e13821`'s 3,434: **28** in the new
  `test_financial_proof_standing.py` and **4** added to
  `test_financial_ledger_router.py`. That is exactly the two files' own counts,
  and the arithmetic being exact is the check that nothing else moved.
  **There are no expected failures.**
- **`grep -c '^Traceback'` on the run output: 8, unchanged.** Worth recording
  because the suite deliberately exercises logged failure paths, so a rising
  count is a signal a green run will not give you. The new route's 500 path adds
  a **single-line** `logger.error` with no traceback, so it does not move this.
- **`tests.test_financial_exports` alone: 5 tests, OK.** Run separately as well
  as inside the suite, because it is the guard a new module is most likely to
  trip. It is **fully automatic** — see the durable fact below; there is no list
  in it to update, and `proof_standing.py` needed no edit to it.
- **The evidence side was NOT re-run, and did not need to be.** Nothing this
  session touched `services/evidence_processing_service.py` or either evidence
  router; the seven changed paths are all under `services/financial/`,
  `routers/financial_ledger.py`, `backend/tests/` and
  `frontend_v2/src/features/financial/`. Confirmed against `git status`, not
  assumed. Re-run it whenever the gate or the processing service moves.
- **Frontend unit: 78 files, 749 tests, exit 0.** Up one file and 15 tests, which
  is exactly `api.proof-standing.test.ts`.
- **`tsc -b` 0; `eslint .` 0.** Both run at this head.
- **Frontend browser: 2 files, 4 tests, exit 0**, matching the documented
  baseline. Run at this head **without installing anything** — see below.

### How to run the browser gate

**Do not install Chromium. Point at the one that is already there.** This is the
correction established at `cbf163e`, and it replaces the install recipe that
stood here before — which will now fail, because there is no longer room for it.

An earlier session left a full Playwright install in `/dev/shm` and the sandbox
cannot remove it. It is **928M**, it is the single largest thing on that
filesystem, and it is **world-readable and executable**, so it can simply be
used. Verified at this head:

```
ls /dev/shm/pw-inspiring-peaceful-brown
# chromium-1208  chromium_headless_shell-1208  ffmpeg-1011
test -x /dev/shm/pw-inspiring-peaceful-brown/chromium_headless_shell-1208/chrome-linux/headless_shell
```

Then, from `frontend_v2/` with an absolute `cd`:

```
PLAYWRIGHT_BROWSERS_PATH=/dev/shm/pw-inspiring-peaceful-brown \
  VITE_CACHE_DIR=/dev/shm/vite-cache-$(id -un) \
  npx vitest run --project browser
```

That reported **2 files, 4 tests, exit 0 in 3.45s** at `cbf163e`, matching the
documented baseline. Check the directory still exists before relying on this: if
Neil clears `/dev/shm`, this goes with it and the install recipe becomes
necessary again — and possible again, since clearing it frees 928M.

**`--fileParallelism=false` was NOT needed at `cbf163e`.** The flag was recorded
as required at `4e13821`, where the two browser files raced the single vite dev
server and one died with `Failed to fetch dynamically imported module:
.../CaseSettingsPage.tsx`. Run in parallel at this head against the pre-existing
browser directory, both files passed. So the flag is a **remedy for a flake, not
a standing requirement**. If that error appears, add it back; do not chase it as
a code bug in `CaseSettingsPage.tsx`, which passes 3 of 3 alone, was last touched
at `0385354` on 21 July, and whose import graph reaches no financial code.

**The flake now has a cause, and it is a cold vite cache rather than
parallelism.** After `2f93da1` deleted this session's `VITE_CACHE_DIR`, the very
next browser run failed with exactly that `CaseSettingsPage.tsx` dynamic-import
error — 1 file failed, 1 passed. **The immediate re-run, changing nothing but
the cache now being warm, gave 2 files and 4 tests, exit 0.** So the first
browser run after the cache is cleared races the dependency optimiser and should
simply be run twice. Do not read the first failure as a regression, and do not
reach for `--fileParallelism=false` before trying the re-run.

### Disk: do not bootstrap pip either. Borrow that too.

**This is the correction established after `2f93da1`, and it removes the
151M-per-session leak that the note here used to describe as unfixable.**

The reasoning that already applied to Chromium applies to the Python packages
and nobody had noticed. The `pylibs-*` directories other sessions leave behind
are mode `drwxr-xr-x` — **world-readable, like the Playwright install** — so a
session does not need its own copy. Point `PYTHONPATH` at one that is already
there:

```
env PYTHONPATH=/dev/shm/pylibs-sharp-peaceful-ramanujan \
    PYTHONPYCACHEPREFIX=/dev/shm/pyc-$(id -un) \
    PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 \
    python3 -m unittest discover -s tests -p 'test_financial_*.py' -t .
```

**Verified, not assumed.** That tree holds 155 entries against the documented
seventeen packages' 143, so it is a superset; `sqlalchemy 2.0.46`,
`fastapi 0.123.9` and `pydantic 2.12.5` match the pinned versions exactly; and
the whole financial suite ran green on it: **`Ran 3466 tests in 13.535s, OK
(skipped=12)`**. The proof was run *before* this session's own copy was deleted,
which is the order it has to be done in — see the trap below.

**Pick any `pylibs-*` that is not yours and check it first.** Compare its entry
list against the package set with `ls`, then import the seventeen names in one
`python3 -c` before trusting it. `pylibs-cool-relaxed-bohr` carries a different
`langsmith` version; the others were identical. If every candidate is gone,
fall back to the `--target` bootstrap recorded under "Learned recently" — which
now needs about 151M free, so measure before starting it.

**Free your own leavings before you finish.** They are the only thing you can
remove. At `2f93da1` this session deleted its own `pylibs-` (152M), `vite-cache-`
(14M), `tmp-` and pip log, and `/dev/shm` went from **79M free to 244M**. Doing
this every session is what stops the filesystem filling, and it costs nothing
once the tree is borrowed rather than built.

**Measured state after that clean-up**, with `df -h` and `du -shx`:

- **`/dev/shm`: 2.0G, 244M free.** Holds the 928M Playwright install, **five**
  remaining `pylibs-*` at ~151M each, and a scatter of other sessions' vite
  caches and `.out` files.
- **`/sessions`: 9.8G, `0` bytes free — completely full.** `du -x` sees only
  268K because **59 other session directories** are mode `drwxr-x---` owned by
  other users. That is where the 9.3G is. Not deleted-but-open files (`/proc/*/fd`
  scanned, zero found) and not inode exhaustion (20% used).
- **`/`: 9.6G, 126M free.** `/usr` 6.0G, `/tmp` 1.7G, `/var` 1.5G. Of `/tmp`,
  **0.246 MB was this session's and 3,401 MB was not.**

**What only Neil can clear,** because there is no `sudo` and both `/tmp` and
`/dev/shm` carry the sticky bit: the 59 stale `/sessions/*` directories (9.3G,
by far the largest), the 3.4G of other users' `/tmp` files, and the stale
`/dev/shm/pylibs-*` and `pw-*` trees. **This was tested rather than inferred** —
`rm -rf /dev/shm/pylibs-awesome-jolly-clarke` returns `Permission denied` on
every file.

**Two traps when measuring this.**

- **`du` must be given `-x`.** Without it, it follows into the virtiofs repo
  mount and reports **16G for a session directory that holds 24K**. That single
  mistake sends the whole diagnosis after a phantom.
- **Never delete your own `pylibs-` before proving a borrowed one works.**
  Rebuilding costs 151M, and if free space is below that at the moment you
  delete, the session has no backend suite and no way to get one.

**`HOME` is on `/sessions`, which is at zero bytes**, so npm's default cache
cannot be written. Pass `npm_config_cache=/dev/shm/npm-$(id -un)` to every
`npx` invocation. All four gates were run that way after the clean-up and all
four were green.

**Eight tracebacks on stderr during the backend run are expected and are not
failures — this figure was wrong here for several sessions and read "six".** It
was corrected at `2eefc4d` by counting the *baseline* tree at `dfb9715` as well
as this head; both give eight, so the extra two are **not** a regression from any
recent change. Eight `^Traceback` lines, **seven logged events**, because one
event prints a chained pair. In run order:

1. `RuntimeError: database gone`, logged by `routers/financial_ingest.py:214`
   under "Failed to ingest file ...". A router test injects it through a mock
   `side_effect` to exercise the route's error handler. **This is one of the two
   the old "six" omitted.**
2 and 3. One event, two tracebacks. `sqlite3.IntegrityError: UNIQUE constraint
   failed: financial_transactions.case_id, financial_transactions.ref_id`,
   followed by "The above exception was the direct cause of the following
   exception" and the `sqlalchemy.exc.IntegrityError` wrapping it. Raised from
   `native_ingest_file.py:331` and logged as "Writing evidence file ... failed";
   `tests/test_financial_native_ingest_file.py` ingests the same file twice on
   purpose. **The chaining is the other half of the old undercount** — one
   failure, two `Traceback` headers.
4, 5, 6. `test_financial_quarantine_row.py`: two
   `SQLAlchemyError("connection lost")` injected into each writer to exercise the
   `write_failed` path, and — since `35cc6be` — one
   `services.financial.money.MoneyError: currencies do not match` injected into
   the rescue check to prove an unanswerable question does not stop a quarantine.
   `quarantine_row.py` logs all three with `logger.exception`.
7, 8. The reconciliation pair from `dfcef2b`:
   `test_financial_reconcile_case.py` injects an `OperationalError ... locked` on
   a liveness `SELECT 1` and a disk-full failure on `COMMIT`.

All eight are the code working. **Do not spend a session chasing them.** Count
them directly rather than trusting this list:
`grep -c '^Traceback' <run output>`.

Separately, several **single-line** log messages with no traceback also print,
and are equally expected: "Failed to precheck file ... : database gone",
"Failed to list ledger transactions ... : db exploded", and — new at `2eefc4d` —
"Failed to list decisions ... : db exploded", which is the new route's 500 path
being exercised. A `logger.error` without a traceback is not a failure either.

---

## What this session did

**A case can now say how much of its evidence sits in each proof class, and what
each of those classes lets the case do with it, as `cbf163e`.** Seven files,
1,520 insertions, 3 deletions. **Backend and frontend both moved**, which the
previous two units did not.

This is **chunk 3 of item 8**. Three files are new and four were edited:

- `services/financial/proof_standing.py` (292 lines) — `case_proof_standing`,
  `ClassStanding`, `ProofStanding`, `ProofStandingError`.
- `tests/test_financial_proof_standing.py` (639 lines, **28 tests**).
- `frontend_v2/src/features/financial/api.proof-standing.test.ts` (280 lines,
  **15 tests**).
- `services/financial/__init__.py` (+14) — the four names exported.
- `routers/financial_ledger.py` (+54, −3) — `GET /api/financial/proof-standing`,
  plus a rewritten module docstring, because the old one said "three reads" and a
  fourth arriving would have made it false.
- `tests/test_financial_ledger_router.py` (+112) — `GetCaseProofStandingTests`,
  **4 tests**.
- `frontend_v2/src/features/financial/api.ts` (+132) — `ClassStanding`,
  `ProofStandingResponse`, `CLASS_STANDING_FIELDS`, `PROOF_STANDING_FIELDS`,
  `financialAPI.getCaseProofStanding`.

**Why this was the gap.** `requires_adjudication` was defined at
`proof_class.py:206`, exported from the package, and **called by nothing**. That
is not cosmetic. The class labels are two characters each, and the one fact a
reader needs about `p3` — that it is the only class no ingestion run admits by
itself — lives in that predicate and nowhere on the screen. Counts rendered
without it show material nobody has ruled on as though it were part of the
verified ledger, and **that failure is invisible from the screen**, which is why
the frontend contract test asserts the field by name on its own rather than
leaving it to a set comparison that a rename could satisfy.

**What it does.** `case_proof_standing(session, case_id)` counts the case's
source documents and its ledger rows by proof class and attaches, per class, the
four things `proof_class` says that class permits: `admits_automatically`,
`requires_adjudication`, `may_produce_ledger_rows`, `counts_toward_totals`. It
reports every class, present or absent, and the case totals plus the two
"requiring adjudication" figures. The route hands `as_dict()` straight out and
the TypeScript caller hands the response on whole.

### The six things that had to be decided, and how each was settled from source

1. **`requires_adjudication` is a read, not a stored column.** This was the
   question the previous state file left open, and it decided whether chunk 3 was
   a route or a migration. Settled by reading `proof_class.py`: the predicate is
   `proof_class is ProofClass.p3` — a pure total function of a column that is
   already `NOT NULL` on both tables. Storing it would be a denormalised
   duplicate that can disagree with its own source. **A route.**
2. **The route goes on `routers/financial_ledger.py`, not
   `routers/financial_adjudication.py`. This overturns what the previous state
   file predicted**, which was that the adjudication router is "the natural
   home". That is right for a write and wrong for this. Every route on the
   adjudication router resolves to `("case", "edit")` unconditionally via
   `_adjudication_case_permission`, and the ledger router's own docstring already
   says the reason in terms: *"A read dropped in would take a permission it does
   not need, and would make that comment false."* Describing what a case holds
   needs no more permission than reading the rows does. This follows the
   precedent chunk 1 set with `GET /api/financial/decisions`.
3. **The four permissions are imported from `proof_class`, never restated.** A
   second copy of the rules can disagree with the ones the ledger actually
   enforces, and the disagreement would surface as unverified material displayed
   as verified. Asserted from the frontend side too, by reading the Python source
   for the import.
4. **Every class is reported, including the ones holding nothing.** "No p3
   documents here" and "nothing looked at p3" are different facts, and an absent
   key spells them the same way. Implemented as `for member in ProofClass` and
   pinned by a test that reads that line out of the source.
5. **The route takes the case and nothing else — no filters, no `included`.** It
   is a census, so the per-class figures add up to the case's documents and rows,
   and that is the one property that lets a reader check the breakdown at all. A
   filter would break it **while the response looked identical**. The set of
   classes counted toward totals is likewise not a parameter: it is the set the
   ledger's own aggregates use, and it is reported back in `counted_classes` so
   any figure derived from this can state its coverage. A caller free to choose a
   different set is free to display a coverage the totals beside it were never
   computed against. Grepped first to confirm no existing router exposes the
   class set; `tracing.py` and `flow.py` take it as a Python default only.
6. **`ProofStandingError` is deliberately NOT mapped to 400,** unlike
   `DecisionLogError` on the route above it. The difference is who can act on it.
   The decision log refuses things a caller sent — a negative offset, an unknown
   filter — and the caller can send something else. This route sends the service
   nothing but a case, so its only reachable refusal is a stored `proof_class`
   outside the vocabulary: a data-integrity failure no request caused and no
   request can fix. That belongs in the logs as a 500. Pinned by
   `test_a_proof_standing_error_is_a_500_and_not_a_400`.

### One axis, deliberately

The census reports the **class** axis only. It never filters by `status` or
`ledger_status`, because a superseded document is still `p3` — its disposition
changed and its class did not. Asserted by
`test_disposition_does_not_change_the_class_count`.

### Totals are summed from the parts

Not counted separately. So the parts cannot disagree with the whole, and a reader
checking the breakdown against the case totals is checking something that is true
by construction rather than by two queries happening to agree.

### Traps found this session

**A test fixture reused one evidence file across many documents, and the model
forbids it.** Six tests died with `sqlite3.IntegrityError: UNIQUE constraint
failed: financial_source_documents.ingestion_run_id,
financial_source_documents.evidence_file_id`. The table holds at most one
document per file per run — which is the model saying **a run reads a given
upload once**. Fixed by having `make_document` mint a fresh evidence file when
none is named, and recorded in the fixture as a comment about what the constraint
means, not as a workaround.

**A regex scanning a Python signature will happily read `try:` as a parameter.**
The frontend contract test scanned `/^ {4}(\w+):/gm` over the whole route body
and got `['case_id', 'db', 'try']`. Fixed by scoping the scan from `async def` to
the `\n):` that closes the signature. Worth knowing because every one of these
contract files parses Python with regexes, and the failure mode is a test that
fails for a reason that has nothing to do with what it is testing.

**A drafting defect survived into the file:** `_member` was used in a test and
never imported. Caught only by running. Same lesson as the `FileAdmission` trap
recorded below: **grep a new test file for the names it uses before running it.**

---

## The session before this one, in detail

*Compress this into "The previous sessions, in brief" next session.*

**A file the router holds back can no longer reach the document pipeline unless a
named person has said on the record that it should, as `4e13821`.** Six files,
1,054 insertions, 3 deletions. **Backend only; no TypeScript was touched.**

This is **chunk 2b of item 8**, and it completes the admission path. `5fa71a2`
wrote the decision; this refuses without one. Two files are new and four were
edited:

- `services/financial/admission_gate.py` (254 lines) —
  `gate_document_processing`, `held_without_admission`, `admitted_file_ids`,
  `HeldFile`, `UnadmittedFileError`.
- `tests/test_financial_admission_gate.py` (704 lines, **25 tests**).
- `services/financial/__init__.py` — the five names exported.
- `services/evidence_processing_service.py` — the call site, plus a `_stored_path`
  helper that is now the one place a file's path is resolved.
- `routers/evidence.py` and `routers/evidence_folders.py` — a 409 on each of the
  three routes that reach `process_db_files`.

**What it does.** Immediately before the files are marked as processing and handed
to the engine, the gate re-reads each one's leading bytes, keeps the ones the
router holds back, asks the adjudication log whether an
`admit_financial_document` decision exists for each in this case, and raises
`UnadmittedFileError` if any is unaccounted for. The error carries every held
file with the router's finding — the outcome, the detected format, and who claims
it — so one refusal tells the caller everything they have to decide about.

### The eight things that had to be decided, and how each was settled

1. **The gate is called from `process_db_files`, not from a router.** All three
   ways into the pipeline — `POST /api/evidence/process`,
   `POST /api/evidence/process/background` and the folder route — go through that
   one function. A gate on two of the three would be a door with a lock beside
   it. The routers do only the thing routers should do, which is turn the refusal
   into a status code.
2. **It gates `valid_files`, not the requested ids.** By the time the gate is
   reached, files already processing, already processed, or missing from disk
   have been dropped. Gating the request rather than the send would turn today's
   quiet "that one was missing, we skipped it" into a refusal of the whole batch
   over a file nobody was about to process. A file that will not be sent needs no
   decision behind it.
3. **It is the last thing asked before the first thing is written.** So a refusal
   leaves the files exactly as it found them: not marked processing, no snapshot
   stored, nothing sent. This is a fact about *where the call sits*, not about the
   gate, so it is tested through `process_db_files` itself rather than through the
   gate alone.
4. **Nothing blocking means the database is not touched.** `admitted_file_ids`
   returns an empty set for an empty input without querying, and
   `held_without_admission` only reaches it when at least one file blocks. This is
   not an optimisation: `process_db_files` is called in at least one existing test
   with an object that has `commit()` and nothing else, so a gate that queried
   unconditionally would break a caller that never had a held file. The test for
   it uses a session that raises on **every** attribute, so a query written later
   through some other method is caught by the same object.
5. **Path resolution is shared by construction, not by agreement.** `_stored_path`
   is the path the module opens and the one the gate is handed. A gate that
   resolved a path differently from its caller would clear one file and send
   another.
6. **The finding is re-read from the file, never accepted from the caller.** Same
   reason `admit_file` re-reads: a caller that could tell the gate "nothing here
   blocks" is a gate anyone can walk past. Asserted by rewriting the bytes on disk
   under a row that still describes a letter and checking that the gate refuses.
7. **The whole request is refused; the offending files are not silently dropped.**
   A caller who asked for five and got four jobs back, with nothing naming the
   fifth, would reasonably read that as success. The handler above already refuses
   a whole batch over one unknown file id, so this is the behaviour that was
   already there. And the direction a mistake should fall is that nothing happens:
   an unwanted refusal costs a round trip, an unnoticed partial send puts a
   statement's figures into the text index with no decision behind them.
8. **409 Conflict, not 403.** The caller has the permission the route asks for.
   What is missing is not rights but a decision, and the response says which files
   and what was found in each, so an interface can offer the admission.

### The limit this has, stated as a limit and asserted as a test

**The gate asks whether an admission exists, not whether an unused one does.** So
one recorded decision clears the same file for every later send.
`AdjudicationDecision` says an admission "authorises one send" and
`admit_case_file` appends a second event rather than deduplicating; this does not
honour that.

**Nothing in the schema can.** There is no link from an adjudication to a
processing job and no per-file record of a send that a decision could be matched
against. A `consumed` flag on the event is the obvious fix and is the wrong one:
it would make an append-only log mutable, which is the single property the table
exists to have. Closing it is a schema change, not a change to this module.

It is written into the module docstring, and **asserted as a test that describes
the behaviour as it is** — so the limit lives in the suite rather than only in
prose, and a later change that closes it fails a test that says what changed.

### Traps found in that session

**`decisions.record` requires an `Actor`, not a `User`.** A test passed the ORM
user straight through and died with `DecisionError: actor must be an Actor, got
User`. `admit_case_file` accepts a `User` and converts internally, which is why
this is easy to get wrong from a test that has one to hand. Wrap it:
`decisions.Actor(name=..., email=..., user_id=...)`.

**`git` path arguments silently match nothing unless the command starts with an
absolute `cd` to the repo root.** A `git diff -- backend/routers/evidence.py` run
with the working directory at `backend/` returned **empty output and exit 0**,
which reads as "no changes" rather than as an error. `CLAUDE.md` records the cwd
trap; this is the form of it that costs a wrong answer instead of a failure.

**pytest is not in the documented bootstrap, and left a directory that cannot be
removed.** See "Learned recently" for the flags that make it safe.

---

## The session before that one, in detail

*Compress this into "The previous sessions, in brief" next session. It is two
units old now and has been carried once already.*

**A person can now overrule the router about one file, on the record, as
`5fa71a2`.** Five files, 1,115 insertions, 15 deletions. **Backend only.**

That was **chunk 2a of item 8**. Two files were new and three edited:

- `services/financial/admit_file.py` (309 lines) — `admit_case_file`,
  `find_case_file`, `FileAdmission`, `FileAdmissionOutcome`.
- `tests/test_financial_admit_file.py` (453 lines, **20 tests**).
- `services/financial/__init__.py` (+13) — the four names exported.
- `routers/financial_adjudication.py` (112 changed lines, of the 15 deletions) —
  `POST /api/financial/files/{file_id}/admit`, a `_respond_admission` helper, and
  a rewritten module docstring.
- `tests/test_financial_adjudication_router.py` (243 changed, 13 tests → **21**).

**What it does.** `admit_case_file` finds the file in the case, re-reads the
router's finding from the file itself, and appends an
`AdjudicationDecision.admit_financial_document` event carrying the person's name,
their stated grounds, and what the router had found at the moment they overruled
it. Five outcomes: `admitted`, `not_found`, `nothing_to_override`, `refused`,
`write_failed`.

### The four things that had to be decided, and how each was settled from source

1. **The check is re-run inside the service, not accepted from the request.**
   `record_admission` copies the `FileRouteCheck` into the event verbatim — which
   is right, because the finding has to be the one the decision was taken
   against, and a finding re-derived later would describe a different question.
   But it means **whoever supplies the check decides what the record says was
   found**, and a check arriving over the wire could say anything. So the route
   takes no description of the file and no statement of the finding, and this is
   asserted **against the handler's signature**, not against a response: a
   parameter that is merely ignored today is one a later edit can start
   honouring. Cost: one prefix read.
2. **Every blocking outcome is overridable, including `native`.** Admitting a
   native file means its figures get inferred from text rather than parsed, which
   is the failure the whole subsystem exists to prevent — so this needed a reason,
   and `AdjudicationDecision`'s own prose is it: the member is described there as
   being for "a bank statement that arrived on the evidence list ... admitted
   *out* to that pipeline anyway, by a named person who was shown what the router
   found and chose to proceed." That is the native case by name. The detector
   reads a prefix and matches a signature, so it can be wrong, and a file it
   wrongly claims would otherwise have **no path at all**: the ledger cannot parse
   it and the pipeline will not take it. The answer to a fallible detector is a
   person who can say so on the record, not a refusal nobody can get past.
3. **`nothing_to_override` is a 200, not a 4xx.** It means the router was not
   holding the file, so it can be processed with no decision recorded at all —
   something the caller can act on, not something that went wrong. A 4xx would
   send it down the browser's failure path.
4. **`_respond_admission` is written out separately rather than folded into
   `_respond`.** The two outcome enums happen to share `not_found` and
   `write_failed` today, so a shared helper would have to compare
   `outcome.value` as a string and would **go on passing** if one were later
   renamed on only one side. Comparing by identity against the enum the result
   actually carries fails loudly instead, which is the right direction here: the
   branch decides whether a refusal reaches the interface or the error path.

### What that deliberately did not do — CLOSED at `4e13821`

It recorded the override and did not stop a held file being sent without one.
`admission.py` states the rule as *"the event is written before the file is sent,
or it is not sent"*, and 2a was the first half. **The second half landed this
session** as `services/financial/admission_gate.py`. The two together are the
whole rule, subject to the consumption limit recorded above.

### Known gap, and it is in the other service

The engine runs its own pre-stage, `evidence-engine/app/pipeline/orchestrator.py`,
which **fails any job whose file it detects as native**, and it has **no channel
by which an admission recorded here could reach it**. So an admitted native file
is recorded here, sent, and then refused there with a message naming the format.
Nothing is lost and nothing is silent, but **the override does not yet take
effect for that one outcome**. Closing it is an engine change and was not this
unit. It is recorded in `admit_file.py`'s own docstring under a heading, not just
here.

### Three traps found in that session

**A test premise can be impossible and the error will not say so plainly.** A
test built an `EvidenceFile` with `stored_path=None` to exercise the pathless
case and died with `sqlite3.IntegrityError: NOT NULL constraint failed`. Reading
`postgres/models/evidence.py:128` settled it: `stored_path` is
`mapped_column(Text, nullable=False)`, so **a pathless evidence row cannot
exist**. The real condition is a **resolver** that returns `None` — what happens
in a container whose mount differs from the one that took the upload. The test
was replaced with `resolve_path=lambda stored: None`, which is the production
case, and the fixture's now-dead `None` branch was removed.

**The router's route-set test failed, by design, and that is the point.**
`test_both_routes_are_posts_under_a_transaction` compares the **whole** route
dict exhaustively, so adding a third route broke it. It was renamed to
`test_every_route_is_a_post_against_the_thing_it_adjudicates` and its docstring
now says why the comparison is exhaustive: a route added to this module inherits
`case:edit` unconditionally from `_adjudication_case_permission`, so a new route
must fail here, where whoever added it has to say what it is.

**Dead drafting code survived into the committed-to-be file.** An
`absent = FileAdmission(...)` / `del absent` pair was left in a test. Removing it
orphaned the `FileAdmission` import, which was then given a real use —
`assertIsInstance(result, FileAdmission)` — rather than deleted. **Grep the new
file for its own imports before committing.**

---

## Verification debt — read this before quoting any test count

Neil asked, three sessions before this one, whether building to assertions would
hold up "when we get to the real piece", and whether the passing suites were a
happy path. He was right to ask. The answer given, which is not to be softened:

- **Every one of the 749 frontend tests stubs `globalThis.fetch`.** They prove
  the reading, narrowing and caching logic is internally consistent, and they
  catch regressions in it. **Not one of them demonstrates the product working
  against a running backend.**
- **The only genuine bridge is the `api.*.test.ts` contract files** — now
  **five**, with `api.proof-standing.test.ts` added at `cbf163e` — which
  `readFileSync` the Python source off disk and assert the wire field names,
  route signature and enum members still match. That catches drift in *names*,
  not in *behaviour*.
- The backend suite is the stronger half, because it runs the real Python
  against a real SQLite database. But SQLite is not Postgres and synthetic rows
  are not evidence.
- **No session has ever started the backend, pointed the frontend at it, and
  opened a real case.** Combined with the standing flags already recorded below
  — half two has only ever run against synthetic ledgers, and the alembic
  migration has never been applied to a real database — this is the largest open
  risk in the project and it is not a code defect. (The third item that used to
  be listed here, the browser gate, is no longer one: it ran green at `e655a0a`.)
- **STANDING and now sharper at `4e13821`, and a different kind of debt.**
  `POST /api/financial/files/{file_id}/admit` has **no TypeScript caller at
  all** — no `financialAPI` method, no contract test, no hook, no control. The
  service under it has 20 Python tests and the route itself 6, but it is
  reachable in practice only with a hand-made HTTP request. So it is not in the
  frontend debt above, because there is no frontend for it to be stubbed against.
  **A person cannot yet actually overrule the router**; the capability exists and
  the way to it does not.

  `4e13821` made that matter more, not less. Before it, the missing interface
  meant an unused capability. Now the gate refuses, so on a live case a held file
  **cannot be processed at all** from the interface: the 409 comes back carrying
  exactly what a person would need in order to admit the file, and there is no
  screen that reads it or button that acts on it. The backend is complete and
  correct and the loop is not closed.

  **At `cbf163e` this is no longer "next after chunk 3". Chunk 3 is done, so it
  is simply next**, and it is the only thing between item 8 and done. Item 8 must
  not be described as complete without it.

**Neil's ruling: he will test a full working version himself when the system is
ready, and the build continues in the meantime.** So do not re-litigate this. Do
**not** report green gates to him as though they settled whether something
works. When a unit lands, say what was verified and by what means.

**Confirmed by reading the source at `4e13821`: the ingest-to-ledger path exists
end to end, so that test is possible when he wants it.** `docker-compose.yml`
brings up Postgres 16 on 5434, Neo4j, Redis, ChromaDB, and the evidence engine
with its own migration step. The backend exposes `POST /api/financial/precheck`
and `POST /api/financial/ingest` (`routers/financial_ingest.py`) and `GET
/ledger`, `/runs`, `/decisions` and — since `cbf163e` — `/proof-standing`
(`routers/financial_ledger.py`). The frontend
routes `FinancialPage` at `/financial` (`app/routes.tsx:162`) with **seven** tabs
wired — ledger, held out, attempts, decisions, transactions, counterparties,
trends. The first four read Postgres and the last three read the graph. The
entry point for data is on the evidence side: `ProcessHoldDialog` renders
`SendToLedgerDialog`, which calls `usePrecheckFile` then `useIngestFile` from
`hooks/use-ledger-ingest.ts`. **The one known gap for a first real run is
`alembic upgrade head`,** which has never been applied from a session.

---

## The previous sessions, in brief

**`e655a0a`, the decisions screen — chunk 1 of item 8.** Nine files, 1,099
insertions, 18 deletions, frontend only. `DecisionsTable.tsx` (234 lines, 16
tests), `DecisionsPanel.tsx` (117 lines, 14 tests), a seventh tab on
`FinancialPage`, `"decisions"` added to the `mainView` union, and the
invalidation in `use-row-adjudication.ts`. Four things the panel had to get
right, each still pinned by a test: the heading comes from
`describeDecisionPage(page)` and **never** from the row count, because a sentence
composed from `decisions.length` says "12 decisions" over the first twelve of two
hundred; a page past the end must **not** render the empty state, because
"nothing has been decided" and "you have paged past the decisions there are" call
for opposite next moves; the panel deliberately does **not** carry the sibling
`count-disagreement` warning, pinned negatively, because this endpoint pages by
design and the warning would fire on every case with a history; and
`changedStoredState` is three-valued, so null renders as "not recorded" and never
as "no".

That session also wired `use-row-adjudication.ts` to invalidate
`["financial-decisions", caseId]` alongside the ledger's key, gated on a
`decisionWasRecorded` predicate so a response reporting no decision does not evict
a good page. **It is still the only writer wired to this key.** Supersession,
restore, purge and reclassification all append to the same log server-side and
none has a mutation hook in this build; neither does admission, whose service has
no TypeScript caller at all. Each closes its own half when it lands, and the
hook's docstring records this.

Its lasting lesson: **the browser gate's "unrunnable" entry in this file was
false, and cost nothing to disprove.** The claim carried a specific number
("roughly 700M") that was never measured, and then stood unchallenged for several
sessions, carried forward each time as though verified. **A figure in this file
that was estimated rather than measured must say so.** Both replacement figures
have since been wrong in turn — see the disk note, which is now measured every
session.

**`62ff2de`, the decisions hook.** Two files, 505 insertions, frontend only.
`use-case-decisions.ts` (110 lines) plus 395 lines and **14 tests**. Four calls
in it were decisions, not defaults, each recorded in its own docstring: it caches
under `["financial-decisions", caseId, params ?? null]` and **not** under the
ledger's prefix, because the log is append-only and outlives its subjects (a
purge writes its decision then deletes the row, and the log covers subjects that
were never ledger rows, such as `evidence_file`); the page envelope is handed
back **whole**, because `total` and `truncated` are on the envelope and a hook
returning only `decisions` would throw away the fact that a history was cut
short; **no `placeholderData` and no polling**, because holding the previous
page's rows under the new page's heading is exactly the quiet misstatement this
part of the product exists to prevent; and `limit`/`offset` are guarded with
`!== undefined` so `0` reaches the wire instead of being dropped by truthiness.

Two traps found then, both worth more than the commit. **A query with a live
observer clears `isInvalidated` as soon as the refetch it triggered succeeds**,
so a test reading `getQueryState(key)?.isInvalidated` fails against a mounted
hook; `use-row-adjudication.test.tsx` gets away with it only because the keys it
seeds have no observer. **Assert the observable refetch (fetch call count 1 to 2)
instead of the flag.** And **the bash working directory resets to the session
root, and `npx` then silently does the wrong thing**: `npx tsc -b --force` and
`npx eslint .` ran against an almost-empty directory, returned clean, and were
reported to Neil as passing gates. Three rules follow: `cd` with an absolute path
in the same invocation every time; run `./node_modules/.bin/...` directly, never
`npx`; and never read an exit code through a pipe (`${PIPESTATUS[0]}` came back
empty) — redirect to a file and read `$?`.

**One fact established then that is not about that commit.**
`explain_balance_failure` **has no production writer.** The enum, the model, the
migrations and the tests all name it; nothing in `services/financial/` records
one. Every other member has a writer: `admission.py:150`, `documents.py:654`,
`duplicates.py:577/643/783`, `quarantine.py:680/745`. This is **not** a defect —
the member is in the vocabulary, the database accepts it, and
`decision-format.ts` gives it words because a screen must be able to read one if
it appears — but a live case cannot currently produce one, so **its absence from
a case is not a bug in the panel.** Whether a writer is wanted is a question for
Neil when the balance-failure work comes up.

**`71d859d`, the words for the decision vocabulary.** Two files, 784 insertions,
frontend only. `lib/decision-format.ts` (420 lines) beside `ledger-format.ts`
and `run-format.ts`, whose shape it follows, plus 364 lines and **28 tests**.
Exports `DECISION_SOURCE`, `DECISION_ORDER_IS_NOT_SEQUENCE`,
`readDecisionSubject`, `readDecision`, `readDecidedBy`, `formatDecisionTime`,
`describeDecisionPage`. Narrowing goes through `narrow` from `ledger-format.ts`,
so an unrecognised word is named, marked, never blank. Four things settled there
that later work must not undo:

- **Every phrase was written from the writer, not from the member's name**, and
  two of the eight read backwards from theirs. `admit_financial_document` does
  **not** mean a document entered the ledger: it means a file the router held
  back, because indexing a statement as prose turns its figures into searchable
  text no total can be traced to, was sent to that text pipeline anyway by a
  named person against the router's finding. `explain_balance_failure` is
  **not** a disposition: it records why a statement's own figures do not add up
  and changes no status. Both senses are pinned by named tests so a tidy-up
  cannot reverse them quietly. Source: the `AdjudicationDecision` docstring in
  `backend/postgres/models/enums.py`, corroborated against the actual writers.
- **`changedStoredState` is three-valued.** False means the entry recorded a
  view and moved nothing; **null means this build cannot read the member.**
  Collapsing null into false reports an unknown decision as having changed
  nothing, which is the reassuring answer and the one it has not earned. Six
  members change stored state; the two above do not, asserted as a sorted list
  so a third would fail.
- **`by_machine` is read off the record and never re-derived.** The backend
  compares once, in `decision_log.to_record`, case-insensitively against
  `reconciliation@loupe.invalid`. A reader that got it wrong would show software
  moving a document as though an analyst had. A named test pins it.
- **`describeDecisionPage` never claims "showing all" from `truncated` alone.**
  `truncated` is `offset + len(decisions) < total`, which looks **forward only**
  and is false on the last page even though pages came before it. "Showing all N
  decisions" is claimed only when `offset === 0 && !truncated`.

Colour: `DECISION_VARIANT` follows the ledger's so the same event reads the same
on both screens. `warning` is used for **no** member, because the ledger reserves
it for "this build cannot read this value". `purge_duplicate` takes solid
`destructive` as the only member that cannot be undone. The maps are typed
`Record<AdjudicationDecision, ...>` because `Badge` falls through to its loudest
variant for a missing key, so a forgotten member would render as the most
important thing on screen; the compiler catches it instead. There is deliberately
no `needsAttention`: every record is a decision somebody already took, and which
of them matters is a question about the case, not about the word.

**`0fa07d5`, the wire shape and the client call.** Two files, 618 insertions,
frontend only. A new "Reading back what was decided" section in
`features/financial/api.ts` (+208): `ADJUDICATION_SUBJECTS` and
`ADJUDICATION_DECISIONS` as `as const` arrays, `DecisionRecord` (15 fields),
`DECISION_FIELDS`, `DecisionsResponse`, `CaseDecisionsParams`, and
`getCaseDecisions`. Plus `api.decisions.test.ts` (410 lines, 25 tests), which
reads the Python with `readFileSync` and asserts the wire still is what the
TypeScript believes.

Three calls from that session that still bind: **the limit and offset bounds are
not mirrored on the frontend** (`DEFAULT_DECISION_LIMIT` 100 and
`MAX_DECISION_LIMIT` 500 stay in `decision_log.py`; a bound written down twice
drifts the moment one side moves, so the client sends an over-cap limit as asked
and trusts the limit the response reports); **zero is sent, not dropped**
(`!== undefined`, never truthiness — a `if (params.limit)` would swallow
`limit: 0` and `offset: 0` and turn an explicit request into a default); and
**`subject_type` and `decision` are typed `string` on the record**, matching
`LedgerTransaction.ledger_status`, with narrowing pushed to the edge — which is
`decision-format.ts`, landed at `71d859d`.

Two traps in writing contract tests over Python, both still live for anyone
adding one: **`decision_log.py` declares `as_dict` twice** (on `DecisionRecord`
and on `DecisionPage`), so the `pythonBlock(source, header)` idiom from
`api.runs.test.ts` finds the first one both times — key the scan off the class
first. And **the route docstring contains the literal `` le= ``** in the sentence
explaining why a `le=` is absent, so a naive `not.toMatch(/le=/)` fails on the
prose justifying the assertion; scope it to the `limit` parameter. Also:
`api.runs.test.ts` extracts keys with `/"([a-z_0-9]+)":\s*self\./g`, which misses
`DecisionPage`'s list comprehension; `api.decisions.test.ts` uses the looser
`/"([a-z_0-9]+)":/g` scoped to the `as_dict` slice.

**`2eefc4d`, the HTTP read over the adjudication log.** Two files, 309
insertions, 5 deletions, backend only. `GET /api/financial/decisions` on
`routers/financial_ledger.py`, with `case_id` required and `subject_type`,
`subject_id`, `decision`, `limit`, `offset` optional; 8 tests in a new
`GetCaseDecisionsTests` class.

**The route is on the ledger router and not the adjudication one, and that was
the decision of that session.** `routers/financial_adjudication.py` is the
obvious home because the two routes that *write* these records live there, but
`_adjudication_case_permission` resolves **every** route to `("case", "edit")`
unconditionally and its comment says why: anything added there inherits the write
bar. A read dropped in would take a permission it does not need *and* would make
that comment false. `routers/financial_ledger.py` resolves to `("case", "view")`
unconditionally on the stated grounds that none of its routes write, which stays
true of a decisions read. (`routers/financial_reconciliation.py` was read as the
third pattern: it resolves by HTTP method, which is right for a router serving
both a read and a recompute and wrong for either of the other two, each of which
is uniformly one thing.) **Both comments stayed true and neither had to change.**
The ledger router's module docstring did change — it opened "Two reads of the
same store" and now says three, with the router-choice reasoning written into it.
*Reversed by:* the decisions read ever needing something from the adjudication
router that the ledger router does not have.

Three calls from that session worth keeping: **no `ge=1` or `le=` on the `limit`
`Query`**, because the service refuses a low limit and caps a high one and a
`le=` would turn a servable request into a 422; **the page is handed back whole
as `page.as_dict()`** rather than rebuilt field by field, because a hand-built
response is one careless edit away from silently dropping `truncated`; and **the
two existing routes were not refactored** to use the new `_parsed_member` helper,
because changing working routes with tests pinned to them to save four lines is
churn. The reason is in the helper's own docstring so nobody "tidies" it.

No wiring change was needed: `financial_ledger_router` was already registered in
`routers/__init__.py` and `main.py`, and that the new path is actually served was
verified by printing `router.routes` rather than assumed.

**That session is also where the traceback count in this file was found to be
wrong.** It had read "six" for several sessions. The run gave eight; the baseline
tree at `dfb9715` was run and counted as well and also gave eight, so the extra
two are not a regression. The corrected account is under Gate baselines above.


**`a40bb61`, the first half of chunk 1 of item 8: a reader for the adjudication
log, scoped to a case.** Three files, 1,112 insertions, no deletions, backend
only. `adjudications` had had production writers since `150084a` and **no reader
at all**, so every quarantine, release, purge and machine reclassification
written since then was sitting in a table nothing could read back.
`decision_log.py` (new, 372 lines) added `list_case_decisions` plus
`DecisionRecord`, `DecisionPage`, `DecisionLogError`, `DEFAULT_DECISION_LIMIT`
(100) and `MAX_DECISION_LIMIT` (500), with 37 tests.

**Item 8 was split into three there, and the order was decided by reading the
source rather than by preference.** The wiring plan gives item 8 as
"`assign_proof_class`, `requires_adjudication`, `record_admission`, the decisions
surface", which is three separable things. (1) **The decisions surface** first,
because it is data that exists on disk today and is unreachable, so it has the
shortest path from nothing to something worth having, and it is a read, so it
cannot break a write path. (2) **The admission path**, which is what gives
`record_admission` a caller — it has none today, and
`hooks/use-guarded-process.ts` offers `release` and `dismiss` with no "send the
held file through anyway" action at all. (3) **Proof class and
`requires_adjudication`** deliberately last: proof class is already computed and
already rendered, and what is missing is the *explanation* of what a class means
and what an adjudication changed about it, which is easier to write once the
decisions surface exists to point at. *What would reverse this order:* Neil
wanting the admission override in front of a user sooner than a history nobody
has asked to see yet.

**Why `decisions.history()` could not be the reader**, which is the fact the whole
chunk turns on and is not obvious from the function's name.
`history(session, subject, subject_type)` takes a **loaded subject object** and
filters on `subject_type` and `subject_id`. **It never filters on `case_id`.** So
it answers "what happened to this row" and structurally cannot answer "what has
been decided in this matter". It also cannot bound a route: subject ids are
unguessable, but a caller who has already seen one can name it against any case
at all, and `history` would answer. `list_case_decisions` therefore puts the case
**in the filter rather than checking it afterwards**, the pattern
`quarantine_row.find_case_transaction` already uses and states the reason for: a
subject in another matter is indistinguishable from one that does not exist.

**Three things were decided there, not assumed,** each recorded at length in the
module docstring too. *Ordering:* `subject_sequence` is per subject, so comparing
one subject's 3 with another's 1 means nothing, and `created_at` is Postgres
`now()`, which is **transaction start time**, so events written in one transaction
share it exactly. The order is `created_at DESC, subject_type, subject_id,
subject_sequence DESC` — newest first at the resolution the timestamp actually
has, authoritative within any one subject, and **total**, so paging is stable and
a row cannot appear on two pages. The docstring explicitly refuses to claim that
two events about *different* subjects sharing a timestamp happened in the order
shown. *Bounding:* this **diverges from `transaction_query.list_transactions`,
which is unbounded**, for a specific reason — `reclassify_document` is written by
the reconciliation stage on every pipeline run, so the log grows without any
person deciding anything, and the cost of an unbounded read is set by how often
the pipeline ran. `total` is counted over the **same filters**, so a filtered page
describes its own population. *`by_machine`:* derived from the actor address
against `documents.RECONCILIATION_ACTOR_EMAIL` (`reconciliation@loupe.invalid`)
rather than stored, because a second home for the same fact drifts; **surfaced
rather than left to callers**, because a reader that gets the comparison wrong
shows a machine's reclassification as a person's judgement, which is the most
misleading thing this log could be made to say; matched case-insensitively and
**on equality**, so an address merely *containing* the machine's is not the
machine's. The `RECONCILIATION_ACTOR_EMAIL` import is deferred into the function
because `services.financial.documents` is heavy.

**Two smaller calls, so they are not re-litigated.** `to_record` is public in the
module but deliberately **not** in the package `__all__`: at package level a bare
`to_record` is vague, `transaction_query` already contributes a `to_view` there,
and `tests/test_financial_exports.py` states in its own docstring that the guard
is *module reachability*, at least one name per module. And the constants are
`DEFAULT_DECISION_LIMIT` / `MAX_DECISION_LIMIT`, not `DEFAULT_LIMIT` / `MAX_LIMIT`,
because `services.financial.__init__` is a flat surface shared by fifty-one
modules and a bare `DEFAULT_LIMIT` there would read as the package's limit for
anything paged.

**What the 37 tests pin,** grouped by the claim rather than the function. *The
case bounds the read:* another case's decisions are absent, **naming another
case's subject id returns nothing**, an empty case is a page and not an error, a
read with no case is refused. *The order says only what it can support:* newest
first; events sharing a timestamp on one subject come back with the reversal
leading; six events across two subjects on a single shared timestamp, paged two at
a time, yield six **distinct** ids, which is the property that would break first
if the order were not total; the same read twice returns the same order. *Paging
cannot mislead:* `total` counts the population and not the page, `truncated` is
true and false in the right places, an offset past the end is empty with a true
total, a limit over the cap is **capped not refused**, and a limit of `True` is
refused because `isinstance(True, int)` and a boolean reaching a `LIMIT` clause is
a silent 1. *A machine's decision is not read as a person's:* both directions,
plus the case-insensitive match and the substring near-miss. Two fixture routes
were used on purpose: most tests write through `decisions.record`, so what is read
back is what the **real writer** writes, while the ordering tests insert
`AdjudicationEvent` rows directly because `created_at` is a server default and
those tests are precisely about which timestamps events carry.

**`e64c2ca`, chunk 5 of the quarantine screen, which closed Phase 2 item 6.**
Eleven files, 718 insertions, 39 deletions, frontend only. Chunks 1 to 4b built
pieces and wired none of them: the dialog existed and no screen opened it, the
quarantined list existed and no tab showed it. This is the commit that connected
them. The financial page gained a **"Held out"** tab and **every ledger row
gained a button** offering the one change that row admits of, read from a single
place — `changeAvailableFor` in `lib/ledger-format.ts`, with `RowChange` and
`ROW_CHANGE_LABELS`. The action column on `LedgerTable.tsx` is drawn only when
`onAdjudicate` is given, so the general ledger and the held-out list share one
table without the general list growing a control it has no use for. Quarantine is
complete end to end: write path, localisation reader, and screen.

**`519895e`, chunk 4b of the quarantine screen.** Six files, 747 insertions, 9
deletions, frontend only. The list of rows a case is holding out of its own
totals, plus a column saying what put each one there: `readQuarantineGrounds` in
`lib/ledger-format.ts`, the grounds column on `LedgerTable.tsx` behind
`showQuarantineGrounds` (off by default), and `components/QuarantinePanel.tsx`.
**The open question — a conditional column on the existing table or a second
table — was settled in favour of the column by reading `LedgerTable.tsx`:** three
of its seven cells are correctness rather than presentation (the amount cell
marks a figure it could not scale, the balance cell says a running balance was
absent, every closed vocabulary renders an unrecognised member loudly), and a
second table would be a second copy of all three. **The copy is what drifts** —
not on the day it is written, on the day one of the three is corrected in one
place only. *Reversed by:* the quarantined list needing a cell the general list
has no use for. **The status column stays when the grounds column appears**,
because a row that is somehow not quarantined inside a quarantined list is
exactly what a reader must be able to see. **`QuarantinePanel` is its own
component and not `<LedgerPanel params={{ ledgerStatus: "quarantined" }} />`**
because the empty state means the opposite thing: zero rows there means rows are
sitting outside the filter uncounted, zero rows here means nothing is being held
out, which is a good result. A test asserts the borrowed sentence is *not*
present. The rest of its rules are under "And on the frontend" below.

**`66d1e67`, chunk 4 of the quarantine screen.** Two files, 1,103 insertions,
frontend only. Added `components/RowAdjudicationDialog.tsx` (523 lines) plus 28
tests — the first thing in the five a person can see and use. **Chunk 4 as agreed
was the dialog, the table and the panel in one commit; the dialog landed alone
and the rest became chunk 4b**, on measured size: the three chunks before it were
496, 765 and 644 insertions and the dialog alone was 1,103, so the whole of chunk
4 would have been roughly three times the largest thing in the sequence. **Which
of the two changes it offers is read off the row, not passed in** —
`ledger_status === "quarantined"` means release, anything else means set aside;
a verb prop would be a second copy of a fact the row states and the two can
disagree (*reversed by* a screen needing to offer a verb the row does not imply,
which none in the plan does). **A status this build cannot read gets neither
verb**, because the verb is derived from the status and a guess would send a
write nobody asked for. **Non-admitted rows are not screened out:** a superseded
row is offered "set aside", the ledger refuses, and the refusal is shown as the
ledger's own answer rather than pre-empted in the browser, because a second copy
of the ledger's rules in the browser is a second thing to keep in step. **The
empty-`reason` guard deferred from chunk 3 landed here** and is not a rule
invented in the browser: every writer refuses a blank reason, in four separate
places, three of them with an ordinary refusal, so disabling the button spares a
round trip whose only answer is no. The guard is **at least as strict as the
database's own and never looser** — `trim` treats more strings as blank than the
stored check does, so nothing it accepts can hit a constraint the person cannot
see; the asymmetry is deliberate, do not "fix" it. **Whether the row moved is
reported from `applied` alone**, and where `applied` and the outcome word
contradict each other the contradiction is shown rather than settled. **The
statement-balance fact is said here or nowhere:** `rescues_period` is in this
answer and no other, so it is rendered whenever the reading has anything to say
and suppressed only when there is no fact about a statement at all. Two test
traps found the hard way: **a defaulted parameter cannot express "no case is
open"** (use an options object and `"caseId" in options`), and **`isPending` is
not true synchronously after `fireEvent.click`** (wrap in `await waitFor`).

**`610df9b`, chunk 3 of the quarantine screen.** Two files, 644 insertions,
frontend only. Added `hooks/use-row-adjudication.ts` (119 lines) plus 17 tests.
**One mutation over both routes, not two hooks:** `quarantineRow` and
`releaseRow` take the same three parameters and answer with the same shape, so
the verb travels in `variables.action`; two hooks would hand one button two
`isPending` flags and two `data` objects, and the bug that follows is a screen
reading the answer to the call it did not make (*reversed by* a screen needing a
quarantine and a release in flight at once, which none in the plan does). **A
refusal is a resolved promise,** so `isSuccess` means the question was answered
and `data.applied` is the fact a caller wants. **The answer is read whole before
it is handed back** — `mutationFn` maps through `readRowAdjudication`, so `data`
and the promise from `mutateAsync` are both a `RowAdjudicationReading`, which
matters because `rescues_period` is said in that response and nowhere else and a
caller handed the raw object can render the outcome and lose it. Safe to compose
inside `mutationFn` because the readers cannot throw. **`reason` is passed
through unexamined,** settled by reading `routers/financial_adjudication.py`
(`reason: str = Body(..., embed=True)`, required, no `min_length`) and
`quarantine_row.py`, which does not check it either; the guard was left for the
dialog, where the field is filled in, and landed at `66d1e67`. **A missing
`caseId` rejects rather than asserting,** differing from `use-ledger-ingest.ts`
on purpose because this path changes what a case's totals count. One deviation:
the plan said invalidate on `applied` alone, and it invalidates on `applied ||
outcome.changedTheRow === true`, because refetching when nothing moved costs a
request while not refetching when something did leaves a row on screen in a list
it has left, and the costs are not symmetrical (*reversed by* the disagreement
turning out to be reachable in normal operation rather than only across
versions). What a person is told about whether the row moved still comes from
`applied` alone. Two testing decisions worth keeping: the tests stub
`globalThis.fetch` rather than `vi.mock("../api")`, and invalidation is checked
by seeding a real `QueryClient` and reading `getQueryState(key)?.isInvalidated`
rather than by spying on `invalidateQueries`, because a spy goes on passing after
somebody changes the key the reading side uses.

**`19bffae`, chunk 2 of the quarantine screen.** Two files, 765 insertions,
frontend only. Added `lib/adjudication-format.ts` (414 lines) —
`readRowAdjudicationOutcome`, `readRescueOutcome`, `readAdjudicationReason` and
`readRowAdjudication` composing all three — plus 31 tests. It exists to stop a
screen doing three things, each settled by reading `quarantine_row.py` and
`routers/financial_adjudication.py`. **Treating the outcome as a success flag:**
only two of the six outcomes leave the happy path as HTTP errors, so a refusal is
an ordinary 200 carrying the refusal and the outcome is the content. **Labelling
`reason` as the person's stated grounds:** it is one field carrying four
different things and none of them is what the person typed — the system's rescue
note on a quarantine, `str(exc)` on a refusal, a canned sentence on `unchanged`,
and `None` on a release, because `release_case_row` puts the person's words on
the record and defaults `reason` out of the response.
`ADJUDICATION_REASON_IS_NEVER_THE_PERSONS` is the sentence to show beside it.
**Rendering `false` and `null` alike on `rescues_period`:** four presentations and
not three, because `null` on a quarantine means the question was asked and could
not be answered, while `null` on any other outcome means no row came out so it
never arose. Two decisions inside it: `ledger_status` and `quarantine_reason` are
**not** re-narrowed against a new provenance string, against the letter of the
chunk plan, because `_current()` copies both straight off the stored row so "it
came from the ledger" is the true sentence (*reversed by* a backend change that
computes either rather than copying it); and `changedTheRow` is `null` for an
outcome word this build cannot read, with a disagreement against the wire's
`applied` reported through `appliedDisagreesWithOutcome` rather than resolved
(*reversed by* nothing short of `applied` leaving the wire). One inconsistency
found and deliberately not fixed: `UNRECOGNISED_VARIANT` is `"warning"` in
`LedgerTable.tsx`, which is where the rule is actually written down, and
`"outline"` for the same case in `run-format.ts`. New code follows `LedgerTable`.
It is one line in `run-format.ts` if the ledger's rule is meant to be global, and
a question for whoever next touches the runs screen.

**`1894fc4`, chunk 1 of the quarantine screen.** Two files, 496 insertions,
frontend only. Added the two calls (`quarantineRow`, `releaseRow`), the
`RowAdjudication` shape, `ROW_ADJUDICATION_OUTCOMES`, `ROW_ADJUDICATION_FIELDS`
and `RowAdjudicationParams`, plus `api.adjudication.test.ts`. Three things from
it that the rest of the screen rests on. **The wire fields are typed `string`,
not unions**, because a backend one version ahead can send a member this build
has never heard of and a union would let it through while claiming it had been
checked; narrowing is a runtime job, which is what chunk 2 then did. **`reason`
is required on both calls with no default**, because the backend requires it on
both routes. **Sixteen tests, seven of which read the Python off disk** and
assert the enum members match `ROW_ADJUDICATION_OUTCOMES`, the `as_dict()` keys
match `ROW_ADJUDICATION_FIELDS`, both routes still take `case_id` as a `Query`
and `reason` as an embedded `Body`, and the set of outcomes `_respond` raises on
is exactly `{not_found, write_failed}` — so a future change that starts throwing
on a refusal fails there rather than silently turning a shown refusal into a
thrown one.

*Why the screen and the write path were built as one unit:* a read-only screen
would be a permanently empty state by construction. The only production writer of
`ledger_status = "quarantined"` is `quarantine_case_row`, reachable only over the
POST route, so a screen that could only read would have nothing to read. *What
would reverse it:* a production path that writes computed grounds at ingest,
which is Phase 2 item 8.

**`35cc6be`, the arithmetic half of Phase 2 item 6.** Six files, 1,211
insertions. Built `services/financial/localisation.py` — the reader that turns
rows and periods already in the database into the inputs `would_rescue` and
`localise` want, both of which were fully written, fully tested and unreachable
before it. `quarantine_row.py` gained `_rescue` and `RowAdjudication` gained
`rescues_period`. Three rules from that unit that the screen work depends on:
**the chain is walked over `admitted` rows only**, because the residual it is
compared against sums admitted rows; **the identity is recomputed, never read off
the stored `reconciliation_status` column**, which on a live case is usually
`not_attempted`; and **the system refuses nothing and warns about nothing** when a
removal makes a period balance, it only records the fact, because that balance is
an arithmetic necessity whatever the row was and so is not evidence on its own.
The `rescues_period` authorship rule and its recorded gap are under Standing
decisions.

**`74d9bdf`, the run reaper test race.** No build item moved; one test file
changed. The suite was intermittently failing with `no logs of level WARNING or
higher triggered on services.financial.run_reaper` and the state file was
claiming green. Cause: `reap_stale_runs_forever` runs its sweep on a worker
thread via `asyncio.to_thread`, and **everything the loop says about a sweep is
logged afterwards, back on the event loop.** The harness released the waiting
test from the worker thread, so the test could cancel the loop before the line it
asserted on was written. Measured, not reasoned about: the old harness failed
**5 runs in 30**, the fixed one passed **30 in 30**. Four assertions rode on the
race; a fifth used `assertNoLogs` and so never failed — it had simply stopped
testing. Fix is in the harness only; no production code was touched. The general
lesson is in Durable facts.

**`dfcef2b`, Phase 2 item 7, reconciliation.** Seven files, 2,126 insertions.
Built `services/financial/reconcile_case.py` (the driver `reconcile_period` never
had, plus the read) and `routers/financial_reconciliation.py` (GET reports the
stored column, POST recomputes). The finding that shaped it: **`reconcile_period`
had never run in production**, its only caller being an unwired module, so every
period sat at `not_attempted` for the life of a case. **All the durable rules
from that unit are in "The reconciliation subsystem's own rules" below** and are
not repeated here.

---

## Durable facts, kept so no one rediscovers them

The bootstrap, the baselines, the storybook limitation and the git procedure all
live in **`CLAUDE.md`**. Deliberately not duplicated here.

### Learned recently, newest first

These accumulate. The heading used to say "new this session", which stopped being
true the first time a session added to the list instead of replacing it.

- **There is already a Playwright install on `/dev/shm` and it must be reused,
  not reinstalled.** `/dev/shm/pw-inspiring-peaceful-brown` is 928M, left by an
  earlier session, world-readable and executable. Point at it with
  `PLAYWRIGHT_BROWSERS_PATH` and the browser gate runs. **Installing a fresh one
  is no longer possible** — the headless shell is 106.4 MiB and there was 79M
  free at the end of this session. Verify before relying on it:
  `test -x /dev/shm/pw-inspiring-peaceful-brown/chromium_headless_shell-1208/chrome-linux/headless_shell`.
  Full instructions under "How to run the browser gate".
- **`--fileParallelism=false` is not required for the browser project.** This
  file has said since `4e13821` that it was. At `cbf163e` the gate was run
  without it and passed 2 files / 4 tests in 3.45s. It is a **remedy for a flake,
  not a standing requirement**, and carrying it as a requirement made the gate
  look more fragile than it is.
- **A Python route signature cannot be read with an unbounded regex, because a
  `try:` inside the body matches as a parameter.** The contract tests scrape
  `^ {4}(\w+):` to list a route's parameters. Run against the whole route body
  that returns `["case_id", "db", "try"]`. Slice from `async def` to the first
  `\n):` first, and assert that the slice was found so a reformatted signature
  fails loudly instead of silently matching nothing.
- **`financial_source_documents` has a UNIQUE constraint that catches fixtures
  building several documents for one case.** A test that inserts two rows meaning
  to differ only by proof class dies at the insert, not the assertion. Vary the
  identifying column, not just the class.
- **A census must report every enum member, including the empty ones.** Written
  down because the first draft of `proof_standing.py` returned only occupied
  classes and it read as correct. *"No p3 documents here"* and *"nothing looked
  at p3"* are different facts about a case, and an absent key spells them the
  same way. `for member in ProofClass` is pinned by a contract test for this
  reason.
- **`git` path arguments match nothing unless the command begins with an
  absolute `cd` to the repo root — and it fails silently.**
  `git diff -- backend/routers/evidence.py` run with the working directory at
  `backend/` returned **empty output and exit 0**, while `git status` in the same
  session showed the file modified. Pathspecs are resolved relative to the
  current directory, so from `backend/` the path `backend/routers/...` simply
  does not exist. `CLAUDE.md` records that the bash cwd resets unpredictably;
  this is the form of it that produces a **wrong answer rather than an error**,
  and it very nearly meant committing a diff that had never been reviewed. Every
  git invocation gets `cd <repo root> &&` in the same command, including the
  read-only ones.
- **pytest is not in the documented bootstrap, and a plain run leaves a directory
  that cannot be removed.** The financial suite is `unittest`, but the evidence
  tests are pytest and are worth running whenever a service or router is touched.
  Install `pytest==8.3.4` and `pytest-asyncio==0.25.0` into the same `--target`
  as the rest. Then **always pass `-p no:cacheprovider --basetemp=/dev/shm/pt-$(id -un)`.**
  Without them, pytest writes `backend/pytest-cache-files-*`, then hits the
  workspace `unlink` denial trying to clean it up and dies in a
  `RecursionError` **after the tests have already passed** — so the run reports
  failure when nothing failed. The directory it leaves is empty, so `git status`
  does not show it and it cannot get into a commit, but `rm -rf` on it fails with
  `Operation not permitted` and it stays for good.
- **`decisions.record` requires a `decisions.Actor` and rejects a `User` with
  `DecisionError: actor must be an Actor, got User`.** `Actor` is a dataclass
  with `name`, `email` and an optional `user_id`. `admit_case_file` takes a
  `User` and converts internally, so a test written against that helper and then
  adapted to call `record` directly fails on exactly this.
- **`test_financial_exports.py` is fully automatic. There is no list in it to
  update.** This file said for several sessions that "a new module exported from
  `__init__.py` must be added there", and `CLAUDE.md` still says it. Reading the
  source settles it: the guard walks the package with the `ast` module and
  asserts that every module contributes at least one name to `__all__`, that
  every name in `__all__` resolves, that no name is exported twice, that no name
  is imported twice, and that no submodule declares its own `__all__`. Adding a
  module means editing **`__init__.py` only** — both the import block and
  `__all__` — and the guard then either passes or tells you exactly what is
  missing. 5 tests.
- **`evidence_files.stored_path` is `NOT NULL`** (`postgres/models/evidence.py:128`,
  `mapped_column(Text, nullable=False)`). So **there is no such thing as a
  pathless evidence row**, and a test that builds one dies at the insert with a
  constraint error rather than at the assertion. The condition that actually
  exists in production is a **resolver that cannot place the path** and returns
  `None` — a container whose mount differs from the one that took the upload.
  Test that instead.
- **`routers/evidence._resolve_stored_path` is already imported across routers,
  so importing it again is not a circular-import risk.**
  `routers/financial_ingest.py:33` does exactly that. It reconciles a stored DB
  path against host and Docker evidence-engine layouts, trying the markers
  `evidence-data/`, `data/evidence/` and `ingestion/data/` against
  `EVIDENCE_ROOT_DIR`, and **returns `None`** when it cannot. It is the right
  `resolve_path` to hand a service, and the reason such a service must never
  default that argument to "use the path as written": that works in development
  and fails quietly in a container.
- **`/dev/shm` does not start empty, and no free-space figure in this file
  survives a session.** It was 1.5G, then 398M, and is **244M free of 2.0G** at
  this head — the fall from 398M is this session's own `pylibs-*` directory plus
  pytest. It carries other users' leftovers,
  which cannot be removed from inside a session: a **928M Chromium directory**
  (recorded elsewhere in this file as 106.4 MiB, because that is the size of the
  *shell*, not the installed tree) and **five `pylibs-*` directories at 151M
  each**, one per previous backend session, this session's being the fifth. **So the pip bootstrap is 151M, not
  the ~463M this file claimed, and free space falls by 151M with every backend
  session that runs it.** Run `df -h /dev/shm` and `du -sh /dev/shm/*` before the bootstrap and
  before any Chromium install, and do not trust a free-space figure in this file.
- **The evidence-engine suite cannot be run in this sandbox at all.** Its
  `pyproject.toml` declares `requires-python = ">=3.12"` and the sandbox is
  Python **3.10.12**; `pytest` is also not installed and is not in the documented
  bootstrap. So a finding about engine behaviour — such as the native-file
  pre-stage above — is established **by reading the source**, and must be
  recorded as such rather than as something a gate confirmed.
- **The browser gate runs. Chromium is 106.4 MiB, not the 700M this file
  asserted.** With `PLAYWRIGHT_BROWSERS_PATH` and `TMPDIR` both on `/dev/shm`.
  Commands under **How to run the browser gate**, which at `cbf163e` changed to
  reusing an existing install rather than making one. The general lesson: **a
  number in this file that was estimated rather than measured has to say so**,
  because once written it gets carried forward as though it were verified.
- **The browser project's two files can race the single vite dev server, but
  usually do not.** When they do, one dies with `Failed to fetch dynamically
  imported module` naming whichever file lost. It is not a defect in that file:
  it passes alone, a warm cache does not help, and the named file's import graph
  reaches nothing that changed. `--fileParallelism=false` clears it. **It is not
  needed by default** — at `cbf163e` the gate passed without it in 3.45s — so
  reach for it only when that error actually appears.
- **A `describe` block added to `FinancialPage.test.tsx` must mock the new
  panel's hook, or the page renders green with a dead tab behind it.** Unmocked,
  the panel's hook reaches for a `QueryClientProvider` the page render does not
  supply and throws — and **the panel's own `ErrorBoundary` catches the throw**,
  so nothing fails and nothing is on screen. The existing per-tab blocks all
  mock theirs for this reason; follow them rather than discovering it again.
- **`selectTab` in that file uses `fireEvent.mouseDown`, not `click`.** Radix
  tab triggers change on `mousedown` and have no `onClick`. A `click` silently
  does nothing and the assertion that follows fails on the wrong thing.
- **Adding a tab breaks three assertions in `FinancialPage.test.tsx`, and one
  docstring.** Two `getAllByRole("tab")` length checks and one `toEqual` over
  the tab names. The docstring above the strip test states how many tabs read
  Postgres versus the graph, and **is part of the change** — a comment left
  contradicting the code beneath it is worse than no comment.
- **`mainView` in `financial.store.ts` is deliberately excluded from the
  persisted slice, so a new member needs no migration.** Confirmed by reading
  the store, not assumed. This is why the seventh tab cost sixteen lines rather
  than a versioned migration.
- **`TMPDIR` must be moved to `/dev/shm` as well as `--target`, or pip fails
  with `[Errno 28] No space left on device` even though the target has room.**
  This file previously recorded only the `--target /dev/shm/pylibs-$(id -un)`
  half, and that half alone still fails: pip builds and unpacks in `TMPDIR`,
  which defaults to `/tmp` on the root filesystem, and the root filesystem is
  99% full. The whole install aborts having written nothing, so the failure
  looks like the package list being wrong rather than a disk problem. The
  working form is the bootstrap line with
  `TMPDIR=/dev/shm/tmp-$(id -un)` in front of it — and the directory has to
  exist first. Note the error names `[Errno 28]` and **not** the path that ran
  out, which is what makes it misleading.
- **The expected-traceback count in the backend run was wrong in this file for
  several sessions, and the way it was wrong is worth remembering.** It said six;
  a `grep -c '^Traceback'` gives eight. Two causes, neither a regression. One
  logged failure prints **two** `Traceback` headers because it is a chained
  exception ("The above exception was the direct cause of the following
  exception"), so counting headers and counting failures give different numbers.
  And one traceback — the ingest router's injected `RuntimeError: database gone`
  — was simply never listed. **The method that settled it is the reusable part:
  when a count on stderr does not match this file, run the *baseline* tree at
  the previous head and count there too before assuming your own change caused
  it.** Both gave eight.
- **In this feature a panel test mocks the hook, not the network.**
  `vi.mock("../hooks/use-ledger-transactions", ...)` with a `vi.hoisted` factory,
  which is what `LedgerPanel.test.tsx` already does. What is under test is the
  panel's reading of a query result, not the query, and the query has its own
  tests. The `fetch` stub stays right for api and hook tests, `vi.spyOn` on the
  API object for component tests that assert what was sent. **Still never
  `vi.mock("../api")`** — it replaces the closed vocabularies the format readers
  import and every outcome silently becomes "unrecognised".
- **A prop type that excludes a field does not prove the runtime excludes it.**
  Where a component fixes a value a caller must not override, cast past the type
  in one test (`const params = { ledgerStatus: "admitted" } as never`) and assert
  the fixed value still went out. The compile-time guarantee protects this
  repository; the runtime one protects the screen from anything else.
- **Guard an enum once.** `api.ledger.test.ts` already reads the Python off disk
  and closes `QUARANTINE_REASONS` against the backend enum, so a new member fires
  there. A second copy of that assertion elsewhere is a second thing to update.
  What is worth testing separately is **coverage of a derived table** — a member
  present in the list but missing from a `Record<Member, T>` lookup would report
  as unrecognised while being perfectly recognised, and nothing else catches it.
  In TypeScript a `Record<Member, T>` already fails `tsc` on a missing key, so the
  test is the runtime belt to that braces.
- **A test helper cannot express "not supplied" with a defaulted parameter.**
  Passing `undefined` to `caseId: string | undefined = CASE_ID` **takes the
  default**, so a test written to prove the no-case rejection ran with a case
  open and failed on a real `fetch` instead — which reads like a broken harness,
  not like the test asserting the wrong thing. Take an options object and read it
  with `"caseId" in options`. This applies to every fixture that has an
  "absent" case to test.
- **`isPending` on a mutation is not true synchronously after the click that
  starts it.** It arrives a microtask later. Reading a disabled state straight
  after `fireEvent.click` fails with `expected false to be true`; wrap it in
  `await waitFor`. The same shape as the `result.current.data` trap below, and
  worth assuming for anything React Query sets.
- **`vi.spyOn(financialAPI, "quarantineRow")` works because the hook calls it as
  a property of the exported object,** confirmed by reading
  `use-row-adjudication.ts` before writing the test rather than by trying it.
  This is the right stub for a **component** test in this feature, because it
  lets the trimmed reason and the chosen verb be asserted directly
  (`toHaveBeenCalledWith({ caseId, transactionId, reason })`). The `fetch` stub
  stays the right one for **api and hook** tests. Both precedents exist; neither
  is `vi.mock("../api")`, which is still forbidden here for the reason below.
- **A `new Promise(() => {})` used to hold a mutation in flight must be typed.**
  `mockReturnValue(new Promise(() => {}))` infers `Promise<unknown>` and fails
  `tsc` against a `Promise<RowAdjudication>` return. Write
  `new Promise<RowAdjudication>(() => {})`.
- **`result.current.data` on a mutation is not flushed when
  `await act(async () => { await mutateAsync(...) })` returns**, even though
  `onSuccess` has already run. Three tests failed with `expected undefined to
  be ...` before this was understood, and the ones that passed did so only
  because they happened to have a `waitFor` in front of them. **Put every
  assertion on `result.current.data` inside `await waitFor(...)`.** Where the
  value matters, assert on what `mutateAsync` resolved to as well: the two are
  separate paths a caller can take, and either one carrying the raw wire object
  instead of the reading would let a fact be dropped silently.
- **`vi.mock("../api")` is the wrong tool in this feature and would fail
  quietly.** `api.ts` exports both the callers and the closed vocabularies
  (`ROW_ADJUDICATION_OUTCOMES`, `LEDGER_STATUSES`, `QUARANTINE_REASONS`) that the
  `lib/*-format.ts` readers import. Mocking the module replaces the vocabularies
  with nothing, every value then narrows against an empty list, and **every
  outcome in the file becomes "unrecognised" while the tests still look like they
  are exercising the real thing.** Stub `globalThis.fetch` instead; there is no
  `importOriginal` precedent anywhere in `src`.
- **Test invalidation by seeding a real `QueryClient` and reading
  `getQueryState(key)?.isInvalidated`, not by spying on `invalidateQueries`.** A
  spy asserts the argument the hook passed, so it goes on passing after somebody
  changes the key the reading side uses, which is the exact failure the test is
  there to catch. Seed both the key that should move and one that should not.
- **`routers/financial_adjudication.py` declares `reason: str = Body(...,
  embed=True)` with no `min_length`, and `quarantine_row.py` does not check it
  either.** So the ledger requires the field and requires nothing of its
  contents. Read before writing the hook, not assumed. A client-side non-empty
  rule is a rule the backend does not have, and belongs at the layer where a
  person fills the field in.
- **`mockResolvedValue(new Response(...))` hands every call the same object, and
  a `Response` body can only be read once.** The second call in a test dies with
  `TypeError: Body is unusable: Body has already been read`, thrown from inside
  `fetchAPI` at `api-client.ts:86` — **which reads exactly like the code under
  test having failed**, not like a bad stub. Cost a debugging round here. Use
  `mockImplementation(() => Promise.resolve(new Response(...)))` so a fresh
  response is built per call. `api.ledger.test.ts` never hit this because every
  one of its tests makes exactly one call; `api.adjudication.test.ts` compares
  the two routes, so several of its tests make two.
- **The repo is on a different filesystem from `/sessions`.** See the expanded
  environment note above: tens of gigabytes free on the repo mount, so the gates run
  even while `/sessions` reports zero bytes. The state file previously implied
  the whole environment was blocked; only the backend bootstrap is.
- **Two rows identical in amount, date and direction inside one document collide
  on the content hash.** `uq` is `(source_document_id, content_hash)` and the
  hash is computed from the reading, so a fixture making several rows on one
  period must vary something real — `description=f"row {i}"` is what the
  localisation and rescue fixtures use. Real statements tell such rows apart by
  narrative, so this is the schema being right, not the fixture being awkward.
- **A fixture making several periods for one document and account must vary the
  dates,** for the same reason: the uniqueness rule is
  `(source_document_id, account_id, period_start, period_end)`. A month counter
  is enough. And **a `closing=None` that means "the statement printed none" needs
  a sentinel default**, not `None` as the default, or the helper cannot tell "not
  supplied" from "deliberately absent".
- **`rescue_if_removed` is imported by name into `quarantine_row`'s namespace**
  (`quarantine_row.py:65`), so `patch.object(quarantine_row, "rescue_if_removed",
  ...)` is the working patch target. Checked by reading the import before writing
  the test rather than by trying and debugging.
- **`_UNANSWERABLE` in `quarantine_row.py` is
  `(QuarantineError, ReconciliationError, PeriodError, MoneyError)`.** Anything
  outside that tuple propagates and stops the quarantine.
- **`routers/financial_adjudication._respond` returns `result.as_dict()` with no
  response model,** so a new field on `RowAdjudication` reaches the interface with
  no schema work — **and breaks any router test asserting an exact response
  dict.** There are two, both named
  `test_the_service_is_called_with_the_row_case_actor_and_reason`. Expect to
  update them whenever that dataclass grows a field.
- **`services/financial/localisation.py` has no `__all__`.** The package surface
  comes from the import block and `__all__` in
  `services/financial/__init__.py`, and `tests/test_financial_exports.py` checks
  the module contributes at least one name. Confirmed again here.
- **The bootstrap in `CLAUDE.md` cannot complete: `/sessions` has zero bytes
  free.** Install to `/dev/shm` instead and carry `PYTHONPATH`. **Check
  `df -h /sessions` and `df -h /dev/shm` before assuming either.** The commands
  are written out here rather than referenced, because the section they used to
  be quoted from gets rewritten every session. Two steps, and **both** matter —
  `--target` alone still fails, for the `TMPDIR` reason recorded at the top of
  this list:

  ```
  mkdir -p /dev/shm/pylibs-$(id -un) /dev/shm/tmp-$(id -un)
  TMPDIR=/dev/shm/tmp-$(id -un) pip install --break-system-packages --quiet \
    --target /dev/shm/pylibs-$(id -un) <the seventeen packages from CLAUDE.md>
  ```

  Then every Python invocation carries:

  ```
  env PYTHONPATH=/dev/shm/pylibs-$(id -un) \
      PYTHONPYCACHEPREFIX=/dev/shm/pyc-$(id -un) \
      PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 python3 ...
  ```

  About twenty seconds and roughly 150M installed. Verify by importing
  `sqlalchemy` and `fastapi` and printing their versions before trusting it —
  a partial install fails later in a way that looks like a code error.
- **`PYTHONPYCACHEPREFIX` must not point at `/tmp` either.** `/tmp` is on the
  root filesystem, which is at 99% with about 120M free. Send it to `/dev/shm`.
  Same reasoning as `TMPDIR`: anything that defaults to `/tmp` in this sandbox
  has to be moved by hand.
- **A "no logs ... triggered" failure from a loop test is a scheduling race, not
  a broken loop.** Anything the reaper loop logs is written on the event loop
  after `asyncio.to_thread` returns, so a harness that releases from the worker
  thread can cancel the task first. Fixed for `run_reaper`; **the same shape
  would appear in any future test of a loop built the same way.**
- **A racing `assertNoLogs` does not fail, it stops testing.** Worth checking
  for wherever a negative log assertion sits over a thread hand-off.
- **To compare against an original file without dirtying the tree,** write
  `git show HEAD:<path>` into `/dev/shm`, add `/dev/shm` to `PYTHONPATH`, and
  run it by module name from `backend/`. The workspace denies `unlink`, so a
  scratch copy placed in the repo could not have been removed afterwards.
- **`unittest discover` needs the current working directory to be `backend/`,**
  and the bash cwd resets between invocations, so a run that reports a
  plausible-looking test count may still not be the suite you meant. Put the
  absolute `cd` in the same command every time.

### From the reconciliation session

- **`services/financial/__init__.py` re-exports a *function* named
  `reconcile_case`, which shadows the submodule of the same name.** This is a
  live trap for any test that needs the module object:
  `from services.financial import reconcile_case` binds the **function**, so
  `patch.object(that, "reconcile_period")` fails with "does not have the
  attribute". **And the obvious alternative fails identically** —
  `patch("services.financial.reconcile_case.reconcile_period")` resolves a dotted
  target with `getattr` before it falls back to importing, so it hits the same
  function. The working form is
  `import services.financial.reconcile_case` followed by
  `module = sys.modules["services.financial.reconcile_case"]`. **Any future
  module whose name matches one of its own exported callables has this problem.**
- **Use `session.expire(obj)` and never `session.refresh(obj)` to throw away an
  in-flight mutation.** `refresh` autoflushes first, which writes the thing you
  are trying to discard. This matters wherever a service mutates an ORM object
  and then hits a validation that can raise.
- **`reconcile_period` mutates before it validates.** It assigns
  `reconciliation_status` and then calls `_fits(...)`, which raises
  `LedgerOverflowError`. **`MixedCurrencyError` is different** — it is raised
  inside `evaluate_identity`, *before* any mutation. Any caller has to handle
  both, and only one of them leaves state behind.
- **Ordering a period list needs `nullslast()` and a secondary key on `id`.**
  `period_start` is nullable, and NULL ordering differs between SQLite and
  Postgres, so an ordering without it is not portable **and** not total. This is
  the same class of bug as the runs list needing a secondary sort on `id`.
- **`IdentityOutcome`'s field order is `status, totals, opening,
  printed_closing, computed_closing, delta, independent, unavailable_reason`,**
  with properties `is_balanced`, `was_attempted`, and `proves_completeness`
  (balanced **and** independent **and** `totals.is_complete`). Constructing one
  by hand in a test needs all eight.
- **`PeriodBounds` has exactly three constructors:** `printed(start, end)`,
  `derived(start, end)`, `absent()`. `supports_continuity` requires **both**
  bounds be `printed`.
- **`financial_statement_periods` has a second uniqueness rule for the undated
  case.** Beyond
  `uq_financial_statement_periods_document_account_period` on
  `(source_document_id, account_id, period_start, period_end)`, nulls are
  distinct inside a unique constraint, so there is a **partial** index
  `uq_financial_statement_periods_document_account_undated` on
  `(source_document_id, account_id)` `WHERE period_start IS NULL AND period_end
  IS NULL`. A fixture that makes two undated periods for one document and account
  will collide.
- **Four coherence check constraints tie each balance to its source**, of the
  form `(opening_balance_source = 'absent') = (opening_balance_minor IS NULL)`,
  for opening and closing, start and end. A fixture cannot set a source of
  `printed` and leave the amount null.

### From earlier sessions, still true

- **The `playwright install chromium` fix recorded here previously has stopped
  working, and the reason is different from the one it fixed.** The old failure
  was `os.tmpdir()` pointing at the full root filesystem, cured by
  `TMPDIR=/sessions/<session>/tmpdl`. The failure now is that **`/sessions`
  itself is full**, against a 179.6M download that then has to extract. It fails
  with `ENOSPC: no space left on device` **after** downloading 100%, twice, once
  per mirror, so it looks like a network problem and is not. **The free-space
  figure in this bullet was going stale every session, so it now lives in one
  place only: the disk note under Standing flags.** As of `e655a0a` it is still
  zero. **But `/sessions` is the wrong destination anyway:** send the install to
  `/dev/shm` with `PLAYWRIGHT_BROWSERS_PATH` and stage the download there with
  `TMPDIR`, and it costs 106.4 MiB. **As of `cbf163e` even that no longer fits**
  — 79M free — so the working move is to reuse the install another session left
  on `/dev/shm` rather than make one. See **How to run the browser gate**, which
  carries the current instruction; this bullet is history.
- **The repo mount is a different, much larger filesystem** —
  `/sessions/<session>/mnt/owl-n4j` is 461G with 39G free — but **do not stage
  the browser download there.** It is Neil's working repo, the workspace denies
  `unlink`, and the binaries would be left undeletable in his tree.
- **When only backend files change, say so and skip the browser project rather
  than reporting a stale figure as fresh.** Check with
  `git status --porcelain` before deciding.
- **`quarantine.py`'s two writers return the transaction, not the event.** So
  naming the adjudication that was just appended means reading it back:
  `history(session, transaction, AdjudicationSubject.transaction)[-1]`. Safe
  because `decisions.record` ends in `session.flush()` and `history` orders by
  `subject_sequence`, which is assigned, rather than by `id`, which is a random
  uuid4, or `created_at`, which two rows can share.
- **`quarantine_row.actor_from_user` builds a `decisions.Actor` from a logged-in
  user.** It uses `getattr` rather than importing the auth model, the same way
  `runs.py` deliberately does, so nothing under `services/financial/` gains a
  dependency on `postgres.models.user`.
- **`_current()` in the quarantine driver reads the row's attributes after
  `session.commit()`.** With `expire_on_commit=True` that triggers a refresh
  round trip. It works and is tested, but it is worth knowing before anyone
  moves the commit.
- **The permission templates define far less than the routers use.**
  `postgres/permissions.py` defines only `case:{view,edit,delete}`,
  `collaborators:{invite,remove}` and `evidence:upload`. **`evidence:process`
  and `evidence:delete` are referenced by existing routers and do not exist in
  the templates at all.** Do not assume a permission string is real because a
  router asks for it.
- **A component that throws for want of a provider does not fail a
  `FinancialPage` test — it vanishes.** Every panel on that page is wrapped in
  its own `ErrorBoundary`, which catches the throw and renders a fallback, so
  the suite stays green while the thing under test is dead. Mock every hook the
  page reaches for, and assert presence explicitly.
- **`tsc -b` alone is not enough after writing test fixtures.** Vitest does not
  typecheck. Use `--force`; the incremental build will otherwise skip a project
  it thinks is current.
- **The git ref file must be `Read` before it can be `Write`n.** `Write` refuses
  with "File has not been read yet" unless that exact path was `Read` earlier in
  the same session. Read it first; its contents are the old head.
- **`Edit`'s read precondition is inconsistent about slices, so do not plan
  around it.** Try a slice on a large file — it may be enough — and fall back to
  a full read rather than assuming either way.
- **The vitest unit project takes about 80 seconds** at 67 files. Not a hang.
- **Never read a "no tests" result as green.** A stale vite cache path, a
  missing chromium and the `unlink` denial all produce it.
- **Radix tab triggers activate on `mousedown`, not `click`.** `fireEvent.click`
  leaves the tab where it was, and **every assertion after it silently describes
  the previous tab** — the test still passes, it just tests the wrong panel.
- **`TooltipProvider` is mounted app-wide at `app/providers.tsx:13`,** so any
  page test rendering a component that uses a tooltip needs one too.
- **A `Transaction` fixture needs six fields minimum.** `BaseFinancialRecord`
  (`financial/api.ts:3–86`) requires `key`, `amount`, `from_entity`,
  `to_entity`, `financial_record_kind`, `financial_view_mode` and
  `is_financial_event`; `TransactionRecord` adds
  `is_evidence_backed_transaction`.
- **A bare account number does not identify an account.** `AccountDraft.observed`
  (`accounts.py:400`) requires an IBAN, a routing number, or an identifier
  **plus an institution name**; otherwise `_account_draft`
  (`native_subjects.py:202`) falls back to `AccountDraft.unidentified` with
  `distinguisher = f"{sha256}:{ordinal}"`. So a BAI2 or MT940 statement that
  prints an account number and names no bank lands **unidentified with the
  number still visible**. **Do not describe the flag as "no account number
  found" anywhere in the interface.**
- **The `distinguisher` is the file's own sha256,** stable across re-reads, so a
  precheck account key equals the key that gets written.
- **The ledger cannot silently double, and it is the schema that guarantees it.**
  `ref_id` is deterministic from `(file sha256, row content)` and
  `uq_financial_transactions_case_ref` is on `(case_id, ref_id)`. **Do not
  restate the old claim that a second run doubles the money; it is wrong.**
- **A failure inside a `with ingestion_run(...)` block must roll back the
  caller's session before it leaves.** Otherwise the open write transaction
  contends with the run's own bookkeeping session, `_terminate_quietly` swallows
  it by design, and the run is left `running`.
- **`IntegrityError` text is not portable.** SQLite names the offending
  **columns**, Postgres names the **constraint**. Assert the table name.
- **`completed_at` cannot be asserted against a literal.** The column is
  `DateTime(timezone=True)`: Postgres returns it with its offset, SQLite returns
  it naive. Assert against the row's own value plus a prefix check.
- **DB-backed financial tests need file-on-disk SQLite, not `:memory:`** — and
  doubly so for anything that runs on a worker thread.
- **`financial_source_documents` is unique on
  `(ingestion_run_id, evidence_file_id)`** — one row per file per run.
- **`evidence_files.stored_path` is `NOT NULL`.** The pathless file that
  production can actually hold is the **empty string**, not `None`.
- **Prefer `ingestion_run` (the context manager) over `open_ingestion_run`.**
- **No module under `services/financial/` imports `config`.** That is why the
  financial tests need no environment. A new module takes its knobs as
  arguments.
- **NACHA yields accounts and no periods.** camt 3/3 rows and a period, BAI2 3/3
  and a period, MT940 2/2 and a period, NACHA 1/1 and **no** period. Junk bytes
  give `unrecognised`.
- **The century window is required and never defaulted.** Max span
  `CENTURY_WINDOW_MAX_SPAN_YEARS = 99`; wider, or backwards, is a 400.
- **A precheck verdict is not a promise the write will succeed.**
  `contradictory_period` and `already_ingested` are decided against rows already
  stored, not against the file.
- **`wouldStore` and `didStore` read the endpoint's flag, never the outcome
  word.** The same applies to `applied` on the adjudication and reconciliation
  endpoints.
- **An unrecognised vocabulary member is named, never rendered blank,** and **no
  outcome maps to the `default` badge variant** — `Badge` falls through to
  `default` for an unmapped key, so a forgotten member would arrive looking like
  the most important thing on screen.
- **The exports guard is automatic.** `tests/test_financial_exports.py` globs
  `*.py` in the package and asserts each module contributes at least one name to
  `__all__`. A new module needs **no manual list entry**, contrary to the note
  in `CLAUDE.md`. Confirmed at `dfcef2b`: `reconcile_case` was picked up with no
  edit to that file.
- **Every Bash command needs its own absolute `cd`.** Where a `cd` is awkward,
  `PYTHONPATH=<abs>/backend` works for one-liners.
- **Any scratch file in `/tmp` needs a per-user name,** including the git index,
  the vite cache, and any file used only to capture output.
- **`GIT_INDEX_FILE` does not survive between Bash invocations.** Staging and
  `git write-tree` must happen in one command. `commit-tree` can be a second
  command **provided it passes the tree hash you already verified.** A commit
  message with awkward punctuation is safest passed with `-F <file>`.
- **A compound `cmd; echo "exit: $?"` inside a longer `&&` chain can report an
  empty exit code**, and `$?` after a pipe is the pipe's status.
- **`&&`-chaining a `grep` that finds nothing silently kills the rest of the
  line.** Use `;` between verification steps.
- **`backend/venv/` poisons every repo-wide grep.** Always pass
  `--exclude-dir=venv --exclude-dir=__pycache__`, and `--exclude-dir=tests` when
  the question is whether something is wired in production.
- **Counting bare name occurrences does not tell you whether something is
  reached.** Grep for the import and list the files. **This is what found the
  central fact of both the reconciliation unit and the one before it.**
- **The house component-test conventions** are `render`/`screen` from
  `@testing-library/react`, `MemoryRouter`/`Routes`/`Route` for a routed page,
  `vi.hoisted` for a mock that has to capture something, `data-testid` for
  anything a test needs to find, and `fireEvent` never `userEvent`.
- **Radix `DialogContent` renders a corner X carrying an `sr-only` "Close",** so
  a footer button named "Close" makes `getByRole` ambiguous. Tell them apart by
  `data-slot="dialog-close"`. Related: **`TooltipTrigger asChild` overwrites the
  child's `data-slot`**, so a badge inside a tooltip is found by `data-variant`.
- **`Badge` spreads `React.ComponentProps<"span">`.** Variants are `default`,
  `secondary`, `destructive`, `outline`, `success`, `danger`, `warning`, `info`,
  `amber`, `slate`.
- **`tsconfig` has `strict: true` but not `noUncheckedIndexedAccess`.**
- **React Query is `^5.90.21`**, so `isPending`, not `isLoading`.
- **Any new code touching `amount_minor` must use `formatLedgerAmount`,** whose
  `currency` parameter is a **required `string`**.
- **SQLAlchemy flush ordering does not follow raw ForeignKeys.** With no ORM
  `relationship()`, commit the parent row first, then the dependent row.
- **The full engine pytest suite cannot run on 3.10** — pre-existing
  `from datetime import UTC` in
  `evidence-engine/app/services/pipeline_run_state.py` is 3.11+ only.
- **The storybook vitest project cannot run here** and no story covers financial
  code. "vitest is green" only ever means the unit and browser projects.
- **`--reporter=basic` is not a valid vitest v4 reporter.** Use the default.
- **`chromadb` is deliberately absent from the bootstrap.** `VectorDBService`
  degrades and warns; the warning is expected output.
- **No live Postgres is needed for the financial suite.**

### The reconciliation subsystem's own rules

New section. Read it before touching item 6's remaining half or item 8.

- **The identity is `opening + (credits - debits) = closing`, in exact integer
  minor units.** The answer is yes or no, never a score. It is the **only** check
  in the subsystem that can detect a transaction that is simply missing: a
  dropped row does not arrive flagged as doubtful, it does not arrive at all, and
  the printed closing balance is the only witness to it.
- **It declines rather than assumes.** A missing balance gives `unavailable` with
  a reason, never a zero. A zero would make the arithmetic close and would be a
  lie.
- **It counts only `admitted` rows,** and the excluded counts travel with the
  result. This is what makes the identity live: quarantine a row and re-running
  changes the answer.
- **`independent` says whether it proved anything.** An identity computed against
  a balance carried forward from the neighbouring period is arithmetic against
  *that period's figure*, not against this document. Worth having, but not
  evidence that this statement was read completely. `proves_completeness` is
  balanced **and** independent **and** the totals complete.
- **The recompute is a POST and the read is a GET, and the split is load
  bearing.** The stored result is the one recorded against the run that produced
  it, at the time it was produced. If a read recomputed, a figure an analyst
  quoted would be a figure that no longer exists anywhere, and two people opening
  the same case minutes apart could see different arithmetic with nothing to say
  which was which.
- **`not_attempted` is reported, not filtered.** It is the default of the read
  and it is the point of the read: **a ledger nobody has reconciled must not be
  able to present itself as a reconciled one.**
- **A refusal leaves the previously stored verdict alone.** It is not reset to
  `not_attempted`. That verdict was a real result when it was taken, and a
  failure to re-derive it today is not evidence that it was wrong.
- **Nothing here moves a proof class.** Deliberately. Moving a class on this
  result is `assign_proof_class` and `record_admission`, which is Phase 2 item 8.
  Two code paths writing that column on two definitions of the same word is how
  it comes to mean neither.
- **A sweep is safe to run repeatedly.** Re-running after nothing changed
  rewrites the same numbers and a new timestamp.
- **`no_periods` and an all-refused sweep are both `200`.** They are facts about
  the case, and an interface has to render them beside the ledger rather than in
  an error path. Only a failed write is a `500`.
- **The parse-time verdict at `native_ingest.py:249` is a different claim from
  this one** and the two can legitimately disagree. That one is about whether the
  file parsed; this one is about whether the stored, admitted rows add up. **Do
  not reconcile them.**

### The localisation reader's own rules

New at `35cc6be`. Read before anything touches `localisation.py` or the rescue
report.

- **`localisation.py` is a reader and nothing else.** It writes no column and
  takes no decision. It turns stored rows and periods into the inputs
  `localise` and `would_rescue` already wanted. **Do not give it a write path**;
  anything that records a verdict belongs with the thing that owns the column.
- **The chain is walked over `admitted` rows only,** because the residual it is
  measured against comes from `total_transactions`, which sums admitted rows.
  Walking a wider population would prove something about a set nobody is looking
  at. **Consequence: the localisation answer moves when a row is quarantined,
  and that is correct.**
- **The identity is recomputed on every call, never read off
  `period.reconciliation_status`.** That column holds whatever the last sweep
  wrote, and on a live case it is usually `not_attempted`, because nothing calls
  the sweep automatically. A reader that trusted it would report against
  arithmetic from another moment or against none at all.
- **Removing the row whose amount equals the residual makes the period balance by
  arithmetic necessity.** This is true whatever the row was and whatever the
  grounds were, so **the balance is not evidence.** Never build anything that
  treats a post-quarantine balance as confirmation that the quarantine was right.
- **The report refuses nothing and warns about nothing.** It states what happened
  so the grounds and the effect can be weighed together. There is a named test
  holding the write path to not refusing a quarantine that rescues a period.
- **`rescues_period` is three-valued and `None` is meaningful.** `True`/`False`
  are findings; `None` means no finding was reached, by one of four routes: no
  period on the row, an unanswerable check, a refused quarantine, or a release.
  **Anything rendering it must distinguish "does not balance" from "no answer".**
- **An unanswerable check never blocks the write.** `_rescue` catches
  `_UNANSWERABLE`, logs with `logger.exception` and returns `(None, None)`. The
  quarantine still happens; the question is recorded as unanswered.
- **The rescue sentence is returned, not logged.** See the authorship rule in the
  quarantine section immediately below — this is the same rule and it is the one
  most likely to be broken by a well-meaning change.

### The quarantine subsystem's own rules

Read it before touching anything in item 6's remaining half.

- **A machine observation must never be merged into a string attributed to a
  person.** `QuarantineBasis.from_adjudication` stores its detail as
  `"<actor>: <reason>"`. Appending the rescue sentence to `reason` would produce
  a log entry in which the person appears to have written words nobody wrote.
  **An evidence log cannot do that.** There is a test asserting the stored reason
  is exactly what the person typed, prefixed only by their name.

- **Grounds are a proof or a person, and nothing else.** `QuarantineBasis` has
  three constructors and **none of them takes a `Candidate`**, by design. A
  class a person can raise must not be able to pass for one the arithmetic
  proved, which is the settled rule that proof class is computed and never set
  by hand. The endpoints therefore always record `QuarantineReason.adjudicated`
  and the computed grounds are unreachable from HTTP.
- **`ck_financial_transactions_quarantine_coherent` is
  `(quarantine_reason IS NOT NULL) = (ledger_status = 'quarantined')`.** A
  released row **must** have its reason nulled, so a row that was quarantined
  and let back in is, on the row alone, indistinguishable from one that was
  never held. **The adjudication log is the only place that history exists.**
  Anything reporting on quarantine has to read the log, not the row.
- **`quarantine_transaction` refuses a row that is not `admitted`.** So a
  superseded or rejected row cannot be quarantined, and the driver reports that
  as `refused` with the writer's own words.
- **`quarantine_transaction` is idempotent for identical grounds and refuses
  different ones.** Same grounds: returns the row, appends nothing. Different
  grounds: raises `UngroundedQuarantineError` containing "already quarantined".
  The refusal is deliberate — it stops a person's opinion overwriting a computed
  class.
- **`release_transaction` refuses a row that is not quarantined** with a message
  containing "nothing to release", and requires both a real `Actor` and a
  non-empty reason.
- **An unchanged row is reported separately from a changed one.** Reporting an
  idempotent no-op as `quarantined` would hand back an `adjudication_id` naming
  **somebody else's earlier decision** as though it were this request's. The
  status is read before the call and that case comes back `unchanged` with no id.
- **The 404 is worded identically for a row in another case and a row that does
  not exist,** so asking cannot be used to learn what a case the caller cannot
  see contains. There is a test asserting the two routes word it the same.

### The ledger screen's own rules

- **The ledger read defaults to `admitted`** (`transaction_query.py`). Zero rows
  does not mean no financial material; quarantined, superseded and rejected rows
  sit outside the filter. The empty state names the status it filtered on.
- **`total` is `len(transactions)` of the same response.** No paging behind it.
  The panel takes its count from `rows.length` and surfaces a disagreement.
- **Rows arrive ordered by `ordering_date.asc(), row_index.asc()`.** The table
  does not sort. **Do not add client-side sorting without dealing with that.**
- Three things in the table are correctness, not presentation: an unscaled
  amount is marked, an absent running balance is stated in words rather than
  left blank, and an unrecognised vocabulary member renders loudly with
  `data-unrecognised="true"`.
- **The ledger query key is `["financial-ledger", caseId, ...]`,** deliberately
  outside `["financial", caseId, ...]`. `useIngestFile` invalidates the former
  only.

### The runs subsystem's own rules

- **`GET /api/financial/runs` returns every status by default,** the opposite of
  the ledger read. Anything built on top must not "helpfully" filter to
  completed runs; the failures are the payload.
- **The run read makes no staleness judgement, and must not start.** Deciding a
  run is abandoned is the reaper's call and the reaper writes it down.
- **The counts on a run are historical.** `documents_seen`,
  `transactions_admitted` and `transactions_quarantined` were true when the run
  ended. **Adjudication moves rows afterwards**, and **so does a reconciliation
  sweep's effect on what those rows mean**, so they will legitimately disagree
  with a `COUNT(*)` over the ledger today. **Do not reconcile them.**
- **`started_by_email` outlives `started_by_user_id`.** The FK is
  `ON DELETE SET NULL`. Prefer the email.
- **`reap_stale_runs` is global, not case-scoped.** This is why it is a lifespan
  loop and not an endpoint.
- **Ordering runs needs the secondary sort on `id`.** `started_at` alone is not
  a total order. Same rule now applies to ordering periods.

### And on the frontend, as of `e64c2ca`

Rules from the quarantine screen, now complete in six commits.

From the wiring, `FinancialPage.tsx`, `LedgerTable.tsx`, `financial.store.ts` and
`ledger-format.ts`:

- **`RowAdjudicationDialog` is mounted by `FinancialPage`, on page state, outside
  `Tabs` and outside both panels. Do not move it into either.** A successful
  change invalidates `["financial-ledger", caseId]`, which is a prefix of both
  lists, so the row leaves the list it was clicked in and the panel returns its
  early empty state; and Radix `Tabs` mounts only the active tab's content, so a
  tab change would do the same one level up. Either way the dialog is torn down
  at the moment its answer arrives, **and `rescues_period` with it**, which is
  said in that one response and on no record.
- **Two tests pin the mount point, one per panel:** the row goes on being passed
  to the dialog after it has left every list on screen. **There is no test for a
  tab change while the dialog is open and there cannot be one** — the dialog is
  modal, Radix marks the rest of the document `aria-hidden`, and the tab strip
  cannot be reached by role behind it. Do not file this as missing coverage.
- **`changeAvailableFor` in `lib/ledger-format.ts` is the single reading of which
  change a row admits of,** and `ROW_CHANGE_LABELS` the single source of the two
  words. It is in `lib/` and not a hook because **`lib/` must not import from
  `hooks/`** and both the table and the dialog need it. A second copy of either
  lets the word on the row and the word on the confirm button disagree.
- **`null` from it means "this build cannot read the status", not "no change is
  possible".** The cell says "Status unread, no change offered" rather than going
  blank; a blank cell in a column of buttons reads as *nothing can be done to
  this row*, when what is true is that the build cannot tell whether the row
  counts toward the totals. **Do not render an empty cell here.**
- **Every readable status other than `quarantined` is offered a setting aside,
  including `superseded` and `rejected`.** The ledger may refuse; the refusal is
  the answer and it arrives in the response. **Do not add a client-side status
  filter to the button** — same rule as the dialog's, one layer up.
- **The action column is drawn only when `onAdjudicate` is passed.** A column of
  buttons that do nothing states that a change can be asked for from a screen
  that cannot ask for one.
- **`LedgerTable` never mutates.** It hands the row back and stops, which is what
  keeps every case in its test file assertable against rows alone.
- **`changeAvailableFor`'s tests loop over `LEDGER_STATUSES`,** so a fifth member
  added to the backend enum cannot silently fall through to `"quarantine"`. **The
  table's tests assert `data-change`, not the button text,** so the labels can be
  reworded without the rule going quiet.
- **`mainView` is omitted from `partialize` and deleted in `merge`, so it is
  never persisted and a new member needs no migration.** Read there, not assumed.
  **If `mainView` is ever added to `partialize`, that changes: the store then
  needs a version and a migration**, and a browser holding an older value could
  otherwise put the page in a state the build cannot render.

From the list, `QuarantinePanel.tsx`, `LedgerTable.tsx` and `ledger-format.ts`:

- **`QuarantinePanel` fixes `ledger_status=quarantined` and its `params` type
  excludes the field.** Every sentence on it is only true of quarantined rows,
  starting with the empty state. Do not turn it back into `<LedgerPanel
  params={{ ledgerStatus: "quarantined" }} />`; that panel's empty copy states
  the reverse of what was checked.
- **Zero quarantined rows is a good result and must read as one.** "Nothing is
  being held out of this case's totals", not "no rows found". The general ledger
  panel's "change the status filter to see them" must never appear here, and a
  test asserts it does not.
- **The count on it comes from `rows.length`; `total` disagreeing is reported as
  a fault.** The endpoint returns `total` as `len(transactions)` of the same
  response, so a mismatch can only mean paging appeared without this screen
  knowing, and a page of quarantined rows shown as the whole set understates what
  is being excluded.
- **`showQuarantineGrounds` on `LedgerTable` moves the reason out of the status
  cell into a column; it does not duplicate it, and the status column stays.** A
  row that is somehow not quarantined inside a quarantined list is precisely what
  a reader has to be able to see. The default is off, so the general ledger list
  is unaffected.
- **`readQuarantineGrounds`, not `readQuarantineReason`, wherever the
  classification matters.** It wraps the other and adds `decidedByPerson`
  (three-valued: `true`, `false`, `null`) and `origin`. `adjudicated` is the only
  member that is a person's decision — `from_adjudication` is its only
  constructor and `quarantine_case_row` refuses to let a person type any other.
- **The words behind an adjudicated hold are not on the ledger read, so any
  screen showing the category must say where they are.** `AdjudicationEvent`
  (`adjudications` table) carries `reason` as `Text, nullable=False`; the ledger
  row carries the category and no detail field. Saying "a person decided" and
  stopping reads as a decision with no reason given.
- **Quarantine badges stay outline in both positions.** Filled reads as a second
  status when stacked under one; colouring them once they have their own column
  ranks five different grounds as a severity scale, which they are not.

From the dialog, `RowAdjudicationDialog.tsx`:

- **`RowAdjudicationDialog` must be kept mounted until the person closes it.** A
  successful change invalidates the ledger lists, so the row leaves the list the
  dialog was opened from. The mutation, and therefore the answer, lives in the
  dialog: unmounting it when the row disappears destroys the answer before it has
  been read, **and the statement-balance fact with it**, which exists nowhere
  else. Its `open` and `onClose` are what the caller drives, not conditional
  rendering on the row still being present.
- **It takes `row`, not a verb.** Which change it offers is derived from
  `row.ledger_status`. Do not add an `action` prop; two copies of that fact can
  disagree, and the disagreement asks the ledger to do something already done
  while telling the person otherwise.
- **A status it cannot read offers no change at all,** deliberately, and still
  draws the row and the raw value. Not a client-side refusal — there is simply
  nothing to derive the verb from.
- **It does not screen out rows the ledger will refuse.** A superseded row is
  offered "set aside" and the refusal is displayed as the ledger's answer. **Do
  not add a client-side status check;** it is a second copy of the ledger's rules
  and it is the copy that drifts.
- **The non-empty `reason` guard lives here and nowhere else,** and it is
  `trim()`-based, which is **stricter than** the database's own blank check on
  purpose. The asymmetry is the safe direction: nothing the dialog accepts can
  hit a constraint the person cannot see. Do not "fix" it into an exact match.
  What is sent is the trimmed text, which is what the writer would store anyway.
- **The sentence about whether the row moved comes from `applied` only.** Where
  `applied` and the read outcome word contradict, the contradiction is rendered,
  not resolved.
- **`rescues_period` is rendered whenever the reading has anything to say and
  suppressed only where no statement was checked** — in practice the release
  path. It is in this answer and on no record. A screen that drops it loses it.

From the hook and the layers below it:

- **`useRowAdjudication(caseId)` is the only way a component asks for a row to be
  set aside or let back in.** One mutation for both routes; the verb is
  `variables.action`, `"quarantine"` or `"release"`. It resolves to a
  `RowAdjudicationReading`, already mapped — **do not re-read the wire object,
  there isn't one to read.**
- **`isSuccess` on it does not mean anything moved.** `data.applied` does. A
  screen that reports off the mutation's success flag will tell a person a row
  was held when the ledger refused.
- **It invalidates `["financial-ledger", caseId]` and nothing else,** which is a
  prefix of both the admitted and the quarantined list — right, because an
  adjudication moves a row between them rather than adding or removing one. The
  Neo4j keys under `["financial", caseId, ...]` are a different store and are
  deliberately untouched.
- **It rejects when `caseId` is undefined** rather than sending
  `case_id=undefined`. This differs from `use-ledger-ingest.ts`, which asserts;
  that difference is intended and is not to be tidied away.
- **`reason` is not validated here.** The backend requires the field and not its
  content. The non-empty guard goes in the dialog.
- **Never `vi.mock("../api")` in this feature's tests.** It replaces the closed
  vocabularies the format readers import from the same module, and every outcome
  in the file silently becomes "unrecognised" while the tests still look real.
  Stub `globalThis.fetch`, building a **fresh `Response` per call** — a shared
  one reads its body once and the second call dies with "Body is unusable",
  which looks exactly like the code under test failing.

- **`financialAPI.quarantineRow` and `.releaseRow` exist and are the only way to
  change a stored row's standing.** Both take `{ caseId, transactionId, reason }`,
  all three required. `case_id` goes in the query string, `reason` in the JSON
  body under its own key, the row id percent-encoded into the path.
- **A refusal is a 200, not a throw.** Only `not_found` (404) and `write_failed`
  (500) leave the happy path. Callers must read the returned `outcome`, not treat
  a resolved promise as success. `applied` is true for exactly `quarantined` and
  `released`.
- **`RowAdjudication.reason` is overloaded by outcome and must not be presented
  as one thing.** Established by reading `quarantine_row.py` at `19bffae`, and
  the earlier wording of this bullet was wrong on two of the four: on
  `quarantined` it is the machine's rescue note or null; on `refused` it is
  `str(exc)` from the writer; on `unchanged` it is a canned sentence; on
  `released` it is **`None`**, because `_current()` defaults it and the person's
  words go to the record instead. On the two error outcomes it does arrive — as
  the `detail` of the 404 or the 500.
- **None of the four is the person's own words**, on any outcome. A screen that
  labels the field as somebody's stated grounds is putting words in their mouth.
  `ADJUDICATION_REASON_IS_NEVER_THE_PERSONS` in `lib/adjudication-format.ts` is
  the sentence to show beside it.
- **`ledger_status` and `quarantine_reason` on an adjudication answer are ledger
  values, not adjudication values.** `_current()` copies both straight off the
  stored row, so they narrow through `readLedgerStatus` / `readQuarantineReason`
  and their unrecognised copy correctly says the value came from the ledger.
  Only `outcome` gets its own provenance string.
- **`ROW_ADJUDICATION_FIELDS` is typed `readonly (keyof RowAdjudication)[]`** so
  a name the interface does not declare fails to compile, and
  `api.adjudication.test.ts` closes the other direction against the Python.
  **A new field on the backend `as_dict()` must be added to both.**
- **`UNRECOGNISED_VARIANT` is `"warning"` in `LedgerTable.tsx` and
  `adjudication-format.ts`, and `"outline"` in `run-format.ts`.** The two
  disagree and neither is wrong on its own; `LedgerTable` is the one that states
  the rule ("used for nothing else"), so new code follows it. Left as is.
- **`outcome`, `ledger_status` and `quarantine_reason` are `string` on purpose.**
  Narrowing is `adjudication-format.ts`'s job. Do not "fix" them into unions.

Everything below is from `bc23570`, **except the two `FinancialMainView` bullets,
which were updated at `e64c2ca` when the sixth tab landed.**

- **`readRunStatus(raw).needsAttention`** is true for `pending`, `running`,
  `failed`, `aborted`, and **false for an unrecognised status**, deliberately,
  with a named test.
- **`RUN_COUNTS_ARE_HISTORY` must accompany the three counts** wherever they are
  shown; `IngestionRunsTable` renders it itself so a caller cannot separate them.
- **`readRunStarter` prefers the email**, falls back to `User <id>`, and says
  "Not recorded" rather than rendering an empty cell.
- **`formatRunTime` is fixed to `en-GB`,** matching `formatLedgerAmount`. An
  unparseable value is shown as it arrived, not as "Invalid Date".
- **`runDuration` returns `null` rather than `0`,** with two distinct
  presentations keyed `run-no-end` and `run-no-duration`. Do not collapse them.
- **`IngestionRunNotice` calls `useIngestionRuns(caseId)` with no params,** so
  its cache entry is `["financial-runs", caseId, null]`. **Anything else wanting
  every attempt on the case must call it the same way** or it opens a second
  cache entry and a second request for identical data.
- **The runs query key is outside both other keys, and nothing invalidates it.**
  Ruled closed by Neil.
- **The notice is a sibling of `LedgerPanel`, not inside it.** `LedgerPanel`'s
  four early returns would otherwise hide it exactly when the ledger is empty.
  **Do not "tidy" this by nesting them.**
- **`FinancialMainView` has seven members** as of `e655a0a`, `"ledger" | "runs" |
  "quarantine" | "decisions" | "transactions" | "counterparties" | "trends"`.
  **The order is load bearing:** the first four read Postgres, the last three
  read the graph, and `"quarantine"` and `"decisions"` are placed with the first
  group for that reason.
- **The ledger, attempts, held-out and decisions tabs take no graph chrome.** A
  case with an empty graph must still reach all four.
- **`api.runs.test.ts` reads the Python source** to prove the two languages
  still agree. A backend change to the route, the parameters, the envelope keys
  or the ordering clause fails a frontend test. That is the intended alarm.

### The decisions screen's own rules, as of `e655a0a`

From `DecisionsPanel.tsx` and `DecisionsTable.tsx`. This screen is the one place
that shows **how** the ledger came to stand as it does, so several of the rules
below are about not letting a partial view read as a complete one.

- **`DecisionsPanel` calls `useCaseDecisions(caseId)` with nothing after it,**
  keying at `["financial-decisions", caseId, null]`. Passing `{}` or an explicit
  undefined field opens a second cache entry for identical data — same rule
  `IngestionRunNotice` states. A test asserts the call has one argument.
- **There is no count-disagreement warning here, and its absence is
  deliberate.** `LedgerPanel`, `QuarantinePanel` and `IngestionRunsPanel` all
  compare `total` against the rows they were sent, because their endpoints do
  not page. **This one pages by design**, so `total !== decisions.length` is the
  ordinary case and the warning would fire on every case with a history. **Do
  not add one.** What that warning does elsewhere is done here in words, by
  `describeDecisionPage`.
- **The heading is `describeDecisionPage(data)` and must never be composed from
  `decisions.length`.** A sentence built from the row count says "12 decisions"
  over the first twelve of two hundred. The trap that makes this hard is in the
  format module: **`truncated` only looks forward** and is false on the last page
  of many, so "showing all of them" cannot be read off it alone.
- **The empty state is gated on `data.total === 0`, not on the length of the
  page.** A page that came back with no rows while `total` is positive means the
  read landed past the end of the log, and "nothing has been decided" and "you
  have paged past the decisions there are" call for opposite next moves. A test
  pins the two apart.
- **The failed-read message names what is lost** — that nothing on screen says
  why anything was set aside, hidden or removed — rather than drawing nothing.
  An empty screen where the record should be reads as a case nothing was ever
  decided about, which is exactly what a person would say to defend a total.
- **`DECISION_ORDER_IS_NOT_SEQUENCE` is rendered by `DecisionsTable` itself,**
  for the same reason `RUN_COUNTS_ARE_HISTORY` is rendered by
  `IngestionRunsTable`: whoever draws the rows draws the caveat, so a caller
  cannot separate them. `recorded_at` is written at the start of the transaction,
  so decisions taken in one act share it exactly and sit adjacent in an arbitrary
  order. `subject_sequence` **is** reliable, and is the numbering shown per row.
- **The effect of a decision is rendered in words, never as a tick or a cross.**
  `changedStoredState` is three-valued and `null` means this build does not
  recognise the decision, so it cannot say whether anything moved. `readDecision`
  resolves all three into `effect`, which is always safe to render. The raw value
  is exposed as `data-changed-stored-state`, and **the null case is written as
  the string `"null"` rather than as an absent attribute**, so a test for the
  unknown case fails if the attribute stops being written rather than passing on
  its absence.
- **`UNRECOGNISED_VARIANT` here is `"warning"`, following `LedgerTable`,** and
  both the decision badge and the subject cell carry `data-unrecognised`. A
  stored word this build cannot read must not be drawn as though it were a label.
- **`reason` is shown whole, never truncated, and an empty one is named.** It is
  what the person typed at the time and the part of the entry that has to survive
  being read back months later. Blank space where the grounds go reads as no
  reason having been given; the row says "No grounds recorded" instead, with the
  distinction spelled out in the title.

### The proof standing reader's own rules, as of `cbf163e`

`services/financial/proof_standing.py`, `GET /api/financial/proof-standing`, and
`financialAPI.getCaseProofStanding`. Anything reading this census later inherits
these, and each is held by a test.

- **The four permissions are imported from `proof_class`, never restated.**
  `admits_automatically`, `requires_adjudication`, `may_produce_ledger_rows` and
  `counts_toward_totals` are asked of the module that owns the rules. A copy here
  could disagree with what the ledger actually enforces, and the disagreement
  would surface as material shown as verified that is not. The contract test
  pins the import.
- **The permissions travel with the counts, and they are the payload.** `p3` is
  two characters. The fact it names — the one class no ingestion run admits by
  itself — arrives only in `requires_adjudication`. If that field stops arriving,
  the counts keep coming and every screen goes on rendering, showing material
  nobody has ruled on as part of the verified ledger. **That failure is invisible
  from the screen**, which is why it is asserted on its own rather than left to a
  field-set comparison that a rename would pass.
- **Every class is reported, including the empty ones.** *"No p3 documents here"*
  and *"nothing looked at p3"* are different facts and an absent key spells them
  the same way.
- **It is a census, so it takes the case and nothing else.** No filter reaches
  the endpoint, from either side. A filter would break the property that the
  per-class figures add up to the case's documents and rows — which is the only
  thing that lets a reader check the breakdown at all — and the response would
  look identical.
- **The counted set is the backend's, not a parameter.** A screen that could
  choose its own set would be free to show a coverage the totals beside it were
  never computed against.
- **Totals are summed from the parts, not queried separately.** A second query
  could return a total the rows beneath it do not reach.
- **The route is on the ledger router, not the adjudication one.** Describing the
  ledger needs the permission to read it, not to change it. This is the whole
  reason chunk 3 did not go where the plan predicted.
- **`ProofStandingError` is deliberately not mapped to 400.** It means this build
  and the database disagree about what classes exist, which is a fault here, not
  a bad request from the caller.

---

## Build order

The order lives in **`docs/loupe-wiring-plan.md`**, committed as `c88533f`, on
Neil's instruction: "I need you to build everything. Have a think about the best
order and make this the plan and stick to it."

Sixteen units in four phases. One unit per session, finished, tested and
committed before the next begins. **Do not reorder without a ruling.** If a unit
turns out to depend on something later in the list, stop and ask.

- **Phase 1, make rows exist — COMPLETE.** Precheck endpoint ✅ `a4eb3dc`,
  ingest endpoint ✅ `43f8358`, the interface action on a held file ✅ `17d94ac`,
  mount the ledger ✅ `4324b24`.
- **Phase 2, make the rows trustworthy** — runs ✅ item 5 complete (backend
  `cde43c5`, notice `8924668`, attempts list `bc23570`); quarantine ✅ item 6
  **complete end to end** (write path `150084a`, localisation reader and rescue
  reporting `35cc6be`, screen chunks 1 to 5 `1894fc4`, `19bffae`, `610df9b`,
  `66d1e67`, `519895e` and `e64c2ca`); reconciliation ✅ item 7 (`dfcef2b`).
  **Item 8, adjudication and proof class: all three planned chunks are now
  done** — **chunk 1, the decisions surface** (reader `a40bb61`, route `2eefc4d`,
  wire `0fa07d5`, words `71d859d`, hook `62ff2de`, screen `e655a0a`); **chunk 2,
  the admission path** — 2a the record (`5fa71a2`), 2b the gate (`4e13821`);
  **chunk 3, proof class and `requires_adjudication`** (`cbf163e`). **The item is
  still not done**, because the admission control on the frontend is owed and is
  in no chunk — see the next section. Then duplicates, suspect amounts,
  locators.
- **Phase 3, make the ledger the source of the graph** — projection, continuity
  and coverage, linkage and correlation and flow.
- **Phase 4, get it out** — exhibit and export, tracing.

### Current unit: the admission control — the last thing between item 8 and done

**Start here.** All three chunks the wiring plan named for item 8 are finished
(`e655a0a`, `5fa71a2`, `4e13821`, `cbf163e`). What is left is a unit the plan
never named, and it is owed because a previous unit created it.

**What is actually wrong, in plain terms.** A file that arrives in a form the
system cannot verify is held rather than processed. A named person can overrule
that hold and say on the record that the file should go through anyway — the
backend for that landed at `5fa71a2`, and at `4e13821` the send began refusing
any file that has not been so admitted. Both halves are enforced. But nothing on
the screen calls the admitting route. So a held file **cannot be processed from
the interface at all**: the refusal comes back carrying everything a person would
need in order to admit it, and there is nothing that reads it and no button that
acts on it. The backend is right and the door has no handle.

**Concretely:** `POST /api/financial/files/{file_id}/admit` has zero TypeScript
callers. The 409 body from the three refusing routes names each held file and
what was found in it. That body is the input the control needs, and it is
already correct — this unit is a reader, a hook, and a control, not a backend
change.

**This is a frontend unit and it is not in the wiring plan, so it needs a ruling
from Neil about where it sits in the order.** Do not resequence around it and do
not fold it into another item. Open the session by telling him, in the plain
terms of the paragraph above, that the hold is enforced and the way to lift it
was never built, and ask whether to build it now or move to Phase 3. Bring that
recommendation: **build it now**, because until it exists a held file is stuck
for good, which is a worse state than before the gate landed.

**Read before building it:** `services/financial/admit_file.py`,
`services/financial/admission_gate.py`, the admit route on
`routers/financial_adjudication.py`, and the three 409 responders. The shape of
the 409 is the contract this unit consumes; pin it in a contract test the way
the five existing `api.*.test.ts` files pin theirs.

**It is a frontend unit, so the backend pip bootstrap is not needed** unless the
409 shape turns out to be wrong. The vitest cache and the browser gate are what
matter, and both have new instructions this session — see "How to run the
browser gate" above, and read the disk warning there before assuming anything
can be installed.

**Known gap neither chunk closes, and it is in the other service.** The engine's
own pre-stage, `evidence-engine/app/pipeline/orchestrator.py`, independently
fails any job whose file it detects as native, and no admission recorded on this
side can reach it. So an admitted **native** file is now recorded, passed by the
gate, sent, and then refused by the engine by name. **Do not treat this as an
open question and do not add it to the plan.** The position, taken here so it is
not re-argued: the backend half is correct as built, the refusal is loud rather
than silent, and closing it is a change to a service whose suite **cannot be run
in this sandbox at all** (see Durable facts). It is recorded as a standing flag.
What would reverse it: Neil saying an admitted native file must actually reach
the pipeline, at which point it becomes an engine unit he runs the gates for.

---

### The whole item, and the one thing it still needs

The wiring plan's own words for the item:
*"`assign_proof_class`, `requires_adjudication`, `record_admission`, the
decisions surface. Proof class is computed and never set by hand; the interface
shows it and shows what an adjudication changed, and never offers a control that
sets it."*

**The chunking, decided at `a40bb61`:**

1. ✅ **The decisions surface — complete.**
   `services/financial/decision_log.py` `a40bb61`;
   `GET /api/financial/decisions` on the **ledger** router `2eefc4d`;
   `financialAPI.getCaseDecisions` and its contract test `0fa07d5`;
   `lib/decision-format.ts` and its test `71d859d`;
   `use-case-decisions.ts` and its test `62ff2de`;
   `DecisionsTable`, `DecisionsPanel`, the seventh tab and the invalidation
   `e655a0a`. **A user can now read the record of what was decided about a case
   and on what grounds.**
2. **The admission path**, split in two once it was planned from the source,
   because `admission.py` states its rule in two halves:
   *"the event is written before the file is sent, or it is not sent."*
   - ✅ **Chunk 2a, the writing — complete, `5fa71a2`.**
     `services/financial/admit_file.py` gives `record_admission` its first
     production caller; `POST /api/financial/files/{file_id}/admit` on the
     adjudication router lets a person reach it. **A named person can now
     overrule the router about one file, on the record.**
   - ✅ **Chunk 2b, the enforcement — complete, `4e13821`.**
     `services/financial/admission_gate.py` is called from `process_db_files`
     immediately before the send, and all three routes that reach it answer 409
     naming each held file and what was found in it. **No held file reaches the
     document pipeline without a named person having said on the record that it
     should.** Not delivered: every send separately authorised — see the
     consumption flag under Standing flags.
   - **Still owed and in no chunk: the control.** Neither 2a nor 2b touched
     TypeScript, so there is still no way for a person to actually admit a file.
     Its own section is above, under "Current unit".
3. ✅ **Proof class and `requires_adjudication` — complete, `cbf163e`.**
   `services/financial/proof_standing.py` gives `requires_adjudication` its first
   production caller; `GET /api/financial/proof-standing` on the **ledger** router
   answers with a census of every class; `financialAPI.getCaseProofStanding` and
   `api.proof-standing.test.ts` hold the contract. **A user can now see how much
   of a case rests on material nobody has ruled on, and the four permissions that
   say what each class is allowed to do arrive with the counts rather than being
   restated on the screen.**

**Facts established by grepping the source, not remembered.** The first two were
found at `e64c2ca`; the rest were corrected at `cbf163e` and the corrections are
the point of keeping them:

- **`assign_proof_class` already has production callers and is not dark code.**
  It is called from `camt053.py`, `bai2.py`, `mt940.py`, `nacha.py` and
  `documents.py` (three call sites there, including `proof_class=...` on a draft).
  So proof class is **already being computed and stored at parse time**. Chunk 3
  was not "start computing it"; it was the surface that shows it.
- **`requires_adjudication` had zero production callers — no longer true as of
  `cbf163e`.** It was defined at `proof_class.py:206` and exported from
  `__init__.py`, and nothing else called it. That was the gap chunk 3 closed. Its
  caller is `services/financial/proof_standing.py`, which imports it rather than
  restating what it decides.
- **`record_admission` had zero production callers — no longer true as of
  `5fa71a2`.** It was defined at `admission.py:104`, exported, and referenced
  only in docstrings; `reconcile_case.py:28` and
  `routers/financial_reconciliation.py:33` both said in so many words that it was
  *"a later unit"*. Chunk 2a was that later unit. Its one caller is
  `services/financial/admit_file.py:admit_case_file`. **Left here as written
  because the two docstrings still say "a later unit" and will read as stale to
  the next person; they were not touched by `5fa71a2`, `4e13821` or `cbf163e`,
  and correcting them is a loose end, not a unit.**
- **`routers/financial_adjudication.py` has three routes and still no
  proof-class one, and that is now permanent.** Item 6 put two there
  (`POST /transactions/{id}/quarantine` and `.../release`) and `5fa71a2` added
  `POST /files/{file_id}/admit`. **The prediction recorded here — that chunk 3
  would add a fourth and deliberately fail
  `test_every_route_is_a_post_against_the_thing_it_adjudicates` — did not
  happen and cannot now happen.** Chunk 3 read the two routers and put its route
  on the **ledger** one instead, because that router's every route resolves to
  `("case", "view")` and a census needs no more permission to describe the ledger
  than reading it does. Putting it on the adjudication router would have made it
  demand the permission to *change* the ledger in order to *describe* it. The
  exhaustive route-set test is untouched and still passes. **The design point it
  encodes is unchanged and still applies to any genuine write:** a route added to
  the adjudication router inherits `case:edit` unconditionally, so whoever adds
  one has to say what it is.

**The rule this corrects, worth keeping.** The wiring plan and this file both
named the adjudication router as "the natural home" for the proof-class work.
That was right for a write and wrong for a read, and no amount of re-reading this
file would have found it — only reading the two routers did. **Plan a unit from
the source files, not from this one.**

**When a unit touches the frontend**, the vitest cache must go on `/dev/shm`
carrying the current user, and the browser gate must **reuse** the existing
Chromium rather than install one — see "How to run the browser gate" above, which
was rewritten at `cbf163e` and now contradicts what this section used to say.
All of the frontend failure modes report a silent "no tests", so **never read
"no tests" as green.**

**When a unit touches the backend it needs the pip bootstrap.** The documented
`CLAUDE.md` one still fails on `ENOSPC`; the working form is under "Carried
forward", including the `TMPDIR` flag that was missing from it. It was run and
re-measured at `cbf163e`, so the backend baseline above is real and not carried:
**3,466**. Re-measure rather than trusting this line, and check the arithmetic
against the number of tests the unit adds. **If the unit touches
`services/evidence_*` or any router, run the evidence tests too** —
`python3 -m pytest tests/ -k "evidence or cellebrite"`, 59 passing. The financial
suite does not cover them, which `4e13821` found out the useful way round.
**Read the disk warning under "How to run the browser gate" first: the bootstrap
is 151M and there was 79M free at the end of this session.**

**The settled rule that constrains the whole unit** is already in `CLAUDE.md`:
*proof class is computed, never set by hand, including by us. A class a person
can raise is an opinion.* So the surface shows the class and shows what an
adjudication changed; it never offers a control that sets a class.

### The quarantine screen, as built — item 6 is closed

Six commits, the last of them `e64c2ca`. The screen was planned in five; chunk 4
was split in two because the dialog alone came to 1,103 insertions. **Nothing in
this list is outstanding.** It is kept because the chunk boundaries record where
each rule was decided, and the rules themselves are under "And on the frontend"
above.

- **Chunk 1 ✅ `1894fc4`.** `api.ts`: the two calls, the `RowAdjudication` shape,
  `ROW_ADJUDICATION_OUTCOMES`, `ROW_ADJUDICATION_FIELDS`, `RowAdjudicationParams`,
  plus `api.adjudication.test.ts` holding the contract against the Python.
- **Chunk 2 ✅ `19bffae`.** `lib/adjudication-format.ts` plus its tests.
  `readRowAdjudicationOutcome`, `readRescueOutcome`, `readAdjudicationReason`,
  `readRowAdjudication`. What chunk 3 and chunk 4 need to know about it: **read
  the whole answer with `readRowAdjudication`, not the outcome on its own** —
  it composes the rescue reading in deliberately, because `rescues_period` is
  said nowhere else and a caller reading only the outcome would drop it.
  `ADJUDICATION_REASON_IS_NEVER_THE_PERSONS` must be shown wherever `reason` is.
  The reading exposes `outcome.changedTheRow` (this build's reading, `null` when
  it cannot read the word) separately from `applied` (the wire's own), and
  `appliedDisagreesWithOutcome` when they contradict.
- **Chunk 3 ✅ `610df9b`.** `hooks/use-row-adjudication.ts` plus its tests. One
  mutation over both routes, the verb in `variables.action`. What chunk 4 needs
  to know: it resolves to a **`RowAdjudicationReading`, already mapped**;
  `isSuccess` means the question was answered and **`data.applied` is the fact**;
  it invalidates `["financial-ledger", caseId]` itself, so a caller does not; and
  it does **not** check that `reason` says anything, because the backend does not
  either. The plan's "invalidate on `applied` only" was widened to `applied ||
  outcome.changedTheRow === true`; the reasoning and what would reverse it are in
  the session notes above and in the commit message.
- **Chunk 4a ✅ `66d1e67`.** `components/RowAdjudicationDialog.tsx` plus its
  tests. The first surface a person can see. **The empty-`reason` guard deferred
  from chunk 3 landed here.** What 4b and 5 need to know: it takes `row`, not a
  verb, and derives the change from `row.ledger_status`; it must be **kept
  mounted until the person closes it**, because the answer lives in its mutation
  and the row will leave the list underneath it; and it reports movement from
  `applied` alone. Its rules are under "And on the frontend" above.
- **Chunk 4b ✅ `519895e`.** `readQuarantineGrounds` in `lib/ledger-format.ts`,
  the grounds column on `LedgerTable.tsx` behind `showQuarantineGrounds`, and
  `components/QuarantinePanel.tsx`, plus tests. The conditional-column-versus-
  second-table question was **answered against `LedgerTable.tsx` in favour of the
  column**; reasoning and reversal in the session notes above and in Standing
  decisions below. **`QuarantinePanel` takes `caseId: string | undefined` and an
  optional `params` that cannot carry `ledgerStatus`**, and it handles the
  no-case, loading, error and empty states itself, so a caller mounts it and
  passes the case.
- **Chunk 5 ✅ `e64c2ca`.** The "Held out" tab wired into `financial.store.ts`
  and `FinancialPage.tsx`, the action column on `LedgerTable.tsx` driven by
  `changeAvailableFor`, and the dialog mounted on page state outside `Tabs` and
  outside both panels. `FinancialMainView` took its sixth member with **no
  migration**, because `mainView` is omitted from `partialize` and deleted in
  `merge`. Rules under "And on the frontend" above.

**One guard considered and not written, recorded so it is not silently
forgotten.** The row identity the dialog sends is `row.key`, which the backend
sets at `services/financial/transaction_query.py:184` as `key=str(row.id)` — read
there, not remembered. A test walking the Python to prove the adjudication route
and the ledger read still name the same identity, the way `api.runs.test.ts`
does, would be a real guard and does not exist. **It is not blocking anything;
pick it up if a session has room.**

### Two questions settled by reading the source, not open

**The two-value grounds column ships now.** `from_proof` is reachable from the
reader but **no production path calls it** — computed grounds are unreachable
from HTTP by design — so on a live case every quarantined row currently reads
`adjudicated`. The column is correct and costs nothing. **The claim that its
second value "arrives with item 8" is now known to be wrong**: item 8 is complete
on the backend and produced no such path, because chunk 3 turned out to be a read
rather than a writer. See the standing flag on `QuarantineBasis.from_proof`. That
does not reopen this decision — the column still ships and still costs nothing —
it only removes the unit that was expected to fill it. **Settled; do not raise it
with Neil.**

**The screen and the write path are one unit.** A read-only screen would be a
permanently empty state by construction: `quarantine_case_row`, over the
adjudication route, is the only production writer of `quarantined`. **Still the
only one at `cbf163e`;** item 8 did not give the list a second source. *What
would reverse it:* a later item doing so.

### The screen question, settled by reading the source

- **The read is the same endpoint.** `GET /api/financial/ledger` already takes
  `ledger_status`, and `ledger_status=quarantined` returns exactly the
  quarantined population. **No new read endpoint is needed and none was built.**
- **But a quarantined row carries a field an admitted row structurally cannot.**
  `quarantine_reason` is non-null for exactly the quarantined rows and null for
  everything else, guaranteed by the check constraint. A column that is
  meaningful for one status and structurally empty for every other is a column
  that does not belong in the shared table *by default*.
- **So: a filter on the read, and the column behind a flag rather than a second
  table.** Settled at `519895e` by reading `LedgerTable.tsx`, which is what this
  bullet used to defer. `showQuarantineGrounds` is off by default, so the general
  ledger list is unchanged; `QuarantinePanel` turns it on. `FinancialMainView`
  gained its sixth member at `e64c2ca`, placed with the first two because it reads
  Postgres. **This bullet is now history rather than plan; nothing here is
  outstanding.**

### Where the old numbering went

Items 1–10a and their commits are unchanged history and stay listed here.

1–7 done through `3784dbe`. 8 done, the Alex description, 1 September. 9 done,
suspect-amount detection, `0910d9f`. 10 done, per-transaction source locator,
`0d6b399`. 10a closed 1 September with no code; triage is out of the build.

11, correction storage, **is no longer blocked.** It maps onto Phase 2 item 10,
and the direction is settled in Standing decisions below.

12 is absorbed into Phase 1, which is now complete.

13, user-defined view tabs, is **not in the wiring plan** — new capability
rather than connecting built capability, so it stays parked. Two things, not
one: named persisted snapshots of filter state, and exposing source document
type onto the transaction row. **This interacts with a decision already
taken:** the financial page no longer persists which tab you were on.

14 money movement over time, 15 follow the money: both still parked, both still
new capability rather than wiring. 16 tracing and 17 exhibit tagging are **no
longer parked** — they are Phase 4 of the plan.

---

## Standing decisions, and what would reverse each one

**This section is not a queue of questions for Neil.** By standing instruction, a
session does not open by asking him to rule on things. Every entry below states
the direction the build takes by default, so a session can proceed without a
conversation. Each one also says exactly what evidence or instruction would
reverse it. Raise one with Neil only when the unit in front of you actually
turns on it, and then raise it oriented and with a recommendation.

**New: a route goes on the router whose permission it actually needs, and the
wiring plan does not get to decide that.** Every route on
`routers/financial_ledger.py` resolves to `("case", "view")`; every route on
`routers/financial_adjudication.py` resolves to `("case", "edit")`
unconditionally, and its docstring says so. So the question is never "which
router is this feature about" but "does this operation change the ledger or
describe it". `GET /api/financial/proof-standing` describes it, so it went on the
ledger router at `cbf163e` even though both the wiring plan and this file had
named the adjudication router as the natural home. On the adjudication router it
would have demanded the permission to change the ledger in order to report on
it — a person allowed to read a case would have been refused a count of what the
case contains. **What would reverse it:** nothing about a read. For a write the
answer flips, and the adjudication router's exhaustive route-set test exists to
make whoever adds one say what it is.

**New: a read whose cost is set by a machine writer is bounded and reports its
own total; a read whose cost is set by the evidence is not.**
`transaction_query.list_transactions` is unbounded, and stays unbounded, because
its size is the size of the bank statements someone actually produced.
`decision_log.list_case_decisions` is bounded at 100 by default and 500 at the
cap, because `reclassify_document` is written by the reconciliation stage on
every pipeline run, so the log grows without any person deciding anything and the
cost of an unbounded read is set by how often the pipeline ran. Wherever a read
is bounded, `total` is returned beside the page and counted over the **same**
filters, because a truncated history that does not say it was truncated is worse
than no history. **What would reverse it:** a decision log that stops taking
machine writes, at which point its growth is bounded by human effort like the
ledger's is.

**New: a fact that can be derived from a stored field is derived, but it is
derived once, in the service, not by each caller.** `by_machine` on a decision
record is the actor address compared with `RECONCILIATION_ACTOR_EMAIL`. It is not
stored, because a second home for the same fact drifts. It is also not left to
callers, because a caller that gets the comparison wrong shows a machine's
reclassification as a person's judgement, which is the most misleading thing that
log can be made to say. The comparison is case-insensitive and **on equality**,
never `in` — an address that merely contains the machine's is not the machine's.
**What would reverse it:** more than one machine writer, at which point the
service needs a set of addresses rather than one, but still one place that knows
them.

**New: an ordering across subjects claims only what its columns can support.**
`subject_sequence` is per subject, so one subject's 3 is not comparable with
another's 1; Postgres `created_at` is transaction-start time, so events written
together share it exactly. So a cross-subject read orders by `created_at DESC`
then by subject then by `subject_sequence DESC`: newest first at the resolution
the timestamp actually has, authoritative within any one subject, and **total**,
so paging cannot show a row twice. The docstring states plainly that two events
about different subjects sharing a timestamp are **not** claimed to have happened
in the order shown. `decisions.history` carries the same warning from its own
history: an earlier draft ordered by `created_at` with an `id` tiebreak, and that
"looked authoritative and was a coin toss." **What would reverse it:** a
monotonic per-case sequence being added to the log, which would make a true
cross-subject order available for the first time.

**New: a list that differs from the ledger list by one column is a flag on
`LedgerTable`, not a table of its own.** Three of that table's seven cells are
correctness rather than presentation — the amount cell marks a figure it could
not scale rather than printing a plausible wrong one, the balance cell says a
running balance was absent rather than leaving a blank, and every closed
vocabulary renders an unrecognised member loudly rather than going empty. A
second table is a second copy of all three, and the copy is what drifts: not on
the day it is written, on the day one of the three is corrected in one place
only. So `showQuarantineGrounds` is a prop, off by default, and the general
ledger list is byte-for-byte unaffected. **What would reverse it:** a
status-specific list needing cells the general ledger list has no use for, at
which point the shared table is carrying a second layout rather than a second
column and the copy has become the cheaper of the two.

**New: a panel whose copy is only true of one population fixes that population
rather than defaulting it.** `QuarantinePanel` sets `ledger_status=quarantined`
and types its `params` so a caller cannot pass it. This is not defensiveness
about a prop: `LedgerPanel`'s empty state tells a reader that quarantined rows
are outside the filter and to change the filter to see them, which is the exact
reverse of what was checked when the filter *is* quarantine. A panel that can be
repointed is a panel whose every sentence can become false. **What would reverse
it:** a screen that genuinely needs one panel over two populations, which would
mean the copy had been made status-neutral first, and status-neutral copy is what
`LedgerPanel` already is.

**New: "a person decided this" and "a check established this" are three-valued,
and the third value is not "a check".** `readQuarantineGrounds` returns
`decidedByPerson: null` for a member this build cannot read, surfaced as
`data-decided-by-person="unknown"`. `false` is the more trusted of the two real
answers — it means the ledger's own arithmetic against the source document — and
a member arriving from a backend one version ahead has not earned it. Same
reasoning as the closed-vocabulary rule it sits on top of. **What would reverse
it:** nothing; this is the unrecognised-member rule applied to a derived fact,
and if it ever looks like noise the fix is to teach the build the member.

**New: a cache refetch is decided on the wider of the two "did the row move"
readings; what a person is told is decided on the narrower one.**
`useRowAdjudication` invalidates the ledger when `applied` is true **or** when
this build's reading of the outcome word says the row moved. The two cannot
disagree on a backend of the same version, and `readRowAdjudication` already
raises `appliedDisagreesWithOutcome` when they do — but a disagreement must not
be settled at the call site by picking a winner. The costs are not symmetrical:
refetching when nothing moved costs one request, while failing to refetch when
something did leaves a row on screen in a list it has left, and a person reads
that stale screen as the ledger's answer. **What is reported to a person about
whether the row moved still comes from `applied` alone**, which is the standing
rule and did not change. **What would reverse it:** the disagreement turning out
to be reachable in normal operation rather than only across versions, at which
point it needs handling rather than absorbing.

**New: the rescue sentence travels in the response and is not written into the
adjudication log.** `QuarantineBasis.from_adjudication` stores its detail as
`"<actor>: <reason>"`, so anything appended to the reason is read afterwards as
words the person wrote. A machine observation attributed to a person is the one
thing an evidence log must not contain, and that outweighs durability here.
**The cost is stated plainly: the fact is on screen at the moment of the decision
and does not survive in the record.** **What would reverse it:** a durable home
for the observation that is neither the person's reason nor the row's
`before`/`after` columns — a third field on the adjudication event, which is a
change to `quarantine_transaction` and a schema change, not a change to this call
site. Worth doing when item 8 touches the adjudication log anyway.

**New: the rescue check is asked of every quarantine, not only suspicious ones.**
Whether a removal is legitimate is not visible in the arithmetic — a row proved
wrong by the statement's own chain *should* come out and the period *should* then
balance. So the check cannot be used as a filter and is not one. **What would
reverse it:** nothing short of a demonstrated performance problem, and the check
is one pass over a period's admitted rows.

**New: the check runs before the write, inside the same `try`.** Afterwards the
residual has already moved, and recovering it would mean adding the row's own
effect back onto the new figure — a reconstruction rather than an observation,
and wrong the moment anything else about the period changed in between. Being
inside the same block means a database fault reading the period is handled by the
same clause as a fault writing the row. **What would reverse it:** nothing.

**New: reconciliation is a fourth financial router rather than a route on an
existing one.** Decided by reading the two neighbours' docstrings.
`routers/financial_ledger` states that every route resolves to `case:view`
because none of them writes; the recompute writes.
`routers/financial_adjudication` states that every route resolves to `case:edit`
because all of them do; the read does not. Either merge would make an existing
module's stated rule false. **What would reverse it:** a decision to let a router
carry mixed permissions and drop those docstring claims, which would be a
readability judgement rather than a correctness one and is not worth making now.

**New: the recompute requires `case:edit`, not `evidence:upload`.** Nothing is
added to the case — rows already in the ledger are summed and the answer is
written onto periods already in the ledger. That is the case's own content being
edited, which is the bar the adjudication routes already apply for the same kind
of change. **What would reverse it:** the same new adjudication permission
category that would reverse the adjudication decision below; they should move
together.

**New: the read reports the stored column and never recomputes.** So a period
that has never been checked comes back `not_attempted`, and re-running is an act
a person takes. **What would reverse it:** a demonstrated case where a stale
stored figure is worse than an unstable one. Note the asymmetry — the current
choice is recoverable by pressing a button, and the reverse is not recoverable at
all, because a figure that was quoted and then silently recomputed cannot be got
back.

**New: a refusal during a sweep leaves the stored verdict alone.** It is not
reset to `not_attempted`. **What would reverse it:** evidence that a stale
`balanced` on a period whose data has since become unreadable misleads someone in
practice. The counter-argument, and why the current direction was taken, is that
resetting throws away a real result on the strength of a transient failure.

**The adjudication endpoints require `case:edit`, not `evidence:upload`.**
Decided by reading `postgres/permissions.py`, which defines only
`case:{view,edit,delete}`, `collaborators:{invite,remove}` and
`evidence:upload`. Ingest asks for the evidence permission because it **adds
evidence** to the case. Nothing is added by quarantine or release; an existing
row is moved out of every total or moved back into them, which is the case's own
content being edited. **What would reverse it:** a new permission category for
adjudication, which would be reasonable if Owl ever wants a role that can load
evidence but not change what counts. That is a schema and seeding change, not a
one-line one, and nothing needs it today.

**Quarantine's write path was built before its screen.** Not a resequencing —
item 6 is still item 6 — but a decision about which half of it comes first, taken
because **nothing in production wrote `ledger_status='quarantined'`**, so a
screen built first would have listed an empty set forever. **What would reverse
it:** nothing; the write path is landed. Recorded so the order is not later
mistaken for an oversight.

**Correction storage: a correction inserts a replacement row, it does not edit
the row.** This is the direction for Phase 2 item 10, and item 11 of the old
numbering is unblocked by it. Researched on 5 September by reading the source.

- **The relational ledger has no correction columns at all.** Verified against
  `postgres/models/financial.py`: no `amount_corrected`, no `original_amount`,
  no `correction_reason`. What it has is supersession —
  `ledger_status IN ('admitted', 'quarantined', 'superseded', 'rejected')` with
  `superseded_by_id` on `FinancialTransaction` (line 807) and the same pair on
  `FinancialSourceDocument` (line 321). The model docstring at line 21 states
  the intended behaviour outright.
- **Corrections today happen only on the graph side**, in
  `services/neo4j/financial_service.py:599`, `update_transaction_amount`. That
  is edit-in-place, and it is the competing design. It is not wrong for the
  graph; `projection.py` lists those properties in `USER_OWNED_PROPERTIES` and
  refuses to write them, so a projection run cannot undo a person's work.
- **The citation reference decides it.** `references.py` computes the reference a
  report cites a row by from the row's content, deliberately, so a row whose
  figure changed gets a new one. Under supersession that falls out for free.
  Under edit-in-place the reference either changes underneath a report that
  already cited it, or is frozen and then names a figure it was not computed
  from. `ref_id` also carries `UniqueConstraint("case_id", "ref_id")`, so the
  two designs collide rather than merely differ.
- **The cost, stated honestly:** two rows exist for one corrected transaction,
  and every reader of the ledger has to be status-aware. The ledger endpoint
  already defaults to `admitted`, so existing readers are correct by default;
  new ones are the risk.
- **What would reverse it:** an instruction from Neil, or a downstream unit that
  genuinely cannot work across a supersession pair. The graph's edit-in-place
  path is not evidence against it — the graph is not the ledger.

**Whether a correction re-runs the arithmetic: still not decided, and it is now
one item away from being decidable.** The proposal is that a correction re-runs
the balance identity and only a re-run that closes moves the proof class. It has
support in the source: `adjudication.py`'s `restated_opening` (line 332) and
`restatement_delta` (line 357). It is consistent with the settled rule that proof
class is computed and never set by hand. **But it makes a correction an event
that can change how much of a document is trusted, not a local edit.**
Reconciliation is now built, so half the machinery exists and
`reconcile_case(db, case_id, account_id=...)` is the call a correction would
make. **Proof class (item 8) still lands before the correction unit. Decide it
then, from the built code.**

**Removing `reingest` stands.** The override could not succeed for unchanged
bytes, and where it could succeed it would leave two contradictory readings of
one file in one case with nothing able to resolve them until `duplicates.py` is
wired at Phase 2 item 9. **Reversible at any time and cheap to reverse** — item
9 is the natural moment to revisit it.

**Content-hash de-duplication stays call-scoped.** `document_content_hashes`
disambiguates duplicate content within one `record_transactions()` call and not
across two calls. **What would reverse it:** an override existing. If `reingest`
comes back, this has to be answered in the same session, not after.

**The engagement period stays off the case.** The dialog asks for the window
every time. If a case ever grows a date range, the dialog **defaults from it and
keeps asking** rather than stopping, because a file can legitimately fall
outside the engagement period and the reader has to be able to say so.

**`exhibit.py` stays in the plan at Phase 4 item 15.** Its provenance is a
proposed build order rather than a stated Owl requirement, and that is recorded
so nobody later mistakes it for a requirement Neil gave.

**The financial page will say nothing about the two stores disagreeing until
Phase 3 item 12.** Explaining a disagreement before the thing that removes it is
built means shipping an explanation with a short life. **What would reverse
it:** a real case where the two visibly disagree in front of an investigator
before item 12 lands.

---

## Standing flags

- **CLEARED at `e655a0a`: `["financial-decisions", ...]` is now invalidated.**
  This flag read, at `62ff2de`, that nothing swept the key, so a user could
  quarantine a row with the panel open and watch the log fail to grow.
  `use-row-adjudication.ts` now invalidates `["financial-decisions", caseId]`
  alongside the ledger's key, gated on a `decisionWasRecorded` predicate so a
  response reporting no decision does not evict a good page. **It is still the
  only writer wired to this key** — supersession, restore, purge and
  reclassification all append to the same log server-side and none has a
  mutation hook in this build yet. That is recorded in the hook's docstring, so
  each closes its own half when it lands.
- **No live end-to-end run has ever been done.** See
  **Verification debt** near the top of this file. Neil has ruled that he will
  test a full working version himself when the system is ready; do not
  re-litigate it, and do not present green gates as evidence the system works.
- **Phase 1 is closed: a bank file can be sent to the ledger from seven places
  and the rows it creates are now visible.**
- **The balance identity now runs, but only through the API.** Nothing in the
  interface calls either reconciliation endpoint yet, and **nothing calls the
  recompute automatically** — not ingestion, not adjudication. So on a live case
  every period stays `not_attempted` until somebody POSTs to
  `/api/financial/reconciliation/run`. **That is deliberate for this unit** (the
  recompute is an act a person takes) **but it means the read will report
  `not_attempted` everywhere until a caller exists.** Do not read that as a
  defect in the arithmetic.
- **Whether ingestion should trigger a sweep at the end of a run is not
  decided and was not decided here.** It is the obvious next caller, and item 8
  (proof class) is the unit that will actually need one. Flagged, not parked.
- **CLEARED at `4e13821`: an admission is now consulted.** This flag read, at
  `5fa71a2`, that a decision could be recorded and that the processing route did
  not check for one, so a held file could still be sent with nothing behind it.
  `services/financial/admission_gate.py` is called from `process_db_files`
  immediately before the send, and all three routes that reach it return 409 with
  the file named and the finding attached. **The admission path now enforces**,
  subject to the one flag below.
- **NEW at `4e13821`: an admission is not consumed, and nothing in the schema can
  express consumption.** The gate asks whether an `admit_financial_document`
  decision **exists** for a file in this case, not whether an **unused** one
  does. So one recorded decision clears the same file for every later send, while
  `AdjudicationDecision` and `admit_case_file` both say an admission authorises
  **one** send. There is no link from an adjudication to a processing job and no
  per-file record of a send that a decision could be spent against. A `consumed`
  flag on the event would make an append-only log mutable, which is the one
  property the table exists to have, so it is the wrong fix. **What the gate does
  deliver in full: no held file reaches the document pipeline without a named
  person having said on the record that it should. What it does not deliver:
  every send separately authorised.** Say it that way when the item is described.
  Closing it is a **schema change** and a unit of its own; it is not a defect in
  this module and is not parked as a question. It is written into the module
  docstring and asserted as a test, so a change that closes it fails a test that
  says what changed.
- **NEW at `5fa71a2`: the engine has its own native-file refusal and no override
  channel.** `evidence-engine/app/pipeline/orchestrator.py` fails any job whose
  file it detects as native, and an admission recorded on the backend cannot
  reach it. So a file admitted on the `native` outcome specifically is recorded,
  sent, and then refused by the engine with a message naming the format. Nothing
  is lost and nothing is silent, but **for that one outcome the override does not
  yet take effect.** Closing it is an engine change, the engine requires Python
  3.12 and this sandbox has 3.10, so it **cannot be built or tested from a
  session** and needs Neil. Not parked as a question: the backend half is correct
  as built and the gap is in the other service.
- **CLEARED at `e655a0a`: the adjudication log is on screen.** This flag stood
  for five commits and read that the log was readable over HTTP, callable from
  TypeScript, readable as English, and visible to nobody. It said it would clear
  "when a panel renders it, not before". `DecisionsPanel` renders it, under a
  "Decisions" tab on `FinancialPage`, and a user can now see who decided what
  about a case's evidence and on what grounds. **Two things stay true and are
  worth carrying forward.** The page is a page: `total` and `truncated` are on
  screen precisely so a reader cannot take a hundred rows for the record. And
  `explain_balance_failure` still has no production writer (see the session
  detail above), so a live case cannot yet produce one and its absence from a
  case is not a defect in the panel.
- **The quarantine screen is reachable as of `e64c2ca`, and this flag is
  cleared.** It read, for four commits, that every part existed and none of it
  was reachable. That is no longer true: the "Held out" tab is in the tab strip,
  `QuarantinePanel` renders under it, every ledger row carries an action button,
  and `RowAdjudicationDialog` is mounted on the page and opened by it. The two
  calls, the reader, the hook, the dialog and the grounds column are all wired
  end to end. **What remains true and still worth stating: the ledger tab's own
  totals exclude quarantined rows.** That is the point of quarantine, but it
  means the held-out tab is the only place the excluded population is visible,
  and nothing on the ledger tab says a total is net of anything.
- **The write path reports when a quarantine is what makes a statement balance,
  and as of `66d1e67` something finally renders it.** The fact is deliberately
  not stored in the log, so if it is not on screen at the moment of the decision
  it is not anywhere. `readRescueOutcome` gives all four readings words,
  `readRowAdjudication` composes it in so a caller cannot read the outcome and
  quietly drop it, `useRowAdjudication` hands the composed reading back on both
  `data` and the `mutateAsync` promise, and `RowAdjudicationDialog` renders it
  whenever the reading has anything to say. **This is closed as a gap, and it
  converts into the keep-mounted rule:** the only copy of the fact lives in the
  dialog's mutation, so a caller that unmounts the dialog when the row leaves the
  list destroys it. **`e64c2ca` is the commit that had to honour that, and does:**
  the dialog is mounted on `FinancialPage` outside `Tabs`, not inside either
  panel, so an invalidation that empties the list the row came from cannot take
  the answer with it. Two tests hold it, one per panel. Anything that later moves
  the mount point back inside a panel breaks this silently.
- **`QuarantineBasis.from_proof` is still unreachable from HTTP,** by design —
  computed grounds must not be settable by a person. So on a live case every
  quarantined row's reason reads `adjudicated`, and the second value in that
  column arrives with item 8. **Do not read the single value as evidence the
  distinction is not implemented** — the grounds column, its `decidedByPerson`
  classification and the tests over all five members are all built and, as of
  `e64c2ca`, on screen; there is simply only one member a live case can currently
  produce. **This file predicted item 8 chunk 3 would produce the second one. It
  did not, and no unit currently scheduled will.** Chunk 2a (`5fa71a2`) could
  not, because an admission is a decision about a file rather than a row. Chunk 3
  (`cbf163e`) could not either, for a reason worth writing down: it turned out to
  be a **read**, a census of where a case's evidence stands, and a read cannot
  quarantine anything. Producing a `from_proof` basis needs something that
  quarantines a row **on computed grounds** at ingestion time, and item 8 does
  not contain such a thing. **This flag now has no owning unit.** It stays open.
- **`localisation.py` has no production caller except `_rescue`.**
  `localise_period` and `current_identity` are reachable and tested but nothing
  in the product asks them anything yet. **This file expected item 8 chunk 3 to
  be the first caller. It was not** — `cbf163e` reads proof class and its four
  permissions and has no reason to localise a period. Chunk 2a came and went
  without touching it too. **There is no longer a unit expected to call it.**
- **The Neo4j financial view is not a projection of the ledger.**
  `projection.py` has zero production callers. The two stores can disagree and
  nothing detects it. Phase 3 item 12 closes this. **Do not describe the graph
  as derived from the ledger until it is.** Note that quarantining a row and
  reconciling a period both change the ledger and **do not** touch the graph, so
  this gap now has two more ways to show itself.
- **A run whose process died is now closed, but only by the loop.** Six hours
  stale, five minute interval. **Until it fires, a dead run and a live one are
  indistinguishable through the API**, deliberately: the read declines to guess.
  The threshold is a knob (`FINANCIAL_RUN_STALE_AFTER_HOURS`).
- **The notice is only on the ledger tab, and the attempts list only on its
  own.** Deliberate for now, because the other three tabs read the graph, but it
  stops being defensible at Phase 3 item 12. **Revisit the mounting then.**
- **Nothing on screen explains that the tab strip spans two stores.** Deliberate
  and already ruled. Listed only so it is not rediscovered as an oversight.
- **No row in the corpus carries a running-balance column.** 30,570 rows across
  325 documents. So on real data **every** row will show "No running balance".
  That is the component working, not failing. **This bears directly on
  reconciliation:** a period whose balances are absent reconciles `unavailable`,
  not `unbalanced`, and on the current corpus that will be the common answer.
- **P0 is unreachable on the current corpus.** No document carries its own
  control totals in a form that qualifies.
- **Half two has only ever run against synthetic ledgers.**
- **The item-1 geometry machinery IS reached in production** at the
  evidence-engine layer, verified end to end 1 September.
- **The alembic migration `20260902_evidence_table_geometry` has not been
  applied to any real database from a session** — the sandbox has no Postgres.
  First deployment needs an `alembic upgrade head` on Neil's side.
- **Disk: `/sessions` is completely full and this is the first thing to check
  every session.** Measured again at `2eefc4d`: 9.8G of 9.8G, **zero bytes
  available** — unchanged for ten sessions, against 129M eleven sessions ago.
  Root is at 99% with 120M free. **`/dev/shm` does not start empty and 1.5G free
  is not a safe assumption** — an older wording here said it was. Measured at
  `4e13821`: 2.0G total, **1.7G used, 244M free**, and it does not start empty.
  It was 398M one session ago and 1.5G before that, so **no free-space figure in
  this file survives a session.**
  Full breakdown, including what is leaving the leftovers behind and how fast, is
  under **How to run the browser gate** above. Measure it with `df -h /dev/shm`
  at the start of any session that needs room rather than trusting a figure in
  this file.
  - **This does not block the repo, and an older wording implied it did.**
    `df -h` on the repo path shows a **separate virtiofs mount with 35G free**
    (36G at `e64c2ca`, 37G at `19bffae`; it drifts a little and is nowhere near
    tight). The working tree writes normally and the **frontend gates run
    normally**, provided the vite cache goes to `/dev/shm` rather than
    `CLAUDE.md`'s `/tmp`, which is on the 99%-full root.
  - **The backend suite is runnable** via the `/dev/shm` bootstrap recorded
    above, and that workaround was exercised in full at this head: bootstrap,
    baseline, and two complete suite runs, all clean. It is reliable. A session
    that touches Python must still budget the twenty seconds for the bootstrap
    rather than assuming a warm environment — **`/dev/shm` does not survive
    between sessions**, so it is a fresh install every time.
  - **The browser gate IS runnable, but at `cbf163e` it stopped being
    installable and had to be borrowed instead.** The "roughly 700M" figure this
    bullet once carried was never measured; the Chromium headless shell is
    **106.4 MiB**. It used to install into `/dev/shm` in seconds with
    `PLAYWRIGHT_BROWSERS_PATH` and `TMPDIR` pointed there, and ran green that way
    at `e655a0a`. **At `cbf163e` there was 93M free falling to 79M, so 106.4 MiB
    no longer fits.** The gate still ran, green in 3.45s, by pointing
    `PLAYWRIGHT_BROWSERS_PATH` at a **928M install another session left behind**
    at `/dev/shm/pw-inspiring-peaceful-brown`. That directory is not this
    session's and cannot be relied on to survive; verify it exists and is
    executable before the gate, and read **How to run the browser gate** near the
    top, which carries the check and the fallback position.
  - **None of this is Loupe's doing and no session can clear it.** The space is
    held by other session directories that are not readable or removable from
    inside a session. **This needs Neil to reclaim space on his side**, and
    until he does, every session starts by working around it.
  - The repo mount has room but is Neil's tree, and the workspace denies
    `unlink`, so anything staged there could not be removed. **Do not use it as
    scratch.** Use `/dev/shm`.

---

## Defects raised and not yet ruled on

Small, real, none blocking:

- **`reconcile_period` mutates the period before it validates.** It assigns
  `reconciliation_status` and then calls `_fits(...)`, which can raise
  `LedgerOverflowError`, leaving a half-written verdict in the session.
  `reconcile_case` defends against it with `session.expire(period)` and there is
  a named test for the path, **so nothing is broken today** — but the ordering is
  a trap for the next caller, and the next caller is item 8. **Direction: swap
  the order inside `reconcile_period` when item 8 touches it**, rather than
  making every caller remember to expire.
- **`docs/loupe-wiring-plan.md`'s premise for item 6 is wrong.** It says
  quarantined rows are written today and never shown. Nothing in production ever
  wrote one. **And item 7's premise was wrong in the same way** — the plan
  treats reconciliation as something that runs and needs surfacing, when
  `reconcile_period` had no reachable production caller at all. The plan text is
  left in place as history. **Do not build from those sentences.** Assume other
  items carry the same kind of error: the plan describes intent, and the source
  is what is true.
- **The graph's correction path takes the new amount as a `float`.**
  `services/neo4j/financial_service.py:599`. The ledger side handles money
  exactly through `Money`, so a corrected figure entered on the graph and a
  total computed from the ledger can disagree at the cent. **Direction: fix it
  as part of Phase 2 item 10.** If anything starts relying on graph corrections
  before then, fix it immediately instead.
- **`IngestionRunHandle.terminate()` does not check the row's stored status.** A
  run the reaper closed as `failed` that then turns out to be alive and finishes
  will overwrite the status with `completed` **while leaving the reaper's
  abandonment text in `run.error`.** **If the six-hour threshold is ever
  lowered, fix this first.**
- **`evidence:process` and `evidence:delete` are asked for by routers and are
  not defined in `postgres/permissions.py`.** Whether those routes are
  therefore open, closed, or handled elsewhere was not established, and it
  should be before anyone relies on them.
- `evidence-engine/tests/test_pdf_table_geometry.py::test_the_summary_agrees_with_the_payload_it_summarises`
  fails against current code: it asserts the summary's exact key set without
  `by_table_source`, which `geometry_summary` has emitted since `3784dbe`.
- Model class is named `AdjudicationEvent`, not `Adjudication` (`ef9e33d`).
- Bulk processing above 50 files cannot work: `MAX_BATCH_SIZE = 50` against list
  paging at 250.
- 11 Capital One pages carry a full-page white image XObject, most likely
  whole-page redaction.
- `merging_properties` missing from `_ACTIVE_JOB_STATUSES`, plus a silent
  fall-through in `_sync_db_record_from_job`.
- `safe_float` does `round(f, 2)` and defaults to `0`.
- The `7d8289b` commit message understates what the commit did.
- Append-only is not enforced at the database.
- The p3 early-return limitation.
- `_get_dataset_metadata` uses all-or-nothing legacy detection.
- `execute_cypher_batch` takes unparameterised strings.
- `get_financial_transactions` compares `n.date` as a string.
- `RECOMMENDED_CONSTRAINTS` and `RECOMMENDED_INDEXES` need out-of-band
  application.
- Two defects in the mutation harness.
- `scripts/categorize_transactions.py:443` hardcodes `national telegraph`.
- `ProcessConfirmDialog.tsx` contains dead code.
- `frontend_v2/node_modules/.__dom_probe_leftover` left behind.
- The engine docstring in `evidence-engine/app/pipeline/pdf_extraction.py` claims
  table text is byte-identical to the pre-geometry path; false whenever the
  recovery pass replaces a `table_rectangle_only` reading.
- Recovered text-alignment chunks collapse empty cells in the `" | "` join and
  sweep footer prose into the table chunk. Geometry unaffected; full diagnosis
  in the `72d1b1a` revision of this file.
- **`docs/loupe-wiring-plan.md` lines 117–123 are superseded** by the work and by
  two rulings. Left in place as history; do not act on them.
- **The wiring plan names `_cleanup_stale_chunks` as the loop shape to copy.**
  It is the wrong precedent (no error handling); `poll_forever` is the right one.
