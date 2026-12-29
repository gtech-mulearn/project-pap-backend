# Public API (`/api/v1/`): how it is built

Every topic is one folder, in the same style as mulearnbackend. Reading is done with the
Django ORM (models in `pap/db/`), never with hand-written SQL or database views.

```
pap/
  db/                  ORM models of the tables we read (managed = False, one file per topic)
  util/response.py     the one response shape, the renderer and the error handler
  api/
    common/            shared mixins, pagination, facts, serializer fields, constants
    <topic>/constants.py   constants of that topic only; cross-project ones are in pap/shared/constants.py
    <topic>/           places, people, parties, elections, promises, works, funds,
                       records, search, changes, overview, reports
      urls.py          the topic's routes (included from pap/api/urls.py)
      views.py         class-based views: DRF generic views + mixins
      serializers.py   the shape of each answer (DRF serializers)
      helpers.py       the reading logic (ORM queries, status and total rules)
      tests/
```

## A view

```python
class PlaceListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    serializer_class = PlaceListSerializer

    def get_queryset(self): ...  # ORM queryset, filters from ?query=params
```

- `ApiViewMixin` (pap/api/common/mixins.py): checks `?lang=`, gives the request a `Facts`
  collector, adds ETag / Cache-Control and answers 304.
- `NoHistoryMixin`: `?on=` answers 501 until history is built.
- Lists are paginated by `ApiPagination` (limit 1-100, offset) unless `pagination_class = None`.
- A view returns plain data (`Response(data)`); `ApiRenderer` wraps it in the standard shape:
  `schema_version, as_of, status, has_error, data, error, meta, links`.
- Raise `not_found("place")`, `bad_request("...")` etc. from `pap.util.response`; the exception
  handler turns them (and every DRF error) into the same shape. Never build error JSON by hand.

## A fact

A value that comes from a source is shown as
`{"value": ..., "claim_id": ..., "verified": false, "source": "<hash12>", "source_url": "<real link>"}`.
A text also has `languages`, the same citation for each language it is written in; its own
`verified` is true only when every language is.
`verified: false` is the "?"; `source_url` is the official page the value came from. In a serializer use `FactField("attr")` / `FactTextField("name")`, or
`self.context["facts"](value, refs.get("key"))` inside a `SerializerMethodField`. The view
marks the verified ones once at the end. Values of records that have no `*_current` row
(contests, candidacies, money events, evidence links) come from
`published_facts(entity_ids)` in `pap/api/common/facts.py`.

## Rules the code must keep

- Status, totals, shares and counts are calculated when asked, from stored raw values. Nobody
  types them and nothing stores them (rules 5 and 6).
- Lists use the official order or alphabetical order, never a score (rule 9).
- A person is shown by name only; no phone, address, e-mail or date of birth (rule 10).
