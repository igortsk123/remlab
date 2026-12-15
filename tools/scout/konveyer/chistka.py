"""Чистка промежуточных сеток товара после листа — общее правило конвейеров (директор 12.12, T-20261212-12). Что убирать — `rules/konveyer-hranenie.json`.

Убираются только выходы БЕСПЛАТНЫХ шагов (`mashina: false`, 0 долл.) из списка `ubirat`, и только когда лист товара построен, ни один шаг не «не проверен»
и каждый шаг, читающий этот файл (`vhod`), прошёл (`potrebiteli_proshli`).
Платное (`glb_syroy`, краска на машине), итог (`glb`, `glb_tel`), лист и вырезка остаются. Удаляется только файл внутри папки товара в папке прогона, не ссылка,
с тем же sha, что в паспорте. В записи шага паспорта — `ubrano: [имена]`: отсутствие такого файла не повод пересчитывать. Понадобился как вход (сменился
следующий шаг) — файл делается заново тем же бесплатным шагом (`vernut`). Выключить на прогон: dop `chistka: false`."""
import json
import os

from . import kontrakt as K

PRAVILA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'konveyer-hranenie.json')


def pravila(put: str = PRAVILA) -> dict:
    with open(put, encoding='utf-8') as f:
        return json.load(f)


def _vnutri(put: str, papka: str) -> bool:
    return put.startswith(papka + os.sep)


def mozhno(pas, cfg: dict, P: dict) -> bool:
    """Лист построен (все `posle_shagov` есть в конвейере, прошли, их файлы на месте) и «не проверено» нет — повтору входы не понадобятся."""
    zapisi = {z['imya']: z for z in pas.d['shagi']}
    if any(z['status'] == 'ne_provereno' for z in zapisi.values()):
        return False
    return all(i in cfg['poryadok'] and zapisi.get(i, {}).get('status') == 'proshla' and pas.vyhod_na_meste(i) for i in P['posle_shagov'])


def potrebiteli(cfg: dict, imya: str) -> list:
    """Шаги порядка, у которых файл `imya` — в `vhod` (shagi.json)."""
    return [s for s in cfg['poryadok'] if imya in ((cfg['shagi'].get(s) or {}).get('vhod') or [])]


def potrebiteli_proshli(zapisi: dict, cfg: dict, imya: str) -> bool:
    """Файл можно убрать, только когда каждый шаг, который его читает, прошёл (otvet-69 п.4: брак цвета без файла шёл дальше с предыдущим, чистка убирала `glb_forma`,
    а переделке цвета входа не было — «нет входа glb_forma»). «Ждёт ресурса», «не проверен», брак и «не запускался» — файл остаётся."""
    return all((zapisi.get(s) or {}).get('status') == 'proshla' for s in potrebiteli(cfg, imya))


def ubrat(pas, papka_progona: str, cfg: dict, P: dict | None = None) -> int:
    """→ освобождено байт."""
    P = P or pravila()
    if not mozhno(pas, cfg, P):
        return 0
    zapisi = {z['imya']: z for z in pas.d['shagi']}
    tovar = os.path.realpath(pas.papka)
    if not _vnutri(tovar, os.path.realpath(papka_progona)):
        return 0
    po_fajlu: dict = {}                                                      # настоящий путь → кто на него ссылается
    for z in pas.d['shagi']:
        sh = cfg['shagi'].get(z['imya'])
        besplatno = sh is not None and not sh.get('mashina') and not z.get('dollary')
        for imya, (put, sha) in (z.get('vyhod') or {}).items():
            p = pas.abs_put(put)
            po_fajlu.setdefault(os.path.realpath(p), []).append((z, imya, sha, p, besplatno and imya in P['ubirat'] and potrebiteli_proshli(zapisi, cfg, imya)))
    udalit = []
    for real, ssylki in po_fajlu.items():
        _z, _imya, sha, p, _m = ssylki[0]
        if not all(x[4] for x in ssylki):                                    # тот же файл нужен под другим именем или сделан платным шагом
            continue
        if os.path.islink(p) or not _vnutri(real, tovar) or not os.path.isfile(p) or K.sha_fayla(p) != sha:
            continue
        for z, imya, *_ in ssylki:
            if imya not in z.setdefault('ubrano', []):
                z['ubrano'].append(imya)
        udalit.append(p)
    if not udalit:
        return 0
    pas.zapisat()                                                            # сперва метка, потом удаление
    if pas.konflikt:                                                         # паспорт чужой — его файлы не удаляем
        return 0
    osvobozhdeno = 0
    for p in udalit:
        osvobozhdeno += os.path.getsize(p)
        os.unlink(p)
    return osvobozhdeno


def vernut(pas, puti: list, zapustit, log=print, glubina: int = 0) -> str:
    """Сделать заново убранные файлы `puti`. `zapustit(шаг, vernut_vhody)` — вызвать бесплатный шаг (сперва вернув его убранные входы). '' — файлы на месте."""
    for p in puti:
        if os.path.isfile(p):
            continue
        ssylki = [(z, imya) for z in pas.d['shagi'] for imya, (put, _s) in (z.get('vyhod') or {}).items() if pas.abs_put(put) == p and imya in z.get('ubrano', [])]
        if not ssylki or glubina > len(pas.d['shagi']):
            return f'нет входа {os.path.basename(p)}'
        z, imya = ssylki[0]
        rez = zapustit(z['imya'], lambda dalshe: vernut(pas, dalshe, zapustit, log, glubina + 1))
        sdelal = (rez.vyhod or {}).get(imya)
        if not sdelal or os.path.abspath(sdelal) != p or not os.path.isfile(p):
            return f'шаг {z["imya"]} не сделал убранный файл заново: {str(rez.prichina)[:160]}'
        sha = K.sha_fayla(p)
        if sha != z['vyhod'][imya][1]:
            log(f'   {pas.d.get("nomer", "")}: {imya} сделан заново, байты другие (вход и шаг те же)')
        for zz, ii in ssylki:
            zz['vyhod'][ii][1] = sha
            zz['ubrano'].remove(ii)
        pas.zapisat()
    return ''
