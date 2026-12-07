"""Unit tests for PrestaShop Webservice promotion importer."""

from __future__ import annotations

import json
import logging
import xml.etree.ElementTree as ET
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest
import requests

import import_promotions
from import_products import DEFAULT_PRODUCTS_PATH, compute_net_price
from import_promotions import (
    PROMOTION_SCOPE,
    build_specific_price_xml,
    compute_reduction,
    main,
    select_promotions,
)

SAMPLE_PRODUCTS: list[dict[str, Any]] = [
    {"id": 311, "price_gross": 7.99, "old_price_gross": 8.99, "vat_rate": 5},
    {"id": 405, "price_gross": 12.49, "old_price_gross": None, "vat_rate": 5},
    {"id": 500, "price_gross": 49.90, "old_price_gross": 59.90, "vat_rate": 23},
    {"id": 600, "price_gross": 9.99, "old_price_gross": 9.99, "vat_rate": 8},
    {"id": 700, "price_gross": 15.00, "old_price_gross": 19.99, "vat_rate": 8},
]


class FakeResponse:
    """Minimal mock of requests.Response."""

    def __init__(self, content: bytes, status_code: int = 200) -> None:
        self.content = content
        self.status_code = status_code

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakePromotionShopSession:
    """In-memory mock of PrestaShop products and specific_prices API."""

    def __init__(self) -> None:
        self.auth: tuple[str, str] | None = None
        self.verify: bool | str = True
        self.calls: list[dict[str, Any]] = []
        self._next_id = 200
        self._products = {"100": "DK-311", "102": "DK-500", "1": "demo_1"}
        self._specific_prices: dict[str, dict[str, str]] = {
            "1": dict(PROMOTION_SCOPE, id="1", id_product="1"),
            "2": dict(PROMOTION_SCOPE, id="2", id_product="100", id_customer="5"),
        }

    def __enter__(self) -> FakePromotionShopSession:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def get(self, url: str, timeout: int = 30) -> FakeResponse:
        self.calls.append({"method": "GET", "url": url, "headers": {}, "data": None, "timeout": timeout})
        if url.endswith("/api/products?display=[id,reference]"):
            return FakeResponse(self._render_products_xml())
        if url.endswith("/api/specific_prices?display=full"):
            return FakeResponse(self._render_specific_prices_xml())
        raise AssertionError(f"Unexpected GET URL: {url}")

    def post(
        self,
        url: str,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> FakeResponse:
        self.calls.append({"method": "POST", "url": url, "headers": headers or {}, "data": data, "timeout": timeout})
        assert url.endswith("/api/specific_prices")
        assert data is not None
        node = ET.fromstring(data).find("./specific_price")
        assert node is not None
        assert node.find("id") is None

        new_id = str(self._next_id)
        self._next_id += 1
        self._specific_prices[new_id] = {child.tag: child.text or "" for child in node} | {"id": new_id}
        resp_xml = (
            f"<?xml version='1.0' encoding='utf-8'?>"
            f"<prestashop><specific_price><id>{new_id}</id></specific_price></prestashop>"
        )
        return FakeResponse(resp_xml.encode("utf-8"), status_code=201)

    def put(
        self,
        url: str,
        data: bytes,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> FakeResponse:
        self.calls.append({"method": "PUT", "url": url, "headers": headers or {}, "data": data, "timeout": timeout})
        node = ET.fromstring(data).find("./specific_price")
        assert node is not None
        specific_price_id = (node.findtext("id") or "").strip()
        assert url.endswith(f"/api/specific_prices/{specific_price_id}")
        self._specific_prices[specific_price_id] = {child.tag: child.text or "" for child in node}
        return FakeResponse(data, status_code=200)

    def _render_products_xml(self) -> bytes:
        root = ET.Element("prestashop")
        products_el = ET.SubElement(root, "products")
        for prod_id, ref in self._products.items():
            item = ET.SubElement(products_el, "product")
            ET.SubElement(item, "id").text = prod_id
            ET.SubElement(item, "reference").text = ref
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    def _render_specific_prices_xml(self) -> bytes:
        root = ET.Element("prestashop")
        rows_el = ET.SubElement(root, "specific_prices")
        for row in self._specific_prices.values():
            item = ET.SubElement(rows_el, "specific_price")
            for tag, value in row.items():
                ET.SubElement(item, tag).text = value
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def test_select_promotions_filters_and_sorts(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        selected = select_promotions(SAMPLE_PRODUCTS)
    assert [f"DK-{p['id']}" for p in selected] == ["DK-311", "DK-500", "DK-700"]
    assert "DK-600" in caplog.text


def test_build_specific_price_xml_sets_fixed_price_and_amount() -> None:
    product = SAMPLE_PRODUCTS[0]

    created = ET.fromstring(build_specific_price_xml(product, "100")).find("./specific_price")
    assert created is not None
    assert created.find("id") is None
    assert created.findtext("id_product") == "100"
    assert created.findtext("price") == compute_net_price(8.99, 5)
    assert created.findtext("reduction") == "1.000000"
    assert created.findtext("reduction_type") == "amount"
    assert created.findtext("reduction_tax") == "1"
    for tag, value in PROMOTION_SCOPE.items():
        assert created.findtext(tag) == value

    updated = ET.fromstring(build_specific_price_xml(product, "100", "7")).find("./specific_price")
    assert updated is not None
    assert updated.findtext("id") == "7"


def test_promotion_prices_round_trip_for_all_scraped_promotions() -> None:
    products = (
        json.loads(DEFAULT_PRODUCTS_PATH.read_text(encoding="utf-8"))
        if DEFAULT_PRODUCTS_PATH.is_file()
        else SAMPLE_PRODUCTS
    )
    promotions = select_promotions(products)
    assert len(promotions) > 0
    cent = Decimal("0.01")
    for product in promotions:
        old = Decimal(str(product["old_price_gross"])).quantize(cent)
        new = Decimal(str(product["price_gross"])).quantize(cent)
        vat_rate = int(product["vat_rate"])
        net = Decimal(compute_net_price(old, vat_rate))
        reduction = Decimal(compute_reduction(product))
        gross = net * (Decimal("1") + Decimal(vat_rate) / Decimal("100"))
        assert old > new, f"DK-{product['id']}"
        assert gross.quantize(cent, rounding=ROUND_HALF_UP) == old, f"DK-{product['id']}"
        assert (gross - reduction).quantize(cent, rounding=ROUND_HALF_UP) == new, f"DK-{product['id']}"


def test_committed_products_have_at_least_20_promotions() -> None:
    if not DEFAULT_PRODUCTS_PATH.is_file():
        pytest.skip("products.json is not available")
    products = json.loads(DEFAULT_PRODUCTS_PATH.read_text(encoding="utf-8"))
    assert len(select_promotions(products)) >= 20


def test_end_to_end_create_then_update_without_duplicates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    products_file = tmp_path / "products.json"
    products_file.write_text(json.dumps(SAMPLE_PRODUCTS[:3]), encoding="utf-8")

    session = FakePromotionShopSession()
    monkeypatch.setenv("PS_WS_KEY", "F" * 32)
    monkeypatch.setattr(import_promotions.requests, "Session", lambda: session)

    cli_args = ["--products", str(products_file), "--shop-url", "https://localhost"]
    assert main(cli_args) == 0
    posts = [c for c in session.calls if c["method"] == "POST"]
    puts = [c for c in session.calls if c["method"] == "PUT"]
    assert len(posts) == 2
    assert len(puts) == 0

    session.calls.clear()
    with caplog.at_level(logging.INFO):
        assert main(cli_args) == 0
    posts = [c for c in session.calls if c["method"] == "POST"]
    puts = [c for c in session.calls if c["method"] == "PUT"]
    assert len(posts) == 0
    assert len(puts) == 2
    assert not [c for c in puts if c["url"].endswith(("/api/specific_prices/1", "/api/specific_prices/2"))]
    assert "created=0, updated=2, rejected=0" in caplog.text


def test_missing_shop_product_is_rejected_and_returns_one(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    products_file = tmp_path / "products.json"
    products_file.write_text(json.dumps([SAMPLE_PRODUCTS[0], SAMPLE_PRODUCTS[4]]), encoding="utf-8")

    session = FakePromotionShopSession()
    monkeypatch.setenv("PS_WS_KEY", "G" * 32)
    monkeypatch.setattr(import_promotions.requests, "Session", lambda: session)

    with caplog.at_level(logging.ERROR):
        exit_code = main(["--products", str(products_file), "--shop-url", "https://localhost"])
    assert exit_code == 1
    assert "DK-700" in caplog.text
    posts = [c for c in session.calls if c["method"] == "POST"]
    assert len(posts) == 1
