"""Smoke tests against the real API. The app API, the token request and the
param sets are reverse-engineered, so these are what notices willhaben changing
them; they only run with WILLHABEN_LIVE=1 (the scheduled CI job sets it)."""

import os

import httpx
import pytest

from willhaben import api

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not os.environ.get("WILLHABEN_LIVE"), reason="set WILLHABEN_LIVE=1 to hit the real API"),
]


@pytest.fixture(autouse=True)
async def fresh_client(monkeypatch):
    """api.client binds to the first event loop it runs on, and every test
    gets its own loop; so does the token lock."""
    client = httpx.AsyncClient(http2=True)
    monkeypatch.setattr(api, "client", client)
    monkeypatch.setattr(api, "_app_token_lock", api.asyncio.Lock())
    monkeypatch.setattr(api, "_filters_cache", {})
    yield
    await client.aclose()


async def test_marketplace_search_detail_and_seller(call):
    result = await call("search_willhaben", keyword="iPhone 13", category=2722, rows=3)
    assert result["rows_found"] > 0 and result["results"]
    ad_id = result["results"][0]["id"]
    detail = await call("get_ad_detail", ad_id=ad_id)
    assert detail["title"] and detail["description"]
    seller = await call("get_ad_seller", ad_id=ad_id)
    assert seller["type"] in ("private", "dealer")


async def test_filtered_search_pages_on(call):
    result = await call("search_willhaben", keyword="iPhone 13", category=2722, require=["128gb"],
                        exclude=["pro", "max", "mini"], title_only=True, rows=3)
    assert len(result["results"]) == 3


async def test_cars_and_property(call):
    cars = await call("search_autos", make="BMW", model="3er", price_to=15000, rows=3)
    assert all(car["model"] == "3er-Reihe" for car in cars["results"]) and cars["results"]
    flats = await call("search_immobilien", property_type="Wohnung mieten", area="wien", rows=3)
    assert flats["results"]
    models = await call("list_car_models", make="BMW")
    assert models["count"] > 10


async def test_pages_do_not_overlap(call):
    args = {"keyword": "RTX 3070", "exclude": ["ti", "laptop"], "sort_by": "price_desc", "rows": 7}
    first = await call("search_willhaben", **args)
    second = await call("search_willhaben", **args, offset=first["next_offset"])
    assert not {h["id"] for h in first["results"]} & {h["id"] for h in second["results"]}
    assert second["results"]


async def test_no_paid_ad_among_private_cars(call):
    cars = await call("search_autos", make="Škoda", model="Octavia", dealer="Privat", sort_by="price_asc", rows=10)
    assert [c["seller"] for c in cars["results"]] == ["privat"] * 10
    prices = [c["price_amount"] for c in cars["results"]]
    assert prices == sorted(prices)


async def test_car_and_flat_details_carry_the_key_figures(call):
    car = (await call("search_autos", make="VW", rows=1))["results"][0]
    assert "Kilometerstand" in (await call("get_ad_detail", ad_id=car["id"]))["attributes"]
    flat = (await call("search_immobilien", property_type="Wohnung mieten", area="wien", rows=1))["results"][0]
    assert "Wohnfläche" in (await call("get_ad_detail", ad_id=flat["id"]))["attributes"]


async def test_brand_lookup(call):
    brands = await call("search_brands", category=2722, term="")
    assert "count" in brands


async def test_category_filters_and_handover_narrow_a_search(call):
    storage = (await call("get_category_filters", category=2722))["filters"]["Speicherkapazität"]
    assert storage["128 GB"] > 100
    everything = await call("search_willhaben", keyword="iPhone 13", category=2722)
    narrowed = await call("search_willhaben", keyword="iPhone 13", category=2722, filters=["128 GB"],
                          handover="versand", rows=10)
    assert 0 < narrowed["rows_found"] < everything["rows_found"]
    assert all(hit["ships"] for hit in narrowed["results"])
    detail = await call("get_ad_detail", ad_id=narrowed["results"][0]["id"])
    assert "Versand" in detail["handover"] and detail["attributes"]["Speicherkapazität"] == "128 GB"


@pytest.mark.parametrize("category, size", [("Damenmode", {"clothing_size": "38"}), ("Damenmode", {"shoe_size": "38"}),
                                            ("Herrenmode", {"shoe_size": "43"}), ("Herrenmode", {"clothing_size": "M"})])
async def test_sizes_find_something(call, category, size):
    assert (await call("search_willhaben", category=category, **size))["rows_found"] > 1000


async def test_brand_name_price_stats_and_other_ads(call):
    result = await call("search_willhaben", category="Notebooks", brand="Lenovo", seller="haendler",
                        price_stats=True, rows=1)
    stats = result["price_stats"]
    assert stats["min"] <= stats["p25"] <= stats["median"] <= stats["p75"] <= stats["max"]
    seller = await call("get_ad_seller", ad_id=result["results"][0]["id"], ads=3)
    assert seller["ads_total"] >= 1 and "other_ads" in seller
