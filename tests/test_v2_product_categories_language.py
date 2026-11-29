# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The categories of a v2 product answer in the requested language.

The read model stores a product's categories once, in the channel's default language (`categories_data`). The
products endpoint passed them through, so a product asked for in another language listed its category by the
default language's name and url_key, while the breadcrumb path of the same entry was translated.
"""

import pytest

BASE = "/api/matrix/v2/test-v2/products/?currency=EUR&country=PL"


def _language(iso2: str, name: str):
    from django_regional.models import Language

    language, _ = Language.objects.get_or_create(
        iso2=iso2, defaults={"iso3": f"{iso2}x", "name_en": name, "name_pl": name, "name_source": name}
    )
    return language


@pytest.fixture
def chairs_in_pim(channel_full, simple_product):
    """The product's category `chairs` (stored in English, the channel default) in PIM: Polish, no German text."""
    try:
        from django_pim.models import Channel as PimChannel
        from django_pim.models import ProductCategory
    except ImportError:
        pytest.skip("django_pim not available")

    ch, lang, currency, _ = channel_full
    ch.languages.add(_language("pl", "polish"), _language("de", "german"))
    pim_ch, _ = PimChannel.objects.get_or_create(
        idx="test-v2", defaults={"name": "Test v2 PIM", "default_language": lang, "default_currency": currency}
    )
    return ProductCategory.objects.create(
        shop=pim_ch,
        idx="chairs",
        url_key_t9n={"en": "chairs", "pl": "krzesla", "de": ""},
        name_t9n={"en": "Chairs", "pl": "Krzesła", "de": ""},
        is_active=True,
        is_in_menu=True,
        tree_deep=0,
        position=1,
    )


def _category(api, query: str) -> dict:
    response = api.get(f"{BASE}&{query}")
    assert response.status_code == 200
    (category,) = response.json()["results"][0]["categories"]
    return category


@pytest.mark.django_db
@pytest.mark.parametrize("include", ["", "&include=full"])
def test_category_name_and_url_key_follow_the_language(api, chairs_in_pim, include):
    category = _category(api, f"language=pl{include}")

    assert (category["idx"], category["name"], category["url_key"]) == ("chairs", "Krzesła", "krzesla")


@pytest.mark.django_db
def test_the_default_language_is_unchanged(api, chairs_in_pim):
    category = _category(api, "language=en&include=full")

    assert (category["name"], category["url_key"], category["path"]) == (
        "Chairs",
        "chairs",
        [],
    )


@pytest.mark.django_db
def test_a_missing_translation_keeps_the_stored_values(api, chairs_in_pim):
    category = _category(api, "language=de")

    assert (category["name"], category["url_key"]) == ("Chairs", "chairs")
