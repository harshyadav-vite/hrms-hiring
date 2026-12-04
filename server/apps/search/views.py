"""``GET search?search=<text>``: the top-bar search. Any member of the company; the rows are scoped
to what the caller may see (selectors). Rate limit 60 per minute per user. The text is read from
the query string only to run the search: nothing is logged or recorded about it."""

from __future__ import annotations

from rest_framework.response import Response

from apps.search import selectors
from core.ratelimit import throttle
from core.views import CompanyAPIView


class SearchView(CompanyAPIView):
    throttle_classes = [throttle("search", "60/m")]

    def get(self, request, company):
        if "search" not in request.query_params:  # no text asked for: nothing to find
            return Response({"results": []})
        rows = selectors.search(request.ctx, request.query_params.get("search"))
        return Response({"results": rows})
