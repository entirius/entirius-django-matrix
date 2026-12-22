# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A price fill from the current prices takes ``is_only_for_verified_user`` from each price, not from the first one.

The price of a configurable parent is built from its variants: one flagged variant flags the parent.
"""

from decimal import Decimal
from unittest.mock import Mock, patch

import pytest
from django_pricemanager.models import Channel as PriceChannel
from django_pricemanager.models import CurrentPrice, TaxClass
from django_pricemanager.models import ProductRepresentation as PricedProduct

from django_matrix.models import ProductPrice, ProductRepresentation
from django_matrix.workers import fill_read_model_prices as prices_worker

QUERY = "?language=en&currency=EUR&country=PL"
PARENT = "CFG-PARENT"


@pytest.fixture
def family(channel_full):
    """A configurable parent with the variants CFG-1, CFG-2, CFG-3 and a product without variants, SOLO."""
    channel = channel_full[0]
    parent = ProductRepresentation.objects.create(
        sku=PARENT, channel=channel, product_type="CONFIGURABLE", kind_of_product="PHYSICAL"
    )
    for sku in ("CFG-1", "CFG-2", "CFG-3"):
        ProductRepresentation.objects.create(
            sku=sku, channel=channel, product_type="SIMPLE", kind_of_product="PHYSICAL", parent=parent
        )
    ProductRepresentation.objects.create(sku="SOLO", channel=channel, product_type="SIMPLE", kind_of_product="PHYSICAL")


@pytest.fixture
def current_prices(channel_full):
    """Replace the current prices with (sku, gross, flag) rows, in this order."""
    channel, _, currency, country = channel_full
    price_channel = PriceChannel.objects.create(idx=channel.idx, name=channel.idx)
    tax_class = TaxClass.objects.create(idx="standard", name="Standard")

    def _set(*rows) -> None:
        CurrentPrice.objects.all().delete()
        CurrentPrice.objects.bulk_create(
            CurrentPrice(
                product=PricedProduct.objects.get_or_create(sku=sku, defaults={"tax_class": tax_class})[0],
                channel=price_channel,
                country=country,
                currency=currency,
                net_value=Decimal(gross),
                gross_value=Decimal(gross),
                is_only_for_verified_user=flag,
                source="csv_import",
            )
            for sku, gross, flag in rows
        )

    return _set


def _fill(channel, product_id: str | None = None) -> None:
    with (
        patch.object(prices_worker, "read_from_current", return_value=True),
        patch.object(prices_worker, "cache_omnibus_price", return_value={}),
    ):
        prices_worker.fill_read_model_prices(channel=channel, product_id=product_id)


def _flags() -> dict[str, bool]:
    return dict(ProductPrice.objects.values_list("product_representation__sku", "is_only_for_verified_user"))


@pytest.mark.usefixtures("family")
def test_each_price_keeps_its_own_flag_on_new_and_existing_rows(channel_full, current_prices):
    current_prices(("SOLO", 10, False), ("CFG-1", 20, True))
    _fill(channel_full[0])
    assert (_flags()["SOLO"], _flags()["CFG-1"]) == (False, True)

    current_prices(("SOLO", 10, True), ("CFG-1", 20, False))
    _fill(channel_full[0])
    assert (_flags()["SOLO"], _flags()["CFG-1"]) == (True, False)


@pytest.mark.usefixtures("family")
@pytest.mark.parametrize("flagged", ["CFG-1", "CFG-2", "CFG-3"])
@pytest.mark.parametrize("dearest", [20, 90], ids=["one_price", "price_range"])
def test_one_flagged_variant_flags_the_parent(channel_full, current_prices, flagged, dearest):
    """The first fill creates the row of the parent, the second updates it, the last one clears the flag."""
    prices = {"CFG-1": 20, "CFG-2": 20, "CFG-3": dearest}
    current_prices(*((sku, gross, sku == flagged) for sku, gross in prices.items()))
    for _ in range(2):
        _fill(channel_full[0])
        assert _flags()[PARENT] is True

    current_prices(*((sku, gross, False) for sku, gross in prices.items()))
    _fill(channel_full[0])
    assert _flags()[PARENT] is False


@pytest.mark.usefixtures("family")
def test_fill_of_one_variant_reads_the_flags_of_all_of_them(channel_full, current_prices):
    current_prices(("CFG-1", 20, False), ("CFG-2", 50, True), ("CFG-3", 90, False))
    _fill(channel_full[0], product_id="CFG-1")
    assert _flags() == {"CFG-1": False, "CFG-2": True, "CFG-3": False, PARENT: True}


@pytest.mark.usefixtures("family")
def test_v1_and_v2_hide_the_flagged_price_from_an_anonymous_caller(channel_full, current_prices, api):
    current_prices(("SOLO", 10, False), ("CFG-1", 20, True), ("CFG-2", 90, False))
    _fill(channel_full[0])

    v1 = {p["sku"]: p for p in api.get(f"/api/matrix/v1/test-v2/products/{QUERY}").json()["data"]}
    v2 = {p["sku"]: p for p in api.get(f"/api/matrix/v2/test-v2/products/{QUERY}").json()["results"]}
    assert {sku: v1[sku]["final_price"] for sku in ("SOLO", "CFG-1", "CFG-2")} == {
        "SOLO": "10.00",
        "CFG-1": None,
        "CFG-2": "90.00",
    }
    assert v1[PARENT]["price_range"] == {"from": None, "to": None}
    assert (v2["CFG-1"]["price"], v2[PARENT]["price"]) == (None, None)
    assert (v2["SOLO"]["price"]["gross"], v2["CFG-2"]["price"]["gross"]) == ("10.00", "90.00")


@pytest.mark.usefixtures("family")
def test_ranged_bundle_takes_the_flag_of_its_price_list_on_an_existing_row(channel_full):
    """The row of a bundle was flagged, its price list is public again: the flag goes away with the next fill."""
    channel, _, currency, country = channel_full
    bundle = ProductRepresentation.objects.create(
        sku="BUNDLE", channel=channel, product_type="BUNDLE", kind_of_product="PHYSICAL"
    )
    ProductPrice.objects.create(
        product_representation=bundle, currency=currency, country=country, is_only_for_verified_user=True
    )
    snapshot = dict.fromkeys(
        ("special_gross", "special_net", "promo_badge", "special_from_date", "special_to_date", "tax_rate")
    ) | {"gross": 10, "net": 8, "final_gross": 10, "final_net": 8, "has_special_price": False}
    ranged = {"links_map": {"BUNDLE": {"SOLO": {"quantity": 1}}}, "defaults_per_bundle": {"BUNDLE": {"SOLO"}}}
    with patch("django_matrix.services.bundle_service.get_aggregated_bundle_price", return_value=(snapshot, False)):
        prices_worker.fill_ranged_bundles_read_model(channel, Mock(), ranged, {})
    assert _flags()["BUNDLE"] is False
