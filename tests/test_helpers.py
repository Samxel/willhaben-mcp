"""Pure helpers: title matching, spec terms, ad status and lookups."""

import pytest

from willhaben import marktplatz, matching, summaries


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


@pytest.mark.parametrize("title, status", [
    ("iPhone 13 (reserviert)", "reserved"),
    ("*RESERVIERT* iPhone 13", "reserved"),
    ("iPhone 13 - verkauft", "sold"),
    ("Artikel werden nicht reserviert", "active"),
    ("Verkauft wird ein Sofa", "active"),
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


def test_sizes_take_labels_or_ids():
    assert marktplatz.resolve_sizes(["38", "46 / S"], marktplatz.clothing_size_id, "clothing size") == ["5014964", "3227"]
    assert marktplatz.resolve_sizes("4332", marktplatz.shoe_size_id, "shoe size") == ["4332"]
