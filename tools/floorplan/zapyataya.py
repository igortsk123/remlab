"""Висячая запятая в ответе читалки: `"notes": "…",\n }` — и весь лист «отказ: ответ не разобрался» (ответ e008, T-20261213-etazhi-prohod).
Чинится ТОЛЬКО она: запятая вне строк, после значения, перед `}` или `]`. Всё прочее битое остаётся битым — «чинить что угодно» нельзя.
Правка идёт лишь тогда, когда прежний разбор отказал: ответ, который разбирался раньше, разбирается так же."""
import re

_TOK = re.compile(r'"(?:[^"\\]|\\.)*"|,(?=\s*[}\]])', re.S)     # строка целиком ИЛИ запятая перед закрывающей скобкой


def pochinit(raw: str) -> tuple[str, int]:
    """→ (текст без висячих запятых, сколько убрано). Правится с первой `{`: кавычки в словах до JSON разбор строк не сбивают."""
    i = raw.find('{')
    if i < 0:
        return raw, 0
    telo, n = raw[i:], 0

    def zamena(m):
        nonlocal n
        if m[0] != ',':
            return m[0]
        do = telo[:m.start()].rstrip()
        if not do or do[-1] in ',[{:':                          # `[,]`, `{,}`, `,,}`, `"a":,}` — не висячая запятая, а пропуск
            return ','
        n += 1
        return ''

    telo = _TOK.sub(zamena, telo)
    return raw[:i] + telo, n


def vstroit(E) -> None:
    """Разбор раннера (`vetka_a_eval.extract_json` снимка — он пишет plan.json, его же спрашивает `opus_agent.net_plana`) терпим к висячей запятой."""
    prezhnij = E.extract_json
    if hasattr(prezhnij, 'prezhnij'):
        return

    def extract_json(raw):
        d = prezhnij(raw)
        if d is None:
            t, n = pochinit(raw or '')
            d = prezhnij(t) if n else None
        return d

    extract_json.prezhnij = prezhnij
    E.extract_json = extract_json


def skolko(E, raw: str) -> int:
    """Сколько запятых понадобилось убрать, чтобы этот ответ разобрался (0 — разбирался сам или не разобрался вовсе) — для строки в журнале чтения."""
    prezhnij = getattr(E.extract_json, 'prezhnij', None)
    if prezhnij is None or prezhnij(raw) is not None:
        return 0
    t, n = pochinit(raw)
    return n if n and prezhnij(t) is not None else 0
