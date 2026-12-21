"""Страница прогона конвейера — только из паспортов (`konveyer-dorabotka-02.md` § 4.5, T-20261212-11).

    python3 -m tools.scout.konveyer.stranica --progon <папка прогона> [--progon …] --vyhod <папка страницы>
        [--kartochki <json номер: {role, name, params}>] [--spisok <номера>] [--vyrezki <папка>] [--kadry]

Группа и надпись товара — функция `razobrat(паспорт, роль)`: статусы, причины, коды, числа и попытки паспорта. Журналов, заметок и ручных подписей сборщик не читает.
Текст — для владельца: простыми словами, без кодов, чисел мерки и истории повторов (TG 5183); подробности остаются в паспорте.
Вне паспорта берётся только то, что не меняет вывод: название и тип товара (`--kartochki`, вход прогона), фото (`--vyrezki`), список номеров (`--spisok`: товар
без паспорта не пропадает молча). Модели и кадры — файлы из папок паспортов (зеркала тоже: что отдал конвейер, то и видно).
Вердикта глазом в паспорте нет, поэтому слова «годен» на странице нет: «прошли проверки — посмотреть глазами».
"""
import argparse
import collections
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

from . import kontrakt as K
from . import pasport as P
from . import proishozhdenie as PR

HERE = os.path.dirname(os.path.abspath(__file__))
SLIM = os.path.abspath(os.path.join(HERE, '..', '..', 'assets', 'glb_slim.py'))
with open(os.path.join(HERE, '..', 'rules', 'model-ves.json'), encoding='utf-8') as _f:
    LIM = int(json.load(_f)['limit_bajt'])      # модель на странице ≤5 МБ (P-040): тот же файл, что у shag_upak
VIEWS = (1, 2, 3, 6)           # нижний ряд листа («свет сайта»): 0 фото, 1 перед, 2 три четверти, 3 бок, 4 зад, 5 другой бок, 6 верх
MODELI = ('glb', 'glb_cvet', 'glb_forma', 'glb_postavlen', 'glb_syroy')
FAJL_MODELI = {'glb': 'glb.glb', 'glb_cvet': 'glb_cvet.glb', 'glb_forma': 'glb_forma.glb', 'glb_postavlen': 'glb_postavlen.glb', 'glb_syroy': 'glb_syroy.glb'}
SHAG_RU = {'put': 'фото и размеры', 'gen': 'генерация', 'forma': 'форма', 'shvy': 'швы', 'chasti': 'части', 'dozalivka': 'докраска пустых мест',
           'cvet': 'цвет', 'upak': 'сжатие', 'list': 'кадры'}
POZDNIE = ('shvy', 'chasti', 'dozalivka', 'cvet', 'upak', 'list')                  # шаги после формы: «не прошла» на них — брак товара
KOD_FORMY = {
    'proporcii': 'пропорции не как у товара',
    'dyra': 'в модели дыра',
    'visyashchaya_nozhka': 'ножка висит в воздухе',
    'povorot_v_plane': 'модель повёрнута',
    'neverna_glubina': 'глубина не та',
    'trapeciya': 'корпус сходится клином',
    'naklon': 'стойки или низ наклонены',
    'perekos': 'углы кривые',
    'lishnij_kusok': 'у модели лишний кусок',
    'net_polki': 'пропали полки или спинка',
    'forma_drugoe': 'форма не похожа на товар',
}
ISHODY_MASHINY = {  # исходы платной машины (`salad/kit_driver.py`), словами
    'pull_slow': 'сервер не успел',
    'download_stalled': 'сервер не успел',
    'no_machine': 'свободного сервера не нашлось',
    'stopped_outside': 'машины погашены',
    'no_start': 'сервер не запустился',
    'no_health': 'сервер не запустился',
    'warm_failed': 'сервер не запустился',
    'chernyj_spisok': 'сервер не запустился',      # Salad снова и снова выдаёт машину из чёрного списка (rules/salad-mashiny.json)
    'not_ready': 'сервер не запустился',
    'obraz_ne_zagruzilsya': 'сервер не успел',     # площадка Clore (`clore/clore_driver.py`)
    'mashina_mertva': 'сервер перестал отвечать',
    'zakaza_net': 'сервер перестал отвечать',
    'zakaz_ne_poyavilsya': 'сервер не запустился',
}
PERESOBRAT = 'Пересобрать: модель сделана без проверки на непрокраску — не показываем.'
GRUPPY = (  # порядок на странице; (ключ, заголовок, пояснение)
    ('gotovo', 'Прошли проверки — посмотреть глазами', 'Программа ошибок не нашла. Годится или нет — решаем глазами.'),
    ('forma', 'Брак: форма', 'Модель есть, но она не похожа на товар.'),
    ('forma_glaz', 'Форма — посмотреть глазами', 'Брака нет, но и годной программа её не назвала.'),
    ('cvet', 'Брак: цвет', 'Цвет модели не как на фото.'),
    ('ne_probovali', 'Переделку не пробовали', 'Брака нет: запуск шёл без нужного шага, переделка не началась. Надо повторить с полным порядком шагов.'),
    ('razmery', 'Нет размеров', 'Без всех размеров модель не делаем.'),
    ('netfoto', 'Нет подходящего фото', 'Ни одно фото товара не годится.'),
    ('netvhoda', 'Фото не подготовлено', 'С фото не убран фон.'),
    ('mv', 'Нужна модель по нескольким фото', 'Это мы пока не запускаем.'),
    ('gen', 'Генерации нет', 'Товар тут ни при чём — надо запустить ещё раз.'),
    ('vrabote', 'Проверки не закончены', 'Пока неизвестно, годится или брак.'),
    ('prochee', 'Другое', ''),
    ('ne3d', 'Ковры и картины', 'Объёмную модель им не делаем.'),
    ('zerkalo', 'Зеркала', 'Делаем без генерации.'),
)


def chitat_json(put: str):
    try:
        with open(put, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def chitat_kartochki(fajly: list[str] | None) -> dict:
    """Названия и типы товаров из входов прогона (`{номер: {…}}` или dop с ключом kartochki); несколько файлов дополняют друг друга."""
    out = {}
    for put in fajly or []:
        d = chitat_json(put)
        if not isinstance(d, dict):
            raise SystemExit(f'не читается {put}')
        for k, v in (d.get('kartochki') or d).items():
            if isinstance(v, dict):
                out.setdefault(k, {}).update({a: b for a, b in v.items() if b})
    return out


PREZHNYAYA = 'prezhnyaya'       # то же имя, что pasport.PREZHNYAYA


def prinyatyj_pasport(papka: str, d: dict) -> dict:
    """Идёт пересчёт (или он убит) — в `prezhnyaya/` лежит прежний результат: читатели берут его и копии переписываемых файлов, а не недописанный кандидат."""
    prezhnij = chitat_json(os.path.join(papka, PREZHNYAYA, 'pasport.json'))
    if not isinstance(prezhnij, dict) or not isinstance(prezhnij.get('shagi'), list):
        return d
    for z in prezhnij['shagi']:
        for v in (z.get('vyhod') or {}).values():
            if not os.path.isabs(v[0]) and os.path.isfile(os.path.join(papka, PREZHNYAYA, v[0])):
                v[0] = os.path.join(PREZHNYAYA, v[0])
    return prezhnij


def chitat_progony(progony: list[str]) -> tuple[dict, list[str]]:
    """→ ({номер: [(папка товара, паспорт), …] от старого к свежему}, [нечитаемые паспорта])."""
    vse, bitye = {}, []
    for sub in progony:
        for p in glob.glob(os.path.join(sub, '*', 'pasport.json')):
            d = chitat_json(p)
            if not isinstance(d, dict) or not d.get('nomer') or not isinstance(d.get('shagi'), list):
                bitye.append(p)
                continue
            d = prinyatyj_pasport(os.path.dirname(p), d)
            if (d.get('itog') or {}).get('status') == 'gotovo' and 'sha_glb' in d['itog']:    # «готово» — только пока файл тот же (proishozhdenie.py)
                pochemu = PR.pochemu_ne_gotovo(os.path.dirname(p), d)
                if pochemu:
                    d['itog'] = {**d['itog'], 'status': 'ne_gotovo', 'prichina': pochemu}
            vse.setdefault(d['nomer'], []).append((os.path.getmtime(p), os.path.dirname(p), d))
    return {k: [(papka, d) for _, papka, d in sorted(v, key=lambda x: (x[0], x[1]))] for k, v in vse.items()}, bitye


def nastoyashchij_brak(z: dict) -> bool:
    """Шаг выполнен и не пройден — не «решает глаз» и не «не проверено»."""
    return z.get('status') == 'ne_proshla' and not K.na_proverke(z)


def brak_pozdnego(z: dict) -> bool:
    return z.get('imya') in POZDNIE and nastoyashchij_brak(z)


def shag_stop(d: dict) -> dict:
    """Шаг, на котором товар остановился (или пусто): первый найденный брак, а без брака — первый незачтённый. Непроверенный ранний шаг брак позднего не отменяет."""
    zamena = K.zamenennye(d['shagi'])
    ost = [z for z in d['shagi'] if not K.zachten(z.get('imya'), z, zamena)]
    if not ost:
        return {}
    return next((z for z in ost if nastoyashchij_brak(z)), ost[0])


def otkazy_formy(d: dict) -> list[dict]:
    return [p['otkaz'] for p in d.get('popytki') or [] if (p.get('otkaz') or {}).get('shag') == 'forma']


def doshel(d: dict) -> bool:
    """Прогон по товару дал результат: решение (готово / отказ) или хотя бы модель (шаг gen пройден)."""
    return d['itog']['status'] in ('gotovo', 'ne_gotovo') or any(z.get('imya') == 'gen' and z.get('status') == 'proshla' for z in d['shagi'])


def godnyj_prezhnij(spisok: list) -> tuple[str, dict] | None:
    """Годный паспорт, который свежая переделка заслонять не должна (директор 13.12: лучшая — по метке, не по времени). Вердикт модели — из самого свежего
    прогона с решением по ней (перепроверка той же модели новыми правилами главнее прежнего «готово»); из годных моделей — самая свежая."""
    poslednij = {}
    for i, (papka, d) in enumerate(spisok):
        s = P.sha_modeli(d)
        if s and d['itog']['status'] in ('gotovo', 'ne_gotovo'):
            poslednij[s] = (i, papka, d)
    godnye = sorted((x for x in poslednij.values() if x[2]['itog']['status'] == 'gotovo'), key=lambda x: x[0])
    return (godnye[-1][1], godnye[-1][2]) if godnye else None


def vybrat_pasport(spisok: list) -> tuple[str, dict, bool]:
    """Годная модель, иначе свежий паспорт; свежий повтор, не дошедший из-за машины или оборванный, не стирает прежний результат.
    → (папка, паспорт, показан_прежний)."""
    papka, d = spisok[-1]
    if d['itog']['status'] != 'gotovo':
        prezhnij = godnyj_prezhnij(spisok)
        if prezhnij:
            return prezhnij[0], prezhnij[1], True
    if d['itog']['status'] == 'ne_provereno' and shag_stop(d).get('imya') in ('gen', None) and not doshel(d):
        for p2, d2 in reversed(spisok[:-1]):
            if doshel(d2) and shag_stop(d2).get('imya') != 'put':               # отказ на входе (нет размеров/фото) свежий прогон уже прошёл — старую причину не показываем
                return p2, d2, True
    return papka, d, False


def chistaya(s, n: int = 200) -> str:
    """Причина без путей машины и не длиннее n знаков."""
    s = re.sub(r'(/[\w.\-]+){2,}/', '…/', str(s or ''))
    return s if len(s) <= n else s[:n - 1] + '…'


def nadpis_generacii(pr: str) -> str:
    if 'не закончилось за' in pr:
        return 'сервер не успел'
    if 'не оставил сводки' in pr:
        return 'запуск сорвался'
    if 'no_health' in pr:
        return 'сервер не запустился'
    if 'группа остановлена: money' in pr:          # прогон кончился по потолку раньше, чем дошла очередь товара
        return 'потолок денег'
    if 'нужна машина' in pr:
        return 'ещё не запускали'
    if 'потолок' in pr:
        return 'кончились деньги на запуск'
    ostanovka = re.search(r'группа остановлена: ([a-z_]+)', pr)
    if ostanovka and ostanovka.group(1) in ISHODY_MASHINY:
        return ISHODY_MASHINY[ostanovka.group(1)]
    if 'net_fajla: форма не получена' in pr:          # машина отработала, файла этого товара в ответе нет
        return 'сервер не вернул модель'
    if 'net_mashiny: форма не получена' in pr:
        return 'запуск сорвался'
    m = re.search(r'форма не получена: ([a-z_]+)', pr)
    return ISHODY_MASHINY.get(m.group(1) if m else '', 'причина не записана')


def nadpis_formy(kod_ili_tekst: str) -> str:
    return KOD_FORMY.get(kod_ili_tekst, KOD_FORMY['forma_drugoe'])


def kody_formy(z: dict) -> list[str]:
    ch = z.get('chisla') or {}
    kody = list(ch.get('prichiny_kody') or []) or ([ch['prichina_kod']] if ch.get('prichina_kod') else [])
    if not kody:
        m = re.match(r'([a-z_]+):', str(z.get('prichina') or ''))
        kody = [m.group(1) if m else 'forma_drugoe']
    return kody


def forma_otklonena(z: dict) -> str | None:
    """Почему отклонена форма на шаге gen — простыми словами; None — это не отказ формы (машина, запуск)."""
    pr = str(z.get('prichina') or '')
    if 'поза формы по фото не найдена' in pr:
        return 'не встала по фото'
    kody = [k for k in kody_formy(z) if k in KOD_FORMY and (k != 'forma_drugoe' or pr.startswith('forma_drugoe:'))]
    return ', '.join(dict.fromkeys(nadpis_formy(k) for k in kody)) or None


def brak_formy(kody: list[str]) -> str:
    return 'Брак: ' + ', '.join(dict.fromkeys(nadpis_formy(k) for k in kody)) + '.'


def razobrat(d: dict, rol: str = '') -> tuple[str, str]:
    """Паспорт → (группа, надпись). Всё решает паспорт; `rol` — тип товара из входа прогона, нужен только чтобы отличить зеркало."""
    z = shag_stop(d)
    pr = str(z.get('prichina') or d['itog'].get('prichina') or '')
    if rol == 'зеркало' or any(s.get('status') == 'ne_primenyaetsya' and 'зеркало' in str(s.get('prichina')) for s in d['shagi']):
        est = any((s.get('vyhod') or {}).get(m) for s in d['shagi'] for m in MODELI)
        return 'zerkalo', 'Зеркало делаем без генерации.' + ('' if est else ' Модели пока нет.')
    if rol == 'картина' or any(s.get('status') == 'ne_primenyaetsya' and str(s.get('prichina')).startswith('картина') for s in d['shagi']):
        est = any((s.get('vyhod') or {}).get(m) for s in d['shagi'] for m in MODELI)
        return 'ne3d', 'Картина плоская — сделана по фото без генерации.' if est else 'Картина плоская — без генерации. Пока не сделана.'
    if d['itog']['status'] == 'gotovo':
        return 'gotovo', 'Прошёл проверки.'
    if 'тип не 3D' in pr:
        if 'картин' in pr:
            return 'ne3d', 'Картина плоская — без генерации. Пока не сделана.'
        return 'ne3d', 'Ковёр: кладём плоской картинкой.' if 'ков' in pr else 'Объёмную модель не делаем.'
    if d['itog'].get('ne_godem') is False and K.PRICHINA_NET_V_PORYADKE in str(d['itog'].get('prichina') or ''):
        return 'ne_probovali', 'Переделку не пробовали: в запуске не было нужного шага. Повторить с полным порядком шагов.'
    otk = otkazy_formy(d)
    if otk and not (z.get('imya') == 'forma' and z.get('status') == 'ne_proshla') and not brak_pozdnego(z):
        povtor = 'Повторить не получилось' if z.get('imya') == 'gen' else 'Повтор не закончен'
        hvost = f': {nadpis_generacii(pr)}' if z.get('imya') == 'gen' else ''
        return 'forma', f'{brak_formy([otk[-1].get("kod") or "forma_drugoe"])} {povtor}{hvost}.'
    if 'нет размеров' in pr:
        return 'razmery', 'Не запускали: в карточке нет всех размеров.'
    if 'нет пригодного фото' in pr:
        return 'netfoto', 'Не запускали: нет подходящего фото.'
    if 'нет вырезки' in pr:
        return 'netvhoda', 'Не запускали: с фото не убран фон.'
    if 'не проверены глазом' in pr:
        return 'mv', 'Не запускали: фото несколько, их ещё не посмотрели.'
    if 'в задании одно фото' in pr or re.search(r'драйвер mv|нужен вход mv|входа mv нет', pr):
        return 'mv', 'Не запускали: модель по нескольким фото пока не делаем.'
    imya, st = z.get('imya'), z.get('status')
    if not imya:
        if any(s.get('ustarelo') for s in d['shagi']):
            return 'vrabote', 'Форма изменилась — покраска устарела: нужна перекраска.'
        itog = str(d['itog'].get('prichina') or '')
        if itog.startswith('решает глаз: оси'):
            return 'vrabote', 'Стороны модели стоят не как в карточке — решает глаз.'
        if itog.startswith('размер не сходится'):
            return 'vrabote', 'Размер не сходится с карточкой — решает глаз.'
        posl = d['shagi'][-1].get('imya') if d['shagi'] else None
        return 'vrabote', f'Дошли до шага «{SHAG_RU.get(posl, posl)}», дальше не проверяли.' if posl else 'Ещё не проверяли.'
    if imya == 'gen' and 'совмещение формы с фото' in pr:
        return 'forma', 'Форма отклонена: не совпала с фото — не красили.'
    if imya == 'gen' and st == 'ne_proshla' and (otkl := forma_otklonena(z)):          # форму построили и отклонили — это не «не проверяли»
        return 'forma', f'Форма отклонена: {otkl}.'
    if imya == 'gen':
        return 'gen', f'Генерации нет: {nadpis_generacii(pr)}.'
    if imya == 'forma':
        if K.net_klyucha(z):
            return 'forma_glaz', 'Форму проверить не смогли: нет ключа шлюза.'
        if (z.get('chisla') or {}).get('polosa') == 'glazom' and (K.na_proverke(z) or st == 'ne_provereno'):   # конвейеры 3–5 пишут «глазом» как ne_provereno
            return 'forma_glaz', 'Форму нужно посмотреть глазами.'
        if st == 'ne_proshla' and not K.na_proverke(z):
            return 'forma', brak_formy(kody_formy(z))
        return 'forma_glaz', 'Форму проверить не смогли.'
    if imya == 'cvet' and K.ne_izmereno(z):
        return 'prochee', 'Цвет не проверен — посмотреть глазами.'
    if imya == 'cvet' and st == 'ne_proshla':
        return 'cvet', 'Брак: цвет не как на фото.'
    return 'prochee', f'Остановились на шаге «{SHAG_RU.get(imya, "проверка")}».'


def cvet_ne_zapuskalsya(d: dict) -> bool:
    return not any(z.get('imya') == 'cvet' and z.get('status') in ('proshla', 'ne_proshla') for z in d['shagi'])


def fajly_pasporta(papka: str, d: dict) -> dict:
    """Выходы шагов, записанные в паспорт и лежащие на диске с тем же sha → {имя: путь}."""
    out = {}
    for z in d['shagi']:
        for imya, v in (z.get('vyhod') or {}).items():
            put = os.path.join(papka, v[0])
            if os.path.isfile(put) and K.sha_fayla(put) == v[1]:
                out[imya] = put
    return out


def model_tovara(spisok: list) -> tuple[str, str, str] | None:
    """Лучшая модель по всем прогонам товара → (вид, путь, папка). Сперва записанные в паспортах (чем дальше шаг, тем лучше; свежее), потом файл в папке товара:
    переделка снимает запись первой попытки из паспорта, а файл остаётся — «модель есть» это факт (§ 6, 5065/5066)."""
    zap = [(papka, fajly_pasporta(papka, d)) for papka, d in reversed(spisok)]
    for vid in MODELI:
        for papka, f in zap:
            if vid in f:
                return vid, f[vid], papka
    for vid in MODELI:
        for papka, _ in reversed(spisok):
            put = os.path.join(papka, FAJL_MODELI[vid])
            if os.path.isfile(put) and os.path.getsize(put) > 5000:
                return vid, put, papka
    return None


def est_shag_dozalivka(konvejer: str) -> bool:
    """Есть ли в цепочке конвейера шаг «dozalivka» (к3, к5 — красит генератор). `konvejer` — ключ вкладки (`k3`) или `konvejer` из svodka.json прогона (`shagi-k3`)."""
    if not konvejer:
        return False
    imya = konvejer if konvejer.startswith('shagi') else 'shagi' if konvejer == 'k1' else f'shagi-{konvejer}'
    return 'dozalivka' in ((chitat_json(os.path.join(HERE, imya + '.json')) or {}).get('poryadok') or [])


def konvejer_progona(papka_tovara: str) -> str:
    """Каким конвейером посчитан прогон: `svodka.json` рядом с товарами; нет её (прогон идёт или оборван) — копия shagi*.json там же."""
    progon = os.path.dirname(papka_tovara)
    k = (chitat_json(os.path.join(progon, 'svodka.json')) or {}).get('konvejer')
    if k:
        return str(k)
    kopii = glob.glob(os.path.join(progon, 'shagi*.json'))
    return os.path.basename(kopii[0])[:-5] if len(kopii) == 1 else ''


def est_zapis_dozalivki(d: dict) -> bool:
    """Паспорт знает о проверке на непрокраску: запись шага «dozalivka» есть, или модель строит код (красить нечему)."""
    return (d.get('put') or {}).get('put') == 'kod' or any(z.get('imya') == 'dozalivka' for z in d.get('shagi') or [])


def nado_peresobrat(spisok: list) -> bool:
    """Показываемая модель крашена конвейером с шагом «dozalivka», а записи о нём в её паспорте нет — модель не показываем (P-068, директор 13.12)."""
    m = model_tovara(spisok)
    if not m:
        return False
    d = next((x for papka, x in reversed(spisok) if papka == m[2]), None)
    return d is not None and est_shag_dozalivka(konvejer_progona(m[2])) and not est_zapis_dozalivki(d)


def legkaya_kopiya(src: str, dst: str) -> tuple[bool, str]:
    """Копия ≤5 МБ для просмотра на странице; маленький файл — как есть."""
    if os.path.getsize(src) <= LIM:
        shutil.copyfile(src, dst)
        return True, ''
    with tempfile.TemporaryDirectory(prefix='slim-') as td:
        out = os.path.join(td, 'm.glb')
        r = subprocess.run([sys.executable, SLIM, src, out], capture_output=True, text=True, timeout=900,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', SLIM_TMP=out))
        if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) <= LIM:
            shutil.copyfile(out, dst)
            return True, ''
        return False, chistaya((r.stdout + r.stderr).strip()[-200:], 160)


def vyrezat_kadry(list_put: str, dst: str) -> None:
    from PIL import Image
    im = Image.open(list_put).convert('RGB')
    from .list import ryad_sveta_tura
    y0, y1 = ryad_sveta_tura(im.width, im.height)
    im = im.crop((0, y0, im.width, y1))
    pw = im.width / 7
    chasti = [im.crop((round(pw * i), 0, round(pw * (i + 1)), im.height)) for i in VIEWS]
    out = Image.new('RGB', (sum(c.width for c in chasti), im.height), 'white')
    x = 0
    for c in chasti:
        out.paste(c, (x, 0))
        x += c.width
    if out.width > 1800:
        out = out.resize((1800, round(out.height * 1800 / out.width)))
    out.save(dst, 'JPEG', quality=88)


def risovat_kadry(glb: str, foto: str | None, dst: str) -> None:
    """Кадры тем же кодом, что шаг «list» (Chromium — звать под heavy-slot)."""
    from .list import sdelat_list
    with tempfile.TemporaryDirectory(prefix='str-list-') as td:
        try:
            r = sdelat_list(glb, foto, td)
        except Exception as e:  # noqa: BLE001  (один товар без кадров не должен ронять всю страницу: модель всё равно крутится)
            r = {'status': 'ne_provereno', 'prichina': f'{type(e).__name__}: {str(e)[:200]}'}
        if r['status'] == 'proshla':
            vyrezat_kadry(r['vyhod']['list'][0], dst)
        else:
            print('кадры не нарисованы:', glb, r['prichina'], flush=True)


def foto_tovara(nomer: str, spisok: list, vyrezki: str | None) -> str | None:
    for papka, _ in reversed(spisok):
        p = os.path.join(papka, 'rgba.png')
        if os.path.isfile(p):
            return p
    p = os.path.join(vyrezki, nomer.replace(':', '_', 1) + '.rgba.png') if vyrezki else ''
    return p if os.path.isfile(p) else None


def foto_jpg(src: str, dst: str, storona: int = 360) -> None:
    from PIL import Image
    im = Image.open(src)
    bg = Image.new('RGB', im.size, (235, 235, 235))
    if im.mode == 'RGBA':
        bg.paste(im, mask=im.split()[3])
    else:
        bg = im.convert('RGB')
    bg.thumbnail((storona, storona))
    bg.save(dst, 'JPEG', quality=88)


def usd(x: float) -> str:
    return f'{x:.3f}'.replace('.', ',')


def platezhi_pasporta(nomer: str, d: dict) -> dict:
    """Деньги одного паспорта {ключ платежа: долл.}; сумма равна его `dollary_vsego`. Ключи: платный шаг (вход, сумма, длительность — повтор того же входа
    длится иначе), запись архива попыток и остаток — деньги перезаписанных попыток, ни к одной записи не привязанные. Копия паспорта несёт те же ключи.
    Шаги принесли платежей больше, чем паспорт тратил (взято готовое из другого паспорта) — считается только его сумма."""
    vsego = float(d.get('dollary_vsego') or 0)
    out = {}
    for z in d.get('shagi') or []:
        x = float(z.get('dollary') or 0)
        if x > 0:
            out[(nomer, z.get('imya'), z.get('vhod_sha'), round(x, 6), z.get('vremya_s'))] = x
    for z in d.get('istoriya') or []:
        x = float(z.get('dollary') or 0)
        if x > 0:
            out[(nomer, 'istoriya', z.get('kogda'), round(x, 6))] = x
    ostatok = vsego - sum(out.values())
    if ostatok < -1e-6:
        return {(nomer, 'ostatok', round(vsego, 4)): vsego} if vsego > 0 else {}
    if ostatok > 1e-6:
        out[(nomer, 'ostatok', round(ostatok, 4))] = ostatok
    return out


def potracheno(vse: dict) -> float:
    """Расход по паспортам: платёж, перенесённый копией паспорта в другой прогон, считается раз. Предел: копия, перезаписавшая платный шаг, и самостоятельный
    прогон по паспортам неразличимы — прежний платёж тогда посчитан и записью, и остатком."""
    platezhi = {}
    for k, spisok in vse.items():
        for _, d in spisok:
            platezhi.update(platezhi_pasporta(k, d))
    return sum(platezhi.values())


def esc(s) -> str:
    return html.escape(str(s))


def blok_modeli(nomer: str, spisok: list, out: str, foto: str | None, kadry: bool) -> str:
    m = model_tovara(spisok)
    if not m:
        return ''
    vid, src, papka = m
    if nado_peresobrat(spisok):
        return f'<div class=r>{PERESOBRAT}</div>'
    baza = f'{nomer.replace(":", "_", 1)}-{K.sha_fayla(src)[:12]}'
    os.makedirs(os.path.join(out, 'modeli'), exist_ok=True)
    jpg = f'modeli/{baza}-kadry.jpg'
    from .list import list_drugoj_modeli, list_modeli
    lj = list_modeli(papka, K.sha_fayla(src))                                  # лист — только с этой моделью (otvet-69: старый белый лист показали как модель)
    chuzhoj = list_drugoj_modeli(papka, K.sha_fayla(src))                      # лист в папке есть, а нарисован с другой модели: прежний кадр из него не годится
    narisovan = False
    if chuzhoj or not os.path.exists(os.path.join(out, jpg)):
        if vid == 'glb' and lj:
            vyrezat_kadry(lj, os.path.join(out, jpg))
            narisovan = True
        elif kadry:
            risovat_kadry(src, foto, os.path.join(out, jpg))
            narisovan = True
    h = ''
    if os.path.exists(os.path.join(out, jpg)) and (narisovan or not chuzhoj):
        h += f'<a class=td href="{jpg}"><img src="{jpg}" alt="модель: спереди, три четверти, сбоку, сверху" loading=lazy></a>'
    glb = f'modeli/{baza}.glb'
    ok, msg = (True, '') if os.path.exists(os.path.join(out, glb)) else legkaya_kopiya(src, os.path.join(out, glb))
    if not ok:
        print('модель не сжалась до 5 МБ:', src, msg, flush=True)
        return h + '<div class=s>Модель есть, но слишком тяжёлая для страницы.</div>'
    return (h + f'<div class=mvbox data-src="{glb}"><button class=mvgo type=button>▶ Крутить модель</button></div>'
            f'<div class=s><a href="view.html?m={glb}">открыть модель отдельно</a></div>')


def stroka_sovmeshcheniya(d: dict) -> str:
    """Конвейер 3 (TG 5602): на сколько форма совпала с силуэтом фото — число и порог из шага gen."""
    for z in d.get('shagi') or []:
        ch = z.get('chisla') or {}
        if z.get('imya') == 'gen' and ch.get('iou_sovmeshcheniya') is not None:
            return f'<div class=s>Форма совпала с фото на {ch["iou_sovmeshcheniya"] * 100:.0f} % (нужно не меньше {ch.get("iou_porog", 0.9) * 100:.0f} %).</div>' + (f'<div class=r>{esc(ch["zerkalo"].capitalize())}</div>' if ch.get('zerkalo') else '')
    return ''


def stroka(nomer: str, gruppa: str, nadpis: str, spisok: list, d: dict, kart: dict, out: str, vyrezki: str | None, kadry: bool) -> str:
    kd = nomer.replace(':', '_', 1)
    foto = foto_tovara(nomer, spisok, vyrezki)
    pic = ''
    if foto:
        foto_jpg(foto, os.path.join(out, f'{kd}-foto.jpg'))
        pic = f'<img class=foto src="{kd}-foto.jpg" alt="фото товара" loading=lazy>'
    dop = '<div class=s>Шаг «цвет» не запускался.</div>' if gruppa in ('forma', 'forma_glaz') and cvet_ne_zapuskalsya(d) else ''
    cls = 's' if gruppa in ('gotovo', 'ne3d', 'zerkalo') else 'r'
    prezhnij = godnyj_prezhnij(spisok)                                          # показана годная прежней попытки → и модель её, а не новой, что хуже
    modeli = [prezhnij] if prezhnij and prezhnij[1] is d else spisok
    dop += stroka_sovmeshcheniya(d)
    from . import zhurnal_tovara as ZH
    slovo = ZH.poslednee_slovo(nomer)                                          # лист показа: последнее слово владельца по товару — рядом с фото и моделью
    if slovo:
        dop += f'<div class=s>Ваши слова: «{esc(slovo["slova"])}»' + (f' ({esc(slovo["tg"])})' if slovo['tg'] else '') + '</div>'
    return (f'<div class=row data-g={gruppa} data-n="{esc(nomer)}"><div class=h><b>{esc(kart.get("name") or nomer)}</b><span class=id>{esc(kart.get("role") or "")}</span></div>'
            f'<div class={cls}>{esc(nadpis)}</div>{dop}'
            f'<div class=pair>{pic}{blok_modeli(nomer, modeli, out, foto, kadry) if gruppa != "ne3d" else ""}</div></div>')


CSS = ('body{font:15px/1.4 system-ui,sans-serif;margin:auto;padding:12px;background:#fafafa;color:#222;max-width:1200px}'
       'h1{font-size:22px;margin:4px 0 8px}h2{font-size:18px;margin:26px 0 4px;border-top:2px solid #999;padding-top:10px}'
       '.big{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0}.n{background:#eee;border-radius:8px;padding:6px 12px;font-weight:600;font-size:17px}.n.ok{background:#dfd}'
       '.help{color:#555;font-size:13px;margin:2px 0 8px}.row{background:#fff;border:1px solid #ddd;border-radius:8px;padding:8px 10px;margin:6px 0;overflow-wrap:anywhere}'
       '.h{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}.id{color:#777;font-size:12px}.r{color:#a00;margin:3px 0}.s{color:#444;font-size:13px;margin:3px 0}'
       '.pair{display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap}.pair>.s{flex-basis:100%}img{max-width:100%;height:auto;border-radius:4px}.foto{width:180px}'
       '.td{flex:1;min-width:240px;max-width:760px}.mvbox{flex-basis:100%}.mvgo{font:inherit;padding:10px 14px;border:1px solid #888;border-radius:8px;background:#eef;'
       'min-height:44px;width:100%;max-width:420px}.mvbox model-viewer{width:100%;height:380px;background:#f1f1f1;border-radius:8px}.mvoff{font:inherit;padding:6px 10px;margin-top:4px}'
       '@media(max-width:480px){body{font-size:14px;padding:8px}.foto{width:100px}.n{font-size:15px}.mvbox model-viewer{height:340px}}')
VIEWER = ('<script>self.ModelViewerElement={meshoptDecoderLocation:"https://cdn.jsdelivr.net/npm/meshoptimizer@0.20.0/meshopt_decoder.js"};</script>'  # урок 1278/1290
          '<script type="module" src="https://remont-lab.online/vendor/model-viewer.min.js"></script>')
ATTRS = 'camera-controls touch-action="pan-y" exposure="0.9" tone-mapping="neutral" environment-image="neutral" shadow-intensity="0.6" alt="3D-модель"'
JS = ('<script>document.querySelectorAll(".mvbox").forEach(function(b){b.dataset.btn=b.innerHTML});'
      'function mvoff(b){b.classList.remove("on");b.innerHTML=b.dataset.btn}'
      'document.addEventListener("click",function(e){var o=e.target.closest(".mvoff");if(o){mvoff(o.closest(".mvbox"));return}'
      'var g=e.target.closest(".mvgo");if(!g)return;var b=g.closest(".mvbox");document.querySelectorAll(".mvbox.on").forEach(mvoff);'
      'b.classList.add("on");b.innerHTML=\'<model-viewer src="\'+b.dataset.src+\'" ' + ATTRS + '></model-viewer>'
      '<div class=s>Крутите пальцем или мышью. <button class=mvoff type=button>закрыть</button></div>\'});</script>')
HEAD = '<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
VIEW_HTML = (HEAD + '<title>Модель</title>' + VIEWER + '<style>html,body{margin:0;height:100%;font:15px system-ui,sans-serif}'
             'model-viewer{width:100%;height:calc(100% - 44px);background:#f1f1f1}a{display:block;padding:12px}</style></head><body><a href="./">← к итогу</a>'
             '<model-viewer id=m ' + ATTRS + '></model-viewer><script>var p=new URLSearchParams(location.search).get("m");'
             'if(p&&/^modeli\\/[\\w.-]+\\.glb$/.test(p))document.getElementById("m").src=p;</script></body></html>')


def sobrat(progony: list[str], out: str, kartochki: dict | None = None, spisok: list[str] | None = None, vyrezki: str | None = None, kadry: bool = False) -> dict:
    """Собирает `out/index.html` и `out/view.html`. → {'n', 'gruppy': {ключ: число}, 'potracheno', 'bitye'}."""
    kartochki = kartochki or {}
    vse, bitye = chitat_progony(progony)
    nomera = list(dict.fromkeys(list(spisok or []) + sorted(vse)))
    os.makedirs(out, exist_ok=True)
    gr = {g: [] for g, _, _ in GRUPPY}
    for k in nomera:
        kart = kartochki.get(k) or {}
        if k not in vse:
            gr['prochee'].append(f'<div class=row data-g=prochee data-n="{esc(k)}"><b>{esc(kart.get("name") or k)}</b><div class=r>Не запускали.</div></div>')
            continue
        papka, d, _ = vybrat_pasport(vse[k])
        g, nadpis = razobrat(d, kart.get('role') or '')
        if g == 'gotovo' and nado_peresobrat([(papka, d)]):          # «прошли проверки» без проверки на непрокраску — неправда
            g, nadpis = 'vrabote', PERESOBRAT
        if g == 'gen' and model_tovara(vse[k]):                       # «машина не дала модель» при лежащей модели прежней попытки — неправда
            g, nadpis = 'vrabote', 'Модель есть от прежней попытки, её не проверяли.'
        gr[g].append(stroka(k, g, nadpis, vse[k], d, kart, out, vyrezki, kadry))
    n = len(nomera)
    kol = {g: len(v) for g, v in gr.items()}
    proshli, zerk, ne3d = kol['gotovo'], kol['zerkalo'], kol['ne3d']
    rashod = potracheno(vse)
    now = datetime.now(ZoneInfo('Europe/London')).strftime('%d.%m %H:%M')
    brak = kol['forma'] + kol['cvet']
    from . import zhurnal_tovara as ZH
    head = (f'<h1>Итог по {n} товарам</h1><div class=big><span class="n ok">прошли проверки: {proshli}</span><span class=n>брак: {brak}</span>'
            f'<span class=n>не доделаны: {n - proshli - brak - zerk - ne3d}</span><span class=n>ковры и картины: {ne3d}</span><span class=n>зеркала: {zerk}</span></div>'
            f'<div class=s>Потрачено: <b>{usd(rashod)} долл.</b> · собрано {now} (Лондон) · {esc(ZH.uchet_ot())}.</div>'
            + ('<div class=s><a href="foto.html">Каких фото не хватает →</a></div>' if os.path.exists(os.path.join(out, 'foto.html')) else '')
            + (f'<div class=r>Не прочитались данные по товарам: {len(bitye)}</div>' if bitye else ''))
    body = ''.join(f'<section id={g}><h2>{esc(t)} — {kol[g]}</h2><p class=help>{esc(h)}</p>{"".join(gr[g])}</section>' for g, t, h in GRUPPY if gr[g])
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(f'{HEAD}<title>Итог по {n} товарам</title><style>{CSS}</style></head><body>{head}{body}{VIEWER}{JS}</body></html>')
    with open(os.path.join(out, 'view.html'), 'w', encoding='utf-8') as f:
        f.write(VIEW_HTML)
    return {'n': n, 'gruppy': {g: c for g, c in kol.items() if c}, 'potracheno': rashod, 'bitye': bitye}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Страница прогона конвейера из паспортов')
    ap.add_argument('--progon', action='append', required=True, help='папка прогона (можно несколько)')
    ap.add_argument('--vyhod', required=True, help='папка страницы')
    ap.add_argument('--kartochki', action='append', help='json {номер: {role, name, params}} или dop прогона с ключом kartochki (можно несколько)')
    ap.add_argument('--spisok', help='файл номеров, по одному в строке')
    ap.add_argument('--vyrezki', help='папка фото товаров без фона (для тех, у кого в паспорте фото нет)')
    ap.add_argument('--kadry', action='store_true', help='дорисовать кадры моделей без листа (Chromium, под heavy-slot)')
    a = ap.parse_args(argv)
    spisok = K.chitat_spisok(a.spisok) if a.spisok else None
    res = sobrat(a.progon, a.vyhod, chitat_kartochki(a.kartochki), spisok, a.vyrezki, a.kadry)
    print(json.dumps(res, ensure_ascii=False))
    return 1 if res['bitye'] or not res['n'] else 0


if __name__ == '__main__':
    sys.exit(main())
