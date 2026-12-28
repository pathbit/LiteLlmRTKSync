"""Paginação dos grids do painel: dez linhas por página, sempre.

Um catálogo de gateway chega a centenas de modelos -- foram 550 numa medição --
e despejar isso numa página faz a tela rolar por minutos até o rodapé. Dez por
vez é o suficiente para olhar sem perder o resto de vista.

Três decisões que moldam este módulo, e valem registrar porque cada uma tem uma
alternativa óbvia e pior:

**Cada grid pagina sozinho.** O parâmetro carrega o nome do grid
(`?pag_modelos=2`), e não um `?pag=2` global. Com um só, avançar a página dos
modelos moveria junto a tabela de conexões, que ninguém pediu para mexer.

**O contador continua mostrando o total.** A paginação muda o que se vê, não o
que existe: um cabeçalho que passasse a dizer "10" depois de paginar faria a
tela mentir sobre o tamanho do catálogo -- e é justamente esse número que o
operador usa para saber que há 550 modelos lá.

**Funciona sem JavaScript.** A página é montada no servidor e o compromisso de
funcionar com o script desligado já está declarado no resto do painel; a
paginação seria o único ponto a quebrá-lo. Os links são links de verdade,
carregando a mesma página com outro parâmetro.
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlencode

# Dez por página, em todos os grids dos três painéis.
PER_PAGE = 10


def _requested_page(query: Optional[Dict[str, List[str]]], name: str) -> int:
    """Lê o número da página para este grid, tolerando lixo na query."""
    if not query:
        return 1
    raw = (query.get(f"page_{name}") or ["1"])[0]
    try:
        page = int(raw)
    except (TypeError, ValueError):
        # `?pag_modelos=abc` não é motivo para derrubar a página inteira.
        return 1
    return page if page >= 1 else 1


def slice_page(
    items: Sequence[Any],
    name: str,
    query: Optional[Dict[str, List[str]]] = None,
    per_page: int = PER_PAGE,
) -> Tuple[List[Any], Dict[str, Any]]:
    """Devolve a fatia visível e o estado da paginação daquele grid.

    O estado carrega o TOTAL, e não o tamanho da fatia: quem desenha o cabeçalho
    precisa do número inteiro.
    """
    total = len(items)
    last = max(1, (total + per_page - 1) // per_page)
    # Uma página além do fim vira a última, em vez de uma tabela vazia sem
    # explicação -- isso acontece sozinho quando o catálogo encolhe entre dois
    # carregamentos e o link da página 7 continua no histórico do navegador.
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
    """Monta a URL desta página preservando os demais parâmetros.

    Preservar importa: sem isso, avançar a página dos modelos zeraria a página
    das conexões e apagaria o aviso da última ação.
    """
    params: Dict[str, str] = {}
    for key, values in (query or {}).items():
        if not values:
            continue
        # O aviso da última ação é de uso único: repeti-lo a cada clique de
        # página faria a mesma mensagem reaparecer indefinidamente.
        if key in ("notice", "tone"):
            continue
        params[key] = values[0]
    params[f"page_{name}"] = str(page)
    return "?" + urlencode(params)


def render_pagination(state: Dict[str, Any], query, translate_text, lang: str) -> str:
    """Desenha a barra de páginas. Some sozinha quando há uma página só."""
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

    # Uma janela em volta da página atual: com 55 páginas, listar todas daria
    # uma barra mais alta que a própria tabela.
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
