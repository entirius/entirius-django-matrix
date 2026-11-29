# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The categories of a v2 product answer in the requested language, by the rule of the categories endpoint.

The read model stores a product's categories once, in the channel's default language (`categories_data`). The
products endpoint passed them through, so a product asked for in another language listed its category by the
default language's name and url_key, while the breadcrumb path of the same entry was translated. The entry, its
path and the categories endpoint now share one rule (`category_service.category_label`): the name falls back as
`ProductCategory.name_lang`, the url_key to the idx.
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

BASE = "/api/matrix/v2/test-v2/products/?currency=EUR&country=PL"
SEARCH = "/api/matrix/v2/test-v2/search/?currency=EUR&country=PL"


def _language(iso2: str, name: str):
    from django_regional.models import Language

    language, _ = Language.objects.get_or_create(
        iso2=iso2, defaults={"iso3": f"{iso2}x", "name_en": name, "name_pl": name, "name_source": name}
    )
    return language


def _pim_channel(idx: str, lang, currency):
    from django_pim.models import Channel as PimChannel

    channel, _ = PimChannel.objects.get_or_create(
        idx=idx, defaults={"name": idx, "default_language": lang, "default_currency": currency}
    )
    return channel


def _category(shop, idx: str, names: dict, url_keys: dict, parent=None):
    from django_pim.models import ProductCategory

    return ProductCategory.objects.create(
        shop=shop,
        idx=idx,
        name_t9n=names,
        url_key_t9n=url_keys,
        parent_category=parent,
        is_active=True,
        is_in_menu=True,
        tree_deep=0 if parent is None else parent.tree_deep + 1,
        position=1,
    )


@pytest.fixture
def chairs_in_pim(channel_full, simple_product):
    """The product's category `chairs` (stored in English, the channel default) under `furniture`, in PIM: Polish
    texts, an empty German one, no Czech key at all; a second PIM shop holds a `chairs` of its own."""
    try:
        import django_pim  # noqa: F401
    except ImportError:
        pytest.skip("django_pim not available")

    ch, lang, currency, _ = channel_full
    ch.languages.add(_language("pl", "polish"), _language("de", "german"), _language("cs", "czech"))
    shop = _pim_channel("test-v2", lang, currency)
    furniture = _category(shop, "furniture", {"en": "Furniture", "pl": "Meble"}, {"en": "furniture", "pl": "meble"})
    _category(
        shop,
        "chairs",
        {"en": "Chairs", "pl": "Krzesła", "de": ""},
        {"en": "chairs", "pl": "krzesla", "de": ""},
        parent=furniture,
    )
    other = _pim_channel("other-shop", lang, currency)
    _category(other, "chairs", {"en": "Seats", "pl": "Siedziska"}, {"en": "seats", "pl": "siedziska"})


def _entry(api, query: str) -> dict:
    response = api.get(f"{BASE}&{query}")
    assert response.status_code == 200
    (category,) = response.json()["results"][0]["categories"]
    return category


@pytest.mark.django_db
@pytest.mark.parametrize("include", ["", "&include=full"])
def test_category_name_and_url_key_follow_the_language(api, chairs_in_pim, include):
    category = _entry(api, f"language=pl{include}")

    assert (category["idx"], category["name"], category["url_key"]) == ("chairs", "Krzesła", "krzesla")


@pytest.mark.django_db
def test_the_path_is_translated_and_ends_with_the_entry(api, chairs_in_pim):
    category = _entry(api, "language=pl&include=full")

    assert category["path"] == [{"name": "Krzesła", "url_key": "krzesla"}]
    assert category["path"][-1] == {"name": category["name"], "url_key": category["url_key"]}


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["de", "cs"])
def test_a_missing_translation_falls_back_like_the_categories_endpoint(api, chairs_in_pim, language):
    """An empty text (`de`) and an absent key (`cs`) alike: the name of the shop's default language, the idx."""
    category = _entry(api, f"language={language}&include=full")
    response = api.get(f"/api/matrix/v2/test-v2/categories/?language={language}")
    tree = {node["idx"]: node for root in response.json() for node in [root, *(root.get("children") or [])]}

    assert (category["name"], category["url_key"]) == ("Chairs", "chairs")
    assert category["path"][-1] == {"name": category["name"], "url_key": category["url_key"]}
    assert {key: tree["chairs"][key] for key in ("name", "url_key")} == category["path"][-1]


@pytest.mark.django_db
def test_search_lists_product_categories_by_the_same_rule(api, chairs_in_pim, searchable_channel):
    response = api.get(f"{SEARCH}&language=pl&q=krzes")
    (product,) = response.json()["products"]["results"]

    assert [(c["name"], c["url_key"]) for c in product["categories"]] == [("Krzesła", "krzesla")]


@pytest.mark.django_db
def test_a_category_of_another_shop_with_the_same_idx_is_not_used(api, chairs_in_pim):
    category = _entry(api, "language=en&include=full")

    assert (category["name"], category["url_key"]) == ("Chairs", "chairs")


def _queries(api, url: str) -> int:
    with CaptureQueriesContext(connection) as queries:
        assert api.get(url).status_code == 200
    return len(queries)


@pytest.mark.django_db
@pytest.mark.parametrize("include", ["", "&include=full"])
def test_more_categories_cost_no_more_queries(api, chairs_in_pim, simple_product, include, django_assert_num_queries):
    """One PIM query for every category of the page: none per category, none for its shop's default language."""
    from django_pim.models import Channel as PimChannel

    url = f"{BASE}&language=pl{include}"
    baseline = _queries(api, url)
    shop = PimChannel.objects.get(idx="test-v2")
    parent = _category(shop, "rooms", {"en": "Rooms"}, {"en": "rooms"})
    for number in range(4):
        _category(shop, f"room-{number}", {"en": f"Room {number}"}, {"en": f"room-{number}"}, parent=parent)
    simple_product.categories_data += [
        {"idx": f"room-{n}", "name": f"Room {n}", "url_key": f"room-{n}"} for n in range(4)
    ]
    simple_product.save(update_fields=["categories_data"])

    with django_assert_num_queries(baseline):
        response = api.get(url)
    assert len(response.json()["results"][0]["categories"]) == 5
