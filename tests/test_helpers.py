"""Pure helpers: title matching, spec terms, ad status and lookups."""

import pytest

from samples import ad
from willhaben import immobilien, marktplatz, matching, summaries


def test_tokens_split_fused_model_codes():
    assert matching.tokens("Gigabyte RTX4070 Windforce") == {"gigabyte", "rtx", "4070", "windforce"}
    assert matching.tokens("iPhone13Pro 128GB") == {"iphone", "13", "pro", "128gb"}
    assert matching.tokens("PS5") == {"ps5"}


def test_umlauts_match_however_they_are_spelled():
    assert matching.fold("Grün") == matching.fold("gruen") == matching.fold("Gru\u0308n")
    assert matching.fold("Größe") == "groesse" and matching.fold("Café") == "cafe"


def has(term, title):
    return matching.has_term(matching.spec_tokens(title), matching.term_words(term))


def test_a_number_with_its_unit_matches_however_it_is_spelled():
    for title in ("iPhone 13 128GB", "iPhone 13 128 GB", "iPhone 13 128gb", "MacBook [128] GB", "Galaxy 8/128GB"):
        assert has("128 GB", title), title
    assert not has("128 GB", "iPhone 13 256GB")
    assert has("4070 ti", "RTX4070Ti") and has("4070", "RTX4070Ti")


def test_a_number_never_matches_the_end_of_a_longer_one():
    for title in ("MacBook 128GB", "MacBook 128 GB", "iPhone 8 128GB"):
        assert not has("8gb", title), title
    assert has("8gb", "Galaxy S23 8/128GB") and has("8gb", "MacBook 8 GB 256 GB")


def test_exclude_matches_words_and_compound_tails_but_not_prefixes():
    assert has("pro", "iPhone 13 Pro") and has("pro", "iPhone13Pro")
    assert not has("pro", "Intel Prozessor")
    assert has("kabel", "USB Ladekabel")
    assert not has("befristet", "Wohnung unbefristet")


@pytest.mark.parametrize("title, status", [
    ("iPhone 13 (reserviert)", "reserved"),
    ("*RESERVIERT* iPhone 13", "reserved"),
    ("iPhone 13 - verkauft", "sold"),
    ("Artikel werden nicht reserviert", "active"),
    ("Playmobil 4133 (OVP) reserviert", "reserved"),
    ("Verkauft wird ein Sofa", "active"),
    ("Programmheft VERRATEN UND VERKAUFT", "active"),
    ("KATZENBABYS ZU VERGEBEN", "active"),
    ("VERKAUFT WIRD EIN SOFA", "active"),
    ("Wird NICHT RESERVIERT", "active"),
    ("Kasten - abgeholt werden muss er in Wien", "active"),
    ("iPhone 13 128GB", "active"),
])
def test_status_comes_from_the_title_marker(title, status):
    assert matching.ad_status(title)[0] == status


def test_price_amount_falls_back_for_property_ads():
    assert summaries.price_amount({"PRICE/AMOUNT": "150"}) == 150.0
    assert summaries.price_amount({"PRICE": "1192,72"}) == 1192.72
    assert summaries.price_amount({"RENT/PER_MONTH_LETTINGS": "900"}) == 900.0
    assert summaries.price_amount({}) is None


def test_categories_resolve_by_id_or_exact_name():
    assert marktplatz.resolve_category(2722) == "2722"
    assert marktplatz.resolve_category("Smartphones / Handys") == "2722"


def test_commercial_rents_per_square_metre_are_no_totals():
    hit = immobilien.summarize_immo(ad(1, "Büro", price=12.5, ADTYPE_ID="4", ESTATE_SIZE="504"))
    assert (hit["price_amount"], hit["price_per_m2"], hit["price"]) == (None, 12.5, "€ 12.5 /m²")
    hit = immobilien.summarize_immo(ad(1, "Büro", price=700, ADTYPE_ID="4", ESTATE_SIZE="15"))
    assert (hit["price_amount"], hit["price_per_m2"]) == (700, 46.67)


def test_a_building_project_has_a_price_range():
    hit = immobilien.summarize_immo(ad(1, "Projekt", price=949, PROJECT__UNIT_RENT_TO="984.17", NUMBER_OF_CHILDREN="2"))
    assert (hit["price_amount"], hit["price_amount_to"], hit["offer"], hit["units"]) == (949, 984.17, "Miete", 2)


def test_one_euro_is_no_price_for_property():
    hit = immobilien.summarize_immo(ad(1, "Grund", price=1))
    assert (hit["price_amount"], hit["price"]) == (None, "auf Anfrage")


def detail_of(address, **tms):
    return summaries.summarize_ad_detail({"adId": 1, "description": "x", "widgets": [
        {"type": "MAP_BUTTON", "address": address},
        {"type": "KEY_VALUE_PAIRS_LIST", "keyValuePairsList": [{"name": "Verbrauch", "value": "14.90 l/100km"}]},
        {"type": "LIST_TWO_COLUMNS", "rows": [{"columns": [summaries.NO_DETAILS + " bitte direkt den Händler."]}]}],
        "taggingData": {"tmsDataValues": {"tmsData": {"region_level_3": "Weiz", "post_code": "8181", "exact_price": "0.0",
                                                      "vertical_id": "3", "publish_date": "2026-12-23T01:39:39.329Z", **tms}}}})


def test_a_detail_names_the_ads_town_not_the_agents():
    ad = detail_of("Hauptplatz 1\n8181 Fünfing, Weiz, Steiermark", fuel="Elektro")
    assert (ad["location"], ad["district"], ad["published"]) == ("Fünfing", "Weiz", "2026-12-23T01:39")
    assert (ad["price_amount"], ad["price"]) == (None, "auf Anfrage")
    assert ad["attributes"] == {"Verbrauch": "14.90 kWh/100km"}
    assert detail_of("Ring 1\n4221 Steyregg")["location"] is None


def test_commercial_hits_carry_the_usable_area():
    hit = immobilien.summarize_immo(ad(1, "Halle", price=1, ADTYPE_ID="4", ESTATE_SIZE__USEABLE_AREA="1349",
                                       PLOT__AREA="11288", PRICE__SQUARE_METER="0.02"))
    assert (hit["living_area_m2"], hit["plot_area_m2"], hit["price_per_m2"]) == (1349, 11288, None)
    assert immobilien.resolve_type("Neubauprojekt") == immobilien.resolve_type("Neubauprojekte")
