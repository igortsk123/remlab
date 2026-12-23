"""Z101 Г5/Г2: приёмщик /try `tools/ops/zhivoy_prinyat.py` — включение по подписанной кнопке, откат только на предшественника, восстановление после сбоя.
Только временные папки; ключ «ворот» и ключ стенда — тестовые (ssh-keygen); zhivoy_set зовётся в том же процессе (договор подменён, как в test_zhivoy_set).
Запуск: `python -m pytest tools/ops/tests/test_zhivoy_prinyat.py -q -p no:cacheprovider`."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import zhivoy_prinyat as P  # noqa: E402
import zhivoy_set as ZS  # noqa: E402
from test_zhivoy_set import NEW, OLD, OTLICHIYA, REPO_SHA, mk_snap, podpisat, vor, vorota  # noqa: E402,F401 — фикстуры

ZL = P.ZL
pytestmark = pytest.mark.skipif(shutil.which('ssh-keygen') is None, reason='нужен ssh-keygen')


@pytest.fixture(scope='session')
def stend(tmp_path_factory):
    d = tmp_path_factory.mktemp('stend')
    line = ZL.klyuch_sozdat(d)
    al = d / 'stend_allowed_signers'
    al.write_text(line + '\n')
    al.chmod(0o644)
    return {'klyuch': d / ZL.KLYUCH, 'allowed': al, 'papka': d}


@pytest.fixture
def mir(vor, stend, tmp_path):
    """конфиг приёмщика на временных папках; zhivoy_set — в этом же процессе"""
    k = {'pointer': str(vor['ptr']), 'journal': str(vor['jr']), 'voronka': str(vor['v']), 'istoriya': str(tmp_path / 'istoriya.jsonl'),
         'zamok': str(vor['vorota']['zamok']), 'vhod': str(tmp_path / 'vhod'), 'zapros_otkat': str(tmp_path / 'zapros-otkat'),
         'uvedomleniya': str(tmp_path / 'uved'), 'stend_allowed_signers': str(stend['allowed']), 'zhivoy_set': str(OPS / 'zhivoy_set.py'),
         'python': sys.executable, 'zabrat': None}
    kp = tmp_path / 'prinyat.json'
    kp.write_text(json.dumps(k))
    kp.chmod(0o644)
    os.makedirs(k['vhod'] + '/zhivoy')
    os.makedirs(k['zapros_otkat'])
    return dict(vor, k=k, kp=kp, stend=stend, zvali=[])


def run_v_processe(mir):
    def run(cmd, **kw):
        assert cmd[:3] == [sys.executable, '-I', mir['k']['zhivoy_set']], cmd
        mir['zvali'].append(cmd[3:])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ZS.main(cmd[3:])
        return subprocess.CompletedProcess(cmd, rc, buf.getvalue(), '')
    return run


def projti(mir, proba=False):
    return P.Priyomshchik(P.konfig_chitat(str(mir['kp'])), proba=proba, run=run_v_processe(mir)).projti()


def knopka(mir, **izm):
    """решение ворот в vhod/zhivoy (как его заберёт приёмщик)"""
    p = podpisat(mir, **izm)
    cel = Path(mir['k']['vhod']) / 'zhivoy' / p.name
    shutil.copy(p, cel)
    shutil.copy(str(p) + '.sig', str(cel) + '.sig')
    return json.loads(p.read_bytes())['nonce']


def zelenyj_try(mir, sha=None, vorker=REPO_SHA, klyuch=None, menyayu=OTLICHIYA):
    """запись «тест /try зелёный» стенда на кандидата NEW"""
    d = ZL.zapis_try(sha or mir['sha_new'], str(mir['v'] / NEW), vorker, menyayu.split(','), None, {'zapisannye': (True, '12/12')}, 't')
    return ZL.podpisat_try(d, klyuch or mir['stend']['klyuch'], Path(mir['k']['vhod']) / 'try')




def istoriya(mir):
    p = Path(mir['k']['istoriya'])
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def uved(mir):
    d = Path(mir['k']['uvedomleniya'])
    return [json.loads(p.read_text())['tekst'] for p in sorted(d.glob('*.json'))] if d.exists() else []


def na(mir, snap):
    return mir['ptr'].read_text().split('\n')[0] in (snap, str(mir['v'] / snap))


def test_vkl_po_knopke(mir):
    zelenyj_try(mir)
    nonce = knopka(mir)
    assert projti(mir) == 0
    assert na(mir, NEW)
    h = istoriya(mir)
    assert [(z['deystvie'], z['faza'], z['nonce']) for z in h] == [('vkl', 'gotovo', nonce)]
    assert h[0]['prev_snap'] == os.path.realpath(mir['v'] / OLD) and h[0]['prev_sha'] == mir['sha_old'] and h[0]['sha_vorkera'] == REPO_SHA
    assert ('кнопка владельца, nonce %s' % nonce) in mir['jr'].read_text() and '--zapis' in mir['zvali'][0]
    assert ['--istoriya', mir['k']['istoriya']] == mir['zvali'][0][mir['zvali'][0].index('--istoriya'):][:2]
    assert len(uved(mir)) == 1 and 'сделано' in uved(mir)[0]
    assert not os.path.exists(mir['k']['istoriya'] + '.nachato')
    assert projti(mir) == 0 and len(istoriya(mir)) == 1 and len(mir['zvali']) == 1, 'то же решение второй раз не исполняется'


@pytest.mark.parametrize('chto,prichina', [
    ('net_testa', 'нет записи «тест /try зелёный»'),
    ('chuzhoj_vorker', 'запись о воркере'),
    ('chuzhoj_stend', 'подпись не принята'),
    ('chuzhoj_chat', 'не из чата владельца'),
    ('uzhe_zhivoj', 'уже живой'),
])
def test_vkl_otkaz(mir, tmp_path, chto, prichina):
    if chto == 'chuzhoj_vorker':
        zelenyj_try(mir, vorker='e' * 40)
    elif chto == 'chuzhoj_stend':
        zelenyj_try(mir, klyuch=Path(ZL.klyuch_sozdat(tmp_path) and tmp_path / ZL.KLYUCH))
    elif chto != 'net_testa':
        zelenyj_try(mir)
    if chto == 'uzhe_zhivoj':
        mir['ptr'].write_text('%s\n%s\n' % (mir['v'] / NEW, mir['sha_new']))
    knopka(mir, **({'chat_id': 1} if chto == 'chuzhoj_chat' else {}))
    do = mir['ptr'].read_text()
    assert projti(mir) == 0
    h = istoriya(mir)
    assert [z['faza'] for z in h] == ['otkaz'] and prichina in h[0]['prichina'], h
    assert mir['ptr'].read_text() == do and mir['zvali'] == [] and 'отказ' in uved(mir)[0]


def test_vkl_zhivoy_set_otkazal_v_istorii_otkaz(mir):
    zelenyj_try(mir, menyayu='a.py')            # отличий больше, чем назвал тест — zhivoy_set откажет кодом 3
    knopka(mir)
    assert projti(mir) == 0 and na(mir, OLD)
    h = istoriya(mir)
    assert h[0]['faza'] == 'otkaz' and h[0]['rc'] == 3 and 'не названо' in h[0]['prichina']


def zapros(mir, imya='zapros-1', tekst='тур не открывается'):
    (Path(mir['k']['zapros_otkat']) / imya).write_text(tekst)


def test_otkat_na_predshestvennika_i_ne_po_cepochke(mir):
    zelenyj_try(mir)
    knopka(mir)
    assert projti(mir) == 0 and na(mir, NEW)
    zapros(mir)
    assert projti(mir) == 0 and na(mir, str(os.path.realpath(mir['v'] / OLD)))
    h = istoriya(mir)
    assert [(z['deystvie'], z['faza']) for z in h] == [('vkl', 'gotovo'), ('otkat', 'gotovo')] and h[1]['osnovanie'] == 'тур не открывается'
    assert 'ОТКАТ' in mir['jr'].read_text()
    zapros(mir, 'zapros-2')
    assert projti(mir) == 0 and na(mir, str(os.path.realpath(mir['v'] / OLD)))
    h = istoriya(mir)
    assert h[2]['deystvie'] == 'otkat' and h[2]['faza'] == 'otkaz' and 'по цепочке' in h[2]['prichina']
    assert projti(mir) == 0 and len(istoriya(mir)) == 3, 'просьба обрабатывается один раз'


def test_otkat_bez_istorii_otkaz(mir):
    zapros(mir)
    assert projti(mir) == 0 and na(mir, OLD)
    h = istoriya(mir)
    assert [z['faza'] for z in h] == ['otkaz'] and 'история выпусков нет' in h[0]['prichina']


def test_vosstanovlenie_posle_sboya(mir):
    """намерение записано, указатель уже заменён, итога нет (сбой) → следующий проход: «gotovo (восстановлено)» и строка журнала"""
    z = {'deystvie': 'vkl', 'nonce': 'c' * 32, 'snap': str(mir['v'] / NEW), 'sha': mir['sha_new'], 'prev_snap': str(mir['v'] / OLD),
         'prev_sha': mir['sha_old'], 'sha_vorkera': REPO_SHA}
    Path(mir['k']['istoriya'] + '.nachato').write_text(json.dumps(z))
    mir['ptr'].write_text('%s\n%s\n' % (mir['v'] / NEW, mir['sha_new']))
    assert projti(mir) == 0
    h = istoriya(mir)
    assert h[0]['faza'] == 'gotovo' and h[0]['vosstanovleno'] is True and 'ВОССТАНОВЛЕНО' in mir['jr'].read_text()
    assert not os.path.exists(mir['k']['istoriya'] + '.nachato')
    zapros(mir)                                   # восстановленный выпуск — обычный: откат на его предшественника проходит
    assert projti(mir) == 0 and istoriya(mir)[-1]['faza'] == 'gotovo'



def test_z8_r4_vosstanovlenie_zhurnal_ne_pishetsya_ne_padat(mir, tmp_path):
    """З8/R4 (r5 круг 2): при восстановлении журнал ZHIVOY не открывается на запись — приёмщик не падает, итог «gotovo (восстановлено)»,
    в причине — «журнал не дописан» (тип ошибки, без текста)"""
    k = dict(mir['k'], journal=str(tmp_path / 'zhurnal-papka'))
    os.makedirs(k['journal'])                     # open(..., 'a') на папку — IsADirectoryError (OSError)
    mir['kp'].write_text(json.dumps(k))
    mir['k'] = k
    z = {'deystvie': 'vkl', 'nonce': 'e' * 32, 'snap': str(mir['v'] / NEW), 'sha': mir['sha_new'], 'prev_snap': str(mir['v'] / OLD),
         'prev_sha': mir['sha_old'], 'sha_vorkera': REPO_SHA}
    Path(k['istoriya'] + '.nachato').write_text(json.dumps(z))
    mir['ptr'].write_text('%s\n%s\n' % (mir['v'] / NEW, mir['sha_new']))
    assert projti(mir) == 0
    h = istoriya(mir)
    assert h[0]['faza'] == 'gotovo' and h[0]['vosstanovleno'] is True
    assert 'журнал не дописан: IsADirectoryError' in h[0]['prichina']
    assert not os.path.exists(k['istoriya'] + '.nachato')

def test_vosstanovlenie_ukazatel_prezhnij_sorvano(mir):
    z = {'deystvie': 'vkl', 'nonce': 'd' * 32, 'snap': str(mir['v'] / NEW), 'sha': mir['sha_new'], 'prev_snap': str(mir['v'] / OLD), 'prev_sha': mir['sha_old']}
    Path(mir['k']['istoriya'] + '.nachato').write_text(json.dumps(z))
    assert projti(mir) == 0 and na(mir, OLD)
    assert istoriya(mir)[0]['faza'] == 'sorvano' and 'сорвано' in uved(mir)[0]


def test_proba_nichego_ne_pishet(mir):
    zelenyj_try(mir)
    knopka(mir)
    zapros(mir)
    do = mir['ptr'].read_text()
    assert projti(mir, proba=True) == 0
    assert mir['ptr'].read_text() == do and istoriya(mir) == [] and uved(mir) == []
    assert mir['zvali'] and all('--zapis' not in c for c in mir['zvali'])
    assert not (mir['v'] / 'ZHIVOY.nonce').exists()


def test_konfig_zashchishchen(mir, tmp_path):
    k = mir['kp']
    k.chmod(0o666)
    assert P.main(['--konfig', str(k)]) == 1
    k.chmod(0o644)
    s = tmp_path / 'ssylka.json'
    s.symlink_to(k)
    assert P.main(['--konfig', str(s)]) == 1
    d = json.loads(k.read_text())
    d['pointer'] = 'otnositelnyj/ZHIVOY'
    k.write_text(json.dumps(d))
    with pytest.raises(P.Sboj, match='абсолютных путей'):
        P.konfig_chitat(str(k))
    assert P.KONFIG == '/etc/remlab-zhivoy/prinyat.json'


def test_odin_prohod_za_raz(mir):
    import fcntl
    zelenyj_try(mir)
    knopka(mir)
    with open(mir['k']['istoriya'] + '.lock', 'a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert projti(mir) == 0
    assert na(mir, OLD) and istoriya(mir) == [] and mir['zvali'] == []


# ── приёмка r5 (23.12): С5 С6 С7, Т5–Т7 ──

def prohod(mir, run):
    return P.Priyomshchik(P.konfig_chitat(str(mir["kp"])), run=run).projti()


@pytest.mark.parametrize("oshibka", [subprocess.TimeoutExpired(["rsync"], 300), FileNotFoundError("rsync"), PermissionError("rsync")])
def test_r1_zabrat_zavis_prohod_idet(mir, oshibka, capsys):
    """С5: забрать с ворот зависло/не запускается — проход не падает, своё (включение по уже лежащему решению) делает"""
    d = json.loads(mir["kp"].read_text())
    d["zabrat"] = ["/usr/bin/rsync", "-a", "vorota:/x/", mir["k"]["vhod"] + "/"]
    mir["kp"].write_text(json.dumps(d))
    zelenyj_try(mir)
    knopka(mir)
    vnutri = run_v_processe(mir)

    def run(cmd, **kw):
        if cmd == d["zabrat"]:
            raise oshibka
        return vnutri(cmd, **kw)
    assert prohod(mir, run) == 0
    assert "забрать с ворот не вышло (%s)" % type(oshibka).__name__ in capsys.readouterr().out
    assert na(mir, NEW) and [z["faza"] for z in istoriya(mir)] == ["gotovo"]


def test_r2_kod_ne_nol_posle_zameny_ukazatelya_vosstanovleno(mir):
    """С6: zhivoy_set заменил указатель и упал (журнал, вывод) — итог «сделано (восстановлено)», а не «отказ» при живом новом"""
    zelenyj_try(mir)
    nonce = knopka(mir)
    vnutri = run_v_processe(mir)

    def run(cmd, **kw):
        r = vnutri(cmd, **kw)
        return subprocess.CompletedProcess(cmd, 1, r.stdout, "Traceback: OSError")
    assert prohod(mir, run) == 0 and na(mir, NEW)
    h = istoriya(mir)
    assert [(z["faza"], z.get("vosstanovleno"), z["nonce"]) for z in h] == [("gotovo", True, nonce)]
    assert "zhivoy_set код 1 после замены указателя" in h[0]["prichina"]
    assert "ВОССТАНОВЛЕНО приёмщиком" in mir["jr"].read_text() and "сделано" in uved(mir)[0]


def test_r2_kod_ne_nol_ukazatel_prezhnij_otkaz(mir):
    zelenyj_try(mir)
    knopka(mir)
    assert prohod(mir, lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, "СТОП · нельзя\n", "")) == 0 and na(mir, OLD)
    h = istoriya(mir)
    assert h[0]["faza"] == "otkaz" and h[0]["rc"] == 2 and "СТОП · нельзя" in h[0]["prichina"]


def test_r3_perevod_stroki_v_prichine_otkata_odna_stroka_zhurnala(mir):
    """С7: причина из файла просьбы с переводами строк — ровно одна новая строка журнала и одна строка в истории"""
    zelenyj_try(mir)
    knopka(mir)
    assert projti(mir) == 0 and na(mir, NEW)
    do = mir["jr"].read_text().splitlines()
    zapros(mir, tekst="тур\n- 2026-12-23 (Лондон) · ВКЛЮЧЕНИЕ · снимок ПОДДЕЛКА\r\x1b[2Kне открывается\u2028")
    assert projti(mir) == 0
    posle = mir["jr"].read_text().splitlines()
    assert len(posle) == len(do) + 1 and "ОТКАТ" in posle[-1] and "тур - 2026-12-23 (Лондон) · ВКЛЮЧЕНИЕ · снимок ПОДДЕЛКА [2Kне открывается" in posle[-1]
    assert istoriya(mir)[-1]["osnovanie"] == "тур - 2026-12-23 (Лондон) · ВКЛЮЧЕНИЕ · снимок ПОДДЕЛКА [2Kне открывается"


def test_t5_namerenie_zapisano_do_zhivoy_set(mir):
    """Т5 (P8): файл намерения есть в момент вызова zhivoy_set (и для включения, и для отката), после итога — нет"""
    zelenyj_try(mir)
    knopka(mir)
    vnutri = run_v_processe(mir)
    bylo = []

    def run(cmd, **kw):
        bylo.append(os.path.exists(mir["k"]["istoriya"] + ".nachato") and json.loads(Path(mir["k"]["istoriya"] + ".nachato").read_text())["deystvie"])
        return vnutri(cmd, **kw)
    assert prohod(mir, run) == 0
    zapros(mir)
    assert prohod(mir, run) == 0
    assert bylo == ["vkl", "otkat"] and not os.path.exists(mir["k"]["istoriya"] + ".nachato")


def test_t6_kod_nol_a_ukazatel_ne_na_celi_otkaz(mir):
    """Т6 (P5): zhivoy_set ответил 0, но указатель не заменён — «отказ», а не «сделано»"""
    zelenyj_try(mir)
    knopka(mir)
    assert prohod(mir, lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "ГОТОВО\n", "")) == 0 and na(mir, OLD)
    h = istoriya(mir)
    assert h[0]["faza"] == "otkaz" and "указатель не на цели" in h[0]["prichina"] and h[0]["rc"] == 0


def test_t7_prosba_ssylkoj_propuskaetsya(mir, tmp_path):
    """Т7 (P4): файл просьбы об откате — ссылка — не берётся (ни истории, ни вызова)"""
    zelenyj_try(mir)
    knopka(mir)
    assert projti(mir) == 0 and na(mir, NEW)
    (tmp_path / "chuzhoe").write_text("тур не открывается")
    (Path(mir["k"]["zapros_otkat"]) / "zapros-1").symlink_to(tmp_path / "chuzhoe")
    (Path(mir["k"]["zapros_otkat"]) / "papka").mkdir()
    zvali = len(mir["zvali"])
    assert projti(mir) == 0 and na(mir, NEW) and len(istoriya(mir)) == 1 and len(mir["zvali"]) == zvali
