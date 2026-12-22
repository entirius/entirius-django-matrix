# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Price service: the prices the public v2 endpoints hide, for a customer allowed to read them."""

from django.db.models import F

from django_matrix.models import ProductPrice
from django_matrix.services.product_serializer import build_price


def is_verified_customer(user) -> bool:
    """A user without a customer (staff, a service account) is not a verified customer."""
    return bool(getattr(getattr(user, "customer", None), "is_verified", False))


def get_verified_only_prices(skus: list[str], channel, currency, country) -> dict[str, dict]:
    """Returns {sku: price} in the ``products/`` price shape, only for rows flagged ``is_only_for_verified_user``."""
    if currency is None or country is None:
        return {}
    rows = (
        ProductPrice.objects.filter(
            product_representation__sku__in=skus,
            product_representation__channel=channel,
            currency=currency,
            country=country,
            is_only_for_verified_user=True,
        )
        .annotate(sku=F("product_representation__sku"))
        .values()
    )
    prices = {row["sku"]: build_price(row, currency.iso3) for row in rows}
    return {sku: price for sku, price in prices.items() if price is not None}
