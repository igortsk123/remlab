"""Одна боевая команда конвейера на список номеров (P0-1, `konveyer-75-plan-itog.md`, `konveyer-noch-razbivka.md` § 2).

    python3 -m tools.scout.konveyer.run --spisok <файл номеров> --papka <папка прогона> [--suho] [--potolok <долл.>] [--listy <listy.json>] [--shagi <shagi.json>]

• Порядок шагов — только `shagi.json`. Шаг — модуль с `run(tovar, kontekst) -> Rezultat` (`kontrakt.py`); модуля ещё нет — шаг «не подключён»: ne_provereno.
• Паспорт пишет только `pasport.py`; run.py записывает в него результат каждого шага и итог.
• Повтор той же команды пересчитывает ТОЛЬКО шаги, у которых сменился хеш входа (имя шага, версия его кода, sha входных файлов): стоит 0.
• `--suho` — без Salad: шаги с «mashina: true» не вызываются, ответ ne_provereno «нужна машина (--suho)»; они не бывают «прошла».
• После отказа шага (ne_proshla) следующие не запускаются (`ostanovka_posle_otkaza`): деньги не тратим на отклонённую форму; у них ne_provereno.
  Ключ `posle_otkaza` (список имён) — кроме этих шагов: они идут и после брака (упаковка и лист — модель у бракованного тоже есть);
  только без машины: платный шаг после брака не запускается, даже если назван. Нужного файла нет — берётся запасной по `zamena_vhoda`.
• Бракует только человек (владелец TG 3780–3788): ключ `pometka_vmesto_braka_s` (shagi-k5.json) — с этого шага отказ проверки программы
  пишется пометкой (`K.v_pometku`: polosa glazom): товар не останавливается, итог не «не готово», новой платной попытки нет — переделку решает человек.
  Ключ добавлен после расчёта — прежние отказы шаг не пересчитает (вход тот же): `--primenit-pometki` (`primenit_pometki.py`) проводит их через тот же
  `K.v_pometku` и пишет итог, бесплатно, шаги не зовёт (Z116, 25.12).
• МОДЕЛЬ КОДОМ (`zapas.py`): отказ put, два сбоя gen, потолок денег — в конце прогона коробка по размеру с фото и пометка «не дошёл: шаг — почему» (не «готово»).
• ВОРОТА `--vorota` (`vorota.py`): первая модель нейросети — на глаз; без ответа «годна» остальные не запускаются (код выхода 4).
• ПАРТИЯ — товары конвейера, а не одна команда (`partiya.py`, внутри `vypolnit` — мелкие прогоны, поток и прямой вызов тоже): набралось ≥ vorota_ot_tovarov без «годна» — ворота;
  набралось столько не из main без правок — отказ (код выхода 5); меньше — проба из ветки, в сводке `proba_ne_s_main`. Тариф — только low (код выхода 2). Числа — rules/konvejery-75.json.
• Потолок денег `--potolok` (долл., на папку прогона; поверх него — общий на конвейер по всем папкам, для любого платного прогона): шаг, который по оценке не влезает, не вызывается — ne_provereno «потолок денег».
• Сбой шага (исключение, нарушение договора, нет файла) — ne_provereno с причиной; прогон по остальным товарам идёт дальше.
• ПРОБА (`--potolok` > 0 или `dop.proba`) не пишет в боевые папки `~/remlab-logs/konveyer-75`: отказ до первой записи, пробуют на копии (`proba_v_boevuyu`).
• Замок `.konveyer.lock` в папке прогона: второй одновременный запуск на ту же папку отказывает.
• Замок по СПИСКУ (`zamok.py`): товар того же конвейера (имя файла шагов) не считается двумя прогонами сразу даже из разных папок — отказ, код выхода 3.
  Без замка: `--suho`, `--potolok 0` (платить нечем) и `dop.zamok_tovarov = false`.
• Память (`pamyat.py`): тяжёлые шаги — под heavy-slot с заявкой `pamyat_gb` и по товару в отдельном процессе; драйвер Salad — лёгкий держатель 0,3 ГБ.
• ПАЧКИ (совет 92, P1-А): шаги идут «все товары → шаг», не «товар → все шаги». Если у модуля шага с машиной есть `run_paket(tovary: list[Tovar], kontekst) -> {номер: Rezultat}`,
    run.py зовёт его ОДИН раз на всех, кому шаг нужен (кто уже посчитан, отказан или без входа — не входит); нет `run_paket` — по одному, как раньше. Пачки внутри
    (4–20 товаров, до 4 групп) режет сам шаг по `kontekst.dop['paket'] = {'min': 4, 'max': 20, 'grupp': 4}`. Деньги под пачку откладываются заранее (оценка × товаров),
    не хватает — лишние получают ne_provereno «потолок». Нет ответа на товар / сбой пакета — ne_provereno (деньги шаг записывает в Rezultat.dollary). Параметры попытки — ОДИН
    договор (приёмка 94): `tovar.popytka` — плоский накопительный словарь `parametry` из `povtor.py` (put, foto_glavnoe, seed_formy_plus, seed_tekstury_plus, chasti_po_materialam,
    stupen_upak, povorot_kodom, ...) = `parametry` последней записи `popytki` паспорта; `dop['popytka']` и `dop['popytka_po_nomeram']` нет. Шаг читает только `tovar.popytka.get(ключ)`;
    в хеш входа шага входят только ключи из поля `popytka` его записи в shagi.json (пустое значение — «первая попытка»), хеш считает только run.py. Переделка идёт кругами:
    после круга решения по всем, переделываемые — в следующий круг ВМЕСТЕ (их gen — одной пачкой).
• ПЕТЛЯ ПЕРЕДЕЛКИ (совет 91, разбивка § 6, приёмка 93/94): шаг дал ne_proshla → `povtor.reshit(pasport: dict, kontekst)` (пишет р.1) отвечает `Reshenie` (читается через `to_dict()`):
    reshenie 'popytka' (шаг возврата `shag_vozvrata`, плоский `parametry`, `popytka_tekst`) | 'stop' («не годен») | 'ne_provereno' («отказ без переделки»); kod, shag_otkaza, rychag.
    run.py пишет попытку в `popytki` (`prichina` = `popytka_tekst` как есть — povtor читает её обратно; `parametry`; `otkaz` {shag, kod}), снимает записи шагов от точки возврата,
    кладёт `parametry` в `tovar.popytka` и идёт снова. Платная новая генерация — решает run.py по порядку шагов (возврат на gen или раньше; повтор задания — нет).
    Лимиты run.py держит сам, не доверяя reshit: ≤ 3 генераций и ≤ 0,35 долл. на товар (с оценкой следующего прохода), ≤ 8 переделок, то же предложение дважды — стоп,
    тот же отказ (шаг + код + рычаг) дважды подряд — стоп страховкой run.py (`dop['otkaz_dvazhdy']`: 'otpechatok' — умолчание, 'kod' — грубее, без рычага, 'net' — только отпечаток повтора), ≤ 6 проходов за запуск;
    потрачено в папке ≥ 12 долл. — переделки выключены (первые попытки идут; 14 — стоп всего, --potolok); --suho и `dop.peredelka=false` — без переделок. `--bez-platnyh` — только местный пересчёт: шаг с машиной не зовётся, товар, которому он нужен, пропускается без записи.
    Не лечится / лимит — «не годен: причина; попыток N» (`itog.ne_godem = true`); не пробовали (--suho, 12 долл.) — «отказ без переделки», ne_godem = false.
Итог `готово` — `kontrakt.schitat_itog` по sha итогового GLB на диске. Сводка прогона — `svodka.json` рядом с товарами.
• Временное: TMPDIR и SLIM_TMP, не заданные снаружи, на время прогона → `<папка прогона>/.tmp` (`vremennoe_progona`): /tmp — маленький tmpfs, при упаковке обрезал GLB.
"""
import argparse
import contextlib
import importlib
import inspect
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import threading
import time

from .. import remlab_tmp as RTMP
from . import kodom as KD
from . import kontrakt as K
from . import otpechatok as OT
from . import pamyat as PM
from . import partiya as PT
from . import pasport as P
from . import razmery_istochniki as RI
from . import shag_salad as SL
from . import povtor as PV
from . import schet as SCH
from . import tarif
from . import vorota as VR
from . import vzamen_clore as VZ
from . import chistka as CH
from . import dorogi as DG
from . import zapas as ZP
from . import zamok as ZT
from . import zhurnal_tovara as ZH

HERE = os.path.dirname(os.path.abspath(__file__))
SHAGI_JSON = os.path.join(HERE, 'shagi.json')
BOEVYE = os.path.expanduser('~/remlab-logs/konveyer-75')          # только pakardev: там боевые папки, паспорта из которых читает страница конвейеров
PRAVILA_PARTII = os.path.join(HERE, '..', 'rules', 'konvejery-75.json')
KLYUCH_KONVEJERA = {'shagi': 'k1', 'shagi-k2': 'k2', 'shagi-k3': 'k3', 'shagi-k4': 'k4', 'shagi-k4-bez-chastej': 'k4'}


def pravila_partii(konvejer: str) -> tuple:
    """(потолок денег конвейера, долл. — K.BEZ_POTOLKA, если в правилах null; с какого числа товаров платный прогон — партия; папка общего счёта) — из rules/konvejery-75.json.
    Это ОДНО место, откуда берётся потолок конвейера (владелец TG 6234: отключён)."""
    with open(PRAVILA_PARTII, encoding='utf-8') as f:
        pr = json.load(f)
    po = {x['klyuch']: K.BEZ_POTOLKA if x['potolok_dollary'] is None else float(x['potolok_dollary']) for x in pr['konvejery']}
    return po.get(KLYUCH_KONVEJERA.get(konvejer, konvejer), min(po.values())), int(pr['vorota_ot_tovarov']), pr['schet_deneg']
def _prichina_ne_main() -> str:
    return K.ne_s_main()


def _papki_vseh_konvejerov() -> list:
    return SCH.vse_papki_konvejerov()


def _papki_konvejera(klyuch: str) -> list:
    return SCH.papki_konvejera(klyuch)


LOCK = '.konveyer.lock'
IMYA_TMP = '.tmp'                                   # с точкой: маски «*/*.glb» (счётчики моделей) её не видят
PLOHIE_DLYA_TMP = ('/tmp', '/dev/shm', '/mnt/hdd')  # tmpfs с квотой и переполненный диск: прогону оттуда временное не заводим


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
    c.setdefault('konvejer', os.path.splitext(os.path.basename(put))[0])        # ключ замка по списку: к1–к4 считают те же товары и друг другу не мешают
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


def klyuch_shlyuza_est() -> bool:
    from tools.scout import env_keys
    return bool(env_keys.get('VERCEL_AI_GATEWAY_KEY', legacy=()))          # значение не печатается и никуда не пишется


def shagi_bez_klyucha(cfg: dict) -> list[str]:
    """Шаги, которым нужен ключ шлюза (`nuzhen_klyuch` модуля), когда ключа нет."""
    nuzhny = []
    for imya in cfg['poryadok']:
        try:
            f = getattr(importlib.import_module(cfg['shagi'][imya]['modul']), 'nuzhen_klyuch', None)
        except Exception:  # noqa: BLE001 — сбой импорта назовёт сам прогон (`najti_shag`)
            continue
        if f and f():
            nuzhny.append(imya)
    return [] if not nuzhny or klyuch_shlyuza_est() else nuzhny


SHAGI_S_GLTFPACK = ('shag_forma', 'shag_forma_post', 'shag_upak')     # читают и пакуют сжатые модели


def shagi_bez_programm(cfg: dict) -> list[str]:
    """Шаги, которым нужен gltfpack, когда его нет: это сбой машины, а не брак товаров — без него все сжатые модели ушли бы «на глаз»."""
    nuzhny = [i for i in cfg['poryadok'] if cfg['shagi'][i]['modul'].rsplit('.', 1)[-1] in SHAGI_S_GLTFPACK]
    if not nuzhny:
        return []
    scout = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if scout not in sys.path:
        sys.path.insert(0, scout)
    import mesh_rovno_razmer as RR  # путь берём тот же, которым пользуются сами шаги
    return [] if shutil.which(RR.GLTFPACK) else nuzhny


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


def popytka_shaga(cfg_shaga: dict, tovar: K.Tovar) -> dict:
    """Часть плоской `tovar.popytka`, которая входит в хеш ЭТОГО шага: ключи из поля `popytka` его записи в shagi.json. Пустое значение (None/0/False — «первая попытка»)
    ключом не считается: первая попытка и переделка, не менявшая этот ключ, дают один хеш."""
    pop = getattr(tovar, 'popytka', None) or {}
    return {k: pop[k] for k in cfg_shaga.get('popytka', []) if pop.get(k) not in (None, 0, False, '')}


def vhod_shaga(imya: str, cfg_shaga: dict, versiya: str, tovar: K.Tovar, f_vnesh=None, kontekst=None, bez_koda: bool = False) -> str:
    """Хеш входа шага. `bez_koda` — тот же вход без sha файла модуля («данные»; версия из shagi.json остаётся): равен у записи и сейчас → сменился только код модуля, вход по смыслу тот же."""
    sha_vhodov = {}
    for f in cfg_shaga.get('vhod', []):
        p = tovar.fayly.get(f)
        sha_vhodov[f] = K.sha_fayla(p) if p and os.path.isfile(p) else getattr(tovar, 'ubrano', {}).get(p, 'net')   # убранный чисткой — прежний sha
    ps = popytka_shaga(cfg_shaga, tovar)
    if ps:                                                                      # параметры переделки ЭТОГО шага (ключи — `popytka` в shagi.json): иначе повтор не пересчитает; хеш считает только run.py
        sha_vhodov['popytka'] = K.sha_dannyh(ps)
    if f_vnesh:                                                                 # внешний вход шага (фото магазина и т.п.), если шаг его объявил
        try:
            sha_vhodov['vneshnij'] = K.sha_dannyh(f_vnesh(tovar, kontekst))
        except Exception as e:  # noqa: BLE001 — сбой чтения внешнего входа не валит прогон: шаг сам ответит ne_provereno, хеш стабилен
            sha_vhodov['vneshnij'] = f'oshibka:{type(e).__name__}'
    else:
        sha_vhodov['nomer'] = tovar.nomer
    f_dop = getattr(sys.modules.get(cfg_shaga.get('modul', '')), 'dop_vhod', None)  # необязательный вход сверх файлов (части для цвета): пусто/нет — в хеш не входит, прежние записи не пересчитываются
    if callable(f_dop):
        try:
            dv = f_dop(tovar, kontekst)
        except Exception as e:  # noqa: BLE001 — как у внешнего входа: хеш стабилен, шаг ответит сам
            dv = f'oshibka:{type(e).__name__}'
        if dv:
            sha_vhodov['dop'] = K.sha_dannyh(dv)
    return K.vhod_sha_shaga(imya, str(cfg_shaga.get('versiya', '0')) if bez_koda else versiya, sha_vhodov)     # «данные»: версия из shagi.json остаётся (рычаг «результат шага изменился»), sha модуля — нет


def _popravit_storony_krovati(pas, tovar: K.Tovar, kontekst: K.Kontekst, log) -> None:
    """Переставленные стороны кровати в `vhod.razmery` паспорта — исправить ДО шагов (14.12, «Табия»): пишет это поле только `put`, а старый кадр он может уже не брать
    («класс не определён») или его нет в цепочке, и прогон без разового dop снова считал бы по переставленным. Верные стороны: поля карточки («Длина» — вглубь), нет их — dop['razmery']."""
    dop = kontekst.dop or {}
    rz = (pas.d.get('vhod') or {}).get('razmery')
    kart = (dop.get('kartochki') or {}).get(tovar.nomer) or {}
    if not isinstance(rz, dict) or not RI.krovat(kart.get('role') or (dop.get('roli') or {}).get(tovar.nomer), kart.get('name')):
        return
    verno = None
    if kart.get('razmery_sm') or kart.get('params'):
        from . import shag_forma as SF                                          # тянет numpy — только кровати с карточкой
        k = SF.kartochka(tovar, kontekst)
        if k['istochnik'].startswith('kontekst.'):
            verno = (k['card_cm'][0], k['card_cm'][2])
    if verno is None:
        d = (dop.get('razmery') or {}).get(tovar.nomer) or {}
        verno = (d.get('sh'), d.get('g'))
    novye = RI.storony_krovati(rz, verno)
    if not novye:
        return
    bylo_stalo = f'Ш {rz.get("sh")} → {novye["sh"]}, Г {rz.get("g")} → {novye["g"]}'
    if kontekst.suho:                                                          # пробный прогон вход паспорта не меняет (и в памяти: записи шагов сохранили бы его)
        log(f'   {tovar.nomer}: стороны кровати в паспорте переставлены — исправил бы: {bylo_stalo}')
        return
    pas.d['vhod'] = {**pas.d['vhod'], 'razmery': novye}
    pas.zapisat()
    log(f'   {tovar.nomer}: стороны кровати в паспорте были переставлены: {bylo_stalo}')


class Sostoyanie:
    """Товар в прогоне: паспорт, файлы, что считали, деньги, причина остановки."""

    def __init__(self, nomer: str, kontekst: K.Kontekst, cfg: dict, log=print):
        self.nomer = nomer
        papka = K.papka_tovara(kontekst.papka_progona, nomer)
        suho_po_gotovomu = kontekst.suho and os.path.isfile(os.path.join(papka, P.IMYA_FAYLA_PASPORTA))
        # замок на товар — на всё время пачки: читаем паспорт уже под ним (15.12: старая копия легла поверх свежих паспортов)
        self.zamok = papka if not suho_po_gotovomu and ZT.vzyat_tovar(papka) else None
        zanyat = not suho_po_gotovomu and not self.zamok
        self.pas = P.Pasport.otkryt(papka, nomer, kontekst.versiya_koda)
        self.pas.bez_otkaza = True
        if zanyat:
            self.pas.konflikt = 'товар сейчас считает другой прогон — не трогаю'
        # --suho по товару с паспортом: ни паспорта, ни файлов не трогаем (15.12: сухой прогон к2 снял glb у …635164805). Нового товара это не касается —
        # в пустой папке сухой прогон по-прежнему кладёт пробный паспорт: по нему собирают настройки и смотрят, что встанет
        self.tolko_chtenie = self.pas.tolko_chtenie = suho_po_gotovomu or zanyat
        vernuli = '' if self.tolko_chtenie else self.pas.vosstanovit_ostatok(cfg['poryadok'], platnye_shagi(cfg))
        if vernuli:
            log(f'   {nomer}: прошлый прогон оборван ({vernuli}) — вернул прежний результат')
        for im, pr in self.pas.proverit_fayly(cfg['poryadok']):
            log(f'   {nomer}: шаг {im} снят — {pr}')
        self.tovar = K.Tovar(nomer, papka, self.pas.fayly())
        self.tovar.ubrano = self.pas.ubrannye()
        _popravit_storony_krovati(self.pas, self.tovar, kontekst, log)
        # платный шаг за формой (части PartLLM к3/к4, читают форму или сделанное из неё): непринятый поставленный файл сменил бы его вход и потратил деньги
        por = list(cfg.get('poryadok') or [])
        posle_formy = por[por.index('forma') + 1:] if 'forma' in por else []
        self.tovar.postavlen_pri_neproverennom = not any(cfg.get('shagi', {}).get(i, {}).get('mashina') for i in posle_formy)
        self.podmena, self.log = None, log
        self.schitano: list = []
        self.dollary = 0.0
        self.stop = None
        self.godnaya = None if self.tolko_chtenie else self.pas.zapomnit_godnuyu()  # прежний результат: ни обрыв, ни сбой, ни худшая попытка его не сотрут
        self.otvergnutoe = False                                                   # этот вход уже давал модель хуже годной — дальше по товару не идём
        self.ne_prim = None                                                        # «шаг к товару не относится» (ковёр/картина) — причина; остальные шаги тоже ne_primenyaetsya
        self.dannye: dict = {}                                                     # шаг → хеш входа без кода, посчитанный в этом запуске
        self.pochemu: dict = {}                                                     # шаг → почему пересчитан по отпечатку
        self.sokhraneno: list = []                                                 # шаги, где неудачная новая попытка не затёрла прошедший результат
        self.prichina_ne_godem = ''
        self.ne_godem = True


def platnye_shagi(cfg: dict) -> set:
    return {i for i, s in (cfg.get('shagi') or {}).items() if s.get('mashina')}


def razobrat_shag(imya: str, cfg: dict, podmena: dict | None = None) -> dict:
    """Всё о шаге для одного круга: функция, версия, внешний вход, пакетный вход `run_paket` (необязателен; подмена — 4-й элемент кортежа)."""
    sh = cfg['shagi'][imya]
    f, versiya, net = najti_shag(imya, sh, podmena)
    f_vnesh = f_paket = bez = gotovo = None
    if f is not None:
        if podmena and imya in podmena:
            p = podmena[imya]
            f_vnesh = p[2] if len(p) > 2 else None
            f_paket = p[3] if len(p) > 3 else None
        else:
            mod = sys.modules.get(sh['modul'])
            f_vnesh = getattr(mod, 'vneshnij_vhod', None) if mod else None
            f_paket = getattr(mod, 'run_paket', None) if mod else None
            bez = getattr(mod, 'bez_mashiny', None) if mod else None
            gotovo = getattr(mod, 'gotovo_bez_mashiny', None) if mod else None
        if not callable(f_paket):
            f_paket = None
    pamyat = 0.0 if (podmena and imya in podmena) or f is None or f_paket is not None else PM.gb_shaga(sh)      # подменная функция (тесты) в отдельный процесс не передаётся
    return {'imya': imya, 'sh': sh, 'f': f, 'versiya': versiya, 'net': net, 'f_vnesh': f_vnesh, 'f_paket': f_paket, 'bez': bez, 'gotovo': gotovo, 'pamyat': pamyat}


def nuzhna_mashina(R: dict, tovar: K.Tovar, kontekst: K.Kontekst | None = None) -> bool:
    """Шаг с машиной в shagi.json, но модуль сам говорит, что этому товару она не нужна (`bez_mashiny`: модель из кода; `gotovo_bez_mashiny`: результат уже посчитан)."""
    return bool(R['sh'].get('mashina')) and not (R.get('bez') and R['bez'](tovar)) and not (R.get('gotovo') and R['gotovo'](tovar, kontekst))


def _kod_bez_novogo_vhoda(st: Sostoyanie, sh: dict, z: dict | None, dsha: str, kontekst: K.Kontekst) -> bool:
    """Прошедший ПЛАТНЫЙ шаг (машина), у которого вход по смыслу тот же (хеш без sha модуля совпал с записанным; версия из shagi.json входит в хеш), а изменился только sha файла модуля, не пересчитывается:
    правка кода не должна жечь деньги и терять готовое (потеря 258224, 12.12). Свободные шаги считаются как раньше (смена кода формы пересчитывает форму за 0 долл.).
    Принудительно — dop['pereschet']. У записей без dannye_sha (до этой правки) — как раньше."""
    if (kontekst.dop or {}).get('pereschet'):
        return False
    if not z or z.get('status') != 'proshla' or not z.get('dannye_sha') or z['dannye_sha'] != dsha:
        return False
    return bool(sh.get('mashina')) and st.pas.vyhod_na_meste(z['imya'])


NE_PRIM_VEDET = ('put', 'forma')   # шаги, чьё ne_primenyaetsya = «не меш, плоскость рисует код» → все следующие шаги тоже ne_primenyaetsya (совет 297 § 1.2); `cfg['ne_primenyaetsya_vedet_dalshe']` — иначе


def _ne_prim_zapomnit(st: Sostoyanie, imya: str, status: str, prichina: str, cfg: dict) -> None:
    if status == 'ne_primenyaetsya' and imya in cfg.get('ne_primenyaetsya_vedet_dalshe', NE_PRIM_VEDET) and not KD.est(st.tovar):   # зеркало/картина: модель строит код (kodom.py), шаги идут своим порядком
        st.ne_prim = f'шаг {imya}: {prichina}'


def _bez_postavlen(pas, tovar: K.Tovar, imya: str, cfg: dict) -> bool:
    """6а: у к3/к4 (платные части за формой) при «не проверено» формы (на глаз) поставленный файл лежит и идёт на страницу, но входом шагов до платного
    (швы, части) не служит: сменился бы вход частей — повтор пересчитал бы их за деньги. После платного шага и при браке формы — как раньше."""
    if tovar.postavlen_pri_neproverennom or 'glb_postavlen' not in tovar.fayly:
        return False
    z = pas.zapis('forma')
    if not z or z.get('status') != 'ne_provereno':
        return False
    por = list(cfg.get('poryadok') or [])
    if imya not in por or 'forma' not in por:
        return False
    platnye = [i for i in por[por.index('forma') + 1:] if cfg.get('shagi', {}).get(i, {}).get('mashina')]
    return bool(platnye) and por.index(imya) <= por.index(platnye[0])


def _podstavit_vhody(tovar: K.Tovar, sh: dict, cfg: dict, bez_postavlen: bool = False) -> None:
    zamena = cfg.get('zamena_vhoda') or {}                                        # брак не останавливает (shagi-k2.json): шаг не дал файла — дальше идёт предыдущий
    for imya_f in sh.get('vhod', []):
        zapas = zamena.get(imya_f)
        while zapas and imya_f not in tovar.fayly:
            if zapas in tovar.fayly and not (bez_postavlen and zapas == 'glb_postavlen'):
                tovar.fayly[imya_f] = tovar.fayly[zapas]
            zapas = zamena.get(zapas)


def _zapusk_dlya_vozvrata(st: Sostoyanie, cfg: dict, kontekst: K.Kontekst):
    """Вызов бесплатного шага ради убранного чисткой файла (`chistka.vernut`); паспорт шага не переписывается."""
    def zapustit(imya: str, vernut_vhody):
        R = razobrat_shag(imya, cfg, st.podmena)
        if R['f'] is None or R['sh'].get('mashina'):
            return K.ne_provereno(R.get('net') or 'платный шаг ради убранного файла не повторяю')
        _podstavit_vhody(st.tovar, R['sh'], cfg, _bez_postavlen(st.pas, st.tovar, imya, cfg))
        vhody = [st.tovar.fayly[f] for f in R['sh'].get('vhod', []) if f in st.tovar.fayly]
        beda = vernut_vhody([p for p in vhody if p in st.pas.ubrannye()])
        if beda:
            return K.ne_provereno(beda)
        st.tovar.razresheno = frozenset(R['sh'].get('vhod', []))
        slot = PM.Slot(imya, R['pamyat'], st.log)
        try:
            return _vyzvat_odin(R, slot, st, kontekst)
        finally:
            slot.otpustit()
    return zapustit


def _po_otpechatku(st: Sostoyanie, imya: str, z: dict, cfg: dict, kontekst: K.Kontekst) -> str:
    """Бесплатный шаг с тем же входом: изменились ли его зависимости (otpechatok.py). → причина пересчёта или ''.
    Нет поля у старой записи — считаем совпавшим и записываем. Если после шага есть посчитанные платные, не пересчитываем НИЧЕГО (форма и краска остаются
    парой одного поколения), в запись — `ustarelo`, товар — на глаз; заново — отдельным запуском с dop `otpechatok_platnye` и потолком."""
    if not OT.besplatnyj(imya, cfg['shagi'][imya]) or z.get('status') == 'ne_provereno':
        return ''
    tek, bylo = OT.snimok(cfg['shagi'][imya]), z.get('zavisit')
    if not OT.raznica(bylo, tek):
        if tek and (bylo != tek or 'ustarelo' in z):                              # поля ещё нет, список дополнили или код вернулся прежним
            z['zavisit'] = tek
            z.pop('ustarelo', None)
            st.pas.zapisat()
        return ''
    dop = kontekst.dop or {}
    if dop.get('bez_otpechatka') or os.environ.get(OT.VYKL_ENV):
        return ''
    pochemu = OT.prichina(bylo, tek)
    platnye = OT.platnye_posle(st.pas, imya, cfg)
    if platnye and not (dop.get('otpechatok_platnye') and not kontekst.suho and kontekst.potolok > 0):
        metka = f'{pochemu}; после него посчитаны платные: {", ".join(platnye)}'
        if z.get('ustarelo') != metka:
            z['ustarelo'] = metka
            st.pas.zapisat()
        return ''
    return pochemu


def bez_platnyh(kontekst: K.Kontekst) -> bool:
    """--bez-platnyh (или `dop.bez_platnyh`): пересчёт только бесплатных местных шагов, шаг с машиной не вызывается никогда."""
    return bool((kontekst.dop or {}).get('bez_platnyh'))


def _propustit_bez_platnyh(st: Sostoyanie, imya: str) -> None:
    """Товару нужен шаг с машиной (сменился вход, висящая попытка переделки в `popytki` меняет хеш gen и т.п.), а прогон — только местный:
    товар пропускается целиком — паспорт не пишется, шаги после этого не вызываются, денег нет, прежний результат на месте.
    Z116 25.12 (рабочий 7): пересчёт cvet у …947901 сам ушёл в платный gen из попытки «pereschet_chastej»; `--skolko-peresschet` её не видит."""
    st.pas.konflikt = f'нужен платный шаг {imya} (--bez-platnyh) — товар пропущен: шаг не вызывался, паспорт не записан'
    st.tolko_chtenie = st.pas.tolko_chtenie = True
    st.godnaya = None


def _plan_shaga(st: Sostoyanie, R: dict, cfg: dict, kontekst: K.Kontekst, rezerv: float = 0.0) -> tuple:
    """Что делать с шагом у товара. → ('propusk'|'rez'|'vyzvat', Rezultat | None, вход-sha). `rezerv` — деньги, уже отложенные под других в той же пачке."""
    imya, sh, pas, tovar = R['imya'], R['sh'], st.pas, st.tovar
    if pas.konflikt:                                                              # паспорт чужой: по товару ничего не делаем и не платим
        return 'propusk', None, ''
    _podstavit_vhody(tovar, sh, cfg, _bez_postavlen(pas, tovar, imya, cfg))
    vsha = vhod_shaga(imya, sh, R['versiya'], tovar, R['f_vnesh'], kontekst)
    stop = None if imya in (cfg.get('posle_otkaza') or ()) and not sh.get('mashina') else st.stop   # брак выше этому шагу не помеха
    z = pas.zapis(imya)
    dsha = vhod_shaga(imya, sh, R['versiya'], tovar, R['f_vnesh'], kontekst, bez_koda=True)
    st.dannye[imya] = dsha
    if stop is None and pas.nuzhen_pereschet(imya, vsha, suho=kontekst.suho) and _kod_bez_novogo_vhoda(st, sh, z, dsha, kontekst):
        if z:
            _ne_prim_zapomnit(st, imya, z['status'], z.get('prichina', ''), cfg)
        return 'propusk', None, vsha                                                # сменился только код шага, вход тот же, результат цел — не пересчитываем
    tot_zhe = stop is None and not pas.nuzhen_pereschet(imya, vsha, suho=kontekst.suho)
    if tot_zhe and z:
        pochemu = _po_otpechatku(st, imya, z, cfg, kontekst)
        if pochemu:
            st.pochemu[imya] = pochemu
            st.log(f'   {tovar.nomer}: {imya} — пересчёт: {pochemu}')
            tot_zhe = False
    if tot_zhe:
        if z and _otkaz_ostanavlivaet(imya, z['status'], z.get('chisla'), cfg):
            st.stop = st.stop or f'шаг {imya} не прошёл: {z.get("prichina", "")}'  # отказ прошлого запуска держит и этот: на отклонённое денег не тратим
        if z:
            _ne_prim_zapomnit(st, imya, z['status'], z.get('prichina', ''), cfg)   # шаг не менялся, «не относится» всё равно ведёт дальше
        return 'propusk', None, vsha                                                # ничего не изменилось — стоит 0
    if stop is not None and z and z['status'] == 'ne_provereno' and z.get('vhod_sha') == vsha:
        return 'propusk', None, vsha                                                # «не запускался» уже записано при том же входе — повтор стоит 0
    if stop is None and pas.otvergnuto(imya, vsha):                                # эта новая попытка уже была и вышла хуже прежней годной — повторно не платим
        if not (z and z['status'] == 'proshla' and pas.vyhod_na_meste(imya)):       # прежнего результата шага уже нет — дальше не идём, вернём годную целиком
            st.otvergnutoe, st.stop = True, 'этот вход уже давал модель хуже прежней годной'
        return 'propusk', None, vsha
    tovar.razresheno = frozenset(sh.get('vhod', []))                               # шаг читает ТОЛЬКО объявленные в shagi.json входы
    if st.ne_prim is not None and stop is None:
        return 'rez', K.ne_primenyaetsya(st.ne_prim), vsha                       # не ne_provereno: шаг к товару не относится, а не «не успели»
    if stop is not None:
        return 'rez', K.ne_provereno(f'не запускался: {stop}'), vsha
    if R['f'] is None:
        return 'rez', K.ne_provereno(R['net']), vsha
    net_f = [fn for fn in sh.get('vhod', []) if fn not in tovar.fayly or not os.path.isfile(tovar.fayly[fn])]
    if net_f and not st.tolko_chtenie and all(tovar.fayly.get(fn) in tovar.ubrano for fn in net_f):
        beda = CH.vernut(pas, [tovar.fayly[fn] for fn in net_f], _zapusk_dlya_vozvrata(st, cfg, kontekst), st.log)
        st.tovar.ubrano = pas.ubrannye()
        tovar.razresheno = frozenset(sh.get('vhod', []))
        if beda:
            return 'rez', K.ne_provereno(beda), vsha
        vsha = vhod_shaga(imya, sh, R['versiya'], tovar, R['f_vnesh'], kontekst)
        st.dannye[imya] = vhod_shaga(imya, sh, R['versiya'], tovar, R['f_vnesh'], kontekst, bez_koda=True)
        net_f = []
    if net_f:
        return 'rez', K.ne_provereno(f'нет входа от предыдущих шагов: {", ".join(net_f)}'), vsha
    mashina = nuzhna_mashina(R, tovar, kontekst)
    if kontekst.suho and mashina:
        return 'rez', K.ne_provereno('нужна машина (--suho): шаг не вызывался'), vsha
    if mashina and bez_platnyh(kontekst):
        _propustit_bez_platnyh(st, imya)
        return 'propusk', None, vsha
    clore =imya == 'gen' and kontekst.clore_platno                             # на Clore только шаг gen; Salad внутри него (форма к3) режет сам шаг
    if mashina and not clore and not kontekst.mozhno_potratit(float(sh.get('ocenka_dollary', 0)) + rezerv):
        return 'rez', K.ne_provereno(f'{K.PRICHINA_POTOLOK}: потрачено {kontekst.potracheno:.3f} из {kontekst.potolok:.2f} долл., шагу нужно ≈ {sh.get("ocenka_dollary", 0)}'
                                     + (f' (+ {rezerv:.2f} отложено на пачку)' if rezerv else '')), vsha
    if st.tolko_chtenie:                                                        # и бесплатный шаг пишет файлы в папку товара — не вызываем
        return 'rez', K.ne_provereno('нужен пересчёт (--suho): шаг не вызывался, паспорт и файлы не тронуты'), vsha
    return 'vyzvat', None, vsha


def _otvet_shaga(rez) -> K.Rezultat:
    """Ответ шага → проверенный Rezultat; любая беда → ne_provereno с причиной."""
    try:
        if not isinstance(rez, K.Rezultat):
            raise K.KontraktError(f'шаг вернул {type(rez).__name__}, а не Rezultat')
        rez.proverit()
        return rez
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    except K.KontraktError as e:
        return K.ne_provereno(f'шаг нарушил договор: {e}')


def _vyzvat(f, tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    s = len(PM.OTKAZY)
    return PM.po_resursu({tovar.nomer: _vyzvat_shag(f, tovar, kontekst)}, [tovar], s)[tovar.nomer]


def _vyzvat_shag(f, tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    try:
        return _otvet_shaga(f(tovar, kontekst))
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    except K.KontraktError as e:
        return K.ne_provereno(f'шаг нарушил договор: {e}')
    except Exception as e:  # noqa: BLE001
        return K.ne_provereno(f'сбой шага: {type(e).__name__}: {str(e)[:200]}')


def _vyzvat_odin(R: dict, slot: PM.Slot, st: Sostoyanie, kontekst: K.Kontekst) -> K.Rezultat:
    """Шаг по одному товару; тяжёлый (`pamyat` > 0) — под слотом и в отдельном процессе."""
    if R['pamyat'] > 0:
        otkaz = slot.vzyat()
        if otkaz:
            return PM.zhdet(otkaz)
        rez = PM.v_processe(R['sh']['modul'], st.tovar, kontekst)
        if rez is not None:
            return rez
    return _vyzvat(R['f'], st.tovar, kontekst)


def _vyzvat_paket(f_paket, sostoyaniya: list, kontekst: K.Kontekst, zamena=None) -> dict:
    """`run_paket(tovary, kontekst) -> {номер: Rezultat}` ОДИН раз на всех, кому шаг нужен. → {номер: Rezultat}; нет ответа на товар / сбой — ne_provereno."""
    tovary = [s.tovar for s in sostoyaniya]
    nachalo = len(PM.OTKAZY)
    try:
        otvet = f_paket(tovary, kontekst)
        if not isinstance(otvet, dict):
            raise K.KontraktError(f'run_paket вернул {type(otvet).__name__}, а не словарь {{номер: Rezultat}}')
        if zamena:                                  # до «ждёт ресурса»: замене нужна причина первого ответа
            otvet = zamena(f_paket, tovary, kontekst, otvet)
    except Exception as e:  # noqa: BLE001
        pr = f'сбой пакета: {type(e).__name__}: {str(e)[:200]}'
        return PM.po_resursu({s.nomer: K.ne_provereno(pr) for s in sostoyaniya}, tovary, nachalo)
    out = {}
    for s in sostoyaniya:
        if s.nomer not in otvet:
            out[s.nomer] = K.ne_provereno('run_paket не вернул результата по этому товару')
        else:
            out[s.nomer] = _otvet_shaga(otvet[s.nomer])
    return PM.po_resursu(out, tovary, nachalo)


def _otkaz_ostanavlivaet(imya: str, status: str, chisla: dict | None, cfg: dict) -> bool:
    """Отказ шага останавливает товар (`ostanovka_posle_otkaza`) — кроме пометки программы (`K.v_pometku`): бракует только человек, товар идёт до покраски."""
    if status != 'ne_proshla' or not cfg.get('ostanovka_posle_otkaza', True):
        return False
    return not (K.pometka_vmesto_braka(imya, cfg) and K.na_proverke({'status': status, 'chisla': chisla}))


def _zapisat_rez(st: Sostoyanie, imya: str, rez: K.Rezultat, vsha: str, t0: float, cfg: dict, kontekst: K.Kontekst) -> None:
    if not rez.vremya_s:
        rez.vremya_s = round(time.time() - t0, 3)
    if K.v_pometku(imya, rez, cfg):                                      # до записи: итог, переделка и страница видят пометку, не брак
        st.log(f'   {st.tovar.nomer}: {imya} — пометка программы (бракует только человек): {str(rez.prichina)[:160]}')
    z0 = st.pas.zapis(imya)
    if cfg['shagi'].get(imya, {}).get('mashina') and rez.status != 'proshla' and z0 and z0['status'] == 'proshla' \
            and z0.get('dannye_sha') and z0['dannye_sha'] == st.dannye.get(imya) and st.pas.vyhod_na_meste(imya):
        # вход тот же (принудительный пересчёт и т.п.): неудачная новая попытка платного шага не затирает прошедший результат; при СМЕНЕ входа результат прежнего входа не держим: запись и файлы остаются, в паспорт — строка ne_zatert (не в popytki: лимиты переделок не трогаем) и деньги
        st.pas.d.setdefault('ne_zatert', []).append({'shag': imya, 'status': rez.status, 'prichina': str(rez.prichina)[:200], 'dollary': round(float(rez.dollary), 6)})
        st.pas.d['dollary_vsego'] = round(st.pas.d['dollary_vsego'] + float(rez.dollary), 6)
        P.dobavit_clore(st.pas.d, rez)
        st.pas.zapisat()
        _uchest(kontekst, rez)
        st.dollary += rez.dollary
        st.schitano.append(imya)
        st.sokhraneno.append(imya)
        return
    polya = {}
    if imya in cfg['shagi'] and OT.besplatnyj(imya, cfg['shagi'][imya]):
        tek = OT.snimok(cfg['shagi'][imya])
        if tek:
            polya['zavisit'] = tek
        if st.pochemu.get(imya):
            polya['pereschet_pochemu'] = st.pochemu.pop(imya)
    st.pas.zapisat_shag(imya, rez, vsha, cfg['poryadok'], dannye_sha=st.dannye.get(imya), polya=polya)
    st.tovar.fayly = st.pas.fayly()
    st.tovar.ubrano = st.pas.ubrannye()
    _uchest(kontekst, rez)
    st.dollary += rez.dollary
    st.schitano.append(imya)
    if _otkaz_ostanavlivaet(imya, rez.status, rez.chisla, cfg):
        st.stop = st.stop or f'шаг {imya} не прошёл: {rez.prichina}'       # причина — первого брака
    _ne_prim_zapomnit(st, imya, rez.status, rez.prichina, cfg)


POROG_KARTINOK = 0.9             # канва, шаг 3: картинки есть меньше чем у 90 % товаров — платную генерацию не отправлять
PREDOHRANITEL_OT = 10            # на досчёте нескольких товаров доля ничего не значит: 1 из 2 — это не «вход сломан»


def predohranitel_kartinok(R: dict, sostoyaniya: list, kontekst: K.Kontekst) -> str:
    """'' — отправлять можно; иначе причина. Только пакетный платный шаг, чей вход — одна картинка (`vhod` == ['rgba'], генерация): на следующих
    шагах брак формы ожидаем и пачку не держит. Считаются все товары списка, кому модель делает нейросеть; уже прошедшие шаг — «с картинкой».
    Порог: `porog_kartinok` в dop (0 — выключить осознанно), иначе `porog_vhoda` шага в shagi.json, иначе 0,9."""
    sh = R['sh']
    if not sh.get('mashina') or sh.get('vhod') != ['rgba']:
        return ''
    porog = (kontekst.dop or {}).get('porog_kartinok', sh.get('porog_vhoda', POROG_KARTINOK))
    vsego = est = 0
    for st in sostoyaniya:
        if st.ne_prim is not None or (R.get('bez') and R['bez'](st.tovar)):
            continue
        vsego += 1
        z = st.pas.zapis(R['imya'])
        est += bool((z and z['status'] == 'proshla') or ('rgba' in st.tovar.fayly and os.path.isfile(st.tovar.fayly['rgba'])))
    if vsego < PREDOHRANITEL_OT or est >= float(porog) * vsego:
        return ''
    return (f'предохранитель: картинки есть только у {est} из {vsego} товаров ({100 * est // vsego} %) при пороге {float(porog):.0%} — платный шаг не запускал; '
            f'почините вход и повторите команду или, осознанно, --dop с {{"porog_kartinok": 0}}')


def _sberech_godnuyu(st: Sostoyanie, imya: str, vid: str, cfg: dict, kontekst: K.Kontekst, log) -> None:
    """До шага: копия того из прежней годной, что он может переписать (паспорт; файлы — лениво). Все файлы — только перед шагом, дающим новую модель."""
    if not st.godnaya:
        return
    por, m = cfg['poryadok'], P.SHAG_MODELI
    if vid != 'vyzvat':
        imena = set()                                                           # шаг файлов не пишет — только паспорт
    elif imya == m and st.godnaya['itog']['status'] == 'gotovo':
        imena = None
    else:
        imena = {imya}                                                          # и перепроверка той же модели: обрыв или сбой вернут прежнее
    if not st.pas.sberech_godnuyu(st.godnaya, imena) and imena is None:
        log(f'   {K.korotkij_nomer(st.nomer)}: прежняя модель до новой генерации перепроверена и переписана — держим свежий вердикт')
        st.pas.zabyt_godnuyu()
        st.godnaya = None


def _schitat_na_salad(R: dict, ochered: list, salad: dict, sostoyaniya: list, cfg: dict, kontekst: K.Kontekst, log) -> None:
    """Товары шага, которым не дали своих ядер, — пачкой на Salad; не посчитанные там ждут свой слот, как раньше."""
    imya, t0 = R['imya'], time.time()
    otvety = SL.paket(imya, R, [st.tovar for st, _ in ochered], kontekst, salad, nomera=[s.nomer for s in sostoyaniya], log=log)
    slot = PM.Slot(imya, R['pamyat'], log)
    try:
        for st, vsha in ochered:
            rez = otvety.get(st.nomer)
            if rez is None:
                t0 = time.time()
                rez = _vyzvat_odin(R, slot, st, kontekst)
            _zapisat_rez(st, imya, rez, vsha, t0, cfg, kontekst)
            ZP.schitat_sboj(st.pas, imya, rez.status, rez.prichina)
    finally:
        slot.otpustit()


def _krug(sostoyaniya: list, cfg: dict, kontekst: K.Kontekst, podmena: dict | None, log) -> None:
    """Один круг: ВСЕ товары шаг за шагом (не товар за товаром). Шаг с машиной и `run_paket` — один вызов на всех, кому он нужен (совет 92, P1-А:
    75 товаров — не 75 холодных стартов); без `run_paket` или без машины — по одному, как раньше."""
    for st in sostoyaniya:
        st.stop = None
        st.ne_prim = None
    for imya in cfg['poryadok']:
        R = razobrat_shag(imya, cfg, podmena)
        if R['f_paket'] is None:
            salad = SL.nastrojka(R, kontekst)                                   # не дали свой слот за N мин — остаток товаров шага пачкой на Salad (P-072)
            slot = PM.Slot(imya, R['pamyat'], log, zhdat_s=salad['zhdat_slota_s'] if salad else None)
            na_salad: list = []
            try:
                for st in sostoyaniya:
                    t0 = time.time()
                    vid, rez, vsha = _plan_shaga(st, R, cfg, kontekst)
                    if vid == 'propusk':
                        continue
                    _sberech_godnuyu(st, imya, vid, cfg, kontekst, log)
                    if vid == 'vyzvat':
                        if salad and (na_salad or slot.vzyat()):
                            na_salad.append((st, vsha))
                            continue
                        rez = _vyzvat_odin(R, slot, st, kontekst)
                    _zapisat_rez(st, imya, rez, vsha, t0, cfg, kontekst)
                    if vid == 'vyzvat' and not kontekst.suho:
                        ZP.schitat_sboj(st.pas, imya, rez.status, rez.prichina)
            finally:
                slot.otpustit()
            if na_salad:
                _schitat_na_salad(R, na_salad, salad, sostoyaniya, cfg, kontekst, log)
            continue
        t0 = time.time()
        nuzhny, rezerv, ocenka = [], 0.0, float(R['sh'].get('ocenka_dollary', 0)) if R['sh'].get('mashina') else 0.0
        for st in sostoyaniya:
            vid, rez, vsha = _plan_shaga(st, R, cfg, kontekst, rezerv)
            if vid != 'propusk':
                _sberech_godnuyu(st, imya, vid, cfg, kontekst, log)
            if vid == 'rez':
                _zapisat_rez(st, imya, rez, vsha, t0, cfg, kontekst)
            elif vid == 'vyzvat':
                nuzhny.append((st, vsha))
                rezerv += ocenka if nuzhna_mashina(R, st.tovar, kontekst) else 0.0             # деньги под каждого отложены, пока пачка не вернётся
        stop = predohranitel_kartinok(R, sostoyaniya, kontekst)
        if stop and (nuzhny or kontekst.suho):
            log(f'   ❗ шаг {imya}: {stop}')
            kodom = []
            for st, vsha in nuzhny:                                          # модели кодом машины не берут — идут дальше
                if nuzhna_mashina(R, st.tovar, kontekst):
                    _zapisat_rez(st, imya, K.ne_provereno(stop), vsha, t0, cfg, kontekst)
                else:
                    kodom.append((st, vsha))
            nuzhny = kodom
        if not nuzhny:
            continue
        log(f'   шаг {imya}: пачка из {len(nuzhny)} товаров одним вызовом')
        t0 = time.time()
        zamena = (lambda *a, sh=imya: VZ.zamenit(*a, log=log, shag=sh)) if imya in VZ.KLYUCHI else None   # Salad не дал машину → та же пачка на Clore (P-072)
        otvety = _vyzvat_paket(R['f_paket'], [s for s, _ in nuzhny], kontekst, zamena)
        for st, vsha in nuzhny:
            _zapisat_rez(st, imya, otvety[st.nomer], vsha, t0, cfg, kontekst)
            if not kontekst.suho:
                ZP.schitat_sboj(st.pas, imya, otvety[st.nomer].status, otvety[st.nomer].prichina)


# ---------- петля переделки (совет 91, § 6 разбивки; владелец TG 5545: «не прошёл — конвейер сам заворачивает на переделку») ----------
LIMIT_GENERACIJ = 3               # первая + 2 переделки
MAKS_POPYTOK = 8                  # страховка от зацикливания: записей в паспорте на товар
MAKS_ZA_ZAPUSK = 6                # и проходов за один запуск


def tekushchaya_popytka(pas: P.Pasport) -> dict:
    """Параметры текущей попытки — плоский накопительный словарь povtor (`tovar.popytka`): `parametry` последней записи `popytki` (пусто — первая попытка)."""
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


def generaciya_li(cfg: dict, vernut_na: str) -> bool:
    """Платная новая генерация — решает run.py по порядку шагов (не на слово `reshit`): возврат на `gen` или раньше (нет `gen` в порядке — на первый шаг с машиной)."""
    poryadok = cfg['poryadok']
    if 'gen' in poryadok:
        gi = poryadok.index('gen')
    else:
        gi = next((i for i, s in enumerate(poryadok) if cfg['shagi'][s].get('mashina')), -1)
    return poryadok.index(vernut_na) <= gi


def razobrat_reshenie(r) -> dict:
    """Ответ `povtor.reshit` → словарь. Принимает `Reshenie` (по `to_dict()`) или готовый словарь с теми же полями:
    reshenie 'popytka' | 'stop' | 'ne_provereno'; kod, shag_otkaza, prichina, rychag, shag_vozvrata, parametry (плоский, накопительный), popytka_tekst, schitaetsya_generaciej, stoimost_ocenka."""
    d = r.to_dict() if hasattr(r, 'to_dict') else r
    if not isinstance(d, dict) or d.get('reshenie') not in ('popytka', 'stop', 'ne_provereno'):
        return {'reshenie': 'stop', 'prichina': f'povtor.reshit вернул непонятное: {type(r).__name__} {str(d)[:80]}'}
    return d


def _net_v_poryadke(vernut_na: str, poryadok: list) -> str:
    """Шаг возврата известен povtor, но его нет в порядке шагов ЭТОГО запуска (13.12: к1-gen гнали с `shagi-gen/shagi.json` без `put` — переделка «другое фото» вернулась на put и товар
    объявили «не годен», хотя переделку не пробовали). → причина словами; '' — шаг povtor тоже неизвестен (настоящая ошибка povtor)."""
    try:
        from . import povtor  # noqa: PLC0415
        izvestnye = set(povtor.SHAG_VOZVRATA.values())
    except (ImportError, AttributeError):
        return ''
    if vernut_na not in izvestnye:
        return ''
    return (f'переделка вернулась бы на шаг {vernut_na!r}, а {K.PRICHINA_NET_V_PORYADKE} ({", ".join(poryadok)}) — '
            f'запускать с shagi.json, где {vernut_na} есть; «не годен» не ставлю: переделку не пробовали')


def podpis_peredelki(pas_d: dict, zapis: int) -> str:
    """Строка журнала: номер записи в паспорте (в ней и ступени сжатия — не переделки) и сколько переделок по правилу «не больше 3» (владелец TG 3586)."""
    sdelano = PV.peredelok(pas_d, *SCH.pasporta_tovara(str(pas_d.get('nomer') or ''), _papki_vseh_konvejerov()))
    return f'переделка {sdelano} из {PV.MAX_PEREDELOK} (запись {zapis} в паспорте)'


def reshenie_o_peredelke(pas: P.Pasport, kontekst: K.Kontekst, reshit, otkaz: dict | None = None, cfg: dict | None = None) -> tuple:
    """→ (решение | None, почему нет, окончательно). «Окончательно» False — переделку не пробовали (--suho, выключена, `ne_provereno` от повтора): товар не объявляется «не годен».
    `reshit(pasport, kontekst) -> Reshenie` (р.1, `povtor.py`): 'stop' → «не годен: …», 'ne_provereno' → «отказ без переделки», 'popytka' → шаг возврата `shag_vozvrata`
    и плоский накопительный `parametry` (они станут `tovar.popytka`). Лимиты run.py держит сам, не доверяя повтору: «тот же отказ дважды» (шаг + код с прошлой попыткой),
    «возврат позже отказа», признак генерации (по порядку шагов, кроме `povtor_zadaniya`), 3 генерации, 8 переделок. Денежных пределов нет (владелец TG 6234).
    Решение → {'vernut_na', 'popytka' (= parametry), 'prichina' (строка для паспорта; у повтора — `popytka_tekst`, его читает `povtor.razobrat_popytku`), 'generaciya', 'otkaz': {shag, kod}}."""
    dop = kontekst.dop or {}
    if kontekst.suho:
        return None, 'переделка в --suho не запускается', False
    if bez_platnyh(kontekst):
        return None, 'переделка с --bez-platnyh не запускается (только местный пересчёт)', False
    if not dop.get('peredelka', True):
        return None, 'переделки выключены (dop.peredelka = false)', False
    if sum(1 for p in pas.d['popytki'] if 'parametry' in p) >= MAKS_POPYTOK:
        return None, f'переделок уже {MAKS_POPYTOK}', True
    if reshit is None:
        return None, 'переделка не подключена (konveyer/povtor.py нет)', True
    try:
        d = razobrat_reshenie(reshit(pas.d, kontekst))
    except Exception as e:  # noqa: BLE001
        return None, f'povtor.reshit упал: {type(e).__name__}: {str(e)[:120]}', True
    if d['reshenie'] == 'stop':
        return None, str(d.get('prichina') or 'повтор: стоп без причины'), True
    if d['reshenie'] == 'ne_provereno':
        return None, str(d.get('prichina') or 'повтор: не проверено'), False
    if d.get('rychag') not in PV.NE_PEREDELKA:                                   # предел — на товар, а не на паспорт: те же товары идут по всем конвейерам
        sdelano = PV.peredelok(pas.d, *SCH.pasporta_tovara(str(pas.d.get('nomer') or ''), _papki_vseh_konvejerov()))
        if sdelano >= PV.MAX_PEREDELOK:
            return None, f'брак окончательный: переделок уже {sdelano} по всем конвейерам, больше {PV.MAX_PEREDELOK} не делаем (владелец TG 3586)', True
    vernut_na = d.get('shag_vozvrata')
    parametry = d.get('parametry')
    if not vernut_na:
        return None, 'povtor.reshit не назвал шаг возврата (shag_vozvrata)', True
    if not isinstance(parametry, dict) or not parametry:
        return None, 'povtor.reshit вернул попытку без parametry', True
    kod = {'shag': str(d.get('shag_otkaza', '')), 'kod': str(d.get('kod', '')), 'rychag': str(d.get('rychag', ''))}
    rezhim = dop.get('otkaz_dvazhdy', 'otpechatok')                                 # решение советника (приёмка 95): умолчание — отпечаток повтора + страховка «шаг + код + рычаг»
    if rezhim != 'net':
        proshlyj = next((p.get('otkaz') for p in reversed(pas.d['popytki']) if p.get('otkaz')), None)
        if proshlyj:
            klyuchi = ('shag', 'kod') if rezhim == 'kod' else ('shag', 'kod', 'rychag')   # 'kod' — грубее: любой рычаг; цепочка рычагов povtor тогда обрывается
            if all(proshlyj.get(k) == kod[k] for k in klyuchi) and (rezhim == 'kod' or 'rychag' in proshlyj):
                return None, f'тот же отказ дважды подряд (шаг {kod["shag"]}, «{kod["kod"]}», рычаг {kod["rychag"] or "—"}) — переделка не помогла, стоп', True
    generaciya = bool(d.get('schitaetsya_generaciej'))
    if cfg is not None:
        poryadok = cfg['poryadok']
        if vernut_na not in poryadok:
            net = _net_v_poryadke(vernut_na, poryadok)
            return None, net or f'povtor.reshit вернул неизвестный шаг {vernut_na!r}', not net      # шаг известен, но в этом запуске его нет — переделку не пробовали, «не годен» не пишем
        if otkaz is not None and otkaz['imya'] in poryadok and poryadok.index(vernut_na) > poryadok.index(otkaz['imya']):
            return None, f'возврат на {vernut_na} позже отказа на {otkaz["imya"]} — переделка ничего не исправит', True
        generaciya = generaciya_li(cfg, vernut_na) and d.get('rychag') != 'povtor_zadaniya'      # признак ставит run.py по порядку шагов; повтор задания (сеть/таймаут) — не попытка
    if generaciya:
        generacij = 1 + sum(1 for p in pas.d['popytki'] if p.get('generaciya'))
        if generacij >= int(dop.get('limit_generacij', LIMIT_GENERACIJ)):
            return None, f'уже {generacij} генераций из {int(dop.get("limit_generacij", LIMIT_GENERACIJ))}', True
    if parametry == tekushchaya_popytka(pas) and pas.d['popytki']:
        return None, 'повтор предложил то же самое, что уже пробовали', True
    dostupna = dop.get('peredelka_dostupna')                                        # пачка готовых файлов (clore_v_pasporta): новой генерации там может не быть
    if dostupna is not None and vernut_na in ('put', 'gen'):                        # без этого переделка снимает шаги, а `gen` отвечает «нет файла» — брак затёрт
        net = dostupna(pas.d.get('nomer'), parametry, str(d.get('rychag', '')))
        if net:
            return None, net, False
    tekst = str(d.get('popytka_tekst') or '').strip() or f'shag={kod["shag"]}; kod={kod["kod"]}; rychag={d.get("rychag", "")}; {d.get("prichina", "")}'
    return {'vernut_na': vernut_na, 'popytka': parametry, 'prichina': tekst, 'generaciya': generaciya, 'otkaz': kod, 'rychag': d.get('rychag', ''),
            'kratko': str(d.get('prichina', ''))}, '', True


def vypolnit_tovary(nomera: list, kontekst: K.Kontekst, cfg: dict, podmena: dict | None = None, log=print) -> list:
    """Список товаров: круги «все товары шаг за шагом» (`_krug`), после каждого круга — решения о переделке; переделываемые идут в следующий круг ВМЕСТЕ
    (их `gen` — одной пачкой). → [{'nomer', 'itog', 'prichina', 'shagi': {имя: статус}, 'schitano': [имена], 'dollary': новые деньги, 'popytok': N}] в порядке `nomera`."""
    poryadok = cfg['poryadok']
    if kontekst.dop is None:
        kontekst.dop = {}
    for imya in poryadok:                                                          # отпечатки — по коду на начало запуска (правку посреди пачки живой процесс не видит)
        OT.snimok(cfg['shagi'].get(imya) or {})
    sostoyaniya: list = []
    try:
        for n in nomera:
            sostoyaniya.append(Sostoyanie(n, kontekst, cfg, log))
        try:
            with _term_kak_isklyuchenie():
                return _krugi_i_itog(sostoyaniya, nomera, kontekst, cfg, podmena, log)
        except BaseException:
            _vernut_pri_obryve(sostoyaniya, cfg, log)
            raise
    finally:
        for st in sostoyaniya:
            if st.zamok:
                ZT.otpustit_tovar(st.zamok)


@contextlib.contextmanager
def _term_kak_isklyuchenie():
    """SIGTERM (timeout, systemctl stop) без обработчика убивает процесс мимо `except`/`finally` — делаем из него обычное исключение."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    def stop(*_):
        signal.signal(signal.SIGTERM, signal.SIG_DFL)                           # второй SIGTERM убивает сразу: раскрутка не держит остановку
        sys.exit(143)
    prezhnij = signal.signal(signal.SIGTERM, stop)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, prezhnij if prezhnij is not None else signal.SIG_DFL)


def _vernut_pri_obryve(sostoyaniya: list, cfg: dict, log) -> None:
    """Прогон оборван: у кого записи прежнего результата уже сняты, а новые не дописаны, — вернуть прежний. Паспорт читаем с диска."""
    for st in sostoyaniya:
        if not st.godnaya or st.pas.konflikt:
            continue
        try:
            z = P.Pasport.otkryt(st.tovar.papka, st.nomer).vernut_godnuyu(st.godnaya, poryadok=cfg['poryadok'], platnye=platnye_shagi(cfg), tolko_poteri=True)
        except Exception as e:  # noqa: BLE001 — один товар не мешает вернуть остальные
            log(f'   {st.nomer}: прежний результат не вернулся ({type(e).__name__}: {e}) — копия в prezhnyaya/')
            continue
        if z is not None:
            log(f'   {st.nomer}: прогон оборван ({z.get("poterya")}) — вернул прежний результат')


def _krugi_i_itog(sostoyaniya: list, nomera: list, kontekst: K.Kontekst, cfg: dict, podmena: dict | None, log) -> list:
    poryadok = cfg['poryadok']
    reshit = zagruzit_povtor(podmena)
    for st in sostoyaniya:
        st.podmena = podmena
    aktivnye = list(sostoyaniya)
    zaversheno_krugov = 0
    for krug in range(MAKS_ZA_ZAPUSK):
        for st in aktivnye:
            st.tovar.popytka = tekushchaya_popytka(st.pas)                           # параметры попытки ЭТОГО товара: шаг читает `tovar.popytka.get(ключ)`; в хеш входа шага идут ключи из shagi.json
        _krug(aktivnye, cfg, kontekst, podmena, log)
        zaversheno_krugov += 1
        sleduyushchie = []
        for st in aktivnye:
            pas = st.pas
            otkaz = next((z for z in sorted(pas.d['shagi'], key=lambda z: poryadok.index(z['imya']) if z['imya'] in poryadok else 99) if z['status'] == 'ne_proshla' and not K.na_proverke(z)), None)
            if otkaz is None or pas.konflikt:
                continue
            r, pochemu, okonchatelno = reshenie_o_peredelke(pas, kontekst, reshit, otkaz, cfg)
            if r is None:
                st.prichina_ne_godem, st.ne_godem = pochemu, okonchatelno
                continue
            if r['vernut_na'] not in poryadok:
                st.prichina_ne_godem = f'povtor.reshit вернул неизвестный шаг {r["vernut_na"]!r}'
                continue
            if P.sha_modeli(pas.d) and not (st.godnaya and st.godnaya['itog']['status'] == 'gotovo'):   # держим самую свежую модель: переделка может не состояться
                pas.zapisat_itog(cfg['obyazatelnye'])                              # в копию — брак с честным итогом
                pas.zabyt_godnuyu()
                st.godnaya = pas.zapomnit_godnuyu()
            pas.dobavit_popytku(r['prichina'], parametry=r['popytka'], generaciya=bool(r.get('generaciya')), vernut_na=r['vernut_na'], otkaz=r.get('otkaz'))
            pas.snyat_posle(r['vernut_na'], poryadok, vklyuchaya=True, prichina=f'переделка: {r["kratko"] or r["prichina"]}')
            pas.zapisat()
            st.tovar.fayly = pas.fayly()
            st.tovar.ubrano = pas.ubrannye()
            log(f'   {K.korotkij_nomer(st.nomer)}: {podpis_peredelki(pas.d, len(pas.d["popytki"]))}: {r["kratko"] or r["prichina"]} (назад на {r["vernut_na"]})')
            sleduyushchie.append(st)
        if not sleduyushchie:
            break
        aktivnye = sleduyushchie
    else:
        for st in aktivnye:
            st.prichina_ne_godem = f'за один запуск уже {MAKS_ZA_ZAPUSK} кругов — стоп (страховка)'
    rezultaty = []
    for st in sostoyaniya:
        pas = st.pas
        if not kontekst.suho and not pas.konflikt:
            ZP.zakryt(st.tovar, pas, kontekst.dop, kontekst.potolok, log)
        itog = pas.zapisat_itog(cfg['obyazatelnye'])
        if st.prichina_ne_godem and itog['status'] == 'ne_gotovo':
            nachalo = 'не годен' if st.ne_godem else 'отказ без переделки'
            pas.d['itog'].update(ne_godem=bool(st.ne_godem), prichina=f'{nachalo}: {itog.get("prichina", "")}; переделка не идёт — {st.prichina_ne_godem}; попыток {len(pas.d["popytki"])}')
            pas.zapisat()
            itog = pas.d['itog']
        rezultaty.append({'nomer': st.nomer, 'itog': itog['status'], 'prichina': itog.get('prichina', ''), 'popytok': len(pas.d['popytki']),
                          'shagi': {z['imya']: z['status'] for z in pas.d['shagi']}, 'schitano': st.schitano, 'dollary': round(st.dollary, 6), 'sokhraneno': st.sokhraneno,
                          'zapas': (pas.d.get('zapas') or {}).get('pochemu', ''), 'pasport': pas.d})
        try:                                                                    # журнал товара дописывается сам (T-20261212-15); его сбой прогон не роняет, но виден
            if not st.tolko_chtenie and not pas.konflikt:
                ZH.dopisat(st.tovar.papka, pas.d)
        except (OSError, ValueError, KeyError, TypeError) as e:
            log(f'   {K.korotkij_nomer(st.nomer)}: в журнал товара не записано ({type(e).__name__}: {e})')
        if st.godnaya and not pas.konflikt:                                      # после журнала: в нём остаётся и отвергнутая попытка
            zapis = pas.vernut_godnuyu(st.godnaya, i_bez_novoj=kontekst.suho or st.otvergnutoe, poryadok=poryadok, platnye=platnye_shagi(cfg))
            st.godnaya = None                                                    # решено — обрыв дальше по списку этот товар не трогает
            if zapis is not None:
                chto = 'оставлен прежний результат' if zapis.get('poterya') else 'оставлена прежняя годная модель'
                pochemu = zapis.get('poterya') or zapis.get('prichina') or (st.stop if st.otvergnutoe else 'новой модели не получилось')
                rezultaty[-1].update(itog=pas.d['itog']['status'], prichina=f'{chto}; новая попытка: {pochemu}',
                                     shagi={z['imya']: z['status'] for z in pas.d['shagi']}, pasport=pas.d)
                log(f'   {K.korotkij_nomer(st.nomer)}: {chto} ({pochemu})')
        if pas.konflikt:
            rezultaty[-1].update(itog='ne_provereno', prichina=f'❗ {pas.konflikt}')
            log(f'   ❗ {K.korotkij_nomer(st.nomer)}: {pas.konflikt}')
    if not kontekst.suho and (kontekst.dop or {}).get('chistka', True):           # после листа промежуточные сетки не храним (chistka.py)
        mb = sum(CH.ubrat(st.pas, kontekst.papka_progona, cfg) for st in sostoyaniya if not st.pas.konflikt) / 1e6
        if mb:
            log(f'   чистка после листа: убрано {mb:.0f} МБ промежуточных сеток (пересчитываются бесплатно)')
    return rezultaty


def vypolnit_tovar(nomer: str, kontekst: K.Kontekst, cfg: dict, podmena: dict | None = None, log=print) -> dict:
    """Один товар (тот же код, список из одного)."""
    return vypolnit_tovary([nomer], kontekst, cfg, podmena, log)[0]


def _dlya_vorot(nomer: str, kontekst: K.Kontekst, cfg: dict, podmena: dict | None, log) -> tuple:
    """Один товар для ворот → (путь листа | None, модель сделана кодом, платили ли)."""
    r = vypolnit_tovar(nomer, kontekst, cfg, podmena, log)
    papka = K.papka_tovara(kontekst.papka_progona, nomer)
    pas = P.Pasport.otkryt(papka, nomer, kontekst.versiya_koda)
    fayly = pas.fayly()
    list_ = fayly.get('list') if os.path.isfile(fayly.get('list') or '') else None
    return list_, KD.est(K.Tovar(nomer, papka, fayly)), r['dollary'] > 0 or 'gen' in r['schitano']


def _uchest(kontekst: K.Kontekst, rez: K.Rezultat) -> None:
    kontekst.potracheno += rez.dollary - rez.dollary_clore
    kontekst.potracheno_clore += rez.dollary_clore


def potracheno_v_papke(papka: str) -> float:
    """Траты на Salad по паспортам папки прогона — только они сравниваются с потолком."""
    return _summa_pasportov(papka, lambda d: float(d.get('dollary_vsego', 0.0)) - float(d.get('dollary_clore', 0.0)))


def potracheno_clore_v_papke(papka: str) -> float:
    return _summa_pasportov(papka, lambda d: float(d.get('dollary_clore', 0.0)))


def _summa_pasportov(papka: str, chislo) -> float:
    """Сумма по паспортам всех товаров папки прогона (битый паспорт не считаем — деньги по нему не знаем, шумим в лог не здесь)."""
    summa = 0.0
    try:
        with os.scandir(papka) as it:
            for e in it:
                p = os.path.join(e.path, P.IMYA_FAYLA_PASPORTA)
                if e.is_dir() and os.path.isfile(p):
                    try:
                        with open(p, encoding='utf-8') as f:
                            summa += chislo(json.load(f))
                    except (OSError, ValueError, TypeError, AttributeError):
                        continue
    except FileNotFoundError:
        pass
    return round(summa, 6)


def tmp_progona(papka: str) -> str | None:
    """Где прогону держать временное: `<папка>/.tmp`; сама папка на плохом месте — общее правило `remlab_tmp.root()` (None — оставить как есть, CI)."""
    p = os.path.realpath(papka)
    if any(p == k or p.startswith(k + os.sep) for k in PLOHIE_DLYA_TMP):
        return RTMP.root()
    return os.path.join(p, IMYA_TMP)


@contextlib.contextmanager
def vremennoe_progona(papka: str):
    """TMPDIR (tempfile и дети: Chromium, node) и SLIM_TMP (упаковка, лист), не заданные снаружи, → `tmp_progona(papka)`; на выходе всё как было, пустая `.tmp` убирается."""
    nuzhny = [k for k in ('TMPDIR', 'SLIM_TMP') if not os.environ.get(k)]
    d = tmp_progona(papka) if nuzhny else None
    if not d:
        yield
        return
    os.makedirs(d, exist_ok=True)
    ranshe = {k: os.environ.get(k) for k in nuzhny}
    tempdir_ranshe = tempfile.tempdir
    for k in nuzhny:
        os.environ[k] = d
    if 'TMPDIR' in nuzhny:
        tempfile.tempdir = d                                                        # tempfile запоминает папку при первом обращении — переменной мало
    try:
        yield
    finally:
        for k, v in ranshe.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        tempfile.tempdir = tempdir_ranshe
        if os.path.basename(d) == IMYA_TMP:
            with contextlib.suppress(OSError):                                      # не пустая (сбой шага оставил файлы) — пусть лежит для разбора
                os.rmdir(d)


def vypolnit(nomera, kontekst: K.Kontekst, cfg: dict, podmena: dict | None = None, log=print) -> dict:
    """Весь список. → сводка (пишется в svodka.json). Платный прогон — через ворота партии и общий счёт денег конвейера (`partiya.py`)."""
    if kontekst.dop is None:
        kontekst.dop = {}
    for k, v in (cfg.get('dop') or {}).items():                                    # настройки конвейера из файла шагов (к3, к4: цвет только по частям); --dop главнее
        kontekst.dop.setdefault(k, v)
    with _ochered(cfg):
        return _s_dengami(list(nomera), kontekst, cfg, podmena, log)


def _ochered(cfg: dict):
    """Очередь heavy-slot прогона — из rules/konvejery-75.json `slot`: шаги конвейеров главной задачи (имя shagi-файла по `konvejer_re`) встают классом `prio`;
    после `predupredit_min` минут ожидания наших ядер — ❗ «на Salad»."""
    with open(PRAVILA_PARTII, encoding='utf-8') as f:
        s = json.load(f).get('slot') or {}
    glavnyj = bool(s.get('konvejer_re')) and re.fullmatch(s['konvejer_re'], cfg.get('konvejer', 'shagi')) is not None
    return PM.ochered(s.get('prio') if glavnyj else None, s.get('predupredit_min'))


def _s_dengami(nomera: list, kontekst: K.Kontekst, cfg: dict, podmena: dict | None, log) -> dict:
    tarif.tolko_low(kontekst.dop)
    # решается ДО общего счёта: он может срезать `potolok` до нуля (режет шаги Salad), а заказы Clore идут — их предел баланс кошелька
    kontekst.clore_platno = not kontekst.suho and kontekst.potolok > 0 and kontekst.dop.get('ploshchadka') == 'clore'
    if kontekst.suho or kontekst.potolok <= 0:
        return _vypolnit(nomera, kontekst, cfg, podmena, log)
    imya = cfg.get('konvejer', 'shagi')
    potolok_pravil, vorota_ot, papka_scheta = pravila_partii(imya)
    klyuch = KLYUCH_KONVEJERA.get(imya, imya)
    kopiya = os.path.realpath(os.path.join(os.path.dirname(K.__file__), '..', '..', '..'))
    with PT.vorota_i_dengi(nomera, kontekst, klyuch, potolok_pravil, vorota_ot, papka_scheta, kopiya, _prichina_ne_main(),
                           potracheno_v_papke, _papki_konvejera(klyuch), log, clore=potracheno_clore_v_papke):
        return _vypolnit(nomera, kontekst, cfg, podmena, log)


@contextlib.contextmanager
def potolok_clore_v_srede(kontekst: K.Kontekst, SREDA_POTOLKA_CLORE: str = 'CLORE_POTOLOK_SERII'):
    """Явный `--potolok` — драйверу Clore (он отдельный процесс) остаток потолка папки: по нему он не берёт новых машин и снимает живую. Без ключа — ничего.

    Остаток считается заново перед КАЖДЫМ запуском (`PM.PERED_ZAPUSKOM`). Внутри одного пакетного шага паспорта ещё не переписаны — поэтому драйвер пишет
    траты машин в журнал, и берётся большее из «паспорта сейчас» и «паспорта на входе + журнал»."""
    if kontekst.potolok_serii is None:
        yield
        return
    papka = kontekst.papka_progona
    zhurnal = os.path.join(papka, f'clore-potolok-{os.getpid()}.txt')
    with contextlib.suppress(OSError):
        os.unlink(zhurnal)

    def po_pasportam() -> float:
        return potracheno_v_papke(papka) + potracheno_clore_v_papke(papka)

    vhod = po_pasportam()

    def svezhij(sreda: dict) -> None:
        try:
            with open(zhurnal, encoding='utf-8') as f:
                mashiny = sum(float(s) for s in f.read().split())
        except FileNotFoundError:
            mashiny = 0.0
        sreda[SREDA_POTOLKA_CLORE] = f'{max(0.0, kontekst.potolok_serii - max(po_pasportam(), vhod + mashiny)):.3f}'
        sreda['CLORE_POTOLOK_ZHURNAL'] = zhurnal

    klyuchi = (SREDA_POTOLKA_CLORE, 'CLORE_POTOLOK_ZHURNAL')
    bylo = {k: os.environ.get(k) for k in klyuchi}
    svezhij(os.environ)
    PM.PERED_ZAPUSKOM.append(svezhij)
    try:
        yield
    finally:
        PM.PERED_ZAPUSKOM.remove(svezhij)
        for k, v in bylo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _vypolnit(nomera: list, kontekst: K.Kontekst, cfg: dict, podmena: dict | None, log) -> dict:
    itogi = [0, {}]
    platnyj = not kontekst.suho and (kontekst.potolok > 0 or kontekst.clore_platno) and kontekst.dop.get('zamok_tovarov', True)
    zamok_spiska = ZT.ZamokTovarov(cfg.get('konvejer', 'shagi'), nomera, kontekst.papka_progona) if platnyj else contextlib.nullcontext()
    with Zamok(kontekst.papka_progona), zamok_spiska, vremennoe_progona(kontekst.papka_progona), potolok_clore_v_srede(kontekst):
        ranshe = potracheno_v_papke(kontekst.papka_progona)                      # потолок — на папку прогона, а не на запуск: прежние траты уже в счёт
        kontekst.potracheno = ranshe
        ranshe_clore = kontekst.potracheno_clore = potracheno_clore_v_papke(kontekst.papka_progona)
        kontekst.dop.setdefault('paket', {'min': 4, 'max': 20, 'grupp': 4})      # пачка для шагов с машиной: 4–20 товаров, до 4 групп одновременно (совет 92); шаг читает kontekst.dop['paket']
        if kontekst.dop.get('vorota') and not kontekst.suho:
            VR.projti(nomera, kontekst.papka_progona, lambda n: _dlya_vorot(n, kontekst, cfg, podmena, log), log)
        rezultaty = vypolnit_tovary(nomera, kontekst, cfg, podmena, log)
        for i, r in enumerate(rezultaty, 1):
            log(f'[{i}/{len(nomera)}] {K.korotkij_nomer(r["nomer"])}  ' + ' '.join(f'{k}:{v}' for k, v in r['shagi'].items()) +
                f'  → {r["itog"]}  (считали: {",".join(r["schitano"]) or "ничего"}; {r["dollary"]:.3f} долл.)')
        itogi[1] = {}
        for r in rezultaty:
            itogi[1][r['itog']] = itogi[1].get(r['itog'], 0) + 1
        po_shagam = {}
        for r in rezultaty:
            for im, st in r['shagi'].items():
                po_shagam.setdefault(im, {})
                po_shagam[im][st] = po_shagam[im].get(st, 0) + 1
        from tools.scout.konveyer import reshenie_cheloveka as RC
        dorogi = DG.dorogi([r['pasport'] for r in rezultaty], RC.dlya_dorog(RC.klyuch_po_shagam(kontekst.dop.get('put_shagov', ''))))
        svodka = {'konvejer': cfg.get('konvejer', 'shagi'), 'suho': kontekst.suho, 'potolok': K.potolok_chislom(kontekst.potolok), 'potracheno': round(kontekst.potracheno + kontekst.potracheno_clore, 6),
                  'potracheno_ranshe': round(ranshe + ranshe_clore, 6),
                  'potracheno_zapusk': round(kontekst.potracheno - ranshe + kontekst.potracheno_clore - ranshe_clore, 6),
                  'potracheno_clore': round(kontekst.potracheno_clore, 6),                # из potracheno; в потолок не входит
                  'clore_po_zamene': float(kontekst.dop.get('clore_po_zamene') or 0),     # этот запуск: Salad не дал машину → Clore
                  'kodom_zapas': sum(bool(r['zapas']) for r in rezultaty),
                  'tovarov': len(rezultaty), 'itogi': itogi[1], 'po_shagam': po_shagam, 'versiya_koda': kontekst.versiya_koda,
                  'pokraska_ustarela': sum(any(z.get('ustarelo') for z in r['pasport']['shagi']) for r in rezultaty),
                  'proba_ne_s_main': kontekst.dop.get('proba_ne_s_main', ''),
                  'dorogi': dorogi, 'net_dorogi': DG.net_dorogi([r['pasport'] for r in rezultaty]), 'doroga_oborvana': DG.oborvannye(dorogi),        # «дорога оборвана» (чек-лист приёмки п.12)
                  'tovary': {r['nomer']: {'itog': r['itog'], 'prichina': r['prichina'], 'schitano': r['schitano'], 'popytok': r.get('popytok', 0)} for r in rezultaty}}
        P.zapisat_json_atomno(os.path.join(kontekst.papka_progona, 'svodka.json'), svodka)
        log(DG.stroka(dorogi, svodka['net_dorogi']))
        if PM.stroka_ozhidaniya():                                              # ещё раз в хвосте журнала: середину долгого прогона не читают
            log(PM.stroka_ozhidaniya())
    return svodka


def glaz_v_dop(dop: dict, suho: bool) -> dict:
    """«Глаз» нейросетью на ракурсы (T-20261212-06): по умолчанию — как в `rules/views-glaz.json` (on); `glaz` в dop-файле главнее (false — выключить); --suho — не зовём."""
    if not suho and 'glaz' not in dop:
        from . import shag_put as _put                                              # он же кладёт tools/scout в sys.path
        dop['glaz'] = bool(_put.VGL.config(dop.get('glaz_pravila')).get('on'))
    return dop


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


def proba_v_boevuyu(papka: str, potolok: float | None, dop: dict) -> str:
    """Почему проба не пустится в эту папку; '' — можно. Проба — `--potolok` больше нуля (денежный предел ставят только пробам, TG 6234) или `dop.proba`.
    Страница берёт самый свежий паспорт товара: проба в боевой папке пересчитывает и прячет уже годную модель (14.12, товар 473120, проба новой группы частей)."""
    if not (dop.get('proba') is True or (potolok is not None and potolok > 0)):
        return ''
    koren, cel = os.path.realpath(BOEVYE), os.path.realpath(papka)
    if os.path.commonpath([koren, cel]) != koren:
        return ''
    return (f'проба не пишет в боевые папки конвейера ({koren}): скопируйте папки нужных товаров в свою папку и запускайте на копии; '
            'это не проба — запускайте без --potolok')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Конвейер 75: одна команда на список номеров.')
    ap.add_argument('--spisok', help='файл номеров: «магазин:хеш» или 6 последних цифр, по номеру на строку')
    ap.add_argument('--papka', required=True, help='папка прогона (паспорта — в <папка>/<магазин>_<хеш>/pasport.json)')
    ap.add_argument('--suho', action='store_true', help='без Salad: шаги с машиной не вызываются (ne_provereno)')
    ap.add_argument('--potolok', type=float, default=None, help='потолок денег на папку прогона (с учётом прежних запусков), долл.; у партии — ещё и общий на конвейер по всем папкам; число — в rules/konvejery-75.json, ключом только уменьшить')
    ap.add_argument('--listy', help='listy.json прогона (полные номера для коротких); по умолчанию <папка>/listy.json')
    ap.add_argument('--shagi', default=SHAGI_JSON, help='порядок шагов (по умолчанию shagi.json пакета)')
    ap.add_argument('--dop', help='файл JSON с настройками шагов → kontekst.dop (папки вырезок/входов mv, обход ворот, образ, скрипт mv)')
    ap.add_argument('--vorota', action='store_true', help='ворота «первая модель»: после первой модели ждать <папка>/vorota-otvet.txt («годна» / «брак: …»)')
    ap.add_argument('--bez-platnyh', action='store_true', help='только местный пересчёт: шаг с машиной не вызывается никогда; товар, которому он нужен (в т.ч. из висящей попытки переделки), пропускается без записи паспорта; переделок нет')
    ap.add_argument('--skolko-peresschet', action='store_true', help='только посчитать по паспортам --papka, что пересчитается по отпечатку зависимостей: ничего не зовёт и не пишет')
    ap.add_argument('--primenit-pometki', action='store_true', help='бесплатно: прежние отказы с шага pometka_vmesto_braka_s → пометка глазу (K.v_pometku) и итог; шаги не зовёт (primenit_pometki.py)')
    a = ap.parse_args(argv)
    if a.primenit_pometki:
        from . import primenit_pometki as PP  # noqa: PLC0415
        print(json.dumps(PP.primenit(a.papka, zagruzit_konfig(a.shagi), log=lambda s: print(s, file=sys.stderr)), ensure_ascii=False))   # stdout — только JSON
        return 0
    if a.skolko_peresschet:
        print(json.dumps(OT.skolko(a.papka, zagruzit_konfig(a.shagi)), ensure_ascii=False))
        return 0
    if not a.spisok:
        ap.error('the following arguments are required: --spisok')
    try:
        cfg = zagruzit_konfig(a.shagi)
        polnye = chitat_listy(a.listy or os.path.join(a.papka, 'listy.json'))
        nomera = K.chitat_spisok(a.spisok, polnye)
        dop = chitat_dop(a.dop)
        if pochemu := proba_v_boevuyu(a.papka, a.potolok, dop):
            print('ОТКАЗ:', pochemu, file=sys.stderr)
            return 2
        if a.bez_platnyh:
            dop['bez_platnyh'] = True
        dop['put_shagov'] = str(a.shagi or '')                      # по нему шаг формы берёт решения человека своего конвейера
    except (K.KontraktError, K.NomerError, OSError, json.JSONDecodeError) as e:
        print('ОШИБКА:', e, file=sys.stderr)
        return 2
    if not nomera:
        print('ОШИБКА: в списке нет номеров', file=sys.stderr)
        return 2
    bez_klyucha = shagi_bez_klyucha(cfg)
    if bez_klyucha:                                                 # и с --suho: постановка спрашивает нейросеть о спорном перёде
        print(f'ОТКАЗ: {K.NET_KLYUCHA} — шагу {", ".join(bez_klyucha)} нужен VERCEL_AI_GATEWAY_KEY, пачка не начата', file=sys.stderr)
        return 2
    bez_programm = shagi_bez_programm(cfg)
    if bez_programm:                                                # и с --suho, как ключ
        print(f'ОТКАЗ: нет программы gltfpack — она нужна шагу {", ".join(bez_programm)}, пачка не начата '
              '(поставить: python3 tools/ops/ustanovit_gltfpack.py ~/.local/bin)', file=sys.stderr)
        return 2
    potolok_pravil = pravila_partii(cfg['konvejer'])[0]
    potolok = potolok_pravil if a.potolok is None else min(a.potolok, potolok_pravil)
    if a.potolok is not None and a.potolok > potolok_pravil:
        print(f'потолок {a.potolok:g} долл. срезан до {potolok_pravil:g}: число конвейера — в rules/konvejery-75.json')
    if a.vorota:
        dop['vorota'] = True
    glaz_v_dop(dop, a.suho)
    if dop.get('glaz') and not a.suho:                                           # глаз включён: учётка задана явно и видна в журнале прогона (приёмка советника 293, R2)
        from . import shag_put as _put
        _ok, _stroka = _put.VGL.predpolet()
        print(_stroka)
        if not _ok:
            print('ОШИБКА: глаз включён, но учётка не готова — выключите (dop glaz=false) или задайте учётку', file=sys.stderr)
            return 2
    kontekst = K.Kontekst(papka_progona=os.path.abspath(a.papka), suho=a.suho, potolok=potolok, versiya_koda=K.versiya_koda(), dop=dop,
                          potolok_serii=None if a.potolok is None else potolok)
    try:
        svodka = vypolnit(nomera, kontekst, cfg)
    except tarif.TarifVyshe as e:
        print('ОШИБКА:', e, file=sys.stderr)
        return 2
    except (ZamokError, ZT.ZanyatoError, SCH.Zanyato) as e:
        print('ОТКАЗ:', e, file=sys.stderr)
        return 3
    except VR.VorotaStop as e:
        print('СТОП:', e, file=sys.stderr)
        return 4
    except PT.NeSMain as e:
        print('ОТКАЗ:', e, file=sys.stderr)
        return 5
    print(f'ИТОГ: товаров {svodka["tovarov"]}, итоги {svodka["itogi"]}, потрачено {svodka["potracheno"]:.3f} долл. (из них Clore по замене: {svodka.get("clore_po_zamene", 0):.2f} долл.), '
          f'{"--suho " if a.suho else ""}сводка {os.path.join(kontekst.papka_progona, "svodka.json")}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
