# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""JSON and JSON_T9N attributes of a v2 product are structured data, not display text.

The serializer turned the stored object into its Python repr (`"{'lumen': 40}"`) and returned it as `value`, the
translated display text a storefront prints next to the feature name, and a JSON_T9N attribute came with every
language at once. `value` is now null for both types and `value_json` carries the object: as stored for JSON, the
requested language's for JSON_T9N.
"""

import pytest

URL = "/api/matrix/v2/test-v2/products/?language=en&currency=EUR&country=PL&include=attributes"
LIGHT = {"lumen": 40, "kelvin": 2700}
CARD = {"en": {"place": "Clock street", "humidity": 81}, "pl": {"miejsce": "ul. Zegarowa", "wilgotnosc": 81}}


@pytest.fixture
def json_attributes(simple_product):
    from django_matrix.models import Attribute

    for idx, feature_type, value in (("light", "JSON", LIGHT), ("record", "JSON_T9N", CARD)):
        Attribute.objects.create(
            product=simple_product,
            hash=f"json-{idx}",
            feature_idx=idx,
            feature_type=feature_type,
            feature_name_t9n={"en": idx.title()},
            attribute_value_json=value,
            is_visible=True,
            has_visual_asset=False,
            is_comparable=False,
            is_seo=False,
        )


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
def test_a_json_t9n_attribute_without_the_language_has_no_object(api, json_attributes, channel_full):
    from django_regional.models import Language

    ch, *_ = channel_full
    ch.languages.add(Language.objects.get_or_create(iso2="de", defaults={"iso3": "deu", "name_en": "german"})[0])

    record = _attributes(api, URL.replace("language=en", "language=de"))["record"]

    assert (record["value"], record["value_json"]) == (None, None)


@pytest.mark.django_db
def test_other_attributes_have_no_json_value(api, json_attributes):
    attributes = _attributes(api)

    assert attributes["weight"]["value"] == "5.5"
    assert all(a["value_json"] is None for idx, a in attributes.items() if idx not in {"light", "record"})
