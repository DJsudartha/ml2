"""Build a private, hash-bound Hero Vision gallery from an existing candidate release."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

from PIL import Image

from backend.services.data.pick_order_gallery_release import (
    gallery_release_manifest,
    validate_gallery_release,
)
from backend.services.common.file_utils import save_json


ARTWORK_TYPES = {"default_portrait", "default_splash", "broadcast_skin"}
FORMAT_EXTENSIONS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}


def _unmapped_heroes(assets: list[dict]) -> list[str]:
    return sorted({
        asset["hero_name"] for asset in assets
        if (asset.get("mapping_status") != "canonical"
            or type(asset.get("canonical_hero_id")) is not int
            or asset["canonical_hero_id"] <= 0)
    })


def _source_assets(source_root: Path, manifest_path: Path) -> tuple[dict, list[dict]]:
    raw = manifest_path.read_bytes()
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("assets"), list):
        raise ValueError("Candidate gallery manifest must contain an assets list")
    release_id = payload.get("release_id")
    unhashed = dict(payload)
    unhashed.pop("release_id", None)
    expected_release = hashlib.sha256(
        json.dumps(unhashed, sort_keys=True).encode()
    ).hexdigest()
    if release_id != expected_release:
        raise ValueError("Candidate gallery release hash does not match its contents")

    source_root = source_root.resolve()
    assets = []
    for asset in payload["assets"]:
        if not isinstance(asset, dict):
            raise ValueError("Candidate gallery asset must be an object")
        digest = asset.get("sha256")
        relative = asset.get("path")
        if (
            not isinstance(digest, str)
            or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or relative != f"objects/{digest}"
        ):
            raise ValueError("Invalid content-addressed source object")
        path = source_root / relative
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(source_root):
            raise ValueError("Invalid content-addressed source object")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Candidate gallery object hash does not match its manifest")
        assets.append({**asset, "_source_path": path})
    return payload, assets


def _safe_hero_directory(hero_name: str) -> str:
    if (
        not isinstance(hero_name, str)
        or not hero_name.strip()
        or hero_name != hero_name.strip()
        or hero_name in {".", ".."}
        or any(char in hero_name for char in ("/", "\\", ":"))
    ):
        raise ValueError("Gallery hero identity is not a safe directory name")
    return hero_name


def build_gallery_pack(source_root: Path, source_manifest: Path, output_dir: Path) -> dict:
    """Verify and copy current gallery artwork without changing its source release."""
    source_root, source_manifest, output_dir = (
        Path(source_root), Path(source_manifest), Path(output_dir)
    )
    source_payload, source_assets = _source_assets(source_root, source_manifest)
    output_dir = output_dir.resolve()
    if output_dir.exists():
        raise ValueError(f"Output gallery already exists: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)

    selected = [asset for asset in source_assets if asset.get("artwork_type") in ARTWORK_TYPES]
    if not selected:
        raise ValueError("Candidate gallery has no supported artwork")
    counts = Counter(asset["artwork_type"] for asset in selected)
    provenance_assets = []
    with tempfile.TemporaryDirectory(prefix="hero-vision-gallery-", dir=output_dir.parent) as temporary:
        stage = Path(temporary) / "gallery"
        stage.mkdir()
        for asset in selected:
            hero_name = _safe_hero_directory(asset.get("hero_name"))
            source_path = asset["_source_path"]
            with Image.open(source_path) as image:
                extension = FORMAT_EXTENSIONS.get(image.format or "")
            if extension is None:
                raise ValueError(f"Unsupported gallery image format: {source_path.name}")
            relative = Path(hero_name) / f"{asset['sha256']}{extension}"
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                shutil.copyfile(source_path, destination)
            provenance_assets.append({
                key: asset.get(key)
                for key in (
                    "hero_name", "slug", "mapping_status", "canonical_hero_id",
                    "artwork_type", "sha256", "source_url", "source_paths",
                    "source_game_id", "source_match_id", "region", "verification_status",
                    "verification_source", "provenance", "rights", "source_attribution",
                )
                if key in asset
            } | {"packed_path": relative.as_posix()})

        frozen = gallery_release_manifest(stage)
        save_json(stage / "gallery_manifest.json", frozen)
        source_digest = hashlib.sha256(source_manifest.read_bytes()).hexdigest()
        missing_broadcast_lineage = sum(
            asset.get("artwork_type") == "broadcast_skin"
            and not all(asset.get(key) for key in ("source_game_id", "source_match_id", "region"))
            for asset in selected
        )
        provenance = {
            "version": 1,
            "purpose": "private_development_only",
            "source_release_id": source_payload["release_id"],
            "source_manifest_sha256": source_digest,
            "artwork_rights": source_payload.get("artwork_rights"),
            "pack_release_id": frozen["release_id"],
            "artwork_type_counts": dict(sorted(counts.items())),
            "broadcast_provenance_gaps": missing_broadcast_lineage,
            "unmapped_heroes": _unmapped_heroes(provenance_assets),
            "assets": provenance_assets,
        }
        save_json(stage / "source_provenance.json", provenance)
        stage.replace(output_dir)
    return {
        "output_dir": str(output_dir),
        "source_release_id": source_payload["release_id"],
        "pack_release_id": frozen["release_id"],
        "artwork_type_counts": dict(sorted(counts.items())),
        "broadcast_provenance_gaps": missing_broadcast_lineage,
        "unmapped_heroes": provenance["unmapped_heroes"],
        "asset_count": len(selected),
    }


def validate_gallery_metadata_release(gallery_dir: Path) -> dict:
    """Verify both immutable artwork and its separately versioned identity metadata."""
    gallery_dir = Path(gallery_dir)
    images = validate_gallery_release(gallery_dir, gallery_dir / "gallery_manifest.json")
    manifest = json.loads((gallery_dir / "metadata_release.json").read_bytes())
    provenance = (gallery_dir / "source_provenance.json").read_bytes()
    expected = {key: value for key, value in manifest.items() if key != "metadata_release_id"}
    digest = hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
    if (manifest.get("metadata_release_id") != digest
            or manifest.get("image_release_id") != images["release_id"]
            or manifest.get("provenance_sha256") != hashlib.sha256(provenance).hexdigest()
            or manifest.get("correction_sha256") != hashlib.sha256(
                (gallery_dir / "mapping_correction.json").read_bytes()).hexdigest()):
        raise ValueError("Gallery metadata changed since its versioned release")
    return manifest


def build_gallery_metadata_release(gallery_dir: Path, correction_file: Path, output_dir: Path) -> dict:
    """Apply an asset-bound canonical mapping receipt in a new immutable directory."""
    gallery_dir, correction_file, output_dir = map(Path, (gallery_dir, correction_file, output_dir))
    images = validate_gallery_release(gallery_dir, gallery_dir / "gallery_manifest.json")
    old_bytes = (gallery_dir / "source_provenance.json").read_bytes()
    provenance = json.loads(old_bytes)
    receipt_bytes = correction_file.read_bytes()
    receipt = json.loads(receipt_bytes)
    identity = receipt["identity"]
    correction = receipt["versioned_provenance_correction"]
    canonical_id = correction.get("canonical_hero_id")
    if (receipt.get("pack_release_id") != images["release_id"]
            or receipt.get("source_provenance_sha256") != hashlib.sha256(old_bytes).hexdigest()):
        raise ValueError("Mapping receipt does not bind the original gallery provenance")
    if (type(canonical_id) is not int or canonical_id <= 0
            or canonical_id != identity.get("canonical_hero_number")
            or canonical_id == identity.get("game_file_id")
            or correction.get("mapping_status") != "canonical"):
        raise ValueError("Canonical hero number must not be confused with the game-file ID")
    attribution = correction.get("source_attribution", {})
    if not all(attribution.get(key) for key in ("name", "url", "license")):
        raise ValueError("Canonical correction requires source attribution")
    targets = correction.get("applies_to_assets_by_sha256", [])
    if (not targets or len(targets) != len(set(targets))
            or any(not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key) for key in targets)):
        raise ValueError("Canonical correction requires unique asset hashes")
    assets = [item for item in provenance["assets"] if item.get("sha256") in targets]
    if ({item["sha256"] for item in assets} != set(targets)
            or any(item.get("hero_name") != identity.get("canonical_display_name") for item in assets)):
        raise ValueError("Canonical correction assets do not match the verified hero identity")
    for item in assets:
        item.update(mapping_status="canonical", canonical_hero_id=canonical_id,
                    mapping_source_attribution=attribution)
    provenance.update(version=2, previous_provenance_sha256=hashlib.sha256(old_bytes).hexdigest(),
                      mapping_correction_sha256=hashlib.sha256(receipt_bytes).hexdigest(),
                      unmapped_heroes=_unmapped_heroes(provenance["assets"]))
    if output_dir.exists():
        raise ValueError(f"Output gallery already exists: {output_dir}")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="gallery-metadata-", dir=output_dir.parent) as temporary:
        stage = Path(temporary) / "gallery"
        shutil.copytree(gallery_dir, stage)
        save_json(stage / "source_provenance.json", provenance)
        (stage / "mapping_correction.json").write_bytes(receipt_bytes)
        metadata = {
            "version": 1,
            "image_release_id": images["release_id"],
            "provenance_sha256": hashlib.sha256((stage / "source_provenance.json").read_bytes()).hexdigest(),
            "correction_sha256": hashlib.sha256(receipt_bytes).hexdigest(),
        }
        metadata["metadata_release_id"] = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
        save_json(stage / "metadata_release.json", metadata)
        validate_gallery_metadata_release(stage)
        stage.replace(output_dir)
    return metadata


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-gallery-dir", type=Path, required=True)
    parser.add_argument("--candidate-manifest", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build_gallery_pack(
            args.candidate_gallery_dir, args.candidate_manifest, args.output_dir
        ), sort_keys=True))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
