# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Prices v2 — the prices the public endpoints hide, for a verified customer. JWT required."""

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from django_matrix.api.v2.mixins import ChannelMixin
from django_matrix.services import price_service

MAX_SKUS = 100


class PricesView(ChannelMixin, APIView):
    """Prices only the caller may read. The public endpoints answer everyone the same, this one never caches."""

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Per-customer prices",
        description=(
            "Batch SKU lookup of the prices the public endpoints hide: a price only for verified customers is `null` in "
            "`products/` and `search/`, and a verified customer reads it here. JWT required. "
            "`Cache-Control: private, no-store`.\n\n"
            "A SKU is absent when its price is public (use the `price` of `products/`), when it has no price, or when "
            "the caller is not a verified customer."
        ),
        parameters=[
            OpenApiParameter(name="channel_idx", location="path", description="Channel identifier"),
            OpenApiParameter(
                name="sku", description=f"Repeated: ?sku=A&sku=B, at most {MAX_SKUS} different ones", many=True
            ),
            OpenApiParameter(name="currency", description="ISO 4217"),
            OpenApiParameter(name="country", description="ISO 3166-1"),
        ],
        responses={
            200: OpenApiResponse(
                description="Prices keyed by SKU. Same price shape as products/ price object. Empty {} if no data."
            ),
            400: OpenApiResponse(description=f"More than {MAX_SKUS} different SKUs"),
            401: OpenApiResponse(description="JWT required — missing or invalid token"),
        },
        tags=["Matrix Prices"],
    )
    def get(self, request, channel_idx=None):
        channel = self.get_channel()
        _language, currency, country = self.get_regional(channel)
        skus = list(dict.fromkeys(request.query_params.getlist("sku")))
        if len(skus) > MAX_SKUS:
            raise ValidationError({"sku": [f"At most {MAX_SKUS} different SKUs per request."]})

        # TODO: Implement per-customer pricing via pricetuner / customer group
        data = {}
        if skus and price_service.is_verified_customer(request.user):
            data = price_service.get_verified_only_prices(skus, channel, currency, country)

        response = Response(data)
        response["Cache-Control"] = "private, no-store"
        return response
