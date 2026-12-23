"""Raw ads and ad details cut down to the fields the model needs."""

import re
from typing import Optional

from . import marktplatz, matching


CARS_AND_PROPERTY = {"2", "3"}


def ad_attributes(ad: dict) -> dict:
    """Flatten willhaben's ``attributes.attribute`` list (a list of
    ``{"name": ..., "values": [...]}``) into a plain ``name -> value`` dict.
    Single-element value lists are unwrapped to their only value."""
    result: dict = {}
    for attr in ad.get("attributes", {}).get("attribute", []):
        values = attr.get("values", [])
        result[attr["name"]] = values[0] if len(values) == 1 else values
    return result


def ad_url(ad_id) -> Optional[str]:
    """The ad's short link; willhaben redirects it to the long SEO address, which
    is three times the length for the same page."""
    return f"https://www.willhaben.at/iad/object?adId={ad_id}" if ad_id else None


def to_float(value) -> Optional[float]:
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def price_amount(attr: dict) -> Optional[float]:
    """The numeric price. Marketplace and car ads carry ``PRICE/AMOUNT``;
    property ads only have ``PRICE`` (or, for lettings, the monthly rent) --
    without the fallback, sorting and price-per-m2 are impossible on a value
    that is plainly there. An ad with none of these has no price at all
    ("auf Anfrage"), and neither does its display string."""
    for key in ("PRICE/AMOUNT", "PRICE", "RENT/PER_MONTH_LETTINGS"):
        amount = to_float(attr.get(key))
        if amount is not None:
            return amount
    return None


def _unless_active(status: str) -> Optional[str]:
    return None if status == "active" else status


# "[2535;2537, 21;23]": pairs of a filter and the value the seller picked
_TREE_ATTRIBUTE_RE = re.compile(r"\d+;(\d+)")


def tree_attributes(attr: dict) -> set[str]:
    """The treeAttributes ids of a search hit, the same ones the filters take."""
    return set(_TREE_ATTRIBUTE_RE.findall(str(attr.get("categorytreeattributeids") or "")))


def _ships(ids: set[str]) -> Optional[bool]:
    if marktplatz.handover_id["versand"] in ids:
        return True
    return False if marktplatz.handover_id["abholung"] in ids else None


def _old_price(attr: dict, amount: Optional[float]) -> Optional[float]:
    old = to_float(attr.get("OLD_PRICE"))
    return old if old and amount is not None and old > amount else None


def summarize_ad(ad: dict) -> dict:
    """Reduce a full willhaben advert to the handful of fields that matter
    for an AI response instead of returning the whole raw object."""
    attr = ad_attributes(ad)
    title = attr.get("HEADING") or ad.get("description")
    amount = price_amount(attr)
    ids = tree_attributes(attr)
    return {
        "id": ad.get("id"),
        "title": title,
        "description": attr.get("BODY_DYN"),
        "price_amount": amount,
        # the display string only says something the number does not when
        # there is no number ("auf Anfrage")
        "price": attr.get("PRICE_FOR_DISPLAY") if amount is None else None,
        "old_price": _old_price(attr, amount),
        # nearly every hit is active, so only the exceptions say so
        "status": _unless_active(matching.ad_status(title, ad)[0]),
        "condition": next((name for name, id in marktplatz.condition_id.items() if id in ids), None),
        "ships": _ships(ids),
        "seller": "privat" if attr.get("ISPRIVATE") == "1" else "haendler",
        "seller_name": attr.get("ORGNAME") or attr.get("CONTACT/NAME"),
        "location": attr.get("LOCATION"),
        "postcode": attr.get("POSTCODE"),
        "published": (attr.get("PUBLISHED_String") or "")[:16] or None,
        "paylivery": attr.get("p2penabled") == "true" or None,
        "url": ad_url(ad.get("id")),
    }


def without_token_price(hit: dict) -> dict:
    """Cars and property at 0 or 1 EUR are "price on request"."""
    if hit["price_amount"] is not None and hit["price_amount"] <= 1:
        return {**hit, "price_amount": None, "price": "auf Anfrage"}
    return hit


def is_paid(ad: dict) -> bool:
    """The paid ad willhaben puts on top of a car search whatever the filters
    say. If it fits them it turns up again in its own place."""
    return ad_attributes(ad).get("REFERER") == "pp"


EXCERPT = 160


def shorten(hit: dict) -> dict:
    """A search hit with its description cut to an excerpt, without the title
    many ads repeat at the start."""
    text, title = " ".join((hit.get("description") or "").split()), hit.get("title") or ""
    if title and text.startswith(title):
        text = text[len(title):].lstrip(" .,:;!-–|")
    if len(text) > EXCERPT:
        text = text[:EXCERPT].rsplit(" ", 1)[0] + "…"
    return {**hit, "description": text or None}


def widget(widgets: list[dict], widget_type: str) -> dict:
    """Return the first detail widget of the given type, or an empty dict."""
    return next((w for w in widgets if w.get("type") == widget_type), {})


# willhaben's filler for a car without an equipment list
NO_DETAILS = "Für detailliertere Auskünfte kontaktiere"
# the price has its own field
_PRICE_ATTRIBUTES = {"Verkaufspreis", "Kaufpreis"}


def detail_attributes(detail: dict) -> dict:
    """The detail's itemised ``name -> value`` attributes ("Übergabe",
    "Zustand", ...). Cars and property spread them over several widgets: head
    line figures, key-value lists, "name: value" lines and titled lists such as
    "Ausstattung"."""
    result: dict = {}
    for w in detail.get("widgets", []):
        for kv in (w.get("attributes") if w.get("type") == "TITLE_WITH_ATTRIBUTES" else w.get("keyValuePairsList")) or []:
            result[str(kv.get("name")).replace(" (von willhaben berechnet)", "")] = kv.get("value")
        if w.get("type") not in ("LIST_ONE_COLUMN", "LIST_TWO_COLUMNS"):
            continue
        items = [str(c) for row in w.get("rows") or [] for c in row.get("columns") or [] if c]
        if w["type"] == "LIST_ONE_COLUMN":
            pairs = [item.split(": ", 1) for item in items]
            result.update(p for p in pairs if len(p) == 2)
            items = [p[0] for p in pairs if len(p) == 1]
        if items:
            result[w.get("title") or "Sonstiges"] = items
    if any(NO_DETAILS in str(i) for i in result.get("Sonstiges") or []):
        del result["Sonstiges"]
    return {k: v for k, v in result.items() if k not in _PRICE_ATTRIBUTES}


def handover_options(attributes: dict) -> list[str]:
    """What the seller offers ("Selbstabholung", "Versand"). Cars and property
    state none."""
    return [h.strip() for h in str(attributes.get("Übergabe") or "").split(",") if h.strip()]


def _town(widgets: list[dict], postcode: Optional[str]) -> Optional[str]:
    """The town of the seller's address, which only some ads show. An agent's
    office may be elsewhere, so the postcode has to be the ad's."""
    for address in (str(w.get("address") or "") for w in widgets):
        match = re.search(r"^(\d{4}) ([^,\n]+)", address, re.M)
        if match and match[1] == postcode:
            return match[2].strip()
    return None


def summarize_ad_detail(detail: dict) -> dict:
    """Reduce willhaben's widget-based advert-detail response to the fields that
    matter for an AI: the complete (untruncated) description, every image, the
    itemised attributes and precise location. Complements :func:`summarize_ad`,
    whose description is truncated."""
    widgets = detail.get("widgets", [])
    tms = detail.get("taggingData", {}).get("tmsDataValues", {}).get("tmsData", {})

    images = widget(widgets, "PICTURE_SLIDER").get("advertImageList", [])
    title_price = widget(widgets, "TITLE_WITH_PRICE")
    # Several PARAGRAPHED_TEXT widgets exist (e.g. the "Privatperson" label);
    # the real description is the one with the longest body.
    descriptions = [w.get("teaser", "") for w in widgets if w.get("type") == "PARAGRAPHED_TEXT"]
    description = max(descriptions, key=len) if descriptions else None

    attributes = detail_attributes(detail)
    title = detail.get("description")
    handover = handover_options(attributes)
    amount = to_float(tms.get("exact_price"))
    price = title_price.get("formattedPrice") if amount is None else None
    if tms.get("vertical_id") in CARS_AND_PROPERTY:
        per_m2 = next((v for v in attributes.values() if str(v).endswith("/m²")), None)
        if amount is not None and amount <= 1:
            amount, price = None, "auf Anfrage"
        elif per_m2 and amount and to_float(re.sub(r"[^\d,]", "", per_m2)) == amount:
            amount, price = None, per_m2
        if tms.get("fuel") == "Elektro" and "Verbrauch" in attributes:
            attributes["Verbrauch"] = str(attributes["Verbrauch"]).replace("l/100km", "kWh/100km")
    return {
        "id": detail.get("adId"),
        "title": title,
        "description": description or None,
        "price_amount": amount,
        "price": price,
        "status": _unless_active(matching.ad_status(title, detail)[0]),
        "condition": attributes.get("Zustand"),
        "handover": handover or None,
        "seller": "privat" if tms.get("is_private") == "true" else "haendler",
        "seller_name": tms.get("seller_name"),
        "paylivery": detail.get("payliveryEnabled") or None,
        "location": _town(widgets, tms.get("post_code")),
        "district": tms.get("region_level_3"),
        "postcode": tms.get("post_code"),
        "state": tms.get("region_level_2"),
        "category": [kv.get("categoryName") for kv in
                     widget(widgets, "CATEGORIES").get("categoryPath", {}).get("categoryEntryList", [])] or None,
        # condition and handover are pulled out above already
        "attributes": {k: v for k, v in attributes.items() if k not in ("Zustand", "Übergabe")} or None,
        # Vienna time, though willhaben writes a Z behind it
        "published": (tms.get("publish_date") or "")[:16] or None,
        "delivery": title_price.get("deliveryCosts"),
        # the pictures themselves come from get_ad_images; their urls would
        # only cost tokens here
        "image_count": len(images),
        "url": ad_url(detail.get("adId")),
    }
