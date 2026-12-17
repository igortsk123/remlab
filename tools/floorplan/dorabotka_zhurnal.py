"""Журнал правки «Поправить рамкой» на /try — КАЖДАЯ правка целиком (Z44 К3, план v3 § 12; владелец TG 6416: «каждую логировать целиком, для разбора»).

Одна запись = один запрос (и принятый, и сбойный): папка `<папка задания>/dorabotka/<NN>/` на ТОМЕ задания (рядом с листом и планом, `<TRIAL_DIR>/<id>/`), вне git.
Трассировка ADR-0013 хранит только ссылку на эту папку, содержимое не дублирует. Без сети и моделей: чистая запись файлов.

  zapisat(papka_zadaniya, nomer, chasti) -> Path           — 8 частей (имена в CHASTI), записывается целиком или не записывается совсем;
  prochitat(papka_zadaniya, nomer) -> dict                 — прочесть запись назад и сверить с SOSTAV.json (разбор, тесты, К5).

Части (ключи `chasti`, все 8 обязательны, лишних нет):
  foto_lista    bytes — исходное фото листа, файл как есть;
  vektor_do     JSON-значение — весь план до правки;
  ramki         JSON-значение — рамки: метры и пиксели, этаж, номера;
  kommentarij   str | None — как ввёл человек; пустой или из пробелов → файл «пусто» и `kommentarij_pust: true` в SOSTAV.json;
  prompt        str | {'tekst': str, 'kartinka': bytes|None} — промпт ЦЕЛИКОМ, как ушёл модели (версию и md5 пишет в мету вызывающий), и картинка с рамкой, если была;
  otvet_modeli  str | bytes — сырой ответ модели без обработки;
  vektor_posle  {'plan': JSON, 'otchet': JSON} — план, слитый кодом (ровно то, что станет версией), и отчёт слияния;
  meta          JSON-объект — время, длительность, модель/окно, версия промпта и md5, id запроса, версии до/после, № правки из 2, итог.

Гарантии: ничего не обрезается и не сжимается; запись атомарная (временная папка рядом → fsync → сверка sha256 → переименование); сбой записи — исключение
`ZhurnalOshibka` (правка тогда НЕ выполняется — это условие владельца), временная папка убирается; существующую папку номера не перезаписываем (`ZhurnalUzheEst`)."""
import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path

PAPKA = 'dorabotka'
POPUSTO = 'пусто'                       # что лежит в файле комментария, когда человек его не ввёл
SOSTAV = 'SOSTAV.json'                  # имена, размеры и sha256 всех файлов записи (проверка целости)
CHASTI = ('foto_lista', 'vektor_do', 'ramki', 'kommentarij', 'prompt', 'otvet_modeli', 'vektor_posle', 'meta')
NOMER_MAX = 9999                        # NN — две цифры и больше: сбойные запросы тоже пишутся


class ZhurnalOshibka(Exception):
    """Запись журнала не удалась или части не годятся. Вызывающий НЕ выполняет правку."""


class ZhurnalUzheEst(ZhurnalOshibka, FileExistsError):
    """Папка этого номера уже есть: прежнюю запись не трогаем."""


def _json(obj, chto):
    try:
        return (json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False) + '\n').encode('utf-8')
    except (TypeError, ValueError) as e:
        raise ZhurnalOshibka('%s: не записывается как JSON (%s)' % (chto, e)) from e


def _bajty(x, chto):
    if isinstance(x, (bytes, bytearray)):
        return bytes(x)
    if isinstance(x, str):
        return x.encode('utf-8')
    raise ZhurnalOshibka('%s: нужны str или bytes, получено %s' % (chto, type(x).__name__))


def _rasshirenie(b):
    if b[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if b[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if b[:4] == b'RIFF' and b[8:12] == b'WEBP':
        return 'webp'
    return 'bin'


def nomer_papki(nomer):
    if isinstance(nomer, bool) or not isinstance(nomer, int) or not 1 <= nomer <= NOMER_MAX:
        raise ZhurnalOshibka('номер правки — целое от 1 до %d, получено %r' % (NOMER_MAX, nomer))
    return '%02d' % nomer


def sobrat(chasti):
    """Проверить 8 частей и разложить по файлам: ({имя файла: bytes}, признак пустого комментария). Диск не трогает."""
    if not isinstance(chasti, dict):
        raise ZhurnalOshibka('части — словарь из 8 ключей, получено %s' % type(chasti).__name__)
    net, lishnie = [k for k in CHASTI if k not in chasti], [k for k in chasti if k not in CHASTI]
    if net or lishnie:
        raise ZhurnalOshibka('части журнала: нет %s, лишние %s' % (net or '—', lishnie or '—'))
    f = {}
    foto = chasti['foto_lista']
    if not isinstance(foto, (bytes, bytearray)) or not foto:
        raise ZhurnalOshibka('foto_lista: нужны непустые bytes — фото листа как есть')
    f['01-foto-lista.' + _rasshirenie(bytes(foto))] = bytes(foto)
    f['02-vektor-do.json'] = _json(chasti['vektor_do'], 'vektor_do')
    f['03-ramki.json'] = _json(chasti['ramki'], 'ramki')
    kom = chasti['kommentarij']
    if kom is not None and not isinstance(kom, str):
        raise ZhurnalOshibka('kommentarij: нужна str или None')
    pust = kom is None or not kom.strip()
    f['04-kommentarij.txt'] = (POPUSTO if pust else kom).encode('utf-8')
    pr = chasti['prompt']
    if isinstance(pr, str):
        pr = {'tekst': pr, 'kartinka': None}
    if not isinstance(pr, dict) or set(pr) - {'tekst', 'kartinka'} or not isinstance(pr.get('tekst'), str) or not pr['tekst']:
        raise ZhurnalOshibka("prompt: нужен непустой текст — str или {'tekst': str, 'kartinka': bytes|None}")
    f['05-prompt.txt'] = pr['tekst'].encode('utf-8')
    if pr.get('kartinka') is not None:
        if not isinstance(pr['kartinka'], (bytes, bytearray)) or not pr['kartinka']:
            raise ZhurnalOshibka('prompt.kartinka: нужны непустые bytes или None')
        f['05-prompt-kartinka.' + _rasshirenie(bytes(pr['kartinka']))] = bytes(pr['kartinka'])
    f['06-otvet-modeli.txt'] = _bajty(chasti['otvet_modeli'], 'otvet_modeli')
    po = chasti['vektor_posle']
    if not isinstance(po, dict) or set(po) != {'plan', 'otchet'}:
        raise ZhurnalOshibka("vektor_posle: нужен словарь {'plan': …, 'otchet': …} — слитый план и отчёт слияния")
    f['07-vektor-posle.json'] = _json(po['plan'], 'vektor_posle.plan')
    f['07-otchet-sliyaniya.json'] = _json(po['otchet'], 'vektor_posle.otchet')
    if not isinstance(chasti['meta'], dict):
        raise ZhurnalOshibka('meta: нужен JSON-объект')
    f['08-meta.json'] = _json(chasti['meta'], 'meta')
    return f, pust


def _sostav(nomer, fajly, pust):
    return _json({'nomer': nomer, 'kommentarij_pust': pust,
                  'fajly': {n: {'bajt': len(b), 'sha256': hashlib.sha256(b).hexdigest()} for n, b in sorted(fajly.items())}}, 'SOSTAV')


def zapisat(papka_zadaniya, nomer, chasti):
    """Записать правку целиком → путь папки `<папка задания>/dorabotka/<NN>`. Любой сбой — ZhurnalOshibka; на диске остаётся либо вся запись, либо ничего."""
    nn = nomer_papki(nomer)
    fajly, pust = sobrat(chasti)                                   # всё проверено и разложено в памяти ДО первого байта на диске
    fajly[SOSTAV] = _sostav(nomer, fajly, pust)
    zad = Path(papka_zadaniya)
    if not zad.is_dir():
        raise ZhurnalOshibka('папка задания недоступна: %s' % zad)
    koren = zad / PAPKA
    final = koren / nn
    tmp = koren / ('.%s.%s.tmp' % (nn, uuid.uuid4().hex[:12]))
    sozdali = False
    try:
        koren.mkdir(exist_ok=True)
        if final.exists() or final.is_symlink():
            raise ZhurnalUzheEst('папка правки %s уже есть — прежнюю запись не перезаписываем' % final)
        tmp.mkdir()
        sozdali = True
        for imya, b in fajly.items():
            with open(tmp / imya, 'xb') as fh:
                fh.write(b)
                fh.flush()
                os.fsync(fh.fileno())
        for imya, b in fajly.items():                              # прочли назад: на диске ровно то, что отдали
            if hashlib.sha256((tmp / imya).read_bytes()).hexdigest() != hashlib.sha256(b).hexdigest():
                raise ZhurnalOshibka('%s: после записи содержимое не совпало' % imya)
        _fsync_dir(tmp)
        os.rename(tmp, final)                                      # атомарно: запись появляется целиком
        sozdali = False
        _fsync_dir(koren)
    except ZhurnalOshibka:
        _ubrat(tmp, sozdali)
        raise
    except OSError as e:
        _ubrat(tmp, sozdali)
        raise ZhurnalOshibka('журнал правки %s не записан: %s' % (final, e)) from e
    return final


def _fsync_dir(p):
    fd = os.open(p, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _ubrat(tmp, sozdali):
    if sozdali:
        shutil.rmtree(tmp, ignore_errors=True)                     # только свою временную папку этой записи


def prochitat(papka_zadaniya, nomer):
    """Прочесть запись назад: {'papka', 'sostav', 'fajly': {имя: bytes}}; файла нет или sha256 не тот — ZhurnalOshibka."""
    p = Path(papka_zadaniya) / PAPKA / nomer_papki(nomer)
    try:
        sostav = json.loads((p / SOSTAV).read_bytes())
        fajly = {n: (p / n).read_bytes() for n in sostav['fajly']}
    except (OSError, ValueError, KeyError) as e:
        raise ZhurnalOshibka('запись %s не читается: %s' % (p, e)) from e
    for n, b in fajly.items():
        if hashlib.sha256(b).hexdigest() != sostav['fajly'][n]['sha256'] or len(b) != sostav['fajly'][n]['bajt']:
            raise ZhurnalOshibka('запись %s: файл %s изменён после записи' % (p, n))
    return {'papka': p, 'sostav': sostav, 'fajly': fajly}
