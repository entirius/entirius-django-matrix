# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# MATRIX_FUZZY_SEARCH calls pg_trgm's word_similarity(); the module creates the extension itself instead of relying on
# another module's migration (CREATE EXTENSION IF NOT EXISTS: a database that has it already is left as it is).

from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("django_matrix", "0048_remove_productrepresentation_idx_product_channel_stock"),
    ]

    operations = [
        TrigramExtension(),
    ]
