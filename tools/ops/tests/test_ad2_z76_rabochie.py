"""Z76 этапы 1–1б (22.12): рабочие и сторожа кодом — tools/direktor/ad2/rabochie.py и rabochie_uzel.py.
Окно (ключ — панель tmux) → состояние; задача события — по поручению, действовавшему в момент записи; чтение записи и журнала с позиции;
с узла — без сырого текста; «владелец ждёт» 5/10/20 мин по журналу владельца; «рабочий ждёт директора» 5/15 мин (TG 4533); тень отдельно
от боевого; свой файл рядом с базой; основная база не меняется; сводку меняет только vkl и не падает от испорченного файла."""
import json
import os
import subprocess
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402  (AD2_BEZ_SETI, путь к ad2)
import d_repeticiya as rep  # noqa: E402
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402

AD2 = os.path.dirname(R.__file__)
MARKER = 'SEKRET-tok-9f3a'


@pytest.fixture
def rezh(monkeypatch, tmp_path):
    def ust(r):
        f = tmp_path / 'rezhimy.json'
        f.write_text(json.dumps({'workers_v2': r}), encoding='utf-8')
        monkeypatch.setenv('AD2_REZHIMY', str(f))
    monkeypatch.delenv('AD2_RABOCHIE', raising=False)
    ust('ten')
    return ust


def ek(**k):
    return dict(dict(dialog=False, limit=False, pusto=False, esc=False), **k)


def zap(poruch=(), sob=(), vvod_ts=None, otvet_ts=None, otvet_vopros=None, poz=100, propusk=False):
    return dict(poruch=[list(x) for x in poruch], sob=[list(x) for x in sob], vvod_ts=vvod_ts, vopros_ts=otvet_ts if otvet_vopros else None, otvet_ts=otvet_ts,
                otvet_vopros=otvet_vopros, poz=poz, propusk=propusk)


def okno(panel='%1', imya='рабочий 2', status='busy', ekran=None, zapis=None, sessiya='s1', status_ms=None):
    return dict(panel=panel, okno=imya, sessiya=sessiya, status=status, status_ms=status_ms, ekran=ek() if ekran is None else ekran, zapis=zapis)


PUSTOJ_ZHURNAL = object()


def otvet(okna, zhurnal=PUSTOJ_ZHURNAL, oshibki=()):
    """Ответ узла. По умолчанию журнал владельца прочитан и пуст (Z166 п. 3: журнал читается на всех четырёх машинах, router тоже);
    «не прочитан» — zhurnal=None явно (test_zhurnal_ne_prochitan_ne_molchit)."""
    if zhurnal is PUSTOJ_ZHURNAL:
        zhurnal = dict(est=True, sob=[], poz=0, propusk=False)
    return dict(okna=okna, zhurnal=zhurnal, oshibki=list(oshibki))


# ── узел: разбор без сырого текста ──

@pytest.mark.parametrize('status, ekran, ozhid', [
    ('busy', ek(esc=True), 'zanyat'), ('idle', ek(), 'zhdyot'), ('idle', ek(pusto=True), 'pusto'),
    ('busy', ek(dialog=True), 'dialog'),                                          # диалог разрешения главнее «busy»
    ('idle', ek(limit=True), 'limit'),
    ('busy', None, 'zanyat'), ('idle', None, 'ne_vidno'),                         # экран не снят — не «ждёт ввода»
    ('weird', ek(), 'ne_vidno'),
])
def test_sostoyanie(status, ekran, ozhid):
    assert R.sostoyanie(dict(status=status, ekran=ekran)) == ozhid


def test_poruchenie_i_sobytiya_stroki():
    assert U.poruchenie('[директор] рабочий 2, Z76 — этап 0 принят. d1 [Z112]') == ['slovo', 'Z76', []]
    assert U.poruchenie('[директор] рабочий 2: этап 0 принят. В составе bez_vesa: d1 [Z112]') == ['slovo', None, []]   # Z112 дальше в тексте — не задача
    assert U.poruchenie('\n\n<pasted_content id="x">\n[р3 common] Z92 · витрина') == ['brif', 'Z92', []]
    assert U.poruchenie('[рабочий 4 common] 3D-тур · телефон') == ['brif', None, []]
    assert U.poruchenie('бриф: ~/remlab-logs/T-20261222-azure-storozh/brief.md') == ['papka', None, ['T-20261222-azure-storozh']]
    assert U.poruchenie('спасибо') is None
    assert U.sobytiya_stroki('Коммит ab37c08f7, AD2 1006 passed') == [['sha', 'ab37c08f7'], ['passed', '1006']]   # оба вида из одной строки
    assert U.sobytiya_stroki('ПРИНЯЛ Z76-r2-3 1a2b3c4d') == [['prinyal', 'Z76-r2-3 1a2b3c4d']]
    assert U.sobytiya_stroki(f'ПРИНЯЛ {MARKER}') == [['prinyal', '']]                # чужое слово после ПРИНЯЛ в базу не уходит
    assert U.sobytiya_stroki('просто abcdef1234 строка') == []


def test_chitat_s_pozicii(tmp_path):
    f = tmp_path / 'z.jsonl'
    f.write_bytes(b'{"a":1}\n{"b":2}\n{"c":')                                   # последняя строка недописана
    s, poz, pr = U.chitat(str(f), None)
    assert [x for _, x in s] == ['{"a":1}', '{"b":2}'] and poz == 16 and not pr   # с начала файла первая строка не теряется
    with open(f, 'ab') as fh:
        fh.write(b'3}\n')
    s, poz2, _ = U.chitat(str(f), poz)
    assert [x for _, x in s] == ['{"c":3}'] and s[0][0] == 16 and poz2 == 24
    assert U.chitat(str(f), 999)[2]                                               # файл стал короче — пропуск отмечен


def test_chitat_hvost_otmechaet_propusk(tmp_path, monkeypatch):
    monkeypatch.setattr(U, 'HVOST_B', 10)
    f = tmp_path / 'z.jsonl'
    f.write_bytes(b'0123456789\nabc\ndef\n')
    s, _, pr = U.chitat(str(f), None)
    assert pr and [x for _, x in s] == ['abc', 'def']


def uzel_dom(tmp_path, tmux_skript):
    dom, bin_ = tmp_path / 'dom', tmp_path / 'bin'
    (dom / '.claude' / 'sessions').mkdir(parents=True)
    bin_.mkdir()
    (bin_ / 'tmux').write_text(tmux_skript, encoding='utf-8')
    os.chmod(bin_ / 'tmux', 0o755)
    return dom, dict(os.environ, HOME=str(dom), PATH=f'{bin_}:{os.environ["PATH"]}')


def zapusk_uzla(env, poz):
    kod = f'import json as _j\nPOZ = _j.loads({json.dumps(poz)!r})\n' + open(os.path.join(AD2, 'rabochie_uzel.py'), encoding='utf-8').read()
    return subprocess.run([sys.executable, '-'], input=kod, capture_output=True, text=True, timeout=60, env=env)


TMUX = ('#!/bin/sh\ncase "$1" in list-panes) printf "%%3\\tрабочие\\tr3\\n%%4\\tрабочие\\tsovetnik-remlab\\n%%1\\tcommon\\tr9\\n";; '
        f'capture-pane) echo "✻ (esc to interrupt) {MARKER}";; esac\n')


def test_skript_uzla_bez_syrogo_teksta(tmp_path):
    """Сессия своего окна «рабочие» — да, советник и чужая tmux-сессия — мимо; поручение и отчёт — только номера; маркер секрета наружу не выходит."""
    dom, env = uzel_dom(tmp_path, TMUX)
    proj = dom / '.claude' / 'projects' / '-home-pakar-igor-remlab'
    proj.mkdir(parents=True)
    for panel, sid in (('рабочие:@3.%3', 'aaa'), ('рабочие:@4.%4', 'bbb'), ('common:@1.%1', 'ccc')):
        (dom / '.claude' / 'sessions' / f'{sid}.json').write_text(json.dumps(dict(pid=os.getpid(), tmux=panel, sessionId=sid, cwd='/home/pakar/igor/remlab',
                                                                                     status='busy', statusUpdatedAt=1)), encoding='utf-8')
    zz = [dict(type='user', timestamp='2026-12-22T14:00:00Z', message=dict(content=f'[директор] r3, Z71 — чини, токен {MARKER}')),
          dict(type='user', timestamp='2026-12-22T14:01:00Z', message=dict(content=[dict(type='tool_result', content='SHA aaaaaaaaa')])),
          dict(type='user', timestamp='2026-12-22T14:02:00Z', message=dict(content='<task-notification>фон</task-notification>')),
          dict(type='assistant', timestamp='2026-12-22T14:05:00Z', message=dict(content=[dict(type='text', text=f'Готово {MARKER}.\nКоммит 1234567890ab, 12 passed\n❓ 1. Так?')]))]
    (proj / 'aaa.jsonl').write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in zz) + '\n', encoding='utf-8')
    jd = dom / '.local' / 'state' / 'remlab' / 'owner-journal'
    jd.mkdir(parents=True)
    (jd / 'journal.jsonl').write_text(json.dumps(dict(t='msg', bot='tg-remlab', id=7, chat=1, ts='2026-12-22T14:00:00+00:00', tekst=MARKER), ensure_ascii=False) + '\n', encoding='utf-8')
    r = zapusk_uzla(env, {'zhurnal': -1})
    assert r.returncode == 0, r.stderr
    assert MARKER not in r.stdout                                                  # ни экрана, ни поручения, ни отчёта, ни текста владельца
    d = json.loads(r.stdout)
    assert [w['okno'] for w in d['okna']] == ['r3'] and d['okna'][0]['panel'] == '%3' and d['okna'][0]['ekran']['esc']
    z = d['okna'][0]['zapis']
    assert z['poruch'] == [['2026-12-22T14:00:00Z', 'slovo', 'Z71', []]] and z['vvod_ts'] == '2026-12-22T14:00:00Z'   # уведомление фона — не ввод
    assert [x[1:3] for x in z['sob']] == [['sha', '1234567890ab'], ['passed', '12'], ['vopros', '']] and z['vopros_ts'] == '2026-12-22T14:05:00Z'
    assert d['zhurnal']['sob'] == [['msg', 'tg-remlab', '7', '2026-12-22T14:00:00+00:00', 0]]
    d2 = json.loads(zapusk_uzla(env, {'aaa': z['poz']}).stdout)                     # со своей позиции — повторов нет; журнал не спрошен — не читается
    assert d2['okna'][0]['zapis']['sob'] == [] and d2['zhurnal'] is None


def test_uzel_tmux_ne_otvetil_ne_vidno(tmp_path):
    _, env = uzel_dom(tmp_path, '#!/bin/sh\nexit 1\n')
    d = json.loads(zapusk_uzla(env, {}).stdout)
    assert d['okna'] is None and d['oshibki'] == ['tmux: RuntimeError']           # не пустой список — иначе окна «пропали» бы


def test_snimok_shlyot_pozicii_i_mashina_ne_otvetila(monkeypatch):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    vyzovy = []

    def run(argv, input=None, **kw):
        vyzovy.append((argv, input))
        if 'algor@h' in argv:
            raise subprocess.TimeoutExpired(argv, 60)
        return subprocess.CompletedProcess(argv, 0, json.dumps(otvet([])), '')
    r = R.snimok({'router': {'s1': 5}}, run=run, mashiny=(('algor', ['ssh', 'algor@h']), ('router', ['ssh', 'common@h'])))
    assert r == {'algor': None, 'router': otvet([])}
    i = next(i for a, i in vyzovy if 'common@h' in a)
    assert all(a[-2:] == ['python3', '-'] for a, _ in vyzovy) and '{"s1": 5}' in i and i.endswith(open(R.UZEL, encoding='utf-8').read())


# ── запись: задача события по времени, окно по панели ──

def test_dva_porucheniya_odnomu_oknu_sobytiya_po_vremeni(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    z1 = zap(poruch=[('2026-12-22T10:00:00Z', 'brif', 'Z1', []), ('2026-12-22T11:00:00Z', 'brif', 'Z2', [])],
             sob=[('2026-12-22T10:30:00Z', 'sha', 'abcdef1234', 'h1'), ('2026-12-22T10:30:00Z', 'passed', '12', 'h1'),
                  ('2026-12-22T11:30:00Z', 'vopros', '', 'h2')])
    n, _ = R.zapisat(c, '2026-12-22T12:00:00+00:00', {'router': otvet([okno(zapis=z1)])})
    assert n == 3
    assert sorted(c.execute('SELECT vid, zadacha, znach FROM sobytiya')) == [('passed', 'Z1', '12'), ('sha', 'Z1', 'abcdef1234'), ('vopros', 'Z2', '')]
    assert R.vedomost(c)[0]['zadacha'] == 'Z2'
    n2, _ = R.zapisat(c, '2026-12-22T12:01:00+00:00', {'router': otvet([okno(zapis=z1)])})
    assert n2 == 0                                                                  # те же строки — не новые события


def test_lenta_brif_bez_nomera_i_slovo_prodolzhaet():
    papki = {'T-20261222-x': 'Z113'}
    l_ = R.lenta([('t1', 'brif', 'Z76', []), ('t2', 'slovo', None, []), ('t3', 'brif', None, []), ('t4', 'papka', None, ['T-20261222-x'])], papki)
    assert l_ == [('t1', 'Z76', 'nomer'), ('t2', 'Z76', 'prezhnee'), ('t3', None, 'net_nomera'), ('t4', 'Z113', 'papka')]
    assert R.zadacha_v(l_, 't2x') == ('Z76', 'prezhnee') and R.zadacha_v(l_, 't0') == (None, 'net_porucheniya')
    assert R.papki_reestra([dict(id='Z113', gde='~/remlab-logs/T-20261222-x/b.md'), dict(id='Z5', gde='T-1-a'), dict(id='Z6', gde='T-1-a')]) == {'T-20261222-x': 'Z113'}


def test_paneli_ne_zatirayut_propalo_uzel_i_bez_teksta(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    a = {'router': otvet([okno('%1', 'r3', zapis=zap(poruch=[('t', 'brif', 'Z1', [])])), okno('%2', 'r3', status='idle', sessiya='s2')]),
         'common': None, 'algor': otvet(None, oshibki=['tmux: RuntimeError'])}
    R.zapisat(c, '2026-12-22T12:00:00+00:00', a)
    v = {(x['mashina'], x['panel']): x['sostoyanie'] for x in R.vedomost(c)}
    assert v == {('router', '%1'): 'zanyat', ('router', '%2'): 'zhdyot', ('common', '*'): 'uzel', ('algor', '*'): 'uzel'}
    R.zapisat(c, '2026-12-22T12:15:00+00:00', {'router': otvet([okno('%1', 'r3', zapis=zap())])})
    assert ('%2', 'propalo') in [(x['panel'], x['sostoyanie']) for x in R.vedomost(c) if x['mashina'] == 'router']
    R.zapisat(c, '2026-12-22T12:30:00+00:00', {'router': otvet(None, oshibki=['tmux: RuntimeError'])})
    assert [x['sostoyanie'] for x in R.vedomost(c) if x['mashina'] == 'router'] == ['uzel']   # tmux не ответил — не «все пропали»
    # вся база через SELECT: у sqlean (CI-job ops) нет Connection.iterdump
    tablicy = [n for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    vse = [tuple(r) for n in tablicy for r in c.execute(f'SELECT * FROM "{n}"')]
    assert tablicy and vse   # проверка не пустая: таблицы и строки есть
    assert MARKER not in repr(vse)


def test_propusk_i_net_nomera_stroki(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    r = R.obhod(str(akt), at('12:00'), otvety={'router': otvet([okno('%1', 'r1', zapis=zap(propusk=True)), okno('%2', 'r2', sessiya='s2', zapis=zap(poruch=[('t', 'brif', None, [])])),
                                                               okno('%3', 'r3', sessiya='s3', zapis=None)])})
    s = '\n'.join(r['stroki'])
    assert 'r1 — история неполна: поручение раньше прочитанной записи' in s and 'r2 — бриф без номера Z' in s and 'r3 — история неполна: записи разговора нет' in s   # три разные тревоги — test_ad2_z76_tri_trevogi.py


# ── Т10.1 «владелец ждёт»: журнал владельца с машин ──

def zh(*sob):
    return dict(est=True, sob=[list(x) for x in sob], poz=999, propusk=False)


def test_vladelec_zhdyot_po_zhurnalu_ten_i_boevoj(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    now = at('12:00')
    iso = lambda mn: (now - timedelta(minutes=mn)).isoformat()  # noqa: E731
    zhur = zh(('msg', 'tg-remlab', '501', iso(6), 10), ('msg', 'tg-remlab', '502', iso(25), 20), ('msg', 'tg-remlab', '503', iso(30), 30),
              ('zakryt', 'tg-remlab', '503', iso(29), 40), ('msg', 'tg-remlab', '504', iso(13 * 60), 50))      # 503 закрыто, 504 старше 12 ч
    do = rep.dump(akt)
    r = R.obhod(str(akt), now, otvety={'common': otvet([], zhurnal=zhur), 'algor': otvet([], zhurnal=None)})
    assert r['vladelec_zhdut'] == 2 and r['vladelec_starejshee_min'] == 25 and r['ten_sutki'] == {'vladelec': {5: 2, 10: 1, 20: 1}}, r   # журнал algor не прочитан — его слов нет
    assert sum('владелец ждёт ответа' in x and '[тень: не отправлено]' in x for x in r['stroki']) == 4
    assert R.obhod(str(akt), now + timedelta(minutes=1), otvety={})['stroki'] == []   # повтор — без новых тревог
    rezh('vkl')
    r2 = R.obhod(str(akt), now + timedelta(minutes=2), otvety={})
    assert len([x for x in r2['stroki'] if 'владелец ждёт' in x and 'тень' not in x]) == 4   # тень не израсходовала боевые тревоги
    R.obhod(str(akt), now + timedelta(minutes=3), otvety={'common': otvet([], zhurnal=zh(('zakryt', 'tg-remlab', '501', iso(0), 60), ('zakryt', 'tg-remlab', '502', iso(0), 61)))})
    c = R.otkryt(str(tmp_path / 'rabochie.sqlite'))
    assert R.vladelec_zhdyot(c, now + timedelta(minutes=3)) == []
    R.zapisat(c, now.isoformat(), {'common': otvet([], zhurnal=zh(('msg', 'tg-remlab', '501', iso(-4), 70)))})   # правка после закрытия — снова ждёт
    c.commit()
    assert [x[0] for x in R.vladelec_zhdyot(c, now + timedelta(minutes=10))] == ['common/tg-remlab/501@70']
    assert rep.dump(akt) == do and os.path.isfile(tmp_path / 'rabochie.sqlite')   # основная база не тронута, свой файл — рядом


def test_zhurnal_ne_prochitan_ne_molchit(tmp_path, rezh):
    r = R.obhod(str(tmp_path / 'net.sqlite'), at('12:00'), otvety={'common': otvet([], zhurnal=None), 'algor': None})
    assert 'common: журнал владельца не прочитан — «владелец ждёт» по нему не видно' in r['stroki']
    assert 'algor: машина не ответила' in r['stroki']


# ── «рабочий ждёт директора» (TG 4533) ──

def test_rabochij_zhdyot_direktora(tmp_path, rezh):
    now = at('12:00')
    iso = lambda mn: (now - timedelta(minutes=mn)).isoformat()  # noqa: E731
    f = str(tmp_path / 'r.sqlite')
    w = okno('%5', 'рабочий 2', status='idle', zapis=zap(poruch=[(iso(60), 'brif', 'Z76', [])], vvod_ts=iso(60), otvet_ts=iso(16), otvet_vopros=True))
    d = okno('%6', 'r4', status='busy', sessiya='s6', ekran=ek(dialog=True), status_ms=int((now - timedelta(minutes=40)).timestamp() * 1000))
    R.obhod(str(tmp_path / 'a.sqlite'), now - timedelta(minutes=6), otvety={'router': otvet([d])}, rabochie=f)   # диалог виден с этого снимка, не со смены статуса 40 мин назад
    r = R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet([w, d])}, rabochie=f)
    zhd = [x for x in r['stroki'] if 'ждёт директора' in x]
    assert zhd == ['router · рабочий 2 ждёт директора 16 мин (Z76) — порог 15 мин [тень: не отправлено]',      # первый взгляд на 16-й минуте — одна строка за старший порог (круг 4 Б)
                   'router · r4 ждёт директора 6 мин — порог 5 мин [тень: не отправлено]'] and r['rabochie_zhdut'] == 2
    w2 = okno('%5', 'рабочий 2', status='idle', zapis=zap(vvod_ts=iso(1)))                          # директор ответил — не ждёт
    assert R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet([w2, d])}, rabochie=f)['rabochie_zhdut'] == 1
    zanyat = okno('%5', 'рабочий 2', status='busy', ekran=ek(esc=True), zapis=zap(otvet_ts=iso(0), otvet_vopros=True))  # спросил и работает дальше — не ждёт
    assert R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet([zanyat])}, rabochie=f)['rabochie_zhdut'] == 0
    w3 = okno('%5', 'рабочий 2', status='idle', zapis=zap(otvet_ts=iso(-1), otvet_vopros=False))      # после вопроса закончил «готово» — не ждёт
    assert R.obhod(str(tmp_path / 'a.sqlite'), now + timedelta(minutes=2), otvety={'router': otvet([w3])}, rabochie=f)['rabochie_zhdut'] == 0


# ── режим, свой файл, сводка ──

def test_rezhim_off_nichego_ne_pishet_i_esli_staree(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    rezh('off')
    assert R.obhod(str(akt), at('12:00'), otvety={'router': otvet([okno()])}) == dict(rezhim='off', stroki=[])
    assert not os.path.exists(tmp_path / 'rabochie.sqlite')
    rezh('ten')
    R.obhod(str(akt), at('12:00'), otvety={'router': otvet([okno()])})
    assert R.obhod(str(akt), at('12:02'), esli_staree=3)['oprosheno'] is False   # сторож опросил 2 мин назад — шаг обхода второй раз не опрашивает


def test_rezhim_zaregistrirovan_v_resheniya(tmp_path, rezh, monkeypatch):
    import resheniya
    monkeypatch.setenv('AD2_RESHENIYA', str(tmp_path / 'res.jsonl'))
    akt, _ = aktivnaya(tmp_path, pokazano='')
    rezh('off')
    resheniya.vklyuchit(str(akt), 'p1', 'vkl', 'проба', hod=None)
    assert R.rezhim() == 'off'                                                      # смена другого пункта не стирает workers_v2
    resheniya.vklyuchit(str(akt), 'workers_v2', 'vkl', 'проба', hod=None)
    assert R.rezhim() == 'vkl'


def test_dlya_svodki_vkl_svezhest_po_mashine_i_isporchennyj(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    now = at('12:00')
    otv = {'router': otvet([okno('%1', 'рабочий 2', zapis=zap(poruch=[('t', 'brif', 'Z76', [])])), okno('%2', 'r4', status='idle', sessiya='s2', zapis=zap(poruch=[('t', 'brif', 'Z113', [])]))]),
           'common': otvet([okno('%1', 'рабочий 1', status='idle', ekran=ek(pusto=True), zapis=zap(poruch=[('t', 'brif', 'Z76', [])]))])}
    R.obhod(str(akt), now - timedelta(minutes=90), otvety={'algor': otvet([okno('%9', 'r9', zapis=zap(poruch=[('t', 'brif', 'Z76', [])]))])})
    R.obhod(str(akt), now, otvety=otv)
    assert R.dlya_svodki(str(akt), now) is None                                    # тень — сводка как была
    rezh('vkl')
    d = R.dlya_svodki(str(akt), now)
    assert d['naznach'] == {'Z76': {'router': 1}, 'Z113': {'router': 1}} and d['zanyaty'] == {'Z76'}   # algor старше часа и очищенное окно — не в счёт
    (tmp_path / 'rabochie.sqlite').write_bytes(b'not a database' * 100)
    assert R.dlya_svodki(str(akt), now) is None                                    # испорченный файл — сводка как была, без падения


def test_dlya_svodki_vkl_берёт_журнал_только_при_budilnik_vkl(tmp_path, rezh, monkeypatch):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    now = at('12:00')
    otv = {'common': otvet([okno('%1', 'рабочий 1', zapis=zap(poruch=[('t', 'brif', 'Z76', [])]))])}
    R.obhod(str(akt), now, otvety=otv)
    rezh('vkl')
    monkeypatch.setattr(R, 'iz_zhurnala_naznach', lambda n, h, d=None: ({'ZZ1': {'common': 1}}, {'ZZ1': 'x'}))
    monkeypatch.setattr(R, 'budilnik_vkl', lambda: False)
    assert R.dlya_svodki(str(akt), now)['naznach'] == {'Z76': {'common': 1}}        # журнал в ten: сводка по окнам, как была
    monkeypatch.setattr(R, 'budilnik_vkl', lambda: True)
    d = R.dlya_svodki(str(akt), now)
    assert d['naznach'] == {'ZZ1': {'common': 1}} and d['hod'] == {'ZZ1': 'x'} and d['zanyaty'] == {'Z76'}      # vkl: назначения и ход — журнала; занятость окон — по окнам


def test_svodka_obedinyaet_naznacheniya(tmp_path, rezh, monkeypatch):
    import store as s
    import svodka_shablon as shb
    akt, _ = aktivnaya(tmp_path, pokazano='')
    monkeypatch.setattr(shb, 'tsikl', lambda c, now: (None, True))
    monkeypatch.setattr(shb, 'okna_rabochih', lambda c, now: dict(naznach={'Z1': {'router': 2}, 'Z9': {'algor': 1}}, hod={}, zanyaty=set(), zhdut=[]))
    with s.tx(str(akt), True) as c:
        assert shb.rabotniki_napravleniya(c, at('12:00'), ['Z1']) == {'router': 2}
    monkeypatch.setattr(shb, 'okna_rabochih', lambda c, now: None)
    with s.tx(str(akt), True) as c:
        assert shb.rabotniki_napravleniya(c, at('12:00'), ['Z1']) is None


def test_stoit_svoj_porog_i_okno_v_hode():
    now = at('12:00')
    assert R.stoit((now - timedelta(hours=3)).isoformat(), None, False, now) == 3.0
    assert R.stoit((now - timedelta(hours=3)).isoformat(), (now - timedelta(minutes=30)).isoformat(), False, now) is None
    assert R.stoit((now - timedelta(hours=5)).isoformat(), None, True, now) is None
    assert R.stoit(None, None, False, now) is None


def test_shag_v_obhode_i_tajmer():
    t = open(os.path.join(AD2, 'ad2-obhod.sh'), encoding='utf-8').read()
    assert 'vykladka rabochie sverka_ucheta; do' in t and '"$AD2/rabochie.py" obhod "$BAZA" --slot "$SLOT" --esli-staree 3' in t and '"ДИРЕКТОРУ (Z76 рабочие):"' in t
    sv = open(os.path.join(AD2, 'systemd', 'ad2-storozh.service'), encoding='utf-8').read()
    tm = open(os.path.join(AD2, 'systemd', 'ad2-storozh.timer'), encoding='utf-8').read()
    assert 'rabochie.py storozh' in sv and 'TimeoutStartSec=58' in sv and 'OnCalendar=*-*-* *:*:20' in tm


def test_sostav_pustoj_razdel_ne_napravlenie():
    import sostav as sg
    sost = dict(napravleniya=[dict(id='d1', nazvanie='А', etapy=[dict(z='Z1')]), dict(id='d2', nazvanie='Б', etapy=[dict(z='Z2')])])
    zz = [dict(id='Z1', pr=50, razdel='', kto=''), dict(id='Z2', pr=50, razdel='/try', kto=''), dict(id='Z7', pr=10, razdel='', kto='')]
    po, bez = sg.vne_sostava(sost, zz, set())
    assert bez == ['Z7'] and not any('Z7' in v for v in po.values())


def test_zakrytie_ran_she_soobshcheniya(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    now = at('12:00')
    R.zapisat(c, now.isoformat(), {'common': otvet([], zhurnal=zh(('zakryt', 'tg-remlab', '7', now.isoformat(), 5)))})
    R.zapisat(c, now.isoformat(), {'common': otvet([], zhurnal=zh(('msg', 'tg-remlab', '7', (now - timedelta(minutes=1)).isoformat(), 9)))})   # правка после закрытия
    assert [x[0] for x in R.vladelec_zhdyot(c, now + timedelta(minutes=6))] == ['common/tg-remlab/7@9']


def test_dlinnaya_stroka_ne_ostanavlivaet_kursor(tmp_path, monkeypatch):
    monkeypatch.setattr(U, 'MAKS_B', 8)
    f = tmp_path / 'z.jsonl'
    f.write_bytes(b'x' * 20 + b'\n{}\n')
    s, poz, pr = U.chitat(str(f), 0)
    assert s == [] and poz == 8 and pr                                             # кусок пропущен, курсор идёт дальше


def test_zamok_i_storozh_ne_povtoryaet(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    z = R.zamok(str(tmp_path / 'rabochie.sqlite'), 0)
    assert R.obhod(str(akt), at('12:00'), otvety={}, zhdat_s=0) == dict(rezhim='ten', zanyato=True, stroki=[])   # второй писатель не лезет
    z.close()
    otv = {'router': otvet([okno('%1', 'r1', zapis=zap(poruch=[('t', 'brif', None, [])]))])}
    assert len(R.obhod(str(akt), at('12:00'), otvety=otv, povtor_min=60)['stroki']) == 1
    assert R.obhod(str(akt), at('12:01'), otvety=otv, povtor_min=60)['stroki'] == []    # та же строка за час — не дописывается
    assert R.obhod(str(akt), at('13:05'), otvety=otv, povtor_min=60)['stroki'] == []    # бриф без Z — раз на конкретный бриф, не раз в час (круг 4 Д; п. 4 плана: было раз в сутки)
    assert R.obhod(str(akt), at('12:02') + timedelta(days=1), otvety=otv, povtor_min=60)['stroki'] == []   # и через сутки тот же бриф молчит (п. 4: раз на сессию и бриф)


# ── метка роли в шапке брифа и квитанция вместо упоминания (24.12 вечер: 12 ложных тревог из 20) ──

@pytest.mark.parametrize('tekst, ozhid', [
    ('[рабочий 2 router] Z116 · приёмка 5d3fb31d8', ['rol', 'Z116', []]),
    ('[р3 common] Z76 · помощь по e2e /try/later', ['rol', 'Z76', []]),
    ('[р3 common] Z120 · правка по приёмке a1, шаг 4', ['rol', 'Z120', []]),
    ('[р3 common] Z76 · пакет правок Astra', ['brif', 'Z76', []]),                                 # «правок» без приёмки — обычный бриф
    ('[рабочий 4 common] Z117 · фаза 2\nпринимает приёмка r9', ['brif', 'Z117', []]),           # слово во второй строке — не метка
    ('[директор] рабочий 2, Z76 — приёмка принята', ['slovo', 'Z76', []]),                          # слово директора — не бриф
])
def test_poruchenie_метка_роли(tekst, ozhid):
    assert U.poruchenie(tekst) == ozhid


def test_lenta_квитанция_главнее_чужих_упоминаний_но_новый_бриф_с_номером_главнее_квитанции():
    pz = [('t1', 'brif', 'Z122', []), ('t3', 'slovo', 'Z101', []), ('t4', 'papka', None, ['T-1-a']), ('t6', 'brif', 'Z5', []), ('t7', 'slovo', 'Z9', [])]
    papki = {'T-1-a': 'Z77'}
    assert R.lenta(pz, papki) == [('t1', 'Z122', 'nomer'), ('t3', 'Z101', 'nomer'), ('t4', 'Z101', 'prezhnee'), ('t6', 'Z5', 'nomer'), ('t7', 'Z9', 'nomer')]     # без квитанции: явный номер Z101 главнее папки (Z176); раньше t4 → Z77 по папке
    assert R.lenta(pz, papki, [('t2', 'Z122')]) == [('t1', 'Z122', 'nomer'), ('t2', 'Z122', 'kvitanciya'), ('t3', 'Z122', 'kvitanciya'), ('t4', 'Z122', 'kvitanciya'),
                                                    ('t6', 'Z5', 'nomer'), ('t7', 'Z9', 'nomer')]


def test_okno_берёт_задачу_из_квитанции_а_не_из_упоминания_Z101(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    z1 = zap(poruch=[('2026-12-22T09:00:00Z', 'brif', 'Z122', []), ('2026-12-22T10:30:00Z', 'slovo', 'Z101', [])],
             sob=[('2026-12-22T09:05:00Z', 'prinyal', 'Z122-r1-1 abcdef123456', 'h1')])
    R.zapisat(c, '2026-12-22T12:00:00+00:00', {'router': otvet([okno(zapis=z1)])})
    assert R.vedomost(c)[0]['zadacha'] == 'Z122'
    c2 = R.otkryt(str(tmp_path / 'r2.sqlite'))
    R.zapisat(c2, '2026-12-22T12:00:00+00:00', {'router': otvet([okno(zapis=zap(poruch=z1['poruch']))])})
    assert R.vedomost(c2)[0]['zadacha'] == 'Z101'                                           # без квитанции — как было


def test_kvit_okna_и_rol_okna(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    z1 = zap(poruch=[('2026-12-22T09:00:00Z', 'rol', 'Z116', [])],
             sob=[('2026-12-22T09:05:00Z', 'prinyal', 'Z122-r1-1 abcdef123456', 'h1'), ('2026-12-22T09:30:00Z', 'prinyal', 'просто слово', 'h2'),
                  ('2026-12-22T09:40:00Z', 'prinyal', 'Z101-r2-3 0011223344', 'h3')])
    R.zapisat(c, '2026-12-22T12:00:00+00:00', {'router': otvet([okno(imya='r6', zapis=z1)])})
    assert R.kvit_okna(c, 'router', 'r6') == ('2026-12-22T09:40:00Z', 'Z101') and R.kvit_okna(c, 'router', 'r7') is None
    assert R.rol_okna(c, 'router', 's1', 'Z116') is True and R.rol_okna(c, 'router', 's1', 'Z1') is False


def test_okno_квитанция_из_прошлого_снимка_тоже_держит_задачу(tmp_path):
    c = R.otkryt(str(tmp_path / "r.sqlite"))
    R.zapisat(c, "2026-12-22T09:10:00+00:00", {"router": otvet([okno(zapis=zap(poruch=[("2026-12-22T09:00:00Z", "brif", "Z122", [])], sob=[("2026-12-22T09:05:00Z", "prinyal", "Z122-r1-1 abcdef123456", "h1")]))])})
    R.zapisat(c, "2026-12-22T12:00:00+00:00", {"router": otvet([okno(zapis=zap(poruch=[("2026-12-22T10:30:00Z", "slovo", "Z101", [])]))])})
    assert R.vedomost(c)[0]["zadacha"] == "Z122"          # квитанция записана прошлым снимком, свежее слово с чужим Z её не перебивает


@pytest.mark.parametrize('tekst, ozhid', [
    ('[р3 common] Z90 · план помощи рабочим на ночь', ['brif', 'Z90', []]),                     # «помощи» в теме брифа исполнителя — не роль (r7 25.12)
    ('[р3 common] Z90 · фаза 2, помощь позже', ['brif', 'Z90', []]),
    ('[рабочий 7 router] помощь без номера', ['rol', None, []]),                                    # роль без номера сразу за шапкой — всё равно роль
    ('[рабочий 7 router] Z116: помогаю с e2e', ['rol', 'Z116', []]),
])
def test_poruchenie_помощь_только_сразу_за_шапкой(tekst, ozhid):
    assert U.poruchenie(tekst) == ozhid


def test_lenta_бриф_роли_без_номера_не_оставляет_прежнюю_задачу_окну():
    L = R.lenta([('2026-12-24T10:00:00Z', 'brif', 'Z90', []), ('2026-12-24T11:00:00Z', 'rol', None, [])], {})
    assert [(x[1], x[2]) for x in L] == [('Z90', 'nomer'), (None, 'net_nomera')]                  # как и обычный бриф без номера: задачу не угадываем (r7 25.12)


def test_lenta_после_квитанции_бриф_роли_без_номера_снимает_закрепление_за_квитанцией():
    L = R.lenta([('t2', 'rol', None, []), ('t3', 'slovo', None, [])], {}, [('t1', 'Z122')])
    assert [(x[1], x[2]) for x in L] == [('Z122', 'kvitanciya'), (None, 'net_nomera'), (None, 'net_nomera')]
