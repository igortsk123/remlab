"""Z2786 (Z2291 п.1): замок от второго запуска пакета Azure (tools/scout/zapusk_zamok.py). Без сети, без базы, без платных вызовов; замок — во временной папке теста, боевой файл не трогается."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCOUT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCOUT))
import zapusk_zamok as ZZ  # noqa: E402

PY = sys.executable


def derzhatel(put, tmp_path, s_rebenkom=False, pass_fds=True):
    """Отдельный процесс берёт замок и печатает свой pid; с `s_rebenkom` запускает внука (держит замок через pass_fds), сам выходит БЕЗ чистки (os._exit — как падение).
    Внук живёт, пока нет файла `konec` (не дольше 30 с). Возвращает (процесс держателя, pid строкой)."""
    kod = (
        'import os, subprocess, sys, time\n'
        f'sys.path.insert(0, {str(SCOUT)!r})\n'
        'import zapusk_zamok as ZZ\n'
        f'fd = ZZ.vzyat({str(put)!r}, ["zapusk", "--pachka", "250"])\n'
        'print(os.getpid(), flush=True)\n'
        f'if {s_rebenkom!r}:\n'
        f'    subprocess.Popen([sys.executable, "-c", "import os,time\\nfor _ in range(300):\\n    if os.path.exists({str(tmp_path / "konec")!r}): break\\n    time.sleep(0.1)"], pass_fds=((fd,) if {pass_fds!r} else ()))\n'
        '    os._exit(0)\n'
        'time.sleep(30)\n'
    )
    p = subprocess.Popen([PY, '-I', '-c', kod], stdout=subprocess.PIPE, text=True)
    return p, p.stdout.readline().strip()


def test_put_po_umolchaniyu_odin_na_mashinu_v_cache_remlab():
    assert ZZ.ZAMOK == os.path.join(os.path.expanduser('~'), '.cache', 'remlab', 'zapusk-paketa-azure.lock') and ZZ.KOD_ZANYAT == 10


def test_vtoroj_vzyat_pri_zhivom_pervom_otkaz_s_ponyatnoj_strokoj(tmp_path):
    put = tmp_path / 'z.lock'
    fd = ZZ.vzyat(str(put), ['zapusk', '--pachka', '250'])
    with pytest.raises(ZZ.Zanyat) as e:
        ZZ.vzyat(str(put))
    t = str(e.value)
    assert t.startswith('СТОП: пакет уже идёт') and f'pid {os.getpid()}' in t and '--pachka 250' in t and 'ключ не запрашивается' in t
    os.close(fd)


def test_posle_vykhoda_pervogo_vtoroj_startuet(tmp_path):
    put = tmp_path / 'z.lock'
    os.close(ZZ.vzyat(str(put)))
    os.close(ZZ.vzyat(str(put)))      # второй после выхода первого — без ошибки


def test_protsess_ushyol_bez_chistki_zamok_svoboden(tmp_path):
    put = tmp_path / 'z.lock'
    p, pid = derzhatel(put, tmp_path)
    try:
        with pytest.raises(ZZ.Zanyat) as e:
            ZZ.vzyat(str(put))
        assert f'pid {pid}' in str(e.value)      # строка отказа называет настоящего держателя
    finally:
        p.terminate()
        p.wait(timeout=10)
    os.close(ZZ.vzyat(str(put)))      # держатель завершён без освобождения — замок отпустило ядро, «мёртвого» замка нет


def test_rebyonok_s_pass_fds_derzhit_zamok_posle_ukhoda_zapuskatelya(tmp_path):
    put = tmp_path / 'z.lock'
    p, pid = derzhatel(put, tmp_path, s_rebenkom=True)
    p.wait(timeout=10)      # запускатель ушёл (os._exit), ребёнок — нет
    try:
        with pytest.raises(ZZ.Zanyat):
            ZZ.vzyat(str(put))      # ребёнок ещё платит — второй запуск не стартует
    finally:
        (tmp_path / 'konec').write_text('1')
    for _ in range(100):      # ребёнок кончился — замок свободен
        try:
            os.close(ZZ.vzyat(str(put)))
            return
        except ZZ.Zanyat:
            time.sleep(0.1)
    raise AssertionError('замок не освободился после конца ребёнка')


def test_rebyonok_bez_pass_fds_zamok_ne_derzhit(tmp_path):
    put = tmp_path / 'z.lock'
    p, pid = derzhatel(put, tmp_path, s_rebenkom=True, pass_fds=False)
    p.wait(timeout=10)
    try:
        os.close(ZZ.vzyat(str(put)))      # по умолчанию (close_fds) ребёнок замок не наследует — поэтому запускатель передаёт fd явно
    finally:
        (tmp_path / 'konec').write_text('1')


def test_fd_nasleduemyj_dlya_pass_fds(tmp_path):
    fd = ZZ.vzyat(str(tmp_path / 'z.lock'))
    assert os.get_inheritable(fd) is True
    os.close(fd)


def test_papka_zamka_sozdayotsya(tmp_path):
    put = tmp_path / 'net' / 'takoj' / 'z.lock'
    os.close(ZZ.vzyat(str(put)))
    assert put.exists()
