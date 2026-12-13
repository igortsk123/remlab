"""Бесплатный шаг на Salad, когда своих ядер не дают (T-20261213-salad-prov; владелец TG 2510/2512, правило P-072).

run.py ждёт heavy-slot `zhdat_slota_s`; не дали — все оставшиеся товары шага уходят ОДНОЙ пачкой: задание `na_uzle.upakovat` → драйвер `salad/konv/konv_trial.py`
(группа low, гашение и «0 нод» — общий набор) → ответ `na_uzle.primenit`. Не вышло по товару — None: run.py считает его дома, как раньше.
Числа — `rules/salad-shag.json`; включается ключом `vklyucheno` там или `--dop '{"na_salad": true}'`."""
import glob
import json
import os
import shutil
import subprocess
import sys
import time

from . import kontrakt as K
from . import na_uzle as U
from . import pamyat as PM

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
PRAVILA = os.path.join(SCOUT, 'rules', 'salad-shag.json')
DRAJVER = os.path.join(SCOUT, 'salad', 'konv', 'konv_trial.py')


def pravila(put: str = PRAVILA) -> dict:
    try:
        with open(put, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def nastrojka(R: dict, kontekst, rules: dict | None = None) -> dict | None:
    """Настройка для шага или None (шаг считается только дома): сухой прогон, платный шаг, лёгкий шаг, не из списка, нет образа, выключено."""
    if kontekst.suho or R['pamyat'] <= 0 or R['sh'].get('mashina'):
        return None
    p = pravila() if rules is None else rules
    dop = kontekst.dop or {}
    obraz = dop.get('salad_obraz') or p.get('obraz')
    if not dop.get('na_salad', p.get('vklyucheno')) or R['sh'].get('modul') not in (p.get('moduli') or []) or not obraz:
        return None
    return {**p, 'obraz': obraz, 'zhdat_slota_s': float(dop.get('salad_zhdat_s', p.get('zhdat_slota_s', 600)))}


def _zapusk(cmd: list, log: str) -> int:
    env = {k: v for k, v in os.environ.items() if k != 'HEAVY_SLOT_HELD'}        # драйвер берёт свой лёгкий замок --prio 2
    with open(log, 'ab') as f:
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=os.path.abspath(os.path.join(SCOUT, '..', '..')), env=env).returncode


def komanda(n: dict, zad: str, out: str, suf: str, cap: float) -> tuple[list, list]:
    """(запуск под лёгким heavy-slot, гашение той же группы)."""
    obshchie = [sys.executable, DRAJVER, '--image', n['obraz'], '--suffix', suf]
    start = [*obshchie, '--zadaniya', zad, '--out', out, '--cap', f'{cap:.3f}', '--probe-cap', f'{cap:.3f}', '--max-min', str(int(n.get('max_min', 45))), '--apply']
    return PM.cherez_slot(start, f'konveyer-salad-{suf}'), [*obshchie, '--stop-only']


def _dengi(out: str) -> float:
    vsego = 0.0
    for p in glob.glob(os.path.join(out, 'summary*.json')):
        try:
            with open(p, encoding='utf-8') as f:
                vsego += float(json.load(f).get('cost_usd_est') or 0)
        except (OSError, ValueError):
            pass
    return round(vsego, 4)


def _vremennaya():
    if SCOUT not in sys.path:
        sys.path.append(SCOUT)
    import remlab_tmp  # noqa: PLC0415
    return remlab_tmp.tmpdir('salad-shag-')


def paket(imya: str, R: dict, tovary: list, kontekst, n: dict, nomera=(), log=print, zapusk=_zapusk) -> dict:
    """→ {номер: Rezultat | None}. None — на Salad не посчитано (причина в журнале), считать дома. Деньги пачки — в `dollary` посчитанных;
    ни одного не посчитано — сразу в `kontekst.potracheno`."""
    modul, vhod = R['sh']['modul'], R['sh'].get('vhod', [])
    out_vse = {t.nomer: None for t in tovary}
    cap = min(float(n.get('potolok_pachki', 1.0)), kontekst.ostatok())
    if cap < float(n.get('min_potolok', 0.1)):
        log(f'   шаг {imya}: на Salad не отправляю — остаток потолка {kontekst.ostatok():.2f} долл.')
        return out_vse
    zhurnal = os.path.join(kontekst.papka_progona, '_salad', f'{imya}-{time.strftime("%m%d-%H%M%S")}')
    os.makedirs(zhurnal, exist_ok=True)
    with _vremennaya() as tmp:
        zad, out = os.path.join(tmp, 'zad'), os.path.join(tmp, 'out')
        os.makedirs(zad)
        os.makedirs(out)
        poslano = {}
        try:
            kod = U.zip_koda()
        except (U.NeOtpravit, OSError) as e:
            log(f'   шаг {imya}: на Salad не отправляю — {e}')
            return out_vse
        for t in tovary:
            kluch = os.path.basename(os.path.normpath(t.papka))
            try:
                data = U.upakovat(modul, t, kontekst, vhod, nomera=nomera, kod=kod)
                with open(os.path.join(zad, kluch + '.zip'), 'wb') as f:
                    f.write(data)
                poslano[kluch] = t
            except (U.NeOtpravit, OSError) as e:
                log(f'   {K.korotkij_nomer(t.nomer)}: на Salad не отправляю — {e}')
        if not poslano:
            return out_vse
        suf = f'{imya}-{int(time.time())}'
        start, stop = komanda(n, zad, out, suf, cap)
        dlog = os.path.join(zhurnal, 'drajver.log')
        log(f'   шаг {imya}: своих ядер нет — {len(poslano)} товаров на Salad (потолок {cap:.2f} долл.), журнал {dlog}')
        rc = None
        try:
            rc = zapusk(start, dlog)
        except Exception as e:  # noqa: BLE001 — гашение ниже всё равно будет
            log(f'   шаг {imya}: драйвер Salad упал — {type(e).__name__}: {str(e)[:150]}')
        finally:
            if rc != 0:
                try:
                    zapusk(stop, dlog)
                except Exception as e:  # noqa: BLE001
                    log(f'   ❗ шаг {imya}: гашение группы Salad не подтверждено ({type(e).__name__}) — проверить {suf}')
        for kluch, t in poslano.items():
            put = os.path.join(out, kluch + '.otvet.zip')
            if not os.path.isfile(put):
                log(f'   {K.korotkij_nomer(t.nomer)}: с Salad ответа нет (rc={rc}) — посчитаю дома')
                continue
            with open(put, 'rb') as f:
                out_vse[t.nomer] = U.primenit(f.read(), t, kontekst)
        dengi = _dengi(out)
        for p in glob.glob(os.path.join(out, '*.json')):
            shutil.copy(p, zhurnal)
    gotovy = [r for r in out_vse.values() if r is not None]
    for r in gotovy:
        r.dollary = round(dengi / len(gotovy), 6)
    if not gotovy:
        kontekst.potracheno += dengi
    log(f'   шаг {imya}: с Salad {len(gotovy)} из {len(tovary)}, расход ≈{dengi:.3f} долл.')
    return out_vse
