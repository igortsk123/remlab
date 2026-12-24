"""Вход по редакции TG (`tools/direktor/vhod_redakcii.py`, очередь 4 плана Astra-2, шаг 3): правка закрытого слова требует нового разбора, открытое слово не пропадает за хвостом 800 КБ,
«разобрано» без НЕ-ЗАДАЧИ — список директору, сутки в тени. Сети нет: ssh подставляется."""
import hashlib
import io
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import kto as KTO  # noqa: E402
import vhod_redakcii as VR  # noqa: E402
import zhurnal_vhod as V  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
S_TS = '2026-12-23T20:00:00Z'
DT = 'KLYUCH'
MASH = {m: KTO.Mashina(f'u@{m}', '0.0.0.0', f'{m}:tg') for m in ('pakardev', 'common', 'algor')}
BOT = 'tg-remlab'


def msg(i, ts, nachalo='слово', bot=BOT, **kw):
    return dict(t='msg', bot=bot, id=i, ts=ts, nachalo=nachalo, **kw)


def zk(i, ts, adres, bot=BOT):
    return dict(t='zakryt', bot=bot, id=i, ts=ts, adres=adres)


def stroka(e):
    return json.dumps(e, ensure_ascii=False) + '\n'


class Set:
    """Файлы журналов владельца трёх машин (байты); ssh-команды чтения разбираются по тексту: старое `tail -c N` и новое `echo RAZMER…; tail -c +K`."""

    def __init__(self, **zhurnaly):
        self.f = {m: ''.join(stroka(e) for e in zhurnaly.get(m, [])).encode('utf-8') for m in MASH}
        self.upavshie = set()
        self.zvano = []
        self.inode = {m: 100 for m in MASH}

    def zamenit_fajl(self, m, *sobytiya):
        """Журнал подменён новым файлом (другой inode)."""
        self.f[m] = ''.join(stroka(e) for e in sobytiya).encode('utf-8')
        self.inode[m] += 1

    def perepisat_na_meste(self, m, b):
        """Тот же файл (тот же inode), содержимое заменено (длина — как у вызывающего)."""
        self.f[m] = b

    def dobavit(self, m, *sobytiya, syroe=''):
        self.f[m] += ''.join(stroka(e) for e in sobytiya).encode('utf-8') + syroe.encode('utf-8')

    def __call__(self, cmd, **kw):
        host, sh = cmd[-2].split('@')[1], cmd[-1]
        self.zvano.append((host, sh))
        r = type('R', (), {})()
        r.stderr, r.stdout, r.returncode = '', '', 0
        if host in self.upavshie:
            r.returncode, r.stderr = 255, 'ssh: connect timed out'
            return r
        b = self.f[host]
        if 'RAZMER=' in sh:
            a, n = (int(x) for x in re.search(r'tail -c \+(\d+) \$F \| head -c (\d+)', sh).groups())
            k = int(re.search(r'tail -c \+(\d+) \$F$', sh)[1])
            r.stdout = f'RAZMER={len(b)}\nINODE={self.inode[host]}\nKONEC={hashlib.sha1(b[a - 1:a - 1 + n]).hexdigest()[:16]}\n' + b[k - 1:].decode('utf-8')
        else:
            r.stdout = b[-int(re.search(r'tail -c (\d+)', sh)[1]):].decode('utf-8', 'replace')
        return r


def sost(tmp_path, *komandy):
    d = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, NOW)
    for cmd, a in komandy:
        ZZ.vypolnit(cmd, dict(dt=DT, **a), d, NOW)
    return ZZ.sostoyanie(d)[0]


def prochitat(s, now=NOW, kesh=None):
    kesh = kesh if kesh is not None else dict(mashiny={})
    ned = VR.chitat(tuple(MASH), kesh, now, s, MASH)
    return kesh, ned, VR.vhody_iz_keshi(kesh, tuple(MASH))


def test_правка_закрытого_слова_требует_одного_нового_разбора_первое_решение_остаётся(tmp_path):
    s = Set(common=[msg(5159, '2026-12-23T21:00:00Z'), zk(5159, '2026-12-23T21:05:00Z', 'задача Z1'), msg(5159, '2026-12-24T10:00:00Z', 'слово, поправленное')])
    st = sost(tmp_path / 'a', ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5159/0')))
    _, ned, v = prochitat(s)
    sv = VR.sverka(st, v, S_TS, NOW)
    assert ned == {} and sv['zakryt'] == []                                                 # решение редакции 0 правку НЕ закрывает
    assert len(sv['ne_razobrano']) == 1 and sv['ne_razobrano'][0]['klyuch'] == 'common/tg-remlab/5159/1' and sv['ne_razobrano'][0]['redakciya'] == 1
    assert sv['ne_razobrano'][0]['vozrast_min'] == 120 and st['z']['Z1']['tg'] == ['common/tg-remlab/5159/0']          # первое решение на месте
    st = sost(tmp_path / 'b', ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5159/0')), ('novaya', dict(Z='Z2', id='b', ver=0, tekst='правка', tg='common/tg-remlab/5159/1')))
    sv = VR.sverka(st, v, S_TS, NOW)
    assert sv['ne_razobrano'] == [] and sv['zakryt'] == [('common/tg-remlab/5159/1', 'задача Z2')]                       # ровно один новый разбор — строка закрывается им


def test_закрытие_старой_редакции_правку_не_закрывает_и_повтор_старой_команды_тоже(tmp_path):
    km = dict(smeshenie=0, rows={})
    VR.sloit(km, stroka(msg(1, '2026-12-23T21:00:00Z')) + stroka(msg(1, '2026-12-24T09:00:00Z', 'правка', rev=1)) + stroka(dict(zk(1, '2026-12-24T09:05:00Z', 'задача Z1'), rev=0)))
    revs = km['rows'][f'{BOT}|1']['revs']
    assert [(r['rev'], r['adres']) for r in revs] == [(0, 'задача Z1'), (1, None)]            # директор видел редакцию 0 — правка осталась открытой
    VR.sloit(km, stroka(dict(zk(1, '2026-12-24T09:10:00Z', 'задача Z1'), rev=0)))              # повтор старой команды
    assert revs[1]['adres'] is None
    VR.sloit(km, stroka(dict(zk(1, '2026-12-24T09:20:00Z', 'задача Z2'), rev=1)))
    assert revs[1]['adres'] == 'задача Z2' and revs[0]['adres'] == 'задача Z1'
    VR.sloit(km, stroka(zk(1, '2026-12-24T09:30:00Z', 'разобрано старой командой')))          # закрытие без rev (старая команда) — по-прежнему последней
    assert revs[1]['adres'] == 'разобрано старой командой'
    VR.sloit(km, stroka(dict(zk(1, '2026-12-24T09:40:00Z', 'х'), rev=7)))                      # такой редакции нет — ничего не закрывается
    assert revs[1]['adres'] == 'разобрано старой командой'


def test_привязка_Z_убирает_слово_из_списка_разобрано(tmp_path):
    s = Set(common=[msg(10, '2026-12-23T21:00:00Z'), zk(10, '2026-12-24T01:00:00Z', 'разобрано, ушло в Z7')])
    st = sost(tmp_path / 'a', ('novaya', dict(Z='Z7', id='a', ver=0, tekst='задача А', tg='common/tg-remlab/99/0')))
    assert [x['klyuch'] for x in VR.sverka(st, prochitat(s)[2], S_TS, NOW)['razobrano_spisok']] == ['common/tg-remlab/10']
    st = sost(tmp_path / 'b', ('novaya', dict(Z='Z7', id='a', ver=0, tekst='задача А', tg='common/tg-remlab/10/0')))
    sv = VR.sverka(st, prochitat(s)[2], S_TS, NOW)
    assert sv['razobrano_spisok'] == [] and sv['rashozhdeniya'] == []                          # директор привязал Z сам — решение есть


def test_слово_без_правок_номер_редакции_в_связке_не_сверяется(tmp_path):
    s = Set(common=[msg(5086, '2026-12-23T21:00:00Z')])
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5086/1')))
    sv = VR.sverka(st, prochitat(s)[2], S_TS, NOW)
    assert sv['zakryt'] == [('common/tg-remlab/5086/1', 'задача Z1')] and sv['ne_razobrano'] == []


def test_закрытие_адресом_без_записи_у_правки(tmp_path):
    s = Set(common=[msg(7, '2026-12-23T21:00:00Z'), msg(7, '2026-12-24T09:00:00Z'), zk(7, '2026-12-24T09:30:00Z', 'задача Z1')])
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/7/0')))
    sv = VR.sverka(st, prochitat(s)[2], S_TS, NOW)
    assert [r['vid'] for r in sv['rashozhdeniya']] == ['adres_bez_zapisi'] and 'этой редакции' in sv['rashozhdeniya'][0]['chto']       # закрыли правку чужим решением


def test_открытое_слово_не_пропадает_за_хвостом_800_КБ(tmp_path):
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z', 'открытое слово')])
    kesh, _, v = prochitat(s)
    assert len(VR.sverka(sost(tmp_path / 'a'), v, S_TS, NOW)['ne_razobrano']) == 1
    zapolnitel = [e for i in range(2, 4000) for e in (msg(i, '2026-12-23T22:00:00Z', 'x' * 200), zk(i, '2026-12-23T22:01:00Z', 'разобрано ф'))]
    s.dobavit('common', *zapolnitel)
    assert len(s.f['common']) > 800000
    vh_staroe, _ = V.chitat_vhody(('common',), s, MASH)
    assert ('common', BOT, 1) not in vh_staroe                                                # старое чтение слово уже не видит: ложное «закрыто»
    _, _, v = prochitat(s, kesh=kesh)                                                         # новое — читает только приращение и помнит открытое
    assert [r['klyuch'] for r in VR.sverka(sost(tmp_path / 'c'), v, S_TS, NOW)['ne_razobrano']] == ['common/tg-remlab/1']
    _, _, v2 = prochitat(s)                                                                   # свежий кеш — файл целиком, а не хвост
    assert ('common', BOT, 1) in v2


def test_читается_приращение_и_недописанная_строка_ждёт():
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z')])
    kesh, _, _ = prochitat(s)
    razmer = len(s.f['common'])
    s.dobavit('common', msg(3, '2026-12-23T21:30:00Z'), syroe=stroka(msg(2, '2026-12-23T22:00:00Z'))[:-15])                # целая строка и недописанная: плагин ещё пишет
    _, _, v = prochitat(s, kesh=kesh)
    assert ('common', BOT, 3) in v and ('common', BOT, 2) not in v and kesh['mashiny']['common']['smeshenie'] == razmer + len(stroka(msg(3, '2026-12-23T21:30:00Z')).encode('utf-8'))
    razmer = kesh['mashiny']['common']['smeshenie']
    s.f['common'] += stroka(msg(2, '2026-12-23T22:00:00Z'))[-15:].encode('utf-8')
    _, _, v = prochitat(s, kesh=kesh)
    assert ('common', BOT, 2) in v and kesh['mashiny']['common']['smeshenie'] == len(s.f['common'])
    assert f'tail -c +{razmer + 1} ' in s.zvano[-3][1] or any(f'tail -c +{razmer + 1} ' in c for h, c in s.zvano if h == 'common')          # дочитывается с запомненного места, не весь файл
    s.dobavit('common', syroe=stroka(msg(4, '2026-12-23T23:00:00Z'))[:-10])                # только обрывок строки
    _, _, v = prochitat(s, kesh=kesh)
    assert ('common', BOT, 4) not in v and kesh['mashiny']['common']['smeshenie'] == len(s.f['common']) - len(stroka(msg(4, '2026-12-23T23:00:00Z'))[:-10].encode('utf-8'))
    s.f['common'] += stroka(msg(4, '2026-12-23T23:00:00Z'))[-10:].encode('utf-8')
    assert ('common', BOT, 4) in prochitat(s, kesh=kesh)[2]


def test_файл_стал_короче_читается_заново_и_недоступная_машина_не_меняет_свёртку():
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z'), msg(2, '2026-12-23T21:01:00Z')])
    kesh, _, _ = prochitat(s)
    s.f['common'] = stroka(msg(9, '2026-12-23T23:00:00Z')).encode('utf-8')
    _, _, v = prochitat(s, kesh=kesh)
    assert [k for k in v if k[0] == 'common'] == [('common', BOT, 9)]
    s.upavshie.add('common')
    _, ned, v = prochitat(s, kesh=kesh)
    assert 'common' in ned and ('common', BOT, 9) in v                                       # свёртка прежняя: «нет» по недоступной машине не выводим


def test_журнал_заменён_файлом_той_же_длины_или_длиннее_читается_заново():
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z'), msg(2, '2026-12-23T21:01:00Z')])
    kesh, _, _ = prochitat(s)
    assert {k[2] for k in VR.vhody_iz_keshi(kesh, ('common',))} == {1, 2}
    razmer = len(s.f['common'])
    s.zamenit_fajl('common', msg(7, '2026-12-23T23:00:00Z'), msg(8, '2026-12-23T23:01:00Z'), msg(9, '2026-12-23T23:02:00Z'))            # длиннее прежнего
    assert len(s.f['common']) > razmer
    _, _, v = prochitat(s, kesh=kesh)
    assert {k[2] for k in v if k[0] == 'common'} == {7, 8, 9}                                  # прежнее забыто: читали с начала, а не с хвоста нового файла
    s2 = Set(common=[msg(1, '2026-12-23T21:00:00Z'), msg(2, '2026-12-23T21:01:00Z')])
    kesh, _, _ = prochitat(s2)
    s2.perepisat_na_meste('common', ''.join(stroka(e) for e in (msg(5, '2026-12-23T21:00:00Z'), msg(6, '2026-12-23T21:01:00Z'))).encode('utf-8'))       # тот же inode, та же длина
    assert len(s2.f['common']) == razmer
    _, _, v = prochitat(s2, kesh=kesh)
    assert {k[2] for k in v if k[0] == 'common'} == {5, 6}                                     # отпечаток прочитанного конца не сошёлся — заново


def test_подмена_файла_с_тем_же_содержимым_но_другим_inode_читается_заново():
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z')])
    kesh, _, _ = prochitat(s)
    s.zvano.clear()
    s.inode['common'] += 1                                                                    # ротация: содержимое то же (и конец тот же), файл — другой
    prochitat(s, kesh=kesh)
    assert sum(1 for h, c in s.zvano if h == 'common' and c.endswith('tail -c +1 $F')) == 1 and kesh['mashiny']['common']['inode'] == '101'


def test_битая_законченная_строка_не_теряется_молча():
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z')])
    s.dobavit('common', syroe='{"t":"msg","bot":"tg-remlab","id":2,"ts":"2026-12-23T22:00:00Z","nachalo":"об\n')                           # законченная, но битая строка
    s.dobavit('common', msg(3, '2026-12-23T23:00:00Z'))
    kesh, _, v = prochitat(s)
    assert {k[2] for k in v} == {1, 3} and kesh['mashiny']['common']['bitye'] == 1 and kesh['mashiny']['common']['bitaya'].startswith('{"t":"msg"')
    prochitat(s, kesh=kesh)
    assert kesh['mashiny']['common']['bitye'] == 1                                             # одну и ту же битую строку дважды не считаем


def test_битые_строки_сутки_в_тени_не_зреют_и_идут_в_ответ(tmp_path):
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z')])
    s.dobavit('common', syroe='не json\n')
    zst = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача А', tg='common/tg-remlab/9/0')))
    kp, tp = str(tmp_path / 'kesh.json'), str(tmp_path / 'teni.jsonl')
    r = VR.vhod_chitat(zst, S_TS, NOW, s, MASH, kesh_put=kp, teni=tp)
    z = [json.loads(x) for x in open(tp, encoding='utf-8')][0]
    assert r['bitye'] == 1 and z['bitye_novyh'] == 1
    for ch in range(1, 25):
        VR.vhod_chitat(zst, S_TS, NOW + timedelta(hours=ch), s, MASH, kesh_put=kp, teni=tp)
    assert VR.sozrelo(NOW + timedelta(hours=10), tp, mashiny=tuple(MASH)) is False          # битая строка в последние сутки
    assert VR.sozrelo(NOW + timedelta(hours=25), tp, mashiny=tuple(MASH)) is True            # и вышла из них


def test_замок_кеша_не_пускает_второго_читателя(tmp_path):
    import fcntl
    import subprocess as sp
    kp = str(tmp_path / 'kesh.json')
    kod = 'import sys, fcntl\nf = open(sys.argv[1] + ".lock", "a")\ntry:\n    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)\nexcept OSError:\n    print("занят")\n'
    with VR.zamok(kp):
        assert 'занят' in sp.run([sys.executable, '-c', kod, kp], capture_output=True, text=True).stdout
    assert 'занят' not in sp.run([sys.executable, '-c', kod, kp], capture_output=True, text=True).stdout


def test_правка_без_оригинала_в_журнале_держит_свою_редакцию(tmp_path):
    km = dict(smeshenie=0, rows={})
    VR.sloit(km, stroka(msg(5, '2026-12-24T09:00:00Z', 'правка', rev=2)))
    assert [r['rev'] for r in km['rows'][f'{BOT}|5']['revs']] == [2]
    s = Set(common=[msg(5, '2026-12-24T09:00:00Z', 'правка', rev=2)])
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5/0')))
    sv = VR.sverka(st, prochitat(s)[2], S_TS, NOW)
    assert sv['zakryt'] == [] and [r['klyuch'] for r in sv['ne_razobrano']] == ['common/tg-remlab/5/2']      # решение редакции 0 правку 2 не закрывает


def test_забывает_старые_закрытые_открытые_нет():
    km = dict(smeshenie=0, rows={})
    VR.sloit(km, stroka(msg(1, '2026-12-01T00:00:00Z')) + stroka(zk(1, '2026-12-02T00:00:00Z', 'разобрано ф')) + stroka(msg(2, '2026-12-01T00:00:00Z')) +
             stroka(msg(3, '2026-12-23T00:00:00Z')) + stroka(zk(3, '2026-12-23T01:00:00Z', 'разобрано ф')))
    VR.zabyt_starye(km, NOW)
    assert sorted(km['rows']) == [f'{BOT}|2', f'{BOT}|3']


def test_явное_поле_rev_и_голосовой_текст_дополняет_редакцию():
    km = dict(smeshenie=0, rows={})
    VR.sloit(km, stroka(msg(1, '2026-12-23T00:00:00Z', '(voice message)')) + stroka(dict(t='tekst', bot=BOT, id=1, ts='2026-12-23T00:01:00Z', nachalo='расшифровка')) +
             stroka(msg(1, '2026-12-23T01:00:00Z', 'правка', rev=3)) + stroka(msg(1, '2026-12-23T02:00:00Z', 'ещё', rev=2)))
    revs = km['rows'][f'{BOT}|1']['revs']
    assert [r['rev'] for r in revs] == [0, 3, 4] and revs[0]['nachalo'] == 'расшифровка'


def test_разобрано_без_НЕ_ЗАДАЧИ_список_с_кандидатами_и_решение_не_создаётся(tmp_path):
    s = Set(common=[msg(10, '2026-12-23T21:00:00Z'), zk(10, '2026-12-24T01:00:00Z', 'разобрано, ушло в Z7'),
                    msg(11, '2026-12-23T21:00:00Z'), zk(11, '2026-12-24T01:00:00Z', 'разобрано'),
                    msg(12, '2026-12-23T21:00:00Z'), zk(12, '2026-12-24T01:00:00Z', 'разобрано Z7 и Z8')])
    st = sost(tmp_path, ('novaya', dict(Z='Z7', id='a', ver=0, tekst='задача А', tg='common/tg-remlab/99/0')), ('novaya', dict(Z='Z8', id='b', ver=0, tekst='задача Б', tg='common/tg-remlab/98/0')))
    sv = VR.sverka(st, prochitat(s)[2], S_TS, NOW)
    ocenki = {x['klyuch']: (x['ocenka'], x['kandidaty']) for x in sv['razobrano_spisok']}
    assert ocenki == {'common/tg-remlab/10': ('одно', ['Z7']), 'common/tg-remlab/11': ('нет', []), 'common/tg-remlab/12': ('несколько', ['Z7', 'Z8'])}
    assert sv['zakryt'] == [] and st['ne_zadacha'] == {} and len(sv['rashozhdeniya']) == 3 and all(r['vid'] == 'razobrano_bez_ne_zadachi' for r in sv['rashozhdeniya'])
    assert 'привяжи сам' in sv['rashozhdeniya'][0]['chto'] and 'выбери сам' in sv['rashozhdeniya'][2]['chto']
    t = VR.tekst_spiska(dict(spisok=sv['razobrano_spisok'], nedostupno={'algor': 'таймаут'}))
    assert 'кандидат: Z7' in t and 'не найден' in t and 'кандидаты: Z7, Z8' in t and 'список неполный' in t


def test_разобрано_с_настоящей_НЕ_ЗАДАЧЕЙ_не_в_списке(tmp_path):
    s = Set(common=[msg(10, '2026-12-23T21:00:00Z'), zk(10, '2026-12-24T01:00:00Z', 'разобрано вопрос'), msg(11, '2026-12-23T21:00:00Z'), zk(11, '2026-12-24T01:00:00Z', 'разобрано отмена')])
    st = sost(tmp_path, ('ne_zadacha', dict(id='a', tg='common/tg-remlab/10/0', tekst='вопрос без задачи')))
    assert [x['klyuch'] for x in VR.sverka(st, prochitat(s)[2], S_TS, NOW)['razobrano_spisok']] == ['common/tg-remlab/11']


def test_команда_vhod_spisok_печатает_список_ничего_не_закрывая(tmp_path):
    sost(tmp_path)
    d = str(tmp_path / 'zz')
    out = io.StringIO()
    r = dict(spisok=[dict(klyuch='common/tg-remlab/10', adres='разобрано', kandidaty=[], ocenka='нет')], nedostupno={})
    assert ZZ.main(['vhod-spisok', '--dt', DT], d=d, now=NOW, out=out, vhod_primenit=lambda zst, s_ts, now: r) == 0
    assert 'common/tg-remlab/10' in out.getvalue() and 'не найден' in out.getvalue()
    assert ZZ.main(['vhod-spisok', '--dt', 'чужой'], d=d, now=NOW, out=io.StringIO(), vhod_primenit=lambda *a: r) == 2          # как все команды директора: нужен ключ


def test_сверка_пропусков_и_сутки_в_тени(tmp_path):
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z'), msg(2, '2026-12-23T21:00:00Z'), zk(2, '2026-12-23T22:00:00Z', 'задача Z1')])
    zst = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача А', tg='common/tg-remlab/2/0')))
    kp, tp = str(tmp_path / 'kesh.json'), str(tmp_path / 'teni.jsonl')
    r = VR.vhod_chitat(zst, S_TS, NOW, s, MASH, kesh_put=kp, teni=tp)
    assert r['rezhim'] == 'teni' and [x['klyuch'] for x in r['sverka']['ne_razobrano']] == ['common/tg-remlab/1']          # эпизоды строит прежнее чтение
    z = [json.loads(x) for x in open(tp, encoding='utf-8')]
    assert len(z) == 1 and z[0]['propusheno'] == 0 and z[0]['ne_razobrano_staroe'] == z[0]['ne_razobrano_novoe'] == 1
    assert VR.sozrelo(NOW + timedelta(hours=23), tp) is False                                # сутки ещё не прошли
    for ch in range(1, 24):
        VR.vhod_chitat(zst, S_TS, NOW + timedelta(hours=ch), s, MASH, kesh_put=kp, teni=tp)
    assert VR.sozrelo(NOW + timedelta(hours=23), tp, mashiny=tuple(MASH)) is False           # первой сверке ещё нет суток
    assert VR.sozrelo(NOW + timedelta(hours=24), tp, mashiny=tuple(MASH)) is True            # 24 удавшиеся сверки на каждую машину, первой — ровно сутки
    r = VR.vhod_chitat(zst, S_TS, NOW + timedelta(hours=24), s, MASH, kesh_put=kp, teni=tp)
    assert r['rezhim'] == 'redakcii'
    assert len([x for x in open(tp, encoding='utf-8')]) == 24                                # после созревания (проход в 24-й час уже по-новому) тень не пишется


def _teni(tp, chasy, mashiny=tuple(MASH), **kw):
    for ch in chasy:
        VR.zapisat_teni(dict(ts=(NOW + timedelta(hours=ch)).isoformat(timespec='seconds'), propusheno=0, proverennye=list(mashiny), **kw), tp)


def test_пропуск_в_тени_не_даёт_созреть(tmp_path):
    tp = str(tmp_path / 'teni.jsonl')
    _teni(tp, range(0, 11))
    VR.zapisat_teni(dict(ts=(NOW + timedelta(hours=10, minutes=30)).isoformat(timespec='seconds'), propusheno=2, propusk=['x'], proverennye=list(MASH)), tp)
    _teni(tp, range(11, 41))
    assert VR.sozrelo(NOW + timedelta(hours=30), tp, mashiny=tuple(MASH)) is False
    assert VR.sozrelo(NOW + timedelta(hours=40), tp, mashiny=tuple(MASH)) is True            # пропуск вышел за последние сутки


def test_одна_запись_суточной_давности_тень_не_созревает(tmp_path):
    tp = str(tmp_path / 'teni.jsonl')
    _teni(tp, [0])
    assert VR.sozrelo(NOW + timedelta(hours=30), tp, mashiny=tuple(MASH)) is False           # сторож встал: сверок за сутки нет, нет и свежей
    _teni(tp, range(1, 31), mashiny=('pakardev', 'common'))                                    # algor не сверялся (недоступен) — машина без удавшейся сверки не созревает
    assert VR.sozrelo(NOW + timedelta(hours=30), tp, mashiny=tuple(MASH)) is False
    assert VR.sozrelo(NOW + timedelta(hours=30), tp, mashiny=('pakardev', 'common')) is True
    _teni(tp, list(range(1, 36)) * 2)                                                                 # теперь сверены все три, но последняя — 5 часов назад
    assert VR.sozrelo(NOW + timedelta(hours=40), tp, mashiny=tuple(MASH)) is False           # последняя удавшаяся сверка старше 2 ч


def test_редкие_сверки_за_сутки_тень_не_созревает(tmp_path):
    tp = str(tmp_path / 'teni.jsonl')
    _teni(tp, range(0, 31, 6))                                                                  # пять записей за 30 ч — наблюдения мало
    assert VR.sozrelo(NOW + timedelta(hours=30), tp, mashiny=tuple(MASH)) is False


def test_недоступная_машина_не_обнуляет_сверку_остальных(tmp_path):
    s = Set(common=[msg(1, '2026-12-23T21:00:00Z')], pakardev=[msg(2, '2026-12-23T21:00:00Z')])
    zst = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача А', tg='common/tg-remlab/9/0')))
    kp, tp = str(tmp_path / 'kesh.json'), str(tmp_path / 'teni.jsonl')
    s.upavshie.add('algor')
    VR.vhod_chitat(zst, S_TS, NOW, s, MASH, kesh_put=kp, teni=tp)
    z = [json.loads(x) for x in open(tp, encoding='utf-8')][0]
    assert z['proverennye'] == ['pakardev', 'common'] and z['nedostupno'] == ['algor']      # две машины сверены, третья — нет


def test_сверка_пропусков_находит_слово_которого_нет_в_новом():
    stare = {('common', BOT, 1): dict(ts='2026-12-23T21:00:00Z', adres=None, closed_ts=None, nachalo=''),
             ('common', BOT, 2): dict(ts='2026-12-23T21:00:00Z', adres='разобрано ф', closed_ts='2026-12-23T22:00:00Z', nachalo=''),
             ('common', BOT, 3): dict(ts='2026-12-01T21:00:00Z', adres='разобрано ф', closed_ts='2026-12-01T22:00:00Z', nachalo='')}
    novye = {('common', BOT, 2): dict(ts='', adres='задача Z1', closed_ts='', nachalo='', rev=0, revizii=[dict(rev=0)])}
    p = VR.sverka_propuskov(stare, novye, NOW)
    assert len(p) == 2 and 'common/tg-remlab/1' in p[0] and 'различается' in p[1]            # третье — закрыто давно, забыто нарочно
    assert VR.sverka_propuskov(stare, {**novye, ('common', BOT, 1): dict(adres=None, revizii=[dict(rev=0)])}, NOW)[0].startswith('common/tg-remlab/2')


def test_кеш_переживает_перезапуск_и_битый_кеш_не_роняет(tmp_path):
    p = str(tmp_path / 'п' / 'kesh.json')
    VR.kesh_sohranit(dict(mashiny={'common': dict(smeshenie=5, rows={})}), p)
    assert VR.kesh_zagruzit(p)['mashiny']['common']['smeshenie'] == 5
    with open(p, 'w') as f:
        f.write('не json')
    assert VR.kesh_zagruzit(p) == dict(mashiny={})
    assert VR.kesh_zagruzit(str(tmp_path / 'нет')) == dict(mashiny={})
