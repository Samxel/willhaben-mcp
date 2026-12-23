"""Category names resolve when the words are right, and a near miss gets hints."""

import pytest

from mcp.server.mcpserver.exceptions import ToolError

from willhaben import marktplatz
from conftest import ToolFailed
from samples import ad, search

pytestmark = pytest.mark.anyio


def test_a_name_in_other_order_resolves():
    assert marktplatz.resolve_category("Handys / Smartphones") == "2722"
    assert marktplatz.resolve_category("handys smartphones") == "2722"


async def test_a_near_miss_names_the_closest_categories(wh, call):
    with pytest.raises(ToolFailed, match=r"Closest: 3345 \(Mode / Accessoires > Damenmode > Schuhe\)"):
        await call("search_willhaben", keyword="sneaker", category="Damenschuhe")
    with pytest.raises(ToolFailed, match="Use list_categories"):
        await call("search_willhaben", keyword="x", category="Gibtsnicht")


async def test_search_sends_the_resolved_id(wh, call):
    wh.on("ad-search.willhaben.at", "/restapi/v2/search/", search([ad(1, "iPhone 13", price=300)]))
    await call("search_willhaben", keyword="iPhone 13", category="Handys / Smartphones")
    assert wh.sent("/restapi/v2/search/")[0].url.params["ATTRIBUTE_TREE"] == "2722"


@pytest.mark.parametrize("word, path", [
    ("Smartphone", "Smartphones / Telefonie > Smartphones / Handys"), ("Handys", "Smartphones / Telefonie > Smartphones / Handys"),
    ("Fahrrad", "Sport / Sportgeräte > Fahrräder / Radsport > Fahrräder"), ("Damen", "Mode / Accessoires > Damenmode")])
def test_an_everyday_word_means_the_goods(word, path):
    assert marktplatz.CATEGORY_PATH[int(marktplatz.resolve_category(word))] == path


def test_one_word_of_a_longer_label_is_no_match():
    with pytest.raises(ToolError, match="Closest"):
        marktplatz.resolve_category("Trägersysteme")


async def test_a_named_category_is_told(wh, call):
    wh.on("ad-search.willhaben.at", "/restapi/v2/search/", search([ad(1, "x")]))
    assert (await call("search_willhaben", category="Damen"))["category"].endswith("Damenmode")
    assert "category" not in await call("search_willhaben", category=3276)
    listed = await call("list_categories", query="Fahrrad")
    assert listed["categories"][0]["path"].endswith("> Fahrräder")


@pytest.mark.parametrize("word, label", [("Kinderwagen", "Kinderwägen"), ("Kühlschrank", "Kühlschränke"),
                                         ("Waschmaschine", "Waschmaschinen"), ("Sofa", "Sofas")])
async def test_a_singular_finds_the_plural(call, word, label):
    assert marktplatz.CATEGORY_LABEL[int(marktplatz.resolve_category(word))] == label
    assert any(c["path"].endswith(f"> {label}") for c in (await call("list_categories", query=word))["categories"])
