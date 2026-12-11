"""Одна боевая команда конвейера на список номеров (P0-1, `konveyer-75-plan-itog.md`, `konveyer-noch-razbivka.md` § 2).

    python3 -m tools.scout.konveyer.run --spisok <файл номеров> --papka <папка прогона> [--suho] [--potolok 15] [--listy <listy.json>] [--shagi <shagi.json>]

• Порядок шагов — только `shagi.json`. Шаг — модуль с `run(tovar, kontekst) -> Rezultat` (`kontrakt.py`); модуля ещё нет — шаг «не подключён»: ne_provereno.
• Паспорт пишет только `pasport.py`; run.py записывает в него результат каждого шага и итог.
• Повтор той же команды пересчитывает ТОЛЬКО шаги, у которых сменился хеш входа (имя шага, версия его кода, sha входных файлов): стоит 0.
• `--suho` — без Salad: шаги с «mashina: true» не вызываются, ответ ne_provereno «нужна машина (--suho)»; они не бывают «прошла».
• После отказа шага (ne_proshla) следующие не запускаются (`ostanovka_posle_otkaza`): деньги не тратим на отклонённую форму; у них ne_provereno.
• Потолок денег `--potolok` (долл., на этот запуск): шаг, который по оценке не влезает, не вызывается — ne_provereno «потолок денег».
• Сбой шага (исключение, нарушение договора, нет файла) — ne_provereno с причиной; прогон по остальным товарам идёт дальше.
• Замок `.konveyer.lock` в папке прогона: второй одновременный запуск на ту же папку отказывает.
• ПЕТЛЯ ПЕРЕДЕЛКИ (совет 91, разбивка § 6): шаг дал ne_proshla → `povtor.reshit(pasport: dict, kontekst)` (пишет р.1) отвечает
    None | {'ne_godem': причина} | {'vernut_na': шаг, 'popytka': {шаг: {параметры}}  ← ПОЛНЫЙ набор параметров следующей попытки по шагам, 'prichina': строка,
    'generaciya': bool ← платная новая генерация, считается в лимит 3}. run.py пишет попытку в `popytki` (с `parametry`), снимает записи шагов от точки возврата,
    кладёт параметры в `kontekst.dop['popytka']` (шаг читает свою часть `dop['popytka'][<шаг>]`, она же входит в хеш входа ЭТОГО шага) и идёт снова.
    Лимиты run.py держит сам, не доверяя reshit: ≤ 3 генераций и ≤ 0,35 долл. на товар, ≤ 8 переделок, то же предложение дважды — стоп, ≤ 6 проходов за запуск;
    потрачено в папке ≥ 12 долл. — переделки выключены (первые попытки идут; 15 — стоп всего, `--potolok`); --suho и `dop.peredelka=false` — без переделок.
    Не лечится / лимит — «не годен: причина; попыток N» (`itog.ne_godem = true`); не пробовали (--suho, 12 долл.) — «отказ без переделки», ne_godem = false.
Итог `готово` — `kontrakt.schitat_itog` по sha итогового GLB на диске. Сводка прогона — `svodka.json` рядом с товарами.
"""
import argparse
import importlib
import inspect
import json
import os
import sys
import time

from . import kontrakt as K
from . import pasport as P

HERE = os.path.dirname(os.path.abspath(__file__))
SHAGI_JSON = os.path.join(HERE, 'shagi.json')
LOCK = '.konveyer.lock'


class ZamokError(RuntimeError):
    pass


def zagruzit_konfig(put: str = SHAGI_JSON) -> dict:
    with open(put, encoding='utf-8') as f:
        c = json.load(f)
    poryadok = c.get('poryadok') or []
    if not poryadok or len(set(poryadok)) != len(poryadok):
        raise K.KontraktError(f'{put}: порядок шагов пуст или с повтором')
    for imya in poryadok:
        sh = (c.get('shagi') or {}).get(imya)
        if not sh or not sh.get('modul'):
            raise K.KontraktError(f'{put}: у шага {imya} нет модуля')
        for f in sh.get('vhod', []):
            if f not in K.IMYA_FAYLA:
                raise K.KontraktError(f'{put}: шаг {imya} просит файл {f!r}, которого нет в {K.FAYLY}')
    for imya in c.get('obyazatelnye', poryadok):
        if imya not in poryadok:
            raise K.KontraktError(f'{put}: обязательный шаг {imya} не в порядке')
    c.setdefault('obyazatelnye', list(poryadok))
    return c


def sha_modulya(mod) -> str:
    try:
        return K.sha_fayla(inspect.getsourcefile(mod))[:12]
    except (TypeError, OSError):
        return 'neizvestno'


def najti_shag(imya: str, cfg_shaga: dict, podmena: dict | None = None):
    """→ (функция run | None, версия кода шага, причина если нет). `podmena` — для тестов: imya → (функция, версия)."""
    if podmena and imya in podmena:
        f, ver = podmena[imya][:2]
        return f, ver, ''
    modul = cfg_shaga['modul']
    try:
        mod = importlib.import_module(modul)
    except ModuleNotFoundError as e:
        if e.name and (modul == e.name or modul.startswith(e.name + '.')):
            return None, 'netu', f'шаг не подключён: модуля {modul} ещё нет'
        return None, 'oshibka', f'сбой импорта шага {modul}: не найден {e.name}'
    except Exception as e:  # noqa: BLE001
        return None, 'oshibka', f'сбой импорта шага {modul}: {type(e).__name__}: {str(e)[:120]}'
    f = getattr(mod, 'run', None)
    if not callable(f):
        return None, 'oshibka', f'в модуле {modul} нет функции run'
    return f, f'{cfg_shaga.get("versiya", "0")}-{sha_modulya(mod)}', ''


class Zamok:
    """Замок прогона: файл с pid. Живой владелец — отказ; мёртвый (процесса нет) — забираем."""

    def __init__(self, papka: str):
        self.put = os.path.join(papka, LOCK)
        self.papka = papka

    def __enter__(self):
        os.makedirs(self.papka, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.put, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, 'w') as f:
                    f.write(str(os.getpid()))
                return self
            except FileExistsError:
                try:
                    pid = int(open(self.put).read().strip() or 0)
                except (OSError, ValueError):
                    pid = 0
                zhiv = False
                if pid > 0:
                    try:
                        os.kill(pid, 0)
                        zhiv = True
                    except ProcessLookupError:
                        zhiv = False
                    except PermissionError:
                        zhiv = True
                if zhiv:
                    raise ZamokError(f'прогон уже идёт (pid {pid}, замок {self.put})') from None
                os.unlink(self.put)                                              # замок брошенный
        raise ZamokError(f'не смог взять замок {self.put}')

    def __exit__(self, *exc):
        try:
            os.unlink(self.put)
        except OSError:
            pass


def vhod_shaga(imya: str, cfg_shaga: dict, versiya: str, tovar: K.Tovar, f_vnesh=None, kontekst=None) -> str:
    sha_vhodov = {}
    for f in cfg_shaga.get('vhod', []):
        p = tovar.fayly.get(f)
        sha_vhodov[f] = K.sha_fayla(p) if p and os.path.isfile(p) else 'net'
    popytka_shaga = ((kontekst.dop or {}).get('popytka') or {}).get(imya) if kontekst else None
    if popytka_shaga:                                                           # параметры переделки ЭТОГО шага (зерно, фото, mv, ступень упаковки): иначе повтор не пересчитает
        sha_vhodov['popytka'] = K.sha_dannyh(popytka_shaga)
    if f_vnesh:                                                                 # внешний вход шага (фото магазина и т.п.), если шаг его объявил
        try:
            sha_vhodov['vneshnij'] = K.sha_dannyh(f_vnesh(tovar, kontekst))
        except Exception as e:  # noqa: BLE001 — сбой чтения внешнего входа не валит прогон: шаг сам ответит ne_provereno, хеш стабилен
            sha_vhodov['vneshnij'] = f'oshibka:{type(e).__name__}'
    else:
        sha_vhodov['nomer'] = tovar.nomer
    return K.vhod_sha_shaga(imya, versiya, sha_vhodov)


def _prohod(pas: P.Pasport, tovar: K.Tovar, kontekst: K.Kontekst, cfg: dict, podmena: dict | None, log) -> tuple:
    """Один проход по шагам с текущими параметрами попытки. → (считали [имена], новые деньги)."""
    poryadok = cfg['poryadok']
    nomer = tovar.nomer
    schitano, dollary, stop = [], 0.0, None
    for imya in poryadok:
        sh = cfg['shagi'][imya]
        f, versiya, net = najti_shag(imya, sh, podmena)
        f_vnesh = None
        if f is not None:
            mod = sys.modules.get(sh['modul'])
            f_vnesh = getattr(mod, 'vneshnij_vhod', None) if mod else None
            if podmena and imya in podmena and len(podmena[imya]) > 2:
                f_vnesh = podmena[imya][2]
        vsha = vhod_shaga(imya, sh, versiya, tovar, f_vnesh, kontekst)
        z = pas.zapis(imya)
        if stop is None and not pas.nuzhen_pereschet(imya, vsha, suho=kontekst.suho):
            if z and z['status'] == 'ne_proshla' and cfg.get('ostanovka_posle_otkaza', True):
                stop = f'шаг {imya} не прошёл: {z.get("prichina", "")}'        # отказ прошлого запуска держит и этот: на отклонённое денег не тратим
            continue                                                             # ничего не изменилось — стоит 0
        if stop is not None and z and z['status'] == 'ne_provereno' and z.get('vhod_sha') == vsha:
            continue                                                             # «не запускался» уже записано при том же входе — повтор стоит 0
        tovar.razresheno = frozenset(sh.get('vhod', []))                        # шаг читает ТОЛЬКО объявленные в shagi.json входы
        t0 = time.time()
        if stop is not None:
            rez = K.ne_provereno(f'не запускался: {stop}')
        elif f is None:
            rez = K.ne_provereno(net)
        elif any(fn not in tovar.fayly or not os.path.isfile(tovar.fayly[fn]) for fn in sh.get('vhod', [])):
            net_f = [fn for fn in sh.get('vhod', []) if fn not in tovar.fayly or not os.path.isfile(tovar.fayly[fn])]
            rez = K.ne_provereno(f'нет входа от предыдущих шагов: {", ".join(net_f)}')
        elif kontekst.suho and sh.get('mashina'):
            rez = K.ne_provereno('нужна машина (--suho): шаг не вызывался')
        elif sh.get('mashina') and not kontekst.mozhno_potratit(float(sh.get('ocenka_dollary', 0))):
            rez = K.ne_provereno(f'потолок денег: потрачено {kontekst.potracheno:.3f} из {kontekst.potolok:.2f} долл., шагу нужно ≈ {sh.get("ocenka_dollary", 0)}')
        else:
            try:
                rez = f(tovar, kontekst)
                if not isinstance(rez, K.Rezultat):
                    raise K.KontraktError(f'шаг вернул {type(rez).__name__}, а не Rezultat')
                rez.proverit()
            except K.NetFayla as e:
                rez = K.ne_provereno(str(e))
            except K.KontraktError as e:
                rez = K.ne_provereno(f'шаг нарушил договор: {e}')
            except Exception as e:  # noqa: BLE001
                rez = K.ne_provereno(f'сбой шага: {type(e).__name__}: {str(e)[:200]}')
        if not rez.vremya_s:
            rez.vremya_s = round(time.time() - t0, 3)
        pas.zapisat_shag(imya, rez, vsha, poryadok)
        tovar.fayly = pas.fayly()
        kontekst.potracheno += rez.dollary
        dollary += rez.dollary
        schitano.append(imya)
        if rez.status == 'ne_proshla' and cfg.get('ostanovka_posle_otkaza', True):
            stop = f'шаг {imya} не прошёл: {rez.prichina}'
    return schitano, dollary


# ---------- петля переделки (совет 91, § 6 разбивки; владелец TG 5545: «не прошёл — конвейер сам заворачивает на переделку») ----------
PEREDELKA_POTOLOK = 12.0          # долл. на папку прогона: потрачено ≥ этого — переделки выключены, первые попытки идут дальше (на 14 стоп всего — `--potolok`)
LIMIT_TOVAR_DOLLARY = 0.35        # на товар за всё время
LIMIT_GENERACIJ = 3               # первая + 2 переделки
MAKS_POPYTOK = 8                  # страховка от зацикливания: записей в паспорте на товар
MAKS_ZA_ZAPUSK = 6                # и проходов за один запуск


def tekushchaya_popytka(pas: P.Pasport) -> dict:
    """Параметры текущей попытки по шагам: {'put': {...}, 'gen': {...}, ...} — полный набор последней записи `popytki` (пусто — первая попытка)."""
    for p in reversed(pas.d['popytki']):
        if isinstance(p.get('parametry'), dict):
            return p['parametry']
    return {}


def zagruzit_povtor(podmena: dict | None):
    """`povtor.reshit(pasport: dict, kontekst) -> dict | None` (пишет р.1; подмена для тестов — ключ `_povtor`). Нет модуля — None: переделка не подключена, товар «не годен»."""
    if podmena and '_povtor' in podmena:
        return podmena['_povtor']
    try:
        from . import povtor  # noqa: PLC0415
    except ImportError:
        return None
    return getattr(povtor, 'reshit', None)


def reshenie_o_peredelke(pas: P.Pasport, kontekst: K.Kontekst, reshit) -> tuple:
    """→ (решение | None, почему нет, окончательно). «Окончательно» False — переделку не пробовали (--suho, выключена, 12 долл.): товар не объявляется «не годен». Решение — словарь `reshit`: {'vernut_na': шаг, 'popytka': {шаг: {параметры}}, 'prichina': строка, 'generaciya': bool}.
    `reshit` вернул None или {'ne_godem': причина} — товар «не годен с причиной». Лимиты run.py держит сам, независимо от `reshit` (страховка от его ошибки)."""
    dop = kontekst.dop or {}
    if kontekst.suho:
        return None, 'переделка в --suho не запускается', False
    if not dop.get('peredelka', True):
        return None, 'переделки выключены (dop.peredelka = false)', False
    if kontekst.potracheno >= float(dop.get('peredelka_potolok', PEREDELKA_POTOLOK)):
        return None, f'переделки выключены: потрачено {kontekst.potracheno:.2f} из {float(dop.get("peredelka_potolok", PEREDELKA_POTOLOK)):.0f} долл. (первые попытки идут дальше)', False
    if pas.d['dollary_vsego'] >= float(dop.get('limit_tovar_dollary', LIMIT_TOVAR_DOLLARY)):
        return None, f'на товар потрачено {pas.d["dollary_vsego"]:.3f} долл. — лимит {float(dop.get("limit_tovar_dollary", LIMIT_TOVAR_DOLLARY)):.2f}', True
    if sum(1 for p in pas.d['popytki'] if 'parametry' in p) >= MAKS_POPYTOK:
        return None, f'переделок уже {MAKS_POPYTOK}', True
    if reshit is None:
        return None, 'переделка не подключена (konveyer/povtor.py нет)', True
    try:
        r = reshit(pas.d, kontekst)
    except Exception as e:  # noqa: BLE001
        return None, f'povtor.reshit упал: {type(e).__name__}: {str(e)[:120]}', True
    if not r:
        return None, 'повтор не нашёл, что менять', True
    if r.get('ne_godem'):
        return None, str(r['ne_godem']), True
    if not r.get('vernut_na'):
        return None, 'povtor.reshit не назвал шаг возврата', True
    if not isinstance(r.get('popytka'), dict) or not str(r.get('prichina', '')).strip():
        return None, 'povtor.reshit вернул решение без popytka{} или prichina', True
    if r.get('generaciya'):
        generacij = 1 + sum(1 for p in pas.d['popytki'] if p.get('generaciya'))
        if generacij >= int(dop.get('limit_generacij', LIMIT_GENERACIJ)):
            return None, f'уже {generacij} генераций из {int(dop.get("limit_generacij", LIMIT_GENERACIJ))}', True
    if r['popytka'] == tekushchaya_popytka(pas) and pas.d['popytki']:
        return None, 'повтор предложил то же самое, что уже пробовали', True
    return r, '', True


def vypolnit_tovar(nomer: str, kontekst: K.Kontekst, cfg: dict, podmena: dict | None = None, log=print) -> dict:
    """Один товар по всем шагам с петлёй переделки. → {'nomer', 'itog', 'prichina', 'shagi': {имя: статус}, 'schitano': [имена], 'dollary': новые деньги, 'popytok': N}."""
    poryadok = cfg['poryadok']
    papka = K.papka_tovara(kontekst.papka_progona, nomer)
    pas = P.Pasport.otkryt(papka, nomer, kontekst.versiya_koda)
    snyat = pas.proverit_fayly(poryadok)
    for im, pr in snyat:
        log(f'   {nomer}: шаг {im} снят — {pr}')
    tovar = K.Tovar(nomer, papka, pas.fayly())
    reshit = zagruzit_povtor(podmena)
    schitano, dollary, prichina_ne_godem, ne_godem = [], 0.0, '', True
    if kontekst.dop is None:
        kontekst.dop = {}
    for prohod in range(MAKS_ZA_ZAPUSK):
        kontekst.dop['popytka'] = tekushchaya_popytka(pas)                       # шаги читают свою часть: dop['popytka'][<шаг>]; она же входит в хеш входа шага
        s, d = _prohod(pas, tovar, kontekst, cfg, podmena, log)
        schitano += s
        dollary += d
        otkaz = next((z for z in sorted(pas.d['shagi'], key=lambda z: poryadok.index(z['imya']) if z['imya'] in poryadok else 99) if z['status'] == 'ne_proshla'), None)
        if otkaz is None:
            break
        r, pochemu, okonchatelno = reshenie_o_peredelke(pas, kontekst, reshit)
        if r is None:
            prichina_ne_godem, ne_godem = pochemu, okonchatelno
            break
        if r['vernut_na'] not in poryadok:
            prichina_ne_godem = f'povtor.reshit вернул неизвестный шаг {r["vernut_na"]!r}'
            break
        pas.dobavit_popytku(f'{otkaz["imya"]}: {otkaz.get("prichina", "")} → {r["prichina"]}', parametry=r['popytka'], generaciya=bool(r.get('generaciya')), vernut_na=r['vernut_na'])
        pas.snyat_posle(r['vernut_na'], poryadok, vklyuchaya=True, prichina=f'переделка: {r["prichina"]}')
        pas.zapisat()
        tovar.fayly = pas.fayly()
        log(f'   {K.korotkij_nomer(nomer)}: переделка {len(pas.d["popytki"])}: {r["prichina"]} (назад на {r["vernut_na"]})')
    else:
        prichina_ne_godem = f'за один запуск уже {MAKS_ZA_ZAPUSK} проходов — стоп (страховка)'
    itog = pas.zapisat_itog(cfg['obyazatelnye'])
    if prichina_ne_godem and itog['status'] == 'ne_gotovo':
        nachalo = 'не годен' if ne_godem else 'отказ без переделки'
        pas.d['itog'].update(ne_godem=bool(ne_godem), prichina=f'{nachalo}: {itog.get("prichina", "")}; переделка не идёт — {prichina_ne_godem}; попыток {len(pas.d["popytki"])}')
        pas.zapisat()
        itog = pas.d['itog']
    return {'nomer': nomer, 'itog': itog['status'], 'prichina': itog.get('prichina', ''), 'popytok': len(pas.d['popytki']),
            'shagi': {z['imya']: z['status'] for z in pas.d['shagi']}, 'schitano': schitano, 'dollary': round(dollary, 6)}


def potracheno_v_papke(papka: str) -> float:
    """Сумма `dollary_vsego` паспортов всех товаров папки прогона (битый паспорт не считаем — деньги по нему не знаем, шумим в лог не здесь)."""
    summa = 0.0
    try:
        with os.scandir(papka) as it:
            for e in it:
                p = os.path.join(e.path, P.IMYA_FAYLA_PASPORTA)
                if e.is_dir() and os.path.isfile(p):
                    try:
                        with open(p, encoding='utf-8') as f:
                            summa += float(json.load(f).get('dollary_vsego', 0.0))
                    except (OSError, ValueError, TypeError, AttributeError):
                        continue
    except FileNotFoundError:
        pass
    return round(summa, 6)


def vypolnit(nomera, kontekst: K.Kontekst, cfg: dict, podmena: dict | None = None, log=print) -> dict:
    """Весь список. → сводка (пишется в svodka.json)."""
    itogi = [0, {}]
    rezultaty = []
    with Zamok(kontekst.papka_progona):
        ranshe = potracheno_v_papke(kontekst.papka_progona)                      # потолок — на папку прогона, а не на запуск: прежние траты уже в счёт
        kontekst.potracheno = ranshe
        for i, nomer in enumerate(nomera, 1):
            r = vypolnit_tovar(nomer, kontekst, cfg, podmena, log)
            rezultaty.append(r)
            log(f'[{i}/{len(nomera)}] {K.korotkij_nomer(nomer)}  ' + ' '.join(f'{k}:{v}' for k, v in r['shagi'].items()) +
                f'  → {r["itog"]}  (считали: {",".join(r["schitano"]) or "ничего"}; {r["dollary"]:.3f} долл.)')
        itogi[1] = {}
        for r in rezultaty:
            itogi[1][r['itog']] = itogi[1].get(r['itog'], 0) + 1
        po_shagam = {}
        for r in rezultaty:
            for im, st in r['shagi'].items():
                po_shagam.setdefault(im, {})
                po_shagam[im][st] = po_shagam[im].get(st, 0) + 1
        svodka = {'suho': kontekst.suho, 'potolok': kontekst.potolok, 'potracheno': round(kontekst.potracheno, 6),
                  'potracheno_ranshe': round(ranshe, 6), 'potracheno_zapusk': round(kontekst.potracheno - ranshe, 6),
                  'tovarov': len(rezultaty), 'itogi': itogi[1], 'po_shagam': po_shagam, 'versiya_koda': kontekst.versiya_koda,
                  'tovary': {r['nomer']: {'itog': r['itog'], 'prichina': r['prichina'], 'schitano': r['schitano'], 'popytok': r.get('popytok', 0)} for r in rezultaty}}
        P.zapisat_json_atomno(os.path.join(kontekst.papka_progona, 'svodka.json'), svodka)
    return svodka


def chitat_dop(put: str | None) -> dict:
    """`--dop файл.json` → `kontekst.dop`: настройки шагов (папки вырезок и входов mv, обход ворот, образ, скрипт mv и т.п.; см. docstring shag_put/shag_gen)."""
    if not put:
        return {}
    with open(put, encoding='utf-8') as f:
        d = json.load(f)
    if not isinstance(d, dict):
        raise K.KontraktError(f'{put}: ожидается объект JSON {{ключ: значение}}')
    return d


def chitat_listy(put: str | None) -> list:
    if not put or not os.path.isfile(put):
        return []
    with open(put, encoding='utf-8') as f:
        d = json.load(f)
    return sorted(d) if isinstance(d, (dict, list)) else []


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Конвейер 75: одна команда на список номеров.')
    ap.add_argument('--spisok', required=True, help='файл номеров: «магазин:хеш» или 6 последних цифр, по номеру на строку')
    ap.add_argument('--papka', required=True, help='папка прогона (паспорта — в <папка>/<магазин>_<хеш>/pasport.json)')
    ap.add_argument('--suho', action='store_true', help='без Salad: шаги с машиной не вызываются (ne_provereno)')
    ap.add_argument('--potolok', type=float, default=15.0, help='потолок денег на папку прогона (с учётом прежних запусков), долл. (по умолчанию 15)')
    ap.add_argument('--listy', help='listy.json прогона (полные номера для коротких); по умолчанию <папка>/listy.json')
    ap.add_argument('--shagi', default=SHAGI_JSON, help='порядок шагов (по умолчанию shagi.json пакета)')
    ap.add_argument('--dop', help='файл JSON с настройками шагов → kontekst.dop (папки вырезок/входов mv, обход ворот, образ, скрипт mv)')
    a = ap.parse_args(argv)
    try:
        cfg = zagruzit_konfig(a.shagi)
        polnye = chitat_listy(a.listy or os.path.join(a.papka, 'listy.json'))
        nomera = K.chitat_spisok(a.spisok, polnye)
        dop = chitat_dop(a.dop)
    except (K.KontraktError, K.NomerError, OSError, json.JSONDecodeError) as e:
        print('ОШИБКА:', e, file=sys.stderr)
        return 2
    if not nomera:
        print('ОШИБКА: в списке нет номеров', file=sys.stderr)
        return 2
    kontekst = K.Kontekst(papka_progona=os.path.abspath(a.papka), suho=a.suho, potolok=a.potolok, versiya_koda=K.versiya_koda(), dop=dop)
    try:
        svodka = vypolnit(nomera, kontekst, cfg)
    except ZamokError as e:
        print('ОТКАЗ:', e, file=sys.stderr)
        return 3
    print(f'ИТОГ: товаров {svodka["tovarov"]}, итоги {svodka["itogi"]}, потрачено {svodka["potracheno"]:.3f} долл., '
          f'{"--suho " if a.suho else ""}сводка {os.path.join(kontekst.papka_progona, "svodka.json")}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
