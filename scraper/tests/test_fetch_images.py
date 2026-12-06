"""Offline unit tests for scraper/fetch_images.py."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
import requests
from PIL import Image

import fetch_images
from fetcher import BlockedByRobots


def _make_jpeg(width: int = 900, height: int = 900) -> bytes:
    img = Image.new("RGB", (width, height), (120, 180, 90))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buf.getvalue()


def _write_manifest(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class _FakeResponse:
    def __init__(self, status_code: int = 200, payload: bytes = b"") -> None:
        self.status_code = status_code
        self._payload = payload

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size: int = 65536):
        if self._payload:
            yield self._payload


class _FakeSession:
    def __init__(self, responses: dict[str, _FakeResponse | Exception]) -> None:
        self._responses = responses
        self.requested_urls: list[str] = []

    def get(self, url: str, **kwargs):
        self.requested_urls.append(url)
        result = self._responses.get(url)
        if isinstance(result, Exception):
            raise result
        if result is None:
            return _FakeResponse(status_code=404)
        return result


class _FakeFetcher:
    def __init__(self, payloads: dict[str, bytes | Exception]) -> None:
        self._payloads = payloads
        self.requested_urls: list[str] = []

    def get_bytes(self, url: str) -> bytes:
        self.requested_urls.append(url)
        result = self._payloads[url]
        if isinstance(result, Exception):
            raise result
        return result


SAMPLE_MANIFEST = {
    "10": [
        {"file": "10-1.jpg", "source_url": "https://dobrakaloria.pl/img/10-1.jpg"},
        {"file": "10-2.jpg", "source_url": "https://dobrakaloria.pl/img/10-2.jpg"},
    ]
}


def test_resolve_archive_urls_precedence(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("IMAGES_ARCHIVE_URL=https://example.com/from-env-file.zip\n", encoding="utf-8")
    monkeypatch.delenv("IMAGES_ARCHIVE_URL", raising=False)

    assert fetch_images.resolve_archive_urls(None, env_path=env_file) == ["https://example.com/from-env-file.zip"]

    monkeypatch.setenv("IMAGES_ARCHIVE_URL", "https://example.com/from-env.zip")
    assert fetch_images.resolve_archive_urls(None, env_path=env_file) == ["https://example.com/from-env.zip"]
    assert fetch_images.resolve_archive_urls("https://example.com/from-cli.zip", env_path=env_file) == [
        "https://example.com/from-cli.zip"
    ]


def test_resolve_archive_urls_defaults_include_fallback(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(f"IMAGES_ARCHIVE_URL={fetch_images.DEFAULT_ARCHIVE_URL}\n", encoding="utf-8")
    monkeypatch.delenv("IMAGES_ARCHIVE_URL", raising=False)

    urls = fetch_images.resolve_archive_urls(None, env_path=env_file)
    assert urls[0] == fetch_images.DEFAULT_ARCHIVE_URL
    assert len(urls) == 2
    assert urls[1].endswith("/etap1/images.zip")


def test_ensure_images_skips_download_when_all_present(tmp_path):
    manifest = _write_manifest(tmp_path / "images.json", SAMPLE_MANIFEST)
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    jpeg = _make_jpeg()
    (images_dir / "10-1.jpg").write_bytes(jpeg)
    (images_dir / "10-2.jpg").write_bytes(jpeg)

    session = _FakeSession({})
    fetcher = _FakeFetcher({})
    report = fetch_images.ensure_images(
        manifest_path=manifest,
        images_dir=images_dir,
        archive_urls=["https://example.com/images.zip"],
        session=session,
        fetcher=fetcher,
    )

    assert report["already_present"] == 2
    assert report["from_archive"] == 0
    assert report["from_source"] == 0
    assert report["missing"] == 0
    assert session.requested_urls == []
    assert fetcher.requested_urls == []


def test_ensure_images_extracts_valid_archive_and_blocks_zip_slip(tmp_path):
    manifest = _write_manifest(tmp_path / "images.json", SAMPLE_MANIFEST)
    images_dir = tmp_path / "images"
    jpeg = _make_jpeg()
    zip_bytes = _make_zip_bytes(
        {
            "10-1.jpg": jpeg,
            "10-2.jpg": jpeg,
            "../evil.jpg": jpeg,
            "sub/nested.jpg": jpeg,
            "extra.jpg": jpeg,
        }
    )

    session = _FakeSession({"https://example.com/images.zip": _FakeResponse(200, zip_bytes)})
    fetcher = _FakeFetcher({})
    report = fetch_images.ensure_images(
        manifest_path=manifest,
        images_dir=images_dir,
        archive_urls=["https://example.com/images.zip"],
        session=session,
        fetcher=fetcher,
    )

    assert report["from_archive"] == 2
    assert report["from_source"] == 0
    assert report["missing"] == 0
    assert (images_dir / "10-1.jpg").is_file()
    assert (images_dir / "10-2.jpg").is_file()
    assert not (tmp_path / "evil.jpg").exists()
    assert not (images_dir / "extra.jpg").exists()
    assert fetcher.requested_urls == []


def test_ensure_images_falls_back_to_source_urls_on_404(tmp_path):
    manifest = _write_manifest(tmp_path / "images.json", SAMPLE_MANIFEST)
    original_manifest_text = manifest.read_text(encoding="utf-8")
    images_dir = tmp_path / "images"
    jpeg = _make_jpeg()

    session = _FakeSession({"https://example.com/missing.zip": _FakeResponse(404)})
    fetcher = _FakeFetcher(
        {
            "https://dobrakaloria.pl/img/10-1.jpg": jpeg,
            "https://dobrakaloria.pl/img/10-2.jpg": jpeg,
        }
    )
    report = fetch_images.ensure_images(
        manifest_path=manifest,
        images_dir=images_dir,
        archive_urls=["https://example.com/missing.zip"],
        session=session,
        fetcher=fetcher,
    )

    assert report["from_archive"] == 0
    assert report["from_source"] == 2
    assert report["missing"] == 0
    assert (images_dir / "10-1.jpg").is_file()
    assert (images_dir / "10-2.jpg").is_file()
    assert manifest.read_text(encoding="utf-8") == original_manifest_text


def test_ensure_images_downloads_only_missing_after_partial_archive(tmp_path):
    manifest = _write_manifest(tmp_path / "images.json", SAMPLE_MANIFEST)
    images_dir = tmp_path / "images"
    jpeg = _make_jpeg()
    partial_zip = _make_zip_bytes({"10-1.jpg": jpeg})

    session = _FakeSession({"https://example.com/partial.zip": _FakeResponse(200, partial_zip)})
    fetcher = _FakeFetcher({"https://dobrakaloria.pl/img/10-2.jpg": jpeg})

    report = fetch_images.ensure_images(
        manifest_path=manifest,
        images_dir=images_dir,
        archive_urls=["https://example.com/partial.zip"],
        session=session,
        fetcher=fetcher,
    )

    assert report["from_archive"] == 1
    assert report["from_source"] == 1
    assert report["missing"] == 0
    assert fetcher.requested_urls == ["https://dobrakaloria.pl/img/10-2.jpg"]


def test_ensure_images_handles_corrupt_zip_and_returns_missing_count_on_source_error(tmp_path):
    manifest = _write_manifest(tmp_path / "images.json", SAMPLE_MANIFEST)
    images_dir = tmp_path / "images"
    jpeg = _make_jpeg()

    session = _FakeSession({"https://example.com/corrupt.zip": _FakeResponse(200, b"not a zip")})
    fetcher = _FakeFetcher(
        {
            "https://dobrakaloria.pl/img/10-1.jpg": jpeg,
            "https://dobrakaloria.pl/img/10-2.jpg": RuntimeError(
                "Nie udało się pobrać https://dobrakaloria.pl/img/10-2.jpg"
            ),
        }
    )

    report = fetch_images.ensure_images(
        manifest_path=manifest,
        images_dir=images_dir,
        archive_urls=["https://example.com/corrupt.zip"],
        session=session,
        fetcher=fetcher,
    )

    assert report["from_archive"] == 0
    assert report["from_source"] == 1
    assert report["missing"] == 1


def test_main_returns_nonzero_when_images_missing(tmp_path, monkeypatch):
    manifest = _write_manifest(tmp_path / "images.json", SAMPLE_MANIFEST)
    images_dir = tmp_path / "images"

    monkeypatch.setattr(
        fetch_images,
        "ensure_images",
        lambda **kwargs: {"missing": 1},
    )
    assert fetch_images.main(["--manifest", str(manifest), "--images-dir", str(images_dir)]) == 1


def test_load_image_manifest_rejects_unsafe_filename(tmp_path):
    manifest = _write_manifest(
        tmp_path / "images.json",
        {"10": [{"file": "../escape.jpg", "source_url": "https://dobrakaloria.pl/x.jpg"}]},
    )
    with pytest.raises(ValueError, match="Unsafe image filename"):
        fetch_images.load_image_manifest(manifest)


def test_download_from_sources_handles_blocked_by_robots_and_runtime_error(tmp_path):
    images_dir = tmp_path / "images"
    jpeg = _make_jpeg()
    missing = {
        "10-1.jpg": "https://dobrakaloria.pl/img/10-1.jpg",
        "10-2.jpg": "https://dobrakaloria.pl/img/10-2.jpg",
        "10-3.jpg": "https://dobrakaloria.pl/img/10-3.jpg",
    }
    fetcher = _FakeFetcher(
        {
            "https://dobrakaloria.pl/img/10-1.jpg": jpeg,
            "https://dobrakaloria.pl/img/10-2.jpg": BlockedByRobots("https://dobrakaloria.pl/img/10-2.jpg"),
            "https://dobrakaloria.pl/img/10-3.jpg": RuntimeError("Nie udało się pobrać 10-3"),
        }
    )

    downloaded, failed = fetch_images.download_from_sources(missing, images_dir, fetcher=fetcher)
    assert downloaded == 1
    assert failed == 2
    assert (images_dir / "10-1.jpg").is_file()
    assert not (images_dir / "10-2.jpg").exists()
    assert not (images_dir / "10-3.jpg").exists()


def test_download_from_sources_handles_robots_fetch_failure(tmp_path, monkeypatch):
    images_dir = tmp_path / "images"
    missing = {
        "10-1.jpg": "https://dobrakaloria.pl/img/10-1.jpg",
        "10-2.jpg": "https://dobrakaloria.pl/img/10-2.jpg",
    }

    def _raise_connection_error(*args, **kwargs):
        raise requests.ConnectionError("robots.txt unreachable")

    monkeypatch.setattr(fetch_images.Fetcher, "for_site", classmethod(_raise_connection_error))
    downloaded, failed = fetch_images.download_from_sources(missing, images_dir)
    assert downloaded == 0
    assert failed == 2


def test_extract_expected_from_zip_enforces_uncompressed_size_limit(tmp_path, monkeypatch):
    manifest = _write_manifest(tmp_path / "images.json", SAMPLE_MANIFEST)
    images_dir = tmp_path / "images"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("10-1.jpg", b"\x00" * 4096)
    compressed_zip = buf.getvalue()
    assert len(compressed_zip) < 1024

    zip_path = tmp_path / "bomb.zip"
    zip_path.write_bytes(compressed_zip)
    expected = fetch_images.load_image_manifest(manifest)

    with pytest.raises(ValueError, match="Extracted archive exceeds"):
        fetch_images.extract_expected_from_zip(zip_path, expected, images_dir, max_extracted_bytes=1024)

    assert not (images_dir / "10-1.jpg").exists()
    assert not (images_dir / "10-1.jpg.tmp").exists()

    jpeg = _make_jpeg()
    monkeypatch.setattr(fetch_images, "MAX_ARCHIVE_BYTES", 1024)
    session = _FakeSession({"https://example.com/bomb.zip": _FakeResponse(200, compressed_zip)})
    fetcher = _FakeFetcher(
        {
            "https://dobrakaloria.pl/img/10-1.jpg": jpeg,
            "https://dobrakaloria.pl/img/10-2.jpg": jpeg,
        }
    )
    report = fetch_images.ensure_images(
        manifest_path=manifest,
        images_dir=images_dir,
        archive_urls=["https://example.com/bomb.zip"],
        session=session,
        fetcher=fetcher,
    )
    assert report["from_archive"] == 0
    assert report["from_source"] == 2
    assert report["missing"] == 0
