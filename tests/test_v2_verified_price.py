# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""v2 and a price flagged ``is_only_for_verified_user``.

The public endpoints share one cached answer between callers, so they hide the price from everyone and give no way to
work it out. A verified customer reads it from ``prices/``.
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from django_matrix.models import ProductPrice, ProductRepresentation, ProductT9N

BASE = "/api/matrix/v2/test-v2"
REGION = "language=en&currency=EUR&country=PL"


def _flag(*products) -> None:
    ProductPrice.objects.filter(product_representation__in=products).update(is_only_for_verified_user=True)


def _get(api, path: str, query: str = "") -> dict:
    response = api.get(f"{BASE}/{path}/?{REGION}{query}")
    assert response.status_code == 200
    return response.json()


def _skus(data: dict) -> list[str]:
    return [product["sku"] for product in data["results"]]


@pytest.fixture
def flagged_product(simple_product):
    _flag(simple_product)
    return simple_product


@pytest.fixture
def mixed_products(searchable_channel):
    """P-10, P-20, P-30 with public prices 10, 20, 30, and three flagged products whose ids, SKUs and prices all run in
    a different order: H-B 25, H-C 5, H-A 99."""
    channel, language, currency, country = searchable_channel
    for sku, price in [("H-B", 25), ("P-20", 20), ("H-C", 5), ("P-30", 30), ("P-10", 10), ("H-A", 99)]:
        product = ProductRepresentation.objects.create(
            sku=sku, channel=channel, product_type="SIMPLE", kind_of_product="PHYSICAL", on_stock=True
        )
        ProductT9N.objects.create(product_representation=product, language=language, name=f"Sofa {sku}")
        ProductPrice.objects.create(
            product_representation=product,
            currency=currency,
            country=country,
            price=Decimal(price),
            final_price=Decimal(price),
            is_only_for_verified_user=sku.startswith("H"),
        )


@pytest.fixture
def log_in(api, regular_user):
    def _log_in(is_verified: bool | None) -> None:
        """None: a user without a customer."""
        if is_verified is not None:
            regular_user.customer = SimpleNamespace(is_verified=is_verified)
        api.force_authenticate(user=regular_user)

    return _log_in


# ── Public endpoints ────────────────────────────────────────────────


@pytest.mark.usefixtures("mixed_products")
def test_listing_and_search_hide_the_flagged_prices_only(api):
    listed = _get(api, "products")["results"]
    found = _get(api, "search", "&q=sofa")["products"]["results"]
    for products in (listed, found):
        finals = {product["sku"]: product["price"] and product["price"]["final_gross"] for product in products}
        assert finals == {"H-A": None, "H-B": None, "H-C": None, "P-10": "10.00", "P-20": "20.00", "P-30": "30.00"}


@pytest.mark.usefixtures("mixed_products")
@pytest.mark.parametrize(
    ("direction", "expected"),
    [("asc", ["P-10", "P-20", "P-30", "H-B", "H-C", "H-A"]), ("desc", ["P-30", "P-20", "P-10", "H-A", "H-C", "H-B"])],
)
def test_price_sort_does_not_rank_the_flagged_products(api, direction, expected):
    """They come last, by id. Walked two per page: none is repeated or lost."""
    pages = [_get(api, "products", f"&s_price={direction}&page_size=2&page={page}") for page in (1, 2, 3)]
    assert [sku for page in pages for sku in _skus(page)] == expected


@pytest.mark.usefixtures("mixed_products")
def test_default_order_by_price_does_not_rank_the_flagged_products(api, channel_full):
    channel = channel_full[0]
    channel.default_order = "price"
    channel.save(update_fields=["default_order"])
    assert _skus(_get(api, "products")) == ["P-10", "P-20", "P-30", "H-B", "H-C", "H-A"]


@pytest.mark.usefixtures("mixed_products")
def test_price_filter_does_not_match_the_flagged_products(api):
    query = "&r_price=1&r_price=25"
    assert sorted(_skus(_get(api, "products", query))) == ["P-10", "P-20"]
    assert _get(api, "products/count", query)["count"] == 2


@pytest.mark.usefixtures("mixed_products")
def test_options_price_range_leaves_the_flagged_prices_out(api):
    ranges = {option["idx"]: option for option in _get(api, "options")["ranges"]}
    assert (ranges["price"]["min"], ranges["price"]["max"]) == (10.0, 30.0)


def test_omnibus_leaves_the_flagged_product_out(api, simple_product):
    ProductPrice.objects.filter(product_representation=simple_product).update(omnibus_price=Decimal("75.00"))
    query = f"&sku={simple_product.sku}"
    assert _get(api, "omnibus", query)[simple_product.sku]["omnibus_gross"] == "75.00"
    _flag(simple_product)
    assert _get(api, "omnibus", query) == {}


# ── prices/ ─────────────────────────────────────────────────────────


def test_verified_customer_reads_the_price_hidden_in_products(api, simple_product, log_in):
    query = f"&sku={simple_product.sku}"
    public_price = _get(api, "products", query)["results"][0]["price"]
    _flag(simple_product)
    log_in(is_verified=True)
    assert _get(api, "products", query)["results"][0]["price"] is None
    assert _get(api, "prices", query) == {simple_product.sku: public_price}


def test_verified_customer_reads_the_range_of_a_configurable_product(api, configurable_product, log_in):
    _flag(configurable_product)
    log_in(is_verified=True)
    price = _get(api, "prices", f"&sku={configurable_product.sku}")[configurable_product.sku]
    assert (price["is_range"], price["range_from_gross"], price["range_to_gross"]) == (True, "500.00", "1200.00")


@pytest.mark.parametrize("is_verified", [False, None], ids=["unverified", "no_customer"])
def test_nobody_else_reads_the_flagged_price(api, flagged_product, log_in, is_verified):
    log_in(is_verified)
    assert _get(api, "prices", f"&sku={flagged_product.sku}") == {}


@pytest.mark.usefixtures("mixed_products")
def test_prices_answer_only_flagged_skus_in_one_query(api, log_in, channel_full):
    log_in(is_verified=True)
    with CaptureQueriesContext(connection) as queries:
        prices = _get(api, "prices", "&sku=H-A&sku=H-B&sku=H-C&sku=P-10&sku=MISSING")
    assert {sku: price["final_gross"] for sku, price in prices.items()} == {
        "H-A": "99.00",
        "H-B": "25.00",
        "H-C": "5.00",
    }
    assert len([q for q in queries if "django_matrix_productprice" in q["sql"]]) == 1


def test_too_many_skus_are_refused(api, log_in, channel_full):
    log_in(is_verified=True)
    query = "".join(f"&sku=S-{n}" for n in range(101))
    assert api.get(f"{BASE}/prices/?{REGION}{query}").status_code == 400
