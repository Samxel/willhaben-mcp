"""Car search: the paid listing is dropped, makes and models are named."""

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from samples import car, page_of, search
from willhaben import autos

pytestmark = pytest.mark.anyio

AUTOS = "/restapi/v2/search/atz/3/2"


@pytest.fixture
def bmw(wh):
    wh.on("app-aggregator.willhaben.at", AUTOS, {"filterContainer": {"queryParameterName": "CAR_MODEL/MODEL",
          "options": [{"value": "1042", "label": "3er-Reihe"}, {"value": "1055", "label": "X3"}]}})
    return wh


async def test_the_paid_listing_on_top_is_dropped_and_replaced(bmw, call):
    ads = [car(1, "BMW 330d Touring", price=48880, product_id=305, REFERER="pp")]
    bmw.on("ad-search.willhaben.at", AUTOS, paged(ads + [car(i, "BMW 320d", price=6999) for i in range(2, 9)]))
    first = await call("search_autos", make="BMW", rows=3)
    assert [r["id"] for r in first["results"]] == ["2", "3", "4"]
    second = await call("search_autos", make="BMW", rows=3, offset=first["next_offset"])
    assert [r["id"] for r in second["results"]] == ["5", "6", "7"]


@pytest.mark.parametrize("name, make_id", [("Volkswagen", "1065"), ("VW", "1065"), ("mercedes", "1036"),
                                           ("Mercedes Benz", "1036"), ("Cupra", "10026")])
def test_a_make_resolves_by_its_everyday_name(name, make_id):
    assert autos.resolve_make(name) == make_id


async def test_the_make_list_finds_an_everyday_name(call):
    assert "VW" in [m["label"] for m in (await call("list_car_makes", query="Volkswagen"))["makes"]]


async def test_hits_name_make_and_model(bmw, call):
    bmw.on("ad-search.willhaben.at", AUTOS, search([car(1, "BMW X3 xDrive20d", price=56900, model="X3")]))
    hit = (await call("search_autos", make="BMW"))["results"][0]
    assert (hit["make"], hit["model"], hit["year"]) == ("BMW", "X3", 2015)
    # the hit carries the name, so no model list is fetched for it
    assert len(bmw.sent(AUTOS)) == 1


def paged(ads):
    return lambda request: page_of(ads, request)


async def test_exclude_and_require_page_on_until_enough_cars_pass(bmw, call):
    ads = ([car(i, "BMW 320d Motorschaden", price=3000) for i in range(55)]
           + [car(100, "BMW 320d", price=8000, body="Pickerl neu, Scheckheft"),
              car(101, "RESERVIERT BMW 320d", price=8000, body="Scheckheft gepflegt"),
              car(102, "BMW 318d", price=7000, body="Scheckheft")])
    bmw.on("ad-search.willhaben.at", AUTOS, paged(ads))
    result = await call("search_autos", make="BMW", exclude=["motorschaden"], require=["scheckheft"],
                        hide_reserved=True, rows=2)
    assert [r["id"] for r in result["results"]] == ["100", "102"]
    assert result["scanned"] == 58 and not result["has_more"]


async def test_the_make_list_holds_no_models(call):
    assert (await call("list_car_makes", query="golf"))["count"] == 0
    with pytest.raises(ToolError, match="a model goes into 'model'"):
        autos.resolve_make("Golf")
