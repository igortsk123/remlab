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
import math
import os
import re
import struct
import sys

import numpy as np

PRAVILA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'forma-zamechanie.json')
ZAMECHANIE = 'замечание: пропорции модели не сходятся с каталожными размерами'   # без слов «размерами каталога»: их ловит povtor (брак ne_po_razmeram)
PODVOPROSOM = 'размер под вопросом'                                                # форму по такому размеру не судим; товар — в список на починку каталога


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


def prichina_istochnika(dims_source: str | None, R: dict) -> str:
    """Размеры каталога выведены, а не взяты у магазина: происхождение осей (`dims_evidence`: «w:param h:param d:role_prior») называет приор по роли (`role_prior`) или правило формы (`shape_rule`) — «чтобы влезло» (ADR-0310), подставные
    (правило владельца: подставные размеры не брать, `feedback-konveyer-razmery-iz-mcp`). Пусто — источник годится."""
    ds = (dims_source or '').lower()
    for tok in R.get('pod_voprosom_istochniki', ['role_prior', 'shape_rule']):
        if tok and tok in ds:
            return f'часть размеров выведена по роли, не взята у магазина (источник «{dims_source}»)'
    return ''


def proverit(model_m, karta_sm, rol: str | None, R: dict | None = None, dims_source: str | None = None) -> dict:
    """→ {'primenimo', 'ok', 'kod', 'prichina', 'chisla'}; kod — 'ne_proporcii' | 'lezhit' | 'razmer_pod_voprosom' | ''. Не браковать: только замечание.
    Размер под вопросом (директор ❓64, 23.12): форму по такому размеру не судим — `primenimo` остаётся False, `kod` называет причину, товар — в список на починку каталога."""
    R = R or pravila()
    out: dict = {'primenimo': False, 'ok': True, 'kod': '', 'prichina': '', 'chisla': {}}
    if not R.get('enabled', True) or not primenimo(rol, R) or karta_sm is None or None in list(karta_sm):
        return out
    if not all(math.isfinite(float(x)) and float(x) > 0 for x in karta_sm) or not all(math.isfinite(float(x)) for x in model_m):
        return out                                            # NaN/inf/ноль в мере каталога или меша — судить нечем (раньше NaN давал тихое «ок»)
    pv = prichina_istochnika(dims_source, R)
    if pv:
        out.update(kod='razmer_pod_voprosom', prichina=f'{PODVOPROSOM}: {pv}')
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
    """Прогон по строкам `msid  rol  sh  v  g  [dims_source  [название  [текст фида]]]` (см; sh = ширина, v = высота, g = глубина) и папке копий /rt/. Файла нет — строка «net_glb».
    Размер под вопросом (приор по роли в `dims_source` или одинаковые Ш×В×Г у разных мешей разной формы) — `kod` «razmer_pod_voprosom», форму не судим."""
    R = R or pravila()
    rez = []
    with open(tsv, encoding='utf-8') as f:
        next(f)
        for line in f:
            c = line.rstrip('\n').split('\t')
            msid, rol, sh, v, g = c[:5]
            ds = c[5] if len(c) > 5 else ''
            rec = {'msid': msid, 'rol': rol, 'dims_source': ds, 'name': c[6] if len(c) > 6 else ''}
            p = os.path.join(papka_rt, msid + '.glb')
            try:
                if not (sh and v and g) or not all(math.isfinite(float(x)) and float(x) > 0 for x in (sh, v, g)):
                    rec['kod'] = 'net_razmerov'
                    rez.append(rec)
                    continue
                karta = [float(sh), float(v), float(g)]
                if not os.path.exists(p):
                    rec['kod'] = 'net_glb'
                else:
                    gab = gabarit_glb(p)
                    rec.update(proverit(gab, karta, rol, R, ds))
                    rec.update(karta_sm=karta, gabarit=gab, mesh=os.path.realpath(p))
                    rec['tekst_fida_sovpal'] = len(c) > 7 and podtverzhdeno_tekstom(c[7], karta, R)
            except (ValueError, KeyError, IndexError, TypeError, OSError, RecursionError) as e:       # битый GLB (в т.ч. цикл узлов) — строка «oshibka», не падение прогона
                rec['kod'] = 'oshibka: ' + str(e)[:80]
            rez.append(rec)
    odinakovye_razmery(rez, R)
    return rez


def raznica_form(a, b) -> float:
    """Во сколько раз форма меша `a` отличается от формы `b` (оси по порядку величины: стоит ли меш набок — не важно): 1,00 — одна форма."""
    s = np.sort(np.asarray(a, float)) / np.maximum(np.sort(np.asarray(b, float)), 1e-9)
    return float(s.max() / s.min())


def podtverzhden(dims_source: str | None, R: dict) -> bool:
    """Размер сверен с карточкой магазина (23.12, директор ❓74): в записи происхождения есть слово из `podtverzhdeno_istochniki` («page:3» — взят со страницы товара,
    «mcp:3» — совпал с MCP divan.ru). Одинаковый размер у разных мешей такого товара — не «размер серии», а настоящий размер и разные меши: метку не ставим, форму судим."""
    toks = set((dims_source or '').lower().replace(':', ' ').replace(',', ' ').split())
    return any(t in toks for t in R.get('podtverzhdeno_istochniki', ['page', 'mcp']))


def podtverzhdeno_tekstom(tekst: str | None, karta_sm, R: dict) -> bool:
    """Размер каталога назван в тексте фида (поле «Особенности» или описание): «Высота светильника 1,64м, диаметр абажура 51см». Числа с «мм/см/м» → см; подтверждение —
    высота каталога (В) есть в тексте и ещё одна мера (Ш или Г) тоже, в пределах `tekst_fida_dopusk_sm` (директор ❓75). Одного числа мало: оно могло быть чем угодно."""
    chisla = []
    for n, ed in re.findall(r'(\d+(?:[.,]\d+)?)\s*(мм|см|м)(?![а-яa-z])', (tekst or '').lower()):
        chisla.append(float(n.replace(',', '.')) * {'мм': 0.1, 'см': 1.0, 'м': 100.0}[ed])
    dop = R.get('tekst_fida_dopusk_sm', 1.0)
    est = lambda x: any(abs(x - c) <= dop for c in chisla)       # noqa: E731
    sh, v, g = karta_sm
    return est(v) and (est(sh) or est(g))


def odinakovye_razmery(rez: list[dict], R: dict) -> None:
    """Одни и те же Ш×В×Г у РАЗНЫХ мешей разной формы (≥ `forma_raznaya_max` друг от друга) — одному размеру не подходят оба: у серии (Citilux Solo, Плум) каталог
    пишет размер серии на все модели. Такие строки переводятся в «размер под вопросом» (не в замечание по форме): судить форму по ним нельзя (директор ❓64).
    Кроме строк, где размер подтверждён карточкой магазина (`podtverzhden`): там размер верный, расходятся меши (директор ❓74)."""
    gr: dict = {}
    for r in rez:
        if r.get('primenimo') and r.get('gabarit') and not podtverzhden(r.get('dims_source'), R) and not r.get('tekst_fida_sovpal'):
            gr.setdefault(tuple(r['karta_sm']), []).append(r)
    for k, rows in gr.items():
        meshi: dict = {}
        for r in rows:
            meshi.setdefault(r['mesh'], r['gabarit'])
        if len(meshi) < 2:
            continue
        gabs = list(meshi.values())
        worst = max(raznica_form(a, b) for a in gabs for b in gabs)
        if worst <= R['forma_raznaya_max']:
            continue
        for r in rows:
            r.update(primenimo=False, ok=True, kod='razmer_pod_voprosom', chisla_prezhnie=r.pop('chisla', {}),
                     prichina=f'{PODVOPROSOM}: одинаковые Ш×В×Г {k[0]:g}×{k[1]:g}×{k[2]:g} см у {len(meshi)} разных мешей, формы у них разные '
                              f'(до {worst:.2f}× друг от друга) — размер, похоже, серии, а не этой модели')


def na_pochinku(rez: list[dict], path: str) -> int:
    """Список товаров «размер под вопросом» с причиной — на починку каталога (tsv). → число строк."""
    n = 0
    with open(path, 'w', encoding='utf-8') as f:
        f.write('msid\tроль\tназвание\tШ×В×Г см\tисточник размеров\tпричина\n')
        for r in rez:
            if r.get('kod') == 'razmer_pod_voprosom':
                k = r['karta_sm']
                f.write('\t'.join([r['msid'], r['rol'], r.get('name', ''), f'{k[0]:g}×{k[1]:g}×{k[2]:g}', r.get('dims_source', ''), r['prichina']]) + '\n')
                n += 1
    return n


def _tip(rol: str) -> str:
    r = rol.lower()
    return next((s for s in ('кресл', 'диван', 'пуф', 'торшер', 'ламп', 'светильн', 'люстр') if s in r), rol)


def svodka(rez: list[dict], R: dict) -> str:
    """Числа по типам: проверено, замечаний, из них «пропорции» и «лежит»; гистограмма неравномерности."""
    por = [1.25, R['neravnomernost_max'], 2.0, 3.0]
    tipy: dict = {}
    for r in rez:
        t = tipy.setdefault(_tip(r['rol']), {'vsego': 0, 'net_glb': 0, 'net_razmerov': 0, 'razmer_pod_voprosom': 0, 'oshibka': 0, 'proveren': 0, 'ne_proporcii': 0, 'lezhit': 0, 'nerav': []})
        t['vsego'] += 1
        if r.get('kod') in ('net_glb', 'net_razmerov', 'razmer_pod_voprosom'):
            t[r['kod']] += 1
        elif str(r.get('kod', '')).startswith('oshibka'):
            t['oshibka'] += 1
        elif r.get('primenimo'):
            t['proveren'] += 1
            t['nerav'].append(r['chisla']['neravnomernost'])
            if r['kod'] in ('ne_proporcii', 'lezhit'):
                t[r['kod']] += 1
    s = ['тип | строк | нет glb | нет размеров | размер под вопросом | ошибок | проверено | замечаний «пропорции» | «лежит» | доля | неравномерность: медиана, ' + ', '.join(f'>{p:g}' for p in por)]
    for k, t in sorted(tipy.items(), key=lambda kv: -kv[1]['vsego']):
        n = np.array(t['nerav']) if t['nerav'] else np.array([1.0])
        zam = t['ne_proporcii'] + t['lezhit']
        s.append(f'{k} | {t["vsego"]} | {t["net_glb"]} | {t["net_razmerov"]} | {t["razmer_pod_voprosom"]} | {t["oshibka"]} | {t["proveren"]} | {t["ne_proporcii"]} | {t["lezhit"]} | '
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
