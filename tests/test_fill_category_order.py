# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The fill keeps a product's categories in the order they were assigned in PIM.

Storefronts read ``categories_data`` in that order (the first category's path is the breadcrumb), so it must not
depend on the order Postgres happens to return the rows in.
"""

import pytest

from django_matrix.workers.fill_read_model_products_and_attributes import categories_by_sku

SKU = "ORDER-1"


@pytest.fixture
def assigned_categories(channel_full):
    try:
        from django_pim.models import Channel as PimChannel
        from django_pim.models import FeatureSet, Product, ProductCategory, ProductInCategory, RealProduct
    except ImportError:
        pytest.skip("django_pim not available")

    _, lang, currency, _ = channel_full
    shop, _ = PimChannel.objects.get_or_create(
        idx="test-v2", defaults={"name": "Test v2 PIM", "default_language": lang, "default_currency": currency}
    )
    product = Product.objects.create(
        real_product=RealProduct.objects.create(sku=SKU),
        shop=shop,
        feature_set=FeatureSet.objects.create(idx="order-set", name="Order set"),
    )
    # Inserted third, first, second, with ids in the order first, second, third: the order of the rows in the table
    # (and of an unordered read) differs from the order of the ids.
    for pk, idx in ((3_000_003, "third"), (3_000_001, "first"), (3_000_002, "second")):
        ProductInCategory.objects.create(
            id=pk,
            product=product,
            category=ProductCategory.objects.create(
                shop=shop, idx=idx, url_key_t9n={"en": idx}, name_t9n={"en": idx}, tree_deep=0, position=1
            ),
        )
    idxs = ["first", "second", "third"]
    return Product.objects.filter(pk=product.pk), idxs


def test_categories_come_in_assignment_order(assigned_categories):
    pim_products, idxs = assigned_categories

    assert [pic.category.idx for pic in categories_by_sku(pim_products)[SKU]] == idxs
