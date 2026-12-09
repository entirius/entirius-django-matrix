# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A refresh of one product removes that product's stale Attribute and ProductT9N rows.

The safety factor guards channel runs only: a product with a few attributes has too few rows for a ratio to mean
anything, so a per-product run deleted nothing and the old value stayed next to the new one.
"""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.utils import timezone

from django_matrix.models import Attribute, ProductRepresentation, ProductT9N
from django_matrix.repository.orm.product import Product as ProductRepository
from django_matrix.workers import fill_read_model_products_and_attributes as worker

SKU = "P-1"
OPTIONAL_KEYS = ("colour", "size", "weight")


@pytest.fixture
def pim(channel_full):
    from django_pim.models import Channel as PimChannel
    from django_pim.models import (
        Feature,
        FeatureInFeatureSet,
        FeatureScopeEnum,
        FeatureSet,
        FeatureTypeEnum,
        Product,
        ProductAttribute,
        RealProduct,
    )

    ch, lang, currency, _country = channel_full
    shop = PimChannel.objects.create(idx=ch.idx, name=ch.idx, default_language=lang, default_currency=currency)
    feature_set = FeatureSet.objects.create(idx="fs")

    def feature(idx, feature_type, **extra):
        obj, _ = Feature.objects.update_or_create(
            idx=idx, defaults={"feature_type": feature_type, "display_order": 1, **extra}
        )
        FeatureInFeatureSet.objects.get_or_create(feature_set=feature_set, feature=obj)
        return obj

    features = {idx: feature(idx, FeatureTypeEnum.TEXT, is_visible=True) for idx in OPTIONAL_KEYS}
    for idx in ("name", "meta_title"):
        features[idx] = feature(idx, FeatureTypeEnum.VARCHAR255_T9N, scope=FeatureScopeEnum.SYSTEM)
    product = Product.objects.create(
        product_class=1,
        real_product=RealProduct.objects.create(sku=SKU),
        shop=shop,
        feature_set=feature_set,
        is_enabled=True,
    )
    values = {"colour": "red", "size": "M", "weight": "1kg"}
    attributes = {
        idx: ProductAttribute.objects.create(product=product, feature=features[idx], value_txt=value)
        for idx, value in values.items()
    }
    for idx in ("name", "meta_title"):
        attributes[idx] = ProductAttribute.objects.create(
            product=product, feature=features[idx], value_txt_t9n={"en": f"{idx} 1"}
        )
    with patch.dict(ProductRepository.feature_sets_for_feature_cache, clear=True):
        yield ch, attributes


def fill(channel, product_id=SKU):
    worker.fill_read_model_products_and_attributes(channel=channel, product_class=1, product_id=product_id)


def stored(feature_idx):
    return sorted(
        Attribute.objects.filter(product__sku=SKU, feature_idx=feature_idx).values_list(
            "attribute_value_text", flat=True
        )
    )


def drop_optional(attributes, keep):
    for idx in OPTIONAL_KEYS[keep:]:
        attributes.pop(idx).delete()


@pytest.mark.parametrize("kept", [1, 2])
def test_product_edit_leaves_only_the_new_row(pim, kept):
    ch, attributes = pim
    drop_optional(attributes, kept)
    fill(ch)
    attributes["colour"].value_txt = "blue"
    attributes["colour"].save()

    fill(ch)

    assert stored("colour") == ["blue"]


@pytest.mark.parametrize("kept", [2, 3])
def test_product_clear_removes_the_row(pim, kept):
    ch, attributes = pim
    drop_optional(attributes, kept)
    fill(ch)
    attributes.pop("colour").delete()

    fill(ch)

    assert stored("colour") == []


def test_product_dropped_language_removes_its_t9n_row(pim):
    from django_regional.models import Language

    ch, attributes = pim
    pl, _ = Language.objects.get_or_create(
        iso2="pl", defaults={"iso3": "pol", "name_en": "polish", "name_pl": "polski", "name_source": "Polski"}
    )
    ch.languages.add(pl)
    for idx in ("name", "meta_title"):
        attributes[idx].value_txt_t9n = {"en": "E", "pl": "P"}
        attributes[idx].save()
    fill(ch)
    assert set(ProductT9N.objects.filter(product_representation__sku=SKU).values_list("language__iso2", flat=True)) == {
        "en",
        "pl",
    }
    for idx in ("name", "meta_title"):
        attributes[idx].value_txt_t9n = {"en": "E"}
        attributes[idx].save()

    fill(ch)

    languages = ProductT9N.objects.filter(product_representation__sku=SKU).values_list("language__iso2", flat=True)
    assert set(languages) == {"en"}


def test_channel_run_guard_still_stops_a_mass_loss(pim):
    ch, attributes = pim
    fill(ch, None)
    attributes.pop("colour").delete()
    logger = MagicMock()

    with patch.object(worker, "ProcessLogger", return_value=logger):
        fill(ch, None)

    logger.set_code.assert_any_call(4032)
    assert stored("colour") == ["red"]


def test_product_run_deletes_nothing_when_the_attribute_save_failed(pim):
    ch, attributes = pim
    fill(ch)
    attributes["colour"].value_txt = "blue"
    attributes["colour"].save()

    with patch.object(ProductRepository, "attribute_bulk_save", side_effect=RuntimeError("boom")):
        fill(ch)

    assert stored("colour") == ["red"]


@pytest.mark.parametrize("product_id", [SKU, None], ids=["product_run", "channel_run"])
def test_a_product_whose_build_failed_keeps_its_rows(pim, product_id):
    ch, attributes = pim
    fill(ch)
    build_attribute = ProductRepository.build_attribute

    def fail_on_size(self, product, pa, *args):
        if pa.feature.idx == "size":
            raise ValueError("cannot build")
        return build_attribute(self, product, pa, *args)

    with patch.object(ProductRepository, "build_attribute", fail_on_size):
        fill(ch, product_id)

    assert (stored("colour"), stored("size"), stored("weight")) == (["red"], ["M"], ["1kg"])
    assert ProductT9N.objects.filter(product_representation__sku=SKU).exists()


def test_product_run_keeps_rows_a_channel_run_restamped_meanwhile(pim):
    ch, _attributes = pim
    fill(ch)
    save = ProductRepository.attribute_bulk_save

    def save_then_restamp(self, to_save):
        save(self, to_save)
        earlier = timezone.now() - timedelta(minutes=1)
        Attribute.objects.filter(product__sku=SKU).update(updated_at=earlier)
        ProductT9N.objects.filter(product_representation__sku=SKU).update(updated_at=earlier)
        ProductRepresentation.objects.filter(sku=SKU).update(updated_at=earlier)

    with patch.object(ProductRepository, "attribute_bulk_save", save_then_restamp):
        fill(ch)

    assert (stored("colour"), stored("size"), stored("weight")) == (["red"], ["M"], ["1kg"])
    assert ProductT9N.objects.filter(product_representation__sku=SKU).exists()


def test_product_run_keeps_t9n_rows_when_the_t9n_save_failed(pim):
    ch, attributes = pim
    fill(ch)
    attributes["name"].value_txt_t9n = {"en": "renamed"}
    attributes["name"].save()

    with patch.object(ProductRepository, "product_t9n_bulk_save", side_effect=RuntimeError("boom")):
        fill(ch)

    names = ProductT9N.objects.filter(product_representation__sku=SKU).values_list("name", flat=True)
    assert list(names) == ["name 1"]
