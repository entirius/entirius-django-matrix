# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""`subnames` collects the values of the PIM features `subname1`, `subname` and `subname2`.

PIM and the CMS write `subname` and `subname2`; `subname1` is the older name of the first one, in use in live shops.
"""

from unittest.mock import MagicMock, patch

import pytest

from django_matrix.models import Attribute, ProductT9N
from django_matrix.workers import fill_read_model_products_and_attributes as worker
from tests.pim_fill import fill_product, set_pim_value

PRODUCTS = "/api/matrix/v2/test-v2/products/?language=en&currency=EUR&country=PL"
SEARCH = "/api/matrix/v2/test-v2/search/?language=en&currency=EUR&country=PL"
SETTING = "django_matrix.settings.PRODUCT_ADDITIONAL_ATTRIBUTES"


def _fill_with(product, **subnames):
    """Store the values in the given order, which is the order an unordered read tends to return.

    The features are not searchable (PIM's default for them), so a search can match only `subnames`.
    """
    for idx, value in subnames.items():
        set_pim_value(product, idx, "TEXT_T9N", {"is_searchable": False}, value_txt_t9n={"en": value})
    fill_product(product)


def _subnames(api):
    return api.get(PRODUCTS).json()["results"][0]["subnames"]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"subname": "Soy candle"}, ["Soy candle"]),
        ({"subname2": "180 ml", "subname": "Soy candle"}, ["Soy candle", "180 ml"]),
        ({"subname2": "180 ml", "subname1": "Vanilla"}, ["Vanilla", "180 ml"]),
        ({"subname2": "C", "subname": "B", "subname1": "A"}, ["A", "B", "C"]),
        ({"subname": "Same", "subname1": "Same", "subname2": "180 ml"}, ["Same", "180 ml"]),
        ({"subname1": "Same", "subname2": "Same"}, ["Same"]),
    ],
    ids=["subname", "subname_first", "subname1_still_works", "all_three", "both_names_of_one", "no_duplicates"],
)
def test_default_list(api, pim_product, values, expected):
    _fill_with(pim_product, **values)

    assert _subnames(api) == expected


def test_a_shop_with_its_own_list_keeps_it(api, pim_product, monkeypatch):
    monkeypatch.setattr(SETTING, ["badge", "subname2", "subname1", "brand"])
    _fill_with(pim_product, subname="not in the list", subname1="A", subname2="C")

    assert _subnames(api) == ["C", "A"]


def test_each_language_has_its_own_values(pim_product, channel_full):
    from django_regional.models import Language

    Language.objects.get_or_create(
        iso2="pl", defaults={"iso3": "pol", "name_en": "polish", "name_pl": "polski", "name_source": "Polski"}
    )
    set_pim_value(pim_product, "subname", "TEXT_T9N", value_txt_t9n={"en": "Candle", "pl": "Świeca"})
    set_pim_value(pim_product, "subname2", "TEXT_T9N", value_txt_t9n={"en": "Candle", "pl": ""})
    fill_product(pim_product)

    assert dict(ProductT9N.objects.values_list("language__iso2", "subnames")) == {"en": ["Candle"], "pl": ["Świeca"]}


@pytest.mark.parametrize("full_text", [False, True], ids=["ilike", "full_text"])
def test_search_finds_the_product_by_subname(api, pim_product, monkeypatch, full_text):
    monkeypatch.setattr("django_matrix.settings.MATRIX_FULL_TEXT_SEARCH", full_text)
    _fill_with(pim_product, subname="Bergamot")

    results = api.get(f"{SEARCH}&q=bergamot").json()["products"]["results"]

    assert [product["sku"] for product in results] == ["PIM-1"]


def test_a_visible_subname_stays_in_attributes(pim_product):
    """It had a row there before it counted as a subname; `subname1` never had one."""
    for idx in ("subname", "subname1"):
        feature = set_pim_value(pim_product, idx, "TEXT_T9N", {"is_visible": True}, value_txt_t9n={"en": idx}).feature
        feature.features_sets.add(pim_product.feature_set)
    fill_product(pim_product)

    assert list(Attribute.objects.values_list("feature_idx", flat=True)) == ["subname"]


@pytest.mark.parametrize("idx", ["subname", "subname2"])
def test_a_cleared_value_is_not_an_error(pim_product, idx):
    set_pim_value(pim_product, idx, "TEXT_T9N", {"is_searchable": False}, value_txt_t9n={})
    logger = MagicMock()
    with patch.object(worker, "ProcessLogger", return_value=logger):
        fill_product(pim_product)

    logger.exception.assert_not_called()
    assert ProductT9N.objects.get(language__iso2="en").subnames is None
