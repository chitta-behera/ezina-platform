"""Migrations of the shared database (owned by ezina-core): the farmer / crop / WhatsApp line (0001-0008, formerly in
ezina-connect), the accounts / buyers line (core_0001), their merge (core_0002), buying requests (core_0003),
matching (core_0004), price intelligence (core_0005), and the adoption of a database that
was migrated by ezina-connect before the move (old version table `alembic_version`)."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent  # ezina-core/
HEAD = "core_0007"


def _alembic(db: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db.as_posix()}"}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env, capture_output=True, text=True)


def _ok(db: Path, *args: str) -> None:
    r = _alembic(db, *args)
    assert r.returncode == 0, r.stderr


def _versions(db: Path) -> set[str]:
    with sqlite3.connect(db) as c:
        return {r[0] for r in c.execute("select version_num from alembic_version_core")}


def _tables(db: Path) -> set[str]:
    with sqlite3.connect(db) as c:
        return {r[0] for r in c.execute("select name from sqlite_master where type='table'")}


def _cols(db: Path, table: str) -> set[str]:
    with sqlite3.connect(db) as c:
        return {r[1] for r in c.execute(f"pragma table_info({table})")}


DOMAIN_TABLES = {"farmers", "farmer_organizations", "crops", "crop_varieties", "crop_registrations",
                 "crop_registration_history", "review_actions", "review_notifications", "media",
                 "conversation_sessions", "identity_documents", "messages"}
CORE_TABLES = {"users", "user_sessions", "auth_tokens", "buyers", "buyer_documents", "buyer_review_actions"}
OLD_TABLES = {"farms", "farmer_crops", "harvests", "farm_documents", "verifications", "conversations"}


# ------------------------------------------------------------------ one history, one head
def test_a_fresh_database_gets_every_table_and_one_head(tmp_path):
    db = tmp_path / "fresh.db"
    _ok(db, "upgrade", "head")
    assert DOMAIN_TABLES | CORE_TABLES <= _tables(db)
    assert _versions(db) == {HEAD}
    assert "alembic_version" not in _tables(db)
    _ok(db, "upgrade", "head")  # idempotent


def test_review_notifications_can_be_removed_and_added_again(tmp_path):
    db = tmp_path / "rn.db"
    _ok(db, "upgrade", "head")
    _ok(db, "downgrade", "0008")  # below the merge: both lines stay
    assert _versions(db) == {"core_0001", "0008"} and "review_notifications" not in _tables(db)
    _ok(db, "upgrade", "head")
    assert "review_notifications" in _tables(db) and _versions(db) == {HEAD}


def test_a_database_migrated_by_ezina_connect_is_adopted_without_running_anything_twice(tmp_path):
    """The state of a database before the move: ezina-connect's history at 0008 in `alembic_version`,
    ezina-core's own at core_0001 in `alembic_version_core`."""
    db = tmp_path / "old.db"
    _ok(db, "upgrade", "0008")
    _ok(db, "upgrade", "core_0001")
    with sqlite3.connect(db) as c:
        c.execute("delete from alembic_version_core where version_num = '0008'")
        c.execute("create table alembic_version (version_num varchar(32) not null primary key)")
        c.execute("insert into alembic_version values ('0008')")
        c.execute("insert into farmers (id, wa_id, consent_given, status, language, country, id_document_status, "
                  "selfie_status, opted_out, created_at, updated_at) values ('a', '+254700000001', 1, 'approved', "
                  "'en', 'KE', 'NOT_PROVIDED', 'NOT_PROVIDED', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    r = _alembic(db, "upgrade", "head")
    assert r.returncode == 0, r.stderr
    assert "adopted ezina-connect's migration history at revision 0008" in r.stderr
    assert "Running upgrade 0007 -> 0008" not in r.stderr and "-> 0001," not in r.stderr  # nothing re-run
    assert _versions(db) == {HEAD} and "alembic_version" not in _tables(db)
    with sqlite3.connect(db) as c:
        assert c.execute("select status from farmers").fetchall() == [("approved",)]  # data untouched


def test_an_unknown_legacy_revision_stops_before_changing_anything(tmp_path):
    db = tmp_path / "odd.db"
    with sqlite3.connect(db) as c:
        c.execute("create table alembic_version (version_num varchar(32) not null primary key)")
        c.execute("insert into alembic_version values ('9999')")
    r = _alembic(db, "upgrade", "head")
    assert r.returncode != 0 and "unknown revision '9999'" in r.stderr
    assert _tables(db) == {"alembic_version"}


# ------------------------------------------------------------------ the farmer line (formerly ezina-connect)
def test_the_farmer_line_reaches_the_new_schema_and_reverses(tmp_path):
    db = tmp_path / "fresh.db"
    _ok(db, "upgrade", "head")
    cols = _cols(db, "farmers")
    assert not (OLD_TABLES & _tables(db))
    assert {"status", "farmer_type", "address_text", "address_lat", "address_lng", "consent_text_version"} <= cols
    assert not ({"state", "district", "village"} & cols)
    _ok(db, "downgrade", "0008")
    _ok(db, "downgrade", "0006")
    assert OLD_TABLES <= _tables(db) and "crop_registrations" not in _tables(db)
    assert "registration_status" in _cols(db, "farmers")
    _ok(db, "upgrade", "head")
    assert DOMAIN_TABLES <= _tables(db)


def test_migration_0007_refuses_to_run_when_the_old_tables_have_rows(tmp_path):
    db = tmp_path / "busy.db"
    _ok(db, "upgrade", "head")
    _ok(db, "downgrade", "0008")
    _ok(db, "downgrade", "0006")
    with sqlite3.connect(db) as c:
        c.execute("insert into farmers (id, wa_id, consent_given, registration_status, verification_status, "
                  "id_document_status, selfie_status, opted_out, created_at, updated_at) values "
                  "('a', '+1', 0, 'IN_PROGRESS', 'NOT_SUBMITTED', 'NOT_PROVIDED', 'NOT_PROVIDED', 0, "
                  "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    r = _alembic(db, "upgrade", "head")
    assert r.returncode != 0 and "farmers (1 rows)" in r.stderr and "Nothing was changed" in r.stderr
    assert "registration_status" in _cols(db, "farmers") and "farm_documents" in _tables(db)  # untouched
    assert "0006" in _versions(db)
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from farmers").fetchone() == (1,)  # no data deleted


def test_migration_0008_refuses_when_a_farmer_still_has_a_county_and_runs_when_empty(tmp_path):
    db = tmp_path / "addr.db"
    _ok(db, "upgrade", "head")
    _ok(db, "downgrade", "0008")
    _ok(db, "downgrade", "0007")
    cols = _cols(db, "farmers")
    assert {"state", "district", "village"} <= cols and "address_text" not in cols
    with sqlite3.connect(db) as c:
        c.execute("insert into farmers (id, wa_id, consent_given, status, language, country, state, "
                  "id_document_status, selfie_status, opted_out, created_at, updated_at) values "
                  "('a', '+254700000001', 1, 'in_progress', 'en', 'KE', 'Nakuru', 'NOT_PROVIDED', 'NOT_PROVIDED', 0, "
                  "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    r = _alembic(db, "upgrade", "head")
    assert r.returncode != 0 and "0008" in r.stderr and "Nothing was changed" in r.stderr
    assert "0007" in _versions(db)
    with sqlite3.connect(db) as c:
        assert c.execute("select state from farmers").fetchone() == ("Nakuru",)  # no data deleted
        c.execute("update farmers set state = null")
    _ok(db, "upgrade", "head")  # nothing to lose: runs, the farmer row stays
    cols = _cols(db, "farmers")
    assert {"address_text", "address_lat", "address_lng"} <= cols and "state" not in cols
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from farmers").fetchone() == (1,)


NAME_COLS = {"name_check_status", "name_match_score", "extracted_name", "name_checked_at", "name_check_attempts"}
FACE_COLS = {
    "face_check_status", "face_compared_id_document_id", "face_verified", "face_distance", "face_threshold",
    "face_confidence_band", "face_liveness_passed", "face_found_id", "face_found_selfie", "face_model", "face_detector",
    "face_processing_ms", "face_warnings", "face_error_message", "face_check_attempts", "face_checked_at",
}


def _old_identity_table(db: Path, rows: list[tuple[str, str]]) -> None:
    with sqlite3.connect(db) as c:  # identity_documents as it was before the name / face checks
        c.execute("create table identity_documents (id CHAR(32) primary key, farmer_id CHAR(32), kind varchar(10), "
                  "status varchar(12), created_at datetime, updated_at datetime)")
        for rid, kind in rows:
            c.execute("insert into identity_documents (id, kind, status) values (?, ?, 'ACCEPTED')", (rid, kind))


def test_migration_0004_adds_the_name_check_columns_and_is_reversible(tmp_path):
    db = tmp_path / "old.db"
    _old_identity_table(db, [("a", "ID_FRONT")])
    _ok(db, "stamp", "0003")
    _ok(db, "upgrade", "0006")  # (0007 refuses to run while identity_documents has rows)
    assert NAME_COLS <= _cols(db, "identity_documents")
    with sqlite3.connect(db) as c:  # existing rows keep their data; the attempt counter starts at 0
        assert c.execute("select kind, name_check_status, name_check_attempts from identity_documents").fetchall() == [
            ("ID_FRONT", None, 0)]
    _ok(db, "downgrade", "0003")
    assert not NAME_COLS & _cols(db, "identity_documents")


def test_migration_0005_adds_the_face_columns_and_is_reversible(tmp_path):
    db = tmp_path / "old.db"
    _old_identity_table(db, [("a", "ID_FRONT"), ("b", "SELFIE")])
    _ok(db, "stamp", "0004")
    _ok(db, "upgrade", "0006")
    assert FACE_COLS <= _cols(db, "identity_documents")
    with sqlite3.connect(db) as c:
        assert c.execute("select kind, face_check_status, face_check_attempts from identity_documents order by id").fetchall() == [
            ("ID_FRONT", None, 0), ("SELFIE", None, 0)]
        c.execute("update identity_documents set face_check_status = 'MATCHED' where id = 'b'")  # a selfie may carry it
        with pytest.raises(sqlite3.IntegrityError):  # any other kind may not
            c.execute("update identity_documents set face_check_status = 'MATCHED' where id = 'a'")
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("update identity_documents set face_distance = 0.5 where id = 'a'")
        with pytest.raises(sqlite3.IntegrityError):  # and the status must be one of the enum values
            c.execute("update identity_documents set face_check_status = 'BOGUS' where id = 'b'")
    _ok(db, "downgrade", "0004")
    assert not FACE_COLS & _cols(db, "identity_documents")


def test_name_and_face_migrations_are_no_ops_on_a_fresh_database(tmp_path):
    db = tmp_path / "fresh.db"
    _ok(db, "upgrade", "head")
    assert NAME_COLS | {c for c in FACE_COLS if c not in ("face_distance", "face_liveness_passed", "face_detector")} \
        <= _cols(db, "identity_documents")
    _ok(db, "upgrade", "head")


# ------------------------------------------------------------------ core_0003: buying requests
BUYING = {"countries", "grades", "buying_requests", "buying_request_locations", "buying_request_history",
          "notification_events"}


def test_core_0003_fills_buyer_countries_seeds_and_widens_review_actions(tmp_path):
    db = tmp_path / "br.db"
    _ok(db, "upgrade", "core_0002")
    with sqlite3.connect(db) as c:  # the old review_actions (10 characters, farmer / crop only) and two buyers
        c.execute("drop table review_actions")
        c.execute("create table review_actions (id char(32) primary key, entity_type varchar(10) not null, "
                  "entity_id char(32) not null, action varchar(20) not null, note text, requested_fields json, "
                  "ops_user_id varchar(200), created_at datetime not null, "
                  "constraint ck_review_actions_entity_type check (entity_type IN ('farmer','crop')))")
        for uid, phone in (("u1", "+254712345678"), ("u2", "+26771234567")):
            c.execute("insert into users (id, email, first_name, last_name, role, is_active, failed_logins, "
                      "created_at, updated_at) values (?, ?, 'A', 'B', 'buyer', 1, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                      (uid, f"{uid}@x.co"))
            c.execute("insert into buyers (user_id, status, phone, created_at, updated_at) "
                      "values (?, 'verified', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (uid, phone))
    _ok(db, "upgrade", "head")
    assert BUYING <= _tables(db) and _versions(db) == {HEAD}
    with sqlite3.connect(db) as c:
        assert dict(c.execute("select user_id, country from buyers")) == {"u1": "KE", "u2": "BW"}
        assert [r[0] for r in c.execute("select code from countries order by sort_order")] == ["ZM", "KE", "IN", "BW"]
        assert [r[0] for r in c.execute("select code from grades order by sort_order")] == [
            "any", "grade_a", "grade_b", "grade_c", "other"]
        c.execute("insert into review_actions values ('r1', 'buying_request', 'x', 'approve', null, null, null, "
                  "CURRENT_TIMESTAMP)")  # the widened column and its check accept the new entity
    _ok(db, "upgrade", "head")  # idempotent: nothing seeded twice


def test_core_0003_downgrade_refuses_while_buying_requests_exist(tmp_path):
    db = tmp_path / "brd.db"
    _ok(db, "upgrade", "head")
    _ok(db, "downgrade", "core_0002")
    assert not (BUYING & _tables(db)) and "country" not in _cols(db, "buyers")
    _ok(db, "upgrade", "head")
    with sqlite3.connect(db) as c:
        c.execute("insert into users (id, email, first_name, last_name, role, is_active, failed_logins, created_at, "
                  "updated_at) values ('u1', 'u@x.co', 'A', 'B', 'buyer', 1, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
        c.execute("insert into buyers (user_id, status, created_at, updated_at) values ('u1', 'verified', "
                  "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
        c.execute("insert into crops (id, names_by_locale, aliases, active, sort_order, created_at, updated_at) "
                  "values ('maize', '{}', '[]', 1, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
        c.execute("insert into buying_requests (id, buyer_id, country, crop_id, variety_any, currency, payment_methods, "
                  "status, version, created_at, updated_at) values ('b1', 'u1', 'KE', 'maize', 0, 'KES', '[]', 'draft', 1, "
                  "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)")
    r = _alembic(db, "downgrade", "core_0002")
    assert r.returncode != 0 and "downgrade refused" in r.stderr
    # the empty later revisions (0005, 0004) were undone; 0003 refused and kept its tables
    assert "buying_requests" in _tables(db) and _versions(db) == {"core_0003"}


# ------------------------------------------------------------------ core_0004 / core_0005: matching and prices
MATCHING = {"admin_areas", "matches", "match_events", "matching_config", "config_changes", "match_triggers",
            "job_runs", "job_locks", "farmer_match_notifications"}
PRICES = {"price_observations", "price_stats", "market_data_imports"}
NOW = "CURRENT_TIMESTAMP"


def _buyer_with_request(c, location: str) -> None:
    c.execute(f"insert into users (id, email, first_name, last_name, role, is_active, failed_logins, created_at, "
              f"updated_at) values ('u1', 'u@x.co', 'A', 'B', 'buyer', 1, 0, {NOW}, {NOW})")
    c.execute(f"insert into buyers (user_id, status, country, created_at, updated_at) values ('u1', 'verified', 'KE', "
              f"{NOW}, {NOW})")
    c.execute(f"insert into crops (id, names_by_locale, aliases, active, sort_order, created_at, updated_at) "
              f"values ('maize', '{{}}', '[]', 1, 0, {NOW}, {NOW})")
    c.execute(f"insert into buying_requests (id, buyer_id, country, crop_id, variety_any, currency, payment_methods, "
              f"status, version, created_at, updated_at) values ('b1', 'u1', 'KE', 'maize', 0, 'KES', '[]', 'active', 1, "
              f"{NOW}, {NOW})")
    c.execute("insert into buying_request_locations (id, buying_request_id, location_text, sort_order) "
              "values ('l1', 'b1', ?, 0)", (location,))


def test_core_0004_seeds_areas_and_resolves_existing_locations(tmp_path):
    db = tmp_path / "m.db"
    _ok(db, "upgrade", "core_0003")
    with sqlite3.connect(db) as c:
        c.execute("drop table if exists farmer_match_notifications")  # as on a database built before the model
        _buyer_with_request(c, "Njoro")
    _ok(db, "upgrade", "head")
    assert (MATCHING | PRICES) <= _tables(db) and _versions(db) == {HEAD}
    assert "show_company_to_farmers" in _cols(db, "buyers")
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from admin_areas").fetchone()[0] == 402 + 126  # + Zambia (core_0006)
        assert c.execute("select count(*) from admin_areas where country='KE' and level=2").fetchone()[0] == 290
        assert c.execute("select admin_area_id from buying_request_locations").fetchone()[0] == "KE-32-02"
        assert c.execute("select show_company_to_farmers from buyers").fetchone()[0] == 0
    _ok(db, "upgrade", "head")  # nothing seeded twice
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from admin_areas").fetchone()[0] == 402 + 126


def test_core_0004_downgrade_refuses_while_matches_exist(tmp_path):
    db = tmp_path / "md.db"
    _ok(db, "upgrade", "head")
    _ok(db, "downgrade", "core_0003")
    assert not ((MATCHING | PRICES) & _tables(db)) and "admin_area_id" not in _cols(db, "buying_request_locations")
    _ok(db, "upgrade", "head")
    with sqlite3.connect(db) as c:
        _buyer_with_request(c, "Nakuru")
        c.execute(f"insert into farmers (id, wa_id, language, consent_given, status, id_document_status, selfie_status, "
                  f"opted_out, created_at, updated_at) values ('f1', '+254700000000', 'en', 1, 'approved', 'NOT_PROVIDED', "
                  f"'NOT_PROVIDED', 0, {NOW}, {NOW})")
        c.execute(f"insert into crop_registrations (id, farmer_id, crop_id, area_value, area_unit, area_hectares, "
                  f"variety_unknown, planting_month, expected_harvest_month, expected_qty_value, expected_qty_unit, "
                  f"expected_qty_kg, sale_qty_value, sale_qty_kg, status, version, created_at, updated_at) values "
                  f"('c1', 'f1', 'maize', 1, 'acre', 0.4, 0, '2026-09-01', '2027-01-01', 1, 'kg', 1, 1, 1, 'approved', 1, "
                  f"{NOW}, {NOW})")
        c.execute(f"insert into matches (id, crop_registration_id, buying_request_id, farmer_id, buyer_id, crop_id, score, "
                  f"score_breakdown, reasons, flags, status, crop_version, request_version, snapshot, version, created_at, "
                  f"updated_at) values ('m1', 'c1', 'b1', 'f1', 'u1', 'maize', 80, '{{}}', '[]', '[]', 'suggested', 1, 1, "
                  f"'{{}}', 1, {NOW}, {NOW})")
    r = _alembic(db, "downgrade", "core_0003")
    assert r.returncode != 0 and "downgrade refused" in r.stderr
    assert "matches" in _tables(db)


# ------------------------------------------------------------------ core_0006: Zambia
def test_core_0006_adds_zambia_first_with_its_provinces_and_districts_and_reverses(tmp_path):
    db = tmp_path / "zm.db"
    _ok(db, "upgrade", "core_0005")
    with sqlite3.connect(db) as c:  # a changed fact is put back from countries.yaml; `active` is left alone
        c.execute("update countries set timezone = 'UTC', active = 0 where code = 'KE'")
    _ok(db, "upgrade", "head")
    _ok(db, "upgrade", "head")  # safe to re-run
    with sqlite3.connect(db) as c:
        assert c.execute("select code, name, currency, currency_symbol, timezone, active from countries "
                         "order by sort_order limit 1").fetchone() == ("ZM", "Zambia", "ZMW", "K", "Africa/Lusaka", 1)
        assert c.execute("select timezone, active from countries where code = 'KE'").fetchone() == ("Africa/Nairobi", 0)
        levels = dict(c.execute("select level, count(*) from admin_areas where country = 'ZM' group by level"))
        assert levels == {1: 10, 2: 116}
        assert c.execute("select name, kind from admin_areas where id = 'ZM-09'").fetchone() == ("Lusaka Province", "province")
        assert c.execute("select name, parent_id from admin_areas where name = 'Chongwe'").fetchone() == ("Chongwe", "ZM-09")
        assert c.execute("select count(*) from admin_areas where country = 'ZM' and lat is null").fetchone()[0] == 0
    _ok(db, "downgrade", "core_0005")
    with sqlite3.connect(db) as c:
        assert c.execute("select count(*) from admin_areas where country = 'ZM'").fetchone()[0] == 0
        assert "ZM" not in {r[0] for r in c.execute("select code from countries")}
    assert "sort_order" not in _cols(db, "countries")
    _ok(db, "upgrade", "head")


# ------------------------------------------------------------------ core_0007: the ID name check's detail
def test_core_0007_adds_name_match_detail_and_reverses(tmp_path):
    db = tmp_path / "nm.db"
    _ok(db, "upgrade", "head")  # core_0001 builds from the models, so the column may already be there: no error
    assert "name_match_detail" in _cols(db, "identity_documents")
    _ok(db, "downgrade", "core_0006")
    assert "name_match_detail" not in _cols(db, "identity_documents")
    _ok(db, "upgrade", "head")  # added by core_0007 on a database that lacks it
    _ok(db, "upgrade", "head")  # safe to re-run
    assert "name_match_detail" in _cols(db, "identity_documents")
