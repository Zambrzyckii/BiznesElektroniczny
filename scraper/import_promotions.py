"""Import price promotions (specific prices) into PrestaShop via Webservice API."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from typing import Any

import requests

from import_products import DEFAULT_PRODUCTS_PATH, compute_net_price, parse_existing_products, product_reference
from webservice_client import create_ws_session, raise_for_status_with_body, resolve_ssl_verify, resolve_ws_config

logger = logging.getLogger(__name__)

PROMOTION_SCOPE = {
    "id_shop": "0",
    "id_shop_group": "0",
    "id_cart": "0",
    "id_product_attribute": "0",
    "id_currency": "0",
    "id_country": "0",
    "id_group": "0",
    "id_customer": "0",
    "id_specific_price_rule": "0",
    "from_quantity": "1",
    "from": "0000-00-00 00:00:00",
    "to": "0000-00-00 00:00:00",
}


def select_promotions(products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return products whose old price is above the current price, sorted by reference."""
    selected = []
    for product in products:
        old = product.get("old_price_gross")
        if old is None:
            continue
        if Decimal(str(old)) > Decimal(str(product["price_gross"])):
            selected.append(product)
        else:
            logger.warning("Skipping %s: old price is not above the current price", product_reference(product))
    return sorted(selected, key=product_reference)


def compute_reduction(product: dict[str, Any]) -> str:
    """Return the gross amount reduction (old price minus current price) with 6 decimal places."""
    old = Decimal(str(product["old_price_gross"]))
    new = Decimal(str(product["price_gross"]))
    return f"{old - new:.6f}"


def parse_existing_promotions(xml_bytes: bytes) -> dict[str, str]:
    """Parse /api/specific_prices?display=full XML into {id_product: specific_price_id} for our promotions."""
    root = ET.fromstring(xml_bytes)
    nodes = root.findall("./specific_prices/specific_price") or root.findall("./specific_price")
    existing: dict[str, str] = {}
    for node in nodes:
        if all((node.findtext(tag) or "").strip() == value for tag, value in PROMOTION_SCOPE.items()):
            product_id = (node.findtext("id_product") or "").strip()
            specific_price_id = (node.findtext("id") or "").strip()
            if product_id and specific_price_id:
                existing[product_id] = specific_price_id
    return existing


def build_specific_price_xml(
    product: dict[str, Any],
    product_id: str,
    specific_price_id: str | None = None,
) -> bytes:
    """Build the specific_price XML with the old net price as base and the discount as an amount reduction."""
    root = ET.Element("prestashop")
    node = ET.SubElement(root, "specific_price")
    if specific_price_id is not None:
        ET.SubElement(node, "id").text = specific_price_id
    ET.SubElement(node, "id_product").text = product_id
    for tag, value in PROMOTION_SCOPE.items():
        ET.SubElement(node, tag).text = value
    ET.SubElement(node, "price").text = compute_net_price(product["old_price_gross"], int(product["vat_rate"]))
    ET.SubElement(node, "reduction").text = compute_reduction(product)
    ET.SubElement(node, "reduction_tax").text = "1"
    ET.SubElement(node, "reduction_type").text = "amount"
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def import_promotions(
    session: requests.Session,
    shop_url: str,
    products: list[dict[str, Any]],
    timeout: int = 30,
) -> dict[str, int]:
    """Create or update one promotion per discounted product idempotently."""
    base_url = shop_url.rstrip("/")

    products_resp = session.get(f"{base_url}/api/products?display=[id,reference]", timeout=timeout)
    raise_for_status_with_body(products_resp)
    shop_products = parse_existing_products(products_resp.content)

    promotions_resp = session.get(f"{base_url}/api/specific_prices?display=full", timeout=timeout)
    raise_for_status_with_body(promotions_resp)
    existing_promotions = parse_existing_promotions(promotions_resp.content)

    selected = select_promotions(products)
    headers = {"Content-Type": "application/xml"}
    created = 0
    updated = 0
    rejected = 0

    for product in selected:
        ref = product_reference(product)
        try:
            product_id = shop_products.get(ref)
            if product_id is None:
                raise ValueError(f"{ref} is not in the shop, run import_products.py first")
            specific_price_id = existing_promotions.get(product_id)

            if specific_price_id is not None:
                payload = build_specific_price_xml(product, product_id, specific_price_id)
                resp = session.put(
                    f"{base_url}/api/specific_prices/{specific_price_id}",
                    data=payload,
                    headers=headers,
                    timeout=timeout,
                )
                raise_for_status_with_body(resp)
                updated += 1
            else:
                payload = build_specific_price_xml(product, product_id)
                resp = session.post(
                    f"{base_url}/api/specific_prices",
                    data=payload,
                    headers=headers,
                    timeout=timeout,
                )
                raise_for_status_with_body(resp)
                created += 1
        except (requests.RequestException, ET.ParseError, ValueError, TypeError, KeyError) as exc:
            logger.error("Rejected promotion %s: %s", ref, exc)
            rejected += 1

    logger.info(
        "Promotion report: selected=%d, created=%d, updated=%d, rejected=%d",
        len(selected),
        created,
        updated,
        rejected,
    )
    return {"selected": len(selected), "created": created, "updated": updated, "rejected": rejected}


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for importing product promotions into PrestaShop."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(description="Import product promotions into PrestaShop via Webservice API.")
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
            report = import_promotions(session, shop_url, products)
    except (requests.RequestException, OSError, ET.ParseError, ValueError, TypeError, KeyError) as exc:
        logger.error("Promotion import failed: %s", exc)
        return 1

    return 1 if report["rejected"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
