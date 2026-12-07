"""Import products with prices, VAT, weight and stock into PrestaShop via Webservice API."""

from __future__ import annotations

import argparse
import html
import json
import logging
import math
import random
import re
import sys
import time
import xml.etree.ElementTree as ET
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import requests

from import_categories import parse_existing_categories
from webservice_client import (
    create_ws_session,
    raise_for_status_with_body,
    resolve_ssl_verify,
    resolve_ws_config,
    set_element_text,
    set_multilang_text,
    slugify,
)

logger = logging.getLogger(__name__)

DEFAULT_PRODUCTS_PATH = Path(__file__).resolve().parent.parent / "scraper-results" / "products.json"
DEFAULT_IMAGES_MANIFEST_PATH = Path(__file__).resolve().parent.parent / "scraper-results" / "images.json"
DEFAULT_IMAGES_DIR = Path(__file__).resolve().parent / "images"
DEFAULT_STOCK_SEED = 42

POST_READONLY_TAGS = ("manufacturer_name", "quantity", "position_in_category", "type", "id")
PUT_READONLY_TAGS = ("manufacturer_name", "quantity", "position_in_category", "type")


def product_reference(product: dict[str, Any]) -> str:
    """Return the stable PrestaShop reference key for a scraped product."""
    return f"DK-{product['id']}"


def compute_net_price(price_gross: float | int | str | Decimal, vat_rate: int) -> str:
    """Compute net price rounded to 6 decimal places using ROUND_HALF_UP."""
    gross = Decimal(str(price_gross))
    divisor = Decimal("1") + Decimal(str(vat_rate)) / Decimal("100")
    net = (gross / divisor).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    return f"{net:.6f}"


def format_weight(weight_kg: float | int | str | Decimal | None) -> str:
    """Format product weight in kg for PrestaShop XML."""
    if weight_kg is None:
        return "0"
    return f"{Decimal(str(weight_kg)):.6f}"


def format_description_html(description: str, attributes: dict[str, str] | None = None) -> str:
    """Format product description and optional attributes table as escaped HTML."""
    parts: list[str] = []
    for raw_line in (description or "").splitlines():
        line = raw_line.strip()
        if line:
            parts.append(f"<p>{html.escape(line)}</p>")

    if attributes:
        items = "".join(
            f"<li><strong>{html.escape(str(key))}:</strong> {html.escape(str(value))}</li>"
            for key, value in attributes.items()
        )
        parts.append(f"<h3>Informacje o produkcie</h3><ul>{items}</ul>")

    return "".join(parts)


def compute_stock_quantities(products: list[dict[str, Any]], seed: int = DEFAULT_STOCK_SEED) -> dict[str, int]:
    """Assign deterministic stock quantities (0..10) with 5-20% zero-stock items for n >= 5."""
    ordered = sorted(products, key=product_reference)
    n = len(ordered)
    zero_refs: list[str] = []
    nonzero_refs: list[str] = []

    for product in ordered:
        ref = product_reference(product)
        if product.get("available") is False:
            zero_refs.append(ref)
        else:
            nonzero_refs.append(ref)

    rng = random.Random(seed)
    zero_set = set(zero_refs)

    if n >= 5:
        min_zeros = math.ceil(0.05 * n)
        max_zeros = math.floor(0.20 * n)
        if len(zero_set) < min_zeros:
            needed = min_zeros - len(zero_set)
            zero_set.update(rng.sample(nonzero_refs, needed))
        elif len(zero_set) > max_zeros:
            excess = len(zero_set) - max_zeros
            for ref in rng.sample(zero_refs, excess):
                zero_set.remove(ref)

    quantities: dict[str, int] = {}
    for product in ordered:
        ref = product_reference(product)
        quantities[ref] = 0 if ref in zero_set else rng.randint(1, 10)
    return quantities


def parse_country_id(xml_bytes: bytes) -> str | None:
    """Parse /api/countries?filter[iso_code]=PL&display=[id] XML and return the country id."""
    root = ET.fromstring(xml_bytes)
    country_nodes = root.findall("./countries/country") or root.findall("./country")
    for node in country_nodes:
        country_id = (node.findtext("id") or "").strip()
        if country_id:
            return country_id
    return None


def _is_polish_group_name(name: str) -> bool:
    """Return True when a tax rule group name has PL as a standalone token."""
    return re.search(r"\bPL\b", name.upper()) is not None


def parse_vat_group_map(
    taxes_xml: bytes,
    tax_rules_xml: bytes,
    tax_rule_groups_xml: bytes,
    country_id: str | None = None,
) -> dict[int, str]:
    """Map integer VAT rates (e.g. 5, 8, 23) to active PrestaShop id_tax_rules_group."""
    taxes_root = ET.fromstring(taxes_xml)
    tax_nodes = taxes_root.findall("./taxes/tax") or taxes_root.findall("./tax")
    active_taxes: dict[str, int] = {}
    for node in tax_nodes:
        tax_id = (node.findtext("id") or "").strip()
        active = (node.findtext("active") or "").strip()
        deleted = (node.findtext("deleted") or "0").strip()
        rate_text = (node.findtext("rate") or "").strip()
        if not tax_id or active != "1" or deleted == "1" or not rate_text:
            continue
        rate_dec = Decimal(rate_text)
        if rate_dec == rate_dec.to_integral_value():
            active_taxes[tax_id] = int(rate_dec)

    groups_root = ET.fromstring(tax_rule_groups_xml)
    group_nodes = groups_root.findall("./tax_rule_groups/tax_rule_group") or groups_root.findall("./tax_rule_group")
    active_groups: dict[str, str] = {}
    for node in group_nodes:
        group_id = (node.findtext("id") or "").strip()
        active = (node.findtext("active") or "").strip()
        deleted = (node.findtext("deleted") or "0").strip()
        name = (node.findtext("name") or "").strip()
        if group_id and active == "1" and deleted != "1":
            active_groups[group_id] = name

    rules_root = ET.fromstring(tax_rules_xml)
    rule_nodes = rules_root.findall("./tax_rules/tax_rule") or rules_root.findall("./tax_rule")
    candidates: dict[int, dict[str, str]] = {}
    for node in rule_nodes:
        if country_id is not None:
            rule_country = (node.findtext("id_country") or "").strip()
            if rule_country != country_id:
                continue
        group_id = (node.findtext("id_tax_rules_group") or "").strip()
        tax_id = (node.findtext("id_tax") or "").strip()
        if group_id in active_groups and tax_id in active_taxes:
            rate = active_taxes[tax_id]
            candidates.setdefault(rate, {})[group_id] = active_groups[group_id]

    vat_map: dict[int, str] = {}
    for rate, group_entries in candidates.items():
        if country_id is not None:
            best_id = sorted(group_entries.keys(), key=int)[0]
        else:
            best_id = sorted(
                group_entries.keys(),
                key=lambda gid: (not _is_polish_group_name(group_entries[gid]), int(gid)),
            )[0]
        vat_map[rate] = best_id
    return vat_map


def parse_existing_products(xml_bytes: bytes) -> dict[str, str]:
    """Parse /api/products?display=[id,reference] XML into {reference: product_id}."""
    root = ET.fromstring(xml_bytes)
    product_nodes = root.findall("./products/product") or root.findall("./product")
    existing: dict[str, str] = {}
    for node in product_nodes:
        prod_id = (node.findtext("id") or "").strip()
        ref = (node.findtext("reference") or "").strip()
        if prod_id and ref:
            existing[ref] = prod_id
    return existing


def _resolve_category_pair(
    home_id: str,
    categories_map: dict[tuple[str, str], str],
    parent_name: str,
    sub_name: str,
) -> tuple[str, str] | None:
    """Resolve (parent_name, sub_name) to (parent_id, sub_id), or None if missing."""
    parent_id = categories_map.get((home_id, parent_name))
    if parent_id is None:
        return None
    sub_id = categories_map.get((parent_id, sub_name))
    if sub_id is None:
        return None
    return parent_id, sub_id


def resolve_product_categories(
    product: dict[str, Any],
    home_id: str,
    categories_map: dict[tuple[str, str], str],
) -> tuple[str, list[str]]:
    """Return (id_category_default, unique_category_ids) for a product."""
    cat_path = product.get("category_path") or []
    if len(cat_path) != 2:
        raise ValueError(f"Invalid category_path for {product_reference(product)}: {cat_path!r}")

    primary = _resolve_category_pair(home_id, categories_map, cat_path[0], cat_path[1])
    if primary is None:
        raise ValueError(f"Primary category not found for {product_reference(product)}: {cat_path!r}")

    parent_id, sub_id = primary
    ordered_ids: list[str] = []
    for cid in (home_id, parent_id, sub_id):
        if cid not in ordered_ids:
            ordered_ids.append(cid)

    for extra in product.get("extra_categories") or []:
        if len(extra) != 2:
            logger.warning("Skipping invalid extra_category %r for %s", extra, product_reference(product))
            continue
        resolved = _resolve_category_pair(home_id, categories_map, extra[0], extra[1])
        if resolved is None:
            logger.warning("Extra category not found for %s: %r", product_reference(product), extra)
            continue
        for cid in resolved:
            if cid not in ordered_ids:
                ordered_ids.append(cid)

    return sub_id, ordered_ids


def _set_product_categories(product_el: ET.Element, category_ids: list[str]) -> None:
    """Replace associations/categories while preserving other associations such as images."""
    associations = product_el.find("associations")
    if associations is None:
        associations = ET.SubElement(product_el, "associations")

    old_categories = associations.find("categories")
    if old_categories is not None:
        associations.remove(old_categories)

    categories_el = ET.SubElement(associations, "categories")
    for cid in category_ids:
        cat_el = ET.SubElement(categories_el, "category")
        ET.SubElement(cat_el, "id").text = str(cid)


def _apply_common_product_fields(
    product_el: ET.Element,
    product: dict[str, Any],
    tax_group_id: str,
    default_cat_id: str,
    category_ids: list[str],
) -> None:
    """Populate importer-managed product fields on a <product> element."""
    ref = product_reference(product)
    name = product["name"]
    description_html = format_description_html(product.get("description", ""), product.get("attributes"))

    set_element_text(product_el, "reference", ref)
    set_multilang_text(product_el, "name", name)
    set_multilang_text(product_el, "link_rewrite", slugify(name, fallback=f"product-{product['id']}"))
    set_multilang_text(product_el, "description", description_html)
    set_element_text(product_el, "price", compute_net_price(product["price_gross"], int(product["vat_rate"])))
    set_element_text(product_el, "id_tax_rules_group", str(tax_group_id))
    set_element_text(product_el, "weight", format_weight(product.get("weight_kg")))
    set_element_text(product_el, "id_category_default", str(default_cat_id))
    set_element_text(product_el, "active", "1")
    set_element_text(product_el, "state", "1")
    _set_product_categories(product_el, category_ids)


def build_product_xml(
    blank_xml_bytes: bytes,
    product: dict[str, Any],
    tax_group_id: str,
    default_cat_id: str,
    category_ids: list[str],
) -> bytes:
    """Build a UTF-8 XML payload for creating a new PrestaShop product."""
    root = ET.fromstring(blank_xml_bytes)
    product_el = root.find("./product")
    if product_el is None:
        raise ValueError("Blank schema XML does not contain ./product")

    for tag in POST_READONLY_TAGS:
        el = product_el.find(tag)
        if el is not None:
            product_el.remove(el)

    # The blank schema has one empty item per association. PrestaShop runs the setter of every
    # association sent in a POST, so an empty <combination> inserts an empty ps_product_attribute row.
    # _set_product_categories rebuilds associations with categories only.
    associations = product_el.find("associations")
    if associations is not None:
        product_el.remove(associations)

    _apply_common_product_fields(product_el, product, tax_group_id, default_cat_id, category_ids)
    set_element_text(product_el, "visibility", "both")
    set_element_text(product_el, "available_for_order", "1")
    set_element_text(product_el, "show_price", "1")
    set_element_text(product_el, "minimal_quantity", "1")
    set_element_text(product_el, "id_shop_default", "1")
    set_element_text(product_el, "indexed", "1")

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def update_product_xml(
    existing_xml_bytes: bytes,
    product: dict[str, Any],
    tax_group_id: str,
    default_cat_id: str,
    category_ids: list[str],
) -> bytes:
    """Update only importer-managed fields on an existing PrestaShop product XML."""
    root = ET.fromstring(existing_xml_bytes)
    product_el = root.find("./product")
    if product_el is None:
        raise ValueError("Existing product XML does not contain ./product")

    for tag in PUT_READONLY_TAGS:
        el = product_el.find(tag)
        if el is not None:
            product_el.remove(el)

    _apply_common_product_fields(product_el, product, tax_group_id, default_cat_id, category_ids)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def update_stock_available(
    session: requests.Session,
    base_url: str,
    product_id: str,
    quantity: int,
    timeout: int,
    id_product_attribute: str | int = 0,
) -> None:
    """Fetch and update the stock_available record for a product or one of its combinations."""
    url = (
        f"{base_url}/api/stock_availables?filter[id_product]={product_id}"
        f"&filter[id_product_attribute]={id_product_attribute}&display=full"
    )
    resp = session.get(url, timeout=timeout)
    raise_for_status_with_body(resp)

    root = ET.fromstring(resp.content)
    stock_el = root.find("./stock_availables/stock_available")
    if stock_el is None:
        stock_el = root.find("./stock_available")
    if stock_el is None:
        raise ValueError(f"No stock_available found for product id={product_id}")

    stock_id = (stock_el.findtext("id") or "").strip()
    if not stock_id:
        raise ValueError(f"Missing stock_available id for product id={product_id}")

    set_element_text(stock_el, "quantity", str(quantity))
    payload_root = ET.Element("prestashop")
    payload_root.append(stock_el)
    payload = ET.tostring(payload_root, encoding="utf-8", xml_declaration=True)

    put_resp = session.put(
        f"{base_url}/api/stock_availables/{stock_id}",
        data=payload,
        headers={"Content-Type": "application/xml"},
        timeout=timeout,
    )
    raise_for_status_with_body(put_resp)


def parse_existing_product_image_ids(xml_bytes: bytes) -> list[str]:
    """Parse /api/images/products/{id} XML and return existing image declination IDs."""
    root = ET.fromstring(xml_bytes)
    image_ids: list[str] = []
    for node in root.findall(".//declination"):
        img_id = (node.attrib.get("id") or "").strip()
        if img_id:
            image_ids.append(img_id)
    return image_ids


def resolve_product_image_paths(
    product: dict[str, Any],
    images_manifest: dict[str, list[dict[str, Any]]],
    images_dir: Path,
) -> tuple[list[Path], list[Path]]:
    """Resolve ordered local image paths for a product into (existing, missing) lists."""
    ref = product_reference(product)
    entries = images_manifest.get(str(product["id"]), [])
    if not entries:
        logger.warning("No images listed in manifest for %s", ref)
        return [], []

    existing: list[Path] = []
    missing: list[Path] = []
    for entry in entries:
        filename = entry["file"]
        img_path = images_dir / filename
        if img_path.is_file():
            existing.append(img_path)
        else:
            logger.warning("Image file not found for %s: %s", ref, img_path)
            missing.append(img_path)
    return existing, missing


def _sync_product_images(
    session: requests.Session,
    base_url: str,
    product_id: str,
    ref: str,
    image_paths: list[Path],
    timeout: int,
) -> tuple[int, int]:
    """Upload missing product images in manifest order so the first image becomes cover."""
    if not image_paths:
        return 0, 0

    list_resp = session.get(f"{base_url}/api/images/products/{product_id}", timeout=timeout)
    if list_resp.status_code == 404:
        existing_count = 0
    else:
        raise_for_status_with_body(list_resp)
        existing_count = len(parse_existing_product_image_ids(list_resp.content))

    if existing_count > len(image_paths):
        logger.warning(
            "Product %s has more images in PrestaShop (%d) than in manifest (%d); skipping upload",
            ref,
            existing_count,
            len(image_paths),
        )
        return 0, len(image_paths)

    if existing_count == len(image_paths):
        return 0, len(image_paths)

    if existing_count > 0:
        logger.warning(
            "Product %s already has %d/%d images in PrestaShop; uploading remaining %d by count",
            ref,
            existing_count,
            len(image_paths),
            len(image_paths) - existing_count,
        )

    uploaded = 0
    for img_path in image_paths[existing_count:]:
        data = img_path.read_bytes()
        post_resp = session.post(
            f"{base_url}/api/images/products/{product_id}",
            files={"image": (img_path.name, data, "image/jpeg")},
            timeout=timeout,
        )
        raise_for_status_with_body(post_resp)
        uploaded += 1

    return uploaded, existing_count


def _validate_product_record(
    product: Any,
    vat_map: dict[int, str],
    home_id: str,
    categories_map: dict[tuple[str, str], str],
) -> tuple[str, str, str, list[str]]:
    """Validate a single product record before writing to PrestaShop."""
    if not isinstance(product, dict):
        raise ValueError(f"Product entry must be a JSON object, got {type(product).__name__}")
    if product.get("id") is None:
        raise ValueError("Missing product id")

    ref = product_reference(product)
    name = product.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Missing product name for {ref}")
    if product.get("price_gross") is None:
        raise ValueError(f"Missing price_gross for {ref}")

    raw_vat = product.get("vat_rate")
    if raw_vat is None or isinstance(raw_vat, bool):
        raise ValueError(f"Invalid vat_rate for {ref}: {raw_vat!r}")
    vat_rate = int(raw_vat)
    tax_group_id = vat_map.get(vat_rate)
    if tax_group_id is None:
        raise ValueError(f"No active tax rules group found for VAT rate {vat_rate}% ({ref})")

    default_cat_id, category_ids = resolve_product_categories(product, home_id, categories_map)
    return ref, tax_group_id, default_cat_id, category_ids


def import_products(
    session: requests.Session,
    shop_url: str,
    products: list[dict[str, Any]],
    stock_seed: int = DEFAULT_STOCK_SEED,
    timeout: int = 30,
    images_manifest: dict[str, list[dict[str, Any]]] | None = None,
    images_dir: Path | None = None,
) -> dict[str, int | float]:
    """Import products with prices, VAT, weight, stock and optional images idempotently."""
    started_at = time.monotonic()
    base_url = shop_url.rstrip("/")

    blank_resp = session.get(f"{base_url}/api/products?schema=blank", timeout=timeout)
    raise_for_status_with_body(blank_resp)
    blank_xml = blank_resp.content

    cats_resp = session.get(f"{base_url}/api/categories?display=full", timeout=timeout)
    raise_for_status_with_body(cats_resp)
    home_id, categories_map = parse_existing_categories(cats_resp.content)

    countries_resp = session.get(f"{base_url}/api/countries?filter[iso_code]=PL&display=[id]", timeout=timeout)
    raise_for_status_with_body(countries_resp)
    country_id = parse_country_id(countries_resp.content)

    taxes_resp = session.get(f"{base_url}/api/taxes?display=full", timeout=timeout)
    raise_for_status_with_body(taxes_resp)
    tax_rules_resp = session.get(f"{base_url}/api/tax_rules?display=full", timeout=timeout)
    raise_for_status_with_body(tax_rules_resp)
    tax_groups_resp = session.get(f"{base_url}/api/tax_rule_groups?display=full", timeout=timeout)
    raise_for_status_with_body(tax_groups_resp)
    vat_map = parse_vat_group_map(
        taxes_resp.content,
        tax_rules_resp.content,
        tax_groups_resp.content,
        country_id=country_id,
    )

    existing_resp = session.get(f"{base_url}/api/products?display=[id,reference]", timeout=timeout)
    raise_for_status_with_body(existing_resp)
    existing_products = parse_existing_products(existing_resp.content)

    valid_id_products = [p for p in products if isinstance(p, dict) and p.get("id") is not None]
    stock_quantities = compute_stock_quantities(valid_id_products, seed=stock_seed)
    headers = {"Content-Type": "application/xml"}

    created = 0
    updated = 0
    rejected = 0
    images_uploaded = 0
    images_skipped = 0
    images_missing = 0

    for product in products:
        label = (
            product_reference(product)
            if isinstance(product, dict) and product.get("id") is not None
            else "<unknown>"
        )
        try:
            ref, tax_group_id, default_cat_id, category_ids = _validate_product_record(
                product,
                vat_map,
                home_id,
                categories_map,
            )
            existing_id = existing_products.get(ref)

            if existing_id is not None:
                get_resp = session.get(f"{base_url}/api/products/{existing_id}", timeout=timeout)
                raise_for_status_with_body(get_resp)
                payload = update_product_xml(get_resp.content, product, tax_group_id, default_cat_id, category_ids)
                put_resp = session.put(
                    f"{base_url}/api/products/{existing_id}",
                    data=payload,
                    headers=headers,
                    timeout=timeout,
                )
                raise_for_status_with_body(put_resp)
                product_id = existing_id
                updated += 1
            else:
                payload = build_product_xml(blank_xml, product, tax_group_id, default_cat_id, category_ids)
                post_resp = session.post(
                    f"{base_url}/api/products",
                    data=payload,
                    headers=headers,
                    timeout=timeout,
                )
                raise_for_status_with_body(post_resp)
                resp_root = ET.fromstring(post_resp.content)
                product_id = (resp_root.findtext("./product/id") or "").strip()
                if not product_id:
                    raise ValueError(f"Missing ./product/id in POST response for {ref}")
                existing_products[ref] = product_id
                created += 1

            update_stock_available(session, base_url, product_id, stock_quantities[ref], timeout)

            if images_manifest is not None and images_dir is not None:
                image_paths, missing_paths = resolve_product_image_paths(product, images_manifest, images_dir)
                images_missing += len(missing_paths)
                if image_paths:
                    uploaded, skipped = _sync_product_images(session, base_url, product_id, ref, image_paths, timeout)
                    images_uploaded += uploaded
                    images_skipped += skipped
        except (requests.RequestException, OSError, ET.ParseError, ValueError, TypeError, KeyError) as exc:
            logger.error("Rejected product %s: %s", label, exc)
            rejected += 1

    elapsed_seconds = round(time.monotonic() - started_at, 2)
    logger.info(
        "Import report: created=%d, updated=%d, rejected=%d, "
        "images_uploaded=%d, images_skipped=%d, images_missing=%d, elapsed=%.2fs",
        created,
        updated,
        rejected,
        images_uploaded,
        images_skipped,
        images_missing,
        elapsed_seconds,
    )
    return {
        "created": created,
        "updated": updated,
        "rejected": rejected,
        "images_uploaded": images_uploaded,
        "images_skipped": images_skipped,
        "images_missing": images_missing,
        "elapsed_seconds": elapsed_seconds,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for importing products and their images into PrestaShop."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(description="Import products and images into PrestaShop via Webservice API.")
    parser.add_argument(
        "--products",
        type=Path,
        default=DEFAULT_PRODUCTS_PATH,
        help="Path to products.json file.",
    )
    parser.add_argument(
        "--images-manifest",
        type=Path,
        default=DEFAULT_IMAGES_MANIFEST_PATH,
        help="Path to images.json manifest file.",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=DEFAULT_IMAGES_DIR,
        help="Directory containing local product image files.",
    )
    parser.add_argument(
        "--skip-images",
        action="store_true",
        help="Import products without uploading product images.",
    )
    parser.add_argument(
        "--shop-url",
        default=None,
        help="Base URL of the PrestaShop instance.",
    )
    parser.add_argument(
        "--stock-seed",
        type=int,
        default=DEFAULT_STOCK_SEED,
        help="Seed for deterministic stock quantity assignment.",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS certificate verification (for self-signed local certificates).",
    )
    parser.add_argument(
        "--ca-bundle",
        default=None,
        help="Path to a CA bundle for TLS certificate verification.",
    )
    args = parser.parse_args(argv)

    ws_key, shop_url = resolve_ws_config(args.shop_url)
    if not ws_key:
        logger.error("PS_WS_KEY is required (set in environment or deploy/.env)")
        return 1

    verify_ssl = resolve_ssl_verify(insecure=args.insecure, ca_bundle=args.ca_bundle, shop_url=shop_url)

    try:
        products = json.loads(args.products.read_text(encoding="utf-8"))
        images_manifest = None
        images_dir = None
        if not args.skip_images:
            images_manifest = json.loads(args.images_manifest.read_text(encoding="utf-8"))
            images_dir = args.images_dir

        with create_ws_session(ws_key, verify_ssl=verify_ssl, shop_url=shop_url) as session:
            report = import_products(
                session,
                shop_url,
                products,
                stock_seed=args.stock_seed,
                images_manifest=images_manifest,
                images_dir=images_dir,
            )
    except (requests.RequestException, OSError, ET.ParseError, ValueError, TypeError, KeyError) as exc:
        logger.error("Product import failed: %s", exc)
        return 1

    return 1 if report["rejected"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
