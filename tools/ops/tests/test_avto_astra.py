"""Z3963 (r14, напр. 1): авто-Астра по порогам — пороги на подмене данных, «не чаще 3 ч», молчание ниже порога, сбой источника = «нет данных»,
--suho без вызова Астры, задачи из ответа ≤ zadach_max, сбор на router только чтением. Часы — фиксированные, пояс — явный (Europe/London);
сеть, git, gh, Telegram и Астра — подмены; живое ~/.local не трогается."""
import json
import os
import sqlite3
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import avto_astra as A  # noqa: E402
import vladelcu as VL  # noqa: E402

L = ZoneInfo('Europe/London')
H = 3600
POROGI = A.prochitat_porogi(os.path.join(os.path.dirname(A.__file__), 'astra_porogi.json'))


def ts(chas, minuta=5, den=1):
    return int(datetime(2027, 1, den, chas, minuta, tzinfo=L).timestamp())


DO = ts(13)                                             # 13:05 — не час сверки, не тихий
SHA = ['a1b2c3d4e5', 'b2c3d4e5f6', 'c3d4e5f6a7', 'd4e5f6a7b8']
POLN = {s: (s * 4)[:40] for s in SHA}
GOLOVA = 'f' * 40


def dannye(do=DO, **kw):
    s = dict(do=do, krugi=[[do - i * 300, 8, 2] for i in range(12)],                     # 12 кругов за час, простой 20 %
             prinyato=[[f'Z{900 + i}', do - 2 * H - 600 + i * 60, f'сдано, коммит {s} · проверки cpu1'] for i, s in enumerate(SHA)],
             zhdut=[[f'Z{800 + i}', 'жду: cpu1'] for i in range(3)], otkaty=[], slova=[[do - 600, 'Как щас все идет']], chat=-1005835219050, oshibki=[])
    s.update(kw)
    return s


def progony_zel(do=DO):
    return [dict(sha=GOLOVA, status='completed', vyvod='success', konec=do - H)]


class Okr:
    def __init__(self, progony, v_golove=None):
        self.p, self.v = progony, set(POLN.values()) if v_golove is None else v_golove
        self.vyzovy = 0

    def progony(self):
        return self.p

    def polnye(self, shas):
        return {s: POLN[s] for s in shas if s in POLN}

    def predki(self, golova):
        self.vyzovy += 1
        return self.v if golova == GOLOVA else set()


class D:
    def __init__(self, s, sost=None, otvet='| решение | кто |\nЗАДАЧА напр 4 · ускорить вливание: две сборные, мерка — влито ≥ половины принятого\n', gpt=True, tmp='/nonexistent'):
        self.s, self.sost, self.otv, self.gpt, self.tmp = s, dict(sost or {}), otvet, gpt, tmp
        self.astra_v, self.hod_v, self.dir_v, self.vl_v, self.dob_v, self.zap_v = [], [], [], [], [], []

    def sbor(self, do):
        return self.s

    def sostoyanie(self):
        return self.sost

    def zapomnit(self, d):
        self.zap_v.append(d)

    def papka(self, do):
        os.makedirs(self.tmp, exist_ok=True)
        return self.tmp

    def ostatok_gpt(self):
        return self.gpt, ['расход gpt за сегодня: 3.00 из 100']

    def astra(self, vopros, papka):
        self.astra_v.append(open(vopros, encoding='utf-8').read())
        return (0 if self.otv else 1), self.otv, 'ответа нет'

    def hod(self, st):
        self.hod_v.append(st)

    def direktoru(self, st):
        self.dir_v.append(st)
        return ''

    def vladelcu(self, st, chat, bez_zvuka):
        self.vl_v.append((st, chat, bez_zvuka))
        return ''

    def dobavit(self, napr, tekst):
        self.dob_v.append((napr, tekst))
        return f'Z9{len(self.dob_v)} добавлена: направление {napr}'


def pusk(s, progony=None, suho=False, porogi=POROGI, tmp_path=None, **kw):
    d = D(s, tmp=str(tmp_path or '/tmp/ne-nado'), **kw)
    r = A.progon(s['do'], porogi, d, Okr(progony_zel(s['do']) if progony is None else progony), suho=suho)
    return r, d


def test_nizhe_porogov_molchit(tmp_path):
    r, d = pusk(dannye(), tmp_path=tmp_path)
    assert r['srab'] == [] and r['nd'] == []
    assert not d.astra_v and not d.hod_v and not d.dir_v and not d.vl_v and not d.zap_v
    assert r['chisla']['prinyato_3'] == 4 and r['chisla']['vlito_3'] == 4 and r['chisla']['ci_min'] == 0 and r['chisla']['zhdut'] == 3
    assert 'пороги не сработали' in r['vyvod'][0]


def _sluchai():
    do = DO
    return {
        'prostoj': dict(s=dannye(krugi=[[do - i * 300, 6, 4] for i in range(12)])),
        'vlito': dict(s=dannye(), progony=[dict(sha=GOLOVA, status='completed', vyvod='success', konec=do - 4 * H)]),
        'otkaty': dict(s=dannye(otkaty=[[do - 1200, 'петля'], [do - 600, 'два круга без выдач']])),
        'ci': dict(s=dannye(), progony=progony_zel() + [dict(sha='e' * 40, status='completed', vyvod='failure', konec=do - 40 * 60),
                                                        dict(sha='9' * 40, status='completed', vyvod='cancelled', konec=do - 10 * 60)]),
        'zhdut': dict(s=dannye(zhdut=[[f'Z{700 + i}', 'жду: Azure'] for i in range(21)])),
    }


@pytest.mark.parametrize('klyuch', ['prostoj', 'vlito', 'otkaty', 'ci', 'zhdut'])
def test_kazhdyj_porog_zovet_astru_odin_raz(klyuch, tmp_path):
    c = _sluchai()[klyuch]
    r, d = pusk(c['s'], c.get('progony'), tmp_path=tmp_path)
    assert [k for k, _ in r['srab']] == [klyuch]
    assert len(d.astra_v) == 1 and 'Сработали пороги' in d.astra_v[0] and 'Слова владельца' in d.astra_v[0] and 'Как щас все идет' in d.astra_v[0]
    assert len(d.hod_v) == 1 and 'авто-Астра → ведущим' in d.hod_v[0]
    assert len(d.dir_v) == 1 and len(d.vl_v) == 1 and d.vl_v[0][1] == -1005835219050 and d.vl_v[0][2] is False
    assert d.zap_v and d.zap_v[0]['poslednij'] == DO and d.dob_v == [(4, d.dob_v[0][1])] and 'ускорить вливание' in d.dob_v[0][1]


def test_rovno_na_poroge_ne_srabatyvaet(tmp_path):
    do = DO
    s = dannye(krugi=[[do - i * 300, 3, 1] for i in range(12)],                          # ровно 25 %
               otkaty=[[do - 600, 'одна']], zhdut=[[f'Z{700 + i}', 'жду cpu1'] for i in range(20)])
    v = set(POLN[x] for x in SHA[:2])                                                     # влито 2 из 4 = ровно половина
    pr = [dict(sha=GOLOVA, status='completed', vyvod='success', konec=do - H), dict(sha='e' * 40, status='completed', vyvod='failure', konec=do - 30 * 60)]
    d = D(s, tmp=str(tmp_path))
    r = A.progon(do, POROGI, d, Okr(pr, v_golove=v))
    assert r['srab'] == [] and r['chisla']['ci_min'] == 30 and r['chisla']['vlito_3'] == 2 and not d.astra_v


def test_prostoj_ne_ves_chas_ne_srabatyvaet(tmp_path):
    krugi = [[DO - i * 300, 6, 4] for i in range(11)] + [[DO - 11 * 300, 9, 1]]            # один круг за час с простоем 10 %
    r, d = pusk(dannye(krugi=krugi), tmp_path=tmp_path)
    assert r['srab'] == [] and r['chisla']['chasy'][0]['prostoj_min'] == 10.0 and not d.astra_v


def test_malo_krugov_net_dannyh(tmp_path):
    r, d = pusk(dannye(krugi=[[DO - i * 300, 1, 9] for i in range(5)]), tmp_path=tmp_path)
    assert r['srab'] == [] and any('кругов снимков' in x for x in r['nd']) and not d.astra_v


def test_ne_chashche_3_ch(tmp_path):
    s = _sluchai()['zhdut']['s']
    r, d = pusk(s, sost={'poslednij': DO - 3 * H + 60}, tmp_path=tmp_path)
    assert r['srab'] and not d.astra_v and not d.zap_v and any('не чаще' in x for x in r['vyvod'])
    r, d = pusk(s, sost={'poslednij': DO - 3 * H}, tmp_path=tmp_path)
    assert len(d.astra_v) == 1


def test_sboj_istochnika_net_dannyh_a_ne_porog(tmp_path):
    s = dannye(krugi=None, prinyato=None, zhdut=None, otkaty=None, slova=None, oshibki=['очередь: нет файла'])
    d2 = D(s, tmp=str(tmp_path))
    r = A.progon(DO, POROGI, d2, Okr(None))
    assert r['srab'] == [] and len(r['nd']) == 5 and not d2.astra_v and not d2.hod_v and r['oshibki_sbora']


def test_suho_ne_zovet_i_nichego_ne_pishet(tmp_path):
    c = _sluchai()['ci']
    r, d = pusk(c['s'], c['progony'], suho=True, tmp_path=tmp_path)
    assert r['srab'] and r['vopros'] and 'CI gate на main сейчас: красный 40 мин' in r['vopros']
    assert not d.astra_v and not d.hod_v and not d.dir_v and not d.vl_v and not d.zap_v and not d.dob_v
    assert any('проба' in x for x in r['vyvod'])


def test_zadachi_iz_otveta_ne_bolshe_5(tmp_path):
    otv = 'таблица\n' + '\n'.join(f'- ЗАДАЧА напр {i % 7 + 1} · задача номер {i} с меркой успеха' for i in range(7)) + '\nЗАДАЧА без направления — мимо\n'
    r, d = pusk(_sluchai()['zhdut']['s'], otvet=otv, tmp_path=tmp_path)
    assert [n for n, _ in d.dob_v] == [1, 2, 3, 4, 5] and all('[авто-Астра 01.01 13:05]' in t for _, t in d.dob_v)
    assert 'задач в очередь 5' in d.hod_v[0]


def test_potolok_gpt_astru_ne_zovet(tmp_path):
    r, d = pusk(_sluchai()['zhdut']['s'], gpt=False, tmp_path=tmp_path)
    assert not d.astra_v and not d.zap_v and any('потолок GPT' in x for x in r['vyvod'])


def test_astra_ne_otvetila(tmp_path):
    r, d = pusk(_sluchai()['zhdut']['s'], otvet='', tmp_path=tmp_path)
    assert len(d.astra_v) == 1 and 'НЕ ответила' in d.hod_v[0] and not d.dob_v and not d.vl_v and len(d.dir_v) == 1


def test_sverka_12_i_16_direktoru(tmp_path):
    for chas in (12, 16):
        r, d = pusk(dannye(do=ts(chas)), tmp_path=tmp_path)
        assert len(d.dir_v) == 1 and d.dir_v[0].startswith(f'сверка {chas}:05') and 'принято 4' in d.dir_v[0] and 'влито с зелёным CI gate 4' in d.dir_v[0]
    r, d = pusk(dannye(do=ts(12)), suho=True, tmp_path=tmp_path)
    assert not d.dir_v and any(x.startswith('сверка 12:05') for x in r['vyvod'])


def test_noch_bez_zvuka(tmp_path):
    do = ts(23)
    s = dannye(do=do, zhdut=[[f'Z{700 + i}', 'жду: cpu1'] for i in range(21)])
    r, d = pusk(s, tmp_path=tmp_path)
    assert d.vl_v and d.vl_v[0][2] is True
    assert A.tiho(ts(6, 59), POROGI) and not A.tiho(ts(7, 0), POROGI) and A.tiho(ts(22, 0), POROGI)


def test_porogi_iz_fajla_menyayut_reshenie(tmp_path):
    p = dict(POROGI, prostoj_pct=50)
    f = tmp_path / 'porogi.json'
    f.write_text(json.dumps(p), encoding='utf-8')
    s = _sluchai()['prostoj']['s']
    d = D(s, tmp=str(tmp_path))
    assert A.main(['--suho', '--porogi', str(f), '--do', str(DO)], d=d, okr=Okr(progony_zel())) == 0
    r = A.progon(DO, A.prochitat_porogi(str(f)), D(s, tmp=str(tmp_path)), Okr(progony_zel()), suho=True)
    assert r['srab'] == []
    del p['zhdut_cpu1']
    f.write_text(json.dumps(p), encoding='utf-8')
    assert A.main(['--suho', '--porogi', str(f)], d=d, okr=Okr(progony_zel())) == 2


def test_ci_krasnyj_otmenennye_ne_v_schet():
    pr = [dict(sha='1' * 40, status='completed', vyvod='success', konec=DO - 3 * H), dict(sha='2' * 40, status='completed', vyvod='failure', konec=DO - 2 * H),
          dict(sha='3' * 40, status='completed', vyvod='cancelled', konec=DO - H), dict(sha='4' * 40, status='completed', vyvod='timed_out', konec=DO - 600),
          dict(sha='5' * 40, status='in_progress', vyvod='', konec=DO - 60)]
    assert A.ci_krasnyj_min(pr, DO) == 120
    assert A.ci_krasnyj_min(pr + [dict(sha='6' * 40, status='completed', vyvod='success', konec=DO - 30)], DO) == 0
    assert A.ci_krasnyj_min([], DO) is None and A.ci_krasnyj_min(None, DO) is None


def test_vliv_tolko_posle_prinyatiya_i_zelenyj(tmp_path):
    s = dannye()
    pr = [dict(sha=GOLOVA, status='completed', vyvod='failure', konec=DO - 30 * 60)]       # голова содержит все SHA, но прогон красный — влитым не считается
    r, d = pusk(s, pr, suho=True, tmp_path=tmp_path)
    assert r['chisla']['vlito_3'] == 0 and 'vlito' in [k for k, _ in r['srab']]


def test_sbor_tolko_chtenie(tmp_path):
    db = tmp_path / 'q.sqlite'
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE snimki(t, mashina, okno, napr, rol, vid, minuty); CREATE TABLE sobytiya(id INTEGER PRIMARY KEY, t, z, napr, kto, dejstvie, tekst);"
                    "CREATE TABLE zadachi(z, sost, zhdet_prichina);")
    c.executemany('INSERT INTO snimki VALUES(?,?,?,?,?,?,?)', [(DO - 60, 'router', 'r1', 1, 'rabochij', 'zanyat', 0), (DO - 60, 'router', 'r2', 1, 'rabochij', 'prostoj', 0),
                                                              (DO - 60, 'router', 'r13', 1, 'vedushchij', 'prostoj', 0), (DO - 4 * H, 'router', 'r1', 1, 'rabochij', 'prostoj', 0)])
    c.executemany('INSERT INTO sobytiya(t, z, napr, kto, dejstvie, tekst) VALUES(?,?,?,?,?,?)',
                  [(DO - 900, 'Z1', 1, 'r1', 'sdana', 'коммит a1b2c3d4e5'), (DO - 600, 'Z1', 1, 'r13', 'prinyata', ''), (DO - 500, 'Z1-priemka', 1, 'r13', 'prinyata', '')])
    c.executemany('INSERT INTO zadachi VALUES(?,?,?)', [('Z2', 'vzyata', 'жду: cpu1 занята'), ('Z3', 'vzyata', 'жду приёмки'), ('Z4', 'gotova', 'жду: Azure')])
    c.commit()
    c.close()
    pul = tmp_path / 'pul.jsonl'
    pul.write_text(json.dumps({'t': DO - 100, 'okon': 3}) + '\n' + json.dumps({'otkat': DO - 200, 'prichina': 'петля'}) + '\nбитая строка "otkat"\n'
                   + json.dumps({'otkat': DO - 5 * H, 'prichina': 'старое'}) + '\n', encoding='utf-8')
    vl = tmp_path / 'journal.jsonl'
    vl.write_text(json.dumps({'t': 'msg', 'ts': '2027-01-01T11:29:46.000Z', 'nachalo': 'Ускорились?'}) + '\n'
                  + json.dumps({'t': 'msg', 'ts': '2026-12-31T23:59:00.000Z', 'nachalo': 'вчера'}) + '\n'
                  + json.dumps({'t': 'zakryt', 'ts': '2027-01-01T11:30:00+00:00', 'adres': 'x'}) + '\n', encoding='utf-8')
    gr = tmp_path / 'gruppa.tsv'
    gr.write_text('# rezhim\tgruppa\n# chat_id\t-1005835219050\n1\t5\t1. ИИ директор\n', encoding='utf-8')
    mt = os.stat(db).st_mtime_ns
    s = A.sobrat(DO, db=str(db), pul=str(pul), vladelec=str(vl), gruppa=str(gr))
    assert s['krugi'] == [[DO - 60, 1, 1]] and s['prinyato'] == [['Z1', DO - 600, 'коммит a1b2c3d4e5']]
    assert s['zhdut'] == [['Z2', 'жду: cpu1 занята']] and s['otkaty'] == [[DO - 200, 'петля']] and s['slova'] == [[DO - 5714, 'Ускорились?']]
    assert s['chat'] == -1005835219050 and s['oshibki'] == [] and os.stat(db).st_mtime_ns == mt
    n = A.sobrat(DO, db=str(tmp_path / 'net.sqlite'), pul=str(tmp_path / 'net.jsonl'), vladelec=str(vl), gruppa=str(gr))
    assert n['krugi'] is None and n['prinyato'] is None and n['otkaty'] is None and n['oshibki']


def test_vladelcu_v_gruppu_bez_zvuka_token_ne_v_argumentah():
    assert VL.SKRIPT == VL.skript() and 'chat_id=95903801' in VL.SKRIPT and 'disable_notification' not in VL.SKRIPT
    sh = VL.skript(-1005835219050, tiho=True)
    assert 'chat_id=-1005835219050' in sh and 'disable_notification=true' in sh
    zv = []

    def run(cmd, input=None, **kw):
        zv.append((cmd, input))
        return type('R', (), dict(returncode=0, stdout='', stderr=''))()
    assert VL.soobshchit('router', 'строка', run=run, chat=-1005835219050, tiho=True) == ''
    assert len(zv) == 1 and zv[0][0][0] == 'ssh' and 'chat_id=-1005835219050' in zv[0][0][-1] and zv[0][1] == 'строка'
    with pytest.raises((TypeError, ValueError)):
        VL.skript('1; rm -rf x')

import shlex  # noqa: E402


# ─── Z3963, круг 2 (возврат r20: 9 поломок из 25 выжили): тесты на границы, которые раньше не ловили поломку ───────────────────────────────────

def _ok(stdout=''):
    import subprocess
    return subprocess.CompletedProcess([], 0, stdout, '')


def _bad(code=3, stderr='сбой'):
    import subprocess
    return subprocess.CompletedProcess([], code, '', stderr)


def _db(tmp_path, snimki=(), sobytiya=(), zadachi=()):
    db = tmp_path / 'q2.sqlite'
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE snimki(t, mashina, okno, napr, rol, vid, minuty); CREATE TABLE sobytiya(id INTEGER PRIMARY KEY, t, z, napr, kto, dejstvie, tekst);"
                    "CREATE TABLE zadachi(z, sost, zhdet_prichina);")
    c.executemany('INSERT INTO snimki VALUES(?,?,?,?,?,?,?)', list(snimki))
    c.executemany('INSERT INTO sobytiya(t, z, napr, kto, dejstvie, tekst) VALUES(?,?,?,?,?,?)', list(sobytiya))
    c.executemany('INSERT INTO zadachi VALUES(?,?,?)', list(zadachi))
    c.commit()
    c.close()
    return str(db)


def _pusto(tmp_path):
    return dict(pul=str(tmp_path / 'net.jsonl'), vladelec=str(tmp_path / 'net2.jsonl'), gruppa=str(tmp_path / 'net.tsv'))


# (1) боевые вызовы: аргументы команд, а не заглушка

def test_boevye_astra_sessiya_0_effort_high_papka(tmp_path):
    vyz = []

    def run(cmd, **kw):
        vyz.append((cmd, kw))
        (tmp_path / 'otvet.md').write_text('ответ Астры', encoding='utf-8')
        return _ok('вывод')
    rc, otv, _ = A.Boevye(run=run).astra('/x/vopros.md', str(tmp_path))
    cmd, kw = vyz[0]
    skript = os.path.join(os.path.dirname(os.path.abspath(A.__file__)), 'astra', 'astra-napravlenie.sh')
    assert cmd == ['bash', skript, '0', '/x/vopros.md', str(tmp_path)] and os.path.isfile(skript)      # сессия 0 = общая сессия директора
    assert kw['env']['ASTRA_EFFORT'] == 'high' and kw['timeout'] == 2400
    assert (rc, otv) == (0, 'ответ Астры')


def test_boevye_zadacha_ot_astra_kak_v_ochered():
    vyz = []

    def run(cmd, **kw):
        vyz.append((cmd, kw))
        return _ok('Z991 добавлена: направление 4\n')
    tekst = "ускорить 'вливание'; rm -rf x"
    assert A.Boevye(run=run).dobavit(4, tekst) == 'Z991 добавлена: направление 4'
    sh = vyz[0][0][-1]
    assert sh.startswith(f'cd {A.PROEKT_ROUTER} && python3 tools/direktor/ochered_rabochih.py dobavit 4 --kto astra --prior 2 --tekst ')
    assert shlex.split(sh.split('--tekst ', 1)[1]) == [tekst]      # текст ушёл одним аргументом, кавычки не прорвались
    assert A.PROEKT_ROUTER == '/home/pakar/igor/remlab'
    assert A.Boevye(run=lambda c, **k: _bad(3, 'нет связи')).dobavit(4, 'текст задачи ровно') == 'не добавлена: код 3 нет связи'


def test_boevye_hod_v_nuzhnyj_fajl_dopisyvaet(tmp_path, monkeypatch):
    assert A.HOD == '/home/pakar/remlab-logs/T-20261225-proverka/hod.txt'
    f = tmp_path / 'hod.txt'
    f.write_text('прежнее\n', encoding='utf-8')
    monkeypatch.setattr(A, 'HOD', str(f))
    A.Boevye().hod('[13:05] строка')
    A.Boevye().hod('вторая')
    assert f.read_text(encoding='utf-8') == 'прежнее\n[13:05] строка\nвторая\n'


def test_boevye_ostatok_gpt_komanda():
    vyz = []

    def run(cmd, **kw):
        vyz.append(cmd)
        return _ok('a\nрасход 3 из 100')
    assert A.Boevye(run=run).ostatok_gpt() == (True, ['расход 3 из 100'])
    assert vyz[0] == ['python3', '-I', A.RASHOD, 'pered'] and A.RASHOD == '/home/pakar/remlab-logs/T-20261224-ad2-astra/codex-azure/astra-rashod.py'
    assert A.Boevye(run=lambda c, **k: _bad(1, 'СТОП')).ostatok_gpt()[0] is False


def test_boevye_sbor_po_ssh_kod_na_stdin():
    vyz = []

    def run(cmd, **kw):
        vyz.append((cmd, kw))
        return _ok(json.dumps({'do': 123}))
    assert A.Boevye(run=run).sbor(123) == {'do': 123}
    cmd, kw = vyz[0]
    assert cmd == ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'common@192.168.0.195', 'python3 -I - sbor --do 123'] and A.ROUTER == 'common@192.168.0.195'
    assert kw['input'] == open(A.__file__, encoding='utf-8').read()
    with pytest.raises(RuntimeError):
        A.Boevye(run=lambda c, **k: _bad(255, 'Connection refused')).sbor(123)


def test_boevye_direktoru_i_vladelcu_argumenty():
    vyz = []

    def run(cmd, **kw):
        vyz.append((cmd, kw))
        return _ok()
    b = A.Boevye(run=run)
    assert b.direktoru('строка директору') == ''
    assert vyz[0][1]['input'] == 'строка директору' and '[авто-Астра] ' in vyz[0][0][-1]
    assert b.vladelcu('строка владельцу', -1005835219050, True) == ''
    sh = vyz[1][0][-1]
    assert vyz[1][1]['input'] == 'строка владельцу' and 'chat_id=-1005835219050' in sh and 'disable_notification=true' in sh
    assert b.vladelcu('ещё', -1005835219050, False) == ''
    assert 'disable_notification' not in vyz[2][0][-1]


# (2) сбор — только чтение

def test_sbor_otkryvaet_tolko_mode_ro(tmp_path, monkeypatch):
    db = _db(tmp_path)
    nastoyashchij, vyz = sqlite3.connect, []

    def shpion(*a, **k):
        c = nastoyashchij(*a, **k)
        vyz.append((a, k, c))
        return c
    monkeypatch.setattr(A.sqlite3, 'connect', shpion)
    s = A.sobrat(DO, db=db, **_pusto(tmp_path))
    assert s['oshibki'] and len(vyz) == 1
    a, k, c = vyz[0]
    assert a[0] == f'file:{db}?mode=ro' and k.get('uri') is True
    with pytest.raises(sqlite3.OperationalError):
        c.execute('CREATE TABLE zapis(x)')                  # запись через это соединение невозможна


# (3) граница «принято_min»

def test_prinyato_rovno_min_srabatyvaet_a_menshe_net(tmp_path):
    pr = [dict(sha=GOLOVA, status='completed', vyvod='failure', konec=DO - 30 * 60)]       # ничего не влито
    prinyato = dannye()['prinyato']
    assert POROGI['prinyato_min'] == 2
    r, _ = pusk(dannye(prinyato=prinyato[:2]), pr, suho=True, tmp_path=tmp_path)
    assert r['chisla']['prinyato_3'] == 2 and 'vlito' in [k for k, _ in r['srab']]          # ровно prinyato_min — порог действует
    r, _ = pusk(dannye(prinyato=prinyato[:1]), pr, suho=True, tmp_path=tmp_path)
    assert r['chisla']['prinyato_3'] == 1 and 'vlito' not in [k for k, _ in r['srab']]      # меньше — молчим
    p0 = dict(POROGI, prinyato_min=0)
    r, _ = pusk(dannye(prinyato=[]), pr, suho=True, porogi=p0, tmp_path=tmp_path)
    assert r['chisla']['prinyato_3'] == 0 and 'vlito' not in [k for k, _ in r['srab']]      # нулевой порог: 0 принято — не порог (0 < 0,5 × 0 — нет)
    r, _ = pusk(dannye(prinyato=prinyato[:1]), pr, suho=True, porogi=p0, tmp_path=tmp_path)
    assert 'vlito' in [k for k, _ in r['srab']]                                              # нулевой порог: 1 принято, 0 влито — срабатывает


# (4) «жду cpu1»: слово azure, регистр, состояние

def test_zhdut_cpu1_slova_azure_cpu1_v_lyubom_registre(tmp_path):
    db = _db(tmp_path, zadachi=[('Z2', 'vzyata', 'жду: cpu1 занята'), ('Z5', 'vzyata', 'жду: Azure не отвечает'), ('Z6', 'vzyata', 'жду ответа владельца'),
                                ('Z7', 'gotova', 'жду: Azure'), ('Z8', 'vzyata', ''), ('Z9', 'vzyata', 'Жду: CPU1 слот'), ('Z10', 'vzyata', 'ЖДУ AZURE')])
    s = A.sobrat(DO, db=db, **_pusto(tmp_path))
    assert [z for z, _ in s['zhdut']] == ['Z2', 'Z5', 'Z9', 'Z10']


# (5) влив до принятия не засчитывается

def test_vliv_do_prinyatiya_ne_schitaetsya_a_posle_da():
    t = DO - 2 * H
    prinyato = [['Z900', t, 'сдано, коммит a1b2c3d4e5']]
    do_prinyatiya = dict(sha=GOLOVA, status='completed', vyvod='success', konec=t - 60)
    posle = dict(sha=GOLOVA, status='completed', vyvod='success', konec=t + 600)
    assert A.vlivy(prinyato, [do_prinyatiya], Okr([])) == {}                           # зелёный прогон ДО принятия — не влив
    assert A.vlivy(prinyato, [posle], Okr([])) == {'Z900': t + 600}
    assert A.vlivy(prinyato, [do_prinyatiya, posle], Okr([])) == {'Z900': t + 600}     # считается первый зелёный ПОСЛЕ принятия
    assert A.vlivy(prinyato, [dict(posle, konec=t)], Okr([])) == {'Z900': t}           # в ту же секунду — засчитывается
    assert A.vlivy(prinyato, [dict(posle, vyvod='failure')], Okr([])) == {}


# (6) отменённый CI — не красный

def test_ci_otmenennyj_ne_krasnyj_i_ne_sbrasyvaet_zelenyj():
    def p(v, k, st='completed'):
        return dict(sha='9' * 40, status=st, vyvod=v, konec=k)
    assert A.ci_krasnyj_min([p('success', DO - 2 * H), p('cancelled', DO - H)], DO) == 0           # зелёный, потом отменённый — не красный
    assert A.ci_krasnyj_min([p('cancelled', DO - H)], DO) is None                                  # одни отменённые — нет данных
    assert A.ci_krasnyj_min([p('success', DO - 3 * H), p('failure', DO - 2 * H), p('cancelled', DO - H)], DO) == 120
    assert A.ci_krasnyj_min([p('failure', DO - H)], DO) == 60
    assert A.ci_krasnyj_min([p('success', DO - 2 * H), p('failure', DO + 600)], DO) == 0          # прогон после момента расчёта не виден
    assert A.ci_krasnyj_min([p('success', DO - 2 * H), p('failure', DO - H, st='in_progress')], DO) == 0
    for v in A.KRASNYJ:
        assert A.ci_krasnyj_min([p('success', DO - 2 * H), p(v, DO - H)], DO) == 60
    assert 'cancelled' not in A.KRASNYJ and 'success' not in A.KRASNYJ
