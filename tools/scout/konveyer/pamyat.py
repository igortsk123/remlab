"""Память прогона (T-20261212-z11, З11). 12.12 12:14 earlyoom снял run.py (6,6 ГБ): формы всех товаров считались в одном процессе, а trimesh память не отдаёт.

• Тяжёлый шаг считается ПО ТОВАРУ в отдельном процессе (`v_processe`): память возвращается системе после каждого товара; earlyoom снимет его, а не run.py —
  товар получит ne_provereno «снят системой», повтор той же команды досчитает.
• На время шага — `heavy-slot` с честной заявкой (`Slot`; run.py уже под слотом — вложенный вызов не ждёт).
• Драйвер Salad — лёгкий держатель (`cherez_slot`: --min-gb 0.3 --cores 1 --prio 2): сам он почти ничего не ест и очередь тяжёлых не занимает.
  Машину Salad ждём только вне очереди: run.py, запущенный под обычным слотом, драйвер не пускает (`otkaz_pod_slotom`); «машину не дали за срок» — «ждёт ресурса».
• Временные файлы тяжёлых шагов — на диске, не в /tmp (tmpfs с квотой: 12.12 форма на модели 50 МБ падала «Disk quota exceeded»).
Заявка шага — `pamyat_gb` в shagi.json (0 — без слота и без процесса), иначе по модулю из `PO_UMOLCHANIYU`. `KONVEYER_PAMYAT=0` — выключить всё (тесты)."""
import contextlib
import dataclasses
import glob
import multiprocessing
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

from . import kontrakt as K

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.abspath(os.path.join(HERE, '..', '..', 'ops'))
HEAVY = os.path.join(OPS, 'heavy-slot.sh')
# замер 12.12 на модели 50 МБ: форма 0,35 ГБ, упаковка 0,95 ГБ на товар; запас — под большие модели и Chromium листа
PO_UMOLCHANIYU = {'tools.scout.konveyer.shag_forma': 2.0, 'tools.scout.konveyer.shag_forma_post': 2.6,   # forma_post: пик 2,2 ГБ (Z116-n7, 27.12) + запас
                  'tools.scout.konveyer.shag_cvet': 2.0,
                  'tools.scout.konveyer.shag_upak': 2.0, 'tools.scout.konveyer.list': 2.0}
DRAJVER_GB = 0.3
# Ожидание НАШИХ ядер за прогон (директор 14.12: довод к1 — 1 ч 55 мин очереди из 2 ч 48 мин, никто не заметил). Порог — rules/konvejery-75.json `slot`.
ZHDALI = {'s': 0.0, 'porog_min': None, 'skazano': False}


@contextlib.contextmanager
def ochered(prio: int | None, porog_min: float | None):
    """На время прогона: `prio` — класс heavy-slot всех шагов и их подпроцессов (HEAVY_SLOT_PRIO, уже заданный выше не понижаем); `porog_min` — после стольких минут
    ожидания наших ядер (по всем шагам прогона) пишется ❗ «на Salad». None — не менять / не предупреждать."""
    bylo = os.environ.get('HEAVY_SLOT_PRIO')
    ZHDALI.update(s=0.0, porog_min=porog_min, skazano=False)
    if prio is not None:
        os.environ['HEAVY_SLOT_PRIO'] = str(max(int(prio), int(bylo) if (bylo or '').isdigit() else 0))
    try:
        yield
    finally:
        if prio is not None:
            if bylo is None:
                os.environ.pop('HEAVY_SLOT_PRIO', None)
            else:
                os.environ['HEAVY_SLOT_PRIO'] = bylo


def stroka_ozhidaniya(sejchas_s: float = 0.0) -> str:
    """'' — ждали в пределах порога; иначе строка ❗ для журнала прогона (`sejchas_s` — идущее ожидание, ещё не в сумме)."""
    porog, vsego = ZHDALI['porog_min'], ZHDALI['s'] + sejchas_s
    if porog is None or vsego <= porog * 60:
        return ''
    return f'❗ конвейер ждал наших ядер {vsego / 60:.0f} мин (> {porog:g}) — на Salad (dop na_salad или rules/salad-shag.json vklyucheno)'


def vklyucheno() -> bool:
    return os.environ.get('KONVEYER_PAMYAT') != '0'


def gb_shaga(cfg_shaga: dict) -> float:
    if not vklyucheno():
        return 0.0
    v = cfg_shaga.get('pamyat_gb')
    return float(PO_UMOLCHANIYU.get(cfg_shaga.get('modul'), 0.0) if v is None else v)


class Slot:
    """Слот heavy-slot на один шаг (все товары): берётся при первом настоящем вызове (всё посчитано — очередь не ждём), отпускается после шага."""

    def __init__(self, imya: str, gb: float, log=print, zhdat_s: float | None = None):
        self.imya, self.gb, self.log, self.cm, self.otkaz = imya, gb, log, None, ''
        self.zhdat_s = zhdat_s       # сколько ждать слот; None — KONVEYER_ZHDAT_SLOTA_S (3600)

    def vzyat(self) -> str:
        """'' — можно считать; иначе причина, почему нет."""
        if self.cm is not None or self.gb <= 0:
            return ''
        if self.otkaz:
            return self.otkaz
        try:
            if OPS not in sys.path:
                sys.path.append(OPS)
            import heavy_slot as HS  # noqa: PLC0415
            t0 = time.time()

            def govorit(msg):                                   # heavy-slot зовёт раз в несколько минут ожидания — тут и видно, что ждём долго
                self.log(msg)
                self._dolgo(time.time() - t0)
            cm = HS.heavy_slot(f'konveyer-{self.imya}', min_gb=self.gb, cores=2, say=govorit,
                               timeout=self.zhdat_s if self.zhdat_s is not None else float(os.environ.get('KONVEYER_ZHDAT_SLOTA_S') or 3600))
            try:
                cm.__enter__()
                self.cm = cm
            finally:
                self._dolgo(time.time() - t0)
                ZHDALI['s'] += time.time() - t0
        except Exception as e:  # noqa: BLE001 — не дождались памяти / диск забит: шаг «не проверен», run.py жив
            self.otkaz = f'не взял heavy-slot под шаг ({self.gb:g} ГБ): {type(e).__name__}: {str(e)[:160]}'
        return self.otkaz

    def _dolgo(self, sejchas_s: float):
        s = '' if ZHDALI['skazano'] else stroka_ozhidaniya(sejchas_s)
        if s:
            ZHDALI['skazano'] = True
            self.log(f'{s}; шаг «{self.imya}»')

    def otpustit(self):
        if self.cm is not None:
            cm, self.cm = self.cm, None
            cm.__exit__(None, None, None)


def _tmp_na_diske() -> str:
    t = os.environ.get('TMPDIR') or ''
    if not t or t == '/tmp' or t.startswith('/tmp/'):
        t = os.path.expanduser('~/.cache/remlab-konveyer/tmp')
    os.makedirs(t, exist_ok=True)
    return t


def _v_detyah(modul: str, tovar, kontekst, kanal):
    os.environ['TMPDIR'] = _tmp_na_diske()
    tempfile.tempdir = None
    from . import run as R  # noqa: PLC0415
    f, _ver, net = R.najti_shag('shag', {'modul': modul})
    rez = K.ne_provereno(net) if f is None else R._vyzvat(f, tovar, kontekst)
    kanal.send(rez)
    kanal.close()


SROK_SHAGA_S = 7200                                    # общий срок местного тяжёлого шага одного товара; дольше — завис
SROK_VYHODA_S = 60                                     # ответ получен — столько ждём, пока процесс выйдет сам


def _potomki(pid: int) -> list:
    """PID всех потомков процесса (/proc/<pid>/task/*/children): Blender, очередь тяжёлого. Только по родству — не по имени."""
    out = []
    for f in glob.glob(f'/proc/{pid}/task/*/children'):
        try:
            with open(f, encoding='ascii') as fh:
                deti = [int(x) for x in fh.read().split()]
        except (OSError, ValueError):
            continue
        for d in deti:
            out += [d, *_potomki(d)]
    return out


def prichina_sroka(srok: float) -> str:
    """Причина снятия зависшего шага; начинается со «сбой» (`pasport.SBOJ`) — прежний готовый результат товара не теряется."""
    return f'сбой шага: не уложился в срок {srok / 60:.0f} мин и снят; прогон идёт дальше, повтор той же команды досчитает'


def v_processe(modul: str, tovar, kontekst):
    """Шаг `modul.run(tovar, kontekst)` в отдельном свежем процессе → Rezultat; None — передать нечем (несериализуемое в dop), считать в своём процессе."""
    ctx = multiprocessing.get_context('spawn')
    priem, peredacha = ctx.Pipe(duplex=False)
    p = ctx.Process(target=_v_detyah, args=(modul, tovar, kontekst, peredacha))
    try:
        p.start()
    except (TypeError, AttributeError, ValueError) as e:      # pickle: в kontekst.dop функция и т.п.
        print(f'   память: {modul} считаю в своём процессе — не передать в отдельный ({type(e).__name__})', flush=True)
        priem.close()
        peredacha.close()
        return None
    peredacha.close()
    srok = float(os.environ.get('KONVEYER_SROK_SHAGA_S') or SROK_SHAGA_S)
    visit = False
    try:
        visit = not priem.poll(srok)
        rez = None if visit else priem.recv()
    except (EOFError, OSError):
        rez = None
    p.join(0 if visit else SROK_VYHODA_S)
    if p.is_alive():                                   # завис: свой дочерний процесс снимаем сами, паспорт run.py запишет как обычно
        potomki = _potomki(p.pid)                      # пока он жив: после его смерти родство по /proc пропадает
        p.terminate()
        p.join(SROK_VYHODA_S)
        if p.is_alive():
            p.kill()
            p.join()
        for d in potomki:
            try:
                os.kill(d, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    priem.close()
    if visit:
        return K.ne_provereno(prichina_sroka(srok))
    if rez is not None:
        return rez
    kod = p.exitcode or 0
    chto = f'сигнал {signal.Signals(-kod).name}' if kod < 0 else f'код выхода {kod}'
    return K.ne_provereno(f'шаг снят системой ({chto}) — вероятно, не хватило памяти; прогон идёт дальше, повтор той же команды досчитает')


# ---------- отказ по ресурсу: «ждёт ресурса», НЕ брак товара (владелец 13.12, TG 2671) ----------
ZHDET = 'ждёт ресурса'
RC_ZHDET = 75                       # EX_TEMPFAIL: heavy-slot команду не запустил. Его 3 (диск) не годится: у shape_align 3 — «позы нет»
OTKAZ_ENV = 'HEAVY_SLOT_OTKAZ'      # heavy_slot.py пишет сюда причину, только когда команду НЕ запустил
OTKAZY: list = []                   # (команда, причина) за процесс; потоки машин только дописывают
_TEKST = re.compile(r'DiskLow|No space left on device|Disk quota exceeded|\[Errno (28|122)\]')
NET_MASHINY = re.compile(r'группа остановлена: no_machine\b')       # за срок не выдали ни одной машины (платили 0)
NE_POGASHENA = 'гашение группы не подтверждено'      # единственный источник этих слов; код решает по chisla['ne_pogashena'] (директор 15.12)
ZHDUT_SALAD = 'части ждут Salad'                          # слова для человека; код решает по chisla['zhdut_salad']


def ne_pogashena(kontekst, gde: str, kryuk: str = 'zapusk') -> None:
    """Группа могла остаться жить и стоит денег: строка директору СРАЗУ (разбор за 10 минут) и в журнал прогона."""
    from tools.scout.konveyer import vzamen_clore as VZ      # лениво: vzamen_clore сам читает pamyat
    dop = kontekst.dop or {}
    stroka = f'❗ {NE_POGASHENA}: {gde} — живая группа стоит денег, разобрать за 10 мин; папка {kontekst.papka_progona}'
    VZ._zapisat(kontekst, print, stroka)
    if dop.get(kryuk) and 'stroka_direktoru' not in dop:      # подменён драйвер ЭТОГО шага — настоящей группы нет (чужая подмена не в счёт: clore_v_pasporta)
        return
    net = VZ.soobschit(dop, stroka)
    if net:
        VZ._zapisat(kontekst, print, f'❗ строка директору не ушла: {net}')


class ZhdetResursa(Exception):
    """Шаг не должен идти дальше без результата команды, которую не запустили (к3: швы перед платной покраской)."""


PERED_ZAPUSKOM: list = []           # f(env) прямо перед запуском: то, что обязано быть свежим на каждом вызове (остаток потолка Clore)


def zapustit(cmd: list, env: dict | None = None, **kw):
    """Единственный запуск команды под heavy-slot: слот или диск отказали → returncode RC_ZHDET и запись в OTKAZY. `kw` — как у subprocess.run."""
    fd, metka = tempfile.mkstemp(prefix='otkaz-')
    os.close(fd)
    try:
        sreda = dict(os.environ if env is None else env)
        for f_sredy in PERED_ZAPUSKOM:
            f_sredy(sreda)
        p = subprocess.run(cmd, env={**sreda, OTKAZ_ENV: metka}, **kw)
        with open(metka, encoding='utf-8') as f:
            prichina = f.read().strip()
    finally:
        os.unlink(metka)
    if prichina and p.returncode != 0:
        OTKAZY.append(([str(a) for a in cmd], prichina.splitlines()[-1][:200]))
        p.returncode = RC_ZHDET
    return p


def zhdet(prichina: str, rez: K.Rezultat | None = None) -> K.Rezultat:
    """«Ждёт ресурса»: ne_provereno (та же команда досчитает), деньги и след прежнего ответа сохранены, файлы не принимаются."""
    bylo = f' (было: {rez.prichina[:250]})' if rez is not None and rez.prichina else ''
    tekst = f'{ZHDET}: {prichina} — не брак, повторить той же командой{bylo}'
    return K.ne_provereno(tekst) if rez is None else dataclasses.replace(rez, status='ne_provereno', prichina=tekst, vyhod={})


def zhdet_li(prichina) -> bool:
    return str(prichina or '').startswith(ZHDET)


def _nazvan(cmd: list, tovar) -> bool:
    papka = str(getattr(tovar, 'papka', '') or '')
    return tovar.nomer in cmd or bool(papka) and any(a.startswith(os.path.join(papka, '')) for a in cmd)


def po_resursu(rezultaty: dict, tovary: list, s_nomera: int) -> dict:
    """ОДНО место решения для всех шагов и конвейеров: за время вызова шага ресурс отказал (или его след в причине) → неудача товара = «ждёт ресурса».
    Отказ команды, где назван товар (номер или путь в его папке), касается только названных; команда без товаров — всех. `s_nomera` — len(OTKAZY) до вызова."""
    novye = [(p, {t.nomer for t in tovary if _nazvan(cmd, t)}) for cmd, p in OTKAZY[s_nomera:]]
    out = dict(rezultaty)
    for t in tovary:
        rez = out.get(t.nomer)
        if rez is None or rez.status in ('proshla', 'ne_primenyaetsya'):
            continue
        prichina = next((p for p, kogo in novye if not kogo or t.nomer in kogo), None)
        if prichina is None and _TEKST.search(rez.prichina or ''):
            prichina = 'нет места на диске'
        if prichina is None and NET_MASHINY.search(rez.prichina or ''):
            prichina = ('Clore' if 'на Clore' in rez.prichina else 'Salad') + ' не выдал машину (no_machine)' + (f'; ❗ {NE_POGASHENA}' if rez.chisla.get('ne_pogashena') else '')
        if prichina is not None:
            out[t.nomer] = zhdet(prichina, rez)
    return out


def otkaz_pod_slotom(cmd: list, log: str) -> bool:
    """True — платную команду НЕ запускать: мы под обычным heavy-slot, и ожидание машины держало бы очередь тяжёлых всем (директор 14.12). Слот берут сами
    шаги — только на локальную работу (`Slot`). Отказ идёт той же дорогой, что отказ слота: товары «ждёт ресурса», не брак."""
    if not vklyucheno():
        return False
    if OPS not in sys.path:
        sys.path.append(OPS)
    import heavy_slot as HS  # noqa: PLC0415
    metka = HS.slot_predka()
    if not metka:
        return False
    prichina = f'запуск идёт под heavy-slot «{metka}», ожидание машины держало бы очередь — запустить run.py без heavy-slot (шаги берут слот сами)'
    OTKAZY.append(([str(a) for a in cmd], prichina))
    print(f'   ❗ {prichina}', flush=True)
    with open(log, 'a', encoding='utf-8') as f:
        f.write(f'{ZHDET}: {prichina}\n')
    return True


def cherez_slot(cmd: list, metka: str) -> list:
    """Команда драйвера Salad под лёгким держателем heavy-slot."""
    zhdat = int(float(os.environ.get('KONVEYER_ZHDAT_SLOTA_S') or 3600))            # не дождались замка — «ждёт ресурса», а не ожидание без конца
    return [HEAVY, metka, '--min-gb', str(DRAJVER_GB), '--cores', '1', '--prio', '2', '--short', '--timeout', str(zhdat), '--', *cmd]
