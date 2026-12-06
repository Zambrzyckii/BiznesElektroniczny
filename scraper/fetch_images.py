"""Download product images from GitHub Releases with fallback to scraped source URLs."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

import requests

import config
from fetcher import Fetcher
from images import ImageTooSmall, prepare_image
from webservice_client import DEFAULT_ENV_PATH, read_env_value

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST_PATH = HERE.parent / "scraper-results" / "images.json"
DEFAULT_IMAGES_DIR = HERE / "images"
DEFAULT_CACHE_DIR = HERE / "cache"

# Single place to update the default GitHub Releases image archive URL.
DEFAULT_ARCHIVE_URL = "https://github.com/Zambrzyckii/BiznesElektroniczny/releases/latest/download/images.zip"
FALLBACK_ARCHIVE_URLS = (
    "https://github.com/Zambrzyckii/BiznesElektroniczny/releases/download/etap1/images.zip",
)
MAX_ARCHIVE_BYTES = 1024**3  # 1 GiB limit from W2 / ADR 0010


def resolve_archive_urls(
    archive_url_arg: str | None = None,
    env_path: Path = DEFAULT_ENV_PATH,
) -> list[str]:
    """Resolve candidate archive URLs with CLI > os.environ > deploy/.env > defaults precedence."""
    configured = (archive_url_arg or "").strip()
    if not configured:
        configured = os.environ.get("IMAGES_ARCHIVE_URL", "").strip()
    if not configured:
        configured = read_env_value(env_path, "IMAGES_ARCHIVE_URL").strip()

    if configured and configured != DEFAULT_ARCHIVE_URL:
        return [configured]

    urls = [DEFAULT_ARCHIVE_URL]
    for fallback_url in FALLBACK_ARCHIVE_URLS:
        if fallback_url not in urls:
            urls.append(fallback_url)
    return urls


def load_image_manifest(manifest_path: Path) -> dict[str, str]:
    """Load images.json into {filename: source_url}, validating plain basenames."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid image manifest format in {manifest_path}")

    expected: dict[str, str] = {}
    for product_id, entries in raw.items():
        if not isinstance(entries, list):
            raise ValueError(f"Invalid entries for product {product_id} in {manifest_path}")
        for entry in entries:
            filename = str(entry.get("file") or "").strip()
            source_url = str(entry.get("source_url") or "").strip()
            if (
                not filename
                or filename in (".", "..")
                or "/" in filename
                or "\\" in filename
                or Path(filename).name != filename
            ):
                raise ValueError(f"Unsafe image filename in manifest: {filename!r}")
            if not source_url:
                raise ValueError(f"Missing source_url for {filename!r} in {manifest_path}")
            expected[filename] = source_url
    return expected


def find_missing_files(expected: dict[str, str], images_dir: Path) -> dict[str, str]:
    """Return subset of expected files that are absent or empty in images_dir."""
    missing: dict[str, str] = {}
    for filename, source_url in expected.items():
        path = images_dir / filename
        if not path.is_file() or path.stat().st_size == 0:
            missing[filename] = source_url
    return missing


def extract_expected_from_zip(
    zip_path: Path,
    expected_files: dict[str, str],
    images_dir: Path,
) -> int:
    """Safely extract expected image files from zip_path into images_dir."""
    images_dir.mkdir(parents=True, exist_ok=True)
    extracted = 0

    with zipfile.ZipFile(zip_path, "r") as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            member_name = info.filename
            if (
                "/" in member_name
                or "\\" in member_name
                or member_name in (".", "..")
                or Path(member_name).name != member_name
            ):
                logger.warning("Skipping unexpected path in archive: %r", member_name)
                continue
            if member_name not in expected_files:
                continue

            target = images_dir / member_name
            if target.is_file() and target.stat().st_size > 0:
                continue

            data = archive.read(info)
            if not data:
                logger.warning("Skipping empty image %s in archive", member_name)
                continue
            tmp_path = target.with_suffix(target.suffix + ".tmp")
            tmp_path.write_bytes(data)
            tmp_path.replace(target)
            extracted += 1

    return extracted


def download_and_extract_archive(
    url: str,
    expected_files: dict[str, str],
    images_dir: Path,
    timeout: int = 120,
    session: requests.Session | None = None,
) -> int:
    """Download a ZIP archive from url and extract expected image files into images_dir."""
    logger.info("Downloading image archive from %s", url)

    with tempfile.TemporaryDirectory(prefix="dk-images-") as tmp_dir:
        zip_path = Path(tmp_dir) / "images.zip"
        total_bytes = 0
        owned_session = requests.Session() if session is None else None
        http = session if session is not None else owned_session
        try:
            with http.get(url, stream=True, timeout=timeout, allow_redirects=True) as resp:
                resp.raise_for_status()
                with zip_path.open("wb") as handle:
                    for chunk in resp.iter_content(chunk_size=1024 * 256):
                        if not chunk:
                            continue
                        total_bytes += len(chunk)
                        if total_bytes > MAX_ARCHIVE_BYTES:
                            raise ValueError(f"Archive exceeds {MAX_ARCHIVE_BYTES} bytes limit")
                        handle.write(chunk)
        finally:
            if owned_session is not None:
                owned_session.close()

        return extract_expected_from_zip(zip_path, expected_files, images_dir)


def download_from_sources(
    missing: dict[str, str],
    images_dir: Path,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    fetcher: Any | None = None,
) -> tuple[int, int]:
    """Download and normalize missing images from their scraped source URLs."""
    images_dir.mkdir(parents=True, exist_ok=True)
    active_fetcher = fetcher or Fetcher.for_site(config.BASE_URL, cache_dir)
    downloaded = 0
    failed = 0

    for filename, url in sorted(missing.items()):
        target = images_dir / filename
        try:
            raw_bytes = active_fetcher.get_bytes(url)
            prepared = prepare_image(raw_bytes)
        except (requests.RequestException, OSError, ImageTooSmall, ValueError) as exc:
            failed += 1
            logger.error("Failed to download image %s from %s: %s", filename, url, exc)
            continue

        tmp_path = target.with_suffix(target.suffix + ".tmp")
        tmp_path.write_bytes(prepared)
        tmp_path.replace(target)
        downloaded += 1

    return downloaded, failed


def ensure_images(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    images_dir: Path = DEFAULT_IMAGES_DIR,
    archive_urls: list[str] | None = None,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    skip_archive: bool = False,
    timeout: int = 120,
    session: requests.Session | None = None,
    fetcher: Any | None = None,
) -> dict[str, Any]:
    """Ensure all images from images.json exist locally, using Releases first and source URLs as fallback."""
    started = time.monotonic()
    expected = load_image_manifest(manifest_path)
    missing = find_missing_files(expected, images_dir)
    already_present = len(expected) - len(missing)
    from_archive = 0
    from_source = 0

    if not missing:
        elapsed = time.monotonic() - started
        logger.info("All %d product images are already present in %s", len(expected), images_dir)
        return {
            "total": len(expected),
            "already_present": already_present,
            "from_archive": 0,
            "from_source": 0,
            "missing": 0,
            "elapsed_seconds": elapsed,
        }

    if not skip_archive:
        urls = archive_urls if archive_urls is not None else resolve_archive_urls()
        for url in urls:
            try:
                from_archive += download_and_extract_archive(
                    url,
                    missing,
                    images_dir,
                    timeout=timeout,
                    session=session,
                )
            except (requests.RequestException, zipfile.BadZipFile, OSError, ValueError) as exc:
                logger.warning("Image archive unavailable at %s: %s", url, exc)
                continue

            missing = find_missing_files(expected, images_dir)
            if not missing:
                break

    if missing:
        logger.warning(
            "%d product images still missing after archive step; downloading from scraped source URLs",
            len(missing),
        )
        from_source, _ = download_from_sources(missing, images_dir, cache_dir=cache_dir, fetcher=fetcher)
        missing = find_missing_files(expected, images_dir)

    elapsed = time.monotonic() - started
    logger.info(
        "Images ready: total=%d already_present=%d from_archive=%d from_source=%d missing=%d elapsed=%.2fs",
        len(expected),
        already_present,
        from_archive,
        from_source,
        len(missing),
        elapsed,
    )
    return {
        "total": len(expected),
        "already_present": already_present,
        "from_archive": from_archive,
        "from_source": from_source,
        "missing": len(missing),
        "elapsed_seconds": elapsed,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for fetching product images prior to catalog import."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(
        description="Fetch product images from GitHub Releases or fall back to scraped source URLs."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Path to scraper-results/images.json manifest.",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        default=DEFAULT_IMAGES_DIR,
        help="Target directory for extracted/downloaded product images.",
    )
    parser.add_argument(
        "--archive-url",
        default=None,
        help="Override GitHub Releases archive URL (or set IMAGES_ARCHIVE_URL).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help="HTTP cache directory for source URL fallback downloads.",
    )
    parser.add_argument(
        "--skip-archive",
        action="store_true",
        help="Skip Releases archive download and fetch missing images directly from source URLs.",
    )
    args = parser.parse_args(argv)

    archive_urls = resolve_archive_urls(args.archive_url)
    try:
        report = ensure_images(
            manifest_path=args.manifest,
            images_dir=args.images_dir,
            archive_urls=archive_urls,
            cache_dir=args.cache_dir,
            skip_archive=args.skip_archive,
        )
    except (OSError, ValueError) as exc:
        logger.error("Image preparation failed: %s", exc)
        return 1

    return 1 if report["missing"] > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
