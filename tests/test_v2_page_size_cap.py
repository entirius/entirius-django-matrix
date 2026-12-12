# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The largest page still knows whether another one follows.

v2 reads one row past the page to answer `has_next_page`. PAGINATION_MAX_RESULTS_COUNT caps the page, not that row:
capping both made every page of the largest size look like the last one.
"""

from unittest.mock import patch

import pytest

QS = "?language=en&currency=EUR&country=PL"
V2 = f"/api/matrix/v2/test-v2/products/{QS}"
SEARCH = f"/api/matrix/v2/test-v2/search/{QS}&q=Sofa"
V1 = f"/api/matrix/v1/test-v2/products/{QS}"


@pytest.fixture(autouse=True)
def cap_of_two():
    with patch("django_matrix.settings.PAGINATION_MAX_RESULTS_COUNT", 2):
        yield


@pytest.mark.parametrize("page_size", [2, 100], ids=["at_the_cap", "over_the_cap"])
def test_paging_at_the_cap_reaches_every_product(api, many_sofas, page_size):
    pages = [api.get(f"{V2}&search=Sofa&page_size={page_size}&page={n}").json() for n in (1, 2, 3)]

    assert [p["has_next_page"] for p in pages] == [True, True, False]
    assert [p["page_size"] for p in pages] == [2, 2, 2]
    skus = [row["sku"] for p in pages for row in p["results"]]
    assert len(skus) == len(set(skus)) == 5


@pytest.mark.parametrize("page_size", [2, 100], ids=["at_the_cap", "over_the_cap"])
def test_search_at_the_cap_counts_every_match(api, many_sofas, page_size):
    products = api.get(f"{SEARCH}&page_size={page_size}").json()["products"]

    assert products["has_next_page"] is True
    assert products["total"] == 5
    assert len(products["results"]) == 2


def test_v1_limit_stays_capped(api, many_sofas):
    assert len(api.get(f"{V1}&limit=50").json()["data"]) == 2
