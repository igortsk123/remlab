"""Z3473 (p21): порода дерева по названию цвета в карточке («Береза», «Дуб Барбера», «Орех Карини», «Ясень натуральный») → порода библиотеки Z3403.
Общее правило, без номеров товаров. Порода определена только когда слово цвета однозначно называет породу; «Древесный», «Лес», «Натуральный» породой не считаются.
Не нашли или названо две разные породы → 'неизвестна' (образец не выбирается, UNKNOWN вместо угадывания). Декоры вроде «Сонома», «Вотан» — это дуб (декор ЛДСП), помечается уверенностью 'dekor'."""
import re

VERSIYA = 'z3473-1'

# латиница, похожая на кириллицу, в названиях карточек («Ореx»): приводим к кириллице
_GOMOGLIFY = str.maketrans({'a': 'а', 'c': 'с', 'e': 'е', 'o': 'о', 'p': 'р', 'x': 'х', 'y': 'у', 'k': 'к', 'm': 'м', 't': 'т', 'h': 'н'})

# основа слова → порода (формы библиотеки Z3403: «берёза» с ё), уверенность: 'nazvana' — слово прямо называет породу, 'dekor' — известный декор этой породы
OSNOVY = (
    ('дуб', 'дуб', 'nazvana'), ('берез', 'берёза', 'nazvana'), ('орех', 'орех', 'nazvana'),
    ('ясен', 'ясень', 'nazvana'), ('бук', 'бук', 'nazvana'), ('вишн', 'вишня', 'nazvana'), ('клен', 'клён', 'nazvana'),
    ('сосн', 'сосна', 'nazvana'), ('лиственниц', 'лиственница', 'nazvana'), ('тик', 'тик', 'nazvana'),
    ('пихт', 'пихта', 'nazvana'), ('венге', 'венге', 'nazvana'), ('красное дерево', 'красное дерево', 'nazvana'),
    ('сонома', 'дуб', 'dekor'), ('вотан', 'дуб', 'dekor'), ('канзас', 'дуб', 'dekor'),
)
# породы, для которых в библиотеке Z3403 есть название класса (PORODY); остальные — честное «образцов нет»
V_BIBLIOTEKE = {'дуб', 'орех', 'сосна', 'ясень', 'берёза', 'бук', 'вишня', 'клён', 'тик', 'красное дерево', 'бамбук', 'фанера', 'лиственница'}


def normalizovat(tekst):
    s = str(tekst or '').lower().replace('ё', 'е')
    return s.translate(_GOMOGLIFY)


def _slova(tekst):
    return [w for w in re.split(r'[^а-я]+', normalizovat(tekst)) if w]


def poroda_po_cvetu(nazvanie_cveta):
    """→ dict: poroda ('неизвестна' если не определена), uverennost ('nazvana'|'dekor'|'net'), slovo, v_biblioteke (bool), prichina."""
    slova = _slova(nazvanie_cveta)
    nashli = []     # (порода, уверенность, слово)
    s = ' '.join(slova)
    for osnova, poroda, uv in OSNOVY:
        if ' ' in osnova:
            if osnova in s:
                nashli.append((poroda, uv, osnova))
            continue
        for w in slova:
            # основа — НАЧАЛО слова. Короткие основы (до 3 букв: дуб, бук, тик) — только слово целиком или «…ов…» (дубовый, буковый): иначе «Букле» стало бы буком
            korotkaya = len(osnova) <= 3
            if w == osnova or (not korotkaya and w.startswith(osnova)) or (korotkaya and w.startswith(osnova + 'ов')):
                nashli.append((poroda, uv, w))
                break
    porody = {p for p, _, _ in nashli}
    if not nashli:
        return {'poroda': 'неизвестна', 'uverennost': 'net', 'slovo': None, 'v_biblioteke': False, 'prichina': 'в названии цвета нет слова породы'}
    if len(porody) > 1:
        return {'poroda': 'неизвестна', 'uverennost': 'net', 'slovo': ' / '.join(sorted({w for _, _, w in nashli})), 'v_biblioteke': False,
                'prichina': 'названо несколько разных пород: %s' % ', '.join(sorted(porody))}
    p, uv, w = sorted(nashli, key=lambda x: (x[1] != 'nazvana', x[0]))[0]
    return {'poroda': p, 'uverennost': uv, 'slovo': w, 'v_biblioteke': p in V_BIBLIOTEKE, 'prichina': ''}
