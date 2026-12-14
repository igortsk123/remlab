"""Разовый перенос решения человека на пересчитанную модель (директор 14.12 06:16, совет 32). Читатель решений остаётся точным (sha файла или содержимого):
«почти та же» — не правило, а этот инструмент на один пересчёт цвета.

До пересчёта — архив `<папка>/<k>/<магазин_номер>/{glb_cvet.glb, glb.glb}` и опись `<папка>/opis.jsonl` ({k, nomer, sha_glb, papka}). После пересчёта:
    python -m tools.scout.konveyer.perenos_reshenij --arhiv <папка>            # только отчёт
    python -m tools.scout.konveyer.perenos_reshenij --arhiv <папка> --pisat    # и дописать строки в itogi конвейера
Переносим, только если ВСЁ: геометрия, UV, материалы и узлы — те же байты; картинок столько же и тех же размеров; в glb_cvet каждый пиксель и каждый канал
отличается не больше чем на 2 из 255; в glb.glb та же упаковка текстуры (формат, размер, таблицы сжатия). Остальные — на глаз человека, с причиной.
Новая строка: прежние `kto` и `itog`, новый `sha_glb`, `perenos_ot` — отменяется удалением строки."""
import argparse
import collections
import hashlib
import io
import json
import os
import struct

from PIL import Image, ImageChops, JpegImagePlugin

from . import reshenie_cheloveka as RC
from . import stranica_konvejerov as SK

POROG = 2                                   # из 255, по максимуму на пикселе и канале: среднее пропустило бы маленькое перекрашенное пятно


def razobrat(put: str) -> tuple[str, list[bytes]]:
    """→ (отпечаток всего, кроме картинок и блока `asset`; байты картинок по порядку)."""
    with open(put, 'rb') as f:
        b = f.read()
    n = int.from_bytes(b[12:16], 'little')
    j = json.loads(b[20:20 + n])
    dannye = b[20 + n + 8:]

    def kusok(v):
        v = (v.get('extensions') or {}).get('EXT_meshopt_compression') or v
        o = v.get('byteOffset', 0)
        return dannye[o:o + v['byteLength']]

    vidy = j.get('bufferViews') or []
    kartinki = [im.get('bufferView') for im in j.get('images') or []]
    bajty = [kusok(vidy[i]) if i is not None else b'' for i in kartinki]
    h = hashlib.sha256()
    for i, v in enumerate(vidy):
        if i not in kartinki:
            h.update(kusok(v))
    for i, v in enumerate(vidy):                                        # смещения и длины картинок меняются вместе с их сжатием — не признак меша
        v.pop('byteOffset', None)
        ((v.get('extensions') or {}).get('EXT_meshopt_compression') or {}).pop('byteOffset', None)
        if i in kartinki:
            v.pop('byteLength', None)
    for buf in j.get('buffers') or []:
        buf.pop('byteLength', None)
    j.pop('asset', None)
    h.update(json.dumps(j, sort_keys=True).encode())
    return h.hexdigest(), bajty


def upakovka(im) -> tuple:
    jpeg = im.format == 'JPEG'
    return im.format, im.size, im.mode, (im.quantization, JpegImagePlugin.get_sampling(im)) if jpeg else None


def sravnit(staraya: str, novaya: str) -> tuple[str, int]:
    """Папки товара до и после → ('' — та же модель, иначе почему на глаз; наибольшее отличие пикселя glb_cvet)."""
    delta = 0
    for imya in ('glb_cvet.glb', 'glb.glb'):
        a, b = os.path.join(staraya, imya), os.path.join(novaya, imya)
        if not (os.path.isfile(a) and os.path.isfile(b)):
            return f'нет {imya} {"в архиве" if not os.path.isfile(a) else "после пересчёта"}', delta
        (ma, ka), (mb, kb) = razobrat(a), razobrat(b)
        if ma != mb:
            return f'{imya}: геометрия, UV, материалы или узлы другие', delta
        if len(ka) != len(kb):
            return f'{imya}: картинок {len(ka)} → {len(kb)}', delta
        for x, y in zip(ka, kb):
            if x == y:
                continue
            try:
                ia, ib = Image.open(io.BytesIO(x)), Image.open(io.BytesIO(y))
                if ia.size != ib.size:
                    return f'{imya}: размер текстуры {ia.size} → {ib.size}', delta
                if imya == 'glb.glb':                                   # пиксели сжатой копии не мерка (пересжатие само даёт десяток уровней) — только вид упаковки
                    if ia.format not in ('JPEG', 'PNG') or upakovka(ia) != upakovka(ib):
                        return f'{imya}: упаковка текстуры другая', delta
                    continue
                if ia.mode.startswith(('I', 'F')) or ib.mode.startswith(('I', 'F')):
                    return f'{imya}: текстура {ia.mode} → {ib.mode} не сравнивается', delta
                raznica = ImageChops.difference(ia.convert('RGBA'), ib.convert('RGBA'))
            except (OSError, ValueError) as e:
                return f'{imya}: текстура не читается ({type(e).__name__})', delta
            delta = max(delta, max(kanal[1] for kanal in raznica.getextrema()))
            if delta > POROG:
                return f'{imya}: текстура отличается на {delta}/255', delta
    return '', delta


def odin(n: dict, z: dict, arhiv: str) -> tuple[str, str, dict | None]:
    """→ ('ne_pereschitan' | 'derzhitsya' | 'perenos' | 'glaz', пояснение, новая строка)."""
    k, nomer, staryj = z['k'], z['nomer'], z['sha_glb']
    novaya = z['papka']
    put = os.path.join(novaya, 'glb.glb')
    if not os.path.isfile(put):
        return 'glaz', 'после пересчёта нет glb.glb', None
    novyj = SK.K.sha_fayla(put)[:12]
    if novyj == staryj:
        return 'ne_pereschitan', 'файл тот же', None
    try:
        with open(os.path.join(novaya, 'pasport.json'), encoding='utf-8') as f:
            karta = json.load(f).get('soderzhimoe') or {}
    except (OSError, ValueError, AttributeError):
        karta = {}
    if any(s.get('sha_glb') for s in RC._stroki(n, k, nomer, SK.K.te_zhe(karta, {novyj}))):
        return 'derzhitsya', 'решение о новой модели уже находится', None
    prezhnie = list(RC._stroki(n, k, nomer, {staryj}))
    if not prezhnie:
        return 'glaz', 'строка решения по прежнему sha не найдена (сослана на путь файла — проверить глазом)', None
    prezhnyaya = prezhnie[-1]
    if SK.ITOG_SLOVOM.get(prezhnyaya['itog']) not in ('ok', 'brak'):
        return 'glaz', f'последняя строка — «{prezhnyaya["itog"]}», переносить нечего', None
    pochemu, delta = sravnit(os.path.join(arhiv, k, nomer.replace(':', '_')), novaya)
    if pochemu:
        return 'glaz', pochemu, None
    stroka = {a: v for a, v in prezhnyaya.items() if a != 'glb'}
    bylo = f'. Было: {prezhnyaya["pochemu"]}' if prezhnyaya.get('pochemu') else ''
    stroka.update(sha_glb=novyj, perenos_ot=staryj, pochemu=f'перенос: тот же меш, текстура ±{delta}/255{bylo}')
    return 'perenos', f'±{delta}/255', stroka


def kuda_pisat(n: dict, klyuch: str) -> str:
    """Первый обычный файл `itogi` конвейера (не маска)."""
    k = next(x for x in n['konvejery'] if x['klyuch'] == klyuch)
    return os.path.expanduser(next(s for s in k['itogi'] if isinstance(s, str) and '*' not in s))


def vypolnit(arhiv: str, nastrojka: str | None = None, pisat: bool = False) -> dict:
    n = RC._nastrojka(nastrojka)
    with open(os.path.join(arhiv, 'opis.jsonl'), encoding='utf-8') as f:
        opis = [json.loads(s) for s in f if s.strip()]
    itog = collections.defaultdict(list)
    for z in opis:
        chto, pochemu, stroka = odin(n, z, arhiv)
        itog[chto].append({'k': z['k'], 'nomer': z['nomer'], 'itog': z.get('itog'), 'pochemu': pochemu})
        if stroka and pisat:
            put = kuda_pisat(n, z['k'])
            with open(put, 'a+b') as f:                                 # последняя строка файла могла остаться без перевода строки
                if f.seek(0, os.SEEK_END):
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b'\n':
                        f.write(b'\n')
                f.write((json.dumps(stroka, ensure_ascii=False) + '\n').encode())
    return dict(itog)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--arhiv', required=True)
    ap.add_argument('--nastrojka', help='konvejery.json (по умолчанию пакета)')
    ap.add_argument('--pisat', action='store_true', help='дописать строки переноса в itogi')
    a = ap.parse_args(argv)
    itog = vypolnit(a.arhiv, a.nastrojka, a.pisat)
    imena = {'perenos': 'перенесено' if a.pisat else 'перенесётся', 'glaz': 'на глаз', 'derzhitsya': 'держится само', 'ne_pereschitan': 'не пересчитано'}
    print(' · '.join(f'{imya}: {len(itog.get(k, []))}' for k, imya in imena.items()))
    for z in itog.get('glaz', []):
        print(f'  на глаз {z["k"]} {z["nomer"]} (было «{z["itog"]}»): {z["pochemu"]}')


if __name__ == '__main__':
    main()
