# PAP public API, version 1 (`/api/v1/`)

> Written for: developers building on the Political Accountability Platform data (the website,
> partners, researchers). You do not need to know the code.

The API is **read-only**, needs **no key**, and returns **JSON**. The one exception is
`POST /api/v1/reports`, which lets a reader report an error.

- **Dev server:** `https://pap-api.devwithpranav.in` (shared test data; not the final site).
- **Every example below is a real answer** from that server, shortened (long lists show their
  first item or two, marked by the list simply ending). The promises, works, funds, loans and
  reports examples come from synthetic test rows, because the dev server has no real rows for
  them yet; they are marked **(test data)**.
- **Data now (4 Dec 2026):** the 4 Lok Sabha seats and 14 Assembly seats of Ernakulam district, their
  MPs and MLAs, the 2019, 2021, 2024 and 2026 results, and 18 portraits. The local bodies and wards are
  those of Ernakulam Lok Sabha. See the [version history](#20-version-history).
- **What a value means:** every number and name comes from a source document. Nothing here is
  verified by a checker yet, so each sourced value shows `"verified": false` (the "?").

## Contents

1. [Quick start](#1-quick-start)
2. [The answer shape](#2-the-answer-shape)
3. [Facts: values with a source](#3-facts-values-with-a-source)
4. [Common rules](#4-common-rules): language, paging, history, caching, IDs
5. [Errors](#5-errors)
6. [Health](#6-health)
7. [Places](#7-places)
8. [People and parties](#8-people-and-parties)
9. [Elections and contests](#9-elections-and-contests)
10. [Promises](#10-promises)
11. [Works](#11-works)
12. [Funds and loans](#12-funds-and-loans)
13. [Source records](#13-source-records)
14. [Search](#14-search)
15. [Change log](#15-change-log)
16. [Overview](#16-overview)
17. [Report an error](#17-report-an-error)
18. [How status and totals are worked out](#18-how-status-and-totals-are-worked-out)
19. [Not built yet](#19-not-built-yet)
20. [Version history](#20-version-history)

---

## 1. Quick start

```bash
# Who represents the Kalamassery Assembly seat?
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/representatives"

# Search by name
curl "https://pap-api.devwithpranav.in/api/v1/search?q=kalamassery"

# Every ward of Kalamassery Municipality, with its member
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/mty:252224/wards"
```

## 2. The answer shape

Every answer, good or bad, has the same eight keys:

| Key | Meaning |
|---|---|
| `schema_version` | Version of this shape (`1.0.0`). |
| `as_of` | The date the answer was worked out (`YYYY-MM-DD`). |
| `status` | The HTTP status, repeated in the body. |
| `has_error` | `true` for a failed request. |
| `data` | The answer: an object or a list. `null` on error. |
| `error` | `null`, or `{code, message, details}`. |
| `meta` | Details about the answer: `lang`, and for lists `total`, `limit`, `offset`. |
| `links` | `self` always; `next` and `prev` on paged lists. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places?type=local_body&limit=2"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "delimitation_year": null,
      "id": "ocd-division/country:in/state:kl/gp:221041",
      "lgd_code": {
        "claim_id": "01a23f71-48f1-77aa-8d1b-7e5633de73db",
        "source": "4630a2a35250",
        "source_url": "https://secc.gov.in/getAllHhdSummaryBlockLgdReport.htm/32/555/5961",
        "value": "221041",
        "verified": false
      },
      "local_body": null,
      "local_body_count": 0,
      "local_body_type": "gp",
      "name": {
        "claim_id": "01a23f71-48ee-7272-862a-aa1185ec9092",
        "source": "8df7d165c576",
        "source_url": "https://www.sec.kerala.gov.in/public/wyr/view/108463",
        "value": {
          "en": "Alangad Grama Panchayat"
        },
        "verified": false
      },
      "number": null,
      "seat_type": null,
      "slug": "alangad",
      "type": "local_body",
      "ward_count": 24
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "next": "/api/v1/places?type=local_body&limit=2&offset=2",
    "self": "/api/v1/places?type=local_body&limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "total": 31
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 3. Facts: values with a source

A value that comes from a source document is never a bare value. It is a **fact**:

```json
{
  "value": {"en": "Kalamassery"},
  "claim_id": "01a23f71-3391-7ab4-bffb-9e293a2d6b12",
  "verified": false,
  "source": "7f86a9c07df7",
  "source_url": "https://www.ceo.kerala.gov.in/election-history"
}
```

| Field | Meaning |
|---|---|
| `value` | The value. Text is a map of language code to text (see below). |
| `claim_id` | The ID of the stored claim. It is the record of who said this, when, from which document. |
| `verified` | `false` is the **"?"**: the value was loaded from its source but no checker has verified it yet. It becomes `true` when a checker, who can see everything that was loaded, verifies the claim. |
| `source` | The short ID (12 characters) of the source record. Open it at `/api/v1/records/{source}`. |
| `source_url` | The real link of the source: the official page the value came from. `null` if there is none. |

**Text in several languages** is always a map: `{"en": "Kalamassery", "ml": "കളമശ്ശേരി"}`. Both `en` and
`ml` are stored for Kerala. A translation is part of the same record, never a second record.

**Money** is whole **paise** (1 rupee = 100 paise), so ₹35 lakh is `350000000`. Percentages are numbers
(`50` or `8.5`). **Dates** are `YYYY-MM-DD`.

**What is never shown:** phone numbers, home addresses, e-mail addresses, dates of birth. A person is
shown by name and offices only.

## 4. Common rules

### Language: `?lang=en|ml`
`lang` is `en` or `ml` and only decides which language `meta.lang` reports. Any other value is a `400`.
Both languages are always inside the text maps.

### Paging: `?limit=&offset=`
Lists accept `limit` (1 to 100, default 50) and `offset` (0 or more). A value outside the range is a
`400`; it is never silently changed. A paged list's `meta` has `total`, `limit` and `offset`, and
`links` has `next` and `prev` when there is more.

### Order
Lists use the official order (for example seat number) or alphabetical order. Nothing is ranked by a
score. (Search's `score` only says how close a name is to what was typed.)

### History: `?on=YYYY-MM-DD`
"As it was on that date" is **not built yet**. Any endpoint that cannot answer it returns `501` if
you send `on`.

### People filters: `?place=&year=&tenure=&election_type=`
The endpoints that list people, representatives, parties' holders, elections and contests share these
filters (each endpoint's section says which it takes).

| Param | Meaning |
|---|---|
| `place` | A place ID; includes the places inside it. Several places: a comma list (`place=<id1>,<id2>`) or the param repeated; a row in **any** of them matches. At most 20; an unknown ID is a `404`. On `contests`, each ID is a seat and matches exactly. |
| `year` | Four digits, for example `2022`: everyone who held office at any point in that year. |
| `tenure` | `first-last`, for example `2025-2030`: everyone whose term overlaps those years. |
| `election_type` | `assembly`, `lok_sabha` or `local_body`. |

- Without `year` or `tenure` a list shows **current holders only**, as before. With either, it also
  lists **past terms**; each row says which term (`term`, `is_current`).
- Send `year` or `tenure`, not both. A bad value (`year=22`, `tenure=2030-2025`, an unknown
  `election_type`) is a `400`.
- A term's years come from its term key: a council key is a range (`2025-2030`); an assembly or Lok
  Sabha key is the election year and the term runs five years from it (`2021` is 2021 to 2026), so in
  2026 both the 2021 and 2026 assemblies match. End dates are not stored yet.
- For `elections` and `contests`, `year` and `tenure` match the election year (inside the range).
  An election's `type` keeps the ECI kind (`ac_general`, `pc_general`); `election_type=assembly`
  matches every `ac_…` type and `lok_sabha` every `pc_…` type.
  `local_body` elections are not loaded yet, so that type returns nothing there.

### Caching
Every successful `GET` has `Cache-Control: public, max-age=60, stale-while-revalidate=300` and an
`ETag`. Send the ETag back in `If-None-Match` and you get `304` with no body when nothing changed.
Health and error answers are `no-store`.

### IDs in URLs
IDs are stable, never reused and are **not** numbers:

| Thing | Example ID |
|---|---|
| Place (seat, body, ward) | `ocd-division/country:in/state:kl/delimitation:2008/ac:77` |
| Local body | `ocd-division/country:in/state:kl/mty:252224` |
| Ward | `ocd-division/country:in/state:kl/mty:252224/delimitation:2025/ward:32` |
| Person | `pap-person:01a23f71-374f-75db-a559-e767e7787fcf` |
| Party | `pap-party:in/inc` |
| Election | `pap-election:eci/kl/2026-04/ac-general` |
| Source record | `pap-src:link:a1fb2b…` (use its first 12 characters, `a1fb2bafad0a`, in URLs) |

Place IDs contain `/` and `:`; put them in the path as they are. Other IDs may be percent-encoded
(`/` as `%2F`, `#` as `%23`). Use the `id` exactly as an answer gave it.

## 5. Errors

An error has `has_error: true`, `data: null`, and an `error` with a fixed `code`:

| `status` | `code` | When |
|---|---|---|
| 400 | `bad_request` | A parameter is wrong (bad `limit`, bad `lang`, unknown `status`, missing required value). `error.message` says which. |
| 403 | `forbidden` | Not allowed (for example a refused cross-site request). |
| 404 | `not_found` | No such record or address. |
| 405 | `method_not_allowed` | Wrong method (for example `POST` on a read endpoint). |
| 429 | `too_many_requests` | Too many report submissions; see `Retry-After`. |
| 501 | `not_implemented` | `?on=` history is not built yet. |
| 503 | `unavailable` | A dependency is not answering (health check). |
| 500 | `server_error` | A fault on our side. The message never contains internals. |

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places?limit=500"
```

Response `400`:

```json
{
  "as_of": "2026-12-04",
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

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/nope"
```

Response `404`:

```json
{
  "as_of": "2026-12-04",
  "data": null,
  "error": {
    "code": "not_found",
    "details": null,
    "message": "No place with this ID."
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/places/ocd-division/nope"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 404
}
```

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places?on=2020-01-01"
```

Response `501`:

```json
{
  "as_of": "2026-12-04",
  "data": null,
  "error": {
    "code": "not_implemented",
    "details": null,
    "message": "History (?on=YYYY-MM-DD) is not available yet; values are as of today."
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/places?on=2020-01-01"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 501
}
```

```bash
curl -X POST "https://pap-api.devwithpranav.in/api/v1/places"
```

Response `405`:

```json
{
  "as_of": "2026-12-04",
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

## 6. Health

Used by the host to check the service. Not cached.

| Endpoint | Meaning |
|---|---|
| `GET /health/` | The process is alive. |
| `GET /health/ready/` | It can reach its database. `503` if not. |

```bash
curl "https://pap-api.devwithpranav.in/health/ready/"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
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

## 7. Places

A place is a Lok Sabha seat, an Assembly seat, a local body or a ward. **Seats and local bodies overlap;
they do not nest.** A ward and a body can lie in more than one Assembly seat.

### `GET /api/v1/places`
List places. Filters (all optional): `type` = `lok_sabha_constituency`, `assembly_constituency`,
`local_body` or `ward`; `parent` = a place ID (its direct children); `q` = text in the name.
Paged. Ordered by type, then number, then name.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places?type=local_body&limit=2"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "delimitation_year": null,
      "id": "ocd-division/country:in/state:kl/gp:221041",
      "lgd_code": {
        "claim_id": "01a23f71-48f1-77aa-8d1b-7e5633de73db",
        "source": "4630a2a35250",
        "source_url": "https://secc.gov.in/getAllHhdSummaryBlockLgdReport.htm/32/555/5961",
        "value": "221041",
        "verified": false
      },
      "local_body": null,
      "local_body_count": 0,
      "local_body_type": "gp",
      "name": {
        "claim_id": "01a23f71-48ee-7272-862a-aa1185ec9092",
        "source": "8df7d165c576",
        "source_url": "https://www.sec.kerala.gov.in/public/wyr/view/108463",
        "value": {
          "en": "Alangad Grama Panchayat"
        },
        "verified": false
      },
      "number": null,
      "seat_type": null,
      "slug": "alangad",
      "type": "local_body",
      "ward_count": 24
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "next": "/api/v1/places?type=local_body&limit=2&offset=2",
    "self": "/api/v1/places?type=local_body&limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "total": 31
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/places/{id}`
The page of one place: name, number, official code, who represents it now, its seats, counts of
local bodies, wards, works and promises, and the check state.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "assembly_seats": [],
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 1,
      "verified_fact_count": 0
    },
    "delimitation_year": 2008,
    "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
    "lgd_code": null,
    "local_body": null,
    "local_body_type": null,
    "lok_sabha_seat": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
      "name": {
        "en": "Ernakulam"
      },
      "number": 12
    },
    "name": {
      "claim_id": "01a23f71-3391-7ab4-bffb-9e293a2d6b12",
      "source": "7f86a9c07df7",
      "source_url": "https://www.ceo.kerala.gov.in/election-history",
      "value": {
        "en": "Kalamassery"
      },
      "verified": false
    },
    "number": 77,
    "representatives": [
      {
        "for_place": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam"
          },
          "number": 12,
          "type": "lok_sabha_constituency"
        },
        "level": "mp",
        "party": {
          "claim_id": "01a23f71-390a-77ef-9317-027579527573",
          "source": "1ee42c856add",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": false
        },
        "person": {
          "id": "pap-person:01a23f71-3820-752d-a629-efe5e0b1d264",
          "name": {
            "en": "Hibi Eden",
            "ml": "ഹൈബി ഈഡൻ"
          },
          "photo": "https://pap-media.devwithpranav.in/e7b240c0a023f0e5419525c48a75a02a5fa7ed8c58150cda418d95257505f674.webp",
          "slug": "hibi-eden"
        },
        "portfolio": {
          "claim_id": "01a23f71-390c-7d67-9702-83183bc3826c",
          "source": "fe0c7e37ce8f",
          "source_url": "https://sansad.in/ls/members",
          "value": {
            "en": "Member of Parliament (18th Lok Sabha)"
          },
          "verified": false
        },
        "role": "mp",
        "start_on": {
          "claim_id": "01a23f71-390c-7f34-8209-4e41153c331f",
          "source": "fe0c7e37ce8f",
          "source_url": "https://sansad.in/ls/members",
          "value": "2024-06-04",
          "verified": false
        },
        "term": "2024"
      }
    ],
    "seat_type": "ac",
    "slug": "kalamassery",
    "summary": {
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
        "spent_paise": null
      },
      "moving_promise_count": 0,
      "people_in_office": 168,
      "promise_count": 0,
      "ward_count": 164,
      "work_count": 0
    },
    "type": "assembly_constituency",
    "updated_at": "2026-12-04 05:05:13.069872+00:00"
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

### `GET /api/v1/places/{id}/representatives`
Who represents the place now. Optional `level` = `all` (default) or a comma list of `mp`, `mla`,
`local_body_head`, `ward_member`. Also takes `year`, `tenure` and `election_type` (see "People
filters"): with a year or tenure it lists who held those posts then, past terms too, and each row
has `term`, `is_current` and `end_on`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/representatives"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "for_place": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
        "name": {
          "en": "Ernakulam"
        },
        "number": 12,
        "type": "lok_sabha_constituency"
      },
      "level": "mp",
      "party": {
        "claim_id": "01a23f71-390a-77ef-9317-027579527573",
        "source": "1ee42c856add",
        "source_url": "https://www.eci.gov.in/statistical-reports",
        "value": {
          "id": "pap-party:in/inc",
          "short_name": {
            "en": "INC"
          }
        },
        "verified": false
      },
      "person": {
        "id": "pap-person:01a23f71-3820-752d-a629-efe5e0b1d264",
        "name": {
          "en": "Hibi Eden",
          "ml": "ഹൈബി ഈഡൻ"
        },
        "photo": "https://pap-media.devwithpranav.in/e7b240c0a023f0e5419525c48a75a02a5fa7ed8c58150cda418d95257505f674.webp",
        "slug": "hibi-eden"
      },
      "portfolio": {
        "claim_id": "01a23f71-390c-7d67-9702-83183bc3826c",
        "source": "fe0c7e37ce8f",
        "source_url": "https://sansad.in/ls/members",
        "value": {
          "en": "Member of Parliament (18th Lok Sabha)"
        },
        "verified": false
      },
      "role": "mp",
      "start_on": {
        "claim_id": "01a23f71-390c-7f34-8209-4e41153c331f",
        "source": "fe0c7e37ce8f",
        "source_url": "https://sansad.in/ls/members",
        "value": "2024-06-04",
        "verified": false
      },
      "term": "2024"
    },
    {
      "for_place": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Kalamassery"
        },
        "number": 77,
        "type": "assembly_constituency"
      },
      "level": "mla",
      "party": {
        "claim_id": "01a23f71-38d2-7964-89e2-3b5def6b412f",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": {
          "id": "pap-party:in/iuml",
          "short_name": {
            "en": "IUML"
          }
        },
        "verified": false
      },
      "person": {
        "id": "pap-person:01a23f71-3604-75f2-86a0-b3034df6307f",
        "name": {
          "en": "V.E Abdul Gafoor",
          "ml": "വി.ഇ. അബ്ദുൽ ഗഫൂർ"
        },
        "photo": "https://pap-media.devwithpranav.in/d3eb5cf97d03893d27b502a9a655b4d4c4242b0d41868d7ab56ad503979f915d.jpg",
        "slug": "v-e-abdul-gafoor"
      },
      "portfolio": {
        "claim_id": "01a23f71-38d4-74a6-840e-cbee9a960010",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": {
          "en": "Minister for Fisheries & Social Justice M (F & SJ)"
        },
        "verified": false
      },
      "role": "mla",
      "start_on": {
        "claim_id": "01a23f71-38d3-788e-893b-a28f1dec9a19",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": "2026-05-21",
        "verified": false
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
A local body's ward grid: ward number, ID, member and party. Ordered by ward number; wards that share a
number are ordered by ID.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/mty:252224/wards"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "id": "ocd-division/country:in/state:kl/mty:252224/delimitation:2025/ward:1",
      "member": {
        "id": "pap-person:01a23f71-3f70-7224-b309-125c5d932617",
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
        "id": "pap-person:01a23f71-3f78-70df-84ba-42ce03f271cf",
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
Seats per party in a local council (the latest term), with the majority needed. Independents have no
party (`"independent": true`).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/mty:252224/composition"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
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
A seat's terms, newest first, with who held it.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/places/ocd-division/country:in/state:kl/delimitation:2008/ac:77/terms"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "is_current": true,
      "party": {
        "claim_id": "01a23f71-38d2-7964-89e2-3b5def6b412f",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": {
          "id": "pap-party:in/iuml",
          "short_name": {
            "en": "IUML"
          }
        },
        "verified": false
      },
      "person": {
        "id": "pap-person:01a23f71-3604-75f2-86a0-b3034df6307f",
        "name": {
          "en": "V.E Abdul Gafoor",
          "ml": "വി.ഇ. അബ്ദുൽ ഗഫൂർ"
        },
        "slug": "v-e-abdul-gafoor"
      },
      "role": "mla",
      "start_on": {
        "claim_id": "01a23f71-38d3-788e-893b-a28f1dec9a19",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": "2026-05-21",
        "verified": false
      },
      "term": "2026"
    },
    {
      "is_current": false,
      "party": {
        "claim_id": "01a23f71-38a7-7f02-9f82-0864092444ca",
        "source": "7f86a9c07df7",
        "source_url": "https://www.ceo.kerala.gov.in/election-history",
        "value": {
          "id": "pap-party:in/cpi_m",
          "short_name": {
            "en": "CPI(M)"
          }
        },
        "verified": false
      },
      "person": {
        "id": "pap-person:01a23f71-33a2-7840-9777-363cf51a7e22",
        "name": {
          "en": "P. RAJEEVE"
        },
        "slug": "p-rajeeve"
      },
      "role": "mla",
      "start_on": null,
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
The contests of one seat (see [Elections and contests](#9-elections-and-contests)).

## 8. People and parties

**Portrait: `photo`.** A person shown by the people directory, a place's representatives, a party's
office holders and the person page has a `photo` field: a link to the portrait (for example
`https://pap-media.devwithpranav.in/<sha256>.webp`), or `null` when there is none. It is a plain link,
not a sourced fact: it has no `claim_id` or `verified`. The file name is the SHA-256 of the image, so a
changed picture gets a new link. Portraits are shown on the dev server only until their licence and
credit are recorded (decision D1); a production site will return `null` until then. Other places that
show a person (terms of a seat, contest results) do not carry `photo` yet.

### `GET /api/v1/people`
The directory of people in office. Optional: `level` (`mp`, `mla`, `local_body_head`, `ward_member`),
`party` (a party ID, or `independent`), `place` (a place ID; includes places inside it), and the
shared `year`, `tenure` and `election_type` (see "People filters"; `year`/`tenure` add past terms).
Paged. Ordered by level, then name (newest term first for the same person).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/people?level=mla&limit=2"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "end_on": null,
      "is_current": true,
      "level": "mla",
      "local_body": null,
      "party": {
        "claim_id": "01a23f71-38f5-78a1-82cc-324815cb0c1a",
        "source": "373d5591e884",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": {
          "id": "pap-party:in/inc",
          "short_name": {
            "en": "INC"
          }
        },
        "verified": false
      },
      "person": {
        "id": "pap-person:01a23f71-374f-75db-a559-e767e7787fcf",
        "name": {
          "en": "T .J. Vinod",
          "ml": "ടി.ജെ. വിനോദ്"
        },
        "photo": "https://pap-media.devwithpranav.in/abb01f0a93b456ed0d2981fbf8ec8291cf062bce9b81a8733e5251ca3f9dca2c.webp",
        "slug": "t-j-vinod"
      },
      "place": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:82",
        "name": {
          "en": "Ernakulam"
        },
        "number": 82,
        "type": "assembly_constituency"
      },
      "portfolio": null,
      "role": "mla",
      "start_on": {
        "claim_id": "01a23f71-38f6-7b5e-8e00-671866303130",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": "2026-05-21",
        "verified": false
      },
      "term": "2026"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "next": "/api/v1/people?level=mla&limit=2&offset=2",
    "self": "/api/v1/people?level=mla&limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "total": 14
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/people/{id}`
One person: offices held (current and past), elections stood in, and the check state. Affidavit data
appears only as declared in the affidavit; criminal cases are shown only as declared, with
"A pending case is not a conviction." `coverage.works` is `available` when the person proposed a work,
`coverage.promises` when a manifesto the person issued has promises, and `not_added_yet` otherwise.
`coverage.affidavits` is `not_added_yet` until affidavits are loaded.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/people/pap-person:01a23f71-374f-75db-a559-e767e7787fcf"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "affidavits": [],
    "check": {
      "checker_count": 0,
      "last_checked_at": null,
      "unverified_fact_count": 3,
      "verified_fact_count": 0
    },
    "coverage": {
      "affidavits": "not_added_yet",
      "promises": "not_added_yet",
      "works": "not_added_yet"
    },
    "elections": [
      {
        "contest_id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:82",
        "declared_winner": true,
        "election": {
          "id": "pap-election:eci/kl/2026-04/ac-general",
          "name": {
            "en": "Kerala Assembly election 2026"
          },
          "year": 2026
        },
        "party": {
          "claim_id": "01a23f71-3753-7698-9601-10e214a2d763",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": false
        },
        "position": 1,
        "seat": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:82",
          "name": {
            "en": "Ernakulam"
          },
          "number": 82,
          "type": "ac"
        },
        "vote_share_pct": 56.9,
        "votes": {
          "claim_id": "01a23f71-3752-7a93-89ea-babb1132fd01",
          "source": "373d5591e884",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 61296,
          "verified": false
        }
      }
    ],
    "gender": {
      "claim_id": "01a23f71-3756-7c07-b1b9-9f3f9cfeae2b",
      "source": "392c817257bf",
      "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
      "value": "male",
      "verified": false
    },
    "id": "pap-person:01a23f71-374f-75db-a559-e767e7787fcf",
    "name": {
      "en": {
        "claim_id": "01a23f71-38f7-7efc-86cd-252759e4d3e2",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": "T .J. Vinod",
        "verified": false
      },
      "ml": {
        "claim_id": "01a23f71-38f8-7afc-a017-685d36933e64",
        "source": "6a73424b8abc",
        "source_url": "https://www.niyamasabha.org/codes/members.htm",
        "value": "ടി.ജെ. വിനോദ്",
        "verified": false
      }
    },
    "offices": [
      {
        "end_on": null,
        "is_current": true,
        "level": "mla",
        "party": {
          "claim_id": "01a23f71-38f5-78a1-82cc-324815cb0c1a",
          "source": "373d5591e884",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": false
        },
        "place": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:82",
          "name": {
            "en": "Ernakulam"
          },
          "number": 82,
          "type": "assembly_constituency"
        },
        "portfolio": null,
        "role": "mla",
        "start_on": {
          "claim_id": "01a23f71-38f6-7b5e-8e00-671866303130",
          "source": "6a73424b8abc",
          "source_url": "https://www.niyamasabha.org/codes/members.htm",
          "value": "2026-05-21",
          "verified": false
        },
        "term": "2026"
      }
    ],
    "photo": "https://pap-media.devwithpranav.in/abb01f0a93b456ed0d2981fbf8ec8291cf062bce9b81a8733e5251ca3f9dca2c.webp",
    "slug": "t-j-vinod",
    "updated_at": "2026-12-04 05:05:13.069872+00:00"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/people/pap-person:01a23f71-374f-75db-a559-e767e7787fcf"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/parties`
Every party, alphabetical, with its seats. Optional `place` narrows the seats to that place.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/parties"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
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
    "total": 25
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/parties/{id}`
One party: its seats and its current MPs, MLAs and local body heads. The party ID contains a `/`
(`pap-party:in/inc`); put it in the path as it is. `place`, `year`, `tenure` and `election_type`
narrow `representatives` (see "People filters"); `seats` stay as they are today.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/parties/pap-party:in/inc"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "id": "pap-party:in/inc",
    "name": {
      "claim_id": "01a23ccc-f48a-7d70-b4c2-72ed150044cb",
      "source": "7f86a9c07df7",
      "source_url": "https://www.ceo.kerala.gov.in/election-history",
      "value": {
        "en": "INC"
      },
      "verified": false
    },
    "representatives": [
      {
        "end_on": null,
        "is_current": true,
        "level": "mp",
        "party": {
          "claim_id": "01a23ccc-fd22-7ab9-b893-aca13d1d5dab",
          "source": "1ee42c856add",
          "source_url": "https://www.eci.gov.in/statistical-reports",
          "value": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "verified": false
        },
        "person": {
          "id": "pap-person:01a23ccc-fbea-7c31-b80e-a95616116af2",
          "name": {
            "en": "Hibi Eden",
            "ml": "ഹൈബി ഈഡൻ"
          }
        },
        "place": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
          "name": {
            "en": "Ernakulam"
          },
          "number": 12,
          "type": "lok_sabha_constituency"
        },
        "portfolio": {
          "claim_id": "01a23ccc-fd25-74a7-9de7-418a33da18cb",
          "source": "fe0c7e37ce8f",
          "source_url": "https://sansad.in/ls/members",
          "value": {
            "en": "Member of Parliament (18th Lok Sabha)"
          },
          "verified": false
        },
        "role": "mp",
        "start_on": {
          "claim_id": "01a23ccc-fd24-72bc-aaa0-8433c0d5d789",
          "source": "fe0c7e37ce8f",
          "source_url": "https://sansad.in/ls/members",
          "value": "2024-06-04",
          "verified": false
        },
        "term": "2024"
      }
    ],
    "seats": {
      "local_body_head": 7,
      "mla": 6,
      "mp": 1,
      "ward_member": 406
    },
    "short_name": {
      "claim_id": "01a23ccc-f48a-7d70-b4c2-72ed150044cb",
      "source": "7f86a9c07df7",
      "source_url": "https://www.ceo.kerala.gov.in/election-history",
      "value": {
        "en": "INC"
      },
      "verified": false
    },
    "slug": "inc"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/parties/pap-party:in/inc"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 9. Elections and contests

### `GET /api/v1/elections`
The elections we hold results for. Optional: `election_type`, `year`, `tenure` (see "People filters").

```bash
curl "https://pap-api.devwithpranav.in/api/v1/elections"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "authority": "eci",
      "count_on": "2026-05-05",
      "id": "pap-election:eci/kl/2026-04/ac-general",
      "name": {
        "en": "Kerala Assembly election 2026"
      },
      "type": "ac_general",
      "year": 2026
    },
    {
      "authority": "eci",
      "count_on": "2024-06-04",
      "id": "pap-election:eci/in/2024-04/pc-general",
      "name": {
        "en": "Lok Sabha election 2024"
      },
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
    "total": 4
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/elections/{id}`
One election with its contests (one per seat).

```bash
curl "https://pap-api.devwithpranav.in/api/v1/elections/pap-election:eci%2Fkl%2F2026-04%2Fac-general"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "authority": "eci",
    "contests": [
      {
        "election": {
          "count_on": "2026-05-05",
          "id": "pap-election:eci/kl/2026-04/ac-general",
          "name": {
            "en": "Kerala Assembly election 2026"
          },
          "year": 2026
        },
        "electors": {
          "claim_id": "01a23f71-3655-7ec1-b233-ded2fd647a3a",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 197775,
          "verified": false
        },
        "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "margin_pct_points": 9.99,
        "margin_votes": 16312,
        "nota_votes": {
          "claim_id": "01a23f71-3655-756c-abce-50d2a834b2c8",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 1319,
          "verified": false
        },
        "rejected_votes": {
          "claim_id": "01a23f71-3656-76a7-a181-d6afb53afaa8",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 133,
          "verified": false
        },
        "seat": {
          "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
          "name": {
            "en": "Kalamassery"
          },
          "number": 77,
          "type": "ac"
        },
        "tendered_votes": {
          "claim_id": "01a23f71-3657-71af-ade8-896f5f332e04",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 0,
          "verified": false
        },
        "turnout_pct": 82.66,
        "valid_votes": {
          "claim_id": "01a23f71-3656-704e-a834-bd414651af81",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 162026,
          "verified": false
        },
        "valid_votes_calculated": 162026,
        "votes_polled": {
          "claim_id": "01a23f71-3657-774b-adaa-734bdccd59f1",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 163478,
          "verified": false
        }
      }
    ],
    "count_on": "2026-05-05",
    "id": "pap-election:eci/kl/2026-04/ac-general",
    "name": {
      "en": "Kerala Assembly election 2026"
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
Contests. Optional: `election` (an election ID), `place` (a place ID), `year` (four digits; anything
else is a `400`), `tenure` and `election_type` (see "People filters").

```bash
curl "https://pap-api.devwithpranav.in/api/v1/contests?place=ocd-division/country:in/state:kl/delimitation:2008/ac:77&limit=1"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "candidates": [
        {
          "age_at_election": {
            "claim_id": "01a23f71-360b-7f53-aa2e-df071b7a7198",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": 49,
            "verified": false
          },
          "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a23f71-3604-75f2-86a0-b3034df6307f",
          "declared_winner": {
            "claim_id": "01a23f71-3608-71c2-8823-ad332b59cdea",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": true,
            "verified": false
          },
          "evm_votes": {
            "claim_id": "01a23f71-3605-765b-86d8-d8c221bb3622",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 79661,
            "verified": false
          },
          "name_on_ballot": {
            "claim_id": "01a23f71-3608-7b4f-9ae3-3f540569663a",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "Adv. V E Abdul Gafoor",
            "verified": false
          },
          "party": {
            "claim_id": "01a23f71-3609-7df0-906e-21df0608983a",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": {
              "id": "pap-party:in/iuml",
              "short_name": {
                "en": "IUML"
              }
            },
            "verified": false
          },
          "person": {
            "id": "pap-person:01a23f71-3604-75f2-86a0-b3034df6307f",
            "name": {
              "en": "V.E Abdul Gafoor",
              "ml": "വി.ഇ. അബ്ദുൽ ഗഫൂർ"
            },
            "slug": "v-e-abdul-gafoor"
          },
          "position": 1,
          "postal_votes": {
            "claim_id": "01a23f71-3606-77d4-82e4-d377abd9119e",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 945,
            "verified": false
          },
          "symbol": {
            "claim_id": "01a23f71-360a-7a29-a2e0-b56a5c8b87d2",
            "source": "392c817257bf",
            "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
            "value": "\"Ladder\"",
            "verified": false
          },
          "vote_share_pct": 49.35,
          "votes": {
            "claim_id": "01a23f71-3607-7379-bda0-64e54ffaadb8",
            "source": "1ecd2e7efb23",
            "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
            "value": 80606,
            "verified": false
          }
        }
      ],
      "election": {
        "count_on": "2026-05-05",
        "id": "pap-election:eci/kl/2026-04/ac-general",
        "name": {
          "en": "Kerala Assembly election 2026"
        },
        "year": 2026
      },
      "electors": {
        "claim_id": "01a23f71-3655-7ec1-b233-ded2fd647a3a",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 197775,
        "verified": false
      },
      "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "margin_pct_points": 9.99,
      "margin_votes": 16312,
      "nota_votes": {
        "claim_id": "01a23f71-3655-756c-abce-50d2a834b2c8",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 1319,
        "verified": false
      },
      "rejected_votes": {
        "claim_id": "01a23f71-3656-76a7-a181-d6afb53afaa8",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 133,
        "verified": false
      },
      "seat": {
        "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
        "name": {
          "en": "Kalamassery"
        },
        "number": 77,
        "type": "ac"
      },
      "tendered_votes": {
        "claim_id": "01a23f71-3657-71af-ade8-896f5f332e04",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 0,
        "verified": false
      },
      "turnout_pct": 82.66,
      "valid_votes": {
        "claim_id": "01a23f71-3656-704e-a834-bd414651af81",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 162026,
        "verified": false
      },
      "valid_votes_calculated": 162026,
      "votes_polled": {
        "claim_id": "01a23f71-3657-774b-adaa-734bdccd59f1",
        "source": "1ecd2e7efb23",
        "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
        "value": 163478,
        "verified": false
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/contests?place=ocd-division/country:in/state:kl/delimitation:2008/ac:77&limit=1"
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
One contest with every candidate. Candidates are ordered by votes. Votes, vote share and margins are
worked out from the stored votes when asked, never stored. A `#` in the ID must be sent as `%23`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/contests/pap-contest:eci/kl/2026-04/ac-general%23ocd-division/country:in/state:kl/delimitation:2008/ac:77"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "candidates": [
      {
        "age_at_election": {
          "claim_id": "01a23ccc-f7cb-7807-964b-f64603723742",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": 49,
          "verified": false
        },
        "candidacy_id": "pap-candidacy:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77#pap-person:01a23ccc-f7c2-7308-bda1-1a9fbc1bff4c",
        "declared_winner": {
          "claim_id": "01a23ccc-f7c8-7f90-accc-4782d877b998",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": true,
          "verified": false
        },
        "evm_votes": {
          "claim_id": "01a23ccc-f7c5-7204-9ca9-a3f631df7859",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 79661,
          "verified": false
        },
        "name_on_ballot": {
          "claim_id": "01a23ccc-f7c9-7602-b84b-ed00dd4112e5",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": "Adv. V E Abdul Gafoor",
          "verified": false
        },
        "party": {
          "claim_id": "01a23ccc-f7ca-72dc-9b86-d793e25cc91c",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": {
            "id": "pap-party:in/iuml",
            "short_name": {
              "en": "IUML"
            }
          },
          "verified": false
        },
        "person": {
          "id": "pap-person:01a23ccc-f7c2-7308-bda1-1a9fbc1bff4c",
          "name": {
            "en": "V.E Abdul Gafoor",
            "ml": "വി.ഇ. അബ്ദുൽ ഗഫൂർ"
          },
          "slug": "v-e-abdul-gafoor"
        },
        "position": 1,
        "postal_votes": {
          "claim_id": "01a23ccc-f7c6-71c7-8626-bbed16f6de72",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 945,
          "verified": false
        },
        "symbol": {
          "claim_id": "01a23ccc-f7ca-733d-ab65-be72f7daa284",
          "source": "392c817257bf",
          "source_url": "https://www.ceo.kerala.gov.in/elections/legislative-assembly-2026",
          "value": "\"Ladder\"",
          "verified": false
        },
        "vote_share_pct": 49.35,
        "votes": {
          "claim_id": "01a23ccc-f7c7-7a23-a39d-f6bc9ac411ad",
          "source": "1ecd2e7efb23",
          "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
          "value": 80606,
          "verified": false
        }
      }
    ],
    "election": {
      "count_on": "2026-05-05",
      "id": "pap-election:eci/kl/2026-04/ac-general",
      "name": {
        "en": "Kerala Assembly election 2026"
      },
      "year": 2026
    },
    "electors": {
      "claim_id": "01a23ccc-f85f-7dbd-bb46-5acc9ad21475",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 197775,
      "verified": false
    },
    "id": "pap-contest:eci/kl/2026-04/ac-general#ocd-division/country:in/state:kl/delimitation:2008/ac:77",
    "margin_pct_points": 9.99,
    "margin_votes": 16312,
    "nota_votes": {
      "claim_id": "01a23ccc-f85e-705f-9dd6-28d0d9920977",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 1319,
      "verified": false
    },
    "rejected_votes": {
      "claim_id": "01a23ccc-f863-7a88-85ac-fd20bb5b2fbb",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 133,
      "verified": false
    },
    "seat": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Kalamassery"
      },
      "number": 77,
      "type": "ac"
    },
    "tendered_votes": {
      "claim_id": "01a23ccc-f866-7949-872c-c5fc56cacbfc",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 0,
      "verified": false
    },
    "turnout_pct": 82.66,
    "valid_votes": {
      "claim_id": "01a23ccc-f861-755e-8f95-4e186bf8b402",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 162026,
      "verified": false
    },
    "valid_votes_calculated": 162026,
    "votes_polled": {
      "claim_id": "01a23ccc-f865-7af0-a095-a7e90b585eaf",
      "source": "1ecd2e7efb23",
      "source_url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results",
      "value": 163478,
      "verified": false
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

## 10. Promises

**(test data)** The dev server has no promises yet; its answers are empty lists with correct totals.

### `GET /api/v1/promises`
Promises. Optional: `place` (a place ID; includes places inside it), `manifesto`, `topic`, `status`
(see [statuses](#18-how-status-and-totals-are-worked-out)). Paged. `meta.status_counts` counts the
matches by status.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/promises?place=ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1&limit=2"
```

Response `200` **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "evidence_count": 1,
      "id": "pap-promise:test/m1/1",
      "issuer": {
        "id": "pap-party:in/aaa",
        "name": {
          "en": "AAA"
        }
      },
      "manifesto_id": "pap-manifesto:test/m1",
      "number": 1,
      "status": "in_progress",
      "target_quantity": null,
      "target_unit": null,
      "text": {
        "claim_id": "01a23f89-f337-70c9-aa39-3222c96ffbde",
        "source": "6c6c430078d6",
        "source_url": "https://example.test/order.pdf",
        "value": {
          "en": "Promise 1"
        },
        "verified": false
      },
      "topic": {
        "code": "roads",
        "label": {
          "en": "Roads and transport"
        }
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/promises?place=ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1&limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "status_counts": {
      "in_progress": 1
    },
    "total": 1
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/promises/{id}`
One promise with the works linked to it and their computed status.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/promises/pap-promise:test/m1/1"
```

Response `200` **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "evidence": [
      {
        "status_code": "in_progress",
        "title": {
          "en": "Kalamassery road repair"
        },
        "work_id": "pap-work:test/road-1"
      }
    ],
    "evidence_count": 1,
    "id": "pap-promise:test/m1/1",
    "issuer": {
      "id": "pap-party:in/aaa",
      "name": {
        "en": "AAA"
      }
    },
    "manifesto_id": "pap-manifesto:test/m1",
    "number": 1,
    "status": "in_progress",
    "target_quantity": null,
    "target_unit": null,
    "text": {
      "claim_id": "01a23f89-f337-70c9-aa39-3222c96ffbde",
      "source": "6c6c430078d6",
      "source_url": "https://example.test/order.pdf",
      "value": {
        "en": "Promise 1"
      },
      "verified": false
    },
    "topic": {
      "code": "roads",
      "label": {
        "en": "Roads and transport"
      }
    }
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

## 11. Works

**(test data)** A work is a project (a road repair, a building). Its status and money are worked out
from its official orders and payments.

### `GET /api/v1/works`
Works. Optional: `place` (or `local_body`), `status`, `fund` (a scheme ID or group), `fy` (a financial
year: `2025` or `2025-26`), `category`. Paged. `meta.totals.sanctioned_paise` is the sum over every match,
not just the page. Statewide works that span seats are left out of every place total.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/works?place=ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1&limit=2"
```

Response `200` **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "carried_out_by": null,
      "category": "road",
      "due_on": "2027-06-22",
      "financial_year_start": 2025,
      "fund": {
        "group": "mla_fund",
        "id": "pap-scheme:test/ads",
        "name": {
          "en": "Area Development Scheme (MLA fund)"
        }
      },
      "id": "pap-work:test/road-1",
      "is_multi_seat": false,
      "project_reference": null,
      "proposed_by": null,
      "released_paise": 200000000,
      "sanctioned_paise": 350000000,
      "spent_paise": 150000000,
      "spent_pct_of_released": 75,
      "status": "in_progress",
      "title": {
        "claim_id": "01a23f89-f31e-7712-8457-174fe7072205",
        "source": "6c6c430078d6",
        "source_url": "https://example.test/order.pdf",
        "value": {
          "en": "Kalamassery road repair"
        },
        "verified": false
      }
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/works?place=ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1&limit=2"
  },
  "meta": {
    "lang": "en",
    "limit": 2,
    "offset": 0,
    "total": 1,
    "totals": {
      "sanctioned_paise": 350000000
    }
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/works/{id}`
One work with its paper trail (each order or payment, with its source) and its places.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/works/pap-work:test/road-1"
```

Response `200` **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "carried_out_by": null,
    "category": "road",
    "due_on": "2027-06-22",
    "financial_year_start": 2025,
    "fund": {
      "group": "mla_fund",
      "id": "pap-scheme:test/ads",
      "name": {
        "en": "Area Development Scheme (MLA fund)"
      }
    },
    "id": "pap-work:test/road-1",
    "is_multi_seat": false,
    "paper_trail": [
      {
        "amount_paise": {
          "claim_id": "01a23f89-f327-7ce6-a825-8faa52bcace6",
          "source": "6c6c430078d6",
          "source_url": "https://example.test/order.pdf",
          "value": 350000000,
          "verified": false
        },
        "on": "2025-04-01",
        "order_reference": "GO a",
        "source": "6c6c430078d6",
        "source_url": "https://example.test/order.pdf",
        "stage": null,
        "type": "administrative_sanction"
      },
      {
        "amount_paise": {
          "claim_id": "01a23f89-f32b-70e3-8d1a-2395a8e33cdc",
          "source": "6c6c430078d6",
          "source_url": "https://example.test/order.pdf",
          "value": 200000000,
          "verified": false
        },
        "on": "2025-06-01",
        "order_reference": "GO b",
        "source": "6c6c430078d6",
        "source_url": "https://example.test/order.pdf",
        "stage": null,
        "type": "release"
      },
      {
        "amount_paise": {
          "claim_id": "01a23f89-f32f-7f3e-ad32-5ce6d049605c",
          "source": "6c6c430078d6",
          "source_url": "https://example.test/order.pdf",
          "value": 150000000,
          "verified": false
        },
        "on": "2025-09-01",
        "order_reference": "GO c",
        "source": "6c6c430078d6",
        "source_url": "https://example.test/order.pdf",
        "stage": null,
        "type": "running_bill"
      }
    ],
    "places": [
      {
        "id": "ocd-division/country:in/state:kl/gp:G1/delimitation:2025/ward:1",
        "name": null,
        "type": "ward"
      }
    ],
    "project_reference": null,
    "proposed_by": null,
    "released_paise": 200000000,
    "sanctioned_paise": 350000000,
    "spent_paise": 150000000,
    "spent_pct_of_released": 75,
    "status": "in_progress",
    "title": {
      "claim_id": "01a23f89-f31e-7712-8457-174fe7072205",
      "source": "6c6c430078d6",
      "source_url": "https://example.test/order.pdf",
      "value": {
        "en": "Kalamassery road repair"
      },
      "verified": false
    }
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/works/pap-work:test/road-1"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 12. Funds and loans

**(test data)**

### `GET /api/v1/funds?place=`
`place` is required (a seat or a local body). A seat's fund positions per scheme (optional `fy`, a
financial year such as `2025`), and for a local body its loans. Where release and spending are not
public (for example MLA funds) `released_paise` and `spent_paise` are `null` and only what is published is
shown. `coverage.funds` is `available` when there are fund positions, and `not_added_yet` when none are loaded.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/funds?place=ocd-division/country:in/state:kl/delimitation:2008/ac:77&fy=2025"
```

Response `200` **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "coverage": {
      "funds": "available"
    },
    "loans": [],
    "place": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Seat AC 77"
      }
    },
    "positions": [
      {
        "allocated_paise": {
          "claim_id": "01a23f89-f33f-73ee-8a21-2ce856dd31d3",
          "source": "6c6c430078d6",
          "source_url": "https://example.test/order.pdf",
          "value": 500000000,
          "verified": false
        },
        "as_of": "2026-11-04",
        "financial_year_start": 2025,
        "fund": {
          "group": "mla_fund",
          "id": "pap-scheme:test/ads",
          "name": {
            "en": "Area Development Scheme (MLA fund)"
          }
        },
        "id": "pap-fundposition:test/test/ads/ac/2025",
        "released_paise": null,
        "sanctioned_paise": {
          "claim_id": "01a23f89-f340-7416-bc39-fbab483e9625",
          "source": "6c6c430078d6",
          "source_url": "https://example.test/order.pdf",
          "value": 350000000,
          "verified": false
        },
        "spent_paise": null
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/funds?place=ocd-division/country:in/state:kl/delimitation:2008/ac:77&fy=2025"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

### `GET /api/v1/loans?place=`
A local body's loans and its outstanding debt.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/loans?place=ocd-division/country:in/state:kl/gp:G1"
```

Response `200` **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "debt": {
      "balance_as_of": "2026-11-24",
      "loan_count": 1,
      "outstanding_paise": 120000000
    },
    "loans": [
      {
        "as_of": "2026-11-24",
        "borrowed_paise": {
          "claim_id": "01a23f89-f344-7063-9f90-78eadf1993cf",
          "source": "6c6c430078d6",
          "source_url": "https://example.test/order.pdf",
          "value": 200000000,
          "verified": false
        },
        "id": "pap-loan:test/kifbi-1",
        "interest_rate_pct": 7.5,
        "last_repayment_year": 2025,
        "lender": {
          "en": "KIIFB"
        },
        "outstanding_paise": {
          "claim_id": "01a23f89-f343-7d15-a046-9e6f8bc0f3be",
          "source": "6c6c430078d6",
          "source_url": "https://example.test/order.pdf",
          "value": 120000000,
          "verified": false
        },
        "purpose": {
          "en": "Test purpose"
        }
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/loans?place=ocd-division/country:in/state:kl/gp:G1"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 13. Source records

### `GET /api/v1/records/{hash12}`
One source document: who issued it, what it is, its real link (`source_url`), whether we have
archived a copy, and the records that cite it (`used_by`, paged with `limit` and `offset`). A source we
may not republish is never shown (it answers `404`).

A record that is "link only" has `is_archived: false` and `sha256: null`: we hold the link and its
details, but not yet the file, so we cannot show which version of the page was read.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/records/a1fb2bafad0a"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "collected_at": "2026-12-04 05:05:14.514600+00:00",
    "document_on": null,
    "download_url": null,
    "hash12": "a1fb2bafad0a",
    "id": "pap-src:link:a1fb2bafad0a26cf19388db0ca14a72f6a7a113e162c117e3d7cfd222c48f025",
    "is_archived": false,
    "issued_by": {
      "en": "State Election Commission, Kerala"
    },
    "languages": [],
    "licence": "not_recorded",
    "official_reference": null,
    "original_url": "https://www.sec.kerala.gov.in/public/wyr/view/120312",
    "page_count": null,
    "sha256": null,
    "source_url": "https://www.sec.kerala.gov.in/public/wyr/view/120312",
    "title": {
      "en": "Elected member record 120312, Kalamassery Municipality"
    },
    "type": "sec_member_record",
    "used_by": [
      {
        "field_count": 4,
        "id": "pap-term:ocd-division/country:in/state:kl/mty:252224/delimitation:2025/ward:32#councillor@2025-2030",
        "kind": null,
        "name": null,
        "type": "office_term"
      },
      {
        "field_count": 2,
        "id": "pap-person:01a23f71-40a0-7426-bd7b-4c486d1f3717",
        "kind": "person",
        "name": {
          "en": "Bindu Teacher",
          "ml": "ബിന്ദു ടീച്ചർ"
        },
        "type": "person"
      }
    ]
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/records/a1fb2bafad0a"
  },
  "meta": {
    "lang": "en",
    "limit": 50,
    "offset": 0,
    "total": 3
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 14. Search

### `GET /api/v1/search?q=`
Records whose name contains the text or is close to it (typing errors are tolerated), in English or
Malayalam. Optional: `type` (`place`, `person`, `party`, `election`, `work`, `promise`, `source`) and
`limit` (1 to 100, default 50). There is no `offset`. Text shorter than 2 characters is a `400`.

Results are grouped by kind in a fixed order (place, person, promise, work, party, election, source),
then closest first. `score` is only how close the name is to the text. A source result carries its real
link in `url`; other kinds have `url: null`. `meta.total` is the number returned in this answer.

Person names match however they are typed: `v d satheesan`, `vd sadishan`, `v.d. satheesan` and
`vdsatheesan` all find V. D. Satheesan (initials are joined and common spelling variants are folded).
A person result also carries `photo` (portrait link or `null`) and `roles`: every office the person
holds now, for example `mla` and `chief_minister`, each with `role`, `level`, `place`, `party`,
`portfolio` and `start_on` (`place` is `{id, type, name, number}`: the constituency or ward number, `null` for the state), in a fixed order (chief minister, minister, MP, MLA, local body, ward).
Other kinds have `photo: null` and `roles: null`.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/search?q=kalamassery&type=place"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Kalamassery"
      },
      "score": 1.0,
      "slug": "kalamassery",
      "subtype": "assembly_constituency",
      "type": "place",
      "url": null
    },
    {
      "id": "ocd-division/country:in/state:kl/mty:252224",
      "name": {
        "en": "Kalamassery Municipality"
      },
      "score": 0.48,
      "slug": "kalamassery-municipality",
      "subtype": "local_body",
      "type": "place",
      "url": null
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/search?q=kalamassery&type=place"
  },
  "meta": {
    "lang": "en",
    "limit": 50,
    "total": 2
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

```bash
curl "https://pap-api.devwithpranav.in/api/v1/search?q=Form%2020&type=source&limit=1"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "id": "pap-src:link:395f3a560c92c7992686c76633cb3e233b3dbac8be8186ab202f694b2c590cec",
      "name": {
        "en": "Form 20, AC 80 Kochi, Assembly 2026"
      },
      "score": 0.2580645,
      "slug": "395f3a560c92",
      "subtype": "form_20",
      "type": "source",
      "url": "https://www.ceo.kerala.gov.in/legislative-assembly-2026/boothwise-results"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/search?q=Form%2020&type=source&limit=1"
  },
  "meta": {
    "lang": "en",
    "limit": 1,
    "total": 1
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 15. Change log

### `GET /api/v1/changes`
Every published change, oldest first. Optional: `since` (a date `YYYY-MM-DD` or a timestamp; the day
counts from midnight UTC) and `limit` (1 to 100, default 50).

`old_value` is the value this claim replaced, or `null` if it was the first value or the replaced value
was not public. Only public claims appear.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/changes?limit=2"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": [
    {
      "changed_at": "2026-12-04 05:05:13.069872+00:00",
      "claim_id": "01a23f71-338d-7329-ba31-2af17e40dfe8",
      "field": "name.en",
      "id": "ocd-division/country:in/state:kl/delimitation:2008/pc:12",
      "new_value": "Ernakulam",
      "old_value": null,
      "reason": null,
      "source": "48ac3a974d01",
      "source_url": "https://www.eci.gov.in/statistical-reports",
      "type": "constituency",
      "valid_from": "2019-05-23"
    },
    {
      "changed_at": "2026-12-04 05:05:13.069872+00:00",
      "claim_id": "01a23f71-3391-7ab4-bffb-9e293a2d6b12",
      "field": "name.en",
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "new_value": "Kalamassery",
      "old_value": null,
      "reason": null,
      "source": "7f86a9c07df7",
      "source_url": "https://www.ceo.kerala.gov.in/election-history",
      "type": "constituency",
      "valid_from": "2021-05-02"
    }
  ],
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/changes?limit=2"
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

## 16. Overview

### `GET /api/v1/overview?place=`
The numbers for a place's overview screen: people in office, representation by party, works by status
and promises by topic, and what is covered yet. `place` is required.

```bash
curl "https://pap-api.devwithpranav.in/api/v1/overview?place=ocd-division/country:in/state:kl/delimitation:2008/ac:77"
```

Response `200`:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "coverage": {
      "funds": "not_added_yet",
      "promises": "not_added_yet",
      "works": "not_added_yet"
    },
    "people_in_office": 168,
    "place": {
      "id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
      "name": {
        "en": "Kalamassery"
      }
    },
    "promises_by_topic": [],
    "representation": {
      "local_body_head": [
        {
          "party": {
            "id": "pap-party:in/inc",
            "short_name": {
              "en": "INC"
            }
          },
          "seat_count": 3
        }
      ],
      "mla": [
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
      "mp": [],
      "ward_member": [
        {
          "party": {
            "id": "pap-party:in/bjp",
            "short_name": {
              "en": "BJP"
            }
          },
          "seat_count": 11
        },
        {
          "party": {
            "id": "pap-party:in/cpi",
            "short_name": {
              "en": "CPI"
            }
          },
          "seat_count": 4
        }
      ]
    },
    "works_by_status": {}
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/overview?place=ocd-division/country:in/state:kl/delimitation:2008/ac:77"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

## 17. Report an error

### `POST /api/v1/reports`
Lets a reader report a wrong number, a wrong name or a missing record. **No e-mail address is
collected.** Send JSON.

| Field | Required | Rules |
|---|---|---|
| `issue_kind` | yes | One of `number_wrong`, `wrong_person_or_party`, `out_of_date`, `record_missing`, `translation`, `other`. |
| `description` | yes | What is wrong, at most 2000 characters. A phone number or e-mail address is refused. |
| `lang` | no | `en` (default) or `ml`: the language of the description. |
| `page_path` | no | The site path of the page, such as `/en/kl/ac/2008/77`. Anything after `?` or `#` is dropped. |
| `suggested_url` | no | A link to the right information (`http` or `https`, at most 500 characters). Stored as text, never opened. |
| `target_id` | no | The ID of the record concerned, as an answer gave it. |
| `submission_key` | no | A UUID you make up. Sending the same key again returns the same reference instead of a second report. |

Any other field is refused. A new report answers `201`, a repeat of the same `submission_key` answers
`200` with the same reference. At most **10 reports an hour** from one address (including refused
ones); more gets `429` with a `Retry-After` header and `error.details.retry_after_seconds`.

```bash
curl -X POST "https://pap-api.devwithpranav.in/api/v1/reports" -H "Content-Type: application/json" -d '{
  "issue_kind": "number_wrong",
  "description": "The votes shown for this candidate look wrong.",
  "page_path": "/en/kl/ac/2008/77",
  "target_id": "ocd-division/country:in/state:kl/delimitation:2008/ac:77",
  "submission_key": "0f0e7d6c-5b4a-4398-8877-665544332211"
}'
```

Response `201` **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "reference": "RPT-2026-0001",
    "status": "received"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/reports"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 201
}
```

Response `200` (same `submission_key` again) **(test data)**:

```json
{
  "as_of": "2026-12-04",
  "data": {
    "reference": "RPT-2026-0001",
    "status": "received"
  },
  "error": null,
  "has_error": false,
  "links": {
    "self": "/api/v1/reports"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 200
}
```

A refused report (a phone number in the text), **(test data)**:

Response `400`:

```json
{
  "as_of": "2026-12-04",
  "data": null,
  "error": {
    "code": "bad_request",
    "details": null,
    "message": "description contains a phone number; personal contact details are never stored. Please remove it."
  },
  "has_error": true,
  "links": {
    "self": "/api/v1/reports"
  },
  "meta": {
    "lang": "en"
  },
  "schema_version": "1.0.0",
  "status": 400
}
```

> **Note for the dev server:** report intake is not switched on there yet (it needs its own database
> login). It works in the test setup.

## 18. How status and totals are worked out

Nobody types a status or a total. They are worked out from the stored documents every time you ask.

**Work status** (first match wins):

| Status | Meaning |
|---|---|
| `dropped` | An official cancellation order. |
| `completed` | A completion or utilisation certificate. |
| `stalled` | A stop order, or the due date passed more than 12 months ago with no money event in the last 12 months. |
| `modified` | A revised order changed the scope or amount. |
| `in_progress` | Any other official order or payment (sanction, work order, release, bill). |
| `no_record` | Nothing official yet. Shown as **"No official record yet"**, never "Not started". |

**Money:** *sanctioned* is the amount of the latest sanction or revised order. *Released* is the latest
cumulative release, else the sum of releases. *Spent* is the latest cumulative bill or payment, else
their sum. `spent_pct_of_released` is spent as a percentage of released, to one decimal.

**Promise status** comes from what is linked to it: `dropped` if an official cancellation is linked;
`completed` if an official completion report is linked or every linked work is completed; `modified`
if a linked work is modified or a revised order is linked; `stalled` if a linked work is stalled;
`in_progress` if official progress is linked (an evidence document of a recognised kind, or a work that
already has an official record); otherwise `no_record`. A promise is linked to a work only when a document
or the proposer names it; it is never guessed. Only evidence from a source we may publish counts.

**Never double counted:** statewide works that span several seats (for example KIIFB projects) are
flagged (`is_multi_seat`) and left out of every per-place total. A ward in more than one Assembly seat
is stored with a share so totals do not count it twice.

## 19. Not built yet

- **History:** `?on=` returns `501`.
- **Quantified promises** ("500 homes" stays in progress until the number is reached): the rule is not
  built; nothing stores a delivered quantity yet.
- **Review console:** the second-person check that turns `verified` to `true` has no screen yet, so every
  value is `verified: false`.
- **Archived source files:** sources are links for now; `sha256` and `download_url` are `null`.
- **Search paging:** search has `limit` but no `offset`.
- **OpenAPI file and contract tests:** this document is hand-written from the live server.
- **Portrait licence and credit:** portraits are loaded with licence `unknown` and are not marked
  publishable; the dev server shows them anyway (see [Portrait: `photo`](#8-people-and-parties)). There
  is no credit line, alt text or source link in the answer yet.
- **Replacing a portrait:** a person keeps the first portrait loaded; there is no way to replace it
  until the admin console upload exists.

## 20. Version history

What changed in the API and its data, newest first. The API version stays `1.0.0` (`schema_version`)
while changes only add fields or data; a change that removes or renames a field would need a new
version with 12 months' notice.

### 15 Dec 2026: v1.2, page endpoints and sheet upload

New endpoints (declarations, manifestos, field observations, staff upload of the v2 sheet) and new
fields on the person, promise, work and place pages. Nothing removed or renamed. Full details,
examples and TypeScript types: [`Dev-api-relase-v1.2.md`](Dev-api-relase-v1.2.md).

### 4 Dec 2026: portraits and the whole district

**New field (added, nothing removed):**
- `photo` on a person in `GET /api/v1/people`, `GET /api/v1/places/{id}/representatives` (and the
  representatives inside `GET /api/v1/places/{id}`), `GET /api/v1/parties/{id}` (office holders) and on
  the data of `GET /api/v1/people/{id}`. A link to the portrait on `https://pap-media.devwithpranav.in`,
  or `null`. Clients must accept `null` and an absent field on older cached answers.
- `photo` is not a fact: no `claim_id`, `source` or `verified`. The link is `<media site>/<file name>`;
  the file name is the image's SHA-256 plus its extension, so it never changes for the same picture.

**More data (same shapes):**
- The officials workbook now covers every MP and MLA of Ernakulam district: Lok Sabha seats PC 11
  Chalakudy, PC 12 Ernakulam, PC 13 Idukki and PC 14 Kottayam, and Assembly seats AC 74 to 87. Before,
  only PC 12 and AC 77 to 83 were loaded. Lists that count seats, people or parties are longer
  (`GET /api/v1/people?level=mla` now has `total` 14). Other seats of PC 11, 13 and 14 outside the district
  are not loaded.
- Each Assembly seat points to its own Lok Sabha seat (AC 85 Piravom to PC 14, AC 86 and 87 to PC 13,
  AC 74, 75, 76 and 84 to PC 11).
- The new seats come with their past results too (Assembly 2021 and 2026, Lok Sabha 2019 and 2024).
- The values in this document's examples for these endpoints were taken from the dev server on this
  date; the `photo` lines were added to examples that carry a person.

**Database:** alter `0014_person_photo_file` adds `person_current.photo_file` (the file name). Nothing
else changed for readers.

**Known limits:** see [Not built yet](#19-not-built-yet): portrait licence and credit, and replacing a
portrait.

### First version (up to 3 Dec 2026)

The first version of this document and of `/api/v1/`: places, people, parties, elections and contests,
promises, works, funds and loans, source records, search, change log, overview, report an error and
health, with the answer shape in section 2. All examples are from the dev server.
