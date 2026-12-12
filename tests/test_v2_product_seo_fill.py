# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""v2 product SEO fields from PIM to the response: `noindex` and `og_image_url` through the fill, `ean` from PIM."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from django_matrix.models import Attribute
from tests.pim_fill import fill_product, set_pim_value

PRODUCTS = "/api/matrix/v2/test-v2/products/?currency=EUR&country=PL"
SEARCH = "/api/matrix/v2/test-v2/search/?currency=EUR&country=PL&language=en"
EAN = "5901234123457"


def _products(api, include="full", language="en", **params):
    query = "".join(f"&{key}={value}" for key, value in params.items())
    response = api.get(f"{PRODUCTS}&language={language}&include={include}{query}")
    assert response.status_code == 200
    return {product["sku"]: product for product in response.json()["results"]}


def _stored_noindex():
    return list(Attribute.objects.filter(feature_idx="noindex").values_list("attribute_value_text", flat=True))


class TestNoindex:
    @pytest.mark.parametrize("include", ["seo", "full"])
    @pytest.mark.parametrize("value", [True, False])
    def test_value_survives_the_fill(self, api, pim_product, value, include):
        set_pim_value(pim_product, "noindex", "BOOL", {"is_seo": True}, value_bool=value)
        fill_product(pim_product)

        product = _products(api, include)["PIM-1"]
        assert product["noindex"] is value
        assert product["seo_attributes"] == [{"feature_idx": "noindex", "value": str(value), "value_json": None}]

    def test_false_without_a_value(self, api, pim_product):
        fill_product(pim_product)

        assert _products(api)["PIM-1"]["noindex"] is False

    def test_switching_it_off_clears_the_stored_value(self, api, pim_product):
        set_pim_value(pim_product, "noindex", "BOOL", {"is_seo": True}, value_bool=True)
        fill_product(pim_product)
        assert _stored_noindex() == ["True"]

        set_pim_value(pim_product, "noindex", "BOOL", {"is_seo": True}, value_bool=False)
        fill_product(pim_product)

        assert _stored_noindex() == ["False"]
        assert _products(api)["PIM-1"]["noindex"] is False

    def test_removing_the_value_clears_the_stored_one(self, api, pim_product):
        value = set_pim_value(pim_product, "noindex", "BOOL", {"is_seo": True}, value_bool=True)
        fill_product(pim_product)
        value.delete()
        fill_product(pim_product)

        assert _stored_noindex() == []
        assert _products(api)["PIM-1"]["noindex"] is False

    def test_a_save_in_pim_reaches_the_response(self, api, pim_product):
        """The feature as PIM creates it and the write of its product form, not the rows these tests store."""
        from django_pim.services.product_service import update_product
        from django_pim.services.system_features import ensure_system_features

        assert "noindex" in ensure_system_features()
        for value in (True, False):
            update_product(
                "test-v2", "PIM-1", attributes=[{"feature_idx": "noindex", "value_bool": value}], ean=EAN, strict=True
            )
            fill_product(pim_product)

            product = _products(api)["PIM-1"]
            assert (product["noindex"], product["ean"]) == (value, EAN)

    def test_not_listed_as_a_product_attribute(self, api, pim_product):
        set_pim_value(pim_product, "noindex", "BOOL", {"is_seo": True}, value_bool=True)
        fill_product(pim_product)

        assert _products(api)["PIM-1"]["attributes"] == []


class TestOgImage:
    """PIM stores one value for all languages; a shop whose CSV created the feature has one per language."""

    @pytest.mark.parametrize("is_seo", [True, False], ids=["seeded_by_pim", "created_by_csv"])
    @pytest.mark.parametrize(
        ("feature_type", "value", "expected"),
        [
            ("VARCHAR255", {"value_txt": "/media/og.jpg"}, {"en": "/media/og.jpg", "pl": "/media/og.jpg"}),
            ("VARCHAR255_T9N", {"value_txt_t9n": {"pl": "/media/pl.jpg"}}, {"en": None, "pl": "/media/pl.jpg"}),
        ],
    )
    def test_both_feature_types(self, api, pim_product, channel_full, feature_type, value, expected, is_seo):
        from django_regional.models import Language

        polish, _ = Language.objects.get_or_create(
            iso2="pl", defaults={"iso3": "pol", "name_en": "polish", "name_pl": "polski", "name_source": "Polski"}
        )
        channel_full[0].languages.add(polish)
        set_pim_value(pim_product, "og_image", feature_type, {"is_seo": is_seo}, **value)
        fill_product(pim_product)

        for language, og_image_url in expected.items():
            assert _products(api, "seo", language)["PIM-1"]["og_image_url"] == og_image_url


def _pim_ean(sku, ean):
    from django_pim.models import RealProduct

    RealProduct.objects.create(sku=sku, ean=ean)


class TestEan:
    @pytest.mark.parametrize("include", ["seo", "full"])
    def test_value_from_pim(self, api, simple_product, include):
        _pim_ean("V2-SIMPLE-001", EAN)

        assert _products(api, include)["V2-SIMPLE-001"]["ean"] == EAN

    @pytest.mark.parametrize("ean", ["", None])
    def test_null_when_empty(self, api, simple_product, ean):
        _pim_ean("V2-SIMPLE-001", ean)

        assert _products(api)["V2-SIMPLE-001"]["ean"] is None

    def test_null_without_a_pim_product(self, api, simple_product):
        assert _products(api)["V2-SIMPLE-001"]["ean"] is None

    def test_configurable_has_none_and_each_variant_its_own(self, api, configurable_product):
        _pim_ean("V2-CFG-001", EAN)
        _pim_ean("V2-CFG-001-S", "5901234123464")
        _pim_ean("V2-CFG-001-L", "5901234123471")

        eans = {sku: product["ean"] for sku, product in _products(api).items()}

        assert eans == {"V2-CFG-001": None, "V2-CFG-001-S": "5901234123464", "V2-CFG-001-L": "5901234123471"}

    @pytest.mark.parametrize("include", ["", "attributes"])
    def test_absent_without_the_seo_group(self, api, simple_product, include):
        product = _products(api, include)["V2-SIMPLE-001"]

        assert not {"ean", "noindex"} & product.keys()

    def test_search_results_carry_it(self, api, many_sofas):
        _pim_ean("V2-SOFA-001", EAN)

        products = api.get(f"{SEARCH}&q=Sofa+1&include=seo").json()["products"]["results"]

        assert [(product["sku"], product["ean"], product["noindex"]) for product in products] == [
            ("V2-SOFA-001", EAN, False)
        ]

    @pytest.mark.parametrize(("include", "pim_reads"), [("", 0), ("seo", 1), ("full", 1)])
    def test_one_query_for_the_whole_page(self, api, many_sofas, include, pim_reads):
        for number in range(1, 6):
            _pim_ean(f"V2-SOFA-{number:03d}", f"590123412345{number}")
        one_row, whole_page = [], []
        for page_size, queries in ((1, one_row), (5, whole_page)):
            with CaptureQueriesContext(connection) as captured:
                assert len(_products(api, include, page_size=page_size)) == page_size
            queries += [query["sql"] for query in captured]

        assert len(whole_page) == len(one_row)
        assert sum("django_pim_realproduct" in sql for sql in whole_page) == pim_reads


class TestSeoFieldsOpenApi:
    def test_spec_lists_the_flat_fields(self):
        from drf_spectacular.generators import SchemaGenerator

        product = SchemaGenerator().get_schema(request=None, public=True)["components"]["schemas"]["ProductCore"]

        assert {"canonical_url", "og_image_url", "noindex", "ean"} <= product["properties"].keys()
        assert product["properties"]["noindex"]["type"] == "boolean"
        assert not {"canonical_url", "og_image_url", "noindex", "ean"} & set(product["required"])
