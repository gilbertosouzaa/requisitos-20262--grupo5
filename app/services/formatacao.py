import re
from markupsafe import Markup, escape

_FIGURA_RE = re.compile(r'\[FIGURA(?:\s+(\d+))?(?:\s*:\s*([^\]]*))?\]', re.IGNORECASE)


def _render_figure_html(img_info: dict, desc_override: str = None, desc_ja_escapada: bool = False) -> str:
    url = escape(img_info.get('url', ''))
    if desc_override is not None and desc_override.strip():
        desc = desc_override.strip()
        desc_esc = desc if desc_ja_escapada else str(escape(desc))
    else:
        desc = (img_info.get('descricao') or 'Figura da questão').strip()
        desc_esc = str(escape(desc))
    return (
        f'<figure class="enunciado-figure">'
        f'<img src="{url}" alt="{desc_esc}" loading="lazy">'
        f'<figcaption>{desc_esc}</figcaption>'
        f'</figure>'
    )


def _normalizar_imagens(imagens) -> list:
    """Converte lista de QuestaoImagem ou dicts em lista normalizada [{'ordem', 'url', 'descricao'}]."""
    if not imagens:
        return []
    resultado = []
    for idx, img in enumerate(imagens, start=1):
        if isinstance(img, dict):
            resultado.append({
                'ordem': int(img.get('ordem', idx)),
                'url': img.get('url', ''),
                'descricao': img.get('descricao', ''),
            })
        else:
            resultado.append({
                'ordem': int(getattr(img, 'ordem', idx)),
                'url': f"/admin/uploads/{getattr(img, 'arquivo', '')}",
                'descricao': getattr(img, 'descricao', '') or '',
            })
    resultado.sort(key=lambda x: x['ordem'])
    return resultado


def formatar_enunciado(texto, imagens=None) -> Markup:
    """Formata texto com escape de HTML prévio:
    - Blocos entre ``` viram <pre><code>
    - 2+ linhas seguidas com o mesmo número de ' | ' viram <table>
    - Marcadores [FIGURA] ou [FIGURA n: descrição] viram <figure> com <img> e <figcaption>
    - Imagens sem marcador são adicionadas ao final
    """
    imgs = _normalizar_imagens(imagens)
    usadas = set()

    if not texto:
        if not imgs:
            return Markup("")
        figs = "".join(_render_figure_html(im) for im in imgs)
        return Markup(figs)

    # 1. Escape de HTML antes de qualquer marcação!
    texto_esc = str(escape(str(texto)))
    linhas = texto_esc.splitlines()

    blocos_html = []
    i = 0
    n = len(linhas)

    def _substituir_figuras(linha_esc: str) -> str:
        if not imgs:
            return linha_esc

        def _repl(match):
            num_str = match.group(1)
            desc_marker = match.group(2)
            alvo = None
            if num_str:
                ordem_alvo = int(num_str)
                alvo = next((im for im in imgs if im['ordem'] == ordem_alvo), None)
                if not alvo and 1 <= ordem_alvo <= len(imgs):
                    alvo = imgs[ordem_alvo - 1]
            else:
                alvo = next((im for im in imgs if im['ordem'] not in usadas), None)

            if not alvo:
                return match.group(0)
            usadas.add(alvo['ordem'])
            return _render_figure_html(alvo, desc_override=desc_marker, desc_ja_escapada=True)

        return _FIGURA_RE.sub(_repl, linha_esc)

    texto_buffer = []

    def _flush_texto():
        if not texto_buffer:
            return
        conteudo = "\n".join(_substituir_figuras(ln) for ln in texto_buffer)
        blocos_html.append(f'<div class="enunciado-texto">{conteudo}</div>')
        texto_buffer.clear()

    while i < n:
        linha = linhas[i]

        # Bloco de código entre ```
        if linha.strip().startswith('```'):
            _flush_texto()
            code_lines = []
            i += 1
            while i < n and not linhas[i].strip().startswith('```'):
                code_lines.append(linhas[i])
                i += 1
            if i < n and linhas[i].strip().startswith('```'):
                i += 1
            code_body = "\n".join(code_lines)
            blocos_html.append(f'<pre class="enunciado-code"><code>{code_body}</code></pre>')
            continue

        # Tabela: 2 ou mais linhas seguidas com o mesmo número (>= 1) de ' | '
        pipe_count = linha.count(' | ')
        if pipe_count >= 1 and i + 1 < n and linhas[i + 1].count(' | ') == pipe_count:
            _flush_texto()
            table_lines = [linha]
            j = i + 1
            while j < n and linhas[j].count(' | ') == pipe_count:
                table_lines.append(linhas[j])
                j += 1
            i = j

            header_cells = [c.strip() for c in table_lines[0].split(' | ')]
            thead = "".join(f"<th>{c}</th>" for c in header_cells)
            tbody_rows = []
            for row_ln in table_lines[1:]:
                cells = [c.strip() for c in row_ln.split(' | ')]
                tds = "".join(f"<td>{c}</td>" for c in cells)
                tbody_rows.append(f"<tr>{tds}</tr>")
            tbody = "".join(tbody_rows)
            blocos_html.append(
                f'<div class="enunciado-table-wrap">'
                f'<table class="enunciado-table"><thead><tr>{thead}</tr></thead><tbody>{tbody}</tbody></table>'
                f'</div>'
            )
            continue

        texto_buffer.append(linha)
        i += 1

    _flush_texto()

    # Imagens sem marcador aparecem ao fim do enunciado
    for im in imgs:
        if im['ordem'] not in usadas:
            blocos_html.append(_render_figure_html(im))

    return Markup("".join(blocos_html))
