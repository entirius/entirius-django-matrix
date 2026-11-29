# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A fill of one product costs one product, not one channel.

- it reads back only its own read-model row and its configurable parents', not every row of the channel
- it runs no full garbage collection (a channel fill still does, between its phases)
- it writes the same read-model rows as a fill that reads back the whole channel
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.db import transaction

from django_matrix.models import Attribute, ProductRepresentation, ProductT9N
from django_matrix.repository.orm.product import Product as ProductRepository
from django_matrix.workers import fill_read_model_products_and_attributes as worker
from django_matrix.workers.fill_read_model_products_and_attributes import representation_cache

OWN_SKU = "OWN-1"
PARENT_SKU = "PARENT-1"
OTHER_SKUS = ["OTHER-1", "OTHER-2", "OTHER-3"]


@pytest.fixture
def channel_rows(channel_full):
    ch = channel_full[0]
    for sku in [OWN_SKU, PARENT_SKU, *OTHER_SKUS]:
        ProductRepresentation.objects.create(sku=sku, channel=ch, product_type="SIMPLE", kind_of_product="PHYSICAL")
    return ch


def _links_to_parent() -> dict:
    parent = SimpleNamespace(real_product=SimpleNamespace(sku=PARENT_SKU))
    return {OWN_SKU: [SimpleNamespace(product_configurable=parent)]}


def test_product_fill_reads_back_only_its_own_and_parent_rows(channel_rows):
    cache = representation_cache(channel_rows, OWN_SKU, _links_to_parent())

    assert set(cache) == {OWN_SKU, PARENT_SKU}


def test_channel_fill_reads_back_every_row_of_the_channel(channel_rows):
    cache = representation_cache(channel_rows, None, _links_to_parent())

    assert set(cache) == {OWN_SKU, PARENT_SKU, *OTHER_SKUS}


def test_product_fill_runs_no_full_garbage_collection(channel_rows):
    with patch.object(worker.gc, "collect") as collect:
        worker.fill_read_model_products_and_attributes(channel=channel_rows, product_class=1, product_id=OWN_SKU)

    collect.assert_not_called()


def test_channel_fill_still_collects_between_phases(channel_rows):
    with patch.object(worker.gc, "collect") as collect:
        worker.fill_read_model_products_and_attributes(channel=channel_rows, product_class=1)

    assert collect.called


# --- The narrowed read-back writes what the full channel read-back writes ---

ROW_FIELDS = ("product_type", "kind_of_product", "url_keys", "categories_url_key", "children", "tags", "feature_set")


class _Rollback(Exception):
    pass


def _full_channel_cache(channel, product_id, configurable_links_cache):
    return {pr.sku: pr for pr in ProductRepresentation.objects.filter(channel=channel)}


@pytest.fixture
def pim_family(channel_full):
    """V1 under two configurable parents, V2 under P1, V3 under P2, an unrelated simple product, all named."""
    from django_pim.models import Channel as PimChannel
    from django_pim.models import (
        ConfigurableLink,
        Feature,
        FeatureInFeatureSet,
        FeatureScopeEnum,
        FeatureSet,
        FeatureTypeEnum,
        Product,
        ProductAttribute,
        RealProduct,
    )
    from django_pim.models.product_configurable.product_configurable import ProductConfigurable

    ch, lang, currency, _country = channel_full
    shop = PimChannel.objects.create(idx=ch.idx, name=ch.idx, default_language=lang, default_currency=currency)
    feature_set = FeatureSet.objects.create(idx="fs")
    colour = Feature.objects.create(
        idx="colour", feature_type=FeatureTypeEnum.TEXT, display_order=1, is_searchable=True
    )
    FeatureInFeatureSet.objects.create(feature_set=feature_set, feature=colour)
    name = Feature.objects.create(
        idx="name", feature_type=FeatureTypeEnum.VARCHAR255_T9N, display_order=2, scope=FeatureScopeEnum.SYSTEM
    )

    def product(sku, product_class, model=Product):
        real = RealProduct.objects.create(sku=sku)
        return model.objects.create(
            product_class=product_class, real_product=real, shop=shop, feature_set=feature_set, is_enabled=True
        )

    products = {sku: product(sku, 2, ProductConfigurable) for sku in ("P1", "P2")}
    colours = {}
    for sku in ("V1", "V2", "V3", "OTHER"):
        products[sku] = product(sku, 1)
        colours[sku] = ProductAttribute.objects.create(product=products[sku], feature=colour, value_txt=f"c-{sku}")
    for sku, pim_product in products.items():
        ProductAttribute.objects.create(product=pim_product, feature=name, value_txt_t9n={"en": f"Name {sku}"})
    for parent, child in (("P1", "V1"), ("P2", "V1"), ("P1", "V2"), ("P2", "V3")):
        ConfigurableLink.objects.create(
            product_configurable=products[parent], subproduct=products[child], subproduct_attribute=colours[child]
        )
    with patch.dict(ProductRepository.feature_sets_for_feature_cache, clear=True):
        for product_class in (2, 1):
            worker.fill_read_model_products_and_attributes(channel=ch, product_class=product_class)
        yield ch, products, colours


def _snapshot(channel) -> dict:
    rows = {}
    for pr in ProductRepresentation.objects.filter(channel=channel).select_related("parent"):
        rows[pr.sku] = {
            **{field: getattr(pr, field) for field in ROW_FIELDS},
            "parent": pr.parent.sku if pr.parent else None,
            "search": sorted(map(str, pr.search or [])),
            "filters": {key: sorted(map(str, values)) for key, values in (pr.attributes_filter or {}).items()},
            "attributes": sorted(
                Attribute.objects.filter(product=pr).values_list("feature_idx", "attribute_value_text")
            ),
            "t9n": sorted(ProductT9N.objects.filter(product_representation=pr).values_list("language__iso2", "name")),
        }
    return rows


def _fill_one(channel, sku, *, full_cache: bool) -> None:
    cache = _full_channel_cache if full_cache else representation_cache
    with patch.object(worker, "representation_cache", cache):
        for product_class in (4, 3, 2, 1):
            worker.fill_read_model_products_and_attributes(channel=channel, product_class=product_class, product_id=sku)


def _rows_after_fill(channel, sku, change, *, full_cache: bool) -> dict:
    try:
        with transaction.atomic():
            change()
            _fill_one(channel, sku, full_cache=full_cache)
            rows = _snapshot(channel)
            raise _Rollback
    except _Rollback:
        return rows


def _assert_same_rows(channel, sku, change=lambda: None) -> dict:
    narrowed = _rows_after_fill(channel, sku, change, full_cache=False)
    assert narrowed == _rows_after_fill(channel, sku, change, full_cache=True)
    return narrowed


@pytest.mark.parametrize("sku", ["V1", "V2", "V3", "P1", "P2", "OTHER"])
def test_product_fill_writes_what_a_full_read_back_writes(pim_family, sku):
    ch, _products, colours = pim_family

    def change():
        if sku in colours:
            colours[sku].value_txt = f"changed-{sku}"
            colours[sku].save()

    rows = _assert_same_rows(ch, sku, change)

    assert rows["V2"]["parent"] == "P1"
    assert rows["V3"]["parent"] == "P2"


def test_product_fill_of_a_product_without_a_row_writes_what_a_full_read_back_writes(pim_family):
    ch, _products, _colours = pim_family

    rows = _assert_same_rows(ch, "V2", lambda: ProductRepresentation.objects.filter(channel=ch, sku="V2").delete())

    assert rows["V2"]["parent"] == "P1"


def test_product_fill_of_a_disabled_variant_writes_what_a_full_read_back_writes(pim_family):
    ch, products, _colours = pim_family

    def disable():
        products["V2"].is_enabled = False
        products["V2"].save()

    rows = _assert_same_rows(ch, "V2", disable)

    assert "V2" not in rows
