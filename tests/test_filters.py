"""A category's own filters, sizes and brand names resolve to willhaben's ids."""

import httpx
import pytest

from conftest import ToolFailed
from samples import navigation, search

pytestmark = pytest.mark.anyio

SEARCH = "/restapi/v2/search/atz/seo/kaufen-und-verkaufen/marktplatz"
NAVIGATION = "/restapi/v2/search/atz/5/301"
OPTIONS = "/api/v1/search/attribute-options"


@pytest.fixture
def damenmode(wh):
    wh.on("ad-search.willhaben.at", SEARCH, search([]))
    return wh.on("ad-search.willhaben.at", NAVIGATION, navigation(**{
        "Marke": {"Zara": ("5969", 41446)},
        "Größe": {"bis 34": ("3218", 9), "36 / S": ("3219", 8), "38 / S": ("3220", 7), "40 / M": ("3221", 6)},
        "Schuhgröße": {"bis 36": ("3235", 5), "38": ("3237", 4)},
        "Zustand": {"Neu": ("22", 3)}}))


def sent_ids(wh):
    return wh.sent(SEARCH)[-1].url.params.get_list("treeAttributes")


async def test_filters_are_listed_without_those_that_have_a_parameter(damenmode, call):
    result = await call("get_category_filters", category="Damenmode")
    assert result["category"] == "Mode / Accessoires > Damenmode"
    assert result["filters"]["Schuhgröße"] == {"bis 36": 5, "38": 4}
    assert set(result["filters"]) == {"Größe", "Schuhgröße"}


async def test_sizes_use_the_ids_of_their_category(damenmode, call):
    await call("search_willhaben", category="Damenmode", clothing_size="38", shoe_size=["36", "38"])
    assert sent_ids(damenmode) == ["3220", "3235", "3237"]
    # a letter covers every size it stands next to
    await call("search_willhaben", category="Damenmode", clothing_size="S")
    assert sent_ids(damenmode) == ["3219", "3220"]
    # the listing is asked for once
    assert len(damenmode.sent(NAVIGATION)) == 1


async def test_filter_values_go_by_label_and_misses_list_what_there_is(damenmode, call):
    await call("search_willhaben", category="Damenmode", filters=["40 / M", "Schuhgröße: 38"])
    assert sent_ids(damenmode) == ["3221", "3237"]
    for value, message in (("38", "several filters: Größe, Schuhgröße"), ("52", "bis 34, 36 / S"),
                           ("Hosenweite: 30", "no filter 'Hosenweite'. It has: Größe, Schuhgröße")):
        with pytest.raises(ToolFailed, match=message):
            await call("search_willhaben", category="Damenmode", filters=[value])


async def test_a_category_without_filters_says_so(wh, call):
    wh.on("ad-search.willhaben.at", NAVIGATION, navigation(Zustand={"Neu": ("22", 3)}))
    assert "subcategory" in (await call("get_category_filters", category=2691))["note"]
    with pytest.raises(ToolFailed, match="more specific subcategory"):
        await call("search_willhaben", category=2691, filters=["128 GB"])


async def test_a_brand_name_resolves_within_its_category(damenmode, call):
    damenmode.on("app-aggregator.willhaben.at", OPTIONS, {"optionGroups": [{"options": [
        {"value": "2632", "label": "<b>Nike</b>"}, {"value": "9001", "label": "<b>Nike</b> SB"}]}]})
    await call("search_willhaben", category="Damenmode", brand="nike")
    assert sent_ids(damenmode) == ["2632"]
    with pytest.raises(ToolFailed, match="Closest: Nike"):
        await call("search_willhaben", category="Damenmode", brand="Nik")
    with pytest.raises(ToolFailed, match="also pass 'category'"):
        await call("search_willhaben", keyword="schuhe", brand="Nike")
    damenmode.on("app-aggregator.willhaben.at", OPTIONS, httpx.Response(500))
    with pytest.raises(ToolFailed, match="no brand filter"):
        await call("search_willhaben", category="Damenmode", brand="Nike")
