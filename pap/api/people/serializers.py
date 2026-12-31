"""Serializers for office holders. Reused by places, parties and the people directory."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from rest_framework import serializers

from pap.api.common.record import check_summary, last_changed_at
from pap.api.common.refs import local_body_ref, named_place, slug_is_shared
from pap.api.people import helpers
from pap.api.people.holdings import Holding, no_party
from pap.db.models import PartyCurrent, PersonCurrent, PlaceCurrent
from pap.util.portraits import shown_file


def person_ref(person: PersonCurrent, *, slug: bool = True) -> dict[str, Any]:
    """A person as lists show them: id, name, optionally the slug (and whether
    another person has the same one), and the portrait link."""
    out: dict[str, Any] = {"id": person.public_id, "name": person.name}
    if slug:
        out["slug"] = person.slug
        out["slug_is_shared"] = slug_is_shared(person)
    out["photo"] = photo_url(person)
    return out


def photo_url(person: PersonCurrent) -> str | None:
    """Link to the portrait on the media site (its small copy, if it has one); none when no
    file or no media site is set."""
    if not person.photo_file or not settings.MEDIA_BASE_URL:
        return None
    return f"{settings.MEDIA_BASE_URL}/{shown_file(person.photo_file, settings.MEDIA_DIR)}"


def party_value(holding: Holding) -> dict[str, Any]:
    """The party of an office holder. Without one: `independent` true when a source says so,
    false when the party is not on record (never a guess about the person)."""
    party = holding.party
    if party is None:
        return no_party(holding.is_independent)
    return {"id": party.public_id, "short_name": party.short_name}


def place_number(place: PlaceCurrent) -> int | None:
    return place.eci_number or place.ward_number


def party_ref(party: PartyCurrent | None) -> dict[str, Any] | None:
    """A party or front as a small reference."""
    if party is None:
        return None
    return {"id": party.public_id, "short_name": party.short_name, "name": party.name}


class HoldingSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """One office term: the post, its term, the place, party and dates (each sourced)."""

    role = serializers.ReadOnlyField(source="role_code")
    level = serializers.ReadOnlyField(source="level_code")
    committee = serializers.ReadOnlyField()
    term = serializers.ReadOnlyField(source="term_key")
    is_current = serializers.ReadOnlyField()
    place = serializers.SerializerMethodField()
    party = serializers.SerializerMethodField()
    start_on = serializers.SerializerMethodField()
    end_on = serializers.ReadOnlyField()
    portfolio = serializers.SerializerMethodField()

    def get_place(self, obj: Holding) -> dict[str, Any]:
        return named_place(
            obj.place, type=obj.place.place_type_code, number=place_number(obj.place)
        )

    def get_party(self, obj: Holding) -> Any:
        return self.context["facts"](party_value(obj), obj.fact_refs.get("party"))

    def get_start_on(self, obj: Holding) -> Any:
        return self.context["facts"](obj.start_on, obj.fact_refs.get("start_on"))

    def get_portfolio(self, obj: Holding) -> Any:
        return self.context["facts"].text(obj.portfolio, obj.fact_refs, "portfolio")


class RepresentativeSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """Someone who currently represents a place: 'Who represents you' and the rep tree."""

    level = serializers.ReadOnlyField(source="level_code")
    role = serializers.ReadOnlyField(source="role_code")
    person = serializers.SerializerMethodField()
    party = serializers.SerializerMethodField()
    for_place = serializers.SerializerMethodField()
    term = serializers.ReadOnlyField(source="term_key")
    is_current = serializers.ReadOnlyField()
    start_on = serializers.SerializerMethodField()
    end_on = serializers.ReadOnlyField()
    portfolio = serializers.SerializerMethodField()

    def get_person(self, obj: Holding) -> dict[str, Any]:
        return person_ref(obj.person)

    def get_party(self, obj: Holding) -> Any:
        return self.context["facts"](party_value(obj), obj.fact_refs.get("party"))

    def get_for_place(self, obj: Holding) -> dict[str, Any]:
        return named_place(
            obj.place, type=obj.place.place_type_code, number=place_number(obj.place)
        )

    def get_start_on(self, obj: Holding) -> Any:
        return self.context["facts"](obj.start_on, obj.fact_refs.get("start_on"))

    def get_portfolio(self, obj: Holding) -> Any:
        return self.context["facts"].text(obj.portfolio, obj.fact_refs, "portfolio")


class DirectoryHoldingSerializer(HoldingSerializer):
    """A person in office, as listed in the people directory."""

    person = serializers.SerializerMethodField()
    local_body = serializers.SerializerMethodField()

    def get_person(self, obj: Holding) -> dict[str, Any]:
        return person_ref(obj.person)

    def get_local_body(self, obj: Holding) -> dict[str, Any] | None:
        return local_body_ref(obj.place)


class PartyHolderSerializer(HoldingSerializer):
    """A current office holder on a party page (name only, no slug)."""

    person = serializers.SerializerMethodField()

    def get_person(self, obj: Holding) -> dict[str, Any]:
        return person_ref(obj.person, slug=False)


class PersonElectionSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """One election a person stood in: seat, party, votes, share, position, result."""

    election = serializers.SerializerMethodField()
    contest_id = serializers.ReadOnlyField(source="contest.public_id")
    seat = serializers.SerializerMethodField()
    party = serializers.SerializerMethodField()
    votes = serializers.SerializerMethodField()
    vote_share_pct = serializers.ReadOnlyField(source="candidate.vote_share_pct")
    position = serializers.ReadOnlyField(source="candidate.position")
    declared_winner = serializers.ReadOnlyField(source="candidate.declared_winner")

    def get_election(self, obj: helpers.PersonElection) -> dict[str, Any]:
        election = obj.contest.election
        return {"id": election.public_id, "name": election.name, "year": election.election_year}

    def get_seat(self, obj: helpers.PersonElection) -> dict[str, Any]:
        seat = obj.contest.seat
        return named_place(seat, number=seat.eci_number, type=seat.seat_type_code)

    def get_party(self, obj: helpers.PersonElection) -> Any:
        return self.context["facts"](obj.candidate.party, obj.candidate.fact_refs.get("party_id"))

    def get_votes(self, obj: helpers.PersonElection) -> Any:
        return self.context["facts"](
            obj.candidate.votes, obj.candidate.fact_refs.get("votes_total")
        )


class PersonDetailSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """The person page: name, offices held, elections stood in, how well it is checked."""

    id = serializers.ReadOnlyField(source="public_id")
    name = serializers.SerializerMethodField()
    slug = serializers.ReadOnlyField()
    slug_is_shared = serializers.SerializerMethodField()
    photo = serializers.SerializerMethodField()
    gender = serializers.SerializerMethodField()
    offices = serializers.SerializerMethodField()
    elections = serializers.SerializerMethodField()
    manifestos = serializers.SerializerMethodField()
    affidavits = serializers.SerializerMethodField()
    declaration = serializers.SerializerMethodField()
    links = serializers.SerializerMethodField()
    sources = serializers.SerializerMethodField()
    coverage = serializers.SerializerMethodField()
    updated_at = serializers.SerializerMethodField()
    check = serializers.SerializerMethodField()

    def get_name(self, obj: PersonCurrent) -> dict[str, Any]:
        refs = obj.fact_refs or {}
        return {
            lang: self.context["facts"](text, refs.get(f"name_{lang}"))
            for lang, text in (obj.name or {}).items()
        }

    def get_slug_is_shared(self, obj: PersonCurrent) -> bool:
        return slug_is_shared(obj)

    def get_photo(self, obj: PersonCurrent) -> str | None:
        return photo_url(obj)

    def get_gender(self, obj: PersonCurrent) -> Any:
        return self.context["facts"](obj.gender_code, (obj.fact_refs or {}).get("gender_code"))

    def get_offices(self, obj: PersonCurrent) -> Any:
        return HoldingSerializer(helpers.office_rows_of(obj), many=True, context=self.context).data

    def get_elections(self, obj: PersonCurrent) -> Any:
        return PersonElectionSerializer(
            helpers.elections_of(obj), many=True, context=self.context
        ).data

    def get_manifestos(self, obj: PersonCurrent) -> list[dict[str, Any]]:
        """The manifestos the person stood on, newest election first: the manifesto of the
        party on each candidacy, or of the front that party was in on counting day, and any
        the person issued. `via` says which; these are the party's or front's promises,
        not the person's own."""
        from pap.api.manifestos.serializers import ManifestoSerializer
        from pap.api.people.manifestos import stood_on

        out = []
        for row in stood_on(obj):
            card = dict(ManifestoSerializer(row.manifesto, context=self.context).data)
            card["via"] = row.via
            card["through_party"] = party_ref(row.party)
            card["through_front"] = party_ref(row.front)
            card["contests"] = row.contests
            out.append(card)
        return out

    def _declarations(self, obj: PersonCurrent) -> list[Any]:
        from pap.api.declarations.helpers import affidavits_of, declarations

        if not hasattr(self, "_declaration_rows"):
            self._declaration_rows = declarations(
                list(affidavits_of(obj)),
                with_lines=False,
                contests=[row.contest for row in helpers.elections_of(obj)],
            )
        return self._declaration_rows

    def get_affidavits(self, obj: PersonCurrent) -> Any:
        """The person's affidavits (Form 26), newest filing first."""
        from pap.api.declarations.serializers import DeclarationSummarySerializer

        return DeclarationSummarySerializer(
            self._declarations(obj), many=True, context=self.context
        ).data

    def get_declaration(self, obj: PersonCurrent) -> Any:
        """The latest affidavit: the profile card ("Education · Assets and liabilities ·
        Criminal cases · Age · Occupation"). None until one is loaded."""
        from pap.api.declarations.serializers import DeclarationSummarySerializer

        rows = self._declarations(obj)
        return DeclarationSummarySerializer(rows[0], context=self.context).data if rows else None

    def get_links(self, obj: PersonCurrent) -> list[dict[str, Any]]:
        """Public profile pages (official page, Wikipedia), each a cited fact."""
        facts = self.context["facts"]
        return [
            {"kind": link.kind, "url": facts(link.url, link.ref)}
            for link in helpers.profile_links(obj)
        ]

    def get_sources(self, obj: PersonCurrent) -> list[dict[str, Any]]:
        """Every publishable document the page's facts cite (the Sources tab), newest first."""
        return helpers.person_sources(obj)

    def get_coverage(self, obj: PersonCurrent) -> dict[str, str]:
        return helpers.person_coverage(obj)

    def get_updated_at(self, obj: PersonCurrent) -> Any:
        return last_changed_at(obj.entity_id)

    def get_check(self, obj: PersonCurrent) -> dict[str, Any] | None:
        return check_summary(obj.entity_id)
