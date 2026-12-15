"""Zambia, the pilot country: the country file, the countries table and API, phone and TPIN checks, ZMW prices,
Africa/Lusaka day boundaries, provinces / districts in place matching and market prices."""
from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import countries as sync
from app.buying import rules
from app.buying.models import Country
from app.buying.views import price_text
from app.geo.resolve import AreaIndex, load_csv
from app.matching.rules import CropSide, RequestSide, location
from app.prices.models import PriceObservation
from ezina_domain import countries as C
from tests.test_buyer_and_staff import BUSINESS, PDF, PROFILE
from tests.test_matching import seed_areas
from tests.test_prices import market, seed  # noqa: F401  (fixture)

ZM_PROFILE = {**PROFILE, "phone": "+260 971 234 567"}


# ------------------------------------------------------------------ the country file
def test_zambia_is_first_and_the_default_and_the_others_still_load():
    assert [c.code for c in C.all_countries()] == ["ZM", "KE", "IN", "BW"]
    z = C.default()
    assert (z.code, z.currency.code, z.currency.symbol, z.currency.decimals, z.timezone, z.languages) == (
        "ZM", "ZMW", "K", 2, "Africa/Lusaka", ("en",))
    assert z.admin_levels == ("province", "district") and z.buyer.tax_id_label == "TPIN"
    assert C.get("ke").currency.code == "KES" and C.get("XX") is None


def test_a_broken_country_file_is_refused_with_a_clear_message():
    with pytest.raises(C.ConfigError, match="default"):
        C.parse({"default": "XX", "farmer_fallback": "KE", "countries": [
            {"code": "KE", "name": "Kenya", "calling_code": "254", "phone_example": "+254",
             "currency": {"code": "KES", "symbol": "KSh"}, "timezone": "Africa/Nairobi"}]})
    with pytest.raises(C.ConfigError, match="ZM"):
        C.parse({"default": "ZM", "countries": [{"code": "ZM", "name": "Zambia", "calling_code": "260",
                                                 "phone_example": "x", "currency": {"code": "ZMW", "symbol": "K"},
                                                 "timezone": "Africa/Nowhere"}]})


@pytest.mark.parametrize("value,ok", [("1000000000", True), ("1000 000 000", True), ("100000000", False),
                                      ("10000000000", False), ("100000000A", False), ("", False)])
def test_tpin_is_ten_digits(value, ok):
    assert (C.check_tax_id("ZM", value) is None) is ok
    assert C.check_tax_id("KE", value) is None  # no format for the other countries


@pytest.mark.parametrize("phone,ok", [("+260971234567", True), ("+260771234567", True), ("+26097123456", False),
                                      ("+2609712345678", False), ("+254712345678", True)])
def test_zambian_numbers_have_nine_digits(phone, ok):
    assert (C.check_phone(phone) is None) is ok


def test_prices_in_kwacha():
    assert price_text("K", Decimal("10.5"), Decimal("10.5"), "kg") == "K10.50/kg"
    assert price_text("K", Decimal("450"), Decimal("500"), "bag") == "K450.00–K500.00/bag"
    assert rules.kg_per_unit("bag", Decimal("50")) == Decimal("50")  # a 50 kg bag: K500/bag is K10.00/kg


# ------------------------------------------------------------------ Africa/Lusaka (UTC+2, no daylight saving)
def test_expiry_and_today_use_lusaka_time():
    f = rules.Fields(frequency="one_time", delivery_date_from=date(2027, 3, 10), delivery_date_to=date(2027, 3, 12))
    assert rules.expires_at(f, "Africa/Lusaka") == datetime(2027, 3, 12, 22, 0, tzinfo=UTC)  # midnight in Lusaka
    late = datetime(2027, 3, 12, 22, 30, tzinfo=UTC)  # 00:30 on the 13th in Lusaka, still the 12th in UTC
    assert rules.local_today("Africa/Lusaka", late) == date(2027, 3, 13)
    assert rules.local_today("Africa/Nairobi", datetime(2027, 3, 12, 20, 30, tzinfo=UTC)) == date(2027, 3, 12)
    july = rules.Fields(frequency="one_time", delivery_date_from=date(2027, 7, 1))
    assert rules.expires_at(july, "Africa/Lusaka").hour == 22  # the same offset all year


def test_the_nightly_jobs_run_on_lusaka_time_by_default():
    from app.config import Settings
    from app.jobs import nightly_due_since
    assert Settings().core_nightly_timezone == "Africa/Lusaka"
    assert nightly_due_since(datetime(2027, 3, 12, 0, 30, tzinfo=UTC), 2, "Africa/Lusaka") is not None  # 02:30


# ------------------------------------------------------------------ the countries table and API
async def test_the_table_follows_the_country_file_and_keeps_active(env):
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(Country(code="KE", name="Kenia", currency="KES", currency_symbol="KSh", timezone="UTC", active=False))
    async with env.c.db.sessionmaker() as s, s.begin():
        assert await sync.sync(s) == 4
    async with env.c.db.sessionmaker() as s, s.begin():
        assert await sync.sync(s) == 0  # nothing left to change
        rows = (await s.execute(select(Country).order_by(Country.sort_order))).scalars().all()
    assert [(r.code, r.currency, r.currency_symbol, r.timezone) for r in rows] == [
        (c.code, c.currency.code, c.currency.symbol, c.timezone) for c in C.all_countries()]
    assert next(r for r in rows if r.code == "KE").active is False and rows[0].name == "Zambia"


async def test_countries_api_lists_zambia_first_as_the_default(env):
    async with env.c.db.sessionmaker() as s, s.begin():
        await sync.sync(s)
    await env.verified_buyer()
    r = (await env.client.get("/api/reference/countries")).json()
    assert r["default"] == "ZM" and [c["code"] for c in r["items"]] == ["ZM", "KE", "IN", "BW"]
    z = r["items"][0]
    assert (z["currency"], z["currency_symbol"], z["timezone"], z["default"], z["pilot"]) == (
        "ZMW", "K", "Africa/Lusaka", True, True)
    assert (z["tax_id_label"], z["registration_label"], z["admin_levels"]) == (
        "TPIN", "PACRA registration number", ["province", "district"])


# ------------------------------------------------------------------ buyers
async def test_zambian_buyer_needs_nine_digits_and_a_ten_digit_tpin(env):
    await env.verified_buyer()
    r = await env.client.put("/api/buyer/profile", json={**ZM_PROFILE, "phone": "+260 97 123 456"})
    assert r.status_code == 422 and "9 digits after +260" in r.json()["detail"]["message"]
    assert (await env.client.put("/api/buyer/profile", json=ZM_PROFILE)).status_code == 200
    assert (await env.client.get("/api/buyer")).json()["profile"]["phone"] == "+260971234567"
    r = await env.client.put("/api/buyer/business", json={**BUSINESS, "tax_id": "P051234567Z"})
    assert r.status_code == 422 and r.json()["detail"] == {"field": "tax_id",
                                                           "message": "Please enter your TPIN: 10 digits, issued by ZRA."}
    assert (await env.upload("registration_certificate", PDF, "pacra.pdf", "application/pdf")).status_code == 201
    r = await env.client.put("/api/buyer/business", json={**BUSINESS, "registration_number": "120190012345",
                                                         "tax_id": "1000000000", "submit": True})
    assert r.status_code == 200, r.text


async def test_a_kenyan_buyer_keeps_a_free_text_tax_id(env):
    await env.verified_buyer()
    assert (await env.client.put("/api/buyer/profile", json=PROFILE)).status_code == 200
    assert (await env.client.put("/api/buyer/business", json=BUSINESS)).status_code == 200


# ------------------------------------------------------------------ provinces and districts
def zm_index() -> AreaIndex:
    return AreaIndex.build([a for a in load_csv() if a.country == "ZM"])


def test_ten_provinces_and_116_districts_with_points():
    zm = [a for a in load_csv() if a.country == "ZM"]
    assert len([a for a in zm if a.level == 1]) == 10 and len([a for a in zm if a.level == 2]) == 116
    assert all(a.lat is not None and -18.5 < a.lat < -8 and 21.5 < a.lng < 34 for a in zm)  # inside Zambia
    ids = {a.id for a in zm}
    assert all(a.parent_id in ids for a in zm if a.level == 2)


@pytest.mark.parametrize("text,expected", [
    ("Chongwe, Lusaka Province", "Chongwe"),
    ("Kafue, Lusaka Province", "Kafue"),  # not Lusaka district, which is only part of "Lusaka Province"
    ("Lusaka", "Lusaka"),  # the district
    ("Central", "Central Province"),  # typed on its own, a province
    ("Plot 9, Central Market, Chongwe", "Chongwe"),  # "Central" inside an address is not the province
    ("Southern Province", "Southern Province"),
    ("Choma", "Choma"),
])
def test_zambian_places_resolve(text, expected):
    ix = zm_index()
    assert (ix.match_text(text, "ZM") or ix.find_in(text, "ZM")).name == expected


def _sides(ix, farm: str, wants: list[str]):
    c = CropSide(id=1, crop_id="maize", country="ZM", harvest_month=date(2027, 4, 1), sale_qty_kg=1000,
                 area=ix.find_in(farm, "ZM"))
    r = RequestSide(id=2, crop_id="maize", country="ZM", start=date(2027, 3, 1), end=date(2027, 6, 30), min_kg=500,
                    max_kg=5000, areas=[(w, ix.match_text(w, "ZM")) for w in wants])
    return c, r


def test_matching_scores_the_district_then_the_province():
    ix = zm_index()
    score, why, _ = location(*_sides(ix, "Chongwe, Lusaka Province", ["Chongwe"]), ix, 80)
    assert (score, why) == (1.0, "Same district (Chongwe)")
    score, why, _ = location(*_sides(ix, "Chongwe, Lusaka Province", ["Lusaka Province"]), ix, 80)
    assert (score, why) == (1.0, "In Lusaka Province (Chongwe)")
    score, why, _ = location(*_sides(ix, "Chongwe, Lusaka Province", ["Kafue"]), ix, 0)
    assert score < 1.0 and why == "Same province (Lusaka Province), near Kafue"
    score, _, _ = location(*_sides(ix, "Choma, Southern Province", ["Chongwe"]), ix, 0)
    assert score < 0.5  # another province


# ------------------------------------------------------------------ market prices
async def test_zambian_market_prices_import_in_kwacha_only(market):  # noqa: F811
    env = market
    async with env.c.db.sessionmaker() as s, s.begin():
        await sync.sync(s)
    await env.staff()
    d = date.today().isoformat()
    data = (f"country,market,crop,variety_grade,unit,price,currency,date\n"
            f"ZM,Chongwe,maize,,bag_50kg,250,ZMW,{d}\n"
            f"ZM,Choma,maize,,kg,5.5,KES,{d}\n").encode()
    r = await env.client.post("/api/admin/market-data/imports", files={"file": ("zm.csv", data, "text/csv")})
    assert r.status_code == 201, r.text
    imp = r.json()
    assert imp["rows_imported"] == 1 and imp["errors"][0]["message"] == "Zambia prices must be in ZMW (got 'KES')."
    async with env.c.db.sessionmaker() as s:
        o = (await s.execute(select(PriceObservation))).scalar_one()
    assert (o.country, o.currency, o.admin_area_id, float(o.price_per_kg)) == ("ZM", "ZMW", "ZM-09-03", 5.0)
    bad = await env.client.post("/api/admin/market-data/imports",
                                files={"file": ("x.csv", f"country,market,crop,variety_grade,unit,price,currency,date\n"
                                                         f"XX,A,maize,,kg,1,ZMW,{d}\n".encode(), "text/csv")})
    assert "use ZM, KE, IN, BW" in bad.json()["errors"][0]["message"]
