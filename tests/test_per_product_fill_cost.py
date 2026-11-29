# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A fill of one product costs one product, not one channel.

- it reads back only its own read-model row and its configurable parents', not every row of the channel
- it runs no full garbage collection (a channel fill still does, between its phases)
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from django_matrix.models import ProductRepresentation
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
