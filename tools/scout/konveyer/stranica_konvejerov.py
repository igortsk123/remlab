"""Одна страница на все конвейеры (владелец TG 5250): вкладка на конвейер, по каждому товару — фото | крутящаяся исходная 3D-модель | годен / брак и почему. Все модели, и брак.

    python3 -m tools.scout.konveyer.stranica_konvejerov --vyhod <папка> [--bez-szhatiya] [--publikovat] [--sledit МИН --chasov Ч]

ПРАВИЛО ПОКАЗА (владелец TG 5266/5268 — он перепроверяет наши браки): бракованная модель крутится с причиной, пока новую модель того же товара не одобрит человек;
пока одобрения нет — видны обе (прежний брак и новая «на проверке»); одобрили новую — прежние убираются. Одобрение = строка `itogi` с "itog": "годен" и "kto": "директор"
или "владелец"; проверки программы одобрением не считаются. Показанное однажды страница помнит (`<vyhod>/versii.json`), даже если прогон затёр файл переделкой.

Откуда берётся — `konvejery.json` рядом (пути можно с ~ и *):
  progony — папки прогонов с паспортами `<товар>/pasport.json`: итог и причина из паспорта, тот же разбор, что на странице 75;
  modeli  — маски файлов .glb (ответы нейросети, пробные запуски): номер товара берётся из имени файла или папки («112923_1058…»);
  itogi   — файлы .jsonl: {"nomer": "112923:…", "itog": "годен|брак|не проверен", "pochemu": "простыми словами", "glb": путь, "foto": путь, "kto": "директор"};
            строка с "kto": "директор|владелец" — решение человека, главнее всего; без "kto" — запись программы конвейера (берётся, только если у модели нет паспорта; технический текст переводится в простые слова);
            с "glb" — про эту модель, без — про самую новую из уже бывших на странице (и на следующие не переезжает);
            "k": "k3" — конвейер строки; обязательно, когда один файл записан у нескольких конвейеров (без "k" такая строка не берётся);
            "etap" — модели не переделки, а этапы одного конвейера (P-065): подпись этапа вместо «Прежняя/Новая», значок товара — по последнему этапу;
            все поля, кроме nomer, необязательны;
  записи itogi вида {"fajly": маска, "glb_iz": список.jsonl}: решения без "glb" — про модели из этого списка (человек смотрел именно их).
  pereschet — .jsonl пересчёта формы новой проверкой (те же поля; "itog": годна|брак|на глаз): главнее старой проверки из паспорта, решение человека главнее обоих.
Источники только читаются. 0 денег, нейросеть не вызывается. Сжатие тяжёлых моделей — под `tools/ops/heavy-slot.sh`: разовый запуск оборачивайте сами,
`--sledit` берёт слот на каждую сборку (и только когда источники изменились).
"""
import argparse
import contextlib
import fcntl
import glob
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from . import kodom as KD
from . import kontrakt as K
from . import zapas as ZP
from . import dorogi as DG
from . import povtor as PV
from . import schet as SCH
from . import status_braka as SB
from . import stranica as S
from . import foto_mcp as FM
from . import krivo as KR
import numpy as np

from . import na_polu as NP
from . import postanovka as PO
from . import postavit as PS

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SLOT = ['bash', 'tools/ops/heavy-slot.sh', 'konvejery-stranica', '--min-gb', '2', '--cores', '3', '--timeout', '3600', '--', 'nice']
MOLODOJ = 60                                                                        # моложе, сек, — файл модели мог не дописаться
NASTROJKA = os.path.join(HERE, 'konvejery.json')
NOMER = re.compile(r'(?<!\d)(\d{4,6})_(\d{10,25})(?!\d)')
VIDY = ('ok', 'zhdet_dir', 'proverka', 'brak', '?', 'net')
SLOVA = {'ok': 'ГОДЕН', 'zhdet_dir': 'ЖДЁТ ГЛАЗА ДИРЕКТОРА', 'proverka': 'НА ПРОВЕРКЕ', 'brak': 'БРАК', '?': 'НА ПРОВЕРКЕ', 'net': 'НЕТ МОДЕЛИ'}
ITOG_SLOVOM = {'годен': 'ok', 'годна': 'ok', 'брак': 'brak', 'на проверке': 'proverka'}
PEREPROVERKA = 'брак — перепроверяем новым правилом'                                # подпись брака, который директор не назвал настоящим (конвейер: `brak_podpis`)
ODOBRYAYUT = ('директор', 'владелец')
NE_RESHENIE = (None, '', 'не проверен')   # строка человека с таким `itog` — заметка, не решение: вид и причину не перекрывает (директор 13.12)
ZAMETKA_CHYA = {'директор': 'директора', 'владелец': 'владельца'}
FORMA_NE_PROVERENA = 'Форма ещё не проверена — цвет пересчитается после неё.'
FORMA_ZHDET_GLAZA = 'Форма ждёт глаза; цвет мерили по ней же.'                      # файл формы уже стоит: решение глаза его не меняет и цвет не пересчитает
NE_PROVERENA = 'Ещё не проверена.'
PEREDELYVALI = 'Переделывали: эта модель не прошла проверки.'
PREZHNYAYA = 'Решение было по прежней модели → на проверке.'
NET_POSTANOVKI = 'Без размера и поворота.'
NE_POSTAVLEN = 'Не поставлен: «годен» по непоставленной модели не засчитан — поставить и посмотреть снова.'
GODEN_PO_SYROJ = '«Годен» был по непоставленной модели — не засчитан, посмотреть поставленную.'
ZAPOMINAT = ('kogda', 'vid', 'pochemu', 'proverka', 'gruppa', 'odobrena', 'fajl', 'gotovaya_fajl', 'sha_gotovoj', 'sha_pokaza', 'etap', 'klyuch_post', 'naklon', 'povorot', 'naklon_do', 'yaw', 'opora', 'pravilo', 'zapas', 'postavlena', 'komnata', 'dozalivka', 'resheno', 'krivo_klyuch', 'krivo_zamer')


def razvernut(maski: list[str] | None) -> list[str]:
    return sorted({p for m in maski or [] for p in glob.glob(os.path.expanduser(m), recursive=True)})


def nomer_iz_puti(put: str) -> str | None:
    m = NOMER.findall(put)
    return f'{m[-1][0]}:{m[-1][1]}' if m else None


def est_model(put: str) -> bool:
    return bool(put) and os.path.isfile(put) and os.path.getsize(put) > 5000


def chitat_stroki(fajly: list[str]) -> list[dict]:
    out = []
    for put in fajly:
        with open(put, encoding='utf-8') as f:
            for s in f:
                try:
                    z = json.loads(s)
                except ValueError:
                    continue
                if isinstance(z, dict) and z.get('nomer'):
                    out.append(z)
    return out


class Otpechatki:
    """sha файла модели с памятью по (путь, время, размер): модели по 40 МБ не перечитываются при каждой сборке."""

    def __init__(self, byli: dict):
        self.byli, self.novye = byli, {}

    def __call__(self, put: str) -> str:
        st = os.stat(put)
        k = f'{put}|{st.st_mtime_ns}|{st.st_size}'
        self.novye[k] = self.byli.get(k) or K.sha_fayla(put)[:12]
        return self.novye[k]


def propal(chto: str, kto: str, e: FileNotFoundError) -> None:
    """Прогон переписывает папку товара, пока страница собирается (13.12, сторож упал на glb_forma.glb): пропускаем одно, сборка идёт дальше."""
    print(f'файл пропал посреди сборки, {chto} пропущено: {kto} — {type(e).__name__}: {e}', flush=True)


def pustoj_tovar() -> dict:
    return {'foto': None, 'pochemu': '', 'versii': {}, 'popytki': []}


def versiya(t: dict, put: str, sha: str) -> dict:
    """Версия модели товара по содержимому файла: копия того же файла — та же версия, время — первое появление."""
    kogda = os.path.getmtime(put)
    v = t['versii'].get(sha) or next((x for x in t['versii'].values() if x.get('sha_gotovoj') == sha), None)   # упакованная копия — та же модель
    if v is None:
        v = t['versii'][sha] = {'sha': sha, 'src': put, 'kogda': kogda, 'vid': '?', 'pochemu': NE_PROVERENA, 'proverka': '', 'gruppa': '', 'odobrena': False,
                                'gotovaya': '', 'iz_pasporta': False}
    v['kogda'] = min(v['kogda'], kogda)
    v['src'] = v['src'] or put
    return v


def po_poryadku(t: dict) -> list[dict]:
    return sorted(t['versii'].values(), key=lambda v: (v['kogda'], v['sha']))


BEZ_MASHIN = 'Не дошёл: машин не было'   # не брак и не «на проверке»: в счёте отдельной строкой с ❗ (otvet-29 п.3)


def ne_doshel_slovami(pr: str) -> str:
    """«не дошёл: покраска — drajver_…; модель без краски» → «Не дошёл: покраска — запуск сорвался.»; причины без простого слова — как есть, без путей."""
    ostalnoe = pr.removeprefix('не дошёл:').split('; модель без краски')[0].strip()
    if 'машин не было' in ostalnoe:
        return f'{BEZ_MASHIN}. Вернуть: k3_zhdat_snova в dop.json пачки.'
    slovo = S.nadpis_generacii(ostalnoe)
    if slovo == 'причина не записана':
        return f'Не дошёл: {S.chistaya(ostalnoe, 160)}.'
    etap, est_etap, _ = ostalnoe.partition(' — ')
    return f'Не дошёл: {etap} — {slovo}.' if est_etap else f'Не дошёл: {slovo}.'


def zhdet_glaza(z: dict) -> bool:
    """Шаг не зачтён, но брака нет и файл готов — решает человек."""
    return K.na_proverke(z) or bool(K.ne_izmereno(z)) or str(z.get('prichina') or '').startswith('глазом:')


KOVER_BEZ_RAZMERA = 'Ковёр — плоскостью с фото; нет размера в MCP.'   # не «не дошёл»: ковры в 3D не делаем, не хватает только размера (директор 14.12)


def kover_zhdet_razmera(nomer: str, spisok: list, kart: dict) -> bool:
    """Ковёр, которому не из чего строить плоскость: хоть один паспорт встал на «нет размера», и ни в одном на входе размера нет."""
    prichiny = [str(S.shag_stop(d).get('prichina') or '') for _, d in spisok]
    if not (KD.kover((kart.get(nomer) or {}).get('role')) or any(p.startswith('ковёр:') for p in prichiny)):
        return False
    s_razmerom = any(((d.get('vhod') or {}).get('razmery') or {}).get(x) for _, d in spisok for x in ('sh', 'g'))
    return not s_razmerom and any('нет размер' in p for p in prichiny)


POMETKA = 'Пометка программы'


def pometki_programmy(d: dict) -> str:
    """Замечания проверок программы, записанные пометкой (`kontrakt.v_pometku`): «шаг: причина; …»."""
    return '; '.join(f'{S.SHAG_RU.get(z.get("imya"), z.get("imya"))}: {S.chistaya(z.get("prichina") or "", 120)}'
                     for z in d.get('shagi') or [] if (z.get('chisla') or {}).get('pometka_koda'))


def sut_pasporta(nomer: str, d: dict, kart: dict, est: bool, tolko_chelovek: bool = False) -> tuple[str, str, str]:
    """Паспорт → (вид, причина, группа). `tolko_chelovek` (конвейер: `brak_tolko_chelovek`) — бракует только человек (владелец TG 3780–3788):
    брак по проверкам программы — «на проверке» с пометкой; решение человека о версии ставится поверх отдельно."""
    vid, pochemu, g = _sut_pasporta(nomer, d, kart, est)
    pometki = pometki_programmy(d)
    if tolko_chelovek and vid == 'brak':
        return '?', f'{POMETKA}: {pochemu.rstrip(". ")}.', g
    if pometki and vid != 'ok':
        pochemu = f'{pochemu.rstrip(". ")}. {POMETKA}: {pometki}.'
    return vid, pochemu, g


def _sut_pasporta(nomer: str, d: dict, kart: dict, est: bool) -> tuple[str, str, str]:
    pr = str(S.shag_stop(d).get('prichina') or '')
    if pr.startswith('не дошёл:') and d['itog']['status'] != 'gotovo':           # отдана модель взамен настоящей (З19): не брак и не «прежняя попытка»
        return ('?' if est else 'net'), ne_doshel_slovami(pr), 'gen'
    g, nadpis = S.razobrat(d, (kart.get(nomer) or {}).get('role') or '')
    if g == 'gen' and est:
        g, nadpis = 'vrabote', 'Модель есть от прежней попытки, её не проверяли.'
    if g == 'gotovo' or (g in ('zerkalo', 'ne3d') and d['itog']['status'] == 'gotovo'):
        vid, pochemu = 'ok', 'Прошёл проверки программы.' if g == 'gotovo' else nadpis
    elif g in ('forma', 'cvet'):
        vid, pochemu = 'brak', nadpis.removeprefix('Брак: ')
    elif g == 'prochee' and S.brak_pozdnego(z := S.shag_stop(d)):                 # группа 'cvet' = брак после формы: пересчёт формы его не снимает (`novaya_proverka`)
        tekst = re.sub(r'^(брак|замечание):\s*', '',str(z.get('prichina') or ''))
        vid, pochemu, g = 'brak', f'Не прошёл шаг «{S.SHAG_RU[z["imya"]]}»: {tekst[:160]}', 'cvet'
    else:
        vid, pochemu = ('?' if est else 'net'), nadpis
    forma = next((x for x in d['shagi'] if x.get('imya') == 'forma' and x.get('status') not in K.ZACHTENO), None)
    if vid == 'brak' and forma and S.shag_stop(d).get('imya') == 'cvet':
        pochemu = f'{pochemu.rstrip(". ")}. {FORMA_ZHDET_GLAZA if zhdet_glaza(forma) else FORMA_NE_PROVERENA}'
    return vid, pochemu[:1].upper() + pochemu[1:], g


def otkaz_slovami(pr: str, nomer: str) -> str:
    """Отказ ComfyUI в подписи коробки — без текста программы. Чужое задание в причине = пачка остановилась на другом товаре, этот не посчитан."""
    if 'ComfyUI' not in pr:
        return pr
    m = re.search(r'задание (\d+_\d+)', pr)
    if m and m.group(1) != nomer.replace(':', '_'):
        return 'Не дошёл: пачка остановилась на сбое другого товара — этот не посчитан.'
    return 'Не дошёл: отказ ComfyUI — программа генерации упала на расчёте этой модели.'


def korobka(vidimye: list[dict]) -> bool:
    """Формы нет вовсе, есть только запись коробки по размерам: коробку не рисуем, в счётах это «без модели»."""
    return bool(vidimye) and bool(vidimye[-1].get('zapas'))


def tovarov(n: int) -> str:
    """«1 товар», «2 товара», «5 товаров», «11 товаров»."""
    slovo = 'товаров' if 11 <= n % 100 <= 14 else {1: 'товар', 2: 'товара', 3: 'товара', 4: 'товара'}.get(n % 10, 'товаров')
    return f'{n} {slovo}'


def bez_modeli(vidimye: list[dict]) -> bool:
    """Модели товара нет: формы нет вовсе или показана голая форма без покраски."""
    return korobka(vidimye) or bool(vidimye) and bool(vidimye[-1].get('bez_kraski'))


def proekciya_proshla(d: dict) -> bool:
    """К5.1 (владелец TG 6371): новая покраска — паспорт, где шаг `proekciya` (проекция фото в развёртку) прошёл. Выключен/не применим/не проверен — это прежняя покраска к5."""
    z = [s for s in d.get('shagi') or [] if isinstance(s, dict) and s.get('imya') == 'proekciya']
    return bool(z) and z[-1].get('status') == 'proshla'


def konvejer_vkladki(k: dict) -> str:
    """Какой конвейер (цепочка шагов `shagi-<k>.json`) у вкладки: свой ключ или `konvejer` — у «К5.1» это к5, цепочка та же."""
    return k.get('konvejer') or k.get('klyuch') or ''


def beret_postavlennuyu(klyuch: str) -> bool:
    """Берёт ли конвейер вкладки файл, поставленный при браке (`glb_postavlen` в `zamena_vhoda` его shagi). К2 не берёт: дальше у него идёт сырая сетка."""
    put = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'shagi.json' if klyuch == 'k1' else f'shagi-{klyuch}.json')
    if not os.path.isfile(put):
        return True
    with open(put, encoding='utf-8') as f:
        return 'glb_postavlen' in (json.load(f).get('zamena_vhoda') or {}).values()


def postavlena(d: dict, beret: bool = True) -> bool:
    """Паспорт: шаг forma выставил размер по карточке и поворот — прошёл, не применим (плоская вещь, модель кодом) или при браке записал поставленный файл, и конвейер
    берёт его дальше (`beret`). Иначе по цепочке идёт сырая сетка нейросети (`zamena_vhoda`)."""
    fajly = {'glb_forma', 'glb_postavlen'} if beret else {'glb_forma'}
    return any(s.get('imya') == 'forma' and (s.get('status') in ('proshla', 'ne_primenyaetsya') or fajly & set(s.get('vyhod') or {}))
               for s in d.get('shagi') or [])


def bez_postanovki(t: dict) -> None:
    """Модель без постановки «годной» не бывает — ни по паспорту, ни по решению человека (директор 13.12: столы приняты глазом при 0,95 м вместо 2 м).
    «Годен» человека по такой модели не засчитывается: товар «ждёт глаза» с причиной «не поставлен» (директор 14.12: владелец увидел принятые сырые файлы «криво»)."""
    for v in t['versii'].values():
        if v.get('postavlena') is not False or v.get('zapas') or v.get('gruppa') == 'ne3d':
            continue
        if v['vid'] == 'ok' and (v['odobrena'] or v.get('prinyata_bez_postanovki')):
            v['prinyata_bez_postanovki'] = True                             # годной не бывает; пока поставленной нет, товар показывает её (`pokazat`)
            v.update(vid='ok', odobrena=False, proverka='', pochemu=NE_POSTAVLEN)   # ok без одобрения = «ждёт глаза директора»
        elif v['vid'] == 'ok':
            v.update(vid='?', proverka='', pochemu=NET_POSTANOVKI)
        elif NET_POSTANOVKI not in v['pochemu']:
            v['pochemu'] = f'{v["pochemu"]} {NET_POSTANOVKI}'


def mery(t: dict) -> list:
    """[Ш, В, Г] см из MCP: паспорт, иначе размеры карточки; неизвестное — None."""
    from . import sverka_razmera as SR  # noqa: PLC0415
    nado = SR.karta(t.get('pasport') or {})
    if sum(n is not None for n in nado) < 2:
        nado = [float(x) or None for x in t.get('razmery') or (0, 0, 0)]
    return nado


def ne_v_razmer(tovary: dict) -> None:
    """«Годен» (глазом или программой) у модели не в размере карточки не засчитывается ни в каком порядке сторон — «ждёт глаза» с пометкой (директор 14.12, TG 2986)."""
    from . import sverka_razmera as SR  # noqa: PLC0415
    for t in tovary.values():
        nado = mery(t)
        for v in t['versii'].values():
            if v.get('vid') != 'ok' or v.get('zapas') or v.get('gruppa') == 'ne3d':
                continue
            pochemu = SR.ne_v_razmer(obrabotannyj_fajl(v) or v.get('src'), nado, osi=not v.get('odobrena'))   # переставленные стороны человек принять может, программа — нет
            if pochemu:
                v.update(odobrena=False, proverka='', pochemu=pochemu[:1].upper() + pochemu[1:] + '.')


ZASTRYAL_S = 3600                                                            # шаг после формы не начат дольше — конвейер стоит, а не считает
NE_NACHAT = ('нет входа от предыдущих шагов', 'нужна машина (--suho)', K.PRICHINA_POTOLOK)      # «не проверено», потому что шаг не запускался


def stoit_posle_formy(pasport: dict) -> str:
    """Форма прошла, а следующий за ней шаг так и не начат (записи нет или в ней «не запускался») → имя шага; всё идёт своим чередом — ''.
    14.12: пятый конвейер 10 часов стоял с девятью товарами, и этого нигде не было видно."""
    z = {s.get('imya'): s for s in pasport.get('shagi') or []}
    if (z.get('forma') or {}).get('status') != 'proshla':
        return ''
    poryadok = list(S.SHAG_RU)
    for imya in poryadok[poryadok.index('forma') + 1:]:
        s = z.get(imya)
        if s and s.get('status') != 'ne_primenyaetsya':
            return imya if s.get('status') == 'ne_provereno' and str(s.get('prichina') or '').startswith(NE_NACHAT) else ''
    return 'следующий'


def iz_pasportov(tovary: dict, progony: list[str], kart: dict, sha: Otpechatki, beret: bool = True, proekciya: bool | None = None, tolko_chelovek: bool = False) -> None:
    vse, bitye = S.chitat_progony(progony)
    if proekciya is not None:                                                  # вкладка «К5.1» (True) берёт паспорта с прошедшей проекцией, «К5» (False) — остальные; по паспорту, не по имени папки
        vse = {n: sp for n, sp in ((n, [(p, d) for p, d in sp if proekciya_proshla(d) == proekciya]) for n, sp in vse.items()) if sp}
    for p in bitye:
        print('паспорт не читается:', p, flush=True)
    for nomer, spisok in vse.items():
        t = tovary.setdefault(nomer, pustoj_tovar())
        t['foto'] = S.foto_tovara(nomer, spisok, None)
        _, vybrannyj, _ = S.vybrat_pasport(spisok)
        t['pasport'] = vybrannyj
        papka, d = spisok[-1]                                                  # свежий паспорт: на нём конвейер и стоит
        t['stoit'] = stoit_posle_formy(d) if time.time() - os.path.getmtime(os.path.join(papka, 'pasport.json')) > ZASTRYAL_S else ''
        t['popytki'] = [p['otkaz'] for p in vybrannyj.get('popytki') or [] if p.get('otkaz')]
        for papka, d in spisok:                                                  # от старого к свежему: свежий вердикт той же модели главнее
            do = {s: dict(x) for s, x in t['versii'].items()}                      # пропал файл на середине — полуверсии не оставляем
            try:
                put = os.path.join(papka, 'glb_syroy.glb')
                prezhnij = os.path.join(papka, S.PREZHNYAYA, 'glb_syroy.glb')   # идёт новая генерация — показываем прежнюю сетку вместе с прежним паспортом
                put = prezhnij if os.path.isfile(prezhnij) else put
                m = S.model_tovara([(papka, d)])
                put = put if est_model(put) else (m[1] if m else '')                 # модель кодом (зеркало, картина) сырой копии не имеет
                if not put:
                    continue
                v = versiya(t, put, sha(put))
                vid, pochemu, g = sut_pasporta(nomer, d, kart, True, tolko_chelovek)
                v.update(vid=vid, pochemu=pochemu, gruppa=g, iz_pasporta=True, postavlena=bool(v.get('postavlena')) or postavlena(d, beret))
                if S.est_zapis_dozalivki(d):
                    v['dozalivka'] = True
                if d.get('soderzhimoe'):                                              # та же модель с новыми байтами — решение о прежней в силе
                    v['soderzhimoe'] = {**v.get('soderzhimoe', {}), **d['soderzhimoe']}
                if m and m[0] == 'glb' and m[1] != put:
                    v.update(gotovaya=m[1], sha_gotovoj=sha(m[1]))
                f = S.fajly_pasporta(papka, d)
                t['razmery'] = ZP.razmery(nomer, d, {}) or t.get('razmery')
                t['vyrezka'] = f.get('rgba') or (d.get('vhod') or {}).get('rgba') or t.get('vyrezka')
                forma = f.get('glb_forma') or (f.get('glb_postavlen') if beret else None)
                if forma:                                                            # шаг forma уже поставил модель: дальше показываем из неё сделанное
                    v['poza_formy'] = True
                    v['forma'] = forma
                if f.get('glb') and f.get('glb') == v.get('gotovaya'):
                    v['tel'] = f.get('glb_tel') or ''
            except FileNotFoundError as e:
                t['versii'] = do
                propal('прогон товара', papka, e)
        if all(v.get('zapas') for v in t['versii'].values()):              # моделей нет — коробка по карточке с пометкой «не дошёл» (zapas.py)
            for papka, d in reversed(spisok):
                z = d.get('zapas') or {}
                put = os.path.join(papka, z.get('fayl') or '')
                if z and os.path.isfile(put):
                    po = z['pochemu'][:1].upper() + z['pochemu'][1:]
                    if S.nadpis_generacii(str(S.shag_stop(spisok[-1][1]).get('prichina') or '')) == 'потолок денег':
                        po = 'Не дошёл: потолок денег.'              # коробка из прежнего прогона, а кончилось дело деньгами свежего
                    if z.get('razmer_neizvesten') or po.endswith('(без размеров)'):      # второе — паспорта, записанные до признака
                        po = RAZMER_NEIZVESTEN + po.removesuffix(' (без размеров)')
                    versiya(t, put, sha(put)).update(vid='?', pochemu=otkaz_slovami(po, nomer), zapas=True, iz_pasporta=True)   # не дошёл ≠ брак
                    break
        _, t["pochemu"], _ = sut_pasporta(nomer, vybrannyj, kart, bool(t["versii"]), tolko_chelovek)
        if all(v.get('zapas') for v in t['versii'].values()) and kover_zhdet_razmera(nomer, spisok, kart):
            t['pochemu'] = KOVER_BEZ_RAZMERA
            for v in t['versii'].values():
                v['pochemu'] = KOVER_BEZ_RAZMERA


def prichina_otkaza(o: dict) -> str:
    if o.get('shag') == 'cvet':
        return 'Цвет не как на фото.'
    s = S.nadpis_formy(o.get('kod') or 'forma_drugoe')
    return s[:1].upper() + s[1:] + '.'


def brak_peredelannyh(t: dict) -> None:
    """Модель без своего паспорта, после которой пошла переделка, — прежний брак: причина из записанных отказов по порядку."""
    if not t['popytki']:
        return
    starye = [v for v in po_poryadku(t)[:-1] if not v['iz_pasporta']]
    for i, v in enumerate(starye):
        o = t['popytki'][i] if i < len(t['popytki']) else None
        v.update(vid='brak', pochemu=prichina_otkaza(o) if o else PEREDELYVALI, gruppa=('cvet' if o.get('shag') == 'cvet' else 'forma') if o else '')


def obrabotannyj_fajl(v: dict) -> str:
    """Файл, копию которого страница покажет вместо исходного ('' — показывает исходный)."""
    return v.get('gotovaya') or (v.get('forma') if v.get('forma') != v.get('src') else '') or ''


def otpechatok_pokaza(v: dict, sha: Otpechatki) -> str:
    """12 знаков из имени показанной копии: по нему человек судит о модели. Файла уже нет — берём из имени копии, оставшейся на странице."""
    obr = obrabotannyj_fajl(v)
    if obr:
        return sha(obr) if os.path.isfile(obr) else ''
    m = re.search(r'-([0-9a-f]{12})\.glb$', v.get('gotovaya_fajl') or '')
    return m[1] if m else ''


def versiya_iz_stroki(t: dict, z: dict, sha: Otpechatki, vidennye: dict, privyazki: dict, podskazka: str | None = None) -> dict | None:
    """Модель, о которой строка решения: `sha_glb` (12 знаков из имени файла модели на странице), иначе `glb`; иначе самая новая из тех, что уже были на странице
    (человек судил о виденном); строка с путём `glb`, чей файл не сохранился, — ни к какой модели (Z61 21.12). Привязка запоминается — строка без ссылки не переезжает на модель, пришедшую позже: иначе «годен» спрятал бы брак ради модели,
    которую никто не смотрел. Строка человека без ссылки, когда на странице ничего не видели (сборка без памяти), — ни к какой модели (директор 13.12)."""
    if z.get('sha_glb'):
        metka = str(z['sha_glb'])[:12]
        return t['versii'].get(metka) or next((v for v in reversed(po_poryadku(t))
                                               if metka in K.te_zhe(v.get('soderzhimoe') or {}, {v['sha'], v.get('sha_gotovoj'), v.get('sha_pokaza')} - {None, ''})), None)
    put = os.path.expanduser(z.get('glb') or '')
    if est_model(put):
        return versiya(t, put, sha(put))
    if put:                                                                         # названа своим файлом, а его нет: о той модели, не о другой — ни к какой
        print(f'решение без модели — файл не сохранился: {z["nomer"]} — {put}', flush=True)   # (Z61 21.12: папку удалили — строка «Этап 1» села на принятую)
        return None
    klyuch = json.dumps(z, ensure_ascii=False, sort_keys=True)
    put = os.path.expanduser(podskazka or '')
    if est_model(put):                                                              # модель из списка, по которому смотрели (`glb_iz`)
        v = versiya(t, put, sha(put))
        privyazki.setdefault(klyuch, v['sha'])                                      # список переписали — решение остаётся при своей модели
    if klyuch not in privyazki:
        ryad = po_poryadku(t)
        videl = [v for v in ryad if v['sha'] in vidennye] or ([] if chelovek(z) else ryad)
        if not videl:
            return None
        privyazki[klyuch] = videl[-1]['sha']
    return t['versii'].get(privyazki[klyuch])


def chelovek(z: dict) -> bool:
    return str(z.get('kto') or '').strip().lower() in ODOBRYAYUT


def pometit_prezhnee(t: dict) -> None:
    """Решение человека есть, а к какой модели — неизвестно: ни одна модель без своего решения не «годна» и не «брак» — «на проверке»."""
    for v in t['versii'].values():
        if v.get('zapas') or str(v.get('proverka') or '').startswith('глазами'):
            continue
        programma = str(v.get('pochemu') or '')
        hvost = f' Программа: {programma}' if programma and programma != NE_PROVERENA and PREZHNYAYA not in programma else ''
        v.update(vid='?', proverka='', pochemu=PREZHNYAYA + hvost)


def novaya_proverka(v: dict, z: dict) -> None:
    """Пересчёт ФОРМЫ новой проверкой поверх паспорта. «Форма годна» не делает товар годным, если дальше формы он не шёл; брак по цвету пересчёт формы не снимает."""
    itog = str(z.get('itog') or '').strip().lower()
    pochemu = z.get('pochemu') or (S.nadpis_formy(z['kod']) if z.get('kod') else '')
    pochemu = pochemu[:1].upper() + pochemu[1:]
    if itog == 'брак':
        v.update(vid='brak', pochemu=pochemu or 'Форма не как у товара.')
    elif itog in ('годна', 'годен'):
        if v['gruppa'] != 'cvet' and v['vid'] != 'ok':
            v.update(vid='?', pochemu='Форма годна, цвет ещё не проверялся.', gruppa='forma')
    elif itog == 'на глаз':
        if v['gruppa'] != 'cvet':
            v.update(vid='?', pochemu='Программа не уверена в форме — нужно посмотреть глазами.' + (f' {pochemu}' if pochemu else ''))
    else:
        return
    v['proverka'] = 'новая'


def prostymi(tekst: str) -> str:
    """«не годен: шаг forma: visyashchaya_nozhka: …» → «Ножка висит в воздухе.»; уже простой текст — как есть."""
    m = re.search(r'шаг (\w+): ([a-z][a-z0-9_]+)', tekst)
    if m:
        return prichina_otkaza({'shag': m[1], 'kod': m[2]})
    return tekst[:1].upper() + tekst[1:]


def goden_po_syroj(v: dict, z: dict, pokazannaya: bool) -> bool:
    """Судили по сырому файлу, а на странице теперь обработанный (поставленный) — отпечаток строки от исходной сетки, не от показанной копии.
    Строка без `sha_glb` (названа путём) сюда не входит: что человек видел, по ней не узнать — непоставленную отсекает `bez_postanovki`."""
    metka = str(z.get('sha_glb') or '')[:12]
    return bool(metka) and not pokazannaya and v.get('sha_pokaza') not in (None, '', v['sha']) and metka in K.te_zhe(v.get('soderzhimoe') or {}, {v['sha']})


def reshenie(t: dict, v: dict | None, z: dict) -> None:
    """Строка `itogi`: решение человека («kto») поверх всего; запись программы — только модели без паспорта (паспорт подробнее). Строка человека без решения
    (`NE_RESHENIE`) у модели с паспортом — заметка рядом; «не проверен» ещё и отзывает прежнее решение человека: вид и причина снова по паспорту.
    У модели без паспорта причина без `itog` уточняет текст."""
    ot_cheloveka = chelovek(z)
    kto = str(z.get('kto') or '').strip().lower()
    pochemu = z.get('pochemu') or ''
    pochemu = pochemu if ot_cheloveka else prostymi(pochemu)
    if v is None:
        if ot_cheloveka and z.get('itog') not in NE_RESHENIE and t['versii']:   # модели есть, а судили о другой: решение не переносим
            t['prezhnee'] = True
            return
        t['pochemu'] = pochemu or t['pochemu']
        return
    if z.get('etap'):
        v['etap'] = str(z['etap'])
    if not ot_cheloveka and v['iz_pasporta']:
        return
    pokazannaya = str(z.get('sha_glb') or '')[:12] in K.te_zhe(v.get('soderzhimoe') or {}, {v.get('sha_pokaza') or v['sha']})   # о показанной, не об исходной
    chuzhaya = v.get('po_otpechatku') and not pokazannaya           # о показанной уже судили, а строка без отпечатка или о другом файле
    if v['iz_pasporta'] and z.get('itog') in NE_RESHENIE:           # сюда доходит только человек
        if z.get('itog') == 'не проверен' and not chuzhaya:
            v.update(v.pop('do_cheloveka', {}))
        if pochemu and pochemu not in v['pochemu']:
            v['pochemu'] = f'{v["pochemu"].rstrip(". ")}. Заметка {ZAMETKA_CHYA.get(kto, kto)}: {pochemu}'
        return
    if not z.get('itog'):
        v['pochemu'] = pochemu or v['pochemu']
        return
    if chuzhaya:                                             # не перебивает, в каком бы списке ни стояла
        return
    if ot_cheloveka and ITOG_SLOVOM.get(z['itog']) == 'ok' and goden_po_syroj(v, z, pokazannaya):
        v['pochemu'] = f'{v["pochemu"].rstrip(". ")}. {GODEN_PO_SYROJ}' if GODEN_PO_SYROJ not in v['pochemu'] else v['pochemu']
        return                                                # вид остаётся по паспорту и программе: «годная» программой — «ждёт глаза»
    if ot_cheloveka and pokazannaya:
        v['po_otpechatku'] = True
    vid = ITOG_SLOVOM.get(z['itog'], '?')
    zapasnaya = {'ok': 'Принят глазами.' if ot_cheloveka else 'Прошёл проверки программы.'}.get(vid, 'Причина не записана.')
    if ot_cheloveka and v['iz_pasporta']:
        v.setdefault('do_cheloveka', {a: v.get(a, '') for a in ('vid', 'pochemu', 'gruppa', 'proverka', 'odobrena')})
    v.update(vid=vid, proverka=f'глазами ({kto})' if ot_cheloveka else '', pochemu=pochemu or zapasnaya, odobrena=vid == 'ok' and ot_cheloveka)
    if ot_cheloveka:
        v['resheno'] = str(z.get('kogda') or '')
    if ot_cheloveka and z.get('nastoyashchij'):                                         # директор: брак НАСТОЯЩИЙ у этой модели — подписи «перепроверяем» у неё не будет (совет 308 P2)
        v['nastoyashchij'] = True


def maski_itogov(k: dict) -> list[str]:
    return [s if isinstance(s, str) else s['fajly'] for s in k.get('itogi') or []]


def nomer_konvejera(x) -> str:
    """«k3», «К3», «3» → '3'."""
    return str(x or '').strip().lower().lstrip('kк')


def pometit_obshchie(nastrojka: dict) -> dict:
    """Помечает у каждого конвейера источники решений, записанные не только у него: строка без «k» из такого файла ничья."""
    konvejery = nastrojka.get('konvejery') or []
    skolko = Counter(m for k in konvejery for m in set(maski_itogov(k)))
    for k in konvejery:
        k['obshchie_itogi'] = [m for m in maski_itogov(k) if skolko[m] > 1]
    return nastrojka


def stroki_itogov(k: dict):
    """(строка решения, модель из списка `glb_iz` или None) по порядку источников: последняя строка о модели главнее.
    Строка — это конвейер + товар (+ модель): с «k» другого конвейера она сюда не идёт, без «k» из общего файла — никуда
    (14.12: строки к3 в общем файле сняли «брак» у моделей к1 тех же товаров).
    `kogda` у источника — время для строк разового листа, где его не записали (без времени «годен» не снимает «криво», `proverit_krivo`)."""
    for s in k.get('itogi') or []:
        maska = s if isinstance(s, str) else s['fajly']
        spisok = '' if isinstance(s, str) else s.get('glb_iz') or ''
        kogda = '' if isinstance(s, str) else s.get('kogda') or ''
        po = {z['nomer']: z.get('glb') for z in chitat_stroki(razvernut([spisok] if spisok else []))}
        for z in chitat_stroki(razvernut([maska])):
            chej = nomer_konvejera(z.get('k'))
            if (chej == nomer_konvejera(k.get('klyuch'))) if chej else (maska not in (k.get('obshchie_itogi') or ())):
                if kogda and z.get('sha_glb') and not z.get('kogda'):      # строку без отпечатка не трогаем: по ней помнится привязка
                    z = dict(z, kogda=kogda)
                yield z, po.get(z['nomer'])


def golaya(v: dict, out: str) -> bool:
    """Модель без единой картинки и цвета вершин — голая форма генератора (Hunyuan без покраски); смотрим тот файл, что пошёл бы на страницу.
    Коробка «не дошёл» и модели кодом не в счёт; нечитаемый файл голым не считаем."""
    if v.get('zapas') or '/kodom' in str(v.get('src') or ''):
        return False
    svoi = [v.get('gotovaya'), v.get('forma'), v.get('src')]
    svoi += [os.path.join(out, v[a]) for a in ('gotovaya_fajl', 'fajl') if v.get(a)]
    put = next((x for x in svoi if x and os.path.isfile(x)), '')
    try:
        j = NP._chitat(put)[0]
        return not j.get('images') and not any('COLOR_0' in pr.get('attributes', {}) for m in j.get('meshes') or [] for pr in m.get('primitives') or [])
    except (OSError, ValueError, KeyError, IndexError, struct.error):
        return False


RAZMER_NEIZVESTEN = 'Размер не известен. '


def pometit_bez_kraski(tovary: dict, out: str) -> None:
    """Голую форму (и Hunyuan) показываем с пометкой «покраски нет» — кубов на странице нет (владелец TG 2944–2949, прежнее «Hunyuan не показывать»
    снято). Моделью товара она не считается. Модели кодом (зеркало, картина) не голые."""
    for t in tovary.values():
        for v in t['versii'].values():
            v['bez_kraski'] = not sdelana_kodom(v) and golaya(v, out)


ZHDET_POVOROTA = 'Покрашен, поворот в комнату ждёт.'
KOMNATA_POMETKA = 'Повёрнута в комнату; размер по карточке, доводка цвета и проверки ещё впереди.'
KOMNATA_BEZ_DOZALIVKI = 'Повёрнутая копия: проверки на непрокраску в записи нет → на проверке.'


def povernut_v_komnatu(cfg: dict) -> list[str]:
    """`komnata`: покрашенное в позе камеры фото → копии в позе комнаты (`poza.v_komnatu`), по одной, сразу ≤5 МБ. Записи `zapisi` — `{nomer, glb, forma}`,
    готовая копия не пересчитывается. Имя `<номер>-<sha покрашенного>.glb`, время — как у покрашенного: доведённый прогон новее и подменяет карточку."""
    zapisi = razvernut(cfg.get('zapisi'))
    if not zapisi:                                                                   # нечего поворачивать — папку (она на диске DEV) не трогаем
        return []
    papka = os.path.expanduser(cfg['papka'])
    tmp = os.path.join(papka, 'tmp')
    try:
        os.makedirs(tmp, exist_ok=True)
    except OSError as e:                                                             # диска нет или он закрыт: без повёрнутых копий, но со страницей
        print('папка повёрнутых копий недоступна:', papka, f'{type(e).__name__}: {e}', flush=True)
        return []
    gotovye = []
    for put in zapisi:
        try:
            with open(put, encoding='utf-8') as f:
                z = json.load(f)
            syroe, forma = os.path.expanduser(z['glb']), os.path.expanduser(z['forma'])
            dst = os.path.join(papka, f'{z["nomer"].replace(":", "_", 1)}-{K.sha_fayla(syroe)[:12]}.glb')
            if not os.path.isfile(dst):
                from . import poza as Z
                with tempfile.TemporaryDirectory(prefix='kom-', dir=tmp) as td:
                    povernutoe, lyogkoe = os.path.join(td, 'k.glb'), os.path.join(td, 'm.glb')
                    r = Z.v_komnatu(syroe, forma, povernutoe)
                    ok, msg = S.legkaya_kopiya(povernutoe, lyogkoe) if r['ok'] else (False, r['prichina'])
                    if not ok:
                        print('в комнату не повёрнута:', syroe, msg, flush=True)
                        continue
                    os.utime(lyogkoe, (os.path.getatime(syroe), os.path.getmtime(syroe)))
                    os.replace(lyogkoe, dst)
            gotovye.append(dst)
        except Exception as e:  # noqa: BLE001 — одна битая запись не роняет страницу: товар честно «поворот ждёт»
            print('в комнату не повёрнута:', put, f'{type(e).__name__}: {str(e)[:160]}', flush=True)
    return gotovye


def ubrat_v_poze_kamery(tovary: dict, puti: list[str], sha: Otpechatki) -> None:
    """`ne_brat`: сырая покраска в позе камеры фото на страницу не идёт — ни из пачки, ни из паспорта, где дальше краски ничего не сделано, ни из памяти прошлых сборок.
    Своя повёрнутая копия уступает доведённому прогону, который новее неё."""
    syrye = set()
    for p in puti:
        try:
            syrye.add(sha(p))
        except FileNotFoundError as e:
            propal('сырая модель', p, e)
    for t in tovary.values():
        lishnie = {s for s, v in t['versii'].items() if s in syrye and not (v.get('forma') or v.get('gotovaya') or v.get('gotovaya_fajl'))}
        dovedennye = [v['kogda'] for s, v in t['versii'].items() if s not in lishnie and (v.get('forma') or v.get('gotovaya'))]
        lishnie |= {s for s, v in t['versii'].items() if v.get('komnata') and any(k >= v['kogda'] for k in dovedennye)}
        for s in lishnie:
            del t['versii'][s]
        if lishnie and not t['versii']:
            t['pochemu'] = ZHDET_POVOROTA


def pometit_bez_dozalivki(tovary: dict) -> None:
    """Конвейер с шагом «dozalivka» (к3, к5): крашеная модель без записи о нём не показывается — «пересобрать» (P-068, директор 13.12: диван с белой
    полосой попал на страницу моделью, сделанной до шага). Коробки, модели кодом и этапы без покраски не в счёт. Комнатные копии сырой покраски видны по
    решению «публиковать всё» (TG 2683), но без записи о шаге не выше «на проверке»: одобрение их «годными» не делает (ответ 16 § 1)."""
    for t in tovary.values():
        for v in t['versii'].values():
            ne_provereno = not (v.get('dozalivka') or v.get('zapas') or sdelana_kodom(v) or promezhutochnaya(v))
            v['bez_dozalivki'] = ne_provereno and not v.get('komnata')
            if v['bez_dozalivki']:
                v.update(vid='?', odobrena=False, proverka='', pochemu=S.PERESOBRAT)
            elif ne_provereno and (v['odobrena'] or v.get('vid') == 'ok'):
                v.update(vid='?', odobrena=False, proverka='', pochemu=KOMNATA_BEZ_DOZALIVKI)


def peresobrat(vidimye: list[dict]) -> bool:
    """Вместо модели товара — «пересобрать»: в счётах это «без модели»."""
    return bool(vidimye) and bool(vidimye[-1].get('bez_dozalivki'))


STROGOST = {'ok': 0, 'proverka': 1, 'brak': 2}


def chuzhie_resheniya(konvejery: list[dict]) -> dict[str, list[dict]]:
    """→ {ключ конвейера: решения человека по отпечатку из ДРУГИХ конвейеров}. Тот же файл модели — то же решение (ковёр кодом один во всех конвейерах,
    а каждый читает только свой список — директор 14.12). Внутри конвейера главнее последняя строка, между конвейерами — строже (брак, «на проверке», «годен»)."""
    svoi = {k['klyuch']: {(z['nomer'], str(z['sha_glb'])[:12]): z for z, _ in stroki_itogov(k) if chelovek(z) and z.get('sha_glb')} for k in konvejery}
    itog = {}
    for klyuch in svoi:
        obshchie = {}
        for drugoj, resheniya in svoi.items():
            for metka, z in resheniya.items() if drugoj != klyuch else ():
                vid = ITOG_SLOVOM.get(z.get('itog'))
                if vid and (metka not in obshchie or STROGOST[vid] > STROGOST[ITOG_SLOVOM[obshchie[metka]['itog']]]):
                    obshchie[metka] = z
        itog[klyuch] = list(obshchie.values())
    return itog


def tovary_konvejera(k: dict, kart: dict, sha: Otpechatki, byli: dict, privyazki: dict, out: str, chuzhie: list = ()) -> dict:
    """→ {номер: {foto, pochemu, popytki, versii: {sha: …}}} по всем источникам вкладки."""
    tovary = {}
    iz_pasportov(tovary, razvernut(k.get('progony')), kart, sha, beret_postavlennuyu(konvejer_vkladki(k)), k.get("proekciya"), bool(k.get("brak_tolko_chelovek")))
    komnatnye = set(povernut_v_komnatu(k['komnata'])) if k.get('komnata') else set()
    fajly = []
    for put in razvernut(k.get('modeli')) + sorted(komnatnye):
        try:
            fajly.append((os.path.getmtime(put), put))
        except FileNotFoundError as e:
            propal('модель', put, e)
    for _, put in sorted(fajly, key=lambda x: x[0]):
        nomer = nomer_iz_puti(put)
        try:
            v = None
            if nomer and est_model(put) and time.time() - os.path.getmtime(put) >= MOLODOJ:
                v = versiya(tovary.setdefault(nomer, pustoj_tovar()), put, sha(put))
        except FileNotFoundError as e:
            propal('модель', put, e)
        if v:
            if k.get('syrye_modeli') and not v['iz_pasporta']:          # файл прямо из пачки генератора: размер и поворот ему никто не ставил
                v['postavlena'] = False
            if put in komnatnye:
                v['komnata'] = True
                if v['pochemu'] == NE_PROVERENA:
                    v['pochemu'] = KOMNATA_POMETKA
    vspomnit(tovary, byli, out)
    for t in tovary.values():
        brak_peredelannyh(t)
        for v in t['versii'].values():
            pokaz = otpechatok_pokaza(v, sha)
            if pokaz:
                v['sha_pokaza'] = pokaz
        if k.get('pereschet'):
            for v in t['versii'].values():
                v['proverka'] = 'старая'
    for z in chitat_stroki(razvernut(k.get('pereschet'))):
        t = tovary.get(z['nomer'])
        try:
            v = versiya_iz_stroki(t, z, sha, byli.get(z['nomer']) or {}, privyazki) if t else None
        except FileNotFoundError as e:
            v = None
            propal('решение', z['nomer'], e)
        if v:
            novaya_proverka(v, z)
    resheno = set()                                                                  # модели, о которых человек сказал в этом конвейере
    for z, podskazka in stroki_itogov(k):
        t = tovary.setdefault(z['nomer'], pustoj_tovar())
        try:
            v = versiya_iz_stroki(t, z, sha, byli.get(z['nomer']) or {}, privyazki, podskazka)
            reshenie(t, v, z)
            if v and chelovek(z):
                resheno.add((z['nomer'], v['sha']))
        except FileNotFoundError as e:
            propal('решение', z['nomer'], e)
        if z.get('foto') and os.path.isfile(os.path.expanduser(z['foto'])):
            t['foto'] = os.path.expanduser(z['foto'])
    for z in chuzhie:                                                                # своё решение конвейера главнее чужого
        t = tovary.get(z['nomer'])
        v = versiya_iz_stroki(t, z, sha, {}, privyazki) if t else None
        if v and (z['nomer'], v['sha']) not in resheno:
            reshenie(t, v, z)
    if k.get('ne_brat'):
        ubrat_v_poze_kamery(tovary, razvernut(k['ne_brat']), sha)
    for t in tovary.values():
        if t.get('prezhnee'):
            pometit_prezhnee(t)
        bez_postanovki(t)
    ne_v_razmer(tovary)
    pometit_bez_kraski(tovary, out)
    if S.est_shag_dozalivka(konvejer_vkladki(k)):
        pometit_bez_dozalivki(tovary)                                              # последним: ни паспорт, ни решение не делают такую модель годной
    return tovary


def vspomnit(tovary: dict, pamyat: dict, out: str) -> None:
    """Вернуть показанные раньше модели, которых в источниках больше нет (переделка затёрла файл): копия на странице цела."""
    for nomer, versii in pamyat.items():
        for sha, m in versii.items():
            t = tovary.setdefault(nomer, pustoj_tovar())
            v = t['versii'].get(sha)
            if v is None:
                if os.path.isfile(os.path.join(out, m.get('fajl') or '-')):
                    t['versii'][sha] = dict(m, sha=sha, src='', gotovaya='', iz_pasporta=True)
                continue
            v['kogda'] = min(v['kogda'], m.get('kogda') or v['kogda'])
            if v['pochemu'] == NE_PROVERENA and m.get('pochemu'):                   # паспорт той модели уже переписан — вердикт помним
                v.update({a: m[a] for a in ('vid', 'pochemu', 'proverka', 'gruppa') if a in m})


def promezhutochnaya(v: dict) -> bool:
    """Этап без покраски (только форма) — не модель товара."""
    etap = str(v.get('etap') or '').lower()
    return bool(etap) and 'покраск' not in etap


def pokazat(t: dict) -> list[dict]:
    """ОДНА модель товара (директор 12.12, владелец TG 5715–5719): принятая человеком, иначе годная (директор 13.12: переделка не заслоняет годную —
    по метке, не по времени), иначе самая новая; промежуточные этапы не показываем.
    Крашеной нет — последняя достигнутая (форма) с пометкой «брак / не дошёл»: у каждого товара модель с пометкой (TG 5625, приёмка 316)."""
    vse = po_poryadku(t)
    vse = [v for v in vse if not v.get('zapas')] or vse              # настоящая модель, даже только форма, главнее записи «модели нет»
    vse = [v for v in vse if not syraya(v)] or vse                   # есть поставленная — показываем её; сырую только когда поставленной нет (директор 14.12)
    vse = [v for v in vse if not v.get('bez_kraski')] or vse         # крашеная главнее голой формы, что бы та ни новее
    vse = [v for v in vse if not v.get('bez_dozalivki')] or vse      # проверенная на непрокраску главнее непроверенной, что бы та ни новее
    ryad = [v for v in vse if not promezhutochnaya(v)] or vse
    godnye = [v for v in ryad if v.get('vid') == 'ok' and not v.get('krivo')]
    prinyatye = [v for v in ryad if v.get('prinyata_bez_postanovki')]                   # принятая глазом ждёт постановки — бракованная переделка не заслоняет
    return ([v for v in ryad if v['odobrena']] or godnye or prinyatye or ryad)[-1:]


def vid_tovara(vidimye: list[dict]) -> str:
    """Значок товара: «годен» — только решение человека (P-064), «ждёт глаза директора» — программа ошибок не нашла, а человек не смотрел,
    «брак» (и когда модель стоит криво), «на проверке»."""
    if not vidimye:
        return 'net'
    v = vidimye[-1]
    if v.get('bez_dozalivki'):
        return 'net'
    if promezhutochnaya(v):
        return 'brak'
    if v.get('krivo_avto') and v.get('vid') != 'brak':          # не «годен», пока человек не посмотрел; «брак» остаётся браком
        return 'proverka'
    if v['odobrena']:
        return 'ok'
    if v.get('krivo'):
        return 'brak'
    if v['vid'] == 'ok':                                              # паспорт gotovo или запись программы — это ещё не «годен»
        return 'zhdet_dir'
    return 'brak' if v['vid'] == 'brak' else 'proverka'


def model_na_stranitsu(src: str, nomer: str, sha: str, out: str, kesh: list[str], szhimat: bool) -> str:
    """→ относительный путь копии ≤5 МБ; '' — ещё не сжата или не сжимается."""
    imya = f'{nomer.replace(":", "_", 1)}-{sha}.glb'
    rel = f'modeli/{imya}'
    dst = os.path.join(out, rel)
    if os.path.exists(dst):
        return rel
    if not src:
        return ''
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    gotovaya = next((p for d in kesh if os.path.isfile(p := os.path.join(d, imya))), '')
    if gotovaya:
        shutil.copyfile(gotovaya, dst)
        return rel
    if not szhimat and os.path.getsize(src) > S.LIM:
        return ''
    ok, msg = S.legkaya_kopiya(src, dst)
    if not ok:
        print('модель не сжалась до 5 МБ:', src, msg, flush=True)
    return rel if ok else ''


PREVYU = 1200                                                                        # фото в карточке; по клику — оригинал


def foto_na_stranitsu(src: str | None, nomer: str, out: str, original: str | None = None) -> tuple[str, str]:
    """→ (фото в карточке, файл по клику). Оригинал из MCP копируется байт в байт; вырезка конвейера — только пока оригинала нет, тоже в полном размере."""
    kl = nomer.replace(':', '_', 1)
    rel = f'foto/{kl}.jpg'
    krupno = f'foto/{kl}-o{os.path.splitext(original)[1]}' if original else ''
    if original or src:
        os.makedirs(os.path.join(out, 'foto'), exist_ok=True)
    try:
        if original:
            dst = os.path.join(out, krupno)
            if not (os.path.isfile(dst) and os.path.getsize(dst) == os.path.getsize(original)):
                shutil.copyfile(original, dst)
            S.foto_jpg(original, os.path.join(out, rel), PREVYU)
        elif src:
            S.foto_jpg(src, os.path.join(out, rel), 100000)
    except OSError as e:
        print('фото не читается:', original or src, e, flush=True)
    rel = rel if os.path.isfile(os.path.join(out, rel)) else ''
    return rel, krupno if krupno and os.path.isfile(os.path.join(out, krupno)) else rel


CSS = ('body{font:15px/1.4 system-ui,sans-serif;margin:auto;padding:10px;background:#fafafa;color:#222;max-width:1200px}h1{font-size:21px;margin:4px 0}'
       '.tabs{display:flex;gap:6px;flex-wrap:wrap;position:sticky;top:0;background:#fafafa;padding:8px 0;z-index:2}'
       '.tabs button{font:inherit;min-height:44px;padding:8px 12px;border:1px solid #999;border-radius:8px;background:#eee}.tabs button.on{background:#222;color:#fff}'
       '.sum{font-weight:600;margin:8px 0}.help{color:#555;font-size:13px}.row{background:#fff;border:1px solid #ddd;border-radius:10px;padding:10px;margin:8px 0;overflow-wrap:anywhere}'
       '.h{display:flex;justify-content:space-between;gap:8px;align-items:center}.v{font-weight:700;border-radius:6px;padding:3px 10px;white-space:nowrap}'
       '.v.ok{background:#cfc}.v.brak{background:#fcc}.v.q{background:#ffe9b0}.v.pere{background:#ffd9a0;font-size:12px;white-space:normal}.v.proverka{background:#cfe3ff}.v.net{background:#e5e5e5}.v.zhdet_dir{background:#e6d5ff;white-space:normal}.why{margin:4px 0}'
       '.pair{display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap}.foto{display:block;cursor:zoom-in}.foto img{display:block;width:360px;max-width:100%;height:auto;border-radius:6px}#big{position:fixed;inset:0;background:#000e;z-index:9;overflow:auto;cursor:zoom-out;display:flex}#big img{margin:auto;max-width:100vw;max-height:100vh}#big.full img{max-width:none;max-height:none}.ver{flex:1;min-width:300px}'
       '.mv{height:380px;background:#f1f1f1;border-radius:8px;display:flex;align-items:center;justify-content:center;color:#777;font-size:13px}'
       '.mv model-viewer{width:100%;height:100%}.alt{font:inherit;margin-top:6px;min-height:40px;padding:6px 12px}section{display:none}section.on{display:block}'
       '@media(max-width:600px){.tabs{flex-wrap:nowrap}.tabs button{flex:1;min-width:0;padding:6px 4px;font-size:12px;line-height:1.2}.foto{width:100%}.foto img{width:100%}'
       '.ver{min-width:100%}.mv{height:320px}}')
# вращение — только вокруг вертикальной оси: наклон камеры зажат на 75°, сдвиг выключен, под моделью тень-пол (TG 5453)
ATRIBUTY = (S.ATTRS.replace('shadow-intensity="0.6"', 'shadow-intensity="1.4" shadow-softness="0.7"')
            + ' auto-rotate auto-rotate-delay="0" rotation-per-second="30deg" camera-orbit="30deg 75deg auto"'
            + ' min-camera-orbit="auto 75deg auto" max-camera-orbit="auto 75deg auto" disable-pan')
JS = ('<script>var A=' + json.dumps(ATRIBUTY) + ';'
      'var alive=[],wgl=function(){var o=[];["webgl2","webgl","experimental-webgl"].forEach(function(n){try{o.push(n+(document.createElement("canvas").getContext(n)?" да":" нет"))}catch(e){o.push(n+" ошибка")}});return o.join(", ")};'
      'function msg(b,t,u){b.innerHTML="<div style=\\"padding:12px;text-align:center\\">"+t+(u?" <a href=\\""+u+"\\">скачать модель (.glb)</a>":"")+"</div>"}'
      'if(self.ModelViewerElement)self.ModelViewerElement.meshoptDecoderLocation=location.origin+"/test/share/konvejery/meshopt_decoder.js";'
      'function rezerv(b,u,why){var r=b.closest(".row"),im=r&&r.querySelector(".foto img"),D=location.origin+"/test/share/konvejery/meshopt_decoder.js";'
      'Promise.all([fetch(u,{method:"HEAD",signal:AbortSignal.timeout(4000)}).then(function(x){return"файл модели "+(x.ok?"отдаётся":"НЕ отдаётся ("+x.status+")")},function(){return"файл модели не ответил за 4 с (медленная сеть или обрыв)"}),'
      'fetch(D,{method:"HEAD",signal:AbortSignal.timeout(4000)}).then(function(x){return"распаковщик "+(x.ok?"доступен":"НЕ отдаётся ("+x.status+")")},function(){return"распаковщик не ответил за 4 с"})]).then(function(a){'
      'b.innerHTML="<div style=\\"text-align:center;padding:8px\\">"+(im?"<img src=\\""+im.src+"\\" alt=\\"фото товара\\" style=\\"max-height:230px;max-width:100%;border-radius:6px\\">":"")+"<div>3D не загрузилось ("+why+"). "+a.join("; ")+"; проверка WebGL (только справка): "+wgl()+". <a href=\\""+u+"\\">скачать .glb</a></div></div>"})}'
      'function on(b){if(b.firstElementChild&&b.firstElementChild.tagName==="MODEL-VIEWER")return;'
      'var u=b.dataset.tel&&matchMedia("(max-width:700px)").matches?b.dataset.tel:b.dataset.src;'
      'b.innerHTML=\'<model-viewer src="\'+u+\'" \'+A+\'></model-viewer>\';'
      'var m=b.firstElementChild;m.addEventListener("error",function(){rezerv(b,u,"ошибка загрузки")});'
      'setTimeout(function(){if(b.firstElementChild===m&&!m.loaded)rezerv(b,u,"за 15 с не загрузилось")},15000);'
      'alive.push(b);while(alive.length>8){var o=alive.shift();if(o!==b)off(o)}}'
      'function off(b){b.textContent="3D-модель загружается…"}'
      'var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting)on(e.target)})},{rootMargin:"300px"});'
      'document.querySelectorAll(".mv[data-src]").forEach(function(b){io.observe(b)});'
      'function tab(k){document.querySelectorAll("section,.tabs button").forEach(function(x){x.classList.toggle("on",x.dataset.k===k)})}'
      'document.querySelectorAll(".tabs button").forEach(function(b){b.addEventListener("click",function(){history.replaceState(null,"","#"+b.dataset.k);tab(b.dataset.k);window.scrollTo(0,0)})});'
      'var h=location.hash.slice(1),first=document.querySelector(".tabs button");tab(document.querySelector(\'section[data-k="\'+h+\'"]\')?h:first.dataset.k);'
      'document.addEventListener("click",function(e){var f=e.target.closest("a.foto");if(!f)return;e.preventDefault();var d=document.createElement("div");d.id="big";'
      'd.innerHTML=\'<img alt="фото товара крупно" src="\'+f.getAttribute("href")+\'">\';d.onclick=function(ev){if(ev.target.tagName==="IMG"&&!d.classList.contains("full"))d.classList.add("full");else d.remove()};document.body.appendChild(d)});'
      '</script>')


def metka_versii(v: dict, k: dict) -> str:
    """Подпись брака версии: конвейер под перепроверкой (`brak_podpis`), версия — брак, директор не назвал его настоящим, модель сделана до метки `brak_podpis_do` (новые модели — без подписи)."""
    do = k.get('brak_podpis_do')
    return PEREPROVERKA if (k.get('brak_podpis') and v['vid'] == 'brak' and not v.get('nastoyashchij')
                            and (not do or v['kogda'] <= datetime.fromisoformat(do).timestamp())) else ''


def znachok(vid: str, metka: str = '') -> str:
    if metka and vid == 'brak':
        return f'<span class="v brak pere">{S.esc(metka.upper())}</span>'
    return f'<span class="v {"q" if vid == "?" else vid}">{SLOVA[vid]}</span>'


def _povorot_v_kopii(put: str):
    try:
        j = NP._chitat(put)[0]
        return next(((j['nodes'][i].get('extras') or {}).get('povorot') for i in NP._korni(j) if j['nodes'][i].get('name') == NP.UZEL), None)
    except (OSError, ValueError, KeyError, IndexError):
        return None


def ugol_v_plane(vv) -> int:
    """Угол габарита модели в плане, −45…44° (на сколько она повёрнута относительно осей)."""
    xz = vv[:, [0, 2]][::max(1, len(vv) // 4000)]

    def ploshchad(g: int) -> float:
        c, sn = math.cos(math.radians(g)), math.sin(math.radians(g))
        return float(np.ptp(xz @ np.array([c, -sn])) * np.ptp(xz @ np.array([sn, c])))
    return min(range(-45, 45), key=ploshchad)


def sdelana_kodom(v: dict) -> bool:
    """Зеркало, картина, ковёр — модель строит код по вырезке и размерам: она уже стоит ровно и лицом вперёд."""
    return v.get('gruppa') in ('ne3d', 'zerkalo') or '/kodom' in str(v.get('src') or '')


def _snyat_povorot(kopiya: str) -> None:
    """Копия страницы переживает сборки, а `postavit(копия, None)` прежний поворот не убирает — ставим единичный."""
    NP.postavit(kopiya, None if _povorot_v_kopii(kopiya) is None else [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])


def ugol_po_foto(yaw, zapisan, vv, syroj: str | None, obrabotannaya) -> float | None:
    """На сколько странице повернуть модель по углу с фото (`yaw` — снят по сырой форме). Фасад уже выставлен в самом файле (`zapisan` повёрнут вокруг
    вертикали) — только целыми четвертями: чтобы не развернуть второй раз и не оставить боком."""
    if yaw is None:
        return None
    v_fajle = 0.0 if zapisan is None else math.degrees(PS.yaw_iz(zapisan))
    if abs(v_fajle) > 1:
        return 90.0 * round((PO.k_kamere(yaw) - v_fajle) / 90.0)
    if yaw and obrabotannaya:
        syraya = NP.vershiny(syroj) if syroj and os.path.isfile(syroj) else None
        if syraya is None or abs((ugol_v_plane(vv) - ugol_v_plane(syraya) + 45) % 90 - 45) > 5:
            return None
    return PO.k_kamere(yaw)


def postavka_versii(v: dict, ishodnik: str = '', obrabotannaya: bool = False, kopiya: str = '') -> None:
    """Шаг «поставить» для ПОКАЗАННОГО файла: низ — по его же вершинам (`ishodnik` — файл без поворота, `kopiya` — копия на странице).
    Угол «перёд к камере» посчитан по сырой модели — обработанной он нужен, только если формовка её не поворачивала (иначе поворот накладывался
    второй раз: шкаф стоял боком и заваленный). Мягкий текстиль и сделанное кодом не поворачиваем."""
    if v.get('myagkij') or v.get('komnata') or sdelana_kodom(v) or (obrabotannaya and v.get('poza_formy')):   # поза — из кода модели или из шага forma паспорта
        v.pop('povorot', None)
        v.update(naklon=-1, opora=None, naklon_do=None)
        if kopiya:
            _snyat_povorot(kopiya)
        return
    R = PS.pravila()
    yaw = v.get('yaw_novyj', v.get('yaw'))
    est = next((x for x in (ishodnik, '' if obrabotannaya else v.get('src'), kopiya) if x and os.path.isfile(x)), '')
    if not est:
        return
    klyuch = f'{v.get("sha")}|{os.path.basename(est)}|{yaw}|{R["versiya"]}'
    if v.get('klyuch_post') != klyuch or v.get('povorot') is None:
        if est == kopiya:
            _snyat_povorot(kopiya)                                               # считаем от самого файла
        vv = NP.vershiny(est)
        if vv is None:
            v.update(povorot=None, naklon=-1, opora=None, naklon_do=None, klyuch_post=klyuch)
        else:
            zapisan = NP.zapisannyj_povorot(est)
            M, do = (np.eye(3), None) if zapisan is not None else PS.k_polu(vv, R)      # поворот уже в файле — пол не переставляем
            ugol = ugol_po_foto(yaw, zapisan, vv, v.get('src') if obrabotannaya else None, obrabotannaya)
            if ugol:
                M = PS.vokrug_y(math.radians(ugol)) @ M
            posle = NP.ugol_opory(vv @ M.T, R['opora_max_grad'])
            if posle is not None and posle > R['dovodka_grad']:
                posle = None
            v.update(pravilo=R['versiya'], povorot=np.round(M, 5).tolist(), yaw=yaw, opora=posle is not None,
                     naklon=-1 if posle is None else round(posle, 1), naklon_do=None if do is None else round(do, 1), klyuch_post=klyuch)
    if kopiya and (v.get('povorot') is None or _povorot_v_kopii(kopiya) != [round(float(x), 5) for x in np.ravel(v['povorot'])]):
        NP.postavit(kopiya, None)
        if v.get('povorot') is not None:
            NP.postavit(kopiya, v['povorot'], NP.vershiny(est))


def prinyata_glazom(v: dict) -> bool:
    return bool(v.get('odobrena')) or (v.get('vid') == 'ok' and str(v.get('proverka') or '').startswith('глазами'))


def gotovit(nomer: str, v: dict, out: str, kesh: list[str], szhimat: bool, nado: list | None = None) -> None:
    """Копия ОКОНЧАТЕЛЬНОЙ модели (обработанная, если есть, иначе сырая), поставленная на пол; `v['pokaz']` — её путь, `v['krivo']` — стоит криво."""
    with tempfile.TemporaryDirectory(prefix='str-razmer-') as td:
        _gotovit(nomer, v, out, kesh, szhimat, nado, td)


def _gotovit(nomer: str, v: dict, out: str, kesh: list[str], szhimat: bool, nado: list | None, td: str) -> None:
    from . import shag_upak as U  # noqa: PLC0415
    src = v['src']
    v.pop('razmer_mcp', None)
    f = U.mnozhitel_mcp(src, nado) if nado and syraya(v) and not obrabotannyj_fajl(v) else None
    if f:                                                                            # сырая сетка (~2 м): и копия, и постановка на пол — от копии в размере MCP
        metka = hashlib.sha256(f'{v["sha"]}|{f:.4f}'.encode()).hexdigest()[:12]
        src = U.po_mnozhitelyu(src, f, os.path.join(td, 'glb_syroy.glb'), U.po_chemu(nado))
        v['razmer_mcp'] = [round(float(f), 3), U.po_chemu(nado)]
        v['fajl'] = model_na_stranitsu(src, nomer, metka, out, kesh, szhimat)
    else:
        v['fajl'] = v.get('fajl') or model_na_stranitsu(src, nomer, v['sha'], out, kesh, szhimat)
    rel2 = v.get('gotovaya_fajl') or ''
    obr = obrabotannyj_fajl(v)
    if obr:
        rel2 = model_na_stranitsu(obr, nomer, K.sha_fayla(obr)[:12], out, kesh, szhimat) or rel2
    v['gotovaya_fajl'] = rel2
    obrabotannaya = bool(rel2) and os.path.isfile(os.path.join(out, rel2))
    rel = rel2 if obrabotannaya else v['fajl']
    v['pokaz'] = rel
    if rel and os.path.isfile(os.path.join(out, rel)):
        postavka_versii(v, obr if obrabotannaya else src, obrabotannaya, os.path.join(out, rel))
    v['tel_fajl'] = ''
    if obrabotannaya and v.get('tel') and os.path.isfile(v['tel']):
        v['tel_fajl'] = rel2[:-4] + '-tel.glb'
        dst = os.path.join(out, v['tel_fajl'])
        if not os.path.exists(dst):
            shutil.copyfile(v['tel'], dst)
        NP.postavit(dst, None)
        if v.get('povorot') is not None:
            NP.postavit(dst, v['povorot'], NP.vershiny(obr))
    v['krivo'] = (v.get('naklon') or 0) > PS.pravila()['brak_grad'] and v.get('vid') != 'ok' and not v.get('odobrena')
    proverit_krivo(v, out)


def proverit_krivo(v: dict, out: str) -> None:
    """`v['krivo_avto']` — чем показанная модель кривая (`krivo.py`). Замер помнится по копии и повороту. «Годен» человека снимает пометку, только если сказан
    уже после появления проверки (`glaz_posle`): прежние «годен» наклона не видели (TG 2919–2928)."""
    v['krivo_avto'], v['krivo_net_zamera'], v['krivo_goden'] = [], False, ''
    # по самому файлу, а не по копии с доворотом страницы (директор 14.12); копия — только когда файла уже нет
    put = next((p for p in (obrabotannyj_fajl(v), v.get('src'), os.path.join(out, v.get('pokaz') or '')) if p and os.path.isfile(p)), '')
    if not v.get('pokaz') or not put or v.get('myagkij') or v.get('komnata') or sdelana_kodom(v):
        return
    R = KR.pravila()
    st = os.stat(put)
    klyuch = f'{put}|{st.st_size}|{st.st_mtime_ns}|{R["versiya"]}'
    if v.get('krivo_klyuch') != klyuch or not v.get('krivo_zamer'):
        v.update(krivo_zamer=KR.izmerit(put, R), krivo_klyuch=klyuch)
    if not (v.get('odobrena') and str(v.get('resheno') or '') >= R['glaz_posle']):
        if v['krivo_zamer'].get('oshibka'):
            v.update(krivo_net_zamera=True, krivo_klyuch=None)          # в следующий раз мерим заново
        else:
            v['krivo_avto'] = KR.prichiny(v['krivo_zamer'], R)
            if v['krivo_avto'] and v.get('odobrena'):                  # «годен» есть, а пометка стоит — сказать почему, иначе «страница его не видит»
                kogda = f'сказан {v["resheno"]}, до проверки «криво»' if v.get('resheno') else 'записан без времени (нет kogda)'
                v['krivo_goden'] = f'«Годен» уже есть, но {kogda}: посмотреть по листу с поворотом и записать «годен» с kogda.'


def podpis_razmera(v: dict, pasport: dict | None = None) -> str:
    """Подпись модели, у которой размер подогнан множителем (сырая форма без постановки): у копии страницы — из `_gotovit`, у файла упаковки — из записи upak."""
    x = v.get('razmer_mcp')
    if not x and v.get('iz_pasporta') and obrabotannyj_fajl(v):
        x = next((z.get('chisla', {}).get('razmer_mcp') for z in (pasport or {}).get('shagi') or [] if z.get('imya') == 'upak'), None)
    return f'<div class=help><b>размер подогнан по {x[1]} MCP ×{x[0]:g} — сырая форма</b></div>' if x else ''


def podpis_postavki(v: dict) -> str:
    """Подпись о постановке. Принятую (vid ok) браком не называет; «проверено глазом» — только если смотрел человек."""
    if v.get('krivo_avto'):
        zagolovok = 'Криво' if v.get('vid') == 'brak' else 'На проверке: криво'
        hvost = f'. {v["krivo_goden"]}' if v.get('krivo_goden') and v.get('vid') != 'brak' else ''
        return f'<div class=help><b>{zagolovok}</b> — {", ".join(v["krivo_avto"])}{hvost}</div>'
    if v.get('krivo_net_zamera'):
        return '<div class=help>наклон не измерен — проверить глазом</div>'
    R = PS.pravila()
    ok = v.get('vid') == 'ok'
    glaz = 'проверено глазом' if ok and str(v.get('proverka') or '').startswith('глазами') else 'проверить глазом'
    if v.get('opora') is False:
        return f'<div class=help>опора не определена (середина модели мимо основания) — {glaz}</div>'
    if v.get('naklon', 0) > R['brak_grad']:
        if ok:
            return f'<div class=help>наклон {round(v["naklon"])}° — {glaz}</div>'
        return f'<div class=help><b>Низ не выровнен</b> (модель наклонена на {round(v["naklon"])}°) — брак формы</div>'
    if (v.get('naklon_do') or 0) > R['proverit_grad']:
        return f'<div class=help>повёрнута до пола на {round(v["naklon_do"])}° — больше обычной позы камеры, {glaz}</div>'
    return ''


NE_POSTAVLENA = 'Не поставлена: размер и поворот ей ещё не задавали, показана как есть.'
MODELI_NET = 'Модели нет.'
MODELI_NET_ZNACHOK = 'МОДЕЛИ НЕТ'
BEZ_KRASKI = 'Покраски нет — это только форма.'
BEZ_KRASKI_ZNACHOK = 'ПОКРАСКИ НЕТ'


def syraya(v: dict) -> bool:
    """Сырая сетка нейросети без размера и поворота — на странице показывается с пометкой (директор 13.12, TG 2683/2684: публиковать всё, не прятать).
    Коробки, картины и модели кодом не в счёт."""
    src = str(v.get('src') or '')
    if v.get('zapas') or v.get('gruppa') == 'ne3d' or '/kodom' in src:
        return False
    if v.get('postavlena') is False:
        return True
    return src.endswith('glb_syroy.glb') and not (v.get('postavlena') or v.get('forma') or v.get('gotovaya'))


def stroka(nomer: str, t: dict, imya: str, out: str, kesh: list[str], szhimat: bool, metka: str = '', peredelok: int = 0) -> str:
    """Карточка: фото товара + одна окончательная модель + пометка «годен / брак: почему / на проверке»."""
    vidimye = pokazat(t)
    vid = vid_tovara(vidimye)
    foto, krupno = foto_na_stranitsu(t.get('foto'), nomer, out, t.get('original'))
    pic = f'<a class=foto href="{krupno}"><img src="{foto}" alt="фото товара — нажмите, чтобы увеличить" loading=lazy></a>' if foto else '<div class=help>фото нет</div>'
    model, pochemu = '', t['pochemu']
    if vidimye:
        v = vidimye[-1]
        pochemu = v['pochemu']
        if promezhutochnaya(v):
            pochemu = 'Брак / не дошёл: покраски нет.' + (f' Форма: {pochemu}' if v['vid'] == 'brak' else '')
        rel = v.get('pokaz') or ''
        tel = f' data-tel="{v["tel_fajl"]}"' if rel and v.get('tel_fajl') else ''
        mv = f'<div class=mv data-src="{rel}"{tel}>3D-модель загружается…</div>' if rel else '<div class=mv>модель ещё готовится</div>'
        glazami = f'<div class=help>проверка: {S.esc(v["proverka"])}</div>' if str(v.get('proverka') or '').startswith('глазами') else ''
        syr = f'<div class=help><b>{NE_POSTAVLENA}</b></div>' if syraya(v) else ''
        golo = f'<div class=help><b>{BEZ_KRASKI}</b></div>' if v.get('bez_kraski') else ''
        model = f'<div class=ver>{podpis_postavki(v)}{glazami}{golo}{syr}{podpis_razmera(v, t.get("pasport"))}{mv}</div>'
        if v.get('zapas'):                        # кубов нет: пустая карточка с причиной
            model = f'<div class=ver><div class=help><b>{MODELI_NET}</b></div></div>'
    slovo = 'Брак: ' if vid == 'brak' and not (vidimye and promezhutochnaya(vidimye[-1])) else ''
    znak = znachok(vid, metka)
    if peresobrat(vidimye):
        model, slovo, vid, znak = '', '', 'net', '<span class="v net">ПЕРЕСОБРАТЬ</span>'
    if bez_modeli(vidimye):                       # это не модель товара: значок говорит, чего нет; брак формы остаётся в причине
        slovo = 'Брак: ' if vidimye[-1]['vid'] == 'brak' else ''
        vid, znak = 'net', f'<span class="v net">{MODELI_NET_ZNACHOK if korobka(vidimye) else BEZ_KRASKI_ZNACHOK}</span>'
    if str(pochemu).startswith('Форма отклонена'):   # надпись сама говорит, что это брак: «Брак: Форма отклонена: …» не пишем
        slovo = ''
    pas = t.get('pasport')
    brak = (vidimye and vidimye[-1]['vid'] == 'brak') or vid == 'brak' or (vid == 'net' and pas and PV.pervyj_otkaz(pas))
    if peredelok >= PV.MAX_PEREDELOK and vid not in ('ok', 'zhdet_dir') and brak:     # владелец TG 3586: больше не переделываем — причина на виду
        if not pochemu and t['popytki']:
            pochemu = prichina_otkaza(t['popytki'][-1])
        slovo = f'Брак окончательный (переделок {peredelok}): '
    return (f'<div class=row data-n="{S.esc(nomer)}" data-v="{vid}"><div class=h><b>{S.esc(imya or nomer)}</b>{znak}</div>'
            f'<div class=why>{slovo}{S.esc(pochemu)}</div><div class=pair>{pic}{model}</div></div>')


def chitat_pamyat(out: str) -> dict:
    d = S.chitat_json(os.path.join(out, 'versii.json'))
    return d if isinstance(d, dict) else {}


def zapisat_zamenoj(put: str, tekst: str) -> None:
    with open(put + '.new', 'w', encoding='utf-8') as f:
        f.write(tekst)
    os.replace(put + '.new', put)


def chitat_peredy(maski) -> dict:
    """{sha версии: угол вокруг вертикали, градусы} из записей прогона «перёд к камере» (`pered` в настройке); не решённый перёд не берём."""
    out = {}
    for put in razvernut(maski):
        try:
            with open(put, encoding='utf-8') as f:
                z = json.load(f)
        except (OSError, ValueError):
            continue
        if z.get('sha') and z.get('pered') and z.get('yaw_grad') is not None:
            out[z['sha']] = round(PO.k_kamere(float(z['yaw_grad'])), 1)
    return out


NOMER_SPISKA = re.compile(r'(?<!\d)(\d{4,6})[:_](\d{10,25})(?!\d)')


def chitat_spisok(put) -> list[str]:
    """Список товаров цели («112923:…» по строке)."""
    if not put:
        return []
    try:
        with open(os.path.expanduser(put), encoding='utf-8') as f:
            return [m.group(1) + ':' + m.group(2) for m in map(NOMER_SPISKA.search, f) if m]
    except OSError:
        return []


def schet_spiska(spisok: list[str], tovary: dict, vidy: dict | None = None, reshenie=None, statusy: dict | None = None,
                 peredelki: dict | None = None) -> dict:
    """Счётчик по списку: у скольких товаров есть модель и с какой пометкой; «кодом» — модель построена не нейросетью."""
    out = dict(modelej=0, goden=0, zhdet_dir=0, brak=0, proverka=0, bez_mashin=0, kodom=0, nedostayet=[], prichiny={}, zhdet={}, zabytye={}, okonchatelno=0)
    for n in spisok:
        t = tovary.get(n)
        vidimye = pokazat(t) if t else []
        znachok = ((vidy or {}).get(n) or vid_tovara(vidimye)) if vidimye else ''
        pas = (t or {}).get('pasport')
        if znachok != 'ok' and (znachok == 'brak' or (pas and PV.pervyj_otkaz(pas))):   # брак — и тот, у которого из-за него нет модели
            sdelano = (peredelki or {}).get(n, 0)
            out['okonchatelno'] += sdelano >= PV.MAX_PEREDELOK
            chego = SB.zabytyj(pas, (statusy or {}).get(n), sdelano)
            if chego:
                out['zabytye'][n] = chego
        if not vidimye or bez_modeli(vidimye) or peresobrat(vidimye):
            out['nedostayet'].append(n)
            prichina = vidimye[-1].get('pochemu') if vidimye else (t.get('pochemu') if t else 'Не дошёл: в этом конвейере ещё не запускали.')
            out['prichiny'][n] = ' '.join(str(prichina or '').split())              # одна строка без TAB
            out['bez_mashin'] += out['prichiny'][n].startswith(BEZ_MASHIN)
            continue
        out['modelej'] += 1
        vid = (vidy or {}).get(n) or vid_tovara(vidimye)
        vid = 'goden' if vid == 'ok' else vid if vid in ('brak', 'zhdet_dir') else 'proverka'
        if vid == 'proverka' and str(vidimye[-1].get('pochemu') or '').startswith(BEZ_MASHIN):
            vid = 'bez_mashin'
        out[vid] += 1
        if vid == 'proverka':
            chego = zhdet_chego(t)
            out['zhdet'][chego] = out['zhdet'].get(chego, 0) + 1
        out['kodom'] += '/kodom' in str(vidimye[-1].get('src') or '')
    out['ne_doshel'] = len(out['nedostayet'])
    out['zabyto'] = len(out['zabytye'])
    out['net_klyucha'] = sum(any(z.get('imya') == 'forma' and K.net_klyucha(z) for z in (tovary.get(n) or {}).get('pasport', {}).get('shagi') or []) for n in spisok)
    out['potolok'] = sum(any(str(z.get('prichina') or '').startswith(K.PRICHINA_POTOLOK) and z.get('status') == 'ne_provereno'
                             for z in ((tovary.get(n) or {}).get('pasport') or {}).get('shagi') or []) for n in spisok)
    out['stoit'] = sum(bool((tovary.get(n) or {}).get('stoit')) for n in spisok)
    kraska = [z.get('chisla') or {} for n in spisok for z in ((tovary.get(n) or {}).get('pasport') or {}).get('shagi') or []
              if z.get('imya') == 'gen' and z.get('status') == 'ne_provereno' and (z.get('chisla') or {}).get('bez_kraski_raz')]
    out['zhdet_kraski'] = len(kraska)                                         # покраска не вернула модель: ждёт, не брак (otvet-68/69)
    out['ne_plachu'] = {}
    for ch in kraska:
        if ch.get('ne_plachu'):
            klass = ch.get('upalo') or 'класс не записан'
            out['ne_plachu'][klass] = out['ne_plachu'].get(klass, 0) + 1
    out['dorogi'] = DG.vosklicaniya(DG.dorogi([t['pasport'] for t in tovary.values() if t.get('pasport')], reshenie), S.SHAG_RU)
    return out


def zhdet_chego(t: dict) -> str:
    """Чего ждёт товар «на проверке»: 'glaz' — взгляда человека, 'pasport' — у показанной модели нет паспорта, иначе имя первого незачтённого шага."""
    v = pokazat(t)[-1]
    if PREZHNYAYA in str(v.get('pochemu') or '') or str(v.get('proverka') or '').startswith('глазами'):
        return 'glaz'
    if not v.get('iz_pasporta') or not t.get('pasport'):
        return 'pasport'
    if v.get('postavlena') is False:
        return 'forma'
    zamena = K.zamenennye(t['pasport'].get('shagi') or [])
    z = next((z for z in t['pasport'].get('shagi') or [] if not K.zachten(z.get('imya'), z, zamena)), None)
    if z is None or zhdet_glaza(z):
        return 'glaz'
    return z['imya']


def stroka_zhdet(zhdet: dict) -> str:
    """Разбивка «на проверке»; сумма чисел — все «на проверке»."""
    shagi = [(k, zhdet[k]) for k in S.SHAG_RU if zhdet.get(k)]                  # порядок конвейера — строки разных часов сравнимы
    shagi += sorted((k, n) for k, n in zhdet.items() if k not in ('glaz', 'pasport', *S.SHAG_RU))   # незнакомый шаг не теряется из суммы
    chasti = [f'ждёт глаза {zhdet["glaz"]}'] if zhdet.get('glaz') else []
    if shagi:
        chasti.append(f'ждёт шага {sum(n for _, n in shagi)}: ' + ', '.join(f'{S.SHAG_RU.get(k, k)} {n}' for k, n in shagi))
    if zhdet.get('pasport'):
        chasti.append(f'без паспорта {zhdet["pasport"]}')
    return f' ({"; ".join(chasti)})' if chasti else ''


def stroka_scheta(key: str, s: dict, vsego: int) -> str:
    return (f'к{key.lstrip("k")} {s["modelej"]}/{vsego} · годен {s["goden"]} · ждёт глаза директора {s["zhdet_dir"]} · брак {s["brak"]} · на проверке {s["proverka"]}{stroka_zhdet(s.get("zhdet") or {})} '
            f'· не дошёл {s["ne_doshel"]} · кодом {s["kodom"]}' + ''.join(f' · {x}' for x in s.get('dorogi') or [])
            + (f' · ❗ {K.NET_KLYUCHA}: форма не проверена у {s["net_klyucha"]}' if s.get('net_klyucha') else '')
            + (f' · ❗ не дошёл: машин не было {s["bez_mashin"]}' if s.get('bez_mashin') else '')
            + (f' · ждут покраски {s["zhdet_kraski"]}' + (f'; ❗ сам больше не плачу {sum(s["ne_plachu"].values())} (по классам сбоя: '
               + ', '.join(f'{a} {b}' for a, b in sorted(s['ne_plachu'].items())) + ')' if s.get('ne_plachu') else '') if s.get('zhdet_kraski') else '')
            + (f' · ❗ стоит: потолок папки {s["potolok"]}' if s.get('potolok') else '')          # товары ждут денег прогона — обход должен это видеть
            + (f' · ❗ форма прошла, следующий шаг не начат больше часа: {s["stoit"]}' if s.get('stoit') else '')
            + (f' · ❗ брак без переделки и без причины: {s["zabyto"]}' if s.get('zabyto') else '')
            + (f' · брак окончательный, переделки исчерпаны: {s["okonchatelno"]}' if s.get('okonchatelno') else ''))


def pisat_schet(papka: str, scheta: dict, vsego: int) -> None:
    """`schet.txt` (строка на конвейер) и `nedostayet-kN.txt` (`номер<TAB>причина`) — их читают обход директора и прогоны.
    Товар «не дошёл» без причины — падение: молча терять его нельзя."""
    bez = [f'{key}: {n}' for key, s in scheta.items() for n in s['nedostayet'] if not s['prichiny'].get(n)]
    if bez:
        raise ValueError(f'не дошёл без причины ({len(bez)}): ' + ', '.join(bez[:10]))
    os.makedirs(papka, exist_ok=True)
    for key, s in scheta.items():
        zapisat_zamenoj(os.path.join(papka, f'nedostayet-{key}.txt'), ''.join(f'{n}\t{s["prichiny"][n]}\n' for n in s['nedostayet']))
        zapisat_zamenoj(os.path.join(papka, f'zabyto-{key}.txt'), ''.join(f'{n}\t{p}\n' for n, p in s.get('zabytye', {}).items()))
    zapisat_zamenoj(os.path.join(papka, 'schet.txt'), ''.join(stroka_scheta(k, s, vsego) + '\n' for k, s in scheta.items()))


def stroka_dorog(tovary: dict, reshenie=None, obyavleny: list | None = None) -> str:
    pasporta = [t['pasport'] for t in tovary.values() if t.get('pasport')]
    return DG.stroka(DG.dorogi(pasporta, reshenie, obyavleny), DG.net_dorogi(pasporta)) if pasporta else 'Дороги: не проверены — прогонов с паспортами нет.'


def sobrat(nastrojka: dict, out: str, szhimat: bool = True, tolko_novye: bool = False) -> dict:
    """Пишет `out/index.html` (+ foto/, modeli/, versii.json). `tolko_novye` — сжимать лишь самую новую модель товара (быстрый первый проход).
    → {ключ вкладки: {всего, моделей, версий, не_сжато, ok, proverka, brak, ?, net}}."""
    os.makedirs(out, exist_ok=True)
    pometit_obshchie(nastrojka)
    for k in nastrojka['konvejery']:
        nichi = sum(not z.get('k') for z in chitat_stroki(razvernut(k['obshchie_itogi'])))
        if nichi:
            print(f'❗ {k["klyuch"]}: строк без «k» в общем файле решений — {nichi}, не учтены', flush=True)
    kart = S.chitat_kartochki(razvernut(nastrojka.get('kartochki')))
    kesh = razvernut(nastrojka.get('kesh'))
    pamyat = chitat_pamyat(out)
    sha = Otpechatki(pamyat.get('sha') or {})
    privyazki = pamyat.get('privyazki') or {}
    chuzhie = chuzhie_resheniya(nastrojka['konvejery'])
    vkladki = [(k, tovary_konvejera(k, kart, sha, (pamyat.get('pomnim') or {}).get(k['klyuch']) or {}, privyazki.setdefault(k['klyuch'], {}), out,
                                    chuzhie[k['klyuch']]))
               for k in nastrojka['konvejery']]
    peredy = chitat_peredy(nastrojka.get('pered'))
    for _, tovary in vkladki:
        for t in tovary.values():
            for s, v in t['versii'].items():
                if s in peredy:
                    v['yaw_novyj'] = peredy[s]
    obshchie_foto = {}
    for _, tovary in vkladki:
        for n, t in tovary.items():
            if t.get('foto'):
                obshchie_foto.setdefault(n, t['foto'])
    imya = lambda n: (kart.get(n) or {}).get('name') or ''  # noqa: E731
    if szhimat:                                                                      # сперва новые модели всех товаров: их ждут первыми
        for _, tovary in vkladki:
            for n, t in tovary.items():
                if pokazat(t) and not peresobrat(pokazat(t)):
                    v = pokazat(t)[-1]
                    try:
                        model_na_stranitsu(v['src'], n, v['sha'], out, kesh, True)
                    except FileNotFoundError as e:
                        propal('сжатие', n, e)
    foto_kesh = nastrojka.get('foto_mcp') and os.path.expanduser(nastrojka['foto_mcp'])
    if foto_kesh:
        vse = [n for _, tovary in vkladki for n in tovary]
        try:
            FM.dokachat(vse, foto_kesh)
        except Exception as e:  # noqa: BLE001  без оригиналов страница всё равно собирается
            print('оригиналы фото не скачаны:', repr(e)[:200], flush=True)
        for _, tovary in vkladki:
            for n, t in tovary.items():
                t['original'] = FM.original(n, foto_kesh)
    spisok = chitat_spisok(nastrojka.get('spisok'))
    statusy = SB.chitat(razvernut(nastrojka.get('peredelka_status')))
    papki = razvernut([m for k in nastrojka['konvejery'] for m in k.get('progony') or []])
    peredelki = {n: PV.peredelok(*SCH.pasporta_tovara(n, papki)) for n in spisok or []}   # предел переделок — на товар по всем конвейерам
    scheta = {}
    itog, knopki, sekcii, pomnim = {}, [], [], {}
    for k, tovary in vkladki:
        key = k['klyuch']
        spisok_k = [] if k.get('bez_spiska') else spisok                              # «К5.1»: только то, что реально прошло новой покраской, без «не дошёл» по списку 75
        for n in spisok_k:                                                             # каждый товар цели виден в каждом конвейере: не дошёл — так и написано
            if n not in tovary:
                tovary[n] = dict(pustoj_tovar(), pochemu='Не дошёл: в этом конвейере ещё не запускали.', original=FM.original(n, foto_kesh) if foto_kesh else None)
        for n, t in tovary.items():
            t['foto'] = t.get('foto') or obshchie_foto.get(n)
        for n, t in tovary.items():
            for v in t['versii'].values():
                v['myagkij'] = NP.myagkij(imya(n))
                v['metka'] = metka_versii(v, k)
            for v in pokazat(t):
                if v.get('bez_dozalivki') or v.get('zapas'):                                    # не показываем — и не сжимаем
                    v.update(pokaz='', tel_fajl='', krivo=False)
                    continue
                try:
                    gotovit(n, v, out, kesh, szhimat and not tolko_novye, mery(t))
                except FileNotFoundError as e:                                                 # одна карточка «модель ещё готовится», остальные — как есть
                    propal('карточка', n, e)
                    v.update(pokaz='', tel_fajl='', krivo=False)
        metka = lambda n: (pokazat(tovary[n])[-1].get('metka') or '') if pokazat(tovary[n]) and vid_tovara(pokazat(tovary[n])) == 'brak' and not pokazat(tovary[n])[-1].get('krivo') and not promezhutochnaya(pokazat(tovary[n])[-1]) else ''  # noqa: E731
        vidy = {n: 'net' if bez_modeli(pokazat(t)) else vid_tovara(pokazat(t)) for n, t in tovary.items()}   # без модели — в конце списка
        ryady = sorted(tovary.items(), key=lambda x: (VIDY.index(vidy[x[0]]), imya(x[0]) or x[0]))
        s_modelyu = [(n, t) for n, t in ryady if pokazat(t)]
        bez = [(n, t) for n, t in ryady if not pokazat(t)]
        pustye = {n for n, t in s_modelyu if bez_modeli(pokazat(t))}
        golye = sum(not korobka(pokazat(tovary[n])) for n in pustye)
        skrytye = sum(peresobrat(pokazat(t)) for _, t in s_modelyu)
        est = len(s_modelyu) - len(pustye) - skrytye
        schet = {v: sum(x == v and n not in pustye for n, x in vidy.items()) for v in VIDY}
        schet['net'] += len(pustye)
        perepr = sum(bool(metka(n)) for n in tovary)
        html_ryady = [stroka(n, t, imya(n), out, kesh, szhimat and not tolko_novye, metka(n), peredelki.get(n, 0)) for n, t in s_modelyu]
        versii = [v for _, t in s_modelyu for v in pokazat(t) if not (v.get('bez_dozalivki') or v.get('zapas'))]
        itog[key] = dict(schet, перепроверяем=perepr, всего=len(tovary), моделей=est, версий=len(versii), не_сжато=sum(not v.get('pokaz') for v in versii))
        pomnim[key] = {n: {s: {a: v[a] for a in ZAPOMINAT if a in v} for s, v in t['versii'].items() if v.get('fajl')} for n, t in tovary.items() if t['versii']}
        from . import reshenie_cheloveka as RC                       # лениво: тот сам берёт правила привязки у страницы
        reshenie = RC.dlya_dorog(key, nastrojka)
        stroka75 = ''
        if spisok_k:
            scheta[key] = schet_spiska(spisok_k, tovary, vidy, reshenie, {n: z for (kl, n), z in statusy.items() if kl == key}, peredelki)
            itog[key]['iz_spiska'] = {a: b for a, b in scheta[key].items() if a not in ('nedostayet', 'prichiny', 'zabytye')}
            stroka75 = f'<div class=sum>Из списка: {S.esc(stroka_scheta(key, scheta[key], len(spisok_k)))}</div>'
        knopki.append(f'<button type=button data-k={key}>{S.esc(k["nazvanie"])} ({est})</button>')
        telo = (stroka75 + f'<div class=sum>Товаров с моделью: {est} · годен {schet["ok"]} · ждёт глаза директора {schet["zhdet_dir"]} · на проверке {schet["proverka"]} · брак {schet["brak"]}'
                + (f' · без модели {schet["net"]}' + (f' (из них форма без покраски {golye})' if golye else '') if schet['net'] else '')
                + (f' · пересобрать {skrytye}' if skrytye else '') + '</div>'
                + (f'<div class=help>{S.esc(k["pro"])}</div>' if k.get('pro') else '')
                + f'<div class=sum>{S.esc(stroka_dorog(tovary, reshenie, k.get('dorogi')))}</div>'                        # чек-лист п.12: оборванная дорога видна, пока не починена
                + (''.join(html_ryady) or '<p>Моделей пока нет — появятся здесь сами после прогона.</p>'))
        if bez:
            telo += (f'<details><summary>Без модели — {tovarov(len(bez))} (почему)</summary>'
                     + ''.join(stroka(n, t, imya(n), out, kesh, szhimat, metka(n), peredelki.get(n, 0)) for n, t in bez) + '</details>')
        sekcii.append(f'<section data-k={key}>{telo}</section>')
    now = datetime.now(ZoneInfo('Europe/London')).strftime('%d.%m %H:%M')
    html = (f'{S.HEAD}<title>Конвейеры 3D-моделей</title><style>{CSS}</style></head><body><h1>Конвейеры 3D-моделей</h1>'
            f'<div class=help>Обновлено {now} (Лондон). «Годен» — только решение директора или владельца; где программа ошибок не нашла, а человек не смотрел — «ждёт глаза директора». «Брак» ставит человек; у конвейера 5 замечание программы — пометкой «на проверке», у прежних (1–4) — ещё и по проверкам программы, если рядом нет решения человека. '
            f'На каждый товар — одна последняя модель. Модель крутится сама; пальцем или мышью — повернуть.</div>'
            f'<div class=tabs>{"".join(knopki)}</div>{"".join(sekcii)}{S.VIEWER}{JS}</body></html>')
    zapisat_zamenoj(os.path.join(out, 'versii.json'), json.dumps({'sha': sha.novye, 'pomnim': pomnim, 'privyazki': privyazki}, ensure_ascii=False))
    zapisat_zamenoj(os.path.join(out, 'index.html'), html)
    if spisok and nastrojka.get('schet_papka'):
        shtatnaya = os.path.expanduser(nastrojka.get('shtatnaya') or '')         # проверочная сборка пишет счёт к себе: обход и прогоны читают только штатный
        svoya = not shtatnaya or os.path.realpath(out) == os.path.realpath(shtatnaya)
        pisat_schet(os.path.expanduser(nastrojka['schet_papka']) if svoya else out, scheta, len(spisok))
    if not tolko_novye:                          # быстрый первый проход сжал не всё — чистить только после полного
        ubrat_lishnie_modeli(out)
    return itog


SSYLKA_MODELI = re.compile(r'modeli/([^"\'\s<>()?#&|\\]+)')       # «|» — ключи кэша вида «…/modeli/x.glb|размер|время»


def nuzhnye_modeli(out: str) -> set[str]:
    """Имена файлов `modeli/`, на которые ссылается страница (`index.html`) или её память версий (`versii.json`: pomnim, privyazki)."""
    nuzhno = set()
    for imya in ('index.html', 'versii.json'):
        p = os.path.join(out, imya)
        if os.path.isfile(p):
            with open(p, encoding='utf-8') as f:
                nuzhno |= set(SSYLKA_MODELI.findall(f.read()))
    return nuzhno


def lishnie_modeli(out: str) -> list[str] | None:
    """Копии в `modeli/` без ссылок со страницы и из памяти версий. None — чистить нельзя: страница без единой модели
    (сборки ещё не было или она сломалась) или страница ссылается на копию, которой нет, — ссылкам тогда не верим."""
    papka = os.path.join(out, 'modeli')
    if not os.path.isdir(papka):
        return None
    est = {f for f in os.listdir(papka) if os.path.isfile(os.path.join(papka, f))}
    nuzhno = nuzhnye_modeli(out)
    if not nuzhno or not nuzhno <= est:
        return None
    return sorted(est - nuzhno)


def ubrat_lishnie_modeli(out: str) -> list[str]:
    """Убирает копии моделей прошлых сборок, на которые никто не ссылается (диск прода, директор 21.12): на сайт `modeli` уходит
    с --delete, и уберётся там тоже. Показанное однажды страница помнит в versii.json — такие копии остаются."""
    lishnie = lishnie_modeli(out)
    if lishnie is None:
        print('modeli: не чищу — ссылок нет или ссылка без файла', flush=True)
        return []
    for f in lishnie:
        os.remove(os.path.join(out, 'modeli', f))
    if lishnie:
        print(f'modeli: убрано копий без ссылок {len(lishnie)}', flush=True)
    return lishnie


def publikovat(out: str, sayt: dict, run=subprocess.run) -> None:
    """Дописывает и обновляет файлы своей папки на сайте. Страница — отдельной передачей после моделей и фото:
    внутри одной передачи rsync сортирует имена, и index.html ушёл бы раньше моделей, на которые ссылается.
    Последним — `modeli/` с --delete (только эта папка): на сайте уходят копии, убранные здесь; уже после новой страницы,
    чтобы прежняя страница не осталась без моделей. Чистить нельзя (`lishnie_modeli` → None) — без --delete."""
    host, papka = sayt['host'], sayt['papka']
    ssh = 'ssh -o BatchMode=yes'
    run([*ssh.split(), host, f'mkdir -p {papka}'], check=True)
    for chto in (('modeli', 'foto'), ('index.html',)):
        est = [p for p in (os.path.join(out, x) for x in chto) if os.path.exists(p)]
        if est:
            run(['rsync', '-a', '-e', ssh, *est, f'{host}:{papka}/'], check=True)
    if lishnie_modeli(out) is not None:
        run(['rsync', '-a', '--delete', '-e', ssh, os.path.join(out, 'modeli') + '/', f'{host}:{papka}/modeli/'], check=True)
    run([*ssh.split(), host, f'chmod -R a+rX {papka}'], check=True)


def otpechatok(nastrojka: dict) -> tuple:
    """Что изменилось в источниках: пути и время паспортов, моделей и решений."""
    puti = []
    for k in nastrojka['konvejery']:
        puti += [p for d in razvernut(k.get('progony')) for p in glob.glob(os.path.join(d, '*', 'pasport.json'))]
        puti += razvernut(k.get('modeli')) + razvernut(maski_itogov(k)) + razvernut(k.get('pereschet'))
        puti += razvernut((k.get('komnata') or {}).get('zapisi'))
    puti += razvernut(nastrojka.get('pered')) + razvernut([nastrojka.get('spisok') or '']) + razvernut(nastrojka.get('peredelka_status'))
    vozrast = time.time() - MOLODOJ
    est = tuple(sorted((p, os.path.getmtime(p)) for p in puti if os.path.exists(p) and (not p.endswith('.glb') or os.path.getmtime(p) <= vozrast)))
    # паспорт перешагнул час без записи — тоже перемена: при вставшем конвейере файлы не меняются, а ❗ «не начат больше часа» должен появиться
    starye = sum(t < time.time() - ZASTRYAL_S for p, t in est if p.endswith('pasport.json'))
    return (*est, ('паспортов старше часа', starye))


def otmetit_sboj(out: str, raz: int) -> None:
    """Сборка не проходит раз за разом (советник 58): ❗ в строку к1 страницы на диске — обход берёт хвост этой строки как есть. На сайт отметка не уходит,
    удачная сборка пишет страницу заново. Время файла не трогаем: по нему обход отдельно видит, что страница старая."""
    put = os.path.join(out, 'index.html')
    try:
        bylo = os.stat(put)
        with open(put, encoding='utf-8') as f:
            tekst = f.read()
    except OSError:
        return                                                                      # страницы нет вовсе — обход сам скажет «нет чисел страницы»
    otmetka = f' · ❗ сборка страницы не проходит {raz} раз подряд (journalctl --user -u remlab-stranica-konvejerov)'
    tekst = re.sub(r' · ❗ сборка страницы не проходит [^<\n]*', '', tekst)
    tekst, n = re.subn(r'(Из списка: к\d+ [^<\n]+)(</div>)', lambda m: m[1] + otmetka + m[2], tekst, count=1)
    if n:
        zapisat_zamenoj(put, tekst)
        os.utime(put, ns=(bylo.st_atime_ns, bylo.st_mtime_ns))


def sledit(a, run=subprocess.run, spat=time.sleep) -> None:
    """Каждые `a.sledit` минут: источники изменились — пересобрать отдельным запуском под heavy-slot (сам сторож слот не держит)."""
    cmd = [*([] if getattr(a, 'bez_slota', False) else SLOT), sys.executable, '-m', 'tools.scout.konveyer.stranica_konvejerov', '--vyhod', os.path.abspath(a.vyhod), '--nastrojka', os.path.abspath(a.nastrojka)]
    cmd += ['--bez-szhatiya'] * a.bez_szhatiya + ['--publikovat'] * a.publikovat
    konec, byl, sboev = time.time() + a.chasov * 3600, None, 0
    while time.time() <= konec:
        try:
            with open(a.nastrojka, encoding='utf-8') as f:
                est = otpechatok(json.load(f))
            if est != byl:
                byl = est if run(cmd, cwd=REPO).returncode == 0 else None
                sboev = 0 if byl is not None else sboev + 1
                if byl is None:
                    print(f'сборка не прошла (подряд: {sboev}) — повторю на следующей проверке', flush=True)
                if sboev >= 2:
                    otmetit_sboj(a.vyhod, sboev)
        except (OSError, ValueError) as e:                                          # файл решений или настройки пишут прямо сейчас
            byl = None
            print(f'сбой проверки: {type(e).__name__}: {e}', flush=True)
        spat(a.sledit * 60)


@contextlib.contextmanager
def zamok(out):
    """Одна сборка папки вывода за раз: вторая ждёт первую (пишут одни и те же файлы и выкладывают их)."""
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, '.zamok'), 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python3 -m tools.scout.konveyer.stranica_konvejerov', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--vyhod', required=True)
    ap.add_argument('--nastrojka', default=NASTROJKA)
    ap.add_argument('--bez-szhatiya', action='store_true', help='тяжёлые модели без готовой копии пока не сжимать (быстрая первая версия)')
    ap.add_argument('--publikovat', action='store_true')
    ap.add_argument('--sledit', type=int, help='пересобирать при изменении источников, проверяя каждые МИН минут')
    ap.add_argument('--chasov', type=float, default=8.0)
    ap.add_argument('--bez-slota', action='store_true', help='сборка сторожа без heavy-slot (директор 13.12): страница лёгкая и не должна ждать очереди')
    a = ap.parse_args(argv)
    if a.sledit:
        sledit(a)
        return 0
    with open(a.nastrojka, encoding='utf-8') as f:
        nastrojka = json.load(f)
    with zamok(a.vyhod):
        for tolko_novye in ((False,) if a.bez_szhatiya else (True, False)):              # новые модели — на сайт, не дожидаясь сжатия прежних
            print(json.dumps(sobrat(nastrojka, a.vyhod, not a.bez_szhatiya, tolko_novye), ensure_ascii=False), flush=True)
            if a.publikovat:
                publikovat(a.vyhod, nastrojka['sayt'])
                print('опубликовано:', nastrojka['sayt']['url'], datetime.now(ZoneInfo('Europe/London')).strftime('%H:%M'), flush=True)
    return 0

if __name__ == '__main__':
    sys.exit(main())
