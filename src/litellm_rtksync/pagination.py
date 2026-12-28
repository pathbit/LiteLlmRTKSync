"""Pagination of the dashboard grids: ten rows per page, always.

A gateway catalog reaches hundreds of models -- there were 550 in one
measurement -- and dumping that on one page makes the screen scroll for minutes
down to the footer. Ten at a time is enough to look without losing sight of the
rest.

Three decisions shape this module, and they are worth recording because each one
has an obvious and worse alternative:

**Each grid paginates on its own.** The parameter carries the grid name
(`?page_models=2`), not a global `?page=2`. With just one, advancing the models
page would also move the connections table, which nobody asked to touch.

**The counter keeps showing the total.** Pagination changes what is seen, not
what exists: a header that started saying "10" after paginating would make the
screen lie about the size of the catalog -- and that is precisely the number the
operator uses to know there are 550 models there.

**It works without JavaScript.** The page is built on the server, and the
commitment to working with scripting off is already stated in the rest of the
dashboard; pagination would be the only point breaking it. The links are real
links, loading the same page with another parameter.
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlencode

# Ten per page, in every grid of the three dashboards.
PER_PAGE = 10


def _requested_page(query: Optional[Dict[str, List[str]]], name: str) -> int:
    """Reads the page number for this grid, tolerating junk in the query."""
    if not query:
        return 1
    raw = (query.get(f"page_{name}") or ["1"])[0]
    try:
        page = int(raw)
    except (TypeError, ValueError):
        # `?page_models=abc` is no reason to bring down the whole page.
        return 1
    return page if page >= 1 else 1


def slice_page(
    items: Sequence[Any],
    name: str,
    query: Optional[Dict[str, List[str]]] = None,
    per_page: int = PER_PAGE,
) -> Tuple[List[Any], Dict[str, Any]]:
    """Returns the visible slice and the pagination state of that grid.

    The state carries the TOTAL, not the size of the slice: whoever draws the header
    needs the whole number.
    """
    total = len(items)
    last = max(1, (total + per_page - 1) // per_page)
    # A page past the end becomes the last one, instead of an empty table with no
    # explanation -- this happens on its own when the catalog shrinks between two
    # loads and the link to page 7 stays in the browser history.
    page = min(_requested_page(query, name), last)
    start = (page - 1) * per_page
    return list(items[start : start + per_page]), {
        "name": name,
        "page": page,
        "last": last,
        "total": total,
        "start": start + 1 if total else 0,
        "end": min(start + per_page, total),
        "per_page": per_page,
    }


def _link(query: Optional[Dict[str, List[str]]], name: str, page: int) -> str:
    """Builds the URL of this page, preserving the other parameters.

    Preserving matters: without it, advancing the models page would reset the
    connections page and erase the notice of the last action.
    """
    params: Dict[str, str] = {}
    for key, values in (query or {}).items():
        if not values:
            continue
        # The notice of the last action is single-use: repeating it on every page click
        # would make the same message reappear indefinitely.
        if key in ("notice", "tone"):
            continue
        params[key] = values[0]
    params[f"page_{name}"] = str(page)
    return "?" + urlencode(params)


def render_pagination(state: Dict[str, Any], query, translate_text, lang: str) -> str:
    """Draws the page bar. Disappears on its own when there is only one page."""
    if state["last"] <= 1:
        return ""

    name = state["name"]
    page = state["page"]
    last = state["last"]

    def item(label: str, target: int, active: bool = False, disabled: bool = False) -> str:
        if disabled:
            return (
                f'<li class="page-item disabled"><span class="page-link">{label}</span></li>'
            )
        if active:
            return (
                f'<li class="page-item active" aria-current="page">'
                f'<span class="page-link">{label}</span></li>'
            )
        return (
            f'<li class="page-item"><a class="page-link" '
            f'href="{_link(query, name, target)}#grid-{name}">{label}</a></li>'
        )

    # A window around the current page: with 55 pages, listing them all would give
    # a bar taller than the table itself.
    first_visible = max(1, page - 2)
    last_visible = min(last, first_visible + 4)
    first_visible = max(1, last_visible - 4)

    items = [item("&laquo;", page - 1, disabled=page <= 1)]
    if first_visible > 1:
        items.append(item("1", 1))
        if first_visible > 2:
            items.append(item("…", 0, disabled=True))
    for number in range(first_visible, last_visible + 1):
        items.append(item(str(number), number, active=number == page))
    if last_visible < last:
        if last_visible < last - 1:
            items.append(item("…", 0, disabled=True))
        items.append(item(str(last), last))
    items.append(item("&raquo;", page + 1, disabled=page >= last))

    range_text = translate_text(
        "pagination.range",
        lang,
        start=state["start"],
        end=state["end"],
        total=state["total"],
    )
    return f"""
        <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 px-3 py-2 pagination-bar">
          <span class="text-secondary small">{range_text}</span>
          <nav aria-label="{translate_text("pagination.label", lang)}">
            <ul class="pagination pagination-sm mb-0">{"".join(items)}</ul>
          </nav>
        </div>"""
