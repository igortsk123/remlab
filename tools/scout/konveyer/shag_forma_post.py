"""Шаг `forma` с ОБЩЕЙ постановкой (`postanovka.py`, a1): модель есть всегда, приговор — пометкой (владелец 12.12 TG 5646, конвейер 2, T-20261212-12).

Покрашенная сырая сетка → постановка (низ, поворот, перёд по фото, мерки, опоры) → размер по карточке → `glb_forma`. Брак и «не проверено» товар не останавливают:
файл пишется при любом исходе, статус `proshla` только у годной без замечаний; иначе `ne_proshla` с причиной, начинающейся с «замечание» (твёрдый код; бракует только человек), «решает глаз» или «не проверено»
(договор запрещает файл при `ne_provereno`). Порядок шагов с таким правилом — `shagi-k2.json` (`ostanovka_posle_otkaza: false`). Деньги 0.
"""
import json
import os
import shutil
import tempfile
import time

import numpy as np

from . import kodom as KD
from . import kontrakt as K
from . import postanovka as PS
from . import forma_razmery as FRZ
from . import razmer_osi as RO
from . import shag_forma as F


def vneshnij_vhod(tovar, kontekst) -> dict:
    return {**F.vneshnij_vhod(tovar, kontekst), 'postanovka': K.sha_fayla(PS.__file__)}


def masshtaby(gabarit_m, card_sm) -> list:
    """Растяжка по осям Ш, В, Г до карточки; нет числа в карточке — среднее геометрическое остальных; нет ни одного — 1."""
    s = [(c / 100.0 / max(float(g), 1e-9)) if c else None for g, c in zip(gabarit_m, card_sm or [None] * 3)]
    est = [x for x in s if x]
    sr = float(np.exp(np.log(est).mean())) if est else 1.0
    return [x or sr for x in s]


ZAMECHANIE = 'замечание: '        # твёрдый код постановки — пометка, не приговор: бракует только человек, код слово «брак» не пишет (директор 21.12 11:45, Z99)


def prigovor(h: dict) -> tuple[str, str]:
    """Итог постановки → (полоса, причина для паспорта). Брак — только твёрдые коды: деление `postanovka.razdelit`, то же, что у конвейера 1 (совет 312, путь В).
    `status == 'brak'` постановка ставит при ЛЮБОЙ причине, и без деления перекос или пропорции выходили браком (11 из 33 «браков» партии к2 13.12)."""
    tverd, somn = PS.razdelit(h.get('prichiny') or [])
    somn = [f'{p["kod"]}: {p["tekst"]}' for p in somn]
    hvost = ' · решает глаз: ' + '; '.join(somn) if somn else ''
    if tverd:
        return 'brak', ZAMECHANIE + '; '.join(f'{p["kod"]}: {p["tekst"]}' for p in tverd) + hvost
    if h.get('ne_provereno'):
        return 'ne_provereno', 'не проверено: ' + '; '.join(h['ne_provereno']) + hvost
    glaz = somn + [str(x[1] if isinstance(x, (list, tuple)) else x) for x in h.get('glazom') or []]
    if glaz:
        return 'glazom', 'решает глаз: ' + '; '.join(glaz)
    return 'godna', ''


def ostanovka_po_razmeru(h: dict) -> bool:
    """Постановка остановилась по размеру («размер не сходится ни в каком порядке»): поворота нет, карточка к модели не ложится."""
    return any(str(x).startswith('размер:') for x in (h or {}).get('ne_provereno') or [])


def postavit(glb_syroy: str, dst: str, h: dict, card_sm, R: dict | None = None, dims_source=None) -> dict:
    """Впечатать поворот постановки (нет его — сетка как есть) и размер карточки в покрашенную сетку; низ на y = 0, центр по x и z. → числа.
    R задан (так зовёт шаг) — карточка форму НЕ маскирует (Z167-n9, владелец TG 6897): растяжка любой оси больше `post_rastyazhka_brak` ИЛИ постановка остановилась по размеру —
    поосевую растяжку не делаем, ставим единым масштабом по высоте карточки (нет высоты — по среднему геометрическому мер); причина — в `rastyazhka_otkazana`.
    Без R — как раньше (поосевая всегда): на этом стоят старые тесты постановки."""
    _, _, P = PS._libs()
    import mesh_rovno_razmer as RR
    M = np.asarray(h['M'], float) if h.get('M') is not None else np.eye(3)
    with tempfile.TemporaryDirectory(prefix='forma-post-') as td:
        flat, _cut = RR.flatten(glb_syroy, td)
        V = np.asarray(P.load(flat)[0], float) @ M.T
        gab = V.max(0) - V.min(0)
        s = masshtaby(gab, card_sm)
        otkaz = None
        formula = None
        staroe = None
        krug = None
        if R is not None:
            ro = RO.iz_nastroek(R)
            sr0 = float(np.exp(np.log(s).mean()))
            zhel = [round(100 * (x / sr0 - 1), 1) for x in s]
            brak_pct = 100 * float(R.get('post_rastyazhka_brak', RASTYAZHKA_BRAK))
            prich = None
            if RO.vkl(ro):                                   # формула Z267: судим Ш и В, глубину подгоняем (≤ 40 %) или оставляем своей; приговор — в `proverka_razmerov`
                s_f, formula = RO.masshtaby(s, ro, dims_source)
                staroe = {'zhel_pct': list(zhel), 'ostanovka': bool(ostanovka_po_razmeru(h))}      # что судило бы прежнее правило: формула брак в «годна» не переводит (a5 29.12)
                if card_sm and len(card_sm) == 3 and card_sm[0] and card_sm[2] and float(s[2]) > 0:                # Z292-2б: круглая карточка → форма в плане круглая; q = (Г/Ш модели) / (Г/Ш карточки) = s_Ш / s_Г до подгонки
                    krug = {'karta_sh': float(card_sm[0]), 'karta_g': float(card_sm[2]), 'q': round(float(s[0]) / float(s[2]), 3)}
                zhel = formula['otkloneniya']['ot_srednego_pct']
                if ostanovka_po_razmeru(h):
                    prich = 'постановка остановилась по размеру: карточка к модели не ложится'
                elif RO.vne_dopuska(formula['otkloneniya'], ro):
                    i, v = max(RO.mera_sudimyh(formula['otkloneniya'], ro), key=lambda t: abs(t[1]))
                    prich = f'размер оси «{RO.IMENA[i]}» {v:+.0f} % больше допуска {100 * float(ro.get("dopusk", 0.20)):g} %'
                else:
                    s = s_f
            elif ostanovka_po_razmeru(h):
                prich = 'постановка остановилась по размеру: карточка к модели не ложится'
            elif max(abs(x) for x in zhel) > brak_pct:
                prich = f'растяжка оси {max(zhel, key=abs):+.0f} % больше допуска {brak_pct:g} %'
            if prich:
                kv = (float(card_sm[1]) / 100.0 / max(float(gab[1]), 1e-9)) if card_sm and card_sm[1] else sr0
                s = [kv, kv, kv]
                otkaz = {'prichina': prich, 'zhelaemaya_pct': zhel, 'masshtab': 'единый по высоте карточки' if card_sm and card_sm[1] else 'единый по среднему мер'}
        M2 = np.diag(s) @ M
        V2 = V * s
        sdvig = -np.array([(V2[:, 0].min() + V2[:, 0].max()) / 2, V2[:, 1].min(), (V2[:, 2].min() + V2[:, 2].max()) / 2])
        tmp = os.path.join(td, 'glb_forma.glb')
        P.bake(flat, tmp, M2, sdvig)
        shutil.copyfile(tmp, dst)
    sr = float(np.exp(np.log(s).mean()))
    out = {'povernuto_postanovkoj': h.get('M') is not None, 'gabarit_sm': [round(float(x) * 100, 1) for x in V2.max(0) - V2.min(0)],
           'rastyazhka_osi_pct': [round(100 * (x / sr - 1), 1) for x in s]}
    if otkaz:
        out['rastyazhka_otkazana'] = otkaz
    if formula:
        out['formula_razmerov'] = formula                         # оба расчёта (от среднего и от карточки), судьба глубины: читает `proverka_razmerov`
        out['staroe_pravilo'] = staroe
        if krug:
            out['razmery_kruglogo'] = krug
    return out


def affinnoe(syroj: str, postavlen: str, dopusk_m: float = 1e-4):
    """Аффинное преобразование «сырая → поставленная» (поворот постановки, растяжка по карточке, сдвиг низом на пол). Постановка сетку не перестраивает — порядок граней и вершин, UV те же,
    вершины поставленной = точное аффинное от сырой (опыт 13.12 на товаре к4: ошибка 0,0 м). → (M2 3×3, сдвиг 3) для `P.bake` или None: число вершин разное / не аффинное (> `dopusk_m`)."""
    import trimesh
    a = trimesh.load(syroj, force='mesh', process=False)
    b = trimesh.load(postavlen, force='mesh', process=False)
    if len(a.vertices) != len(b.vertices) or len(a.faces) != len(b.faces) or not np.array_equal(a.faces, b.faces):
        return None
    A = np.c_[np.asarray(a.vertices, float), np.ones(len(a.vertices))]
    X, *_ = np.linalg.lstsq(A, np.asarray(b.vertices, float), rcond=None)
    if float(np.abs(A @ X - np.asarray(b.vertices, float)).max()) > dopusk_m:
        return None
    return X[:3].T, X[3]


def postavit_affinno(glb: str, dst: str, M2, sdvig) -> None:
    """Применить найденное `affinnoe` к другой сетке в том же кадре (после швов, до цвета): текстура и порядок граней сохраняются, как в `postavit`."""
    _, _, P = PS._libs()
    import mesh_rovno_razmer as RR
    with tempfile.TemporaryDirectory(prefix='forma-post-') as td:
        flat, _cut = RR.flatten(glb, td)
        tmp = os.path.join(td, 'glb_postavlen.glb')
        P.bake(flat, tmp, np.asarray(M2, float), np.asarray(sdvig, float))
        shutil.copyfile(tmp, dst)


def otkaz_v_polosu(polosa: str, why: str, ot: dict | None) -> tuple[str, str]:
    """Растяжку по карточке не сделали (`postavit`: форма не той пропорции) — форма поставлена как есть единым масштабом: полоса «не проверено» с причиной, слово за человеком.
    Брак твёрдого кода остаётся браком; «годна» и «глазом» здесь невозможны."""
    if not ot or polosa == 'brak':
        return polosa, why
    chislo = ', '.join('%+.0f' % x for x in ot['zhelaemaya_pct'])
    return 'ne_provereno', ((why + ' · ') if why else '') + f"не проверено: размер карточки не натянут на форму ({ot['prichina']}; по осям Ш·В·Г нужна растяжка {chislo} % — форма не той пропорции), модель поставлена {ot['masshtab']}"


def proverki_formy(glb: str, rgba: str, kar: dict, R: dict) -> dict:
    """Проверки шага 4 канона (`forma_check`: подложка, куски, дыры, силуэт, ниши, задняя стенка, спинка, пропорции) на поставленной модели. Только пометка «смотреть глазом»:
    брак ставит постановка твёрдыми кодами (совет 312), пороги forma_check дают ложные срабатывания. Рябь граней — не причина (та же, что в шаге «форма»)."""
    try:
        import forma_check as FC
        card = kar.get('card_cm')
        fc = FC.check(glb, rgba, kar['role'] or None, R=F._pravila_formy(FC, R), name=kar.get('name') or None, dims_h_cm=card[1] if card else None,
                      card_params=kar.get('params') or None)
    except Exception as e:  # noqa: BLE001 — сбой проверки не брак товара
        return {'itog': 'ne_provereno', 'prichiny': [], 'ne_provereno': [f'проверки формы упали: {type(e).__name__}: {str(e)[:120]}']}
    fc.pop('_sil', None)
    return {'itog': fc.get('итог'), 'prichiny': [p for p in fc.get('причины') or [] if not any(m in p for m in R['myagkie_prichiny'])],
            'ne_provereno': fc.get('не_проверено') or [], 'versiya': fc.get('версия')}


def s_proverkami(polosa: str, why: str, pf: dict) -> tuple[str, str]:
    """Добавить к приговору постановки пометку проверок формы: годная с замечаниями — «глазом»; брак и «не проверено» остаются, причина дополняется."""
    chto = '; '.join(pf.get('prichiny') or pf.get('ne_provereno') or [])
    if pf.get('itog') == 'ok' or not chto:
        return polosa, why
    return ('glazom' if polosa == 'godna' else polosa), (why + ' · ' if why else '') + 'проверки формы (смотреть глазом): ' + chto


RASTYAZHKA_GLAZOM, RASTYAZHKA_BRAK = 0.10, 0.20        # растяжка оси от среднего: 10–20 % — глазом, > 20 % — брак по размерам (круг 1 Astra, директор 25.12; пороги — dop forma.post_rastyazhka_*)
OSI = ('ширина', 'высота', 'глубина')


def prigovor_razmerov(rastyazhka_pct, frz: dict | None, R: dict | None = None) -> tuple[str, str]:
    """Размеры против карточки ДО покраски → ('brak' | 'glazom' | '', причина). Брак по размерам ставит код (ADR-0578, слово владельца TG 4332), поэтому текст — со словом «брак»:
    1) форма корпуса против каталога (`forma_razmery`: клин, дыра сзади, крыша; габарит после постановки равен карточке) — отказ → брак;
    2) растяжка любой оси от среднего: больше `post_rastyazhka_brak` (20 %) — брак, от `post_rastyazhka_glazom` (10 %) — глазом. Ось без числа в карточке (текстиль без высоты) растяжки не имеет (0).
    Постановка подгоняет каждую ось под карточку молча: неверную форму она не отвергала, а вытягивала."""
    R = R or {}
    brak_pct = 100 * float(R.get('post_rastyazhka_brak', RASTYAZHKA_BRAK))
    glaz_pct = 100 * float(R.get('post_rastyazhka_glazom', RASTYAZHKA_GLAZOM))
    brak, glaz = [], []
    if frz and frz.get('primenimo') and not frz.get('ok', True):
        brak.append(frz.get('prichina') or FRZ.BRAK)
    pct = [float(x) for x in (rastyazhka_pct or [])]
    if pct:
        k = max(range(len(pct)), key=lambda i: abs(pct[i]))
        po_osyam = ', '.join('%+.0f' % x for x in pct)
        tekst = f'растяжка оси «{OSI[k]}» {pct[k]:+.0f} % от среднего (по осям Ш·В·Г: {po_osyam} %)'
        if abs(pct[k]) > brak_pct:
            brak.append(f'{FRZ.BRAK}: {tekst}, допуск {brak_pct:g} % — форма не той пропорции, карточка её только маскирует')
        elif abs(pct[k]) > glaz_pct:
            glaz.append(f'{tekst}, допуск {glaz_pct:g} %')
    if brak:
        return 'brak', '; '.join(brak) + ((' · решает глаз: ' + '; '.join(glaz)) if glaz else '')
    if glaz:
        return 'glazom', 'решает глаз: ' + '; '.join(glaz)
    return '', ''


def prigovor_po_formule(formula: dict | None, frz: dict | None, ro: dict) -> tuple[str, str]:
    """Формула Z267 → ('glazom' | '', причина). Брака нет (ADR-0578): судимые оси (Ш, В) — `razmer_osi.prigovor`; глубина — человеку только если подгонка не сделана из-за предела;
    форма корпуса (`forma_razmery` с формулой, текст уже «проверить человеком») — отказ дополняет причину."""
    teksty = []
    if formula:
        korpus = bool(frz and frz.get('primenimo'))             # у корпуса про глубину говорит forma_razmery («равномерно сплющен…»), второй раз не повторяем
        p, t = RO.prigovor(formula['otkloneniya'], None if korpus else formula['glubina'], ro)
        if p:
            teksty.append(t)
    if frz and frz.get('primenimo') and not frz.get('ok', True):
        teksty.append(frz.get('prichina') or RO.HUMAN)
    return ('glazom', ' · '.join(teksty)) if teksty else ('', '')


def proverka_razmerov(dst: str, card, kar: dict, chisla: dict, polosa: str, why: str, R: dict) -> tuple[str, str]:
    """Размеры до покраски на поставленной модели: числа в паспорт, приговор вшит в полосу шага (брак/глазом). Сбой самой проверки — не брак: пометка в числах."""
    ro = RO.iz_nastroek(R)
    formula = chisla.get('formula_razmerov') if RO.vkl(ro) else None                 # формула Z267: ось «глубина» не судится, приговор — только «проверить человеком»
    try:
        frz = (FRZ.proverit_glb(dst, card, kar.get('role'), formula=ro, glubina=(formula or {}).get('glubina'))
               if RO.vkl(ro) else FRZ.proverit_glb(dst, card, kar.get('role')))
    except Exception as e:  # noqa: BLE001 — сбой проверки не брак товара
        frz = None
        chisla['forma_razmery'] = {'oshibka': f'{type(e).__name__}: {str(e)[:120]}'}
    if frz is not None:
        chisla['forma_razmery'] = {k: frz[k] for k in ('primenimo', 'ok', 'chisla')}
    if RO.vkl(ro):
        p, tekst = prigovor_po_formule(formula, frz, ro)
        kr = chisla.get('razmery_kruglogo') or {}                                    # Z292-2б: круглое, а в плане вытянуто → «проверить человеком» (формула Б глубину из типа не видит)
        t_kr = RO.krugloe_vytyanuto(kar.get('role'), kr.get('karta_sh'), kr.get('karta_g'), kr.get('q'), ro) if kr else ''
        if t_kr:
            p, tekst = 'glazom', (tekst + ' · ' if tekst else '') + t_kr
        if chisla.get('net_osi'):                                                   # Z322: ось без числа в карточке не судилась — «годна» формула не ставит
            p, tekst = 'glazom', (tekst + ' · ' if tekst else '') + RO.tekst_net_osi(chisla['net_osi'])
        st = chisla.get('staroe_pravilo') or {}                                     # прежнее правило поставило бы размерный брак → формула «годна» не ставит, минимум «проверить человеком»
        brak_pct = 100 * float((R or {}).get('post_rastyazhka_brak', RASTYAZHKA_BRAK))
        zh = [float(x) for x in (st.get('zhel_pct') or [])]
        if st.get('ostanovka'):
            t_st = 'прежнее правило: постановка остановилась по размеру — карточка к модели не ложится, брак'
        elif zh and max(abs(x) for x in zh) > brak_pct:
            t_st = f'прежнее правило: растяжка оси {max(zh, key=abs):+.0f} % больше допуска {brak_pct:g} % — брак по размеру'
        else:
            t_st = ''
        p, tekst = RO.staroe_brak_minimum(p, tekst, bool(t_st), t_st)
        chisla['razmery_polosa'] = p or 'godna'
        if p:
            return ('glazom' if polosa == 'godna' else polosa), (why + ' · ' if why else '') + tekst
        return polosa, why
    zhel = (chisla.get('rastyazhka_otkazana') or {}).get('zhelaemaya_pct')           # растяжку не сделали (Z167-n9) — приговор судит ту, что понадобилась бы: форма не той пропорции
    p, tekst = prigovor_razmerov(zhel or chisla.get('rastyazhka_osi_pct'), frz, R)
    chisla['razmery_polosa'] = p or 'godna'
    if p == 'brak':
        return 'brak', tekst + (' · ' + why if why else '')
    if p == 'glazom':
        return ('glazom' if polosa == 'godna' else polosa), (why + ' · ' if why else '') + tekst
    return polosa, why


def syroj_sm(glb: str) -> list:
    """Габарит сырой сетки без масштабов узлов, см."""
    _, _, P = PS._libs()
    import mesh_rovno_razmer as RR
    with tempfile.TemporaryDirectory(prefix='forma-post-') as td:
        V = np.asarray(P.load(RR.flatten(glb, td)[0])[0], float)
    return [float(x) * 100 for x in V.max(0) - V.min(0)]


def run(tovar, kontekst):
    t0 = time.time()
    if KD.est(tovar):
        return KD.propustit(tovar, 'glb_syroy', 'glb_forma', 'форма')
    R = F._rules(kontekst)
    kar = F.kartochka(tovar, kontekst)
    if any(w == (kar['role'] or '').lower() for w in R['ploskie_roli']):
        return K.ne_primenyaetsya(f'{kar["role"]}: плоскость с фото, не меш — делается кодом', vremya_s=round(time.time() - t0, 2))
    src, rgba = tovar.fayl('glb_syroy'), tovar.fayl('rgba')
    card = kar.get('card_cm')
    ro_n = RO.iz_nastroek(R)
    net_osi0 = RO.net_osi(card, kar.get('role'), ro_n) if RO.vkl(ro_n) else []     # Z322: нет Ш или В в карточке — считаем до «подушки-лица» и подстановки средних
    params_fake = not kar.get('params')
    kar['params'] = kar.get('params') or (F._fake_params(card) if card and all(card) else {})
    lico = None
    if card and card[1] is None:                                    # подушка: два числа карточки — лицо, толщина — доля меньшей стороны (как в shag_forma)
        lico = F.litso_podushki(card, syroj_sm(src), kar.get('role'))
        if lico is not None:
            card, os_t = lico
            kar = dict(kar, card_cm=card, os_tolshchiny=os_t, params=F._fake_params(card))
    with tempfile.TemporaryDirectory(prefix='forma-post-') as rab:       # без `rabota` постановка оставляет свою папку в /tmp (≈ 10 МБ на товар) — /tmp 1,7 ГБ
        try:
            h = PS.postanovka(src, rgba, kar, rabota=rab)
        except Exception as e:  # noqa: BLE001 — сбой нашей постановки не брак товара и не повод остаться без модели
            h = {'status': 'ne_provereno', 'ne_provereno': [f'постановка упала: {type(e).__name__}: {str(e)[:120]}'], 'prichiny': []}
    polosa, why = prigovor(h)
    if not card:
        polosa, why = ('brak' if polosa == 'brak' else 'ne_provereno'), (why or 'не проверено') + '; нет размеров карточки'
    dst = tovar.novyj_put('glb_forma')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    chisla = {'polosa': polosa, 'karta_sm': card, 'rol': kar['role'], 'prichiny_kody': sorted({p['kod'] for p in h.get('prichiny') or []}),
              'zametki': h.get('zametki') or [], 'shagi_postanovki': h.get('shagi') or {}}
    if net_osi0:
        chisla['net_osi'] = net_osi0
    try:
        card = h.get('karta_sm') or card                              # числа карточки, расставленные постановкой по осям модели (3а), — их и ставим; Z167-n9
        if card != kar.get('card_cm'):                                # и проверки формы (пропорции против карточки) читают те же числа, не исходные
            kar = dict(kar, card_cm=card, params=F._fake_params(card) if params_fake else kar['params'])
        chisla['karta_sm'] = card
        kw_f = {'dims_source': kar.get('dims_source')} if RO.vkl(RO.iz_nastroek(R)) else {}          # выключено — вызов postavit ровно прежний
        chisla.update(postavit(src, dst, h, card, R, **kw_f))
    except Exception as e:  # noqa: BLE001
        return K.ne_provereno(f'сырой файл не поставлен: {type(e).__name__}: {str(e)[:160]}', vremya_s=round(time.time() - t0, 2))
    polosa, why = otkaz_v_polosu(polosa, why, chisla.get('rastyazhka_otkazana'))
    chisla['forma_check'] = proverki_formy(dst, rgba, kar, R)
    polosa, why = s_proverkami(polosa, why, chisla['forma_check'])
    if (getattr(kontekst, 'dop', None) or {}).get('forma_razmery_v_post'):       # круг 1 Astra: размеры и растяжка — до покраски, брак кодом (ключ dop k6/k6t)
        polosa, why = proverka_razmerov(dst, card, kar, chisla, polosa, why, R)
    chisla['polosa'] = polosa
    if lico is not None:
        chisla['tolshchina_podushki'] = {'sm': card[kar['os_tolshchiny']], 'istochnik': 'доля меньшей стороны лица (карточка толщины не называет)'}
    rez = K.Rezultat(status='proshla' if polosa == 'godna' else 'ne_proshla', prichina=why[:600], vyhod={'glb_forma': dst},
                     chisla=json.loads(json.dumps(chisla, ensure_ascii=False, default=str)), vremya_s=round(time.time() - t0, 2))
    F.vertikal_korpusa(rez, kar, tovar, status_glazom='ne_proshla')   # корпус не остаётся наклонённым и в конвейере 2
    F.proverka_naklona(rez, kar, tovar, status_glazom='ne_proshla')
    F.proverka_sverhu(rez, kar, tovar)
    F.proverka_krivo(rez, kar, tovar, status_glazom='ne_proshla', kontekst=kontekst)
    F.po_resheniyu_cheloveka(rez, tovar, kontekst)
    K.otmetit_net_klyucha(rez, rez.chisla.get('shagi_postanovki'))
    return rez


nuzhen_klyuch = PS.nuzhen_klyuch                        # run.py: без ключа пачку не начинать
