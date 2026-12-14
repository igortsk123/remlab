"""Отпечаток зависимостей бесплатного шага (директор 14.12; замечания советника otvet-38 §7).

Версия шага (`versiya`) знает только свой модуль: правка postanovka/na_polu форму не пересчитывала. Зависимости перечислены ЯВНО в shagi*.json,
поле `zavisit` (пути от tools/scout); что список полон, следит тест tests/test_otpechatok.py (`sostav` разбирает импорты). Отпечаток лежит в записи
шага отдельным полем `zavisit` {файл: sha}, в хеш входа не входит: у старой записи поля нет → считаем совпавшим и записываем, пересчёт — только когда
поле было и файл изменился. gen, put и платные шаги (машина) не трогаются."""
from __future__ import annotations

import ast
import functools
import glob
import hashlib
import json
import os
import re

SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VYKL_ENV = 'KONVEYER_BEZ_OTPECHATKA'     # выключатель (или dop['bez_otpechatka']): остаётся ручная `versiya`
# прогон, паспорт, деньги, замки, диск, страницы: модель от них не меняется. kodom/list/pozy сюда не входят — они её строят.
SLUZHEBNYE = {'__init__', 'chistka', 'dorogi', 'kontrakt', 'na_uzle', 'otpechatok', 'pamyat', 'partiya', 'pasport', 'povtor', 'run', 'schet', 'shag_salad', 'stranica',
              'stranica_konvejerov', 'sverka_etalon', 'sverka_razmera', 'tarif', 'vorota', 'zamok', 'zapas', 'zapusk_chastej', 'zhurnal_tovara',
              'env_keys', 'remlab_tmp', 'disk_guard', 'heavy_slot', 'opus_agent', 'uchetki', 'openai_budget'}
SPISOK = os.path.join(SCOUT, 'konveyer', 'zavisit.json')
_FAJL = re.compile(r'[\'"/]([A-Za-z0-9_.-]+\.(?:json|mjs))[\'"]')


def besplatnyj(imya: str, cfg_shaga: dict) -> bool:
    return imya not in ('put', 'gen') and not cfg_shaga.get('mashina')


@functools.lru_cache(maxsize=None)
def _importy(f: str, scout: str) -> frozenset:
    """Файлы tools/, что импортирует `f` (где бы ни стоял import — и внутри функций, и голым именем через sys.path)."""
    tools = os.path.dirname(scout)
    korni = [os.path.dirname(f), os.path.dirname(tools), os.path.join(scout, 'konveyer'), scout, os.path.join(tools, 'assets'), os.path.join(tools, 'floorplan'), tools]
    korni += [os.path.join(scout, 'salad'), os.path.join(scout, 'salad', 'trellis'), os.path.join(scout, 'clore'), os.path.join(tools, 'ops')]     # куда модули добавляют sys.path (обход папок scout — там тысячи файлов данных)
    with open(f, encoding='utf-8') as t:
        derevo = ast.parse(t.read())
    imena = []
    for n in ast.walk(derevo):
        if isinstance(n, ast.Import):
            imena += [(None, a.name.split('.')) for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            baza = None
            if n.level:
                baza = os.path.dirname(f)
                for _ in range(n.level - 1):
                    baza = os.path.dirname(baza)
            modul = n.module.split('.') if n.module else []
            for a in n.names:                                                   # `from X import y`: y может быть модулем, иначе модуль — сам X
                imena.append((baza, modul + [a.name]))
                if modul:
                    imena.append((baza, modul))
    out = set()
    for baza, chasti in imena:
        for koren in ([baza] if baza else korni):
            p = os.path.join(koren, *chasti) + '.py'
            if os.path.isfile(p) and os.path.abspath(p).startswith(tools + os.sep):
                out.add(os.path.abspath(p))
                break
    return frozenset(out)


def sostav(start: str, scout: str = SCOUT) -> list:
    """Что читает модуль шага `start` — пути от tools/scout: свои модули по цепочке импортов + названные в них rules/*.json и *.mjs. Сам `start` не входит (он в `versiya`)."""
    start, scout = os.path.abspath(start), os.path.abspath(scout)
    vidno, ochered, prochie = set(), [start], set()
    while ochered:
        f = ochered.pop()
        if f in vidno:
            continue
        vidno.add(f)
        if os.path.dirname(f) != os.path.join(scout, 'konveyer') and f != start:    # чужой модуль (scout, assets) — сам файл, без цепочки: по ней весь каталог (216–267 файлов)
            continue
        ochered += [d for d in _importy(f, scout) if os.path.basename(d)[:-3] not in SLUZHEBNYE]
        with open(f, encoding='utf-8') as t:
            for imya in _FAJL.findall(t.read()):
                kandidaty = [os.path.join(scout, 'rules', imya)] if imya.endswith('.json') else [os.path.join(d, imya) for d in (os.path.dirname(f), scout)]
                prochie |= {p for p in kandidaty if os.path.isfile(p)}
    return sorted(os.path.relpath(p, scout) for p in (vidno | prochie) - {start})


@functools.lru_cache(maxsize=None)
def _sha(put: str) -> str:
    """Раз за запуск: влили правку посреди пачки — процесс живёт со старым кодом и пишет старый отпечаток."""
    try:
        with open(put, 'rb') as t:
            return hashlib.sha256(t.read()).hexdigest()[:12]
    except OSError:
        return 'net'


@functools.lru_cache(maxsize=None)
def karta() -> dict:
    """Явный список зависимостей: имя модуля шага → файлы от tools/scout (один на все shagi*.json)."""
    with open(SPISOK, encoding='utf-8') as f:
        return json.load(f)['zavisit']


def snimok(cfg_shaga: dict, scout: str = SCOUT) -> dict:
    """{файл: sha} зависимостей шага сейчас; `zavisit` в самом шаге главнее общего списка. Нет в списке — пусто (шаг по отпечатку не пересчитывается)."""
    spisok = cfg_shaga.get('zavisit') or karta().get(str(cfg_shaga.get('modul', '')).rsplit('.', 1)[-1]) or []
    return {f: _sha(os.path.normpath(os.path.join(scout, f))) for f in spisok}


def raznica(bylo: dict | None, tek: dict) -> list:
    """Файлы, что изменились с расчёта записи. Нет поля или файла в нём — не изменение (список дополнили, старая запись)."""
    return sorted(f for f, s in tek.items() if bylo and f in bylo and bylo[f] != s)


def prichina(bylo: dict, tek: dict) -> str:
    return 'изменился ' + ', '.join(f'{os.path.basename(f)} ({tek[f]})' for f in raznica(bylo, tek))


def platnye_posle(pas, imya: str, cfg: dict) -> list:
    """Платные шаги после `imya`, на которые уже потрачены деньги или есть результат: пересчёт `imya` снял бы их и заказал заново."""
    por = list(cfg.get('poryadok') or [])
    if imya not in por:
        return []
    out = []
    for i in por[por.index(imya) + 1:]:
        z = pas.zapis(i) if (cfg['shagi'].get(i) or {}).get('mashina') else None
        if z and (z['status'] in ('proshla', 'ne_proshla') or z.get('dollary')):
            out.append(i)
    return out


def skolko(papka: str, cfg: dict) -> dict:
    """Сухой счёт (`run --skolko-peresschet`): только читает паспорта и сравнивает отпечатки, ничего не зовёт и не пишет."""
    out = {'tovarov': 0, 'bez_polya': 0, 'pereschet': {}, 'derzhim_platnye': {}, 'perekraska_dollary': 0.0}
    nomera_p, nomera_d = set(), set()
    for put in sorted(glob.glob(os.path.join(glob.escape(papka), '*', 'pasport.json'))):
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
        zapisi = {z['imya']: z for z in d.get('shagi') or []}
        pas = type('Pas', (), {'zapis': staticmethod(zapisi.get)})
        out['tovarov'] += 1
        bez = False
        for imya in cfg['poryadok']:
            sh, z = cfg['shagi'][imya], zapisi.get(imya)
            tek = snimok(sh) if z and besplatnyj(imya, sh) and z.get('status') != 'ne_provereno' else {}     # список — из шага или zavisit.json, как в прогоне
            if not tek:
                continue
            bez = bez or not z.get('zavisit')
            if not raznica(z.get('zavisit'), tek):
                continue
            platnye = platnye_posle(pas, imya, cfg)
            kuda = 'derzhim_platnye' if platnye else 'pereschet'
            out[kuda][imya] = out[kuda].get(imya, 0) + 1
            (nomera_d if platnye else nomera_p).add(put)
            if platnye and put not in (out.get('_schitany') or set()):
                out.setdefault('_schitany', set()).add(put)
                out['perekraska_dollary'] += sum(float(cfg['shagi'][i].get('ocenka_dollary') or 0) for i in platnye)
        out['bez_polya'] += bez
    out.pop('_schitany', None)
    out['tovarov_pereschet'], out['tovarov_derzhim'] = len(nomera_p), len(nomera_d)
    out['perekraska_dollary'] = round(out['perekraska_dollary'], 3)
    return out
