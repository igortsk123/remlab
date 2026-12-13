"""Бесплатный шаг конвейера на Salad, когда своих ядер не дают (T-20261213-salad-prov; владелец TG 2510/2512, правило P-072).

Путь — готовые «пересчёты на Salad» `tools/ops/salad_recount.py` (контрольное задание на каждой машине, гашение групп, деньги сверху); здесь только задание:
код репозитория по SHA + по файлу на товар (`na_uzle.upakovat`) → на машине `na_uzle.py <задание> <папка ответа>` → дома `na_uzle.primenit`.
Не вышло по товару — None: считать его дома, как раньше. Образ и числа — `rules/salad-shag.json`; включается ключом `vklyucheno` там или `--dop '{"na_salad": true}'`."""
import json
import math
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
REPO = os.path.abspath(os.path.join(SCOUT, '..', '..'))
PRAVILA = os.path.join(SCOUT, 'rules', 'salad-shag.json')
INSTRUMENT = os.path.join(REPO, 'tools', 'ops', 'salad_recount.py')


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


# данные, которые в общей копии меняются на ходу (страница прогресса, список опубликованных моделей) и на расчёт шага не влияют
NE_VLIYAYUT = ('tools/scout/konveyer/konvejery.json', 'data/flat3d/runtime-meshes.json')


def sha_koda(repo: str = REPO) -> str:
    """SHA, по которому код уедет на машину. Непроведённые правки кода — отказ: на машине посчиталось бы другим кодом, чем дома."""
    def git(*a):
        r = subprocess.run(['git', '-C', repo, *a], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise U.NeOtpravit(f'git {a[0]} не отвечает')
        return r.stdout.strip()
    gryaz = [s for s in git('diff', '--name-only', 'HEAD', '--', *U.KOD_PUTI).split('\n') if s.endswith(('.py', '.mjs', '.js', '.json', '.sh')) and s not in NE_VLIYAYUT]
    if gryaz:
        raise U.NeOtpravit(f'в коде непроведённые правки ({len(gryaz)}: {gryaz[0]}) — на машине вышло бы не то')
    return git('rev-parse', 'HEAD')


def zadanie(tmp: str, sha: str, kod: list, fajly: dict, n: dict) -> dict:
    """Задание `salad_recount`: `fajly` — {ключ товара: путь zip}. Контрольное задание и его эталон считаются здесь же."""
    out, kd = os.path.join(tmp, 'out'), os.path.join(tmp, 'kod')
    U.kontrol(os.path.join(tmp, 'ref') + os.path.join(out, 'kontrol'))
    jobs = [{'id': 'kontrol', 'files': [], 'args': {'zad': '/-', 'out': os.path.join(out, 'kontrol')}, 'outputs': [os.path.join(out, 'kontrol')]}]
    jobs += [{'id': k, 'files': [p], 'args': {'zad': p, 'out': os.path.join(out, k)}, 'outputs': [os.path.join(out, k)]} for k, p in sorted(fajly.items())]
    return {'sha': sha, 'code_paths': kod, 'code_dir': kd, 'common_files': [], 'cmd': ['python', '-B', '{root}' + os.path.join(kd, 'tools', 'scout', 'konveyer', 'na_uzle.py'), '{root}{zad}', '{root}{out}'],
            'env': {'KONVEYER_PAMYAT': '0'}, 'timeout_s': int(n.get('step_timeout_s', 900)), 'control': 'kontrol', 'control_ref': os.path.join(tmp, 'ref'),
            'procs': int(n.get('procs', 3)), 'jobs': jobs}


def komanda(n: dict, spec: str, out: str, grupp: int, cap: float, suf: str) -> tuple[list, list]:
    """(запуск под лёгким heavy-slot, гашение групп этого прогона)."""
    obshchie = [sys.executable, INSTRUMENT, 'run', '--spec', spec, '--out', out]
    start = [*obshchie, '--image', n['obraz'], '--groups', str(grupp), '--cap', f'{cap:.3f}', '--max-min', str(int(n.get('max_min', 25))), '--apply']
    return PM.cherez_slot(start, f'konveyer-salad-{suf}'), [*obshchie, '--stop']


def _zapusk(cmd: list, log: str) -> int:
    env = {k: v for k, v in os.environ.items() if k != 'HEAVY_SLOT_HELD'}        # инструмент берёт свой лёгкий замок --prio 2
    with open(log, 'ab') as f:
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=REPO, env=env).returncode


def _dengi(out: str) -> float:
    try:
        with open(os.path.join(out, 'summary.json'), encoding='utf-8') as f:
            return round(float(json.load(f).get('usd') or 0), 4)
    except (OSError, ValueError, TypeError):
        return 0.0


def _vremennaya():
    if SCOUT not in sys.path:
        sys.path.append(SCOUT)
    import remlab_tmp  # noqa: PLC0415
    return remlab_tmp.tmpdir('salad-shag-')


def paket(imya: str, R: dict, tovary: list, kontekst, n: dict, nomera=(), log=print, zapusk=_zapusk, repo: str = REPO) -> dict:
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
        zad = os.path.join(tmp, 'zad')
        os.makedirs(zad)
        poslano, fajly = {}, {}
        try:
            sha = sha_koda(repo)
            kod = U.fajly_koda_sha(sha, repo)
            for t in tovary:
                kluch = os.path.basename(os.path.normpath(t.papka))
                try:
                    data = U.upakovat(modul, t, kontekst, vhod, nomera=nomera)
                except (U.NeOtpravit, OSError) as e:
                    log(f'   {K.korotkij_nomer(t.nomer)}: на Salad не отправляю — {e}')
                    continue
                fajly[kluch] = os.path.join(zad, kluch + '.zip')
                with open(fajly[kluch], 'wb') as f:
                    f.write(data)
                poslano[kluch] = t
            if not poslano:
                return out_vse
            sp = zadanie(tmp, sha, kod, fajly, n)
        except (U.NeOtpravit, OSError, ImportError, subprocess.SubprocessError) as e:
            log(f'   шаг {imya}: на Salad не отправляю — {type(e).__name__}: {str(e)[:160]}')
            return out_vse
        spec, got, dlog = os.path.join(tmp, 'spec.json'), os.path.join(tmp, 'got'), os.path.join(zhurnal, 'drajver.log')
        with open(spec, 'w', encoding='utf-8') as f:
            json.dump(sp, f, ensure_ascii=False)
        grupp = max(1, min(int(n.get('grupp_max', 3)), math.ceil(len(poslano) / max(1, sp['procs']))))
        start, stop = komanda(n, spec, got, grupp, cap, f'{imya}-{int(time.time())}')
        log(f'   шаг {imya}: своих ядер нет — {len(poslano)} товаров на Salad (машин {grupp}, потолок {cap:.2f} долл.), журнал {dlog}')
        rc = None
        try:
            rc = zapusk(start, dlog)
        except Exception as e:  # noqa: BLE001 — гашение ниже всё равно будет
            log(f'   шаг {imya}: инструмент Salad упал — {type(e).__name__}: {str(e)[:150]}')
        finally:
            if rc not in (0, 1, 2, 3):                                  # 4 — остановка не подтверждена; сигнал, падение
                try:
                    zapusk(stop, dlog)
                except Exception as e:  # noqa: BLE001
                    log(f'   ❗ шаг {imya}: гашение групп Salad не подтверждено ({type(e).__name__}) — проверить tools/ops/salad_live.py')
        for kluch, t in poslano.items():
            put = os.path.join(got, os.path.join(tmp, 'out', kluch, 'otvet.zip').lstrip('/'))
            if not os.path.isfile(put):
                log(f'   {K.korotkij_nomer(t.nomer)}: с Salad ответа нет (rc={rc}) — посчитаю дома')
                continue
            with open(put, 'rb') as f:
                out_vse[t.nomer] = U.primenit(f.read(), t, kontekst)
        dengi = _dengi(got)
        for p in (spec, os.path.join(got, 'summary.json')):
            if os.path.isfile(p):
                shutil.copy(p, zhurnal)
    gotovy = [r for r in out_vse.values() if r is not None]
    for r in gotovy:
        r.dollary = round(dengi / len(gotovy), 6)
    if not gotovy:
        kontekst.potracheno += dengi
    log(f'   шаг {imya}: с Salad {len(gotovy)} из {len(tovary)}, расход ≈{dengi:.3f} долл.')
    return out_vse
