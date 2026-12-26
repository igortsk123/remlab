"""Z140 · единый выпуск AD2 (план Astra 26.12 (е)): сводка, сторож и будильник идут ОДНИМ кодом, это проверяется каждую минуту.
Код: tools/direktor/ad2/vypusk.py (сборка/переключение/состояние выпуска), otpechatok.py (отпечаток запущенного кода), version_check.py (сверка раз в минуту).

Порча — каждая красная своим тестом (план (е)): сводка из чужого каталога · файл выпуска подменён после сборки · старый PID сторожа после переключения · нет отпечатка.
Всё в tmp_path: боевые выпуски и состояние (~/.local/share|state/remlab) тест не читает и не пишет (vypusk.boevoj_pod_pytest)."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
AD2 = ROOT / 'tools' / 'direktor' / 'ad2'
sys.path.insert(0, str(AD2))
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import epizody  # noqa: E402
import otpechatok as O  # noqa: E402
import version_check as C  # noqa: E402
import vypusk as V  # noqa: E402

T0 = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
KOMP = ('svodka', 'storozh', 'budilnik')
GIT = ['git', '-c', 'user.email=t@t', '-c', 'user.name=t', '-c', 'commit.gpgsign=false']


class Sreda:
    def __init__(self, tmp):
        self.tmp = tmp
        self.repo = tmp / 'repo'
        self.vyp = tmp / 'vyp'
        self.sost = tmp / 'sost'
        self.repo.mkdir()
        self.n = 0
        self.procy = []
        for rel in ('otpechatok.py', 'vypusk.py', 'version_check.py'):
            self.kopiya(AD2 / rel, f'tools/direktor/ad2/{rel}')
        self.zapis('tools/direktor/ad2/profile.json', '{"profil": 1}')
        self.zapis('tools/direktor/ad2/db/001.sql', 'CREATE TABLE t(x);')
        self.zapis('tools/direktor/ad2/ad2-obhod.sh', '#!/bin/bash\necho obhod\n', ispolnyaemyj=True)
        subprocess.run(['git', 'init', '-q', '-b', 'main', str(self.repo)], check=True)

    def kopiya(self, src, rel):
        d = self.repo / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, d)

    def zapis(self, rel, tekst, ispolnyaemyj=False):
        d = self.repo / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        d.write_text(tekst, encoding='utf-8')
        os.chmod(d, 0o755 if ispolnyaemyj else 0o644)

    def kommit(self, v_main=True):
        """Новый коммит (файл marker.txt меняется) → полный sha; v_main — как «влит в origin/main»."""
        self.n += 1
        self.zapis('tools/direktor/ad2/marker.txt', f'версия {self.n}\n')
        subprocess.run([*GIT, '-C', str(self.repo), 'add', '-A'], check=True)
        subprocess.run([*GIT, '-C', str(self.repo), 'commit', '-q', '-m', f'v{self.n}'], check=True)
        sha = subprocess.run(['git', '-C', str(self.repo), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        if v_main:
            subprocess.run(['git', '-C', str(self.repo), 'update-ref', 'refs/remotes/origin/main', sha], check=True)
        return sha

    def vypusk(self, sha):
        return self.vyp / sha

    def ad2(self, sha):
        return self.vypusk(sha) / 'tools' / 'direktor' / 'ad2'

    def sobrat(self, sha):
        return V.sobrat(sha, str(self.repo), str(self.vyp), now=T0)[0]

    def vklyuchit(self, sha, now=T0):
        return V.pereklyuchit(sha, str(self.vyp), now=now)

    def otpechatok(self, komp, sha, now=T0, pid=None):
        """Компонент стартовал из выпуска sha (как его точка входа через otpechatok.zapisat)."""
        return O.zapisat(komp, pid=pid, kod=str(self.ad2(sha)), now=now)

    def zhivoj_process(self):
        p = subprocess.Popen(['sleep', '300'])
        self.procy.append(p)
        return p.pid

    def vse_iz(self, sha, now=T0):
        for k in KOMP:
            assert self.otpechatok(k, sha, now)

    def zakryt(self):
        for p in self.procy:
            p.terminate()
            p.wait()
        for dp, dn, _ in os.walk(self.tmp):                              # выпуски — только чтение: вернуть запись, чтобы pytest убрал каталог
            os.chmod(dp, 0o755)
            for d in dn:
                os.chmod(os.path.join(dp, d), 0o755)


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_VYPUSKI', str(tmp_path / 'vyp'))
    monkeypatch.setenv('AD2_SOSTOYANIE', str(tmp_path / 'sost'))
    monkeypatch.delenv('AD2_OTPECHATKI', raising=False)
    monkeypatch.delenv('AD2_STOROZH_ZHURNAL', raising=False)
    for k in KOMP:
        monkeypatch.delenv(f'AD2_SROK_{k.upper()}_MIN', raising=False)
    sr = Sreda(tmp_path)
    yield sr
    sr.zakryt()


def krasnye(r):
    return {k: p for k, p in r['krasnye']}


# ───────────────────────── сборка и переключение ─────────────────────────

def test_sobrat_manifest_sha_vsekh_fajlov_i_tolko_chtenie(s):
    sha = s.kommit()
    put = s.sobrat(sha)
    m = V.chitat_manifest(put)
    assert m['kommit'] == sha and m['iz_vetki'] == 'origin/main' and m['konfig']['versiya']
    ad2 = 'tools/direktor/ad2/'
    for rel in ('otpechatok.py', 'vypusk.py', 'version_check.py', 'profile.json', 'ad2-obhod.sh', 'db/001.sql', 'marker.txt'):
        fakt = (s.repo / ad2 / rel).read_bytes()
        assert m['fajly'][ad2 + rel][0] == hashlib.sha256(fakt).hexdigest(), rel
    assert m['fajly'][ad2 + 'ad2-obhod.sh'][1] == 'x' and m['fajly'][ad2 + 'profile.json'][1] == '-'
    ok, bad, _, fakt_id = V.proverit(put)
    assert ok and not bad and fakt_id == m['id']
    with pytest.raises(PermissionError):
        (Path(put) / 'tools' / 'direktor' / 'ad2' / 'profile.json').write_text('x')       # после сборки каталог только для чтения
    assert not [p for p in os.listdir(s.vyp) if p.startswith('.sborka')]


def test_vypusk_odnogo_kommita_s_raznym_faylom_razlichaetsya_nomerom(s):
    sha = s.kommit()
    m1 = V.chitat_manifest(s.sobrat(sha))
    # тот же коммит, но другое содержимое одного файла → другой номер: id считается по sha256 содержимого
    fajly = json.loads(json.dumps(m1['fajly']))
    fajly['tools/direktor/ad2/profile.json'][0] = '0' * 64
    assert V.id_vypuska(sha, fajly) != m1['id']
    assert V.id_vypuska(sha, m1['fajly']) == m1['id']


def test_sobrat_tolko_iz_vlitogo_v_main(s):
    sha = s.kommit(v_main=False)
    with pytest.raises(ValueError, match='не входит в origin/main'):
        s.sobrat(sha)
    put, novyj = V.sobrat(sha, str(s.repo), str(s.vyp), vetka='', now=T0)                  # пробная сборка — только явным пустым --vetka
    assert novyj and V.chitat_manifest(put)['iz_vetki'] is None
    with pytest.raises(ValueError, match='не найден'):
        V.sobrat('f' * 40, str(s.repo), str(s.vyp))


def test_sobrat_povtorno_ne_perezapisyvaet_i_ne_pryachet_povrezhdenie(s):
    sha = s.kommit()
    put = s.sobrat(sha)
    _, novyj = V.sobrat(sha, str(s.repo), str(s.vyp), now=T0)
    assert not novyj
    f = Path(put) / 'tools' / 'direktor' / 'ad2' / 'profile.json'
    os.chmod(f.parent, 0o755)
    os.chmod(f, 0o644)
    f.write_text('{"podmena": 1}')
    with pytest.raises(ValueError, match='не сходится с манифестом'):
        V.sobrat(sha, str(s.repo), str(s.vyp))


def test_pereklyuchit_proverka_nazad_i_current_prev(s):
    a, b = s.kommit(), s.kommit()
    s.sobrat(a)
    s.sobrat(b)
    ida, staroe = s.vklyuchit(a)
    assert staroe is None and V.tekushchij(str(s.vyp))[0] == a
    idb, staroe = s.vklyuchit(b[:10], now=T0 + timedelta(hours=1))
    assert staroe == a and V.tekushchij(str(s.vyp))[0] == b and ida != idb
    assert os.readlink(s.vyp / 'current.prev') == a and os.readlink(s.vyp / 'current') == b                    # указатели относительные: каталог можно переносить
    assert V.pereklyuchit('--nazad', str(s.vyp), now=T0)[0] == ida and V.tekushchij(str(s.vyp))[0] == a
    zh = [json.loads(x) for x in (s.sost / 'vypusk-zhurnal.jsonl').read_text().splitlines()]
    assert [z['v'] for z in zh] == [a, b, a]
    with pytest.raises(ValueError, match='найдено 0'):
        V.pereklyuchit('abcdef1', str(s.vyp))
    with pytest.raises(ValueError, match='найдено 0'):
        V.pereklyuchit('ab', str(s.vyp))                                                                       # слишком короткое начало не угадывается
    # нецелый выпуск не включается
    f = s.ad2(b) / 'profile.json'
    os.chmod(f.parent, 0o755)
    os.chmod(f, 0o644)
    f.write_text('{"podmena": 1}')
    with pytest.raises(ValueError, match='не включаю'):
        V.pereklyuchit(b, str(s.vyp))
    assert V.tekushchij(str(s.vyp))[0] == a


def test_status_lishnie_sverkh_pyati_nazvany_i_ne_udaleny(s):
    shas = [s.kommit() for _ in range(7)]
    for i, sha in enumerate(shas):
        V.sobrat(sha, str(s.repo), str(s.vyp), now=T0 + timedelta(minutes=i))
    s.vklyuchit(shas[-1])
    t, kod = V.status(str(s.vyp))
    assert kod == 0 and t.count('лишний сверх 5 — уберёт директор') == 2 and 'current' in t and 'целы' in t
    assert len([x for x in os.listdir(s.vyp) if len(x) == 40]) == 7                                          # скрипт ничего не удаляет
    assert V.main(['status']) == 0


# ───────────────────────── отпечаток ─────────────────────────

def test_otpechatok_iz_vypuska_cherez_current_zapisyvaet_vypusk_put_pid(s):
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha)
    cherez = s.vyp / 'current' / 'tools' / 'direktor' / 'ad2' / 'otpechatok.py'                                # так запускает юнит: через указатель
    r = subprocess.run([sys.executable, '-B', str(cherez), 'zapisat', 'storozh', '--pid', str(os.getpid())], capture_output=True, text=True,
                       env=dict(os.environ, AD2_SOSTOYANIE=str(s.sost), PYTEST_CURRENT_TEST=''), timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads((s.sost / 'otpechatki' / 'storozh.json').read_text())
    m = V.chitat_manifest(s.vypusk(sha))
    assert (o['vypusk'], o['fakt'], o['kommit'], o['celost'], o['iz_vypuska'], o['pid']) == (m['id'], m['id'], sha, 'ok', True, os.getpid())
    assert o['kod'] == str(s.ad2(sha)) and o['koren'] == str(s.vypusk(sha)) and o['start'] and o['start_ticks']          # путь — настоящий, а не current


def test_otpechatok_ne_ronyaet_komponent(s, tmp_path, capsys):
    assert O.zapisat('storozh', papka_=str(tmp_path / 'net' / 'dir' / '\0plohoe')) is None
    assert 'otpechatok: не записан' in capsys.readouterr().err


def test_k_vypusku_kladet_stroku_otpechatka_ryadom_s_faylom(s, tmp_path):
    sha = s.kommit()
    s.sobrat(sha)
    s.otpechatok('svodka', sha)
    fajl = tmp_path / 'vypuski' / 'svodka.md'
    fajl.parent.mkdir()
    fajl.write_text('сводка владельцу\n', encoding='utf-8')
    assert O.main(['k-vypusku', str(fajl)]) == 0
    t = (tmp_path / 'vypuski' / 'svodka.md.otpechatok').read_text(encoding='utf-8')
    assert t.startswith('AD2-отпечаток: svodka · выпуск ') and V.chitat_manifest(s.vypusk(sha))['id'][:12] in t and 'целость ok' in t
    assert fajl.read_text(encoding='utf-8') == 'сводка владельцу\n'                                              # сам файл сводки не тронут


# ───────────────────────── сверка ─────────────────────────

def test_sverka_zelenaya_ne_shlet_i_ne_krasit(s):
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.vse_iz(sha, T0 - timedelta(minutes=1))
    r = C.vypolnit(T0, perekl=None)
    assert r['itog'] == 'ok' and not r['krasnye'] and not r['otpravleno'] and 'совпадение ✅ да' in r['stroka']
    idv = V.chitat_manifest(s.vypusk(sha))['id'][:8]
    assert r['stroka'] == f'AD2: выпуск {idv} / сводка {idv} / сторож {idv} / будильник {idv} / совпадение ✅ да'
    assert not (s.sost / 'storozh.jsonl').exists() and C.stroka_svodki(T0) == ''
    assert json.loads((s.sost / 'version-check.json').read_text())['itog'] == 'ok'


def test_porcha_svodka_iz_chuzhogo_kataloga_krasnaya(s, tmp_path):
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.otpechatok('storozh', sha, T0)
    s.otpechatok('budilnik', sha, T0)
    chuzhoj = tmp_path / 'osnovnaya-kopiya' / 'tools' / 'direktor' / 'ad2'                                      # как ~/igor/remlab: код тот же, MANIFEST.json нет
    chuzhoj.mkdir(parents=True)
    for rel in ('otpechatok.py', 'vypusk.py'):
        shutil.copy2(AD2 / rel, chuzhoj / rel)
    r0 = subprocess.run([sys.executable, '-B', str(chuzhoj / 'otpechatok.py'), 'zapisat', 'svodka', '--pid', str(os.getpid())], capture_output=True, text=True,
                        env=dict(os.environ, AD2_SOSTOYANIE=str(s.sost), PYTEST_CURRENT_TEST=''), timeout=60)
    assert r0.returncode == 0, r0.stderr
    o = json.loads((s.sost / 'otpechatki' / 'svodka.json').read_text())
    assert o['iz_vypuska'] is False and o['vypusk'] is None and o['celost'] == 'net-manifesta'
    r = C.vypolnit(T0 + timedelta(minutes=1), perekl=None)
    assert r['itog'] == 'krasnyj' and set(krasnye(r)) == {'svodka'} and 'запущен не из выпуска' in krasnye(r)['svodka'] and 'osnovnaya-kopiya' in krasnye(r)['svodka']
    assert 'совпадение 🔴 НЕТ' in r['stroka'] and r['otpravleno']
    stroka = json.loads((s.sost / 'storozh.jsonl').read_text().splitlines()[-1])
    assert stroka['ts'] and len(stroka['stroki']) == 1 and stroka['stroki'][0].startswith('🔴 AD2 расходится.') and 'сводка — запущен не из выпуска' in stroka['stroki'][0]
    assert 'не одним кодом (сводка)' in C.stroka_svodki(T0 + timedelta(minutes=2))                              # красная строка в сводке


def test_porcha_fajl_v_vypuske_podmenen_posle_sborki_krasnaya(s):
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.vse_iz(sha, T0)
    assert C.sverit(T0 + timedelta(minutes=1), perekl=None)['itog'] == 'ok'
    f = s.ad2(sha) / 'ad2-obhod.sh'                                                                              # тот же коммит, другое содержимое одного файла
    os.chmod(f.parent, 0o755)
    os.chmod(f, 0o755)
    f.write_text('#!/bin/bash\necho podmena\n')
    r = C.vypolnit(T0 + timedelta(minutes=2), perekl=None)
    assert r['itog'] == 'krasnyj' and 'не сходятся с манифестом' in krasnye(r)['vypusk'] and 'изменён tools/direktor/ad2/ad2-obhod.sh' in krasnye(r)['vypusk']
    assert r['otpravleno'] and 'выпуск — файлы выпуска не сходятся' in (s.sost / 'storozh.jsonl').read_text(encoding='utf-8')
    o = O.snyat('svodka', kod=str(s.ad2(sha)), now=T0 + timedelta(minutes=3))                                    # а компонент, стартовавший на подменённых файлах, помечает это сам
    assert o['celost'] == 'narushena' and o['vypusk'] != o['fakt'] and o['problemy']
    with pytest.raises(ValueError, match='не включаю'):
        s.vklyuchit(sha)


def test_porcha_staryj_pid_storozha_posle_pereklyucheniya(s):
    a, b = s.kommit(), s.kommit()
    s.sobrat(a)
    s.sobrat(b)
    s.vklyuchit(a, now=T0 - timedelta(days=1))
    pid = s.zhivoj_process()                                                                                     # «сторож, запущенный вчера старым кодом»
    s.otpechatok('storozh', a, T0 - timedelta(minutes=30), pid=pid)
    s.otpechatok('svodka', a, T0 - timedelta(minutes=30))
    s.otpechatok('budilnik', a, T0 - timedelta(minutes=30))
    s.vklyuchit(b, now=T0)
    perekl = T0
    # сразу после переключения процессам даётся время — не тревога
    r = C.vypolnit(T0 + timedelta(minutes=1), perekl=perekl)
    assert r['itog'] == 'zhdet' and not r['otpravleno'] and not (s.sost / 'storozh.jsonl').exists() and '⏳' in r['stroka']
    # будильник и сводка перешли на новый выпуск, сторож — нет, процесс ещё жив
    s.otpechatok('svodka', b, T0 + timedelta(minutes=1))
    s.otpechatok('budilnik', b, T0 + timedelta(minutes=10))
    r = C.vypolnit(T0 + timedelta(minutes=11), perekl=perekl)
    assert r['itog'] == 'krasnyj' and set(krasnye(r)) == {'storozh'} and 'старый процесс ещё работает' in krasnye(r)['storozh']
    assert r['otpravleno'] and f'Эталон — выпуск {b[:9]}' in tekst_posl(s) and 'PID' not in tekst_posl(s)
    # процесс остановился, а новый отпечаток не появился — тоже красное, когда вышел срок сторожа
    s.procy[0].terminate()
    s.procy[0].wait()
    assert C.sverit(T0 + timedelta(minutes=3), perekl=perekl)['itog'] == 'zhdet'
    r = C.sverit(T0 + timedelta(minutes=11), perekl=perekl)
    assert krasnye(r)['storozh'].startswith('работает на выпуске ' + a[:9])
    s.otpechatok('storozh', b, T0 + timedelta(minutes=12))
    assert C.sverit(T0 + timedelta(minutes=12), perekl=perekl)['itog'] == 'ok'


def tekst_posl(s):
    return json.loads((s.sost / 'storozh.jsonl').read_text().splitlines()[-1])['stroki'][0]


def test_porcha_net_otpechatka_krasnaya_a_posle_pereklyucheniya_snachala_zhdem(s):
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.vse_iz(sha, T0)
    (s.sost / 'otpechatki' / 'budilnik.json').unlink()
    r = C.vypolnit(T0 + timedelta(minutes=1), perekl=None)
    assert r['itog'] == 'krasnyj' and krasnye(r) == {'budilnik': 'нет отпечатка (не писал с запуска)'} and r['otpravleno']
    assert 'будильник — нет отпечатка' in tekst_posl(s)
    r = C.sverit(T0 + timedelta(minutes=1), perekl=T0)                                                         # только что переключили: будильник ещё не успел стартовать
    assert r['itog'] == 'zhdet' and r['komponenty']['budilnik']['status'] == 'zhdet'
    assert C.sverit(T0 + timedelta(minutes=9), perekl=T0)['itog'] == 'krasnyj'                                 # срок будильника (7 мин) вышел
    (s.sost / 'otpechatki' / 'svodka.json').write_text('{оборвано', encoding='utf-8')                         # испорченный отпечаток = нет отпечатка
    assert 'нет отпечатка' in krasnye(C.sverit(T0 + timedelta(minutes=1), perekl=None))['svodka']


def test_otpechatok_prosrochen_krasnyj_u_kazhdogo_svoj_srok(s, monkeypatch):
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.vse_iz(sha, T0)
    assert C.sverit(T0 + timedelta(minutes=6), perekl=None)['itog'] == 'krasnyj'                              # сторож (5 мин) просрочен, будильник (7) и сводка (90) ещё нет
    r = C.sverit(T0 + timedelta(minutes=6), perekl=None)
    assert set(krasnye(r)) == {'storozh'} and 'просрочен' in krasnye(r)['storozh']
    assert set(krasnye(C.sverit(T0 + timedelta(minutes=8), perekl=None))) == {'storozh', 'budilnik'}
    assert set(krasnye(C.sverit(T0 + timedelta(minutes=91), perekl=None))) == {'storozh', 'budilnik', 'svodka'}
    monkeypatch.setenv('AD2_SROK_SVODKA_MIN', '200')
    assert 'svodka' not in krasnye(C.sverit(T0 + timedelta(minutes=91), perekl=None))


def test_net_current_krasnoe_i_ne_padaet(s):
    r = C.vypolnit(T0, perekl=None)
    assert r['itog'] == 'krasnyj' and 'current не задан' in krasnye(r)['vypusk'] and all(v['status'] == 'krasnyj' for v in r['komponenty'].values())
    assert C.main(['--proba']) == 1


def test_trevoga_povtor_ne_chashche_raza_v_15_minut_i_pri_smene_prichiny_srazu(s):
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.vse_iz(sha, T0)
    (s.sost / 'otpechatki' / 'budilnik.json').unlink()
    strok = lambda: len((s.sost / 'storozh.jsonl').read_text().splitlines())  # noqa: E731
    def tik(m):                                                                                                # сторож и сводка живы и свежи, будильник по-прежнему молчит
        for k in ('storozh', 'svodka'):
            if (s.sost / 'otpechatki' / f'{k}.json').exists():
                s.otpechatok(k, sha, T0 + timedelta(minutes=m))
        return C.vypolnit(T0 + timedelta(minutes=m), perekl=None)
    assert tik(1)['otpravleno'] and strok() == 1
    assert not tik(2)['otpravleno'] and strok() == 1
    assert not tik(14)['otpravleno']
    assert tik(17)['otpravleno'] and strok() == 2
    (s.sost / 'otpechatki' / 'svodka.json').unlink()                                                           # причина сменилась — сразу
    assert tik(18)['otpravleno'] and strok() == 3
    s.vse_iz(sha, T0 + timedelta(minutes=19))
    r = C.vypolnit(T0 + timedelta(minutes=19), perekl=None)
    assert r['itog'] == 'ok' and strok() == 3 and C.stroka_svodki(T0 + timedelta(minutes=19)) == ''


def test_trevoga_idet_potokom_epizodov_storozha(s):
    """Строка попадает в тот же поток storozh.jsonl, что строки таймера сторожа: epizody.perenos_storozha делает из неё эпизод `storozh` (как прочие)."""
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.vse_iz(sha, T0)
    (s.sost / 'otpechatki' / 'budilnik.json').unlink()
    now = T0 + timedelta(minutes=1)
    C.vypolnit(now, perekl=None)
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE kursor(imya TEXT PRIMARY KEY, poz INTEGER NOT NULL)')                           # как в rabochie.py (база AD2)
    epizody.zagruzit(c)
    assert epizody.perenos_storozha(c, str(s.sost / 'storozh.jsonl'), now + timedelta(minutes=1), 'ten') == 1
    vid, tekst = c.execute("SELECT vid, tekst FROM epizody").fetchone()
    assert vid == 'storozh' and '🔴 AD2 расходится' in tekst and 'будильник — нет отпечатка' in tekst
    for k in ('storozh', 'svodka'):                                                                            # сторож и сводка живы; будильник по-прежнему молчит
        s.otpechatok(k, sha, now + timedelta(minutes=16))
    assert C.vypolnit(now + timedelta(minutes=16), perekl=None)['otpravleno']                                  # повтор через 15 мин — то же состояние, не новый эпизод
    assert epizody.perenos_storozha(c, str(s.sost / 'storozh.jsonl'), now + timedelta(minutes=17), 'ten') == 0


def test_stroka_svodki_molchanie_samoj_sverki(s):
    assert C.stroka_svodki(T0) == ''                                                                           # сверка не заведена — сводка как раньше
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=T0 - timedelta(days=1))
    s.vse_iz(sha, T0)
    C.vypolnit(T0, perekl=None)
    assert C.stroka_svodki(T0 + timedelta(minutes=4)) == ''
    t = C.stroka_svodki(T0 + timedelta(minutes=6))
    assert t.startswith('🔴 AD2: сверка выпусков молчит с 12:00 UTC')


def test_proba_nichego_ne_pishet_i_ne_shlet(s):
    sha = s.kommit()
    s.sobrat(sha)
    r = C.vypolnit(T0, proba=True, perekl=None)
    assert r['itog'] == 'krasnyj' and not r['otpravleno'] and not (s.sost / 'storozh.jsonl').exists() and not (s.sost / 'version-check.json').exists()


# ───────────────────────── проводка в живых файлах ─────────────────────────

def test_ad2_obhod_sh_pishet_otpechatok_do_raboty_i_rovno_odin_kod(s, tmp_path):
    t = (AD2 / 'ad2-obhod.sh').read_text(encoding='utf-8')
    assert 'pwd -P)"' in t and 'otpechatok.py" zapisat svodka --pid $$' in t and 'otpechatok.py" k-vypusku "$FAYL"' in t
    assert t.index('flock -n 9') < t.index('zapisat svodka') < t.index('pereklyuchenie.py" sverka')            # отпечаток — после замка, до первого шага обхода
    assert t.rstrip().endswith('exit "$rc"') and 'printf \'%s\\n\' "$OUT"' in t                                  # вывод выпуска сводки директору прежний, код возврата прежний
    # живьём: копия папки AD2 (не выпуск) с устаревшей сессией — обход отказывает, а отпечаток «не из выпуска» уже записан
    sys.path.insert(0, str(Path(__file__).parent))
    from test_ad2_sverka import baza
    import d_repeticiya as rep
    akt, _ = baza(tmp_path, 'dir-A')
    kod = tmp_path / 'direktor' / 'ad2'
    shutil.copytree(AD2, kod, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(AD2 / '..' / 'kto.py', tmp_path / 'direktor' / 'kto.py')
    (kod / 'srez.sh').write_text('#!/bin/bash\necho nichego\n', encoding='utf-8')
    os.chmod(kod / 'srez.sh', 0o755)
    (tmp_path / 'rabota').mkdir()
    do = rep.dump(akt)
    env = dict(os.environ, AD2_PY=sys.executable, AD2_BEZ_SETI='1', AD2_IMITATOR='1', PATH='/usr/bin:/bin', AD2_SBOI=str(tmp_path / 'sboi.jsonl'),
               AD2_SOSTOYANIE=str(s.sost))
    r = subprocess.run(['bash', str(kod / 'ad2-obhod.sh'), str(akt), str(tmp_path / 'rabota'), 'dir-STARAYA', 'tg-test/1'], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode != 0 and rep.dump(akt) == do
    o = json.loads((s.sost / 'otpechatki' / 'svodka.json').read_text())
    assert o['komponent'] == 'svodka' and o['iz_vypuska'] is False and o['kod'] == os.path.realpath(kod) and isinstance(o['pid'], int)


def test_budilnik_i_storozh_pishut_otpechatok_pri_boevom_zapuske_a_kod_ne_iz_repo():
    b = (AD2 / 'budilnik.py').read_text(encoding='utf-8')
    assert "if __name__ == '__main__':\n    try:" in b and "otpechatok.zapisat('budilnik')" in b and 'os.path.realpath(__file__)' in b
    assert "os.path.join(REPO, 'tools', 'direktor')" not in b and b.count('sys.path.insert(0, KOD)') == 3 and "KOD = os.path.dirname(HERE)" in b
    r = (AD2 / 'rabochie.py').read_text(encoding='utf-8')
    assert "elif x.cmd == 'storozh':\n        try:" in r and "otpechatok.zapisat('storozh')" in r and 'os.path.realpath(__file__)' in r
    v = (AD2 / 'vosstanovlenie.py').read_text(encoding='utf-8')
    assert 'import version_check' in v and 'version_check.stroka_svodki()' in v


def test_yunity_idut_cherez_current_i_dropin_primenyaetsya_posle_z76():
    papka = AD2 / 'systemd'
    for imya, kuda in (('ad2-budilnik.service.d', 'budilnik.py'), ('ad2-storozh.service.d', 'rabochie.py storozh')):
        t = (papka / 'z140' / imya / 'zz-z140.conf').read_text(encoding='utf-8')
        assert '%h/.local/share/remlab/ad2-vypuski/current/tools/direktor/ad2/' + kuda in t and 'ExecStart=\nExecStart=' in t and 'ad2-boevaya' not in t.replace('рабочей копии ad2-boevaya', '')
        assert 'zz-z140.conf' > 'z76.conf'                                                                      # systemd читает по алфавиту: наш файл — последним
    sv = (papka / 'ad2-version-check.service').read_text(encoding='utf-8')
    assert 'ExecStart=%h/venvs/ci-ops/bin/python -B %h/.local/share/remlab/ad2-vypuski/current/tools/direktor/ad2/version_check.py' in sv and 'Type=oneshot' in sv
    tm = (papka / 'ad2-version-check.timer').read_text(encoding='utf-8')
    assert 'OnCalendar=*-*-* *:*:50' in tm and 'timers.target' in tm
    assert (AD2 / 'systemd' / 'z140' / 'LIST-DIREKTORA.md').is_file()


def test_krasnaya_stroka_popadaet_v_svodku_cherez_vosstanovlenie(s, tmp_path, monkeypatch):
    """Живой путь: vosstanovlenie.stroki_svodki (его берёт сводка владельцу) отдаёт красную строку сверки; зелёная и незаведённая сверка сводку не меняют."""
    sys.path.insert(0, str(Path(__file__).parent))
    from test_ad2_dostavka import aktivnaya
    import store
    import vosstanovlenie as vs
    monkeypatch.setenv("AD2_VNESHNIJ", str(tmp_path / "vneshnij.json"))
    monkeypatch.setenv("AD2_SBOI", str(tmp_path / "sboi.jsonl"))
    akt, _ = aktivnaya(tmp_path)
    ot = "2026-12-18T00:00:00+00:00"
    with store.tx(akt, True) as c:
        assert not [x for x in vs.stroki_svodki(c, ot) if "AD2" in x and "кодом" in x]
    sha = s.kommit()
    s.sobrat(sha)
    s.vklyuchit(sha, now=datetime.now(timezone.utc) - timedelta(days=1))
    C.vypolnit(datetime.now(timezone.utc), perekl=None)                                                       # отпечатков нет → красное
    with store.tx(akt, True) as c:
        assert [x for x in vs.stroki_svodki(c, ot) if x.startswith("🔴 AD2: сводка, сторож и будильник работают не одним кодом")]
    s.vse_iz(sha, datetime.now(timezone.utc))
    C.vypolnit(datetime.now(timezone.utc), perekl=None)
    with store.tx(akt, True) as c:
        assert not [x for x in vs.stroki_svodki(c, ot) if "кодом" in x]


# ───────────────────────── выпуск из настоящего репо (приёмка c6, Z140) ─────────────────────────

PROBA_VYPUSKA = r"""
import importlib, json, os, sys
ad2 = sys.argv[1]
sys.path[:0] = [os.path.join(ad2, "db"), ad2]
itog = dict(import_oshibki={}, chtenie={})
for f in sorted(os.listdir(ad2)):
    if f.endswith(".py") and f not in ("rabochie_povtor_uzel.py",):                     # часть для узла: код идёт по ssh через stdin с OT/DO/UZEL, отдельно не импортируется
        try:
            importlib.import_module(f[:-3])
        except BaseException as e:
            itog["import_oshibki"][f] = type(e).__name__ + ": " + str(e)[:160]
import nablyudeniya as nab, vykladka as vk
from datetime import datetime, timezone
os.environ.pop("AD2_BEZ_SETI", None)
listing = {"items": [{"name": "g-a", "current_state": {"status": "running", "instance_status_counts": {"running_count": 2}}}]}
r = nab.salad_gruppy(klyuch="k", fetch=lambda k: listing)
itog["chtenie"]["salad"] = {k: v for k, v in (r or {}).items() if k != "sek"}
os.environ["HOME"] = os.path.join(ad2, "net-doma")                      # ключа Clore нет: сеть не нужна, но код clore_api должен загрузиться
nab.clore_zakazy()
itog["chtenie"]["clore_kod"] = "clore_api" in sys.modules
os.environ["AD2_VYKLADKA"] = os.path.join(ad2, "net-takoj-vykladki.json")
itog["chtenie"]["vykladka"] = vk.stroka_svodki(datetime.now(timezone.utc))
itog["chtenie"]["moduli"] = sorted(m for m in ("ci_status", "salad_live", "holder_registry", "salad_ceiling", "kit_driver", "clore_api", "remlab_tmp") if m in sys.modules)
import scenarii2
itog["chtenie"]["zhivoy"] = scenarii2.zhivoy_iz_repo.__name__ and bool(importlib.import_module("zhivoy"))
print("ITOG" + json.dumps(itog, ensure_ascii=False))
"""


def proba_vypuska(s, sha, uberi=None):
    """Собрать выпуск из настоящего репо (vetka="") и в отдельном процессе импортировать все модули AD2 и вызвать три чтения без сети."""
    put, _ = V.sobrat(sha, str(ROOT), str(s.vyp), vetka="", now=T0)
    if uberi:
        for rel in uberi:
            f = Path(put) / rel
            os.chmod(f.parent, 0o755)
            os.chmod(f, 0o644)
            f.unlink()
    env = dict(os.environ, AD2_SOSTOYANIE=str(s.sost), PYTHONDONTWRITEBYTECODE="1", AD2_TRANSPORT="/net-takoj-papki/*.jsonl")
    for k in ("AD2_SBOI", "AD2_RESHENIYA", "AD2_SCHETCHIKI", "AD2_SOSTAV", "AD2_BEZ_SETI", "SALAD_API_KEY"):
        env.pop(k, None)
    r = subprocess.run([sys.executable, "-c", PROBA_VYPUSKA, os.path.join(put, "tools", "direktor", "ad2")], capture_output=True, text=True, env=env, cwd=str(s.tmp), timeout=240)
    assert "ITOG" in r.stdout, (r.stdout[-600:], r.stderr[-600:])
    return V.chitat_manifest(put), json.loads(r.stdout.split("ITOG", 1)[1])


def test_vypusk_iz_nastoyashchego_repo_vidit_clore_salad_vykladku_i_zhivoy(s):
    """Выпуск несёт не только tools/direktor, но и код, который AD2 берёт по пути (ops, scout/salad, scout/clore): всё импортируется, три чтения идут без сети."""
    sha = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    m, itog = proba_vypuska(s, sha)
    assert itog["import_oshibki"] == {}, itog["import_oshibki"]
    assert itog["chtenie"]["salad"] == dict(mashin=2, grupp=1, gruppy=["g-a"]), itog["chtenie"]            # не «код чтения Salad не загрузился»
    assert itog["chtenie"]["clore_kod"] is True
    assert not (itog["chtenie"]["vykladka"] or "").startswith("🚀 Выкладка: ? строка не собрана") and itog["chtenie"]["zhivoy"] is True
    assert {"ci_status", "salad_live", "holder_registry", "salad_ceiling", "clore_api"} <= set(itog["chtenie"]["moduli"])
    for rel in ("tools/ops/ci_status.py", "tools/ops/salad_live.py", "tools/ops/zhivoy.py", "tools/scout/clore/clore_api.py", "tools/scout/salad/salad_ceiling.py", "tools/scout/remlab_tmp.py"):
        assert rel in m["vneshnie"] and rel in m["fajly"], rel                                                  # список внешнего кода — в манифесте
    assert not [x for x in m["vneshnie"] if "/tests/" in x or x.count("/") > 3 and not x.startswith("tools/scout/")]


def test_porcha_v_vypuske_net_papki_ops_krasnyj_test(s):
    """Выпуск без нужного файла «слепой»: тест это ловит (то, что c6 увидел в сборке слитого дерева)."""
    sha = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    try:
        _, itog = proba_vypuska(s, sha, uberi=["tools/ops/salad_live.py", "tools/ops/ci_status.py"])
    except AssertionError:
        return                                                                                                  # модуль vykladka не импортируется совсем — тоже красное
    assert itog["import_oshibki"] or itog["chtenie"]["salad"].get("prichina") == "код чтения Salad не загрузился"
