"""Import product variants (pack sizes) with separate stock into PrestaShop via Webservice API."""

from __future__ import annotations

import argparse
import json
import logging
import random
import sys
import time
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests

from import_products import (
    DEFAULT_PRODUCTS_PATH,
    DEFAULT_STOCK_SEED,
    compute_net_price,
    compute_stock_quantities,
    format_weight,
    parse_existing_products,
    product_reference,
)
from webservice_client import (
    create_ws_session,
    extract_multilang_text,
    raise_for_status_with_body,
    resolve_ssl_verify,
    resolve_ws_config,
    set_element_text,
    set_multilang_text,
)

logger = logging.getLogger(__name__)

ATTRIBUTE_GROUP_NAME = "Opakowanie"
ATTRIBUTE_GROUP_TYPE = "radio"

# (value label, pieces in the pack, minimum stock). The first entry is the default variant.
VARIANTS = {
    "DK-36": [("1 szt.", 1, 1), ("12 szt.", 12, 0)],
    "DK-85": [("1 szt.", 1, 1), ("4 szt.", 4, 0)],
    "DK-182": [("1 szt.", 1, 1), ("3 szt.", 3, 0)],
    # 3 cartons must fit in stock so E2E #7 can show that 75 kg exceeds the 50 kg carrier range from #35.
    "DK-303": [("1 szt.", 1, 1), ("Karton 125 szt. (25 kg)", 125, 3)],
    "DK-333": [("1 szt.", 1, 1), ("6 szt.", 6, 0)],
}

XML_HEADERS = {"Content-Type": "application/xml"}


def combination_reference(product_ref: str, pieces: int) -> str:
    """Return the stable PrestaShop reference key of a combination, for example DK-303-125."""
    return f"{product_ref}-{pieces}"


def compute_price_impact(price_gross: float | int | str | Decimal, vat_rate: int, pieces: int) -> str:
    """Return the net price difference that makes the pack cost exactly gross price x pieces."""
    pack_net = Decimal(compute_net_price(Decimal(str(price_gross)) * pieces, vat_rate))
    base_net = Decimal(compute_net_price(price_gross, vat_rate))
    return f"{pack_net - base_net:.6f}"


def compute_weight_impact(weight_kg: float | int | str | Decimal, pieces: int) -> str:
    """Return the weight difference in kg between the pack and a single piece."""
    return format_weight(Decimal(str(weight_kg)) * (pieces - 1))


def compute_variant_stock(products: list[dict[str, Any]], seed: int = DEFAULT_STOCK_SEED) -> dict[str, int]:
    """Split each product's import stock between its variants, keyed by combination reference."""
    product_stock = compute_stock_quantities(products, seed=seed)
    rng = random.Random(seed)
    result: dict[str, int] = {}

    for ref in sorted(VARIANTS):
        variants = VARIANTS[ref]
        split = [minimum for _, _, minimum in variants]
        total = max(product_stock.get(ref, 0), sum(split))
        for _ in range(total - sum(split)):
            split[rng.randrange(len(split))] += 1
        for (_, pieces, _), quantity in zip(variants, split):
            result[combination_reference(ref, pieces)] = quantity
    return result


def parse_ids_by_field(xml_bytes: bytes, plural: str, singular: str, field: str) -> dict[str, str]:
    """Parse a Webservice list XML into {field text: id}, ignoring nested associations."""
    root = ET.fromstring(xml_bytes)
    nodes = root.findall(f"./{plural}/{singular}") or root.findall(f"./{singular}")
    ids: dict[str, str] = {}
    for node in nodes:
        node_id = (node.findtext("id") or "").strip()
        text = extract_multilang_text(node, field)
        if node_id and text:
            ids[text] = node_id
    return ids


def _remove_child(parent: ET.Element, tag: str) -> None:
    el = parent.find(tag)
    if el is not None:
        parent.remove(el)


def build_attribute_group_xml(blank_xml_bytes: bytes) -> bytes:
    """Build a UTF-8 XML payload for creating the packaging attribute group."""
    root = ET.fromstring(blank_xml_bytes)
    group = root.find("./product_option")
    if group is None:
        raise ValueError("Blank schema XML does not contain ./product_option")

    _remove_child(group, "id")
    _remove_child(group, "associations")
    set_element_text(group, "group_type", ATTRIBUTE_GROUP_TYPE)
    set_element_text(group, "is_color_group", "0")
    set_multilang_text(group, "name", ATTRIBUTE_GROUP_NAME)
    set_multilang_text(group, "public_name", ATTRIBUTE_GROUP_NAME)

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def build_attribute_value_xml(blank_xml_bytes: bytes, group_id: str, label: str) -> bytes:
    """Build a UTF-8 XML payload for creating one value of the packaging attribute group."""
    root = ET.fromstring(blank_xml_bytes)
    value = root.find("./product_option_value")
    if value is None:
        raise ValueError("Blank schema XML does not contain ./product_option_value")

    _remove_child(value, "id")
    set_element_text(value, "id_attribute_group", str(group_id))
    set_multilang_text(value, "name", label)

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def build_combination_xml(
    blank_xml_bytes: bytes,
    product_id: str,
    reference: str,
    price_impact: str,
    weight_impact: str,
    default_on: bool,
    value_id: str,
) -> bytes:
    """Build a UTF-8 XML payload for creating a combination with one attribute value."""
    root = ET.fromstring(blank_xml_bytes)
    combination = root.find("./combination")
    if combination is None:
        raise ValueError("Blank schema XML does not contain ./combination")

    _remove_child(combination, "id")
    _remove_child(combination, "associations")
    set_element_text(combination, "id_product", str(product_id))
    set_element_text(combination, "reference", reference)
    set_element_text(combination, "price", price_impact)
    set_element_text(combination, "weight", weight_impact)
    set_element_text(combination, "minimal_quantity", "1")
    set_element_text(combination, "default_on", "1" if default_on else "0")

    associations = ET.SubElement(combination, "associations")
    values_el = ET.SubElement(associations, "product_option_values")
    value_el = ET.SubElement(values_el, "product_option_value")
    ET.SubElement(value_el, "id").text = str(value_id)

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def update_combination_xml(
    existing_xml_bytes: bytes,
    price_impact: str,
    weight_impact: str,
    default_on: bool,
) -> bytes:
    """Update only importer-managed fields on an existing combination XML payload."""
    root = ET.fromstring(existing_xml_bytes)
    combination = root.find("./combination")
    if combination is None:
        raise ValueError("Existing combination XML does not contain ./combination")

    set_element_text(combination, "price", price_impact)
    set_element_text(combination, "weight", weight_impact)
    set_element_text(combination, "default_on", "1" if default_on else "0")

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _ensure_attribute_group(session: requests.Session, base_url: str, timeout: int) -> str:
    """Return the id of the packaging attribute group, creating it when missing."""
    resp = session.get(f"{base_url}/api/product_options?display=full", timeout=timeout)
    raise_for_status_with_body(resp)
    existing = parse_ids_by_field(resp.content, "product_options", "product_option", "name")
    if ATTRIBUTE_GROUP_NAME in existing:
        return existing[ATTRIBUTE_GROUP_NAME]

    blank_resp = session.get(f"{base_url}/api/product_options?schema=blank", timeout=timeout)
    raise_for_status_with_body(blank_resp)
    payload = build_attribute_group_xml(blank_resp.content)
    post_resp = session.post(f"{base_url}/api/product_options", data=payload, headers=XML_HEADERS, timeout=timeout)
    raise_for_status_with_body(post_resp)
    group_id = (ET.fromstring(post_resp.content).findtext("./product_option/id") or "").strip()
    if not group_id:
        raise ValueError("Missing ./product_option/id in POST response")
    return group_id


def _ensure_attribute_values(
    session: requests.Session,
    base_url: str,
    group_id: str,
    labels: list[str],
    timeout: int,
) -> dict[str, str]:
    """Return {label: value id} for the group, creating missing values in list order."""
    url = f"{base_url}/api/product_option_values?filter[id_attribute_group]={group_id}&display=full"
    resp = session.get(url, timeout=timeout)
    raise_for_status_with_body(resp)
    value_ids = parse_ids_by_field(resp.content, "product_option_values", "product_option_value", "name")

    missing = [label for label in labels if label not in value_ids]
    if not missing:
        return value_ids

    blank_resp = session.get(f"{base_url}/api/product_option_values?schema=blank", timeout=timeout)
    raise_for_status_with_body(blank_resp)
    for label in missing:
        payload = build_attribute_value_xml(blank_resp.content, group_id, label)
        post_resp = session.post(
            f"{base_url}/api/product_option_values",
            data=payload,
            headers=XML_HEADERS,
            timeout=timeout,
        )
        raise_for_status_with_body(post_resp)
        value_id = (ET.fromstring(post_resp.content).findtext("./product_option_value/id") or "").strip()
        if not value_id:
            raise ValueError(f"Missing ./product_option_value/id in POST response for {label}")
        value_ids[label] = value_id
    return value_ids


def _update_combination_stock(
    session: requests.Session,
    base_url: str,
    product_id: str,
    combination_id: str,
    quantity: int,
    timeout: int,
) -> None:
    """Fetch and update the stock_available record for a combination."""
    url = (
        f"{base_url}/api/stock_availables?filter[id_product]={product_id}"
        f"&filter[id_product_attribute]={combination_id}&display=full"
    )
    resp = session.get(url, timeout=timeout)
    raise_for_status_with_body(resp)

    root = ET.fromstring(resp.content)
    stock_el = root.find("./stock_availables/stock_available")
    if stock_el is None:
        stock_el = root.find("./stock_available")
    if stock_el is None:
        raise ValueError(f"No stock_available found for combination id={combination_id}")

    stock_id = (stock_el.findtext("id") or "").strip()
    if not stock_id:
        raise ValueError(f"Missing stock_available id for combination id={combination_id}")

    set_element_text(stock_el, "quantity", str(quantity))
    payload_root = ET.Element("prestashop")
    payload_root.append(stock_el)
    payload = ET.tostring(payload_root, encoding="utf-8", xml_declaration=True)

    put_resp = session.put(
        f"{base_url}/api/stock_availables/{stock_id}",
        data=payload,
        headers=XML_HEADERS,
        timeout=timeout,
    )
    raise_for_status_with_body(put_resp)


def _collect_labels() -> list[str]:
    """Return every variant label once, in the order of the VARIANTS data."""
    labels: list[str] = []
    for ref in sorted(VARIANTS):
        for label, _, _ in VARIANTS[ref]:
            if label not in labels:
                labels.append(label)
    return labels


def import_variants(
    session: requests.Session,
    shop_url: str,
    products: list[dict[str, Any]],
    stock_seed: int = DEFAULT_STOCK_SEED,
    timeout: int = 30,
) -> dict[str, int | float]:
    """Create or update product variants and their separate stock idempotently."""
    started_at = time.monotonic()
    base_url = shop_url.rstrip("/")

    existing_resp = session.get(f"{base_url}/api/products?display=[id,reference]", timeout=timeout)
    raise_for_status_with_body(existing_resp)
    existing_products = parse_existing_products(existing_resp.content)

    group_id = _ensure_attribute_group(session, base_url, timeout)
    value_ids = _ensure_attribute_values(session, base_url, group_id, _collect_labels(), timeout)

    blank_resp = session.get(f"{base_url}/api/combinations?schema=blank", timeout=timeout)
    raise_for_status_with_body(blank_resp)
    blank_xml = blank_resp.content

    valid_id_products = [p for p in products if isinstance(p, dict) and p.get("id") is not None]
    products_by_ref = {product_reference(p): p for p in valid_id_products}
    stock_quantities = compute_variant_stock(valid_id_products, stock_seed)

    created = 0
    updated = 0
    rejected = 0

    for ref in sorted(VARIANTS):
        try:
            product = products_by_ref.get(ref)
            if product is None:
                raise ValueError(f"Product {ref} not found in products file, run import_products.py first")
            if product.get("weight_kg") is None:
                raise ValueError(f"Missing weight_kg for {ref}, run import_products.py first")
            product_id = existing_products.get(ref)
            if product_id is None:
                raise ValueError(f"Product {ref} not found in the shop, run import_products.py first")

            list_resp = session.get(
                f"{base_url}/api/combinations?filter[id_product]={product_id}&display=full",
                timeout=timeout,
            )
            raise_for_status_with_body(list_resp)
            existing_combinations = parse_ids_by_field(list_resp.content, "combinations", "combination", "reference")

            for index, (label, pieces, _) in enumerate(VARIANTS[ref]):
                reference = combination_reference(ref, pieces)
                price_impact = compute_price_impact(product["price_gross"], int(product["vat_rate"]), pieces)
                weight_impact = compute_weight_impact(product["weight_kg"], pieces)
                default_on = index == 0
                combination_id = existing_combinations.get(reference)

                if combination_id is not None:
                    get_resp = session.get(f"{base_url}/api/combinations/{combination_id}", timeout=timeout)
                    raise_for_status_with_body(get_resp)
                    payload = update_combination_xml(get_resp.content, price_impact, weight_impact, default_on)
                    put_resp = session.put(
                        f"{base_url}/api/combinations/{combination_id}",
                        data=payload,
                        headers=XML_HEADERS,
                        timeout=timeout,
                    )
                    raise_for_status_with_body(put_resp)
                    updated += 1
                else:
                    payload = build_combination_xml(
                        blank_xml,
                        product_id,
                        reference,
                        price_impact,
                        weight_impact,
                        default_on,
                        value_ids[label],
                    )
                    post_resp = session.post(
                        f"{base_url}/api/combinations",
                        data=payload,
                        headers=XML_HEADERS,
                        timeout=timeout,
                    )
                    raise_for_status_with_body(post_resp)
                    combination_id = (ET.fromstring(post_resp.content).findtext("./combination/id") or "").strip()
                    if not combination_id:
                        raise ValueError(f"Missing ./combination/id in POST response for {reference}")
                    created += 1

                _update_combination_stock(
                    session,
                    base_url,
                    product_id,
                    combination_id,
                    stock_quantities[reference],
                    timeout,
                )
        except (requests.RequestException, OSError, ET.ParseError, ValueError, TypeError, KeyError) as exc:
            logger.error("Rejected variants of %s: %s", ref, exc)
            rejected += 1

    elapsed_seconds = round(time.monotonic() - started_at, 2)
    logger.info(
        "Variants report: created=%d, updated=%d, rejected=%d, elapsed=%.2fs",
        created,
        updated,
        rejected,
        elapsed_seconds,
    )
    return {
        "created": created,
        "updated": updated,
        "rejected": rejected,
        "elapsed_seconds": elapsed_seconds,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for importing product variants into PrestaShop."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(description="Import product variants into PrestaShop via Webservice API.")
    parser.add_argument(
        "--products",
        type=Path,
        default=DEFAULT_PRODUCTS_PATH,
        help="Path to products.json file.",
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
        with create_ws_session(ws_key, verify_ssl=verify_ssl, shop_url=shop_url) as session:
            report = import_variants(session, shop_url, products, stock_seed=args.stock_seed)
    except (requests.RequestException, OSError, ET.ParseError, ValueError, TypeError, KeyError) as exc:
        logger.error("Variant import failed: %s", exc)
        return 1

    return 1 if report["rejected"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
