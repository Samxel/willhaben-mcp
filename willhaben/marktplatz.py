"""The marketplace's categories and tree attributes (condition, sizes, colours).

willhaben constrains a search to a category via the ``ATTRIBUTE_TREE`` query
parameter (the category id). Condition, clothing size and shoe size are all
carried by the *same* multi-valued ``treeAttributes`` parameter -- the ids
below were harvested from the app's own filter responses."""

import json
import logging
import re
from pathlib import Path
from typing import Literal, Optional, Union

from mcp.server.mcpserver.exceptions import ToolError

from . import matching


Condition = Literal[
    "neu", "neuwertig", "generalueberholt", "gebraucht", "defekt", "ausstellungsstueck"
]
condition_id = {
    "neu": "22",
    "neuwertig": "2546",
    "generalueberholt": "5013256",
    "gebraucht": "23",
    "defekt": "24",
    "ausstellungsstueck": "2539",
}

# Handover -> treeAttributes id.
Handover = Literal["versand", "abholung"]
handover_id = {"abholung": "2536", "versand": "2537"}

# Colour -> treeAttributes id.
color_id = {
    "mehrfarbig": "3200", "schwarz": "3201", "braun": "3202", "blau": "3203",
    "tuerkis": "3204", "gruen": "3205", "gelb": "3206", "orange": "3207",
    "rot": "3208", "rosa": "3209", "violett": "3210", "grau": "3211",
    "silber": "3212", "gold": "3213", "beige": "3214", "weiss": "3215",
}

# Pattern -> treeAttributes id.
pattern_id = {
    "einfarbig": "5010052", "mustermix": "5010064", "farbverlauf": "5010059",
    "floral": "5010053", "gepunktet": "5010058", "gestreift": "5010054",
    "nadelstreifen": "5010062", "kariert": "5010057", "fischgraet": "5010063",
    "camouflage": "5010061", "paisley": "5010060", "motivprint": "5010055",
    "animalprint": "5010056", "andere muster": "5010065",
}

Color = Literal[
    "mehrfarbig", "schwarz", "braun", "blau", "tuerkis", "gruen", "gelb",
    "orange", "rot", "rosa", "violett", "grau", "silber", "gold", "beige", "weiss",
]
Pattern = Literal[
    "einfarbig", "mustermix", "farbverlauf", "floral", "gepunktet", "gestreift",
    "nadelstreifen", "kariert", "fischgraet", "camouflage", "paisley",
    "motivprint", "animalprint", "andere muster",
]

# willhaben's names for the filters that have a parameter of their own
CLOTHING_SIZE, SHOE_SIZE = "Größe", "Schuhgröße"
_OWN_PARAMETER = {"Marke", "Zustand", "Übergabe", "Farbe", "Muster"}


def _load_categories() -> list[dict]:
    """Load the crawled willhaben category tree (``[{id,label,parentId,children}]``)
    that sits next to this module. Missing file -> empty tree (search still works
    without category filtering)."""
    path = Path(__file__).parent / "data" / "marktplatz" / "categories.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logging.getLogger(__name__).warning("marktplatz categories.json not found -- category filter disabled")
        return []


CATEGORY_LABEL: dict[int, str] = {}
CATEGORY_PARENT: dict[int, Optional[int]] = {}
CATEGORY_CHILDREN: dict[Optional[int], list[int]] = {}
CATEGORY_PATH: dict[int, str] = {}
_CATEGORY_BY_NAME: dict[str, list[int]] = {}


def _index_categories(nodes: list[dict], parent: Optional[int] = None, trail: tuple = ()) -> None:
    for nd in nodes:
        cid = nd["id"]
        label = nd.get("label") or str(cid)
        CATEGORY_LABEL[cid] = label
        CATEGORY_PARENT[cid] = parent
        CATEGORY_CHILDREN.setdefault(parent, []).append(cid)
        path = trail + (label,)
        CATEGORY_PATH[cid] = " > ".join(path)
        _CATEGORY_BY_NAME.setdefault(matching.norm(label), []).append(cid)
        _index_categories(nd.get("children", []), cid, path)


_index_categories(_load_categories())


# Everyday words whose own label is missing, or names something else in the tree
CATEGORY_ALIASES = {"smartphone": 2722, "handy": 2722, "fahrrad": 4552, "damen": 3276, "herren": 3393,
                    "baby": 3928, "laptop": 5831, "notebook": 5831, "tv": 6875}


def alias_id(name: str) -> Optional[int]:
    """The category an everyday word means, in the singular or plural."""
    key = matching.norm(name)
    return next((CATEGORY_ALIASES[k] for k in (key, key.removesuffix("s")) if k in CATEGORY_ALIASES), None)


def resolve_category(category: Union[int, str]) -> str:
    """Resolve a category given as id or (unique) name to its ATTRIBUTE_TREE id."""
    if isinstance(category, int) or (isinstance(category, str) and category.strip().isdigit()):
        cid = int(str(category).strip())
        if cid not in CATEGORY_LABEL:
            raise ToolError(f"Unknown category id {cid}. Use the list_categories tool.")
        return str(cid)
    if alias := alias_id(category):
        return str(alias)
    matches = _CATEGORY_BY_NAME.get(matching.norm(category), [])
    if not matches:
        # nobody asking for a "Lampe" means antiques
        matches = [cid for cid, label in CATEGORY_LABEL.items() if matching.stem(label) == matching.stem(category)
                   and not CATEGORY_PATH[cid].startswith("Antiquitäten")]
    if not matches:
        # names come in any order ("Handys / Smartphones"), but one word of a
        # longer label may be about something else
        wanted = matching.tokens(category)
        matches = [cid for cid, label in CATEGORY_LABEL.items() if wanted and wanted == matching.tokens(label)]
    if not matches:
        raise ToolError(f"Unknown category '{category}'. {_closest_categories(category)}")
    if len(matches) > 1:
        opts = ", ".join(f"{i} ({CATEGORY_PATH[i]})" for i in matches[:10])
        raise ToolError(f"Category '{category}' is ambiguous ({len(matches)} matches): {opts}. Please pass an id.")
    return str(matches[0])


def _word_overlap(wanted: set, words: set) -> int:
    """How many of `words` relate to one of `wanted`, counting a part of a
    German compound: "damenschuhe" finds both "schuhe" and "damenmode"."""
    def related(a, b):
        if a == b:
            return True
        # parts of a compound only count from four letters on, or "r" from
        # "R&B" would be found in every other word
        return len(a) >= 4 and len(b) >= 4 and (a in b or b in a or a[:5] == b[:5])
    return sum(any(related(w, word) for w in wanted) for word in words)


def _closest_categories(name: str, limit: int = 5) -> str:
    """The categories whose path shares the most words with `name`, as a hint
    for the model, so a near miss does not end in a bare "unknown"."""
    wanted = {w for w in matching.tokens(name) if len(w) >= 3}
    scored = sorted(((_word_overlap(wanted, matching.tokens(CATEGORY_PATH[cid])), cid) for cid in CATEGORY_LABEL),
                    key=lambda pair: (-pair[0], len(CATEGORY_PATH[pair[1]])))
    best = [f"{cid} ({CATEGORY_PATH[cid]})" for score, cid in scored[:limit] if score]
    if not best:
        return "Use list_categories to find the id."
    return "Closest: " + ", ".join(best) + ". Pass one of these ids."


def spec_filters(filters: dict) -> dict:
    """The category's filters that no search parameter covers."""
    return {name: values for name, values in filters.items() if name not in _OWN_PARAMETER}


def _parts(label: str) -> set[str]:
    # "38 / S" is found by "38" and by "S", "bis 36" by "36"
    return {matching.norm(re.sub(r"^\s*(?:bis|ab)\s", "", part)) for part in label.split("/")}


def _matching_ids(values: dict, wanted: str) -> list[str]:
    q = matching.norm(wanted)
    exact = [id for label, (id, _) in values.items() if matching.norm(label) == q]
    return exact or [id for label, (id, _) in values.items() if q in _parts(label)]


def resolve_filter(value: str, filters: dict, name: Optional[str] = None) -> list[str]:
    """The treeAttributes ids of a filter value as willhaben labels it, within
    the filter ``name`` or one written in front of it ("Display: ab 18 Zoll").
    A size letter can cover several values, hence a list."""
    if name is None and ":" in value:
        name, value = (part.strip() for part in value.split(":", 1))
    options = spec_filters(filters)
    if name is not None:
        options = {n: v for n, v in options.items() if matching.norm(n) == matching.norm(name)}
        if not options:
            has = ", ".join(spec_filters(filters)) or "none, try a more specific subcategory"
            raise ToolError(f"This category has no filter '{name}'. It has: {has}.")
    found = {n: ids for n, v in options.items() if (ids := _matching_ids(v, value))}
    if len(found) > 1:
        raise ToolError(f"'{value}' is a value of several filters: {', '.join(found)}. "
                        f"Name the one you mean, e.g. \"{next(iter(found))}: {value}\".")
    if not found:
        has = "; ".join(f"{n}: {', '.join(v)}" for n, v in options.items())
        raise ToolError(f"No filter value '{value}' in this category. "
                        f"{has or 'It has no such filters, try a more specific subcategory'}.")
    return next(iter(found.values()))
