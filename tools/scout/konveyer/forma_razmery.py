"""Форма корпусной мебели против размеров каталога (Z99, владелец TG 4322/4326/4332). Шаг forma, до покраски.

Нейросеть по одному фото «в лоб» может придумать бок и зад: спереди шкаф как на фото, а сбоку клин, сзади дыра, крыша перекошена
(Беррингтон 112923:13177260981252197326). Каталог знает Ш×В×Г — у корпуса (шкаф, комод, тумба) форма должна быть коробкой этих размеров:
  а) габарит модели — каждая мера в допуске от каталожной;
  б) глубина в каждом слое по высоте ≈ каталожной (клин — глубина падает к верху или к низу);
  в) зад и крыша — сплошные: доля клеток сетки, где поверхность лежит у задней / верхней плоскости габарита (дыра, выступ, перекос — мало);
     крыше засчитываются и ровные горизонтальные площадки ниже верха (ступень, надстройка — не брак; скат — брак), см. `_krysha`.
Не сходится — БРАК КОДОМ: «брак: форма не сходится с размерами каталога: <причина>». Это исключение из «бракует только человек» —
слово владельца TG 4332 («код, который сверяет форму по размеру и определяет АВТОМАТОМ брак по форме»). Мягкая мебель, стулья, открытые
стеллажи — не применимо. Числа — только в rules/forma-razmery.json.

Оси поставленной модели (после постановки, метры): x — ширина, y — высота (вверх), z — глубина, перёд к камере (+z), зад — минимум z.
"""
from __future__ import annotations

import json
import os

import numpy as np

PRAVILA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'forma-razmery.json')
BRAK = 'брак: форма не сходится с размерами каталога'   # слово владельца TG 4332: брак по форме ставит код
HUMAN_FORMA = 'проверить человеком: форма не сходится с размерами каталога'   # при включённой формуле размеров (Z267, ADR-0578): автопроверка только зовёт человека


def pravila(path: str = PRAVILA) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def primenimo(rol: str | None, R: dict) -> bool:
    r = (rol or '').lower()
    return bool(r) and any(s in r for s in R['roli_podstroki']) and not any(s in r for s in R['roli_ne'])


def tochki(V: np.ndarray, F: np.ndarray, n: int, seed: int) -> np.ndarray:
    """Точки поверхности, равномерно по площади (не по вершинам: у нейросети вершины гуще на деталях)."""
    T = V[F]
    a = 0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    rng = np.random.default_rng(seed)
    i = rng.choice(len(F), size=n, p=a / a.sum())
    u, v = rng.random((2, n))
    s = u + v > 1
    u[s], v[s] = 1 - u[s], 1 - v[s]
    t = T[i]
    return t[:, 0] + u[:, None] * (t[:, 1] - t[:, 0]) + v[:, None] * (t[:, 2] - t[:, 0])


def _zapolnenie(P, lo, hi, a, b, c, u_kraya: str, n: int, polosa: float) -> float:
    """Доля клеток n×n проекции на оси (a, b), где есть поверхность в полосе у плоскости габарита по оси c (min или max)."""
    w = (P[:, c] - lo[c]) / max(hi[c] - lo[c], 1e-9)
    blizko = w <= polosa if u_kraya == 'min' else w >= 1 - polosa
    ij = [((P[blizko, k] - lo[k]) / max(hi[k] - lo[k], 1e-9) * n).clip(0, n - 1).astype(int) for k in (a, b)]
    g = np.zeros((n, n), bool)
    g[ij[0], ij[1]] = True
    return float(g.mean())


def _krysha(P, lo, hi, n: int, polosa: float, naklon_grad: float, niz: float) -> float:
    """Доля клеток n×n сверху (x, z), где крыша годная: верх клетки (самая высокая точка) — в полосе у верхней плоскости габарита (как `_zapolnenie`)
    ИЛИ на ровной горизонтальной площадке ниже: перепад верха с каждым соседом не круче `naklon_grad` и площадка не ниже доли `niz` высоты.
    Ступень (надстройка, буфет с мелким верхом, комод с зеркалом, ТВ-тумба с уступом) — ровные площадки на двух высотах: годна (22.12: учебная тумба с уступом
    браковалась «крыша не сплошная», хотя форма как на фото). Скат (перекошенная крыша) и провал — нет; прежние годные клетки не теряются (условие «или»)."""
    span = np.maximum(hi - lo, 1e-9)
    ix = ((P[:, 0] - lo[0]) / span[0] * n).clip(0, n - 1).astype(int)
    iz = ((P[:, 2] - lo[2]) / span[2] * n).clip(0, n - 1).astype(int)
    H = np.full((n, n), -np.inf)
    np.maximum.at(H, (ix, iz), P[:, 1])
    est = np.isfinite(H)
    w = np.where(est, (H - lo[1]) / span[1], -1.0)
    tg = np.tan(np.radians(naklon_grad))
    cx, cz = span[0] / n, span[2] / n
    Hp = np.pad(np.where(est, H, np.nan), 1, constant_values=np.nan)
    rovno = est.copy()
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            if di == 0 and dj == 0:
                continue
            sosed = Hp[1 + di:1 + di + n, 1 + dj:1 + dj + n]
            with np.errstate(invalid='ignore'):
                krut = np.abs(H - sosed) > tg * np.hypot(di * cx, dj * cz)
            rovno &= ~(krut & np.isfinite(sosed))          # соседа нет (край, пусто) — не мешает
    ok = (w >= 1 - polosa) | (rovno & (w >= niz))
    return float(ok.mean())


def proverit(V: np.ndarray, F: np.ndarray, karta_sm, rol: str | None, R: dict | None = None, formula: dict | None = None, glubina: dict | None = None) -> dict:
    """→ {'primenimo', 'ok', 'prichina', 'chisla'}. karta_sm — [Ш, В, Г] каталога в см по осям модели.
    formula — правила `razmery-osi.json` ВКЛЮЧЕНЫ (Z267): ось «глубина» не судится по каталогу; клин — от собственной типичной глубины модели (порог `sloj_glubina_min` тот же), не от каталожной;
    отказ — не брак, а «проверить человеком» (ADR-0578). glubina — судьба глубины из `razmer_osi.glubina` (подгонка не сделана из-за предела — у корпуса это «равномерно сплющен/вытянут»:
    клин такого дефекта не видит, потому что слои равны между собой)."""
    R = R or pravila()
    out: dict = {'primenimo': False, 'ok': True, 'prichina': '', 'chisla': {}}
    if not R.get('enabled', True) or not primenimo(rol, R) or karta_sm is None or None in list(karta_sm):
        return out
    out['primenimo'] = True
    lo, hi = V.min(0), V.max(0)
    model = (hi - lo) * 100
    karta = np.asarray(karta_sm, float)
    P = tochki(V, F, R['tochek'], R['seed'])
    otkl = model / karta - 1
    y = (P[:, 1] - lo[1]) / max(hi[1] - lo[1], 1e-9)
    q0, q1 = R['sloj_kvantili']
    sloi = []
    for i in range(R['sloev']):
        s = P[(y >= i / R['sloev']) & (y < (i + 1) / R['sloev']), 2]
        sloi.append(None if len(s) < R['sloj_min_tochek'] else float((np.percentile(s, q1) - np.percentile(s, q0)) * 100 / karta[2]))
    est = [(i, g) for i, g in enumerate(sloi) if g is not None]
    est_staryj = list(est)                                       # клин против каталожной глубины — как судило прежнее правило (нужно, чтобы формула не сняла брак в «годна»)
    svoya = None
    if formula is not None and est:                              # клин — от СВОЕЙ типичной глубины модели (медиана слоёв), не от каталожной: каталожная может быть из среднего по типу
        svoya = float(np.median([g for _, g in est]))
        est = [(i, g / max(svoya, 1e-9)) for i, g in est]
    hud = min(est, key=lambda t: t[1]) if est else None
    n, pol = R['setka'], R['polosa_ploskosti']
    zad = _zapolnenie(P, lo, hi, 0, 1, 2, 'min', n, pol)
    verh = _krysha(P, lo, hi, n, pol, R['krysha_naklon_grad'], R['krysha_ploshchadka_niz'])
    out['chisla'] = {'model_sm': [round(float(x), 1) for x in model], 'karta_sm': [float(x) for x in karta],
                     'otklonenie': [round(float(x), 3) for x in otkl], 'glubina_sloev': [None if g is None else round(g, 2) for g in sloi],
                     'hudshij_sloj': None if hud is None else {'nomer_snizu': hud[0] + 1, 'iz': R['sloev'], 'dolya_karty': round(hud[1], 2)},
                     'zad_zapolnen': round(zad, 2), 'verh_zapolnen': round(verh, 2)}
    why = []
    imena = ('ширина', 'высота', 'глубина')
    for k in range(3):
        if formula is not None and k == 2:                      # глубину не судим (формула Z267): подгоняем, а не бракуем
            continue
        if abs(otkl[k]) > R['gabarit_dopusk']:
            why.append(f'{imena[k]} модели {model[k]:.0f} см против {karta[k]:.0f} см каталога ({100 * otkl[k]:+.0f} %, допуск {100 * R["gabarit_dopusk"]:.0f} %)')
    if hud is not None and hud[1] < R['sloj_glubina_min']:
        if svoya is not None:
            why.append(f'клин: глубина в слое {hud[0] + 1} из {R["sloev"]} снизу — {hud[1] * svoya:.0f} см при типичной {svoya:.0f} см этой модели '
                       f'(доля {hud[1]:.2f}, нужно не меньше {R["sloj_glubina_min"]:.2f})')
        else:
            why.append(f'клин: глубина в слое {hud[0] + 1} из {R["sloev"]} снизу — {hud[1] * karta[2]:.0f} см при {karta[2]:.0f} см каталога '
                       f'(доля {hud[1]:.2f}, нужно не меньше {R["sloj_glubina_min"]:.2f})')
    if formula is not None and glubina and glubina.get('chelovek'):       # равномерно сплющенный/вытянутый корпус: слои равны между собой — клин молчит, нужна карточка
        why.append('корпус равномерно сплющен или вытянут по глубине (клин этого не видит): ' + str(glubina.get('prichina')))
    if zad < R['zad_zapolnenie_min']:
        why.append(f'зад не сплошной: стенка у задней плоскости занимает {100 * zad:.0f} % (нужно не меньше {100 * R["zad_zapolnenie_min"]:.0f} %) — дыра или выступ')
    if verh < R['verh_zapolnenie_min']:
        why.append(f'крыша не сплошная или перекошена: у верхней плоскости и на ровных площадках {100 * verh:.0f} % (нужно не меньше {100 * R["verh_zapolnenie_min"]:.0f} %)')
    if formula is not None and not why:                          # формула брак в «годна» не переводит (a5 29.12): прежний размерный брак (глубина вне допуска каталога, клин против каталожной глубины) → «проверить человеком»
        staroe = []
        if abs(otkl[2]) > R['gabarit_dopusk']:
            staroe.append(f'глубина модели {model[2]:.0f} см против {karta[2]:.0f} см каталога ({100 * otkl[2]:+.0f} %, допуск {100 * R["gabarit_dopusk"]:.0f} %)')
        hud_s = min(est_staryj, key=lambda t: t[1]) if est_staryj else None
        if hud_s is not None and hud_s[1] < R['sloj_glubina_min']:
            staroe.append(f'клин против каталожной глубины: слой {hud_s[0] + 1} из {R["sloev"]} — доля {hud_s[1]:.2f} (нужно не меньше {R["sloj_glubina_min"]:.2f})')
        if staroe:
            why.append('прежнее правило ставило бы брак по размеру (' + '; '.join(staroe) + ') — размер сам «годна» не ставит, решают другие проверки или человек')
    if why:
        out['ok'] = False
        out['prichina'] = (BRAK if formula is None else HUMAN_FORMA) + ': ' + '; '.join(why)
    return out


def proverit_glb(path: str, karta_sm, rol: str | None, R: dict | None = None, rabota: str | None = None, formula: dict | None = None, glubina: dict | None = None) -> dict:
    """То же по файлу GLB (в т. ч. сжатому meshopt — читает общий загрузчик mesh_rovno_razmer)."""
    import tempfile
    import mesh_rovno_razmer as RR
    with tempfile.TemporaryDirectory(prefix='forma-razm-', dir=rabota) as td:
        flat, _ = RR.flatten(path, td)
        V, F = RR.P.load(flat)[:2]
    return proverit(np.asarray(V, float), np.asarray(F), karta_sm, rol, R, formula, glubina)


if __name__ == '__main__':                                  # прогон по папкам товаров: python forma_razmery.py <папка>... (glb.glb + pasport.json)
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/scout: общий загрузчик GLB
    for d in sys.argv[1:]:
        p = json.load(open(os.path.join(d, 'pasport.json'), encoding='utf-8'))
        r = p['vhod']['razmery']
        rol = next((s.get('chisla', {}).get('rol') for s in p.get('shagi', []) if s.get('imya') == 'forma'), None)   # роль — та, что взял шаг формы
        rez = proverit_glb(os.path.join(d, 'glb.glb'), [r['sh'], r['v'], r['g']], rol)
        print(os.path.basename(d.rstrip('/')), json.dumps(rez, ensure_ascii=False))
