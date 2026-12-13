"""Память прогона (T-20261212-z11, З11). 12.12 12:14 earlyoom снял run.py (6,6 ГБ): формы всех товаров считались в одном процессе, а trimesh память не отдаёт.

• Тяжёлый шаг считается ПО ТОВАРУ в отдельном процессе (`v_processe`): память возвращается системе после каждого товара; earlyoom снимет его, а не run.py —
  товар получит ne_provereno «снят системой», повтор той же команды досчитает.
• На время шага — `heavy-slot` с честной заявкой (`Slot`; run.py уже под слотом — вложенный вызов не ждёт).
• Драйвер Salad — лёгкий держатель (`cherez_slot`: --min-gb 0.3 --cores 1 --prio 2): сам он почти ничего не ест и очередь тяжёлых не занимает.
• Временные файлы тяжёлых шагов — на диске, не в /tmp (tmpfs с квотой: 12.12 форма на модели 50 МБ падала «Disk quota exceeded»).
Заявка шага — `pamyat_gb` в shagi.json (0 — без слота и без процесса), иначе по модулю из `PO_UMOLCHANIYU`. `KONVEYER_PAMYAT=0` — выключить всё (тесты)."""
import multiprocessing
import os
import signal
import sys
import tempfile

from . import kontrakt as K

HERE = os.path.dirname(os.path.abspath(__file__))
OPS = os.path.abspath(os.path.join(HERE, '..', '..', 'ops'))
HEAVY = os.path.join(OPS, 'heavy-slot.sh')
# замер 12.12 на модели 50 МБ: форма 0,35 ГБ, упаковка 0,95 ГБ на товар; запас — под большие модели и Chromium листа
PO_UMOLCHANIYU = {'tools.scout.konveyer.shag_forma': 2.0, 'tools.scout.konveyer.shag_cvet': 2.0,
                  'tools.scout.konveyer.shag_upak': 2.0, 'tools.scout.konveyer.list': 2.0}
DRAJVER_GB = 0.3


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
            cm = HS.heavy_slot(f'konveyer-{self.imya}', min_gb=self.gb, cores=2, say=self.log,
                               timeout=self.zhdat_s if self.zhdat_s is not None else float(os.environ.get('KONVEYER_ZHDAT_SLOTA_S') or 3600))
            cm.__enter__()
            self.cm = cm
        except Exception as e:  # noqa: BLE001 — не дождались памяти / диск забит: шаг «не проверен», run.py жив
            self.otkaz = f'не взял heavy-slot под шаг ({self.gb:g} ГБ): {type(e).__name__}: {str(e)[:160]}'
        return self.otkaz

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
    try:
        rez = priem.recv()
    except (EOFError, OSError):
        rez = None
    p.join()
    priem.close()
    if rez is not None:
        return rez
    kod = p.exitcode or 0
    chto = f'сигнал {signal.Signals(-kod).name}' if kod < 0 else f'код выхода {kod}'
    return K.ne_provereno(f'шаг снят системой ({chto}) — вероятно, не хватило памяти; прогон идёт дальше, повтор той же команды досчитает')


def cherez_slot(cmd: list, metka: str) -> list:
    """Команда драйвера Salad под лёгким держателем heavy-slot."""
    return [HEAVY, metka, '--min-gb', str(DRAJVER_GB), '--cores', '1', '--prio', '2', '--short', '--', *cmd]
