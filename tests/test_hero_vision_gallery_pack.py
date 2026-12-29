import hashlib
import json

import pytest
from PIL import Image

from backend.scripts.build_hero_vision_gallery_pack import (
    build_gallery_pack,
    build_gallery_metadata_release,
    validate_gallery_metadata_release,
)
from backend.services.data.pick_order_gallery_release import validate_gallery_release


def _candidate_release(root, entries):
    assets = []
    for hero, artwork_type, filename in entries:
        image = root / filename
        image.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (18, 27), (len(assets) * 17 % 255, 72, 133)).save(
            image, format="PNG"
        )
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        object_path = root / "objects" / digest
        object_path.parent.mkdir(parents=True, exist_ok=True)
        image.replace(object_path)
        assets.append({
            "hero_name": hero,
            "slug": hero.casefold(),
            "artwork_type": artwork_type,
            "mapping_status": "canonical",
            "sha256": digest,
            "path": f"objects/{digest}",
            "source_game_id": None if artwork_type == "broadcast_skin" else "default",
            "source_match_id": None if artwork_type == "broadcast_skin" else "default",
            "region": None if artwork_type == "broadcast_skin" else "default",
            "rights": "private development test fixture",
        })
    payload = {
        "schema_version": 1,
        "source": {"name": "test", "url": "https://example.test", "license": "test"},
        "artwork_rights": "private test fixture",
        "heroes": [],
        "assets": assets,
        "coverage": {},
        "upstream_documents": [],
    }
    payload["release_id"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()
    manifest = root / "release.json"
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    return manifest


def test_pack_preserves_source_hashes_types_and_emits_frozen_capture_manifest(tmp_path):
    source = tmp_path / "candidate"
    source.mkdir()
    candidate_manifest = _candidate_release(source, [
        ("Hirara", "default_portrait", "portrait.png"),
        ("Hirara", "default_splash", "splash.png"),
        ("Hirara", "broadcast_skin", "broadcast.png"),
        ("Other", "metadata_only", "metadata.png"),
    ])
    output = tmp_path / "packed"

    result = build_gallery_pack(source, candidate_manifest, output)

    assert result["artwork_type_counts"] == {
        "default_portrait": 1, "default_splash": 1, "broadcast_skin": 1
    }
    assert result["broadcast_provenance_gaps"] == 1
    assert len(list(output.glob("Hirara/*"))) == 3
    frozen = validate_gallery_release(output, output / "gallery_manifest.json")
    assert frozen["release_id"] == result["pack_release_id"]
    provenance = json.loads((output / "source_provenance.json").read_text(encoding="utf-8"))
    assert provenance["source_release_id"] == json.loads(candidate_manifest.read_text())["release_id"]
    assert {item["artwork_type"] for item in provenance["assets"]} == {
        "default_portrait", "default_splash", "broadcast_skin"
    }


def test_pack_rejects_modified_or_escaping_source_objects_without_output(tmp_path):
    source = tmp_path / "candidate"
    source.mkdir()
    manifest = _candidate_release(source, [("Hirara", "default_portrait", "portrait.png")])
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["assets"][0]["path"] = "../outside.png"
    payload.pop("release_id")
    payload["release_id"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "packed"

    with pytest.raises(ValueError, match="content-addressed source object"):
        build_gallery_pack(source, manifest, output)

    assert not output.exists()


def test_metadata_release_resolves_hirara_without_mutating_image_release(tmp_path):
    source = tmp_path / "candidate"
    source.mkdir()
    source_manifest = _candidate_release(source, [("Hirara", "default_portrait", "hero.png")])
    old = tmp_path / "old"
    build_gallery_pack(source, source_manifest, old)
    provenance_path = old / "source_provenance.json"
    old_bytes = provenance_path.read_bytes()
    provenance = json.loads(old_bytes)
    receipt = tmp_path / "correction.json"
    receipt.write_text(json.dumps({
        "pack_release_id": provenance["pack_release_id"],
        "source_provenance_sha256": hashlib.sha256(old_bytes).hexdigest(),
        "identity": {"canonical_display_name": "Hirara", "canonical_hero_number": 133,
                     "game_file_id": 1331},
        "versioned_provenance_correction": {
            "mapping_status": "canonical", "canonical_hero_id": 133,
            "source_attribution": {"name": "Mobile Legends Wiki", "url": "https://example.test", "license": "CC BY-SA"},
            "applies_to_assets_by_sha256": [provenance["assets"][0]["sha256"]],
        },
    }), encoding="utf-8")

    result = build_gallery_metadata_release(old, receipt, tmp_path / "new")

    release = validate_gallery_metadata_release(tmp_path / "new")
    assert release["metadata_release_id"] == result["metadata_release_id"]
    assert result["image_release_id"] == provenance["pack_release_id"]
    from backend.scripts.capture_complete_drafts import validate_capture_gallery_release

    capture_release = validate_capture_gallery_release(
        tmp_path / "new", tmp_path / "new" / "gallery_manifest.json"
    )
    assert capture_release["release_id"] == result["image_release_id"]
    assert capture_release["source_release_id"] == provenance["source_release_id"]
    assert capture_release["metadata_release_id"] == result["metadata_release_id"]
    assert provenance_path.read_bytes() == old_bytes
    corrected = json.loads((tmp_path / "new/source_provenance.json").read_text())
    assert corrected["assets"][0]["canonical_hero_id"] == 133
    assert corrected["assets"][0]["mapping_status"] == "canonical"
    assert corrected["unmapped_heroes"] == []
    assert corrected["previous_provenance_sha256"] == hashlib.sha256(old_bytes).hexdigest()

    wrong_receipt = json.loads(receipt.read_text())
    wrong_receipt["versioned_provenance_correction"]["canonical_hero_id"] = 1331
    receipt.write_text(json.dumps(wrong_receipt), encoding="utf-8")
    with pytest.raises(ValueError, match="game-file ID"):
        build_gallery_metadata_release(old, receipt, tmp_path / "wrong")
    assert not (tmp_path / "wrong").exists()

    corrected["assets"][0]["canonical_hero_id"] = 1331
    (tmp_path / "new/source_provenance.json").write_text(json.dumps(corrected))
    with pytest.raises(ValueError, match="metadata changed"):
        validate_gallery_metadata_release(tmp_path / "new")
    with pytest.raises(ValueError, match="metadata changed"):
        validate_capture_gallery_release(
            tmp_path / "new", tmp_path / "new" / "gallery_manifest.json"
        )


def test_pack_reports_new_heroes_without_canonical_mappings(tmp_path):
    source = tmp_path / "candidate"
    source.mkdir()
    manifest = _candidate_release(source, [
        ("KnownHero", "default_portrait", "known.png"),
        ("NewHero", "default_portrait", "new.png"),
        ("MissingIdHero", "default_portrait", "missing.png"),
    ])
    candidate = json.loads(manifest.read_text())
    candidate["assets"][0]["canonical_hero_id"] = 42
    candidate["assets"][1].update(mapping_status="unmapped", canonical_hero_id=None)
    candidate.pop("release_id")
    candidate["release_id"] = hashlib.sha256(json.dumps(candidate, sort_keys=True).encode()).hexdigest()
    manifest.write_text(json.dumps(candidate))

    result = build_gallery_pack(source, manifest, tmp_path / "packed")

    assert result["unmapped_heroes"] == ["MissingIdHero", "NewHero"]
    provenance = json.loads((tmp_path / "packed/source_provenance.json").read_text())
    assert provenance["unmapped_heroes"] == ["MissingIdHero", "NewHero"]
    assert validate_gallery_release(tmp_path / "packed", tmp_path / "packed/gallery_manifest.json")["release_id"] == result["pack_release_id"]
