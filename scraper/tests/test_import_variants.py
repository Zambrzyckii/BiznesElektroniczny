"""Unit tests for PrestaShop Webservice product variants importer."""

from __future__ import annotations

import json
import logging
import xml.etree.ElementTree as ET
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest
import requests

import import_variants
import webservice_client
from import_products import (
    DEFAULT_PRODUCTS_PATH,
    compute_stock_quantities,
    format_weight,
    product_reference,
)
from import_variants import (
    ATTRIBUTE_GROUP_NAME,
    VARIANTS,
    build_attribute_group_xml,
    build_attribute_value_xml,
    build_combination_xml,
    combination_reference,
    compute_price_impact,
    compute_variant_stock,
    compute_weight_impact,
    main,
    parse_ids_by_field,
    update_combination_xml,
)

BLANK_GROUP_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<prestashop xmlns:xlink="http://www.w3.org/1999/xlink">
  <product_option>
    <id/>
    <is_color_group/>
    <group_type/>
    <position/>
    <name><language id="1"/><language id="2"/></name>
    <public_name><language id="1"/><language id="2"/></public_name>
    <associations>
      <product_option_values>
        <product_option_value><id/></product_option_value>
      </product_option_values>
    </associations>
  </product_option>
</prestashop>
"""

BLANK_VALUE_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<prestashop xmlns:xlink="http://www.w3.org/1999/xlink">
  <product_option_value>
    <id/>
    <id_attribute_group/>
    <color/>
    <position/>
    <name><language id="1"/><language id="2"/></name>
  </product_option_value>
</prestashop>
"""

BLANK_COMBINATION_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<prestashop xmlns:xlink="http://www.w3.org/1999/xlink">
  <combination>
    <id/>
    <id_product/>
    <reference/>
    <price/>
    <weight/>
    <minimal_quantity/>
    <default_on/>
    <associations>
      <product_option_values>
        <product_option_value><id/></product_option_value>
      </product_option_values>
      <images>
        <image><id/></image>
      </images>
    </associations>
  </combination>
</prestashop>
"""

run_import_variants = import_variants.import_variants
VALUE_IDS_PATH = "./associations/product_option_values/product_option_value/id"

PRODUCTS_FILE_DATA = json.loads(DEFAULT_PRODUCTS_PATH.read_text(encoding="utf-8"))
PRODUCTS = [p for p in PRODUCTS_FILE_DATA if isinstance(p, dict) and p.get("id") is not None]
PRODUCTS_BY_REF = {product_reference(p): p for p in PRODUCTS}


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


def _xml_response(root: ET.Element, status_code: int = 200) -> FakeResponse:
    return FakeResponse(ET.tostring(root, encoding="utf-8", xml_declaration=True), status_code=status_code)


def _created_response(tag: str, new_id: str) -> FakeResponse:
    xml = f"<?xml version='1.0' encoding='utf-8'?><prestashop><{tag}><id>{new_id}</id></{tag}></prestashop>"
    return FakeResponse(xml.encode("utf-8"), status_code=201)


class FakeVariantShopSession:
    """In-memory mock of PrestaShop products, attribute groups, combinations and stock_availables API."""

    def __init__(self, shop_refs: list[str]) -> None:
        self.auth: tuple[str, str] | None = None
        self.verify: bool | str = True
        self.calls: list[dict[str, Any]] = []
        self._next_id = 500
        self._product_ids = {ref: str(200 + index) for index, ref in enumerate(shop_refs)}
        self._groups: dict[str, str] = {}
        self._values: dict[str, str] = {}
        self._combinations: dict[str, bytes] = {}
        self._stocks: dict[str, dict[str, str]] = {}

    def __enter__(self) -> FakeVariantShopSession:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def _new_id(self) -> str:
        new_id = str(self._next_id)
        self._next_id += 1
        return new_id

    def calls_of(self, method: str, fragment: str) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["method"] == method and fragment in c["url"]]

    def combination_ref(self, combination_id: str) -> str:
        comb_el = ET.fromstring(self._combinations[combination_id]).find("./combination")
        assert comb_el is not None
        return (comb_el.findtext("reference") or "").strip()

    def get(self, url: str, timeout: int = 30) -> FakeResponse:
        self.calls.append({"method": "GET", "url": url, "headers": {}, "data": None, "timeout": timeout})
        if url.endswith("/api/products?display=[id,reference]"):
            return _xml_response(self._render_products())
        if url.endswith("/api/product_options?display=full"):
            return _xml_response(self._render_named("product_options", "product_option", self._groups))
        if url.endswith("/api/product_options?schema=blank"):
            return FakeResponse(BLANK_GROUP_XML)
        if "/api/product_option_values?filter[id_attribute_group]=" in url:
            assert url.endswith("&display=full")
            return _xml_response(self._render_named("product_option_values", "product_option_value", self._values))
        if url.endswith("/api/product_option_values?schema=blank"):
            return FakeResponse(BLANK_VALUE_XML)
        if url.endswith("/api/combinations?schema=blank"):
            return FakeResponse(BLANK_COMBINATION_XML)
        if "/api/combinations?filter[id_product]=" in url:
            product_id = url.split("filter[id_product]=", 1)[1].split("&", 1)[0]
            return _xml_response(self._render_combinations(product_id))
        if "/api/combinations/" in url:
            combination_id = url.rsplit("/", 1)[-1]
            return FakeResponse(self._combinations[combination_id])
        if "/api/stock_availables?filter[id_product]=" in url:
            product_id = url.split("filter[id_product]=", 1)[1].split("&", 1)[0]
            combination_id = url.split("filter[id_product_attribute]=", 1)[1].split("&", 1)[0]
            assert combination_id != "0"
            stock = self._stocks[combination_id]
            assert stock["id_product"] == product_id
            xml = (
                "<?xml version='1.0' encoding='utf-8'?>"
                "<prestashop><stock_availables><stock_available>"
                f"<id>{stock['id']}</id>"
                f"<id_product>{stock['id_product']}</id_product>"
                f"<id_product_attribute>{combination_id}</id_product_attribute>"
                f"<quantity>{stock['quantity']}</quantity>"
                "</stock_available></stock_availables></prestashop>"
            )
            return FakeResponse(xml.encode("utf-8"))
        raise AssertionError(f"Unexpected GET URL: {url}")

    def post(
        self,
        url: str,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> FakeResponse:
        self.calls.append({"method": "POST", "url": url, "headers": headers or {}, "data": data, "timeout": timeout})
        assert data is not None
        root = ET.fromstring(data)
        if url.endswith("/api/product_options"):
            group_el = root.find("./product_option")
            assert group_el is not None
            assert group_el.find("id") is None
            assert group_el.find("associations") is None
            assert group_el.findtext("group_type") == "radio"
            assert group_el.findtext("is_color_group") == "0"
            name = (group_el.findtext("./name/language") or "").strip()
            assert name == ATTRIBUTE_GROUP_NAME
            assert (group_el.findtext("./public_name/language") or "").strip() == name
            new_id = self._new_id()
            self._groups[new_id] = name
            return _created_response("product_option", new_id)
        if url.endswith("/api/product_option_values"):
            value_el = root.find("./product_option_value")
            assert value_el is not None
            assert value_el.find("id") is None
            assert value_el.findtext("id_attribute_group") in self._groups
            label = (value_el.findtext("./name/language") or "").strip()
            assert label
            new_id = self._new_id()
            self._values[new_id] = label
            return _created_response("product_option_value", new_id)
        if url.endswith("/api/combinations"):
            comb_el = root.find("./combination")
            assert comb_el is not None
            assert comb_el.find("id") is None
            product_id = (comb_el.findtext("id_product") or "").strip()
            assert product_id in self._product_ids.values()
            reference = (comb_el.findtext("reference") or "").strip()
            assert reference.startswith("DK-")
            assert comb_el.findtext("minimal_quantity") == "1"
            assert comb_el.findtext("default_on") == ("1" if reference.endswith("-1") else "0")
            assert comb_el.findtext("price")
            assert comb_el.findtext("weight")
            value_ids = [el.text for el in comb_el.findall(VALUE_IDS_PATH)]
            assert len(value_ids) == 1
            assert value_ids[0] in self._values
            assert comb_el.find("./associations/images") is None
            new_id = self._new_id()
            ET.SubElement(comb_el, "id").text = new_id
            self._combinations[new_id] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            stock_id = self._new_id()
            self._stocks[new_id] = {"id": stock_id, "id_product": product_id, "quantity": "0"}
            return _created_response("combination", new_id)
        raise AssertionError(f"Unexpected POST URL: {url}")

    def put(
        self,
        url: str,
        data: bytes,
        headers: dict[str, str] | None = None,
        timeout: int = 30,
    ) -> FakeResponse:
        self.calls.append({"method": "PUT", "url": url, "headers": headers or {}, "data": data, "timeout": timeout})
        root = ET.fromstring(data)
        if "/api/combinations/" in url:
            comb_el = root.find("./combination")
            assert comb_el is not None
            combination_id = (comb_el.findtext("id") or "").strip()
            assert url.endswith(f"/api/combinations/{combination_id}")
            assert combination_id in self._combinations
            stored_el = ET.fromstring(self._combinations[combination_id]).find("./combination")
            assert stored_el is not None
            assert comb_el.findtext("default_on") == stored_el.findtext("default_on")
            self._combinations[combination_id] = data
            return FakeResponse(data)
        if "/api/stock_availables/" in url:
            stock_el = root.find("./stock_available")
            assert stock_el is not None
            stock_id = (stock_el.findtext("id") or "").strip()
            assert url.endswith(f"/api/stock_availables/{stock_id}")
            combination_id = (stock_el.findtext("id_product_attribute") or "").strip()
            assert self._stocks[combination_id]["id"] == stock_id
            self._stocks[combination_id]["quantity"] = (stock_el.findtext("quantity") or "").strip()
            return FakeResponse(data)
        raise AssertionError(f"Unexpected PUT URL: {url}")

    def _render_products(self) -> ET.Element:
        root = ET.Element("prestashop")
        products_el = ET.SubElement(root, "products")
        for ref, product_id in self._product_ids.items():
            item = ET.SubElement(products_el, "product")
            ET.SubElement(item, "id").text = product_id
            ET.SubElement(item, "reference").text = ref
        return root

    @staticmethod
    def _render_named(plural: str, singular: str, names: dict[str, str]) -> ET.Element:
        root = ET.Element("prestashop")
        list_el = ET.SubElement(root, plural)
        for item_id, name in names.items():
            item = ET.SubElement(list_el, singular)
            ET.SubElement(item, "id").text = item_id
            ET.SubElement(ET.SubElement(item, "name"), "language", id="1").text = name
        return root

    def _render_combinations(self, product_id: str) -> ET.Element:
        root = ET.Element("prestashop")
        list_el = ET.SubElement(root, "combinations")
        for combination_id, xml_bytes in self._combinations.items():
            comb_el = ET.fromstring(xml_bytes).find("./combination")
            assert comb_el is not None
            if comb_el.findtext("id_product") == product_id:
                list_el.append(comb_el)
        return root


def _stock_by_ref(session: FakeVariantShopSession) -> dict[str, int]:
    return {session.combination_ref(cid): int(session._stocks[cid]["quantity"]) for cid in session._combinations}


def test_variants_data_covers_five_products_in_products_file() -> None:
    assert len(VARIANTS) >= 5
    for ref, variants in VARIANTS.items():
        assert len(variants) >= 2
        assert variants[0][1] == 1
        pieces = [entry[1] for entry in variants]
        assert len(set(pieces)) == len(pieces)
        product = PRODUCTS_BY_REF[ref]
        assert product["available"] is True
        assert product["weight_kg"] is not None


def test_single_piece_impacts_are_zero() -> None:
    assert compute_price_impact(12.99, 5, 1) == "0.000000"
    assert compute_weight_impact(0.2, 1) == "0.000000"


def test_pack_prices_add_up_to_gross_times_pieces() -> None:
    for ref, variants in VARIANTS.items():
        product = PRODUCTS_BY_REF[ref]
        vat_rate = int(product["vat_rate"])
        base_net = Decimal(import_variants.compute_net_price(product["price_gross"], vat_rate))
        for _, pieces, _ in variants:
            impact = Decimal(compute_price_impact(product["price_gross"], vat_rate, pieces))
            gross = ((base_net + impact) * (1 + Decimal(vat_rate) / 100)).quantize(Decimal("0.01"), ROUND_HALF_UP)
            assert gross == (Decimal(str(product["price_gross"])) * pieces).quantize(Decimal("0.01"))


def test_carton_weighs_25_kg_and_costs_expected_price_impact() -> None:
    weight_impact = compute_weight_impact(0.2, 125)
    assert Decimal(format_weight(0.2)) + Decimal(weight_impact) == Decimal("25")
    assert compute_price_impact(12.99, 5, 125) == "1534.057142"


def test_combination_reference_joins_product_reference_and_pieces() -> None:
    assert combination_reference("DK-303", 125) == "DK-303-125"


def test_variant_stock_is_deterministic_bounded_and_split_from_product_stock() -> None:
    stock = compute_variant_stock(PRODUCTS)
    assert compute_variant_stock(list(reversed(PRODUCTS))) == stock
    assert all(0 <= quantity <= 10 for quantity in stock.values())

    product_stock = compute_stock_quantities(PRODUCTS)
    for ref, variants in VARIANTS.items():
        quantities = [stock[combination_reference(ref, pieces)] for _, pieces, _ in variants]
        assert sum(quantities) == max(product_stock[ref], sum(minimum for _, _, minimum in variants))
        for (_, _, minimum), quantity in zip(variants, quantities):
            assert quantity >= minimum
    assert stock["DK-303-125"] >= 3


def test_parse_ids_by_field_reads_multilang_names_and_ignores_nested_ids() -> None:
    xml = b"""<prestashop><product_option_values>
      <product_option_value><id>7</id><name><language id="1">1 szt.</language></name></product_option_value>
      <product_option_value><id>8</id><name><language id="1">6 szt.</language></name></product_option_value>
    </product_option_values></prestashop>"""
    assert parse_ids_by_field(xml, "product_option_values", "product_option_value", "name") == {
        "1 szt.": "7",
        "6 szt.": "8",
    }

    combinations_xml = b"""<prestashop><combinations>
      <combination>
        <id>31</id><reference>DK-36-12</reference>
        <associations><product_option_values><product_option_value><id>7</id></product_option_value>
        </product_option_values></associations>
      </combination>
    </combinations></prestashop>"""
    assert parse_ids_by_field(combinations_xml, "combinations", "combination", "reference") == {"DK-36-12": "31"}


def test_build_attribute_group_xml_sets_fields_and_drops_id_and_associations() -> None:
    group = ET.fromstring(build_attribute_group_xml(BLANK_GROUP_XML)).find("./product_option")
    assert group is not None
    assert group.find("id") is None
    assert group.find("associations") is None
    assert group.findtext("group_type") == "radio"
    assert group.findtext("is_color_group") == "0"
    assert [el.text for el in group.findall("./name/language")] == [ATTRIBUTE_GROUP_NAME] * 2
    assert [el.text for el in group.findall("./public_name/language")] == [ATTRIBUTE_GROUP_NAME] * 2


def test_build_attribute_value_xml_sets_group_and_name() -> None:
    value = ET.fromstring(build_attribute_value_xml(BLANK_VALUE_XML, "55", "12 szt.")).find("./product_option_value")
    assert value is not None
    assert value.find("id") is None
    assert value.findtext("id_attribute_group") == "55"
    assert [el.text for el in value.findall("./name/language")] == ["12 szt."] * 2


def test_build_combination_xml_sets_fields_with_single_value_and_no_images() -> None:
    payload = build_combination_xml(BLANK_COMBINATION_XML, "200", "DK-36-12", "1.234567", "0.385000", False, "9")
    combination = ET.fromstring(payload).find("./combination")
    assert combination is not None
    assert combination.find("id") is None
    assert combination.findtext("id_product") == "200"
    assert combination.findtext("reference") == "DK-36-12"
    assert combination.findtext("price") == "1.234567"
    assert combination.findtext("weight") == "0.385000"
    assert combination.findtext("minimal_quantity") == "1"
    assert combination.findtext("default_on") == "0"
    assert [el.text for el in combination.findall(VALUE_IDS_PATH)] == ["9"]
    assert combination.find("./associations/images") is None

    default = build_combination_xml(BLANK_COMBINATION_XML, "200", "DK-36-1", "0.000000", "0.000000", True, "8")
    default_el = ET.fromstring(default).find("./combination")
    assert default_el is not None
    assert default_el.findtext("default_on") == "1"


def test_update_combination_xml_changes_only_managed_fields() -> None:
    existing = b"""<prestashop><combination>
      <id>31</id><id_product>200</id_product><reference>DK-36-12</reference>
      <price>0</price><weight>0</weight><minimal_quantity>1</minimal_quantity><default_on>1</default_on>
      <ean13>5900000000000</ean13>
      <associations><product_option_values><product_option_value><id>9</id></product_option_value>
      </product_option_values></associations>
    </combination></prestashop>"""
    combination = ET.fromstring(update_combination_xml(existing, "2.000000", "0.100000")).find("./combination")
    assert combination is not None
    assert combination.findtext("id") == "31"
    assert combination.findtext("reference") == "DK-36-12"
    assert combination.findtext("ean13") == "5900000000000"
    assert combination.findtext("price") == "2.000000"
    assert combination.findtext("weight") == "0.100000"
    assert combination.findtext("default_on") == "1"
    assert [el.text for el in combination.findall(VALUE_IDS_PATH)] == ["9"]


def test_import_variants_creates_then_updates_idempotently(caplog: pytest.LogCaptureFixture) -> None:
    session = FakeVariantShopSession(sorted(VARIANTS))
    expected_stock = compute_variant_stock(PRODUCTS)

    with caplog.at_level(logging.INFO):
        first = run_import_variants(session, "https://localhost", PRODUCTS)
    assert (first["created"], first["updated"], first["rejected"]) == (10, 0, 0)
    assert "Variants report: created=10, updated=0, rejected=0" in caplog.text
    assert len(session.calls_of("POST", "/api/product_options")) == 1
    value_posts = session.calls_of("POST", "/api/product_option_values")
    assert len(value_posts) == 6
    first_value = ET.fromstring(value_posts[0]["data"]).findtext("./product_option_value/name/language")
    assert first_value == "1 szt."
    assert len(session.calls_of("POST", "/api/combinations")) == 10
    assert len(session.calls_of("PUT", "/api/stock_availables/")) == 10
    assert _stock_by_ref(session) == expected_stock

    session.calls.clear()
    second = run_import_variants(session, "https://localhost", PRODUCTS)
    assert (second["created"], second["updated"], second["rejected"]) == (0, 10, 0)
    assert [c for c in session.calls if c["method"] == "POST"] == []
    assert len(session.calls_of("PUT", "/api/combinations/")) == 10
    assert len(session.calls_of("PUT", "/api/stock_availables/")) == 10
    assert _stock_by_ref(session) == expected_stock


def test_import_variants_rejects_product_missing_in_shop_and_writes_the_rest(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = FakeVariantShopSession([ref for ref in sorted(VARIANTS) if ref != "DK-303"])

    with caplog.at_level(logging.ERROR):
        report = run_import_variants(session, "https://localhost", PRODUCTS)

    assert (report["created"], report["updated"], report["rejected"]) == (8, 0, 1)
    assert "Rejected variants of DK-303" in caplog.text
    assert "run import_products.py first" in caplog.text
    assert len(session.calls_of("PUT", "/api/stock_availables/")) == 8
    assert not any(ref.startswith("DK-303") for ref in _stock_by_ref(session))


def test_main_returns_1_without_ws_key_and_makes_no_http_calls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    missing_env = tmp_path / "nonexistent.env"
    called = False

    def fail_session() -> Any:
        nonlocal called
        called = True
        return FakeVariantShopSession([])

    monkeypatch.delenv("PS_WS_KEY", raising=False)
    monkeypatch.setattr(
        import_variants,
        "resolve_ws_config",
        lambda shop_url_arg=None: webservice_client.resolve_ws_config(shop_url_arg, env_path=missing_env),
    )
    monkeypatch.setattr(import_variants.requests, "Session", fail_session)

    assert main([]) == 1
    assert not called


def test_main_end_to_end_with_rerun_and_rejected_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeVariantShopSession(sorted(VARIANTS))
    monkeypatch.setenv("PS_WS_KEY", "G" * 32)
    monkeypatch.setattr(import_variants.requests, "Session", lambda: session)
    cli_args = ["--shop-url", "https://localhost", "--stock-seed", "42"]

    assert main(cli_args) == 0
    assert len(session.calls_of("POST", "/api/combinations")) == 10
    assert _stock_by_ref(session) == compute_variant_stock(PRODUCTS, 42)

    session.calls.clear()
    assert main(cli_args) == 0
    assert [c for c in session.calls if c["method"] == "POST"] == []
    assert len(session.calls_of("PUT", "/api/combinations/")) == 10

    empty_shop = FakeVariantShopSession([])
    monkeypatch.setattr(import_variants.requests, "Session", lambda: empty_shop)
    assert main(cli_args) == 1
