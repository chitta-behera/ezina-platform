"""Price intelligence: units, percentiles, live periods of offers, aggregation (periods, areas, currencies, the
minimum-buyers rule, re-runs), insights for buyers / the internal API, and the market CSV import."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.database import utcnow
from app.jobs import price_job
from app.prices.models import PriceObservation, PriceStat
from app.prices.sources import live_intervals
from app.prices.stats import kg_per_unit, month_start, summary, weighted_quantile, week_start
from tests.test_buying_requests import as_user, buyer, seed
from tests.test_matching import TOKEN, active_request, seed_areas

TODAY = utcnow().date()


# ================================================================== pure
@pytest.mark.parametrize("unit,kg", [("kg", 1), ("KG", 1), ("g", 0.001), ("tonne", 1000), ("t", 1000),
                                      ("quintal", 100), ("bag_90kg", 90), ("90 kg bag", 90), ("crate of 12kg", 12),
                                      ("sack-50kg", 50), ("bunch", None), ("", None)])
def test_units(unit, kg):
    assert kg_per_unit(unit) == kg


def test_percentiles():
    vals = [(v, 1.0) for v in (1, 2, 3, 4)]
    s = summary(vals)
    assert (s["median"], s["p25"], s["p75"], s["min"], s["max"]) == (2.5, 1.5, 3.5, 1, 4)
    assert summary([(7.0, 1.0)])["median"] == 7
    assert weighted_quantile([(10, 1.0), (20, 1.0), (30, 1.0)], 0.5) == 20
    # a deal counted twice pulls the median towards it
    assert weighted_quantile([(10, 1.0), (20, 1.0), (30, 2.0)], 0.5) > 20


def test_live_periods_of_an_offer():
    def h(day, change, to):
        return SimpleNamespace(created_at=datetime(2026, 11, day, 12, tzinfo=__import__("datetime").UTC),
                               change_type=change, to_status=to, data_json={"price_min_per_kg": day})
    hist = [h(1, "submit", "pending_review"), h(2, "approve", "active"), h(5, "pause", "paused"),
            h(6, "resume", "active"), h(9, "submit", "pending_review"), h(12, "approve", "active"),
            h(20, "cancel", "cancelled")]
    ivs = live_intervals(hist, None, date(2026, 12, 1))
    assert [(i.start.day, i.end.day, i.snapshot["price_min_per_kg"]) for i in ivs] == [(2, 9, 2), (12, 20, 12)]
    still = live_intervals(hist[:2], datetime(2026, 11, 15, tzinfo=__import__("datetime").UTC), date(2026, 12, 1))
    assert [(i.start.day, i.end.day) for i in still] == [(2, 15)]  # until it expired


# ================================================================== aggregation
@pytest.fixture
async def market(env):
    env.c.settings.core_internal_token = SecretStr(TOKEN)
    await seed_areas(env)
    await seed(env)
    return env


async def offers_from(env, n: int, start: int = 0, **over):
    for i in range(start, start + n):
        email = f"buyer{i}@agro.co.ke"
        await buyer(env, email=email, phone=f"+25471234{i:04d}")
        await active_request(env, email=email, price_min=str(9 + i), price_max=str(11 + i), **over)


async def aggregate(env) -> dict:
    return await price_job(TODAY - timedelta(days=35), TODAY)(env.c)


async def stats(env, **where) -> list[PriceStat]:
    async with env.c.db.sessionmaker() as s:
        stmt = select(PriceStat)
        for k, v in where.items():
            stmt = stmt.where(getattr(PriceStat, k) == v)
        return list((await s.execute(stmt)).scalars())


async def test_offers_are_published_only_with_three_buyers(market):
    env = market
    await offers_from(env, 2)
    await aggregate(env)
    (st,) = await stats(env, source="offers", area_key="KE-32", period_type="month", grade="any")
    assert (st.published, st.n_buyers, st.n_obs, st.currency) == (False, 2, 2, "KES")
    assert await stats(env, source="combined", area_key="KE-32") == []  # nothing publishable
    await as_user(env, "buyer0@agro.co.ke")
    r = (await env.client.get("/api/buyer/price-insights", params={"crop_id": "maize", "location": "Njoro"})).json()
    assert r == {"available": False, "text": "Not enough data", "message": "Not enough data"}
    await offers_from(env, 1, start=2)
    await aggregate(env)
    (st,) = await stats(env, source="offers", area_key="KE-32", period_type="month", grade="any")
    assert (st.published, st.n_buyers) == (True, 3) and float(st.median) == 11.0  # midpoints 10, 11, 12
    assert (float(st.p25), float(st.p75), float(st.min), float(st.max)) == (10.25, 11.75, 10, 12)  # midpoint method
    await as_user(env, "buyer0@agro.co.ke")
    r = (await env.client.get("/api/buyer/price-insights", params={"crop_id": "maize", "location": "Njoro"})).json()
    assert r["available"] and r["area_name"] == "Nakuru" and r["median"] == 11.0  # Njoro → its county
    assert r["text"] == "Recent prices for Maize in Nakuru: median KSh 11.00/kg (from 3 buyers)"
    assert "buyer_id" not in str(r) and "buyer0" not in str(r)


async def test_groups_by_period_area_grade_and_country(market):
    env = market
    await offers_from(env, 3)
    out = await aggregate(env)
    assert out["rebuilt"]["offers"] == 3 and out["rebuilt"]["deals"] == 0
    month = await stats(env, source="offers", period_type="month", period_start=month_start(TODAY))
    week = await stats(env, source="offers", period_type="week", period_start=week_start(TODAY))
    keys = {(s.grade, s.area_key, s.area_level) for s in month}
    assert keys == {(g, a, lvl) for g in ("any", "grade_a") for a, lvl in (("*", 0), ("KE-32", 1))}
    assert len(week) == len(month)
    # re-running gives the same rows, no duplicates
    n = len(await stats(env))
    await aggregate(env)
    assert len(await stats(env)) == n
    async with env.c.db.sessionmaker() as s:
        assert (await s.execute(select(func.count()).select_from(PriceObservation))).scalar_one() == 3


async def test_currencies_are_never_mixed(market):
    env = market
    await offers_from(env, 3)
    for i in range(3):
        email = f"ravi{i}@agro.in"
        await buyer(env, email=email, country="IN", phone=f"+9198765{i:05d}")
        await active_request(env, email=email, locations=["Punjab"], price_min="20", price_max="24")
    await aggregate(env)
    ke = await stats(env, source="offers", country="KE", area_key="*", period_type="month", grade="any")
    inn = await stats(env, source="offers", country="IN", area_key="*", period_type="month", grade="any")
    assert [(s.currency, float(s.median)) for s in ke] == [("KES", 11.0)]
    assert [(s.currency, float(s.median)) for s in inn] == [("INR", 22.0)]


CSV = """country,market,crop,variety_grade,unit,price,currency,date
KE,Njoro,Maize,Grade A,bag_90kg,4500,KES,{d}
KE,Nakuru,maize,,kg,52.5,KES,{d}
IN,Punjab,maize,,quintal,2200,INR,{d}
KE,Nakuru,maize,,kg,50,INR,{d}
XX,Nakuru,maize,,kg,50,KES,{d}
KE,Nakuru,wheat,,kg,50,KES,{d}
KE,Nakuru,maize,,bunch,50,KES,{d}
KE,Nakuru,maize,,kg,-3,KES,{d}
KE,Nakuru,maize,,kg,50,KES,yesterday
KE,Nakuru,maize,,kg,50,KES,{future}
"""


async def test_market_csv_import(market):
    env = market
    await env.staff()
    data = CSV.format(d=TODAY.isoformat(), future=(TODAY + timedelta(days=5)).isoformat()).encode()
    r = await env.client.post("/api/admin/market-data/imports", files={"file": ("prices.csv", data, "text/csv")})
    assert r.status_code == 201, r.text
    imp = r.json()
    assert (imp["rows_total"], imp["rows_imported"], imp["status"]) == (10, 3, "done")
    assert [(e["row"], e["field"]) for e in imp["errors"]] == [
        (5, "currency"), (6, "country"), (7, "crop"), (8, "unit"), (9, "price"), (10, "date"), (11, "date")]
    async with env.c.db.sessionmaker() as s:
        obs = (await s.execute(select(PriceObservation).order_by(PriceObservation.price_per_kg))).scalars().all()
    assert [(o.country, o.grade, o.admin_area_id, float(o.price_per_kg)) for o in obs] == [
        ("IN", "any", "IN-PB", 22.0), ("KE", "grade_a", "KE-32-02", 50.0), ("KE", "any", "KE-32", 52.5)]
    bad = await env.client.post("/api/admin/market-data/imports", files={"file": ("x.csv", b"crop,price\nmaize,1\n", "text/csv")})
    assert bad.status_code == 422 and "Missing columns" in bad.json()["detail"]["message"]
    # market figures are published (no buyer data); the combined figure uses them
    await aggregate(env)
    (m,) = await stats(env, source="market", country="KE", area_key="KE-32", period_type="month", grade="any")
    assert m.published and m.n_obs == 2 and float(m.median) == 51.25
    r = (await env.client.get("/api/admin/price-stats", params={"country": "KE", "crop": "maize", "area": "KE-32"})).json()
    assert {i["source"] for i in r["items"]} == {"market", "combined"}
    # deleting the import removes its prices
    r = await env.client.delete(f"/api/admin/market-data/imports/{imp['id']}")
    assert r.json()["observations_removed"] == 3 and r.json()["status"] == "deleted"


async def test_unpublished_offers_stay_out_of_the_combined_figure(market):
    env = market
    await offers_from(env, 2)  # 2 buyers: not publishable
    await env.staff()
    data = f"country,market,crop,unit,price,currency,date\nKE,Nakuru,maize,kg,40,KES,{TODAY}\n".encode()
    await env.client.post("/api/admin/market-data/imports", files={"file": ("p.csv", data, "text/csv")})
    await aggregate(env)
    (c,) = await stats(env, source="combined", area_key="KE-32", period_type="month", grade="any")
    assert float(c.median) == 40 and c.source_counts == {"market": 1} and c.n_buyers == 0


async def test_internal_prices_for_connect(market):
    env = market
    await offers_from(env, 3)
    await aggregate(env)
    env.client.cookies.clear()
    url = "/internal/prices"
    assert (await env.client.get(url, params={"crop": "maize", "country": "KE"})).status_code == 401
    h = {"Authorization": f"Bearer {TOKEN}"}
    r = (await env.client.get(url, params={"crop": "Maize", "country": "ke", "area": "Njoro"}, headers=h)).json()
    assert r["available"] and r["median"] == 11.0 and r["area_name"] == "Nakuru"
    assert (await env.client.get(url, params={"crop": "rice", "country": "KE"}, headers=h)).status_code == 404
    env.c.settings.core_internal_token = SecretStr("")
    assert (await env.client.get(url, params={"crop": "maize", "country": "KE"}, headers=h)).status_code == 404
