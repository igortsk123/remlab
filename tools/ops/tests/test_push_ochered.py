"""Z76 п. 6 плана «простой и проблемы суток» (23.12): очередь пушей директора в файле — tools/direktor/push_ochered.py.
Что проверяем: CI краснеет посреди пачки — ветки остаются в очереди и уходят после зелёного (не выпадают); конфликт — отдельный статус и не повторяется сам;
перезапуск не теряет очередь; ждать PID можно не себя и не предка; нагрузка — память, диск, процессы в D, load (свободный слот сам по себе не показатель).
Сеть, git и push — подставные функции (сторож CI, rebase, push-direktora.sh не запускаются), настоящий только файл очереди и /proc."""
import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import push_ochered as PO  # noqa: E402


@pytest.fixture
def och(tmp_path):
    return PO.Ochered(str(tmp_path / 'o.json'))


def kon(spisok):
    """CI по очереди ответов: последний повторяется."""
    it = iter(spisok)
    last = []

    def f():
        try:
            last[:] = [next(it)]
        except StopIteration:
            pass
        return last[0]
    return f


class Hod:
    """Подставные rebase/push/sleep: журнал вызовов; push отвечает по очереди кодов на папку."""

    def __init__(self, kody=None, rebase=None):
        self.kody = {k: list(v) for k, v in (kody or {}).items()}
        self.rebase_otv = rebase or {}
        self.vyzovy, self.pushi, self.sny, self.snimki = [], [], [], []
        self.och = None

    def rebase(self, wt):
        self.vyzovy.append(('rebase', os.path.basename(wt)))
        return self.rebase_otv.get(os.path.basename(wt), True)

    def push(self, wt, chinka):
        n = os.path.basename(wt)
        self.pushi.append(n)
        k = self.kody.get(n)
        if k:
            rc = k.pop(0) if len(k) > 1 else k[0]
            return (rc[0], rc[1]) if isinstance(rc, tuple) else (rc, '')
        return 0, ''

    def sleep(self, s):
        self.sny.append(s)
        if self.och is not None:
            self.snimki.append({os.path.basename(z['wt']): z['status'] for z in self.och.zapisi()})


def start(och, hod, ci, **kw):
    hod.och = och
    t = iter(range(10 ** 6))
    return PO.idti(och, ci=ci, nagruzka=kw.pop('nagruzka', lambda: None), rebase=hod.rebase, push=hod.push, sleep=hod.sleep, chasy=lambda: next(t) * 60, **kw)


def statusy(och):
    return {os.path.basename(z['wt']): z['status'] for z in och.zapisi()}


# ── ход очереди ──

def test_zelenyj_ci_vse_ushlo_po_poryadku(och):
    for n in 'abc':
        och.dobavit(f'/w/{n}')
    h = Hod()
    start(och, h, kon(['zelenyj']))
    assert h.pushi == ['a', 'b', 'c'] and set(statusy(och).values()) == {PO.USHLO}


def test_ci_krasneet_posredi_pachki_vetki_ne_vypadayut(och):
    """a ушла на зелёном; потом CI красный: b и c ОСТАЮТСЯ в очереди (zhdet_ci), после зелёного уходят по порядку. Раньше цепочка роняла их молча."""
    for n in 'abc':
        och.dobavit(f'/w/{n}')
    h = Hod()
    start(och, h, kon(['zelenyj', 'krasnyj', 'krasnyj', 'krasnyj', 'zelenyj']))
    assert h.pushi == ['a', 'b', 'c'] and set(statusy(och).values()) == {PO.USHLO}
    assert h.sny == [150] * 3                                                                 # ждали зелёного три проверки подряд
    assert all(s['b'] == PO.ZHDET_CI and s['c'] == PO.ZHDET_CI and s['a'] == PO.USHLO for s in h.snimki)   # в простое видны как «ждёт CI», а не пропали


def test_push_direktora_vernul_7_vetka_vozvrashchaetsya_i_povtoryaetsya(och):
    och.dobavit('/w/a')
    h = Hod(kody={'a': [7, 0]})                                                                          # CI покраснел между проверкой и пушем
    start(och, h, kon(['zelenyj']))
    assert h.pushi == ['a', 'a'] and statusy(och) == {'a': PO.USHLO}
    assert och.zapisi()[0]['popytok'] == 1                                                               # красный CI попыткой не считается


# ── пуш — только через push-direktora.sh (r4, вторая обязательная: тест должен ловить пуш мимо него) ──

class Zapis:
    """Подставной subprocess.run: пишет argv и env, ничего не запускает."""

    def __init__(self):
        self.vyzovy = []

    def __call__(self, argv, **kw):
        self.vyzovy.append((list(argv), kw.get('env')))
        return subprocess.CompletedProcess(argv, 0, stdout='ok', stderr='')


def test_push_idet_tolko_cherez_push_direktora_sh(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))                                                            # журнал пуша пишется в ~/remlab-logs — не в настоящий
    (tmp_path / 'remlab-logs').mkdir()
    for chinka in (False, True):
        z = Zapis()
        assert PO.push_po_umolchaniyu('/w/a', chinka, run=z) == (0, 'ok')
        assert len(z.vyzovy) == 1
        argv, env = z.vyzovy[0]
        assert argv == ['bash', str(tmp_path / 'remlab-logs' / 'push-direktora.sh'), '/w/a'], f'пуш мимо push-direktora.sh: {argv}'
        assert not any(a in ('push', '--no-verify', '--force', '-f') for a in argv)
        assert (env.get('CHINKA_CI') == '1') is chinka


def test_ni_odin_vyzov_ochered_ne_delaet_git_push(tmp_path, monkeypatch):
    """Прогоняем ВСЕ подставляемые по умолчанию шаги очереди (CI, rebase, push) через запись вызовов: среди них нет `git … push`, `--no-verify`, `--force`."""
    monkeypatch.setenv('HOME', str(tmp_path))
    (tmp_path / 'remlab-logs').mkdir()
    z = Zapis()
    PO.ci_po_umolchaniyu(run=z)
    PO.rebase_po_umolchaniyu('/w/a', run=z)
    PO.push_po_umolchaniyu('/w/a', False, run=z)
    argvy = [a for a, _ in z.vyzovy]
    assert len(argvy) == 4                                                                               # CI, fetch, rebase, push-direktora.sh
    for a in argvy:
        assert not ('git' in a and 'push' in a), f'очередь пушит сама, мимо push-direktora.sh: {a}'
        assert '--no-verify' not in a and '--force' not in a and '--force-with-lease' not in a
    assert sum(1 for a in argvy if a[0] == 'bash' and a[1].endswith('push-direktora.sh')) == 1


def test_idti_po_umolchaniyu_pushit_cherez_push_direktora_sh():
    """Подмена умолчания (idti(push=…) по умолчанию → что-то своё) краснит тест: умолчание — именно функция, что зовёт push-direktora.sh."""
    assert PO.idti.__kwdefaults__['push'] is PO.push_po_umolchaniyu
    assert PO.idti.__kwdefaults__['rebase'] is PO.rebase_po_umolchaniyu
    assert PO.PUSH_SH.endswith('push-direktora.sh')


def _bez_dokstrok(drevo):
    """Все узлы дерева, кроме строк-документации (в них слова «git push» — пояснение, не команда)."""
    import ast
    dok = {id(u.value) for u in ast.walk(drevo) if isinstance(u, ast.Expr) and isinstance(u.value, ast.Constant) and isinstance(u.value.value, str)}
    return [u for u in ast.walk(drevo) if id(u) not in dok]


def test_v_kode_ocheredi_net_git_push_ni_strokoj_ni_spiskom_ni_pryamym_vyzovom():
    """Страж по тексту push_ochered.py (r4: git push СТРОКОЙ с shell=True или списком без слова git прежний страж пропускал):
    1) ни одна строка-константа (в т. ч. куски f-строк) не содержит «git … push», «--no-verify», «--force», «--delete», «+refs», «push origin»;
    2) ни один список/кортеж аргументов не содержит слова «push» отдельным элементом;
    3) нет «shell=»;
    4) нет прямых вызовов процессов мимо подставляемого «run»: «subprocess.<что угодно>(…)», «os.system/popen/exec*/spawn*»."""
    import ast
    import re
    drevo = ast.parse((ROOT / 'tools' / 'direktor' / 'push_ochered.py').read_text(encoding='utf-8'))
    rx = re.compile(r'\bgit\b.*\bpush\b|--no-verify|--force|--delete|\+refs|\bpush\s+origin\b')
    plokho = []
    for u in _bez_dokstrok(drevo):
        if isinstance(u, ast.Constant) and isinstance(u.value, str) and rx.search(u.value):
            plokho.append((u.lineno, 'строка', u.value[:80]))
        if isinstance(u, (ast.List, ast.Tuple)) and any(isinstance(e, ast.Constant) and e.value == 'push' for e in u.elts):
            plokho.append((u.lineno, 'список с push', None))
        if isinstance(u, ast.keyword) and u.arg == 'shell':
            plokho.append((getattr(u.value, 'lineno', 0), 'shell=', None))
        if isinstance(u, ast.Call) and isinstance(u.func, ast.Attribute) and isinstance(u.func.value, ast.Name):
            if (u.func.value.id == 'subprocess') or (u.func.value.id == 'os' and re.match(r'(system|popen|exec|spawn|posix_spawn)', u.func.attr)):
                plokho.append((u.lineno, 'прямой вызов процесса', u.func.value.id + '.' + u.func.attr))
    assert not plokho, f'пуш или процесс мимо push-direktora.sh/подставляемого run: {plokho}'


def test_pauzy_zakrepleny_znacheniem():
    """r4: без этого POVTOR_CI_S = 0 или 1 проходили (тесты сверяли паузу с самой константой). Менять значение — осознанно, вместе с этим тестом."""
    assert PO.POVTOR_CI_S == 150 and PO.POVTOR_NAGRUZKI_S == 300
    assert PO.MAKS_POPYTOK_PUSHA == 2


def test_posle_koda_7_est_pauza(och):
    """r4, CHANGES REQUIRED: страж очереди видит «зелёный», push-direktora.sh отвечает 7 — раньше круг шёл без сна (40 пушей за 40 кругов, 0 пауз)."""
    och.dobavit('/w/a')
    h = Hod(kody={'a': [7, 7, 0]})
    start(och, h, kon(['zelenyj']))
    assert h.pushi == ['a', 'a', 'a'] and h.sny == [150] * 2


def test_zelenyj_ci_i_vechnyj_kod_7_ne_krutitsya_bez_sna(och):
    """Часы идут от сна и по секунде от каждого запроса (без сна цикл всё равно кончится по сроку, а не повиснет): за час при паузе 150 с — не больше 25 пушей, не сотни."""
    och.dobavit('/w/a')
    t = [0.0]
    h = Hod(kody={'a': [7]})
    h.och = och
    h.sleep = lambda s: t.__setitem__(0, t[0] + s)

    def chasy():
        t[0] += 1
        return t[0]
    PO.idti(och, ci=kon(['zelenyj']), nagruzka=lambda: None, rebase=h.rebase, push=h.push, sleep=h.sleep, chasy=chasy, chasov=1.0, vyvod=lambda *a: None)
    assert 1 <= len(h.pushi) <= 3600 // 150 + 1, f'{len(h.pushi)} пушей за час — очередь крутится без паузы'
    assert statusy(och) == {'a': PO.ZHDET_CI}                                                            # ветка осталась в очереди, не выпала


def test_chinka_idet_poverh_krasnogo_ostalnye_zhdut(och):
    och.dobavit('/w/a')
    och.dobavit('/w/fix', chinka=True)
    h = Hod()
    start(och, h, kon(['krasnyj']), chasov=0.05)                                                         # 3 минуты бюджета, шаг часов — минута
    assert h.pushi == ['fix'] and statusy(och) == {'a': PO.ZHDET_CI, 'fix': PO.USHLO}                    # a осталась в очереди, не выпала


def test_neizvestnyj_ci_tozhe_zhdyom(och):
    och.dobavit('/w/a')
    h = Hod()
    start(och, h, kon(['neizvestno', 'zelenyj']))
    assert h.pushi == ['a'] and h.sny == [150]


def test_konflikt_otdelnyj_status_ne_povtoryaetsya_ostalnye_idut(och):
    for n in 'abc':
        och.dobavit(f'/w/{n}')
    h = Hod(rebase={'b': False})
    start(och, h, kon(['zelenyj']))
    assert statusy(och) == {'a': PO.USHLO, 'b': PO.KONFLIKT, 'c': PO.USHLO}
    assert h.vyzovy.count(('rebase', 'b')) == 1                                                          # повторно сам не берётся
    assert len(PO.trebuet_ruki(och)) == 1 and PO.trebuet_ruki(och)[0].startswith('b: konflikt')
    start(och, Hod(rebase={'b': False}), kon(['zelenyj']))                                                # второй запуск очереди его не трогает
    assert statusy(och)['b'] == PO.KONFLIKT


def test_prepush_ne_chist_i_metki_konflikta_trebuyut_ruki(och):
    och.dobavit('/w/a')
    och.dobavit('/w/b')
    start(och, Hod(kody={'a': [4], 'b': [3]}), kon(['zelenyj']))
    assert statusy(och) == {'a': PO.NE_CHIST, 'b': PO.KONFLIKT} and len(PO.trebuet_ruki(och)) == 2


def test_push_ne_proshel_odin_povtor_potom_ostayotsya_v_spiske(och):
    och.dobavit('/w/a')
    och.dobavit('/w/b')
    h = Hod(kody={'a': [5, 0], 'b': [5, 5]})
    start(och, h, kon(['zelenyj']))
    assert statusy(och) == {'a': PO.USHLO, 'b': PO.NE_PROSHEL} and h.pushi.count('b') == 2 and PO.trebuet_ruki(och)[0].startswith('b: ne_proshel')


def test_otkaz_po_nagruzke_posle_prepush_povtor(och):
    och.dobavit('/w/a')
    h = Hod(kody={'a': [(4, 'НАГРУЗКА 30 > 24 — пуш будет идти часами\n' + 'ps…\n' * 200), 0]})
    start(och, h, kon(['zelenyj']))
    assert statusy(och) == {'a': PO.USHLO} and 300 in h.sny


def test_nagruzka_do_pusha_zhdyom_zapis_ostayotsya(och):
    och.dobavit('/w/a')
    otv = iter(['памяти свободно 1,0 ГБ < 3', 'диск занят', None])
    h = Hod()
    start(och, h, kon(['zelenyj']), nagruzka=lambda: next(otv))
    assert h.pushi == ['a'] and h.sny == [300] * 2 and all(s['a'] == PO.NAGRUZKA for s in h.snimki)


def test_srok_vyshel_ochered_ostayotsya_v_fajle(och):
    och.dobavit('/w/a')
    vyv = []
    start(och, Hod(), kon(['krasnyj']), chasov=0.02, vyvod=vyv.append)
    assert statusy(och) == {'a': PO.ZHDET_CI} and 'срок' in vyv[0] and 'a' in vyv[0]


# ── перезапуск ──

def test_perezapusk_ne_teryaet_ochered(och, tmp_path):
    """Процесс очереди оборвался посреди пуша (запись осталась «v_rabote»); новый процесс читает файл: a — снова в очереди, b и c на месте, всё уходит."""
    for n in 'abc':
        och.dobavit(f'/w/{n}')

    def upal(wt, chinka):
        raise RuntimeError('процесс убит')
    with pytest.raises(RuntimeError):
        PO.idti(och, ci=kon(['zelenyj']), nagruzka=lambda: None, rebase=lambda w: True, push=upal, sleep=lambda s: None)
    assert statusy(och) == {'a': PO.V_RABOTE, 'b': PO.ZHDAT, 'c': PO.ZHDAT}
    och2 = PO.Ochered(str(tmp_path / 'o.json'))                                                          # «новый процесс»: только файл
    h = Hod()
    start(och2, h, kon(['zelenyj']))
    assert h.pushi == ['a', 'b', 'c'] and set(statusy(och2).values()) == {PO.USHLO}


def test_fajl_ochered_cel_i_poreshchen(och, tmp_path):
    p = tmp_path / 'o.json'
    assert och.zapisi() == []                                                                            # нет файла
    och.dobavit('/w/a')
    assert json.loads(p.read_text(encoding='utf-8'))['zapisi'][0]['wt'] == '/w/a'
    assert [x for x in os.listdir(tmp_path) if x.startswith('.po-')] == []                               # временных файлов не остаётся
    p.write_text('{оборванный', encoding='utf-8')
    assert och.zapisi() == []                                                                            # испорченный файл — пусто, не падение


def test_dobavit_ne_dubliruet_i_stavit_zanovo_posle_pravki(och):
    assert och.dobavit('/w/a') is True and och.dobavit('/w/a') is False
    och.otmetit(os.path.abspath('/w/a'), PO.KONFLIKT, 'x')
    assert och.dobavit('/w/a') is False and statusy(och) == {'a': PO.ZHDAT} and len(och.zapisi()) == 1
    och.snyat('/w/a')
    assert och.zapisi() == []


def test_vtoroj_zapusk_idti_tolko_dopisyvaet(och, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('PUSH_OCHERED', str(tmp_path / 'o.json'))
    with open(str(tmp_path / 'o.json') + '.run', 'a') as run:
        fcntl.flock(run, fcntl.LOCK_EX | fcntl.LOCK_NB)                                                  # «первый процесс» держит замок запуска
        assert PO.main(['idti']) == 0
    assert 'уже идёт' in capsys.readouterr().out


# ── ожидание PID ──

def test_ne_zhdat_sebya_i_predkov():
    ok, pochemu = PO.mozhno_zhdat(os.getpid())
    assert not ok and 'сам процесс' in pochemu                                                           # pgrep -f нашёл свою же команду — теперь отказ
    ok, pochemu = PO.mozhno_zhdat(os.getppid())
    assert not ok and 'предок' in pochemu                                                                # родитель (shell/pytest) нас ждёт — ждать его вечно
    assert not PO.mozhno_zhdat(0)[0]
    chuzhoj = subprocess.Popen(['sleep', '1'])
    try:
        assert PO.mozhno_zhdat(chuzhoj.pid) == (True, '')                                                # посторонний живой процесс — ждать можно
    finally:
        chuzhoj.wait()


def test_predki_po_stat_imya_so_skobkami_i_probelami():
    tab = {100: '100 (bash (x) y) S 50 100 100', 50: '50 (sshd) S 7 50 50', 7: '7 (systemd) S 1 7 7', 1: '1 (init) S 0 1 1'}
    assert PO.predki(100, stat=lambda p: tab[p]) == {50, 7, 1}
    assert PO.mozhno_zhdat(7, svoj=100, predki_={50, 7, 1})[0] is False and PO.mozhno_zhdat(999, svoj=100, predki_={50, 7, 1})[0] is True


def test_cli_ne_zhdyot_sebya(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('PUSH_OCHERED', str(tmp_path / 'o.json'))
    assert PO.main(['idti', '--zhdat-pid', str(os.getpid())]) == 1 and 'сам процесс' in capsys.readouterr().err


def test_zhdat_pid_konchaet_kogda_process_umer():
    zhiv = iter([True, True, False])
    sny = []
    PO.zhdat_pid(4242, sleep=sny.append, zhiv=lambda p: next(zhiv))
    assert sny == [15, 15]


# ── нагрузка ──

MEM_OK = 'MemTotal: 20971520 kB\nMemAvailable:    9437184 kB\n'          # 9 ГБ
PSI_OK = 'some avg10=1.20 avg60=0.50 avg300=0.10 total=1\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n'


def test_nagruzka_po_pamyati_diskam_processam_i_load():
    ok = PO.razobrat_nagruzku(MEM_OK, PSI_OK, '3.10 2.0 1.0 1/200 999', 2)
    assert ok is None
    assert 'памяти свободно 1.0 ГБ' in PO.razobrat_nagruzku('MemAvailable: 1048576 kB', PSI_OK, '1 1 1', 0)             # слот свободен, памяти нет
    assert 'диск занят' in PO.razobrat_nagruzku(MEM_OK, 'some avg10=55.00 avg60=1 avg300=1 total=1', '1 1 1', 0)         # load низкий, а диск стоит
    assert '91 процессов ждут диск' in PO.razobrat_nagruzku(MEM_OK, PSI_OK, '1 1 1', 91)                                  # пик 22.12
    assert 'load 30 > 24' in PO.razobrat_nagruzku(MEM_OK, PSI_OK, '30.00 20 10 1/1 1', 0)
    assert PO.razobrat_nagruzku('', '', '', None) is None                                                                  # нечего читать — не отказ


def test_nagruzka_seichas_chitaet_nastoyashchij_proc():
    r = PO.nagruzka_seichas()
    assert r is None or isinstance(r, str)                  # на любой машине отвечает без падения
    assert PO.schet_d() >= 0


# ── Z172-n5 (шаг 7 плана Astra): целевая ветка доставки — REMLAB_VETKA; по умолчанию main, с test сдача идёт ТОЛЬКО в test ──
import vetka as VK  # noqa: E402


def _git(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, check=True,
                          env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')).stdout.strip()


@pytest.fixture
def dve_vetki(tmp_path):
    """origin с main (A) и test (A→T); копия `w` на ветке `rab` (A→R). → (копия, SHA R, SHA T)."""
    org = tmp_path / 'org.git'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(org)], check=True)
    w = tmp_path / 'w'
    subprocess.run(['git', 'clone', '-q', str(org), str(w)], check=True, capture_output=True)
    (w / 'a').write_text('a\n'); _git(w, 'add', '.'); _git(w, 'commit', '-qm', 'A'); _git(w, 'push', '-q', 'origin', 'HEAD:main')
    _git(w, 'checkout', '-qb', 'test'); (w / 't').write_text('t\n'); _git(w, 'add', '.'); _git(w, 'commit', '-qm', 'T'); _git(w, 'push', '-q', 'origin', 'HEAD:test')
    t = _git(w, 'rev-parse', 'HEAD')
    _git(w, 'checkout', '-q', 'main'); _git(w, 'checkout', '-qb', 'rab'); (w / 'r').write_text('r\n'); _git(w, 'add', '.'); _git(w, 'commit', '-qm', 'R')
    return w, _git(w, 'rev-parse', 'HEAD'), t


def test_vetka_po_umolchaniyu_main_i_proverka_imeni(monkeypatch):
    monkeypatch.delenv('REMLAB_VETKA', raising=False)
    assert VK.vetka() == 'main' and VK.origin() == 'origin/main'
    assert VK.origin({'REMLAB_VETKA': 'test'}) == 'origin/test'
    for plohoe in ('x; rm -rf /', '../main', 'a b', '-v', 'test/', 'x.lock', 'a' * 70):
        with pytest.raises(ValueError):
            VK.vetka({'REMLAB_VETKA': plohoe})


def test_vetka_rebase_i_ushlo_idut_po_vybrannoj_vetke(dve_vetki, monkeypatch):
    w, r, t = dve_vetki
    for k, v in (('GIT_AUTHOR_NAME', 't'), ('GIT_AUTHOR_EMAIL', 't@t'), ('GIT_COMMITTER_NAME', 't'), ('GIT_COMMITTER_EMAIL', 't@t')):
        monkeypatch.setenv(k, v)                                          # rebase переписывает коммит — нужна личность
    monkeypatch.delenv('REMLAB_VETKA', raising=False)
    assert PO.rebase_po_umolchaniyu(str(w)) is True                     # main: R поверх A, T в истории нет
    assert _git(w, 'rev-list', '--count', 'HEAD').isdigit() and not (w / 't').exists()
    _git(w, 'reset', '-q', '--hard', r)
    monkeypatch.setenv('REMLAB_VETKA', 'test')
    assert PO.rebase_po_umolchaniyu(str(w)) is True                     # test: R поверх T — файл t появился
    assert (w / 't').exists() and _git(w, 'merge-base', '--is-ancestor', t, 'HEAD') == ''


def test_vetka_ushlo_tolko_esli_sha_v_tselevoj_vetke(dve_vetki, monkeypatch):
    w, r, t = dve_vetki
    _git(w, 'push', '-q', 'origin', 'HEAD:refs/heads/test2')            # ещё одна ветка: R в origin есть, но не в main и не в test
    monkeypatch.setenv('REMLAB_VETKA', 'test')
    assert PO.v_origin_main(str(w), t) is True                          # T — в test
    assert PO.v_origin_main(str(w), r) is False                         # R лежит в test2 — «ушло» не пишем
    monkeypatch.setenv('REMLAB_VETKA', 'main')
    assert PO.v_origin_main(str(w), t) is False                         # T в test, в main его нет
    _git(w, 'push', '-q', 'origin', 'HEAD:main')
    assert PO.v_origin_main(str(w), r) is True


def test_vetka_plohoe_imya_ochered_otkazyvaet_srazu(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('REMLAB_VETKA', 'x; rm -rf /')
    monkeypatch.setenv('PUSH_OCHERED', str(tmp_path / 'o.json'))
    assert PO.main(['status']) == 2 and 'REMLAB_VETKA' in capsys.readouterr().err
    assert not (tmp_path / 'o.json').exists()


def test_vetka_push_direktora_po_umolchaniyu_main_i_otkaz_plohogo_imeni(tmp_path):
    bin_ = ROOT / 'tools' / 'direktor' / 'bin' / 'push-direktora.sh'
    s = bin_.read_text(encoding='utf-8')
    assert 'VETKA=${REMLAB_VETKA:-main}' in s and 'git push origin "HEAD:$VETKA"' in s and '--base "origin/$VETKA"' in s
    assert 'HEAD:main' not in s.replace('HEAD:$VETKA', ''), 'в push остался жёсткий main'
    for plohoe in ('a b', '../x', 'x;y'):
        r = subprocess.run(['bash', str(bin_), str(tmp_path)], capture_output=True, text=True, timeout=60,
                           env={**os.environ, 'REMLAB_VETKA': plohoe, 'TMPDIR_PUSH': str(tmp_path / 'tmp'), 'PUSH_NAGRUZKA_OK': '1', 'PUSH_SUHO': '1'})
        assert r.returncode == 2 and 'недопустимое имя ветки' in r.stdout, (plohoe, r.stdout[-200:])
