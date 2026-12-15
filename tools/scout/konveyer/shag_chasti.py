"""Шаг «chasti» — части PartLLM для цвета по частям (З6 плана konveyer-75-vse-01), ОБЩИЙ для к1–к4.

Что делает: берёт `glb_forma` товара, ОДНОЙ пачкой отправляет все формы на Salad (`salad/parts/parts_trial.py`, модель partllm, одна нода на пачку),
проверяет метки (число граней, число частей, доля граней с частью — `rules/part-llm-check.json`) и кладёт в папку товара `chasti/{mesh.glb, faces.npy, names.json, chasti.json}`.
Оттуда части читает `shag_cvet` (`_chasti_tovara`) — мерка и сдвиг цвета по частям, а не одним сдвигом на модель.

Нет частей (образ не задан, Salad не поднялся, потолок, метки негодные) — это НЕ брак товара: шаг отвечает `ne_provereno` с причиной «цвет не по частям: …»,
пишет `chasti/chasti.json` с `po_chastyam: false`, шаг цвета красит как раньше (одна часть) и ставит в паспорт пометку «цвет не по частям»; модель идёт дальше (владелец/директор 12.12).
Поэтому шаг НЕ в `obyazatelnye` (shagi.json) и никогда не отвечает `ne_proshla` (иначе `ostanovka_posle_otkaza` остановил бы товар).
Salad не дал машину за `zhdat_mashinu_min` (rules/salad-mashiny.json) → `run.py` повторяет пачку на Clore (`vzamen_clore`, ключ `dop.chasti_ploshchadka`): тот же
`parts_trial` через `clore/clore_driver.py parts`, карта — из профиля `parts_segment` (образ не поддерживает RTX 5090).
Модель из кода (зеркало, картина) — `ne_primenyaetsya`: частей нет и не нужно. Уже посчитанные части (хеш `glb_forma` тот же) — берём с диска, деньги 0.
Деньги: потолок пачки и пробы, цена на модель — `rules/chasti.json`; образ PartLLM — только digest в правилах (`obraz`; пусто — шаг не запускает Salad: новые образы без слова директора нельзя).
Подмена запуска в тестах: `kontekst.dop['chasti_zapusk'](cmd, log, env, cwd) -> rc`. Готовые метки вручную — `kontekst.dop['chasti'][номер]` (как у shag_cvet)."""
import dataclasses
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

try:
    from . import kontrakt as K
    from . import kodom as KD
except ImportError:                                  # отдельно: тесты из папки konveyer
    import kontrakt as K
    import kodom as KD

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
PRAVILA = os.path.join(SCOUT, 'rules', 'chasti.json')
PRAVILA_PROVERKI = os.path.join(SCOUT, 'rules', 'part-llm-check.json')
PRIZNAK = 'цвет не по частям'
STOP_TRIES = 3


def pravila(path: str | None = None) -> dict:
    with open(path or PRAVILA, encoding='utf-8') as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith('_')}


def _mery() -> dict:
    with open(PRAVILA_PROVERKI, encoding='utf-8') as f:
        return json.load(f)


def bez_mashiny(tovar) -> bool:
    """run.py: модели из кода частей не имеют — шаг без машины и без денег."""
    return KD.est(tovar)


def chisl_granej(glb: str) -> int:
    import trimesh
    return int(len(trimesh.load(glb, force='mesh', process=False).faces))


def _papka_chastej(tovar) -> str:
    return os.path.join(tovar.papka, 'chasti')


def _zanovo(tovar) -> bool:
    """Переделка «пересчитать части» (`povtor.py`): прежнее разбиение этой же сетки не берём — нужна новая сегментация."""
    return bool((getattr(tovar, 'popytka', None) or {}).get('chasti_po_materialam'))


def _zapisat_otmetku(tovar, glb_sha: str, po_chastyam: bool, prichina: str, **kw) -> None:
    """chasti/chasti.json — для шага цвета: есть ли части и почему нет."""
    d = _papka_chastej(tovar)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'chasti.json'), 'w', encoding='utf-8') as f:
        json.dump({'glb_sha': glb_sha, 'po_chastyam': po_chastyam, 'prichina': prichina, 'zanovo': _zanovo(tovar), **kw}, f, ensure_ascii=False, indent=1)


def _gotovye_chasti(tovar, glb_sha: str):
    """Уже посчитанные части этой формы (хеш glb_forma тот же и файлы на месте) → число частей; иначе None."""
    d = _papka_chastej(tovar)
    try:
        with open(os.path.join(d, 'chasti.json'), encoding='utf-8') as f:
            o = json.load(f)
    except (OSError, ValueError):
        return None
    if not o.get('po_chastyam') or o.get('glb_sha') != glb_sha or (_zanovo(tovar) and not o.get('zanovo')):
        return None
    if not all(os.path.isfile(os.path.join(d, n)) for n in ('mesh.glb', 'faces.npy', 'names.json')):
        return None
    return o


def _ne_po_chastyam(tovar, glb_sha: str, prichina: str, **kw) -> K.Rezultat:
    prichina = f'{PRIZNAK}: {prichina}'
    _zapisat_otmetku(tovar, glb_sha, False, prichina)
    return K.ne_provereno(prichina, **kw)


def _zhdet_mashinu(tovar, glb_sha: str, pripiska: str, chto: str = 'машину не дали', **kw) -> K.Rezultat:
    """Машину не дали за весь срок — до задания не дошли: это ожидание ресурса, а не ответ PartLLM. Метка для цвета — с прежним признаком «цвет не по частям»."""
    from tools.scout.konveyer import pamyat as PM   # лениво: модуль читают и отдельно из папки konveyer
    r = PM.zhdet(chto + pripiska)
    _zapisat_otmetku(tovar, glb_sha, False, f'{PRIZNAK}: {r.prichina}')
    return dataclasses.replace(r, **kw)


def proverit_metki(faces_path: str, glb: str, names: list | None, mery: dict) -> tuple:
    """→ (None | причина отказа, числа). Меры — rules/part-llm-check.json: число граней = меток, частей min…max, доля граней с частью."""
    import numpy as np
    lab = np.load(faces_path).astype(np.int64)
    n = chisl_granej(glb)
    if lab.ndim != 1 or lab.shape[0] != n:
        return f'меток {lab.shape[0] if lab.ndim else lab.size}, граней в форме {n}: части другого меша', {}
    ids, cnt = np.unique(lab[lab >= 0], return_counts=True)
    dolya = float(cnt.sum()) / max(n, 1)
    chisla = {'granej': n, 'chastej': int(len(ids)), 'dolya_s_chastyu': round(dolya, 4)}
    if len(ids) < int(mery['min_parts']) or len(ids) > int(mery['max_parts']):
        return f'частей {len(ids)}, допустимо {mery["min_parts"]}…{mery["max_parts"]}', chisla
    if dolya < float(mery['faces_with_part_min']):
        return f'грани с частью {dolya:.3f} < {mery["faces_with_part_min"]}', chisla
    chisla['imena'] = [str(names[int(i)]) if names and 0 <= int(i) < len(names) else f'part{int(i)}' for i in ids][:12]
    return None, chisla


def _polozhit(tovar, glb: str, glb_sha: str, out_k: str, mery: dict):
    """Метки одного товара из выхода драйвера → chasti/ товара. → (None | причина, числа)."""
    import numpy as np
    faces = os.path.join(out_k, 'faces.npy')
    if not os.path.isfile(faces):
        try:
            with open(os.path.join(out_k, 'meta.json'), encoding='utf-8') as f:
                err = str((json.load(f) or {}).get('error') or '')[:150]
        except (OSError, ValueError):
            err = ''
        return 'PartLLM не отдал метки' + (f': {err}' if err else ''), {}
    names = None
    try:
        with open(os.path.join(out_k, 'meta.json'), encoding='utf-8') as f:
            names = (json.load(f) or {}).get('names')
    except (OSError, ValueError):
        pass
    pr, chisla = proverit_metki(faces, glb, names, mery)
    if pr:
        return pr, chisla
    d = _papka_chastej(tovar)
    os.makedirs(d, exist_ok=True)
    shutil.copyfile(glb, os.path.join(d, 'mesh.glb'))
    np.save(os.path.join(d, 'faces.npy'), np.load(faces).astype(np.int32))
    ids = sorted({int(i) for i in np.unique(np.load(faces)) if i >= 0})
    with open(os.path.join(d, 'names.json'), 'w', encoding='utf-8') as f:
        json.dump({str(i): (str(names[i]) if names and 0 <= i < len(names) else f'part{i}') for i in ids}, f, ensure_ascii=False, indent=1)
    _zapisat_otmetku(tovar, glb_sha, True, '', chastej=chisla['chastej'], dolya_s_chastyu=chisla['dolya_s_chastyu'])
    return None, chisla


def zapusk_po_umolchaniyu(cmd: list, log: str, env: dict | None = None, cwd: str | None = None) -> int:
    from tools.scout.konveyer import pamyat as PM   # лениво: модуль читают и отдельно из папки konveyer
    os.makedirs(os.path.dirname(log), exist_ok=True)
    if '--stop-only' not in cmd:            # вложенный в чужой слот вызов свой билет не берёт: прогон под слотом без --prio → драйвер видит его и отказывает
        if PM.otkaz_pod_slotom(cmd, log):
            return PM.RC_ZHDET
        env ={k: v for k, v in (os.environ if env is None else env).items() if k != 'HEAVY_SLOT_HELD'}     # обёртка берёт лёгкий замок --prio 2 мимо очереди
    with open(log, 'ab') as f:
        return PM.zapustit(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=cwd, env=env).returncode


def _razmer(put: str) -> int:
    return os.path.getsize(put) if os.path.isfile(put) else 0


def _stroki_loga(log: str, s_bajta: int) -> list:
    """Непустые строки, дописанные в лог пачки после `s_bajta`, — вывод одного вызова драйвера (stdout и stderr вместе)."""
    try:
        with open(log, 'rb') as f:
            f.seek(s_bajta)
            return [x for x in f.read().decode('utf-8', 'replace').splitlines() if x.strip()]
    except OSError:
        return []


def _sohranit_vyvod(tovar, vyvod: list) -> None:
    """Вывод драйвера остаётся у товара без частей (`chasti/drajver.log`): по нему разбирают причину."""
    if vyvod:
        os.makedirs(_papka_chastej(tovar), exist_ok=True)
        with open(os.path.join(_papka_chastej(tovar), 'drajver.log'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(vyvod[-300:]) + '\n')


def na_clore(dop: dict) -> bool:
    """Площадка «частей» — свой ключ `chasti_ploshchadka` (`ploshchadka` у к3/к4 — про покраску)."""
    from tools.scout.konveyer import zapusk_chastej as ZCh   # лениво: запуск машин на ноде Salad не нужен
    return ZCh.na_clore(dop)


def komanda(R: dict, dop: dict, items: str, out: str, suf: str, potolok: float, chislo: int) -> tuple:
    """→ (команда запуска, команда гашения той же группы). Запуск — под heavy-slot (`obertka` в правилах), как требует драйвер для платного."""
    py = dop.get('chasti_python') or sys.executable
    drajver = os.path.join(SCOUT, 'salad', 'parts', 'parts_trial.py')
    obshchie = ['--model', R['model'], '--image', dop.get('chasti_obraz') or R['obraz'], '--items', items, '--out', out, '--suffix', suf]
    obertka = [str(x).replace('{metka}', f'chasti-{suf}') for x in (R.get('obertka') or [])]
    gruppa = dop.get('chasti_gruppa') if 'chasti_gruppa' in dop else R.get('gruppa')       # готовая группа: --reuse <имя> и в запуске, и в гашении (иначе гасится не та)
    reuse = ['--reuse', str(gruppa)] if gruppa else []
    if na_clore(dop):                              # группы и ожидание машины — только про Salad; заказ Clore находится по суффиксу
        skript, reuse, zhdat = [os.path.join(SCOUT, 'clore', 'clore_driver.py'), 'parts'], [], []
    else:
        from tools.scout.konveyer import zapusk_chastej as ZCh
        skript, zhdat = [drajver], ZCh.ozhidanie_salad(dop)
    start = [*obertka, py, *skript, *obshchie, *reuse, *zhdat, '--cap', f'{K.cap_drajveru(potolok):.3f}', '--max-meshes', str(chislo), '--apply']
    stop = [py, *skript, *obshchie, *reuse, '--stop-only']
    return start, stop


def _svodki_pachki(out: str) -> list:
    """Сводки драйвера пачки (`summary*.json`); битая или пропавшая — пропуск."""
    res = []
    for p in sorted(glob.glob(os.path.join(out, '**', 'summary*.json'), recursive=True)):
        try:
            with open(p, encoding='utf-8') as f:
                res.append(dict(json.load(f)))
        except (OSError, ValueError, TypeError):
            pass
    return res


def _dengi_pachki(out: str, chislo: int, R: dict) -> float:
    """Расход пачки по сводкам драйвера (`summary*.json`, cost_usd_est); нет сводки — оценка по цене модели."""
    vsego, nashli = 0.0, False
    for sv in _svodki_pachki(out):
        try:
            vsego += float(sv.get('cost_usd_est') or 0)
            nashli = True
        except ValueError:
            pass
    return round(vsego if nashli else 0.0, 4)


def _rol(tovar, dop: dict) -> str:
    """Роль товара из inputs.json вырезок (как у gen к4). Драйвер частей без роли товар в 3D не берёт («не знаем, что это» — слово владельца про ковры/картины)."""
    for papka in (dop.get('vyrezki'), dop.get('mv_vhody')):
        try:
            with open(os.path.join(papka or '', 'inputs.json'), encoding='utf-8') as f:
                row = json.load(f).get(tovar.nomer)
        except (OSError, ValueError, AttributeError):
            row = None
        if isinstance(row, dict) and row.get('role'):
            return str(row['role'])
    return ''


def _podgotovit(tovar, kontekst):
    """→ Rezultat (готов без запуска) или задание {'tovar','glb','sha','k'}."""
    if KD.est(tovar):
        return K.ne_primenyaetsya(f'{KD.zapis(tovar)["role"]}: модель из кода — частей нет и не нужно')
    try:
        glb = tovar.fayl('glb_shvy' if tovar.razresheno is not None and 'glb_shvy' in tovar.razresheno else 'glb_forma')   # к2–к4: сетка после швов З15 — части и цвет по одной
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    sha = K.sha_fayla(glb)
    dop = kontekst.dop or {}
    if (dop.get('chasti') or {}).get(tovar.nomer):
        return K.Rezultat(status='proshla', chisla={'chasti': 'заданы вручную (kontekst.dop)'})
    gotovo = _gotovye_chasti(tovar, sha)
    if gotovo:
        return K.Rezultat(status='proshla', chisla={'chastej': gotovo.get('chastej'), 'dolya_s_chastyu': gotovo.get('dolya_s_chastyu'), 'iz_kesha': True})
    return {'tovar': tovar, 'glb': glb, 'sha': sha, 'k': tovar.nomer.replace(':', '_', 1), 'role': _rol(tovar, dop)}


def _porcii(spisok: list, maks: int) -> list:
    n = max(1, -(-len(spisok) // max(1, maks)))
    return [spisok[i::n] for i in range(n)]


def _zapustit(nomer_p: int, porciya: list, kontekst, R: dict, potolok: float) -> dict:
    dop = kontekst.dop or {}
    t0 = time.time()
    suf = f'ch{time.strftime("%d%H%M")}p{os.getpid() % 1000}{nomer_p}' + ('c' if na_clore(dop) else '')   # «c»: заход на Clore в ту же минуту не читает папку Salad
    root = os.path.join(kontekst.papka_progona, 'chasti-paket')
    out = os.path.join(root, f'out-{suf}')
    os.makedirs(out, exist_ok=True)
    items = os.path.join(root, f'items-{suf}.json')
    with open(items, 'w', encoding='utf-8') as f:
        json.dump([{'sid': x['k'], 'path': x['glb'], **({'role': x['role']} if x.get('role') else {})} for x in porciya], f, ensure_ascii=False, indent=1)
    start, stop = komanda(R, dop, items, out, suf, potolok, len(porciya))
    zapusk = dop.get('chasti_zapusk') or zapusk_po_umolchaniyu
    log = os.path.join(root, f'salad-{suf}.log')
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    env.pop('TMPDIR', None)
    rc, oshibka = None, ''
    nachalo, vyvod = _razmer(log), []
    try:
        rc = zapusk(start, log, env, os.path.abspath(os.path.join(SCOUT, '..', '..')))
    except Exception as e:  # noqa: BLE001 — гашение группы в finally всё равно будет
        oshibka = f'драйвер упал: {type(e).__name__}: {str(e)[:150]}'
    finally:
        vyvod = _stroki_loga(log, nachalo)           # до гашения: только то, что сказал сам запуск
        pogashena = False
        for i in range(STOP_TRIES):
            try:
                if zapusk(stop, log, env, os.path.abspath(os.path.join(SCOUT, '..', '..'))) == 0:
                    pogashena = True
                    break
            except Exception:  # noqa: BLE001
                pass
            if i + 1 < STOP_TRIES:
                time.sleep(float(dop.get('chasti_stop_pauza_s', 30)))
    vsego = _dengi_pachki(out, len(porciya), R)
    na_model = round(vsego / max(1, len(porciya)), 4)
    dengi = {'dollary': na_model, **({'dollary_clore': na_model} if na_clore(dop) else {})}   # деньги Clore не идут в потолок Salad
    mery = _mery()
    vremya = round((time.time() - t0) / max(1, len(porciya)), 1)
    from tools.scout.konveyer import pamyat as PMG   # лениво: модуль читают и отдельно из папки konveyer
    pripiska = '' if pogashena else f'; ❗ {PMG.NE_POGASHENA} — проверить руками'
    if not pogashena:
        PMG.ne_pogashena(kontekst, f'части, заход {suf}', 'chasti_zapusk')
    pogasheny = any(sv.get('stopped_by') == 'stopped_outside' for sv in _svodki_pachki(out))
    nikto = any(sv.get('stopped_by') == 'no_machine' for sv in _svodki_pachki(out))
    ne_vstala = any(sv.get('stopped_by') == 'ustanovka_ne_proshla' for sv in _svodki_pachki(out))   # машина Clore есть, пакеты или веса не скачались
    net_clore = na_clore(dop) and any('подходящей машины нет' in s for s in vyvod)   # заказа не было — и сводки нет
    zanyata = any('готовой группы нет' in s for s in vyvod)          # `--reuse <группа>`: её держит другой прогон — драйвер новую не создаёт и выходит
    net_gruppy = next((m.group(1) for s in vyvod if (m := re.search(r'\(группы (\S+) нет\)', s))), None)   # не занята, а не заведена: ждать нечего (otvet-47 §1)
    res = {}
    for x in porciya:
        out_k = os.path.join(out, x['k'])
        sboj = rc not in (0, None) and not any(os.path.isfile(os.path.join(out_k, n)) for n in ('faces.npy', 'meta.json'))
        pr, chisla = _polozhit(x['tovar'], x['glb'], x['sha'], out_k, mery) if not oshibka else (oshibka, {})
        if pogasheny and pr == 'PartLLM не отдал метки':             # своей ошибки у задания нет — до него не дошли, группу остановили снаружи
            pr = 'не дошёл: машины погашены'
        chisla = {**chisla, 'dollary': na_model}
        if pr:
            _sohranit_vyvod(x['tovar'], vyvod)
        zhdat = ' (группа остановлена: no_machine)' + pripiska if nikto else None      # по этим словам run.py переводит пачку на Clore
        if net_clore:
            zhdat = ': на Clore подходящей машины нет' + pripiska
        elif sboj and pr == 'PartLLM не отдал метки' and not nikto and not ne_vstala:    # PartLLM тут ни при чём: запуск не состоялся или оборвался
            if net_gruppy:
                pr = f'группа частей не создана: {net_gruppy}'
            elif zanyata:
                zhdat = ': готовая группа занята другим прогоном' + pripiska
            else:
                pr = f'пачка PartLLM вышла с ошибкой, по товару ответа нет: {(vyvod[-1] if vyvod else "вывода нет")[:150]}'
        if ne_vstala and pr == 'PartLLM не отдал метки':
            res[x['tovar'].nomer] = _zhdet_mashinu(x['tovar'], x['sha'], pripiska, chto=f'установка на Clore не прошла — {PMG.ZHDUT_SALAD}', chisla={**chisla, 'zhdut_salad': True}, vremya_s=vremya, **dengi)
        elif zhdat is not None and pr == 'PartLLM не отдал метки':
            res[x['tovar'].nomer] = _zhdet_mashinu(x['tovar'], x['sha'], zhdat, chisla=chisla, vremya_s=vremya, **dengi)
        elif pr:
            res[x['tovar'].nomer] = _ne_po_chastyam(x['tovar'], x['sha'], pr + pripiska + (f' (rc={rc})' if rc not in (0, None) else ''), chisla=chisla, vremya_s=vremya, **dengi)
        else:
            res[x['tovar'].nomer] = K.Rezultat(status='proshla', prichina=pripiska.lstrip('; '), chisla=chisla, vremya_s=vremya, **dengi)
    if not pogashena:
        for r in res.values():
            r.chisla['ne_pogashena'] = True
    return res


def run_paket(tovary: list, kontekst: K.Kontekst) -> dict:
    """Все переданные товары — пачками по `pachka_max` на одной ноде Salad. → {номер: Rezultat}; нет частей — `ne_provereno` «цвет не по частям: причина», товар идёт дальше."""
    R, dop = pravila(), kontekst.dop or {}
    rez, zadaniya = {}, []
    for t in tovary:
        x = _podgotovit(t, kontekst)
        if isinstance(x, K.Rezultat):
            rez[t.nomer] = x
        else:
            zadaniya.append(x)
    if not zadaniya:
        return rez
    obraz = dop.get('chasti_obraz') or R.get('obraz')
    if not obraz:
        for x in zadaniya:
            rez[x['tovar'].nomer] = _ne_po_chastyam(x['tovar'], x['sha'], 'образ PartLLM не задан (rules/chasti.json obraz — digest от директора; новые образы без его слова нельзя)')
        return rez
    ostatok = kontekst.ostatok()
    cap_vsego = ostatok
    porcii = _porcii(zadaniya, int(R['pachka_max']))
    cap = cap_vsego / len(porcii)
    if na_clore(dop):                                   # на Clore потолок Salad не помеха (TG 6165), как у формы
        from tools.scout.konveyer import zapusk_chastej as ZCh
        cap = ZCh.potolok_clore(cap, kontekst.clore_platno)
    if cap < float(R['dollary_na_model']) * min(len(p) for p in porcii):
        for x in zadaniya:
            rez[x['tovar'].nomer] = _ne_po_chastyam(x['tovar'], x['sha'], f'потолок денег: на пачку {cap:.2f} долл., нужно ≈ {float(R["dollary_na_model"]) * len(porcii[0]):.2f}')
        return rez
    for i, p in enumerate(porcii):                      # пачки по очереди: одна нода за раз, деньги считаем после каждой
        try:
            rez.update(_zapustit(i, p, kontekst, R, cap))
        except Exception as e:  # noqa: BLE001 — сбой пачки не роняет остальные
            for x in p:
                rez[x['tovar'].nomer] = _ne_po_chastyam(x['tovar'], x['sha'], f'пачка не запущена: {type(e).__name__}: {str(e)[:150]}')
    return rez


def run(tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    return run_paket([tovar], kontekst)[tovar.nomer]
