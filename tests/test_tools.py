"""The tools end to end through an MCP client, against a fake willhaben."""

import httpx
import pytest

from samples import ad, car, detail, flat, search

pytestmark = pytest.mark.anyio

SEARCH = "/restapi/v2/search/atz/seo/kaufen-und-verkaufen/marktplatz"
AUTOS = "/restapi/v2/search/atz/3/2"
IMMO = "/restapi/v2/search/atz/2/"
DETAIL = "/atdetail/v1/"


def paged(ads):
    """A search endpoint that serves `ads` by the request's offset and rows."""
    def respond(request):
        offset, rows = int(request.url.params["offset"]), int(request.url.params["rows"])
        return search(ads[offset:offset + rows], rows_found=len(ads))
    return respond


async def test_search_summarizes_hits(wh, call):
    wh.on("ad-search.willhaben.at", SEARCH, search([ad(1, "iPhone 13 128GB", price=350, body="Top Zustand")],
                                                    rows_found=4373))
    result = await call("search_willhaben", keyword="iPhone 13")
    hit = result["results"][0]
    assert (hit["id"], hit["price_amount"], hit["seller"]) == ("1", 350.0, "privat")
    assert "status" not in hit and hit["url"] == "https://www.willhaben.at/iad/object?adId=1"
    assert (result["rows_found"], result["has_more"]) == (4373, True)
    sent = wh.sent(SEARCH)[0].url.params
    assert (sent["keyword"], sent["rows"]) == ("iPhone 13", "4")


async def test_filters_page_on_until_enough_matches(wh, call):
    ads = ([ad(i, "iPhone 13 Pro 128GB", price=500) for i in range(60)]
           + [ad(100 + i, "iPhone 13", price=300, body="128 GB, Akku 90%") for i in range(3)])
    wh.on("ad-search.willhaben.at", SEARCH, paged(ads))
    result = await call("search_willhaben", keyword="iPhone 13", category=2722, require=["128gb"],
                        exclude=["pro"], title_only=True, rows=3)
    assert [r["id"] for r in result["results"]] == ["100", "101", "102"]
    assert result["scanned"] == 63
    assert wh.sent(SEARCH)[0].url.params["ATTRIBUTE_TREE"] == "2722"


async def test_handover_filter_reads_the_detail(wh, call):
    wh.on("ad-search.willhaben.at", SEARCH, search([ad(1, "iPhone 13", price=300), ad(2, "iPhone 13", price=310)]))
    wh.on("publicapi.willhaben.at", DETAIL + "1", detail(1, "iPhone 13", handover="Selbstabholung"))
    wh.on("publicapi.willhaben.at", DETAIL + "2", detail(2, "iPhone 13", handover="Selbstabholung, Versand"))
    result = await call("search_willhaben", keyword="iPhone 13", handover="versand", rows=1)
    assert [r["id"] for r in result["results"]] == ["2"]
    assert result["detail_lookups"] == 2
    assert wh.sent("/atdetail/v1/1")[0].headers["x-wh-application-token"] == "test-token"


async def test_out_of_detail_lookups_the_next_page_starts_at_the_unchecked_ad(wh, call, monkeypatch):
    from willhaben import server as main
    monkeypatch.setattr(main, "MAX_DETAIL_LOOKUPS", 2)
    ads = [ad(i, "iPhone 13", price=300) for i in range(5)]
    wh.on("ad-search.willhaben.at", SEARCH, paged(ads))
    wh.on("publicapi.willhaben.at", DETAIL, detail(0, "iPhone 13", handover="Selbstabholung"))
    result = await call("search_willhaben", keyword="iPhone 13", handover="versand", rows=1)
    assert (result["results"], result["detail_lookups"]) == ([], 2)
    # ads 0 and 1 were checked, ad 2 was not, so paging resumes there
    assert result["next_offset"] == 2


async def test_detail_recovers_a_truncated_description(wh, call):
    short = "x" * 590
    wh.on("publicapi.willhaben.at", DETAIL, detail(7, "iPhone 13", description=short))
    page = ('<html><script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{"advertDetails":'
            '{"attributes":{"attribute":[{"name":"DESCRIPTION","values":["' + "y" * 900 + '<br/>Ende"]}]}}}}}'
            '</script></html>')
    wh.on("www.willhaben.at", "/iad/object", httpx.Response(200, text=page))
    result = await call("get_ad_detail", ad_id="7")
    assert result["description"].startswith("y" * 900) and result["description"].endswith("Ende")
    assert (result["ships"], result["pickup_only"]) == (True, False)


async def test_images_come_back_as_image_content(wh):
    from mcp import Client
    from willhaben import server as main
    wh.on("publicapi.willhaben.at", DETAIL, detail(7, "iPhone 13", images=3))
    wh.on("cache.willhaben.at", "/mmo/", httpx.Response(200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"}))
    async with Client(main.mcp) as client:
        result = await client.call_tool("get_ad_images", {"ad_id": "7", "max_images": 2})
        await client.call_tool("get_ad_images", {"ad_id": "7", "max_images": 1, "detail": "high"})
    assert [b.type for b in result.content] == ["text", "image", "image"]
    # the 300x400 gallery size by default, the original only when asked for
    assert [r.url.path for r in wh.sent("/mmo/")] == ["/mmo/7_0_hoved.jpg", "/mmo/7_1_hoved.jpg", "/mmo/7_0.jpg"]


async def test_images_page_with_offset(wh):
    from mcp import Client
    from willhaben import server as main
    wh.on("publicapi.willhaben.at", DETAIL, detail(7, "iPhone 13", images=12))
    wh.on("cache.willhaben.at", "/mmo/", httpx.Response(200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"}))
    async with Client(main.mcp) as client:
        first = await client.call_tool("get_ad_images", {"ad_id": "7", "max_images": 10})
        rest = await client.call_tool("get_ad_images", {"ad_id": "7", "max_images": 10, "offset": 10})
        past = await client.call_tool("get_ad_images", {"ad_id": "7", "offset": 12})
    assert "Photos 1-10 of 12" in first.content[0].text and "offset=10" in first.content[0].text
    assert [b.type for b in rest.content] == ["text", "image", "image"]
    assert "Photos 11-12 of 12" in rest.content[0].text and "offset=" not in rest.content[0].text
    assert "only 12 photo(s)" in past.content[0].text


async def test_seller_lookup_for_a_private_seller(wh, call):
    wh.on("publicapi.willhaben.at", DETAIL, detail(7, "iPhone 13"))
    wh.on("publicapi.willhaben.at", "/userprofile/trust-signals/", {"averageRating": 4.8, "numberOfRatings": 12,
                                                                     "replyTime": "innerhalb von 2 Std."})
    wh.on("ad-search.willhaben.at", "/restapi/v2/sellerprofile/", {"sellerProfile": {"registerDate": "2014-12-19"}})
    result = await call("get_ad_seller", ad_id="7")
    assert (result["type"], result["rating"], result["member_since"]) == ("private", 4.8, "2014-12-19")


async def test_car_search_maps_filters_and_power(wh, call):
    wh.on("ad-search.willhaben.at", AUTOS, search([car(1, "BMW 320d Touring", price=9800)]))
    result = await call("search_autos", make="BMW", fuel="Diesel", price_to=15000)
    hit = result["results"][0]
    assert (hit["power_kw"], hit["power_ps"], hit["mileage_km"]) == (140, 190, 150000)
    sent = wh.sent(AUTOS)[0].url.params
    assert (sent["CAR_MODEL/MAKE"], float(sent["PRICE_TO"])) == ("1005", 15000)


async def test_property_search_derives_price_per_square_metre(wh, call):
    wh.on("ad-search.willhaben.at", IMMO, search([flat(1, "2-Zimmer-Wohnung", price=1188)]))
    result = await call("search_immobilien", property_type="Wohnung mieten", rooms="2", area="wien")
    hit = result["results"][0]
    assert (hit["price_per_m2"], hit["living_area_m2"]) == (18.0, 66.0)
    assert wh.sent(IMMO)[0].url.params["NO_OF_ROOMS_BUCKET"] == "2X2"


async def test_category_and_make_lists(call):
    handys = await call("list_categories", query="handys")
    assert 2722 in [c["id"] for c in handys["categories"]]
    makes = await call("list_car_makes", query="bmw")
    assert makes["makes"][0]["label"] == "BMW"
    types = await call("list_immobilien_types")
    assert "Wohnung mieten" in [t["label"] for t in types["types"]]


async def test_hide_reserved_drops_reserved_and_sold_hits(wh, call):
    ads = [ad(1, "iPhone 13 RESERVIERT"), ad(2, "VERKAUFT iPhone 13"), ad(3, "iPhone 13")]
    wh.on("ad-search.willhaben.at", SEARCH, paged(ads))
    shown = await call("search_willhaben", keyword="iPhone 13", rows=3)
    hidden = await call("search_willhaben", keyword="iPhone 13", rows=3, hide_reserved=True)
    assert [r.get("status") for r in shown["results"]] == ["reserved", "sold", None]
    assert [r["id"] for r in hidden["results"]] == ["3"]


async def test_property_search_drops_excluded_titles(wh, call):
    ads = [flat(1, "Befristete Wohnung", price=900), flat(2, "Altbauwohnung mit Balkon", price=950)]
    wh.on("ad-search.willhaben.at", IMMO, search(ads))
    result = await call("search_immobilien", property_type="Wohnung mieten", exclude=["befristete"])
    assert [r["id"] for r in result["results"]] == ["2"]
    assert result["property_type"] == "Wohnung mieten"


async def test_detail_of_several_ads_at_once(wh, call):
    wh.on("publicapi.willhaben.at", DETAIL + "8", httpx.Response(404))
    wh.on("publicapi.willhaben.at", DETAIL + "7", detail(7, "iPhone 13"))
    wh.on("publicapi.willhaben.at", DETAIL + "9", detail(9, "iPhone 14"))
    result = await call("get_ad_detail", ids=["7", 8, "9", 7])
    assert [ad["title"] for ad in result["ads"]] == ["iPhone 13", "iPhone 14"]
    assert result["count"] == 2 and [f["id"] for f in result["failed"]] == ["8"]
    from conftest import ToolFailed
    with pytest.raises(ToolFailed, match="either 'ad_id' or 'ids'"):
        await call("get_ad_detail")
