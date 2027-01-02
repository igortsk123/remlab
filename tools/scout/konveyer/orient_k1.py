#!/usr/bin/env python3
"""Z203 ч.11 (G5 из Z205/Z252, вариант А «--korpus-guard», 0 долл.): ориентация корпусной мебели к1 ПЕРЕД привязкой.

Привязка (`offer_asset_binding`) берёт только ориентацию `auto_resolved`/`human_resolved`; шкаф, тумба, комод, ТВ-тумба — «направленные»
(у них есть перед). У модели к1 решения ориентации нет, пока её не поставит каскад или человек. Здесь — один шаг моста между складом
(`most_reestr --sklad`) и привязкой (`mesh_bind`): перед корпуса — по форме модели (`korpus_pered`, дверцы/ящики/ручки против гладкой задней
стенки), через те же `orient_worker.korpus_witness` / `apply_korpus` / `yaw_guard`, что у `--korpus-guard`.

Что решает шаг (на каждую модель склада k1: manifest registry_origin `konveyer-%`, registry_status `accepted`, роль из `korpus_pered.ROLES`):
  • `auto_resolved` — ТОЛЬКО если форма уверена (`confident`), перед = сторона фото (согласие `orienter+korpus_agree`), сторож
    опубликованного поворота (`yaw_guard`) не против и допущение «сторона фото = +Z файла» проверено глазом на шкафу к1 (см. рубильники);
  • иначе `review_pending` (человек на `/lab/mesh-review`; причина — в `source`): форма «неясно», форма хочет другую сторону
    (`k1_korpus_ne_foto`), допущение не проверено глазом (`k1_ne_proveren_glazom`), сторож поворота, модель не читается;
  • привязку НЕ ставим, пока решение не `auto_resolved`/`human_resolved`: в таблицу выводится «привязка: можно / не ставить».
Решение человека (`human_resolved`) шаг не трогает: решённое не перезаписывается. Не корпус — шаг молчит («не корпус», общий каскад).

Рубильники (по умолчанию ВЫКЛ.; без них шаг ничего не делает и ничего не пишет):
  K1_KORPUS_GUARD=1        — шаг включён (считает и показывает; пишет в БД только с `--apply`);
  K1_KORPUS_FOTO_PROVEREN=1 — допущение «сторона фото = +Z» (Z252, риск 1: проверено на Hunyuan, у к1 другая нейросеть) проверено ГЛАЗОМ
                              на одном шкафу к1; без него даже уверенная форма уходит человеку (`k1_ne_proveren_glazom`).

  K1_KORPUS_ZAPIS=1        — разрешение на запись `--apply` (Z314 п.5, просмотр a9): без него `--apply` отказывает, случайный запуск в живой среде не пишет.

  cd <копия> && ~/venvs/scout/bin/python -B -m tools.scout.konveyer.orient_k1 --sklad <склад k1> [--nomer 93965:…] [--out F.json] [--apply]
Без `--apply` в БД и на диск (orientation/v1) не пишет, прод не читает, печатает таблицу; сторож поворота в сухом режиме НЕ проверяется — строка «можно»
помечена «⚠ сторож не проверялся». С `--apply` сторож смотрит прод (`published_orient`), а если прод не прочитан — прежние решения БД (один запрос
`state_index` на весь склад). `--apply` — только по слову директора."""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

RUBILNIK = 'K1_KORPUS_GUARD'
RUBILNIK_GLAZ = 'K1_KORPUS_FOTO_PROVEREN'
RUBILNIK_ZAPIS = 'K1_KORPUS_ZAPIS'
ORIGIN = 'konveyer-'
PREFIKSY_ZADANIJ = ('k1-', 'k5-')     # Z4479: папки склада по префиксу job_id записи моста (most_reestr.PREFIKS_ZADANIYA): k1 и к5.1 — «k1-», к5 — «k5-»
SCOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def vklyuchen(env=None) -> bool:
    return (env if env is not None else os.environ).get(RUBILNIK, '') == '1'


def foto_proveren(env=None) -> bool:
    return (env if env is not None else os.environ).get(RUBILNIK_GLAZ, '') == '1'


def _ow():
    """orient_worker и korpus_pered — лениво: импорт тянет базу/рендер, а при выключенном рубильнике шаг не должен их касаться."""
    if SCOUT not in sys.path:
        sys.path.insert(0, SCOUT)
    import korpus_pered as KP
    import orient_worker as OW
    return OW, KP


def _stroka(rk, sku, role, status, source, privyazka, prichina, res=None, storozh='') -> dict:
    return {'rk': rk, 'sku': sku, 'role': role, 'status': status, 'source': source, 'privyazka': privyazka, 'prichina': prichina, 'res': res,
            'storozh': storozh}      # storozh: 'proveren' | 'ne_proveryalsya' (сухо: ни прод, ни БД не читали) | '' (до сторожа не дошли)


def reshit(man: dict, glb: str, *, env=None, svidetel=None, published=None, old=None, meta=None, sha16=None) -> dict:
    """Решение ориентации по ОДНОЙ модели склада k1 → строка {rk, sku, role, status, source, privyazka: 'mozhno'|'ne_stavit'|'ne_nuzhno', prichina, res, storozh}.
    Без записи (запись — `zapisat`). `svidetel(res, glb)` — подмена `korpus_witness` для тестов. Сторож поворота: `published` — прод (`published_orient`),
    `old` — прежнее решение БД этой модели, `meta` — весь `state_index()[2]` (одним запросом на склад; `old` берётся из него по `rk`)."""
    sku, role = man.get('sku') or '?', (man.get('role') or '?')
    if not vklyuchen(env):
        return _stroka(None, sku, role, 'vyklyucheno', '', 'ne_nuzhno', f'рубильник {RUBILNIK} не 1 — шаг ничего не делает')
    OW, KP = _ow()
    if role not in KP.ROLES:
        return _stroka(None, sku, role, 'ne_korpus', '', 'ne_nuzhno', 'не корпусная мебель — общий каскад ориентации')
    if man.get('registry_status') != 'accepted' or not str(man.get('registry_origin') or '').startswith(ORIGIN):
        return _stroka(None, sku, role, 'ne_prinyato', '', 'ne_stavit', 'ревизия не принята (accepted) или не к1 — ориентацию не ставим')
    if not glb or not os.path.isfile(glb):
        return _stroka(None, sku, role, 'net_modeli', '', 'ne_stavit', 'файла модели нет')
    rk = f'{sku}|{sha16 or OW._sha16(glb)}|{OW.CONTRACT}'
    res = {'contract': OW.CONTRACT, 'sku': sku, 'glb': os.path.basename(glb), 'role': role, 'status': 'review_pending',
           'source': 'k1_korpus', 'R': OW.RAW_UPRIGHT_R, 'raw_to_canonical_quat_wxyz': OW.RAW_UPRIGHT_QUAT,
           'canonical_axes': {'front': 'MR-yaw 180', 'up': '+Y'},
           'versions': {'front': 2, 'korpus': KP.VERSION, 'k1': man.get('pipeline_version') or man.get('registry_pipeline')},
           'evidence': {'k1': {'job': man.get('job_id'), 'glb_sha256': man.get('glb_sha256')}}}
    # k1 стоит прямо (генератор отдаёт стоймя), перед по фото — сторона +Z файла, как у «сырого» пути каскада: R — поворот на 180° вокруг вертикали
    res['legacy_front_yaw'], res['up_tilt_deg'] = OW.front_yaw_from_R(OW.RAW_UPRIGHT_R)
    res['glb_sha'] = man.get('glb_sha256') or ''
    if old is None and meta is not None:
        old = meta.get(rk)
    storozh = 'proveren' if (published is not None or meta is not None or old is not None) else 'ne_proveryalsya'
    try:
        kp = (svidetel or OW.korpus_witness)(res, glb)
        new = OW.apply_korpus(res, kp)
    except Exception as e:  # noqa: BLE001 — одна модель не валит шаг; человек посмотрит
        res.update(status='review_pending', source='k1_korpus_oshibka', error=str(e)[:200])
        return _stroka(rk, sku, role, 'review_pending', 'k1_korpus_oshibka', 'ne_stavit', f'свидетель упал: {str(e)[:100]}', res)
    if new is None:
        res.update(status='review_pending', source='k1_korpus_neyasno')
        return _stroka(rk, sku, role, 'review_pending', 'k1_korpus_neyasno', 'ne_stavit', f'форма «неясно» ({(res.get("evidence") or {}).get("korpus", {}).get("why")}) — человек', res)
    if new.get('source') != 'orienter+korpus_agree':
        new = {**new, 'status': 'review_pending', 'source': 'k1_korpus_ne_foto'}       # форма хочет доворот — у к1 не доверяем, человек
        return _stroka(rk, sku, role, 'review_pending', 'k1_korpus_ne_foto', 'ne_stavit', 'форма уверена, но перед не на стороне фото — человек', new)
    if not foto_proveren(env):
        new = {**new, 'status': 'review_pending', 'source': 'k1_ne_proveren_glazom'}
        return _stroka(rk, sku, role, 'review_pending', 'k1_ne_proveren_glazom', 'ne_stavit',
                       f'форма уверена (перед = сторона фото), но допущение «фото = +Z» для к1 глазом не проверено ({RUBILNIK_GLAZ}≠1) — человек', new)
    new = OW.yaw_guard(new, rk, published, old)
    if new.get('status') != 'auto_resolved':
        return _stroka(rk, sku, role, new['status'], new.get('source') or 'yaw_change_guard', 'ne_stavit', 'сторож поворота: решение меняет опубликованный перед — человек', new, storozh)
    return _stroka(rk, sku, role, 'auto_resolved', new['source'], 'mozhno',
                   'форма уверена, перед = сторона фото, допущение проверено глазом' + ('' if storozh == 'proveren' else '; ⚠ сторож поворота НЕ проверялся (сухо: прод и БД не читаем)'),
                   new, storozh)


def zapisat(stroka: dict, *, store=None, meta=None) -> bool:
    """Запись решения в `orientation_state` (+ файл orientation/v1) тем же путём, что каскад. Решённое человеком не трогаем.
    Пишет только строки с решением `res` (не «не корпус»/«выключено»). `store` — подмена для тестов; `meta` — `state_index()[2]`, уже прочитанный
    на весь склад (нет — читаем сами, один запрос на вызов)."""
    if not stroka.get('res') or not stroka.get('rk'):
        return False
    OW, _KP = _ow()
    if store is None:       # боевой путь: решение человека в БД не затираем (в тесте `store` подменён и БД не читается)
        if meta is None:
            meta = OW.state_index()[2]
        if (meta.get(stroka['rk']) or ('',))[0] == 'human_resolved':
            return False
    (store or OW.store)(stroka['rk'], stroka['sku'], stroka['res'])
    return True


def sklad_modeli(sklad: str, nomera=None) -> list:
    """[(manifest, model.glb)] склада k1 (и k5): <склад>/<магазин_товар>/<k1|k5>-<sha12>/{manifest.json, model.glb}."""
    out = []
    for mp in sorted(m for pf in PREFIKSY_ZADANIJ for m in glob.glob(os.path.join(sklad, '*', pf + '*', 'manifest.json'))):
        try:
            man = json.load(open(mp, encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if nomera and man.get('sku') not in nomera:
            continue
        out.append((man, os.path.join(os.path.dirname(mp), 'model.glb')))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Z203 ч.11: ориентация корпусной мебели к1 перед привязкой (по форме, 0 долл.)')
    ap.add_argument('--sklad', required=True, help='склад принятого к1 (most_reestr --sklad)')
    ap.add_argument('--nomer', action='append', help='магазин:хеш; можно несколько')
    ap.add_argument('--out', help='файл JSON с таблицей (без res)')
    ap.add_argument('--apply', action='store_true', help='записать решения в orientation_state (БД!) — только по слову директора')
    a = ap.parse_args(argv)
    if not vklyuchen():
        print(f'[orient_k1] рубильник {RUBILNIK}≠1 — шаг выключен, ничего не делаю')
        return 0
    if a.apply and os.environ.get(RUBILNIK_ZAPIS, '') != '1':
        print(f'[orient_k1] --apply отказ: запись в БД разрешена только при {RUBILNIK_ZAPIS}=1 (по слову директора); ничего не записано')
        return 2
    modeli = sklad_modeli(a.sklad, set(a.nomer or []))
    if not modeli:
        print('[orient_k1] в складе нет моделей k1 (или номер не найден)')
        return 1
    OW, _KP = _ow()
    pub = meta = None
    if a.apply:      # сторож поворота: прод и решения БД читаем ОДИН раз на весь склад (не на каждую модель)
        pub = OW.published_orient()
        meta = OW.state_index()[2]
    else:
        print('[orient_k1] сухо: прод и БД не читаем — сторож опубликованного поворота НЕ проверялся (строки «можно» с пометкой ⚠)')
    rows, n = [], {}
    for man, glb in modeli:
        r = reshit(man, glb, published=pub, meta=meta)
        if a.apply and r.get('rk'):
            r['zapisano'] = zapisat(r, meta=meta)
        rows.append(r)
        n[r['status']] = n.get(r['status'], 0) + 1
        print(f"  {r['sku']} ({r['role']}): {r['status']} [{r['source'] or '-'}] привязка: {'можно' if r['privyazka'] == 'mozhno' else 'не ставить' if r['privyazka'] == 'ne_stavit' else 'не нужна'} — {r['prichina']}", flush=True)
    print(f"[orient_k1] {'ЗАПИСЬ' if a.apply else 'сухо, в БД не писал'}: {n}")
    if a.out:
        json.dump([{k: v for k, v in r.items() if k != 'res'} for r in rows], open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
