"""Защиты прогона (T-20261212-z11, З11): замок по списку против двойного запуска из разных папок; память — тяжёлый шаг под heavy-slot и в отдельном
процессе, драйвер Salad — лёгкий держатель. Без сети, без Salad, 0 долл.
    pytest tools/scout/konveyer/tests/test_zashchita_progona.py"""
import os
import subprocess
import sys
import time
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_zashchita_progona')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pamyat as PM  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import shag_gen as G  # noqa: E402
from tools.scout.konveyer import storozh_loga as SL  # noqa: E402
from tools.scout.konveyer import zamok as ZT  # noqa: E402

N1 = '112923:10588882839817258221'
N2 = '99272:10883900372479286162'
N3 = '114667:15720171431240619443'


def _cfg(konvejer='shagi', modul='x.put', **sh):
    return {'poryadok': ['put'], 'obyazatelnye': ['put'], 'konvejer': konvejer, 'shagi': {'put': {'modul': modul, 'vhod': [], 'versiya': '1', **sh}}}


def _shag(vnutri=None):
    def put(t, k):
        if vnutri:
            vnutri()
        os.makedirs(t.papka, exist_ok=True)
        return K.Rezultat('proshla')
    return {'put': (put, '1')}


def _k(tmp_path, papka, **kw):
    return K.Kontekst(papka_progona=str(tmp_path / papka), versiya_koda='t', **kw)


# ---------- замок по списку ----------

def test_vtoroj_zapusk_togo_zhe_spiska_iz_drugoj_papki_otkaz(tmp_path):
    bylo = []

    def vtoroj():
        with pytest.raises(ZT.ZanyatoError) as e:
            R.vypolnit([N2, N3], _k(tmp_path, 'b'), _cfg(), _shag(lambda: bylo.append('b')), log=lambda s: None)
        t = str(e.value)
        assert '1 из 2' in t and N2 in t and str(tmp_path / 'a') in t and str(os.getpid()) in t
        bylo.append('otkaz')
    R.vypolnit([N1, N2], _k(tmp_path, 'a'), _cfg(), {'put': (_shag(lambda: bylo or vtoroj())['put'][0], '1')}, log=lambda s: None)
    assert bylo == ['otkaz']


def test_drugoj_konvejer_suho_i_nulevoj_potolok_ne_meshayut(tmp_path):
    with ZT.ZamokTovarov('shagi', [N1], 'x'):
        for papka, cfg, kw in (('k2', _cfg('shagi-k2'), {}), ('suho', _cfg(), {'suho': True}), ('nol', _cfg(), {'potolok': 0}),
                               ('vruchnuyu', _cfg(), {'dop': {'zamok_tovarov': False}})):
            R.vypolnit([N1], _k(tmp_path, papka, **kw), cfg, _shag(), log=lambda s: None)


def test_zamok_snimaetsya_posle_progona_i_posle_otkaza(tmp_path):
    R.vypolnit([N1], _k(tmp_path, 'a'), _cfg(), _shag(), log=lambda s: None)
    with ZT.ZamokTovarov('shagi', [N2], 'x'):
        with pytest.raises(ZT.ZanyatoError):
            ZT.ZamokTovarov('shagi', [N1, N2], 'y').__enter__()
        with ZT.ZamokTovarov('shagi', [N1], 'z'):                 # отказ не оставил за собой замок на N1
            pass
    assert ZT.fd_dlya_drajverov() == ()


def test_kod_vyhoda_3_i_ponyatnaya_stroka(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(R.K, 'ne_s_main', lambda: '')               # тест про замок; запрет «не с main» — test_partii_75.py
    sp = tmp_path / 'spisok.txt'
    sp.write_text(N1 + '\n', encoding='utf-8')
    with ZT.ZamokTovarov('shagi', [N1], '/drugaya/papka'):
        assert R.main(['--spisok', str(sp), '--papka', str(tmp_path / 'p')]) == 3
    assert 'уже считает другой прогон' in capsys.readouterr().err
    assert R.zagruzit_konfig()['konvejer'] == 'shagi'


def test_drajver_derzhit_zamok_posle_smerti_run(tmp_path):
    """run.py убит (earlyoom), драйвер жив — перезапуск отказывает: дескриптор замка унаследован драйвером."""
    z = ZT.ZamokTovarov('shagi', [N1], 'x').__enter__()
    drajver = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE, pass_fds=ZT.fd_dlya_drajverov())
    try:
        z.__exit__(None, None, None)
        with pytest.raises(ZT.ZanyatoError):
            ZT.ZamokTovarov('shagi', [N1], 'y').__enter__()
    finally:
        drajver.stdin.close()
        drajver.wait(timeout=30)
    with ZT.ZamokTovarov('shagi', [N1], 'y'):
        pass


# ---------- память ----------

@pytest.fixture
def pamyat_on(tmp_path, monkeypatch):
    """Настоящий heavy-slot во временной папке: своя очередь, «памяти много», без сторожа диска."""
    mem = tmp_path / 'meminfo'
    mem.write_text('MemTotal: 33554432 kB\nMemAvailable: 31457280 kB\n', encoding='ascii')
    monkeypatch.delenv('KONVEYER_PAMYAT', raising=False)
    for k in ('HEAVY_SLOT_HELD', 'HEAVY_SLOT_NOSLOT'):
        monkeypatch.delenv(k, raising=False)
    for k, v in {'HEAVY_SLOT_DIR': str(tmp_path / 'slot'), 'HEAVY_SLOT_LOG': str(tmp_path / 'slot.log'), 'HEAVY_SLOT_MEMINFO': str(mem),
                 'HEAVY_SLOT_CPU_FACT': '0', 'HEAVY_SLOT_CORES_BUDGET': '16', 'DISK_GUARD': '0', 'TMPDIR': '/tmp'}.items():
        monkeypatch.setenv(k, v)
    return tmp_path


def test_zayavki_po_shagam(monkeypatch):
    monkeypatch.delenv('KONVEYER_PAMYAT', raising=False)
    sh = R.zagruzit_konfig()['shagi']
    assert all(PM.gb_shaga(sh[i]) > 0 for i in ('forma', 'cvet', 'upak', 'list'))
    assert PM.gb_shaga(sh['gen']) == 0 and PM.gb_shaga({**sh['forma'], 'pamyat_gb': 0}) == 0 and PM.gb_shaga({'modul': 'x', 'pamyat_gb': 5}) == 5


def test_tyazhelyj_shag_v_otdelnom_processe_pod_slotom_i_snyatie_ne_ronyaet_progon(pamyat_on, monkeypatch):
    monkeypatch.setenv('PROBA_SNIMAT', '1')
    monkeypatch.setenv('HOME', str(pamyat_on / 'dom'))
    cfg = _cfg(modul='tools.scout.konveyer.tests.shag_pamyat_proba', pamyat_gb=1.5)
    s = R.vypolnit([N1, N2, N3], _k(pamyat_on, 'p'), cfg, log=lambda s: None)['tovary']
    assert 'сигнал SIGKILL' in _zapis(pamyat_on, N1)['prichina'] and s[N1]['itog'] != 'gotovo'
    pidy = []
    for n in (N2, N3):
        assert _zapis(pamyat_on, n)['status'] == 'proshla'
        pid, tmpdir = open(os.path.join(K.papka_tovara(str(pamyat_on / 'p'), n), K.IMYA_FAYLA['rgba']), encoding='utf-8').read().split(' ', 1)
        pidy.append(int(pid))
        assert tmpdir == str(pamyat_on / 'dom' / '.cache' / 'remlab-konveyer' / 'tmp')   # не /tmp из окружения; сама папка теста в CI лежит под /tmp
    assert len(set(pidy)) == 2 and os.getpid() not in pidy                      # по товару — свой процесс
    zhurnal = (pamyat_on / 'slot.log').read_text(encoding='utf-8')
    assert 'konveyer-put' in zhurnal and '1.5' in zhurnal
    assert zhurnal.count('взял') == 1                                           # один слот на шаг, а не на товар
    monkeypatch.delenv('PROBA_SNIMAT')
    R.vypolnit([N1, N2, N3], _k(pamyat_on, 'p'), cfg, log=lambda s: None)       # повтор той же команды досчитывает только снятый
    assert _zapis(pamyat_on, N1)['status'] == 'proshla'


def test_zavisshij_shag_snimaetsya_po_sroku_i_ostalnye_idut(pamyat_on, monkeypatch):
    """Astra, замечание 3: у процесса шага не было срока — зависший держал прогон без конца."""
    monkeypatch.setenv('PROBA_VISNET', '1')
    monkeypatch.setenv('KONVEYER_SROK_SHAGA_S', '40')
    monkeypatch.setenv('PROBA_VNUK', str(pamyat_on / 'vnuk.pid'))
    monkeypatch.setenv('HOME', str(pamyat_on / 'dom'))
    cfg = _cfg(modul='tools.scout.konveyer.tests.shag_pamyat_proba', pamyat_gb=1.5)
    R.vypolnit([N1, N2], _k(pamyat_on, 'p'), cfg, log=lambda s: None)
    assert _zapis(pamyat_on, N1)['prichina'].startswith('сбой шага: не уложился в срок') and _zapis(pamyat_on, N1)['status'] == 'ne_provereno'
    assert _zapis(pamyat_on, N2)['status'] == 'proshla'
    stat = f'/proc/{int((pamyat_on / "vnuk.pid").read_text())}/stat'
    for _ in range(100):                                                   # подпроцесс шага снят вместе с ним (или уже только «зомби»)
        if not os.path.exists(stat) or open(stat).read().rsplit(')', 1)[1].split()[0] == 'Z':
            break
        time.sleep(0.1)
    else:
        raise AssertionError('подпроцесс зависшего шага остался жить')


def test_lyogkij_zamok_drajvera_so_srokom(monkeypatch):
    monkeypatch.setenv('KONVEYER_ZHDAT_SLOTA_S', '90')
    cmd = PM.cherez_slot(['x'], 'konv-salad-t')
    assert cmd[cmd.index('--timeout') + 1] == '90' and cmd[-2:] == ['--', 'x']


def test_formy_k3_na_salad_zhdut_mashinu_so_srokom_i_pri_clore(monkeypatch):
    from tools.scout.konveyer import shag_gen as G
    w = G.ozhidanie_mashiny({'ploshchadka': 'clore'})                      # так зовут формы к3 (Salad) при площадке Clore
    assert w[0] == '--node-wait-min' and float(w[1]) > 0 and w == G.ozhidanie_mashiny({})


def _zapis(tmp, nomer):
    from tools.scout.konveyer import pasport as P
    return P.Pasport.otkryt(K.papka_tovara(str(tmp / 'p'), nomer), nomer, 't').zapis('put')


def test_vsyo_poschitano_slot_ne_berem(pamyat_on):
    cfg = _cfg(modul='tools.scout.konveyer.tests.shag_pamyat_proba', pamyat_gb=1.5)
    R.vypolnit([N2], _k(pamyat_on, 'p'), cfg, log=lambda s: None)
    (pamyat_on / 'slot.log').write_text('', encoding='utf-8')
    R.vypolnit([N2], _k(pamyat_on, 'p'), cfg, log=lambda s: None)
    assert (pamyat_on / 'slot.log').read_text(encoding='utf-8') == ''


def test_drajver_salad_lyogkij_derzhatel_a_gashenie_bez_ocheredi(tmp_path, monkeypatch):
    for k in ('KONVEYER_PAMYAT', 'HEAVY_SLOT_HELD'):                   # набор может идти под heavy-slot (prepush) — это не «run.py под слотом»
        monkeypatch.delenv(k, raising=False)
    vyzovy = []

    def fake(cmd, **kw):
        vyzovy.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(G.subprocess, 'run', fake)
    with ZT.ZamokTovarov('shagi', [N1], 'x'):
        G.zapusk_po_umolchaniyu(['py', 'trial.py', '--apply'], str(tmp_path / 'salad-kv1.log'))
        G.zapusk_po_umolchaniyu(['py', 'trial.py', '--stop-only'], str(tmp_path / 'salad-kv1.log'))
        fd = ZT.fd_dlya_drajverov()
    start, stop = vyzovy[0][0], vyzovy[1][0]
    assert start[0] == PM.HEAVY and os.access(PM.HEAVY, os.X_OK) and start[1] == 'konv-salad-kv1'
    assert start[start.index('--min-gb') + 1] == '0.3' and start[start.index('--prio') + 1] == '2' and start[start.index('--cores') + 1] == '1'
    assert start[start.index('--') + 1:] == ['py', 'trial.py', '--apply'] and stop == ['py', 'trial.py', '--stop-only']
    assert vyzovy[0][1]['pass_fds'] == fd and fd


# ---------- машину Salad ждём вне очереди тяжёлых (директор 14.12) ----------

def _hs():
    if PM.OPS not in sys.path:
        sys.path.append(PM.OPS)
    import heavy_slot as HS  # noqa: PLC0415
    return HS


def test_zanyataya_ochered_drajver_salad_ne_zhdet(pamyat_on, monkeypatch):
    for k, v in {'HEAVY_SLOT_SLOTS': '1', 'HEAVY_SLOT_MAX_SLOTS': '1', 'HEAVY_SLOT_PRIO_SLOTS': '0'}.items():
        monkeypatch.setenv(k, v)
    derzhatel = subprocess.Popen([PM.HEAVY, 'chuzhoj', '--min-gb', '1', '--', sys.executable, '-c', 'import sys; print("vzyal", flush=True); sys.stdin.read()'],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert 'vzyal\n' in iter(derzhatel.stdout.readline, '')
        assert subprocess.run(PM.cherez_slot([sys.executable, '-c', 'pass'], 'konv-salad-t'), timeout=60).returncode == 0
    finally:
        derzhatel.stdin.close()
        derzhatel.wait(timeout=30)
    assert 'ЛЁГКИЙ' in (pamyat_on / 'slot.log').read_text(encoding='utf-8')


def test_dolgij_lyogkij_derzhatel_ne_nazvan_slotom(pamyat_on, monkeypatch):
    """14.12: «держит слот дольше 45 мин» про лёгкий замок драйвера Salad читалось как «очередь стоит из-за него»."""
    monkeypatch.setenv('HEAVY_SLOT_LONG_S', '0.1')
    monkeypatch.setenv('HEAVY_SLOT_SAMPLE', '0.05')
    with _hs().heavy_slot('konv-salad-t', min_gb=0.3, cores=1, prio=2, say=lambda s: None):
        time.sleep(0.6)
    assert 'держит лёгкий замок (очередь не держит) дольше' in (pamyat_on / 'slot.log').read_text(encoding='utf-8')


def test_pod_chuzhim_slotom_drajver_ne_zapuskaetsya(pamyat_on, monkeypatch):
    """run.py под `heavy-slot` ждал бы машину, держа очередь: драйвер не пускаем, товар «ждёт ресурса»; гашение проходит всегда."""
    vyzovy = []
    monkeypatch.setattr(G.subprocess, 'run', lambda cmd, **kw: (vyzovy.append(cmd), subprocess.CompletedProcess(cmd, 0))[1])
    monkeypatch.setattr(PM, 'OTKAZY', [])
    log, HS = str(pamyat_on / 'salad-kv1.log'), _hs()
    with HS.heavy_slot('k3', min_gb=1.5, say=lambda s: None):
        assert HS.slot_predka() == 'k3'
        assert G.zapusk_po_umolchaniyu(['py', 'trial.py', '--skus', N1, '--apply'], log) == PM.RC_ZHDET and vyzovy == []
        G.zapusk_po_umolchaniyu(['py', 'trial.py', '--stop-only'], log)
        assert len(vyzovy) == 1
    tovar = types.SimpleNamespace(nomer=N1, papka='')
    rez = PM.po_resursu({N1: K.ne_provereno('форма не получена')}, [tovar], 0)[N1]
    assert PM.zhdet_li(rez.prichina) and '«k3»' in rez.prichina
    assert 'ждёт ресурса' in open(log, encoding='utf-8').read()
    assert HS.slot_predka() == ''
    with HS.heavy_slot('lyogkij', min_gb=0.3, cores=1, prio=2, say=lambda s: None):      # лёгкий держатель очередь не держит
        assert HS.slot_predka() == ''


def test_mashinu_ne_vydali_za_srok_zhdet_resursa():
    tovar = types.SimpleNamespace(nomer=N1, papka='')

    def itog(stopped_by, hvost='', **chisla):
        pr = G._prichina([{'stopped_by': stopped_by, 'jobs': []}], [], 1, '/net/takogo/loga', N1) + hvost
        return PM.po_resursu({N1: K.ne_provereno(pr, chisla=chisla)}, [tovar], len(PM.OTKAZY))[N1].prichina
    assert PM.zhdet_li(itog('no_machine')) and 'гашение' not in itog('no_machine')
    assert '❗ гашение группы не подтверждено' in itog('no_machine', '; ❗ гашение группы не подтверждено', ne_pogashena=True).split('(было:')[0]
    assert not PM.zhdet_li(itog('job_stuck'))


# ---------- З10: предохранитель «< 90 % картинок» ----------

SPISOK = [f'112923:1058888283981725{i:04d}' for i in range(10)]


def _s_kartinkami(skolko, bylo, **gen):
    def put(t, k):
        if SPISOK.index(t.nomer) >= skolko:
            return K.ne_provereno('нет фото')
        p = t.novyj_put('rgba')
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write('x')
        return K.Rezultat('proshla', vyhod={'rgba': p})

    def paket(tovary, k):
        bylo.append(len(tovary))
        return {t.nomer: K.Rezultat('proshla') for t in tovary}
    cfg = {'poryadok': ['put', 'gen'], 'obyazatelnye': ['put', 'gen'], 'shagi': {
        'put': {'modul': 'x.put', 'vhod': [], 'versiya': '1'},
        'gen': {'modul': 'x.gen', 'vhod': ['rgba'], 'versiya': '1', 'mashina': True, 'ocenka_dollary': 0.01, **gen}}}
    return cfg, {'put': (put, '1'), 'gen': (lambda t, k: K.Rezultat('proshla'), '1', None, paket)}


def test_menshe_90_procentov_kartinok_platnyj_shag_ne_idyot(tmp_path):
    bylo, log = [], []
    cfg, pm = _s_kartinkami(8, bylo)
    R.vypolnit(SPISOK, _k(tmp_path, 'p', potolok=5), cfg, pm, log=log.append)
    assert bylo == [] and any('8 из 10 товаров (80 %)' in s for s in log)
    R.vypolnit(SPISOK, _k(tmp_path, 'p', potolok=5, dop={'porog_kartinok': 0}), cfg, pm, log=log.append)     # осознанно: досчитывает
    assert bylo == [8]


def test_90_procentov_i_malyj_doschyot_idut(tmp_path):
    bylo = []
    cfg, pm = _s_kartinkami(9, bylo)
    R.vypolnit(SPISOK, _k(tmp_path, 'p', potolok=5), cfg, pm, log=lambda s: None)
    assert bylo == [9]
    cfg, pm = _s_kartinkami(1, bylo)
    R.vypolnit(SPISOK[:2], _k(tmp_path, 'malo', potolok=5), cfg, pm, log=lambda s: None)
    assert bylo == [9, 1]


def test_suho_tozhe_govorit_o_predohranitele(tmp_path):
    log = []
    cfg, pm = _s_kartinkami(5, [])
    R.vypolnit(SPISOK, _k(tmp_path, 'p', suho=True), cfg, pm, log=log.append)
    assert any('предохранитель' in s and '5 из 10' in s for s in log)


# ---------- З10: сторож «лог молчит» ----------

def test_storozh_loga_molchit_i_ozhil(tmp_path):
    log, t, skazano = tmp_path / 'salad-x.log', [0.0], []
    log.write_text('старт\n', encoding='utf-8')
    s = SL.StorozhLoga(str(log), say=skazano.append, clock=lambda: t[0])
    t[0] = 599
    assert not s.proverit()
    t[0] = 600
    assert s.proverit() and 'молчит 10 мин' in skazano[0] and '--stop-only' in skazano[0]
    t[0] = 700
    assert not s.proverit()                                     # повтор — не чаще чем раз в порог
    t[0] = 1200
    assert s.proverit() and 'молчит 20 мин' in skazano[-1]
    log.write_text('старт\nещё строка\n', encoding='utf-8')
    t[0] = 1230
    assert not s.proverit() and 'снова пишет' in skazano[-1]
    assert 'молчит 20 мин' in (tmp_path / 'salad-x.log.molchit').read_text(encoding='utf-8')
    with s:
        pass
    assert not s.potok.is_alive()
