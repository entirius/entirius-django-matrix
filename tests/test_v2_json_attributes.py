# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""JSON and JSON_T9N attributes of a v2 product are structured data, not display text.

The serializer turned the stored object into its Python repr (`"{'lumen': 40}"`) and returned it as `value`, the
translated display text a storefront prints next to the feature name, and a JSON_T9N attribute came with every
language at once. `value` is now null for both types and `value_json` carries the value: as stored for JSON (any JSON
value), for JSON_T9N the requested language's, falling back as PIM's `ProductAttribute` does (the channel's default
language, `T9N_DEFAULT_LANG`, any language).
"""

import pytest

URL = "/api/matrix/v2/test-v2/products/?language=en&currency=EUR&country=PL&include=attributes"
LIGHT = {"lumen": 40, "kelvin": 2700}
CARD = {"en": {"place": "Clock street", "humidity": 81}, "pl": {"miejsce": "ul. Zegarowa", "wilgotnosc": 81}}


@pytest.fixture
def json_attributes(simple_product):
    from django_matrix.models import Attribute

    rows = (("light", "JSON", LIGHT, False), ("record", "JSON_T9N", CARD, False), ("lumen", "JSON", 40, False))
    rows += (("seo-card", "JSON_T9N", CARD, True),)
    for idx, feature_type, value, seo in rows:
        Attribute.objects.create(
            product=simple_product,
            hash=f"json-{idx}",
            feature_idx=idx,
            feature_type=feature_type,
            feature_name_t9n={"en": idx.title()},
            attribute_value_json=value,
            is_visible=not seo,
            has_visual_asset=False,
            is_comparable=False,
            is_seo=seo,
        )


def _add_language(channel_full, iso2: str):
    from django_regional.models import Language

    ch, *_ = channel_full
    ch.languages.add(Language.objects.get_or_create(iso2=iso2, defaults={"iso3": f"{iso2}x", "name_en": iso2})[0])


def _attributes(api, url: str = URL) -> dict[str, dict]:
    response = api.get(url)
    assert response.status_code == 200
    return {a["feature_idx"]: a for a in response.json()["results"][0]["attributes"]}


@pytest.mark.django_db
def test_a_json_attribute_has_no_display_value_and_carries_the_object(api, json_attributes):
    light = _attributes(api)["light"]

    assert (light["value"], light["value_json"]) == (None, LIGHT)


@pytest.mark.django_db
def test_a_json_t9n_attribute_carries_the_requested_language_only(api, json_attributes):
    record = _attributes(api)["record"]

    assert (record["value"], record["value_json"]) == (None, CARD["en"])


@pytest.mark.django_db
def test_a_json_t9n_attribute_without_the_language_falls_back_to_the_channel_default(
    api, json_attributes, channel_full
):
    _add_language(channel_full, "de")

    record = _attributes(api, URL.replace("language=en", "language=de"))["record"]

    assert (record["value"], record["value_json"]) == (None, CARD["en"])


@pytest.mark.django_db
def test_a_json_t9n_attribute_with_none_of_the_defaults_falls_back_to_any_language(
    api, json_attributes, channel_full, settings
):
    """The channel default (`en`) and `T9N_DEFAULT_LANG` are missing from the value: the language it has."""
    from django_matrix.models import Attribute

    _add_language(channel_full, "de")
    Attribute.objects.filter(feature_idx="record").update(attribute_value_json={"pl": CARD["pl"], "cs": None})
    settings.T9N_DEFAULT_LANG = "fr"

    record = _attributes(api, URL.replace("language=en", "language=de"))["record"]

    assert record["value_json"] == CARD["pl"]


@pytest.mark.django_db
def test_a_scalar_json_value_is_returned_as_it_is(api, json_attributes):
    lumen = _attributes(api)["lumen"]

    assert (lumen["value"], lumen["value_json"]) == (None, 40)


@pytest.mark.django_db
def test_seo_attributes_carry_the_json_value(api, json_attributes):
    response = api.get(URL.replace("include=attributes", "include=seo"))
    seo = {a["feature_idx"]: a for a in response.json()["results"][0]["seo_attributes"]}

    assert seo["seo-card"] == {"feature_idx": "seo-card", "value": None, "value_json": CARD["en"]}
    assert seo["meta_kw"]["value_json"] is None


@pytest.mark.django_db
def test_other_attributes_have_no_json_value(api, json_attributes):
    attributes = _attributes(api)

    assert attributes["weight"]["value"] == "5.5"
    assert all(a["value_json"] is None for idx, a in attributes.items() if idx not in {"light", "record", "lumen"})
