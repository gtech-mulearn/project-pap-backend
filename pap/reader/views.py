"""Reader addresses (/api/v1/reader/): what the public may send. See API_REFERENCE.md, section 25.

    GET    settings                  which features are on, and what must be verified
    POST   codes                     {channel, contact, lang, consent} -> a one-time code is sent
    POST   codes/confirm             {challenge_id, code}  -> signed in (or a contact added)
    GET    me                        who is signed in, and what is still to verify
    DELETE me                        delete my details and ratings
    POST   sign-out
    GET    works/{id}/rating         my score, the average and the count
    PUT    works/{id}/rating         {score}
    DELETE works/{id}/rating
    GET    messages                  my messages and the replies (?limit=&offset=)
    POST   messages                  {type, text, target_id, ...} -> a reference to quote

The session is an httpOnly cookie. These addresses send no CORS headers and refuse a write
whose Origin is another site, so only our own website can use a reader's session. Staff tokens
mean nothing here, and this cookie means nothing on /staff/v1/.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.api.common.pagination import read_paging
from pap.db.models import Reader
from pap.reader import inbox, ratings, service, switches
from pap.reader.constants import CONSENT_VERSION, COOKIE, COOKIE_PATH
from pap.reader.throttles import CodeThrottle, WriteThrottle
from pap.util.constants import NO_STORE
from pap.util.response import ApiError, bad_request, ok, page_links


class _ReaderView(APIView):
    throttle_classes = [WriteThrottle]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        service.alias()  # switched off answers 503 before anything else
        origin = request.headers.get("Origin")
        own = f"{request.scheme}://{request.get_host()}"
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin != own:
            raise ApiError(403, "origin_not_allowed", "Use the form on our own site.")
        super().initial(request, *args, **kwargs)

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = NO_STORE
        return response

    def options(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return Response(status=204)

    @staticmethod
    def maybe_reader(request: Request) -> Reader | None:
        return service.reader_of(request.COOKIES.get(COOKIE))

    def reader(self, request: Request) -> Reader:
        found = self.maybe_reader(request)
        if found is None:
            raise ApiError(401, "sign_in_needed", "Verify your email or phone first.")
        return found

    @staticmethod
    def body(request: Request) -> dict[str, Any]:
        if not isinstance(request.data, dict):
            raise bad_request("send a JSON object")
        return dict(request.data)


def _forget(response: Response) -> Response:
    response.delete_cookie(COOKIE, path=COOKIE_PATH, samesite="Lax")
    return response


class SettingsView(_ReaderView):
    def get(self, request: Request) -> Response:
        state = switches.states(service.alias())
        channels = switches.channels_on(state)
        return Response(
            {
                "features": state,
                "channels": channels,
                "open": bool(channels),
                "consent_version": CONSENT_VERSION,
            }
        )


class CodesView(_ReaderView):
    throttle_classes = [CodeThrottle]

    def post(self, request: Request) -> Response:
        body = self.body(request)
        sent = service.request_code(
            channel=body.get("channel"),
            contact=body.get("contact"),
            lang=body.get("lang", "en"),
            consent=body.get("consent"),
            reader=self.maybe_reader(request),
        )
        return Response(sent, status=201)


class ConfirmView(_ReaderView):
    throttle_classes = [CodeThrottle]

    def post(self, request: Request) -> Response:
        body = self.body(request)
        done = service.confirm_code(
            challenge_id=body.get("challenge_id"),
            code=body.get("code"),
            reader=self.maybe_reader(request),
        )
        response = Response(service.describe(done.reader))
        if done.token:
            response.set_cookie(
                COOKIE,
                done.token,
                expires=done.expires_at,
                path=COOKIE_PATH,
                secure=settings.READER_COOKIE_SECURE,
                httponly=True,
                samesite="Lax",
            )
        return response


class MeView(_ReaderView):
    def get(self, request: Request) -> Response:
        """Signed out is a normal answer, not an error."""
        reader = self.maybe_reader(request)
        return Response(service.describe(reader) if reader else {"signed_in": False})

    def delete(self, request: Request) -> Response:
        service.erase(service.alias(), self.reader(request).id)
        return _forget(Response({"signed_in": False, "deleted": True}))


class SignOutView(_ReaderView):
    def post(self, request: Request) -> Response:
        service.sign_out(request.COOKIES.get(COOKIE))
        return _forget(Response({"signed_in": False}))


class RatingView(_ReaderView):
    def get(self, request: Request, work_id: str) -> Response:
        return Response(ratings.read(self.reader(request), work_id))

    def put(self, request: Request, work_id: str) -> Response:
        score = self.body(request).get("score")
        return Response(ratings.rate(self.reader(request), work_id, score))

    def delete(self, request: Request, work_id: str) -> Response:
        return Response(ratings.remove(self.reader(request), work_id))


class MessagesView(_ReaderView):
    def get(self, request: Request) -> Response:
        reader = self.reader(request)
        limit, offset = read_paging(request)
        page, total = inbox.mine(reader, limit, offset)
        return ok(
            page,
            meta={"total": total, "limit": limit, "offset": offset},
            links=page_links(request, total, limit, offset),
        )

    def post(self, request: Request) -> Response:
        receipt, created = inbox.send(self.reader(request), request.data)
        return Response(receipt, status=201 if created else 200)
