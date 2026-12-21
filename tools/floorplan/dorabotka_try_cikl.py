#!/usr/bin/env python3
"""«Поправить рамкой» на /try — звено между циклом воркера и `dorabotka_try_worker.sdelat` (Z44 К5в). Выключено без `TRIAL_DORABOTKA=1`.

Родитель (`worker.Worker.process_oblast`, поток пула) НЕ зовёт модель и не собирает сам: модель и сборка — в дочернем процессе этого файла
(`opus_agent` держит состояние в модулях, а fork из потока пула небезопасен). Родитель: claim → `GET rebuild/<id>/oblast` (план показанной версии, история),
`…/base` (тур показанной версии) → `подготовить` → дочерний `delat <папка>` → итог → журнал `POST rebuild/<id>/zhurnal` → `POST rebuild/publish` | `rebuild/fail`.
Журнал уходит и принятой, и сбойной правки, и ВСЕГДА до публикации (иначе сервер ответит 409 `zhurnal_missing`).

Папка правки: `vhod.json` (в дочерний), `itog.json` (из дочернего), `zadanie/dorabotka/<NN>` (журнал К3), `model/` (вызов модели), `wd/` (копия рабочей папки листа с новым планом).
Основа сборки — рабочая папка исходного задания `<base>/<job>/a*` на ЭТОЙ машине; нет её (папки чистятся по сроку, другая машина) — правка закрывается кодом `sbor` до модели."""
import base64
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent / 'scout')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import dorabotka_try_worker as W  # noqa: E402

VHOD, ITOG = 'vhod.json', 'itog.json'
ZHURNAL_DIR = 'zadanie'
CHILD_CMD = [sys.executable, '-B', '-u', str(HERE / 'dorabotka_try_cikl.py'), 'delat']


def srok_dochernego_s(R):
    """Две попытки модели + сборка + запас: больше — дочерний процесс снимается, правка закрывается кодом `timeout`."""
    return 2 * int(R['srok_popytki_s']) + int(R['srok_sborki_s']) + 300


def najti_osnovu(base, jid):
    """Рабочая папка исходного задания на этой машине: самая свежая `<base>/<job>/a*` с листом, результатом и одной папкой ответа. Нет — None."""
    kandidaty = sorted((p for p in (Path(base) / jid).glob('a*') if (p / 'result.json').is_file() and (p / 'sheet.png').is_file()
                        and len(list(p.glob('etazhi/run/try-*/opus'))) == 1), key=lambda p: p.stat().st_mtime, reverse=True)
    return kandidaty[0] if kandidaty else None


def podgotovit(wd, jid, nomer, oblasti, oblast_in, bundle_baza, wd_baza):
    """Вход дочернего процесса → `<wd>/vhod.json`."""
    z = {'nomer': nomer, 'oblasti': oblasti, 'request_id': oblast_in.get('requestId')}
    # правки человека к заданию (комнаты и проёмы) едут с `GET rebuild/<id>/oblast`; старый сервер их не отдаёт — тогда пусто, как раньше
    (Path(wd) / VHOD).write_text(json.dumps({
        'z': z, 'job_id': jid, 'plan_baza': oblast_in['plan'], 'istoriya': oblast_in.get('istoriya') or [], 'bundle_baza': bundle_baza,
        'edits': _spisok(oblast_in.get('edits')), 'opening_edits': _spisok(oblast_in.get('openingEdits')),
        'wd_baza': str(wd_baza) if wd_baza else None}, ensure_ascii=False), encoding='utf-8')


def _spisok(x):
    return [e for e in x if isinstance(e, dict)] if isinstance(x, list) else []


def nalozhit_pravki(vh, otchet=None):
    """Функция «результат → результат с правками человека» или None (правок нет). Те же правила, что у перевыпуска (`reissue.one`): комнаты (`room_edits.apply`),
    потом проёмы (`opening_edits.apply`); правка человека сильнее прочитанного. На копии: сохранённый результат задания остаётся без правок (они лежат в таблицах
    и накладываются при каждой сборке). `otchet` (dict) — счётчик «правок / приложено» для итога."""
    ed, op = _spisok(vh.get('edits')), _spisok(vh.get('opening_edits'))
    if not ed and not op:
        return None

    def f(result):
        import opening_edits
        import room_edits
        n = [0, 0]
        if ed:
            result, done = room_edits.apply(result, ed)
            n[0] = len(done)
        if op:
            result, done = opening_edits.apply(result, op)
            n[1] = len(done)
        if otchet is not None:
            otchet.update(komnat=len(ed), komnat_prilozheno=n[0], proyomov=len(op), proyomov_prilozheno=n[1])
        return result
    return f


def kod_sbya(prichina, kod):
    """Отказ воркера правки → код сбоя сайта (`contracts/trial-dorabotka-worker.ts:OBLAST_FAIL_CODES`)."""
    p = prichina or ''
    if p.startswith('журнал правки'):
        return 'zhurnal'
    if kod == 'sbor':
        return 'sbor'
    return 'otkaz_vne' if p == W.PRICHINA_VNE else 'model'


def zhurnal_fajly(wd, nomer):
    """Журнал правки К3 (`<wd>/zadanie/dorabotka/<NN>`) → {имя: base64} для `POST rebuild/<id>/zhurnal`; нет записи — None."""
    papka = Path(wd) / ZHURNAL_DIR / W.Z.PAPKA / W.Z.nomer_papki(nomer)
    if not (papka / W.Z.SOSTAV).is_file():
        return None
    return {p.name: base64.b64encode(p.read_bytes()).decode('ascii') for p in sorted(papka.iterdir()) if p.is_file()}


# ── дочерний процесс ─────────────────────────────────────────────────────────────────────────────────────

def _sborka_result(R, vh, wd, raw):
    import dorabotka_worker as DW

    def sborka(plan):
        if not vh.get('wd_baza'):
            raise W.Otkaz('нет рабочей папки исходного листа на этой машине — результат из плана не собрать', 'sbor')
        wd_new = DW.kopiya_s_planom(Path(vh['wd_baza']), Path(wd) / 'wd', plan, raw['otvet'])
        try:
            return DW.sobrat(wd_new, int(R['srok_sborki_s']))
        except DW.Otkaz as e:
            raise W.Otkaz('сборка результата не удалась: %s' % e, 'sbor')
    return sborka


def vypolnit(wd, podmena=None):
    """Одна правка в дочернем процессе → dict итога. `podmena` (тесты): подмены `chitat`, `sborka_result`, `komnaty_novye`, `sborka_tur`."""
    wd = Path(wd)
    vh = json.loads((wd / VHOD).read_text(encoding='utf-8'))
    R = W.pravila()
    (wd / ZHURNAL_DIR).mkdir(exist_ok=True)
    raw = {'otvet': ''}
    foto = None
    if vh.get('wd_baza') and (Path(vh['wd_baza']) / 'sheet.png').is_file():
        foto = (Path(vh['wd_baza']) / 'sheet.png').read_bytes()
    sreda = {'plan_baza': vh['plan_baza'], 'foto': foto, 'bundle_baza': vh.get('bundle_baza'), 'istoriya': vh.get('istoriya') or [], 'lyudi': {},
             'papka_zadaniya': str(wd / ZHURNAL_DIR), 'vdir': wd / 'model', 'job_id': vh['job_id']}
    pm = dict(podmena or {})
    chitat = pm.pop('chitat', None) or (lambda vdir, zp, im, dp: W.sprosit_opus(vdir, zp, im, dp, R))

    def chitat_i_zapomnit(vdir, zp, im, dp):
        raw['otvet'] = chitat(vdir, zp, im, dp)
        return raw['otvet']
    sreda['sborka_result'] = pm.pop('sborka_result', None) or _sborka_result(R, vh, wd, raw)
    pravki = {}
    sreda['nalozhit_pravki'] = nalozhit_pravki(vh, pravki)
    try:
        if foto is None:
            raise W.Otkaz('нет листа исходного задания на этой машине', 'sbor')
        got = W.sdelat(vh['z'], R, sreda, chitat=chitat_i_zapomnit, sborka_result=sreda['sborka_result'], **pm)
        if not got.get('tur'):
            raise W.Otkaz('тур версии не собран: нет данных тура показанной версии', 'sbor')
        return {'itog': 'ok', 'plan': got['plan'], 'result': got['result'], 'tur': got['tur'], 'zametki': got['zametki'], 'sek': got['sek'],
                'pravki': pravki}
    except W.Pozzhe as e:
        return {'itog': 'pozzhe', 'prichina': str(e)}
    except W.Otkaz as e:
        return {'itog': 'otkaz', 'prichina': e.prichina, 'kod': e.kod}


def main(argv):
    if len(argv) != 2 or argv[0] != 'delat':
        print('usage: dorabotka_try_cikl.py delat <папка правки>', file=sys.stderr)
        return 2
    wd = Path(argv[1])
    try:
        itog = vypolnit(wd)
    except BaseException as e:  # noqa: BLE001 — сбой кода: итог «сборка», подробности — в журнале процесса
        import traceback
        traceback.print_exc()
        itog = {'itog': 'otkaz', 'prichina': 'сбой кода правки: %s: %s' % (type(e).__name__, str(e)[:300]), 'kod': 'sbor'}
    tmp = wd / (ITOG + '.part')
    tmp.write_text(json.dumps(itog, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, wd / ITOG)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
