# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""v2 SEO fields: category list rows carry noindex/canonical_url, product seo/full carry canonical_url/og_image_url."""

from unittest.mock import MagicMock

import pytest

CATEGORIES = "/api/matrix/v2/test-v2/categories/"
PRODUCTS = "/api/matrix/v2/test-v2/products/?language=en&currency=EUR&country=PL"


@pytest.fixture
def seo_categories(channel_full):
    try:
        from django_pim.models import Channel as PimChannel
        from django_pim.models import ProductCategory
    except ImportError:
        pytest.skip("django_pim not available")

    _, lang, currency, _ = channel_full
    pim_ch, _ = PimChannel.objects.get_or_create(
        idx="test-v2", defaults={"name": "Test v2 PIM", "default_language": lang, "default_currency": currency}
    )

    def _cat(idx, parent, deep, **extra):
        return ProductCategory.objects.create(
            shop=pim_ch,
            idx=idx,
            url_key_t9n={"en": idx},
            name_t9n={"en": idx},
            parent_category=parent,
            is_active=True,
            is_in_menu=True,
            tree_deep=deep,
            position=1,
            **extra,
        )

    root = _cat("root", None, 0)
    _cat("hidden", root, 1, noindex=True, canonical_url_t9n={"en": "https://shop.test/other"})
    plain = _cat("plain", root, 1, canonical_url_t9n={"en": ""})
    _cat("nested", plain, 2, noindex=True, canonical_url_t9n={"en": "https://shop.test/nested"})


def _row(rows, url_key):
    return next(r for r in rows if r["url_keys"]["en"] == url_key)


class TestCategoryRowSeo:
    def test_noindex_and_canonical_on_row(self, api, seo_categories):
        row = _row(api.get(f"{CATEGORIES}?language=en").json(), "hidden")
        assert row["noindex"] is True
        assert row["canonical_url"] == "https://shop.test/other"

    def test_defaults_on_row(self, api, seo_categories):
        row = _row(api.get(f"{CATEGORIES}?language=en").json(), "plain")
        assert row["noindex"] is False
        assert row["canonical_url"] is None

    def test_nested_tree_row(self, api, seo_categories):
        nested = _row(_row(api.get(f"{CATEGORIES}?language=en").json(), "plain")["children"], "nested")
        assert (nested["noindex"], nested["canonical_url"]) == (True, "https://shop.test/nested")

    def test_detail_children_rows(self, api, seo_categories):
        detail = api.get(f"{CATEGORIES}?language=en&url_key=plain").json()["results"][0]
        child = _row(detail["children"], "nested")
        assert (child["noindex"], child["canonical_url"]) == (True, "https://shop.test/nested")

    def test_row_matches_detail(self, api, seo_categories):
        row = _row(api.get(f"{CATEGORIES}?language=en").json(), "hidden")
        detail = api.get(f"{CATEGORIES}?language=en&url_key=hidden").json()["results"][0]
        assert (row["noindex"], row["canonical_url"]) == (detail["noindex"], detail["canonical_url"])


@pytest.fixture
def seo_values(simple_product):
    from django_matrix.models import Attribute

    for idx, value in (("canonical_url", "https://shop.test/p/canon"), ("og_image", "/media/og.jpg")):
        Attribute.objects.create(
            product=simple_product,
            hash=f"seo-{idx}",
            feature_idx=idx,
            feature_type="TEXT",
            feature_name_t9n={"en": idx},
            attribute_value_text=value,
            is_visible=False,
            has_visual_asset=False,
            is_comparable=False,
            is_seo=True,
        )


def _product(api, include):
    response = api.get(f"{PRODUCTS}&include={include}")
    assert response.status_code == 200
    return response.json()["results"][0]


class TestProductSeoFields:
    @pytest.mark.parametrize("include", ["seo", "full"])
    def test_values_flattened(self, api, seo_values, include):
        product = _product(api, include)
        assert product["canonical_url"] == "https://shop.test/p/canon"
        assert product["og_image_url"] == "/media/og.jpg"

    @pytest.mark.parametrize("include", ["seo", "full"])
    def test_missing_values_are_null(self, api, simple_product, include):
        product = _product(api, include)
        assert product["canonical_url"] is None
        assert product["og_image_url"] is None

    @pytest.mark.parametrize(
        ("t9n", "language", "expected"),
        [({"pl": "/x"}, "pl", "/x"), ({"pl": "/x"}, "en", None), ({"pl": "/x", "en": "/y"}, "en", "/y")],
    )
    def test_canonical_has_no_language_fallback(self, api, simple_product, t9n, language, expected):
        from django_matrix.models import Attribute

        Attribute.objects.create(
            product=simple_product,
            hash="seo-canonical-t9n",
            feature_idx="canonical_url",
            feature_type="VARCHAR255_T9N",
            feature_name_t9n={"en": "canonical_url"},
            attribute_value_t9n=t9n,
            is_visible=False,
            has_visual_asset=False,
            is_comparable=False,
            is_seo=True,
        )
        response = api.get(PRODUCTS.replace("language=en", f"language={language}") + "&include=seo")
        assert response.status_code == 200
        assert response.json()["results"][0]["canonical_url"] == expected

    def test_absent_without_seo_group(self, api, seo_values):
        product = _product(api, "attributes")
        assert "canonical_url" not in product
        assert "og_image_url" not in product


@pytest.fixture
def pim_set_product(channel_full):
    try:
        from django_pim.models import Channel as PimChannel
        from django_pim.models import FeatureSet, Product, RealProduct
    except ImportError:
        pytest.skip("django_pim not available")

    _, lang, currency, _ = channel_full
    shop, _ = PimChannel.objects.get_or_create(
        idx="test-v2", defaults={"name": "Test v2 PIM", "default_language": lang, "default_currency": currency}
    )
    return Product.objects.create(
        real_product=RealProduct.objects.create(sku="SEO-SET-1"),
        shop=shop,
        feature_set=FeatureSet.objects.create(idx="seo-set", name="Seo set"),
    )


def _build(channel_full, product, feature, **value):
    from django_pim.models import ProductAttribute

    from django_matrix.repository.orm.product import Product as ProductRepository

    pa = ProductAttribute.objects.create(product=product, feature=feature, **value)
    repository = ProductRepository(channel_full[0])
    repository.feature_sets_for_feature_cache = {}
    repository.set_logger(MagicMock())
    return repository.build_attribute(product, pa, [])


def _feature(idx, scope, **extra):
    from django_pim.models import Feature, FeatureTypeEnum

    feature, _ = Feature.objects.get_or_create(
        idx=idx, defaults={"scope": scope, "feature_type": FeatureTypeEnum.VARCHAR255, "name_t9n": {"en": idx}, **extra}
    )
    return feature


class TestSystemFeatureWithoutFeatureSetRow:
    def test_seo_features_are_kept(self, channel_full, pim_set_product):
        from django_pim.models import Feature

        # canonical_url and og_image as the pim migrations seed them, not redefined here
        canonical = _build(
            channel_full,
            pim_set_product,
            Feature.objects.get(idx="canonical_url"),
            value_txt_t9n={"en": "https://shop.test/p/canon"},
        )
        og_image = _build(channel_full, pim_set_product, Feature.objects.get(idx="og_image"), value_txt="/media/og.jpg")

        assert canonical.attribute_value_t9n == {"en": "https://shop.test/p/canon"}
        assert og_image.attribute_value_text == "/media/og.jpg"
        for attribute in (canonical, og_image):
            assert attribute.is_seo is True
            assert (attribute.group_idx, attribute.group_name_t9n, attribute.group_position) == (None, None, None)

    def test_visible_non_seo_system_feature_without_row_is_skipped(self, channel_full, pim_set_product):
        from django_pim.models import FeatureScopeEnum

        feature = _feature("size_table", FeatureScopeEnum.SYSTEM, is_visible=True)

        assert _build(channel_full, pim_set_product, feature, value_txt="x") is None

    def test_global_feature_without_row_is_skipped(self, channel_full, pim_set_product):
        from django_pim.models import FeatureScopeEnum

        feature = _feature("seo_global_probe", FeatureScopeEnum.GLOBAL, is_seo=True)

        assert _build(channel_full, pim_set_product, feature, value_txt="x") is None
