"""Замок по СПИСКУ (T-20261212-z11, З11): один товар одного конвейера не считается двумя прогонами сразу, даже из РАЗНЫХ папок.

12.12 20:04: старые билеты heavy-slot обогнали очередь, и те же товары пошли второй раз из других папок — двойные деньги на Salad.
Замок папки (`run.Zamok`) этого не ловит. Здесь — `flock` на файл `<папка замков>/<конвейер>/<магазин>_<хеш>.lock`:
• процесс умер (earlyoom, kill) — замок снимает ядро, брошенных замков не бывает;
• дескрипторы отдаются драйверу Salad (`fd_dlya_drajverov`): run.py убит, а драйвер жив и тратит — перезапуск всё равно откажет.
Конвейер — имя файла шагов (`shagi.json`, `shagi-k2.json`, …): к1–к4 считают одни и те же 75 товаров одновременно и друг другу не мешают.
Папка замков — `~/.cache/remlab-konveyer/zamki` (переменная `KONVEYER_ZAMKI`)."""
import contextlib
import fcntl
import json
import os
import time

PAPKA_ENV = 'KONVEYER_ZAMKI'
_derzhim: set = set()


@contextlib.contextmanager
def fajl(put: str):
    """Общий файл (`inputs.json`, журнал решений): замок держится на всё «прочитал — изменил — записал». Это `flock` на папку файла — рядом с
    данными ничего не появляется; вложенно для файлов одной папки не брать (второй захват ждал бы сам себя)."""
    papka = os.path.dirname(os.path.abspath(put))
    os.makedirs(papka, exist_ok=True)
    fd = os.open(papka, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


class ZanyatoError(RuntimeError):
    pass


def papka_zamkov() -> str:
    return os.path.expanduser(os.environ.get(PAPKA_ENV) or '~/.cache/remlab-konveyer/zamki')


def fd_dlya_drajverov() -> tuple:
    """Дескрипторы взятых замков — для `pass_fds` дочернего драйвера."""
    return tuple(sorted(_derzhim))


def _chitat(fd: int) -> dict:
    try:
        return json.loads(os.pread(fd, 4096, 0).decode('utf-8') or '{}')
    except (OSError, ValueError):
        return {}


class ZamokTovarov:
    def __init__(self, konvejer: str, nomera: list, papka_progona: str):
        self.konvejer, self.nomera, self.papka = konvejer, list(nomera), papka_progona
        self.fds: list = []

    def __enter__(self):
        d = os.path.join(papka_zamkov(), self.konvejer)
        os.makedirs(d, exist_ok=True)
        zanyaty = []
        try:
            for nomer in sorted(set(self.nomera)):
                fd = os.open(os.path.join(d, nomer.replace(':', '_', 1) + '.lock'), os.O_RDWR | os.O_CREAT, 0o644)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    zanyaty.append((nomer, _chitat(fd)))
                    os.close(fd)
                    continue
                self.fds.append(fd)
                _derzhim.add(fd)
            if zanyaty:
                kto = zanyaty[0][1]
                primer = ', '.join(n for n, _ in zanyaty[:5]) + (' …' if len(zanyaty) > 5 else '')
                raise ZanyatoError(f'эти товары уже считает другой прогон конвейера «{self.konvejer}»: {len(zanyaty)} из {len(set(self.nomera))} ({primer}); '
                                   f'первым взят pid {kto.get("pid", "?")}, папка {kto.get("papka", "?")}, с {kto.get("s", "?")} (или ещё жив его драйвер Salad). '
                                   'Второй запуск не делаю — деньги ушли бы дважды.')
            kto = json.dumps({'pid': os.getpid(), 'papka': self.papka, 's': time.strftime('%d.%m %H:%M')}, ensure_ascii=False).encode('utf-8')
            for fd in self.fds:
                os.ftruncate(fd, 0)
                os.pwrite(fd, kto, 0)
        except BaseException:
            self._otpustit()
            raise
        return self

    def __exit__(self, *exc):
        self._otpustit()

    def _otpustit(self):
        for fd in self.fds:                     # только close: LOCK_UN снял бы замок и у ещё живого драйвера (общее открытие файла)
            _derzhim.discard(fd)
            os.close(fd)
        self.fds = []
