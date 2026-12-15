# PAP dev API release v1.2: page endpoints and sheet upload

**Release date:** 15 Dec 2026 · **Branch:** `feat/page-endpoints` · **API version:** `/api/v1/` (`schema_version` stays `1.0.0`)
**Base URL (dev):** `https://pap-api.devwithpranav.in/api/v1`

This release adds the read endpoints behind the MVP screens in Figma that had no data source yet:
the full declaration (affidavit) page, manifestos, the promise and work detail pages, field
observations, district pages and coverage states. It also adds a staff endpoint that loads the
filled **PAP xl sheet template v2** into the database.

It builds on [`pap-v1.md`](pap-v1.md) (the full v1 reference: answer shape, facts, paging, errors,
every older endpoint). Read section 2 and 3 there first if you have not used the API before. This
document only describes what is **new or changed**, in full.

> **When can I call it?** These endpoints go live on the dev server after this branch is merged
> and deployed, and after the database manager applies alter `0017_page_read_grants.sql`. Until
> then the dev server answers `404` for the new paths and leaves the new fields out.

---

## Contents

1. [Change log](#1-change-log)
2. [Before you start: rules every screen needs](#2-before-you-start-rules-every-screen-needs)
3. [Which screen calls what](#3-which-screen-calls-what)
4. [New: declarations (affidavits)](#4-new-declarations-affidavits)
5. [New: manifestos](#5-new-manifestos)
6. [New: field observations](#6-new-field-observations)
7. [Changed: person page](#7-changed-person-page)
8. [Changed: promises](#8-changed-promises)
9. [Changed: work page](#9-changed-work-page)
10. [Changed: places (districts, heads, coverage, ward sabha visits)](#10-changed-places)
11. [New: staff upload of the v2 sheet](#11-new-staff-upload-of-the-v2-sheet)
12. [Code lists](#12-code-lists)
13. [TypeScript types](#13-typescript-types)
14. [Known gaps](#14-known-gaps)

### About the examples

Every example is a **real answer** from this branch, produced by loading the backend's test copy
of the v2 sheet (fake names, `example.org` links). The test sheet dates its records in **2031**,
so the answers were read as of 1 Jan 2032: that is why `as_of` is `2032-01-01` and dates are in
2031. The upload answers (section 11) were made on the real date, so their `as_of` is `2026-12-15`. Long lists are cut to their first item or two. IDs (`claim_id`, `pap-person:...`) are
generated and will differ on the dev server.

---

## 1. Change log

### v1.2 (15 Dec 2026)

Nothing was removed or renamed. Every change adds an endpoint or a field, so existing screens keep
working. Fields that are new on old endpoints may be absent from answers cached before the
release: treat a missing field like `null`.

**New endpoints**

| Method and path | For |
|---|---|
| `GET /affidavits?person={id}` | The declarations a person filed (summary cards) |
| `GET /affidavits/{id}` | The full declaration page: education, assets, liabilities, criminal cases |
| `GET /manifestos` | Manifestos, filter by issuer, election or place |
| `GET /manifestos/{id}` | One manifesto with its promise counts by status and topic |
| `GET /observations` | Site checks of works and ward sabha visits |
| `POST /staff/v1/collection-uploads` | Staff only: load a filled v2 sheet (not part of the public API) |

**New fields on existing endpoints**

| Endpoint | New fields |
|---|---|
| `GET /people/{id}` | `declaration`, `links`, `sources`; `affidavits` is now filled |
| `GET /people`, `GET /people/{id}` `offices[]`, party office holders | `committee` on every office |
| `GET /promises` (each item) | `progress` |
| `GET /promises/{id}` | `progress`, `timeline`, `government_statements`, `places`, `manifesto`, `manifesto_page`, `department`, `due_on`, `updated_at`, `check` |
| `GET /works/{id}` | `promises`, `site_checks`, `location_description`, `sources`, `updated_at`, `check`; `paper_trail[].source_card` |
| `GET /places` | `?within=` filter, `?type=district`, `head` on every item |
| `GET /places/{id}` | `district`, `ward_sabha_visits`, `coverage`, `summary.assembly_seat_count`; district pages |

**Behaviour fixes (same fields, better values)**

- **Promise status now counts evidence loaded from the v2 sheet.** Before, the status rule read a
  field the v2 loader does not write, so linked progress reports, orders and cancellations were
  ignored and promises stayed "No official record yet".
- **Quantified promises** ("Build 500 homes") now stay `in_progress` until the documents reach the
  number, and become `completed` when they do. See [8.1](#81-how-progress-is-worked-out).
- **Work paper trail `stage`** is now filled from the v2 sheet's "stage in record" column.
- **Person `coverage.affidavits`** is now `available` when an affidavit is loaded (it was always
  `not_added_yet`).

### Earlier

See the [version history in `pap-v1.md`](pap-v1.md#20-version-history) and the frontend notes
`api-filters-frontend.md`, `api-funds-frontend.md` and `api-search-frontend.md`.

---

## 2. Before you start: rules every screen needs

### 2.1 Facts

A value that comes from a document is a **fact** object, never a bare value:

```json
{
  "claim_id": "01a27ae7-9407-7296-b643-fd41b33d308c",
  "source": "11f1b85aeee2",
  "source_url": "https://example.org/pap-test/affidavit.pdf",
  "value": "2031-03-20",
  "verified": false,
  "verified_by": null
}
```

| Field | Meaning |
|---|---|
| `value` | The value. Text is a language map (`{"en": "...", "ml": "..."}`). |
| `claim_id` | The stored claim (who said this, when, from which document). |
| `verified` | `false` = show the **"?"** next to the value. `true` once a checker verified it. |
| `verified_by` | `null`, or who confirmed it (`"platform"`). Never a person's name. |
| `source` | Short ID (12 characters) of the source document: link it to `/source/{source}`. |
| `source_url` | The document's own link, or `null` when it may not be linked (restricted source). |

A fact field is `null` when the value is not recorded. Show the designed empty text, never `0`
or an empty string.

### 2.2 Source cards

New in this release: wherever a page lists documents ("Evidence", "Sources", the paper trail), each
document is a **source card**:

```json
{
  "document_on": "2031-05-05",
  "id": "11f1b85aeee2",
  "issued_by": {
    "en": "Test Office"
  },
  "official_reference": null,
  "source_url": "https://example.org/pap-test/affidavit.pdf",
  "title": {
    "en": "Affidavit, Test Candidate One"
  },
  "type": "affidavit_form_26"
}
```

| Field | Meaning |
|---|---|
| `id` | The source's short ID. Page: `/source/{id}`; API: `GET /records/{id}`. |
| `type` | The kind of document (code), e.g. `sanction_order`, `affidavit_form_26`, `manifesto`, `portal_report`, `press_release`, `form_20`, `member_list`, `other`. |
| `title` | Language map. |
| `issued_by` | Language map, or `null`. |
| `official_reference` | The document's own number ("KWA/ALV/WO/2026/88"), or `null`. |
| `document_on` | Date on the document (`YYYY-MM-DD`), or `null`. |
| `source_url` | The original link, or `null`. |

Restricted (link-only) sources are never shown: a card for one is left out of the list, and a
single `source` field is `null`.

### 2.3 IDs in paths must be URL-encoded

Many IDs contain `/`, `:`, `#` and `@`. Encode the **whole ID** with `encodeURIComponent` before
putting it in a path:

```ts
const id = "pap-promise:eci/kl/2031-04/ac-general#pap-party:in/tpa@en#1";
fetch(`${BASE}/promises/${encodeURIComponent(id)}`);
// -> /promises/pap-promise%3Aeci%2Fkl%2F2031-04%2Fac-general%23pap-party%3Ain%2Ftpa%40en%231
```

`#` is the one that breaks silently: unencoded, the browser drops everything after it and you get
a `404` for a different ID. Place IDs (`ocd-division/...`) and person IDs work unencoded, but
encoding them is also fine.

### 2.4 Money is in paise

Every `*_paise` field is an integer number of **paise** (1 rupee = 100 paise). Divide by 100 and
format with Indian grouping (lakh, crore): `255000000` paise = ₹25,50,000 = ₹25.5 lakh.

### 2.5 Display rules (from the project rules; please do not bend them)

- **Status labels:** `no_record` is shown as **"No official record yet"**, never "Not started".
  Statuses come from the API; never work one out in the browser.
- **Criminal cases:** show only what the affidavit declares, and always show the sentence
  **"A pending case is not a conviction."** next to any pending case.
- **Government statements** ("300 homes handed over") are shown **beside** the documented status,
  labelled as the government's statement. Never merge them into the status or the progress bar.
- **Field observations** (site checks, ward sabha visits) are shown **beside** the official
  record, labelled as an observation. They never replace an official figure.
- **Same template for every party:** lists of parties, fronts and issuers come alphabetical from
  the API. Keep that order; no ranking, scores or adjectives.
- **Never show** phone numbers, emails, home addresses or dates of birth, even if a link leads to
  them. The API does not send them.
- Every page shows its sources, its as-of date (`as_of`) and the check state (`check`).

### 2.6 Codes and labels

Codes (`"pending"`, `"bank_loans"`, `"work_started"`) are stable. The site owns the English and
Malayalam label for each code. Section [12](#12-code-lists) lists every code these endpoints can
send. Where the API also sends a `label` (topics), it may be `null`: fall back to your own label.

---

## 3. Which screen calls what

| Screen (Figma) | Calls |
|---|---|
| Person page, header and profile card | `GET /people/{id}` (`declaration`, `links`, `offices`, `coverage`) |
| Person page, "Full declaration" | `GET /affidavits/{id}` (the ID from `declaration.id`) |
| Person page, "All declarations" | `GET /affidavits?person={id}` or `affidavits` on the person page |
| Person page, Sources tab | `sources` on `GET /people/{id}` |
| Party page, manifestos | `GET /manifestos?issuer={party id}` |
| Manifesto page | `GET /manifestos/{id}` + `GET /promises?manifesto={id}` |
| Place page, promises section | `GET /manifestos?place={place id}` + `GET /promises?place={place id}` |
| Promise page | `GET /promises/{id}` |
| Work page | `GET /works/{id}` |
| Ward page, ward sabha | `ward_sabha_visits` on `GET /places/{id}`; "see all": `GET /observations?place={id}&kind=ward_sabha_visit` |
| Constituency and local body list cards | `GET /places?...` (`head` on each card) |
| District page | `GET /places/{district id}` + `GET /places?parent={district id}` |
| Any empty state ("Requested by RTI", "Not added yet") | `coverage` on `GET /places/{id}` |

---

## 4. New: declarations (affidavits)

A declaration is the candidate's sworn affidavit (ECI Form 26) for one election. Everything in it
is **as declared** by the candidate; the API never adds to it.

### 4.1 `GET /affidavits?person={person id}`

The affidavits a person filed, newest filing first. Not paged (a person has a handful).

| Param | Required | Example | Meaning |
|---|---|---|---|
| `person` | yes | `pap-person:01a27ae7-...` | The person. |
| `lang` | no | `ml` | Language of the answer (`en` default). |

**Each item**

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Affidavit ID. Contains `#` and `@`: encode it (2.3). |
| `election` | `{id, name, year}` | The election it was filed for. |
| `seat` | `{id, name, number, type}` | The seat contested (`type`: `ac`, `pc` or a ward). |
| `filed_on` | fact (date) | Date of filing. |
| `age` | fact (number) | Age at filing, as declared. |
| `occupation` | fact (language map) or `null` | As declared. |
| `highest_education` | fact (code) or `null` | Code from the `education` list (12). |
| `declared_case_count` | fact (number) or `null` | Pending criminal cases, as declared. |
| `declared_conviction_count` | fact (number) or `null` | Convictions, as declared. |
| `totals` | object | Worked out from the asset and liability lines (below). |

`totals` (integers in paise, or `null` when no line of that kind was loaded):

| Field | Meaning |
|---|---|
| `movable_paise` | Sum of movable asset lines. |
| `immovable_paise` | Sum of immovable asset lines. |
| `assets_paise` | Movable + immovable. |
| `liabilities_paise` | Sum of liability lines. |

Subtotal lines (`is_subtotal: true`, e.g. the affidavit's own "total movable" row) are **not**
counted again. Totals are worked out when asked; nobody types them.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/affidavits?person=pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996"
```

Response `200`:

```json
{
  "as_of": "2032-01-01",
  "data": [
    {
      "age": {
        "claim_id": "01a27ae7-9408-7b20-a295-24418ea99428",
        "source": "11f1b85aeee2",
        "source_url": "https://example.org/pap-test/affidavit.pdf",
        "value": 51,
        "verified": false,
        "verified_by": null
      },
      "declared_case_count": {
        "claim_id": "01a27ae7-940b-7924-8dcd-60094d40c821",
        "source": "11f1b85aeee2",
        "source_url": "https://example.org/pap-test/affidavit.pdf",
        "value": 0,
        "verified": false,
        "verified_by": null
      },
      "declared_conviction_count": null,
      "election": {
        "id": "pap-election:eci/kl/2031-04/ac-general",
        "name": {
          "en": "Test Assembly 2031"
        },
        "year": 2031
      },
      "filed_on": {
        "claim_id": "01a27ae7-9407-7296-b643-fd41b33d308c",
        "source": "11f1b85aeee2",
        "source_url": "https://example.org/pap-test/affidavit.pdf",
        "value": "2031-03-20",
        "verified": false,
        "verified_by": null
      },
      "highest_education": {
        "claim_id": "01a27ae7-9409-7eed-9554-b8b01b281de5",
        "source": "11f1b85aeee2",
        "source_url": "https://example.org/pap-test/affidavit.pdf",
        "value": "graduate",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20",
      "occupation": null,
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Testac",
          "ml": "ടെസ്റ്റ്"
        },
        "number": 77,
        "type": "ac"
      },
      "totals": {
        "assets_paise": 255000000,
        "immovable_paise": 250000000,
        "liabilities_paise": 12000000,
        "movable_paise": 5000000
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/affidavits?person=pap-person%3A01a27ae7-937e-76d6-a7f9-57cf68c3c996"
  },
  "meta": {
    "lang": "en",
    "total": 1
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

**Errors:** `400` when `person` is missing; `404` when the person is not known.

```json
{
  "as_of": "2032-01-01",
  "data": null,
  "error": {
    "code": "bad_request",
    "details": null,
    "message": "person is required (a pap-person: ID)"
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/affidavits"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 400
}
```

### 4.2 `GET /affidavits/{id}`

The full declaration page. `{id}` is an affidavit ID, URL-encoded.

Everything from 4.1, plus:

| Field | Type | Meaning |
|---|---|---|
| `person` | `{id, name, slug, photo}` | Who filed it. |
| `party` | fact or `null` | The party they stood for, from the result: value `{id, short_name}`, or `{id: null, independent: true}` for an independent. `null` when no result links the affidavit. |
| `name_in_affidavit` | fact (string) | The name exactly as written in the affidavit. |
| `education` | list | Each: `id`, `qualification` (fact, language map), `institution` (fact, language map), `year` (fact, string). |
| `assets` | list | Each: `id`, `kind` (`movable`/`immovable`), `type` (code), `owner` (code), `amount_paise` (fact), `description` (fact or `null`), `is_subtotal` (bool). |
| `liabilities` | list | Each: `id`, `type` (code), `owner` (code), `amount_paise` (fact), `description` (fact or `null`). |
| `cases` | list | Criminal cases **as declared**. See below. |
| `source` | source card or `null` | The affidavit document. |
| `updated_at` | string | When the record last changed. |
| `check` | object | `verified_fact_count`, `unverified_fact_count`, `checker_count`, `last_checked_at`. |

**Each case**

| Field | Type | Meaning |
|---|---|---|
| `case_number` | fact | As declared ("CC 12/2029"). |
| `court` | fact (language map) | |
| `police_station` | fact (language map) or `null` | |
| `sections` | fact (string) | Acts and sections, as declared. |
| `declared_status` | fact (code) | `case_status` list: what the **affidavit** says. |
| `convicted` | fact (bool) | As declared. |
| `sentence` | fact (language map) or `null` | |
| `court_check` | object or `null` | A later check of the court's own record, kept **beside** the declared status, never instead of it: `status` (fact, `case_status` code), `checked_on`, `next_hearing_on`, `judgment_on` (dates or `null`). |

UI notes:
- Show `declared_status` as the case's status. If `court_check` is present, show it as a separate
  line ("Court record, checked 1 Jun 2031: pending, next hearing 1 Jul 2031").
- Always show "A pending case is not a conviction." with pending cases.
- Owner codes: `self`, `spouse`, `huf` (Hindu Undivided Family), `dependant_1..3`. Group the asset
  table by owner as the affidavit does.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/affidavits/pap-affidavit%3Aeci%2Fkl%2F2031-04%2Fac-general%23ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fac%3A77%23pap-person%3A01a27ae7-937e-76d6-a7f9-57cf68c3c996%402031-03-20"
```

Response `200`:

```json
{
  "as_of": "2032-01-01",
  "data": {
    "age": {
      "claim_id": "01a27ae7-9408-7b20-a295-24418ea99428",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": 51,
      "verified": false,
      "verified_by": null
    },
    "assets": [
      {
        "amount_paise": {
          "claim_id": "01a27ae7-9419-748c-bced-66d916296939",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": 5000000,
          "verified": false,
          "verified_by": null
        },
        "description": null,
        "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20#asset:7a-i:self",
        "is_subtotal": false,
        "kind": "movable",
        "owner": "self",
        "type": "cash"
      },
      {
        "amount_paise": {
          "claim_id": "01a27ae7-942b-72fa-8300-be2600a04196",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": 5000000,
          "verified": false,
          "verified_by": null
        },
        "description": null,
        "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20#asset:7a-total:self",
        "is_subtotal": true,
        "kind": "movable",
        "owner": "self",
        "type": "other_movable"
      },
      {
        "amount_paise": {
          "claim_id": "01a27ae7-9421-7e5d-b283-41a4d4edcc1b",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": 250000000,
          "verified": false,
          "verified_by": null
        },
        "description": null,
        "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20#asset:7b-iii:spouse",
        "is_subtotal": false,
        "kind": "immovable",
        "owner": "spouse",
        "type": "buildings"
      }
    ],
    "cases": [
      {
        "case_number": {
          "claim_id": "01a27ae7-9436-7e04-beb6-b088d376f901",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": "CC 12/2029",
          "verified": false,
          "verified_by": null
        },
        "convicted": {
          "claim_id": "01a27ae7-943b-7e10-9d67-96ffe42172b9",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": false,
          "verified": false,
          "verified_by": null
        },
        "court": {
          "claim_id": "01a27ae7-9437-798a-9adf-d22fc0cd8176",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": {
            "en": "Test Magistrate Court"
          },
          "verified": false,
          "verified_by": null
        },
        "court_check": {
          "checked_on": "2031-06-01",
          "judgment_on": null,
          "next_hearing_on": "2031-07-01",
          "status": {
            "claim_id": "01a27ae7-943d-7555-ba7a-7fa18ecf3f71",
            "source": "b58bef177b2c",
            "source_url": "https://example.org/pap-test/visit.pdf",
            "value": "pending",
            "verified": false,
            "verified_by": null
          }
        },
        "declared_status": {
          "claim_id": "01a27ae7-943a-743d-a1b6-fb2f178637b9",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": "pending",
          "verified": false,
          "verified_by": null
        },
        "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20#case:cc-12-2029",
        "police_station": null,
        "sections": {
          "claim_id": "01a27ae7-9438-7af8-8e44-8992a594c9aa",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": "IPC 143",
          "verified": false,
          "verified_by": null
        },
        "sentence": null
      }
    ],
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 5,
      "verified_fact_count": 0
    },
    "declared_case_count": {
      "claim_id": "01a27ae7-940b-7924-8dcd-60094d40c821",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": 0,
      "verified": false,
      "verified_by": null
    },
    "declared_conviction_count": null,
    "education": [
      {
        "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20#education:2315128f89f5",
        "institution": {
          "claim_id": "01a27ae7-9410-7ace-8a55-9772f15b7ba5",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": {
            "en": "Test University"
          },
          "verified": false,
          "verified_by": null
        },
        "qualification": {
          "claim_id": "01a27ae7-940f-79bb-9cf0-775903447558",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": {
            "en": "BA Economics"
          },
          "verified": false,
          "verified_by": null
        },
        "year": {
          "claim_id": "01a27ae7-9411-7a02-a869-08f93788c68a",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": "1995",
          "verified": false,
          "verified_by": null
        }
      }
    ],
    "election": {
      "id": "pap-election:eci/kl/2031-04/ac-general",
      "name": {
        "en": "Test Assembly 2031"
      },
      "year": 2031
    },
    "filed_on": {
      "claim_id": "01a27ae7-9407-7296-b643-fd41b33d308c",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": "2031-03-20",
      "verified": false,
      "verified_by": null
    },
    "highest_education": {
      "claim_id": "01a27ae7-9409-7eed-9554-b8b01b281de5",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": "graduate",
      "verified": false,
      "verified_by": null
    },
    "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20",
    "liabilities": [
      {
        "amount_paise": {
          "claim_id": "01a27ae7-9432-779e-9d87-cdaa9de2b6d6",
          "source": "11f1b85aeee2",
          "source_url": "https://example.org/pap-test/affidavit.pdf",
          "value": 12000000,
          "verified": false,
          "verified_by": null
        },
        "description": null,
        "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20#liability:8-i:self",
        "owner": "self",
        "type": "bank_loans"
      }
    ],
    "name_in_affidavit": {
      "claim_id": "01a27ae7-9405-7879-9eef-5b0c378f194f",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": "Test Candidate One",
      "verified": false,
      "verified_by": null
    },
    "occupation": null,
    "party": {
      "claim_id": "01a27ae7-9383-7de1-abfa-78c968d3660d",
      "source": "b5dc79124708",
      "source_url": "https://example.org/pap-test/form20.pdf",
      "value": {
        "id": "pap-party:in/tpa",
        "short_name": {
          "en": "TPA"
        }
      },
      "verified": false,
      "verified_by": null
    },
    "person": {
      "id": "pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996",
      "name": {
        "en": "Test Candidate One",
        "ml": "ടെസ്റ്റ് ഒന്ന്"
      },
      "photo": null,
      "slug": "test-candidate-one"
    },
    "seat": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Testac",
        "ml": "ടെസ്റ്റ്"
      },
      "number": 77,
      "type": "ac"
    },
    "source": {
      "document_on": "2031-05-05",
      "id": "11f1b85aeee2",
      "issued_by": {
        "en": "Test Office"
      },
      "official_reference": null,
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "title": {
        "en": "Affidavit, Test Candidate One"
      },
      "type": "affidavit_form_26"
    },
    "totals": {
      "assets_paise": 255000000,
      "immovable_paise": 250000000,
      "liabilities_paise": 12000000,
      "movable_paise": 5000000
    },
    "updated_at": "2026-12-15 18:12:05.627616+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/affidavits/pap-affidavit:eci/kl/2031-04/ac-general%23ocd-division/country:in/state:kl/delimitation:2008/ac:77%23pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

**Errors:** `404` (`not_found`) for an unknown ID.

---

## 5. New: manifestos

### 5.1 `GET /manifestos`

Published manifestos, **issuers in alphabetical order** (never ranked), then newest election
first. Paged (`limit`, `offset`, like every list).

| Param | Required | Example | Meaning |
|---|---|---|---|
| `issuer` | no | `pap-party:in/tpa` | A party, front or person ID. |
| `election` | no | `pap-election:eci/kl/2031-04/ac-general` | One election. |
| `place` | no | `ocd-division/country:in/state:kl/delimitation:2008/ac:77` | Manifestos written for that place (local manifestos) **or** with at least one promise that applies to it or a place inside it. |
| `limit`, `offset`, `lang` | no | | As everywhere. |

**Each item**

| Field | Type | Meaning |
|---|---|---|
| `id` | string | Manifesto ID (contains `#` and `@`: encode it). |
| `title` | fact (language map) or `null` | |
| `issuer` | `{id, name, kind}` | `kind`: `party`, `front` or `person` (a candidate's own manifesto). `name` is the short name for parties ("TPA"). |
| `election` | `{id, name, year}` | |
| `scope` | `{id, name, type}` or `null` | The local body or ward a local manifesto is for; `null` for a whole-state manifesto. |
| `issued_on` | fact (date) or `null` | |
| `language` | fact (BCP 47 code) | Language of this edition (`en`, `ml`, ...). Each language edition is its own manifesto. |
| `page_count` | fact (number) or `null` | |
| `promise_count` | number | Promises loaded from it. |
| `status_counts` | `{status: count}` | Promises per computed status. Statuses with no promise are left out: treat a missing key as 0. |
| `source` | source card or `null` | The manifesto document. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/manifestos?place=ocd-division/country:in/state:kl/delimitation:2008/ac:77"
```

Response `200`:

```json
{
  "as_of": "2032-01-01",
  "data": [
    {
      "election": {
        "id": "pap-election:eci/kl/2031-04/ac-general",
        "name": {
          "en": "Test Assembly 2031"
        },
        "year": 2031
      },
      "id": "pap-manifesto:eci/kl/2031-04/ac-general#pap-party:in/tpa@en",
      "issued_on": {
        "claim_id": "01a27ae7-9480-7143-a0ec-fb704e7e62d9",
        "source": "2c76199e334e",
        "source_url": "https://example.org/pap-test/manifesto.pdf",
        "value": "2031-03-01",
        "verified": false,
        "verified_by": null
      },
      "issuer": {
        "id": "pap-party:in/tpa",
        "kind": "party",
        "name": {
          "en": "TPA"
        }
      },
      "language": {
        "claim_id": "01a27ae7-9482-79cf-b502-8a468310a19d",
        "source": "2c76199e334e",
        "source_url": "https://example.org/pap-test/manifesto.pdf",
        "value": "en",
        "verified": false,
        "verified_by": null
      },
      "page_count": {
        "claim_id": "01a27ae7-9483-7885-a4e0-65ae4e349587",
        "source": "2c76199e334e",
        "source_url": "https://example.org/pap-test/manifesto.pdf",
        "value": 10,
        "verified": false,
        "verified_by": null
      },
      "promise_count": 2,
      "scope": null,
      "source": {
        "document_on": "2031-05-05",
        "id": "2c76199e334e",
        "issued_by": {
          "en": "Test Office"
        },
        "official_reference": null,
        "source_url": "https://example.org/pap-test/manifesto.pdf",
        "title": {
          "en": "Test Party Alpha manifesto"
        },
        "type": "manifesto"
      },
      "status_counts": {
        "in_progress": 1,
        "no_record": 1
      },
      "title": {
        "claim_id": "01a27ae7-947f-7912-accd-2736f0c03f4f",
        "source": "2c76199e334e",
        "source_url": "https://example.org/pap-test/manifesto.pdf",
        "value": {
          "en": "Test Party Alpha manifesto 2031"
        },
        "verified": false,
        "verified_by": null
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/manifestos?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fdelimitation%3A2008%2Fac%3A77"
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

**Errors:** `404` when `place` is not a known place.

### 5.2 `GET /manifestos/{id}`

Everything from 5.1, plus:

| Field | Type | Meaning |
|---|---|---|
| `how_obtained` | fact (code) | `manifesto_how` list: `online`, `printed_copy`, `party_office`, `candidate`, `rti`, `other`. |
| `topics` | list of `{code, label, count}` | Promises per topic, topics alphabetical, promises without a topic last (`code: null`). `label` may be `null`: use your own. |
| `updated_at`, `check` | | As on other record pages. |

The promises themselves are listed by `GET /promises?manifesto={id}` (paged, with
`meta.status_counts` for the filter tabs).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/manifestos/pap-manifesto%3Aeci%2Fkl%2F2031-04%2Fac-general%23pap-party%3Ain%2Ftpa%40en"
```

Response `200` (only `data` shown; the envelope is as above):

```json
{
  "check": {
    "checker_count": 0,
    "last_checked_at": null,
    "unverified_fact_count": 5,
    "verified_fact_count": 0
  },
  "election": {
    "id": "pap-election:eci/kl/2031-04/ac-general",
    "name": {
      "en": "Test Assembly 2031"
    },
    "year": 2031
  },
  "how_obtained": {
    "claim_id": "01a27ae7-9485-7031-b28c-75cc5764b469",
    "source": "2c76199e334e",
    "source_url": "https://example.org/pap-test/manifesto.pdf",
    "value": "online",
    "verified": false,
    "verified_by": null
  },
  "id": "pap-manifesto:eci/kl/2031-04/ac-general#pap-party:in/tpa@en",
  "issued_on": {
    "claim_id": "01a27ae7-9480-7143-a0ec-fb704e7e62d9",
    "source": "2c76199e334e",
    "source_url": "https://example.org/pap-test/manifesto.pdf",
    "value": "2031-03-01",
    "verified": false,
    "verified_by": null
  },
  "issuer": {
    "id": "pap-party:in/tpa",
    "kind": "party",
    "name": {
      "en": "TPA"
    }
  },
  "language": {
    "claim_id": "01a27ae7-9482-79cf-b502-8a468310a19d",
    "source": "2c76199e334e",
    "source_url": "https://example.org/pap-test/manifesto.pdf",
    "value": "en",
    "verified": false,
    "verified_by": null
  },
  "page_count": {
    "claim_id": "01a27ae7-9483-7885-a4e0-65ae4e349587",
    "source": "2c76199e334e",
    "source_url": "https://example.org/pap-test/manifesto.pdf",
    "value": 10,
    "verified": false,
    "verified_by": null
  },
  "promise_count": 2,
  "scope": null,
  "source": {
    "document_on": "2031-05-05",
    "id": "2c76199e334e",
    "issued_by": {
      "en": "Test Office"
    },
    "official_reference": null,
    "source_url": "https://example.org/pap-test/manifesto.pdf",
    "title": {
      "en": "Test Party Alpha manifesto"
    },
    "type": "manifesto"
  },
  "status_counts": {
    "in_progress": 1,
    "no_record": 1
  },
  "title": {
    "claim_id": "01a27ae7-947f-7912-accd-2736f0c03f4f",
    "source": "2c76199e334e",
    "source_url": "https://example.org/pap-test/manifesto.pdf",
    "value": {
      "en": "Test Party Alpha manifesto 2031"
    },
    "verified": false,
    "verified_by": null
  },
  "topics": [
    {
      "code": "environment",
      "count": 1,
      "label": null
    },
    {
      "code": "housing",
      "count": 1,
      "label": null
    }
  ],
  "updated_at": "2026-12-15 18:12:05.627616+00:00"
}
```

**Errors:** `404` for an unknown ID (or one whose fields all cite a restricted source).

---

## 6. New: field observations

What our team or a contributor saw: a **site check** of a work, or a **ward sabha visit**. Every
observation carries `"source_kind": "our_observation"` so the UI can label it. An observation is
shown beside the official record and never replaces an official figure.

### 6.1 `GET /observations`

Newest first. Paged. One of `work` or `place` is required.

| Param | Required | Example | Meaning |
|---|---|---|---|
| `work` | one of | `pap-work:kl/test_sdf/tst-1-2025` | Site checks of one work. |
| `place` | one of | `ocd-division/country:in/state:kl/mty:999001` | Observations in that place: ward sabha visits in its wards, and site checks of works located in it. |
| `kind` | no | `ward_sabha_visit` | `work_site_check` or `ward_sabha_visit`. |

**Each item**

| Field | Type | Meaning |
|---|---|---|
| `id` | string | |
| `kind` | string | `work_site_check` or `ward_sabha_visit`. |
| `source_kind` | string | Always `our_observation`. |
| `observed_on` | fact (date) | |
| `how_known` | fact (code) | `how_known` list: `site_visit`, `official_document`, `local_body_office`, `implementing_officer`, `assembly_answer`, `other`. |
| `observation` | fact (language map) | What was seen or discussed. |
| `stage_seen` | fact (code) or `null` | Site checks: `stage` list (`work_started`, `completed`, ...). |
| `work_done_pct` | fact (number) or `null` | Site checks: share of the work seen done, 0 to 100. |
| `amount_spent_stated_paise` | fact or `null` | Site checks: amount someone at the site said was spent. Never show it as the official spend. |
| `expected_on` | fact (date) or `null` | Site checks: completion date someone stated. |
| `work` | `{id, title}` or `null` | The work checked. |
| `ward` | `{id, name}` or `null` | The ward visited. |
| `sources` | list of source cards | The visit notes or documents. |

Photos taken on visits are **not** served yet (faces of private individuals must be blurred first).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/observations?place=ocd-division/country:in/state:kl/mty:999001"
```

Response `200`:

```json
{
  "as_of": "2032-01-01",
  "data": [
    {
      "amount_spent_stated_paise": null,
      "expected_on": null,
      "how_known": {
        "claim_id": "01a27ae7-9463-7947-b200-a02d9cd337f4",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "site_visit",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-observation:pap-work:kl/test_sdf/tst-1-2025#2026-02-01#1a5f468b",
      "kind": "work_site_check",
      "observation": {
        "claim_id": "01a27ae7-9467-7874-8699-77faacead06f",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": {
          "en": "Road base laid on half the length"
        },
        "verified": false,
        "verified_by": null
      },
      "observed_on": {
        "claim_id": "01a27ae7-9461-7a8a-bca0-2df7ee53cca8",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "2026-02-01",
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
      "stage_seen": {
        "claim_id": "01a27ae7-9464-75a1-ae3a-d1d6d7d87d14",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "work_started",
        "verified": false,
        "verified_by": null
      },
      "ward": null,
      "work": {
        "id": "pap-work:kl/test_sdf/tst-1-2025",
        "title": {
          "en": "Test road to the market"
        }
      },
      "work_done_pct": {
        "claim_id": "01a27ae7-9466-76fd-ab57-1f5eab95fc2c",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": 40,
        "verified": false,
        "verified_by": null
      }
    },
    {
      "amount_spent_stated_paise": null,
      "expected_on": null,
      "how_known": {
        "claim_id": "01a27ae7-946e-7028-98f7-fb6194f8dca0",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "site_visit",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-observation:ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3#2026-01-20#8a78fdda",
      "kind": "ward_sabha_visit",
      "observation": {
        "claim_id": "01a27ae7-946f-7ddc-b408-20a3bb9bb5c2",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": {
          "en": "Ward sabha held; drinking water discussed"
        },
        "verified": false,
        "verified_by": null
      },
      "observed_on": {
        "claim_id": "01a27ae7-946d-7917-ae96-9989e5a4008a",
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
    "self": "/api/v1/observations?place=ocd-division%2Fcountry%3Ain%2Fstate%3Akl%2Fmty%3A999001"
  },
  "meta": {
    "lang": "en",
    "limit": 50,
    "offset": 0,
    "total": 2
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

**Errors:** `400` without `work` or `place`, or with an unknown `kind`; `404` for an unknown work
or place.

```json
{
  "as_of": "2032-01-01",
  "data": null,
  "error": {
    "code": "bad_request",
    "details": null,
    "message": "work or place is required"
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/observations"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 400
}
```

---

## 7. Changed: person page

### 7.1 `GET /people/{id}`: new fields

| Field | Type | Meaning |
|---|---|---|
| `declaration` | object or `null` | The **latest** affidavit as a summary card: same shape as one item of `GET /affidavits` (4.1). `null` until an affidavit is loaded: show the coverage empty state. |
| `affidavits` | list | All affidavits, newest first (same item shape). Was always empty before. |
| `links` | list of `{kind, url}` | Public profile pages. `kind`: `link_type` list (`official_profile_page`, `official_website`, `wikipedia`, `facebook`, `instagram`, `x`). `url` is a fact; only `http`/`https` links are sent. |
| `sources` | list of source cards | Every document behind the page (record, offices, candidacies, affidavits, links), newest first. Use it for the **Sources** tab. |
| `offices[].committee` | string or `null` | For a standing committee post (`role` `standing_committee_chairperson` or `standing_committee_member`): the committee code (`works`, `finance`, `development`, `welfare`, `health_education`, `other`). `null` for every other office. |

`coverage.affidavits` is now `available` when the person has an affidavit.

The same `committee` field also appears on office items in `GET /people` and on a party's office
holders.

Example: the new fields of a person with an affidavit (other fields as before):

```json
{
  "id": "pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996",
  "declaration": {
    "age": {
      "claim_id": "01a27ae7-9408-7b20-a295-24418ea99428",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": 51,
      "verified": false,
      "verified_by": null
    },
    "declared_case_count": {
      "claim_id": "01a27ae7-940b-7924-8dcd-60094d40c821",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": 0,
      "verified": false,
      "verified_by": null
    },
    "declared_conviction_count": null,
    "election": {
      "id": "pap-election:eci/kl/2031-04/ac-general",
      "name": {
        "en": "Test Assembly 2031"
      },
      "year": 2031
    },
    "filed_on": {
      "claim_id": "01a27ae7-9407-7296-b643-fd41b33d308c",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": "2031-03-20",
      "verified": false,
      "verified_by": null
    },
    "highest_education": {
      "claim_id": "01a27ae7-9409-7eed-9554-b8b01b281de5",
      "source": "11f1b85aeee2",
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "value": "graduate",
      "verified": false,
      "verified_by": null
    },
    "id": "pap-affidavit:eci/kl/2031-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a27ae7-937e-76d6-a7f9-57cf68c3c996@2031-03-20",
    "occupation": null,
    "seat": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Testac",
        "ml": "ടെസ്റ്റ്"
      },
      "number": 77,
      "type": "ac"
    },
    "totals": {
      "assets_paise": 255000000,
      "immovable_paise": 250000000,
      "liabilities_paise": 12000000,
      "movable_paise": 5000000
    }
  },
  "links": [
    {
      "kind": "wikipedia",
      "url": {
        "claim_id": "01a27ae7-93fd-7cf8-a1be-c29e7c6a481f",
        "source": "0a2e5d331c11",
        "source_url": "https://example.org/pap-test/members.pdf",
        "value": "https://example.org/pap-test/wiki/one",
        "verified": false,
        "verified_by": null
      }
    }
  ],
  "sources": [
    {
      "document_on": "2031-05-05",
      "id": "b5dc79124708",
      "issued_by": {
        "en": "Test Office"
      },
      "official_reference": null,
      "source_url": "https://example.org/pap-test/form20.pdf",
      "title": {
        "en": "Form 20, AC 77 Testac"
      },
      "type": "form_20"
    },
    {
      "document_on": "2031-05-05",
      "id": "11f1b85aeee2",
      "issued_by": {
        "en": "Test Office"
      },
      "official_reference": null,
      "source_url": "https://example.org/pap-test/affidavit.pdf",
      "title": {
        "en": "Affidavit, Test Candidate One"
      },
      "type": "affidavit_form_26"
    },
    {
      "document_on": "2031-05-05",
      "id": "0a2e5d331c11",
      "issued_by": {
        "en": "Test Office"
      },
      "official_reference": null,
      "source_url": "https://example.org/pap-test/members.pdf",
      "title": {
        "en": "Members of the Test Assembly"
      },
      "type": "member_list"
    }
  ],
  "coverage": {
    "affidavits": "available",
    "promises": "not_added_yet",
    "works": "not_added_yet"
  }
}
```

Example: the offices of a councillor who also chairs a standing committee:

```json
[
  {
    "role": "councillor",
    "level": "ward_member",
    "committee": null,
    "is_current": true,
    "place": {
      "id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
      "name": {
        "en": "Test Ward",
        "ml": "ടെസ്റ്റ് വാർഡ്"
      },
      "number": 3,
      "type": "ward"
    },
    "start_on": {
      "claim_id": "01a27ae7-93d5-70ae-a0db-21d287449bae",
      "source": "0a2e5d331c11",
      "source_url": "https://example.org/pap-test/members.pdf",
      "value": "2025-12-21",
      "verified": false,
      "verified_by": null
    }
  },
  {
    "role": "standing_committee_chairperson",
    "level": "other",
    "committee": "works",
    "is_current": true,
    "place": {
      "id": "ocd-division/country:in/state:kl/mty:999001",
      "name": {
        "en": "Testtown Municipality",
        "ml": "ടെസ്റ്റ് നഗരസഭ"
      },
      "number": null,
      "type": "local_body"
    },
    "start_on": {
      "claim_id": "01a27ae7-93f9-7ddc-9972-c21a4b07e813",
      "source": "0a2e5d331c11",
      "source_url": "https://example.org/pap-test/members.pdf",
      "value": "2026-01-05",
      "verified": false,
      "verified_by": null
    }
  }
]
```

UI notes:
- The profile card ("Education · Assets and liabilities · Criminal cases · Age · Occupation")
  reads `declaration`. Link "Full declaration" to the page for `declaration.id` (4.2).
- The office list now includes standing committee posts (level `other`). Show them under the
  local body office, e.g. "Chairperson, Works standing committee".
- Two people can have the same name. Always link by `id`, never by name.

---

## 8. Changed: promises

### 8.1 How progress is worked out

A promise with a number ("Build 500 homes", `target_quantity` 500, `target_unit` `homes`) shows
documented progress as a fraction:

- The **documented quantity** comes from the evidence documents linked to the promise. If any of
  them states a running total, the latest running total (by date) is used; otherwise the stated
  figures are added up.
- Below the target, the promise stays `in_progress`, even if a completion report is linked.
- When the documented quantity reaches the target, an `in_progress` promise becomes `completed`.
- `dropped`, `stalled` and `modified` are not changed by the quantity.
- A promise without a target, or with no stated figure, uses the plain status rule
  (`pap-v1.md` section 18).

A government's own figure ("300 homes handed over") is **not** documented progress: it is in
`government_statements`, shown beside the status.

### 8.2 `GET /promises`: new field on each item

| Field | Type | Meaning |
|---|---|---|
| `progress` | object or `null` | `null` when the promise has no target. Otherwise `documented_quantity` (number or `null` when no document states one), `target_quantity` (number), `unit` (`target_unit` code), `share` (0 to 1, four decimals, capped at 1; `null` with no documented quantity). |

Draw the bar from `share`; label it "{documented_quantity} of {target_quantity} {unit}".

```json
{
  "meta": {
    "lang": "en",
    "limit": 50,
    "offset": 0,
    "status_counts": {
      "in_progress": 1,
      "no_record": 1
    },
    "total": 2
  },
  "data[0]": {
    "evidence_count": 1,
    "id": "pap-promise:eci/kl/2031-04/ac-general#pap-party:in/tpa@en#1",
    "issuer": {
      "id": "pap-party:in/tpa",
      "name": {
        "en": "TPA"
      }
    },
    "manifesto_id": "pap-manifesto:eci/kl/2031-04/ac-general#pap-party:in/tpa@en",
    "number": 1,
    "progress": {
      "documented_quantity": 120,
      "share": 0.24,
      "target_quantity": 500,
      "unit": "homes"
    },
    "status": "in_progress",
    "target_quantity": 500,
    "target_unit": "homes",
    "text": {
      "claim_id": "01a27ae7-9489-7063-a607-f9ce43153a7e",
      "source": "2c76199e334e",
      "source_url": "https://example.org/pap-test/manifesto.pdf",
      "value": {
        "en": "Build 500 homes"
      },
      "verified": false,
      "verified_by": null
    },
    "topic": {
      "code": "housing",
      "label": null
    }
  }
}
```

### 8.3 `GET /promises/{id}`: new fields

`evidence` (the works linked to the promise) is unchanged. New:

| Field | Type | Meaning |
|---|---|---|
| `progress` | object or `null` | As in 8.2. |
| `timeline` | list | Every evidence document, **oldest first** (undated last). Each: `id`, `kind` (`evidence_event` code), `event_on` (fact), `documented_quantity` (fact or `null`), `is_cumulative` (fact or `null`; `true` = a running total), `order_target` (fact or `null`; the quantity an order sets out to deliver), `work` (`{id, title, status_code}` or `null`), `source` (source card). |
| `government_statements` | list | The government's statements about this promise, newest first. Each: `id`, `issued_by`, `statement` (facts, language maps), `issued_on`, `period_from`, `period_to` (facts, dates), `stated_figure`, `stated_total` (facts, numbers), `source` (source card). **Show beside the status; never merge.** |
| `places` | list of `{id, name, type}` | Places the promise applies to. Empty = no place named (a whole-state promise). |
| `manifesto` | `{id, title, issuer}` | The manifesto it is from. `title` is a plain language map (not a fact). |
| `manifesto_page` | number or `null` | Page of the manifesto the text was read from. Link "p. 2" to the manifesto's source. |
| `department` | `{id, name}` or `null` | Department responsible; `id` is `null` when only a name was given. |
| `due_on` | fact (date) or `null` | Deadline stated in the manifesto. |
| `updated_at`, `check` | | As on other record pages. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/promises/pap-promise%3Aeci%2Fkl%2F2031-04%2Fac-general%23pap-party%3Ain%2Ftpa%40en%231"
```

Response `200` (only `data` shown):

```json
{
  "check": {
    "checker_count": 0,
    "last_checked_at": null,
    "unverified_fact_count": 4,
    "verified_fact_count": 0
  },
  "department": null,
  "due_on": null,
  "evidence": [
    {
      "status_code": "in_progress",
      "title": {
        "en": "Test road to the market"
      },
      "work_id": "pap-work:kl/test_sdf/tst-1-2025"
    }
  ],
  "evidence_count": 1,
  "government_statements": [
    {
      "id": "pap-govclaim:pap-promise:eci/kl/2031-04/ac-general#pap-party:in/tpa@en#1#dc2c0cf5a4b3",
      "issued_by": {
        "claim_id": "01a27ae7-94a7-7c4a-bdd6-ff3f7a232ca9",
        "source": "077a14b593bc",
        "source_url": "https://example.org/pap-test/statement.pdf",
        "value": {
          "en": "Test Housing Department"
        },
        "verified": false,
        "verified_by": null
      },
      "issued_on": {
        "claim_id": "01a27ae7-94a9-7ac7-a342-11722adb7acf",
        "source": "077a14b593bc",
        "source_url": "https://example.org/pap-test/statement.pdf",
        "value": "2031-07-15",
        "verified": false,
        "verified_by": null
      },
      "period_from": null,
      "period_to": null,
      "source": {
        "document_on": "2031-05-05",
        "id": "077a14b593bc",
        "issued_by": {
          "en": "Test Office"
        },
        "official_reference": null,
        "source_url": "https://example.org/pap-test/statement.pdf",
        "title": {
          "en": "Government progress statement"
        },
        "type": "press_release"
      },
      "stated_figure": {
        "claim_id": "01a27ae7-94ab-7db6-875c-6cb2f57f1431",
        "source": "077a14b593bc",
        "source_url": "https://example.org/pap-test/statement.pdf",
        "value": 300,
        "verified": false,
        "verified_by": null
      },
      "stated_total": null,
      "statement": {
        "claim_id": "01a27ae7-94a8-76ee-bcef-f5c6e192b63d",
        "source": "077a14b593bc",
        "source_url": "https://example.org/pap-test/statement.pdf",
        "value": {
          "en": "300 homes handed over"
        },
        "verified": false,
        "verified_by": null
      }
    }
  ],
  "id": "pap-promise:eci/kl/2031-04/ac-general#pap-party:in/tpa@en#1",
  "issuer": {
    "id": "pap-party:in/tpa",
    "name": {
      "en": "TPA"
    }
  },
  "manifesto": {
    "id": "pap-manifesto:eci/kl/2031-04/ac-general#pap-party:in/tpa@en",
    "issuer": {
      "id": "pap-party:in/tpa",
      "name": {
        "en": "TPA"
      }
    },
    "title": {
      "en": "Test Party Alpha manifesto 2031"
    }
  },
  "manifesto_id": "pap-manifesto:eci/kl/2031-04/ac-general#pap-party:in/tpa@en",
  "manifesto_page": 2,
  "number": 1,
  "places": [
    {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Testac",
        "ml": "ടെസ്റ്റ്"
      },
      "type": "ac"
    }
  ],
  "progress": {
    "documented_quantity": 120,
    "share": 0.24,
    "target_quantity": 500,
    "unit": "homes"
  },
  "status": "in_progress",
  "target_quantity": 500,
  "target_unit": "homes",
  "text": {
    "claim_id": "01a27ae7-9489-7063-a607-f9ce43153a7e",
    "source": "2c76199e334e",
    "source_url": "https://example.org/pap-test/manifesto.pdf",
    "value": {
      "en": "Build 500 homes"
    },
    "verified": false,
    "verified_by": null
  },
  "timeline": [
    {
      "documented_quantity": {
        "claim_id": "01a27ae7-94a2-7a08-81d5-3a9189e98eb7",
        "source": "24956c5c238b",
        "source_url": "https://example.org/pap-test/progress.pdf",
        "value": 120,
        "verified": false,
        "verified_by": null
      },
      "event_on": {
        "claim_id": "01a27ae7-94a1-7b14-b7cb-0f6901f57bf8",
        "source": "24956c5c238b",
        "source_url": "https://example.org/pap-test/progress.pdf",
        "value": "2031-06-30",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-evidence:eci/kl/2031-04/ac-general#pap-party:in/tpa@en#1#progress_report@2031-06-30#24956c5c238b",
      "is_cumulative": null,
      "kind": "progress_report",
      "order_target": null,
      "source": {
        "document_on": "2031-05-05",
        "id": "24956c5c238b",
        "issued_by": {
          "en": "Test Office"
        },
        "official_reference": null,
        "source_url": "https://example.org/pap-test/progress.pdf",
        "title": {
          "en": "Progress report, quarter to Jun 2031"
        },
        "type": "portal_report"
      },
      "work": {
        "id": "pap-work:kl/test_sdf/tst-1-2025",
        "status_code": "in_progress",
        "title": {
          "en": "Test road to the market"
        }
      }
    }
  ],
  "topic": {
    "code": "housing",
    "label": null
  },
  "updated_at": "2026-12-15 18:12:05.627616+00:00"
}
```

A promise with nothing linked (shown as "No official record yet"):

```json
{
  "id": "pap-promise:eci/kl/2031-04/ac-general#pap-party:in/tpa@en#2",
  "status": "no_record",
  "progress": null,
  "evidence": [],
  "timeline": [],
  "government_statements": [],
  "places": [],
  "manifesto_page": 3,
  "department": null,
  "due_on": null
}
```

---

## 9. Changed: work page

### 9.1 `GET /works/{id}`: new fields

| Field | Type | Meaning |
|---|---|---|
| `promises` | list | Promises this work is linked to by a document or its proposer (never guessed). Each: `id`, `text` (fact), `status`, `manifesto_id`, `issuer` (`{id, name}`). |
| `site_checks` | list | Site checks of this work, newest first: same item shape as `GET /observations` (6.1). Show beside the official figures. |
| `location_description` | fact (language map) or `null` | Where the work is ("Near the market junction"). |
| `sources` | list of source cards | Every document the work's record and paper trail cite, oldest document first. |
| `paper_trail[].source_card` | source card or `null` | The order, bill or certificate as a card. `source` and `source_url` stay as before. |
| `paper_trail[].stage` | code or `null` | Now filled from the v2 sheet (`stage` list). |
| `updated_at`, `check` | | As on other record pages. |

Example: the new fields (other fields as in `pap-v1.md` 11):

```json
{
  "id": "pap-work:kl/test_sdf/tst-1-2025",
  "promises": [
    {
      "id": "pap-promise:eci/kl/2031-04/ac-general#pap-party:in/tpa@en#1",
      "issuer": {
        "id": "pap-party:in/tpa",
        "name": {
          "en": "TPA"
        }
      },
      "manifesto_id": "pap-manifesto:eci/kl/2031-04/ac-general#pap-party:in/tpa@en",
      "status": "in_progress",
      "text": {
        "claim_id": "01a27ae7-9489-7063-a607-f9ce43153a7e",
        "source": "2c76199e334e",
        "source_url": "https://example.org/pap-test/manifesto.pdf",
        "value": {
          "en": "Build 500 homes"
        },
        "verified": false,
        "verified_by": null
      }
    }
  ],
  "site_checks": [
    {
      "amount_spent_stated_paise": null,
      "expected_on": null,
      "how_known": {
        "claim_id": "01a27ae7-9463-7947-b200-a02d9cd337f4",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "site_visit",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-observation:pap-work:kl/test_sdf/tst-1-2025#2026-02-01#1a5f468b",
      "kind": "work_site_check",
      "observation": {
        "claim_id": "01a27ae7-9467-7874-8699-77faacead06f",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": {
          "en": "Road base laid on half the length"
        },
        "verified": false,
        "verified_by": null
      },
      "observed_on": {
        "claim_id": "01a27ae7-9461-7a8a-bca0-2df7ee53cca8",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "2026-02-01",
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
      "stage_seen": {
        "claim_id": "01a27ae7-9464-75a1-ae3a-d1d6d7d87d14",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "work_started",
        "verified": false,
        "verified_by": null
      },
      "ward": null,
      "work": {
        "id": "pap-work:kl/test_sdf/tst-1-2025",
        "title": {
          "en": "Test road to the market"
        }
      },
      "work_done_pct": {
        "claim_id": "01a27ae7-9466-76fd-ab57-1f5eab95fc2c",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": 40,
        "verified": false,
        "verified_by": null
      }
    }
  ],
  "location_description": null,
  "sources": [
    {
      "document_on": "2031-05-05",
      "id": "6077ad4b3c7a",
      "issued_by": {
        "en": "Test Office"
      },
      "official_reference": null,
      "source_url": "https://example.org/pap-test/sanction.pdf",
      "title": {
        "en": "Sanction order TST-1"
      },
      "type": "sanction_order"
    }
  ],
  "updated_at": "2026-12-15 18:12:05.627616+00:00",
  "check": {
    "checker_count": 0,
    "last_checked_at": null,
    "unverified_fact_count": 5,
    "verified_fact_count": 0
  }
}
```

One paper trail entry with its new `source_card`:

```json
{
  "amount_paise": {
    "claim_id": "01a27ae7-9453-7581-b6cd-1049a49f314d",
    "source": "6077ad4b3c7a",
    "source_url": "https://example.org/pap-test/sanction.pdf",
    "value": 500000000,
    "verified": false,
    "verified_by": null
  },
  "on": "2025-06-01",
  "order_reference": null,
  "source": "6077ad4b3c7a",
  "source_card": {
    "document_on": "2031-05-05",
    "id": "6077ad4b3c7a",
    "issued_by": {
      "en": "Test Office"
    },
    "official_reference": null,
    "source_url": "https://example.org/pap-test/sanction.pdf",
    "title": {
      "en": "Sanction order TST-1"
    },
    "type": "sanction_order"
  },
  "source_url": "https://example.org/pap-test/sanction.pdf",
  "stage": null,
  "type": "administrative_sanction"
}
```

---

## 10. Changed: places

### 10.1 Districts

Districts are now places (`type: "district"`, ID `ocd-division/country:in/state:kl/district:<LGD code>`).
Local bodies belong to a district (a dated link); a district's page covers:

- its local bodies and their wards;
- the Assembly seats those local bodies lie in.

**No district rows exist on the dev server yet** (nothing loads them so far). Until they do,
`GET /places?type=district` is empty and `district` on body and ward pages is `null`. Build the
district screens against the shapes below.

### 10.2 `GET /places`: new filter and field

| Param | Meaning |
|---|---|
| `type=district` | Lists districts. |
| `parent={district id}` | The district's local bodies (the browse path: district → local bodies → wards). |
| `within={place id}` | **New.** Every place anywhere inside a place (bodies, wards, seats), not just the level below. The place itself is not included. |

**New field on every item: `head`**, the person who holds the place's own office now:

| Place type | `head` is |
|---|---|
| Lok Sabha seat | the MP |
| Assembly seat | the MLA |
| Local body | the president, chairperson or mayor |
| Ward | the ward member or councillor |
| District | always `null` |

`head` is `{person: {id, name, slug, photo}, role, party}` or `null` when no one is recorded.
`party` is `{id, short_name}` or `{id: null, independent: true}`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places?type=local_body"
```

Response `200`:

```json
{
  "as_of": "2032-01-01",
  "data": [
    {
      "delimitation_year": null,
      "head": {
        "party": {
          "id": "pap-party:in/tpa",
          "short_name": {
            "en": "TPA"
          }
        },
        "person": {
          "id": "pap-person:01a27ae7-93e1-76a6-9e36-c7e7538408dc",
          "name": {
            "en": "Test Councillor Three",
            "ml": "ടെസ്റ്റ് മൂന്ന്"
          },
          "photo": null,
          "slug": "test-councillor-three"
        },
        "role": "chairperson"
      },
      "id": "ocd-division/country:in/state:kl/mty:999001",
      "lgd_code": {
        "claim_id": "01a27ae7-9349-734f-971f-56491bc5717e",
        "source": "b5dc79124708",
        "source_url": "https://example.org/pap-test/form20.pdf",
        "value": "999001",
        "verified": false,
        "verified_by": null
      },
      "local_body": null,
      "local_body_count": 0,
      "local_body_type": "mty",
      "name": {
        "claim_id": "01a27ae7-9346-772b-9636-d367e7aac973",
        "source": "b5dc79124708",
        "source_url": "https://example.org/pap-test/form20.pdf",
        "value": {
          "en": "Testtown Municipality",
          "ml": "ടെസ്റ്റ് നഗരസഭ"
        },
        "verified": false,
        "verified_by": null
      },
      "number": null,
      "seat_type": null,
      "slug": "testtown-municipality",
      "type": "local_body",
      "ward_count": 1
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/places?type=local_body"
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

### 10.3 `GET /places/{id}`: new fields

| Field | Type | Meaning |
|---|---|---|
| `district` | `{id, name}` or `null` | For a local body or ward: its district. `null` for seats and when no district is linked. |
| `ward_sabha_visits` | list | The latest **5** ward sabha visits in the place's wards (observation items, 6.1). For more: `GET /observations?place={id}&kind=ward_sabha_visit`. |
| `coverage` | list | The coverage register (10.4). |
| `summary.assembly_seat_count` | number | Assembly seats inside the place (for a Lok Sabha seat or a district; `0` otherwise). |

Example: a district page (fields new in this release; `summary` shown whole):

```json
{
  "id": "ocd-division/country:in/state:kl/district:999",
  "type": "district",
  "name": {
    "claim_id": null,
    "source": null,
    "source_url": null,
    "value": {
      "en": "Testdistrict"
    },
    "verified": false,
    "verified_by": null
  },
  "district": null,
  "summary": {
    "assembly_seat_count": 1,
    "completed_work_count": 0,
    "debt": null,
    "local_body_count": 1,
    "local_body_counts": {
      "mty": 1
    },
    "money": {
      "released_paise": 200000000,
      "sanctioned_paise": 500000000,
      "spent_paise": null
    },
    "moving_promise_count": 1,
    "people_in_office": 3,
    "promise_count": 1,
    "ward_count": 1,
    "work_count": 1
  },
  "coverage": [],
  "ward_sabha_visits": [
    {
      "amount_spent_stated_paise": null,
      "expected_on": null,
      "how_known": {
        "claim_id": "01a27ae7-946e-7028-98f7-fb6194f8dca0",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "site_visit",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-observation:ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3#2026-01-20#8a78fdda",
      "kind": "ward_sabha_visit",
      "observation": {
        "claim_id": "01a27ae7-946f-7ddc-b408-20a3bb9bb5c2",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": {
          "en": "Ward sabha held; drinking water discussed"
        },
        "verified": false,
        "verified_by": null
      },
      "observed_on": {
        "claim_id": "01a27ae7-946d-7917-ae96-9989e5a4008a",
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
  ]
}
```

Example: a ward page's new fields:

```json
{
  "id": "ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3",
  "type": "ward",
  "district": {
    "id": "ocd-division/country:in/state:kl/district:999",
    "name": {
      "en": "Testdistrict"
    }
  },
  "coverage": [
    {
      "dataset": "affidavits_mla_and_mp_candidates",
      "last_checked_at": "2031-06-01 00:00:00+00:00",
      "recorded_for": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "state": "requested"
    }
  ],
  "ward_sabha_visits": [
    {
      "amount_spent_stated_paise": null,
      "expected_on": null,
      "how_known": {
        "claim_id": "01a27ae7-946e-7028-98f7-fb6194f8dca0",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": "site_visit",
        "verified": false,
        "verified_by": null
      },
      "id": "pap-observation:ocd-division/country:in/state:kl/mty:999001/delimitation:2025/ward:3#2026-01-20#8a78fdda",
      "kind": "ward_sabha_visit",
      "observation": {
        "claim_id": "01a27ae7-946f-7ddc-b408-20a3bb9bb5c2",
        "source": "b58bef177b2c",
        "source_url": "https://example.org/pap-test/visit.pdf",
        "value": {
          "en": "Ward sabha held; drinking water discussed"
        },
        "verified": false,
        "verified_by": null
      },
      "observed_on": {
        "claim_id": "01a27ae7-946d-7917-ae96-9989e5a4008a",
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
  ]
}
```

### 10.4 Coverage: drive the empty states

`coverage` tells you what the platform knows about each kind of data for this place, so an empty
section can say why it is empty. Each entry:

| Field | Meaning |
|---|---|
| `dataset` | Code from the `coverage_dataset` list (12), e.g. `affidavits_mla_and_mp_candidates`, `works_mla_fund`, `ward_sabha_visits`. |
| `state` | `available`, `partial`, `missing`, `requested` (**"Requested by RTI"**), `not_added_yet`, `later_phase`. |
| `last_checked_at` | When the state was last checked. |
| `recorded_for` | The place the entry was recorded for. A ward inherits its seat's or body's entry unless it has its own; then `recorded_for` is that seat or body. |

Datasets without an entry are not listed: fall back to what the page itself has (for the person
page, `coverage` on `GET /people/{id}`; elsewhere "Not added yet"). Suggested labels:

| `state` | Empty-state text |
|---|---|
| `available` | (show the data) |
| `partial` | "Some records added; more to come" |
| `missing` | "No official record found" |
| `requested` | "Requested by RTI" (the MLA fund release and spend data is the main case) |
| `not_added_yet` | "Not added yet" |
| `later_phase` | "Coming in a later phase" |

---

## 11. New: staff upload of the v2 sheet

`POST /staff/v1/collection-uploads` loads a filled **PAP xl sheet template v2** into the database.
It is **not** part of the public API (note the `/staff/v1/` prefix) and must never be called from
the public website. It is for the staff console or a staff tool only.

> **Never put the upload token in browser code that ships to the public site.** Anyone who reads
> the token can write to the database.

### 11.1 What it does

It runs exactly the same checked upload as the command `python manage.py load_collection`:

1. Reads the file and checks it. A file that is not the template, or is broken, is refused
   before anything is written.
2. Counts the records and scans for duplicates.
3. Loads every row it can. Rows with missing or inconsistent values are skipped or loaded with a
   warning; every problem is listed in `issues`.
4. Checks after the upload: no new duplicates, the ledger chain of every touched record is intact,
   and loading the same file a second time adds nothing. **If any check fails, the whole upload
   is undone.**
5. With `check=true` it does all of the above and then undoes everything, so the report shows
   exactly what would change.

The same file can be uploaded again safely: the second time `added` is empty.

### 11.2 Request

```
POST /staff/v1/collection-uploads
Authorization: Bearer <upload token>
Content-Type: multipart/form-data
```

| Form field | Required | Meaning |
|---|---|---|
| `file` | yes | The workbook. `.xlsx` only, at most 25 MB, no macros. |
| `check` | no | `true` (also `1`, `yes`, `on`) to rehearse: write nothing. Anything else, or absent, loads. |

```bash
# Rehearse first
curl -X POST "https://<staff host>/staff/v1/collection-uploads" \
  -H "Authorization: Bearer $PAP_UPLOAD_TOKEN" \
  -F "file=@PAP xl sheet template v2.xlsx" -F "check=true"

# Then load
curl -X POST "https://<staff host>/staff/v1/collection-uploads" \
  -H "Authorization: Bearer $PAP_UPLOAD_TOKEN" \
  -F "file=@PAP xl sheet template v2.xlsx"
```

```ts
// Staff console only. The token comes from the signed-in staff session, never from the bundle.
const form = new FormData();
form.append("file", fileInput.files[0]);
form.append("check", "true");
const res = await fetch(`${STAFF_BASE}/staff/v1/collection-uploads`, {
  method: "POST",
  headers: { Authorization: `Bearer ${token}` },
  body: form, // do not set Content-Type yourself; the browser adds the boundary
});
const body = await res.json(); // same 8-key envelope as the public API
```

The upload runs while the request is open; a large sheet can take a minute. Show a progress
state and do not let the user send it twice.

### 11.3 Answers

| Status | `data.outcome` / `error.code` | Meaning |
|---|---|---|
| `201` | `loaded` | Passed every check and was kept. `added` may be `{}` when the file was already loaded. |
| `200` | `checked_only` | `check=true`: the report of what would change; nothing written. |
| `400` | `bad_request` | No `file`, not `.xlsx`, over 25 MB, not a workbook, or has macros. |
| `401` | `unauthorized` | Missing or wrong token. |
| `422` | `rejected` | The file was refused before anything was written (report in `error.details`). |
| `422` | `checks_failed` | An after-upload check failed; the whole upload was undone (report in `error.details`). |
| `503` | `unavailable` | Uploads are not set up on this server. |
| `500` | `server_error` | A bug in the loader; nothing was kept. Send the file to the backend team. |

**The report** (`data` on `200`/`201`, `error.details` on `422`):

| Field | Meaning |
|---|---|
| `outcome` | `loaded`, `checked_only`, `rejected` or `checks_failed`. |
| `file` | The file name (spaces and odd characters become `_`). |
| `sha256` | The file's fingerprint. The same file always has the same value. |
| `template_version`, `state` | From the sheet's "Start here" tab. |
| `loaded` | Rows loaded per tab (`{"Works": 1, ...}`). |
| `skipped` | Rows skipped per tab. |
| `added` | New records per kind (`{"work": 1, "rows in claim": 163, ...}`). `{}` = nothing new. |
| `existing_duplicates` | Possible duplicates that were already in the database before this upload. |
| `new_duplicates` | Duplicates this upload would make (a non-empty list fails the upload). |
| `chain_problems` | Ledger chain problems (a non-empty list fails the upload). |
| `second_pass_added` | What a second load of the same file would add (must be `{}`). |
| `issues` | Every problem found: `{level, tab, row, column, message}`. `level`: `reject` (file refused), `skip` (row not loaded), `warn` (loaded, but check it), `info`. |

Suggested screen: a summary line from `outcome`, a table of `loaded`/`skipped` per tab, then
`issues` grouped by `level` and `tab`, with `row` so the person can fix the sheet.

Rehearsal (`check=true`), response `200` (`issues` cut to 3 of 19):

```json
{
  "as_of": "2026-12-15",
  "data": {
    "added": {
      "affidavit": 1,
      "affidavit_asset": 3,
      "affidavit_case": 1,
      "affidavit_education": 1,
      "affidavit_liability": 1,
      "candidacy": 2,
      "constituency": 2,
      "contest": 1,
      "election": 1,
      "evidence_link": 1,
      "field_observation": 2,
      "front": 1,
      "front_membership": 1,
      "fund_position": 1,
      "fund_scheme": 1,
      "government_claim": 1,
      "legislature_term": 1,
      "local_body": 1,
      "local_body_district": 1,
      "manifesto": 1,
      "money_event": 2,
      "office_term": 5,
      "party": 1,
      "person": 4,
      "person_link": 1,
      "place_overlap": 1,
      "post": 5,
      "promise": 2,
      "promise_place": 1,
      "rows in claim": 163,
      "rows in coverage_entry": 1,
      "rows in external_id": 3,
      "rows in field_observation_source": 2,
      "rows in merge_queue_item": 1,
      "rows in source_record": 8,
      "source_record": 8,
      "ward": 1,
      "work": 1,
      "work_place": 3
    },
    "chain_problems": [],
    "existing_duplicates": [],
    "file": "PAP_xl_sheet_template_v2.xlsx",
    "issues": [
      {
        "column": "document_on",
        "level": "warn",
        "message": "document_on 2031-05-05 is in the future",
        "row": 4,
        "tab": "Sources"
      },
      {
        "column": "document_on",
        "level": "warn",
        "message": "document_on 2031-05-05 is in the future",
        "row": 5,
        "tab": "Sources"
      },
      {
        "column": "document_on",
        "level": "warn",
        "message": "document_on 2031-05-05 is in the future",
        "row": 6,
        "tab": "Sources"
      }
    ],
    "loaded": {
      "Affidavits": 1,
      "Alliance members": 1,
      "Alliances": 1,
      "Assets": 3,
      "Candidates": 2,
      "Case status checks": 1,
      "Committee roles": 1,
      "Coverage": 1,
      "Criminal cases": 1,
      "Education": 1,
      "Elections": 1,
      "Evidence links": 1,
      "Fund schemes": 1,
      "Fund totals": 1,
      "Government claims": 1,
      "House terms": 1,
      "Liabilities": 1,
      "Local bodies": 1,
      "Manifestos": 1,
      "Parties": 1,
      "Profile links": 1,
      "Promise places": 1,
      "Promises": 2,
      "Representatives": 4,
      "Seat and ward overlap": 1,
      "Seat results": 1,
      "Seats": 2,
      "Site checks": 1,
      "Sources": 8,
      "Ward sabha visits": 1,
      "Wards": 1,
      "Work money": 2,
      "Works": 1
    },
    "new_duplicates": [],
    "outcome": "checked_only",
    "second_pass_added": {},
    "sha256": "07c42289659f6e2d1bacac615a79347e6837f232d05ef20e8e7a1f99c660999d",
    "skipped": {
      "State debt": 0
    },
    "state": "kl",
    "template_version": "2.0"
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
  "status": 200
}
```

Loading the same file again, response `201`, `data` only (nothing new added):

```json
{
  "added": {},
  "chain_problems": [],
  "existing_duplicates": [],
  "file": "PAP_xl_sheet_template_v2.xlsx",
  "issues": [
    {
      "column": "document_on",
      "level": "warn",
      "message": "document_on 2031-05-05 is in the future",
      "row": 4,
      "tab": "Sources"
    },
    {
      "column": "document_on",
      "level": "warn",
      "message": "document_on 2031-05-05 is in the future",
      "row": 5,
      "tab": "Sources"
    }
  ],
  "loaded": {
    "Affidavits": 1,
    "Alliance members": 1,
    "Alliances": 1,
    "Assets": 3,
    "Candidates": 2,
    "Case status checks": 1,
    "Committee roles": 1,
    "Coverage": 1,
    "Criminal cases": 1,
    "Education": 1,
    "Elections": 1,
    "Evidence links": 1,
    "Fund schemes": 1,
    "Fund totals": 1,
    "Government claims": 1,
    "House terms": 1,
    "Liabilities": 1,
    "Local bodies": 1,
    "Manifestos": 1,
    "Parties": 1,
    "Profile links": 1,
    "Promise places": 1,
    "Promises": 2,
    "Representatives": 4,
    "Seat and ward overlap": 1,
    "Seat results": 1,
    "Seats": 2,
    "Site checks": 1,
    "Sources": 8,
    "Ward sabha visits": 1,
    "Wards": 1,
    "Work money": 2,
    "Works": 1
  },
  "new_duplicates": [],
  "outcome": "loaded",
  "second_pass_added": {},
  "sha256": "07c42289659f6e2d1bacac615a79347e6837f232d05ef20e8e7a1f99c660999d",
  "skipped": {
    "State debt": 0
  },
  "state": "kl",
  "template_version": "2.0"
}
```

A file that is not the template, response `422`:

```json
{
  "as_of": "2026-12-15",
  "data": null,
  "error": {
    "code": "rejected",
    "details": {
      "added": {},
      "chain_problems": [],
      "existing_duplicates": [],
      "file": "empty.xlsx",
      "issues": [
        {
          "column": null,
          "level": "reject",
          "message": "no 'Start here' tab: this is not the PAP collection template",
          "row": null,
          "tab": null
        }
      ],
      "loaded": {},
      "new_duplicates": [],
      "outcome": "rejected",
      "second_pass_added": {},
      "sha256": "862199c5c2e428a0d4869ab98295ae14e90bbebdb8afb21b129d082792d63afe",
      "skipped": {},
      "state": null,
      "template_version": null
    },
    "message": "The file was refused; nothing was written."
  },
  "has_error": true,
  "links": {
    "self": "/staff/v1/collection-uploads"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 422
}
```

Wrong token, response `401`, and uploads not set up, response `503` (`error` only):

```json
{
  "code": "unauthorized",
  "details": null,
  "message": "A valid upload token is required."
}
```

```json
{
  "code": "unavailable",
  "details": null,
  "message": "Uploads are not set up on this server."
}
```

### 11.4 Setting it up on a server (for the backend team)

Uploads are off until **both** are set on the process that serves `/staff/v1/`:

| Variable | Meaning |
|---|---|
| `POSTGRES_IMPORTER_USER`, `POSTGRES_IMPORTER_PASSWORD` | A database login that may write (the `importer` connection). |
| `PAP_UPLOAD_TOKEN` | The upload token, at least 32 characters, from a secret store. |

Set them only on a staff process, never on the public read-only API (the public zone holds no
write credentials). Every upload is recorded as the importer service account until staff sign-in
with 2FA replaces the token.

---

## 12. Code lists

Codes the new and changed fields can carry. Labels are the site's (English and Malayalam).

| List | Used by | Codes |
|---|---|---|
| `education` | `highest_education` | `illiterate`, `literate`, `below_10th`, `10th`, `12th`, `diploma`, `graduate`, `graduate_professional`, `post_graduate`, `doctorate`, `not_given` |
| `asset_kind` | `assets[].kind` | `movable`, `immovable` |
| `asset_type` | `assets[].type` | `cash`, `bank_deposits`, `bonds_and_shares`, `insurance`, `loans_given`, `vehicles`, `jewellery`, `other_movable`, `agricultural_land`, `non_agricultural_land`, `buildings`, `other_immovable` |
| `owner` | `assets[].owner`, `liabilities[].owner` | `self`, `spouse`, `huf`, `dependant_1`, `dependant_2`, `dependant_3` |
| `liability_type` | `liabilities[].type` | `bank_loans`, `other_loans`, `government_dues`, `other` |
| `case_status` | `cases[].declared_status`, `court_check.status` | `pending`, `charges_framed`, `convicted`, `acquitted`, `discharged`, `other` |
| `link_type` | `links[].kind` | `official_profile_page`, `official_website`, `wikipedia`, `facebook`, `instagram`, `x` |
| `committee` | `offices[].committee` | `works`, `finance`, `development`, `welfare`, `health_education`, `other` |
| committee roles | `offices[].role` | `standing_committee_chairperson`, `standing_committee_member` |
| issuer kind | `issuer.kind` | `party`, `front`, `person` |
| `manifesto_how` | `how_obtained` | `online`, `printed_copy`, `party_office`, `candidate`, `rti`, `other` |
| `topic` | `topic.code`, `topics[].code` | `agriculture`, `drinking_water`, `education`, `electricity`, `employment`, `environment`, `fisheries`, `governance`, `health`, `housing`, `industry`, `law_and_order`, `roads`, `sanitation`, `social_welfare`, `sports_and_culture`, `tourism`, `transport`, `women_and_children`, `other` |
| `target_unit` | `target_unit`, `progress.unit` | `homes`, `households`, `persons`, `jobs`, `km`, `bridges`, `buildings`, `schools`, `hospitals`, `beds`, `connections`, `other` |
| `evidence_event` | `timeline[].kind` | `sanction`, `order`, `progress_report`, `completion_report`, `revised_order`, `cancellation` |
| promise and work status | `status`, `status_code`, `status_counts` keys | `no_record` ("No official record yet"), `in_progress`, `stalled`, `modified`, `completed`, `dropped` |
| `event_type` | `paper_trail[].type` | `administrative_sanction`, `technical_sanction`, `work_order`, `release`, `running_bill`, `final_bill`, `other_payment`, `completion_certificate`, `utilisation_certificate`, `revised_order`, `stop_order`, `cancellation` |
| `stage` | `paper_trail[].stage`, `stage_seen` | `sanctioned_only`, `tender_stage`, `work_started`, `work_stopped`, `completed`, `cancelled`, `not_known` |
| `how_known` | `how_known` | `site_visit`, `official_document`, `local_body_office`, `implementing_officer`, `assembly_answer`, `other` |
| observation kind | `kind` | `work_site_check`, `ward_sabha_visit` |
| `coverage_state` | `coverage[].state` | `available`, `partial`, `missing`, `requested`, `not_added_yet`, `later_phase` |
| `coverage_dataset` | `coverage[].dataset` | `affidavits_mla_and_mp_candidates`, `affidavits_ward_members`, `alliance_membership`, `assembly_questions`, `boundaries`, `candidates`, `council_minutes`, `criminal_cases`, `elections`, `evidence_links`, `fund_schemes`, `fund_totals`, `government_claims`, `house_and_council_terms`, `local_bodies`, `local_body_loans`, `local_body_posts`, `manifestos`, `mlas`, `mp_questions_and_attendance`, `mps`, `parties`, `place_photos`, `promises`, `results_assembly_and_lok_sabha`, `results_local_bodies`, `rti_requests`, `seats`, `site_checks`, `state_debt`, `ward_members_and_local_body_heads`, `ward_sabha_visits`, `wards`, `which_seat_each_body_or_ward_lies_in`, `works_local_plan`, `works_mla_fund`, `works_mp_fund`, `works_other_schemes`, `works_state_budget` |
| upload issue level | `issues[].level` | `reject`, `skip`, `warn`, `info` |

---

## 13. TypeScript types

For the new and changed shapes. `Fact<T>` is the fact object of 2.1; `LangMap` is
`Record<string, string>` (`en` always present for loaded text, `ml` when given).

```ts
type LangMap = Record<string, string>;

interface Fact<T> {
  value: T;
  claim_id: string | null;
  verified: boolean;
  verified_by: string | null;
  source: string | null;
  source_url: string | null;
}

interface SourceCard {
  id: string; // hash12
  type: string;
  title: LangMap | null;
  issued_by: LangMap | null;
  official_reference: string | null;
  document_on: string | null; // YYYY-MM-DD
  source_url: string | null;
}

interface Check {
  verified_fact_count: number;
  unverified_fact_count: number;
  checker_count: number;
  last_checked_at: string | null;
}

interface PlaceRef { id: string; name: LangMap; type?: string; number?: number | null }
interface PersonRef { id: string; name: LangMap; slug?: string; photo: string | null }
type PartyValue = { id: string; short_name: LangMap } | { id: null; independent: true };

// ---- declarations (4)
interface DeclarationTotals {
  movable_paise: number | null;
  immovable_paise: number | null;
  assets_paise: number | null;
  liabilities_paise: number | null;
}

interface DeclarationSummary {
  id: string;
  election: { id: string; name: LangMap; year: number } | null;
  seat: { id: string; name: LangMap; number: number | null; type: string } | null;
  filed_on: Fact<string> | null;
  age: Fact<number> | null;
  occupation: Fact<LangMap> | null;
  highest_education: Fact<string> | null;
  totals: DeclarationTotals;
  declared_case_count: Fact<number> | null;
  declared_conviction_count: Fact<number> | null;
}

interface AssetLine {
  id: string;
  kind: "movable" | "immovable" | null;
  type: string | null;
  owner: string | null;
  amount_paise: Fact<number> | null;
  description: Fact<LangMap> | null;
  is_subtotal: boolean;
}

interface LiabilityLine {
  id: string;
  type: string | null;
  owner: string | null;
  amount_paise: Fact<number> | null;
  description: Fact<LangMap> | null;
}

interface DeclaredCase {
  id: string;
  case_number: Fact<string> | null;
  court: Fact<LangMap> | null;
  police_station: Fact<LangMap> | null;
  sections: Fact<string> | null;
  declared_status: Fact<string> | null;
  convicted: Fact<boolean> | null;
  sentence: Fact<LangMap> | null;
  court_check: {
    status: Fact<string> | null;
    checked_on: string | null;
    next_hearing_on: string | null;
    judgment_on: string | null;
  } | null;
}

interface Declaration extends DeclarationSummary {
  person: PersonRef | null;
  party: Fact<PartyValue> | null;
  name_in_affidavit: Fact<string> | null;
  education: {
    id: string;
    qualification: Fact<LangMap> | null;
    institution: Fact<LangMap> | null;
    year: Fact<string> | null;
  }[];
  assets: AssetLine[];
  liabilities: LiabilityLine[];
  cases: DeclaredCase[];
  source: SourceCard | null;
  updated_at: string | null;
  check: Check | null;
}

// ---- manifestos (5)
interface Manifesto {
  id: string;
  title: Fact<LangMap> | null;
  issuer: { id: string | null; name: LangMap | null; kind: "party" | "front" | "person" | null };
  election: { id: string; name: LangMap; year: number } | null;
  scope: PlaceRef | null;
  issued_on: Fact<string> | null;
  language: Fact<string> | null;
  page_count: Fact<number> | null;
  promise_count: number;
  status_counts: Partial<Record<Status, number>>;
  source: SourceCard | null;
}

interface ManifestoDetail extends Manifesto {
  how_obtained: Fact<string> | null;
  topics: { code: string | null; label: LangMap | null; count: number }[];
  updated_at: string | null;
  check: Check | null;
}

// ---- observations (6)
interface Observation {
  id: string;
  kind: "work_site_check" | "ward_sabha_visit";
  source_kind: "our_observation";
  observed_on: Fact<string> | null;
  how_known: Fact<string> | null;
  observation: Fact<LangMap> | null;
  stage_seen: Fact<string> | null;
  work_done_pct: Fact<number> | null;
  amount_spent_stated_paise: Fact<number> | null;
  expected_on: Fact<string> | null;
  work: { id: string; title: LangMap | null } | null;
  ward: { id: string; name: LangMap | null } | null;
  sources: SourceCard[];
}

// ---- promises (8)
type Status = "no_record" | "in_progress" | "stalled" | "modified" | "completed" | "dropped";

interface Progress {
  documented_quantity: number | null;
  target_quantity: number;
  unit: string | null;
  share: number | null; // 0..1
}

interface PromiseDetailExtra {
  progress: Progress | null;
  timeline: {
    id: string;
    kind: string | null;
    event_on: Fact<string> | null;
    documented_quantity: Fact<number> | null;
    is_cumulative: Fact<boolean> | null;
    order_target: Fact<number> | null;
    work: { id: string; title: LangMap | null; status_code: Status } | null;
    source: SourceCard | null;
  }[];
  government_statements: {
    id: string;
    issued_by: Fact<LangMap> | null;
    statement: Fact<LangMap> | null;
    issued_on: Fact<string> | null;
    period_from: Fact<string> | null;
    period_to: Fact<string> | null;
    stated_figure: Fact<number> | null;
    stated_total: Fact<number> | null;
    source: SourceCard | null;
  }[];
  places: PlaceRef[];
  manifesto: { id: string; title: LangMap | null; issuer: { id: string | null; name: LangMap | null } } | null;
  manifesto_page: number | null;
  department: { id: string | null; name: LangMap } | null;
  due_on: Fact<string> | null;
  updated_at: string | null;
  check: Check | null;
}

// ---- works (9)
interface WorkDetailExtra {
  promises: { id: string; text: Fact<LangMap> | null; status: Status; manifesto_id: string | null; issuer: { id: string | null; name: LangMap | null } }[];
  site_checks: Observation[];
  location_description: Fact<LangMap> | null;
  sources: SourceCard[];
  updated_at: string | null;
  check: Check | null;
}

// ---- places (10)
interface PlaceHead {
  person: PersonRef;
  role: string;
  party: PartyValue;
}

interface CoverageEntry {
  dataset: string;
  state: "available" | "partial" | "missing" | "requested" | "not_added_yet" | "later_phase";
  last_checked_at: string;
  recorded_for: string | null;
}

interface PlaceDetailExtra {
  district: { id: string; name: LangMap } | null;
  ward_sabha_visits: Observation[];
  coverage: CoverageEntry[];
  summary: { assembly_seat_count: number /* plus the fields from v1 */ };
}

// ---- staff upload (11)
interface UploadReport {
  outcome: "loaded" | "checked_only" | "rejected" | "checks_failed";
  file: string;
  sha256: string;
  template_version: string | null;
  state: string | null;
  loaded: Record<string, number>;
  skipped: Record<string, number>;
  added: Record<string, number>;
  existing_duplicates: string[];
  new_duplicates: string[];
  chain_problems: string[];
  second_pass_added: Record<string, number>;
  issues: { level: "reject" | "skip" | "warn" | "info"; tab: string | null; row: number | null; column: string | null; message: string }[];
}
```

---

## 14. Known gaps

- **Not on the dev server yet:** needs the branch merged and deployed and alter `0017` applied.
- **No district data yet:** nothing loads district rows, so district pages and `district` fields
  stay empty on real data until they are added.
- **Government statements about a place or a manifesto** are loaded but not shown by any endpoint
  yet; only statements about a promise appear (on the promise page).
- **Observation photos** are not served until faces of private individuals are blurred.
- **Topic labels** may be `null`; use the site's own labels for topic codes.
- **Same name, two records:** a person listed twice in the sheet without a father's name stays as
  two people until an editor merges them. Always link by `id`.
- **`updated_at`** is sent as `"YYYY-MM-DD HH:MM:SS.ffffff+00:00"` (UTC, a space before the time),
  as on older endpoints. Parse it by replacing the space with `T`.
- **Uploads** use a token until staff sign-in with 2FA exists, and run while the request is open
  (no background job yet).
- **History:** `?on=` still answers `501` on every endpoint, new ones included.
