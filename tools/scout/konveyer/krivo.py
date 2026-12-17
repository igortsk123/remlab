"""Автопроверка «криво» (владелец TG 2919–2928, директор 14.12): то, что человек видит как наклон и перекос. Один замер и одно правило — для шага «форма»
и для страницы конвейеров. Пороги — rules/forma-postanovka.json, ключ «krivo». Только читает файл; мерить тот файл, который показывают (с поворотом страницы).

Четыре признака (любой → «на проверке: криво», не годен):
  пол    — нижняя плоскость опоры лежит под углом;
  корпус — вертикаль модели (по крышкам и полкам) отклонена от вертикали;
  грани  — горизонтальные грани в середине лежат под углом (ловит волнистую крышку при ровном корпусе);
  фасад  — тело повёрнуто в плане: прямоугольник плана И плоскость зеркала лево-право согласны (по одному — ложные на угловых и круглых).

    python -m tools.scout.konveyer.krivo модель.glb […]        # замер и приговор строкой JSON на файл
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.dirname(_HERE), _HERE):
    if _p not in sys.path:
        sys.path.append(_p)

import na_polu as NP  # noqa: E402
import vertikal as VK  # noqa: E402


def pravila() -> dict:
    with open(os.path.join(os.path.dirname(_HERE), 'rules', 'forma-postanovka.json'), encoding='utf-8') as f:
        return json.load(f)['krivo']


def _grani(V, F):
    """→ (медиана наклона почти горизонтальных граней по площади, их доля площади); (None, доля) — таких граней нет."""
    t = V[F]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a = np.linalg.norm(n, axis=1)
    ok = a > 0
    ot_vert = np.degrees(np.arccos(np.clip(np.abs(n[ok, 1] / a[ok]), 0, 1)))
    a = a[ok]
    m = ot_vert < 25
    if not m.any():
        return None, 0.0
    x, w = ot_vert[m], a[m]
    i = np.argsort(x)
    c = np.cumsum(w[i])
    return float(x[i][np.searchsorted(c, c[-1] / 2)]), float(w.sum() / a.sum())


def _tochki(V, F, n, rng):
    t = V[F]
    a = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    i = rng.choice(len(F), n, p=a / a.sum())
    r1, r2 = np.sqrt(rng.random(n)), rng.random(n)
    return (1 - r1)[:, None] * t[i, 0] + (r1 * (1 - r2))[:, None] * t[i, 1] + (r1 * r2)[:, None] * t[i, 2]


def _povorot_zerkala(V, F) -> float:
    """Поворот в плане лучшей плоскости зеркала лево-право, °."""
    from scipy import optimize
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(0)
    P, Q = _tochki(V, F, 4000, rng), _tochki(V, F, 30000, rng)
    gab = float(np.ptp(V, axis=0).max())
    tree, cap = cKDTree(Q), 0.05 * gab

    def normal(yaw, kren):
        a, b = math.radians(yaw), math.radians(kren)
        return np.array([math.cos(a) * math.cos(b), math.sin(b), -math.sin(a) * math.cos(b)])

    def cena(x, A):
        n = normal(x[0], x[1])
        R = A - 2 * (A @ n - x[2])[:, None] * n
        return float(np.minimum(tree.query(R)[0], cap).mean()) / gab

    c = (Q.min(0) + Q.max(0)) / 2
    starty = sorted(((y, 0.0, float(normal(y, 0) @ c)) for y in (-30, -20, -10, 0, 10, 20, 30)), key=lambda x: cena(x, P[:1200]))
    best = None
    for x0 in starty[:3]:
        x0 = np.array(x0)
        sx = np.array([x0, x0 + [6, 0, 0], x0 + [0, 4, 0], x0 + [0, 0, 0.03 * gab]])
        r = optimize.minimize(cena, x0, args=(P,), method='Nelder-Mead', options={'initial_simplex': sx, 'xatol': 0.05, 'fatol': 1e-6, 'maxiter': 250})
        if best is None or r.fun < best.fun:
            best = r
    return float(best.x[0])


def zamer(V, F, R: dict | None = None, fasad: bool = True) -> dict:
    """V, F — модель как её видят (метры или любой масштаб, верх — +Y)."""
    from postanovka import _koroben_yaw
    R = R or pravila()
    V, F = np.asarray(V, float), np.asarray(F)
    opora = NP.ugol_opory(V, R['opora_iskat_do_grad'])
    u, dolya = VK.vverh(V, F)
    gor, gor_dolya = _grani(V, F)
    plan = _koroben_yaw(V)[0]
    verh, verh_dolya = VK.verh_naklon(V, F)
    d = {'opora_grad': None if opora is None else round(opora, 2), 'korpus_grad': round(math.degrees(math.acos(min(1.0, float(u[1])))), 2),
         'korpus_dolya': round(float(dolya), 2), 'grani_grad': None if gor is None else round(gor, 2), 'grani_dolya': round(gor_dolya, 2),
         'plan_grad': None if plan is None else round(float(plan), 1),
         'verh_grad': None if verh is None else round(verh, 2), 'verh_dolya': round(verh_dolya, 2)}
    if fasad and plan is not None and abs(plan) > R['fasad_max_grad']:        # подгонка зеркала дорогая — только когда план уже показывает поворот
        d['zerkalo_grad'] = round(_povorot_zerkala(V, F), 1)
    return d


def stenki_naklonenny(d: dict, R: dict) -> bool:
    """Вертикаль «корпуса» отклонена, но ровные крышка/сиденье этому не вторят — наклонены сами стенки (спинка стула по конструкции), а не корпус целиком
    (стул 112923:10702580113764019108: сиденье 0,04°, спинка 9°, замер «корпус 4,2°» был ложным). Нет замера верхних плоскостей — не снимаем (прежнее поведение)."""
    vd, vg = d.get('verh_dolya'), d.get('verh_grad')
    return vd is not None and vg is not None and vd >= R['korpus_verh_dolya_ot'] and vg <= R['korpus_verh_max_grad']


def prichiny(d: dict, R: dict | None = None) -> list[str]:
    """Чем модель кривая — словами; [] — ровная. Не измерилось — это не «ровная»."""
    R = R or pravila()
    if d.get('oshibka'):
        return [f'наклон не измерен ({d["oshibka"][:80]})']
    out = []
    if (d.get('opora_grad') or 0) > R['opora_max_grad']:
        out.append(f'низ не на полу ({d["opora_grad"]:.1f}°)')
    if (d.get('korpus_grad') or 0) > R['korpus_max_grad'] and (d.get('korpus_dolya') or 0) >= R['korpus_dolya_ot'] and not stenki_naklonenny(d, R):
        out.append(f'корпус наклонён ({d["korpus_grad"]:.1f}°)')
    if (d.get('grani_grad') or 0) > R['grani_max_grad'] and (d.get('grani_dolya') or 0) >= R['grani_dolya_ot']:
        out.append(f'горизонтальные грани под углом ({d["grani_grad"]:.1f}°)')
    p, z = d.get('plan_grad'), d.get('zerkalo_grad')
    if p is not None and z is not None and min(abs(p), abs(z)) > R['fasad_max_grad'] and p * z > 0:
        out.append(f'фасад повёрнут ({abs(p):.0f}°)')
    return out


def dovorot(V, F, R: dict | None = None) -> np.ndarray:
    """Матрица 3×3, которую надо записать в файл. Наклон: по опорной грани (как ставит страница) или по вертикали корпуса — что ровнее по замеру; кандидат,
    от которого низ, корпус или грани стали хуже (и выше порога), не берётся: кровать 112923:…164805 по полу кренилась в другую сторону. До трёх проходов.
    Фасад: по прямоугольнику плана, только когда его подтверждает плоскость зеркала. Доворачивать нечего — единичная."""
    from postanovka import _koroben_yaw
    from tools.scout.konveyer import postavit as PS
    R = R or pravila()
    V, F = np.asarray(V, float), np.asarray(F)
    porogi = (R['opora_max_grad'], R['korpus_max_grad'], R['grani_max_grad'])

    def ugly(M):
        d = zamer(V @ M.T, F, R, fasad=False)
        return (d['opora_grad'] or 0.0,
                d['korpus_grad'] if d['korpus_dolya'] >= R['korpus_dolya_ot'] and not stenki_naklonenny(d, R) else 0.0,
                (d['grani_grad'] or 0.0) if d['grani_dolya'] >= R['grani_dolya_ot'] else 0.0)

    def ochki(u):
        x = [a / p for a, p in zip(u, porogi)]
        return max(x), sum(x)

    M = np.eye(3)
    bylo = ugly(M)
    for _ in range(3):
        W = V @ M.T
        kandidaty = [PS.k_polu(W, PS.pravila())[0]]
        u, dolya = VK.vverh(W, F)
        if dolya >= R['korpus_dolya_ot'] and math.degrees(math.acos(min(1.0, float(u[1])))) <= R['opora_iskat_do_grad'] and float(u[1]) < 1 - 1e-9:
            kandidaty.append(PS._k_vertikali(-np.asarray(u, float)))
        godnye = []
        for povorot in kandidaty:
            N = povorot @ M
            stalo = ugly(N)
            if all(n <= max(b + 0.2, p) for n, b, p in zip(stalo, bylo, porogi)):
                godnye.append((ochki(stalo), stalo, N))
        if not godnye:
            break
        luchshe, stalo, N = min(godnye, key=lambda x: x[0])
        if not (ochki(bylo)[0] - luchshe[0] > 0.1 or (luchshe[0] <= ochki(bylo)[0] and ochki(bylo)[1] - luchshe[1] > 0.2)):
            break                                                    # заметно ровнее не стало
        M, bylo = N, stalo
    W = V @ M.T
    plan = _koroben_yaw(W)[0]
    if plan is not None and abs(plan) > R['fasad_max_grad']:
        z = _povorot_zerkala(W, F)
        if abs(z) > R['fasad_max_grad'] and z * plan > 0:
            M = PS.vokrug_y(-math.radians(plan)) @ M
    return M


def dovorot_fajla(glb: str, R: dict | None = None):
    """→ (матрица | None — доворачивать нечего, причина, если не измерилось)."""
    try:
        V, F = _setka(glb)
        M = dovorot(V, F, R)
    except Exception as e:  # noqa: BLE001
        return None, f'{type(e).__name__}: {str(e)[:160]}'
    return (None if np.allclose(M, np.eye(3), atol=1e-4) else M), ''


def dovernuta_ranshe(tovar) -> bool:
    """Прежняя упаковка этого товара уже записала доворот: человек мог судить довёрнутую модель — пересчёт доворачивает её так же, иначе sha сменится."""
    try:
        with open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8') as f:
            shagi = json.load(f).get('shagi') or []
    except (AttributeError, TypeError, OSError, ValueError):
        return False
    return any(z.get('imya') == 'upak' and (z.get('chisla') or {}).get('dovorot_grad') is not None for z in shagi)


def platnoe_posle_formy(pasport: dict) -> bool:
    """После формы уже посчитан платный шаг (части или шаг с расходом) — новый файл формы или модели заставил бы считать его заново."""
    shagi = pasport.get('shagi') or []
    imena = [z.get('imya') for z in shagi]
    if 'forma' not in imena:
        return False
    return any(float(z.get('dollary') or 0) > 0 or (z.get('imya') == 'chasti' and z.get('status') == 'proshla') for z in shagi[imena.index('forma') + 1:])


def _klyuch(kontekst) -> str:
    from tools.scout.konveyer import reshenie_cheloveka as RC
    return RC.klyuch_po_shagam((getattr(kontekst, 'dop', None) or {}).get('put_shagov', ''))


def pochemu_ne_trogat(tovar, kontekst, puti) -> str:
    """Почему модель этого товара нельзя доворачивать и переводить «на глаз» в шаге формы ('' — можно): о ней сказал человек или после формы посчитан платный шаг
    (советник otvet-42). Не прочиталось — не трогаем: «криво» готового файла шаг упаковки всё равно меряет."""
    pasport: dict = {}
    papka = getattr(tovar, 'papka', None)
    try:
        if papka and os.path.isfile(os.path.join(papka, 'pasport.json')):
            with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as f:
                pasport = json.load(f)
        if platnoe_posle_formy(pasport):
            return 'после формы посчитан платный шаг'
        nomer = getattr(tovar, 'nomer', None)
        if nomer:
            from tools.scout.konveyer import reshenie_cheloveka as RC
            if RC.sudil(_klyuch(kontekst), pasport, nomer, [p for p in puti if p]):
                return 'есть решение человека'
    except Exception as e:  # noqa: BLE001
        return f'решения человека не прочитаны ({type(e).__name__})'
    return ''


def odobrena(tovar, kontekst, puti) -> bool:
    """«Годен» человека именно об этой модели (по содержимому свежих файлов, не по прежним записям паспорта: о другой модели решение не переносится)."""
    nomer = getattr(tovar, 'nomer', None)
    if not nomer:
        return False
    try:
        from tools.scout.konveyer import reshenie_cheloveka as RC
        r = RC.naiti(_klyuch(kontekst), nomer, [p for p in puti if p])
    except Exception:  # noqa: BLE001 — не прочитали: годной не называем
        return False
    return bool(r) and (r['vid'] == 'ok' or r['stroka'].get('forma') == 'годна')


def _setka(glb: str):
    import mesh_rovno_razmer as RR
    with tempfile.TemporaryDirectory(prefix='krivo-') as td:
        V, F = RR.P.load(RR.flatten(glb, td)[0])
        return np.asarray(V, float), np.asarray(F)


def izmerit(glb: str, R: dict | None = None, posle_dovorota: bool = False) -> dict:
    """Замер файла glb (`posle_dovorota` — каким он станет после записи поворота в файл). Не прочитался — {'oshibka': …}: это «не измерено», а не «ровно»."""
    try:
        V, F = _setka(glb)
        if posle_dovorota:
            V = V @ dovorot(V, F, R).T
        return zamer(V, F, R)
    except Exception as e:  # noqa: BLE001
        return {'oshibka': f'{type(e).__name__}: {str(e)[:160]}'}


def main(argv=None) -> int:
    for put in (sys.argv[1:] if argv is None else argv):
        d = izmerit(put)
        print(json.dumps({'fajl': put, 'krivo': prichiny(d), 'zamer': d}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
