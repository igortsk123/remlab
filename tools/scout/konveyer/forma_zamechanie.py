"""Замечание «пропорции модели не сходятся с каталожными размерами» для мягкой мебели и света (23.12, директор по ❓61/❓62, P-034).

Поводы — два дефекта в туре /try 23.12: кресло Alex `93965_8389441312595678011` (меш 1,99 : 0,97 : 1,11 при каталоге 80 × 87 × 80, на кадре стоит набок)
и торшер Loong `99272_5141687470886280965` (фото-коллаж; меш 0,97 : 1,99 : 0,50 при 40 × 195 × 40, на кадре огромный обруч).
Корпусным такое делает `forma_razmery.py` (БРАК кодом, слово владельца TG 4332); здесь — только ЗАМЕЧАНИЕ: брак ставит человек кнопкой «Брак»
(`feedback-brak-tolko-chelovek`). Поэтому это отдельный модуль: `forma_razmery.py` читают шаги конвейера (`zavisit.json`), его правка пересчитала бы их у готовых.

Что мерим — только габарит меша против Ш×В×Г каталога; ни рендера, ни декодирования вершин: у GLB достаточно границ POSITION и преобразования узла.
Раскладка осей неизвестна заранее (модель могла встать набок), поэтому берём лучшую из 6 раскладок: «неравномерность растяжения» — во сколько раз
самое сильное растяжение оси отличается от самого слабого (1,00 — форма в точности как в каталоге).
  • `neravnomernost` > порога при ЛЮБОЙ раскладке — форма не та: «пропорции не сходятся»;
  • хорошая раскладка есть, но «вверх» (ось y) в ней не высота — модель лежит: «ось вверх не та».
Числа — только в rules/forma-zamechanie.json. Запуск по каталогу: python forma_zamechanie.py --katalog <строки.tsv> <папка rt> (шапка: msid rol sh v g).
"""
from __future__ import annotations

import itertools
import json
import os
import struct
import sys

import numpy as np

PRAVILA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'forma-zamechanie.json')
ZAMECHANIE = 'замечание: пропорции модели не сходятся с каталожными размерами'   # без слов «размерами каталога»: их ловит povtor (брак ne_po_razmeram)


def pravila(path: str = PRAVILA) -> dict:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def primenimo(rol: str | None, R: dict) -> bool:
    r = (rol or '').lower()
    return bool(r) and any(s in r for s in R['roli_podstroki']) and not any(s in r for s in R['roli_ne'])


def rakursy(model_m, karta_sm) -> dict:
    """model_m — размах меша по осям (x, y, z), karta_sm — [Ш, В, Г] каталога. → лучшая раскладка и лучшая с осью y = высота."""
    model = np.asarray(model_m, float)
    karta = np.asarray(karta_sm, float)                       # Ш, В, Г
    luchshaya = lezhit = None
    for p in itertools.permutations(range(3)):                # p[i] — какая ось модели играет роль i-й меры каталога (Ш, В, Г)
        s = karta / np.maximum(model[list(p)], 1e-9)
        n = float(s.max() / s.min())
        if luchshaya is None or n < luchshaya[0]:
            luchshaya = (n, p)
        if p[1] == 1 and (lezhit is None or n < lezhit[0]):    # ось y — высота
            lezhit = (n, p)
    return {'neravnomernost': luchshaya[0], 'osi': luchshaya[1], 'neravnomernost_y_vverh': lezhit[0]}


def proverit(model_m, karta_sm, rol: str | None, R: dict | None = None) -> dict:
    """→ {'primenimo', 'ok', 'kod', 'prichina', 'chisla'}; kod — 'ne_proporcii' | 'lezhit' | ''. Не браковать: только замечание."""
    R = R or pravila()
    out: dict = {'primenimo': False, 'ok': True, 'kod': '', 'prichina': '', 'chisla': {}}
    if not R.get('enabled', True) or not primenimo(rol, R) or karta_sm is None or None in list(karta_sm) or min(karta_sm) <= 0:
        return out
    out['primenimo'] = True
    r = rakursy(model_m, karta_sm)
    lim = R['neravnomernost_max']
    out['chisla'] = {'model': [round(float(x), 3) for x in model_m], 'karta_sm': [float(x) for x in karta_sm],
                     'neravnomernost': round(r['neravnomernost'], 2), 'neravnomernost_y_vverh': round(r['neravnomernost_y_vverh'], 2),
                     'osi_SHVG': list(r['osi'])}
    if r['neravnomernost'] > lim:
        out.update(ok=False, kod='ne_proporcii', prichina=f'{ZAMECHANIE}: лучшая раскладка осей растягивает меру каталога в {r["neravnomernost"]:.2f} раза '
                                                          f'сильнее другой (допуск {lim:.2f}); меш {model_m[0]:.2f} : {model_m[1]:.2f} : {model_m[2]:.2f}, '
                                                          f'каталог Ш×В×Г {karta_sm[0]:g} × {karta_sm[1]:g} × {karta_sm[2]:g} см')
    elif r['neravnomernost_y_vverh'] > lim:
        out.update(ok=False, kod='lezhit', prichina=f'{ZAMECHANIE}: форма годится, но высота каталога лежит не вдоль оси «вверх» — '
                                                    f'с осью y как высотой растяжение {r["neravnomernost_y_vverh"]:.2f} (допуск {lim:.2f}), с лучшей раскладкой {r["neravnomernost"]:.2f}')
    return out


def _uzel(n: dict) -> np.ndarray:
    if 'matrix' in n:
        return np.array(n['matrix'], float).reshape(4, 4).T
    x, y, z, w = n.get('rotation', [0, 0, 0, 1])
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3] = R * np.array(n.get('scale', [1, 1, 1]))
    M[:3, 3] = n.get('translation', [0, 0, 0])
    return M


def gabarit_glb(path: str) -> list[float]:
    """Размах меша (x, y, z) по границам POSITION и преобразованиям узлов — вершины не читаются (у сжатого meshopt/квантованного GLB границы заданы в самом JSON)."""
    with open(path, 'rb') as f:
        hdr = f.read(20)
        magic, _ver, _ln = struct.unpack('<4sII', hdr[:12])
        if magic != b'glTF':
            raise ValueError('не GLB')
        n, t = struct.unpack('<I4s', hdr[12:20])
        if t != b'JSON':
            raise ValueError('нет JSON в начале GLB')
        j = json.loads(f.read(n))
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)

    def obhod(i: int, M: np.ndarray) -> None:
        nonlocal lo, hi
        u = j['nodes'][i]
        M2 = M @ _uzel(u)
        if 'mesh' in u:
            for p in j['meshes'][u['mesh']]['primitives']:
                a = j['accessors'][p['attributes']['POSITION']]
                mn, mx = a['min'], a['max']
                for c in itertools.product((mn[0], mx[0]), (mn[1], mx[1]), (mn[2], mx[2])):
                    v = (M2 @ np.array([*c, 1.0]))[:3]
                    lo, hi = np.minimum(lo, v), np.maximum(hi, v)
        for c in u.get('children', []):
            obhod(c, M2)
    for sc in j.get('scenes', [])[:1]:
        for i in sc['nodes']:
            obhod(i, np.eye(4))
    if not np.isfinite(lo).all():
        raise ValueError('в GLB нет вершин')
    return [float(x) for x in hi - lo]


def katalog(tsv: str, papka_rt: str, R: dict | None = None) -> list[dict]:
    """Прогон по строкам `msid  rol  sh  v  g` (см; sh = ширина, v = высота, g = глубина) и папке копий /rt/. Файла нет — строка «net_glb»."""
    R = R or pravila()
    rez = []
    with open(tsv, encoding='utf-8') as f:
        next(f)
        for line in f:
            msid, rol, sh, v, g = line.rstrip('\n').split('\t')[:5]
            rec = {'msid': msid, 'rol': rol}
            p = os.path.join(papka_rt, msid + '.glb')
            try:
                if not (sh and v and g) or min(float(sh), float(v), float(g)) <= 0:
                    rec['kod'] = 'net_razmerov'
                    rez.append(rec)
                    continue
                karta = [float(sh), float(v), float(g)]
                if not os.path.exists(p):
                    rec['kod'] = 'net_glb'
                else:
                    rec.update(proverit(gabarit_glb(p), karta, rol, R))
            except (ValueError, KeyError, OSError) as e:
                rec['kod'] = 'oshibka: ' + str(e)[:80]
            rez.append(rec)
    return rez


def _tip(rol: str) -> str:
    r = rol.lower()
    return next((s for s in ('кресл', 'диван', 'пуф', 'торшер', 'ламп', 'светильн', 'люстр') if s in r), rol)


def svodka(rez: list[dict], R: dict) -> str:
    """Числа по типам: проверено, замечаний, из них «пропорции» и «лежит»; гистограмма неравномерности."""
    por = [1.25, R['neravnomernost_max'], 2.0, 3.0]
    tipy: dict = {}
    for r in rez:
        t = tipy.setdefault(_tip(r['rol']), {'vsego': 0, 'net_glb': 0, 'net_razmerov': 0, 'oshibka': 0, 'proveren': 0, 'ne_proporcii': 0, 'lezhit': 0, 'nerav': []})
        t['vsego'] += 1
        if r.get('kod') in ('net_glb', 'net_razmerov'):
            t[r['kod']] += 1
        elif str(r.get('kod', '')).startswith('oshibka'):
            t['oshibka'] += 1
        elif r.get('primenimo'):
            t['proveren'] += 1
            t['nerav'].append(r['chisla']['neravnomernost'])
            if r['kod'] in ('ne_proporcii', 'lezhit'):
                t[r['kod']] += 1
    s = ['тип | строк | нет glb | нет размеров | ошибок | проверено | замечаний «пропорции» | «лежит» | доля | неравномерность: медиана, ' + ', '.join(f'>{p:g}' for p in por)]
    for k, t in sorted(tipy.items(), key=lambda kv: -kv[1]['vsego']):
        n = np.array(t['nerav']) if t['nerav'] else np.array([1.0])
        zam = t['ne_proporcii'] + t['lezhit']
        s.append(f'{k} | {t["vsego"]} | {t["net_glb"]} | {t["net_razmerov"]} | {t["oshibka"]} | {t["proveren"]} | {t["ne_proporcii"]} | {t["lezhit"]} | '
                 f'{100 * zam / max(t["proveren"], 1):.1f} % | {np.median(n):.2f}, ' + ', '.join(str(int((n > p).sum())) for p in por))
    return '\n'.join(s)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[1] == '--katalog':
        R_ = pravila()
        res = katalog(sys.argv[2], sys.argv[3], R_)
        print(svodka(res, R_))
        for r in sorted((r for r in res if r.get('ok') is False), key=lambda r: -r['chisla']['neravnomernost'])[:int(os.environ.get('FZ_TOP', '25'))]:
            print(r['msid'], r['rol'], r['kod'], r['chisla']['neravnomernost'], r['chisla']['karta_sm'])
    else:
        print(__doc__)
