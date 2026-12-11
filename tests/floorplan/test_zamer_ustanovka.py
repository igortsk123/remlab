"""T-20261206-21 часть Б (уборка /try, Astra: установка файлов замера — «всё или ничего», настоящим переходом, а не серией `os.replace`).

Писатель замера `try_etazhi.nalozhenie_poisk` ставит `overlay/overlay.png`, `ink.json`, `walls.csv`, `zamer.json` и `overlay.json` в личную копию папки итога и меняет её с `opus` одним
`renameat2(RENAME_EXCHANGE)` (помощник T-20261206-19 `try_polnyj._zamenit_papku`). Здесь — настоящая связка на настоящей папке итога kazan-14137580 (T-12): писатель → загрузчик `sostoyanie.zagruzit`.

Обрыв проверяется ПОСЛЕ КАЖДОГО промежуточного действия (точки `try_polnyj._kontrol` с именами `zamer-*`) тремя способами: исключение, убитый процесс (`os._exit`, без `finally`),
файловая система без обмена (запасной путь с окном между двумя переименованиями) — и в каждом: прежний комплект целиком (все пять файлов замера, байт в байт) или новый целиком, смеси нет;
загрузчик говорит «не измерено» (вход уже другой — план после подтяжки изменился) либо признаёт замер своим (вход тот же); следующий замер подбирает остатки и доводит до нового."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.append(str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import sostoyanie as SO  # noqa: E402
import try_etazhi as TE  # noqa: E402
import try_polnyj as TP  # noqa: E402

FIX = Path(__file__).resolve().parent / 'fixtures' / 'zamer_poisk'
SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'
KOMPLEKT = ('overlay.json', 'overlay/zamer.json', 'overlay/walls.csv', 'overlay/ink.json', 'overlay/overlay.png')   # пять файлов замера

TOCHKI = ['nachalo', 'kopiya',                                    # эти и последняя — общего установщика `try_polnyj.ustanovit_v_kopii`, между ними — наполнение копии писателем замера
          'zamer-rezerv-overlay.png', 'zamer-fajl-overlay.png', 'zamer-rezerv-ink.json', 'zamer-fajl-ink.json', 'zamer-rezerv-walls.csv', 'zamer-fajl-walls.csv',
          'zamer-shapka', 'zamer-rezerv-overlay.json', 'zamer-fajl-zamer.json', 'zamer-fajl-overlay.json',
          'posle-obmena']
PO_OBMENA = 'posle-obmena'
TOCHKI_TOT_ZHE = ['nachalo', 'kopiya', 'zamer-fajl-walls.csv', 'zamer-fajl-overlay.json', PO_OBMENA]    # вход тот же — ключевые точки (прогон одного кейса ≈ 5 с)


def _sluchai(tochki: list) -> list:
    """Все точки при другом входе; при том же — ключевые."""
    return [pytest.param(t, True, id=f'{t}-vhod-drugoj') for t in tochki] + [pytest.param(t, False, id=f'{t}-vhod-tot-zhe') for t in tochki if t in TOCHKI_TOT_ZHE or t == 'mezhdu-pereimenovaniyami']


class Ctx:
    py = sys.executable
    vdir = SNAP


def _poisk(opus: Path) -> dict:
    return {'sheet2': str(opus / 'poisk-formy' / 'list-poisk.png'), 'fit_g2': json.loads((opus / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8'))}


def komplekt(opus: Path) -> dict:
    return {p: (Path(opus) / p).read_bytes() for p in KOMPLEKT}


def musor(opus: Path) -> list:
    """Брошенные временные папки установки (файл-замок `<opus>.lock` — не мусор: он постоянный)."""
    return sorted(p.name for p in Path(opus).parent.iterdir() if p.name.startswith(Path(opus).name + TP.USTANOVKA) or p.name == Path(opus).name + TP.PREZHNYJ)


def _smenit_plan(pc: Path) -> None:
    plan = json.loads(pc.read_text(encoding='utf-8'))
    plan['levels'][0]['walls'][0]['id'] = 'чужая'
    pc.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')


@pytest.fixture(scope='module')
def zagotovka(tmp_path_factory):
    """Папка итога с УЖЕ установленным замером (прежний комплект) — шаблон; каждый тест берёт свою копию."""
    base = tmp_path_factory.mktemp('zamer-b')
    opus = base / 'opus'
    shutil.copytree(FIX / 'kazan-14137580', opus, ignore=shutil.ignore_patterns('overlay.do-poiska.json'))
    (opus / 'overlay.json').write_text((FIX / 'kazan-14137580' / 'overlay.do-poiska.json').read_text(encoding='utf-8'), encoding='utf-8')
    assert TE.nalozhenie_poisk(Ctx, opus / 'plan-clean.json', _poisk(opus)) is None
    return opus


@pytest.fixture
def rabota(zagotovka, tmp_path):
    """→ (opus, pc, poisk, STARYJ): копия шаблона; STARYJ — прежний комплект байтами."""
    opus = tmp_path / 'opus'
    shutil.copytree(zagotovka, opus, symlinks=True)
    return opus, opus / 'plan-clean.json', _poisk(opus), komplekt(opus)


def _s_novym_vhodom(pc: Path, novyj: bool) -> None:
    if novyj:
        _smenit_plan(pc)                                         # план после подтяжки уже другой: прежний замер — от чужого плана


def _stoit_novyj(opus: Path, STARYJ: dict) -> None:
    """Целиком новый: все пять файлов обновлены, замер свой."""
    N = komplekt(opus)
    assert all(N[p] != STARYJ[p] for p in ('overlay/walls.csv', 'overlay/zamer.json')), 'замер не обновился'
    assert SO.zagruzit(opus).zamer.izmereno


def test_zapis_obnovlyaet_vse_pyat_failov_i_ne_ostavlyaet_musora(rabota):
    """+контроль: без обрыва — новый замер целиком, свой по хешу, прежние файлы — с `.do-poiska`, рядом с `opus` ничего лишнего."""
    opus, pc, poisk, STARYJ = rabota
    _s_novym_vhodom(pc, True)
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    _stoit_novyj(opus, STARYJ)
    assert musor(opus) == []
    Z = SO.zagruzit(opus).zamer
    assert Z.osnovanie == 'hesh' and (opus / 'overlay' / 'walls.do-poiska.csv').is_file()


def test_tochki_obryva_pokryvayut_kazhdoe_deistvie(rabota, monkeypatch):
    """Каждое действие установки — точка обрыва: если появится новое действие без точки, этот список разойдётся с кодом."""
    opus, pc, poisk, _ = rabota
    seen = []
    monkeypatch.setattr(TP, '_kontrol_hook', seen.append)
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    assert seen == TOCHKI


@pytest.mark.parametrize('tochka,novyj_vhod', _sluchai(TOCHKI))
def test_isklyuchenie_posle_kazhdogo_dejstviya_ili_prezhnij_celikom_ili_novyj_celikom(rabota, monkeypatch, tochka, novyj_vhod):
    opus, pc, poisk, STARYJ = rabota
    _s_novym_vhodom(pc, novyj_vhod)

    def hook(shag):
        if shag == tochka:
            raise OSError(5, f'обрыв после {shag}')
    monkeypatch.setattr(TP, '_kontrol_hook', hook)
    why = TE.nalozhenie_poisk(Ctx, pc, poisk)
    K = komplekt(opus)
    if tochka == PO_OBMENA:                                      # обмен уже был: замер новый целиком, поздний сбой его не отменяет и не помечает устаревшим
        assert why is None
        assert (K['overlay/walls.csv'] != STARYJ['overlay/walls.csv'] or not novyj_vhod) and json.loads(K['overlay/zamer.json'])['ustarel'] is False
        assert SO.zagruzit(opus).zamer.izmereno
    else:                                                        # до обмена: ни один из пяти файлов не тронут; `zamer.json` — не новый (допустима лишь метка «устарел» от писателя)
        assert why and 'обрыв' in why
        assert {p: b for p, b in K.items() if p != 'overlay/zamer.json'} == {p: b for p, b in STARYJ.items() if p != 'overlay/zamer.json'}
        z = json.loads(K['overlay/zamer.json'])
        assert K['overlay/zamer.json'] == STARYJ['overlay/zamer.json'] or z['ustarel'] is True
        Z = SO.zagruzit(opus).zamer
        assert not Z.izmereno and Z.prichina and Z.overlay is None and Z.steny is None              # «не измерено», а не «ноль» и не «плохо»
    assert musor(opus) == []
    monkeypatch.setattr(TP, '_kontrol_hook', None)
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None                                              # повторный замер доводит до нового
    if novyj_vhod:
        _stoit_novyj(opus, STARYJ)
    assert SO.zagruzit(opus).zamer.izmereno and musor(opus) == []


KOD_UBIT = ('import os, sys\nsys.path.insert(0, sys.argv[1])\nsys.path.append(sys.argv[2])\nimport json\nfrom pathlib import Path\nimport try_etazhi as TE\n_z = TE._zamer_timeout\nTE._zamer_timeout = lambda: max(_z(), 900.0)\nimport try_polnyj as TP\n'
            'class Ctx:\n    py = sys.executable\n    vdir = Path(sys.argv[3])\n'
            'opus = Path(sys.argv[4])\nposk = {"sheet2": str(opus / "poisk-formy" / "list-poisk.png"), "fit_g2": json.loads((opus / "poisk-formy" / "fit-g2.json").read_text(encoding="utf-8"))}\n'
            'if sys.argv[6] == "bez-obmena":\n    def _net(a, b):\n        raise OSError(38, "нет обмена")\n    TP._obmen = _net\n'
            'TP._kontrol_hook = lambda s: os._exit(9) if s == sys.argv[5] else None\n'
            'TE.nalozhenie_poisk(Ctx, opus / "plan-clean.json", posk)\nsys.exit(0)\n')


def _ubit(opus: Path, tochka: str, rezhim: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-c', KOD_UBIT, str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'floorplan' / 'etazhi'), str(SNAP), str(opus), tochka, rezhim],
                          capture_output=True, text=True)


@pytest.mark.parametrize('tochka,novyj_vhod', _sluchai(TOCHKI))
def test_ubityj_process_posle_kazhdogo_dejstviya_zatem_vosstanovlenie(rabota, tochka, novyj_vhod):
    """Процесс убит (`os._exit`, ни `finally`, ни метки «устарел»): остаётся прежний комплект байт в байт (или новый целиком, если обмен был); загрузчик: вход другой — «не измерено»,
    вход тот же — свой замер; следующий замер убирает брошенную папку и доводит до нового."""
    opus, pc, poisk, STARYJ = rabota
    _s_novym_vhodom(pc, novyj_vhod)
    r = _ubit(opus, tochka, 'obmen')
    assert r.returncode == 9, r.stderr[-400:]
    K = komplekt(opus)
    if tochka == PO_OBMENA:
        assert (K['overlay/walls.csv'] != STARYJ['overlay/walls.csv'] or not novyj_vhod) and SO.zagruzit(opus).zamer.izmereno
    else:
        assert K == STARYJ                                                                          # прежний — целиком, ни одного нового байта
        Z = SO.zagruzit(opus).zamer
        if novyj_vhod:
            assert not Z.izmereno and 'другого плана' in Z.prichina and Z.overlay is None
        else:
            assert Z.izmereno and Z.osnovanie == 'hesh'                                              # вход тот же — замер свой, не отказ
    assert (musor(opus) != []) == (tochka != 'nachalo')                                    # брошенная временная папка — мусор, не комплект (до копирования её ещё нет)
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    assert SO.zagruzit(opus).zamer.izmereno and musor(opus) == []


@pytest.mark.parametrize('tochka,novyj_vhod', _sluchai(TOCHKI + ['mezhdu-pereimenovaniyami']))
def test_ubityj_process_bez_obmena_zapasnoj_put(rabota, tochka, novyj_vhod):
    """Файловая система без обмена: два переименования. Обрыв между ними — единственное окно (на месте `opus` нет; загрузчик — «не измерено», а не сбой); следующий замер сперва возвращает
    прежний комплект целиком, потом ставит новый."""
    opus, pc, poisk, STARYJ = rabota
    _s_novym_vhodom(pc, novyj_vhod)
    r = _ubit(opus, tochka, 'bez-obmena')
    assert r.returncode == 9, r.stderr[-400:]
    if tochka == 'mezhdu-pereimenovaniyami':
        assert not opus.exists() and (opus.parent / (opus.name + TP.PREZHNYJ)).exists()
        S = SO.zagruzit(opus)
        assert not S.zamer.izmereno and S.zamer.prichina and S.plan is None                         # папки нет: «не измерено», не исключение
        TP.ustanovit_v_kopii(opus, lambda st, put: None)                                            # следующая установка (любая, через общий помощник) сперва возвращает прежний комплект целиком
        assert komplekt(opus) == STARYJ and musor(opus) == []
    elif tochka == PO_OBMENA:
        assert komplekt(opus)['overlay/zamer.json'] != STARYJ['overlay/zamer.json'] or not novyj_vhod
        assert SO.zagruzit(opus).zamer.izmereno
    else:
        assert komplekt(opus) == STARYJ
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None                                              # установка с запасным путём доводит до нового
    assert SO.zagruzit(opus).zamer.izmereno and musor(opus) == []


def test_minus_oborvannyj_perenos_posredine_ne_ostavlyaet_smesi(rabota, monkeypatch):
    """−контроль к серии `os.replace` (прежний писатель): сбой на втором из трёх переносимых файлов. Раньше `overlay.png` уже был новым, а `walls.csv` — прежним (смесь кадра и стен);
    теперь `opus` не тронут вовсе. Красный на коде до правки (там кадр уже заменён)."""
    opus, pc, poisk, STARYJ = rabota
    _smenit_plan(pc)
    n = {'k': 0}
    nast = shutil.copyfile

    def kopiya(src, dst, *a, **k):
        if str(dst).endswith('.tmp') and Path(dst).parent.name == 'overlay':
            n['k'] += 1
            if n['k'] == 2:
                raise OSError(28, 'нет места')
        return nast(src, dst, *a, **k)
    monkeypatch.setattr(shutil, 'copyfile', kopiya)
    why = TE.nalozhenie_poisk(Ctx, pc, poisk)
    assert why and 'нет места' in why
    K = komplekt(opus)
    assert K['overlay/overlay.png'] == STARYJ['overlay/overlay.png'] and K['overlay/ink.json'] == STARYJ['overlay/ink.json'] and K['overlay/walls.csv'] == STARYJ['overlay/walls.csv']
    assert K['overlay.json'] == STARYJ['overlay.json']
    assert not SO.zagruzit(opus).zamer.izmereno


def test_posle_obmena_u_chitatelya_ne_bylo_smesi_v_okne(rabota, monkeypatch):
    """Читатель (загрузчик) на КАЖДОМ шаге установки видит либо прежний замер целиком (свой или «не измерено» по плану), либо новый — но не «смешан»: проверка идёт изнутри хука на каждой точке."""
    opus, pc, poisk, STARYJ = rabota
    _smenit_plan(pc)
    seen = []

    def hook(shag):
        K = komplekt(opus)                                                                          # `opus` читается как читатель — пока идёт установка в копии
        seen.append((shag, K == STARYJ, SO.zagruzit(opus).zamer.prichina))
    monkeypatch.setattr(TP, '_kontrol_hook', hook)
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    assert [s for s, _, _ in seen] == TOCHKI                                                         # без этого проверка пуста (код без точек её «проходил»)
    for shag, staryj, prichina in seen:
        if shag != PO_OBMENA:
            assert staryj, shag
            assert prichina and 'смешан' not in prichina, (shag, prichina)


# --- T-20261206-21 Б-2: общий установщик (замок), два процесса на один opus, печать по фактическим входам ----------------------------------------------------------------------
KOD_DOLGIJ = ('import sys, time\nsys.path.insert(0, sys.argv[1])\nsys.path.append(sys.argv[2])\nimport json\nfrom pathlib import Path\nimport try_etazhi as TE\n_z = TE._zamer_timeout\nTE._zamer_timeout = lambda: max(_z(), 900.0)\nimport try_polnyj as TP\n'
              'class Ctx:\n    py = sys.executable\n    vdir = Path(sys.argv[3])\n'
              'opus = Path(sys.argv[4])\nposk = {"sheet2": str(opus / "poisk-formy" / "list-poisk.png"), "fit_g2": json.loads((opus / "poisk-formy" / "fit-g2.json").read_text(encoding="utf-8"))}\n'
              'def hook(s):\n    if s == "zamer-shapka":\n        Path(sys.argv[5]).write_text("v kopii")\n        t = time.time()\n'
              '        while not Path(sys.argv[5] + ".go").exists() and time.time() - t < 600:\n            time.sleep(0.05)\n'
              'TP._kontrol_hook = hook\n'
              'sys.exit(0 if TE.nalozhenie_poisk(Ctx, opus / "plan-clean.json", posk) is None else 7)\n')


def _zhdat(flag: Path, p: subprocess.Popen, s: float = 600.0) -> None:
    """Ждём событие «первый стоит посреди копии»; срок — только страховка от зависания, умерший процесс виден сразу."""
    import time
    t0 = time.time()
    while not flag.exists():
        assert p.poll() is None, p.communicate()
        assert time.time() - t0 < s, 'первый процесс не дошёл до середины установки'
        time.sleep(0.05)


def _zamok_zanyat(monkeypatch, opus: Path, flag: Path) -> list:
    """Подсматриваем замок `opus` этого процесса: занят (`BlockingIOError`) — значит второй ЖДЁТ первого; тут же пускаем первого дальше (`<flag>.go`).
    → список отказов: пуст — второй прошёл, не ожидая."""
    import fcntl
    zanyat: list = []
    nast = fcntl.flock

    def flock(f, op):
        try:
            return nast(f, op)
        except BlockingIOError:
            if str(getattr(f, 'name', '')).endswith(f'{opus.name}.lock'):
                zanyat.append(op)
                Path(f'{flag}.go').write_text('')
            raise
    monkeypatch.setattr(fcntl, 'flock', flock)
    return zanyat


def _dolgij(opus: Path, flag: Path):
    return subprocess.Popen([sys.executable, '-c', KOD_DOLGIJ, str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'floorplan' / 'etazhi'), str(SNAP), str(opus), str(flag)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_dva_processa_zamer_i_vtoraya_ustanovka_na_odin_opus_ne_snosyat_chuzhuyu_kopiyu(rabota, tmp_path, monkeypatch):
    """Первый процесс — замер — стоит посреди наполнения своей копии (копия `<opus>.ustanovka-<pid>` на диске). Второй установщик (любая запись итога: `install()` идёт тем же помощником) приходит на ТОТ ЖЕ opus:
    под замком он ждёт, а не сносит чужую копию «как брошенную»; потом ставит своё поверх нового. Раньше (подбор остатков без замка) копия живого замера исчезала, и его обмен падал / ставил пустое."""
    opus, pc, poisk, STARYJ = rabota
    _smenit_plan(pc)
    flag = tmp_path / 'flag-dir' / 'flag'
    flag.parent.mkdir()
    zanyat = _zamok_zanyat(monkeypatch, opus, flag)
    p = _dolgij(opus, flag)
    try:
        _zhdat(flag, p)
        assert [n for n in musor(opus) if '.ustanovka-' in n], 'копия первого процесса должна лежать на диске'
        TP.ustanovit_v_kopii(opus, lambda st, put: (st / 'vtoroj.txt').write_text('второй установщик', encoding='utf-8'))
    finally:
        Path(f'{flag}.go').write_text('')                                                            # замка не ждали — первого всё равно отпускаем
        out, err = p.communicate(timeout=600)
    assert p.returncode == 0, err[-500:]                                                             # первый довёл замер до конца: его копию никто не снёс
    assert zanyat, 'второй не ждал замок'
    assert (opus / 'vtoroj.txt').exists() and SO.zagruzit(opus).zamer.izmereno                       # оба результата на месте: замер первого и запись второго (поверх нового opus)
    assert komplekt(opus)['overlay/walls.csv'] != STARYJ['overlay/walls.csv'] and musor(opus) == []


def test_dva_zamera_odnovremenno_ne_teryayut_zapis(rabota, tmp_path, monkeypatch):
    """Два замера на один opus подряд под замком: второй видит opus после первого (его копия строится из уже НОВОГО opus), итог — один целый замер, мусора нет."""
    opus, pc, poisk, STARYJ = rabota
    _smenit_plan(pc)
    flag = tmp_path / 'flag-dir' / 'flag'
    flag.parent.mkdir()
    zanyat = _zamok_zanyat(monkeypatch, opus, flag)
    p = _dolgij(opus, flag)
    try:
        _zhdat(flag, p)
        assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    finally:
        Path(f'{flag}.go').write_text('')
        out, err = p.communicate(timeout=600)
    assert p.returncode == 0, err[-500:]
    assert zanyat, 'второй замер не ждал замок — одновременности не было'
    Z = SO.zagruzit(opus).zamer
    assert Z.izmereno and Z.osnovanie == 'hesh' and musor(opus) == []
    assert komplekt(opus)['overlay/walls.csv'] != STARYJ['overlay/walls.csv']


def test_pechat_po_fakticheskim_vhodam_podmena_privyazki_posle_zamera_ne_izmereno(rabota):
    """Замер записан и признан своим; потом привязка итога (та, что читает загрузчик) заменена на другую — замер больше не свой: «не измерено» с причиной, числа не отдаются."""
    opus, pc, poisk, STARYJ = rabota
    _smenit_plan(pc)
    assert TE.nalozhenie_poisk(Ctx, pc, poisk) is None
    S = SO.zagruzit(opus)
    assert S.zamer.izmereno and S.fit_put
    fit = json.loads(S.fit_put.read_text(encoding='utf-8'))
    fit['scale_px_per_unit_cm'] = float(fit['scale_px_per_unit_cm']) * 1.07
    S.fit_put.write_text(json.dumps(fit, ensure_ascii=False), encoding='utf-8')
    Z = SO.zagruzit(opus).zamer
    assert not Z.izmereno and Z.prichina and Z.overlay is None and Z.steny is None
