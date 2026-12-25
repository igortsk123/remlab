#!/usr/bin/env python3
"""Файл заказов контроллера для сторожа (Z113, совет 25.12, шаг 10; ❓117 «да»): кто сейчас имеет право держать платные ресурсы.

Сторож читает его (`--zakazy` или переменную `REMLAB_ZAKAZY`) и по нему решает три вещи:
  • «контроллер молчит, видеокарта работает» — пульс `puls_ts` не старше 2 минут (иначе любая видеокарта освобождается);
  • «нет в заказах контроллера» — ресурс с тегом `job`, которого нет в `teg_job`, освобождается;
  • публичный IP без заказа.
Без файла (до этого шага его не писал никто, а юнит сторожа шёл без `--zakazy`) боевой сторож выключал бы любую видеокарту.

Что в файле: {"puls_ts": ISO-время запуска, "teg_job": [значения тега `job`], "zayavok": N}.
Договор о теге: ресурс создаётся с тегом `job` = поле `zadacha` заявки контроллера (для сборок — `ci-…`). Заказ живёт, пока заявка не закрыта,
и ещё `ZAKRYTA_LGOTA_MIN` минут после закрытия — машине нужно время, чтобы удалиться, а удаляющуюся сторож не должен добивать «чужой».
Заявка с отказом заказом не считается. Пустая `zadacha` в заказ не попадает (сопоставить нечего — такой ресурс сторож и должен считать неизвестным).

Запускает таймер пользователя pakar раз в минуту; пишет атомарно (временный файл рядом + замена), читает только свою базу контроллера.

  zakazy.py [--baza ПУТЬ] [--put ПУТЬ] [--sejchas ISO] [--proba]     # --proba: печатает, что записал бы, файл не трогает
"""
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kontroller as K  # noqa: E402

PUT = '/var/lib/remlab-zakazy/zakazy.json'
ZAKRYTA_LGOTA_MIN = 30


def sostavit(c, now):
    """{puls_ts, teg_job, zayavok}: открытые и недавно закрытые разрешённые заявки."""
    ot = (now - timedelta(minutes=ZAKRYTA_LGOTA_MIN)).isoformat()
    rows = c.execute('SELECT zadacha FROM zayavki WHERE razreshil_by=1 AND (zakryta_ts IS NULL OR zakryta_ts >= ?)', (ot,)).fetchall()
    teg = sorted({str(z) for (z,) in rows if z is not None and str(z).strip()})   # тег ресурса сравнивается буквально — без обрезки пробелов; пустые пропускаем
    return dict(puls_ts=now.isoformat(), teg_job=teg, zayavok=len(rows))


def zapisat(put, d):
    """Атомарно: рядом временный файл, потом замена; читатель (сторож) не увидит половину. Права 0644 — сторож другой пользователь."""
    papka = os.path.dirname(os.path.abspath(put))
    fd, tmp = tempfile.mkstemp(prefix='.zakazy-', dir=papka)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.chmod(tmp, 0o644)
        os.replace(tmp, put)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--baza', default=K.BAZA)
    ap.add_argument('--put', default=PUT)
    ap.add_argument('--sejchas')
    ap.add_argument('--proba', action='store_true')
    x = ap.parse_args(argv)
    now = datetime.fromisoformat(x.sejchas) if x.sejchas else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if os.path.exists(x.baza):                                  # базы нет — контроллер ещё ни одной заявки не принял: заказов нет, пульс есть; чужую базу не создаём
        c = K.otkryt(x.baza)
        try:
            d = sostavit(c, now)
        finally:
            c.close()
    elif os.path.exists(x.put + '.baza-byla'):                    # база БЫЛА и пропала (путь, сбой диска): свежий пульс с пустым списком гасил бы чужие заказы — файл не трогаем, пульс стареет, сторож скажет
        print('СТОП: база контроллера была и пропала — файл заказов не обновляю', file=sys.stderr)
        return 3
    else:
        d = dict(puls_ts=now.isoformat(), teg_job=[], zayavok=0)
    if x.proba:
        print(json.dumps(d, ensure_ascii=False))
        return 0
    zapisat(x.put, d)
    if os.path.exists(x.baza):
        open(x.put + '.baza-byla', 'a').close()
    print(f'заказов: {len(d["teg_job"])}, заявок: {d["zayavok"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
