# Changelog

## Unreleased

### Security

- The public v2 endpoints no longer show a price flagged `is_only_for_verified_user`. `products/` and `search/` return
  `price: null` for it, `omnibus/` leaves the SKU out, and the `price` range of `options/` is counted without it.
  Before, anyone could read it. The rule is the same for every caller, a verified customer too, because these answers
  are cached and shared.
- v2 price sorting (`s_price`, a channel sorted by price) no longer tells the place of a flagged price: such products
  come last in both directions, in an order that does not depend on the price. Other products keep their order.
- A price fill from the current prices of pricemanager (`read_from_current`) takes `is_only_for_verified_user` from each
  price. Before, the first price it read decided for all prices of the channel, country and currency, and in a fill of
  one product for that product and its sibling variants, so a price only for verified customers could be stored as public
  (or a public one as hidden). Simple products filled from a price list do not change.
- A configurable product is flagged when any variant its price or price range is built from is flagged. Before, the
  same first price decided.
- A ranged bundle takes the flag of the price list it is summed from on every fill. Before, an existing row kept the flag
  it had.
- **v1 answers change too**: a price that was public by mistake disappears from v1 `products/`, `prices/`, search and
  the price filter for everyone but verified customers, and from v2 for everyone. A public price that was hidden by
  mistake appears.

### Added

- v2 `prices/` returns the flagged prices of the requested SKUs to a verified customer, in the shape of the `price` of
  `products/`. A SKU with a public price stays absent, and a user who is not a verified customer gets `{}`. Before, the
  answer was always `{}`.

### Changed

- v2 `prices/` answers more than 100 different SKUs with a 400, and sends `Cache-Control: private, no-store` also
  without a `sku`.

### Upgrade

- With `read_from_current` on and prices only for verified customers, in this order: upgrade django-pricemanager to the
  version after 4.3.2 and repair the flags lost in price edits (its changelog has the commands), upgrade this module,
  run `fill-read-model --prices`, run `clear-cache-matrix` when `USE_CACHED_VIEWS` is on, and purge the CDN and the
  storefront cache of the v1 and v2 responses. Rows keep the old flag until the fill. Without the repair a price edited
  before the upgrade is public after it.
- Purge the CDN and the storefront cache of the v2 responses, and repeat it after a price list becomes only for verified
  customers and the prices are filled: an answer cached before still holds the price until it expires (5 minutes by
  default, `MATRIX_V2_CACHE_TTL`).
- A storefront that sells at such prices has to accept `price: null` and read `prices/` for a logged-in customer.

## [5.2.2] - 2026-12-18

### Fixed

- A configurable product whose variants share one regular price returns their promotion in v2: `final_gross`,
  `final_net`, `special_gross`, `special_net` and `percent_off` carry the cheapest special price of the variants, the
  same one as v1 `final_price` and `special_price` when the variants share one tax rate. Before, some of these fields
  were `null` or held the regular price.
- v2 `gross` and `net` of such a product follow a change of the regular price on the next fill. Before, they kept the
  values from the fill that created the row, unless the product had a price range earlier.
- `has_special_price` of a configurable product, with one price or with a price range, is `true` when any of its variants
  is on promotion, and `special_from_date` and `special_to_date` come from the last promoted variant. Before, all three
  came from the last variant, promoted or not. More configurable products therefore match the v1
  `has_special_price=true` filter and leave `has_special_price=false`.
- A promotion that ended or changed no longer stays on a configurable product after a price fill that reads the price of
  at least one of its variants for the same channel, country and currency. Before, the old special price (v1 and v2),
  `percent_off` and `promo_badge` could stay. After a price range became one price, price sorting and the price filter
  (v1 `range`, v2 `r_price`) could also use the old special price. The regular price range and the prices of simple
  products and variants do not change.
- When the price of the only promoted variant cannot be read but the price of another variant can, a product that already
  had a price range shows no promotion until a fill reads the price of the promoted variant. Before, it kept the old
  special prices.
- `promo_badge` of a configurable product with a price range no longer depends on the order of its variants: it compares
  the cheapest special price with the cheapest regular price, like v2 `percent_off`, and is `null` when there is no
  discount between them. Before, a cheaper variant without a promotion that came after the promoted one left a badge that
  was too high.
- `omnibus_price_from` and `omnibus_price_to` of a product with a price range carry only the omnibus prices its variants
  have at the time of the fill, and are `null` when they have none, like `omnibus_price` of a product with one price.
  Before, old values could stay.

### Upgrade

- Run `fill-read-model --prices`: existing rows keep the wrong v2 prices, the wrong `has_special_price` and `promo_badge`
  and the ended promotions until their prices are filled again. A fill builds the row of a configurable product only
  from the variants whose price it reads for the same channel, country and currency, and leaves the row as it is when
  there are none. No migration and no new setting.

## [5.2.1] - 2026-12-12

### Fixed

- v2 `products/` and `search/` with the largest page (`page_size=100` by default) answer `has_next_page` correctly.
  Before, `PAGINATION_MAX_RESULTS_COUNT` also cut the extra row that tells whether a next page exists, so every page
  looked like the last one: a client that follows `has_next_page`, such as the storefront sitemap, stopped after 100
  products, and `search/` gave 100 as the `total`. A service that raised the setting to 101 to avoid this can drop it.
- v2 `page_size` respects a `PAGINATION_MAX_RESULTS_COUNT` below 100. Before, the answer was cut to the setting while
  the next page still skipped `page_size` rows, so products in between were never listed.

## [5.2.0] - 2026-12-12

### Added

- v2 category rows carry `noindex` and `canonical_url` (the request language's, `null` when empty) in the list, the
  tree `children` and the detail `children`, from the same source as the single-category lookup, so a storefront can
  leave noindexed or canonicalised categories out of a sitemap.
- v2 products with `include=seo` or `include=full` return flat `canonical_url` and `og_image_url`, taken from the
  `canonical_url` and `og_image` SEO attributes as stored (no host prefix, like the category `og_image_url`), in the
  request language only, with no fallback to another one (`seo_attributes[].value` keeps the platform fallback);
  `null` when the product has no value. Documented in `docs/api-v2.md` (SEO fields).
- v2 products with `include=seo` or `include=full` return `noindex`, a boolean from the PIM SEO feature `noindex`,
  `false` when the product has no value. `seo_attributes` lists the feature as well.
- v2 products with `include=seo` or `include=full` return `ean`, the EAN stored in PIM, `null` when empty, read with one
  query per page. A configurable product always answers `null`: each variant has its own EAN.
- The OpenAPI schema of `search/` products lists `canonical_url`, `og_image_url`, `noindex` and `ean`, and types
  `subnames` as it is returned: strings from text features, objects from SELECT ones.

### Changed

- A single-product refresh (a CMS save) removes the product's attribute and ProductT9N rows that are older than the
  run and that it did not write. Before, a product with few attributes kept the old value next to the new one, and a
  cleared value stayed. The `DELETE_WHEN_IMPORT_OLD_DATA_SAFETY_FACTOR` guard applies to channel runs only. A channel
  run that restamps the same rows meanwhile no longer makes the rows this refresh wrote look stale.
- A product whose read-model build fails (log 4007) keeps its stored representation, attribute and ProductT9N rows in
  both channel and single-product runs. Before, the cleanup could remove the rows the failed build did not rewrite.
- The read-model fill takes the SEO features (`meta_title`, `meta_description`, `canonical_url`, `og_image`, `noindex`,
  `django_pim.settings.SEO_FEATURE_IDXS`) for every product, whatever its feature set (PIM treats SYSTEM features as
  members of every feature set) and whatever the feature's `is_seo` flag (a feature created by a CSV import has it off),
  so `canonical_url`, `og_image` and `noindex` reach `seo_attributes`. Without a `FeatureInFeatureSet` row their
  attribute group is empty. Other SYSTEM features keep the feature-set check, so a shop that marked one of them
  `is_visible` sees no change in `attributes`.
- `subnames` has a fixed order, the one of `PRODUCT_ADDITIONAL_ATTRIBUTES`, and holds each value once. Before, the order
  was the one the database returned the rows in.

### Fixed

- A `subname` typed in PIM or the CMS reaches `subnames`, and with it the search: the default of
  `PRODUCT_ADDITIONAL_ATTRIBUTES` is now `["badge", "subname1", "subname", "subname2", "brand"]`. A shop that sets the
  list itself keeps its own. A visible `subname` also keeps its row in `attributes`.
- An additional attribute without a value (e.g. a cleared `subname2`) no longer logs error 4017 on every fill.

### Upgrade

- Needs `entirius-django-pim` 3.12.0 or later: its `migrate` creates the `noindex` feature and the missing SEO ones.
- Run `fill-read-model` on each channel: existing products get `canonical_url`, `og_image_url`, `noindex` and `subname` in
  `subnames` only after a fill or their next save. `ean` needs no fill. No migration.
- With `VISIBILITY_MECHANISM = 2` the v1 endpoint `attributes/` lists every filled feature that is not blacklisted: add
  `canonical_url`, `og_image` and `noindex` to `BLACKLISTED_FEATURES_IDX_VISIBILITY` unless the shop should show them.

## [5.1.2] - 2026-11-29

### Fixed

- Fuzzy search (`MATRIX_FUZZY_SEARCH`) no longer answers 500 on a database without `pg_trgm`: migration `0049` creates
  the extension (`CREATE EXTENSION IF NOT EXISTS pg_trgm`). It used to come only from another module's migration
  (django-lookup), so a service without that module had search fail with `word_similarity(...) does not exist`.

### Upgrade

- `manage.py migrate`. The database role needs the right to create the extension (pg_trgm is a trusted extension
  from PostgreSQL 13: the database owner may); a database that has it already is left as it is.

## [5.1.1] - 2026-11-29

### Fixed

- A product's categories keep the order they were assigned in PIM: the read-model fill read the assignments without
  an order, so `categories` of v1 and v2 (and the first category, which storefronts take for the breadcrumb) could
  come in another order after a fill, for example after the per-product fill of 5.1.0. Run `fill-read-model` once to
  rewrite the rows already stored.

## [5.1.0] - 2026-11-29

### Added

- v2 product attributes and `seo_attributes` carry `value_json`, the value of a JSON or JSON_T9N attribute as JSON
  (any JSON value: object, array, string, number, boolean): as stored for JSON; for JSON_T9N the requested language's,
  else the channel's default language's, else `T9N_DEFAULT_LANG`'s, else any language's, as PIM reads it. Null for
  every other type.

### Changed

- `value` of JSON / JSON_T9N attributes is now null: read `value_json`. It held the Python repr of the stored object
  (`"{'lumen': 40, 'kelvin': 2700}"`), a JSON_T9N one with every language at once, and a storefront printed it as the
  attribute's text. v1 is unchanged.

### Fixed

- v2 products (`products/`, `search/`) list each category in the requested language: `categories[].name` and
  `url_key` came from the read model, which stores them once in the channel's default language, so a product asked
  for in another language linked its category by the default language's url_key while the entry's `path` was
  translated. The entry, each element of its `path`, the categories endpoint and the categories of `search/` now share
  one rule (`category_service.category_label`): the name falls back as `ProductCategory.name_lang` does, the url_key to
  the idx (the categories endpoint now gives the idx for an empty url_key too, as for a missing one). The categories of
  a page come from one PIM query, with or without `include=full`; with it, the path no longer loads the shop's default
  language once per category.
- A fill of one product (`fill_read_model_for_product_task`, the signal-driven sync of a changed SKU) cost about a
  third of a whole-channel fill: each of its four product-class passes read back every read-model row of the channel
  and ran six full garbage collections, all under the channel's fill lock, so a flush of a few hundred SKUs held the
  lock, and every worker process waiting on it, for minutes. It now reads back only the product's
  own row and its configurable parents' rows and runs no collection; a whole-channel fill is unchanged. Measured on a
  300-row channel: one product fill took 4.5 s before and takes 0.16 s now; a flush of 205 pending SKUs of that
  channel took 15 min in total before and takes 37 s now.
- v1 products with full data follow the verified-customer price rule: `products/?fetch_full_data=true` returns
  `price: null` for a price flagged `is_only_for_verified_user` unless the caller is a verified customer, the same
  as `final_price` and `price_range` on the regular listing.
- Cached views skip the cache for requests with an Authorization header (`USE_CACHED_VIEWS=True`): such a request
  neither reads a cached response nor stores its own. Anonymous requests are cached as before.

## [5.0.1] - 2026-11-27

### Fixed

- v2 `options/` (and v1 options) showed the raw idx ("anvora") as the label of a filter group, option or sort
  entry that had no translation in the requested language. Names now fall back: requested language, then the
  channel's default language, then `en`, then the idx. An empty string counts as missing. Applies to feature
  names (filter group titles, range and sort labels) and attribute names (option labels).

## 5.0.0 — 2026-11-18

> **Read before upgrading. This is a major release (5.0.0) for two reasons, and each needs an action.**
>
> 1. **Run a full read-model fill once after the upgrade: `python manage.py fill-read-model`.** Release 4.5.1 has a
>    bug in the fill of one product, the sync that runs after every price, stock or link change (older releases were
>    not checked; treat them the same). A fill of one variant rewrote the configurable parent's price from that
>    variant alone, so "From €549" became the price of the variant that changed. A fill of the parent itself dropped
>    the search text and filterable attributes of its variants. Both stay wrong until the next full fill, so a shop
>    on 4.5.1 has such rows now. This release stops new ones; it does not repair the rows already written. Only the
>    full fill does. Skip it and the storefront keeps showing wrong "From" prices.
> 2. **v2 `search/` returns products in another shape** (the shape of `products/` results). A storefront that reads
>    the old flat fields (`price` as a number, `gross`, `final_gross`, `main_image` and `badges` as strings) shows
>    search results without prices and pictures. Deploy a storefront that reads `products/` items together with this
>    release (`entirius-pwa-storefront` does since its commit `807a264`). Details under "Changed".
>
> There is no 4.5.2 with the fix alone: the fix ships only here.

### Changed

- **Breaking** (client-visible): v2 `search/` answers its products in the shape of `products/` results. The section
  returned the listing's raw rows: a flat `price` number with `gross`, `final_gross`, `special_gross` beside it,
  `main_image`, `badges` and the other JSON fields as strings, and no currency, so a storefront needed a second
  product mapping for search. The rows now go through the `products/` serializer: `price` is the same object (with
  `currency`), the JSON fields are parsed, and `include` (`visual_assets`, `attributes`, `links`, `full`) works the
  same. `total`, `has_next_page`, the categories and the phrases do not change. A breaking change of the public
  API: the next release is a major one. Clients that read the old flat fields (the storefront's header search among
  them) must read `products/` items instead.
- v2 `search/` has a typed OpenAPI response (`SearchResponse`, its products are `ProductCore` items); the spec used to
  describe it in prose only.

### Fixed

- A read-model fill of one product (the per-product sync after a price, stock or link change) no longer degrades
  the configurable parent. A fill of one variant rewrote the parent's price from that variant alone, so a range
  ("From €549") became the price of the one variant that changed; it now reads the prices of all variants under the
  parent. A fill of the parent itself dropped the search text and filterable attributes of its variants, so the
  parent was no longer found by a variant's name or filtered by a variant's value; it now takes them from the
  variants already in the read model. A full fill of the channel is unchanged.
- A price range no longer carries a negative `percent_off`: the cheapest special price and the cheapest regular
  price can belong to different variants, and such a pair is no discount (`percent_off` is `null`).


## 4.5.1 — 2026-11-04

### Fixed

- Docs: `PAGINATION_TYPE` and `PAGINATION_NEXT_PAGES_COUNT` describe what the listing does. `1` counts the whole
  listing like `2`, and `PAGINATION_NEXT_PAGES_COUNT` has no effect; nothing changes in the code.
- The v1 and v2 product listings no longer answer 500 with the default `PAGINATION_TYPE = 1` when the page count runs
  on the request thread: with `MATRIX_PRODUCTS_PARALLEL_QUERIES = False`, or when the parallel queries fail (for
  example "too many clients") and the listing falls back to running them in turn. The count read a page size the
  listing parameters do not carry (`KeyError: 'limit'`); it now runs the count the parallel path runs, over the whole
  listing.
- v1 `products/?magento_id=` and the Magento search listing `products_m2/` answer again; on psycopg 3 both failed
  with a 500, because the filter passed the ids as a tuple. The ids now go to Postgres as one bound integer array,
  used by the filter and by the order (products come back in the order of the ids). A value that is not a 32-bit
  integer matches no product instead of failing the query.
- v2 and v1 `stock/` (client-visible): a bundle answers what its components allow, as the cart counts it, not its
  own Stock row. A bundle with a component sold out answered its own Stock row (15 pieces in the seed), so a storefront
  let the customer add it and the cart then marked the line `out_of_stock`. The count comes from checkout
  (`output.quantities.get_bundle_quantities`); with a checkout that does not have it yet, a bundle keeps its own row
  as before. The `on_stock` read model counts bundles the same way, so a bundle with limits is no longer sold out
  over an optional component.
- `stock/` and the `on_stock` read model read the channel's global supplier, like the cart. With more than one Stock
  row per SKU they took whichever came last.
- A paginated listing no longer repeats some products and loses others. Every product query now ends its `ORDER BY`
  with `pr.id`; before, only a price sort and a category listing did, so products that tied on the default `on_stock`
  order, on `s_on_stock` or on `s_name` could land on two pages or on none, depending on the query plan. Listings
  without a category and search results were affected.
- A multi-key sort with `s_price` first honours the next key (`s_price=asc&s_name=desc`). The price sort put `pr.id`
  right after the price, so products of one price were ordered by id and the next key did nothing.
- The default `on_stock` listing reads its page from an index again, in both directions. With `pr.id` at the end of
  the `ORDER BY`, `idx_product_channel_stock (channel, on_stock)` no longer covered the order, and page 1 of a
  60k-product channel took 83 ms (a sort of the whole channel) instead of 0.1 ms. Migration `0047` builds
  `idx_product_channel_stock_id (channel, on_stock, id)`, `0048` drops the old index it makes redundant; both run
  `CONCURRENTLY`, so the table stays writable. The tie-breaker now runs in the direction of the first sort key
  (`pr.id DESC` after `on_stock DESC`), so a descending order is a backward scan of the same index. If `0047` is
  interrupted it leaves an invalid index: `DROP INDEX CONCURRENTLY idx_product_channel_stock_id;` and migrate again.
- The listing count (`PAGINATION_TYPE` 1 and 2) no longer sorts what it counts. It wrapped the whole query,
  `ORDER BY` included, so Postgres sorted every product of the listing first; on 60k products the count drops from
  25 ms (11 ms before the tie-breaker) to 5 ms.
- The v2 product listing no longer counts the whole listing on every page. It knows `has_next_page` from one row past
  the page and leaves the total to `products/count/`, but with `PAGINATION_TYPE` 1 or 2 it also ran the v1 page count
  and threw it away; with `MATRIX_PRODUCTS_PARALLEL_QUERIES` that count took two more database connections per page.
  `find_by_api_query(count=False)` returns the rows only. On 60k products page 1 drops from 13 ms to 3 ms (parallel
  queries on) and from 6 ms to 2 ms (off); v2 `search/` runs one count fewer per page. v1 and the v2 response bodies
  are unchanged.


## 4.5.0 — 2026-10-27

### Added

- `fetch_categories=true` on the v1 `products/` and `products/<url_key>/` views side-loads each product's PIM
  categories (with breadcrumbs, the shape of `products-categories/`) as `categories`, so a storefront no longer needs
  a second round trip. A SKU with no PIM product gets an empty list. Without the parameter the response is unchanged.
  The v2 views do not have it.
- `MATRIX_SORT_ATTRIBUTES_BY_CHANNEL_POSITION` (default `False`): attributes are ordered by the per-channel
  `position` of the visibility feature instead of the global `display_order`; attributes with no per-channel row sort
  last.

### Changed

- The options payload drops a numeric range whose min equals max (a category holding one product with the feature):
  a slider that cannot move filters nothing. DECIMAL ranges were already dropped in SQL.

### Fixed

- The product listing no longer leaks database connections. `execute_parallel_queries` runs the list and its COUNT in
  two pool threads; Django keeps a connection per thread and closes it when a request ends, which never happens in a
  pool thread, so every listing left two idle connections until garbage collection. Under load Postgres refused new
  clients ("too many clients already") and every API call answered 500. Each pool thread now closes its own
  connection.
- A configurable product no longer goes out of stock when only that product is refreshed. The per-product on-stock
  pass (`fill_read_model_on_stock_batch` with `product_id`, run by the PIM signal refill) read only the parent's own
  stock, so the configurable got `on_stock = false` and qty 0 while its variants were available. The pass now covers
  the product's family (the product, its parent and the parent's children); a variant's pass refreshes its parent too.

## 4.4.1 — 2026-10-13

### Fixed

- Products no longer go missing from the read model after a seed or a large import. Two fills that overlapped on one
  channel (a full channel fill and a per-product fill, or the fills of a configurable product and of its variant)
  could delete rows the other had just written: a product, its translations and attributes, and with a configurable
  parent its variants too. A fill now holds a PostgreSQL session advisory lock for its channel for all of its steps,
  so a second fill of that channel waits and then runs; fills of different channels do not wait for each other. The
  cleanup deletes only rows older than its own run. Rows an earlier version deleted are not repaired by the upgrade:
  `python manage.py fill-read-model --channel_idx <channel>` restores them.

## 4.4.0 — 2026-10-12

- Optional sibling apps that are installed but not enabled no longer crash imports (`RuntimeError` is caught like
  `ImportError`).

### Security

- The public v2 views (products, count, options, search, categories, stock, omnibus) declare
  `authentication_classes = []` and `AllowAny`. They declared none, so a service that leaves DRF's defaults (session
  and Basic) evaluated `Authorization: Basic` on them: the answer differed for a right and a wrong password, outside
  any login throttle. Credentials are now ignored there; `prices/` keeps JWT.

## 4.3.0 — 2026-08-06

- Ranged bundle pricing and product variant groups.
- `MATRIX_SEARCH_DEFAULT_SORT` setting; prefetch optimizations.
- `/products/` and `/products/count/` now read `?search=`. The param was accepted and silently dropped, so a search on v2 returned the full unfiltered catalogue with HTTP 200 while v1 filtered correctly. Matching fields are the ones the channel marks as searchable (always `sku`, plus `name` and any searchable feature).
- **Ordering change on channels with `MATRIX_FULL_TEXT_SEARCH` enabled:** `/products/?search=` with no explicit `s_` sort now orders by relevance (`search_rank DESC`) instead of the channel default. With full-text search off (the default) the order is unchanged — only the result set shrinks.
- `/search/` sorts by relevance descending. It used to ask for `relevance ASC`, which on a ranked search means worst matches first. The effect was masked on channels without full-text search, where the relevance sort is skipped entirely.
- `/search/` `products.total` is the number of matching products. It used to be the page size, so a storefront paginating on `total` always computed a single page.
- Unknown query params surface as a `param.unknown` warning in `meta.warnings` on `/products/`, `/products/count/` and `/search/`. They are still ignored and HTTP stays 200 — consumers that forward a whole browser query string (tracking params on a category URL) keep working. `limit` is not an alias for `page_size` on v2 and now reports itself as unknown.
- `/search/` responses below the 2-character minimum now carry the `meta` envelope like every other path.
- Full-text search no longer returns HTTP 500 on a language Postgres does not know. The text search configuration is resolved against what the server actually reports rather than taken from `Language.name_en`, falling back to `simple` — `?language=pl` used to produce `to_tsvector('polish', ...)`, which does not exist. Only affects channels with `MATRIX_FULL_TEXT_SEARCH` enabled.
- Search terms containing `<`, `>`, `*`, `"` or `\` no longer return HTTP 500. The tsquery sanitiser is an allowlist instead of a six-character denylist. Apostrophes are no longer doubled, so `O'Brien` is searched as typed. Terms now split on dots, so `3.5mm` is matched as `3` and `5mm`.

## 4.2.0 — 2026-07-30

- Drop the withdrawn pricetuner extra.
- Stewardship metadata: maintainers in `pyproject.toml`, CODEOWNERS.

## 4.1.0 — 2026-07-13

- Promote soft integrations to extras: `[checkout]` (>=9.0.0), `[omnibus]` (>=3.0.0), `[reviews]` (>=2.0.0).
- Drop phantom `marshmallow-dataclass[enum, union]` extras.

## 4.0.0 — 2026-07-11

- Initial public release: read-optimized product data layer with the v2 storefront API — `s_`-prefixed sorting, `meta` warnings envelope, batch category lookups, channel-scoped filtering.
