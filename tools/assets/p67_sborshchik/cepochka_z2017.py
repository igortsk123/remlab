"""cepochka_z2017.py — окно 1 плана 67, Z2017 (a9, 31.12): хук «Стало записано → цепочка цвет → части → выбор → нанесение для этого ID без ручного вызова».
Чистые функции; подключает копия `n41/konveyer_po_id_z2017.py` по ключу `--cepochka` (без ключа конвейер ведёт себя как копия a3 `konveyer_po_id_p67.py`). Живые файлы не трогает.
Состав цепочки и порядок — `p67/etapy.json` (окна 2…6: цвет, части SAM2, целостность, выбор, нанесение). Шаг вызывается ТОЛЬКО если `zapuskat=true` и скрипт есть:
файл `fN-*.tsv` у каждого окна один писатель — по умолчанию (zapuskat=false) шаг учитывается, но не запускается.
Статусы шага: ПЛАН (--dry: вызвал бы) · ВЫЗВАН (rc 0) · ОШИБКА · ТАЙМАУТ · НЕТ_КОДА (скрипта нет) · НЕ_ЗАПУСКАЕТСЯ (zapuskat=false) · НЕ_ЗАПУЩЕН (прошлый вызванный шаг упал) · ОТКАЗ (выход вне p67/).
Условие старта (`reshenie`): входы цепочки готовы — этапы 0–3 (вход, класс, размер, пак деталей) не СТОП, пак деталей «сделан»/«план», нигде нет ВНЕ_МЕТОДА (мех/кожа — на человеке).
Цепочка идёт строго по порядку: шаг без кода (НЕТ_КОДА) или с zapuskat=false (НЕ_ЗАПУСКАЕТСЯ) останавливает все следующие (НЕ_ЗАПУЩЕН), как и ОШИБКА/ТАЙМАУТ. Вход — только Стало/частичный; «Было» — по ключу.
Этапы 4/5/7 конвейера (НЕТ_КОДА) старт НЕ блокируют: именно их результаты и должна дать цепочка. «Покрашен только после принято»: цепочка читает вход (Стало / частичный файл / Было), пишет только в OUT внутри p67/,
в принятое владельцем (gotovo-1230) и в живые папки не пишет."""
import json
import os
import subprocess

STADII_OK_PAK = ('сделан', 'план')
VNE, STOP = 'ВНЕ_МЕТОДА', 'СТОП'
ZHIVOE = ('gotovo-1230', 'konveyer-protokol', 'konveyer-tmp', 'run-by-id-log')


def reshenie(etapy):
    """etapy — список записей протокола конвейера ({'etap': n, 'status': …}). → (запускать: bool, причина)."""
    by = {e['etap']: e['status'] for e in etapy}
    if any(s == VNE for s in by.values()):
        return False, 'вне метода (мех/кожа — на человеке): цепочка не запускается'
    for n in (0, 1, 2, 3):
        if n not in by:
            return False, 'этап %d не выполнялся — входов цепочки нет' % n
    bad = [n for n in (0, 1, 2, 3) if by[n] == STOP]
    if bad:
        return False, 'СТОП на этапе %s — входов цепочки нет' % bad[0]
    if by[3] not in STADII_OK_PAK:
        return False, 'пака деталей нет (этап 3: %s) — цепочке нечем работать' % by[3]
    return True, 'входы готовы: этапы 0–3 без СТОП, пак деталей %s' % by[3]


def vyhod_dopustim(out, p67_dir):
    """выход цепочки — только внутри p67/ и не в живых папках"""
    a, b = os.path.realpath(out), os.path.realpath(p67_dir)
    return (a == b or a.startswith(b + os.sep)) and not any(z in a.split(os.sep) for z in ZHIVOE)


def vypolnit(pid, vhod, dry, cfg, n41, out, py, timeout=3600, zapusk=subprocess.run, dopustim=None):
    """Цепочка шагов по cfg (список из etapy.json). Возвращает запись для протокола. `zapusk` — подмена для тестов."""
    p67 = dopustim or os.path.join(n41, 'p67')          # папка, куда цепочке можно писать: n41/p67; другая — только аргументом dopustim (в окружении не читается: правка CR c4 п.2)
    zap = {'start': True, 'vhod': vhod, 'dry': bool(dry), 'shagi': []}
    if not vyhod_dopustim(out, p67):
        zap['start'] = False
        zap['prichina'] = 'ОТКАЗ: выход %s вне p67/ или в живой папке' % out
        return zap
    upal = None
    for e in cfg:
        sk = e.get('skript')
        sh = {'okno': e.get('okno'), 'etap': e.get('etap'), 'fajl': e.get('fajl'), 'status': '', 'rc': None, 'prichina': ''}
        zap['shagi'].append(sh)
        if upal:                                            # порядок цвет → части → выбор → нанесение: следующий шаг не идёт, пока предыдущий не выполнен (CR c4 п.1)
            sh['status'], sh['prichina'] = 'НЕ_ЗАПУЩЕН', 'предыдущий шаг цепочки (этап %s) не выполнен — порядок цвет → части → выбор → нанесение' % upal
        elif not sk or not os.path.isfile(os.path.join(n41, sk)):
            sh['status'], sh['prichina'] = 'НЕТ_КОДА', 'скрипта шага нет'
            upal = e.get('etap')
        elif not e.get('zapuskat', False):
            sh['status'], sh['prichina'] = 'НЕ_ЗАПУСКАЕТСЯ', 'zapuskat=false: файл %s пишет только своё окно (один писатель)' % e.get('fajl')
            upal = e.get('etap')
        elif dry:
            sh['status'], sh['prichina'] = 'ПЛАН', 'вызвал бы %s для %s' % (sk, pid)
        else:
            args = list(e.get('argumenty_zhivoj') or []) + ([pid] if e.get('ids_v_argumenty') else [])
            env = dict(os.environ, P67_OUT=out, P67_VHOD=vhod, P67_ID=pid)
            try:
                r = zapusk(['nice', '-n', '19', py, '-I', '-B', os.path.join(n41, sk)] + args, capture_output=True, text=True, timeout=timeout, env=env, cwd=n41, stdin=subprocess.DEVNULL)
                sh['rc'] = r.returncode
                sh['status'] = 'ВЫЗВАН' if r.returncode == 0 else 'ОШИБКА'
                if r.returncode:
                    sh['prichina'] = ((r.stdout or '') + (r.stderr or ''))[-200:]
            except subprocess.TimeoutExpired:
                sh['status'], sh['prichina'] = 'ТАЙМАУТ', 'дольше %d с' % timeout
            except Exception as ex:  # noqa: BLE001
                sh['status'], sh['prichina'] = 'ОШИБКА', '%s: %s' % (type(ex).__name__, str(ex)[:120])
            if sh['status'] in ('ОШИБКА', 'ТАЙМАУТ'):
                upal = sh['etap']
    return zap


def hook(prot, p, dry, etapy_json, n41, out, py, vhod_glb, bylo_glb=None, bylo_klyuch=False, dopustim=None):
    """Запись `cepochka` для протокола: решение + шаги. Вызывается конвейером (копия z2017) после записи Стало/частичного файла и только по ключу --cepochka."""
    ok, why = reshenie(prot['etapy'])
    if not ok:
        return {'start': False, 'prichina': why, 'shagi': []}
    cfg = json.load(open(etapy_json, encoding='utf-8')) if os.path.isfile(etapy_json) else []
    if not vhod_glb:                                      # вход по умолчанию — только Стало или частичный файл; «Было» — только по явному ключу (CR c4 п.3, решение a2)
        if dry:
            vhod_glb = 'ПЛАН: вход — Стало, которое запишет конвейер'
        elif bylo_klyuch and bylo_glb:
            vhod_glb = bylo_glb
        else:
            return {'start': False, 'prichina': 'нет Стало и частичного файла; «Было» — только по явному ключу --cepochka-bylo (покрашен только после принято)', 'shagi': []}
    z = vypolnit(prot['id'], vhod_glb, dry, cfg, n41, out, py, dopustim=dopustim)
    z.setdefault('prichina', why)
    return z
