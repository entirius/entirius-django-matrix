# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Helpers of the tests that write a product in PIM, fill the read model and read it back."""


def set_pim_value(product, feature_idx, feature_type, feature_defaults=None, **value):
    """Store the value of one SYSTEM feature (no feature-set row) the way PIM does, over the previous one."""
    from django_pim.models import Feature, FeatureScopeEnum, FeatureTypeEnum, ProductAttribute

    feature, _ = Feature.objects.update_or_create(
        idx=feature_idx,
        defaults={
            "feature_type": FeatureTypeEnum[feature_type],
            "scope": FeatureScopeEnum.SYSTEM,
            "name_t9n": {"en": feature_idx},
            "is_visible": False,
            **(feature_defaults or {}),
        },
    )
    return ProductAttribute.objects.update_or_create(product=product, feature=feature, defaults=value)[0]


def fill_product(product):
    """The refresh of one product, as a CMS save runs it."""
    from django_matrix.models import Channel
    from django_matrix.workers.fill_read_model_products_and_attributes import fill_read_model_products_and_attributes

    fill_read_model_products_and_attributes(
        channel=Channel.objects.get(idx=product.shop.idx),
        product_class=product.product_class,
        product_id=product.real_product.sku,
    )
