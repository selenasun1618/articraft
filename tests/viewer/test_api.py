from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from storage.library_manifest import rebuild_manifest
from storage.materialize import sha256_file
from storage.repo import StorageRepo
from storage.revisions import INITIAL_REVISION_ID, revision_artifacts_payload
from viewer.api.app import create_app
from viewer.api.routes import records


def _write_record(
    repo: StorageRepo,
    record_id: str,
    *,
    title: str,
    category_slug: str | None = None,
    rating: int | None = None,
) -> None:
    revision_dir = repo.layout.record_revision_dir(record_id, INITIAL_REVISION_ID)
    revision_dir.mkdir(parents=True, exist_ok=True)
    (revision_dir / "prompt.txt").write_text(f"make {title}", encoding="utf-8")
    (revision_dir / "model.py").write_text("object_model = None\n", encoding="utf-8")
    repo.write_json(
        revision_dir / "provenance.json",
        {
            "schema_version": 2,
            "record_id": record_id,
            "generation": {
                "provider": "openai",
                "model_id": "gpt-test",
                "thinking_level": "high",
            },
            "run_summary": {"turn_count": 1, "final_status": "success"},
        },
    )
    repo.write_json(
        repo.layout.record_metadata_path(record_id),
        {
            "schema_version": 3,
            "record_id": record_id,
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-02T00:00:00Z",
            "rating": rating,
            "kind": "generated_model",
            "prompt_kind": "single_prompt",
            "category_slug": category_slug,
            "source": {"run_id": None, "prompt_index": None},
            "sdk_package": "sdk",
            "provider": "openai",
            "model_id": "gpt-test",
            "display": {"title": title, "prompt_preview": f"make {title}"},
            "artifacts": revision_artifacts_payload(
                revision_id=INITIAL_REVISION_ID,
                has_cost_file=False,
            ),
            "hashes": {},
            "active_revision_id": INITIAL_REVISION_ID,
        },
    )


def _client(tmp_path: Path) -> tuple[TestClient, StorageRepo]:
    repo = StorageRepo(tmp_path)
    repo.ensure_layout()
    return TestClient(create_app(repo_root=tmp_path)), repo


@pytest.fixture
def lego_wishlist_record(tmp_path: Path) -> tuple[TestClient, StorageRepo, Path]:
    client, repo = _client(tmp_path)
    _write_record(repo, "rec_lego", title="LEGO assembly")
    revision_dir = repo.layout.record_revision_dir("rec_lego", INITIAL_REVISION_ID)
    lego_dir = revision_dir / "lego"
    repo.write_json(
        lego_dir / "bom.json",
        {
            "fingerprint": "assembly-1",
            "source_sha256": sha256_file(revision_dir / "model.py"),
            "pieces": 6,
            "parts": [
                {"part": "3001", "color_id": 4, "color": "Red", "quantity": 3},
                {"part": "3001", "color_id": 1, "color": "Blue", "quantity": 2},
                {"part": "3001a", "color_id": 4, "color": "Red", "quantity": 1},
            ],
        },
    )
    repo.write_json(
        lego_dir / "stock.json",
        {
            "fingerprint": "assembly-1",
            "passed": False,
            "checks": [
                {"part": "3001", "color_id": 1, "required": 2, "brick_owl_id": "771344-23"},
                {"part": "3001a", "color_id": 4, "required": 1, "brick_owl_id": "771344-5"},
                {"part": "3001", "color_id": 4, "required": 3, "brick_owl_id": "771344-5"},
            ],
        },
    )
    return client, repo, lego_dir


def test_brick_owl_wishlist_preserves_colors_and_quantities(lego_wishlist_record) -> None:
    client, _, _ = lego_wishlist_record

    response = client.get("/api/records/rec_lego/lego/brick-owl")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "revision_id": INITIAL_REVISION_ID,
        "fingerprint": "assembly-1",
        "pieces": 6,
        "stock_verified": False,
        "items": [{"boid": "771344-5", "qty": "4"}, {"boid": "771344-23", "qty": "2"}],
        "unavailable_reason": None,
    }


def test_brick_owl_wishlist_rejects_stale_bom(lego_wishlist_record) -> None:
    client, _, lego_dir = lego_wishlist_record
    (lego_dir.parent / "model.py").write_text("# changed model\n", encoding="utf-8")

    response = client.get("/api/records/rec_lego/lego/brick-owl")

    assert response.status_code == 404
    assert client.get("/api/records/rec_lego/files/lego/bom.json").status_code == 404


@pytest.mark.parametrize("check_change", [{"brick_owl_id": None}, {"required": 1}])
def test_brick_owl_wishlist_blocks_incomplete_mapping(lego_wishlist_record, check_change) -> None:
    client, repo, lego_dir = lego_wishlist_record
    stock_path = lego_dir / "stock.json"
    stock = repo.read_json(stock_path)
    stock["checks"][0].update(check_change)
    repo.write_json(stock_path, stock)

    response = client.get("/api/records/rec_lego/lego/brick-owl")

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert (
        response.json()["unavailable_reason"] == "Brick Owl mapping is unavailable for 3001 (Blue)."
    )


def test_brick_owl_wishlist_rejects_mismatched_fingerprint(lego_wishlist_record) -> None:
    client, repo, lego_dir = lego_wishlist_record
    stock_path = lego_dir / "stock.json"
    stock = repo.read_json(stock_path)
    stock["fingerprint"] = "previous-assembly"
    repo.write_json(stock_path, stock)

    response = client.get("/api/records/rec_lego/lego/brick-owl")

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert (
        response.json()["unavailable_reason"]
        == "Brick Owl mappings are unavailable for this revision."
    )


def test_brick_owl_wishlist_rejects_incorrect_total(lego_wishlist_record) -> None:
    client, repo, lego_dir = lego_wishlist_record
    bom_path = lego_dir / "bom.json"
    bom = repo.read_json(bom_path)
    bom["pieces"] = 5
    repo.write_json(bom_path, bom)

    assert client.get("/api/records/rec_lego/lego/brick-owl").status_code == 422


def test_brick_owl_opens_private_wishlist_with_exact_quantities(
    lego_wishlist_record, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, _ = lego_wishlist_record
    wishlists: list[dict] = []
    lots: dict[str, dict] = {}
    writes: list[str] = []
    url = "https://www.brickowl.com/wishlist/view/shopper/articraft-build"

    class FakeBrickOwl:
        def __init__(self, env_file: Path):
            pass

        def request(self, path: str, *, method: str = "GET", operation: str, **params):
            if method == "POST":
                writes.append(path)
            match path:
                case "wishlist/lists":
                    return wishlists
                case "wishlist/create_list":
                    assert params["public"] == 0
                    wishlists.append(
                        {"name": params["name"], "url": url, "public": False, "wishlist_id": "42"}
                    )
                case "wishlist/lots":
                    return list(lots.values())
                case "wishlist/create_lot":
                    boid = f"{params['boid']}-{params['color_id']}"
                    lot_id = str(len(lots) + 1)
                    lots[lot_id] = {"boid": boid, "qty": "1", "lot_id": lot_id}
                case "wishlist/update":
                    lots[params["lot_id"]]["qty"] = str(params["minimum_quantity"])
                case _:
                    pytest.fail(f"Unexpected Brick Owl request: {path}")

    monkeypatch.setattr(records, "BrickOwl", FakeBrickOwl)
    endpoint = "/api/records/rec_lego/lego/brick-owl"
    selection = {"revision_id": INITIAL_REVISION_ID, "fingerprint": "assembly-1"}
    stale = client.post(endpoint, json={**selection, "fingerprint": "previous-assembly"})
    assert stale.status_code == 409
    assert not writes

    response = client.post(endpoint, json=selection)
    assert response.status_code == 200
    assert response.json() == {"url": url}
    assert {lot["boid"]: int(lot["qty"]) for lot in lots.values()} == {
        "771344-5": 4,
        "771344-23": 2,
    }

    writes.clear()
    assert client.post(endpoint, json=selection).json() == {"url": url}
    assert not writes


def test_bootstrap_and_browse_records_from_manifest(tmp_path: Path) -> None:
    client, repo = _client(tmp_path)
    _write_record(repo, "rec_lamp", title="Desk Lamp", category_slug="desk_lamp", rating=5)
    rebuild_manifest(repo)

    bootstrap = client.get("/api/bootstrap")
    assert bootstrap.status_code == 200
    assert bootstrap.json()["library_records"][0]["record_id"] == "rec_lamp"

    browse = client.get("/api/records/browse", params={"q": "lamp"})
    assert browse.status_code == 200
    payload = browse.json()
    assert payload["total"] == 1
    assert payload["records"][0]["title"] == "Desk Lamp"
    assert payload["facets"]["categories"] == ["desk_lamp"]


def test_record_summary_search_and_stats(tmp_path: Path) -> None:
    client, repo = _client(tmp_path)
    _write_record(repo, "rec_lamp", title="Desk Lamp", rating=4)
    rebuild_manifest(repo)

    summary = client.get("/api/records/rec_lamp/summary")
    assert summary.status_code == 200
    assert summary.json()["effective_rating"] == 4

    search = client.get("/api/records/search", params={"q": "desk"})
    assert search.status_code == 200
    assert [row["record_id"] for row in search.json()] == ["rec_lamp"]

    stats = client.get("/api/stats")
    assert stats.status_code == 200
    assert stats.json()["total_records"] == 1
    assert stats.json()["rating_distribution"] == {"4": 1}


def test_rating_update_upserts_manifest(tmp_path: Path) -> None:
    client, repo = _client(tmp_path)
    _write_record(repo, "rec_lamp", title="Desk Lamp")
    rebuild_manifest(repo)

    response = client.put("/api/records/rec_lamp/rating", json={"rating": 5})

    assert response.status_code == 200
    assert response.json()["rating"] == 5
    [row] = rebuild_manifest(repo, migrate_metadata=False)
    assert row["rating"] == 5


def test_delete_record_removes_record_and_manifest_row(tmp_path: Path) -> None:
    client, repo = _client(tmp_path)
    _write_record(repo, "rec_lamp", title="Desk Lamp")
    rebuild_manifest(repo)

    response = client.delete("/api/records/rec_lamp")

    assert response.status_code == 200
    assert not repo.layout.record_dir("rec_lamp").exists()
    assert repo.layout.records_manifest_path.read_text(encoding="utf-8") == ""
