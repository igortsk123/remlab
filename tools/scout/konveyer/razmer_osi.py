"""Формула размеров (Z267; владелец TG 870 ❓28: «длина и ширина ±20 % от карточки, ГЛУБИНУ не бракуем — подгоняем»; Astra otvet-napr7 2912-194636).

Один источник чисел и расчётов для шести мест (`shag_forma_post`, `shag_forma`, `forma_razmery`, `splyushch`, `mesh_rovno_razmer`): правила — `rules/razmery-osi.json`,
выключено (`vkl=false`) — тогда ни одно место не меняет поведения. Включение — решение директора после подтверждения осей владельцем.

ADR-0578: автоматическая проверка размеров выставляет только «проверить человеком» с указанием причины; окончательный брак и решение о переделке принимает человек.
Здесь брака нет вовсе: приговор — ('glazom', «проверить человеком: …») или ''.

Два расчёта, которые нельзя путать (Astra п.2):
  ot_srednego  — растяжка оси от СРЕДНЕГО масштаба судимых осей (s_i / geomean(s_судимых) − 1; s = карточка / модель по оси): то, что считал сухой счёт варианта Б;
  ot_kartochki — отклонение оси от карточки при опоре на другую судимую ось: max(q, 1/q) − 1, q = s_Ш / s_В. Для двух осей строже: допуск 20 % по среднему пропускает q до 1,44,
                 по карточке — только до 1,20.
Какой из двух считать «±20 % от карточки» — решает `mera` в правилах (по умолчанию ot_srednego); оба расчёта пишутся в числа паспорта.
"""
from __future__ import annotations

import json
import os

import numpy as np

PRAVILA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'razmery-osi.json')
IMENA = ('ширина', 'высота', 'глубина')
HUMAN = 'проверить человеком'
ADR_0578 = 'автоматическая проверка размеров выставляет только «проверить человеком» с указанием причины; окончательный брак и решение о переделке принимает человек (ADR-0578)'


def pravila(path: str = PRAVILA) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def iz_nastroek(R: dict | None) -> dict:
    """Правила формулы: `R['razmery_osi']` (dop forma — так тесты и пробные линии включают её точечно), иначе файл."""
    return (R or {}).get('razmery_osi') or pravila()


def vkl(RO: dict) -> bool:
    return bool(RO.get('vkl'))


def indeksy(RO: dict) -> list[int]:
    return [IMENA.index(x) for x in RO['osi_sudim']]


def _geo(x) -> float:
    return float(np.exp(np.log(np.asarray(x, float)).mean()))


def _r(x: float) -> float:
    return round(float(x), 6)                     # граница ровно 20 % — годна; не ломаемся о хвосты float


def otkloneniya(s, RO: dict) -> dict:
    """s — масштабы [Ш, В, Г] = карточка / модель. → оба расчёта (в процентах), средний масштаб судимых осей, номера судимых осей.
    ot_srednego — по всем трём осям от среднего судимых (глубина — для подгонки и информации); ot_kartochki — только у судимых осей."""
    J = indeksy(RO)
    sr = _geo([s[i] for i in J])
    ot_sr = [100 * (float(s[i]) / sr - 1) for i in range(3)]
    ot_kart = [None, None, None]
    for i in J:
        drugie = [j for j in J if j != i]
        ot_kart[i] = (max((100 * (float(s[i]) / float(s[j]) - 1) for j in drugie), key=abs) if drugie else 0.0)
    return {'sr': sr, 'sudim': J, 'ot_srednego_pct': [round(x, 1) for x in ot_sr], 'ot_kartochki_pct': [None if x is None else round(x, 1) for x in ot_kart],
            'ot_kartochki_para_pct': (round(100 * (max(float(s[J[0]]) / float(s[J[1]]), float(s[J[1]]) / float(s[J[0]])) - 1), 1) if len(J) == 2 else None)}


def mera_sudimyh(ot: dict, RO: dict) -> list[tuple[int, float]]:
    """[(ось, %)] судимых осей по выбранной мере. ot_kartochki: обе оси пары получают одно число — худшее max(q, 1/q) − 1 (проверка симметрична по осям)."""
    J = ot['sudim']
    if RO.get('mera', 'ot_srednego') == 'ot_kartochki':
        par = ot['ot_kartochki_para_pct']
        if par is not None:
            i = max(J, key=lambda j: abs(ot['ot_kartochki_pct'][j]))
            return [(j, par if j == i else ot['ot_kartochki_pct'][j]) for j in J]
        return [(j, ot['ot_kartochki_pct'][j]) for j in J]
    return [(j, ot['ot_srednego_pct'][j]) for j in J]


def glubina_iz_tipa(dims_source, RO: dict) -> bool:
    """Глубина карточки взята из среднего по типу? dims_source нет вовсе — по `glubina_bez_istochnika` (по умолчанию — как «из типа»: подгонять запрещено)."""
    if dims_source is None or str(dims_source).strip() == '':
        return RO.get('glubina_bez_istochnika', 'ne_podgonyat') != 'podgonyat'
    return any(m in str(dims_source) for m in RO.get('glubina_iz_tipa', ['prior']))


def glubina(ot: dict, RO: dict, iz_tipa: bool) -> dict:
    """Судьба глубины: {'zhelaemaya_pct', 'podgonyat': bool, 'prichina': '' | текст, 'chelovek': bool}.
    iz_tipa — подгонку запрещаем, человеку не пишем (глубина карточки недостоверна — пометка в числах); |растяжка| > glubina_podgonka_max — не подгоняем, человеку до подгонки."""
    zhel = ot['ot_srednego_pct'][2]
    maks = 100 * float(RO.get('glubina_podgonka_max', 0.40))
    if iz_tipa:
        return {'zhelaemaya_pct': round(zhel, 1), 'podgonyat': False, 'chelovek': False, 'iz_tipa': True,
                'prichina': 'глубина карточки взята из среднего по типу — автоподгонку не делаем (модель остаётся своей глубины)'}
    if abs(_r(zhel)) > maks:
        return {'zhelaemaya_pct': round(zhel, 1), 'podgonyat': False, 'chelovek': True, 'iz_tipa': False,
                'prichina': f'глубина: до карточки нужна растяжка {zhel:+.0f} % > {maks:g} % — подгонку не делаем, решает человек до подгонки'}
    return {'zhelaemaya_pct': round(zhel, 1), 'podgonyat': True, 'chelovek': False, 'iz_tipa': False, 'prichina': ''}


def vne_dopuska(ot: dict, RO: dict) -> bool:
    """Любая судимая ось дальше `dopusk` по выбранной мере — поосевую растяжку не делаем (карточка форму только замаскирует)."""
    return any(abs(_r(x)) > 100 * float(RO.get('dopusk', 0.20)) for _, x in mera_sudimyh(ot, RO))


def masshtaby(s, RO: dict, dims_source=None) -> tuple[list, dict]:
    """Масштабы для постановки по формуле → ([Ш, В, Г], инфо). Судимые оси (Ш, В) тянем до карточки (приговор судит их отдельно), глубина — подгонка или средний масштаб судимых.
    Решение «судимая ось вне допуска — не растягивать вовсе» принимает вызывающий (`vne_dopuska`): шаг ставит модель единым масштабом и пишет причину."""
    ot = otkloneniya(s, RO)
    g = glubina(ot, RO, glubina_iz_tipa(dims_source, RO))
    out = [float(x) for x in s]
    if not g['podgonyat']:
        out[2] = ot['sr']
    return out, {'otkloneniya': ot, 'glubina': g}


def prigovor(ot: dict, gl: dict | None, RO: dict) -> tuple[str, str]:
    """('' | 'glazom', причина). Судимые оси: > dopusk — «проверить человеком», glazom_ot…dopusk — тоже на глаз (как «10–20 %» шага). Глубина: человеку только если растяжка > предела подгонки."""
    dop, gl_ot = 100 * float(RO.get('dopusk', 0.20)), 100 * float(RO.get('glazom_ot', 0.10))
    mera = RO.get('mera', 'ot_srednego')
    chisla = mera_sudimyh(ot, RO)
    i, v = max(chisla, key=lambda t: abs(t[1]))
    po_osyam = ', '.join(f'{IMENA[j]} {x:+.0f}' for j, x in chisla)
    text = []
    if abs(_r(v)) > dop:
        text.append(f'{HUMAN}: размер оси «{IMENA[i]}» {v:+.0f} % против карточки ({po_osyam} %; мера {mera}), допуск {dop:g} % — форма не той пропорции или карточка неверна, решает человек')
    elif abs(_r(v)) > gl_ot:
        text.append(f'{HUMAN}: размер оси «{IMENA[i]}» {v:+.0f} % против карточки ({po_osyam} %; мера {mera}), от {gl_ot:g} % — на глаз')
    if gl and gl.get('chelovek'):
        text.append(f'{HUMAN}: {gl["prichina"]}')
    return ('glazom', ' · '.join(text)) if text else ('', '')


def staroe_brak_minimum(p: str, t: str, staroe_brak: bool, t_staroe: str = '') -> tuple[str, str]:
    """Правило a5 (Astra п.5, ADR-0578, 29.12): формула размеров НИКОГДА не переводит прежний размерный «брак» в «годна». Она его только снимает до «проверить человеком» (причина — размер);
    «годна» ставят другие проверки формы/цвета/текстуры или человек. p — приговор формулы ('' | 'glazom'), staroe_brak — прежнее правило поставило бы брак по размеру."""
    if p or not staroe_brak:
        return p, t                                   # уже «проверить человеком» или прежнего брака не было
    return 'glazom', f'{HUMAN}: {t_staroe or "прежнее правило ставило брак по размеру"} — размер сам «годна» не ставит, решают другие проверки формы/цвета/текстуры или человек (ADR-0578)'


def net_osi(card_sm, rol, RO: dict) -> list[str]:
    """Z322 (a5 29.12, итог Z310): в карточке нет числа по судимой оси (Ш или В) — формула эту ось НЕ судила (число подставили: среднее остальных или размер с самой модели), «размерной проблемы не видно» ≠ «годна».
    → имена осей без числа ('' нет); пусто и когда ключ `net_osi.minimum` не «chelovek», и когда карточки нет вовсе (шаг и так «не проверено: нет размеров карточки»).
    Исключение — высота у текстиля без высоты по природе (подушка, плед, шторы; слово владельца TG 5048, `dimless.bez_vysoty_po_prirode`): `net_osi.tekstil_bez_vysoty = propustit` (по умолчанию)."""
    nastr = RO.get('net_osi') or {}
    if nastr.get('minimum', 'chelovek') != 'chelovek' or not card_sm or len(card_sm) != 3:
        return []
    try:
        import dimless as DL
    except ImportError:                                          # pragma: no cover — как пакет
        from tools.scout import dimless as DL
    net = []
    for i in indeksy(RO):
        try:
            est = float(card_sm[i]) > 0
        except (TypeError, ValueError):
            est = False
        if est:
            continue
        if IMENA[i] == 'высота' and nastr.get('tekstil_bez_vysoty', 'propustit') == 'propustit' and DL.bez_vysoty_po_prirode(rol):
            continue
        net.append(IMENA[i])
    return net


def tekst_net_osi(osi: list[str]) -> str:
    return (f'{HUMAN}: в карточке нет размера по оси «{"», «".join(osi)}» — по ней модель не сверялась (число подставлено: среднее остальных осей или размер с самой модели), '
            f'размер сам «годна» не ставит, решает человек (ADR-0578)')


def krugloe_vytyanuto(rol, karta_sh, karta_g, q, RO: dict) -> str:
    """Z292-2б: круглая карточка (Ш = Г: кашпо, ваза, лампа, торшер) → модель в плане тоже круглая. q = (Г/Ш модели) / (Г/Ш карточки), должно быть ≈ 1.
    Глубину круглого берём как достоверную (она равна диаметру), поэтому слепое место формулы «глубина из типа не судится» здесь закрыто: кашпо «два горшка» q = 3,04, остальные 81 из 82 — в пределах ±40 % (замер Z292-2а).
    → '' | причина «проверить человеком»; глубину не подгоняем."""
    kr = RO.get('krugloe') or {}
    if kr.get('porog') is None:                       # выключатель — число: null = проверка не действует (булево здесь считалось бы новым выключателем)
        return ''
    if not any(w in (rol or '').lower() for w in kr.get('roli', [])):
        return ''
    try:
        a, g, q = float(karta_sh), float(karta_g), float(q)
    except (TypeError, ValueError):
        return ''
    if a <= 0 or g <= 0 or q <= 0 or abs(a - g) > float(kr.get('karta_ravna', 0.05)) * max(a, g):
        return ''                                     # карточка не круглая (Ш ≠ Г): не наш случай
    porog = float(kr.get('porog', 0.40))
    if abs(q - 1) <= porog:
        return ''
    return (f'{HUMAN}: круглое (в карточке Ш = Г = {g:g} см), а модель в плане вытянута: отношение Г к Ш у модели в {q:.2f} раза против карточки, допуск {100 * porog:g} % — '
            f'«два тела» или чужая форма, глубину не подгоняем')
