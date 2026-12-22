# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Product serialization — converts raw SQL results to v2 response shape.

Extracted from views per rule: 'No _build_* / _serialize_* helpers in view files.'
"""

import json
from typing import Any

from django.conf import settings
from django.db.models.functions import Lower
from django_pim.settings import (
    SYSTEM_FEATURE_CANONICAL_URL_IDX,
    SYSTEM_FEATURE_NOINDEX_IDX,
    SYSTEM_FEATURE_OG_IMAGE_IDX,
)

from django_matrix.enums import FeatureType, ProductType
from django_matrix.services.category_service import category_label


def serialize_products(results: list[dict], language, currency, country, channel, include: set[str]) -> list[dict]:
    """Serialize a page of products. Batch-fetches attributes, url_keys, children, category paths to avoid N+1."""
    lang_iso = language.iso2 if language else "en"
    currency_code = (
        currency.iso3 if currency else (channel.default_currency.iso3 if channel.default_currency else "EUR")
    )

    skus = [r.get("sku") for r in results if r.get("sku")]

    # Batch-fetch attributes for all SKUs (one query per group, not per product)
    attrs_cache = (
        _prefetch_attributes(skus, channel, include) if include & {"visual_assets", "attributes", "seo", "full"} else {}
    )

    # Batch-fetch url_keys for SEO hreflang (one query, not one per product)
    url_keys_cache = _prefetch_url_keys(skus, channel) if include & {"seo", "full"} else {}

    # Batch-fetch EANs from PIM (one query, not one per product)
    eans_cache = _prefetch_eans(results) if include & {"seo", "full"} else {}

    # Batch-fetch configurable children SKUs (one query, not one per product)
    children_cache = _prefetch_configurable_children(skus, channel) if include & {"related", "full"} else {}

    # The read model stores each category in the channel's default language: the names and url_keys of the requested
    # language and, with include=full, the breadcrumb paths come from PIM (one query for all categories of the page)
    all_cat_idxs = {
        cat["idx"] for r in results for cat in _parse_json(r.get("categories_data")) or [] if cat.get("idx")
    }
    cat_labels, cat_path_cache = (
        _prefetch_categories(all_cat_idxs, channel, lang_iso, with_paths="full" in include)
        if all_cat_idxs
        else ({}, {})
    )

    return [
        _serialize_product(
            r,
            lang_iso,
            currency_code,
            channel,
            include,
            attrs_cache,
            url_keys_cache,
            eans_cache,
            children_cache,
            cat_path_cache,
            cat_labels,
        )
        for r in results
    ]


def _prefetch_attributes(skus: list[str], channel, include: set[str]) -> dict[str, dict[str, list[dict]]]:
    """Batch-fetch attributes for all SKUs in one query per include group. Returns {sku: {group: [attrs]}}."""
    from django_matrix.models import Attribute

    result: dict[str, dict[str, list[dict]]] = {}
    groups_to_fetch = []

    if "visual_assets" in include or "full" in include:
        groups_to_fetch.append(("visual_assets", {"has_visual_asset": True}))
    if "attributes" in include or "full" in include:
        groups_to_fetch.append(("attributes", {"is_visible": True}))
    if "seo" in include or "full" in include:
        groups_to_fetch.append(("seo", {"is_seo": True}))

    for group_name, flag_filter in groups_to_fetch:
        qs = (
            Attribute.objects.filter(product__sku__in=skus, product__channel=channel, **flag_filter)
            .select_related("product")
            .values(
                "product__sku",
                "feature_idx",
                "feature_name_t9n",
                "feature_type",
                "attribute_idx",
                "attribute_value_text",
                "attribute_value_t9n",
                "attribute_value_json",
                "extension",
                "is_visible",
                "has_visual_asset",
                "is_comparable",
                "is_seo",
                "linking",
                "group_idx",
                "group_name_t9n",
                "group_position",
            )
        )
        for attr in qs:
            sku = attr.pop("product__sku")
            result.setdefault(sku, {}).setdefault(group_name, []).append(attr)

    return result


def _serialize_product(
    raw: dict,
    lang_iso: str,
    currency_code: str,
    channel,
    include: set[str],
    attrs_cache: dict,
    url_keys_cache: dict,
    eans_cache: dict,
    children_cache: dict,
    cat_path_cache: dict,
    cat_labels: dict,
) -> dict:
    """Serialize raw SQL result to v2 response shape."""
    sku = raw.get("sku", "")

    product = {
        "sku": sku,
        "product_type": raw.get("product_type", "SIMPLE"),
        "is_virtual": raw.get("is_virtual", False)
        if "is_virtual" in raw
        else (raw.get("kind_of_product") == "VIRTUAL"),
        "url_key": raw.get("url_key", ""),
        "name": raw.get("name", sku),
        "main_image": _parse_json(raw.get("main_image")),
        "badges": _parse_json(raw.get("badges")),
        "subnames": _parse_json(raw.get("subnames")),
        "brands": _parse_json(raw.get("brands")),
        "feature_set": _parse_json(raw.get("feature_set")),
        "on_stock": raw.get("on_stock"),
        "parent_sku": raw.get("parent_sku"),
        "parent_url_key": raw.get("parent_url_key"),
        "review_rating": str(raw["average_rating"]) if raw.get("average_rating") else None,
        "review_count": raw.get("number_of_reviews"),
        "price": _public_price(raw, currency_code),
        "categories": [
            cat | cat_labels.get(cat.get("idx"), {}) for cat in _parse_json(raw.get("categories_data")) or []
        ],
    }

    sku_attrs = attrs_cache.get(sku, {})
    json_langs = _json_languages(lang_iso, channel)

    if "visual_assets" in include or "full" in include:
        product["visual_assets"] = [
            _serialize_attribute(a, lang_iso, json_langs) for a in sku_attrs.get("visual_assets", [])
        ]

    if "attributes" in include or "full" in include:
        product["attributes"] = [_serialize_attribute(a, lang_iso, json_langs) for a in sku_attrs.get("attributes", [])]

    if "seo" in include or "full" in include:
        # Decision #20: url_keys dict {lang: url_key} for hreflang SEO
        product["url_keys"] = url_keys_cache.get(sku, {})
        product["meta_title"] = raw.get("meta_title")
        product["meta_description"] = raw.get("meta_description")
        product["seo_attributes"] = [
            {
                "feature_idx": a["feature_idx"],
                "value": _resolve_attr_value(a, lang_iso),
                "value_json": _resolve_attr_json(a, json_langs),
            }
            for a in sku_attrs.get("seo", [])
        ]
        seo_rows = {a["feature_idx"]: a for a in sku_attrs.get("seo", [])}
        product["canonical_url"] = _own_language_value(seo_rows.get(SYSTEM_FEATURE_CANONICAL_URL_IDX), lang_iso)
        product["og_image_url"] = _own_language_value(seo_rows.get(SYSTEM_FEATURE_OG_IMAGE_IDX), lang_iso)
        # The fill stores a BOOL as the text "True" / "False"
        product["noindex"] = seo_rows.get(SYSTEM_FEATURE_NOINDEX_IDX, {}).get("attribute_value_text") == "True"
        product["ean"] = eans_cache.get(sku.lower())

    # Decision #35: extend categories with path (breadcrumbs) when full
    if "full" in include and product["categories"]:
        product["categories"] = [
            {**cat_data, "path": cat_path_cache.get(cat_data.get("idx"), [])} if cat_data.get("idx") else cat_data
            for cat_data in product["categories"]
        ]

    if "content" in include or "full" in include:
        product["description"] = raw.get("desc")
        product["short_description"] = raw.get("short_desc")
        product["media"] = _build_media(raw)
        product["attachments"] = _build_attachments(raw, lang_iso)

    if "related" in include or "full" in include:
        product["offer"] = None
        product["variant_options"] = []
        product["variants"] = []
        product["bundle_config"] = None
        # children: bundle uses JSON field, configurable uses parent FK
        children_json = _parse_json(raw.get("children")) or []
        if not children_json and raw.get("product_type") == "CONFIGURABLE":
            children_json = children_cache.get(sku, [])
        product["children_skus"] = children_json

    if "links" in include or "full" in include:
        product["product_links"] = _parse_json(raw.get("product_links")) or []

    return product


def _public_price(raw: dict, currency_code: str) -> dict | None:
    """The price anyone may read: None for a row flagged ``is_only_for_verified_user``, whoever asks. The public views
    share one cached answer between callers; a verified customer reads the price from ``prices/``."""
    if raw.get("is_only_for_verified_user", True):
        return None
    return build_price(raw, currency_code)


def build_price(raw: dict, currency_code: str) -> dict | None:
    """Build v2 price object from a ProductPrice row (raw SQL or ``.values()``). Does not check who may read it."""
    if raw.get("final_price") is None and raw.get("range_from") is None and raw.get("final_gross") is None:
        return None

    return {
        "currency": currency_code,
        "tax_rate": str(raw["tax_amount"]) if raw.get("tax_amount") else None,
        "is_range": bool(raw.get("is_range", False)),
        "gross": _dec(raw.get("gross")) or _dec(raw.get("price")),
        "net": _dec(raw.get("net")) or _dec(raw.get("price_tax_config_opposite")),
        "final_gross": _dec(raw.get("final_gross")) or _dec(raw.get("final_price")),
        "final_net": _dec(raw.get("final_net")),
        "has_special_price": bool(raw.get("has_special_price", False)),
        "special_gross": _dec(raw.get("special_gross")) or _dec(raw.get("special_price")),
        "special_net": _dec(raw.get("special_net")),
        "percent_off": raw.get("percent_off"),
        "special_from_date": raw.get("special_from_date"),
        "special_to_date": raw.get("special_to_date"),
        "range_from_gross": _dec(raw.get("range_from")),
        "range_from_net": _dec(raw.get("range_from_net")),
        "range_to_gross": _dec(raw.get("range_to")),
        "range_to_net": _dec(raw.get("range_to_net")),
        "range_from_special_gross": _dec(raw.get("special_price_range_from")),
        "range_from_special_net": _dec(raw.get("range_from_special_net")),
        "range_to_special_gross": _dec(raw.get("special_price_range_to")),
        "range_to_special_net": _dec(raw.get("range_to_special_net")),
    }


def _parse_json(value):
    """Parse JSON string to dict/list if needed."""
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (json.JSONDecodeError, ValueError):
            return value
    return value


def _dec(value) -> str | None:
    if value is None:
        return None
    return str(value)


JSON_TYPES = (FeatureType.JSON, FeatureType.JSON_T9N)
BOOL_LABELS = {
    "True": {"en": "Yes", "pl": "Tak", "de": "Ja", "fr": "Oui"},
    "False": {"en": "No", "pl": "Nie", "de": "Nein", "fr": "Non"},
}


def _serialize_attribute(attr: dict, lang_iso: str, json_langs: tuple[str, ...]) -> dict:
    value = _resolve_attr_value(attr, lang_iso)
    value_idx = attr.get("attribute_idx")

    # BOOL: value = translated display ("Yes"/"Tak"), value_idx = "true"/"false"
    if attr.get("feature_type") == "BOOL" and value in ("True", "False"):
        value_idx = value.lower()  # "true" / "false"
        value = BOOL_LABELS.get(value, {}).get(lang_iso, value)

    return {
        "feature_idx": attr["feature_idx"],
        "feature_name": attr["feature_name_t9n"].get(lang_iso, "") if attr.get("feature_name_t9n") else "",
        "feature_type": attr["feature_type"],
        "value": value,
        "value_idx": value_idx,
        "value_json": _resolve_attr_json(attr, json_langs),
        "is_visible": attr.get("is_visible", True),
        "has_visual_asset": attr.get("has_visual_asset", False),
        "is_comparable": attr.get("is_comparable", False),
        "extension": attr.get("extension"),
        "group_idx": attr.get("group_idx"),
        "group_name": attr["group_name_t9n"].get(lang_iso, "") if attr.get("group_name_t9n") else None,
        "group_position": attr.get("group_position"),
    }


def _resolve_attr_value(attr: dict, lang_iso: str) -> str | None:
    if attr.get("feature_type") in JSON_TYPES:
        return None  # no display text: the structured value is `value_json`
    if attr.get("attribute_value_text"):
        return attr["attribute_value_text"]
    if attr.get("attribute_value_t9n"):
        t9n = attr["attribute_value_t9n"]
        return t9n.get(lang_iso) or next(iter(t9n.values()), None) if isinstance(t9n, dict) else str(t9n)
    return None


def _own_language_value(attr: dict | None, lang_iso: str) -> str | None:
    """The value in the request language only, no fallback to another one; `None` when empty."""
    if attr is None:
        return None
    t9n = attr.get("attribute_value_t9n")
    value = t9n.get(lang_iso) if isinstance(t9n, dict) else attr.get("attribute_value_text")
    return value or None


def _json_languages(lang_iso: str, channel) -> tuple[str, ...]:
    """The languages a JSON_T9N value is read in, in order, as PIM's `ProductAttribute` does: the requested one, the
    channel's default, `T9N_DEFAULT_LANG` (then any language the value has, `_resolve_attr_json`)."""
    default = channel.default_language.iso2 if channel.default_language else None
    langs = (lang_iso, default, getattr(settings, "T9N_DEFAULT_LANG", None))
    return tuple(dict.fromkeys(lang for lang in langs if lang))


def _resolve_attr_json(attr: dict, json_langs: tuple[str, ...]) -> Any:
    """The value of a JSON attribute as stored (any JSON value); of a JSON_T9N attribute, the first non-null value of
    `json_langs`, then of any language it has. Null for every other type."""
    value = attr.get("attribute_value_json")
    if attr.get("feature_type") == FeatureType.JSON:
        return value
    if attr.get("feature_type") != FeatureType.JSON_T9N or not isinstance(value, dict):
        return None
    return next((value[lang] for lang in (*json_langs, *value) if value.get(lang) is not None), None)


def _prefetch_url_keys(skus: list[str], channel) -> dict[str, dict[str, str]]:
    """Batch-fetch {sku: {lang_iso: url_key}} for all SKUs in one query."""
    from django_matrix.models import ProductT9N

    t9ns = ProductT9N.objects.filter(
        product_representation__sku__in=skus,
        product_representation__channel=channel,
        url_key__isnull=False,
    ).values_list("product_representation__sku", "language__iso2", "url_key")

    result: dict[str, dict[str, str]] = {}
    for sku, lang, url_key in t9ns:
        if lang and url_key:
            result.setdefault(sku, {})[lang] = url_key
    return result


def _prefetch_eans(results: list[dict]) -> dict[str, str]:
    """Batch-fetch {lower-cased sku: EAN} in one query; PIM indexes LOWER(sku), not sku. A configurable product has no
    EAN, whatever PIM stores on it: it groups variants, and each variant carries its own."""
    from django_pim.models import RealProduct

    skus = [r["sku"].lower() for r in results if r.get("product_type") != ProductType.PRODUCT_CONFIGURABLE]
    rows = RealProduct.objects.annotate(sku_key=Lower("sku")).filter(sku_key__in=skus).values_list("sku_key", "ean")
    return {sku: ean for sku, ean in rows if ean}


def _prefetch_configurable_children(skus: list[str], channel) -> dict[str, list[str]]:
    """Batch-fetch {parent_sku: [child_skus]} for configurable products in one query."""
    from django_matrix.models import ProductRepresentation

    children = ProductRepresentation.objects.filter(
        parent__sku__in=skus, parent__channel=channel, channel=channel
    ).values_list("parent__sku", "sku")

    result: dict[str, list[str]] = {}
    for parent_sku, child_sku in children:
        result.setdefault(parent_sku, []).append(child_sku)
    return result


def _prefetch_categories(cat_idxs: set[str], channel, lang_iso: str, with_paths: bool) -> tuple[dict, dict]:
    """Labels `{idx: {name, url_key}}` of the page's categories in `lang_iso` and, `with_paths`, their breadcrumb paths
    `{idx: [{name, url_key}]}`, from one query: the page's categories, or every category of the channel when the parent
    chains are needed. Entry and path element share `category_service.category_label`."""
    try:
        from django_pim.models import ProductCategory
    except ImportError:
        return {}, {}

    query = ProductCategory.objects.filter(shop__idx=channel.idx).select_related("shop__default_language")
    categories = list(query if with_paths else query.filter(idx__in=cat_idxs))
    by_idx = {cat.idx: cat for cat in categories}
    labels = {idx: category_label(by_idx[idx], lang_iso) for idx in cat_idxs if idx in by_idx}
    paths = _category_paths(categories, cat_idxs, lang_iso) if with_paths else {}
    return labels, paths


def _category_paths(categories: list, cat_idxs: set[str], lang_iso: str) -> dict[str, list[dict]]:
    """Breadcrumb path from below the root down to each category, resolved in Python from the channel's categories."""
    by_idx = {cat.idx: cat for cat in categories}
    by_pk = {cat.pk: cat for cat in categories}
    result: dict[str, list[dict]] = {}
    for cat_idx in cat_idxs & by_idx.keys():
        path, current = [], by_idx[cat_idx]
        while current:
            if current.parent_category_id is not None:
                path.append(category_label(current, lang_iso))
            current = by_pk.get(current.parent_category_id)
        result[cat_idx] = path[::-1]
    return result


def _build_media(raw: dict) -> list:
    pictures = _parse_json(raw.get("pictures")) or []
    videos = _parse_json(raw.get("videos")) or []
    media = []
    for pic in pictures if isinstance(pictures, list) else []:
        media.append({**pic, "type": "image"})
    for vid in videos if isinstance(videos, list) else []:
        item = {**vid, "type": "video"}
        source_set = vid.get("source_set") or []
        if source_set and isinstance(source_set, list):
            item["video_source"] = _normalize_video_source(source_set[0].get("source", ""))
        else:
            item["video_source"] = "unknown"
        media.append(item)
    media.sort(key=lambda x: x.get("position", 9999))
    return media


_VIDEO_SOURCE_MAP = {"youtube": "youtube", "vimeo": "vimeo", "unknown": "unknown"}


def _normalize_video_source(raw: str) -> str:
    """Normalize video source label to API-standard lowercase identifier."""
    return _VIDEO_SOURCE_MAP.get(raw.lower(), "unknown") if raw else "unknown"


def _build_attachments(raw: dict, lang_iso: str) -> list:
    """Build attachment list with resolved labels for current language."""
    attachments = _parse_json(raw.get("attachments")) or []
    if not isinstance(attachments, list):
        return []
    result = []
    for att in attachments:
        label_t9n = att.get("file_label_t9n") or {}
        cat_name_t9n = att.get("category_name_t9n") or {}
        result.append(
            {
                "file_label": label_t9n.get(lang_iso) or att.get("file_label") or att.get("original_file_name"),
                "original_file_name": att.get("original_file_name"),
                "file_path": att.get("file_path"),
                "file_type": att.get("file_type", "undefined"),
                "file_size": att.get("file_size"),
                "category_code": att.get("category_code"),
                "category_name": cat_name_t9n.get(lang_iso) or att.get("category_code"),
            }
        )
    return result
