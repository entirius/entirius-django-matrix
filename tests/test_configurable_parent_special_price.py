# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The promotion of a configurable parent after a price fill.

- a parent whose variants share one regular price has no price range: its row carries that price and the cheapest
  special price of its variants, the same values in v1 and v2
- a parent with a price range carries the range of the special prices of its variants
- the order of the variants changes neither the promotion flag nor the cheapest special price, and nothing stays from a
  promotion that ended before the fill
"""

from decimal import Decimal
from itertools import permutations
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from django_matrix import settings as matrix_settings
from django_matrix.models import ProductPrice, ProductRepresentation
from django_matrix.workers import fill_read_model_prices as prices_worker
from django_matrix.workers.fill_read_model_prices import fill_read_model_prices

PARENT_SKU = "CFG-PARENT"
PRODUCTS_URL = "/api/matrix/v2/test-v2/products/?language=en&currency=EUR&country=PL"
V1_PROMOTIONS_URL = "/api/matrix/v1/test-v2/products/?language=en&currency=EUR&country=PL&has_special_price=true"
V1_PRODUCTS_URL = "/api/matrix/v1/test-v2/products/?language=en&currency=EUR&country=PL&fetch_full_data=true"
V2_FIELDS = ("gross", "net", "final_gross", "final_net", "special_gross", "special_net", "percent_off")
V2_RANGE_NET_FIELDS = ("range_from_net", "range_to_net", "range_from_special_net", "range_to_special_net")

# gross and net with 25% tax
REGULAR = (Decimal("500.00"), Decimal("400.00"))
SPECIAL = (Decimal("400.00"), Decimal("320.00"))
HIGHER_SPECIAL = (Decimal("450.00"), Decimal("360.00"))
HIGHER_REGULAR = (Decimal("800.00"), Decimal("640.00"))
DEARER_SPECIAL = (Decimal("700.00"), Decimal("560.00"))

REGULAR_ONLY = (*REGULAR, *REGULAR, None, None, None)
ON_PROMOTION = (*REGULAR, *SPECIAL, *SPECIAL, 20)

DATES = ("2020-01-01 00:00:00", "2099-01-01 00:00:00")
OTHER_DATES = ("2021-01-01 00:00:00", "2098-01-01 00:00:00")
ENDED = ("2019-01-01 00:00:00", "2019-06-01 00:00:00")
UPCOMING = ("2097-01-01 00:00:00", "2099-06-01 00:00:00")
PROMOTED = (REGULAR, SPECIAL, DATES)
PLAIN = (REGULAR, None)
DEARER = (HIGHER_REGULAR, None)
ONE_PRICE_FAMILIES = [(PROMOTED, PLAIN, PLAIN), (PLAIN, PROMOTED, PLAIN), (PLAIN, PLAIN, PROMOTED)]
PRICE_RANGE_FAMILIES = [(PROMOTED, DEARER, DEARER), (DEARER, PROMOTED, DEARER), (DEARER, DEARER, PROMOTED)]
NO_SPECIAL_RANGE = (None, None, None, None, None, None)


@pytest.fixture
def parent(channel_full):
    parent = ProductRepresentation.objects.create(
        sku=PARENT_SKU, channel=channel_full[0], product_type="CONFIGURABLE", kind_of_product="PHYSICAL"
    )
    for sku in ("CFG-1", "CFG-2", "CFG-3"):
        ProductRepresentation.objects.create(
            sku=sku, channel=channel_full[0], product_type="SIMPLE", kind_of_product="PHYSICAL", parent=parent
        )
    return parent


def _price_row(sku: str, regular: tuple, special: tuple | None, dates: tuple = (None, None)) -> SimpleNamespace:
    return SimpleNamespace(
        product=SimpleNamespace(sku=sku),
        tax_rate=None,
        gross_value=regular[0],
        net_value=regular[1],
        special_gross_value=special[0] if special else None,
        special_net_value=special[1] if special else None,
        special_from_date=dates[0],
        special_to_date=dates[1],
        is_egible_for_special_price=special is not None,
    )


def _fill(channel, *variants, product_id=None, omnibus=None):
    """Fill the prices from the (regular, special[, dates]) tuples of CFG-1, CFG-2, ..., in this order.

    product_id limits the fill to one product; omnibus maps a SKU to its omnibus price.
    """
    rows = [_price_row(f"CFG-{number}", *variant) for number, variant in enumerate(variants, start=1)]
    pricelist = SimpleNamespace(sale_channel=SimpleNamespace(is_only_for_verified_user=False))
    with (
        patch.object(prices_worker, "read_from_current", return_value=False),
        patch.object(prices_worker, "get_latest_pricelist", return_value=pricelist),
        patch.object(
            prices_worker,
            "get_price_qs_by_given_pricelist",
            side_effect=lambda pricelist, sku: [row for row in rows if sku in (None, row.product.sku)],
        ),
        patch.object(prices_worker, "cache_omnibus_price", return_value={"EUR": omnibus or {}}),
    ):
        fill_read_model_prices(channel=channel, product_id=product_id)


def _price(sku: str) -> ProductPrice:
    return ProductPrice.objects.get(product_representation__sku=sku)


def _v2(price: ProductPrice) -> tuple:
    return tuple(getattr(price, field) for field in V2_FIELDS)


def _promotion(price: ProductPrice) -> tuple:
    return price.has_special_price, price.special_from_date, price.special_to_date


def _special_range(price: ProductPrice) -> tuple:
    return (
        price.special_price_range_from,
        price.special_price_range_to,
        price.range_from_special_net,
        price.range_to_special_net,
        price.percent_off,
        price.promo_badge,
    )


def _row(price: ProductPrice) -> dict:
    return {field: getattr(price, field) for field in prices_worker._PP_UPDATE_FIELDS}


def _v1_promotion_skus(api) -> set:
    return {product["sku"] for product in api.get(V1_PROMOTIONS_URL).json()["data"]}


def _api_price(api) -> dict:
    products = api.get(PRODUCTS_URL).json()["results"]
    return next(product["price"] for product in products if product["sku"] == PARENT_SKU)


def _v1_api_price(api) -> dict:
    products = api.get(V1_PRODUCTS_URL).json()["data"]
    return next(product["price"] for product in products if product["sku"] == PARENT_SKU)


def test_parent_on_promotion_carries_the_special_price(channel_full, parent):
    _fill(channel_full[0], (REGULAR, SPECIAL), (REGULAR, SPECIAL))

    price = _price(PARENT_SKU)
    assert price.is_range is False
    assert _v2(price) == ON_PROMOTION
    assert (price.gross, price.final_gross, price.special_gross) == (
        price.price,
        price.final_price,
        price.special_price,
    )
    assert price.promo_badge == f"{price.percent_off}%"


def test_api_returns_the_special_price_of_the_parent(channel_full, parent, api):
    _fill(channel_full[0], (REGULAR, SPECIAL), (REGULAR, SPECIAL))

    price = _api_price(api)
    assert price["is_range"] is False
    assert price["has_special_price"] is True
    assert {field: price[field] for field in V2_FIELDS} == {
        "gross": "500.00",
        "net": "400.00",
        "final_gross": "400.00",
        "final_net": "320.00",
        "special_gross": "400.00",
        "special_net": "320.00",
        "percent_off": 20,
    }


@pytest.mark.parametrize("specials", list(permutations([SPECIAL, HIGHER_SPECIAL, None])))
def test_cheapest_special_price_wins_in_any_order(channel_full, parent, specials):
    for _ in range(2):
        _fill(channel_full[0], *((REGULAR, special) for special in specials))

        price = _price(PARENT_SKU)
        assert _v2(price) == ON_PROMOTION
        assert (price.final_price, price.special_price) == (SPECIAL[0], SPECIAL[0])


def test_promotion_starts_and_ends_on_an_existing_row(channel_full, parent):
    _fill(channel_full[0], (REGULAR, None), (REGULAR, None))
    assert _v2(_price(PARENT_SKU)) == REGULAR_ONLY

    _fill(channel_full[0], (REGULAR, SPECIAL), (REGULAR, SPECIAL))
    assert _v2(_price(PARENT_SKU)) == ON_PROMOTION

    _fill(channel_full[0], (REGULAR, None), (REGULAR, None))
    assert _v2(_price(PARENT_SKU)) == REGULAR_ONLY


def test_regular_price_change_reaches_an_existing_row(channel_full, parent):
    _fill(channel_full[0], (HIGHER_REGULAR, None), (HIGHER_REGULAR, None))
    _fill(channel_full[0], (REGULAR, None), (REGULAR, None))

    assert _v2(_price(PARENT_SKU)) == REGULAR_ONLY


def test_parent_that_had_a_price_range_gets_one_price(channel_full, parent):
    _fill(channel_full[0], (REGULAR, SPECIAL), (HIGHER_REGULAR, None))
    _fill(channel_full[0], (REGULAR, SPECIAL), (REGULAR, SPECIAL))

    price = _price(PARENT_SKU)
    assert _v2(price) == ON_PROMOTION
    assert [getattr(price, field) for field in V2_RANGE_NET_FIELDS] == [None] * 4


@pytest.mark.parametrize("variants", list(permutations([(REGULAR, SPECIAL), (REGULAR, None), (HIGHER_REGULAR, None)])))
def test_parent_with_a_price_range_keeps_its_range_fields(channel_full, parent, variants):
    for _ in range(2):
        _fill(channel_full[0], *variants)

        price = _price(PARENT_SKU)
        assert price.is_range is True
        assert (price.range_from, price.range_to) == (REGULAR[0], HIGHER_REGULAR[0])
        assert (price.special_price_range_from, price.special_price_range_to) == (SPECIAL[0], SPECIAL[0])
        assert [getattr(price, field) for field in V2_RANGE_NET_FIELDS] == [
            REGULAR[1],
            HIGHER_REGULAR[1],
            SPECIAL[1],
            SPECIAL[1],
        ]
        assert _v2(price) == (None, None, None, None, None, None, 20)


def test_variant_prices_are_their_own(channel_full, parent):
    for _ in range(2):
        _fill(channel_full[0], (REGULAR, SPECIAL), (REGULAR, None))

        assert _v2(_price("CFG-1")) == ON_PROMOTION
        assert _v2(_price("CFG-2")) == REGULAR_ONLY


@pytest.mark.parametrize(("special", "expected"), [(None, REGULAR_ONLY), (SPECIAL, ON_PROMOTION)])
def test_net_price_type_does_not_swap_gross_and_net(channel_full, parent, monkeypatch, special, expected):
    monkeypatch.setattr(matrix_settings, "PRICE_TYPE", "NET")

    for _ in range(2):
        _fill(channel_full[0], (REGULAR, special), (REGULAR, special))

        assert _v2(_price(PARENT_SKU)) == expected


@pytest.mark.parametrize("variants", ONE_PRICE_FAMILIES + PRICE_RANGE_FAMILIES)
def test_parent_is_on_promotion_when_any_variant_is(channel_full, parent, variants):
    for _ in range(2):
        _fill(channel_full[0], *variants)

        assert _promotion(_price(PARENT_SKU)) == (True, *DATES)


@pytest.mark.parametrize("variants", ONE_PRICE_FAMILIES)
def test_api_returns_the_promotion_of_a_parent_with_one_price(channel_full, parent, api, variants):
    _fill(channel_full[0], *variants)

    price = _api_price(api)
    assert (price["has_special_price"], price["final_gross"], price["percent_off"]) == (True, "400.00", 20)


@pytest.mark.parametrize("variants", PRICE_RANGE_FAMILIES)
def test_api_returns_the_promotion_of_a_parent_with_a_price_range(channel_full, parent, api, variants):
    _fill(channel_full[0], *variants)

    price = _api_price(api)
    assert (price["has_special_price"], price["range_from_special_gross"], price["percent_off"]) == (True, "400.00", 20)


@pytest.mark.parametrize("variants", ONE_PRICE_FAMILIES + PRICE_RANGE_FAMILIES)
def test_v1_promotion_listing_contains_the_parent(channel_full, parent, api, variants):
    _fill(channel_full[0], *variants)

    assert PARENT_SKU in _v1_promotion_skus(api)


@pytest.mark.parametrize("other_regular", [REGULAR, HIGHER_REGULAR])
def test_parent_leaves_the_promotion_when_it_ends(channel_full, parent, api, other_regular):
    _fill(channel_full[0], PROMOTED, (other_regular, None))
    for _ in range(2):
        _fill(channel_full[0], (REGULAR, None), (other_regular, None))

        assert _promotion(_price(PARENT_SKU)) == (False, None, None)
    assert PARENT_SKU not in _v1_promotion_skus(api)


def test_parent_without_a_promoted_variant_is_not_on_promotion(channel_full, parent):
    _fill(channel_full[0], (REGULAR, None), (REGULAR, None), (HIGHER_REGULAR, None))

    assert _promotion(_price(PARENT_SKU)) == (False, None, None)


def test_parent_takes_the_dates_of_the_last_promoted_variant(channel_full, parent):
    _fill(channel_full[0], PROMOTED, (REGULAR, HIGHER_SPECIAL, OTHER_DATES), (REGULAR, None))

    price = _price(PARENT_SKU)
    assert _promotion(price) == (True, *OTHER_DATES)
    assert price.final_gross == SPECIAL[0]


@pytest.mark.parametrize("other_regular", [REGULAR, HIGHER_REGULAR])
@pytest.mark.parametrize("dates", list(permutations([ENDED, UPCOMING, (None, None)])))
def test_parent_without_an_active_promotion_takes_the_dates_of_the_last_variant(
    channel_full, parent, api, other_regular, dates
):
    variants = [(regular, None, dates[index]) for index, regular in enumerate((REGULAR, other_regular, REGULAR))]
    for earlier in (None, variants, [PROMOTED, PLAIN, DEARER]):
        if earlier:
            _fill(channel_full[0], *earlier)
        _fill(channel_full[0], *variants)

        assert _promotion(_price(PARENT_SKU)) == (False, *dates[-1])
        for price in (_v1_api_price(api), _api_price(api)):
            assert (price["special_from_date"], price["special_to_date"]) == dates[-1]


@pytest.mark.parametrize("other_regular", [REGULAR, HIGHER_REGULAR])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_parent_takes_the_dates_of_the_promoted_variant_among_other_dates(
    channel_full, parent, api, other_regular, position
):
    variants = [(other_regular, None, ENDED), (other_regular, None, UPCOMING)]
    variants.insert(position, PROMOTED)
    for _ in range(2):
        _fill(channel_full[0], *variants)

        assert _promotion(_price(PARENT_SKU)) == (True, *DATES)
        for price in (_v1_api_price(api), _api_price(api)):
            assert (price["special_from_date"], price["special_to_date"]) == DATES


@pytest.mark.parametrize("variants", PRICE_RANGE_FAMILIES)
def test_price_range_loses_an_ended_promotion(channel_full, parent, api, variants):
    _fill(channel_full[0], *variants)
    assert _special_range(_price(PARENT_SKU)) == (SPECIAL[0], SPECIAL[0], SPECIAL[1], SPECIAL[1], 20, "20%")

    _fill(channel_full[0], *((regular, None) for regular, *_ in variants))

    price = _price(PARENT_SKU)
    assert (price.range_from, price.range_to) == (REGULAR[0], HIGHER_REGULAR[0])
    assert _special_range(price) == NO_SPECIAL_RANGE
    v2 = _api_price(api)
    assert [v2[field] for field in ("range_from_special_gross", "range_to_special_gross", "percent_off")] == [None] * 3
    v1 = _v1_api_price(api)
    assert [v1[field] for field in ("special_price_range_from", "special_price_range_to", "promo_badge")] == [None] * 3


@pytest.mark.parametrize("order", list(permutations(range(3))))
def test_price_range_keeps_only_the_promotion_that_still_runs(channel_full, parent, api, order):
    before = [(REGULAR, SPECIAL), (HIGHER_REGULAR, DEARER_SPECIAL), (HIGHER_REGULAR, None)]
    after = [(REGULAR, None), (HIGHER_REGULAR, DEARER_SPECIAL), (HIGHER_REGULAR, None)]
    _fill(channel_full[0], *(before[index] for index in order))
    _fill(channel_full[0], *(after[index] for index in order))

    price = _price(PARENT_SKU)
    assert (price.has_special_price, price.percent_off) == (True, None)
    assert (price.special_price_range_from, price.special_price_range_to) == (DEARER_SPECIAL[0], DEARER_SPECIAL[0])
    assert (price.range_from_special_net, price.range_to_special_net) == (DEARER_SPECIAL[1], DEARER_SPECIAL[1])
    assert _api_price(api)["range_from_special_gross"] == "700.00"


@pytest.mark.parametrize(
    ("variants", "badge"),
    [(order, None) for order in permutations([(HIGHER_REGULAR, DEARER_SPECIAL), PLAIN, DEARER])]
    + [(order, "10%") for order in permutations([(HIGHER_REGULAR, HIGHER_SPECIAL), PLAIN, DEARER])],
)
def test_badge_of_a_price_range_does_not_depend_on_the_variant_order(channel_full, parent, api, variants, badge):
    for _ in range(2):
        _fill(channel_full[0], *variants)

        price = _price(PARENT_SKU)
        assert (price.range_from, price.range_to) == (REGULAR[0], HIGHER_REGULAR[0])
        assert price.promo_badge == badge
        assert price.percent_off == (10 if badge else None)
        assert _v1_api_price(api)["promo_badge"] == badge


@pytest.mark.parametrize("variants", PRICE_RANGE_FAMILIES)
def test_price_range_follows_a_raised_special_price(channel_full, parent, variants):
    _fill(channel_full[0], *variants)
    _fill(channel_full[0], *((REGULAR, HIGHER_SPECIAL) if variant is PROMOTED else variant for variant in variants))

    assert _special_range(_price(PARENT_SKU)) == (
        HIGHER_SPECIAL[0],
        HIGHER_SPECIAL[0],
        HIGHER_SPECIAL[1],
        HIGHER_SPECIAL[1],
        10,
        "10%",
    )


def test_price_range_turned_into_one_price_loses_an_ended_promotion(channel_full, parent, api):
    _fill(channel_full[0], PROMOTED, DEARER)
    _fill(channel_full[0], PLAIN, PLAIN)

    price = _price(PARENT_SKU)
    assert price.is_range is False
    assert (price.price, price.final_price, price.special_price, price.promo_badge) == (
        REGULAR[0],
        REGULAR[0],
        None,
        None,
    )
    assert price.special_price_tax_config_opposite is None
    assert _v2(price) == REGULAR_ONLY
    v2 = _api_price(api)
    assert (v2["final_gross"], v2["special_gross"], v2["percent_off"]) == ("500.00", None, None)
    v1 = _v1_api_price(api)
    assert (v1["price"], v1["special_price"], v1["promo_badge"]) == ("500.00", None, None)


@pytest.mark.parametrize("variants", ONE_PRICE_FAMILIES)
def test_one_price_loses_the_badge_of_an_ended_promotion(channel_full, parent, api, variants):
    _fill(channel_full[0], *variants)
    assert _price(PARENT_SKU).promo_badge == "20%"

    _fill(channel_full[0], PLAIN, PLAIN, PLAIN)

    assert _price(PARENT_SKU).promo_badge is None
    assert _v1_api_price(api)["promo_badge"] is None


def test_new_promotion_does_not_show_the_discount_of_an_ended_one(channel_full, parent, api):
    _fill(channel_full[0], PLAIN, (REGULAR, SPECIAL), DEARER)
    _fill(channel_full[0], PLAIN, (HIGHER_REGULAR, DEARER_SPECIAL), PLAIN)

    price = _api_price(api)
    assert (price["has_special_price"], price["range_from_special_gross"], price["percent_off"]) == (
        True,
        "700.00",
        None,
    )


@pytest.mark.parametrize("variants", ONE_PRICE_FAMILIES + PRICE_RANGE_FAMILIES)
def test_running_promotion_stays_the_same_over_repeated_fills(channel_full, parent, variants):
    omnibus = {"CFG-1": Decimal("410.00"), "CFG-3": Decimal("430.00")}
    _fill(channel_full[0], *variants, omnibus=omnibus)
    first_fill = _row(_price(PARENT_SKU))
    assert (first_fill["has_special_price"], first_fill["percent_off"]) == (True, 20)

    for product_id in (None, "CFG-1", "CFG-2", "CFG-3", PARENT_SKU, None):
        _fill(channel_full[0], *variants, product_id=product_id, omnibus=omnibus)

        assert _row(_price(PARENT_SKU)) == first_fill


@pytest.mark.parametrize("product_id", ["CFG-1", "CFG-2", "CFG-3"])
@pytest.mark.parametrize("variants", ONE_PRICE_FAMILIES + PRICE_RANGE_FAMILIES)
def test_fill_of_any_variant_removes_an_ended_promotion(channel_full, parent, variants, product_id):
    _fill(channel_full[0], *variants)
    _fill(channel_full[0], *((regular, None) for regular, *_ in variants), product_id=product_id)

    price = _price(PARENT_SKU)
    assert _special_range(price) == NO_SPECIAL_RANGE
    assert _promotion(price) == (False, None, None)


@pytest.mark.parametrize("other_regular", [REGULAR, HIGHER_REGULAR])
def test_parent_loses_the_omnibus_price_its_variants_no_longer_have(channel_full, parent, api, other_regular):
    _fill(channel_full[0], PROMOTED, DEARER, omnibus={"CFG-1": Decimal("410.00"), "CFG-2": Decimal("710.00")})
    price = _price(PARENT_SKU)
    assert (price.omnibus_price_from, price.omnibus_price_to) == (Decimal("410.00"), Decimal("710.00"))

    _fill(channel_full[0], PLAIN, (other_regular, None))

    v1 = _v1_api_price(api)
    assert [v1[field] for field in ("omnibus_price", "omnibus_price_from", "omnibus_price_to")] == [None] * 3


def test_fill_without_a_readable_price_keeps_the_stored_promotion(channel_full, parent):
    _fill(channel_full[0], PROMOTED, DEARER)
    stored = _row(_price(PARENT_SKU))

    unreadable = ((None, None), None)
    _fill(channel_full[0], unreadable, unreadable)

    assert _row(_price(PARENT_SKU)) == stored


@pytest.mark.parametrize("order", list(permutations(range(3))))
def test_price_range_has_no_promotion_while_the_promoted_variant_is_unreadable(channel_full, parent, order):
    unreadable = (REGULAR, (SPECIAL[0], None), DATES)
    readable_fill = [(PROMOTED, PLAIN, DEARER)[index] for index in order]
    unreadable_fill = [(unreadable, PLAIN, DEARER)[index] for index in order]
    _fill(channel_full[0], *readable_fill)
    stored = _row(_price(PARENT_SKU))
    assert (stored["has_special_price"], stored["promo_badge"]) == (True, "20%")

    _fill(channel_full[0], *unreadable_fill)

    price = _price(PARENT_SKU)
    assert (price.range_from, price.range_to) == (REGULAR[0], HIGHER_REGULAR[0])
    assert _special_range(price) == NO_SPECIAL_RANGE
    assert _promotion(price) == (False, None, None)

    _fill(channel_full[0], *readable_fill)

    assert _row(_price(PARENT_SKU)) == stored
