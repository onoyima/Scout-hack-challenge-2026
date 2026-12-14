import json
import sqlite3
from pathlib import Path

from database.seed_campaigns import seed_campaigns
from services.campaigns import (
    create_campaign,
    get_campaign,
    get_campaigns,
    set_campaign_publication,
    update_campaign,
    validate_campaign_update,
)


ROOT = Path(__file__).resolve().parent.parent


def test_campaign_import_is_repeatable_and_preserves_seed_configuration(temp_db):
    with (ROOT / "data" / "seed_campaigns.json").open(encoding="utf-8") as seed_file:
        expected = json.load(seed_file)

    first_import = get_campaigns()
    assert first_import == expected

    assert seed_campaigns() == (4, 9)
    assert get_campaigns() == first_import

    conn = sqlite3.connect(temp_db)
    campaign_count = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0]
    task_type_count = conn.execute(
        "SELECT COUNT(*) FROM campaign_task_types"
    ).fetchone()[0]
    conn.close()

    assert campaign_count == 4
    assert task_type_count == 9


def test_campaign_status_filter_is_database_backed(temp_db):
    assert {c["status"] for c in get_campaigns()} == {
        "published", "draft", "archived"
    }
    assert [c["id"] for c in get_campaigns(status="published")] == [
        "nigerian_musicians", "african_writers"
    ]
    assert [c["id"] for c in get_campaigns(status="draft")] == [
        "politicians_cleanup"
    ]
    assert get_campaigns(status="unpublished") == []


def test_campaign_import_preserves_maintainer_edits(temp_db):
    campaign = get_campaigns()[0]
    conn = sqlite3.connect(temp_db)
    conn.execute(
        "UPDATE campaigns SET name = ?, description = ? WHERE id = ?",
        ("Maintainer version", "An edited description.", campaign["id"]),
    )
    conn.execute(
        "DELETE FROM campaign_task_types WHERE campaign_id = ?",
        (campaign["id"],),
    )
    conn.execute(
        """
        INSERT INTO campaign_task_types (campaign_id, task_type, position)
        VALUES (?, ?, 0)
        """,
        (campaign["id"], "missing_birthdate"),
    )
    conn.commit()
    conn.close()

    seed_campaigns()

    edited = next(item for item in get_campaigns() if item["id"] == campaign["id"])
    assert edited["name"] == "Maintainer version"
    assert edited["description"] == "An edited description."
    assert edited["task_types"] == ["missing_birthdate"]

def test_campaign_data_access_layer_crud_and_state_changes(temp_db):
    campaign_id = create_campaign(
        {
            "name": "Data Access Campaign",
            "description": "Created through the data access layer.",
            "country": "Nigeria",
            "geographic_scope": "Nigeria",
            "topic": "musicians",
            "task_types": ["missing_birthdate"],
        },
        creator="Trusted Editor",
    )

    created = get_campaign(campaign_id, include_unpublished=True)
    assert created["id"] == campaign_id
    assert created["status"] == "draft"
    assert created["is_published"] is False
    assert created["revision"] == 1

    updated = update_campaign(
        campaign_id,
        expected_revision=1,
        changes={
            "name": "Data Access Campaign Updated",
            "description": "Updated through the data access layer.",
            "country": "Nigeria",
            "geographic_scope": "Nigeria",
            "topic": "musicians",
            "task_types": ["missing_birthdate", "missing_genre"],
        },
        updater="Trusted Editor",
    )
    assert updated["status"] == "updated"
    assert updated["revision"] == 2

    refreshed = get_campaign(campaign_id, include_unpublished=True)
    assert refreshed["name"] == "Data Access Campaign Updated"
    assert refreshed["task_types"] == ["missing_birthdate", "missing_genre"]
    assert refreshed["updated_by"] == "Trusted Editor"

    published = set_campaign_publication(campaign_id, True, "Trusted Editor")
    assert published == {"is_published": True, "changed": True}
    assert get_campaign(campaign_id)["status"] == "published"

    unpublished = set_campaign_publication(campaign_id, False, "Trusted Editor")
    assert unpublished == {"is_published": False, "changed": True}
    hidden = get_campaign(campaign_id, include_unpublished=True)
    assert hidden["status"] == "unpublished"
    assert get_campaign(campaign_id) is None


def test_campaign_data_access_layer_rejects_stale_updates(temp_db):
    campaign = get_campaign("nigerian_musicians", include_unpublished=True)
    changes = validate_campaign_update({
        "name": campaign["name"],
        "description": campaign["description"],
        "country": campaign["country"],
        "geographic_scope": campaign["geographic_scope"],
        "topic": campaign["topic"],
        "task_types": campaign["task_types"],
    })

    first = update_campaign(campaign["id"], campaign["revision"], changes, "Trusted Editor")
    stale = update_campaign(campaign["id"], campaign["revision"], changes, "Trusted Editor")

    assert first["status"] == "updated"
    assert stale == {"status": "stale"}
