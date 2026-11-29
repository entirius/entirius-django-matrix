# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The module's migrations create pg_trgm, which fuzzy search (MATRIX_FUZZY_SEARCH) needs."""

import pytest
from django.db import connection


@pytest.mark.django_db
def test_migrations_create_pg_trgm():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
        assert cursor.fetchone() is not None
        cursor.execute("SELECT word_similarity('oddech', 'spokojny oddech')")
        assert cursor.fetchone()[0] == 1.0
