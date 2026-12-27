#!/usr/bin/env python3
"""AD2 · СВЕРКА УЧЁТА: реестр задач ↔ журнал задач (Z166 п. 4 и 6; Astra 27.12, §3.6 ошибка №3, §14 этап 1 «правда о состоянии проекта»).

Повод: с 26.12 директор на router, а там нет команды `zadacha` (zadacha-ustanovka не ставили) — новые задачи шли в реестр, а в журнал задач
ни одной `novaya` после 26.12 11:38: 12 открытых задач реестра (Z147–Z154, Z163–Z166) учёт не видел, `zadacha naznacheno Z163` отвечала «state None».

Только чтение: реестр — из среза (srez.sh, zadachi.tsv и plan-zadach.md с машины директора), журнал — zhurnal_zadach.sostoyanie (pakardev).
Находки (каждая — задача помечена ошибкой учёта, строкой директору):
  • net_v_zhurnale — открыта в реестре (< 100 %), в журнале задач записи нет;
  • bez_statusa    — в журнале есть события, но нет `novaya` (статус None: назначить нельзя — случай Z163);
  • zakryta_v_zhurnale — открыта в реестре, а в журнале закрыта/отменена;
  • sto_v_reestre  — 100 % в реестре, в журнале не закрыта;
  • net_v_reestre  — открыта в журнале, строки в реестре нет;
  • oshibki_reestra — строка реестра не читается (задача в учёт не попадает);
  • zadacha_net    — на машине директора нет команды zadacha (причина пропаж, ошибка №3).
Восстановить связи — директор сам: `python3 tools/direktor/bin/zadacha import --tsv ~/.local/share/remlab/zadachi.tsv --dt @<ключ>` (создаёт NOVAYA
для открытых без записи; спорные — списком, сами не закрываются). Сверка в журнал не пишет.

Запуск: sverka_ucheta.py obhod <ad2.sqlite> --srez <папка среза> [--esli-staree 60] → JSON {stroki, itog, ts, povtor}; итог — рядом с базой
(sverka-ucheta.json). Раз в час — шагом обхода ad2-obhod.sh (--esli-staree 60): свежая сверка не повторяется и строки не дублирует."""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import reestr as rst  # noqa: E402

FAYL = 'sverka-ucheta.json'
MAKS_V_STROKE = 15
PROVERKA_ZADACHA = 'test -x ~/.local/bin/zadacha || command -v zadacha >/dev/null'
IMPORT = 'python3 tools/direktor/bin/zadacha import --tsv ~/.local/share/remlab/zadachi.tsv --dt @~/.local/state/remlab/direktor.klyuch'


def nomer(z):
    m = re.search(r'\d+', z)
    return int(m[0]) if m else 0


def sverit(reestr_tekst, st, zakrytye=('ZAKRYT', 'OTMENENA')):
    """Чистая сверка: текст реестра + состояние журнала задач (zhurnal_zadach.sostoyanie()[0]) → dict списков (см. шапку модуля)."""
    razbor = rst.razobrat(reestr_tekst)
    zad = {x['z']: int(x['pct']) for x in razbor if x['vid'] == 'zadacha'}
    zz = st.get('z') or {}

    def status(z):
        return (zz.get(z) or {}).get('status')
    otkr = sorted((z for z, p in zad.items() if p < 100), key=nomer)
    out = dict(
        otkrytyh_v_reestre=len(otkr),
        net_v_zhurnale=[z for z in otkr if z not in zz],
        bez_statusa=[z for z in otkr if z in zz and not status(z)],
        zakryta_v_zhurnale=[z for z in otkr if status(z) in zakrytye],
        sto_v_reestre=sorted((z for z, p in zad.items() if p >= 100 and z in zz and status(z) and status(z) not in zakrytye), key=nomer),
        net_v_reestre=sorted((z for z in zz if z not in zad and status(z) and status(z) not in zakrytye), key=nomer),
        oshibki_reestra=[dict(stroka=x['i'], z=x.get('z'), prichina=x['prichina']) for x in razbor if x['vid'] == 'oshibka'],
    )
    out['v_uchete'] = len(otkr) - len(out['net_v_zhurnale']) - len(out['bez_statusa'])
    return out


def _sp(zs):
    return ', '.join(zs[:MAKS_V_STROKE]) + (f' … ещё {len(zs) - MAKS_V_STROKE}' if len(zs) > MAKS_V_STROKE else '')


def stroki(itog, direktor=None, zadacha_est=None):
    """Итог сверки → строки директору (пусто — учёт сходится). direktor — машина директора, zadacha_est — есть ли там команда zadacha (None — не проверяли)."""
    out = []
    if zadacha_est is False:
        out.append(f'❗ учёт: на машине директора ({direktor}) нет команды zadacha — новые задачи не попадают в журнал задач; поставить: '
                   f'tools/direktor/bin/zadacha-ustanovka --da (с pakardev, по слову директора)')
    nv, bs = itog['net_v_zhurnale'], itog['bez_statusa']
    if nv:
        out.append(f'❗ учёт: {len(nv)} из {itog["otkrytyh_v_reestre"]} открытых задач реестра нет в журнале задач — ошибка учёта: {_sp(nv)}; восстановить: {IMPORT}')
    if bs:
        out.append(f'❗ учёт: в журнале задач без «novaya» (статус пуст, назначить нельзя): {_sp(bs)} — ошибка учёта; восстановить тем же import')
    for k, tx in (('zakryta_v_zhurnale', 'открыты в реестре, закрыты в журнале'), ('sto_v_reestre', '100 % в реестре, в журнале не закрыты'),
                  ('net_v_reestre', 'открыты в журнале, в реестре строки нет')):
        if itog[k]:
            out.append(f'❗ учёт: {tx}: {_sp(itog[k])}')
    for o in itog['oshibki_reestra'][:5]:
        out.append(f"❗ учёт: строка реестра {o['stroka']}{' (' + o['z'] + ')' if o['z'] else ''} не читается — {o['prichina']}; задачи в учёте нет")
    return out


def direktor_iz_plana(srez):
    import kto
    try:
        with open(os.path.join(srez, 'plan-zadach.md'), encoding='utf-8') as f:
            return kto.kto(f.read())
    except (OSError, kto.NeOpredelen):
        return None


def zadacha_na_mashine(imya, run=subprocess.run):
    """Есть ли команда zadacha на машине (pakardev — сам журнал, всегда да). Сети нет / не ответила — None (не выдумываем «нет»)."""
    if imya in (None, 'pakardev'):
        return True if imya == 'pakardev' else None
    if os.environ.get('AD2_BEZ_SETI') == '1':
        return None
    import kto
    m = kto.MASHINY.get(imya)
    if not m or not m.ssh:
        return None
    try:
        r = run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', m.ssh, PROVERKA_ZADACHA], capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001
        return None
    return True if r.returncode == 0 else False if r.returncode == 1 else None


def obhod(baza, srez, now=None, esli_staree=None, st=None, run=subprocess.run):
    """Сверка из среза → dict(ts, povtor, itog, stroki), итог — в sverka-ucheta.json рядом с базой. Свежий итог (моложе esli_staree мин) — не пересчитывается, строк нет."""
    now = now or datetime.now(timezone.utc)
    put = os.path.join(os.path.dirname(os.path.abspath(baza)), FAYL)
    if esli_staree is not None and os.path.isfile(put):
        try:
            prezh = json.load(open(put, encoding='utf-8'))
            if (now - datetime.fromisoformat(prezh['ts'])).total_seconds() < esli_staree * 60:
                return dict(prezh, povtor=True, stroki=[])
        except (ValueError, KeyError, TypeError, OSError):
            pass
    if st is None:
        import zhurnal_zadach as ZZ
        st, _ = ZZ.sostoyanie()
    tekst = open(os.path.join(srez, 'zadachi.tsv'), encoding='utf-8').read()
    itog = sverit(tekst, st)
    d = direktor_iz_plana(srez)
    est = zadacha_na_mashine(d, run)
    res = dict(ts=now.isoformat(timespec='seconds'), srez=os.path.basename(os.path.abspath(srez)), direktor=d, zadacha_est=est, itog=itog,
               stroki=stroki(itog, d, est), povtor=False)
    tmp = put + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    os.replace(tmp, put)
    return res


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('obhod')
    o.add_argument('db')
    o.add_argument('--srez', required=True)
    o.add_argument('--esli-staree', type=float)
    x = a.parse_args()
    print(json.dumps(obhod(x.db, x.srez, esli_staree=x.esli_staree), ensure_ascii=False))
