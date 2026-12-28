"""Two rules for every request, whichever view answers it.

`refuse_zero_characters` answers 400 to a zero character (`%00`) in an address: PostgreSQL
cannot hold one, so it would fail as a server error in whichever filter read it first.

`public_cors` lets browser apps on any site read the public API (rule 10: open out).

Only `/api/v1/` answers, which need no sign-in and carry no cookies. `/api/v1/reader/` is left
out: it has a session cookie and private messages, so only our own site may use it (alter
0025, pap/reader/views.py). The staff API is never opened here: it lists its own allowed
origins (pap/staff/records.py, pap/accounts/views.py).
"""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from pap.util.response import bad_request, failure

PUBLIC_PREFIX = "/api/v1/"
READER_PREFIX = "/api/v1/reader/"


def public_cors(
    get_response: Callable[[HttpRequest], HttpResponse],
) -> Callable[[HttpRequest], HttpResponse]:
    def middleware(request: HttpRequest) -> HttpResponse:
        response = get_response(request)
        if request.path.startswith(PUBLIC_PREFIX) and not request.path.startswith(READER_PREFIX):
            response["Access-Control-Allow-Origin"] = "*"
            response["Access-Control-Expose-Headers"] = "ETag"
            if request.method == "OPTIONS":
                # Reading only: other sites do not post error reports from a reader's browser.
                response["Access-Control-Allow-Methods"] = "GET, HEAD, OPTIONS"
                response["Access-Control-Allow-Headers"] = "If-None-Match"
                response["Access-Control-Max-Age"] = "86400"
        return response

    return middleware


def refuse_zero_characters(
    get_response: Callable[[HttpRequest], HttpResponse],
) -> Callable[[HttpRequest], HttpResponse]:
    def middleware(request: HttpRequest) -> HttpResponse:
        # The query string is still encoded here; the path is already decoded.
        query = request.META.get("QUERY_STRING", "")
        if "\x00" in request.path or "%00" in query or "\x00" in query:
            return failure(request, bad_request("The address holds a zero character (%00)."))
        return get_response(request)

    return middleware
