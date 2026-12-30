"""Z153-n2: остаток кредита Azure (стартап, 5000 долл. до 17.09.2027) — расчёт раз в сутки из того, что уже читается, и строка в сводку направления.

Точный остаток из API получить нельзя (кредит на уровне биллинг-аккаунта, у приложения-сторожа прав на него нет — разбор a4 `T-20261228-z153/razbor.md`),
поэтому остаток — ОЦЕНКА: «записанный владельцем остаток − расход по дням после его даты» (`den_servis.json`, его раз в сутки обновляет `den_servis.py`).
Записи нет (ключей `kredit_ostatok`/`kredit_data` в файле порогов нет) — основа «5000 на 21.12» и честная пометка «допущение»: выдумывать точность нельзя.

Новых запросов к Azure НЕТ: читает два файла (таблицу расхода и пороги) и пишет один свой — `kredit.json` рядом с таблицей. Ключи не нужны и не печатаются.
Запуск: `python3 -I -B tools/azure/stupen/kredit_ostatok.py [--proba] [--stroka]` — после `den_servis.py` (в юните `remlab-den-servis.service` — строка
`ExecStartPost=` с этим файлом; ставит директор/ведущий направления). `--stroka` печатает только строку для сводки (то же лежит в `kredit.json`, поле `stroka`).
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

_ZDES = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_ZDES, '..', 'kontroller'))
import porogi as P  # noqa: E402  (kredit(p), kredit_konec(p) — без правок, как их читает бот)

KREDIT_VSEGO = 5000.0                  # стартап-кредит Microsoft (владелец; допущение, пока остаток не записан)
KREDIT_NACHALO = date(2026, 12, 21)    # старт кредита (как NACHALO в den_servis.py, TG 5929/5930)
KREDIT_KONEC = date(2027, 9, 17)       # конец кредита по слову владельца; ключ `kredit_konec` в порогах — главнее
OKNO_TEMPA = 7                         # темп расхода — среднее за последние 7 дней таблицы
ZAPIS_STARAYA_DNEJ = 14                # запись остатка старше — «давно не сверяли»
DANNYE_STARYE_DNEJ = 3                 # последний день таблицы старше — «расход не обновлялся»
POROGI = '/etc/remlab-guard.d/porogi.json'
STATE = os.path.expanduser('~/.local/state/remlab-stupen')


def _itogo_dnya(sluzhby: dict) -> float:
    return sum(v for v in (sluzhby or {}).values() if isinstance(v, (int, float)) and not isinstance(v, bool))


def raschet(tablica: dict, p: dict, segodnya: date) -> dict:
    """Чистая функция: таблица «день → {сервис: долл.}», пороги, сегодня → словарь с остатком, темпом и «хватит ли». Расход после даты основы включительно с ней НЕ считается
    (остаток «на дату» уже учитывает её), поэтому суммируются дни строго позже; для допущения — все дни с 21.12."""
    dni = {}
    for k, v in (tablica or {}).items():
        try:
            dni[date.fromisoformat(k)] = _itogo_dnya(v)
        except (TypeError, ValueError):
            continue
    k = P.kredit(p)
    if k:
        osnova, d0, istochnik = float(k[0]), k[1], 'zapisan'
    else:
        osnova, d0, istochnik = KREDIT_VSEGO, KREDIT_NACHALO - timedelta(days=1), 'dopushchenie'
    konec = P.kredit_konec(p)
    konec_istochnik = 'porogi' if konec else 'dopushchenie'
    konec = konec or KREDIT_KONEC
    r = {'osnova': osnova, 'osnova_data': d0.isoformat(), 'istochnik': istochnik, 'konec': konec.isoformat(), 'konec_istochnik': konec_istochnik,
         'segodnya': segodnya.isoformat(), 'ostatok': None, 'rashod_posle': None, 'poslednij_den': None, 'temp': None, 'hvatit_do': None,
         'hvatit': None, 'dnej_do_konca': (konec - segodnya).days, 'zapis_staraya': False, 'dannye_starye': False, 'net_dannyh': not dni}
    if istochnik == 'zapisan' and (segodnya - d0).days > ZAPIS_STARAYA_DNEJ:
        r['zapis_staraya'] = True
    if not dni:
        return r
    posl = max(dni)
    r['poslednij_den'] = posl.isoformat()
    r['dannye_starye'] = (segodnya - posl).days > DANNYE_STARYE_DNEJ
    rashod = sum(v for d, v in dni.items() if d0 < d)
    r['rashod_posle'] = round(rashod, 2)
    r['ostatok'] = round(osnova - rashod, 2)
    okno = [dni[d] for d in sorted(dni)[-OKNO_TEMPA:]]
    temp = sum(okno) / len(okno)
    r['temp'] = round(temp, 2)
    if temp > 0:
        r['hvatit_do'] = (posl + timedelta(days=int(max(r['ostatok'], 0) // temp))).isoformat()
        r['hvatit'] = date.fromisoformat(r['hvatit_do']) >= konec
    return r


def _d(x: float) -> str:
    return f'{x:,.0f}'.replace(',', ' ')


def _data(s: str) -> str:
    return date.fromisoformat(s).strftime('%d.%m.%Y')


def stroka(r: dict) -> str:
    """Одна строка для сводки направления (простыми словами; точной цифры не обещаем)."""
    if r.get('net_dannyh'):
        return 'Кредит Azure: остаток посчитать нельзя — таблицы расхода нет (проверьте remlab-den-servis).'
    ost = r['ostatok']
    s = f'Кредит Azure: ≈ {_d(ost)} долл. ' + (f'из {_d(r["osnova"])}' if r['istochnik'] == 'dopushchenie' else f'(записано {_d(r["osnova"])} на {_data(r["osnova_data"])}, минус расход после)')
    s += f' · до {_data(r["konec"])} ({r["dnej_do_konca"]} дн.)'
    s += f' · расход ≈ {_d(r["temp"])} долл./сут (среднее {OKNO_TEMPA} дн.)'
    if r['hvatit'] is None:
        s += ' — темп нулевой, хватит с запасом'
    elif r['hvatit']:
        s += f' — при таком темпе хватит до {_data(r["hvatit_do"])} ✅'
    else:
        s += f' — ❗ при таком темпе кончится {_data(r["hvatit_do"])}, раньше срока'
    if ost < 0:
        s += ' · ❗ по расчёту кредит уже ушёл — сверьте с порталом'
    if r['istochnik'] == 'dopushchenie':
        s += ' · оценка: допущение «5000 на 21.12», остаток владелец не записывал (кнопка «💳 Остаток кредита» в боте)'
    elif r['zapis_staraya']:
        s += f' · остаток записан {_data(r["osnova_data"])} — давно не сверяли с порталом'
    if r['konec_istochnik'] == 'dopushchenie':
        s += ' · срок 17.09.2027 — со слов владельца, в порогах не записан'
    if r['dannye_starye']:
        s += f' · ❗ расход в таблице только до {_data(r["poslednij_den"])} — таблица не обновлялась'
    return s + ' · счёт Azure отстаёт на 1–2 дня'


def zapisat(papka: str, r: dict) -> None:
    os.makedirs(papka, exist_ok=True)
    put = os.path.join(papka, 'kredit.json')
    tmp = put + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(dict(r, stroka=stroka(r), obnovleno=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')), f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, put)


def _porogi(put: str) -> dict:
    try:
        d = json.load(open(put, encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def main(argv=None, segodnya=None, pechat=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--state', default=STATE)
    ap.add_argument('--porogi', default=POROGI)
    ap.add_argument('--proba', action='store_true', help='посчитать и показать, файл не писать')
    ap.add_argument('--stroka', action='store_true', help='печатать только строку для сводки')
    a = ap.parse_args(argv)
    try:
        tablica = json.load(open(os.path.join(a.state, 'den_servis.json'), encoding='utf-8'))
        tablica = tablica if isinstance(tablica, dict) else {}
    except (OSError, ValueError):
        tablica = {}
    r = raschet(tablica, _porogi(a.porogi), segodnya or datetime.now(timezone.utc).date())
    if not a.proba:
        zapisat(a.state, r)
    pechat(stroka(r) if a.stroka else json.dumps(r, ensure_ascii=False, indent=1, sort_keys=True) + '\n' + stroka(r))
    return 3 if r['net_dannyh'] else 0


if __name__ == '__main__':
    sys.exit(main())
