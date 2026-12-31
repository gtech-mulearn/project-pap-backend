# PAP API reference

> **Who this is for:** everyone who builds on the Political Accountability Platform (PAP): the website and the staff console teams first, and also partners and researchers. You do not need to know the backend code. Every endpoint has a real request and a real answer that you can copy.

PAP is an open, neutral record of who represents every place in India, what they promised, what public money was sanctioned and spent, and what the official record says happened. Every fact has a source. This document describes **every address the backend answers**: the public read API, readers' ratings and messages, staff sign-in, staff accounts, the staff edit API and the data sheet upload.

| | |
|---|---|
| **Dev server** | `https://pap-api.devwithpranav.in` (shared test data; not the final site) |
| **Public API** | `/api/v1/` (read-only, no key, JSON) |
| **Readers' ratings and messages** | `/api/v1/reader/` (our own website only; sending needs a one-time code) |
| **Staff API** | `/staff/v1/` (sign-in required) |
| **Health checks** | `/health/`, `/health/ready/` |
| **Answer format** | JSON, UTF-8, in one fixed envelope ([section 3](#3-the-answer-envelope)) |
| **Schema version** | `1.0.0` (in every answer as `schema_version`) |
| **Last checked against the code** | 27 December 2026 |

### About the examples

- **Public API examples are real answers** from the dev server, taken on 19 December 2026.
- **Staff API examples are real answers** from the backend's own test suite, which runs the real code against a test database with made-up records. Their IDs, names and numbers are **test data**.
- **Long answers are shortened:** every list shows only its first one or two items, and very long text ends with `…`. The other keys are left in, so each example still shows the whole shape of the answer.
- Secrets in the examples are replaced with placeholders such as `<access token>`.

---

## API changes

Every change to this API, newest first. **Breaking** marks a change that can break a client written against the earlier version. Unreleased changes are on a branch that is not merged yet and are not on the dev server.

### 31 December 2026: official member profiles accepted as the source of a date of birth

Owner decision. No database change, and nothing breaks: what was accepted before still is.

- **`birth_date` may now cite a member profile** as well as the person's own affidavit: a source of type `member_profile` whose link is on `sansad.in` or `niyamasabha.org`. Any other document still answers `422 needs_affidavit`; its message now names both choices. The API cannot tell whose profile a page is, so the checker must compare it with the page.
- **Collection sheet:** the Affidavits tab has a new optional column `birth_date_source_ref`, the Sources row the date is printed in. Left empty, the date cites the row's affidavit. If that source is missing or not accepted, the date is left out with a warning, never credited to the affidavit instead.

### 31 December 2026: the date of birth of an MP or MLA (staff only)

Owner decision. No database change. **The public API does not change:** it still never shows a date of birth.

- **New person field `birth_date`** ("Date of birth (MP and MLA only)", type `date`) in `GET /staff/v1/kinds`, so the console's edit form shows it. Change it with `PATCH /staff/v1/records/{id}` like any other field. **Breaking for `PUT` on a person:** `PUT` sets every field, so it must now send `birth_date` too (`null` when there is none).
- **It needs the person's own affidavit.** `source` must be the source document of an affidavit on that person's record. No source, a web page or another person's affidavit answers `422 needs_affidavit`.
- **Only for a person with an MP or MLA term** (current or past), else `422 not_mp_or_mla`. When adding a person it answers `422 add_affidavit_first`: the affidavit does not exist yet.
- **Not public** (the default until the owner decides otherwise). Its claims are stored as not publishable, whatever the source allows, so they are not in the change log or the open data releases.
- **Collection sheet:** the Affidavits tab has a new optional column `birth_date`, with the same rules. Files without it load as before.

### 31 December 2026: search and lists of people answer faster

Frontend issue #227. No database change, and the answers are the same.

- **Faster:** `GET /api/v1/search` no longer compares an English word with long Malayalam texts that hold none of its letters. Searches for a name take about a third less time.
- **Slightly faster:** `GET /api/v1/people` and the other lists of people in office work out who holds each office once, not twice.

### 31 December 2026: a person's page answers faster

Frontend issue #227. No database change, and the answers are the same.

- **Faster:** `GET /api/v1/people/{id}` works out the elections, manifestos and affidavits once for the page. For an MLA it now asks the database 83 questions; before, it asked 147.

### 31 December 2026: smaller portraits, and towns before wards in search

Backend issues #129 and #133. No database change, and no field changes.

- **Changed, `photo`:** a portrait over 50 kB now also has a small copy (WebP, at most 400 pixels wide and 50 kB), and `photo` links to that copy (`<sha256>.small.webp`). The file as supplied is kept unchanged. Portraits stored before this date keep their old link until `python manage.py shrink_portraits` has run on the server.
- **Changed, `POST /staff/v1/records/{id}/images`:** a portrait over 50 kB that cannot be opened as a picture answers `415 wrong_type`.
- **Changed, order of places in `GET /api/v1/search`:** a seat, local body or district whose name begins with `q` comes before the wards. "eloor" gives Eloor Municipality first; "kochi" gives the Kochi seat and Kochi Corporation first. A ward whose full name was typed comes before a longer name that only begins the same way. `score` is unchanged, so among places the first result may have a lower `score` than the next.

### 31 December 2026: links, shared slugs and topics without extra requests

Backend issue #129. No database change. Nothing was removed or renamed.

- **Added, `slug` on every place reference** in `/people`, `/people/{id}`, `/places/{id}`, `/places/{id}/representatives`, `/places/{id}/terms`, `/search` (roles), `/contests`, `/elections/{id}`, `/works/{id}`, `/promises/{id}`, `/manifestos`, `/map/shapes` (seats) and `/map/pins/{pin}`. A ward's slug is only `ward-1`, so a ward also has `local_body` with `id`, `name` and `slug`: both parts of its page address come with it. `name` is `null` when the name comes from a source that may not be shown, as for any place. In `/map/pins/{pin}` this adds the slug of `local_body` and of each seat.
- **Added, `slug_is_shared`** (true or false) beside every person's `slug`. `true` means another person has the same slug: link that person by ID. It follows the same rule as `409 shared_slug`, so there is no need to try each slug first.
- **Added to `/search` results:** `slug_is_shared` (people, otherwise `null`) and `local_body` (wards, otherwise `null`).
- **Added to `/promises`:** the filters `issuer` and `election`. They work together with `topic` and `status`, and `meta.total` and `meta.status_counts` follow them.
- **Added to each row of `/manifestos`:** `topics`, the number of promises on each topic, as `/manifestos/{id}` already had.

### 31 December 2026: a web link can be cited by any record, whatever state used it first

Backend issue #132. No database change.

- **Fixed:** adding or correcting a record with a web link that a record of another state (or a national record) already cites answered `500 server_error`, for example a new party that cites an Election Commission page first used for a Kerala person. The stored source is now used, and no second copy is made. The preview (`?check=1`) is fixed too.

### 31 December 2026: import templates, and import from a live spreadsheet

Database change: alter `0028` (a new private table, `import_run`). Apply it before the backend is deployed. Nothing existing changes for a client.

- **Added:** `GET /staff/v1/kinds/{kind}/import-template?as=xlsx|csv`: a ready file for every kind, with its columns, rules, accepted values, an example and instructions.
- **Added to `POST /staff/v1/kinds/{kind}/import`:** it also takes an Excel file (`.xlsx`). The answer names each record (`label`) and shows each value before and after (`changes`), and lists repeated rows (`duplicates`).
- **Added, admins only:** `/staff/v1/live-sheets` and `/staff/v1/live-imports` ([section 38](#38-data-sheet-upload)). **Load data** fetches a connected spreadsheet, checks it and compares it with the database, without saving anything. The admin reviews every record, approves, sees the final counts and confirms; only then is anything saved. Progress, a report and a history of every import are included.
- **Activity log:** two new actions, `live_sheet_imported` and `live_sheet_failed`.
- **Fixed:** when the data sheet loader refuses one row, that row is now undone cleanly on the server's write login too. Before, part of it could stay.

### 30 December 2026: the polling date of an election

No database change.

- **Added:** `poll_on` in `GET /api/v1/elections` and `GET /api/v1/elections/{id}`: the day of the poll, next to `count_on` (the day of counting). It is `null` when it is not recorded. When the state voted in phases, it is the day the places we cover voted: 2025-12-09 for the December 2025 local body election (Ernakulam district).

### 30 December 2026: an activity log for admins

No database change, and no change to any existing endpoint.

- **Added:** `GET /staff/v1/activity` (admins only) lists everything done on the platform, newest first, with who did it: values added, changed, withdrawn, restored and verified, merges, uploads, settings, registers, sign-ins and staff account changes. It filters by area, action, person, record kind, state and date.
- **For the console:** it is made for an "Activity log" page. Start with `by_kind=person`, so that data loads do not bury what people did.
- **Unchanged:** `GET /staff/v1/records/{id}/history` still shows the role, never a name.

### 30 December 2026: the sheet can say that a record names no place

Frontend issue #105. No database change, and no change to any endpoint.

- **Added to the collection template:** one optional column on the Works tab, `place_not_stated` (Yes or No). "Yes" fills `place_not_stated` on `GET /api/v1/works/{id}` and takes the work off `GET /api/v1/works?place=none`, as the staff form already did. A file without the column loads as before.
- **Warnings:** beside a seat or local body, "Yes" is reported and not stored. When a place is filled in later, the statement is taken back.

### 30 December 2026: a Malayalam name can cite its own document

No database change, and no change to any endpoint.

- **Added to the collection template:** two optional columns, `local_source_ref` (a row on the Sources tab) and `local_page`, on the Parties, Alliances, Local bodies and Elections tabs. Fill them when the local-language name comes from another document than the rest of the row. Left empty, the name is credited to the row's own source.
- **Added to the collection template:** `name_local`, optional, on the Elections tab.
- **Warnings:** an unknown source leaves the local name out, and a page without a source is reported. The row still loads. A file without these columns loads as before.

### 30 December 2026: works by the person who proposed them

Issue #113. No database change.

- **Added:** `proposed_by` on `GET /api/v1/works` takes a person ID and lists every work that person proposed, with or without a place. It works with the other filters and paging, and `meta.total` and `meta.totals` count only the matching works. `GET /api/v1/works/departments` takes it too. An unknown person answers `404`.
- **For the website:** use it for a member's Projects tab instead of `place={their seat}`, which misses the works that have no place.

### 29 December 2026: a re-elected member's two records can be merged

Issue #111. No database change.

- **Fixed:** `POST /staff/v1/merges` and `match_existing` in the merge queue no longer answer `409 would_clash` when the old term ends one day after the next term of the same post begins. Longer overlaps, two terms with the same start date, and two people in one contest are still refused.

### 29 December 2026: who recommended a work, when, and its category

Issue #109. No database change.

- **Fixed:** an upload now links the "Proposed by" name of a work to the person, so `proposed_by` on `GET /api/v1/works` and `GET /api/v1/works/{id}` is filled. It links only when exactly one office holder of that name held office on the day the work was recommended, or in its sanction year. Otherwise the upload warns and names the row.
- **Added:** `recommended_on` on `GET /api/v1/works/{id}`: a cited date, or `null`.
- **Filled:** `category`, from the MPLADS column "Work category": `normal_others`, `repair_and_renovation` or `trust_and_society`.
- **Added to the collection template:** two optional columns on the Works tab, `recommended_on` (a date) and `work_category`. A file without them loads as before.
- **Added for staff:** `recommended_on` and `category_code` on the `work` form.

### 29 December 2026: faster record tables

Issue #104. No database change, no new setting, and every answer is the same as before.

- **Faster:** the staff tables whose rows name other records, above all `GET /staff/v1/kinds/office_term/records`. The names of linked records are now read on their own, without the rest of each record.
- **Faster:** the API's database connections no longer compile query plans (`jit=off`), which cost more time than it saved.

### 29 December 2026: works without a place, and Malayalam office names

Issues #106 and #98. No database change.

- **Added:** `GET /api/v1/works?place=none` lists the works that still wait for a place: no place on record, and no statement that the record names none. `GET /api/v1/works/departments` takes it too.
- **Added:** `place_not_stated` on `GET /api/v1/works/{id}`: a cited fact saying that the official record names no place. `null` for every other work.
- **Added for staff:** the same list as `GET /staff/v1/kinds/work/records?place=none`, also as CSV. The `work` form has two new fields, `place_not_stated` and `implementing_office_name.ml` (the office's name in Malayalam).
- **Breaking for staff:** adding a work needs `is_multi_seat` (`true` or `false`). Without it: `400`. Once known, it cannot be cleared. Works already on record can still be edited without it.
- **Unchanged:** an upload of the collection template still loads a work without a seat or without `is_multi_seat`, and warns about each.
- **Documented:** how a work gets its Malayalam title, office and fund name. See [`GET /api/v1/works/{id}`](#get-apiv1worksid).

### 29 December 2026: seats of a year, topic names and readable departments

Issue #105. No database change.

- **Added:** `year`, `tenure` and `election_type` on `GET /api/v1/parties`, as on `GET /api/v1/people`. With a year, `seats` counts the seats each party held at any point in that year. A wrong year answers `400`.
- **Added:** every topic now has a `label` in English and Malayalam, on manifestos and promises. Before, `label` was `null`. The Malayalam names still need a native speaker's check.
- **Changed:** `carried_out_by` on works, and `name` on `GET /api/v1/works/departments`, are readable: `District Collector, Ernakulam` instead of `ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)`, with Malayalam. **Added:** `carried_out_by_in_source` and `name_in_source` keep the source's wording. The department `id` has not changed.
- **Documented:** why `place` finds no promises or manifestos today, and why some works have no year or amount. See [`GET /api/v1/promises`](#get-apiv1promises) and [`GET /api/v1/works`](#get-apiv1works).

### 29 December 2026: faster staff lists, with the count of every tab

Issue #104. No database change.

- **Faster:** `GET /staff/v1/people` and `GET /staff/v1/overview` no longer take several seconds. Their answers are the same.
- **Added:** `counts` on `GET /staff/v1/people`: `all`, `incomplete`, `name_ml_missing`, `unpublished` and `needs_checking`.
- **Added:** `counts` on `GET /staff/v1/kinds/{kind}/records`: `all`, `live`, `withdrawn`, `unverified` and `verified`.
- **For the console:** one call now gives the page and every tab's count, so the extra `page_size=1` calls can go.

### 29 December 2026: each language of a text has its own check

Issue #103. No database change.

- **Added:** every text fact has `languages`: for each language in `value`, its own `claim_id`, `source`, `source_url`, `verified` and `verified_by`. See [a text in more than one language](#a-text-in-more-than-one-language). It is on the `title` of works, manifestos and their lists, a promise's `text`, the `name` and `short_name` of parties and fronts, a place's `name`, an office's `portfolio`, and the texts of affidavits, evidence and site checks.
- **Changed:** the top-level `verified` of a text is `true` only when every language in `value` is verified. Before, it was the English claim's status, so Malayalam nobody had checked showed as verified.
- **Changed:** `verified_by` is `platform` only when a checker verified every language. If the research team's offline check stands in for any of them, it names that check.
- **Fixed:** a promise that exists only in Malayalam now gives its claim and source. Before, `claim_id` and `source` were `null`.
- **Unchanged:** the top-level `claim_id`, `source` and `source_url` still cite the English claim when there is one. A person's `name` keeps its own shape, one fact for each language.
- **For the website:** show the `?` from `languages[lang].verified`, where `lang` is the language on the screen.

### 29 December 2026: every waiting record on the To verify page

No database change. What the address answered before is unchanged.

- **New: pages in `GET /staff/v1/unverified`** (issue #101): `page` and `page_size`, and `total`, `page`, `page_size` and `pages` in the answer. Before, a checker could not get past the 200 records that had waited longest. `limit` and `more` work as before.
- **New on each record: `label`, `state` and `values`**, the values that still show `?` with their claim IDs and sources. The page no longer needs one more call for each row.

### 29 December 2026: the staff API is open only to the console, and writes with a limited login

No change to addresses, fields or answers. **Database:** alter `0027_staff_edit_login.sql`; apply it before deploying.

- **Changed: a browser may call `/staff/v1/` only from the console's address** (issue #33). Before, any website was accepted. `*` in `PAP_STAFF_ALLOWED_ORIGINS` or `PAP_UPLOAD_ALLOWED_ORIGINS` is now ignored. Sign-in already worked this way. Calls from the console's own server need no change.
- **Server only:** the staff API uses the database login `staff_edit`, which can add records but cannot change the history, drop a table or add a role.

### 28 December 2026: fixes from a review of the whole code (on `dev`, not deployed yet)

No database change.

Public API:

- **Breaking: `position` of a candidate can be `null`**, on `GET /contests/{id}` and in a person's elections. It means the candidate's votes are not recorded. Before, such a candidate was listed first, with position 1. They now come last.
- **Fixed: `margin_votes` and `margin_pct_points`** compare the winner with the best placed other candidate. They are `null` when any candidate's votes are missing, or when another candidate has more votes than the declared winner.
- **Fixed: who holds a post today.** A term whose `end_on` is still to come is current. A term that has not begun is not.
- **Fixed: `sanctioned_paise` of a work** is the latest amount an order states. A later order that names no amount no longer empties it. The totals of a works list change with it.
- **Fixed: `seats` of a party or front** over all Lok Sabha seats count each seat once. Before, the members of a local body that lies in two Lok Sabha seats counted twice.

Staff API:

- **Security: the state scope is now checked on more writes.** `403 out_of_scope` also answers for: images and documents, checking a reader's report, sending a reply again, adding, editing, answering and closing an RTI request, and keeping people apart or rejecting an item in the match queue.
- **Changed: `POST /staff/v1/records/{id}/contests/all-seats` adds up to 500 contests in one request** and answers `remaining`. Send it again until `remaining` is 0. It uses only the seats of the delimitation in force in the election's year (for wards, of each local body).
- **Fixed: "verify all" and `GET /staff/v1/unverified`** leave out withdrawn records, merged people and kinds that cannot be opened. "Verify all" also leaves out states the checker does not cover. Before, these filled every batch, so the rest was never reached.
- **Fixed: restoring an office term or a front membership** answers `409 would_clash` when it overlaps a live one.
- **Fixed: an edit without a source** answers `422 needs_official_document` for money, cases and results when the value it corrects came from collected data.
- **Fixed: a withdrawn candidacy no longer stops a person merge.**
- **Fixed: ward options for a local body election** (`for_election`) are no longer empty.
- **Fixed: the coverage grid** no longer follows withdrawn or ended links between places.

Loading a sheet:

- Works sanctioned by one order each get their own record. Before, only the last one was kept.
- A corrected seat, local body or ward moves the work: the old link is withdrawn, and no second work is made. Links that staff added stay.
- A successor in the same House or council term is loaded when the earlier term has ended.
- A withdrawn office term no longer holds the post, and a merged person is recognised.
- One document can be evidence for several works of a promise.
- An RTI request never moves back to an earlier state, and an empty cell clears nothing.
- What an editor saves during an upload is no longer counted as part of the file.

Records loaded wrongly before change only when their sheet is loaded again.

### 28 December 2026: the 14 districts are back, with their places

- **Data: `GET /api/v1/places?type=district` returns the 14 districts of the state again** (issue #75), each with its official LGD code in the ID, such as `.../state:kl/district:555` for Ernakulam. All 32 seats and 31 local bodies name their district again in `districts`, so `?within={district}` lists them: Ernakulam has 14 Assembly seats, 4 Lok Sabha seats and 31 local bodies. A Lok Sabha seat can name two districts (Chalakudy: Ernakulam and Thrissur). Its `district` is then null, so read `districts`.

### 28 December 2026: unknown filters refused, topic words in search, faster works list

No database change.

- **Breaking: a filter an address does not know answers `400`** (issue #80). Before, a misspelled filter was ignored and the full list came back: `people?levle=mla` gave all 836 people. Now the message names it, and `error.details` has `fields` (the unknown ones) and `allowed`. Every public `GET` except the readers' addresses does this. `lang`, `limit` and `offset` are accepted everywhere. Remove extra names such as `utm_source` or a cache-busting number before calling the API.
- **Breaking: unknown values answer `400`** instead of an empty list: `type` on `GET /places`, and `level` on `GET /people` and `GET /places/{id}/representatives`.
- **Changed: `?on=` answers `501 not_implemented` on every address** that checks filters. Before, a few ignored it and answered with today's values.
- **Fixed: a zero character (`%00`) in an address answers `400`**, not `500` (issue #79).
- **New: topic words in `GET /api/v1/search`** (issue #85). A common topic word finds the same promises and works in English, Malayalam or Malayalam typed with English letters: `water`, `കുടിവെള്ളം` and `kudivellam`.
- **Changed: `meta.total` in search is the real number of matches** and no longer follows `limit`. New `meta.counts` gives the matches of each type.
- **Changed: the search page is shared between the types.** Before, one type could fill it, so later types never appeared. Each type with matches now gets an equal part first. Ask with `type` to read more of one type.
- **Faster: `GET /api/v1/works` without `status`** works out only the page asked for (issue #82). The answer has not changed.
- **Loader: an English cell with no English letters is refused** and reported (issue #81). A new record whose name has no English letters gets its own ID as `slug`, never `item`. The records already named that way change when their names are corrected.

### 28 December 2026: corrections are only real corrections

- **Fixed: `corrections=true` on `GET /api/v1/changes`, and `corrected` in `GET /api/v1/contributions`,** also counted values that were recorded again without a change, such as those of a source the owner cleared. On the dev server that was 16,181 values; 1 was a real correction. Now only a public value replaced by a different one counts (issues #84 and #87).

### 28 December 2026: department filter, name matching, contributions, API description, open data releases

No database change. Nothing that worked before works differently.

- **New: `department` on `GET /api/v1/works`, and `GET /api/v1/works/departments`** for the choices and their number of works (issue #86). See [section 18](#18-works).
- **New: `GET` and `POST /api/v1/reconcile`** matches names and official codes to PAP IDs, also from OpenRefine (issue #88). See [section 40](#40-matching-names-and-codes).
- **New: `lgd_code` and `eci_number` on `GET /api/v1/places`** (issue #88): find a place by its official code.
- **New: `GET /api/v1/contributions`** lists each fact collected, corrected and checked, without names (issue #84). See [section 41](#41-contributions).
- **New: `GET /api/v1/schema`** is the OpenAPI 3.1 file of the public API, for programs (issue #83). CI holds every answer in the tests against it. See [section 42](#42-the-openapi-file).
- **New: `GET /api/v1/releases`** lists the open data releases (issue #77). **The list is empty** until the owner chooses the data licence and the first release is built. See [section 43](#43-open-data-releases).

### 28 December 2026: faster place lists, change log filters, PIN search without the map

No database change.

- **Faster: `GET /api/v1/places`** reads the heads and counts of a whole page together, so the number of database queries no longer grows with `limit` (issue #73). The answer has not changed.
- **New: filters on `GET /api/v1/changes`** (issue #87): `id` (one record), `type` (one kind), `corrections=true` (only values that replaced an earlier one) and `order=newest`. Without them the log is as before. **Breaking only for a client that already sent one of these names,** which was ignored until now: a wrong value answers `400`, and an unknown `id` answers `404`.
- **Changed: PIN code search has its own switch** (issue #89). `GET /api/v1/map/pins/{pin}` no longer needs the map to be on, and never answers `map_off`. It answers `404 pin_search_off` until an admin turns on `pin_search`. The answer has a new `message` (`en`, `ml`) for a PIN code with no ward, otherwise `null`, and lists only wards of `state`.
- **New: `pin_search` in `GET /api/v1/map/config` when the map is off**, so the website can show the PIN box without a map.
- **New: `pin_coverage` in `GET /staff/v1/settings/map`**: how many PIN codes are loaded, and how many wards have one.
- **Changed: sign-in limits count each visitor** (issue #76). A server that calls the API for its visitors, such as the staff console, sends `X-Pap-Client-Address` and `X-Pap-Proxy-Key`, as the reader pages do. **The console must send them (project-pap#108); until then all its users still share one sign-in limit.** Renewing a session no longer counts as a sign-in try: it has its own limit of 120 a minute.
- **Server only:** the dev server cleans readers' old codes, sessions and unused accounts every day (issue #78), also while the reader pages are switched off.

### 28 December 2026, contests without a recorded winner

- **Fixed: "did not win" was shown when no result is recorded (issue #74).** `declared_winner` is now `null` for the candidates of a contest where no result is recorded. This applies to the candidates of a contest, on every address that returns them, and to `elections[]` in `GET /api/v1/people/{id}`. Before, every candidate of such a contest had `{"value": false}` (`false` on the person page). Read `null` as "result not recorded", not as "lost". Clients that read `declared_winner.value` must allow for `null`. Contests with a recorded winner have not changed.

### 27 December 2026, state name and local body heads

No change to addresses or fields.

- **Fixed: `GET /api/v1/places/ocd-division/country:in/state:kl` answered `404` on a newly built database.** It answers `200` again, with `name` = `{"en": "Keralam", "ml": "കേരളം"}`, a claim and a source (issue #62). The state is also back in `GET /api/v1/places`.
- **Restored: the head and deputy of 23 local bodies**, Kochi Corporation included (issue #61). Heads are in `representatives`, in `head` on the list rows, and in `GET /api/v1/people?level=local_body_head`. Deputies are in `GET /api/v1/places/{id}/representatives?level=local_body_deputy`. New values are unverified until a checker verifies them.

### 24 December 2026, readers' ratings and messages

Four follow-ups from connecting the public site. No database change.

- **New: a refused field is named.** On `/api/v1/reader/`, a `400 bad_request` about one field has `details.field`, such as `{"field": "document_url"}`. Fields that are not allowed are listed in `details.fields`. Before, `details` was always `null`. See [Reader error codes](#reader-error-codes).
- **Fixed: errors about a message used the old field names.** They said `description` and `suggested_url`; now they say "your message" and "the link". Example: `description is required: tell us what is wrong` is now `Write your message.` The codes are unchanged.
- **Fixed: `type` or `issue_kind` sent as a list or an object** answers `400`, not `500`.
- **Changed: `GET /api/v1/works/{id}/rating` is cached for 10 seconds** (`public, max-age=10`), so other visitors see a new average sooner. Before, an old average could be shown for up to 6 minutes. Other public addresses keep their cache.
- **Changed: `GET /api/v1/reader/messages` is paged** with `limit` (1 to 100, default 50) and `offset`, and answers `meta.total` and `links.next`. `data` is still a list. Without `limit` it now returns the newest 50, not 100.
- **Documented, unchanged:** one reader has one rating per work, and can send many comments on the same work.

### 23 December 2026: the public map

People can find their area on a map. Full description: [section 39](#39-the-map). The map starts **off**; an admin turns it on in the console. **Database:** alter `0026_map.sql`; apply it before deploying.

- **New `GET /api/v1/map/config`, `/map/shapes` and `/map/pins/{pin}`.**
- **New `GET` and `PATCH /staff/v1/settings/map`:** what the map shows. Every staff role reads it, an admin changes it.
- **New `/staff/v1/map-uploads`:** an editor uploads a file of shapes, an admin publishes it or takes it back.
- **Breaking: `POST /staff/v1/records/{id}/boundaries` no longer puts a shape live.** It answers `status: "waiting"` and an `upload` ID; an admin publishes that upload. Until then the version is not in the `GET` list.
- **Breaking: only an admin may withdraw or restore a `boundary` record** (`403 role_required` for an editor).

### 23 December 2026, readers' ratings and messages (dev server, commit `0e3cd25`)

Readers can rate works and send private messages; staff answer by email. Full description: [section 25](#25-readers-ratings-and-messages) and [section 36](#36-readers-messages-and-switches). It is live and switched on on the dev server. On any other server it is off (`503`) until `PAP_READER_ENABLED` is set. **Database:** alter `0025_reader_feedback.sql`; apply it before deploying.

- **Breaking: `POST /api/v1/reports` is gone.** It answers `410 gone`. Anonymous reports ended: a reader now proves an email (or phone) first and sends the report with `POST /api/v1/reader/messages`, so that staff can answer.
  - `description` is now `text`, and `suggested_url` is now `document_url`.
  - `type: "error"` is new and required. `issue_kind` keeps its values.
- **New `GET /api/v1/works/{id}/rating`:** the average score and the number of ratings, `1` to `10`, from the first rating. It is public opinion: never part of the work's own answer, its status or any total.
- **New `/api/v1/reader/`:** `settings`, `codes`, `codes/confirm`, `me`, `sign-out`, `works/{id}/rating` and `messages`. The session is an httpOnly cookie, and no other website can call these addresses from a browser.
- **New on staff reports:** each report has `sender` (masked email, blocked, deleted, who they say they are) and `replies`. The list accepts `type` and `offset`, and answers `total`. New type `comment`.
- **New `POST /staff/v1/reports/{reference}/reply`** and **`…/replies/{reply_id}/send`:** answer a reader by email, and try a failed email again.
- **New ways to close a report:** `answered` and `rejected`. They leave nothing public. A `comment` can be closed only these two ways. `corrected` and `explained` still put a note on the record's page.
- **New `POST /staff/v1/readers/{id}/block` and `/unblock`** (admin).
- **New `GET` and `PATCH /staff/v1/settings/features`:** every staff role sees the switches, an admin changes them. Phone verification starts **off**; everything else starts **on**.

### 23 December 2026

- **Fixed: `GET /promises`, `GET /manifestos` and `GET /people/{id}` answered `500` on a newly built database.** The public database login could not read the table of merged person IDs (alter `0024`). The shape of the answers is unchanged.
- **Added: the step `completion_report` on a work's paper trail.** The MPLADS portal's "Works Completed" entries are recorded as `event_type_code: "completion_report"`. It is not a completion certificate, so on its own it leaves the work `in_progress`, never `completed`. The staff `money_event` kind accepts it too.
- **Changed: works without a known Assembly seat are loaded.** They appear on `GET /api/v1/works` without a place, and no seat's list or total counts them until an editor or a later sheet adds the seat.
- **Changed: affidavit cases without a readable case number are loaded.** Such a case has no `case_number`.
- **Fixed: parties whose short names differ only in brackets.** `KEC`, `KEC(J)` and `KEC(M)` are three parties; before, `KEC(J)` in a sheet could be recorded as `KEC`.
- **Fixed: several payments under one order on one day.** Each amount is now its own step; before, only the first was loaded.

### 22 December 2026, later the same day

- **Changed: the state is named Keralam (issue #62).** `name` of `ocd-division/country:in/state:kl` is now `{"en": "Keralam", "ml": "കേരളം"}`, with a claim and a source: the Kerala (Alteration of Name) Act, 2026 (18 of 2026), in force from 25 August 2026. Its slug is `keralam`. This is data, already live on the dev server. The ID and the code `kl` do not change. Names in documents and elections from before that date keep "Kerala" (for example "Kerala Assembly 2026").
- **Changed: staff lists (issue #62), needs the next deploy.** The state list on `GET /staff/v1/users/roles` says `Keralam`. The collection sheet loader accepts both `Kerala` and `Keralam` as the state.
- **Added: `valid_votes` on the staff `contest` kind (issue #47), needs the next deploy.** An editor can enter the valid votes printed in the official report. A figure above the votes polled is refused with `422`.
- **Changed: dates of loaded values (issue #30), needs the next deploy.** A value whose stated start date is after today is recorded with today's date, so `valid_from` is never in the future.

### 22 December 2026 (dev server, commit `4476dee`)

- **Fixed: values from link-only sources are no longer published (issues #30, #31).** Before, `/places`, `/people`, `/parties`, `/promises`, `/works`, `/funds` and `/search` served values whose source `GET /api/v1/records/{id}` refuses to show. Now a value is served only when its source may be shown, so every `source` in a fact opens at `/records/{id}`. When the newest value cites a link-only source, the answer shows the newest value that may be shown, or `null`; a promise or fund statement known only from such a source is left out. No field was added or removed.
- **Fixed: `sources` on a work (issue #56):** `GET /api/v1/works/{id}` now lists in `sources` every document the answer cites, once each: the work's own record, its paper trail, the promises it is linked to and its site checks. Before, the documents of linked promises and site checks were missing.
- **Fixed: promises follow their manifesto (issue #57).** A promise is served only when its manifesto is published, so `/promises`, `/manifestos` and a person's `manifestos` agree and `manifesto_id` always opens.
- **Fixed: `coverage.funds` on the overview (issue #40).** `GET /api/v1/overview?place=` now gives the same `coverage.funds` as `GET /api/v1/funds?place=`. Before, it always said `not_added_yet`.
- **Changed: money totals (issue #37).** `meta.totals.sanctioned_paise` on `GET /api/v1/works` now leaves out multi-seat works, as the place page already did. The money of a work in a place split between Assembly seats is shared by the electors in each part, there and in `summary.money` on `GET /api/v1/places/{id}`. When those electors are not on record, the work's money is left out of the seat's total. **New `works_left_out`** in both: how many works have an amount that the total does not include. Show it beside the total when it is not 0. The works stay in the list and in the counts.
- **Changed: status rules (issue #41).** An overdue work with no money event is now `no_record`, not `stalled`. A work is `stalled` for being quiet only when every event has a date and the last one is over 12 months old. Promises now check `stalled` before `modified`, as works do.
- **Breaking: independents on the party list (issues #48, #54).** `GET /api/v1/parties` no longer ends with a row whose `id` is null: every row is a party you can fetch. The counts are in `meta.independents.seats` and `meta.party_not_on_record.seats`.
- **Changed: "independent" needs a source (issue #48).** Wherever a party is shown, `{"id": null, "independent": true}` now means the source says independent, and `{"id": null, "independent": false}` means the party is not on record: show "Party not on record". **Check `independent`, not only `id === null`.** `?party=independent` on `/people` lists declared independents only.
- **Fixed: front seats on the party list (issue #45).** A front now has the same `seats` in `GET /api/v1/parties` as on its own page; before, `{}`.
- **Fixed: search (issue #39).** Both spellings of Malayalam chillu letters find the same records. Equal matches put whole-word matches first, then people by the office they hold now. Promise text matches from the start of a word.
- **Fixed: paging the change log (issue #43).** `GET /api/v1/changes` answers the real `meta.total` and a `links.next`. New `after` parameter.
- **Fixed: the public API sends `Access-Control-Allow-Origin: *` (issue #44)**, on every `/api/v1/` answer, errors included, for reading (`GET`, `HEAD`).
- **Fixed: election symbols (issue #63)** are plain text (`Hand`), without quote characters inside the value.
- **Fixed: values that could never be verified (issue #60).** The unverified list, the overview, the staff search and `POST …/verify` now all use the value shown on the page: the latest `valid_from`, then the latest entry. Before, a value that a load had marked as replaced by an **older-dated** one stayed on the page but was missing from the checkers' list and refused to be verified. In `GET /api/v1/changes`, `old_value` is now the value that was shown, or `null` when the new entry only adds history. **Database:** alter `0023_verify_shown_claim.sql`; apply it before deploying.
- **Fixed: a blank party in a sheet is no longer stored as "independent" (issue #48).** A candidate or office holder with an empty party cell now has no party on record. Values stored earlier stay until someone checks them.
- **Fixed in the loaders:** a government office such as "Chief Minister (Finance)" is no longer the `portfolio` of an MLA term (issue #34); names have no stray spaces inside brackets or before full stops (issue #55); the same Malayalam name under two English spellings goes to the merge queue with the signal `same_local_name` (issue #64).
- **New staff kind `state` (issue #62):** an editor can give the state's name, in English and Malayalam, with its source. It cannot be added or removed. Until that is done the state's `name` still has `claim_id: null`.
- **Documented: `valid_votes` (issue #47)** leaves out NOTA, like `valid_votes_calculated`, and is `null` when the official figure is not loaded.
- **Known gap at launch: history by date (issue #42).** `?on=YYYY-MM-DD` still answers `501` everywhere. Values are always as of today.

### 21 December 2026 (dev server, commit `17c35f9`)

- **New manifestos on the person page:** `GET /api/v1/people/{id}` adds `manifestos`, the manifestos the person stood on, newest election first. For each election the person contested, it lists the manifesto issued for that election by the party on the candidacy, or by a front that party belonged to on counting day. It also lists any manifesto the person issued. Each item is a manifesto card (as in `GET /api/v1/manifestos`) plus `via` (`own`, `party` or `front`), `through_party`, `through_front` (`{id, short_name, name}` or null) and `contests` (contest IDs). These are the party's or front's promises, not the person's own, so label them that way. Only published manifestos appear: a manifesto that cites a link-only source stays hidden. `coverage.promises` follows the same rule.
- **New `?person=` filter** on `GET /api/v1/manifestos` and `GET /api/v1/promises`: only the manifestos that person stood on, or their promises (`404` for an unknown person).
- **New fronts on party pages:** `GET /api/v1/parties` and `GET /api/v1/parties/{id}` add `kind` (`party` or `front`). The party page adds `fronts` for a party: each front it was or is in, with `from_on` and `to_on` (cited facts) and `is_current`. It adds `members` for a front: each party in it, in the same shape. Both lists are null on the other kind. It also adds `manifestos`, the published manifestos the party or front issued. A front's `seats` and `representatives` count the parties in it today. **Changed:** a party's `seats` are now summed over every Lok Sabha seat, matching `GET /api/v1/parties`; before, only the last seat counted.
- **Changed place page:** `GET /api/v1/places/{id}` for a Lok Sabha seat now lists its Assembly seats in `assembly_seats` (before: `[]`). New `districts` lists every district a place lies in (a Lok Sabha seat often spans two). `district` is now filled for an Assembly seat in one district and for a Lok Sabha seat in one district; it stays null when a seat spans several.
- **Changed district page:** `GET /api/v1/places/{district}` now counts the Assembly and Lok Sabha seats that lie in the district among its children, and `GET /api/v1/places?within={district}` lists them. Before, a district held only its local bodies.
- **New `is_latest` on fund positions:** each row of `GET /api/v1/funds?place=` adds `is_latest`. It is false when a later statement gives the same scheme's figures for the same financial year (for example, eSAKSHI read on 4 Dec and again on 12 Dec). Show the row marked true and keep the others as history. Rows of the same scheme and year now come newest statement first.
- **New person lookup by slug:** `GET /api/v1/people/{key}` also takes a person's slug. One person with that slug answers as that person (use its `id` from then on). Two or more answer `409` with `error.code` `shared_slug` and `error.details.people` (`[{id, name}]`), so the site can link each by ID. A site no longer needs to download the whole directory to check whether a slug exists.
- **New `?slug=` filter** on `GET /api/v1/places`: exact slug match. Several places can share a slug (a Lok Sabha seat, an Assembly seat and a district can all be `ernakulam`), so combine it with `?type=`.
- **New staff field:** a work's `proposed_by_person_id` (Proposed by, person) can be set through the staff edit API, only when a document names the person. The public work answer's `proposed_by` shows it.

### Unreleased (branch `feat/admin-console-api`, 20 December 2026)

- **New automatic linking (A33, D33, N50):** new `POST /staff/v1/records/{id}/add/{kind}` adds a record on its parent's page with the parent filled in from the address (`400 wrong_parent` for another parent). Every add and correction answers `next`: follow-on records already filled in, such as the office term a won candidacy leads to, a contest for every seat of a new general election, or the wards of a new local body. New `POST /staff/v1/records/{id}/contests/all-seats` and `POST /staff/v1/records/{id}/wards/range` add those in one step, all or nothing, with `already_there` for records that exist and `?check=1` to preview.
- **New previews with labels and effects (A13, N17):** corrections add a `label` to each changed field and to its before and after values, plus `record`; adds give each value a `label` and `value_label`. Every write, restore, merge, reversal and Verified click answers `effects`, what else happens, such as "the record stops showing on the public site" or "3 values stop showing ?".
- **New warnings before a save (A12, N16, D9):** every add, correction and withdraw answers `warnings` (`code`, `field`, `message`, `links`, `needs_accepting`), also in the `?check=1` preview. **Breaking:** a save must send the codes of the warnings that need accepting in `accept_warnings`, or it answers `409 warnings_not_accepted` and saves nothing. This applies today to withdrawing a person (`hides_public_page`), correcting or withdrawing a verified value (`changes_verified`, `withdraws_verified`), adding a person with a similar name (`similar_person`), citing a link-only source or one dated after the value (`source_link_only`, `source_after_value`) and office term dates outside the House term.
- **New coverage register page (A32, N49, D32):** new `GET /staff/v1/coverage/grid`, places down the side and datasets across the top, with each cell's state in words, whether it is inherited from a place that contains it (and which), the last check date and, where PAP can count it, what it holds; filters `level`, `within`, `state`, `q`, `dataset`, `coverage_state` and `period`, a summary per dataset and the list of periods. `GET /staff/v1/coverage?place=` now answers every dataset with readable labels, the source and RTI request as readable lines, and the inherited state; the earlier `coverage` list is kept. `PUT /staff/v1/coverage` adds `period` (`current`, a year or a term such as `2025-30`), `places` (many at once, up to 500), `include_inside` (the places inside, such as a local body's wards) and `source` (the Source box); the answer adds `changes` (before and after, per place), `warnings` and `?check=1`. A row the collection loader wrote reads as the current period. **Public API:** each item of a place's `coverage` adds `period`, and the current period's row is preferred. **Database:** alter `0022_coverage_period_read.sql` lets `pap_read` read the period column; apply it before deploying.
- **New on the Staff accounts page (A27, N41):** `GET /staff/v1/users` now filters (`q` on username and display name, `role`, `state`, `active`, `locked`, `mfa`) and pages (`page`, `page_size` up to 200; answer adds `total`, `page`, `page_size`, `pages`, the `users` list is unchanged). New `GET /staff/v1/users/roles` lists the roles with labels, descriptions, whether 2FA is required and whether the grant may be national, and the states with readable names, for the role and state drop-downs. New `GET /staff/v1/users/{id}/history`: what happened to one account and which admin did it, newest first. Every account change (`POST /staff/v1/users`, `PATCH /staff/v1/users/{id}`, the account actions and role grants and revokes) now takes `?check=1`: it runs every guard, such as "the last admin", and saves nothing (`"check": true, "saved": false`).
- **New party roles (A21, D17, D18):** a new kind `party_role`, a role inside a party such as "State Secretary", added once and shared by everyone who holds it (`POST /staff/v1/kinds/party_role/records` with `party_id`, `name.en`, `name.ml` and `level_code` = national, state, district, block or local). Its ID is `pap-partyrole:<party>#<role-slug>`, and the same role twice answers `409 exists`. Party roles are national records, like their party. A `party_position` now takes `party_role_id`, a role of the same party (another party's role answers `422 rule_broken` naming `party_role_id`); `role.en` is no longer required and is filled from the role's name. A position must name a role one way or the other. **Database:** alter `0021_party_role.sql` (new `party_role` table, new `party_position.party_role_id` column); apply it before deploying.
- **New CSV export and import (A29):** `GET /staff/v1/kinds/{kind}/export` downloads a section's table as CSV (UTF-8 for Excel, readable columns, links as name plus ID); `POST /staff/v1/kinds/{kind}/import` adds and changes records from such a file, matching links by name only when exactly one record fits, all or nothing, with `?check=1` to preview and repeat imports adding nothing.
- **Changed validation (A6):** **Breaking:** staff writes accept only `https://` links (the Source box included). A profile link must be on the site of its kind (`422 rule_broken` naming `url`), and the same page cannot be added twice to one person under another kind or spelling (`409 exists`).
- **New Data collector source (A34, D34):** every write's `source` may be `{"collector": {"team", "collected_on", "method", "note"?}}` for a value collected without an official document. It is refused with `422 needs_official_document` for criminal cases, money amounts and election results. `GET /staff/v1/lists` adds the `collection_method` list. **Public API:** such a source shows `original_url` and `source_url` as null and a title such as "Collected by … on … (…)".
- **New `GET /staff/v1/search` (A35):** the console's global search across every kind, published or not: words of any name or title in English or Malayalam, near spellings, a person's name typed any way, or a pasted ID or a source's 12-character ID. Results carry readable labels and say which field matched.
- **New `GET /staff/v1/overview` (A31):** the Dashboard's statistics in one answer: totals, records and verified values per kind grouped like the side menu, people published and missing a Malayalam name, the kinds waiting most for a checker, daily activity, coverage by dataset, and open merge cases, reports and RTI requests.
- **New `POST /staff/v1/verify` (A28):** bulk verify for checkers, by ticked records (`items`) or every record still showing `?` (`all`, optionally of one kind), up to 500 at a time, with `?check=1` to preview. A record that changed meanwhile, was withdrawn or lies outside the checker's states is skipped with the reason instead of failing the whole request.
- **New `GET /staff/v1/records/{id}/cited-by` (A30):** every record and field that cites a source, with readable labels and counts by kind. The source can be named by its 12-character ID.
- **Changed, the Source box on every write (A30, N46):** a new web-link source also takes `title_ml` (in Malayalam script), `official_reference` and `page_count`, checked like the source form; a wrong one answers `400` naming the field.
- **New worked-out columns and named tables (A3, A11, A14, A15, A16, A20, A22 to A25):** the kind tables add columns worked out when asked: the current holder of a post, members entered in a House term, whether an election is upcoming, polled or counted, a party's current front and a front's parties, counts for places, the status and progress of promises and the status and money of works (from the rules engine), affidavit totals, and where a source is cited. Elections, sources, office terms, money events and council meetings now list in a more useful default order. New read-only paths: `GET /staff/v1/posts`, `/house-terms`, `/office-terms`, `/elections` and `/sources`. A `q` search also looks in the worked-out columns.
- **New `GET /staff/v1/people` and `GET /staff/v1/people/{id}` (A1, A4, A5, A7, A8, A9, A17):** the Person page table, with every person, published or not, the completeness bar (7 items), the verification bar for the person and their records, and filters for a missing Malayalam name, completeness, published and values waiting for a checker. The detail answer adds every section, affidavits, official IDs, merges and the list of values still showing `?`.
- **New `GET /staff/v1/records/{id}/history` (A37):** the change history of any record and the records attached to it: added, changed, cleared, withdrawn, restored, verified and merged. Values are shown with readable labels, and whoever made the change by role, never by name.
- **Breaking, adding a person (A2):** `POST /staff/v1/kinds/person/records` now requires `name.ml` as well as `name.en` (`400` with `details.missing` otherwise). Editing a person added before the rule never fails only because the Malayalam name is empty; clearing a Malayalam name that exists answers `400`. The person form fields now come with `placeholder` and `help`.
- **New tables for every kind (A19):** `GET /staff/v1/kinds/{kind}/records` now works without `q`, pages (`page`, `page_size`), sorts and filters (`withdrawn`, `unverified`, `current`, `merged`, `state`, any field). Each row carries readable labels, the verified state of each value and verification counts. **Breaking:** a `q` of one letter no longer answers `400`. The earlier `records` list is still returned.
- **New `GET /staff/v1/options/{kind}` (A10):** drop-down choices with readable labels, live records only, with `for_election` and `for_post` to offer only what fits.
- **New `GET /staff/v1/lists` (A10):** every pick list with labels.
- **New `GET /staff/v1/records/{id}/sections` (A5, A7, A17, A18, A20, A22 to A25):** a record with every section of records that hang on it, and its images.
- **Changed `GET /staff/v1/kinds` (A19, A30):** each kind adds `needs_source`, `columns` and `sections`; each field adds `required_on_create`, and where given `placeholder` and `help`; code fields add `options` (code and label).
- **Changed `POST /staff/v1/documents`** ([section 33](#33-files-documents-images-boundaries)):
  - **Breaking:** the size limit is now **10 MB** instead of 50 MB. The server can set it lower with `PAP_MAX_DOCUMENT_MB` (1 to 10). A larger file answers `413 too_large`.
  - **New accepted types:** Word, Excel and PowerPoint (`.docx`, `.xlsx`, `.pptx`), OpenDocument (`.odt`, `.ods`, `.odp`) and UTF-8 text (`.csv`, `.txt`). PDF, jpg, png and webp are still accepted.
  - **New refusals:** files with macros, password-protected files, old `.doc`, `.xls` and `.ppt` files, damaged files, and zips that unpack to more than 100 MB answer `415 wrong_type`. **Breaking:** plain UTF-8 text that answered `415` before is now kept as `.txt`.
  - **New optional fields:** `title_ml` (the title in Malayalam script) and `page_count` (a whole number from 1).
  - Files stay on the server's own disk, in the private archive folder, stored by the same code as the portraits.
- **New `GET /staff/v1/documents/{source}/file`** ([section 33](#33-files-documents-images-boundaries)): opens the stored file of an uploaded source. Any staff role may call it. PDFs and images open in the browser; other types download.

---

## Contents

**Part 1: Basics**
1. [Quick start](#1-quick-start)
2. [Environments and base URLs](#2-environments-and-base-urls)
3. [The answer envelope](#3-the-answer-envelope)
4. [Facts: values with a source](#4-facts-values-with-a-source)
5. [Rules every call follows](#5-rules-every-call-follows)
6. [Errors](#6-errors)
7. [Code lists](#7-code-lists)
8. [Who uses the platform: roles](#8-who-uses-the-platform-roles)
9. [How the frontend uses this API](#9-how-the-frontend-uses-this-api)

**Part 2: Public API (`/api/v1/`)**

10. [Health checks](#10-health-checks)
11. [Places](#11-places)
12. [People](#12-people)
13. [Affidavits (declarations)](#13-affidavits-declarations)
14. [Parties](#14-parties)
15. [Elections and contests](#15-elections-and-contests)
16. [Manifestos](#16-manifestos)
17. [Promises](#17-promises)
18. [Works](#18-works)
19. [Field observations](#19-field-observations)
20. [Funds and loans](#20-funds-and-loans)
21. [Source records](#21-source-records)
22. [Search](#22-search)
23. [Change log](#23-change-log)
24. [Overview](#24-overview)
25. [Readers: ratings and messages](#25-readers-ratings-and-messages)

**Part 3: Staff API (`/staff/v1/`)**

26. [Signing in](#26-signing-in)
27. [Roles and permissions](#27-roles-and-permissions)
28. [Staff accounts (admins)](#28-staff-accounts-admins)
29. [Records: find, read, add, correct, withdraw](#29-records-find-read-add-correct-withdraw)
30. [Verified](#30-verified)
31. [Official IDs](#31-official-ids)
32. [Field observation documents](#32-field-observation-documents)
33. [Files: documents, images, boundaries](#33-files-documents-images-boundaries)
34. [Person merges](#34-person-merges)
35. [Reference lists](#35-reference-lists)
36. [Readers' messages and switches](#36-readers-messages-and-switches)
37. [RTI register](#37-rti-register)
38. [Data sheet upload](#38-data-sheet-upload)

**Part 4: The map**

39. [The map](#39-the-map)

**Part 5: For other programs**

40. [Matching names and codes](#40-matching-names-and-codes)
41. [Contributions](#41-contributions)
42. [The OpenAPI file](#42-the-openapi-file)
43. [Open data releases](#43-open-data-releases)

**Appendices**
- [A. Every route at a glance](#appendix-a-every-route-at-a-glance)
- [B. Record kinds and their fields](#appendix-b-record-kinds-and-their-fields)
- [C. A fetch helper for the console](#appendix-c-a-fetch-helper-for-the-console)
- [D. What is not built yet](#appendix-d-what-is-not-built-yet)

---

# Part 1: Basics

## 1. Quick start

**Read public data.** You need no key or sign-in:

```bash
# Who represents the Kalamassery Assembly seat?
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/representatives"

# Search by name
curl "https://pap-api.devwithpranav.in/api/v1/search?q=kalam"

# Every ward of Kalamassery Municipality, with its member
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/mty:252224/wards"
```

```js
const res = await fetch("https://pap-api.devwithpranav.in/api/v1/search?q=kalam");
const body = await res.json();
if (body.has_error) {
  console.error(body.error.code, body.error.message);
} else {
  console.log(body.data); // the results
}
```

**Use the staff API.** Sign in, then send the access token with every call:

```bash
# 1. Sign in (the answer sets the refresh cookie and returns an access token)
curl -c cookies.txt -X POST "https://pap-api.devwithpranav.in/staff/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"login": "your.name", "password": "your password"}'

# 2. Call the staff API with the access token
curl "https://pap-api.devwithpranav.in/staff/v1/kinds" \
  -H "Authorization: Bearer <access token>"

# 3. Get a new access token when it expires (every 10 minutes)
curl -b cookies.txt -c cookies.txt -X POST "https://pap-api.devwithpranav.in/staff/v1/auth/refresh"
```

A new account must change its password, and admins and editors must also set up two-step sign-in (2FA), before anything else works. [Section 26](#26-signing-in) walks through every step.

## 2. Environments and base URLs

| Environment | Base URL | Notes |
|---|---|---|
| Dev | `https://pap-api.devwithpranav.in` | Shared test data. Staff sign-in, edits and uploads are on. |
| Dev media (portraits) | `https://pap-media.devwithpranav.in` | Image links in `photo` fields point here. |
| Local | `http://localhost:8000` | `docker compose up`; see the README. |
| Production | not live yet | Go-live is planned for 10 January 2027. |

All paths in this document are relative to the base URL. For example, `GET /api/v1/places` on dev is `https://pap-api.devwithpranav.in/api/v1/places`.

## 3. The answer envelope

Every answer has the same eight keys, whether the call worked or failed, on the public API, the staff API, the health checks and even an unknown address. Your code can always read `has_error` first.

```json
{
  "schema_version": "1.0.0",
  "as_of": "2026-12-19",
  "status": 200,
  "has_error": false,
  "data": { "...": "the answer" },
  "error": null,
  "meta": { "lang": "en", "total": 851, "limit": 50, "offset": 0 },
  "links": { "self": "/api/v1/places", "next": "/api/v1/places?limit=50&offset=50" }
}
```

| Key | Type | Meaning |
|---|---|---|
| `schema_version` | string | The version of this answer format. It changes only when the shape changes in a way that could break you. |
| `as_of` | date | The day the answer was built (India time). |
| `status` | number | The HTTP status code, repeated in the body. |
| `has_error` | boolean | `true` when the call failed (status 400 or more). |
| `data` | object, list or `null` | The answer. `null` when `has_error` is `true`. |
| `error` | object or `null` | `{"code", "message", "details"}` when the call failed, otherwise `null`. See [section 6](#6-errors). |
| `meta` | object | `lang` is always present. Lists add `total`, `limit` and `offset`, and some endpoints add more (each section says what). |
| `links` | object | `self` is always present. Paged lists add `next` and `prev` when there are more items. |

A failed call looks like this:

Response `404`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": null,
  "error": {
    "code": "not_found",
    "details": null,
    "message": "No place with this ID."
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:999"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 404
}
```

## 4. Facts: values with a source

A value that comes from a source document is never sent bare. It comes as a **fact**, which carries its evidence:

```json
{
  "value": { "en": "Kalamassery", "ml": "കളമശ്ശേരി" },
  "claim_id": "01a27da8-9c51-7351-b54d-0a2a8abcb680",
  "source": "e6ed15f05ab6",
  "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/statistical-report/10-Detailed_Results_1778164525.pdf",
  "verified": true,
  "verified_by": "research-team-offline-check"
}
```

| Key | Meaning |
|---|---|
| `value` | The value itself: text, a number, a date, or a small object such as a party. |
| `claim_id` | The stored claim that says this: who recorded it, when, and from which document. |
| `source` | The 12-character ID of the source document. Open it with [`GET /api/v1/records/{source}`](#21-source-records). |
| `source_url` | The official link the value came from, or `null` if there is none. |
| `verified` | `false` means "**?**": the value was loaded from its source, but no checker has confirmed it yet. Show a `?` next to it. `true` means a checker confirmed it, or the research team checked it offline (see `verified_by`). |
| `verified_by` | Who confirmed it, when that is known. Present on dev while the research team's offline check stands in for checker clicks. |

#### A text in more than one language

Each language is a separate claim with its own source, so a text fact also has `languages`:

```json
{
  "value": { "en": "Test road", "ml": "ടെസ്റ്റ് റോഡ്" },
  "claim_id": "01a27da8-9c51-7351-b54d-0a2a8abcb680",
  "source": "e6ed15f05ab6",
  "source_url": "https://example.test/order.pdf",
  "verified": false,
  "verified_by": null,
  "languages": {
    "en": {
      "claim_id": "01a27da8-9c51-7351-b54d-0a2a8abcb680",
      "source": "e6ed15f05ab6",
      "source_url": "https://example.test/order.pdf",
      "verified": true,
      "verified_by": "platform"
    },
    "ml": {
      "claim_id": "01a27da8-a0c4-7d12-8f35-6b1f0c2d9e47",
      "source": "0b7c19d2e4f8",
      "source_url": "https://example.test/translation.pdf",
      "verified": false,
      "verified_by": null
    }
  }
}
```

(Test data.) Here a checker verified the English, but nobody has checked the Malayalam.

- **Read the status of the language you show:** `languages.ml.verified` on a Malayalam page. If you fall back to English, read `languages.en`.
- The top-level `verified` is `true` only when **every** language is verified. The other top-level keys cite the English claim, or another language when there is no English.
- A language with no stored citation has `claim_id: null` and `verified: false`. It never borrows the English one.
- The longer examples below were taken before `languages` was added, so they leave it out.

How to show each kind of value:

- **Text** is always a map from language code to text, for example `{"en": "Kalamassery", "ml": "കളമശ്ശേരി"}`. Kerala records hold both English (`en`) and Malayalam (`ml`). Show the reader's language and fall back to `en` when it is missing. A translation is part of the same record, never a second one.
- **Money** is whole **paise** (1 rupee = 100 paise), so ₹35 lakh is `350000000`. Never parse a string like `"35 lakh"`. Format amounts in the Indian style (lakh, crore) on the page.
- **Dates** are `YYYY-MM-DD`. Times are ISO 8601 with a time zone.
- **Percentages** are plain numbers (`50`, `8.5`).
- **Unknown** is `null`. Show a designed "Not added yet" state rather than `0` or an empty box.

**What the API never shows:** phone numbers, home addresses, email addresses, dates of birth, PAN, voter roll entries and beneficiary names. A person appears only by name, photo, offices and what their affidavit declares.

**Statuses and totals are computed, never typed.** A promise's or a work's status and every total ("spent of released") are worked out from the evidence when you ask. No call sets them. [Section 17](#17-promises) explains the status rules.

## 5. Rules every call follows

### Language: `?lang=en|ml`
`lang` is `en` (the default) or `ml`. Text values always carry both languages, so `lang` only sets `meta.lang`. Use it to tell the server which language the reader chose. Any other value answers `400 bad_request`.

### Paging: `?limit=&offset=`
Paged lists take `limit` (1 to 100, default 50) and `offset` (0 or more). A value out of range answers `400`; it is never quietly changed. A paged answer has `meta.total`, `meta.limit` and `meta.offset`, and `links.next` and `links.prev` when there are more pages. Each endpoint says whether it is paged.

```js
// Read every page of a list
async function readAll(path) {
  const rows = [];
  let next = path;
  while (next) {
    const body = await (await fetch(BASE + next)).json();
    rows.push(...body.data);
    next = body.links.next; // undefined on the last page
  }
  return rows;
}
```

### Order
Lists use the official order (seat number, ward number) or alphabetical order. Nothing is ever ranked by a score or by party. Search's `score` only says how close a name is to the text typed.

### History: `?on=YYYY-MM-DD`
"As it was on that date" is **not built yet**. An endpoint that cannot answer it returns `501 not_implemented` when you send `on`. Values are always as of today.

### Unknown filters
An address answers `400 bad_request` to a filter it does not know, so a spelling mistake never looks like a full list. The filters of each address are in its table; `lang`, `limit` and `offset` are accepted everywhere.

```json
{
  "code": "bad_request",
  "message": "Unknown filter: levle. This address takes: election_type, lang, level, limit, offset, party, place, tenure, year.",
  "details": {
    "fields": ["levle"],
    "allowed": ["election_type", "lang", "level", "limit", "offset", "party", "place", "tenure", "year"]
  }
}
```

### People filters: `?place=&year=&tenure=&election_type=`
The endpoints that list people (the directory, representatives, a party's holders, elections and contests) share these filters. Each endpoint says which of them it takes.

| Param | Meaning |
|---|---|
| `place` | A place ID. Includes everything inside or overlapping it. For several places, send a comma list (`place=<id1>,<id2>`) or repeat the parameter; a row in **any** of them matches. At most 20 places. An unknown place answers `404`. |
| `year` | Four digits, such as `2022`: everyone who held office at any point in that year. |
| `tenure` | `first-last`, such as `2021-2026`: everyone whose term overlaps those years. |
| `election_type` | `assembly`, `lok_sabha` or `local_body`. |

- Without `year` or `tenure`, a list shows **current holders only**. With either, it also lists **past terms**, and each row says which term (`term`, `is_current`).
- Send `year` or `tenure`, not both (`400`). A malformed value (`year=22`, `tenure=2030-2025`, an unknown `election_type`) answers `400`.
- A term's years come from its term key. A council key is already a range (`2025-2030`). An Assembly or Lok Sabha key is the election year, and the term runs five years from it, so `2021` means 2021 to 2026.

### Caching
Every successful public `GET` sends `Cache-Control: public, max-age=60, stale-while-revalidate=300` and an `ETag`. One address is shorter: `GET /api/v1/works/{id}/rating` sends `public, max-age=10`. Send the ETag back in `If-None-Match`: when nothing changed, the answer is `304 Not Modified` with no body, so the page can reuse what it has. Staff, health, sign-in and error answers are `no-store`: never cache them.

### IDs in URLs
IDs are stable, never reused and never numbers. Use an ID exactly as an answer gave it.

| Thing | Example ID |
|---|---|
| State | `ocd-division/country:in/state:kl` |
| Lok Sabha seat | `ocd-division/country:in/state:kl/delimitation:2008/pc:12` |
| Assembly seat | `ocd-division/country:in/state:kl/delimitation:2008/ac:77` |
| Local body | `ocd-division/country:in/state:kl/mty:252224` (types: `gp`, `bp`, `dp`, `mty`, `mcorp`) |
| Ward | `ocd-division/country:in/state:kl/mty:252224/delimitation:2025/ward:1` |
| Person | `pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08` |
| Party | `pap-party:in/inc` |
| Election | `pap-election:eci/kl/2026-04/ac-general` |
| Contest | `pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77` |
| Affidavit | `pap-affidavit:eci/in/2024-04/pc-general#<seat>#<person>@undated` |
| Manifesto | `pap-manifesto:eci/in/2019-04/pc-general#pap-party:in/inc@en` |
| Promise | `pap-promise:eci/in/2019-04/pc-general#pap-party:in/inc@en#1` |
| Work | `pap-work:kl/mplads/ws-mp353-2024-2025-145306` |
| Source record | 12 hex characters, such as `e6ed15f05ab6` |

**Encoding IDs in a path:**
- **Place IDs** go into the path as they are (`/` and `:` are fine).
- **Every other ID** that holds `#`, `@`, `/` or spaces must be percent-encoded: `#` → `%23`, `@` → `%40`, `/` → `%2F`. In JavaScript, use `encodeURIComponent(id)`.
- In **query strings**, always encode: `?place=${encodeURIComponent(placeId)}`.

A person who was merged into another keeps working: their old ID answers with the kept person, whose own `id` is in the answer. Redirect the page to that `id`.

### Cross-origin calls (CORS)
- **Public API:** open to every origin, for reading.
- **Readers' addresses (`/api/v1/reader/`):** no CORS headers at all, although they are under `/api/v1/`. They hold private messages, so only our own website may use them, through its own server. A write from another origin gets `403 origin_not_allowed`.
- **Staff API (`/staff/v1/`):** open only to the console origins in `PAP_STAFF_ALLOWED_ORIGINS` (uploads: `PAP_UPLOAD_ALLOWED_ORIGINS`). `*` is ignored. On dev that is `http://localhost:3000`. Calls made by a server, not a browser, are not affected.
- **Sign-in calls (`/staff/v1/auth/`):** open only to the console origins in `PAP_AUTH_ALLOWED_ORIGINS`, with credentials (cookies). On dev that is `http://localhost:3000`. Any other origin gets `403 origin_not_allowed`.

### Rate limits
| What | Limit | Answer when exceeded |
|---|---|---|
| Reader codes (`/api/v1/reader/codes`, `/codes/confirm`) | 60 an hour per connection; to one email or phone: one a minute, 5 an hour, 10 a day | `429 too_many_requests` |
| Reader codes, over everyone | 250 emails and 200 text messages in 24 hours (server settings) | `503 daily_limit` |
| Other reader calls | 300 an hour per connection; 10 messages an hour per reader | `429 too_many_requests` |
| Sign-in (`/auth/login`, `/auth/login/mfa`) | 10 a minute per visitor, 20 an hour per account name | `429 too_many_requests` |
| Renewing a session (`/auth/refresh`) | 120 a minute per visitor | `429 too_many_requests` |
| Staff writes (`POST`, `PUT`, `PATCH`, `DELETE` on `/staff/v1/`) | 600 an hour per connection | `429 too_many_requests` |
| Data sheet uploads | 60 an hour per connection | `429 too_many_requests` |

A `429` may carry `error.details.retry_after_seconds` and a `Retry-After` header. Wait that long before trying again.

## 6. Errors

A failed call has `has_error: true`, `data: null`, and an `error` object:

```json
{ "code": "bad_request", "message": "limit must be 1-100 and offset 0 or more", "details": null }
```

- **`code`** is a fixed `snake_case` word. Switch on it in your code.
- **`message`** is plain English, written for people. On staff screens you can show it as it is.
- **`details`** is `null` or an object with more information, such as the fields that were refused.

Error text never contains stack traces, SQL or server names.

### Codes on every API

| HTTP | `code` | When |
|---|---|---|
| 400 | `bad_request` | A parameter or the body was refused. The message says which. |
| 401 | `unauthorised`, `token_invalid`, `session_ended` | Staff only: not signed in, or the token or session is no longer valid. |
| 403 | `forbidden` and others | You may not do this. The staff codes are in [section 27](#27-roles-and-permissions), the reader codes in [section 25](#25-readers-ratings-and-messages). |
| 404 | `not_found` | No record with that ID, or no such address. |
| 405 | `method_not_allowed` | Wrong method, such as `POST` to a read-only list. `details.allowed` lists the methods that work. |
| 409 | `shared_slug` | `GET /people/{key}`: more than one person has this slug; `details.people` lists their IDs. |
| 409 | various | Staff only: the change clashes with the current data ([section 29](#29-records-find-read-add-correct-withdraw)). |
| 410 | `gone` | This address was retired. The message says what replaced it. |
| 413 | `too_large` | Staff uploads: the file is too large. |
| 415 | `unsupported_media_type` | Staff uploads: the file type is not accepted. |
| 422 | various | Staff only: the change would break a rule. |
| 429 | `too_many_requests` | Rate limit. See [Rate limits](#rate-limits). |
| 500 | `server_error` | Something broke on the server. Nothing was saved. Try again; report it if it repeats. |
| 501 | `not_implemented` | The feature (for example `?on=`) is not built yet. |
| 503 | `unavailable` | The service or a part of it is off or not set up on this server. |

### Real examples

`400`: limit out of range

Response `400`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": null,
  "error": {
    "code": "bad_request",
    "details": null,
    "message": "limit must be 1-100 and offset 0 or more"
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/places?limit=500"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 400
}
```

`400`: `year` and `tenure` together

Response `400`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": null,
  "error": {
    "code": "bad_request",
    "details": null,
    "message": "send either year or tenure, not both"
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/people?year=2021&tenure=2021-2026"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 400
}
```

`405`: wrong method

Response `405`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": null,
  "error": {
    "code": "method_not_allowed",
    "details": {
      "allowed": [
        "GET"
      ]
    },
    "message": "Use GET for this address."
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/places"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 405
}
```

`501`: history not built yet

Response `501`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": null,
  "error": {
    "code": "not_implemented",
    "details": null,
    "message": "History (?on=YYYY-MM-DD) is not available yet; values are as of today."
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/places?on=2024-01-01"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 501
}
```

## 7. Code lists

These are the fixed codes the API sends and accepts. Always show a label for a code; never show the raw code to readers.

**Place types** (`type` on a place):

| Code | Meaning |
|---|---|
| `state` | A state or union territory |
| `lok_sabha_constituency` | A Lok Sabha (parliament) seat |
| `assembly_constituency` | An Assembly (state legislature) seat |
| `local_body` | A panchayat, municipality or corporation. `local_body_type` gives which: `gp` grama panchayat, `bp` block panchayat, `dp` district panchayat, `mty` municipality, `mcorp` municipal corporation |
| `ward` | A ward of a local body |
| `district` | A revenue district |

**Levels** (who holds an office, `level` on a holding; used by `?level=`):
`chief_minister`, `minister`, `mp`, `mla`, `local_body_head` (president, chairperson, mayor), `local_body_deputy` (vice president, vice chairperson, deputy mayor), `ward_member` (ward member or councillor), `other`. The directory and the representatives strip use `mp`, `mla`, `local_body_head` and `ward_member`.

**Election types** (`?election_type=`): `assembly`, `lok_sabha`, `local_body`. An election's own `type` keeps the ECI code, such as `ac_general` or `pc_general`: `assembly` matches every `ac_…` type and `lok_sabha` every `pc_…` type. Local body elections are not loaded yet.

**Promise and work status** (computed, never typed):

| Code | Show as | Rule |
|---|---|---|
| `no_record` | No official record yet | The default. Never "Not started". |
| `in_progress` | In progress | A sanction, order or progress report is linked, with no completion yet. |
| `stalled` | Stalled | A stop order; or the due date passed over 12 months ago and the last money event is over 12 months old (every event must have a date). Never without any event. For a promise: a linked work is stalled. |
| `modified` | Modified | A revised official order changed the scope or amount. |
| `completed` | Completed | A completion or utilisation certificate. For a promise: every linked work is completed, or there is an official completion report. |
| `dropped` | Dropped | An official cancellation. |

**Search types** (`?type=` on search): `place`, `person`, `promise`, `work`, `party`, `election`, `source`.

**Field observation kinds** (`?kind=`): `work_site_check`, `ward_sabha_visit`.

**Error report kinds** (`issue_kind`): `number_wrong`, `wrong_person_or_party`, `out_of_date`, `record_missing`, `translation`, `other`.

**Coverage** (the `coverage` list on a place says what is loaded): `available` or `not_added_yet`. When a value is missing, show the designed "Not added yet" or "Requested by RTI" state, never an empty screen.

### Source cards

Wherever a page lists documents ("Sources", "Evidence", a work's paper trail), each document is a **source card**:

```json
{
  "id": "11f1b85aeee2",
  "type": "affidavit_form_26",
  "title": { "en": "Affidavit, Test Candidate One" },
  "issued_by": { "en": "Test Office" },
  "official_reference": null,
  "document_on": "2031-05-05",
  "source_url": "https://example.org/pap-test/affidavit.pdf"
}
```

| Key | Meaning |
|---|---|
| `id` | The source's 12-character ID. Site page: `/source/{id}`. API: `GET /api/v1/records/{id}`. |
| `type` | The kind of document, such as `sanction_order`, `affidavit_form_26`, `manifesto`, `portal_report`, `press_release`, `form_20`, `member_list` or `other`. |
| `title`, `issued_by` | Text maps (`issued_by` may be `null`). |
| `official_reference` | The document's own number ("KWA/ALV/WO/2026/88"), or `null`. |
| `document_on` | The date on the document, or `null`. |
| `source_url` | The original link, or `null`. |

> **Note:** a "restricted, link only" source is never shown to the public. A card for one is left out of the list, and a single `source` field is `null`.

## 8. Who uses the platform: roles

Six kinds of people touch PAP. Only four of them have staff accounts.

| Role | Signs in? | What they do | 2FA |
|---|---|---|---|
| **Reader** | Only to send | The public. Reading needs nothing. To rate a work or send a private message, a reader proves an email (and a phone, when that is switched on) with a one-time code ([section 25](#25-readers-ratings-and-messages)). This is not a staff account and holds no role. | n/a |
| **Collector** | No | A research team member who fills the data collection workbook (Excel) from official documents. They never use the platform directly. | n/a |
| **Extractor** | Yes | Uploads a filled workbook to the platform (the data sheet upload, [section 38](#38-data-sheet-upload)). The loaded values go live with a **?**. | optional |
| **Checker** | Yes | Reviews what was loaded, with its source, and clicks **Verified** on each record ([section 30](#30-verified)). The **?** then drops. | optional |
| **Editor** | Yes | Corrects, adds, withdraws and restores records by hand ([section 29](#29-records-find-read-add-correct-withdraw)), and handles reference lists, readers' reports, RTI requests, person merges and file uploads. An edit never overwrites: it adds a new value with a reason, which shows a **?** until a checker verifies it. | **required** |
| **Admin** | Yes | Everything above, in every state, plus staff accounts and role grants ([section 28](#28-staff-accounts-admins)). | **required** |

**How a value moves through the roles:**

```mermaid
flowchart LR
    C[Collector<br/>fills the workbook] --> X[Extractor<br/>uploads it]
    X --> L["Value is live<br/>with a ?"]
    L --> K[Checker<br/>clicks Verified]
    K --> V["Value is live,<br/>verified (no ?)"]
    R[Reader<br/>reports an error] --> E[Editor<br/>corrects the value]
    E --> L
    V --> R
```

- **Nobody can sign up for staff work.** The database manager creates the first admin. Admins create every other account and grant its roles.
- **One person may hold several roles.** For example, a checker who is also an extractor. The platform does not stop a person from verifying their own upload. Keep the roles separate by team practice if that matters.
- **Roles are granted per state.** An editor for Kerala (`kl`) can change only Kerala records. National records (parties, fronts, state `in`) are open to every holder of the role. Only an admin can be national.
- **Statuses cannot be set by anyone.** No role can type a promise or work status or a total. They are always computed from the evidence.

The exact permission for every staff address is in [section 27](#27-roles-and-permissions).

## 9. How the frontend uses this API

There are two frontends. The **public website** uses only the public API. The **staff console** uses the staff API (and may read the public API to show how a page looks).

> **Rule:** the public website must never call `/staff/v1/`. Everything a reader sees comes from `/api/v1/`, so the site works with no private data path.

### Public website: which screen calls what

| Screen | Calls |
|---|---|
| Landing, search box | `GET /api/v1/search?q=` as the reader types (2 or more letters) |
| Place page (seat, local body, ward) | `GET /api/v1/places/{id}` for the header, counts, coverage and ward sabha visits; then `…/representatives` for the "who represents you" strip |
| Seat page, results | `GET /api/v1/places/{id}/elections`, then `GET /api/v1/contests/{id}` for one result |
| Seat page, past members | `GET /api/v1/places/{id}/terms` |
| Local body page | `GET /api/v1/places/{id}`, `…/wards` (ward grid), `…/composition` (seats per party), `…/terms` |
| Lists of places | `GET /api/v1/places?type=&parent=&within=&q=` |
| District page | `GET /api/v1/places/{district id}` and `GET /api/v1/places?parent={district id}` |
| People directory | `GET /api/v1/people?level=&party=&place=&year=&tenure=` |
| Person page | `GET /api/v1/people/{id}` (offices, elections, declaration summary, links, sources) |
| Person page, full declaration | `GET /api/v1/affidavits/{id}` (the ID from the person's `declaration.id`) |
| Person page, all declarations | `GET /api/v1/affidavits?person={id}` |
| Party list | `GET /api/v1/parties` (alphabetical, never ranked) |
| Party page | `GET /api/v1/parties/{id}` and `GET /api/v1/manifestos?issuer={party id}` |
| Election page | `GET /api/v1/elections/{id}`; all elections: `GET /api/v1/elections` |
| Manifesto page | `GET /api/v1/manifestos/{id}` and `GET /api/v1/promises?manifesto={id}` |
| Place page, promises | `GET /api/v1/manifestos?place={id}` and `GET /api/v1/promises?place={id}` (the status tabs use `meta.status_counts`) |
| Promise page | `GET /api/v1/promises/{id}` |
| Works list | `GET /api/v1/works?place=&status=&fund=&fy=&category=&proposed_by=` (the total is `meta.totals`) |
| Work page | `GET /api/v1/works/{id}`, then `GET /api/v1/observations?work={id}` for site checks |
| Ward sabha, see all | `GET /api/v1/observations?place={ward id}&kind=ward_sabha_visit` |
| Funds and debt | `GET /api/v1/funds?place={id}`, `GET /api/v1/loans?place={local body id}` |
| Source page | `GET /api/v1/records/{hash12}` |
| Constituency overview | `GET /api/v1/overview?place={id}` |
| "What changed" page and feeds | `GET /api/v1/changes?since=` |
| Work page, "Public opinion" box | `GET /api/v1/works/{id}/rating`; hide the box when `shown` is false |
| Rate, comment, report an error, right of reply | `GET /api/v1/reader/settings` first, then the calls in [section 25](#25-readers-ratings-and-messages) |
| "My messages" | `GET /api/v1/reader/messages` |
| Any empty state | `coverage` on `GET /api/v1/places/{id}` says whether a topic is "not added yet" |

**On every public page:**
- Show each fact's source, the "as of" date (`as_of`), and a **?** on unverified values.
- Keep ratings in their own box, labelled "Public opinion, not official record", away from the status and the figures.
- Link the "report an error" button to the form, passing the page path and the record's ID.
- Offer the same page in the other language (`en` and `ml`).
- Never rank, score or colour parties. Lists come in alphabetical or official order; keep that order.

### Staff console: the main flows

**Sign-in and session.** The access token lives in memory only. The refresh cookie keeps the session going for up to 12 hours.

```mermaid
sequenceDiagram
    autonumber
    participant U as Staff member
    participant C as Console
    participant A as API /staff/v1/auth
    U->>C: username or email + password
    C->>A: POST /login {login, password}
    alt 2FA is on for the account
        A-->>C: 200 {signed_in: false, mfa_required: true, mfa_token}
        U->>C: 6-digit code (or a recovery code)
        C->>A: POST /login/mfa {mfa_token, code}
    end
    A-->>C: 200 {signed_in: true, access, user}<br/>+ Set-Cookie: pap_refresh (httpOnly)
    C->>C: keep access token in memory<br/>check user.pending
    alt user.pending is not empty
        C->>U: show "change password" or "set up 2FA" screen first
    end
    loop every call
        C->>A: Authorization: Bearer <access>
    end
    Note over C,A: about 10 minutes later the access token expires
    C->>A: POST /refresh (cookie sent automatically)
    A-->>C: 200 {access} + a new cookie (the old one is now dead)
```

**First sign-in of a new account.** Until `user.pending` is empty, every other staff call answers `403` with the step as its code.

```mermaid
flowchart TD
    S[POST /auth/login] --> P{user.pending}
    P -- password_change_required --> PW[POST /auth/me/password<br/>current_password, new_password]
    PW --> P2{still pending?}
    P -- mfa_enrolment_required --> EN[POST /auth/me/mfa/enrol<br/>show QR code]
    P2 -- mfa_enrolment_required --> EN
    EN --> CF[POST /auth/me/mfa/confirm<br/>code → 10 recovery codes, shown once]
    CF --> OK[Ready: every allowed call works]
    P -- empty --> OK
    P2 -- empty --> OK
    P -- mfa_sign_in_required --> RE[Sign out, sign in again with the 2FA code]
```

**Correct a value, then verify it.** An editor's change and a checker's click are two different people's steps.

```mermaid
sequenceDiagram
    participant E as Editor
    participant K as Checker
    participant A as API /staff/v1
    participant P as Public site
    E->>A: GET /kinds/{kind}/records?q=  (find the record)
    E->>A: GET /records/{id}  (fields, sources, history, claim_ids)
    E->>A: PATCH /records/{id}?check=1  (preview the change)
    A-->>E: 200 {changed: before → after, saved: false}
    E->>A: PATCH /records/{id}  {values, reason, source, expected}
    A-->>E: 200 {saved: true}
    A-->>P: new value goes live with a ?
    K->>A: GET /unverified  (records still showing ?)
    K->>A: GET /records/{id}  (check value against the source)
    K->>A: POST /records/{id}/verify  {expected}
    A-->>P: the ? drops
```

**Upload a data sheet.** Check first, confirm, then upload the same file.

```mermaid
flowchart LR
    F[Choose .xlsx] --> CH[POST /collection-uploads/check]
    CH --> R{data.can_upload}
    R -- false --> FIX[Show the problems.<br/>No upload button.<br/>Fix the sheet and check again]
    R -- true --> W[Show headline, totals and warnings.<br/>Ask to confirm]
    W --> UP[POST /collection-uploads<br/>file + confirm_token]
    UP --> D{status}
    D -- 201 --> DONE[Show the upload report]
    D -- 400 confirmation_required --> CH
    D -- 422 rejected / checks_failed --> FIX
```

**Handle a reader's message.**

```mermaid
flowchart LR
    R[Reader: POST /api/v1/reader/messages] --> Q["Staff: GET /staff/v1/reports?type="]
    Q --> O[GET /reports/ref]
    O --> W{What is it?}
    W -- an error, and the reader is right --> ED[Correct the record<br/>PATCH /records/id] --> CL["POST /reports/ref/close<br/>resolution: corrected + claim_id"]
    W -- an error, but the record is right --> CL2["POST /reports/ref/close<br/>resolution: explained + note"]
    CL --> N[A dated public note appears on the record's page]
    CL2 --> N
    W -- a comment, or a right of reply --> RP[POST /reports/ref/reply<br/>emailed to the reader] --> CL3["POST /reports/ref/close<br/>resolution: answered"]
    W -- spam or abuse --> CL4["POST /reports/ref/close<br/>resolution: rejected"]
    CL3 --> Z[Nothing public]
    CL4 --> Z
    O -.-> RP
    O -.-> SRC[POST /reports/ref/sources<br/>keep the reader's link as a source]
```

**Merge two records of one person.**

```mermaid
flowchart LR
    MQ[GET /merge-queue<br/>loader's 'maybe the same person'] --> RS[POST /merge-queue/id/resolve<br/>match_existing / mint_new / reject]
    M[POST /merges<br/>from_person_id → into_person_id] --> P[Old ID now opens the kept person]
    P -.undo.-> RV[POST /merges/merge_id/reverse]
```

### Special notes for the console

> **Show only what the person can do.** Read `GET /staff/v1/auth/me` once after sign-in. It lists the person's roles and states. Hide buttons that their roles do not allow rather than letting them hit `403 role_required`.

> **Always preview writes.** Every staff write accepts `?check=1`. The server runs the whole change, answers with the before and after, and saves nothing. Use it for a "review your change" step.

> **Send `expected`.** Edit forms should send the `claim_id` of each field the person saw. If someone else changed that field in the meantime, the answer is `409 changed_meanwhile` and nothing is saved, so no one silently overwrites another person's work.

> **Every write needs a `reason`.** It is stored with the change and shown in the record's history.

> **Delete means withdraw.** A withdrawn record leaves every public page and total, but its history stays, and it can be restored.

> **One refresh at a time.** Two tabs refreshing with the same cookie at the same moment sign the person out, because the server treats the second use as a stolen cookie. Run one refresh and share its result between tabs.

---

# Part 2: Public API (`/api/v1/`)

Everything here is read-only, needs no key or sign-in, and is open to every origin. The one write is the readers' error report ([section 25](#25-readers-ratings-and-messages)).

## 10. Health checks

Two probes for load balancers and uptime monitors. They are never cached.

### `GET /health/`
Liveness: the API process answers. It does not touch the database, so a database outage does not restart healthy containers.

```bash
curl "https://pap-api.devwithpranav.in/health/"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "status": "ok"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/health/"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /health/ready/`
Readiness: the API's database answers. When it does not, the answer is `503 unavailable` with `details.checks` showing which part failed.

```bash
curl "https://pap-api.devwithpranav.in/health/ready/"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "checks": {
      "database": true
    },
    "status": "ok"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/health/ready/"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 11. Places

A **place** is a state, a Lok Sabha seat, an Assembly seat, a local body, a ward or a district. Seats and local bodies overlap; they do not nest. A ward belongs to one local body.

> **Note:** ward numbers changed in the 2025 delimitation. Never join wards on their number; use the ward ID, which carries the delimitation year.

### `GET /api/v1/places`
Lists places. **Paged.**

| Param | Meaning |
|---|---|
| `type` | Only this place type ([code list](#7-code-lists)), such as `assembly_constituency` or `ward`. |
| `parent` | Only the places directly below this place, such as the local bodies of a district or the wards of a local body. |
| `within` | Every place anywhere inside this place (not the place itself). |
| `q` | The English or Malayalam name contains this text (case ignored). |
| `lgd_code` | The place with this Local Government Directory code, exactly. |
| `eci_number` | Seats with this Election Commission number. Add `type`: an Assembly and a Lok Sabha seat can share a number. |
| `limit`, `offset` | Paging. |

Order: place type, then seat or ward number, then English name. Each item is a card: `head` is the current head (MP, MLA, president, mayor or ward member) for list cards, and `local_body_count` and `ward_count` are counts for seats.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places?limit=3"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "363a34a61fc24200db10a01f83d74291"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "delimitation_year": 2008,
      "head": null,
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:69",
      "lgd_code": null,
      "local_body": null,
      "local_body_count": 0,
      "local_body_type": null,
      "name": {
        "claim_id": "01a27da8-9c36-7202-9fa7-3df98eb2fe2b",
        "source": "583d4f4c94f0",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/03-DELIMITATION/01-FO-KERALA.pdf",
        "value": {
          "en": "Kaipamangalam",
          "ml": "കയ്പമംഗലം"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "number": 69,
      "seat_type": "ac",
      "slug": "kaipamangalam",
      "type": "assembly_constituency",
      "ward_count": 0
    },
    {
      "delimitation_year": 2008,
      "head": null,
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:72",
      "lgd_code": null,
      "local_body": null,
      "local_body_count": 0,
      "local_body_type": null,
      "name": {
        "claim_id": "01a27da8-9c3b-7c26-9bb3-f191f505cb98",
        "source": "583d4f4c94f0",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/03-DELIMITATION/01-FO-KERALA.pdf",
        "value": {
          "en": "Chalakudy",
          "ml": "ചാലക്കുടി"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "number": 72,
      "seat_type": "ac",
      "slug": "chalakudy",
      "type": "assembly_constituency",
      "ward_count": 0
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "next": "/api/v1/places?limit=3&offset=3",
    "self": "/api/v1/places?limit=3"
  },
  "meta": {
    "lang": "en",
    "limit": 3,
    "offset": 0,
    "total": 851
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

Filter examples:

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places?type=assembly_constituency&limit=2"
curl "https://pap-api.devwithpranav.in/api/v1/places?parent=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fpc%3A12&limit=3"
curl "https://pap-api.devwithpranav.in/api/v1/places?q=kalam&limit=3"
```

### `GET /api/v1/places/{id}`
The page of one place. `{id}` is the place ID as it is, with its slashes.

| Key | Meaning |
|---|---|
| `type`, `seat_type`, `number`, `delimitation_year`, `lgd_code` | What the place is. `seat_type` is `ac` or `pc` for seats. `lgd_code` is the official Local Government Directory code of a local body. |
| `name` | A fact (text map). |
| `slug` | The ASCII name for the page address. It is cosmetic: the ID is what resolves. |
| `lok_sabha_seat`, `assembly_seats`, `local_body`, `local_body_type`, `district` | The places it relates to. |
| `representatives` | Who represents it now. Each holding has `person`, `party` (a fact), `level`, `role`, `term`, `start_on`, `end_on`, `portfolio`, `is_current` and `for_place` (the place the office belongs to). |
| `summary` | Counts and money: local bodies, wards, people in office, works, completed works, promises, moving promises, debt, and `money` (sanctioned, released and spent paise). All computed. |
| `coverage` | What is loaded for this place by topic. Use it to show "Not added yet" or "Requested by RTI" instead of an empty section. Each item has `dataset`, `state`, `last_checked_at`, `recorded_for` (the place the state was recorded for) and `period` (`current`, a year or a term; added 20 December 2026). The current period's row is preferred. |
| `ward_sabha_visits` | A ward's latest ward sabha visits (see [observations](#19-field-observations)). |
| `check` | How many facts on the page are verified or not, and when they were last checked. |
| `updated_at` | When anything on the page last changed. |

An Assembly seat:

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "9783543009b351f3e6b4b24412ec4dc5"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "assembly_seats": [],
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 0,
      "verified_fact_count": 4
    },
    "coverage": [],
    "delimitation_year": 2008,
    "district": null,
    "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
    "lgd_code": null,
    "local_body": null,
    "local_body_type": null,
    "lok_sabha_seat": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
      "name": {
        "en": "Ernakulam",
        "ml": "എറണാകുളം"
      },
      "number": 12
    },
    "name": {
      "claim_id": "01a27da8-9c51-7351-b54d-0a2a8abcb680",
      "source": "e6ed15f05ab6",
      "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/statistical-report/10-Detailed_Results_1778164525.pdf",
      "value": {
        "en": "Kalamassery",
        "ml": "കളമശ്ശേരി"
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "number": 77,
    "representatives": [
      {
        "end_on": null,
        "for_place": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam",
            "ml": "എറണാകുളം"
          },
          "number": 12,
          "type": "lok_sabha_constituency"
        },
        "is_current": true,
        "level": "mp",
        "party": {
          "claim_id": "01a27da8-ae38-727a-995c-0d9235daef46",
          "source": "afc322dfed26",
          "source_url": "https://sansad.in/ls/members",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "person": {
          "id": "pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08",
          "name": {
            "en": "Hibi Eden",
            "ml": "ഹൈബി ഈഡൻ"
          },
          "photo": "https://pap-media.devwithpranav.in/e7b240c0a023f0e5419525c48a75a02a5fa7ed8c58150cda418d95257505f674.webp",
          "slug": "hibi-eden"
        },
        "portfolio": {
          "claim_id": "01a241c1-cd0c-7407-8b74-3a64132db6bb",
          "source": "fe0c7e37ce8f",
          "source_url": "https://sansad.in/ls/members",
          "value": {
            "en": "Member of Parliament (18th Lok Sabha)"
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "role": "mp",
        "start_on": {
          "claim_id": "01a27da8-ae39-770b-9e57-ef4f805f76d5",
          "source": "afc322dfed26",
          "source_url": "https://sansad.in/ls/members",
          "value": "2024-06-04",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "term": "2024"
      },
      {
        "end_on": null,
        "for_place": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
          "name": {
            "en": "Kalamassery",
            "ml": "കളമശ്ശേരി"
          },
          "number": 77,
          "type": "assembly_constituency"
        },
        "is_current": true,
        "level": "mla",
        "party": {
          "claim_id": "01a27da8-ae43-761b-8529-8c27170c09fc",
          "source": "0393c5e92b20",
          "source_url": "https://niyamasabha.org/codes/cmin-new.htm",
          "value": {
            "id": "pap-party:in/iuml",
            "short_name": {
              "en": "IUML"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "person": {
          "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
          "name": {
            "en": "V.E Abdul Gafoor",
            "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
          },
          "photo": "https://pap-media.devwithpranav.in/d3eb5cf97d03893d27b502a9a655b4d4c4242b0d41868d7ab56ad503979f915d.jpg",
          "slug": "v-e-abdul-gafoor"
        },
        "portfolio": {
          "claim_id": "01a241c1-ccab-7c9f-ae40-cb34d084a122",
          "source": "6a73424b8abc",
          "source_url": "https://www.niyamasabha.org/codes/members.htm",
          "value": {
            "en": "Minister for Fisheries, Harbour Engineering and Social Justice"
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "role": "mla",
        "start_on": {
          "claim_id": "01a241c1-ccaa-7dbe-8831-5ffcdf753c6c",
          "source": "6a73424b8abc",
          "source_url": "https://www.niyamasabha.org/codes/members.htm",
          "value": "2026-05-21",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "term": "2026"
      }
    ],
    "seat_type": "ac",
    "slug": "kalamassery",
    "summary": {
      "assembly_seat_count": 0,
      "completed_work_count": 0,
      "debt": null,
      "local_body_count": 6,
      "local_body_counts": {
        "gp": 4,
        "mty": 2
      },
      "money": {
        "released_paise": null,
        "sanctioned_paise": null,
        "spent_paise": null,
        "works_left_out": 0
      },
      "moving_promise_count": 0,
      "people_in_office": 168,
      "promise_count": 0,
      "ward_count": 164,
      "work_count": 18
    },
    "type": "assembly_constituency",
    "updated_at": "2026-12-16 07:02:11.469406+00:00",
    "ward_sabha_visits": []
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A local body (`GET /api/v1/places/ocd-division/country:in/state:kl/mty:252224`) and a ward have the same keys. In Malayalam (`?lang=ml`), only `meta.lang` changes, because every text map already holds both languages.

### `GET /api/v1/places/{id}/representatives`
Who represents a place: the "who represents you" strip. **Not paged.**

| Param | Meaning |
|---|---|
| `level` | Default: `mp,mla,local_body_head,ward_member` (the strip). `all` gives every level, including ministers and deputies. Or a comma list of [levels](#7-code-lists). |
| `year`, `tenure`, `election_type` | The shared [people filters](#people-filters-placeyeartenureelection_type). With `year` or `tenure`, past holders are listed too. |

`for_place` has a `slug`, and for a ward its `local_body`. `person` has `slug_is_shared`, as in [`GET /api/v1/people`](#get-apiv1people).

For a ward, the strip includes the ward member, the local body's head, the MLA and the MP whose seats overlap it.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/representatives"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "647c075e7c6f0955c764631224fee4a9"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "end_on": null,
      "for_place": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
        "name": {
          "en": "Ernakulam",
          "ml": "എറണാകുളം"
        },
        "number": 12,
        "type": "lok_sabha_constituency"
      },
      "is_current": true,
      "level": "mp",
      "party": {
        "claim_id": "01a27da8-ae38-727a-995c-0d9235daef46",
        "source": "afc322dfed26",
        "source_url": "https://sansad.in/ls/members",
        "value": {
          "id": "pap-party:in/inc",
          "short_name": {
            "en": "INC"
          }
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "person": {
        "id": "pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08",
        "name": {
          "en": "Hibi Eden",
          "ml": "ഹൈബി ഈഡൻ"
        },
        "photo": "https://pap-media.devwithpranav.in/e7b240c0a023f0e5419525c48a75a02a5fa7ed8c58150cda418d95257505f674.webp",
        "slug": "hibi-eden"
      },
      "portfolio": {
        "claim_id": "01a241c1-cd0c-7407-8b74-3a64132db6bb",
        "source": "fe0c7e37ce8f",
        "source_url": "https://sansad.in/ls/members",
        "value": {
          "en": "Member of Parliament (18th Lok Sabha)"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "role": "mp",
      "start_on": {
        "claim_id": "01a27da8-ae39-770b-9e57-ef4f805f76d5",
        "source": "afc322dfed26",
        "source_url": "https://sansad.in/ls/members",
        "value": "2024-06-04",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "term": "2024"
    },
    {
      "end_on": null,
      "for_place": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Kalamassery",
          "ml": "കളമശ്ശേരി"
        },
        "number": 77,
        "type": "assembly_constituency"
      },
      "is_current": true,
      "level": "mla",
      "party": {
        "claim_id": "01a27da8-ae43-761b-8529-8c27170c09fc",
        "source": "0393c5e92b20",
        "source_url": "https://niyamasabha.org/codes/cmin-new.htm",
        "value": {
          "id": "pap-party:in/iuml",
          "short_name": {
            "en": "IUML"
          }
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "person": {
        "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
        "name": {
          "en": "V.E Abdul Gafoor",
          "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
        },
        "photo": "https://pap-media.devwithpranav.in/d3eb5cf97d03893d27b502a9a655b4d4c4242b0d41868d7ab56ad503979f915d.jpg",
        "slug": "v-e-abdul-gafoor"
      },
      "portfolio": {
        "claim_id": "01a241c1-ccab-7c9f-ae40-cb34d084a122",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": {
          "en": "Minister for Fisheries, Harbour Engineering and Social Justice"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "role": "mla",
      "start_on": {
        "claim_id": "01a241c1-ccaa-7dbe-8831-5ffcdf753c6c",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": "2026-05-21",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "term": "2026"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/representatives"
  },
  "meta": {
    "lang": "en",
    "total": 2
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/places/{id}/wards`
A local body's ward grid: every ward with its current member and party. **Not paged.** Any place other than a local body answers `400`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/mty:252224/wards"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "dc84c8a142c02de8b6f52d0e60a978ab"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "id": "ocd-division/country:in/state:kl/mty:252224/delimitation:2025/ward:1",
      "member": {
        "id": "pap-person:01a241c1-d4a7-7b53-b66c-4ddd3207f542",
        "name": {
          "en": "Siji Gireesh",
          "ml": "സിജി ഗിരീഷ്"
        }
      },
      "number": 1,
      "party": {
        "id": "pap-party:in/cpi_m",
        "short_name": {
          "en": "CPI(M)"
        }
      }
    },
    {
      "id": "ocd-division/country:in/state:kl/mty:252224/delimitation:2025/ward:2",
      "member": {
        "id": "pap-person:01a241c1-d4af-726a-9448-47e53be6b4d1",
        "name": {
          "en": "Ali Thayyath",
          "ml": "അലി തയ്യത്ത്"
        }
      },
      "number": 2,
      "party": {
        "id": "pap-party:in/inc",
        "short_name": {
          "en": "INC"
        }
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/places/ocd-division/country:in/state:kl/mty:252224/wards"
  },
  "meta": {
    "lang": "en",
    "total": 46
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/places/{id}/composition`
Seats per party in a local body's current council, counted from its ward members. `party.id` is `null` with `independent: true` for independents, and with `independent: false` for members whose party is not on record. `majority_needed` is half the seats plus one. Before any council is loaded, every key is `null` and `parties` is empty.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/mty:252224/composition"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "87e83c1d51fe7cd66925b24e9a4de2c6"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "majority_needed": 24,
    "parties": [
      {
        "party": {
          "id": "pap-party:in/bjp",
          "short_name": {
            "en": "BJP"
          }
        },
        "seat_count": 1
      },
      {
        "party": {
          "id": "pap-party:in/cpi_m",
          "short_name": {
            "en": "CPI(M)"
          }
        },
        "seat_count": 11
      }
    ],
    "seat_total": 46,
    "term": "2025-2030"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/places/ocd-division/country:in/state:kl/mty:252224/composition"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/places/{id}/terms`
A seat's past and present members, newest term first. For a local body, the council terms that are loaded (term keys only). **Not paged.**

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/terms"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "af982984600831b0a53ad91016037c44"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "is_current": true,
      "party": {
        "claim_id": "01a27da8-ae43-761b-8529-8c27170c09fc",
        "source": "0393c5e92b20",
        "source_url": "https://niyamasabha.org/codes/cmin-new.htm",
        "value": {
          "id": "pap-party:in/iuml",
          "short_name": {
            "en": "IUML"
          }
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "person": {
        "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
        "name": {
          "en": "V.E Abdul Gafoor",
          "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
        },
        "slug": "v-e-abdul-gafoor"
      },
      "role": "mla",
      "start_on": {
        "claim_id": "01a241c1-ccaa-7dbe-8831-5ffcdf753c6c",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": "2026-05-21",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "term": "2026"
    },
    {
      "is_current": false,
      "party": {
        "claim_id": "01a289a2-c050-7657-836e-d51a09eaa634",
        "source": "a0005606cd3a",
        "source_url": "https://www.niyamasabha.org/codes/members%20-%2015kla.htm",
        "value": {
          "id": "pap-party:in/cpi_m",
          "short_name": {
            "en": "CPI(M)"
          }
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "person": {
        "id": "pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
        "name": {
          "en": "P Rajeeve",
          "ml": "പി. രാജീവ്"
        },
        "slug": "p-rajeeve"
      },
      "role": "mla",
      "start_on": {
        "claim_id": "01a289a2-c051-7e6b-b6f0-f602b9f6c628",
        "source": "a0005606cd3a",
        "source_url": "https://www.niyamasabha.org/codes/members%20-%2015kla.htm",
        "value": "2021-05-03",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "term": "2021"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/terms"
  },
  "meta": {
    "lang": "en",
    "total": 2
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/places/{id}/elections`
Every contest held for this seat, newest first, with full results. Same items as [`GET /api/v1/contests`](#get-apiv1contests). **Not paged.**

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/elections"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "8ad4f151fbf4d79d1b9a539a6d187976"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "candidates": [
        {
          "age_at_election": {
            "claim_id": "01a241c1-c4e9-7b89-a929-71dd5c3b617b",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": 49,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
          "declared_winner": {
            "claim_id": "01a241c1-c4e7-76ef-8736-e2d0bc6dbdfc",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": true,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "evm_votes": {
            "claim_id": "01a241c1-c4e5-7d1a-8e08-62304f6f4965",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 79661,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a241c1-c4e8-7b2a-9c69-ad7584fa489d",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "Adv. V E Abdul Gafoor",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a241c1-c4e8-70bd-996e-c7a34a5c6a4d",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": {
              "id": "pap-party:in/iuml",
              "short_name": {
                "en": "IUML"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
            "name": {
              "en": "V.E Abdul Gafoor",
              "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
            },
            "slug": "v-e-abdul-gafoor"
          },
          "position": 1,
          "postal_votes": {
            "claim_id": "01a241c1-c4e6-7f75-a753-f5ecf6b51ab3",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 945,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a241c1-c4e9-73ee-997d-3191f7f4de82",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "Ladder",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 49.35,
          "votes": {
            "claim_id": "01a241c1-c4e6-7213-a8ba-83518b6fc56a",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 80606,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        },
        {
          "age_at_election": {
            "claim_id": "01a241c1-c4f2-735b-9f4a-d0729821527d",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": 59,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
          "declared_winner": {
            "value": false
          },
          "evm_votes": {
            "claim_id": "01a241c1-c4ef-7ddc-9d31-f86a3c673739",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 63413,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a241c1-c4f1-7498-898d-a64432f829d5",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "P Rajeeve",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a241c1-c4f1-76a6-bb9a-44e50ab300c1",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": {
              "id": "pap-party:in/cpi_m",
              "short_name": {
                "en": "CPI(M)"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
            "name": {
              "en": "P Rajeeve",
              "ml": "പി. രാജീവ്"
            },
            "slug": "p-rajeeve"
          },
          "position": 2,
          "postal_votes": {
            "claim_id": "01a241c1-c4ef-7d9e-ba05-84b3f54bb52c",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 881,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a241c1-c4f2-798f-a261-af4a5299312b",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "Hammer, Sickle and Star",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 39.36,
          "votes": {
            "claim_id": "01a241c1-c4f0-78e7-8567-835c5a163720",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 64294,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        }
      ],
      "election": {
        "count_on": "2026-05-04",
        "id": "pap-election:eci/kl/2026-04/ac-general",
        "name": {
          "en": "Kerala Assembly 2026"
        },
        "year": 2026
      },
      "electors": {
        "claim_id": "01a241c1-c527-7371-917e-a84575f4650c",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 197775,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "margin_pct_points": 9.99,
      "margin_votes": 16312,
      "nota_votes": {
        "claim_id": "01a241c1-c526-711a-94af-0427629839e1",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 1319,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "rejected_votes": {
        "claim_id": "01a241c1-c528-7fbc-b68d-1643154c7532",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 133,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Kalamassery",
          "ml": "കളമശ്ശേരി"
        },
        "number": 77,
        "type": "ac"
      },
      "tendered_votes": {
        "claim_id": "01a241c1-c529-789f-b349-9f87b7728970",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 0,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "turnout_pct": 82.66,
      "valid_votes": {
        "claim_id": "01a241c1-c527-7e6a-85bc-1baf71af4597",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 162026,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "valid_votes_calculated": 162026,
      "votes_polled": {
        "claim_id": "01a241c1-c529-748c-b22e-bbb6ecfbc6ff",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 163478,
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    },
    {
      "candidates": [
        {
          "age_at_election": {
            "claim_id": "01a27da8-a52e-70a7-be36-6fd992910019",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 53,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2021-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
          "declared_winner": {
            "claim_id": "01a241c1-bf9d-76ab-95ee-d477b6c80ab7",
            "source": "7f86a9c07df7",
            "source_url": "https://www.ceo.kerala.gov.in/election-history",
            "value": true,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "evm_votes": {
            "claim_id": "01a27da8-a531-7600-8ac7-70afabd3efcd",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 75757,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a27da8-a52a-7dbc-b130-87ef5d7683be",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "P. RAJEEVE",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a27da8-a52c-7e65-aa34-39122ae47236",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": {
              "id": "pap-party:in/cpi_m",
              "short_name": {
                "en": "CPI(M)"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
            "name": {
              "en": "P Rajeeve",
              "ml": "പി. രാജീവ്"
            },
            "slug": "p-rajeeve"
          },
          "position": 1,
          "postal_votes": {
            "claim_id": "01a27da8-a533-7b8e-92a2-2ad7dbc2f9a5",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 1384,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a27da8-a52d-79ce-998a-50dffa74c059",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "Hammer, Sickle and Star",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 49.49,
          "votes": {
            "claim_id": "01a27da8-a534-752f-840f-b1d17b355f89",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 77141,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        },
        {
          "age_at_election": {
            "claim_id": "01a27da8-a543-791d-92cd-7e52679a887f",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 44,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2021-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
          "declared_winner": {
            "value": false
          },
          "evm_votes": {
            "claim_id": "01a27da8-a545-73c8-8373-e590a6bf1891",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 60829,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a27da8-a53e-7599-a6fd-d7d01144be51",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "V. E. ABDUL GAFOOR",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a27da8-a541-7426-ae2b-1137241ec85c",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": {
              "id": "pap-party:in/iuml",
              "short_name": {
                "en": "IUML"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
            "name": {
              "en": "V.E Abdul Gafoor",
              "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
            },
            "slug": "v-e-abdul-gafoor"
          },
          "position": 2,
          "postal_votes": {
            "claim_id": "01a27da8-a546-7e60-a6a8-802bfb2376f2",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 976,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a27da8-a542-7ec2-9947-feab239e0755",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "Ladder",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 39.65,
          "votes": {
            "claim_id": "01a27da8-a547-78f3-a471-b2619c295b62",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 61805,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        }
      ],
      "election": {
        "count_on": "2021-05-02",
        "id": "pap-election:eci/kl/2021-04/ac-general",
        "name": {
          "en": "Kerala Assembly 2021"
        },
        "year": 2021
      },
      "electors": {
        "claim_id": "01a27da8-9d68-74ea-825a-62d673a24666",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 201781,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "id": "pap-contest:eci/kl/2021-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "margin_pct_points": 9.84,
      "margin_votes": 15336,
      "nota_votes": {
        "claim_id": "01a27da8-9d69-7f53-be47-06b6a9a5c0a2",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 1518,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "rejected_votes": {
        "claim_id": "01a27da8-9d69-7459-a97a-1b5e45ef97c8",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 352,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Kalamassery",
          "ml": "കളമശ്ശേരി"
        },
        "number": 77,
        "type": "ac"
      },
      "tendered_votes": {
        "claim_id": "01a27da8-9d6a-761b-a5ad-31ef5469538a",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 4,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "turnout_pct": 77.42,
      "valid_votes": {
        "claim_id": "01a241c1-c00f-7802-836c-77e06d7d8327",
        "source": "7f86a9c07df7",
        "source_url": "https://www.ceo.kerala.gov.in/election-history",
        "value": 154345,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "valid_votes_calculated": 154345,
      "votes_polled": {
        "claim_id": "01a27da8-9d6b-7706-9781-37c0a23ce8bf",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 156215,
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/elections"
  },
  "meta": {
    "lang": "en",
    "total": 2
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 12. People

### `GET /api/v1/people`
The directory of people in office: one row per **holding** (a person in one office), not per person. **Paged.**

| Param | Meaning |
|---|---|
| `level` | One [level](#7-code-lists): `mp`, `mla`, `local_body_head` or `ward_member`. |
| `party` | A party ID, or `independent` for people a source calls independent. |
| `place`, `year`, `tenure`, `election_type` | The shared [people filters](#people-filters-placeyeartenureelection_type). |
| `limit`, `offset` | Paging. |

Each row can be linked without another request. `place` and `local_body` have a `slug`; when `place` is a ward it also has its own `local_body` (`id`, `name`, `slug`). `person.slug_is_shared` is `true` when another person has the same slug: link that person by ID.

Order: level (MP, MLA, head, ward member), then local body or place name, ward number, person name. Without `year` or `tenure`, only current holders are listed.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/people?limit=2"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "056658227fbacd0df2c6bc78e0d3b242"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "committee": null,
      "end_on": null,
      "is_current": true,
      "level": "mp",
      "local_body": null,
      "party": {
        "claim_id": "01a27da8-adf8-7b1a-8fe8-45df769c5f10",
        "source": "7e3f0bca7f66",
        "source_url": "https://mplads.mospi.gov.in/digigov/dashboard.html",
        "value": {
          "id": "pap-party:in/inc",
          "short_name": {
            "en": "INC"
          }
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "person": {
        "id": "pap-person:01a241c1-c810-739f-88a0-ad187e21d128",
        "name": {
          "en": "Benny Behanan",
          "ml": "ബെന്നി ബെഹനാൻ"
        },
        "photo": "https://pap-media.devwithpranav.in/125074c0adf23d3570a0a89dbadfeee52260da46a74d70a59297fdaaf4438600.webp",
        "slug": "benny-behanan",
        "slug_is_shared": false
      },
      "place": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:11",
        "name": {
          "en": "Chalakudy",
          "ml": "ചാലക്കുടി"
        },
        "number": 11,
        "slug": "chalakudy",
        "type": "lok_sabha_constituency"
      },
      "portfolio": {
        "claim_id": "01a241c1-cd05-757c-8793-6f0fd6cb9944",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": {
          "en": "Member of Parliament (18th Lok Sabha)"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "role": "mp",
      "start_on": {
        "claim_id": "01a27da8-adf8-7b61-8adf-241ccf934059",
        "source": "7e3f0bca7f66",
        "source_url": "https://mplads.mospi.gov.in/digigov/dashboard.html",
        "value": "2024-06-04",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "term": "2024"
    },
    {
      "committee": null,
      "end_on": null,
      "is_current": true,
      "level": "mp",
      "local_body": null,
      "party": {
        "claim_id": "01a27da8-ae38-727a-995c-0d9235daef46",
        "source": "afc322dfed26",
        "source_url": "https://sansad.in/ls/members",
        "value": {
          "id": "pap-party:in/inc",
          "short_name": {
            "en": "INC"
          }
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "person": {
        "id": "pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08",
        "name": {
          "en": "Hibi Eden",
          "ml": "ഹൈബി ഈഡൻ"
        },
        "photo": "https://pap-media.devwithpranav.in/e7b240c0a023f0e5419525c48a75a02a5fa7ed8c58150cda418d95257505f674.webp",
        "slug": "hibi-eden",
        "slug_is_shared": false
      },
      "place": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
        "name": {
          "en": "Ernakulam",
          "ml": "എറണാകുളം"
        },
        "number": 12,
        "slug": "ernakulam",
        "type": "lok_sabha_constituency"
      },
      "portfolio": {
        "claim_id": "01a241c1-cd0c-7407-8b74-3a64132db6bb",
        "source": "fe0c7e37ce8f",
        "source_url": "https://sansad.in/ls/members",
        "value": {
          "en": "Member of Parliament (18th Lok Sabha)"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "role": "mp",
      "start_on": {
        "claim_id": "01a27da8-ae39-770b-9e57-ef4f805f76d5",
        "source": "afc322dfed26",
        "source_url": "https://sansad.in/ls/members",
        "value": "2024-06-04",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "term": "2024"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "next": "/api/v1/people?limit=2&offset=2",
    "self": "/api/v1/people?limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "total": 813
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

Examples:

```bash
curl "https://pap-api.devwithpranav.in/api/v1/people?level=mla&limit=2"
curl "https://pap-api.devwithpranav.in/api/v1/people?level=mla&tenure=2016-2021&limit=2"
curl "https://pap-api.devwithpranav.in/api/v1/people?party=independent"
```

### `GET /api/v1/people/{id}`
One person's page.

| Key | Meaning |
|---|---|
| `name`, `gender` | Facts. |
| `slug`, `slug_is_shared` | The ASCII name for the page address. `slug_is_shared` is `true` when another person has the same one: link this person by ID. |
| `photo` | A link to the portrait (a small copy when the original is over 50 kB), or `null`. |
| `offices` | Every office held, current first. |
| `elections` | Every contest they stood in, with the result. |
| `declaration` | A summary of their latest affidavit: age, education, occupation, declared cases and convictions, asset and liability totals. The full affidavit is at [`GET /api/v1/affidavits/{declaration.id}`](#13-affidavits-declarations). |
| `affidavits` | Every affidavit they filed, as summaries. |
| `links` | Official profile pages and other links, each a fact. |
| `sources` | Source cards for the person page's Sources tab. |
| `coverage`, `check`, `updated_at` | As on a place. |

> **Note on merged people:** if `{id}` was merged into another person, the answer is the kept person, and their `id` differs from the one you asked for. Redirect the page to the new `id`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/people/pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "f24c5c85b15d040fcf70cea1eacb76cc"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "affidavits": [
      {
        "age": {
          "claim_id": "01a27da8-af7b-7241-b951-0506291bfd9b",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": 40,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "declared_case_count": {
          "claim_id": "01a27da8-af7e-72b3-ae2a-c707fc2a7a72",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": 8,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "declared_conviction_count": {
          "claim_id": "01a27da8-af7f-77b0-ac4b-c37244cb6b6a",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": 2,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "election": {
          "id": "pap-election:eci/in/2024-04/pc-general",
          "name": {
            "en": "Lok Sabha 2024"
          },
          "year": 2024
        },
        "filed_on": null,
        "highest_education": {
          "claim_id": "01a27da8-af7d-7714-a466-cc747a2e7223",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": "graduate",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated",
        "occupation": {
          "claim_id": "01a27da8-af7c-7171-8fb8-2cf749ef282b",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": {
            "en": "SOCIAL WORKER"
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "seat": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam",
            "ml": "എറണാകുളം"
          },
          "number": 12,
          "type": "pc"
        },
        "totals": {
          "assets_paise": null,
          "immovable_paise": null,
          "liabilities_paise": 429012200,
          "movable_paise": null
        }
      }
    ],
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 0,
      "verified_fact_count": 3
    },
    "coverage": {
      "affidavits": "available",
      "promises": "not_added_yet",
      "works": "not_added_yet"
    },
    "declaration": {
      "age": {
        "claim_id": "01a27da8-af7b-7241-b951-0506291bfd9b",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": 40,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "declared_case_count": {
        "claim_id": "01a27da8-af7e-72b3-ae2a-c707fc2a7a72",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": 8,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "declared_conviction_count": {
        "claim_id": "01a27da8-af7f-77b0-ac4b-c37244cb6b6a",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": 2,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "election": {
        "id": "pap-election:eci/in/2024-04/pc-general",
        "name": {
          "en": "Lok Sabha 2024"
        },
        "year": 2024
      },
      "filed_on": null,
      "highest_education": {
        "claim_id": "01a27da8-af7d-7714-a466-cc747a2e7223",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": "graduate",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated",
      "occupation": {
        "claim_id": "01a27da8-af7c-7171-8fb8-2cf749ef282b",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": {
          "en": "SOCIAL WORKER"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
        "name": {
          "en": "Ernakulam",
          "ml": "എറണാകുളം"
        },
        "number": 12,
        "type": "pc"
      },
      "totals": {
        "assets_paise": null,
        "immovable_paise": null,
        "liabilities_paise": 429012200,
        "movable_paise": null
      }
    },
    "elections": [
      {
        "contest_id": "pap-contest:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12",
        "declared_winner": true,
        "election": {
          "id": "pap-election:eci/in/2024-04/pc-general",
          "name": {
            "en": "Lok Sabha 2024"
          },
          "year": 2024
        },
        "party": {
          "claim_id": "01a241c1-cb35-7713-9b83-eb8c30ccf6bb",
          "source": "1ee42c856add",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "position": 1,
        "seat": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam",
            "ml": "എറണാകുളം"
          },
          "number": 12,
          "type": "pc"
        },
        "vote_share_pct": 52.97,
        "votes": {
          "claim_id": "01a241c1-cb32-78b7-9543-823dfb634ad8",
          "source": "1ee42c856add",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": 482317,
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      },
      {
        "contest_id": "pap-contest:eci/in/2019-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12",
        "declared_winner": true,
        "election": {
          "id": "pap-election:eci/in/2019-04/pc-general",
          "name": {
            "en": "Lok Sabha 2019"
          },
          "year": 2019
        },
        "party": {
          "claim_id": "01a241c1-c8df-775d-a084-bb50726604a2",
          "source": "48ac3a974d01",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "position": 1,
        "seat": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam",
            "ml": "എറണാകുളം"
          },
          "number": 12,
          "type": "pc"
        },
        "vote_share_pct": 50.79,
        "votes": {
          "claim_id": "01a241c1-c8db-7724-b759-d8548a702b95",
          "source": "48ac3a974d01",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": 491263,
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      }
    ],
    "gender": {
      "claim_id": "01a27da8-ae3c-7e96-8818-d4f4f4a0fa20",
      "source": "afc322dfed26",
      "source_url": "https://sansad.in/ls/members",
      "value": "male",
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "id": "pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08",
    "links": [
      {
        "kind": "official_profile_page",
        "url": {
          "claim_id": "01a27da8-af3d-79b1-b0e5-624e3706d852",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": "https://affidavit.eci.gov.in/show-profile/eyJpdiI6IlJQQTJ2ZHRSZHl3U0ZaVmR2U3NmWEE9PSIsInZhbHVlIjoibEJPYW10ODZXSExtNTNDUHFybEZRdz09IiwibWFjIjoiNzY4OWM0NDE3ODZkZTY0MWM2OTFhODBmNjU1YmVlMGJiYzc1ZTYwNTkzZDFhMWExYmYxOTEzZGM1YzM4YWFmOCIsInRhZyI6Ii…",
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      }
    ],
    "name": {
      "en": {
        "claim_id": "01a27da8-ae3a-7201-b740-f93fc6120d76",
        "source": "afc322dfed26",
        "source_url": "https://sansad.in/ls/members",
        "value": "Hibi Eden",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "ml": {
        "claim_id": "01a27da8-ae3b-7fbf-9bbb-09b914e4db8f",
        "source": "afc322dfed26",
        "source_url": "https://sansad.in/ls/members",
        "value": "ഹൈബി ഈഡൻ",
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    },
    "offices": [
      {
        "committee": null,
        "end_on": null,
        "is_current": true,
        "level": "mp",
        "party": {
          "claim_id": "01a27da8-ae38-727a-995c-0d9235daef46",
          "source": "afc322dfed26",
          "source_url": "https://sansad.in/ls/members",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "place": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam",
            "ml": "എറണാകുളം"
          },
          "number": 12,
          "type": "lok_sabha_constituency"
        },
        "portfolio": {
          "claim_id": "01a241c1-cd0c-7407-8b74-3a64132db6bb",
          "source": "fe0c7e37ce8f",
          "source_url": "https://sansad.in/ls/members",
          "value": {
            "en": "Member of Parliament (18th Lok Sabha)"
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "role": "mp",
        "start_on": {
          "claim_id": "01a27da8-ae39-770b-9e57-ef4f805f76d5",
          "source": "afc322dfed26",
          "source_url": "https://sansad.in/ls/members",
          "value": "2024-06-04",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "term": "2024"
      },
      {
        "committee": null,
        "end_on": "2024-06-05",
        "is_current": false,
        "level": "mp",
        "party": {
          "claim_id": "01a289a2-c0fd-7a34-81c0-a97a99867bd3",
          "source": "a24aa056221e",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "place": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam",
            "ml": "എറണാകുളം"
          },
          "number": 12,
          "type": "lok_sabha_constituency"
        },
        "portfolio": null,
        "role": "mp",
        "start_on": {
          "claim_id": "01a289a2-c0fe-7496-ad3b-5b39d0a20b62",
          "source": "a24aa056221e",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": "2019-05-25",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "term": "2019"
      }
    ],
    "photo": "https://pap-media.devwithpranav.in/e7b240c0a023f0e5419525c48a75a02a5fa7ed8c58150cda418d95257505f674.webp",
    "slug": "hibi-eden",
    "sources": [
      {
        "document_on": "2024-06-05",
        "id": "e5e36f326577",
        "issued_by": {
          "en": "President's Secretariat, Rashtrapati Bhavan"
        },
        "official_reference": null,
        "source_url": "https://presidentofindia.gov.in/press_releases/press-communique-15",
        "title": {
          "en": "Press communique: President dissolves the 17th Lok Sabha (5 June 2024)"
        },
        "type": "press_release"
      },
      {
        "document_on": null,
        "id": "fe0c7e37ce8f",
        "issued_by": {
          "en": "Lok Sabha Secretariat"
        },
        "official_reference": null,
        "source_url": "https://sansad.in/ls/members",
        "title": {
          "en": "Members of Lok Sabha"
        },
        "type": "official_roster"
      }
    ],
    "updated_at": "2026-12-04 15:52:25.974895+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/people/pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 13. Affidavits (declarations)

An affidavit is the declaration a candidate files with the Election Commission (Form 26). The API shows only what was declared.

> **Required note:** whenever criminal cases are shown, also show: "A pending case is not a conviction." Cases come only from affidavits, never from news.

### `GET /api/v1/affidavits?person={id}`
A person's affidavits, newest first, as summaries. `person` is required (`400` without it). **Not paged.**

```bash
curl "https://pap-api.devwithpranav.in/api/v1/affidavits?person=pap-person%3A01a241c1-c8d6-7176-994d-312a76fc8a08"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "98c17a040533765cdc044bf97564bfc4"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "age": {
        "claim_id": "01a27da8-af7b-7241-b951-0506291bfd9b",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": 40,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "declared_case_count": {
        "claim_id": "01a27da8-af7e-72b3-ae2a-c707fc2a7a72",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": 8,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "declared_conviction_count": {
        "claim_id": "01a27da8-af7f-77b0-ac4b-c37244cb6b6a",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": 2,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "election": {
        "id": "pap-election:eci/in/2024-04/pc-general",
        "name": {
          "en": "Lok Sabha 2024"
        },
        "year": 2024
      },
      "filed_on": null,
      "highest_education": {
        "claim_id": "01a27da8-af7d-7714-a466-cc747a2e7223",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": "graduate",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated",
      "occupation": {
        "claim_id": "01a27da8-af7c-7171-8fb8-2cf749ef282b",
        "source": "a5663f20510e",
        "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
        "value": {
          "en": "SOCIAL WORKER"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
        "name": {
          "en": "Ernakulam",
          "ml": "എറണാകുളം"
        },
        "number": 12,
        "type": "pc"
      },
      "totals": {
        "assets_paise": null,
        "immovable_paise": null,
        "liabilities_paise": 429012200,
        "movable_paise": null
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/affidavits?person=pap-person%3A01a241c1-c8d6-7176-994d-312a76fc8a08"
  },
  "meta": {
    "lang": "en",
    "total": 1
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/affidavits/{id}`
The full declaration: personal details, education, occupation, assets, liabilities, criminal cases as declared, totals, and the source. Affidavit IDs contain `#` and `@`; encode the whole ID (`encodeURIComponent`).

| Key | Meaning |
|---|---|
| `name_in_affidavit`, `age`, `occupation`, `highest_education`, `filed_on` | Facts, as declared. |
| `education` | The education lines declared. |
| `assets`, `liabilities` | Each declared item, with its value in paise. |
| `cases` | Each declared criminal case: status (pending or convicted), sections, court. |
| `totals` | Asset and liability totals, computed from the lines. |
| `declared_case_count`, `declared_conviction_count` | As declared. |
| `person`, `party`, `seat`, `election`, `source` | What it belongs to and the document it comes from. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/affidavits/pap-affidavit:eci/in/2024-04/pc-general%23ocd-division/country:in/state:kl/delimitation:2008/pc:12%23pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08%40undated"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "b41c8f07ca36b54d9e6d0eb8c5927e46"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "age": {
      "claim_id": "01a27da8-af7b-7241-b951-0506291bfd9b",
      "source": "a5663f20510e",
      "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
      "value": 40,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "assets": [
      {
        "amount_paise": {
          "claim_id": "01a27da8-b053-7bd4-a44a-21713935e6e3",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": 480000000,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "description": null,
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated#asset:immovable-inherited-current-market-value:self",
        "is_subtotal": true,
        "kind": "immovable",
        "owner": "self",
        "type": null
      },
      {
        "amount_paise": {
          "claim_id": "01a27da8-b04d-7008-b07d-a5108bc1eb8f",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": 0,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "description": null,
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated#asset:immovable-self-acquired-current-market-value:self",
        "is_subtotal": true,
        "kind": "immovable",
        "owner": "self",
        "type": null
      }
    ],
    "cases": [
      {
        "case_number": {
          "claim_id": "01a27da8-b171-76b9-a4f1-993ae949e1c2",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": "CC 1036/2021",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "convicted": null,
        "court": null,
        "court_check": null,
        "declared_status": {
          "claim_id": "01a27da8-b171-76c2-b8f2-b9098f2b2aab",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": "pending",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated#case:cc-1036-2021",
        "police_station": null,
        "sections": null,
        "sentence": null
      },
      {
        "case_number": {
          "claim_id": "01a27da8-b16b-7aac-b71c-164b173c893f",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": "CC 1041/2021",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "convicted": null,
        "court": null,
        "court_check": null,
        "declared_status": {
          "claim_id": "01a27da8-b16b-73e7-b066-a7d84713a35f",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": "pending",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated#case:cc-1041-2021",
        "police_station": null,
        "sections": null,
        "sentence": null
      }
    ],
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 0,
      "verified_fact_count": 6
    },
    "declared_case_count": {
      "claim_id": "01a27da8-af7e-72b3-ae2a-c707fc2a7a72",
      "source": "a5663f20510e",
      "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
      "value": 8,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "declared_conviction_count": {
      "claim_id": "01a27da8-af7f-77b0-ac4b-c37244cb6b6a",
      "source": "a5663f20510e",
      "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
      "value": 2,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "education": [
      {
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated#education:21e8145ea6b6",
        "institution": {
          "claim_id": "01a27da8-afed-74cd-b21f-8104e253719d",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": {
            "en": "SACRED HEART COLLEGE THEVARA"
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "qualification": {
          "claim_id": "01a27da8-afec-7a50-b33f-c7863641db07",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": {
            "en": "BACHELOR OF COMMERCE"
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "year": {
          "claim_id": "01a27da8-afed-72d0-a9c9-6da4a453e365",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": "2003 - 2004",
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      }
    ],
    "election": {
      "id": "pap-election:eci/in/2024-04/pc-general",
      "name": {
        "en": "Lok Sabha 2024"
      },
      "year": 2024
    },
    "filed_on": null,
    "highest_education": {
      "claim_id": "01a27da8-af7d-7714-a466-cc747a2e7223",
      "source": "a5663f20510e",
      "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
      "value": "graduate",
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated",
    "liabilities": [
      {
        "amount_paise": {
          "claim_id": "01a27da8-b0a6-787f-b637-df231adbe8c5",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": 0,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "description": null,
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated#liability:government-dues-total:self",
        "owner": "self",
        "type": "government_dues"
      },
      {
        "amount_paise": {
          "claim_id": "01a27da8-b0aa-7c31-a0c2-2c646ce27a51",
          "source": "a5663f20510e",
          "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
          "value": 429012200,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "description": null,
        "id": "pap-affidavit:eci/in/2024-04/pc-general#ocd-division/country:in/state:kl/delimitation:2008/pc:12#pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated#liability:loans-from-banks-financial-institutions-and-others-total:self",
        "owner": "self",
        "type": null
      }
    ],
    "name_in_affidavit": {
      "claim_id": "01a27da8-af7a-795c-a90d-cc4875d49713",
      "source": "a5663f20510e",
      "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
      "value": "HIBI EDEN",
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "occupation": {
      "claim_id": "01a27da8-af7c-7171-8fb8-2cf749ef282b",
      "source": "a5663f20510e",
      "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
      "value": {
        "en": "SOCIAL WORKER"
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "party": {
      "claim_id": "01a241c1-cb35-7713-9b83-eb8c30ccf6bb",
      "source": "1ee42c856add",
      "source_url": "https://www.eci.gov.in/statistical-reports",
      "value": {
        "id": "pap-party:in/inc",
        "short_name": {
          "en": "INC"
        }
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "person": {
      "id": "pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08",
      "name": {
        "en": "Hibi Eden",
        "ml": "ഹൈബി ഈഡൻ"
      },
      "photo": "https://pap-media.devwithpranav.in/e7b240c0a023f0e5419525c48a75a02a5fa7ed8c58150cda418d95257505f674.webp",
      "slug": "hibi-eden"
    },
    "seat": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
      "name": {
        "en": "Ernakulam",
        "ml": "എറണാകുളം"
      },
      "number": 12,
      "type": "pc"
    },
    "source": {
      "document_on": null,
      "id": "a5663f20510e",
      "issued_by": {
        "en": "Election Commission of India (affidavit.eci.gov.in)"
      },
      "official_reference": null,
      "source_url": "https://affidavit.eci.gov.in/affidavit-pdf-download/eyJpdiI6IkVHb3p4R1hPZkczd3JiQ2w1WEkxb3c9PSIsInZhbHVlIjoiWjA0bXNoR0tvUHdTamV2UStaQjZSZ2xuV0xweWY4NEdSbDFDQmlMdDNLS0hTV3BTZDVDNjNjV1BZdXAvVW1ZQjNqKzhxM0RHeEM4MVc4TTMvb29OYlYwek5qWHN0MHY0VzJO…",
      "title": {
        "en": "Form 26 affidavit, Hibi Eden, 12 Ernakulam, Lok Sabha 2024 (file PC12_1.pdf)"
      },
      "type": "affidavit_form_26"
    },
    "totals": {
      "assets_paise": null,
      "immovable_paise": null,
      "liabilities_paise": 429012200,
      "movable_paise": null
    },
    "updated_at": "2026-12-16 07:02:11.469406+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/affidavits/pap-affidavit:eci/in/2024-04/pc-general%23ocd-division/country:in/state:kl/delimitation:2008/pc:12%23pap-person:01a241c1-c8d6-7176-994d-312a76fc8a08@undated"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 14. Parties

Parties are always listed in **alphabetical order** of their short name. They are never ranked, scored or coloured differently.

### `GET /api/v1/parties`
Every party with its seat counts. A front counts the seats of the parties in it today. **Not paged.** `meta.independents.seats` counts members a source calls independent, and `meta.party_not_on_record.seats` those whose party has no source yet: never add the two together.

| Param | Meaning |
|---|---|
| `place` | Count seats only inside this place. |
| `year` | Count the seats held at any point in this year, for example `2022`. |
| `tenure` | The same for a span of years, for example `2021-2026`. Not together with `year`. |
| `election_type` | `assembly`, `lok_sabha` or `local_body`. |

Without `year` or `tenure`, the seats are today's. With one of them:

- A seat counts once for a party, even when the period touches two of its terms.
- A seat that changed hands counts for each party that held it, so the counts can add up to more than the number of seats. This always happens in an election year: 2026 touches the 2021 and the 2026 Assembly.
- A front has the seats of the parties that were in it at any point in the period.
- A year with no office holders on record answers `200` with empty `seats`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/parties"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "46ae486e95d56e72d741898f07f56421"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "id": "pap-party:in/aaap",
      "name": {
        "en": "AAAP"
      },
      "seats": {},
      "short_name": {
        "en": "AAAP"
      },
      "slug": "aaap"
    },
    {
      "id": "pap-party:in/apoi",
      "name": {
        "en": "APoI"
      },
      "seats": {},
      "short_name": {
        "en": "APoI"
      },
      "slug": "apoi"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/parties"
  },
  "meta": {
    "lang": "en",
    "total": 36
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/parties/{id}`
One party or front: its seats, its current MPs, MLAs and local body heads in `representatives`, its fronts (a party) or member parties (a front) with dates, and the manifestos it issued. `kind` says which it is. A front counts the seats and holders of the parties in it today (changed 22 December 2026).

| Param | Meaning |
|---|---|
| `place`, `year`, `tenure`, `election_type` | Narrow the `representatives`. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/parties/pap-party:in/aaap"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "8d8f9b900c64b2c9ffc6948a350ec93d"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "id": "pap-party:in/aaap",
    "name": {
      "claim_id": "01a241c1-c4da-7dad-be50-1f51acaeb6e4",
      "source": "392c817257bf",
      "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
      "value": {
        "en": "AAAP"
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "representatives": [],
    "seats": {},
    "short_name": {
      "claim_id": "01a241c1-c4da-7dad-be50-1f51acaeb6e4",
      "source": "392c817257bf",
      "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
      "value": {
        "en": "AAAP"
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "slug": "aaap"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/parties/pap-party:in/aaap"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 15. Elections and contests

An **election** is one poll, such as the 2026 Kerala Assembly general election. A **contest** is one seat's race in it, with every candidate.

### `GET /api/v1/elections`
Every election we hold results for, newest first. **Not paged.**

| Param | Meaning |
|---|---|
| `year`, `tenure` | The election year, or a range of years. |
| `election_type` | `assembly`, `lok_sabha` or `local_body`. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/elections"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "4038943e70c841001aba6c5398a239fa"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "authority": "eci",
      "count_on": "2026-05-04",
      "id": "pap-election:eci/kl/2026-04/ac-general",
      "name": {
        "en": "Kerala Assembly 2026"
      },
      "poll_on": "2026-04-09",
      "type": "ac_general",
      "year": 2026
    },
    {
      "authority": "eci",
      "count_on": "2024-06-04",
      "id": "pap-election:eci/in/2024-04/pc-general",
      "name": {
        "en": "Lok Sabha 2024"
      },
      "poll_on": "2024-04-26",
      "type": "pc_general",
      "year": 2024
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/elections"
  },
  "meta": {
    "lang": "en",
    "total": 5
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/elections/{id}`
One election with all its contests.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/elections/pap-election:eci/kl/2026-04/ac-general"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "8a51f6f686077d0926501882c5da1373"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "authority": "eci",
    "contests": [
      {
        "election": {
          "count_on": "2026-05-04",
          "id": "pap-election:eci/kl/2026-04/ac-general",
          "name": {
            "en": "Kerala Assembly 2026"
          },
          "year": 2026
        },
        "electors": {
          "claim_id": "01a27da8-9cf2-72a4-9de4-123c1fd38f27",
          "source": "5d9232300b52",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC074.pdf",
          "value": 180412,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:74",
        "margin_pct_points": 19.27,
        "margin_votes": 28434,
        "nota_votes": {
          "claim_id": "01a241c1-c444-7b7a-bb64-9d3a688c4fe6",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": 845,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "rejected_votes": {
          "claim_id": "01a27da8-9cf4-7a81-be4c-36f642ace99d",
          "source": "5d9232300b52",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC074.pdf",
          "value": 293,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "seat": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:74",
          "name": {
            "en": "Perumbavoor",
            "ml": "പെരുമ്പാവൂർ"
          },
          "number": 74,
          "type": "ac"
        },
        "tendered_votes": {
          "claim_id": "01a27da8-9cf5-7d4f-9745-330227f308ef",
          "source": "5d9232300b52",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC074.pdf",
          "value": 0,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "turnout_pct": 81.94,
        "valid_votes": null,
        "valid_votes_calculated": 146684,
        "votes_polled": {
          "claim_id": "01a27da8-9cf7-7b30-a201-437366706ceb",
          "source": "5d9232300b52",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC074.pdf",
          "value": 147822,
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      },
      {
        "election": {
          "count_on": "2026-05-04",
          "id": "pap-election:eci/kl/2026-04/ac-general",
          "name": {
            "en": "Kerala Assembly 2026"
          },
          "year": 2026
        },
        "electors": {
          "claim_id": "01a27da8-9cfa-776e-9966-3ed7128306ed",
          "source": "4f7b1a0c3250",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC075.pdf",
          "value": 170480,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:75",
        "margin_pct_points": 28.28,
        "margin_votes": 37008,
        "nota_votes": {
          "claim_id": "01a241c1-c4af-7053-8199-aa75abc60484",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": 666,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "rejected_votes": {
          "claim_id": "01a27da8-9cfc-7ebc-820f-c6980c845a1b",
          "source": "4f7b1a0c3250",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC075.pdf",
          "value": 221,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "seat": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:75",
          "name": {
            "en": "Angamaly",
            "ml": "അങ്കമാലി"
          },
          "number": 75,
          "type": "ac"
        },
        "tendered_votes": {
          "claim_id": "01a27da8-9cfd-7736-af85-276520093c84",
          "source": "4f7b1a0c3250",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC075.pdf",
          "value": 3,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "turnout_pct": 76.88,
        "valid_votes": null,
        "valid_votes_calculated": 130182,
        "votes_polled": {
          "claim_id": "01a27da8-9cff-7a79-8fdd-9daa6a300b73",
          "source": "4f7b1a0c3250",
          "source_url": "https://www.ceo.kerala.gov.in/ceokerala/pdf/govt_orders/legislative-assembly-2026/form-20/AC075.pdf",
          "value": 131069,
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      }
    ],
    "count_on": "2026-05-04",
    "id": "pap-election:eci/kl/2026-04/ac-general",
    "name": {
      "en": "Kerala Assembly 2026"
    },
    "type": "ac_general",
    "year": 2026
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/elections/pap-election:eci/kl/2026-04/ac-general"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/contests`
Contests with their totals. **Not paged.**

| Param | Meaning |
|---|---|
| `election` | Only this election's contests. |
| `place` | Only these seats (one seat ID or a comma list; each matches exactly). |
| `year`, `tenure`, `election_type` | As for elections. |

`seat` has a `slug`, and for a ward its `local_body`. Each candidate's `person` has `slug_is_shared`, as in [`GET /api/v1/people`](#get-apiv1people).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/contests?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fac%3A77"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "1264f989df96738311eba65af43eb6fd"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "candidates": [
        {
          "age_at_election": {
            "claim_id": "01a241c1-c4e9-7b89-a929-71dd5c3b617b",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": 49,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
          "declared_winner": {
            "claim_id": "01a241c1-c4e7-76ef-8736-e2d0bc6dbdfc",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": true,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "evm_votes": {
            "claim_id": "01a241c1-c4e5-7d1a-8e08-62304f6f4965",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 79661,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a241c1-c4e8-7b2a-9c69-ad7584fa489d",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "Adv. V E Abdul Gafoor",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a241c1-c4e8-70bd-996e-c7a34a5c6a4d",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": {
              "id": "pap-party:in/iuml",
              "short_name": {
                "en": "IUML"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
            "name": {
              "en": "V.E Abdul Gafoor",
              "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
            },
            "slug": "v-e-abdul-gafoor"
          },
          "position": 1,
          "postal_votes": {
            "claim_id": "01a241c1-c4e6-7f75-a753-f5ecf6b51ab3",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 945,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a241c1-c4e9-73ee-997d-3191f7f4de82",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "Ladder",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 49.35,
          "votes": {
            "claim_id": "01a241c1-c4e6-7213-a8ba-83518b6fc56a",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 80606,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        },
        {
          "age_at_election": {
            "claim_id": "01a241c1-c4f2-735b-9f4a-d0729821527d",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": 59,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
          "declared_winner": {
            "value": false
          },
          "evm_votes": {
            "claim_id": "01a241c1-c4ef-7ddc-9d31-f86a3c673739",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 63413,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a241c1-c4f1-7498-898d-a64432f829d5",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "P Rajeeve",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a241c1-c4f1-76a6-bb9a-44e50ab300c1",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": {
              "id": "pap-party:in/cpi_m",
              "short_name": {
                "en": "CPI(M)"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
            "name": {
              "en": "P Rajeeve",
              "ml": "പി. രാജീവ്"
            },
            "slug": "p-rajeeve"
          },
          "position": 2,
          "postal_votes": {
            "claim_id": "01a241c1-c4ef-7d9e-ba05-84b3f54bb52c",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 881,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a241c1-c4f2-798f-a261-af4a5299312b",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "Hammer, Sickle and Star",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 39.36,
          "votes": {
            "claim_id": "01a241c1-c4f0-78e7-8567-835c5a163720",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 64294,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        }
      ],
      "election": {
        "count_on": "2026-05-04",
        "id": "pap-election:eci/kl/2026-04/ac-general",
        "name": {
          "en": "Kerala Assembly 2026"
        },
        "year": 2026
      },
      "electors": {
        "claim_id": "01a241c1-c527-7371-917e-a84575f4650c",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 197775,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "margin_pct_points": 9.99,
      "margin_votes": 16312,
      "nota_votes": {
        "claim_id": "01a241c1-c526-711a-94af-0427629839e1",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 1319,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "rejected_votes": {
        "claim_id": "01a241c1-c528-7fbc-b68d-1643154c7532",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 133,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Kalamassery",
          "ml": "കളമശ്ശേരി"
        },
        "number": 77,
        "type": "ac"
      },
      "tendered_votes": {
        "claim_id": "01a241c1-c529-789f-b349-9f87b7728970",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 0,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "turnout_pct": 82.66,
      "valid_votes": {
        "claim_id": "01a241c1-c527-7e6a-85bc-1baf71af4597",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 162026,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "valid_votes_calculated": 162026,
      "votes_polled": {
        "claim_id": "01a241c1-c529-748c-b22e-bbb6ecfbc6ff",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 163478,
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    },
    {
      "candidates": [
        {
          "age_at_election": {
            "claim_id": "01a27da8-a52e-70a7-be36-6fd992910019",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 53,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2021-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
          "declared_winner": {
            "claim_id": "01a241c1-bf9d-76ab-95ee-d477b6c80ab7",
            "source": "7f86a9c07df7",
            "source_url": "https://www.ceo.kerala.gov.in/election-history",
            "value": true,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "evm_votes": {
            "claim_id": "01a27da8-a531-7600-8ac7-70afabd3efcd",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 75757,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a27da8-a52a-7dbc-b130-87ef5d7683be",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "P. RAJEEVE",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a27da8-a52c-7e65-aa34-39122ae47236",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": {
              "id": "pap-party:in/cpi_m",
              "short_name": {
                "en": "CPI(M)"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
            "name": {
              "en": "P Rajeeve",
              "ml": "പി. രാജീവ്"
            },
            "slug": "p-rajeeve"
          },
          "position": 1,
          "postal_votes": {
            "claim_id": "01a27da8-a533-7b8e-92a2-2ad7dbc2f9a5",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 1384,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a27da8-a52d-79ce-998a-50dffa74c059",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "Hammer, Sickle and Star",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 49.49,
          "votes": {
            "claim_id": "01a27da8-a534-752f-840f-b1d17b355f89",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 77141,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        },
        {
          "age_at_election": {
            "claim_id": "01a27da8-a543-791d-92cd-7e52679a887f",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 44,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "candidacy_id": "pap-candidacy:eci/kl/2021-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
          "declared_winner": {
            "value": false
          },
          "evm_votes": {
            "claim_id": "01a27da8-a545-73c8-8373-e590a6bf1891",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 60829,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "name_on_ballot": {
            "claim_id": "01a27da8-a53e-7599-a6fd-d7d01144be51",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "V. E. ABDUL GAFOOR",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "party": {
            "claim_id": "01a27da8-a541-7426-ae2b-1137241ec85c",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": {
              "id": "pap-party:in/iuml",
              "short_name": {
                "en": "IUML"
              }
            },
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "person": {
            "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
            "name": {
              "en": "V.E Abdul Gafoor",
              "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
            },
            "slug": "v-e-abdul-gafoor"
          },
          "position": 2,
          "postal_votes": {
            "claim_id": "01a27da8-a546-7e60-a6a8-802bfb2376f2",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 976,
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "symbol": {
            "claim_id": "01a27da8-a542-7ec2-9947-feab239e0755",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": "Ladder",
            "verified": true,
            "verified_by": "research-team-offline-check"
          },
          "vote_share_pct": 39.65,
          "votes": {
            "claim_id": "01a27da8-a547-78f3-a471-b2619c295b62",
            "source": "deef23efef21",
            "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
            "value": 61805,
            "verified": true,
            "verified_by": "research-team-offline-check"
          }
        }
      ],
      "election": {
        "count_on": "2021-05-02",
        "id": "pap-election:eci/kl/2021-04/ac-general",
        "name": {
          "en": "Kerala Assembly 2021"
        },
        "year": 2021
      },
      "electors": {
        "claim_id": "01a27da8-9d68-74ea-825a-62d673a24666",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 201781,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "id": "pap-contest:eci/kl/2021-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "margin_pct_points": 9.84,
      "margin_votes": 15336,
      "nota_votes": {
        "claim_id": "01a27da8-9d69-7f53-be47-06b6a9a5c0a2",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 1518,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "rejected_votes": {
        "claim_id": "01a27da8-9d69-7459-a97a-1b5e45ef97c8",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 352,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Kalamassery",
          "ml": "കളമശ്ശേരി"
        },
        "number": 77,
        "type": "ac"
      },
      "tendered_votes": {
        "claim_id": "01a27da8-9d6a-761b-a5ad-31ef5469538a",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 4,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "turnout_pct": 77.42,
      "valid_votes": {
        "claim_id": "01a241c1-c00f-7802-836c-77e06d7d8327",
        "source": "7f86a9c07df7",
        "source_url": "https://www.ceo.kerala.gov.in/election-history",
        "value": 154345,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "valid_votes_calculated": 154345,
      "votes_polled": {
        "claim_id": "01a27da8-9d6b-7706-9781-37c0a23ce8bf",
        "source": "deef23efef21",
        "source_url": "https://www.ceo.kerala.gov.in/pdf/GE-2021/statistical_report.pdf",
        "value": 156215,
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/contests?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fac%3A77"
  },
  "meta": {
    "lang": "en",
    "total": 2
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/contests/{id}`
One contest with every candidate.

| Key | Meaning |
|---|---|
| `electors`, `votes_polled`, `valid_votes`, `rejected_votes`, `nota_votes`, `tendered_votes` | Official totals (facts). |
| `valid_votes_calculated` | The sum of the candidates' votes, given for every contest with candidate votes. **`valid_votes` and this field both leave out NOTA.** `valid_votes` is the figure printed in the official document and is `null` when that document is not loaded, so use `valid_votes_calculated` to compare contests. |
| `turnout_pct`, `margin_votes`, `margin_pct_points` | Computed. The margin is `null` when no winner or not every candidate's votes are recorded. |
| `candidates[].position` | The rank by votes. Equal votes share a position. `null` when the candidate's votes are not recorded. |
| `candidates` | Every candidate, in result order, with person, party, votes, vote share and whether they won. |
| `candidates[].declared_winner` | A fact with `value` `true` for the recorded winner, `{"value": false}` for a candidate who did not win, `null` when no result is recorded. The candidate with the most votes is never assumed to be the winner. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/contests/pap-contest:eci/kl/2026-04/ac-general%23ocd-division/country:in/state:kl/delimitation:2008/ac:77"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "518bf864c6a95ad3c28aef33c7e45b52"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "candidates": [
      {
        "age_at_election": {
          "claim_id": "01a241c1-c4e9-7b89-a929-71dd5c3b617b",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": 49,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
        "declared_winner": {
          "claim_id": "01a241c1-c4e7-76ef-8736-e2d0bc6dbdfc",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": true,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "evm_votes": {
          "claim_id": "01a241c1-c4e5-7d1a-8e08-62304f6f4965",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 79661,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "name_on_ballot": {
          "claim_id": "01a241c1-c4e8-7b2a-9c69-ad7584fa489d",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": "Adv. V E Abdul Gafoor",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "party": {
          "claim_id": "01a241c1-c4e8-70bd-996e-c7a34a5c6a4d",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": {
            "id": "pap-party:in/iuml",
            "short_name": {
              "en": "IUML"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "person": {
          "id": "pap-person:01a241c1-bfa8-7edc-b6b4-37f3823324d6",
          "name": {
            "en": "V.E Abdul Gafoor",
            "ml": "വി. ഇ. അബ്ദുൽ ഗഫൂർ"
          },
          "slug": "v-e-abdul-gafoor"
        },
        "position": 1,
        "postal_votes": {
          "claim_id": "01a241c1-c4e6-7f75-a753-f5ecf6b51ab3",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 945,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "symbol": {
          "claim_id": "01a241c1-c4e9-73ee-997d-3191f7f4de82",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": "Ladder",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "vote_share_pct": 49.35,
        "votes": {
          "claim_id": "01a241c1-c4e6-7213-a8ba-83518b6fc56a",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 80606,
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      },
      {
        "age_at_election": {
          "claim_id": "01a241c1-c4f2-735b-9f4a-d0729821527d",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": 59,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
        "declared_winner": {
          "value": false
        },
        "evm_votes": {
          "claim_id": "01a241c1-c4ef-7ddc-9d31-f86a3c673739",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 63413,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "name_on_ballot": {
          "claim_id": "01a241c1-c4f1-7498-898d-a64432f829d5",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": "P Rajeeve",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "party": {
          "claim_id": "01a241c1-c4f1-76a6-bb9a-44e50ab300c1",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": {
            "id": "pap-party:in/cpi_m",
            "short_name": {
              "en": "CPI(M)"
            }
          },
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "person": {
          "id": "pap-person:01a241c1-bf95-7bc3-a937-d1c12240b75d",
          "name": {
            "en": "P Rajeeve",
            "ml": "പി. രാജീവ്"
          },
          "slug": "p-rajeeve"
        },
        "position": 2,
        "postal_votes": {
          "claim_id": "01a241c1-c4ef-7d9e-ba05-84b3f54bb52c",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 881,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "symbol": {
          "claim_id": "01a241c1-c4f2-798f-a261-af4a5299312b",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": "Hammer, Sickle and Star",
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "vote_share_pct": 39.36,
        "votes": {
          "claim_id": "01a241c1-c4f0-78e7-8567-835c5a163720",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 64294,
          "verified": true,
          "verified_by": "research-team-offline-check"
        }
      }
    ],
    "election": {
      "count_on": "2026-05-04",
      "id": "pap-election:eci/kl/2026-04/ac-general",
      "name": {
        "en": "Kerala Assembly 2026"
      },
      "year": 2026
    },
    "electors": {
      "claim_id": "01a241c1-c527-7371-917e-a84575f4650c",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 197775,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
    "margin_pct_points": 9.99,
    "margin_votes": 16312,
    "nota_votes": {
      "claim_id": "01a241c1-c526-711a-94af-0427629839e1",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 1319,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "rejected_votes": {
      "claim_id": "01a241c1-c528-7fbc-b68d-1643154c7532",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 133,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "seat": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Kalamassery",
        "ml": "കളമശ്ശേരി"
      },
      "number": 77,
      "type": "ac"
    },
    "tendered_votes": {
      "claim_id": "01a241c1-c529-789f-b349-9f87b7728970",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 0,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "turnout_pct": 82.66,
    "valid_votes": {
      "claim_id": "01a241c1-c527-7e6a-85bc-1baf71af4597",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 162026,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "valid_votes_calculated": 162026,
    "votes_polled": {
      "claim_id": "01a241c1-c529-748c-b22e-bbb6ecfbc6ff",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 163478,
      "verified": true,
      "verified_by": "research-team-offline-check"
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/contests/pap-contest:eci/kl/2026-04/ac-general%23ocd-division/country:in/state:kl/delimitation:2008/ac:77"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 16. Manifestos

### `GET /api/v1/manifestos`
Manifestos, with each one's promise count and counts per computed status. Issuers are in alphabetical order. **Paged.**

| Param | Meaning |
|---|---|
| `issuer` | A party or front ID. |
| `election` | An election ID. |
| `place` | Only manifestos with promises for places inside this place. Finds nothing today: see [`GET /api/v1/promises`](#get-apiv1promises). |
| `limit`, `offset` | Paging. |

`topics` counts each manifesto's promises per topic (`code`, `label`, `count`), topics in alphabetical order and promises without a topic last (`code` is `null`).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/manifestos"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "4b7f06a5992343c2b7d5ed2c90a193ca"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "election": {
        "id": "pap-election:eci/in/2019-04/pc-general",
        "name": {
          "en": "Lok Sabha 2019"
        },
        "year": 2019
      },
      "id": "pap-manifesto:eci/in/2019-04/pc-general#pap-party:in/inc@en",
      "issued_on": {
        "claim_id": "01a289a2-d016-7183-9877-2c5d1dc86376",
        "source": "974ac9c67aca",
        "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
        "value": "2019-04-02",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "issuer": {
        "id": "pap-party:in/inc",
        "kind": "party",
        "name": {
          "en": "INC"
        }
      },
      "language": {
        "claim_id": "01a289a2-d017-7b25-b010-6844cc61b612",
        "source": "974ac9c67aca",
        "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
        "value": "en",
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "page_count": {
        "claim_id": "01a289a2-d017-78ef-af75-be3c726de298",
        "source": "974ac9c67aca",
        "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
        "value": 4,
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "promise_count": 15,
      "scope": null,
      "source": {
        "document_on": "2019-04-02",
        "id": "974ac9c67aca",
        "issued_by": {
          "en": "Indian National Congress (All India Congress Committee)"
        },
        "official_reference": null,
        "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
        "title": {
          "en": "Key Pledges – Congress Manifesto, Lok Sabha Elections 2019 (English)"
        },
        "type": "manifesto"
      },
      "status_counts": {
        "no_record": 15
      },
      "title": {
        "claim_id": "01a289a2-d016-752b-b0bf-07ef08d2c10f",
        "source": "974ac9c67aca",
        "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
        "value": {
          "en": "Key Pledges – Congress Manifesto, Lok Sabha Elections 2019"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/manifestos"
  },
  "meta": {
    "lang": "en",
    "limit": 50,
    "offset": 0,
    "total": 1
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/manifestos/{id}`
One manifesto: details, source, and its promises counted per topic. List its promises with `GET /api/v1/promises?manifesto={id}`. Manifesto IDs contain `#`; encode the whole ID.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/manifestos/pap-manifesto:eci/in/2019-04/pc-general%23pap-party:in/inc%40en"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "c108f28239bba277e884e41555074c06"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 0,
      "verified_fact_count": 5
    },
    "election": {
      "id": "pap-election:eci/in/2019-04/pc-general",
      "name": {
        "en": "Lok Sabha 2019"
      },
      "year": 2019
    },
    "how_obtained": {
      "claim_id": "01a289a2-d018-7cca-bc8a-3d921d85724f",
      "source": "974ac9c67aca",
      "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
      "value": "online",
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "id": "pap-manifesto:eci/in/2019-04/pc-general#pap-party:in/inc@en",
    "issued_on": {
      "claim_id": "01a289a2-d016-7183-9877-2c5d1dc86376",
      "source": "974ac9c67aca",
      "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
      "value": "2019-04-02",
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "issuer": {
      "id": "pap-party:in/inc",
      "kind": "party",
      "name": {
        "en": "INC"
      }
    },
    "language": {
      "claim_id": "01a289a2-d017-7b25-b010-6844cc61b612",
      "source": "974ac9c67aca",
      "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
      "value": "en",
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "page_count": {
      "claim_id": "01a289a2-d017-78ef-af75-be3c726de298",
      "source": "974ac9c67aca",
      "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
      "value": 4,
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "promise_count": 15,
    "scope": null,
    "source": {
      "document_on": "2019-04-02",
      "id": "974ac9c67aca",
      "issued_by": {
        "en": "Indian National Congress (All India Congress Committee)"
      },
      "official_reference": null,
      "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
      "title": {
        "en": "Key Pledges – Congress Manifesto, Lok Sabha Elections 2019 (English)"
      },
      "type": "manifesto"
    },
    "status_counts": {
      "no_record": 15
    },
    "title": {
      "claim_id": "01a289a2-d016-752b-b0bf-07ef08d2c10f",
      "source": "974ac9c67aca",
      "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
      "value": {
        "en": "Key Pledges – Congress Manifesto, Lok Sabha Elections 2019"
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "topics": [
      {
        "code": "agriculture",
        "count": 1,
        "label": {
          "en": "Agriculture",
          "ml": "കൃഷി"
        }
      },
      {
        "code": "education",
        "count": 1,
        "label": {
          "en": "Education",
          "ml": "വിദ്യാഭ്യാസം"
        }
      }
    ],
    "updated_at": "2026-12-18 14:51:11.771563+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/manifestos/pap-manifesto:eci/in/2019-04/pc-general%23pap-party:in/inc@en"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 17. Promises

A promise is one line of a manifesto. Its **status is computed** from linked evidence, never typed ([code list](#7-code-lists)):

```mermaid
flowchart LR
    N["No official record yet<br/>(default)"] --> I[In progress]
    I --> S[Stalled]
    I --> M[Modified]
    I --> C[Completed]
    S --> I
    I --> D[Dropped]
    N --> D
```

- **In progress:** a sanction, order or progress report is linked, and there is no completion.
- **Stalled:** no money event for 12 months after the due date, or a stop order.
- **Modified:** a revised official order changed the scope or amount, or the promise was delivered in a documented different form.
- **Completed:** every linked work is completed, or there is an official completion report.
- **Dropped:** an official cancellation.
- **Quantified promises** ("500 homes") show documented progress as a fraction (`progress`) and stay In progress until the target is reached.
- A work is linked to a promise only when a document or the proposer names it. Links are never guessed.

> **Note:** a government's own claim ("97% of promises done") is a separate record (`government_statements`). Show it beside the documented status, never merged into it.

### `GET /api/v1/promises`
Promises with their computed status. **Paged.**

| Param | Meaning |
|---|---|
| `place` | Promises for places inside this place. |
| `manifesto` | One manifesto's promises. |
| `issuer` | A party or front ID: only the promises of its manifestos. |
| `election` | An election ID: only the promises of its manifestos. |
| `topic` | A topic code. |
| `status` | One status code. Any other value answers `400`. |
| `limit`, `offset` | Paging. |

Filters can be combined, for example one party's housing promises: `?issuer=pap-party:in/inc&topic=housing`.

`meta.status_counts` counts every status **before** the `status` filter, so status tabs can show their numbers.

> **Note:** `place` finds only promises whose document names the place. The manifestos on record are a party's or front's promises for the whole state or country and name no place, so today `place` finds none, and a manifesto's `scope` is `null`. We never guess a place. To show the promises behind a representative, use `?person=`: it gives the promises of the manifestos that person stood on.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/promises?limit=2"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "352f5e6fe6cefb8fe5ff26287589313d"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "evidence_count": 0,
      "id": "pap-promise:eci/in/2019-04/pc-general#pap-party:in/inc@en#1",
      "issuer": {
        "id": "pap-party:in/inc",
        "name": {
          "en": "INC"
        }
      },
      "manifesto_id": "pap-manifesto:eci/in/2019-04/pc-general#pap-party:in/inc@en",
      "number": 1,
      "progress": null,
      "status": "no_record",
      "target_quantity": null,
      "target_unit": null,
      "text": {
        "claim_id": "01a289a2-f2a5-7ecb-bac1-d0e6cb7b4119",
        "source": "974ac9c67aca",
        "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
        "value": {
          "en": "Minimum Income Guarantee To Eliminate Poverty Or Nyuntam Aay Yojana (NYAY): To ensure a life of dignity to all Indians, Congress will introduce the Nyuntam Aay Yojana (NYAY) under which Rs. 72,000/year will be transferred to the poorest 20 …"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "topic": {
        "code": "social_welfare",
        "label": {
          "en": "Social welfare",
          "ml": "സാമൂഹ്യക്ഷേമം"
        }
      }
    },
    {
      "evidence_count": 0,
      "id": "pap-promise:eci/in/2019-04/pc-general#pap-party:in/inc@en#2",
      "issuer": {
        "id": "pap-party:in/inc",
        "name": {
          "en": "INC"
        }
      },
      "manifesto_id": "pap-manifesto:eci/in/2019-04/pc-general#pap-party:in/inc@en",
      "number": 2,
      "progress": null,
      "status": "no_record",
      "target_quantity": null,
      "target_unit": null,
      "text": {
        "claim_id": "01a289a2-f2a9-7983-aefa-06b6434fb606",
        "source": "974ac9c67aca",
        "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
        "value": {
          "en": "Jobs Revolution: To the youth of India, Congress pledges to make jobs our no.1 priority, both in the public and private sector. We will ensure 34 lakh jobs in the public sector by; a. Filling all 4 lakh central government vacancies before M…"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      },
      "topic": {
        "code": "employment",
        "label": {
          "en": "Employment",
          "ml": "തൊഴിൽ"
        }
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "next": "/api/v1/promises?limit=2&offset=2",
    "self": "/api/v1/promises?limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "status_counts": {
      "no_record": 2451
    },
    "total": 2451
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/promises/{id}`
One promise with its evidence, linked works, timeline, places and the government's statements.

| Key | Meaning |
|---|---|
| `status` | Computed status code. |
| `progress` | For a quantified promise: documented progress against `target_quantity` and `target_unit`. `null` otherwise. |
| `evidence` | The documents and works that decide the status, each with a source card. |
| `timeline` | Dated events (sanction, progress, completion) in order. |
| `government_statements` | Government claims, shown beside the status. |
| `places`, `topic`, `department`, `due_on`, `manifesto`, `manifesto_page` | Context. |

A real promise from the dev server (its evidence is not loaded yet):

```bash
curl "https://pap-api.devwithpranav.in/api/v1/promises/pap-promise:eci/in/2019-04/pc-general%23pap-party:in/inc%40en%231"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "5ee78b9e229f2bb5ccee93f9308180cb"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 0,
      "verified_fact_count": 2
    },
    "department": null,
    "due_on": null,
    "evidence": [],
    "evidence_count": 0,
    "government_statements": [],
    "id": "pap-promise:eci/in/2019-04/pc-general#pap-party:in/inc@en#1",
    "issuer": {
      "id": "pap-party:in/inc",
      "name": {
        "en": "INC"
      }
    },
    "manifesto": {
      "id": "pap-manifesto:eci/in/2019-04/pc-general#pap-party:in/inc@en",
      "issuer": {
        "id": "pap-party:in/inc",
        "name": {
          "en": "INC"
        }
      },
      "title": {
        "en": "Key Pledges – Congress Manifesto, Lok Sabha Elections 2019"
      }
    },
    "manifesto_id": "pap-manifesto:eci/in/2019-04/pc-general#pap-party:in/inc@en",
    "manifesto_page": 2,
    "number": 1,
    "places": [],
    "progress": null,
    "status": "no_record",
    "target_quantity": null,
    "target_unit": null,
    "text": {
      "claim_id": "01a289a2-f2a5-7ecb-bac1-d0e6cb7b4119",
      "source": "974ac9c67aca",
      "source_url": "https://manifesto.inc.in/assets/key-pledges-english-2019.pdf",
      "value": {
        "en": "Minimum Income Guarantee To Eliminate Poverty Or Nyuntam Aay Yojana (NYAY): To ensure a life of dignity to all Indians, Congress will introduce the Nyuntam Aay Yojana (NYAY) under which Rs. 72,000/year will be transferred to the poorest 20 …"
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "timeline": [],
    "topic": {
      "code": "social_welfare",
      "label": {
        "en": "Social welfare",
        "ml": "സാമൂഹ്യക്ഷേമം"
      }
    },
    "updated_at": "2026-12-18 14:51:11.771563+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/promises/pap-promise:eci/in/2019-04/pc-general%23pap-party:in/inc@en%231"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A promise with evidence (test data):

Request (test data):

```http
GET /api/v1/promises/pap-promise:test/m1/1
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
ETag: "dab2ede7fe857ad3f1a103f84ad97d37"
Cache-Control: public, max-age=60, stale-while-revalidate=300
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 1,
      "verified_fact_count": 0
    },
    "department": null,
    "due_on": null,
    "evidence": [],
    "evidence_count": 0,
    "government_statements": [],
    "id": "pap-promise:test/m1/1",
    "issuer": {
      "id": "pap-party:in/aaa",
      "name": {
        "en": "AAA"
      }
    },
    "manifesto": {
      "id": "pap-manifesto:test/m1",
      "issuer": {
        "id": "pap-party:in/aaa",
        "name": {
          "en": "AAA"
        }
      },
      "title": null
    },
    "manifesto_id": "pap-manifesto:test/m1",
    "manifesto_page": null,
    "number": 1,
    "places": [],
    "progress": null,
    "status": "no_record",
    "target_quantity": null,
    "target_unit": null,
    "text": {
      "claim_id": "01a28a8d-3ef8-734f-ae61-e9a8be4f7891",
      "source": "6c6c430078d6",
      "source_url": "https://example.test/order.pdf",
      "value": {
        "en": "Promise 1"
      },
      "verified": false,
      "verified_by": null
    },
    "timeline": [],
    "topic": null,
    "updated_at": "2026-12-18 19:07:22.130301+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/promises/pap-promise:test/m1/1"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 18. Works

A **work** is a public project (a road, a building) paid from a fund. Its status follows the same rules as promises.

> **Note:** works that span several seats (KIIFB statewide projects, for example) have `is_multi_seat: true`. They are left out of per-seat totals so nothing is counted twice.

> **Note:** MLA fund (ADS/SDF) release and spend data is not public. For those works, show the sanctioned amount only, with a "Requested by RTI" state, not an empty screen.

### `GET /api/v1/works`
Works with their money and computed status. **Paged.**

| Param | Meaning |
|---|---|
| `place` | Works in places inside this place. (`local_body` is accepted as another name for it.) `none` gives the works that still wait for a place. |
| `status` | One status code. |
| `fund` | A fund scheme ID (`pap-scheme:in/mplads`) or a fund group (`mp_fund`). |
| `fy` | The financial year of sanction: `2025` or `2025-26`. |
| `category` | A work category code: `normal_others`, `repair_and_renovation` or `trust_and_society` (the MPLADS work categories). |
| `department` | An `id` from `GET /api/v1/works/departments`. Unknown: `400`. |
| `proposed_by` | A person ID (`pap-person:…`): the works that person proposed, with or without a place. The ID of a merged record gives the kept person's works. Unknown: `404`. |
| `limit`, `offset` | Paging. |

`meta.totals.sanctioned_paise` is the sum of the known sanctioned amounts of every matching work (not just this page). It is `null` when no amount is known. Multi-seat works are left out, and a work in a place split between Assembly seats counts by the seat's share of the electors. `meta.totals.works_left_out` is the number of works with an amount that is not in the total: multi-seat works, and works in a split place whose electors are not on record. A work whose `is_multi_seat` is `null` counts as lying in one seat.

`carried_out_by` is the office's readable name. `carried_out_by_in_source` is the name exactly as the source prints it. They differ only for MPLADS district authorities. For example, `ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)` is shown as `District Collector, Ernakulam`.

> **Note:** on 29 December 2026, 370 MPLADS works have no `financial_year_start` and no `sanctioned_paise`. They are only recommended: the MPLADS list gives a recommended date and amount, and "NA" as the sanction date. A recommended amount is not a sanctioned one, so it is not shown as one. Their status is `no_record`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/works?limit=2"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "f7fd7c9e9e11bc29fcd4f7c4bd78cbe1"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "carried_out_by": {
        "en": "ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)"
      },
      "category": null,
      "due_on": null,
      "financial_year_start": 2024,
      "fund": {
        "group": "mp_fund",
        "id": "pap-scheme:in/mplads",
        "name": {
          "en": "Members of Parliament Local Area Development Scheme"
        }
      },
      "id": "pap-work:kl/mplads/ws-mp353-2024-2025-145306",
      "is_multi_seat": false,
      "project_reference": "WS/MP353/2024-2025/145306",
      "proposed_by": null,
      "released_paise": null,
      "sanctioned_paise": null,
      "spent_paise": null,
      "spent_pct_of_released": null,
      "status": "no_record",
      "title": {
        "claim_id": "01a27da8-b87a-7a66-bea0-edba50a6ffde",
        "source": "67b0865c5f58",
        "source_url": "https://mplads.mospi.gov.in/digigov/dashboard.html",
        "value": {
          "en": "2 lap tops for Panchayathu U.P School- Vellaramkallu, Kalloorkkadu G.P, Muvatupuzha Block"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    },
    {
      "carried_out_by": {
        "en": "THRISSUR(DISTRICT COLLECTOR THRISSUR_IDA)"
      },
      "category": null,
      "due_on": null,
      "financial_year_start": 2025,
      "fund": {
        "group": "mp_fund",
        "id": "pap-scheme:in/mplads",
        "name": {
          "en": "Members of Parliament Local Area Development Scheme"
        }
      },
      "id": "pap-work:kl/mplads/ws-mp348-2025-2026-220757",
      "is_multi_seat": false,
      "project_reference": "WS/MP348/2025-2026/220757",
      "proposed_by": null,
      "released_paise": null,
      "sanctioned_paise": null,
      "spent_paise": null,
      "spent_pct_of_released": null,
      "status": "no_record",
      "title": {
        "claim_id": "01a27da8-b4eb-7a96-9525-9ae18d7c42f4",
        "source": "f7aed6d045c9",
        "source_url": "https://mplads.mospi.gov.in/digigov/dashboard.html",
        "value": {
          "en": "CHERYEKARA CHENDAM GIRI PADAM ROAD FILLING TARRING IRISH DRAIN AND RAMP IN WARD 7 OF PUTHENCHIRA GP"
        },
        "verified": true,
        "verified_by": "research-team-offline-check"
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "next": "/api/v1/works?limit=2&offset=2",
    "self": "/api/v1/works?limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "total": 346,
    "totals": {
      "sanctioned_paise": null,
      "works_left_out": 0
    }
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/works/{id}`
One work: money, status, places, fund, the paper trail of money events, linked promises, site checks and sources.

| Key | Meaning |
|---|---|
| `sanctioned_paise`, `released_paise`, `spent_paise` | Money, in paise (facts or computed sums). `null` when unknown. |
| `spent_pct_of_released` | Computed. |
| `paper_trail` | Every money event (sanction, release, spend, completion), oldest first, each with its source. |
| `site_checks` | Field observations of the site. |
| `promises` | Promises this work is documented to deliver. |
| `proposed_by`, `carried_out_by` | Who proposed it and the implementing office. `proposed_by` is `null` when no document names one known person. |
| `recommended_on` | A cited date: when the proposer recommended the work. `null` when not on record. |
| `carried_out_by_in_source` | The office's name as the source prints it. |
| `places` | Where the work is, each with its `slug`; a ward also has its `local_body`. `[]` when no place is on record. |
| `place_not_stated` | A fact with the value `true` when a checked document names no place, so `places` is empty for a reason. Otherwise `null`, also when a place is found later. |
| `is_multi_seat` | `true`: spans several seats, left out of seat totals. `null`: not on record, so the work counts in its own seat like `false`. |

**Malayalam texts.** `title`, `carried_out_by` and `fund.name` have `ml` only when staff recorded it as a claim with its own source (`title.ml` and `implementing_office_name.ml` on the work, `name.ml` on the fund scheme). `title.languages.ml` shows that claim and its source. Without one, only `en` is sent: show the English text and do not translate it. The one exception is a district authority of MPLADS, whose readable name is put together from the office and the district's own Malayalam name.

A real work from the dev server:

```bash
curl "https://pap-api.devwithpranav.in/api/v1/works/pap-work:kl/mplads/ws-mp353-2024-2025-145306"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "18486a149ea546ac5385add67a6ad5d5"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "carried_out_by": {
      "en": "ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)"
    },
    "category": null,
    "check": null,
    "due_on": null,
    "financial_year_start": 2024,
    "fund": {
      "group": "mp_fund",
      "id": "pap-scheme:in/mplads",
      "name": {
        "en": "Members of Parliament Local Area Development Scheme"
      }
    },
    "id": "pap-work:kl/mplads/ws-mp353-2024-2025-145306",
    "is_multi_seat": false,
    "location_description": null,
    "paper_trail": [],
    "place_not_stated": null,
    "recommended_on": null,
    "places": [
      {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:86",
        "name": {
          "en": "Muvattupuzha",
          "ml": "മൂവാറ്റുപുഴ"
        },
        "type": "assembly_constituency"
      }
    ],
    "project_reference": "WS/MP353/2024-2025/145306",
    "promises": [],
    "proposed_by": null,
    "released_paise": null,
    "sanctioned_paise": null,
    "site_checks": [],
    "sources": [],
    "spent_paise": null,
    "spent_pct_of_released": null,
    "status": "no_record",
    "title": {
      "claim_id": "01a27da8-b87a-7a66-bea0-edba50a6ffde",
      "source": "67b0865c5f58",
      "source_url": "https://mplads.mospi.gov.in/digigov/dashboard.html",
      "value": {
        "en": "2 lap tops for Panchayathu U.P School- Vellaramkallu, Kalloorkkadu G.P, Muvatupuzha Block"
      },
      "verified": true,
      "verified_by": "research-team-offline-check"
    },
    "updated_at": null
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/works/pap-work:kl/mplads/ws-mp353-2024-2025-145306"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A work with a paper trail (test data):

Request (test data):

```http
GET /api/v1/works/pap-work:test/w
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
ETag: "d4492180ef34194b0b1b2e4824f2f5d3"
Cache-Control: public, max-age=60, stale-while-revalidate=300
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "carried_out_by": null,
    "category": "road",
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 1,
      "verified_fact_count": 0
    },
    "due_on": null,
    "financial_year_start": 2025,
    "fund": null,
    "id": "pap-work:test/w",
    "is_multi_seat": false,
    "location_description": null,
    "paper_trail": [],
    "places": [
      {
        "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1",
        "name": null,
        "type": "ward"
      }
    ],
    "project_reference": null,
    "promises": [],
    "proposed_by": null,
    "released_paise": null,
    "sanctioned_paise": null,
    "site_checks": [],
    "sources": [
      {
        "document_on": null,
        "id": "6c6c430078d6",
        "issued_by": {
          "en": "Test department"
        },
        "official_reference": null,
        "source_url": "https://example.test/order.pdf",
        "title": {
          "en": "Test official-order"
        },
        "type": "government_order"
      }
    ],
    "spent_paise": null,
    "spent_pct_of_released": null,
    "status": "no_record",
    "title": {
      "claim_id": "01a28a8c-7622-7e43-b56a-e8858d4e4214",
      "source": "6c6c430078d6",
      "source_url": "https://example.test/order.pdf",
      "value": {
        "en": "Work w"
      },
      "verified": false,
      "verified_by": null
    },
    "updated_at": "2026-12-18 19:06:30.782295+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/works/pap-work:test/w"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/works/{id}/rating`
What residents think of the work: the average of their scores (1 to 10) and how many people rated. The average is worked out from the ratings and never stored. The answer may be cached for 10 seconds (`Cache-Control: public, max-age=10`), so another visitor can see a new rating that much later. The reader who rated gets the new average at once, in the answer to `PUT`.

> **Rule:** this is public opinion, not the official record. It never changes the work's status or figures, and it is not part of `GET /api/v1/works/{id}`. Show it in its own box, labelled so. People and parties are never rated.

Response `200`, the `data` part (test data):

```json
{
  "average": 7.0,
  "count": 1,
  "out_of": 10,
  "shown": true
}
```

| Field | Meaning |
|---|---|
| `shown` | `false` when ratings are switched off: hide the box. `average` and `count` are then null. |
| `average` | One decimal, or `null` when nobody has rated. Show "No ratings yet", never "0 out of 10". |
| `count` | How many people rated. One person counts once. |
| `out_of` | Always `10`. |

`404 not_found` when the work does not exist or is not published. Giving a score is in [section 25](#25-readers-ratings-and-messages).

### `GET /api/v1/works/departments`
The offices and departments that carry out works, for a filter. Not paged. `place` (or `local_body`) counts only the works in that place.

Each item: `id` (send it as `department` to `GET /api/v1/works`), `name` (readable), `name_in_source` (as the source prints it), and `works`, the number of works. A department that is on record as an organisation has its organisation ID. For the others the `id` is made from the name exactly as the source prints it, so two spellings are two departments until an editor joins them. A work whose source names no office is in none.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/works/departments"
```

```json
{
  "data": [
    {
      "id": "ernakulam-district-collector-ernakulam-ida",
      "name": {"en": "District Collector, Ernakulam", "ml": "ജില്ലാ കളക്ടർ, എറണാകുളം"},
      "name_in_source": {"en": "ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)"},
      "works": 379
    }
  ]
}
```

## 19. Field observations

A **field observation** is something our team saw: a work site check or a ward sabha (ward meeting) visit.

> **Note:** a field observation never replaces an official figure. Show it beside the official value.

### `GET /api/v1/observations`
Observations, newest first. **Paged.** One of `work` or `place` is required (`400` without either).

| Param | Meaning |
|---|---|
| `work` | A work ID: its site checks. |
| `place` | A place ID: observations in wards inside it, and site checks of works there. |
| `kind` | `work_site_check` or `ward_sabha_visit`. |
| `limit`, `offset` | Paging. |

The dev server has no observations yet. An example from test data:

Request (test data):

```http
GET /api/v1/observations?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001%2Fdelimitation%3A2025%2Fward%3A3&kind=ward_sabha_visit
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
ETag: "66b74125bcf25657e2b5f0f4b2374084"
Cache-Control: public, max-age=60, stale-while-revalidate=300
```

```json
{
  "as_of": "2032-01-01",
  "data": [
    {
      "amount_spent_stated_paise": null,
      "expected_on": null,
      "how_known": {
        "claim_id": "01a28a8e-7d48-7a57-ba0f-aca9105164a9",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "site_visit",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-observation:ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3#2026-01-20#8a78fdda",
      "kind": "ward_sabha_visit",
      "observation": {
        "claim_id": "01a28a8e-7d4b-701e-b28f-0320250a488b",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": {
          "en": "Ward sabha held; drinking water discussed"
        },
        "verified": false,
        "verified_by": null
      },
      "observed_on": {
        "claim_id": "01a28a8e-7d46-7c5d-a5ff-d0ecec9347ee",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "2026-01-20",
        "verified": false,
        "verified_by": null
      },
      "source_kind": "our_observation",
      "sources": [
        {
          "document_on": "2031-05-05",
          "id": "b58bef177b2c",
          "issued_by": {
            "en": "Test Office"
          },
          "official_reference": null,
          "source_url": "https://example.org/pap-test/visit.pdf",
          "title": {
            "en": "Field visit notes"
          },
          "type": "other"
        }
      ],
      "stage_seen": null,
      "ward": {
        "id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
        "name": {
          "en": "Test Ward",
          "ml": "ടെസ്റ്റ് വാർഡ്"
        }
      },
      "work": null,
      "work_done_pct": null
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/observations?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001%2Fdelimitation%3A2025%2Fward%3A3&kind=ward_sabha_visit"
  },
  "meta": {
    "lang": "en",
    "limit": 50,
    "offset": 0,
    "total": 1
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 20. Funds and loans

### `GET /api/v1/funds?place={id}`
A seat's or local body's **fund positions** (allocated, sanctioned, released and spent, per scheme and financial year), and for a local body, its loans. `place` is required.

| Param | Meaning |
|---|---|
| `place` | Required. A seat or a local body. |
| `fy` | Only one financial year: `2025` or `2025-26`. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/funds?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fpc%3A12"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "c415553ea6647f1c5054d96fe4ec0216"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "coverage": {
      "funds": "available"
    },
    "loans": [],
    "place": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
      "name": {
        "en": "Ernakulam",
        "ml": "എറണാകുളം"
      }
    },
    "positions": [
      {
        "allocated_paise": {
          "claim_id": "01a2691f-c277-7309-bbca-7f0c400352fc",
          "source": "e91b713c9ec8",
          "source_url": "https://mplads.mospi.gov.in/digigov/dashboard.html",
          "value": 16217726011,
          "verified": true,
          "verified_by": "research-team-offline-check"
        },
        "as_of": "2026-12-04",
        "financial_year_start": 2026,
        "fund": {
          "group": "mp_fund",
          "id": "pap-scheme:in/mplads",
          "name": {
            "en": "Members of Parliament Local Area Development Scheme"
          }
        },
        "id": "pap-fundposition:in/mplads#ocd-division/country:in/state:kl/delimitation:2008/pc:12@2026/2026-12-04/esakshi/ls18",
        "released_paise": null,
        "sanctioned_paise": null,
        "spent_paise": null
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/funds?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fpc%3A12"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/loans?place={id}`
A local body's loans and its outstanding debt. `place` is required.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/loans?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A252224"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "50257d1892beb2086bec4e25383b58ec"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "debt": null,
    "loans": []
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/loans?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A252224"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

With loans (test data):

Request (test data):

```http
GET /api/v1/loans?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
ETag: "189604ed612b558d54934edac47c91c2"
Cache-Control: public, max-age=60, stale-while-revalidate=300
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "debt": {
      "balance_as_of": "2031-03-31",
      "loan_count": 1,
      "outstanding_paise": 60000000
    },
    "loans": [
      {
        "as_of": "2031-03-31",
        "borrowed_paise": {
          "claim_id": "01a28a7f-5328-73dd-b482-9776315a62d5",
          "source": "2b5fd81a94e7",
          "source_url": "https://example.org/lsgd/loans/testtown.pdf",
          "value": 100000000,
          "verified": false,
          "verified_by": null
        },
        "id": "pap-loan:ocd-division/country:in/state:kl/mty:999001#ln-7-2028",
        "interest_rate_pct": 8.5,
        "last_repayment_year": 2038,
        "lender": {
          "en": "Test Urban Bank"
        },
        "outstanding_paise": {
          "claim_id": "01a28a7f-532c-7aeb-ae8c-a5c94f93ac71",
          "source": "2b5fd81a94e7",
          "source_url": "https://example.org/lsgd/loans/testtown.pdf",
          "value": 60000000,
          "verified": false,
          "verified_by": null
        },
        "purpose": {
          "en": "Market complex"
        }
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/loans?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 21. Source records

### `GET /api/v1/records/{hash12}`
One source document: what it is, who issued it, its link, its licence, and the pages that cite it (`used_by`). `{hash12}` is the 12-character source ID from any fact's `source`.

**Collected data.** A value the research team collected without an official document cites a "Data collector" source. Its `title` says who collected it, when and how, for example "Collected by PAP research team Ernakulam on 01-06-2031 (visit to the office)"; its `type` is `other`, and `original_url` and `source_url` are null, because there is no document to open. Show it as "no official document yet". An official document found later replaces the value; the collected value stays in history.

**Paged:** `limit` and `offset` page the `used_by` list, and `meta.total` counts it.

Request (test data):

```http
GET /api/v1/records/6c6c430078d6
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
ETag: "b84e7c5d094596a6e81d0d2953124a35"
Cache-Control: public, max-age=60, stale-while-revalidate=300
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "collected_at": "2026-12-18 19:07:44.225041+00:00",
    "document_on": null,
    "download_url": null,
    "hash12": "6c6c430078d6",
    "id": "pap-src:link:6c6c430078d6d11541af759fc5d44ee63a40cd90aa7f65d8c6245a77c4135272",
    "is_archived": false,
    "issued_by": {
      "en": "Test department"
    },
    "languages": [],
    "licence": "not_recorded",
    "official_reference": null,
    "original_url": "https://example.test/order.pdf",
    "page_count": null,
    "sha256": null,
    "source_url": "https://example.test/order.pdf",
    "title": {
      "en": "Test official-order"
    },
    "type": "government_order",
    "used_by": []
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/records/6c6c430078d6"
  },
  "meta": {
    "lang": "en",
    "limit": 50,
    "offset": 0,
    "total": 0
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 22. Search

### `GET /api/v1/search?q=`
Finds places, people, promises, works, parties, elections and sources by name. A record matches when its English or Malayalam name contains the text, or is spelled similarly (so small spelling differences such as "Kalamasery" still match). People's names also match the way readers type them: initials and spacing are ignored and common English and Manglish spelling variants are folded, so "V. D. Satheesan", "vd satheesan" and "V D Sadishan" find the same person. Results come grouped by type (places, then people, promises, works, parties, elections, sources), closest match first. A common topic word (water, hospital, school, road, pension and about 20 more) finds the same promises and works in English, Malayalam or Malayalam typed with English letters, such as `kudivellam` or `aashupathri`. Full-text search inside documents is not built yet. **Not paged:** use `limit` only.

| Param | Meaning |
|---|---|
| `q` | Required. At least 2 characters. |
| `type` | Only one [search type](#7-code-lists). |
| `limit` | 1 to 100, default 50. |

`meta.total` is the number of matches, whatever the `limit`. `meta.counts` gives the matches of each type searched, such as `{"place": 3, "person": 0, "promise": 14, ...}`. When they do not all fit, each type with matches gets an equal part of the page first, and room a type does not need goes to the others. To read more of one type, ask again with `type`.

Each result has `type`, `subtype` (for example the place type), `id`, `name`, `slug`, `slug_is_shared` (people: `true` when another person has the same slug, so link by ID), `local_body` (wards: `id`, `name` and `slug` of the local body), `photo` (people), `roles` (people's current roles) and `score`. `score` only says how close the name is to `q`: it is not a ranking of the record. Among places, a seat, local body or district whose name begins with `q` comes before the wards, whatever the score. Equal scores put names that hold `q` as a whole word first, then people by the office they hold now (Chief Minister to ward member), then the English name; never by party. A promise's text matches from the start of a word. Malayalam chillu letters match in either spelling.

> **Note:** search result pages must not be indexed by search engines (`noindex`).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/search?q=kalam&limit=5"
```

Response `200` (shortened: 2 of its 5 results):

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "bd9a5fedfbc37e832c53f13387f964a7"
```

```json
{
  "as_of": "2026-12-28",
  "data": [
    {
      "id": "ocd-division/country:in/state:kl",
      "name": {
        "en": "Keralam",
        "ml": "കേരളം"
      },
      "local_body": null,
      "photo": null,
      "roles": null,
      "score": 0.4,
      "slug": "keralam",
      "slug_is_shared": null,
      "subtype": "state",
      "type": "place",
      "url": null
    },
    {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Kalamassery",
        "ml": "കളമശ്ശേരി"
      },
      "local_body": null,
      "photo": null,
      "roles": null,
      "score": 0.3846154,
      "slug": "kalamassery",
      "slug_is_shared": null,
      "subtype": "assembly_constituency",
      "type": "place",
      "url": null
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/search?q=kalam&limit=5"
  },
  "meta": {
    "counts": {
      "election": 0,
      "party": 0,
      "person": 4,
      "place": 4,
      "promise": 0,
      "source": 49,
      "work": 6
    },
    "lang": "en",
    "limit": 5,
    "total": 63
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 23. Change log

### `GET /api/v1/changes?since=`
Every published value recorded on or after a date, **oldest first**. Use it to build "what changed" pages, feeds and mirrors.

| Param | Meaning |
|---|---|
| `since` | A date (`2026-12-01`) or timestamp; read as midnight UTC of that day, that day included. |
| `id` | One record, by its public ID: only its own changes. For a person, the changes of every ID merged into them are included, whichever of those IDs you send. Records that belong to it, such as a person's office terms, have their own IDs. Unknown, or nothing public: `404`. |
| `type` | One kind of record, as in `type` of each item: `person`, `work`, `ward`, `office_term` and so on. A kind with no changes yet answers `200` with an empty list. Unknown: `400`. |
| `corrections` | `true`: only changes that replaced a public value by a different one. The same value recorded again, and a value that was hidden before, are not corrections. Default `false`. |
| `order` | `oldest` (default) or `newest` first. Mirrors should keep the default. |
| `after` | A `claim_id` from this log: only the changes that follow it in the chosen order. `links.next` sets it for you and keeps the filters. |
| `limit` | 1 to 100, default 50. |

`meta.total` counts every change that matches the filters, on all pages. Follow `links.next` until it is missing to read them all, each once. **To keep a mirror up to date,** ask again with `since` set to the day before your last read and skip the `claim_id`s you have: a long data load is dated when it starts, so its changes can appear behind newer ones.

Each item: the record `id` and `type`, the `field`, `old_value` and `new_value`, the `claim_id`, the correction `reason` (or `null`), `valid_from`, `changed_at`, and the `source`. A corrected value shows its old value only if the old value was public too.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/changes?since=2026-12-01&limit=2"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "dcdc05f9956dca4535b798218502dedd"
```

```json
{
  "as_of": "2026-12-19",
  "data": [
    {
      "changed_at": "2026-12-04 15:52:25.974895+00:00",
      "claim_id": "01a241c1-be99-7a2d-9232-f328e3e4b2ca",
      "field": "name.en",
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:11",
      "new_value": "Chalakudy",
      "old_value": null,
      "reason": null,
      "source": "48ac3a974d01",
      "source_url": "https://www.eci.gov.in/statistical-reports",
      "type": "constituency",
      "valid_from": "2019-05-23"
    },
    {
      "changed_at": "2026-12-04 15:52:25.974895+00:00",
      "claim_id": "01a241c1-be9c-7277-b720-018d70ed9cc7",
      "field": "name.en",
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
      "new_value": "Ernakulam",
      "old_value": null,
      "reason": null,
      "source": "48ac3a974d01",
      "source_url": "https://www.eci.gov.in/statistical-reports",
      "type": "constituency",
      "valid_from": "2019-05-23"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/changes?since=2026-12-01&limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "total": 2
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 24. Overview

### `GET /api/v1/overview?place={id}`
A one-call summary of a place: who represents it by party and level (`representation`), people in office, works by status, promises by topic, and coverage. `place` is required.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/overview?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fpc%3A12"
```

Response `200`:

```http
allow: GET, HEAD, OPTIONS
Cache-Control: public, max-age=60, stale-while-revalidate=300
etag: "6ec73db75aed8e06cca7533fde7afa85"
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "coverage": {
      "funds": "not_added_yet",
      "promises": "not_added_yet",
      "works": "available"
    },
    "people_in_office": 803,
    "place": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
      "name": {
        "en": "Ernakulam",
        "ml": "എറണാകുളം"
      }
    },
    "promises_by_topic": [],
    "representation": {
      "local_body_head": [
        {
          "party": {
            "id": "pap-party:in/cpi_m",
            "short_name": {
              "en": "CPI(M)"
            }
          },
          "seat_count": 1
        },
        {
          "party": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "seat_count": 7
        }
      ],
      "mla": [
        {
          "party": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "seat_count": 6
        },
        {
          "party": {
            "id": "pap-party:in/iuml",
            "short_name": {
              "en": "IUML"
            }
          },
          "seat_count": 1
        }
      ],
      "mp": [
        {
          "party": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "seat_count": 1
        }
      ],
      "ward_member": [
        {
          "party": {
            "id": "pap-party:in/bjp",
            "short_name": {
              "en": "BJP"
            }
          },
          "seat_count": 64
        },
        {
          "party": {
            "id": "pap-party:in/con_s",
            "short_name": {
              "en": "CON(S)"
            }
          },
          "seat_count": 3
        }
      ]
    },
    "works_by_status": {
      "no_record": 60
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/overview?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fpc%3A12"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 25. Readers: ratings and messages

A reader can **rate a public work** from 1 to 10, or send one of three **private messages**: a comment on a work, an error report, or a right of reply. Only staff read messages. Staff answer by email.

**Example.** Anu opens "Ward 12 road repair", types an email address, gets a 6-digit code and types it in. Anu gives 7 out of 10 and writes "The road broke again after one month." The page now shows "7.0 out of 10, from 1 person". The comment is not shown anywhere: a staff member reads it and replies to Anu's email.

```mermaid
sequenceDiagram
    participant R as Reader
    participant W as Website (its own server)
    participant A as API /api/v1/reader
    W->>A: GET settings  (which forms to show)
    R->>W: email, "I accept"
    W->>A: POST codes {channel, contact, consent}
    A-->>R: email with a 6-digit code
    R->>W: the code
    W->>A: POST codes/confirm {challenge_id, code}
    A-->>W: 200 + Set-Cookie: pap_reader (httpOnly)
    alt data.missing is not empty
        W->>R: ask for the missing contact, with the same two calls
    end
    W->>A: PUT works/{id}/rating {score}  or  POST messages {type, text, …}
```

### Rules for these addresses

- **Only our own website may call them.** They send no CORS headers and refuse a write from another origin (`403 origin_not_allowed`). The browser calls the website's own address, and the website's server passes the call on.
- **The website's server sends two headers** so that limits count each reader and not the website: `X-Pap-Client-Address` (the reader's IP address) and `X-Pap-Proxy-Key` (a secret shared with this server, `PAP_READER_PROXY_KEY`). Never put the key in browser code. Without the right key the address is ignored.
- **The session is the cookie `pap_reader`:** httpOnly, Secure, `SameSite=Lax`, path `/api/v1/reader/`, 30 days. Script cannot read it. It means nothing on `/staff/v1/`, and a staff token means nothing here.
- **Answers are never cached** (`Cache-Control: no-store`).
- **What is stored:** the email encrypted, and only a keyed hash of a phone number. Neither is ever sent back in full.
- **Everything answers `503 unavailable`** when `PAP_READER_ENABLED` is off or the server is not set up for it.

### `GET /api/v1/reader/settings`
Which features are on. Call it before showing any form. No sign-in needed.

```json
{
  "channels": [
    "email"
  ],
  "consent_version": "2026-12",
  "features": {
    "comments": true,
    "email_verification": true,
    "error_reports": true,
    "phone_verification": false,
    "ratings": true,
    "right_of_reply": true
  },
  "open": true
}
```

| Field | Meaning |
|---|---|
| `channels` | What a reader must prove: `email`, `phone`, or both. |
| `open` | `false` when both verifications are off: nobody can send anything. Verification is never skipped. |
| `features` | Hide the form of a feature that is `false`. Sending to it answers `409 feature_off`. |
| `consent_version` | The version of the privacy note the reader accepts. |

### `POST /api/v1/reader/codes`
Sends a one-time code. The same call opens a new account and signs an old one in, and the answer never says which, so nobody can find out who has an account.

| Field | Required | Meaning |
|---|---|---|
| `channel` | yes | `email` or `phone`; it must be switched on. |
| `contact` | yes | The email address, or an Indian mobile number (`98470 12345` or `+91…`). |
| `consent` | yes, unless signed in | `true`: the reader is 18 or over and accepts the privacy note. |
| `lang` | no | `en` (default) or `ml`: the language of the email. |

Response `201`:

```json
{
  "challenge_id": "01a2a231-2446-791b-bc3c-21079de471f0",
  "channel": "email",
  "expires_in_seconds": 600,
  "resend_after_seconds": 60
}
```

A signed-in reader uses the same call to add a contact listed in `missing`.

### `POST /api/v1/reader/codes/confirm`
Body: `{"challenge_id": "…", "code": "123456"}`. A code lasts 10 minutes, works once, allows 5 tries, and stops working when a newer one is asked for. The answer is the same as `GET me`, and it sets the session cookie:

```json
{
  "blocked": false,
  "email": "a***@example.com",
  "lang": "en",
  "missing": [],
  "signed_in": true,
  "verified": {
    "email": true,
    "phone": false
  }
}
```

`missing` lists contacts still to prove before sending. For example, when phone verification is switched on later, someone who proved only an email gets `["phone"]`.

A wrong code answers `400`:

```json
{
  "code": "code_wrong",
  "details": {
    "tries_left": 4
  },
  "message": "That code is not right."
}
```

### `GET /api/v1/reader/me`, `POST /api/v1/reader/sign-out`, `DELETE /api/v1/reader/me`

- **`GET me`** answers the object above, or `{"signed_in": false}` with `200`. Being signed out is not an error.
- **`POST sign-out`** ends this session on the server and removes the cookie.
- **`DELETE me`** deletes the reader's email, phone hash and ratings, and signs them out everywhere. Messages stay with staff, without a contact. An account not used for 12 months is deleted the same way.

### `GET`, `PUT`, `DELETE /api/v1/reader/works/{id}/rating`
The reader's own score. `PUT` with `{"score": 7}`, a whole number from 1 to 10 (`7.5` and `"7"` are refused). **One reader has one rating per work:** rating again replaces the score and never adds a second one. `DELETE` takes it back. All three answer the new state, so the page needs no second call:

```json
{
  "average": 7.0,
  "count": 1,
  "mine": 7,
  "out_of": 10
}
```

`mine` is `null` when the reader has not rated.

### `POST /api/v1/reader/messages`
Sends a private message. The answer is a reference to quote. **A reader can send many messages about the same work**, one after another; each gets its own reference. The limit is 10 messages an hour. Make a new `submission_key` for each message: a repeated key means "the same message again" and stores nothing new.

| Field | Used by | Required | Meaning |
|---|---|---|---|
| `type` | all | yes | `error`, `comment` or `right_of_reply`. |
| `text` | all | yes | Up to 2,000 characters, stored as plain text. Text with an email address, a phone number, a PAN or an Aadhaar number is refused. |
| `target_id` | all | `comment` and `right_of_reply` | The record it is about. A comment is about a **work**; a right of reply is about a **person or party**; an error report is about any record, or none. |
| `issue_kind` | `error` | yes | `number_wrong`, `wrong_person_or_party`, `out_of_date`, `record_missing`, `translation`, `other`. |
| `sender_role` | `right_of_reply` | yes | `representative`, `authorised_person` or `party_office`. Staff check who it is before acting. |
| `document_url` | `error`, `right_of_reply` | `right_of_reply` | A plain `http://` or `https://` link to the document. |
| `page_path` | all | no | The site path, such as `/en/kl/ac/2008/77`. Query and `#` parts are dropped. |
| `lang` | all | no | `en` (default) or `ml`. The reply email uses it too. |
| `submission_key` | all | no | A UUID the form makes once. Sending it again answers `200` with the first reference and stores nothing new. |

Any other field is refused.

```http
POST /api/v1/reader/messages
Content-Type: application/json

{
  "type": "comment",
  "target_id": "pap-work:kl/road",
  "text": "The road broke again after one month.",
  "submission_key": "0f0e7d6c-5b4a-4398-8877-665544332211"
}
```

Response `201`:

```json
{
  "reference": "RPT-2026-0001",
  "status": "received"
}
```

### `GET /api/v1/reader/messages`
The reader's own messages, newest first. **Paged** with `limit` (1 to 100, default 50) and `offset`; `meta.total` counts all of them. Each has `reference`, `type`, `issue_kind`, `text`, `page_path`, `document_url`, `record_id`, `state` (`received`, `checked`, `closed`), `sent_at` and `replies` (`[{"text", "sent_at"}]`). Staff names are never included. Nobody else can read them.

### Reader error codes

| HTTP | `code` | Meaning | What to do |
|---|---|---|---|
| 400 | `bad_request` | Something sent was refused. `details.field` names the field; `details.fields` lists fields that are not allowed. `details` is `null` when no one field is to blame. | Show the message by the field, or under the form without one. |
| 400 | `consent_needed` | `consent` was not `true`. | Ask the reader to accept. |
| 400 | `code_wrong` | Wrong code. `details.tries_left`. | Let them type it again. |
| 400 | `code_expired` | Too old, used, replaced, or out of tries. | Offer a new code. |
| 401 | `sign_in_needed` | No session, or it ended. | Open the verify step; keep the text the reader typed. |
| 403 | `verification_needed` | `details.missing` lists the contact still to prove. | Open the verify step for it. |
| 403 | `blocked` | An admin blocked this reader. | Show the message. |
| 403 | `origin_not_allowed` | The call came from another website. | n/a |
| 409 | `feature_off`, `channel_off`, `sending_closed` | Switched off, perhaps while the form was open. | Show the message, load `settings` again. |
| 409 | `already_verified`, `contact_in_use` | The contact is proved already, or belongs to another account. | Show the message. |
| 409 | `exists` | The `submission_key` was used by someone else. | Make a new key. |
| 429 | `too_many_requests` | `details.retry_after_seconds` when known. | Wait. |
| 503 | `not_sent`, `daily_limit` | The code could not be sent, or today's limit is reached. | Show the message. |
| 503 | `unavailable` | The feature is off on this server. | Hide the forms. |

For example, a right of reply without a link answers:

```json
{
  "code": "bad_request",
  "details": {
    "field": "document_url"
  },
  "message": "A right of reply needs a link to an official document."
}
```

`details.field` is always the name the request uses: `text`, `document_url`, `issue_kind`, `sender_role`, `type`, `lang`, `page_path`, `submission_key` or `target_id` for a message, `score` for a rating, and `contact`, `channel` or `lang` for a code.

### `POST /api/v1/reports` (retired)
The old anonymous form. It answers `410`:

```json
{
  "code": "gone",
  "details": null,
  "message": "Reports are now sent from the site after verifying your email (POST /api/v1/reader/messages)."
}
```

---

# Part 3: Staff API (`/staff/v1/`)

The staff API is for the staff console: signing in, managing staff accounts, correcting and adding records, the checker's Verified action, merges, reference lists, readers' reports, RTI requests, files and the data sheet upload.

**Every call except sign-in needs** `Authorization: Bearer <access token>`. The whole staff API answers `503 unavailable` on a server where staff edits or sign-in are switched off. Staff answers are never cached (`Cache-Control: no-store`).

> **Rule:** the staff API is never used by the public website. Only the console uses it.

## 26. Signing in

Base path: `/staff/v1/auth/`. Sign-in uses JSON Web Tokens: a short-lived **access token** you send with every call, and a **refresh cookie** that keeps the session going.

| Thing | Lifetime | Where it lives |
|---|---|---|
| Access token | 10 minutes | In the console's memory only. Never in `localStorage`, `sessionStorage` or a readable cookie. |
| Refresh cookie `pap_refresh` | Until the session ends | Set by the server: `HttpOnly`, `Secure`, sent only to `/staff/v1/auth/`. JavaScript cannot read it. |
| Session | 12 hours from sign-in | Refreshing never extends it. After 12 hours the person signs in again. |
| 2FA step token (`mfa_token`) | 5 minutes | In memory, between the password step and the code step. |

> **Note for browser code:** every call to `/staff/v1/auth/*` must use `credentials: "include"` so the browser sends and stores the cookie. The console's origin must be in the server's allowed list (`http://localhost:3000` on dev); any other origin gets `403 origin_not_allowed`.

> **Note on the cookie:** the refresh cookie is `SameSite=Strict` by default. The dev server uses `SameSite=None` so a console running on `localhost` can sign in to the dev API, which is a different site. Browsers that block third-party cookies may still drop it there; a console hosted on the same site as the API avoids that.

### Sign-in security in short
- **Account lock:** 5 wrong passwords or codes in a row lock the account for 15 minutes. An admin can unlock it.
- **One message for every failure:** a wrong name, a wrong password, a locked account and a deactivated account all answer the same `401 sign_in_failed`, so nobody can learn which accounts exist.
- **Stolen-cookie protection:** each refresh cookie works once. If an old one comes back, the server closes the whole session.
- **Instant effect:** deactivating an account, revoking a role, changing a password or signing out applies to the very next request.
- **Privacy:** an email is stored only as a one-way hash. It is never returned. No IP address or browser is recorded.

### `POST /staff/v1/auth/login`
The password step.

| Field | Meaning |
|---|---|
| `login` | The username or the email address. |
| `password` | The password. |

Answers:
- **Signed in** (`200`): `{"signed_in": true, "access", "token_type": "Bearer", "access_expires_at", "session_expires_at", "user"}`, plus the `Set-Cookie` for `pap_refresh`. Check `user.pending` next ([below](#what-a-new-account-must-do-first)).
- **2FA needed** (`200`): `{"signed_in": false, "mfa_required": true, "mfa_token"}`. Ask for the 6-digit code, then call `login/mfa`.
- **Refused** (`401 sign_in_failed`). Show the message as it is.
- **Too many tries** (`429`).

Request (test data):

```http
POST /staff/v1/auth/login
Content-Type: application/json

{
  "login": "lata.k",
  "password": "<password>"
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "mfa_required": true,
    "mfa_token": "<2FA step token>",
    "signed_in": false
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/login"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

When 2FA is on:

Request (test data):

```http
POST /staff/v1/auth/login
Content-Type: application/json

{
  "login": "lata.k",
  "password": "<password>"
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "mfa_required": true,
    "mfa_token": "<2FA step token>",
    "signed_in": false
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/login"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A refused sign-in:

Request (test data):

```http
POST /staff/v1/auth/login
Content-Type: application/json

{
  "login": "devi.k",
  "password": "<password>"
}
```

Response `401`:

```http
Cache-Control: no-store
Allow: POST, OPTIONS
```

```json
{
  "as_of": "2026-12-19",
  "data": null,
  "error": {
    "code": "sign_in_failed",
    "details": null,
    "message": "Sign-in failed. Check your name and password. After 5 failed tries in a row the account is locked for 15 minutes."
  },
  "has_error": true,
  "links": {
    "self": "/staff/v1/auth/login"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 401
}
```

### `POST /staff/v1/auth/login/mfa`
The code step, within 5 minutes of the password step.

| Field | Meaning |
|---|---|
| `mfa_token` | From the password step. |
| `code` | The 6-digit code from the authenticator app, or a recovery code (`xxxxx-xxxxx`). Each recovery code works once. |

A wrong code answers `401 mfa_failed` and counts toward the account lock. An expired step answers `401 mfa_step_expired`: start again from the password. Changing the password in between also voids the step.

Request (test data):

```http
POST /staff/v1/auth/login/mfa
Content-Type: application/json

{
  "mfa_token": "<2FA step token>",
  "code": "502644"
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
Set-Cookie: pap_refresh=<refresh token>; path=/staff/v1/auth/; max-age=43200; samesite=Strict; httponly; secure
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "access": "<access token>",
    "access_expires_at": "2026-12-18T19:18:36+00:00",
    "session_expires_at": "2026-12-19T07:08:36.777703+00:00",
    "signed_in": true,
    "token_type": "Bearer",
    "user": {
      "display_name": "Indu K",
      "id": "01a28a8e-61bc-758d-99bb-c20873d8b3d9",
      "mfa_enrolled": true,
      "mfa_required": true,
      "pending": [],
      "roles": [
        {
          "district_id": null,
          "role": "editor",
          "state": "kl"
        }
      ],
      "username": "indu.k"
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/login/mfa"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/auth/refresh`
A new access token from the refresh cookie. No body. The answer sets a new cookie and the old one stops working.

- `401 session_ended`: the session is over (signed out, expired, replaced, or the account changed). Show the sign-in screen. The answer also clears the cookie.

Request (test data):

```http
POST /staff/v1/auth/refresh
Cookie: pap_refresh=<refresh token>   (the browser sends it; use credentials: 'include')
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
Set-Cookie: pap_refresh=<refresh token>; path=/staff/v1/auth/; max-age=43200; samesite=Strict; httponly; secure
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "access": "<access token>",
    "access_expires_at": "2026-12-18T19:18:22+00:00",
    "session_expires_at": "2026-12-19T07:08:22.193773+00:00",
    "signed_in": true,
    "token_type": "Bearer",
    "user": {
      "display_name": "Ravi K",
      "id": "01a28a8e-27f4-7ab6-8294-5d884123fa90",
      "mfa_enrolled": false,
      "mfa_required": false,
      "pending": [],
      "roles": [
        {
          "district_id": null,
          "role": "checker",
          "state": "kl"
        }
      ],
      "username": "ravi.k"
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/refresh"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/auth/logout`
Closes this session and clears the cookie. It works with the access token or with only the cookie, and never fails.

| Param | Meaning |
|---|---|
| `everywhere=1` | Close every session of the account, on every device. |

Request (test data):

```http
POST /staff/v1/auth/logout
Cookie: pap_refresh=<refresh token>   (the browser sends it; use credentials: 'include')
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
Set-Cookie: pap_refresh=<refresh token>; path=/staff/v1/auth/; samesite=Strict
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "sessions_closed": 0,
    "signed_out": true
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/logout"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/auth/me`
Who is signed in: `{id, username, display_name, roles: [{role, state, district_id}], mfa_enrolled, mfa_required, pending}`. Call it after sign-in to decide which controls to show.

Request (test data):

```http
GET /staff/v1/auth/me
Authorization: Bearer <access token>
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "display_name": "Wafa K",
    "id": "01a28a8e-338a-7e92-af7f-8bcb98691e19",
    "mfa_enrolled": false,
    "mfa_required": false,
    "pending": [],
    "roles": [],
    "username": "wafa.k"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/me"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### What a new account must do first

`user.pending` (in the sign-in answer and in `/auth/me`) lists the steps still owed, in order. Until it is empty, every other staff call answers `403` with the step as its `code`. `me`, `me/password`, `me/mfa/*` and `logout` stay open.

| `pending` item | What to show | Calls |
|---|---|---|
| `password_change_required` | A "choose a new password" screen. An admin set the password, so the person must replace it. | `POST /auth/me/password` |
| `mfa_enrolment_required` | A "set up two-step sign-in" screen. Their role needs 2FA. | `POST /auth/me/mfa/enrol`, then `POST /auth/me/mfa/confirm` |
| `mfa_sign_in_required` | "Sign in again with your code": a role that needs 2FA was added during this session. | `POST /auth/logout`, then sign in again |

### `POST /staff/v1/auth/me/password`
Changes the signed-in person's own password.

| Field | Meaning |
|---|---|
| `current_password` | The password they signed in with. |
| `new_password` | At least 12 characters; not a common password; not all numbers; not like the username or display name; different from the current one. |

A refusal answers `400` with every reason in `details.new_password`. Success closes the person's **other** sessions; this one stays signed in.

Request (test data):

```http
POST /staff/v1/auth/me/password
Authorization: Bearer <access token>
Content-Type: application/json

{
  "current_password": "<current password>",
  "new_password": "<new password>"
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "changed": true,
    "other_sessions_closed": 0
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/me/password"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A refused new password:

Request (test data):

```http
POST /staff/v1/auth/me/password
Authorization: Bearer <access token>
Content-Type: application/json

{
  "current_password": "<current password>",
  "new_password": "<new password>"
}
```

Response `400`:

```http
Cache-Control: no-store
Allow: POST, OPTIONS
```

```json
{
  "as_of": "2026-12-19",
  "data": null,
  "error": {
    "code": "bad_request",
    "details": null,
    "message": "The new password must differ from the current one."
  },
  "has_error": true,
  "links": {
    "self": "/staff/v1/auth/me/password"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 400
}
```

### `POST /staff/v1/auth/me/mfa/enrol`
Starts 2FA setup. Returns `{secret, otpauth_uri}`. Show `otpauth_uri` as a QR code for the authenticator app (Google Authenticator, Microsoft Authenticator, 1Password and similar), and `secret` for typing in by hand. Answers `409` when 2FA is already on.

Request (test data):

```http
POST /staff/v1/auth/me/mfa/enrol
Authorization: Bearer <access token>
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "next": "Add it to your authenticator app, then POST a current code to /staff/v1/auth/me/mfa/confirm.",
    "otpauth_uri": "otpauth://totp/PAP%20staff:<username>?secret=<base32 secret>&issuer=PAP%20staff",
    "secret": "<base32 secret>"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/me/mfa/enrol"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/auth/me/mfa/confirm`
Finishes 2FA setup with `{"code"}` from the app. Returns 10 `recovery_codes`.

> **Important:** the recovery codes are shown **only this once**. Ask the person to save them somewhere safe. Each one can replace a code once if they lose their phone.

Request (test data):

```http
POST /staff/v1/auth/me/mfa/confirm
Authorization: Bearer <access token>
Content-Type: application/json

{
  "code": "947502"
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "enrolled": true,
    "note": "Keep these codes somewhere safe. Each works once if the phone is lost; they are not shown again.",
    "recovery_codes": [
      "<recovery code 1>",
      "<recovery code 2>",
      "…"
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/auth/me/mfa/confirm"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### Sign-in error codes

| HTTP | `code` | Meaning |
|---|---|---|
| 400 | `bad_request` | A field is missing or the wrong type. |
| 401 | `sign_in_failed` | Wrong name or password, or the account is locked or deactivated. |
| 401 | `mfa_failed` | Wrong 2FA code. |
| 401 | `mfa_step_expired` | The 2FA step took more than 5 minutes, or the password changed. Start again. |
| 401 | `token_invalid` | The access token is missing, malformed or expired. Refresh. |
| 401 | `session_ended` | The session is over. Sign in again. |
| 403 | `origin_not_allowed` | The browser's origin is not an allowed console origin. |
| 403 | `password_change_required`, `mfa_enrolment_required`, `mfa_sign_in_required` | A first-sign-in step is still owed. |
| 400 | `mfa_failed` | `me/mfa/confirm` only: the 6-digit code is wrong. Ask for the current code. |
| 403 | `wrong_password` | `me/password` only: the current password is wrong. Five wrong tries lock the account. |
| 403 | `account_locked` | `me/password` only: the account is locked after wrong passwords. Wait 15 minutes, or ask an admin to unlock it. |
| 409 | `mfa_already_enrolled` | `me/mfa/enrol` or `confirm`: 2FA is already set up. Only an admin can reset it. |
| 409 | `mfa_not_started` | `me/mfa/confirm` was called before `me/mfa/enrol`. |
| 429 | `too_many_requests` | Too many tries from this connection or for this account name. |
| 503 | `unavailable` | Sign-in is not set up on this server. |

## 27. Roles and permissions

Every staff route needs a role. Admin may do everything, in every state.

| Action | admin | editor | checker | extractor |
|---|:-:|:-:|:-:|:-:|
| Read anything on `/staff/v1/` (records, lists, queues, reports) | ✓ | ✓ | ✓ | ✓ |
| Own account: `/auth/me`, own password, own 2FA, sign out | ✓ | ✓ | ✓ | ✓ |
| Add, correct, withdraw, restore records; clear a field; official IDs; observation documents | ✓ | ✓ | | |
| Reference lists (topics, labels, local body types, coverage) | ✓ | ✓ | | |
| Readers' messages (check, reply, close), RTI requests | ✓ | ✓ | | |
| Block or unblock a reader; change the reader switches | ✓ | | | |
| Person merges and the merge queue | ✓ | ✓ | | |
| Upload map shapes (they wait) | ✓ | ✓ | | |
| Publish or take back map shapes; withdraw or restore one; map settings | ✓ | | | |
| Document, image and boundary uploads | ✓ | ✓ | | |
| Verified | ✓ | | ✓ | |
| Data sheet check and upload | ✓ | | | ✓ |
| Live spreadsheet import: load, review, approve, confirm, report | ✓ | | | |
| Staff accounts and role grants (`/users`) | ✓ | | | |

**State scope.** A grant covers one state (for example `kl`), except an admin grant, which may be national. A write on a record of another state answers `403 out_of_scope`. National records (state `in`, such as parties and fronts) are open to every holder of the role. District grants are stored but not yet enforced per record: a district-only grant does not cover state-wide records.

| HTTP | `code` | Meaning | What to do |
|---|---|---|---|
| 401 | `unauthorised` | No access token was sent. | Sign in. |
| 403 | `role_required` | The person's roles do not allow this. `details.roles` lists the roles that do. | Hide the control instead. |
| 403 | `out_of_scope` | The record's state is not covered. `details.state` names it. | Hide the control for that record. |
| 403 | `forbidden` | Not allowed for another reason. | Show the message. |

A refused write:

Request (test data):

```http
PATCH /staff/v1/records/pap-person%3A01a28a87-c590-734c-86ce-154e7c47f52b
Content-Type: application/json

{
  "values": {
    "name.en": "Someone Else"
  },
  "reason": "Spelling fixed from the official list."
}
```

Response `403`:

```http
Cache-Control: no-store
Allow: GET, PUT, PATCH, DELETE, HEAD, OPTIONS
```

```json
{
  "as_of": "2032-01-01",
  "data": null,
  "error": {
    "code": "role_required",
    "details": {
      "roles": [
        "editor"
      ]
    },
    "message": "This needs one of these roles: editor."
  },
  "has_error": true,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a87-c590-734c-86ce-154e7c47f52b"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 403
}
```

## 28. Staff accounts (admins)

Only admins can use `/staff/v1/users`. Accounts are never deleted, only deactivated, and every change is logged.

### `GET /staff/v1/users`
Every staff account: `{id, username, display_name, is_active, email_set, mfa_enrolled, must_change_password, locked, last_sign_in_at, roles, revoked_roles}`. The email is never returned; `email_set` only says whether one is on file.

Filters, all optional (added 20 December 2026): `q` (part of the username or display name), `role` (holds this role now), `state` (has a grant for this state, or a national one), `active`, `locked` and `mfa` (`true` or `false`; anything else answers `400`). Paging: `page` (from 1) and `page_size` (1 to 200, default 50). The answer adds `total`, `page`, `page_size` and `pages` next to `users`, for example (test data):

```http
GET /staff/v1/users?q=new.ed&page_size=20
```

```json
{"page": 1, "page_size": 20, "pages": 1, "total": 1, "users": [{"username": "new.editor", …}]}
```

Request (test data):

```http
GET /staff/v1/users
```

Response `200`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "users": [
      {
        "created_at": "2026-12-18T19:08:40.235696+00:00",
        "deactivated_at": null,
        "display_name": "Listed K",
        "email_set": true,
        "id": "01a28a8e-6fe2-73e2-a805-a6360af89e2a",
        "is_active": true,
        "last_sign_in_at": null,
        "locked": false,
        "mfa_enrolled": false,
        "must_change_password": false,
        "revoked_roles": [],
        "roles": [
          {
            "district_id": null,
            "expires_at": null,
            "id": "01a28a8e-7011-78a1-b001-0fe7212f3e00",
            "reason": null,
            "revoked_at": null,
            "role": "checker",
            "starts_at": "2026-12-18T19:08:40.235696+00:00",
            "state": "kl"
          }
        ],
        "username": "listed.k"
      },
      {
        "created_at": "2026-12-18T19:08:40.235696+00:00",
        "deactivated_at": null,
        "display_name": "Main Admin",
        "email_set": false,
        "id": "01a28a8e-6fad-7d95-ba7c-f39b1a961d80",
        "is_active": true,
        "last_sign_in_at": null,
        "locked": false,
        "mfa_enrolled": false,
        "must_change_password": false,
        "revoked_roles": [],
        "roles": [
          {
            "district_id": null,
            "expires_at": null,
            "id": "01a28a8e-6fde-7e33-bd84-a49ac4bd99aa",
            "reason": null,
            "revoked_at": null,
            "role": "admin",
            "starts_at": "2026-12-18T19:08:40.235696+00:00",
            "state": null
          }
        ],
        "username": "main.admin"
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/users"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/users`
Creates an account.

| Field | Required | Meaning |
|---|---|---|
| `username` | yes | 3 to 32 characters: lower-case letters, digits, `.`, `_`, `-`, starting with a letter. It cannot change later. |
| `display_name` | yes | The name shown in the console and in audit history. |
| `email` | yes | Stored only as a one-way hash. People can sign in with it instead of the username. |
| `password` | yes | A temporary password. The person must change it at first sign-in. Give it to them outside the platform. |
| `roles` | no | A list of `{role, state, reason}`. `state` is required for every role except admin. |

Answers `201` with the new account, or `409 account_exists` when the username or email is already used.

Request (test data):

```http
POST /staff/v1/users
Content-Type: application/json

{
  "username": "new.editor",
  "display_name": "New Editor",
  "email": "New.Editor@Example.org",
  "password": "<password>",
  "roles": [
    {
      "role": "editor",
      "state": "kl",
      "reason": "Joins the Ernakulam desk."
    }
  ]
}
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "created_at": "2026-12-18T19:08:38.041567+00:00",
    "deactivated_at": null,
    "display_name": "New Editor",
    "email_set": true,
    "id": "01a28a8e-674e-7e77-8195-426d36e70826",
    "is_active": true,
    "last_sign_in_at": null,
    "locked": false,
    "mfa_enrolled": false,
    "must_change_password": true,
    "revoked_roles": [],
    "roles": [
      {
        "district_id": null,
        "expires_at": null,
        "id": "01a28a8e-677e-76da-ae5d-ffd68e44dd27",
        "reason": {
          "en": "Joins the Ernakulam desk."
        },
        "revoked_at": null,
        "role": "editor",
        "starts_at": "2026-12-18T19:08:38.041567+00:00",
        "state": "kl"
      }
    ],
    "username": "new.editor"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/users"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `GET /staff/v1/users/{id}` and `PATCH /staff/v1/users/{id}`
Read one account, or change its `display_name` and `email`.

Request (test data):

```http
PATCH /staff/v1/users/01a28a8e-6f30-7526-93e5-eb3e7561f206
Content-Type: application/json

{
  "display_name": "  Renamed   Person ",
  "email": "new@example.org"
}
```

Response `200`:

```http
Allow: GET, PATCH, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "created_at": "2026-12-18T19:08:40.060625+00:00",
    "deactivated_at": null,
    "display_name": "Renamed Person",
    "email_set": true,
    "id": "01a28a8e-6f30-7526-93e5-eb3e7561f206",
    "is_active": true,
    "last_sign_in_at": null,
    "locked": false,
    "mfa_enrolled": false,
    "must_change_password": false,
    "revoked_roles": [],
    "roles": [
      {
        "district_id": null,
        "expires_at": null,
        "id": "01a28a8e-6f5c-7737-a743-70296c439c5c",
        "reason": null,
        "revoked_at": null,
        "role": "checker",
        "starts_at": "2026-12-18T19:08:40.060625+00:00",
        "state": "kl"
      }
    ],
    "username": "renamed.k"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/users/01a28a8e-6f30-7526-93e5-eb3e7561f206"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### Account actions: `POST /staff/v1/users/{id}/{action}`

| Action | Body | What it does |
|---|---|---|
| `deactivate` | `{reason}` (optional) | Blocks the account and closes all its sessions at once. |
| `reactivate` | `{reason}` (optional) | Allows the account again. |
| `password` | `{password}` | Sets a new temporary password. Also unlocks the account and closes its sessions. The person must change it at next sign-in. |
| `unlock` | none | Ends a lock after failed sign-ins. |
| `mfa/reset` | none | For a lost phone: turns 2FA off, removes the recovery codes and closes all sessions. The person sets 2FA up again at the next sign-in. |

Request (test data):

```http
POST /staff/v1/users/01a28a8e-6e75-7578-aa25-aa08962eb37e/unlock
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "created_at": "2026-12-18T19:08:39.871459+00:00",
    "deactivated_at": null,
    "display_name": "Forgetful K",
    "email_set": false,
    "id": "01a28a8e-6e75-7578-aa25-aa08962eb37e",
    "is_active": true,
    "last_sign_in_at": null,
    "locked": false,
    "mfa_enrolled": true,
    "must_change_password": true,
    "revoked_roles": [],
    "roles": [
      {
        "district_id": null,
        "expires_at": null,
        "id": "01a28a8e-6ea2-739d-b91d-94db0e7769f2",
        "reason": null,
        "revoked_at": null,
        "role": "editor",
        "starts_at": "2026-12-18T19:08:39.871459+00:00",
        "state": "kl"
      }
    ],
    "username": "forgetful.k"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/users/01a28a8e-6e75-7578-aa25-aa08962eb37e/unlock"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/users/{id}/roles`
Grants a role: `{role, state, reason}`.

- `role` is `admin`, `editor`, `checker` or `extractor`.
- `state` is a state code such as `kl`. It is required for every role except admin; leave it out (or `null`) for a national admin.
- `reason` is optional text.

The answer is the whole account with its new `roles`. A role the person already holds in that state answers `409 already_granted`; a deactivated account answers `409 inactive` (reactivate it first).

Request (test data):

```http
POST /staff/v1/users/01a28a8e-6c7d-706e-b031-98ead6fb6e44/roles
Content-Type: application/json

{
  "role": "editor",
  "state": "kl"
}
```

Response `201`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "created_at": "2026-12-18T19:08:39.362722+00:00",
    "deactivated_at": null,
    "display_name": "Role Person",
    "email_set": false,
    "id": "01a28a8e-6c7d-706e-b031-98ead6fb6e44",
    "is_active": true,
    "last_sign_in_at": null,
    "locked": false,
    "mfa_enrolled": false,
    "must_change_password": false,
    "revoked_roles": [],
    "roles": [
      {
        "district_id": null,
        "expires_at": null,
        "id": "01a28a8e-6cab-70d6-a294-814292b56fad",
        "reason": null,
        "revoked_at": null,
        "role": "checker",
        "starts_at": "2026-12-18T19:08:39.362722+00:00",
        "state": "kl"
      },
      {
        "district_id": null,
        "expires_at": null,
        "id": "01a28a8e-6cb3-7d12-a465-1686683e9fc6",
        "reason": null,
        "revoked_at": null,
        "role": "editor",
        "starts_at": "2026-12-18T19:08:39.362722+00:00",
        "state": "kl"
      }
    ],
    "username": "role.person"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/users/01a28a8e-6c7d-706e-b031-98ead6fb6e44/roles"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `DELETE /staff/v1/users/{id}/roles/{grant id}`
Revokes a grant with `{reason}`. The grant moves to `revoked_roles` and stays in history.

Request (test data):

```http
DELETE /staff/v1/users/01a28a8e-6c7d-706e-b031-98ead6fb6e44/roles/01a28a8e-6cb3-7d12-a465-1686683e9fc6
Content-Type: application/json

{
  "reason": "Moved"
}
```

Response `200`:

```http
Allow: DELETE, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "created_at": "2026-12-18T19:08:39.362722+00:00",
    "deactivated_at": null,
    "display_name": "Role Person",
    "email_set": false,
    "id": "01a28a8e-6c7d-706e-b031-98ead6fb6e44",
    "is_active": true,
    "last_sign_in_at": null,
    "locked": false,
    "mfa_enrolled": false,
    "must_change_password": false,
    "revoked_roles": [
      {
        "district_id": null,
        "expires_at": null,
        "id": "01a28a8e-6cb3-7d12-a465-1686683e9fc6",
        "reason": null,
        "revoked_at": "2026-12-18T19:08:39.362722+00:00",
        "role": "editor",
        "starts_at": "2026-12-18T19:08:39.362722+00:00",
        "state": "kl"
      }
    ],
    "roles": [
      {
        "district_id": null,
        "expires_at": null,
        "id": "01a28a8e-6cab-70d6-a294-814292b56fad",
        "reason": null,
        "revoked_at": null,
        "role": "checker",
        "starts_at": "2026-12-18T19:08:39.362722+00:00",
        "state": "kl"
      }
    ],
    "username": "role.person"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/users/01a28a8e-6c7d-706e-b031-98ead6fb6e44/roles/01a28a8e-6cb3-7d12-a465-1686683e9fc6"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

**Guards:** an admin cannot deactivate themselves or remove their own admin role (`409 not_on_yourself`), and the last active admin can never lose the role (`409 last_admin`).

### `GET /staff/v1/users/roles`
The choices for the role and state drop-downs on the Staff accounts page (added 20 December 2026). `national` says whether a grant of the role may cover the whole country (only admin). `requires_mfa` says whether the holder must set up 2FA.

Response `200` (`data` only, test data):

```json
{
  "roles": [
    {"code": "extractor", "label": "Extractor", "description": "Loads the research workbook into the platform through the adapters.", "national": false, "requires_mfa": false},
    {"code": "checker", "label": "Checker", "description": "Sees what the extractor loaded and verifies each claim with one click.", "national": false, "requires_mfa": false},
    {"code": "editor", "label": "Editor", "description": "Edits details by adding a correcting claim that supersedes the old one. Cannot set a status.", "national": false, "requires_mfa": true},
    {"code": "admin", "label": "Admin", "description": "Manages users, roles and settings.", "national": true, "requires_mfa": true}
  ],
  "states": [
    {"code": "in", "label": "National"},
    {"code": "kl", "label": "Keralam"}
  ]
}
```

### `GET /staff/v1/users/{id}/history`
What happened to one account and who did it, newest first (added 20 December 2026): created, roles granted and revoked, deactivated and reactivated, password resets, unlocks, 2FA resets, and its sign-in events. `by` is the admin's username, `"system"` for an automatic event, or `null` when the account acted itself. No address, browser or email is kept. Paging: `page` and `page_size` (1 to 200, default 50); at most the 500 newest events.

Response `200` (`data` only, test data):

```json
{
  "id": "01a29301-72bd-7a1f-80ec-64e5c9a0738d",
  "total": 3,
  "page": 1,
  "page_size": 50,
  "events": [
    {"at": "2026-12-20T10:31:15.318747+00:00", "by": "main.admin", "event": "user_deactivated", "label": "User deactivated", "details": {"reason": {"en": "Left the team."}, "sessions_closed": 0}},
    {"at": "2026-12-20T10:31:15.318747+00:00", "by": "main.admin", "event": "role_granted", "label": "Role granted", "details": {"grant": "01a29301-72f1-75a8-a1b4-12769a59f42d", "role": "editor", "state": "kl"}},
    {"at": "2026-12-20T10:31:15.318747+00:00", "by": "main.admin", "event": "user_created", "label": "User created", "details": {}}
  ]
}
```

### `GET /staff/v1/activity`
The activity log: everything done on the platform, newest first, and who did it (added 30 December 2026). **Admins only**; other roles get `403 role_required`. It shows staff names, unlike a record's own history. Nothing new is stored, so it also covers everything done before it was added.

| Query | Meaning |
|---|---|
| `area` | `records`, `uploads`, `registers`, `settings` or `accounts`. |
| `action` | One action, such as `changed`, `verified`, `merged`, `data_loaded`, `role_granted` or `sign_in_failed`. `options.areas` in the answer lists every action with its label, ready for a drop-down. |
| `by` | Who did it: a staff username, a service name (such as `importer`) or an account ID. |
| `by_kind` | `person` leaves out everything the loaders did; `service` shows only that. |
| `kind` | Only records of this kind, such as `person` or `work`. |
| `state` | Only this state, such as `kl`. Entries that belong to no state are left out. |
| `from`, `to` | Dates (`YYYY-MM-DD`) in India time, both included. |
| `page`, `page_size` | Default 50 a page, at most 200. |

A wrong filter answers `400` naming it.

**Each entry has the same keys;** one that does not apply is `null`:
- `id`, `at`, `area`, `action`, `action_label`, `state`. Use `id` with `action` as the row key: an official ID that was added and later retired gives two entries with one `id`.
- `by`: `id`, `kind` (`person` or `service`), `username` and `name`. It is `null` when nobody is known, as for a failed sign-in.
- `subject`: what it was done to (`kind`, `kind_label`, `id`, `label`). For area `records`, `id` opens the record page.
- `field`, `before`, `after`, `reason`, `source`, `claim_id`: as in the record history, with `field` as `key` and `label`. For a merge, `before` is the retired person and `after` the kept one.
- `details`: a few more facts, such as the role that was granted.
- `last_change_only`: `true` for topics, body type labels, the coverage register, readers' messages, blocked readers and RTI requests. These change in place, so only the latest change is known, without its reason or old value. Unblocking a reader leaves no entry.

What a reader wrote and every contact detail stay out of the log.

Request:

```http
GET /staff/v1/activity?by_kind=person&from=2026-12-29
```

Response `200` (`data` only, made-up example):

```json
{
  "total": 1,
  "page": 1,
  "page_size": 50,
  "entries": [
    {
      "id": "01a292cc-f0da-734c-ab0d-057d3f525975",
      "at": "2026-12-30T09:33:51.336111+00:00",
      "area": "records",
      "action": "changed",
      "action_label": "Value changed",
      "by": {"id": "01a29301-72bd-7a1f-80ec-64e5c9a0738d", "kind": "person", "username": "edit.or", "name": "Edit Or"},
      "state": "kl",
      "subject": {"kind": "person", "kind_label": "Person", "id": "pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b", "label": "Test Candidate One"},
      "field": {"key": "honorific", "label": "Title"},
      "before": {"value": "Smt.", "label": "Smt."},
      "after": {"value": "Dr.", "label": "Dr."},
      "reason": {"en": "Spelling fixed from the official list."},
      "source": {"id": "0a2e5d331c11", "title": "Members of the Test Assembly", "kind": "editorial"},
      "claim_id": "01a292cc-f0da-734c-ab0d-057d3f525975",
      "details": {},
      "last_change_only": false
    }
  ],
  "options": {
    "areas": [
      {"code": "records", "label": "Records", "actions": [{"code": "added", "label": "Value added"}]}
    ]
  }
}
```

### Previews of account changes: `?check=1`
Every account write takes `?check=1` (added 20 December 2026): `POST /staff/v1/users`, `PATCH /staff/v1/users/{id}`, `POST /staff/v1/users/{id}/{action}`, `POST /staff/v1/users/{id}/roles` and `DELETE /staff/v1/users/{id}/roles/{grant id}`. The change runs in full, every guard answers as it would (for example `409` when deactivating the last admin), and then it is undone. A preview answers `200` with the usual answer plus `"check": true, "saved": false`. Use it for the console's Preview step before the admin confirms.

## 29. Records: find, read, add, correct, withdraw

The console edits 42 **kinds** of record (people, offices, elections, parties, places, promises, works, money, affidavits, sources). They all use the same calls. [Appendix B](#appendix-b-record-kinds-and-their-fields) lists every kind and field.

> **How editing works:** nothing is ever overwritten. Each change appends a new value (a **claim**) that supersedes the old one, with a reason. The old value stays in the record's history. A changed value is unverified (shows **?**) until a checker verifies it. Statuses, totals and IDs are never fields.

`{id}` is the record's public ID, encoded with `encodeURIComponent`, or its internal UUID.

### The write body

Every write (`POST`, `PUT`, `PATCH`, `DELETE`) takes a JSON body like this:

```json
{
  "values": { "title.en": "Road to the fish market", "due_on": "2026-03-31" },
  "reason": "Title corrected from the sanction order.",
  "source": { "id": "a1b2c3d4e5f6" },
  "expected": { "title.en": "0193f2c4-..." }
}
```

| Field | Meaning |
|---|---|
| `reason` | **Required on every write**, up to 1,000 characters. Stored with the change. |
| `values` | Field key → new value (`PATCH`, `PUT`, `POST`). Field keys and value types are in [Appendix B](#appendix-b-record-kinds-and-their-fields). |
| `source` | Where the value comes from: an existing source `{"id": "<hash12, public ID or UUID>"}`, or a web link `{"url", "title", "publisher"}` with optional `title_ml` (the title in Malayalam script), `official_reference` (the official number, such as a G.O. number), `document_on`, `record_type`, `page_count` (a whole number from 1), `kind` and `link_only`. A wrong optional detail answers `400` naming it (for example `` `source.title_ml` ``). Or, for a value the research team collected without a document, `{"collector": {"team", "collected_on", "method", "note"?}}`: `team` is the team's name (never a person's phone or email), `collected_on` a date not in the future, `method` one of the `collection_method` list in `GET /staff/v1/lists` (`field_visit`, `office_visit`, `phone_call_to_office`, `notice_board`, `ward_sabha`, `other`). One source is kept per team, date and method. It is refused (`422 needs_official_document`) for criminal cases, money amounts and election results (contests, votes and results). Optional on a correction (it then cites the source of the value it corrects). **Required when adding a record.** |
| `expected` | Field → the `claim_id` the person saw. If the field changed since, the answer is `409 changed_meanwhile` and nothing is saved. Always send it from edit forms. |
| `valid_from` | The date the value took effect, when known. Left out, a correction keeps the date of the value it corrects. |
| `machine_translated` | A list of text fields holding unreviewed machine translation. |
| `force_new` | Adding only: add the record even though a similar one exists. |
| `state` | Adding only: the record's state code. |
| `cascade` | Withdrawing only: also withdraw the records that belong to this one (a work's money events and place links, for example). |

**Value types:**

| `type` | Send |
|---|---|
| `text` | A string in the field's language. A `.ml` field must be in Malayalam script. No phone numbers or emails. |
| `plain` | A string with no language (a case number, an order number). |
| `date` | `YYYY-MM-DD`. |
| `whole`, `year` | A whole number. |
| `paise` | Whole paise as a number: ₹35 lakh is `350000000`. Never `"35 lakh"`, a decimal or a negative number. |
| `number` | A number of 0 or more. |
| `bool` | `true` or `false`. |
| `url` | A full web link starting with `https://` (`http://` is refused). A profile link must be on the site of its kind: Wikipedia on `wikipedia.org`, Facebook on `facebook.com` or `fb.com`, Instagram on `instagram.com`, X on `x.com` or `twitter.com`; an official website or profile page may be on any site. A person cannot have the same page twice, under any kind, even with other capitals or a trailing `/` (`409 exists`). |
| `code` | A code from the field's `codes` list, or the label the sheet uses (`"Work started"` is read as `work_started`). |
| `ref` | Another record's public ID. It must exist and must not be withdrawn. |

**Preview any write with `?check=1`.** The server runs the whole change and answers with what it would do, with `"check": true, "saved": false`, and saves nothing. Every write answer carries `check` and `saved`.

### `GET /staff/v1/kinds`
Every kind with its fields: the console's form schema.

**Each field has:**
- `key`, `type`, `label`, `required`.
- `required_on_create`: required when a record is added. It can be true while `required` is false: a person's Malayalam name is required for new people, but people added before the rule can still be edited without one.
- `placeholder` and `help`, where given: an example to show in the empty box, and a line to show under it.
- `language` (text fields).
- Code fields: `list` (the pick list), `codes` (every accepted code) and `options` (each code with its readable `label`, for the drop-down).
- Ref fields: `targets` (which kinds it may point to). Fill a ref field from [`GET /staff/v1/options/{kind}`](#get-staffv1optionskind), never from a typed ID.
- `create_only`: part of the ID, set when adding and never changed.

**Each kind has:**
- `can_create`: false when it cannot be added here (images and boundaries are uploaded; the rest come only from the loaders).
- `needs_source`: whether its forms show a Source box. False only for sources, which cite themselves.
- `columns`: the fields a table of this kind shows by default.
- `sections`: the kinds whose records hang on this one, and the field that links them (a person's profile links, office terms, candidacies). See [`GET /staff/v1/records/{id}/sections`](#get-staffv1recordsidsections).

Request (test data):

```http
GET /staff/v1/kinds
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "kinds": [
      {
        "can_create": true,
        "columns": [
          "name.en",
          "name.ml",
          "honorific",
          "gender_code"
        ],
        "fields": [
          {
            "help": "In Malayalam script.",
            "key": "name.ml",
            "label": "Name (Malayalam)",
            "language": "ml",
            "placeholder": "ഹൈബി ഈഡൻ",
            "required": false,
            "required_on_create": true,
            "type": "text"
          },
          {
            "codes": [
              "female",
              "male"
            ],
            "key": "gender_code",
            "label": "Gender",
            "list": "gender",
            "options": [
              {
                "code": "female",
                "label": "Female"
              },
              {
                "code": "male",
                "label": "Male"
              }
            ],
            "placeholder": "Choose",
            "required": false,
            "required_on_create": false,
            "type": "code"
          }
        ],
        "kind": "person",
        "label": "Person",
        "needs_source": true,
        "sections": [
          {
            "kind": "person_link",
            "label": "Profile link (Person)",
            "via": "person_id"
          },
          {
            "kind": "office_term",
            "label": "Office term (Person)",
            "via": "person_id"
          }
        ]
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/kinds"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/kinds/{kind}/records`
Every record of a kind as a table, paged. Use it for every section page of the console. A search is optional.

| Query | Meaning |
|---|---|
| `q` | Optional text to look for, in the label, the values and the labels of linked records and list values (any length). |
| `page`, `page_size` | Page from 1; 1 to 200 rows a page, default 50. |
| `place` | Only for `work`, and only `none`: the works that still wait for a place. |
| `sort` | `label` (the default for most kinds), `id`, `verified`, `unverified`, any field key, or a worked-out column (see below); put `-` in front for the reverse order. Empty values go last. |
| `withdrawn` | `true` or `false`; default both (withdrawn records are listed with a flag, so they can be restored). |
| `unverified` | `true`: records with at least one value still showing `?`; `false`: fully verified. |
| `current` | `true`: records with no end date (terms, memberships, wards still in force). |
| `merged` | People only: `true` for people merged into another. |
| `state` | A state code. |
| any field key | Keep records whose value of that field is this: a code (`gender_code=female`), a linked record's ID (`person_id=pap-person:…`) or `true`/`false`. |

**The answer:**
- `total`, `page`, `page_size`, `pages`, and `columns` (as in `GET /staff/v1/kinds`).
- `counts`: how many records each tab holds, with every other filter in use (`q`, `state`, fields, `current`, `merged`). It does not change with the `withdrawn` and `unverified` filters.
  - `all`, `live` and `withdrawn`.
  - `unverified`: live records with a value still showing `?` (`withdrawn=false&unverified=true`).
  - `verified`: live records with none (`withdrawn=false&unverified=false`).
- `rows`, one per record:
  - `id`, `entity_id`, `label`: a readable name such as "Test Candidate One" or "Councillor · Ward 3 Test Ward, Testtown Municipality".
  - `withdrawn`, `merged_into`, `current`, `state`.
  - `verification`: how many values are verified and how many still show `?`.
  - `values`: one entry per field.
    - `value` is what is shown.
    - `label` is present for list values and links to other records.
    - `claim_id`, `source`, `source_kind`, `valid_from` and `verified` describe the claim shown. `verified` is null for values that are part of the record's ID, which are not claims.
- `records`: the earlier search answer (`id`, `title`, `withdrawn`), kept for clients written against it. With `q`, it is the earlier search's result; new clients should read `rows`.

Request (test data):

```http
GET /staff/v1/kinds/person/records?q=candidate%20one
```

Response `200`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "columns": [
      "name.en",
      "name.ml",
      "honorific",
      "gender_code"
    ],
    "kind": "person",
    "label": "Person",
    "page": 1,
    "page_size": 50,
    "pages": 1,
    "records": [
      {
        "id": "pap-person:01a292c7-a669-797f-806f-a87aa881bd37",
        "title": "Test Candidate One",
        "withdrawn": false
      }
    ],
    "rows": [
      {
        "current": true,
        "entity_id": "01a292c7-a669-79ea-afae-75d0d414dc65",
        "id": "pap-person:01a292c7-a669-797f-806f-a87aa881bd37",
        "kind": "person",
        "label": "Test Candidate One",
        "merged_into": null,
        "state": "kl",
        "values": {
          "gender_code": {
            "claim_id": "01a292c7-a6cc-7a94-a8a4-426a9751244a",
            "label": "Female",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2031-05-10",
            "value": "female",
            "verified": false
          },
          "name.en": {
            "claim_id": "01a292c7-a6c4-728a-8068-be48fed54a14",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2031-05-10",
            "value": "Test Candidate One",
            "verified": false
          }
        },
        "verification": {
          "not_verified": 4,
          "verified": 0
        },
        "withdrawn": false
      }
    ],
    "total": 1
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/kinds/person/records?q=candidate%20one"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A linked record comes with its label (test data):

Request (test data):

```http
GET /staff/v1/kinds/office_term/records?page_size=1
```

Response `200`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "columns": [
      "post_id",
      "legislature_term_id",
      "term_key",
      "person_id",
      "party_id",
      "start_on"
    ],
    "kind": "office_term",
    "label": "Office term",
    "page": 1,
    "page_size": 1,
    "pages": 5,
    "records": [
      {
        "id": "pap-term:ocd-division/country:in/state:kl#minister:minister-for-testing@2031",
        "title": "Test Candidate One · Minister for testing · Kerala",
        "withdrawn": false
      }
    ],
    "rows": [
      {
        "current": true,
        "entity_id": "01a292c7-a6e4-75ab-a190-3cead1986e09",
        "id": "pap-term:ocd-division/country:in/state:kl#minister:minister-for-testing@2031",
        "kind": "office_term",
        "label": "Test Candidate One · Minister for testing · Kerala",
        "merged_into": null,
        "state": "kl",
        "values": {
          "end_on": {
            "value": null,
            "verified": null
          },
          "legislature_term_id": {
            "label": "20th Test Assembly",
            "value": "pap-legislature:ocd-division/country:in/state:kl#state_assembly@2031",
            "verified": null
          },
          "person_id": {
            "claim_id": "01a292c7-a6e7-79d5-9a95-43e815487800",
            "label": "Test Candidate One",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2031-05-20",
            "value": "pap-person:01a292c7-a669-797f-806f-a87aa881bd37",
            "verified": false
          },
          "post_id": {
            "label": "Minister for testing · Kerala",
            "value": "pap-post:ocd-division/country:in/state:kl#minister:minister-for-testing",
            "verified": null
          }
        },
        "verification": {
          "not_verified": 4,
          "verified": 0
        },
        "withdrawn": false
      }
    ],
    "total": 5
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/kinds/office_term/records?page_size=1"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### Worked-out columns and named tables
Some tables add columns that are worked out when asked, never stored (rule 5). They sit on each row next to `values`, and a `q` search also looks in them. Statuses and money come from the same rules engine as the public pages, so staff and the public see the same status; a promise or work that is not published yet shows `"code": null, "label": "Not published yet"`. Each column below can be used in `sort` (for object columns the `sort` inside it is used).

| Kind | Columns added | Default order |
|---|---|---|
| `post` | `holder` (the current holder's name, or null), `current_holders` (`id`, `label` of every term running today) | label |
| `legislature_term` | `members_entered` (`entered`: live office terms in it, `seats`), `sitting` (true while it runs today) | label |
| `election` | `when` (`code` `upcoming`, `polled` or `counted`, from the poll and counting dates and today; `label`), `contests`, `manifestos` (counts) | upcoming first (soonest first), then held ones newest first |
| `party` | `current_front` (`id`, `label`, or null), from the memberships running today | label |
| `front` | `member_parties` (`count`, `parties`: names of the member parties today) | label |
| `local_body` | `wards` (count), `district_now` (`id`, `label`, or null) | label |
| `district` | `local_bodies_now` (count) | label |
| `constituency` | `assembly_seats` (Assembly seats of a Lok Sabha seat), `wards_and_bodies` (wards and local bodies linked to an Assembly seat) | label |
| `promise` | `status` (`code`, `label` such as "No official record yet" or "In progress"), `progress` (`documented`, `target`, `unit`, `evidence`) | label |
| `work` | `status`, `money` (`sanctioned_paise`, `released_paise`, `spent_paise`, `spent_pct_of_released`), `multi_seat` | label |
| `affidavit` | `totals_paise` (`assets` and `liabilities`, each by owner such as `self` and `spouse`, plus `all`; subtotal lines left out) | label |
| `source_record` | `hash12`, `file` (`media_type`, `size_bytes`, or null for a link), `link_only`, `cited` (`claims` and `records` that cite it), `added_at` | newest first |
| `council_meeting` | `decisions` (count) | meeting date, newest first |
| `office_term`, `money_event` | none | start date or event date, newest first |

The same tables are served under readable paths, with the same query and answer as `GET /staff/v1/kinds/{kind}/records` (GET only; records are added through `POST /staff/v1/kinds/{kind}/records`):

| Path | Kind |
|---|---|
| `GET /staff/v1/posts` | `post` |
| `GET /staff/v1/house-terms` | `legislature_term` |
| `GET /staff/v1/office-terms` | `office_term` |
| `GET /staff/v1/elections` | `election` |
| `GET /staff/v1/sources` | `source_record` (search by the 12-character ID with `q`) |

Request (test data):

```http
GET /staff/v1/posts?page_size=2&sort=-holder
```

One row of the response `200` (`values` left out):

```json
{
  "current": true,
  "current_holders": [
    {
      "id": "pap-person:01a292d2-2a79-77f1-b187-b06e50a95986",
      "label": "Test Councillor Three"
    }
  ],
  "entity_id": "01a292d2-2a7d-77b3-840f-d4b3ff21caf6",
  "holder": "Test Councillor Three",
  "id": "pap-post:ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3#councillor",
  "kind": "post",
  "label": "Councillor · Ward 3 Test Ward, Testtown Municipality",
  "merged_into": null,
  "state": "kl",
  "verification": {
    "not_verified": 0,
    "verified": 0
  },
  "withdrawn": false
}
```

One row of `GET /staff/v1/sources` (test data, `values` left out):

```json
{
  "added_at": "2026-12-20T09:39:35.792089+00:00",
  "cited": {
    "claims": 37,
    "records": 11,
    "sort": 11
  },
  "file": null,
  "hash12": "b5dc79124708",
  "id": "pap-src:link:b5dc79124708274804ddff5ef363f3c852290283429c1bc39f5bfd440bceb173",
  "label": "https://example.org/pap-test/form20.pdf",
  "link_only": false
}
```

A promise row adds, for example, `"status": {"code": "in_progress", "label": "In progress", "sort": 1}` and `"progress": {"documented": 120.0, "evidence": 1, "target": 500.0, "unit": "homes"}`; an affidavit row adds `"totals_paise": {"assets": {"all": 255000000, "self": 5000000, "spouse": 250000000}, "liabilities": {"all": 12000000, "self": 12000000}}`.

### `GET /staff/v1/kinds/{kind}/export`
A section's table as a CSV file, for the "Export CSV" button. It takes the same filters as `GET /staff/v1/kinds/{kind}/records` (`q`, `withdrawn`, `unverified`, `state`, any field, `sort`) and returns every matching record, not one page. Any staff role may call it.

- The file is UTF-8 with a byte order mark, so Excel shows Malayalam correctly. It downloads as `pap-{kind}-{date}.csv`.
- Columns: `ID`, `Name shown`, `State`, `Withdrawn` (yes or no), `Values not verified`, then one column per field, headed by the field's label (as in `GET /staff/v1/kinds`). A list value shows its label ("Female"); yes/no fields show yes or no.
- A link to another record is two columns: its readable name (`Person`) and its ID (`Person (ID)`).

```http
GET /staff/v1/kinds/person/export?q=candidate
```

```text
ID,Name shown,State,Withdrawn,Values not verified,Name (English),Name (Malayalam),Title,Gender
pap-person:01a29301-6a50-7e30-9309-7373623815fb,Test Candidate One,kl,no,4,Test Candidate One,ടെസ്റ്റ് ഒന്ന്,Smt.,Female
```

### `GET /staff/v1/kinds/{kind}/import-template`
An empty import file for this kind. Any staff role. `as=xlsx` (default) or `as=csv`; it downloads as `pap-{kind}-template.xlsx` or `.csv`.

- **Excel:** four tabs. **Data** has the columns to fill, with drop-downs for listed values. **Columns** says for each column whether it is required, its format and its rules. **Accepted values** lists every allowed value. **How to use** has the instructions.
- **CSV:** the same columns, with the rules and an example in the first rows.
- Rows whose `ID` cell starts with `#` are notes (rules and the example). The import never reads them, so they may stay in the file.

### `POST /staff/v1/kinds/{kind}/import`
Add or change a section's records from an Excel or CSV file in the columns of the template or the export: the "Import" button. Needs the editor role. Send `multipart/form-data`:

| Field | Meaning |
|---|---|
| `file` | **Required.** An `.xlsx` workbook without macros (its **Data** tab, or else its first tab), or a UTF-8 CSV file (Excel's "CSV UTF-8"). At most 2 MB and 2,000 rows. |
| `reason` | **Required.** Stored with every change. |
| `source` | The Source box as JSON text, as on every write (a web link, `{"id": …}` or `{"collector": …}`). Needed for rows that add a record; rows that change one may leave it out (each value then cites the source of the value it corrects). |

**How rows are read:**
- **A row with an `ID`** changes that record, only the values that differ. Fields that are part of the record's ID (such as a term's person and post) are never changed by an import.
- **A row without an `ID`** adds a record. If the same record exists already, the row counts as unchanged, so importing the same file twice adds nothing.
- **An empty cell changes nothing**; clear a value on the record's Edit form.
- **Column headings** are the field labels from the export, or field keys. `Name shown`, `State`, `Withdrawn` and `Values not verified` are ignored.
- **Links to other records:** the `… (ID)` column if filled; otherwise the name must match exactly one live record of the right kind. A name that matches none or several is a problem, never a guess.
- **Values:** dates as `YYYY-MM-DD` or `DD-MM-YYYY`; whole numbers and paise in figures (commas allowed, words such as "35 lakh" refused); yes/no; list values as their label or code. Every value goes through the same checks as the Edit form and shows `?` until a checker verifies it.

**All or nothing.** The whole file is checked first. With `?check=1` nothing is saved and the answer shows what would happen. If any row has a problem, nothing is saved and the answer is `422 import_problems`, with the same report in `error.details`.

**The answer:** `kind`, `rows`, `added` (`row`, `id`, `label`, `changes`), `changed` (`row`, `id`, `label`, `fields`, `changes`), `unchanged` (`row`, `id`), `problems` (`row`, `column`, `message`; row 1 is the heading row), `duplicates` (`row`, `same_as_row`: the same record twice in the file) and `unknown_columns`.

Each item of `changes` is one value: `field`, `label`, `before`, `after`, and `before_label` and `after_label`, how the value reads when that differs (a linked record's name, a list label, Yes or No, an amount in rupees). `before` is `null` when the field was empty.

Request (test data). The file has two rows: row 2 gives an existing person a title, row 3 adds a new person:

```http
POST /staff/v1/kinds/person/import?check=1
Content-Type: multipart/form-data

file=people.csv
reason=From the 2031 members list
source={"url": "https://example.org/pap-test/list.pdf", "title": "Test list", "publisher": "Test"}
```

```text
ID,Name (English),Title,Name (Malayalam),Gender
pap-person:01a29301-6a50-7e30-9309-7373623815fb,Test Candidate One,Dr.,,
,Test Csv Person,,ടെസ്റ്റ് വ്യക്തി,Female
```

Response `200` (`data` only):

```json
{
  "added": [{
    "id": "pap-person:01a29301-7242-7315-92b9-537218b362ad", "label": "Test Csv Person", "row": 3,
    "changes": [{"field": "name.en", "label": "Name (English)", "before": null, "before_label": null, "after": "Test Csv Person", "after_label": null}, "…"]
  }],
  "changed": [{
    "fields": ["honorific"], "id": "pap-person:01a29301-6a50-7e30-9309-7373623815fb", "label": "Test Candidate One", "row": 2,
    "changes": [{"field": "honorific", "label": "Title", "before": "Smt.", "before_label": null, "after": "Dr.", "after_label": null}]
  }],
  "check": true,
  "duplicates": [],
  "kind": "person",
  "problems": [],
  "rows": 2,
  "saved": false,
  "unchanged": [],
  "unknown_columns": []
}
```

A file with a problem answers `422 import_problems` and saves nothing. `details` holds the same report, with each problem by row and column, for example a new person without a Malayalam name:

```json
{
  "code": "import_problems",
  "message": "1 problem(s) in the file; nothing was saved.",
  "details": {
    "added": [], "changed": [], "duplicates": [], "kind": "person",
    "problems": [{"column": "Name (Malayalam)", "message": "required", "row": 2}],
    "rows": 1, "unchanged": [], "unknown_columns": []
  }
}
```

A cell equal to the value already shown changes nothing, whichever source the file cites, so importing the same file twice adds and changes nothing.

### `GET /staff/v1/options/{kind}`
Drop-down choices for a field that points to another record. Withdrawn records and people merged into another are left out. Current records come first: no end date, and for elections, contests, House terms and manifestos the newest. Each option has `id`, `label`, `detail` (a second line that tells similar options apart, such as dates or an LGD code), `current` and `state`.

| Query | Meaning |
|---|---|
| `q` | Optional text to look for. |
| `page`, `page_size` | As in the table. |
| any field key | As in the table, for example `place_id=…` for the posts of one place, or `body_code=…` for one House. |
| `for_election` | Seats only (`constituency`, `ward`): the seats that fit that election's type. |
| `for_post` | House terms only: the terms of that post's House. |

Request (test data):

```http
GET /staff/v1/options/post?page_size=2
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "kind": "post",
    "options": [
      {
        "current": true,
        "detail": null,
        "id": "pap-post:ocd-division/country:in/state:kl/mty:999001#chairperson",
        "label": "Chairperson · Testtown Municipality",
        "state": "kl"
      },
      {
        "current": true,
        "detail": null,
        "id": "pap-post:ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3#councillor",
        "label": "Councillor · Ward 3 Test Ward, Testtown Municipality",
        "state": "kl"
      }
    ],
    "page": 1,
    "page_size": 2,
    "total": 5
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/options/post?page_size=2"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/lists`
Every pick list with each code's readable label, and which list each code field uses (`fields`: kind, then field, then list name). Use it to show labels instead of codes.

Request (test data):

```http
GET /staff/v1/lists
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "fields": {
      "person": {
        "gender_code": "gender",
        "honorific": null
      }
    },
    "lists": {
      "end_kind": [
        {
          "code": "term_end",
          "label": "Term ended"
        },
        {
          "code": "resigned",
          "label": "Resigned"
        },
        {
          "code": "died",
          "label": "Died"
        }
      ],
      "gender": [
        {
          "code": "female",
          "label": "Female"
        },
        {
          "code": "male",
          "label": "Male"
        },
        {
          "code": "third_gender",
          "label": "Third gender"
        }
      ]
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/lists"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/records/{id}/sections`
A record with the records that hang on it, for its View and Edit pages:
- a person's profile links, office terms, candidacies and party positions
- an election's contests and manifestos
- a front's member parties
- a local body's wards, district links, Assembly segments and council meetings
- a promise's places, evidence and government statements
- a work's money events, places and site checks

**The answer:**
- `record`: the record as a table row.
- `sections`: one per kind that hangs on it. Each has `kind`, `label`, `via` (the field that names this record), `count` (live records), `columns` and `rows` (table rows). Live records come before withdrawn ones, and current ones first.
- `images`: the record's images, each with role, file, source, description, credit, licence, withdrawn flag and verification counts.

`only=person_link,office_term` limits the answer to those sections. A merged person's ID leads to the kept person, with `redirected_from`.

Request (test data):

```http
GET /staff/v1/records/pap-person%3A01a292c7-a669-797f-806f-a87aa881bd37/sections?only=person_link,office_term
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "images": [],
    "record": {
      "current": true,
      "entity_id": "01a292c7-a669-79ea-afae-75d0d414dc65",
      "id": "pap-person:01a292c7-a669-797f-806f-a87aa881bd37",
      "kind": "person",
      "label": "Test Candidate One",
      "merged_into": null,
      "state": "kl",
      "values": {
        "name.en": {
          "claim_id": "01a292c7-a6c4-728a-8068-be48fed54a14",
          "source": "0a2e5d331c11",
          "source_kind": "official_document",
          "valid_from": "2031-05-10",
          "value": "Test Candidate One",
          "verified": false
        }
      },
      "verification": {
        "not_verified": 4,
        "verified": 0
      },
      "withdrawn": false
    },
    "sections": [
      {
        "columns": [
          "person_id",
          "link_kind_code",
          "url"
        ],
        "count": 1,
        "kind": "person_link",
        "label": "Profile link",
        "rows": [
          {
            "current": true,
            "entity_id": "01a292c7-a763-7dcc-a371-da08dad3175f",
            "id": "pap-personlink:pap-person:01a292c7-a669-797f-806f-a87aa881bd37#wikipedia:7a92e3e9dd2a",
            "kind": "person_link",
            "label": "Wikipedia: https://example.org/pap-test/wiki/one",
            "merged_into": null,
            "state": "kl",
            "values": {
              "link_kind_code": {
                "claim_id": "01a292c7-a768-70c7-92ab-13546249ec31",
                "label": "Wikipedia",
                "source": "0a2e5d331c11",
                "source_kind": "official_document",
                "valid_from": "2031-05-05",
                "value": "wikipedia",
                "verified": false
              },
              "url": {
                "claim_id": "01a292c7-a766-76e8-bff8-55f492e4f1c0",
                "source": "0a2e5d331c11",
                "source_kind": "official_document",
                "valid_from": "2031-05-05",
                "value": "https://example.org/pap-test/wiki/one",
                "verified": false
              }
            },
            "verification": {
              "not_verified": 2,
              "verified": 0
            },
            "withdrawn": false
          }
        ],
        "via": "person_id"
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a292c7-a669-797f-806f-a87aa881bd37/sections?only=person_link,office_term"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/people`
The Person page table: every person in the database, published or not, withdrawn and merged included. It takes every query of [`GET /staff/v1/kinds/{kind}/records`](#get-staffv1kindskindrecords), plus:

| Query | Meaning |
|---|---|
| `published` | `true`: people with a public page; `false`: people without one (withdrawn, merged, or never shown). |
| `missing=name_ml` | People with no Malayalam name (they can be edited to add one). |
| `complete` | `true`: all 7 completeness items filled; `false`: at least one missing. |
| `needs_checking` | `true`: the person or one of their live records still has a value showing `?`. |
| `sort` | Also `completeness` and `family_verification` (fewest first; `-` for the reverse). |

**`counts`** here holds the total of each tab of this page, with every other filter in use. It does not change with the four filters it counts.

| Count | The same as asking for |
|---|---|
| `all` | none of the four |
| `incomplete` | `complete=false` |
| `name_ml_missing` | `missing=name_ml` |
| `unpublished` | `published=false` |
| `needs_checking` | `needs_checking=true` |

**Each row adds:**
- `published`.
- `malayalam_name_missing`.
- `completeness`: `filled` of `counted` (7), and `missing`, a list of the missing items, each with `item` and `label`. The 7 items are:
  - Name (English)
  - Name (Malayalam)
  - Title
  - Gender
  - at least one live profile link
  - at least one live office term or election stood in
  - a portrait
- `family_verification`: values verified and still showing `?` across the person and their live profile links, office terms, candidacies and party positions. `verification` counts the person's own fields only.
- `counts`: live profile links, office terms and candidacies.

All of these are worked out when asked; none is stored.

Request (test data):

```http
GET /staff/v1/people?q=candidate%20one
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "columns": [
      "name.en",
      "name.ml",
      "honorific",
      "gender_code"
    ],
    "kind": "person",
    "label": "Person",
    "page": 1,
    "page_size": 50,
    "pages": 1,
    "rows": [
      {
        "completeness": {
          "counted": 7,
          "filled": 6,
          "missing": [
            {
              "item": "portrait",
              "label": "A portrait photo"
            }
          ],
          "sort": 6
        },
        "counts": {
          "candidacies": 1,
          "office_terms": 2,
          "profile_links": 1
        },
        "current": true,
        "entity_id": "01a292cc-e927-721e-b223-ce8ca2dc5ee4",
        "family_verification": {
          "not_verified": 21,
          "sort": 21,
          "verified": 0
        },
        "id": "pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b",
        "kind": "person",
        "label": "Test Candidate One",
        "malayalam_name_missing": false,
        "merged_into": null,
        "published": true,
        "state": "kl",
        "values": {
          "name.en": {
            "claim_id": "01a292cc-e9b0-79e5-9cb1-d9ba9857e0af",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2031-05-10",
            "value": "Test Candidate One",
            "verified": false
          },
          "name.ml": {
            "claim_id": "01a292cc-e9b4-7219-9549-cbb820990bd1",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2031-05-10",
            "value": "ടെസ്റ്റ് ഒന്ന്",
            "verified": false
          }
        },
        "verification": {
          "not_verified": 4,
          "verified": 0
        },
        "withdrawn": false
      }
    ],
    "total": 1
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/people?q=candidate%20one"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/people/{id}`
One person with every stored detail, for the View and Edit pages. It is the answer of [`GET /staff/v1/records/{id}/sections`](#get-staffv1recordsidsections) (the person, their sections and images), plus:
- `published`.
- `completeness`: as in the table.
- `verification`: `verified`, `not_verified`, and `waiting`, every value still showing `?` with its record, field label, claim ID and value. This is the list the verification bar opens.
- `affidavits`: the affidavits filed with the person's candidacies, as table rows.
- `external_ids`: official IDs, each with system, scope, key and whether it is retired.
- `merges`: `merged_into` (the kept person, if this one was merged) and `merged_from` (people merged into this one), each with ID and label.

`only=` limits the sections, as in `sections`. A merged person's ID leads to the kept person, with `redirected_from`. Any other kind of record answers `404`.

Request (test data):

```http
GET /staff/v1/people/pap-person%3A01a292cc-e925-735e-aea7-c5e15a375e9b?only=person_link
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "affidavits": [],
    "completeness": {
      "counted": 7,
      "filled": 6,
      "missing": [
        {
          "item": "portrait",
          "label": "A portrait photo"
        }
      ],
      "sort": 6
    },
    "external_ids": [
      {
        "id": "01a292cc-e92a-7660-a75a-b325e812ae19",
        "key": "ac-77:test candidate one",
        "retired": false,
        "scope": "pap-contest:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "system": "eci_result_row",
        "system_label": "ECI result row"
      }
    ],
    "images": [],
    "merges": {
      "merged_from": [],
      "merged_into": null
    },
    "published": true,
    "record": {
      "current": true,
      "entity_id": "01a292cc-e927-721e-b223-ce8ca2dc5ee4",
      "id": "pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b",
      "kind": "person",
      "label": "Test Candidate One",
      "merged_into": null,
      "state": "kl",
      "values": {
        "name.en": {
          "claim_id": "01a292cc-e9b0-79e5-9cb1-d9ba9857e0af",
          "source": "0a2e5d331c11",
          "source_kind": "official_document",
          "valid_from": "2031-05-10",
          "value": "Test Candidate One",
          "verified": false
        }
      },
      "verification": {
        "not_verified": 4,
        "verified": 0
      },
      "withdrawn": false
    },
    "sections": [
      {
        "columns": [
          "person_id",
          "link_kind_code",
          "url"
        ],
        "count": 1,
        "kind": "person_link",
        "label": "Profile link",
        "rows": [
          {
            "current": true,
            "entity_id": "01a292cc-eaa9-774b-a680-829ab4ffdbc6",
            "id": "pap-personlink:pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b#wikipedia:7a92e3e9dd2a",
            "kind": "person_link",
            "label": "Wikipedia: https://example.org/pap-test/wiki/one",
            "merged_into": null,
            "state": "kl",
            "values": {
              "url": {
                "claim_id": "01a292cc-eaad-7715-bdc4-167aa868ef12",
                "source": "0a2e5d331c11",
                "source_kind": "official_document",
                "valid_from": "2031-05-05",
                "value": "https://example.org/pap-test/wiki/one",
                "verified": false
              }
            },
            "verification": {
              "not_verified": 2,
              "verified": 0
            },
            "withdrawn": false
          }
        ],
        "via": "person_id"
      }
    ],
    "verification": {
      "not_verified": 21,
      "verified": 0,
      "waiting": [
        {
          "claim_id": "01a292cc-e9b0-79e5-9cb1-d9ba9857e0af",
          "field": "name.en",
          "field_label": "Name (English)",
          "kind": "person",
          "record": "pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b",
          "record_label": "Test Candidate One",
          "value": "Test Candidate One",
          "value_label": null
        },
        {
          "claim_id": "01a292cc-e9b4-7219-9549-cbb820990bd1",
          "field": "name.ml",
          "field_label": "Name (Malayalam)",
          "kind": "person",
          "record": "pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b",
          "record_label": "Test Candidate One",
          "value": "ടെസ്റ്റ് ഒന്ന്",
          "value_label": null
        }
      ]
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/people/pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b?only=person_link"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/records/{id}/cited-by`
Every record and field that cites a source: the "Cited by" part of a source's Edit form. `{id}` is the source's public ID, entity UUID or 12-character ID. Any staff role may call it. Any other kind of record answers `400`.

| Query | Meaning |
|---|---|
| `kind` | Only records of this kind, such as `person` or `office_term`. |
| `page`, `page_size` | Page from 1; 1 to 200 rows a page, default 50. |

**The answer:**
- `source`: `id` and `label` of the source.
- `total`, `page`, `page_size`, `pages`.
- `by_kind`: how many records of each kind cite it (`kind`, `label`, `records`), for filter chips.
- `rows`, newest citation first, one per record:
  - `id`, `kind`, `kind_label`, `label` (a readable name, never an ID)
  - `fields`: the fields whose values cite this source (`key`, `label`)
  - `claims`: how many values, old ones included, cite it
  - `latest`: when it was last cited

Request (test data):

```http
GET /staff/v1/records/b5dc79124708/cited-by?page_size=1
```

Response `200` (`data` only; `by_kind` cut to its first 3 entries):

```json
{
  "by_kind": [
    {
      "kind": "candidacy",
      "label": "Candidacy",
      "records": 2
    },
    {
      "kind": "constituency",
      "label": "Constituency (seat)",
      "records": 2
    },
    {
      "kind": "contest",
      "label": "Contest (one seat in one election)",
      "records": 1
    }
  ],
  "page": 1,
  "page_size": 1,
  "pages": 11,
  "rows": [
    {
      "claims": 4,
      "fields": [
        {
          "key": "name.en",
          "label": "Name (English)"
        },
        {
          "key": "name.ml",
          "label": "Name (Malayalam)"
        },
        {
          "key": "parent_pc_id",
          "label": "Lok Sabha seat it lies in"
        },
        {
          "key": "reservation_code",
          "label": "Reserved for"
        }
      ],
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "kind": "constituency",
      "kind_label": "Constituency (seat)",
      "label": "Testac (AC 77)",
      "latest": "2026-12-20T09:48:56.132385+00:00"
    }
  ],
  "source": {
    "id": "pap-src:link:b5dc79124708274804ddff5ef363f3c852290283429c1bc39f5bfd440bceb173",
    "label": "https://example.org/pap-test/form20.pdf"
  },
  "total": 11
}
```

### `GET /staff/v1/records/{id}/history`
The change history of a record and of the records attached to it, newest first, for the History tab of every View and Edit page. For a person it covers the person and their profile links, office terms, candidacies, party positions, affidavits and photos. For an election it covers the election, its contests and its manifestos, and so on for every kind. Nothing new is stored: it reads the claims ledger, Verified clicks and person merges.

| Query | Meaning |
|---|---|
| `include` | `sections` (default): the record and its attached records; `self`: the record only. |
| `change` | `added`, `changed`, `cleared`, `withdrawn`, `restored`, `verified`, `merged` or `merge_reversed`. |
| `kind`, `field`, `record` | Only changes to that kind, field or attached record. |
| `from`, `to` | Dates (`YYYY-MM-DD`) of when the change was recorded. |
| `page`, `page_size` | As in the tables (default 50 a page). |

**Each entry:**
- `at`: when the change was recorded.
- `change`.
- `record`, `record_label`, `kind`, `kind_label`: which record changed.
- `field`, `field_label`: which field changed.
- `before` and `after`: each a value, with a `label` for list values and linked records; null when there is none.
- `valid_from`, `reason`.
- `source`: its 12-character `id`, `title` and `kind`.
- `claim_id`.
- `recorded_by`: a service name (such as `importer`) or the roles of the staff member who made the change (such as `editor`). It is never a person's name.

Merge entries carry `merge_id`. The answer also gives `records`, the number of records covered, and `total`.

Request (test data):

```http
GET /staff/v1/records/pap-person%3A01a292cc-e925-735e-aea7-c5e15a375e9b/history?page_size=2
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "entries": [
      {
        "after": {
          "label": "Dr.",
          "value": "Dr."
        },
        "at": "2026-12-20T09:33:51.336111+00:00",
        "before": {
          "label": "Smt.",
          "value": "Smt."
        },
        "change": "changed",
        "claim_id": "01a292cc-f0da-734c-ab0d-057d3f525975",
        "field": "honorific",
        "field_label": "Title",
        "kind": "person",
        "kind_label": "Person",
        "reason": {
          "en": "Spelling fixed from the official list."
        },
        "record": "pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b",
        "record_label": "Test Candidate One",
        "recorded_by": "admin",
        "source": {
          "id": "0a2e5d331c11",
          "kind": "editorial",
          "title": "Members of the Test Assembly"
        },
        "valid_from": "2031-05-10"
      },
      {
        "after": {
          "value": 0
        },
        "at": "2026-12-20T09:33:51.336111+00:00",
        "before": null,
        "change": "added",
        "claim_id": "01a292cc-ead8-76a4-bf95-40c6f1e1f07f",
        "field": "declared_case_count",
        "field_label": "Pending cases declared",
        "kind": "affidavit",
        "kind_label": "Affidavit (Form 26)",
        "reason": null,
        "record": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b@2031-03-20",
        "record_label": "Affidavit · Test Candidate One · Test Assembly 2031 · Testac (AC 77)",
        "recorded_by": "importer",
        "source": {
          "id": "11f1b85aeee2",
          "kind": "official_document",
          "title": "Affidavit, Test Candidate One"
        },
        "valid_from": "2031-03-20"
      }
    ],
    "id": "pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b",
    "include": "sections",
    "label": "Test Candidate One",
    "page": 1,
    "page_size": 2,
    "records": 6,
    "total": 30
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a292cc-e925-735e-aea7-c5e15a375e9b/history?page_size=2"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/records/{id}`
Every field of a record: the value shown, its `claim_id`, source, date, verified flag and full history, plus whether the record is withdrawn. Use the `claim_id`s as `expected` in the edit form.

Request (test data):

```http
GET /staff/v1/records/pap-person%3A01a28a87-9b52-7afb-9b6a-49d3615cfb43
```

Response `200`:

```http
Allow: GET, PUT, PATCH, DELETE, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "fields": [
      {
        "history": [
          {
            "chain_seq": 1,
            "claim_id": "01a28a87-9b32-729b-9a05-f31ebff1b1d4",
            "reason": null,
            "recorded_at": "2026-12-18T19:01:08.122638+00:00",
            "recorded_by": "importer",
            "source": "5402791b5bf9",
            "source_kind": "official_document",
            "valid_from": "2032-01-01",
            "value": "Test Kept Person"
          }
        ],
        "key": "name.en",
        "label": "Name (English)",
        "language": "en",
        "required": true,
        "shown": {
          "claim_id": "01a28a87-9b32-729b-9a05-f31ebff1b1d4",
          "source": "5402791b5bf9",
          "source_kind": "official_document",
          "valid_from": "2032-01-01",
          "value": "Test Kept Person",
          "verified": false
        },
        "type": "text"
      },
      {
        "history": [],
        "key": "name.ml",
        "label": "Name (Malayalam)",
        "language": "ml",
        "required": false,
        "shown": null,
        "type": "text"
      }
    ],
    "id": "pap-person:01a28a87-9b2a-73b6-a1e1-1bcef168853e",
    "kind": "person",
    "redirected_from": "pap-person:01a28a87-9b52-7afb-9b6a-49d3615cfb43",
    "withdrawal_history": [],
    "withdrawn": false
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a87-9b52-7afb-9b6a-49d3615cfb43"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/kinds/{kind}/records`
Adds a record. A `source` is required. The new record gets the same ID the loaders would give it, so a later workbook upload finds it instead of adding a duplicate. Answers `201` (or `200` with `?check=1`).

- A person whose name matches an existing person answers `409 possible_duplicate`, listing them. Open the existing one, or resend with `force_new: true` if it really is a different person.
- A record that already exists answers `409 exists` with `details.id`. If it is withdrawn, restore it instead.
- Every field with `required_on_create: true` in `GET /staff/v1/kinds` must be given, or the answer is `400` with `details.missing`. A person needs both `name.en` and `name.ml` (in Malayalam script). People added before this rule can still be edited without a Malayalam name, but once they have one it cannot be cleared.

Request (test data):

```http
POST /staff/v1/kinds/front/records
Content-Type: application/json

{
  "values": {
    "short_name.en": "NTF"
  },
  "reason": "Spelling fixed from the official list.",
  "source": {
    "url": "https://example.org/eci/parties-2031",
    "title": "List of political parties",
    "publisher": "Test Election Commission",
    "record_type": "member_list"
  }
}
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "check": false,
    "created": true,
    "id": "pap-front:in/ntf",
    "kind": "front",
    "saved": true,
    "source": "68a20f8e8413",
    "valid_from": "2032-01-01",
    "values": {
      "short_name.en": {
        "claim_id": "01a28a85-a427-760f-89dd-3947faef38be",
        "value": "NTF"
      }
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/kinds/front/records"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `PATCH /staff/v1/records/{id}` and `PUT /staff/v1/records/{id}`
`PATCH` corrects some fields. `PUT` sets every editable field; a missing one is refused. The answer lists `changed` (each field's before and after) and `unchanged` (fields that already had that value).

A preview:

Request (test data):

```http
PATCH /staff/v1/records/pap-person%3A01a28a7d-5acc-76bf-accf-bff0436157ab?check=1
Content-Type: application/json

{
  "values": {
    "name.en": "Test Candidate Won"
  },
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: GET, PUT, PATCH, DELETE, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "changed": [
      {
        "after": {
          "claim_id": "01a28a7d-5f3a-79cd-9523-13ea1a8d679a",
          "source": "0a2e5d331c11",
          "source_kind": "editorial",
          "valid_from": "2031-05-10",
          "value": "Test Candidate Won",
          "verified": false
        },
        "before": {
          "claim_id": "01a28a7d-5b2e-7cdb-a13b-cb500e4f50c2",
          "value": "Test Candidate One"
        },
        "field": "name.en"
      }
    ],
    "check": true,
    "id": "pap-person:01a28a7d-5acc-76bf-accf-bff0436157ab",
    "kind": "person",
    "saved": false,
    "unchanged": []
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a7d-5acc-76bf-accf-bff0436157ab?check=1"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A saved correction:

Request (test data):

```http
PATCH /staff/v1/records/pap-person%3A01a28a7d-4d75-70bb-a042-d9ba95b8a031
Content-Type: application/json

{
  "values": {
    "name.en": "Test Candidate Won"
  },
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: GET, PUT, PATCH, DELETE, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "changed": [],
    "check": false,
    "id": "pap-person:01a28a7d-4d75-70bb-a042-d9ba95b8a031",
    "kind": "person",
    "saved": true,
    "unchanged": [
      "name.en"
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a7d-4d75-70bb-a042-d9ba95b8a031"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

Someone else changed the field meanwhile:

Request (test data):

```http
PATCH /staff/v1/records/pap-person%3A01a28a7d-61b1-7eee-9b5d-30e484bbccf9
Content-Type: application/json

{
  "values": {
    "name.en": "Second Edit"
  },
  "reason": "Spelling fixed from the official list.",
  "expected": {
    "name.en": "01a28a7d-621f-7dd2-8497-9eeabb3f6aaa"
  }
}
```

Response `409`:

```http
Cache-Control: no-store
Allow: GET, PUT, PATCH, DELETE, HEAD, OPTIONS
```

```json
{
  "as_of": "2032-01-01",
  "data": null,
  "error": {
    "code": "changed_meanwhile",
    "details": {
      "shown_now": {
        "name.en": "01a28a7d-668a-7a5a-9ff7-1e4cfc86567b"
      }
    },
    "message": "These fields changed since you opened the record; reload and try again."
  },
  "has_error": true,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a7d-61b1-7eee-9b5d-30e484bbccf9"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 409
}
```

### `DELETE /staff/v1/records/{id}/fields/{key}`
Clears one value (with a `reason`). A required field cannot be cleared.

Request (test data):

```http
DELETE /staff/v1/records/pap-person%3A01a28a7e-08d5-7ac8-a9c9-24f5cdac9738/fields/name.ml
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: DELETE, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "changed": [
      {
        "after": {
          "claim_id": "01a28a7e-0cff-7831-80f5-d86c0ab8f402",
          "source": "0a2e5d331c11",
          "source_kind": "editorial",
          "valid_from": "2031-05-10",
          "value": null,
          "verified": false
        },
        "before": {
          "claim_id": "01a28a7e-095b-7f00-90c5-0f6bcb663e93",
          "value": "ടെസ്റ്റ് ഒന്ന്"
        },
        "field": "name.ml"
      }
    ],
    "check": false,
    "id": "pap-person:01a28a7e-08d5-7ac8-a9c9-24f5cdac9738",
    "kind": "person",
    "saved": true,
    "unchanged": []
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a7e-08d5-7ac8-a9c9-24f5cdac9738/fields/name.ml"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `DELETE /staff/v1/records/{id}`
**Withdraws** the record (a soft delete) with a `reason`. It leaves every public page, list, count and total, but its history stays and it can be restored. Records that belong to it block the withdrawal (`409 has_children`) unless you send `cascade: true`.

Request (test data):

```http
DELETE /staff/v1/records/pap-scheme%3Akl%2Ftest_ads
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: GET, PUT, PATCH, DELETE, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "also": [],
    "changed": true,
    "check": false,
    "id": "pap-scheme:kl/test_ads",
    "saved": true,
    "withdrawn": true
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-scheme:kl/test_ads"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/records/{id}/restore`
Undoes a withdrawal (with a `reason`). After a cascade, restore the parent first, then each child you want back.

Request (test data):

```http
POST /staff/v1/records/pap-front%3Ain%2Ftf/restore
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "changed": true,
    "check": false,
    "id": "pap-front:in/tf",
    "saved": true,
    "withdrawn": false
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-front:in/tf/restore"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### Warnings before a save

A **warning** points out something staff should look at before saving, such as a similar person already in PAP, or a verified value about to show `?` again. A warning is not an error: errors (the table in [Edit error codes](#edit-error-codes)) block a save, while a warning can be accepted.

Every add (`POST /staff/v1/kinds/{kind}/records` and `POST /staff/v1/records/{id}/add/{kind}`), correction (`PATCH` and `PUT /staff/v1/records/{id}`) and withdraw (`DELETE /staff/v1/records/{id}`) answers a `warnings` list. Each warning has:

| Field | Meaning |
|---|---|
| `code` | What the warning is about (table below). |
| `field` | The field it is about, or null for the whole record. Show the warning next to that field. |
| `message` | A sentence to show as it is. |
| `links` | Records to open, each `{"id", "label"}`, such as the similar person. |
| `needs_accepting` | `true`: the save is refused until the warning is accepted. `false`: a note only. |

**The flow:**

1. Send the write with `?check=1` (the Preview step). It saves nothing and answers the warnings, with errors first if there are any.
2. Show each warning. For the ones with `needs_accepting: true`, staff tick "I have read this".
3. Send the same write without `?check=1`, adding `"accept_warnings": ["<code>", ...]` to the body with the codes staff accepted.
4. A save that leaves out a warning that needs accepting answers `409 warnings_not_accepted` and saves nothing. `details.warnings` holds every warning and `details.missing` the codes not accepted. A warning raised after the preview (because someone else changed the data meanwhile) is caught the same way, so nobody skips one by accident.

`accept_warnings` must be a list of codes; anything else answers `400`. Accepting a code that was not raised does nothing.

| `code` | When | Needs accepting |
|---|---|---|
| `similar_person` | Adding a person whose name matches one in PAP closely (also when `force_new` is sent for the exact same name). `links` lists the people. | yes |
| `before_house_term` | An office term starts before its House or council term's first sitting. | yes |
| `after_house_term` | An office term starts after its House or council term ended. | yes |
| `open_after_house_ended` | An office term has no end date though its House or council term has ended. | yes |
| `source_link_only` | The source is link-only, so the value will not be published. | yes |
| `source_after_value` | The source's document date is after the value's start date. | yes |
| `changes_verified` | A correction replaces a value a checker verified; the new value shows `?` again. | yes |
| `hides_public_page` | Withdrawing a person hides their public page and their name in every list. | yes |
| `withdraws_verified` | Withdrawing a record with verified values. | yes |
| `nothing_to_change` | A correction where every value equals the one shown. | no |
| `malayalam_name_missing` | Editing a person who still has no Malayalam name (D2): a reminder to add it. | no |

Real preview of correcting a verified English name (`PATCH /staff/v1/records/pap-person%3A01a2931e-…?check=1`, the `data` part):

```json
{
  "warnings": [
    {
      "code": "changes_verified",
      "field": "name.en",
      "links": [],
      "message": "A checker verified Name (English); the new value will show ? again until it is verified.",
      "needs_accepting": true
    }
  ],
  "check": true,
  "saved": false
}
```

The same write sent without `accept_warnings`:

```json
{
  "status": 409,
  "has_error": true,
  "data": null,
  "error": {
    "code": "warnings_not_accepted",
    "details": {
      "missing": [
        "changes_verified"
      ],
      "warnings": [
        {
          "code": "changes_verified",
          "field": "name.en",
          "links": [],
          "message": "A checker verified Name (English); the new value will show ? again until it is verified.",
          "needs_accepting": true
        }
      ]
    },
    "message": "Read the warnings and send their codes in `accept_warnings` to save anyway."
  }
}
```

Sent again with `"accept_warnings": ["changes_verified"]`, it saves (`"saved": true`) and still lists the warning it accepted.

### Previews: readable labels and effects

The Preview step (`?check=1`) and the saved answer of every write now carry what the confirm screen needs (N17), so the console never shows IDs or codes:

- **Corrections** (`PATCH`, `PUT`): each item of `changed` adds `label` (the field's name), and its `before` and `after` add `label`, a readable value for links, pick lists and yes/no fields (`null` for plain text, which reads as it is). The answer adds `record` (`{"id", "label"}`).
- **Adds:** each item of `values` adds `label` (the field's name) and `value_label` (the readable value, or `null` for plain text).
- **Every write, merge and Verified click** adds `effects`: what else happens, each `{"code", "message", "links"}`.

| Effect `code` | On | Meaning |
|---|---|---|
| `shows_unverified` | add, correction | The new values show `?` until a checker verifies them. |
| `pages_refreshed` | correction | The public pages that show this record are refreshed. |
| `hidden` | withdraw | The record stops showing on the public site and in drop-downs; it can be restored. |
| `withdrawn_with_it` | withdraw with `cascade` | The attached records withdrawn in the same step, listed in `links`. |
| `shown_again` | restore | The record shows again with the values it had. |
| `redirects` | merge | The retired person's ID and page lead to the person kept. The answer also adds `people` (both, with labels). |
| `split_again` | reverse a merge | The two people show separately again. |
| `question_mark_dropped` | Verified, bulk verify | How many values stop showing `?`. |

Real `data` of the preview above (the parts this adds):

```json
{
  "changed": [
    {
      "after": {
        "claim_id": "01a2931e-f1b7-7b5b-896f-3c03765e9a5f",
        "label": null,
        "source": "0a2e5d331c11",
        "source_kind": "editorial",
        "valid_from": "2031-05-10",
        "value": "Test Candidate Uno",
        "verified": false
      },
      "before": {
        "claim_id": "01a2931e-eb73-728e-8316-66e8fb7bc67b",
        "label": null,
        "value": "Test Candidate One"
      },
      "field": "name.en",
      "label": "Name (English)"
    }
  ],
  "record": {
    "id": "pap-person:01a2931e-eb04-7f03-b172-bb053e13ea3f",
    "label": "Test Candidate Uno"
  },
  "effects": [
    {
      "code": "shows_unverified",
      "links": [],
      "message": "1 new value(s) will show ? until a checker verifies them."
    },
    {
      "code": "pages_refreshed",
      "links": [
        {
          "id": "pap-person:01a2931e-eb04-7f03-b172-bb053e13ea3f",
          "label": "Test Candidate Uno"
        }
      ],
      "message": "The public pages that show this record are refreshed."
    }
  ]
}
```

### `POST /staff/v1/records/{id}/add/{kind}`

Adds a record on its parent's page (D33): an office term from a person's Edit form, a contest from an election's, a ward from a local body's. `{id}` is the parent; the parent field of the new record is filled in from the address, so the form has no drop-down for it. Same body, `?check=1`, warnings and answer as [`POST /staff/v1/kinds/{kind}/records`](#post-staffv1kindskindrecords). Editors only.

- `?via=<field>` picks the field when the kind can hang on the parent in more than one way.
- Sending the parent field with a different record answers `400 wrong_parent`. A kind that cannot hang on this parent answers `400`.
- The parent must be live.

### What to add next: `next`

Every add and correction answers `next`, a list of follow-on records the console can offer, each already filled in (D33, N50). Nothing is saved until staff confirm; each offer goes through Preview and Confirm like any write, cites a source and shows `?` until verified.

| `action` | Offered after | What it fills in |
|---|---|---|
| `add_office_term` | A candidacy saved with result `won`. | The person, the post of the seat (MLA, MP, councillor), the House or council term formed by that election, the party, the start date (the counting date) and how it began (`elected` or `by_election`). The source defaults to the one the candidacy cites. |
| `add_contests_for_all_seats` | A new general election. | A path to add a contest for every seat of that type in the state in one step. |
| `add_wards` | A new local body. | A path to add its wards as a range. |

Each offer has `label` (a sentence for the button), `method`, `path`, `body` (the filled-in write; add a `reason`), `missing` (fields PAP cannot fill yet, which staff must pick) and `note`.

Real answer of adding a won candidacy on a person's page (the `data` part, shortened):

```json
{
  "id": "pap-candidacy:eci/kl/2033-02/ac-bye-77#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a2931e-eb33-7c7e-8246-d174d6c5035e",
  "kind": "candidacy",
  "values": {
    "party_id": {
      "claim_id": "01a2931e-f2bb-737b-8b33-5c8050dc5d7a",
      "label": "Party",
      "value": "independent",
      "value_label": "Independent"
    },
    "result": {
      "claim_id": "01a2931e-f2be-7c44-88ab-7c77d48a6b87",
      "label": "Declared result",
      "value": "won",
      "value_label": "Won"
    }
  },
  "effects": [
    {
      "code": "shows_unverified",
      "links": [],
      "message": "The new candidacy shows ? until a checker verifies it."
    }
  ],
  "next": [
    {
      "action": "add_office_term",
      "body": {
        "source": {
          "id": "a423e90c3767"
        },
        "values": {
          "party_id": "independent",
          "person_id": "pap-person:01a2931e-eb33-7c7e-8246-d174d6c5035e",
          "post_id": "pap-post:ocd-division/country:in/state:kl/delimitation:2008/ac:77#mla",
          "start_kind_code": "by_election",
          "start_on": "2033-02-13"
        }
      },
      "label": "Add the office term Test Candidate Two won (Testac (AC 77))",
      "method": "POST",
      "missing": [
        "legislature_term_id"
      ],
      "note": "Check the post and the House term; PAP holds no House or council term for it yet, so add that first. The source defaults to the one the candidacy cites; add a reason.",
      "path": "/staff/v1/records/pap-person%3A01a2931e-eb33-7c7e-8246-d174d6c5035e/add/office_term"
    }
  ],
  "warnings": []
}
```

Here the by-election formed no House term in PAP yet, so `legislature_term_id` is in `missing`.

### `POST /staff/v1/records/{id}/contests/all-seats`

Adds a contest for every seat of the election's type in its state (for example all 140 Assembly seats), with one source and reason. `{id}` is the election. Body: `{"source": {…}, "reason": "…"}`. Editors only.

- Each request is all or nothing and adds up to 500 contests. `remaining` says how many seats still wait: send the same request again until it is 0. Seats that already have a contest in this election are listed in `already_there` and not added again.
- Only the seats of the delimitation in force in the election's year are used (the latest one not after it; for wards, of each local body).
- `?check=1` previews the list and saves nothing.
- `400` if PAP holds no seats of that type in the state yet.

### `POST /staff/v1/records/{id}/wards/range`

Adds the wards of a local body as a range. `{id}` is the local body. Body: `{"from": 1, "to": 74, "delimitation_year": 2025, "source": {…}, "reason": "…"}` (`from` defaults to 1). Editors only.

- All or nothing, up to 500 wards. Wards that exist are listed in `already_there`.
- Whole numbers from 1 upwards; anything else answers `400`.

Real preview (`?check=1`, the `data` part):

```json
{
  "added": [
    {
      "id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:40",
      "label": "Ward 40, Testtown Municipality"
    },
    {
      "id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:41",
      "label": "Ward 41, Testtown Municipality"
    }
  ],
  "already_there": [],
  "check": true,
  "kind": "ward",
  "local_body": "ocd-division/country:in/state:kl/mty:999001",
  "saved": false
}
```

### Edit error codes

| HTTP | `code` | Meaning, and what to show |
|---|---|---|
| 400 | `bad_request` | A value or the request was refused. `details.fields` maps each field to its problem; every problem comes at once. |
| 400 | `unknown_field` | The kind has no such field. Statuses and totals are never fields. |
| 400 | `wrong_parent` | Adding on a parent's page: the body names a different parent. |
| 404 | `not_found` | No such record or kind. |
| 409 | `changed_meanwhile` | Someone else edited the field. Reload the record. |
| 409 | `warnings_not_accepted` | The save raised warnings that need accepting (`details.warnings`, `details.missing`). Show them and resend with `accept_warnings`. See [Warnings before a save](#warnings-before-a-save). |
| 409 | `exists` | The record already exists (`details.id`). Restore it if it is withdrawn. |
| 409 | `possible_duplicate` | A record with the same name exists (`details`). Open it, or resend with `force_new`. |
| 409 | `has_children` | Other records belong to this one (`details.children`). Offer `cascade`. |
| 409 | `still_used` | Live records depend on this one (`details.used_by`). |
| 409 | `still_named` | Live records name this one in a value (`details.named_by`). |
| 409 | `withdrawn` | The record is withdrawn. Restore it first. |
| 409 | `parent_withdrawn` | Restore the parent first (`details.withdrawn_parents`). |
| 409 | `twin_live` | A replacement of this record is live; restoring both would count one document twice. |
| 422 | `part_of_id` | The field is part of the ID. Withdraw the record and add the right one. |
| 422 | `rule_broken` | The change breaks a rule: end before start, a target with no unit, a percentage over 100. `details.fields` names it. |
| 422 | `wrong_document` | The value needs another kind of source. What a candidate declared needs their affidavit, never news. |
| 422 | `needs_affidavit` | A date of birth needs the person's own affidavit, or a member profile on sansad.in or niyamasabha.org, as its `source`. |
| 422 | `not_mp_or_mla` | A date of birth is kept only for a person with an MP or MLA term. |
| 422 | `add_affidavit_first` | A date of birth was sent while adding a person. Add their term and affidavit first, then edit the person. |
| 422 | `dated_too_early` | `valid_from` is older than the value shown, so the new value would not show. |
| 422 | `not_creatable`, `not_editable` | This kind cannot be added or edited here. |
| 409 | `cycle` | Merges only: the merge would point a person at themselves. |
| 409 | `already_reversed` | Merges only: this merge was reversed already. |
| 409 | `resolved` | Merge queue only: the item is resolved already. |
| 409 | `closed` | Reports and RTI only: the report or request is closed. |
| 413 | `too_large` | Uploads: the file is larger than allowed. |
| 422 | `wrong_kind` | Uploads: this kind of record has no images or no boundary. |
| 503 | `not_set_up`, `unavailable` | Edits or uploads are not set up on this server. |
| 429 | `too_many_requests` | More than 600 writes an hour from this connection. |

> **Special notes:**
> - **IDs never change.** Correcting a name or title keeps the ID. The page slug follows the new name, and old links keep working.
> - **Sources.** A source's file, hash and link never change; its title, publisher, reference, date, type and page count can be corrected. Marking a source link-only (`publishable: false`) cannot be undone here. A source cited by any live record cannot be withdrawn.
> - **Documents added twice.** A document re-added after its first entry was withdrawn gets a new ID ending in `~2`. The old one then cannot be restored while the new one is live.

### `GET /staff/v1/overview`
Every statistic of the console's Dashboard page in one answer, shaped for charts. Everything is counted when asked, never stored. Any staff role may call it.

| Query | Meaning |
|---|---|
| `days` | How many days of activity to return, 7 to 365; default 30. |
| `state` | Only records of this state, such as `kl`. Merge cases and readers' reports are counted for every state. |

**The answer:**
- `totals`: live `records`, `withdrawn`, `verified_values`, `unverified_values` (values shown now) and `verified_share` (per cent, or null when there are no values). For the headline tiles.
- `sections`: the side-menu groups (People and offices, Elections, Parties and fronts, Places, Manifestos and promises, Works and site checks, Funds, Declarations, Councils, Sources and reference), each with one row per kind: `records`, `withdrawn`, `verified_values`, `unverified_values`. For a bar chart per group.
- `people`: `total`, `published`, `not_published`, `malayalam_name_missing`, `with_portrait` (people merged into another are left out).
- `waiting_for_checker`: the 10 kinds with the most values still showing `?`, most first.
- `activity`: `days` and `series`, one entry per day, oldest first, with `values_changed` (values added, changed, withdrawn or restored) and `values_verified`. For a line chart.
- `coverage`: `states` (the coverage states in use, with labels) and `datasets`, each with `counts` by state and `places`. For a stacked bar per dataset.
- `queues`: `merge_cases_open`, `reports_open`, `rti_requests_open`.

Request (test data):

```http
GET /staff/v1/overview?days=7
```

Response `200` (`data` only; `sections` cut to its first group and two kinds, `activity.series` to the last two days, `waiting_for_checker` to two rows):

```json
{
  "activity": {
    "days": 7,
    "series": [
      {
        "date": "2026-12-19",
        "values_changed": 0,
        "values_verified": 0
      },
      {
        "date": "2026-12-20",
        "values_changed": 163,
        "values_verified": 0
      }
    ]
  },
  "as_of": "2026-12-20",
  "coverage": {
    "datasets": [
      {
        "counts": {
          "requested": 1
        },
        "dataset": "affidavits_mla_and_mp_candidates",
        "label": "Affidavits MLA and MP candidates",
        "places": 1
      }
    ],
    "states": [
      {
        "code": "requested",
        "label": "Requested"
      }
    ]
  },
  "people": {
    "malayalam_name_missing": 0,
    "not_published": 0,
    "published": 4,
    "total": 4,
    "with_portrait": 0
  },
  "queues": {
    "merge_cases_open": 1,
    "reports_open": 0,
    "rti_requests_open": 0
  },
  "sections": [
    {
      "group": "People and offices",
      "kinds": [
        {
          "kind": "person",
          "label": "Person",
          "records": 4,
          "unverified_values": 15,
          "verified_values": 0,
          "withdrawn": 0
        },
        {
          "kind": "person_link",
          "label": "Profile link",
          "records": 1,
          "unverified_values": 2,
          "verified_values": 0,
          "withdrawn": 0
        }
      ]
    }
  ],
  "state": null,
  "totals": {
    "records": 59,
    "unverified_values": 160,
    "verified_share": 0.0,
    "verified_values": 0,
    "withdrawn": 0
  },
  "waiting_for_checker": [
    {
      "kind": "office_term",
      "label": "Office term",
      "unverified_values": 17
    },
    {
      "kind": "affidavit_asset",
      "label": "Asset (affidavit)",
      "unverified_values": 15
    }
  ]
}
```

### `GET /staff/v1/search`
The console's search box in the top bar: every kind of record, published or not, withdrawn ones included and flagged. It matches:
- the words of any name, title or text value shown now, in English or Malayalam, as a part of the text or a near spelling;
- a person's name typed any way ("vd sadishan" for "V. D. Satheesan"), as the public search does;
- an ID pasted in: a public ID, an entity UUID or a source's 12-character ID.

Any staff role may call it.

| Query | Meaning |
|---|---|
| `q` | **Required**, at least 2 characters. |
| `kind` | Only records of this kind, such as `person`. |
| `limit` | 1 to 50 results; default 20. |

**The answer:** `q`, `total` (all matches), `by_kind` (matches per kind, most first, for filter chips) and `results`, best first; on a tie a match on the record's own name or title comes first. Each result has `id`, `kind`, `kind_label`, `label` (a readable name), `state`, `withdrawn`, `matched` (`field`, its `label`, and the `text` that matched) and `score` (2 for an exact ID, 1 for text that contains `q`, lower for near spellings). Open a result with `GET /staff/v1/records/{id}`, or `GET /staff/v1/people/{id}` for a person.

Request (test data, a misspelt name):

```http
GET /staff/v1/search?q=tst%20candidat%20one&limit=3
```

Response `200` (`data` only):

```json
{
  "by_kind": [
    {
      "count": 2,
      "kind": "candidacy",
      "label": "Candidacy"
    },
    {
      "count": 2,
      "kind": "person",
      "label": "Person"
    },
    {
      "count": 1,
      "kind": "affidavit",
      "label": "Affidavit (Form 26)"
    }
  ],
  "q": "tst candidat one",
  "results": [
    {
      "id": "pap-person:01a292e3-378f-709d-a751-29bd4a0817c8",
      "kind": "person",
      "kind_label": "Person",
      "label": "Test Candidate One",
      "matched": {
        "field": "name.en",
        "label": "Name (English)",
        "text": "Test Candidate One"
      },
      "score": 0.737,
      "state": "kl",
      "withdrawn": false
    },
    {
      "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a292e3-378f-709d-a751-29bd4a0817c8@2031-03-20",
      "kind": "affidavit",
      "kind_label": "Affidavit (Form 26)",
      "label": "Affidavit · Test Candidate One · Test Assembly 2031 · Testac (AC 77)",
      "matched": {
        "field": "name_in_affidavit",
        "label": "Name as written in the affidavit",
        "text": "Test Candidate One"
      },
      "score": 0.636,
      "state": "kl",
      "withdrawn": false
    },
    {
      "id": "pap-candidacy:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a292e3-378f-709d-a751-29bd4a0817c8",
      "kind": "candidacy",
      "kind_label": "Candidacy",
      "label": "Test Candidate One · Test Assembly 2031 · Testac (AC 77)",
      "matched": {
        "field": "name_on_ballot",
        "label": "Name on the ballot",
        "text": "Test Candidate One"
      },
      "score": 0.636,
      "state": "kl",
      "withdrawn": false
    }
  ],
  "total": 5
}
```

## 30. Verified

### `POST /staff/v1/records/{id}/verify`
The checker's **Verified** button. Needs the checker (or admin) role.

| Field | Meaning |
|---|---|
| `fields` | Optional: only these fields. Without it, every value the record shows is verified. |
| `expected` | Field → the `claim_id` the checker looked at. If a value changed since, the answer is `409 changed_meanwhile` and nothing is verified. |
| `reason` | Optional. Defaults to "Checked against the cited source." |

The answer lists `verified` (newly verified fields), `already_verified`, and each field's claim ID.

- One verification per value: verifying again adds nothing.
- A value replaced by a newer edit is never verified; the newer value is what to check.
- The public pages drop the **?** for a verified value. A later edit brings the **?** back with the new value.
- A withdrawn record answers `409 withdrawn`.

Request (test data):

```http
POST /staff/v1/records/pap-person%3A01a28a8c-e402-7d1b-b2a3-cd16174a649a/verify
Content-Type: application/json

{
  "fields": [
    "name.en"
  ]
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "already_verified": [
      "name.en"
    ],
    "check": false,
    "claims": {
      "name.en": "01a28a8c-e419-7fdd-9e92-cfe3f3a4e33b"
    },
    "id": "pap-person:01a28a8c-e402-7d1b-b2a3-cd16174a649a",
    "kind": "person",
    "saved": true,
    "verified": []
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a8c-e402-7d1b-b2a3-cd16174a649a/verify"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/unverified?kind=&page=&page_size=`
The checker's work queue: records whose current values still show **?**, those waiting longest first. One call gives everything a row of the To verify page needs.

| Parameter | Meaning |
|---|---|
| `kind` | Optional: one kind only, such as `person`. |
| `page`, `page_size` | The page, from 1, and its size, 1 to 200 (50 when left out). |
| `limit` | The older way: the first 1 to 200 records. It cannot be sent together with `page` or `page_size` (`400`). |

**The answer:** `total` (every record waiting, an exact number), `page`, `page_size`, `pages`, `more` (whether a later page exists) and `records`. Each record has:

- `label`: its readable name, the same as in the kind tables.
- `state`: the state it belongs to. The list shows every state; a checker can verify only the states they cover.
- `unverified`: how many of its values show **?**, and `waiting_since`: when the oldest of them was recorded.
- `values`: only the values that show **?**, field → value, in the same shape as in the kind tables (`value`, `label` for links and codes, `claim_id`, `source`, `source_kind`, `valid_from`). Send the claim IDs back as `expected` in `POST /staff/v1/verify`, so a record that changed meanwhile is skipped.

Records leave the list as they are verified, so after verifying, read page 1 again instead of going on to the next page.

Request (test data):

```http
GET /staff/v1/unverified?kind=office_term&page=1&page_size=1
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "more": true,
    "page": 1,
    "page_size": 1,
    "pages": 5,
    "records": [
      {
        "id": "pap-term:ocd-division/country:in/state:kl/delimitation:2008/ac:77#mla@2031",
        "kind": "office_term",
        "label": "Test Candidate One · MLA · Testac (AC 77)",
        "state": "kl",
        "unverified": 4,
        "values": {
          "party_id": {
            "claim_id": "01a2c04c-c474-728d-9908-994218b046c9",
            "label": "Test Party Alpha (TPA)",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2026-12-29",
            "value": "pap-party:in/tpa",
            "verified": false
          },
          "person_id": {
            "claim_id": "01a2c04c-c470-7b0a-93cf-d89c445ec49f",
            "label": "Test Candidate One",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2026-12-29",
            "value": "pap-person:01a2c04c-c3ef-7dfb-b1f3-9bbb17247aed",
            "verified": false
          },
          "start_kind_code": {
            "claim_id": "01a2c04c-c483-77b4-b1ab-cc1087f4df41",
            "label": "Elected",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2026-12-29",
            "value": "elected",
            "verified": false
          },
          "start_on": {
            "claim_id": "01a2c04c-c478-7b95-96fa-856221a890ea",
            "source": "0a2e5d331c11",
            "source_kind": "official_document",
            "valid_from": "2026-12-29",
            "value": "2031-05-10",
            "verified": false
          }
        },
        "waiting_since": "2026-12-29T05:36:24.490140+00:00"
      }
    ],
    "total": 5
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/unverified?kind=office_term&page=1&page_size=1"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/verify`
Verify many records at once: the "Verify selected" action of the To verify page. Needs the checker role (admins may too). Add `?check=1` to preview: the answer is the same and nothing is saved.

| Body | Meaning |
|---|---|
| `items` | The ticked records, each `{"id", "fields"?, "expected"?}` as for one record: without `fields` every value shown is verified; `expected` (field → the `claim_id` the checker saw) skips the record if a value changed meanwhile. At most 500. |
| `all` | Instead of `items`: every record still showing `?`, optionally of one kind (`{"kind": "person"}` or `{}`), the longest waiting first, up to 500. `more` in the answer says whether more are waiting. |
| `reason` | Optional; default "Checked against the cited source." |

Each value still gets its own Verified event, recorded as the signed-in checker. A record is **skipped, not refused**, when it changed since the page loaded (`changed_meanwhile`), was withdrawn (`withdrawn`), lies outside the checker's states (`out_of_scope`), was not found (`not_found`) or shows no value; the others are verified. Only a malformed body answers `400`.

**The answer:** `verified_records`, `verified_values`, `already_verified_values`, `skipped_records`, `more`, `records` (one per record, as `POST /staff/v1/records/{id}/verify` answers) and `skipped` (`id`, `kind`, `reason`, `message`, and `details` where given).

Request (test data):

```http
POST /staff/v1/verify
Content-Type: application/json
```

```json
{
  "items": [
    {
      "id": "pap-person:01a292dd-931b-796a-babd-e51980ad88ef",
      "fields": [
        "name.en",
        "gender_code"
      ]
    },
    {
      "id": "pap-person:01a292dd-9347-7393-8e49-016e048176af",
      "expected": {
        "name.en": "01000000-0000-7000-8000-000000000000"
      }
    }
  ]
}
```

Response `200` (`data` only; the second person's name changed after the page loaded):

```json
{
  "already_verified_values": 0,
  "check": false,
  "more": false,
  "records": [
    {
      "already_verified": [],
      "claims": {
        "gender_code": "01a292dd-9389-74aa-a4f8-74ceec0b3e1a",
        "name.en": "01a292dd-9380-7b66-8c6e-55e884544a9a"
      },
      "id": "pap-person:01a292dd-931b-796a-babd-e51980ad88ef",
      "kind": "person",
      "verified": [
        "name.en",
        "gender_code"
      ]
    }
  ],
  "saved": true,
  "skipped": [
    {
      "details": {
        "no_longer_shown": [],
        "now_shown": {
          "name.en": "01a292dd-935b-7ac0-8850-585b1925c64a"
        }
      },
      "id": "pap-person:01a292dd-9347-7393-8e49-016e048176af",
      "kind": "person",
      "message": "A value changed after you opened the record; look again before verifying.",
      "reason": "changed_meanwhile"
    }
  ],
  "skipped_records": 1,
  "verified_records": 1,
  "verified_values": 2
}
```

## 31. Official IDs

An official ID (ECI number, LGD code, SEC code, Wikidata ID, an order number) is how the loaders find a record. A wrong one sends data to the wrong record, so editors can retire it. It is never deleted, and a retired mapping is never added back by a later upload.

### `GET /staff/v1/records/{id}/external-ids`
The record's official IDs, live and retired.

Request (test data):

```http
GET /staff/v1/records/ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001/external-ids
```

Response `200`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "external_ids": [],
    "id": "ocd-division/country:in/state:kl/mty:999001",
    "kind": "local_body"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/ocd-division/country:in/state:kl/mty:999001/external-ids"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/records/{id}/external-ids`
Adds an official ID with a `source` and a `reason`. One ID names one record: an ID another live record holds is refused (retire that one first).

Request (test data):

```http
POST /staff/v1/records/ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001/external-ids
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list.",
  "source": {
    "url": "https://example.org/gov/departments",
    "title": "List of departments",
    "publisher": "Test Government",
    "record_type": "government_order"
  },
  "system": "wikidata",
  "key": "Q42"
}
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "changed": true,
    "check": false,
    "external_id": "01a28a85-419c-71e6-8cd7-b5fd153e6104",
    "id": "ocd-division/country:in/state:kl/mty:999001",
    "key": "Q42",
    "saved": true,
    "scope": null,
    "source": "cf34b2b701bf",
    "system": "wikidata"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/ocd-division/country:in/state:kl/mty:999001/external-ids"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `POST /staff/v1/external-ids/{uuid}/retire`
Retires an official ID with a `reason`.

Request (test data):

```http
POST /staff/v1/external-ids/01a28a85-1c78-73a4-a85f-29784f42b694/retire
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "changed": false,
    "check": false,
    "external_id": "01a28a85-1c78-73a4-a85f-29784f42b694",
    "id": "ocd-division/country:in/state:kl/mty:999001",
    "saved": true
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/external-ids/01a28a85-1c78-73a4-a85f-29784f42b694/retire"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 32. Field observation documents

### `GET` and `POST /staff/v1/records/{id}/observation-sources`
A field observation's extra documents (photos, notes): list them, or add one with a `source` and a `reason`.

Request (test data):

```http
POST /staff/v1/records/pap-observation%3Apap-work%3Akl%2Ftest_sdf%2Ftst-1-2025%232032-02-10%237eb3cdc4/observation-sources
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list.",
  "source": {
    "url": "https://example.org/visits/road-2032.jpg",
    "title": "Road photo",
    "publisher": "Test field team",
    "record_type": "other"
  }
}
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "added": true,
    "check": false,
    "id": "pap-observation:pap-work:kl/test_sdf/tst-1-2025#2032-02-10#7eb3cdc4",
    "saved": true,
    "source": "a68a324eefdb"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-observation:pap-work:kl/test_sdf/tst-1-2025%232032-02-10%237eb3cdc4/observation-sources"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

## 33. Files: documents, images, boundaries

Each upload is a **multipart form** with `file`, `reason` and the fields below. Where a `source` is taken, send it as the same JSON object as in other writes, encoded as a text field. `?check=1` works as for other writes and writes no file. A file's type is read from its bytes, not its name, and it is stored once under its SHA-256.

```js
const form = new FormData();
form.append("file", file);                       // from <input type="file">
form.append("reason", "Sanction order from the KWA office");
form.append("title", "Sanction order KWA/ALV/WO/2026/88");
form.append("publisher", "Kerala Water Authority");
const res = await fetch(`${BASE}/staff/v1/documents`, {
  method: "POST",
  headers: { Authorization: `Bearer ${access}` }, // do not set Content-Type yourself
  body: form,
});
```

### `POST /staff/v1/documents`
A source document up to 10 MB (`PAP_MAX_DOCUMENT_MB`, 1 to 10), kept on the server's own disk in the private archive (`PAP_ARCHIVE_DIR`) as a source record. The same code stores the portraits; only the folder differs, because a document may not be republishable.

Accepted, read from the file's bytes: PDF; jpg, png, webp; Word, Excel and PowerPoint (`.docx`, `.xlsx`, `.pptx`); OpenDocument (`.odt`, `.ods`, `.odp`); UTF-8 text (`.csv`, `.txt`). Refused with **415 `wrong_type`**: files with macros, password-protected files, old `.doc`/`.xls`/`.ppt` files, damaged files and zips that unpack to more than 100 MB. Too large: **413 `too_large`**.

| Field | Required | Meaning |
|---|---|---|
| `file` | yes | The document. |
| `title`, `publisher` | yes | What it is and who issued it. |
| `title_ml` | no | The title in Malayalam script. |
| `page_count` | no | Number of pages, a whole number from 1. |
| `reason` | yes | Why it is added. |
| `record_type` | no | The document type (default `other`). |
| `document_on`, `official_reference`, `original_url` | no | Its date, its own number, its original link. |
| `licence` | no | Default `unknown`. |
| `link_only` | no | `true` for a restricted source that may only be linked, never republished. |
| `state` | no | The state it belongs to. |

The answer's `hash12` is what other writes cite: `"source": {"id": "<hash12>"}`. The same file again answers `200` with `created: false` and the record already kept.

Request (test data):

```http
POST /staff/v1/documents
Content-Type: multipart/form-data

(form fields and the file, as listed above)
```

Response `201`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "check": false,
    "created": true,
    "hash12": "0f194320d272",
    "id": "pap-src:sha256:0f194320d2727267969a3876004697e50371d34cc6e5bf8d9aa0bd2eef0cdfc0",
    "media_type": "application/pdf",
    "publishable": true,
    "saved": true,
    "size_bytes": 31
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/documents"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `GET /staff/v1/documents/{source}/file`
The stored file of an uploaded source, so staff can open it and check it before verifying. Every staff role may call it; the archive is never public. `{source}` is the source's 12-character ID or its `pap-src:sha256:` ID.

- PDFs and images open in the browser (`Content-Disposition: inline`); every other type downloads (`attachment`).
- The answer carries `X-Content-Type-Options: nosniff`, `Content-Security-Policy: sandbox` and `Cache-Control: no-store`.
- **404 `no_file`:** the source is a web link, so there is no file; open its link. **404 `file_missing`:** the file is not on this server. **404 `not_found`:** no such source. **400:** the ID is not a source ID.

```js
const res = await fetch(`${BASE}/staff/v1/documents/${hash12}/file`, {
  headers: { Authorization: `Bearer ${access}` },
});
const url = URL.createObjectURL(await res.blob()); // open in a new tab or an <iframe>
```

### `POST /staff/v1/records/{id}/images`
An image of a record: a jpg, png or webp up to 5 MB.

| Field | Required | Meaning |
|---|---|---|
| `file`, `reason` | yes | |
| `image_role` | yes | `portrait` (people), `party_symbol` (parties, fronts), `work_photo` (works), `card` or `hero` (any). |
| `alt.en` | yes | Alt text for screen readers. `alt.ml` is optional. |
| `credit`, `licence_code`, `source` | no | Who made it, its licence, where it came from. |

A person's newest live portrait becomes their page photo. Over 50 kB, the page links to a small copy of it; the original is kept. Withdraw it with `DELETE /records/{image id}`. The image's own source has licence `unknown` and is not publishable until a licence is recorded. The same image twice answers `409 already_added`.

Request (test data):

```http
POST /staff/v1/records/pap-person%3A01a28a7e-c017-7383-9cde-164fbf113447/images
Content-Type: multipart/form-data

(form fields and the file, as listed above)
```

Response `201`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "check": false,
    "created": true,
    "file": "8c6806d8d6093084661ba908761d0bc076628c282907d140abe683606d5c0fdd.png",
    "id": "pap-image:pap-person:01a28a7e-c017-7383-9cde-164fbf113447#portrait:8c6806d8d609",
    "kind": "entity_image",
    "saved": true,
    "subject": "pap-person:01a28a7e-c017-7383-9cde-164fbf113447",
    "url": null,
    "values": {
      "alt.en": {
        "claim_id": "01a28a7e-c95b-7ae5-9927-6e5bb13ab06c",
        "value": "Test Candidate One, portrait"
      },
      "credit": {
        "claim_id": "01a28a7e-c960-7ac3-b80a-0d92191e1100",
        "value": "Test studio"
      }
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/pap-person:01a28a7e-c017-7383-9cde-164fbf113447/images"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `GET` and `POST /staff/v1/records/{id}/boundaries`
A place's boundary versions, and a new version from a GeoJSON file up to 20 MB, for a seat, local body, ward or district. The file holds one Polygon or MultiPolygon in longitude and latitude (EPSG:4326), as a bare shape, a Feature, or a FeatureCollection with one feature.

| Field | Required | Meaning |
|---|---|---|
| `file`, `reason` | yes | |
| `version_key` | yes | Such as `2025`. |
| `source` | yes | Where the shape comes from. |
| `version_on`, `is_provisional` | no | Its date, and whether it is provisional. |

Refusals: `422 invalid_shape` (the reason from PostGIS; shapes are never repaired), `409 taken` (the version key is used), `409 same_shape`. The shape waits (`status: "waiting"`) until an admin publishes its `upload` ([section 39](#39-the-map)). The place shows its newest live boundary that cites a publishable source. `GET` lists each version with its digest, size, area, `withdrawn` and `shown`.

Request (test data):

```http
POST /staff/v1/records/ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001%2Fdelimitation%3A2025%2Fward%3A3/boundaries
Content-Type: multipart/form-data

(form fields and the file, as listed above)
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "bounds": [
      76.27,
      9.97
    ],
    "check": false,
    "created": true,
    "id": "pap-boundary:ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3@2026",
    "kind": "boundary",
    "place": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
    "points": 5,
    "publishable": true,
    "saved": true,
    "sha256": "a669542992975db18139bb666d9e1736de629be753199b57868a3bb7c7d3be2a",
    "source": "a423e90c3767",
    "status": "waiting",
    "upload": "01a2a2a5-faa3-7ffd-abcd-11e1ccb9d9af"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/records/ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3/boundaries"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

**Upload errors:** `413 too_large` (file too large), `415 unsupported_media_type` (type not accepted), `503` (uploads not set up on this server).

## 34. Person merges

When two person records turn out to be one real person, an editor merges them. Nothing is rewritten, so a merge can be undone.

### `POST /staff/v1/merges`
`{from_person_id, into_person_id, reason}` (optional `source`) merges the first person into the second. The merged person's page goes; their old ID opens the kept person's page; their offices, candidacies, affidavits, works and promises show under the kept person. Answers `201` with a `merge_id`.

Refused with `400` (both IDs name one person, or one is not a person), `409 already_merged` (use the person they point to), `409 withdrawn`, or `409 would_clash` (the two stood in one contest, or held one post at overlapping times; `details.clashes`). A term may overlap the next term of the same post by one day, as it does for a re-elected member.

Request (test data):

```http
POST /staff/v1/merges
Content-Type: application/json

{
  "from_person_id": "pap-person:01a28a80-92b2-707d-ae2b-5c7f071b3cd4",
  "into_person_id": "pap-person:01a28a80-9351-7b9c-99da-128bedaf1fef",
  "reason": "Spelling fixed from the official list."
}
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "check": false,
    "from": "pap-person:01a28a80-92b2-707d-ae2b-5c7f071b3cd4",
    "into": "pap-person:01a28a80-9351-7b9c-99da-128bedaf1fef",
    "merge_id": "01a28a80-97f1-7754-99be-24e2519abae5",
    "merged": true,
    "saved": true
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/merges"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `GET /staff/v1/merges?person={id}`
A person's merges and reversals, newest first.

Request (test data):

```http
GET /staff/v1/merges?person=pap-person:01a28a80-9351-7b9c-99da-128bedaf1fef
```

Response `200`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "merges": [
      {
        "action": "merge",
        "at": "2026-12-18T18:53:31.045481+00:00",
        "from": "pap-person:01a28a80-92b2-707d-ae2b-5c7f071b3cd4",
        "id": "01a28a80-97f1-7754-99be-24e2519abae5",
        "into": "pap-person:01a28a80-9351-7b9c-99da-128bedaf1fef",
        "reason": {
          "en": "Spelling fixed from the official list."
        },
        "reverses": null
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/merges?person=pap-person:01a28a80-9351-7b9c-99da-128bedaf1fef"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/merges/{merge_id}/reverse`
Undoes a merge with a `reason`. Reversing twice answers `409 already_reversed`.

Request (test data):

```http
POST /staff/v1/merges/01a28a80-97f1-7754-99be-24e2519abae5/reverse
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "check": false,
    "from": "pap-person:01a28a80-92b2-707d-ae2b-5c7f071b3cd4",
    "into": "pap-person:01a28a80-9351-7b9c-99da-128bedaf1fef",
    "merge_id": "01a28a80-97f1-7754-99be-24e2519abae5",
    "reversed": true,
    "saved": true
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/merges/01a28a80-97f1-7754-99be-24e2519abae5/reverse"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /staff/v1/merge-queue`
The loaders' "maybe the same person" questions. In each item, the first person is the one the loader added; the others were already recorded.

Request (test data):

```http
GET /staff/v1/merge-queue
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "items": [
      {
        "id": "01a28a80-ac48-7ae2-a1cf-04be4e6017f6",
        "people": [
          {
            "id": "pap-person:01a28a80-ac41-78e9-8c19-bdc597b3c1ec",
            "name": "Test Councillor Three"
          },
          {
            "id": "pap-person:01a28a80-ac0e-7f81-8324-25168a3630c4",
            "name": "Test Councillor Three"
          }
        ],
        "queued_at": "2026-12-18T18:53:37.412244+00:00",
        "signals": [
          "same_name"
        ]
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/merge-queue"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/merge-queue/{uuid}/resolve`
Decides one item with a `resolution` and a `reason`:
- `match_existing` with `person_id` (one of the suggested people): merges the added person into them;
- `mint_new`: they are different people;
- `reject`: the item was wrong.

Request (test data):

```http
POST /staff/v1/merge-queue/01a28a80-b053-7742-84f0-a877668122d5/resolve
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list.",
  "resolution": "reject"
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "check": false,
    "id": "01a28a80-b053-7742-84f0-a877668122d5",
    "resolution": "reject",
    "saved": true
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/merge-queue/01a28a80-b053-7742-84f0-a877668122d5/resolve"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 35. Reference lists

Reference rows are vocabulary and display settings, not facts: they change in place, with no claim history. The database records who changed them and when, and the reason goes to the log. Codes never change and are never removed.

### Topics: `GET`, `POST /staff/v1/topics`; `PATCH /staff/v1/topics/{code}`
The topic list for promises and works. Add one with `{code, label, ...}` (and a `reason`); change its `label` or `manifesto_project_code`.

Request (test data):

```http
GET /staff/v1/topics
```

Response `200`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "topics": [
      {
        "code": "coastal_safety",
        "label": {
          "en": "Coastal safety",
          "ml": "തീരസുരക്ഷ"
        },
        "labels": [],
        "manifesto_project_code": null
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/topics"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

Request (test data):

```http
POST /staff/v1/topics
Content-Type: application/json

{
  "code": "coastal_safety",
  "label": {
    "en": "Coastal safety"
  },
  "reason": "Spelling fixed from the official list."
}
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "added": true,
    "check": false,
    "code": "coastal_safety",
    "label": {
      "en": "Coastal safety"
    },
    "saved": true
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/topics"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### Topic card departments: `POST /staff/v1/topics/{code}/organisations`; `DELETE /staff/v1/topics/{code}/organisations/{org id}?state=`
The departments shown on a topic's card in one state: `{organisation_id, state, sort_order, reason}`. A display setting only, never a fact or an input to a status or total.

Request (test data):

```http
POST /staff/v1/topics/drinking_water/organisations
Content-Type: application/json

{
  "organisation_id": "pap-org:kl/test-water-authority",
  "sort_order": 1,
  "reason": "Spelling fixed from the official list."
}
```

Response `201`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "added": true,
    "check": false,
    "code": "drinking_water",
    "organisation_id": "pap-org:kl/test-water-authority",
    "saved": true,
    "state": "kl"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/topics/drinking_water/organisations"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### Local body types: `GET /staff/v1/local-body-types`; `PATCH /staff/v1/local-body-types/{code}`
The labels of local body types (`{label, reason}`).

Request (test data):

```http
GET /staff/v1/local-body-types
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "types": [
      {
        "code": "bp",
        "label": {
          "en": "Block panchayat"
        }
      },
      {
        "code": "dp",
        "label": {
          "en": "District panchayat"
        }
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/local-body-types"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### Coverage: `GET /staff/v1/coverage/grid`, `GET /staff/v1/coverage?place=`, `PUT /staff/v1/coverage`
The coverage register: what PAP holds for each dataset at a place, period by period. It drives the "Not added yet" and "Requested by RTI" states on public pages. Rewritten on 20 December 2026 for the coverage page (note N49): no place ID is typed; everything comes back with readable labels.

**Periods.** Each row has a period: `current`, a year (`2026`) or a term (`2025-30`). It is stored in the row's `coverage_key`. Rows the collection loader wrote before periods existed (key `collection`) read as `current`; the first staff set of the current period moves such a row instead of keeping two.

**Inherited states.** A place without a row of its own takes the state recorded for a place that contains it: its local body, its Assembly and Lok Sabha seats, then its district, the nearest first. The public pages do the same.

**States:**

| Code | Label | Meaning |
|---|---|---|
| `available` | Available | We hold all of it. |
| `partial` | Partly available | We hold some of it. |
| `missing` | Missing | Nobody has published it, or we cannot find it. |
| `requested` | Requested by RTI | We asked for it under the RTI Act. |
| `not_added_yet` | Not added yet | It exists, but we have not entered it yet. |
| `later_phase` | Later phase | Planned for a later phase. |
| (none) | Not recorded | Nobody has recorded it yet. |

#### `GET /staff/v1/coverage/grid`
The page's overview: places down the side, datasets across the top. Any staff role.

| Parameter | Meaning |
|---|---|
| `level` | `lok_sabha`, `assembly`, `district`, `local_body` or `ward`. |
| `within` | A place: only the places inside it (a local body's wards, a Lok Sabha seat's Assembly seats, an Assembly seat's local bodies and wards, a district's local bodies). |
| `state`, `q` | The state code; part of the name in English or Malayalam, or the place ID. |
| `dataset` | One dataset only. |
| `coverage_state` | Only places with at least one cell in this state (`not_recorded` for none). |
| `period` | `current` (default), a year or a term. |
| `page`, `page_size` | Paging, 1 to 200 a page, default 50. |

Each cell has `state` (code, label, meaning), `inherited` and `inherited_from` (the place it comes from), `last_checked_on`, and `holds`: what PAP holds where it can be counted (a local body's wards, a district's local bodies), otherwise `null`. The answer also has `datasets`, `states`, `summary` (counts by state per dataset), `periods` (for the period drop-down) and paging.

Response `200` (`data` only, test data, `?within=…mty:999001&dataset=wards`):

```json
{
  "period": {"code": "current", "label": "Current"},
  "periods": [{"code": "current", "label": "Current"}, {"code": "2025-30", "label": "2025-30"}],
  "datasets": [{"code": "wards", "label": "Wards"}],
  "states": [{"code": "available", "label": "Available", "meaning": "We hold all of it."}, …],
  "summary": [{"dataset": {"code": "wards", "label": "Wards"}, "counts": {"partial": 1}}],
  "total": 1, "page": 1, "page_size": 2, "pages": 1,
  "places": [
    {
      "id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
      "label": "Ward 3 Test Ward, Testtown Municipality",
      "level": {"code": "ward", "label": "Ward"},
      "state_code": "kl",
      "cells": {
        "wards": {
          "state": {"code": "partial", "label": "Partly available", "meaning": "We hold some of it."},
          "inherited": true,
          "inherited_from": {"id": "ocd-division/country:in/state:kl/mty:999001", "label": "Testtown Municipality"},
          "last_checked_on": "2026-12-20",
          "holds": null
        }
      }
    }
  ]
}
```

#### `GET /staff/v1/coverage?place={place}&period=`
One place, every dataset. Each dataset has `entries` (one per period recorded at the place: `period`, `state`, `last_checked_on`, `last_checked_at`, `source` as `{id, label, link}`, `rti_request` as `{id, label, reference, closed}`, for example "Test office, filed 01-12-2031, reply due 31-12-2031, filed") and `inherited` (the state from a containing place when the place has no row of its own for the period). The earlier `coverage` list (codes only) is kept.

Response `200` (`data` only, test data, datasets without entries left out):

```json
{
  "place": {"id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3", "label": "Ward 3 Test Ward, Testtown Municipality"},
  "period": {"code": "2025-30", "label": "2025-30"},
  "datasets": [
    {
      "dataset": {"code": "ward_members_and_local_body_heads", "label": "Ward members and local body heads"},
      "entries": [
        {
          "period": {"code": "2025-30", "label": "2025-30"},
          "state": {"code": "not_added_yet", "label": "Not added yet", "meaning": "It exists, but we have not entered it yet."},
          "last_checked_on": "2031-12-20",
          "source": null,
          "rti_request": null
        }
      ],
      "inherited": null
    }
  ],
  "coverage": [
    {"dataset_code": "ward_members_and_local_body_heads", "coverage_key": "2025-30", "state": "not_added_yet", "last_checked_at": "…", "source_id": null, "rti_request_id": null}
  ]
}
```

#### `PUT /staff/v1/coverage`
Sets one state for one dataset and period, at one or many places. Needs the editor role. `?check=1` previews and saves nothing.

| Field | Meaning |
|---|---|
| `place_id` or `places` | One place, or a list of up to 500 (picked in the grid). |
| `include_inside` | `true` also sets the places inside each one (see `within` above). |
| `dataset_code`, `state` | **Required.** |
| `period` | `current` (default), a year or a term. |
| `rti_request_id` | **Required for `requested`:** the RTI request, picked from the RTI register. |
| `source_id` or `source` | The source that shows the state: an existing one, or the Source box as on every write. |
| `checked_on` | The date someone checked; never in the future, and a later check date is never moved back. |
| `reason` | **Required.** |

The answer has `changes` (per place: `place`, `label`, `before` and `after` states) and `warnings`: `many_places` (how many places a set with `include_inside` touches), `same_state` (a place already has this state) and `rti_closed` (the RTI request named for "Requested by RTI" is closed). The earlier keys `place`, `dataset_code`, `state` and `saved_row` are kept.

Request (test data):

```http
PUT /staff/v1/coverage?check=1
Content-Type: application/json

{
  "place_id": "ocd-division/country:in/state:kl/mty:999001",
  "include_inside": true,
  "dataset_code": "ward_members_and_local_body_heads",
  "state": "not_added_yet",
  "period": "2025-30",
  "checked_on": "2031-12-20",
  "reason": "Spelling fixed from the official list."
}
```

Response `200` (`data` only):

```json
{
  "check": true,
  "saved": false,
  "period": {"code": "2025-30", "label": "2025-30"},
  "dataset": {"code": "ward_members_and_local_body_heads", "label": "Ward members and local body heads"},
  "changes": [
    {
      "place": "ocd-division/country:in/state:kl/mty:999001",
      "label": "Testtown Municipality",
      "before": {"code": null, "label": "Not recorded", "meaning": "Nobody has recorded it yet."},
      "after": {"code": "not_added_yet", "label": "Not added yet", "meaning": "It exists, but we have not entered it yet."}
    },
    {
      "place": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
      "label": "Ward 3 Test Ward, Testtown Municipality",
      "before": {"code": null, "label": "Not recorded", "meaning": "Nobody has recorded it yet."},
      "after": {"code": "not_added_yet", "label": "Not added yet", "meaning": "It exists, but we have not entered it yet."}
    }
  ],
  "warnings": [{"code": "many_places", "field": "include_inside", "message": "This sets 2 places."}],
  "place": "ocd-division/country:in/state:kl/mty:999001",
  "dataset_code": "ward_members_and_local_body_heads",
  "state": "not_added_yet",
  "saved_row": true
}
```

## 36. Readers' messages and switches

Messages come from the public forms ([section 25](#25-readers-ratings-and-messages)): error reports, comments on works and rights of reply. All are private. A message moves **received → checked → closed**, and is closed once. A reply can be written at any time, also after closing.

### `GET /staff/v1/reports?state=&type=&offset=`
Newest first, 200 at a time; `total` counts them all.

- `state`: `received`, `checked` or `closed`.
- `type`: `comment`, `right_of_reply`, or one of the error kinds (`correction`, `missing_source`, …).

Response `200`, the `data` part (test data):

```json
{
  "reports": [
    {
      "claim_id": null,
      "closed_at": null,
      "description": {
        "en": "The road broke again after one month."
      },
      "issue": null,
      "page_path": null,
      "received_at": "2026-12-23T09:17:38.990377+00:00",
      "record_id": "pap-work:kl/road",
      "reference": "RPT-2026-0001",
      "replies": [
        {
          "attempts": 1,
          "delivery": "sent",
          "id": "01a2a231-250f-7656-98fc-a82f2e699da6",
          "sent_at": "2026-12-23T09:17:38.990377+00:00",
          "text": "Thank you. We passed this to the panchayat.",
          "written_at": "2026-12-23T09:17:38.990377+00:00",
          "written_by": "Test Admin"
        }
      ],
      "resolution": null,
      "sender": {
        "blocked": false,
        "deleted": false,
        "email": "a***@example.com",
        "id": "01a2a231-2461-7edc-9cf3-9802404f304d",
        "says_they_are": null
      },
      "sources": [],
      "state": "received",
      "suggested_url": null,
      "type": "comment"
    }
  ],
  "total": 1
}
```

| Field | Meaning |
|---|---|
| `sender` | Who sent it, or `null` for an anonymous report from before 23 December 2026. The email is masked; the phone is never shown. |
| `sender.says_they_are` | Right of reply only: `representative`, `authorised_person` or `party_office`. **Nobody has checked this.** Confirm who it is before acting. |
| `sender.deleted` | The reader deleted their account, so a reply cannot be emailed. |
| `replies[].delivery` | `sent`, `failed` (send it again), `sending`, `pending`, or `no_email` (no address: shown only in the reader's "My messages"). |

### `GET /staff/v1/reports/{reference}`
One report (`RPT-2026-0001`).

Request (test data):

```http
GET /staff/v1/reports/RPT-2032-0001
```

Response `200`:

```http
Allow: GET, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "claim_id": null,
    "closed_at": "2026-12-18T19:06:36.131862+00:00",
    "description": {
      "en": "The seat's name is misspelt"
    },
    "issue": "number_wrong",
    "page_path": "/en/kl/ac/2008/77",
    "received_at": "2026-12-18T19:06:36.131862+00:00",
    "record_id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
    "reference": "RPT-2032-0001",
    "resolution": "corrected",
    "sources": [],
    "state": "closed",
    "suggested_url": null,
    "type": "correction"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/reports/RPT-2032-0001"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/reports/{reference}/{action}`

| Action | Body | What it does |
|---|---|---|
| `check` | `{reason}` | A reviewer has read the report and checked it against the record (received → checked). |
| `sources` | `{source, reason}` | Keeps a document that came with the report as a source. Answers `201`. |
| `close` | `{resolution, note, claim_id or record_id, reason}` | With a dated **public note** on the record's page: `corrected` (naming the claim of the staff edit that fixed it, made after the report came in) or `explained`. With **nothing public** and no `note`: `answered` (needs a reply first, else `409 no_reply`) or `rejected` (spam, abuse). A `comment` can only be `answered` or `rejected`. |

Nothing reopens a closed report; a new report starts again.

Request (test data):

```http
POST /staff/v1/reports/RPT-2032-0001/check
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "changed": true,
    "check": false,
    "reference": "RPT-2032-0001",
    "saved": true,
    "state": "checked"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/reports/RPT-2032-0001/check"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/reports/{reference}/reply`
Answers the reader (editor or admin). The reply is saved first and emailed after, so a mail failure never loses it.

| Field | Required | Meaning |
|---|---|---|
| `text` | yes | Up to 4,000 characters. No phone numbers or email addresses. |
| `reply_key` | yes | A UUID made once per form. The same key again never sends a second email. |
| `seen_replies` | no | How many replies were on screen. If a colleague has replied meanwhile, the answer is `409 changed_meanwhile`. |

```http
POST /staff/v1/reports/RPT-2026-0001/reply
Content-Type: application/json

{
  "text": "Thank you. We passed this to the panchayat.",
  "reply_key": "6c0f7a52-9f3e-4a55-8f0b-3a1f2f1f9c11",
  "seen_replies": 0
}
```

Response `201` (`200` for a repeated key):

```json
{
  "added": true,
  "changed": true,
  "check": false,
  "delivery": "sent",
  "reference": "RPT-2026-0001",
  "reply_id": "01a2a231-250f-7656-98fc-a82f2e699da6",
  "saved": true
}
```

`409 no_sender` means the report was sent without an account.

### `POST /staff/v1/reports/{reference}/replies/{reply_id}/send`
Tries the email again after `failed`. Answers `{"delivery": "sent", "changed": true}`. A reply that was sent is never sent twice (`changed: false`), and `409 sending` means another try is under way.

### `POST /staff/v1/readers/{id}/block` and `/unblock`
Admin only; `id` is `sender.id`. Blocking signs the reader out, refuses anything new and stops counting their ratings. Unblocking counts them again.

### `GET` and `PATCH /staff/v1/settings/features`
Every staff role may read the switches; only an admin may change them. Send only what changes, such as `{"ratings": false}`. The change works at once, without a deployment, and each one is kept with who and when.

```json
{
  "check": false,
  "features": [
    {
      "changed_at": null,
      "changed_by": null,
      "code": "email_verification",
      "is_on": true,
      "label": "Email verification",
      "set_up": true
    },
    {
      "changed_at": null,
      "changed_by": null,
      "code": "phone_verification",
      "is_on": false,
      "label": "Phone verification",
      "set_up": false
    },
    {
      "changed_at": "2026-12-23T09:17:38.990377+00:00",
      "changed_by": "Test Admin",
      "code": "ratings",
      "is_on": false,
      "label": "Ratings",
      "set_up": true
    },
    {
      "changed_at": null,
      "changed_by": null,
      "code": "comments",
      "is_on": true,
      "label": "Comments",
      "set_up": true
    },
    {
      "changed_at": null,
      "changed_by": null,
      "code": "error_reports",
      "is_on": true,
      "label": "Report an error",
      "set_up": true
    },
    {
      "changed_at": null,
      "changed_by": null,
      "code": "right_of_reply",
      "is_on": true,
      "label": "Right of reply",
      "set_up": true
    }
  ],
  "open": true,
  "saved": true,
  "sending_possible": true
}
```

- **`open`** is the server's own master switch (`PAP_READER_ENABLED`). When false, the public side is closed whatever the switches say.
- **`sending_possible`** is false when both verifications are off. Warn the admin before that: nobody could send anything.
- **`set_up`** is false when the server has no provider for it. Turning it on is refused:

```json
{
  "code": "not_set_up",
  "details": null,
  "message": "Phone verification cannot be turned on yet: this server has no text message provider."
}
```

## 37. RTI register

The private register of Right to Information requests behind "Requested by RTI". A request moves **prepared → filed** (once it has a filing date) **→ replied** (a reply is in; a refusal closes it) **→ closed**.

### `GET /staff/v1/rti-requests?place=` and `POST /staff/v1/rti-requests`
List requests, or add one with `{place_id, topic_code, office, text, ...}` and a `reason`.

Request (test data):

```http
POST /staff/v1/rti-requests
Content-Type: application/json

{
  "place_id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
  "topic_code": "ward_maps",
  "office": "Secretary, Test Municipality",
  "text": "The 2025 ward map",
  "filed_on": "2031-06-01",
  "reason": "Spelling fixed from the official list."
}
```

Response `201`:

```http
Allow: GET, POST, HEAD, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "appeal_filed_on": null,
    "check": false,
    "closed_at": null,
    "dataset_code": null,
    "due_on": null,
    "filed_on": "2031-06-01",
    "id": "01a28a8c-a791-703a-b8b1-bd3fae7f880c",
    "office": {
      "en": "Secretary, Test Municipality"
    },
    "place": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
    "replies": [],
    "request_reference": null,
    "saved": true,
    "state": "filed",
    "text": {
      "en": "The 2025 ward map"
    },
    "topic_code": "ward_maps"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/rti-requests"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `PATCH /staff/v1/rti-requests/{uuid}`
The filing date, due date, appeal date, our reference and the dataset. A filing date moves a prepared request to filed. Dates are never in the future.

Request (test data):

```http
PATCH /staff/v1/rti-requests/01a28a8c-a09f-7537-94de-db83d842b4c9
Content-Type: application/json

{
  "filed_on": "2031-11-01",
  "due_on": "2031-12-01",
  "request_reference": "PAP/RTI/7",
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: PATCH, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "appeal_filed_on": null,
    "check": false,
    "closed_at": null,
    "dataset_code": "works_local_plan",
    "due_on": "2031-12-01",
    "filed_on": "2031-11-01",
    "id": "01a28a8c-a09f-7537-94de-db83d842b4c9",
    "office": {
      "en": "Secretary, Test Municipality"
    },
    "place": "ocd-division/country:in/state:kl/mty:999001",
    "replies": [],
    "request_reference": "PAP/RTI/7",
    "saved": true,
    "state": "filed",
    "text": {
      "en": "Copies of the 2031-32 works register"
    },
    "topic_code": "works"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/rti-requests/01a28a8c-a09f-7537-94de-db83d842b4c9"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `POST /staff/v1/rti-requests/{uuid}/replies`
An official reply: `{source, received_on, outcome, reason}`. Its document is the source. A refusal closes the request.

Request (test data):

```http
POST /staff/v1/rti-requests/01a28a8c-a09f-7537-94de-db83d842b4c9/replies
Content-Type: application/json

{
  "source": {
    "url": "https://example.org/rti/reply-2032-1.pdf",
    "title": "RTI reply on ward works",
    "publisher": "Test Municipality",
    "record_type": "rti_reply"
  },
  "received_on": "2031-11-25",
  "reason": "Spelling fixed from the official list."
}
```

Response `201`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "appeal_filed_on": null,
    "check": false,
    "closed_at": null,
    "dataset_code": "works_local_plan",
    "due_on": "2031-12-01",
    "filed_on": "2031-11-01",
    "id": "01a28a8c-a09f-7537-94de-db83d842b4c9",
    "office": {
      "en": "Secretary, Test Municipality"
    },
    "place": "ocd-division/country:in/state:kl/mty:999001",
    "replies": [
      {
        "received_on": "2031-11-25",
        "source_id": "pap-src:link:4d22b59ca28549d620097998064ceeb0f77e10e4efff28687127c52ed7d58cef",
        "title": "RTI reply on ward works"
      }
    ],
    "request_reference": "PAP/RTI/7",
    "saved": true,
    "state": "replied",
    "text": {
      "en": "Copies of the 2031-32 works register"
    },
    "topic_code": "works"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/rti-requests/01a28a8c-a09f-7537-94de-db83d842b4c9/replies"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

### `POST /staff/v1/rti-requests/{uuid}/close`
Closes the request with a `reason`.

Request (test data):

```http
POST /staff/v1/rti-requests/01a28a8c-a09f-7537-94de-db83d842b4c9/close
Content-Type: application/json

{
  "reason": "Spelling fixed from the official list."
}
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2032-01-01",
  "data": {
    "appeal_filed_on": null,
    "changed": true,
    "check": false,
    "closed_at": "2026-12-18T19:06:39.871268+00:00",
    "dataset_code": "works_local_plan",
    "due_on": "2031-12-01",
    "filed_on": "2031-11-01",
    "id": "01a28a8c-a09f-7537-94de-db83d842b4c9",
    "office": {
      "en": "Secretary, Test Municipality"
    },
    "place": "ocd-division/country:in/state:kl/mty:999001",
    "replies": [
      {
        "received_on": "2031-11-25",
        "source_id": "pap-src:link:4d22b59ca28549d620097998064ceeb0f77e10e4efff28687127c52ed7d58cef",
        "title": "RTI reply on ward works"
      }
    ],
    "request_reference": "PAP/RTI/7",
    "saved": true,
    "state": "closed",
    "text": {
      "en": "Copies of the 2031-32 works register"
    },
    "topic_code": "works"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/rti-requests/01a28a8c-a09f-7537-94de-db83d842b4c9/close"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 38. Data sheet upload

An extractor uploads a filled **PAP xl sheet template v2** (`.xlsx`). It takes two calls: a **check** that saves nothing and reports every problem, then the **upload** of the same file with the check's `confirm_token`. Needs the extractor (or admin) role for the file's state.

> **Note:** the loaded rows are recorded as the importer service account (only the importer writes loader data); the server log names the person who uploaded. Uploading the same file twice adds nothing the second time.

### `POST /staff/v1/collection-uploads/check`
Multipart form with `file` (`.xlsx`, up to 25 MB, no macros). It checks the sheet and runs a trial load, then rolls it back. A finished check always answers `200`, even when the file has problems; read `data.can_upload`.

| Key | Meaning |
|---|---|
| `outcome` | `ready`, `rejected` (unusable file) or `checks_failed` (a safety check failed). |
| `can_upload` | `true` only when `outcome` is `ready`. Show the upload button only then. |
| `confirm_token` | Send it with the upload. Valid for one day and only for this exact file. `null` when `can_upload` is false. |
| `headline` | One sentence to show at the top. |
| `file`, `sha256`, `template_version`, `state` | About the file. |
| `totals` | `rows_read`, `rows_to_save`, `rows_left_out`, `blocking`, `left_out`, `warnings`, `notes`, `records_added`, `changes`. |
| `problem_types` | `[{kind, heading, count}]`, most common first. |
| `tabs` | Per tab: `tab`, `rows_read`, `rows_to_save`, `rows_left_out`, `warnings`, `notes`, `problems`. |
| `issues` | Every problem, worst first (below). |
| `will_add` | What would be added, by record type and table. `{}` means nothing new. |

Each issue has `severity`, `kind`, `heading`, `tab`, `row`, `row_key`, `column`, `column_label`, `cell`, `where` (ready to show), `problem`, `effect` and `fix`.

| `severity` | Meaning |
|---|---|
| `blocking` | The file cannot be uploaded at all. |
| `left_out` | This row (or the whole tab when `row` is `null`) will not be saved; the rest will. |
| `warning` | Saved, but something is missing or does not add up. |
| `note` | Information only. |

`kind` is one of `file`, `missing_tab`, `extra_tab`, `missing_column`, `extra_column`, `missing_value`, `wrong_value`, `personal_data`, `duplicate`, `broken_link`, `inconsistent`, `not_recognised`, `conflict`, `not_stored`, `empty_tab`, `already_loaded`, `version`, `safety_check`, `other`.

Request (test data):

```http
POST /staff/v1/collection-uploads/check
Content-Type: multipart/form-data

(form fields and the file, as listed above)
```

Response `200`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "can_upload": true,
    "confirm_token": "<token>",
    "file": "PAP_xl_sheet_template_v2.xlsx",
    "headline": "Nothing new to save: everything in this file is already saved or left out. 12 warnings below.",
    "issues": [
      {
        "cell": "F4",
        "column": "filed_on",
        "column_label": "Date filed",
        "effect": "The row is still saved; this value is left out or needs a second look.",
        "fix": "Check these values against the source document and correct the one that is wrong.",
        "heading": "Values that do not add up",
        "kind": "inconsistent",
        "problem": "Filed_on 2031-03-20 is in the future.",
        "row": 4,
        "row_key": "AFF-0001",
        "severity": "warning",
        "tab": "Affidavits",
        "where": "Affidavits tab, row 4, column 'Date filed' (cell F4)"
      },
      {
        "cell": "C4",
        "column": "checked_on",
        "column_label": "Checked on",
        "effect": "The row is still saved; this value is left out or needs a second look.",
        "fix": "Check these values against the source document and correct the one that is wrong.",
        "heading": "Values that do not add up",
        "kind": "inconsistent",
        "problem": "Checked_on 2031-06-01 is in the future.",
        "row": 4,
        "row_key": "CHK-0001",
        "severity": "warning",
        "tab": "Case status checks",
        "where": "Case status checks tab, row 4, column 'Checked on' (cell C4)"
      }
    ],
    "outcome": "ready",
    "problem_types": [
      {
        "count": 12,
        "heading": "Values that do not add up",
        "kind": "inconsistent"
      }
    ],
    "sha256": "28320aad3a0f26641d21a552c89910da9ff758140f949b852c9be4055dd86fc0",
    "state": "kl",
    "tabs": [
      {
        "notes": 0,
        "problems": 0,
        "rows_left_out": 0,
        "rows_read": 8,
        "rows_to_save": 8,
        "tab": "Sources",
        "warnings": 8
      },
      {
        "notes": 0,
        "problems": 0,
        "rows_left_out": 0,
        "rows_read": 2,
        "rows_to_save": 2,
        "tab": "Seats",
        "warnings": 0
      }
    ],
    "template_version": "2.1",
    "totals": {
      "blocking": 0,
      "changes": 0,
      "left_out": 0,
      "notes": 8,
      "records_added": 0,
      "rows_left_out": 0,
      "rows_read": 49,
      "rows_to_save": 49,
      "warnings": 12
    },
    "will_add": {}
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/collection-uploads/check"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

**Suggested screen:** the `headline`, then the totals; one block per severity (Cannot upload, Rows left out, Warnings, and Notes collapsed), grouped by tab, one line per issue (`where`, `problem`, then `effect` and `fix`); a per-tab table; and when `can_upload` is true, an "I have read these warnings" checkbox that enables the **Upload** button.

### `POST /staff/v1/collection-uploads`
Multipart form with the same `file` and the `confirm_token`. The file is checked and loaded again (the data may have changed since the check) and kept only if every check passes.

| Status | `code` | Meaning |
|---|---|---|
| 201 | | Saved. `data` is the same report, with `outcome: "loaded"`. Show this report, not the check's. |
| 400 | `confirmation_required` | No token, a token for another file, or older than a day. Run the check again. |
| 400 | `bad_request` | No file, not an `.xlsx`, larger than 25 MB, not a real workbook, or has macros. |
| 422 | `rejected`, `checks_failed` | Not saved. The full report is in `error.details`. |
| 429 | `too_many_requests` | More than 60 uploads an hour from this connection. |
| 503 | `unavailable` | Uploads are not set up on this server. |

Request (test data):

```http
POST /staff/v1/collection-uploads
Content-Type: multipart/form-data

(form fields and the file, as listed above)
```

Response `201`:

```http
Allow: POST, OPTIONS
Cache-Control: no-store
```

```json
{
  "as_of": "2026-12-19",
  "data": {
    "file": "PAP_xl_sheet_template_v2.xlsx",
    "headline": "Uploaded. 49 rows saved, 0 rows left out, 12 warnings.",
    "issues": [
      {
        "cell": "F4",
        "column": "filed_on",
        "column_label": "Date filed",
        "effect": "The row is still saved; this value is left out or needs a second look.",
        "fix": "Check these values against the source document and correct the one that is wrong.",
        "heading": "Values that do not add up",
        "kind": "inconsistent",
        "problem": "Filed_on 2031-03-20 is in the future.",
        "row": 4,
        "row_key": "AFF-0001",
        "severity": "warning",
        "tab": "Affidavits",
        "where": "Affidavits tab, row 4, column 'Date filed' (cell F4)"
      },
      {
        "cell": "C4",
        "column": "checked_on",
        "column_label": "Checked on",
        "effect": "The row is still saved; this value is left out or needs a second look.",
        "fix": "Check these values against the source document and correct the one that is wrong.",
        "heading": "Values that do not add up",
        "kind": "inconsistent",
        "problem": "Checked_on 2031-06-01 is in the future.",
        "row": 4,
        "row_key": "CHK-0001",
        "severity": "warning",
        "tab": "Case status checks",
        "where": "Case status checks tab, row 4, column 'Checked on' (cell C4)"
      }
    ],
    "outcome": "loaded",
    "problem_types": [
      {
        "count": 12,
        "heading": "Values that do not add up",
        "kind": "inconsistent"
      }
    ],
    "sha256": "28320aad3a0f26641d21a552c89910da9ff758140f949b852c9be4055dd86fc0",
    "state": "kl",
    "tabs": [
      {
        "notes": 0,
        "problems": 0,
        "rows_left_out": 0,
        "rows_read": 8,
        "rows_to_save": 8,
        "tab": "Sources",
        "warnings": 8
      },
      {
        "notes": 0,
        "problems": 0,
        "rows_left_out": 0,
        "rows_read": 2,
        "rows_to_save": 2,
        "tab": "Seats",
        "warnings": 0
      }
    ],
    "template_version": "2.1",
    "totals": {
      "blocking": 0,
      "changes": 0,
      "left_out": 0,
      "notes": 8,
      "records_added": 0,
      "rows_left_out": 0,
      "rows_read": 49,
      "rows_to_save": 49,
      "warnings": 12
    },
    "will_add": {}
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/staff/v1/collection-uploads"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

---

# Appendices

# Part 4: The map

### Import from a live spreadsheet

An admin brings the latest data of a connected spreadsheet (in the collection template's layout) into the database, without downloading or uploading a file. Admins only.

The server's setting `PAP_LIVE_SHEETS` names the spreadsheets; a request never sends an address. A Google Sheet must be shared as "Anyone with the link: Viewer".

| Step | Call | What it does |
|---|---|---|
| 1. Load data | `POST /live-sheets/{code}/load` | Fetches the latest data, checks it and compares it with the database. **Saves nothing.** |
| 2. Follow it | `GET /live-imports/{id}` | The status bar, then the summary. |
| 3. Review | `GET /live-imports/{id}/records` | Every record, by result. |
| 4. First confirmation | `POST /live-imports/{id}/approve` | Answers the final counts and a `confirm_token`. **Saves nothing.** |
| 5. Second confirmation | `POST /live-imports/{id}/import` | Checks everything again, then saves. Follow it as in step 2. |
| 6. Result | `GET /live-imports/{id}/report` | What was added, changed and left out, as a CSV file. |

**What is promised:**
- The import does exactly what was approved. It runs the same load again first; when the database changed meanwhile and the result would differ, it saves nothing and answers `changed_meanwhile`.
- Everything is saved in one transaction, or nothing is.
- A record that is missing from the spreadsheet is only listed. Nothing is ever deleted.
- The same data twice adds nothing.
- Only one load runs at a time.

#### `GET /staff/v1/live-sheets`
`sheets` (`code`, `name`, `url`) and `current`: the newest run that is loading, importing or waiting for a confirmation, or `null`. Read it when the page opens, so that a refresh loses nothing.

#### `POST /staff/v1/live-sheets/{code}/load`
No body. Answers `202` with the run. `409 busy` when a load is already running; `details.id` is that run.

#### `GET /staff/v1/live-imports/{id}`
The run. Ask once a second while `state` is `loading` or `importing`. Runs are kept for a week.

| Key | Meaning |
|---|---|
| `state` | `loading`, `ready` (to review), `refused` (the spreadsheet cannot be used; see `problem`), `approved`, `importing`, `imported` or `failed` (nothing was saved). |
| `progress` | The status bar while it works, else `null`: `stage`, `label` (ready to show), `percent` (0 to 100), `tab`, and `done` and `total` rows, which may be `null`. |
| `problem`, `problem_code` | Why it stopped, such as `changed_meanwhile`, `busy`, `interrupted` (the server restarted) or `failed`. |
| `summary` | `fetched`, `valid`, `new`, `updated`, `unchanged`, `rejected`, `to_import` (new and updated), `duplicates`, `missing`, `missing_fields`, `warnings`, `values_added`, `values_changed`. |
| `report` | `tabs` (the counts of each tab), `notices` (problems of the spreadsheet as a whole, shaped as `issues` above), `existing_duplicates`, `template_version`, `state`, `sha256`. |
| `digest` | A fingerprint of the preview. Send it back when approving. |
| `can_approve` | `true` when there is something to import. |
| `sheet`, `started_by`, `started_at`, `fetched_at`, `finished_at`, `approval` | Where the data comes from, who and when. |

```json
{
  "id": "0f6d1c1e-6c0e-4d8a-9a3e-0d9f0f5c1b11",
  "state": "loading",
  "progress": {"stage": "comparing", "label": "Comparing with the database", "percent": 52, "tab": "Representatives", "done": 3657, "total": 4322},
  "problem": null,
  "summary": null,
  "can_approve": false
}
```

(Shortened.)

#### `GET /staff/v1/live-imports/{id}/records`

| Query | Meaning |
|---|---|
| `view` | `new`, `updated`, `unchanged`, `rejected`, `duplicates`, `missing` or `missing_fields`. Without it, every record of the spreadsheet. |
| `tab` | One tab of the spreadsheet. Not used by `missing`. |
| `q` | Text in the record's name, row ID or tab. |
| `page`, `page_size` | `page_size` is 25, at most 200. |

Each record has `tab`, `row`, `row_key`, `label`, `outcome`, `record` (the existing record: `id`, `kind`, `kind_label`, `label`), `changes` (as in the file import above, plus `note` and `record`, the other record a line is about), `problems` (`severity`, `heading`, `cell`, `column_label`, `problem`, `fix`), `duplicate`, `duplicate_of` and `missing_field`. A row left out because it holds a phone number or an email never shows its values.

`view=missing` lists records of the database that the spreadsheet does not name: `id`, `kind`, `kind_label`, `label`. Sources are not listed there, because most are added in the console.

```json
{
  "tab": "Works", "row": 4, "row_key": "WORK-0001", "label": "Test road, corrected title", "outcome": "updated",
  "changes": [{"field": "title.en", "label": "Title (English)", "before": "Test road to the market", "after": "Test road, corrected title", "before_label": null, "after_label": null, "note": null, "record": null}],
  "problems": [], "duplicate": false, "duplicate_of": [], "missing_field": false
}
```

(Shortened.)

#### `POST /staff/v1/live-imports/{id}/approve`
Body: `{"digest": "…"}`. Answers the run with `confirm_token` (valid for one hour, for this preview and this admin only) and `final`: `to_insert`, `to_update`, `total_affected`, `left_out` and `tabs`. `409 not_ready` or `409 nothing_to_import` when it cannot be approved. An approval covers every new and updated record of the preview.

#### `POST /staff/v1/live-imports/{id}/import`
Body: `{"confirm_token": "…"}`. Answers `202` with the run. `400 confirmation_required` without a valid token; `409 already_started` when sent twice.

#### `GET /staff/v1/live-imports` and `/{id}/report`
The history of every confirmed import, newest first, also those that failed: `id`, `at`, `by`, `sheet`, `sha256`, `fetched_at`, `approved_at`, `state_code`, `batch_id`, `outcome` (`imported` or `failed`), `summary` and `problem`. It is append-only. `report` is a CSV file of every record added, changed or left out, with each value before and after, and why.

> **Note:** the loaded values are recorded as the importer service account, as with every data sheet; the history names the admin.

## 39. The map

Readers find their area by going down the levels: Assembly seat, local body, ward. Shapes wait for an admin before anyone sees them. The reader's location is never sent to this API: the website finds the area in the shapes it has loaded.

### `GET /api/v1/map/config`

What the map shows now. Read it first, and again every few minutes while the map is open. `?state=` names the state (default `kl`). When the map is off, or no shape is left, the answer is only `{"enabled": false, "state": "kl"}`.

```json
{
  "background": {
    "code": "osm",
    "credit": "© OpenStreetMap contributors",
    "credit_url": "https://www.openstreetmap.org/copyright",
    "max_zoom": 19,
    "type": "raster",
    "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
  },
  "bounds": [
    76.28,
    9.98,
    76.3,
    10.0
  ],
  "enabled": true,
  "levels": [
    "ac",
    "local_body",
    "ward"
  ],
  "map_version": "c26fcf0cd3ea74e4",
  "notice": {
    "en": "Provisional boundary. The line on the map may not be exact.",
    "ml": "താൽക്കാലിക അതിർത്തി. മാപ്പിലെ രേഖ കൃത്യമായിരിക്കണമെന്നില്ല."
  },
  "pin_search": true,
  "start": {
    "bounds": [
      76.28,
      9.98,
      76.3,
      10.0
    ],
    "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
    "name": {
      "en": "Seat AC 77"
    },
    "type": "assembly_constituency"
  },
  "state": "kl",
  "use_location": true
}
```

- When the map is off the answer is only `{"enabled": false, "state": "kl", "pin_search": false}`. `pin_search` may be true there: show the PIN box without a map.
- `background` is `null` for a plain map. `type` is `raster` (tile images) or `pmtiles` (one file). Show `credit` as a link to `credit_url`.
- `start` is `null` when no starting place is set or it has lost its shape: open on `bounds` (west, south, east, north).
- `map_version` changes when shapes are published, taken back or hidden, and when a setting changes. When it changes, load every shape again, so old and new shapes never mix.

### `GET /api/v1/map/shapes?level=&within=&v=`

The shapes of one level inside a place, as a GeoJSON FeatureCollection in `data`.

| Parameter | Meaning |
|---|---|
| `level` | `ac`, `local_body`, `ward`, or `self` (the shape of `within` itself, for a small map on its page). |
| `within` | A place ID. Wards need an Assembly seat or a local body. Local bodies need a seat or district. Assembly seats may go without it. |
| `v` | The `map_version` from the config. A matching one is cached for an hour instead of a minute. |

```json
{
  "features": [
    {
      "bbox": [
        76.28,
        9.98,
        76.29,
        9.99
      ],
      "geometry": {
        "coordinates": [
          [
            [
              [
                76.28,
                9.98
              ],
              [
                76.29,
                9.98
              ],
              [
                76.29,
                9.99
              ],
              [
                76.28,
                9.99
              ],
              [
                76.28,
                9.98
              ]
            ]
          ]
        ],
        "type": "MultiPolygon"
      },
      "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1",
      "properties": {
        "assembly_seats": [
          {
            "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
            "name": {
              "en": "Seat AC 77"
            }
          },
          {
            "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:78",
            "name": {
              "en": "Seat AC 78"
            }
          }
        ],
        "boundary": {
          "claim_id": "01a2a2a5-f9be-74fd-994e-8d973361caca",
          "source": "a423e90c3767",
          "source_url": "https://example.org/lgd/2025",
          "value": "7f8139f570dbf3417157f6cebbd92844f6814500b455084f984ec425d101e74c",
          "verified": false,
          "verified_by": null
        },
        "boundary_version": "2025",
        "delimitation_year": 2025,
        "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1",
        "local_body_type": "gp",
        "name": null,
        "number": 1,
        "provisional": true,
        "seat_type": null,
        "slug": "ward-1",
        "type": "ward"
      },
      "type": "Feature"
    }
  ],
  "map_version": "c26fcf0cd3ea74e4",
  "missing": [
    {
      "delimitation_year": 2025,
      "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:2",
      "local_body_type": "gp",
      "name": null,
      "number": 2,
      "seat_type": null,
      "slug": "ward-2",
      "type": "ward"
    }
  ],
  "open_download": false,
  "sources": [
    {
      "licence": "not_recorded",
      "open_download": false,
      "publisher": {
        "en": "Test Local Government Directory"
      },
      "source": "a423e90c3767",
      "title": {
        "en": "Local Government Directory extract"
      },
      "url": "https://example.org/lgd/2025"
    }
  ],
  "type": "FeatureCollection"
}
```

- `missing` lists places of this level that exist but have no shape: show "Shape not added yet" and keep them in the list beside the map.
- `assembly_seats` names every seat a ward or local body lies in. A split ward is one whole shape, and it is in the answer of both seats.
- `provisional: true`: show the config's `notice`.
- Credit every entry of `sources`. Offer a download only when `open_download` is true.

Errors: `400 bad_request` (a wrong level, or an area too big for the level), `404 map_off`, `404 level_off`, `404 not_found`.

### `GET /api/v1/map/pins/{pin}`

Every ward recorded for a PIN code. Several wards can share one PIN: show them all and let the reader choose. An unknown PIN answers an empty list and a `message` in English and Malayalam to show; otherwise `message` is `null`. It has its own switch and works while the map is off: do not link to the map then, even when `has_shape` is true. `?state=` as for the other map addresses. Errors: `400` (not 6 digits, or starts with 0), `404 pin_search_off`.

```json
{
  "message": null,
  "pin": "682011",
  "wards": [
    {
      "assembly_seats": [
        {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
          "name": {
            "en": "Seat AC 77"
          },
          "slug": "seat-ac-77"
        },
        {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:78",
          "name": {
            "en": "Seat AC 78"
          },
          "slug": "seat-ac-78"
        }
      ],
      "delimitation_year": 2025,
      "has_shape": true,
      "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1",
      "local_body": {
        "id": "ocd-division/country:in/state:kl/gp:G1",
        "name": {
          "en": "Test Grama Panchayat"
        },
        "slug": "test-grama-panchayat"
      },
      "local_body_type": "gp",
      "name": null,
      "number": 1,
      "seat_type": null,
      "slug": "ward-1",
      "type": "ward"
    }
  ]
}
```

### `GET` and `PATCH /staff/v1/settings/map`

Every staff role may read the settings; only an admin may change them. `?state=` on `GET`, `state` in the `PATCH` body (default `kl`).

```json
{"version": "01a2a2a5-fa28-79ae-9462-51aa2a1f744a", "reason": "The map is checked.", "settings": {"enabled": true, "background": "osm"}}
```

`version` is the one from the last answer (an empty text when nothing was ever changed). If someone changed a setting since, the answer is `409 changed_meanwhile`: reload and try again.

| Setting | Value | Refused when |
|---|---|---|
| `enabled` | true or false (default false) | on with no published shape: `409 no_shapes` |
| `levels` | list of `ac`, `local_body`, `ward` | empty: `400` (turn the map off instead) |
| `background` | `none`, `own_streets`, `osm` | not on this list: `400`; no file address on this server: `409 not_set_up` |
| `use_location` | true or false | |
| `pin_search` | true or false (default false) | on with no PIN codes loaded: `409 no_pin_data` |
| `start_place` | ID of a seat or district, or null | it has no shape: `409 no_shape` |
| `notice` | `{"en": ..., "ml": ...}` | a language is missing or empty, or the Malayalam is not in Malayalam script: `400` |

```json
{
  "choices": {
    "backgrounds": [
      {
        "code": "none",
        "label": "No background",
        "set_up": true
      },
      {
        "code": "own_streets",
        "label": "Our own street map",
        "set_up": false
      },
      {
        "code": "osm",
        "label": "OpenStreetMap",
        "set_up": true
      }
    ],
    "levels": [
      "ac",
      "local_body",
      "ward"
    ]
  },
  "places_with_a_shape": 3,
  "places_with_hidden_shapes": 0,
  "settings": [
    {
      "changed_at": "2026-12-23T11:25:15.045501+00:00",
      "changed_by": "Map Admin",
      "code": "enabled",
      "label": "Map",
      "reason": {
        "en": "Spelling fixed from the official list."
      },
      "value": true
    },
    {
      "changed_at": null,
      "changed_by": null,
      "code": "levels",
      "label": "Levels shown",
      "reason": null,
      "value": [
        "ac",
        "local_body",
        "ward"
      ]
    },
    {
      "changed_at": "2026-12-23T11:25:15.045501+00:00",
      "changed_by": "Map Admin",
      "code": "background",
      "label": "Street background",
      "reason": {
        "en": "Spelling fixed from the official list."
      },
      "value": "osm"
    },
    {
      "changed_at": null,
      "changed_by": null,
      "code": "use_location",
      "label": "Use my location",
      "reason": null,
      "value": true
    },
    {
      "changed_at": "2026-12-23T11:25:15.045501+00:00",
      "changed_by": "Map Admin",
      "code": "pin_search",
      "label": "PIN code search",
      "reason": {
        "en": "Spelling fixed from the official list."
      },
      "value": true
    },
    {
      "changed_at": "2026-12-23T11:25:15.045501+00:00",
      "changed_by": "Map Admin",
      "code": "start_place",
      "label": "Starting place",
      "reason": {
        "en": "Spelling fixed from the official list."
      },
      "value": "ocd-division/country:in/state:kl/delimitation:2008/ac:77"
    },
    {
      "changed_at": null,
      "changed_by": null,
      "code": "notice",
      "label": "Notice on provisional boundaries",
      "reason": null,
      "value": {
        "en": "Provisional boundary. The line on the map may not be exact.",
        "ml": "താൽക്കാലിക അതിർത്തി. മാപ്പിലെ രേഖ കൃത്യമായിരിക്കണമെന്നില്ല."
      }
    }
  ],
  "state": "kl",
  "version": "01a2a2a5-fa28-79ae-9462-51aa2a1f744a"
}
```

`places_with_hidden_shapes` counts places whose shapes are all withdrawn or cite a link-only source.

`pin_coverage` is what PIN search would find now, such as `{"pin_codes": 2, "wards_with_a_pin": 1, "wards": 2}`: PIN codes loaded, wards that have at least one, and all wards of the state. Look at it before turning `pin_search` on.

### `POST /staff/v1/map-uploads`

An editor sends one GeoJSON FeatureCollection (up to 20 MB and 5,000 shapes) as a form. It is checked and kept. **Nothing is public until an admin publishes it.** Add `?check=1` to see the report without keeping the file.

| Field | Required | Meaning |
|---|---|---|
| `file`, `reason`, `source` | yes | `source` as in [section 33](#33-files-documents-images-boundaries). |
| `level` | yes | `district`, `pc`, `ac`, `local_body` or `ward`. |
| `version_key` | yes | A name for this set, such as `2025`. One name means one shape of a place for ever. |
| `delimitation_year` | seats and wards | The year of the seats or wards, such as `2025`. |
| `state`, `version_on`, `is_provisional` | no | |

Each feature names its place in `properties`: `place_id`, or `lgd_code`, or `sec_code` (local bodies). A ward may use its local body's `lgd_code` or `sec_code` with `ward_number`. A name is never enough. Optional: `name` (compared with PAP's), `is_partial` (true: only a part of the place, left out).

```json
{
  "check": false,
  "counts": {
    "read": 2,
    "ready": 1,
    "refused": 1,
    "same": 0
  },
  "created": true,
  "decided_at": null,
  "decided_by": null,
  "decision_reason": null,
  "file_name": "wards.geojson",
  "id": "01a2a2a5-faa3-7ffd-abcd-11e1ccb9d9af",
  "is_provisional": true,
  "level": "ward",
  "problems": [
    {
      "code": "unknown_place",
      "label": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:9",
      "message": "No ward of 2025 in PAP has this ID or code (or it is withdrawn).",
      "place": null,
      "refused": true,
      "row": 2
    },
    {
      "code": "name_differs",
      "label": "Kaloor",
      "message": "The file calls it 'Kaloor', PAP calls it 'ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:2'.",
      "place": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:2",
      "refused": false,
      "row": 1
    }
  ],
  "reason": {
    "en": "Spelling fixed from the official list."
  },
  "saved": true,
  "source": {
    "id": "a423e90c3767",
    "publishable": true,
    "title": {
      "en": "Local Government Directory extract"
    }
  },
  "state": "kl",
  "status": "waiting",
  "uploaded_at": "2026-12-23T11:25:15.045501+00:00",
  "uploaded_by": "Map Admin",
  "version_key": "2025-b",
  "version_on": null,
  "warnings": [
    {
      "code": "rows_left_out",
      "field": null,
      "links": [],
      "message": "1 shape(s) of the file are left out.",
      "needs_accepting": true
    },
    {
      "code": "name_differs",
      "field": null,
      "links": [
        {
          "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:2",
          "label": "Kaloor"
        }
      ],
      "message": "1 name(s) in the file differ from PAP's: check they are the same places.",
      "needs_accepting": true
    }
  ]
}
```

- `counts`: `ready` will be published, `same` is shown already, `refused` is left out.
- `problems[].code` with `refused: true`: `no_identifier`, `unknown_place`, `several_places`, `wrong_year`, `twice`, `partial`, `bad_shape`, `invalid_shape`, `swapped`, `outside_state`, `version_taken`. With `refused: false`: `neighbours_overlap`, `area_changed`, `name_differs`, `shape_missing`.
- A file with nothing new answers `200` with `status: "unchanged"`. A file with no usable shape answers `422 nothing_usable` with its problems.

### `GET /staff/v1/map-uploads`, `/{id}` and `/{id}/shapes`

The list (`?state=&limit=&offset=`), one upload's report, and its preview: `new` and `shown_now`, two FeatureCollections to draw over each other (`?limit=` up to 500, `next_offset`). `status` is `waiting`, `published` or `taken_back`.

### `POST /staff/v1/map-uploads/{id}/publish` and `/take-back`

Admins only. Body: `reason`, and `accept_warnings` with the codes of the warnings that need it. `?check=1` tries it without saving. All shapes go live together or none do. Taking back shows the earlier shapes again, and a taken-back upload can be published again.

`take-back` also answers `effect`: how many places show an earlier shape again (`earlier_shape_shown`), have none left (`no_shape`), or do not change (`unchanged`).

| Code | Meaning |
|---|---|
| `409 warnings_not_accepted` | `details.warnings` lists them, `details.missing` the codes to send. `no_shape_left` (take-back): some places will have no shape. |
| `409 already_published`, `409 not_published` | Someone was first, or it was never published. |
| `409 out_of_date` | A place or its shape changed after the check: upload the file again. |
| `409 newer_shape` | A newer shape exists, so this one would not show: upload it under a new version name. |
| `409 source_link_only` | The source is link-only, so the shapes would stay hidden. |

A refused publish:

```json
{
  "code": "warnings_not_accepted",
  "details": {
    "missing": [
      "name_differs",
      "rows_left_out"
    ],
    "warnings": [
      {
        "code": "rows_left_out",
        "field": null,
        "links": [],
        "message": "1 shape(s) of the file are left out.",
        "needs_accepting": true
      },
      {
        "code": "name_differs",
        "field": null,
        "links": [
          {
            "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:2",
            "label": "Kaloor"
          }
        ],
        "message": "1 name(s) in the file differ from PAP's: check they are the same places.",
        "needs_accepting": true
      }
    ]
  },
  "message": "Read the warnings and send their codes in `accept_warnings` to save anyway."
}
```

# Part 5: For other programs

## 40. Matching names and codes

### `GET` and `POST /api/v1/reconcile`
Give a list of names or official codes and get the PAP records they may be. It follows the [Reconciliation Service API 0.2](https://www.w3.org/community/reports/reconciliation/CG-FINAL-specs-0.2-20230410/), so in OpenRefine choose *Reconcile > Start reconciling > Add standard service* and enter `https://pap-api.devwithpranav.in/api/v1/reconcile`.

> **Note:** this address answers in the shape that standard asks for: plain JSON, **without** the envelope. Errors are plain too: `{"code": ..., "message": ..., "details": ...}`.

Without `queries` it says what it offers. With `queries` (a form field in `POST`, a parameter in `GET`) it answers up to 20 questions at a time:

| In each query | Meaning |
|---|---|
| `query` | A name (any spelling that search knows), a PAP ID, or a code: `ac:77`, `pc:12`, or an LGD number such as `221041`. At most 200 characters. |
| `type` | One type or a list: `place`, `person`, `party`, `election`, `promise`, `work`, or a kind of place such as `ward`. Default: places and people. |
| `limit` | Matches to return, 1 to 25, default 5. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/reconcile" --data-urlencode 'queries={"q0": {"query": "ac:79"}}'
```

```json
{
  "q0": {
    "result": [
      {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:79",
        "name": "Vypeen",
        "type": [
          {"id": "assembly_constituency", "name": "Assembly constituency"},
          {"id": "place", "name": "Place"}
        ],
        "score": 100.0,
        "match": true
      }
    ]
  }
}
```

**`match: true` means certain:** an ID, a code that one place has, or a name that exactly one record has. **A person found by name never gets it,** because two people can share a name: a person must look. The old ID of a merged person gives the person who was kept.

## 41. Contributions

### `GET /api/v1/contributions`
What was done to the record: each published fact that was collected, corrected or checked.

| Param | Meaning |
|---|---|
| `action` | `collected` (a new fact), `corrected` (it replaced a public value by a different one, or took a record back) or `checked` (a checker clicked Verified). |
| `since` | A date or timestamp, as in the [change log](#23-change-log). |
| `order` | `newest` (default) or `oldest` first. |
| `after` | An `id` from this list: only what follows it. `links.next` sets it for you. |
| `limit` | 1 to 100, default 50. |

Each item: `id`, `action`, `record` (`id` and `type`), `field`, `claim_id`, and `on`, the day. `meta.counts` has the total of each action. **No names:** crediting people needs their consent, which is not decided. A fact whose source is link only is not listed.

> **Dev server:** its `checked` entries are test marks from 23 December 2026, not real checks.

```json
{
  "data": [
    {
      "id": "01a27da8-9c36-7202-9fa7-3df98eb2fe2b",
      "action": "collected",
      "record": {"id": "ocd-division/country:in/state:kl/delimitation:2008/ac:69", "type": "constituency"},
      "field": "name.en",
      "claim_id": "01a27da8-9c36-7202-9fa7-3df98eb2fe2b",
      "on": "2026-12-16"
    }
  ]
}
```

## 42. The OpenAPI file

### `GET /api/v1/schema`
The [OpenAPI 3.1](https://spec.openapis.org/oas/v3.1.0) description of the public API as plain JSON, without the envelope. Use it to generate a typed client: `npx openapi-typescript https://pap-api.devwithpranav.in/api/v1/schema -o api.d.ts`.

The addresses and filters come from the code. The shape of each answer is learned from real answers, so a field that was empty in all of them has the type `null` only. New fields may be added at any time; read this document for what each field means. The reader pages (`/api/v1/reader/`) and the staff API are not in it.

## 43. Open data releases

### `GET /api/v1/releases`
Every dated download of the whole record, newest first. **An empty list means that nothing is released yet.**

Each item: `version` (`2027-02`), `as_of`, `previous_version`, `schema_version`, `chain_head` (one SHA-256 over the last hash of every field's chain in the ledger: a fingerprint, so that a later change to the ledger's past can be noticed), `licence` (`code`, `title`, `url`), `package_url`, `checksums_url`, and `files`: `name`, `title`, `format`, `rows`, `bytes`, `sha256` and `url`.

A release is a folder of CSV files with a `datapackage.json` ([Frictionless Data Package](https://specs.frictionlessdata.io/data-package/)), README, licence, credits and checksums. `changes.csv` holds what is new since the release before. A release is never changed: a correction goes into the next one. Left out: link-only sources and every value that cites one, readers' ratings and messages, photos and map shapes.

## Appendix A: Every route at a glance

Every address the backend answers, read from the backend's own URL list. "Who" is the role needed: **public** needs nothing, **staff** is any signed-in staff role, **self** is any signed-in person (even one with no role or a pending first-sign-in step), and a role name means that role or admin.

| Method | Path | Who | Section |
|---|---|---|---|
| `GET` | `/health/` | public | [10](#10-health-checks) |
| `GET` | `/health/ready/` | public | [10](#10-health-checks) |
| `GET` | `/api/v1/places` | public | [11](#11-places) |
| `GET` | `/api/v1/places/{public_id}` | public | [11](#11-places) |
| `GET` | `/api/v1/places/{public_id}/composition` | public | [11](#11-places) |
| `GET` | `/api/v1/places/{public_id}/elections` | public | [11](#11-places) |
| `GET` | `/api/v1/places/{public_id}/representatives` | public | [11](#11-places) |
| `GET` | `/api/v1/places/{public_id}/terms` | public | [11](#11-places) |
| `GET` | `/api/v1/places/{public_id}/wards` | public | [11](#11-places) |
| `GET` | `/api/v1/people` | public | [12](#12-people) |
| `GET` | `/api/v1/people/{person_id}` | public | [12](#12-people) |
| `GET` | `/api/v1/affidavits` | public | [13](#13-affidavits-declarations) |
| `GET` | `/api/v1/affidavits/{affidavit_id}` | public | [13](#13-affidavits-declarations) |
| `GET` | `/api/v1/parties` | public | [14](#14-parties) |
| `GET` | `/api/v1/parties/{party_id}` | public | [14](#14-parties) |
| `GET` | `/api/v1/contests` | public | [15](#15-elections-and-contests) |
| `GET` | `/api/v1/contests/{contest_id}` | public | [15](#15-elections-and-contests) |
| `GET` | `/api/v1/elections` | public | [15](#15-elections-and-contests) |
| `GET` | `/api/v1/elections/{election_id}` | public | [15](#15-elections-and-contests) |
| `GET` | `/api/v1/manifestos` | public | [16](#16-manifestos) |
| `GET` | `/api/v1/manifestos/{manifesto_id}` | public | [16](#16-manifestos) |
| `GET` | `/api/v1/promises` | public | [17](#17-promises) |
| `GET` | `/api/v1/promises/{promise_id}` | public | [17](#17-promises) |
| `GET` | `/api/v1/works` | public | [18](#18-works) |
| `GET` | `/api/v1/works/{work_id}` | public | [18](#18-works) |
| `GET` | `/api/v1/observations` | public | [19](#19-field-observations) |
| `GET` | `/api/v1/funds` | public | [20](#20-funds-and-loans) |
| `GET` | `/api/v1/loans` | public | [20](#20-funds-and-loans) |
| `GET` | `/api/v1/records/{hash12}` | public | [21](#21-source-records) |
| `GET` | `/api/v1/search` | public | [22](#22-search) |
| `GET` | `/api/v1/changes` | public | [23](#23-change-log) |
| `GET` | `/api/v1/overview` | public | [24](#24-overview) |
| `GET` | `/api/v1/works/{work_id}/rating` | public | [18](#18-works) |
| `GET` | `/api/v1/works/departments` | public | [18](#18-works) |
| `GET`, `POST` | `/api/v1/reconcile` | public | [40](#40-matching-names-and-codes) |
| `GET` | `/api/v1/contributions` | public | [41](#41-contributions) |
| `GET` | `/api/v1/schema` | public | [42](#42-the-openapi-file) |
| `GET` | `/api/v1/releases` | public | [43](#43-open-data-releases) |
| `GET` | `/api/v1/map/config` | public | [39](#39-the-map) |
| `GET` | `/api/v1/map/shapes` | public | [39](#39-the-map) |
| `GET` | `/api/v1/map/pins/{pin}` | public | [39](#39-the-map) |
| `GET` | `/api/v1/reader/settings` | public | [25](#25-readers-ratings-and-messages) |
| `POST` | `/api/v1/reader/codes` | public | [25](#25-readers-ratings-and-messages) |
| `POST` | `/api/v1/reader/codes/confirm` | public | [25](#25-readers-ratings-and-messages) |
| `GET` | `/api/v1/reader/me` | public | [25](#25-readers-ratings-and-messages) |
| `DELETE` | `/api/v1/reader/me` | verified reader | [25](#25-readers-ratings-and-messages) |
| `POST` | `/api/v1/reader/sign-out` | public | [25](#25-readers-ratings-and-messages) |
| `GET` | `/api/v1/reader/works/{work_id}/rating` | verified reader | [25](#25-readers-ratings-and-messages) |
| `PUT` | `/api/v1/reader/works/{work_id}/rating` | verified reader | [25](#25-readers-ratings-and-messages) |
| `DELETE` | `/api/v1/reader/works/{work_id}/rating` | verified reader | [25](#25-readers-ratings-and-messages) |
| `GET` | `/api/v1/reader/messages` | verified reader | [25](#25-readers-ratings-and-messages) |
| `POST` | `/api/v1/reader/messages` | verified reader | [25](#25-readers-ratings-and-messages) |
| `POST` | `/api/v1/reports` | retired (`410`) | [25](#25-readers-ratings-and-messages) |
| `POST` | `/staff/v1/auth/login` | public (sign-in) | [26](#26-signing-in) |
| `POST` | `/staff/v1/auth/login/mfa` | public (sign-in) | [26](#26-signing-in) |
| `POST` | `/staff/v1/auth/logout` | public (sign-in) | [26](#26-signing-in) |
| `GET` | `/staff/v1/auth/me` | self | [26](#26-signing-in) |
| `POST` | `/staff/v1/auth/me/mfa/confirm` | self | [26](#26-signing-in) |
| `POST` | `/staff/v1/auth/me/mfa/enrol` | self | [26](#26-signing-in) |
| `POST` | `/staff/v1/auth/me/password` | self | [26](#26-signing-in) |
| `POST` | `/staff/v1/auth/refresh` | public (sign-in) | [26](#26-signing-in) |
| `GET` | `/staff/v1/users` | admin | [28](#28-staff-accounts-admins) |
| `POST` | `/staff/v1/users` | admin | [28](#28-staff-accounts-admins) |
| `GET` | `/staff/v1/users/roles` | admin | [28](#28-staff-accounts-admins) |
| `GET` | `/staff/v1/users/{pk}` | admin | [28](#28-staff-accounts-admins) |
| `PATCH` | `/staff/v1/users/{pk}` | admin | [28](#28-staff-accounts-admins) |
| `GET` | `/staff/v1/users/{pk}/history` | admin | [28](#28-staff-accounts-admins) |
| `GET` | `/staff/v1/activity` | admin | [28](#28-staff-accounts-admins) |
| `POST` | `/staff/v1/users/{pk}/roles` | admin | [28](#28-staff-accounts-admins) |
| `DELETE` | `/staff/v1/users/{pk}/roles/{grant}` | admin | [28](#28-staff-accounts-admins) |
| `POST` | `/staff/v1/users/{pk}/{deactivate\|reactivate\|password\|unlock\|mfa/reset}` | admin | [28](#28-staff-accounts-admins) |
| `GET` | `/staff/v1/kinds` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/options/{kind}` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/lists` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/records/{id}/sections` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/people` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/people/{id}` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/records/{id}/history` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/records/{id}/cited-by` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `POST` | `/staff/v1/records/{id}/add/{kind}` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `POST` | `/staff/v1/records/{id}/contests/all-seats` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `POST` | `/staff/v1/records/{id}/wards/range` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/overview` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/search` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/kinds/{kind}/records` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/posts` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/house-terms` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/office-terms` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/elections` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/sources` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `POST` | `/staff/v1/kinds/{kind}/records` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/kinds/{kind}/export` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/kinds/{kind}/import-template` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `POST` | `/staff/v1/kinds/{kind}/import` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `GET` | `/staff/v1/records/{ref}` | staff | [29](#29-records-find-read-add-correct-withdraw) |
| `PUT` | `/staff/v1/records/{ref}` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `PATCH` | `/staff/v1/records/{ref}` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `DELETE` | `/staff/v1/records/{ref}` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `DELETE` | `/staff/v1/records/{ref}/fields/{field_key}` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `POST` | `/staff/v1/records/{ref}/restore` | editor | [29](#29-records-find-read-add-correct-withdraw) |
| `POST` | `/staff/v1/records/{ref}/verify` | checker | [30](#30-verified) |
| `POST` | `/staff/v1/verify` | checker | [30](#30-verified) |
| `GET` | `/staff/v1/unverified` | staff | [30](#30-verified) |
| `POST` | `/staff/v1/external-ids/{pk}/retire` | editor | [31](#31-official-ids) |
| `GET` | `/staff/v1/records/{ref}/external-ids` | staff | [31](#31-official-ids) |
| `POST` | `/staff/v1/records/{ref}/external-ids` | editor | [31](#31-official-ids) |
| `GET` | `/staff/v1/records/{ref}/observation-sources` | staff | [32](#32-field-observation-documents) |
| `POST` | `/staff/v1/records/{ref}/observation-sources` | editor | [32](#32-field-observation-documents) |
| `POST` | `/staff/v1/documents` | editor | [33](#33-files-documents-images-boundaries) |
| `GET` | `/staff/v1/documents/{source}/file` | staff | [33](#33-files-documents-images-boundaries) |
| `GET` | `/staff/v1/records/{ref}/boundaries` | staff | [33](#33-files-documents-images-boundaries) |
| `POST` | `/staff/v1/records/{ref}/boundaries` | editor | [33](#33-files-documents-images-boundaries) |
| `POST` | `/staff/v1/records/{ref}/images` | editor | [33](#33-files-documents-images-boundaries) |
| `GET` | `/staff/v1/merge-queue` | staff | [34](#34-person-merges) |
| `POST` | `/staff/v1/merge-queue/{pk}/resolve` | editor | [34](#34-person-merges) |
| `GET` | `/staff/v1/merges` | staff | [34](#34-person-merges) |
| `POST` | `/staff/v1/merges` | editor | [34](#34-person-merges) |
| `POST` | `/staff/v1/merges/{pk}/reverse` | editor | [34](#34-person-merges) |
| `GET` | `/staff/v1/coverage` | staff | [35](#35-reference-lists) |
| `PUT` | `/staff/v1/coverage` | editor | [35](#35-reference-lists) |
| `GET` | `/staff/v1/coverage/grid` | staff | [35](#35-reference-lists) |
| `GET` | `/staff/v1/local-body-types` | staff | [35](#35-reference-lists) |
| `PATCH` | `/staff/v1/local-body-types/{code}` | editor | [35](#35-reference-lists) |
| `GET` | `/staff/v1/topics` | staff | [35](#35-reference-lists) |
| `POST` | `/staff/v1/topics` | editor | [35](#35-reference-lists) |
| `PATCH` | `/staff/v1/topics/{code}` | editor | [35](#35-reference-lists) |
| `POST` | `/staff/v1/topics/{code}/organisations` | editor | [35](#35-reference-lists) |
| `DELETE` | `/staff/v1/topics/{code}/organisations/{ref}` | editor | [35](#35-reference-lists) |
| `GET` | `/staff/v1/reports` | staff | [36](#36-readers-messages-and-switches) |
| `GET` | `/staff/v1/reports/{reference}` | staff | [36](#36-readers-messages-and-switches) |
| `POST` | `/staff/v1/reports/{reference}/{check\|sources\|close}` | editor | [36](#36-readers-messages-and-switches) |
| `POST` | `/staff/v1/reports/{reference}/reply` | editor | [36](#36-readers-messages-and-switches) |
| `POST` | `/staff/v1/reports/{reference}/replies/{pk}/send` | editor | [36](#36-readers-messages-and-switches) |
| `POST` | `/staff/v1/readers/{pk}/{block\|unblock}` | admin | [36](#36-readers-messages-and-switches) |
| `GET` | `/staff/v1/settings/features` | staff | [36](#36-readers-messages-and-switches) |
| `PATCH` | `/staff/v1/settings/features` | admin | [36](#36-readers-messages-and-switches) |
| `GET` | `/staff/v1/settings/map` | staff | [39](#39-the-map) |
| `PATCH` | `/staff/v1/settings/map` | admin | [39](#39-the-map) |
| `POST` | `/staff/v1/map-uploads` | editor | [39](#39-the-map) |
| `GET` | `/staff/v1/map-uploads` | staff | [39](#39-the-map) |
| `GET` | `/staff/v1/map-uploads/{id}` | staff | [39](#39-the-map) |
| `GET` | `/staff/v1/map-uploads/{id}/shapes` | staff | [39](#39-the-map) |
| `POST` | `/staff/v1/map-uploads/{id}/publish` | admin | [39](#39-the-map) |
| `POST` | `/staff/v1/map-uploads/{id}/take-back` | admin | [39](#39-the-map) |
| `GET` | `/staff/v1/rti-requests` | staff | [37](#37-rti-register) |
| `POST` | `/staff/v1/rti-requests` | editor | [37](#37-rti-register) |
| `PATCH` | `/staff/v1/rti-requests/{pk}` | editor | [37](#37-rti-register) |
| `POST` | `/staff/v1/rti-requests/{pk}/close` | editor | [37](#37-rti-register) |
| `POST` | `/staff/v1/rti-requests/{pk}/replies` | editor | [37](#37-rti-register) |
| `POST` | `/staff/v1/collection-uploads` | extractor | [38](#38-data-sheet-upload) |
| `POST` | `/staff/v1/collection-uploads/check` | extractor | [38](#38-data-sheet-upload) |
| `GET` | `/staff/v1/live-sheets` | admin | [38](#38-data-sheet-upload) |
| `POST` | `/staff/v1/live-sheets/{code}/load` | admin | [38](#38-data-sheet-upload) |
| `GET` | `/staff/v1/live-imports` | admin | [38](#38-data-sheet-upload) |
| `GET` | `/staff/v1/live-imports/{id}` | admin | [38](#38-data-sheet-upload) |
| `GET` | `/staff/v1/live-imports/{id}/records` | admin | [38](#38-data-sheet-upload) |
| `GET` | `/staff/v1/live-imports/{id}/report` | admin | [38](#38-data-sheet-upload) |
| `POST` | `/staff/v1/live-imports/{id}/approve` | admin | [38](#38-data-sheet-upload) |
| `POST` | `/staff/v1/live-imports/{id}/import` | admin | [38](#38-data-sheet-upload) |

## Appendix B: Record kinds and their fields

The staff API edits these 43 kinds of record. This list is generated from the same code that serves `GET /staff/v1/kinds`, so it matches what the server accepts. Call `GET /staff/v1/kinds` at run time for the labels and code lists in the console, rather than copying them.

- **Key:** the field key to send in `values`. `.en` and `.ml` are the English and Malayalam text of one field.
- **Type:** see [the value types](#the-write-body).
- **Required:** the field cannot be cleared.
- **Set once:** the field is part of the record's ID. It is set when the record is added and never changed (`create_only`).
- **Codes / points to:** for a code field, the accepted codes (up to 12 are listed here; `GET /kinds` has them all). For a reference field, the kinds it may point to.

### `person`: Person

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `honorific` | Title | `code` |  |  | `Adv.`, `Dr.`, `Prof.`, `Shri`, `Smt.` |
| `gender_code` | Gender | `code` |  |  | `female`, `male`, `third_gender` |
| `birth_date` | Date of birth (MP and MLA only) | `date` |  |  | Staff only. Needs the person's own affidavit, or a member profile on sansad.in or niyamasabha.org, as `source`. |

### `person_link`: Profile link

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `person_id` | Person | `ref` | yes | yes | → `person` |
| `link_kind_code` | Kind of link | `code` | yes | yes | `facebook`, `instagram`, `official_profile_page`, `official_website`, `wikipedia`, `x` |
| `url` | Link | `url` | yes | yes |  |

### `office_term`: Office term

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `post_id` | Post | `ref` | yes | yes | → `post` |
| `legislature_term_id` | House or council term | `ref` |  | yes | → `legislature_term` |
| `term_key` | Term key (only when two holders share one House term) | `plain` |  | yes |  |
| `person_id` | Person | `ref` | yes | yes | → `person` |
| `party_id` | Party | `ref` |  |  | → `party` |
| `start_on` | Start date | `date` |  |  |  |
| `start_kind_code` | How it began | `code` |  |  | `by_election`, `elected`, `elected_by_council`, `nominated` |
| `end_on` | End date | `date` |  |  |  |
| `end_kind_code` | How it ended | `code` |  |  | `died`, `disqualified`, `removed`, `resigned`, `term_end` |
| `portfolio.en` | Portfolio (English) | `text` |  |  |  |
| `age_at_election` | Age when elected | `whole` |  |  |  |
| `age_at_start` | Age at the start | `whole` |  |  |  |

### `election`: Election

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `authority_code` | Authority | `code` | yes | yes | `eci`, `sec` |
| `election_type_code` | Election type | `code` | yes | yes | `ac_bye`, `ac_general`, `lb_bye`, `lb_general`, `pc_bye`, `pc_general` |
| `seat_number` | Seat or ward number (by-elections) | `whole` |  | yes |  |
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `poll_on` | Poll date | `date` | yes |  |  |
| `count_on` | Counting date | `date` |  |  |  |

### `contest`: Contest (one seat in one election)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `election_id` | Election | `ref` | yes | yes | → `election` |
| `seat_id` | Seat or ward | `ref` | yes | yes | → `constituency`, `ward` |
| `electors` | Electors | `whole` |  |  |  |
| `total_votes_polled` | Votes polled (as stated) | `whole` |  |  |  |
| `nota_votes` | NOTA votes | `whole` |  |  |  |
| `rejected_votes` | Rejected votes | `whole` |  |  |  |
| `tendered_votes` | Tendered votes | `whole` |  |  |  |
| `valid_votes` | Valid votes, without NOTA (as stated) | `whole` |  |  |  |

### `candidacy`: Candidacy

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `contest_id` | Contest | `ref` | yes | yes | → `contest` |
| `person_id` | Person | `ref` | yes | yes | → `person` |
| `name_on_ballot` | Name on the ballot | `plain` |  |  |  |
| `honorific` | Title | `code` |  |  | `Adv.`, `Dr.`, `Prof.`, `Shri`, `Smt.` |
| `party_id` | Party | `ref` |  |  | → `party` |
| `symbol.en` | Symbol (English) | `text` |  |  |  |
| `age_at_election` | Age | `whole` |  |  |  |
| `category` | Category | `code` |  |  | `general`, `sc`, `st` |
| `votes_evm` | EVM votes | `whole` |  |  |  |
| `votes_postal` | Postal votes | `whole` |  |  |  |
| `votes_total` | Total votes (as stated) | `whole` |  |  |  |
| `result` | Declared result | `code` |  |  | `lost`, `won` |

### `legislature_term`: House or council term

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `body_code` | House | `code` | yes | yes | `local_council`, `lok_sabha`, `state_assembly` |
| `body_place_id` | Local body (a council term) | `ref` |  | yes | → `local_body` |
| `term_key` | Term key (default: the election's year or the first sitting's) | `plain` |  | yes |  |
| `name.en` | Name (English) | `text` |  |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `start_on` | First sitting | `date` |  |  |  |
| `end_on` | Dissolved or ended | `date` |  |  |  |
| `seat_count` | Seats | `whole` |  |  |  |
| `election_id` | Election | `ref` |  |  | → `election` |
| `ruling_front_id` | Ruling front | `ref` |  |  | → `front` |

### `party`: Party

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `short_name.en` | Short name (English) | `text` | yes |  |  |
| `name.en` | Full name (English) | `text` |  |  |  |
| `name.ml` | Full name (Malayalam) | `text` |  |  |  |
| `recognition_code` | Recognition | `code` |  |  | `national`, `registered_unrecognised`, `state` |
| `colour_hex` | Colour | `plain` |  |  |  |
| `symbol.en` | Symbol (English) | `text` |  |  |  |
| `symbol.ml` | Symbol (Malayalam) | `text` |  |  |  |

### `front`: Front (alliance)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `short_name.en` | Short name (English) | `text` | yes |  |  |
| `name.en` | Full name (English) | `text` |  |  |  |
| `name.ml` | Full name (Malayalam) | `text` |  |  |  |

### `front_membership`: Party in a front

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `front_id` | Front | `ref` | yes | yes | → `front` |
| `party_id` | Party | `ref` | yes | yes | → `party` |
| `from_on` | Joined on | `date` | yes | yes |  |
| `to_on` | Left on | `date` |  |  |  |

### `party_position`: Party position (a role inside a party, never a government office)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `party_id` | Party | `ref` | yes | yes | → `party` |
| `person_id` | Person | `ref` | yes | yes | → `person` |
| `party_role_id` | Party role | `ref` |  | yes | → `party_role` |
| `role.en` | Role (English) | `text` |  |  |  |
| `role.ml` | Role (Malayalam) | `text` |  |  |  |
| `start_on` | From | `date` |  |  |  |
| `end_on` | Until | `date` |  |  |  |

A new position must give `party_role_id` or `role.en`. With `party_role_id`, the role must belong to the same party, and `role.en` is filled from the role's name when it is not given.

### `party_role`: Party role (a role inside a party, such as State Secretary)

Can be added here: yes. National, like its party (added 20 December 2026, alter 0021).

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `party_id` | Party | `ref` | yes | yes | → `party` |
| `name.en` | Role (English) | `text` | yes |  |  |
| `name.ml` | Role (Malayalam) | `text` |  |  |  |
| `level_code` | Level | `code` |  |  | `block`, `district`, `local`, `national`, `state` |

Example from the test suite (test data):

```json
POST /staff/v1/kinds/party_role/records
{"values": {"party_id": "pap-party:in/tpa", "name.en": "State Secretary",
            "name.ml": "സംസ്ഥാന സെക്രട്ടറി", "level_code": "state"},
 "reason": "…", "source": {"url": "https://example.org/eci/parties-2031", "title": "…", "publisher": "…"}}

201 → "data": {"id": "pap-partyrole:pap-party:in/tpa#state-secretary", "created": true, …}
```

In tables and drop-downs a role reads as "Test Party Alpha (TPA) · State Secretary".

### `constituency`: Constituency (seat)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `seat_type_code` | Lok Sabha (pc) or Assembly (ac) | `code` | yes | yes | `ac`, `pc` |
| `eci_number` | Seat number (ECI) | `whole` | yes | yes |  |
| `delimitation_year` | Delimitation year | `year` | yes | yes |  |
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `reservation_code` | Reserved for | `code` |  |  | `general`, `sc`, `st` |
| `parent_pc_id` | Lok Sabha seat it lies in | `ref` |  |  | → `constituency` |

### `local_body`: Local body

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `type_code` | Type | `code` | yes | yes | `bp`, `cb`, `dp`, `gp`, `mcorp`, `mty`, `np`, `other` |
| `lgd_code` | LGD code | `plain` | yes | yes |  |
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `block_panchayat_id` | Block panchayat | `ref` |  |  | → `local_body` |

### `ward`: Ward

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `local_body_id` | Local body | `ref` | yes | yes | → `local_body` |
| `delimitation_year` | Delimitation year | `year` | yes | yes |  |
| `ward_number` | Ward number | `whole` | yes | yes |  |
| `name.en` | Name (English) | `text` |  |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `reservation_code` | Reserved for | `code` |  |  | `general`, `obc`, `obc_women`, `sc`, `sc_women`, `st`, `st_women`, `women` |
| `effective_from` | In force from | `date` |  |  |  |
| `effective_to` | In force until | `date` |  |  |  |

### `district`: District

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `lgd_code` | LGD code | `plain` | yes | yes |  |
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |

### `state`: State

Can be added here: no.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |

### `post`: Post (an office at a place)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `place_id` | Place | `ref` | yes | yes | → `state`, `district`, `constituency`, `local_body`, `ward` |
| `role_code` | Role | `code` | yes | yes | `chairperson`, `chief_minister`, `councillor`, `deputy_mayor`, `mayor`, `minister`, `mla`, `mp`, `other`, `president`, `standing_committee_chairperson`, `standing_committee_member` … (15 codes) |
| `post_key` | Which one (the ministry, or the committee) | `plain` |  | yes |  |

### `manifesto`: Manifesto

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `election_id` | Election | `ref` | yes | yes | → `election` |
| `issuer_id` | Issued by (party, front or person) | `ref` | yes | yes | → `party`, `front`, `person` |
| `scope_place_id` | Local body or ward it covers (a local manifesto) | `ref` |  | yes | → `local_body`, `ward` |
| `language_tag` | Language it is written in | `code` | yes | yes | `en`, `ml` |
| `title.en` | Title (English) | `text` |  |  |  |
| `title.ml` | Title (Malayalam) | `text` |  |  |  |
| `issued_on` | Released on | `date` |  |  |  |
| `page_count` | Pages | `whole` |  |  |  |
| `how_obtained_code` | How we got it | `code` |  |  | `candidate`, `online`, `other`, `party_office`, `printed_copy`, `rti` |

### `promise`: Promise

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `manifesto_id` | Manifesto | `ref` | yes | yes | → `manifesto` |
| `sequence_no` | Number in the manifesto | `whole` | yes | yes |  |
| `promise_text.en` | Promise (English) | `text` |  |  |  |
| `promise_text.ml` | Promise (Malayalam) | `text` |  |  |  |
| `translation_method_code` | How it was translated | `code` |  |  | `human`, `machine_unreviewed`, `official` |
| `topic_code` | Topic | `code` |  |  | `agriculture`, `drinking_water`, `education`, `electricity`, `employment`, `environment`, `fisheries`, `governance`, `health`, `housing`, `industry`, `law_and_order` … (20 codes) |
| `department_id` | Department | `ref` |  |  | → `organisation` |
| `department_name.en` | Department (as written, when not on record) | `text` |  |  |  |
| `target_quantity` | Target (number) | `number` |  |  |  |
| `target_unit_code` | Target unit | `code` |  |  | `beds`, `bridges`, `buildings`, `connections`, `homes`, `hospitals`, `households`, `jobs`, `km`, `other`, `persons`, `schools` |
| `due_on` | Due by | `date` |  |  |  |

### `promise_place`: Place a promise applies to

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `promise_id` | Promise | `ref` | yes | yes | → `promise` |
| `place_id` | Place | `ref` | yes | yes | → `state`, `district`, `constituency`, `local_body`, `ward` |

### `evidence_link`: Evidence for a promise

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `promise_id` | Promise | `ref` | yes | yes | → `promise` |
| `event_type_code` | What the document records | `code` | yes | yes | `cancellation`, `completion_report`, `order`, `progress_report`, `revised_order`, `sanction` |
| `event_on` | Dated | `date` | yes | yes |  |
| `work_id` | Work it names | `ref` |  | yes | → `work` |
| `documented_quantity` | Quantity it documents | `number` |  |  |  |
| `order_target` | Target in the order | `number` |  |  |  |
| `is_cumulative` | Quantity is a running total | `bool` |  |  |  |

### `government_claim`: Government statement

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `subject_id` | About (a promise or a place) | `ref` | yes | yes | → `promise`, `state`, `district`, `constituency`, `local_body`, `ward` |
| `issued_by.en` | Issued by | `text` |  |  |  |
| `statement.en` | Statement (English) | `text` |  |  |  |
| `statement.ml` | Statement (Malayalam) | `text` |  |  |  |
| `issued_on` | Issued on | `date` |  |  |  |
| `period_from` | Period from | `date` |  |  |  |
| `period_to` | Period to | `date` |  |  |  |
| `stated_figure` | Figure it states | `number` |  |  |  |
| `stated_total` | Total it states | `number` |  |  |  |

### `work`: Work (project)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `title.en` | Title (English) | `text` | yes |  |  |
| `title.ml` | Title (Malayalam) | `text` |  |  |  |
| `scheme_id` | Fund scheme | `ref` | yes | yes | → `fund_scheme` |
| `assembly_seat_id` | Assembly seat | `ref` | yes | yes | → `constituency` |
| `sanction_financial_year_start` | Year sanctioned | `code` |  |  | `2009`, `2010`, `2011`, `2012`, `2013`, `2014`, `2015`, `2016`, `2017`, `2018`, `2019`, `2020` … (22 codes) |
| `project_reference` | Order number | `plain` |  |  |  |
| `implementing_office_name.en` | Carried out by (office) | `text` |  |  |  |
| `implementing_office_name.ml` | Carried out by (office, Malayalam) | `text` |  |  |  |
| `location_description.en` | Where (as written) | `text` |  |  |  |
| `proposed_by_name` | Proposed by (as written) | `plain` |  |  |  |
| `proposed_by_person_id` | Proposed by (person) | `ref` |  |  | → `person` |
| `recommended_on` | Recommended on | `date` |  |  |  |
| `category_code` | Work category | `code` |  |  | `normal_others`, `repair_and_renovation`, `trust_and_society` |
| `is_multi_seat` | Spans several seats (left out of seat totals) | `bool` | when added |  |  |
| `place_not_stated` | The official record names no place | `bool` |  |  | Refused (`422`) while the work has a place |
| `planned_start_on` | Planned start | `date` |  |  |  |
| `due_on` | Due by | `date` |  |  |  |

### `money_event`: Money event (order, release, bill, certificate)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `work_id` | Work | `ref` | yes | yes | → `work` |
| `event_type_code` | Step | `code` | yes | yes | `administrative_sanction`, `cancellation`, `completion_certificate`, `completion_report`, `final_bill`, `other_payment`, `release`, `revised_order`, `running_bill`, `stop_order`, `technical_sanction`, `utilisation_certificate`, `work_order` |
| `event_on` | Dated | `date` | yes | yes |  |
| `order_reference` | Order number | `plain` |  | yes |  |
| `amount_paise` | Amount (paise) | `paise` |  |  |  |
| `amount_basis_code` | The amount is | `code` |  |  | `cumulative`, `revised_total`, `transaction` |
| `stage_in_record_code` | Stage the record names | `code` |  |  | `cancelled`, `completed`, `not_known`, `sanctioned_only`, `tender_stage`, `work_started`, `work_stopped` |

### `work_place`: Place a work is in

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `work_id` | Work | `ref` | yes | yes | → `work` |
| `place_id` | Place | `ref` | yes | yes | → `state`, `district`, `constituency`, `local_body`, `ward` |

### `field_observation`: Field observation (site check, ward sabha visit)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `visit_kind_code` | Kind of visit | `code` | yes | yes | `ward_sabha_visit`, `work_site_check` |
| `work_id` | Work checked (a site check) | `ref` |  | yes | → `work` |
| `ward_id` | Ward visited (a ward sabha visit) | `ref` |  | yes | → `ward` |
| `observed_on` | Seen on | `date` | yes | yes |  |
| `observation.en` | What was seen (English) | `text` |  |  |  |
| `observation.ml` | What was seen (Malayalam) | `text` |  |  |  |
| `how_known_code` | How it is known | `code` |  |  | `assembly_answer`, `implementing_officer`, `local_body_office`, `official_document`, `other`, `site_visit` |
| `stage_seen_code` | Stage seen | `code` |  |  | `cancelled`, `completed`, `not_known`, `sanctioned_only`, `tender_stage`, `work_started`, `work_stopped` |
| `work_done_pct` | Work done (%) | `number` |  |  |  |
| `amount_spent_stated_paise` | Amount spent, as told (paise) | `paise` |  |  |  |
| `expected_on` | Expected to finish | `date` |  |  |  |

### `affidavit`: Affidavit (Form 26)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `candidacy_id` | Candidacy | `ref` | yes | yes | → `candidacy` |
| `filed_on` | Filed on | `date` |  | yes |  |
| `name_in_affidavit` | Name as written in the affidavit | `plain` |  |  |  |
| `age_at_filing` | Age when filed | `whole` |  |  |  |
| `occupation.en` | Occupation | `text` |  |  |  |
| `highest_education_code` | Highest education | `code` |  |  | `10th`, `12th`, `below_10th`, `diploma`, `doctorate`, `graduate`, `graduate_professional`, `illiterate`, `literate`, `not_given`, `post_graduate` |
| `declared_case_count` | Pending cases declared | `whole` |  |  |  |
| `declared_conviction_count` | Convictions declared | `whole` |  |  |  |

### `affidavit_education`: Education (affidavit)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `affidavit_id` | Affidavit | `ref` | yes | yes | → `affidavit` |
| `qualification.en` | Qualification | `text` | yes |  |  |
| `institution.en` | Institution | `text` |  |  |  |
| `year` | Year | `plain` |  |  |  |

### `affidavit_asset`: Asset (affidavit)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `affidavit_id` | Affidavit | `ref` | yes | yes | → `affidavit` |
| `line_key` | Item number in the affidavit | `plain` | yes | yes |  |
| `owner_code` | Owner | `code` | yes | yes | `dependant_1`, `dependant_2`, `dependant_3`, `huf`, `self`, `spouse` |
| `asset_kind_code` | Movable or immovable | `code` |  |  | `immovable`, `movable` |
| `asset_type_code` | Type | `code` |  |  | `agricultural_land`, `bank_deposits`, `bonds_and_shares`, `buildings`, `cash`, `insurance`, `jewellery`, `loans_given`, `non_agricultural_land`, `other_immovable`, `other_movable`, `vehicles` |
| `amount_paise` | Value (paise) | `paise` |  |  |  |
| `description.en` | Description | `text` |  |  |  |
| `is_subtotal` | A subtotal (left out of the totals) | `bool` |  |  |  |

### `affidavit_liability`: Liability (affidavit)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `affidavit_id` | Affidavit | `ref` | yes | yes | → `affidavit` |
| `line_key` | Item number in the affidavit | `plain` | yes | yes |  |
| `owner_code` | Owner | `code` | yes | yes | `dependant_1`, `dependant_2`, `dependant_3`, `huf`, `self`, `spouse` |
| `liability_type_code` | Type | `code` |  |  | `bank_loans`, `government_dues`, `other`, `other_loans` |
| `amount_paise` | Amount (paise) | `paise` |  |  |  |
| `description.en` | Description | `text` |  |  |  |

### `affidavit_case`: Criminal case (affidavit)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `affidavit_id` | Affidavit | `ref` | yes | yes | → `affidavit` |
| `case_number` | Case number | `plain` | yes | yes |  |
| `court.en` | Court | `text` |  |  |  |
| `police_station.en` | Police station | `text` |  |  |  |
| `sections` | Sections / offence | `plain` |  |  |  |
| `declared_status_code` | Status when declared | `code` |  |  | `acquitted`, `charges_framed`, `convicted`, `discharged`, `other`, `pending` |
| `convicted` | Convicted (as declared) | `bool` |  |  |  |
| `sentence.en` | Sentence (as declared) | `text` |  |  |  |
| `court_status_code` | Status now (court record) | `code` |  |  | `acquitted`, `charges_framed`, `convicted`, `discharged`, `other`, `pending` |
| `status_checked_on` | Checked on | `date` |  |  |  |
| `next_hearing_on` | Next hearing | `date` |  |  |  |
| `judgment_on` | Judgment on | `date` |  |  |  |

### `fund_scheme`: Fund scheme

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `scheme_code` | Code | `plain` | yes | yes |  |
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `short_name.en` | Short name | `text` |  |  |  |
| `fund_group_code` | Fund group | `code` |  |  | `csr`, `finance_commission`, `local_body_plan`, `mla_fund`, `mp_fund`, `other`, `own_revenue`, `special_agency`, `state_budget` |
| `government_level_code` | Government level | `code` |  |  | `district`, `local`, `national`, `state`, `union` |
| `administering_org_id` | Run by | `ref` |  |  | → `organisation` |
| `administering_body_name.en` | Run by (as written, when not on record) | `text` |  |  |  |

### `fund_position`: Fund statement (allocated, sanctioned, released, spent)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `scheme_id` | Fund scheme | `ref` | yes | yes | → `fund_scheme` |
| `recipient_id` | Place it is for | `ref` | yes | yes | → `state`, `district`, `constituency`, `local_body`, `ward` |
| `financial_year_start` | Financial year (its first year) | `year` | yes | yes |  |
| `statement_as_of` | Figures as of | `date` | yes | yes |  |
| `currency_code` | Currency | `code` | yes |  | `INR` |
| `allocated_paise` | Allocated (paise) | `paise` |  |  |  |
| `sanctioned_paise` | Sanctioned (paise) | `paise` |  |  |  |
| `released_paise` | Released (paise) | `paise` |  |  |  |
| `spent_paise` | Spent (paise) | `paise` |  |  |  |

### `loan`: Loan of a local body

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `borrower_local_body_id` | Borrower (local body) | `ref` | yes | yes | → `local_body` |
| `lender_name.en` | Lender | `text` | yes |  |  |
| `lender_org_id` | Lender on record | `ref` |  |  | → `organisation` |
| `agreement_reference` | Agreement number | `plain` |  |  |  |
| `purpose.en` | Purpose | `text` |  |  |  |
| `currency_code` | Currency | `code` | yes |  | `INR` |
| `sanctioned_paise` | Sanctioned (paise) | `paise` |  |  |  |
| `borrowed_paise` | Borrowed (paise) | `paise` |  |  |  |
| `outstanding_paise` | Outstanding (paise) | `paise` |  |  |  |
| `balance_as_of` | Balance as of | `date` |  |  |  |
| `interest_rate_pct` | Interest rate (%) | `number` |  |  |  |
| `start_on` | Started on | `date` |  |  |  |
| `end_on` | Ends on | `date` |  |  |  |
| `last_repayment_year` | Last year of repayment | `year` |  |  |  |

### `source_record`: Source (document or link)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `url` | Link | `url` | yes | yes |  |
| `title.en` | Title (English) | `text` | yes |  |  |
| `title.ml` | Title (Malayalam) | `text` |  |  |  |
| `issuer_name.en` | Published by | `text` | yes |  |  |
| `official_reference` | Official number (G.O., circular) | `plain` |  |  |  |
| `document_on` | Dated | `date` |  |  |  |
| `record_type_code` | Type | `code` |  |  | `affidavit_form_26`, `audit_report`, `budget_document`, `completion_certificate`, `delimitation_order`, `financial_statement`, `form_20`, `gazette`, `government_order`, `manifesto`, `member_list`, `member_profile` … (21 codes) |
| `page_count` | Pages | `whole` |  |  |  |
| `publishable` | May be republished (false: link only) | `bool` |  |  |  |

### `entity_image`: Image (portrait, picture, symbol)

Can be added here: no (uploaded or loaded only).

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `alt.en` | Description (English) | `text` |  |  |  |
| `alt.ml` | Description (Malayalam) | `text` |  |  |  |
| `credit` | Credit | `plain` |  |  |  |
| `licence_code` | Licence | `code` |  |  | `cc0`, `cc_by_4`, `cc_by_sa_4`, `godl_india`, `permission`, `public_domain`, `unknown` |

### `boundary`: Boundary (one sourced version of a place's shape)

Can be added here: no (uploaded or loaded only).

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `version_on` | Version date | `date` |  |  |  |
| `is_provisional` | Provisional | `bool` |  |  |  |

### `council_meeting`: Council meeting

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `local_body_id` | Local body | `ref` | yes | yes | → `local_body` |
| `met_on` | Met on | `date` | yes | yes |  |
| `sitting_number` | Meeting number (as in the minutes) | `plain` |  | yes |  |
| `meeting_kind_code` | Kind of meeting | `code` |  |  | `emergency`, `ordinary`, `special` |
| `summary.en` | Summary (English) | `text` |  |  |  |
| `summary.ml` | Summary (Malayalam) | `text` |  |  |  |

### `council_decision`: Council decision (one item of the minutes)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `meeting_id` | Meeting | `ref` | yes | yes | → `council_meeting` |
| `item_number` | Item number (as in the minutes) | `plain` | yes | yes |  |
| `subject.en` | Subject (English) | `text` |  |  |  |
| `subject.ml` | Subject (Malayalam) | `text` |  |  |  |
| `decision.en` | What was decided (English) | `text` |  |  |  |
| `decision.ml` | What was decided (Malayalam) | `text` |  |  |  |
| `work_id` | Work the minutes name | `ref` |  |  | → `work` |
| `amount_paise` | Amount it names (paise) | `paise` |  |  |  |

### `organisation`: Organisation (department, agency, office, lender)

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `name.en` | Name (English) | `text` | yes |  |  |
| `name.ml` | Name (Malayalam) | `text` |  |  |  |
| `short_name.en` | Short name | `text` |  |  |  |
| `org_kind_code` | Kind | `code` | yes |  | `agency`, `authority`, `company`, `department`, `lender`, `office`, `other` |
| `parent_org_id` | Part of | `ref` |  |  | → `organisation` |
| `government_level_code` | Government level | `code` |  |  | `district`, `local`, `national`, `state` |

### `local_body_district`: District of a local body

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `local_body_id` | Local body | `ref` | yes | yes | → `local_body` |
| `district_id` | District | `ref` | yes | yes | → `district` |
| `from_on` | In this district from | `date` |  |  |  |
| `to_on` | Until | `date` |  |  |  |

### `place_overlap`: Assembly segment of a ward or local body

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `place_id` | Ward or local body | `ref` | yes | yes | → `ward`, `local_body` |
| `assembly_seat_id` | Assembly seat | `ref` | yes | yes | → `constituency` |
| `overlap_kind_code` | Whole or part | `code` |  |  | `part`, `whole` |
| `electors_in_part` | Electors in the part | `whole` |  |  |  |

### `pin_code_ward`: PIN code of a ward

Can be added here: yes.

| Key | Label | Type | Required | Set once | Codes / points to |
|---|---|---|:-:|:-:|---|
| `ward_id` | Ward | `ref` | yes | yes | → `ward` |
| `pin_code` | PIN code | `plain` | yes | yes |  |


## Appendix C: A fetch helper for the console

A small wrapper that keeps the access token in memory, refreshes it once on `401`, shares one refresh between parallel calls, and sends people to the right screen.

```ts
const BASE = "https://pap-api.devwithpranav.in";

let access: string | null = null;              // in memory only
let refreshing: Promise<boolean> | null = null;  // one refresh at a time

type Envelope<T> = {
  schema_version: string; as_of: string; status: number; has_error: boolean;
  data: T | null;
  error: { code: string; message: string; details: any } | null;
  meta: Record<string, any>; links: Record<string, string>;
};

export async function signIn(login: string, password: string) {
  const res = await fetch(`${BASE}/staff/v1/auth/login`, {
    method: "POST",
    credentials: "include",                      // store the refresh cookie
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ login, password }),
  });
  const body: Envelope<any> = await res.json();
  if (body.has_error) throw body.error;
  if (body.data.mfa_required) return { mfaToken: body.data.mfa_token };
  access = body.data.access;
  return { user: body.data.user };               // check user.pending next
}

async function refresh(): Promise<boolean> {
  if (!refreshing) {
    refreshing = fetch(`${BASE}/staff/v1/auth/refresh`, { method: "POST", credentials: "include" })
      .then(r => r.json())
      .then((b: Envelope<any>) => { access = b.has_error ? null : b.data.access; return !b.has_error; })
      .finally(() => { refreshing = null; });
  }
  return refreshing;
}

export async function staff<T>(path: string, init: RequestInit = {}, retried = false): Promise<T> {
  const headers = new Headers(init.headers);
  if (access) headers.set("Authorization", `Bearer ${access}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${BASE}/staff/v1${path}`, { ...init, headers });
  const body: Envelope<T> = await res.json();

  if (res.status === 401 && !retried && await refresh()) {
    return staff<T>(path, init, true);           // retry once with the new token
  }
  if (body.has_error) {
    const code = body.error!.code;
    if (res.status === 401) goToSignIn();
    if (["password_change_required", "mfa_enrolment_required", "mfa_sign_in_required"].includes(code)) {
      goToFirstSignInStep(code);
    }
    throw body.error;                            // show error.message on staff screens
  }
  return body.data as T;
}

// Example: preview, then save, a correction
const id = encodeURIComponent("pap-work:kl/mplads/ws-mp353-2024-2025-145306");
const preview = await staff(`/records/${id}?check=1`, {
  method: "PATCH",
  body: JSON.stringify({ values: { "title.en": "New title" }, reason: "From the sanction order",
                         expected: { "title.en": "<claim_id shown>" } }),
});
const saved = await staff(`/records/${id}`, { method: "PATCH", body: JSON.stringify({ /* same body */ }) });

declare function goToSignIn(): void;
declare function goToFirstSignInStep(code: string): void;
```

## Appendix D: What is not built yet

- **History (`?on=`):** answers `501` wherever it is not supported. Values are always as of today.
- **District data:** the 14 districts are loaded. Only the seats and local bodies on record name theirs, so most districts still have no children.
- **Local body elections:** not loaded yet, so `election_type=local_body` returns no elections.
- **Field observations on dev:** none loaded yet. Observation photos are not served until faces of private individuals are blurred.
- **Government statements** about a place or a manifesto are stored but not shown; only statements about a promise appear (on the promise page).
- **District role scopes** are stored but not enforced per record.
- **Search:** no paging (`limit` only) and no search inside documents.
- **Text messages:** phone verification is built, but no provider is chosen, so it cannot be switched on yet.
- **Files with a right of reply:** a link only. Uploads from the public wait for virus scanning.
- **OpenAPI file of the staff API:** `GET /api/v1/schema` covers the public API only.
- **Portrait licence and credit:** portraits are stored with licence `unknown` and are not marked publishable. The dev server shows them (an owner decision for dev); production waits for the photo permission decision.
- **`updated_at` format:** sent as `"YYYY-MM-DD HH:MM:SS.ffffff+00:00"` (UTC, with a space before the time). Replace the space with `T` before parsing in older browsers.
- **Bulk data releases:** the builder and the list are ready; the first release waits for the owner's choice of licence.
- **Names of contributors** wait for a decision on consent.
