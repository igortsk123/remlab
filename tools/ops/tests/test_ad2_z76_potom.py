"""Z76 (23.12, круг 4 Astra «на потом»): фон — по id вызова; коммит — только удавшийся и по ЭТОЙ задаче; сверка «от задачи к окнам».
Узел читает запись разговора: открытые вызовы (коммит, фоновая команда) ведутся по id и переносятся между чтениями (ozhid); наружу — только метки и id."""
import json
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_z76_rabochie import at, aktivnaya, ek, okno, otvet, rezh, zap  # noqa: E402,F401
from test_ad2_z76_prostoj import z2  # noqa: E402
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402


def sl(**e):
    return json.dumps(e, ensure_ascii=False)


def zapisat_v(tmp_path, monkeypatch, stroki, sid='sx'):
    monkeypatch.setenv('HOME', str(tmp_path))
    d = tmp_path / '.claude' / 'projects' / '-x-y'
    d.mkdir(parents=True, exist_ok=True)
    (d / f'{sid}.jsonl').write_text('\n'.join(stroki) + '\n', encoding='utf-8')


def vyzov(ts, tid, cmd, fon=False):
    inp = dict(command=cmd, **(dict(run_in_background=True) if fon else {}))
    return sl(type='assistant', timestamp=ts, message=dict(content=[dict(type='tool_use', id=tid, name='Bash', input=inp)]))


def rezultat(ts, tid, tekst, fon_id=None, oshibka=False):
    e = dict(type='user', timestamp=ts, message=dict(content=[dict(type='tool_result', tool_use_id=tid, content=tekst, is_error=oshibka)]))
    if fon_id:
        e['toolUseResult'] = dict(backgroundTaskId=fon_id)
    return sl(**e)


def uvedomlenie(ts, tid):
    return sl(type='user', timestamp=ts, message=dict(content=f'<task-notification><task-id>b1</task-id><tool-use-id>{tid}</tool-use-id><status>completed</status></task-notification>'))


def test_uzel_kommit_tolko_udavshijsya(tmp_path, monkeypatch):
    zapisat_v(tmp_path, monkeypatch, [
        vyzov('2026-12-23T10:00:00Z', 'toolu_c1', 'git commit -m a'), rezultat('2026-12-23T10:00:05Z', 'toolu_c1', 'On branch x\nnothing to commit, working tree clean'),
        vyzov('2026-12-23T10:05:00Z', 'toolu_c2', 'git commit -m b'), rezultat('2026-12-23T10:05:09Z', 'toolu_c2', 'pre-commit: ОТКАЗ', oshibka=True)])
    z = U.zapis('/x/y', 'sx', None)
    assert z['kommit_ts'] is None                                                          # отказ крюка и «нечего коммитить» — не коммит
    zapisat_v(tmp_path, monkeypatch, [vyzov('2026-12-23T10:10:00Z', 'toolu_c3', 'git commit -m c'), rezultat('2026-12-23T10:10:07Z', 'toolu_c3', '[main a1b2c3d] c\n 1 file changed, 2 insertions(+)')])
    assert U.zapis('/x/y', 'sx', None)['kommit_ts'] == '2026-12-23T10:10:07Z'                # время результата


def test_uzel_vyzov_perehodit_mezhdu_chteniyami(tmp_path, monkeypatch):
    zapisat_v(tmp_path, monkeypatch, [vyzov('2026-12-23T10:00:00Z', 'toolu_c1', 'git commit -m a')])
    z1 = U.zapis('/x/y', 'sx', None)
    assert z1['ozhid'] == {'toolu_c1': ['kom', '2026-12-23T10:00:00Z']} and z1['kommit_ts'] is None
    zapisat_v(tmp_path, monkeypatch, [rezultat('2026-12-23T10:00:30Z', 'toolu_c1', '[main a1b2c3d] a')])               # результат пришёл в следующем чтении
    z2_ = U.zapis('/x/y', 'sx', None, ozhid=z1['ozhid'])
    assert z2_['kommit_ts'] == '2026-12-23T10:00:30Z' and z2_['ozhid'] == {}


def test_uzel_fon_po_id_vyzova(tmp_path, monkeypatch):
    zapisat_v(tmp_path, monkeypatch, [vyzov('2026-12-23T10:00:00Z', 'toolu_f1', 'sleep 900', fon=True), vyzov('2026-12-23T10:01:00Z', 'toolu_f2', 'pytest', fon=True)])
    z = U.zapis('/x/y', 'sx', None)
    assert z['fon_ts'] == '2026-12-23T10:00:00Z' and set(z['ozhid']) == {'toolu_f1', 'toolu_f2'}
    zapisat_v(tmp_path, monkeypatch, [uvedomlenie('2026-12-23T10:20:00Z', 'toolu_f2')])
    z = U.zapis('/x/y', 'sx', None, ozhid=z['ozhid'])
    assert z['fon_ts'] == '2026-12-23T10:00:00Z' and set(z['ozhid']) == {'toolu_f1'}         # закончилась ДРУГАЯ команда — первая ещё в фоне
    zapisat_v(tmp_path, monkeypatch, [uvedomlenie('2026-12-23T10:40:00Z', 'toolu_f1')])
    z = U.zapis('/x/y', 'sx', None, ozhid=z['ozhid'])
    assert z['fon_ts'] is None and z['ozhid'] == {}


def test_uzel_fon_po_tajmautu(tmp_path, monkeypatch):
    zapisat_v(tmp_path, monkeypatch, [vyzov('2026-12-23T10:00:00Z', 'toolu_t1', 'долго'), rezultat('2026-12-23T10:02:00Z', 'toolu_t1', 'moved to the background', fon_id='bq1')])
    z = U.zapis('/x/y', 'sx', None)
    assert z['ozhid'] == {'toolu_t1': ['fon', '2026-12-23T10:02:00Z']} and z['fon_ts'] == '2026-12-23T10:02:00Z'        # команду унесло в фон само


def test_zapisat_hranit_ozhid_i_nazad_v_poziciyu(tmp_path, rezh):
    rezh('vkl')
    now = at('12:00')
    f = str(tmp_path / 'r.sqlite')
    z = z2(now, otvet_min=5)
    z['ozhid'] = {'toolu_f1': ['fon', (now - timedelta(minutes=20)).strftime('%Y-%m-%dT%H:%M:%SZ')], 'toolu_star': ['fon', '2026-12-01T00:00:00Z']}
    z['fon_ts'] = None
    R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet([okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z)])}, rabochie=f)
    c = R.otkryt(f)
    assert json.loads(c.execute("SELECT ozhid FROM metki WHERE sessiya='s5'").fetchone()[0]).keys() == {'toolu_f1'}     # забытый вызов старше суток отброшен
    assert c.execute("SELECT fon_ts FROM metki WHERE sessiya='s5'").fetchone()[0] == (now - timedelta(minutes=20)).strftime('%Y-%m-%dT%H:%M:%SZ')
    assert R.pozicii(c, ['router'])['router']['s5:ozhid'].keys() == {'toolu_f1'}


def test_fon_otkryt_ne_snimaetsya_chuzhim_uvedomleniem_i_staryj_fon_pishetsya(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    iso = lambda mn: (start - timedelta(minutes=mn)).isoformat()  # noqa: E731

    def shag(mn):
        now = start + timedelta(minutes=mn)
        z = z2(now, otvet_min=mn + 30, ozhid={'toolu_f1': ['fon', iso(30)]}, fon_ts=None, fon_konec_ts=iso(-5))   # конец ДРУГОЙ фоновой команды новее начала
        return R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet([okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z)])}, rabochie=str(tmp_path / 'r.sqlite'),
                       povtor_min=60)['stroki']
    assert not [x for x in shag(0) + shag(60) if 'простаивает' in x]                          # фон открыт (30–90 мин) — не простой
    st = [x for x in shag(160) if 'простаивает' in x]                                         # 190 мин ≥ 3 ч — строка с припиской
    assert len(st) == 1 and 'статус фона неизвестен, проверить' in st[0]


def test_kommit_do_zadachi_ne_zachityvaetsya(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    iso = lambda mn: (start - timedelta(minutes=mn)).isoformat()  # noqa: E731
    z = z2(start, brif_min=200, kommit_ts=iso(400))                                            # последний коммит — ДО выдачи этой задачи
    r = R.obhod(str(tmp_path / 'a.sqlite'), start, otvety={'router': otvet([okno('%5', 'рабочий 2', status='busy', sessiya='s5', ekran=ek(esc=True), zapis=z)])},
                rabochie=str(tmp_path / 'r.sqlite'), povtor_min=60)
    st = [x for x in r['stroki'] if 'коммита' in x]
    assert len(st) == 1 and 'с выдачи задачи' in st[0] and '3 ч без удавшегося коммита' in st[0]


def test_zadacha_bez_okna(tmp_path, rezh):
    rezh('vkl')
    f = str(tmp_path / 'r.sqlite')
    now = at('12:00')
    c = R.otkryt(f)
    c.execute("INSERT INTO porucheniya VALUES('common','sA',?,'brif','Z114','[]')", ((now - timedelta(minutes=300)).isoformat(),))
    c.execute("INSERT INTO sessii VALUES('common','sA',?,?,0)", ((now - timedelta(minutes=300)).isoformat(), (now - timedelta(minutes=90)).isoformat()))
    c.commit()
    zz = [dict(id='Z114', gde='', pr=60), dict(id='Z99', gde='', pr=100)]
    ved = [dict(mashina='common', okno='рабочий 4', panel='%4', sostoyanie='pusto', zadacha=None, sessiya='sA')]
    st = R.zadachi_bez_okna(c, zz, ved, now, 'vkl', '')
    assert st == ['Z114 (в реестре 60 %) без окна 90 мин: последний брал common — окно очищено; назначение не подтверждено — порог 60 мин']
    assert R.zadachi_bez_okna(c, zz, ved, now + timedelta(minutes=1), 'vkl', '') == []                       # тот же порог — раз
    ved2 = [dict(ved[0], sostoyanie='zhdyot', zadacha='Z114')]
    assert R.zadachi_bez_okna(c, zz, ved2, now + timedelta(minutes=200), 'vkl', '') == []                    # окно держит задачу — не «без окна»
    ved3 = [dict(mashina='common', okno='*', panel='*', sostoyanie='uzel', zadacha=None, sessiya=None)]
    st = R.zadachi_bez_okna(c, zz, ved3, now + timedelta(minutes=200), 'vkl', '')
    assert len(st) == 1 and 'машина не видна' in st[0] and 'порог 240 мин' in st[0]
    assert R.zadachi_bez_okna(c, [dict(id='Z114', gde='', pr=100)], ved, now + timedelta(days=2), 'vkl', '') == []   # закрытая — не интересна
