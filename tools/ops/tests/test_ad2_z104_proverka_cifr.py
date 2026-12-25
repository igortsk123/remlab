"""Z104 · проверка цифр в сводке AD2 (выпуски 25.12 10:18 и 11:04): четыре ошибки, найденные сверкой строк с первоисточником.
п. 1 «Работников: N» — окна с сессией, а не «работают» → «(в ходе M)»; п. 3 «стоит N ч» у освобождённой задачи считалось по окну рабочего, а не по журналу;
п. 4 «100 % без проверки» у задачи, закрытой в журнале с --proverka; п. 5 «Deploy не начат» при выключенном автодеплое (ADR-0571) — не тревога."""
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
from test_zhurnal_epizody import H, T0, m  # noqa: E402,F401  — стенд журнала задач (без боевых файлов)
import pytest  # noqa: E402
import rabochie as R  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402
import svodka_shablon as shb  # noqa: E402
import vykladka as vk  # noqa: E402

NOW = datetime(2026, 12, 25, 11, 4, tzinfo=timezone.utc)
M = 'a1b2c3d4e5' + '0' * 30
POZADI = f'прод ПОЗАДИ main {M[:12]}: изменён код: tools/x.py'


@pytest.fixture
def h(tmp_path):
    return H(tmp_path)


# ── п. 1: «Работников» ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_p1_rabotnikov_pokazyvaet_skolko_v_hode():
    assert shb.stroki_rabotnikov({'common': 3, 'router': 8}, 4)[0] == 'Работников: 11 (в ходе 4)'
    assert shb.stroki_rabotnikov({'common': 3, 'router': 8}, 0)[0] == 'Работников: 11 (в ходе 0)'          # ноль — тоже правда, не «нет данных»
    assert shb.stroki_rabotnikov({'common': 3, 'router': 8})[0] == 'Работников: 11'                         # в ходе не знаем — прежний вид
    assert shb.stroki_rabotnikov({'common': 3, 'router': None}, 2)[0].startswith('Работников: 3 (в ходе 2) (по router')


# ── п. 3: «стоит N ч» по журналу у освобождённой задачи ────────────────────────────────────────────────────────────────────────────────────

def test_p3_osvobozhdennaya_zadacha_hod_iz_zhurnala(h):
    h.v_hod('Z1', T0, 'common/рабочий 1')
    h.D('osvobodil', 'Z1', m(120), prover_do='2026-12-24T05:00Z')                                           # ОСВОБОДИЛ в 03:00, статус ОЧЕРЕДЬ
    old = '2026-12-24T01:30:00+00:00'                                                                       # последнее событие окна рабочего — 01:30
    naz, hod = R.iz_zhurnala_naznach({}, {'Z1': old}, h.d)
    assert 'Z1' not in naz                                                                                  # в назначения она не идёт (окна нет)
    assert R.dt(hod['Z1']) == T0 + timedelta(minutes=120)                                                   # а ход — по журналу: освободили в 03:00, не «стоит с 01:30»


def test_p3_ochered_bez_proverki_hod_ne_trogaem(h):
    h.D('novaya', 'Z2', T0, tekst='в очереди, не освобождалась')
    h.D('ochered', 'Z2', m(5))
    _, hod = R.iz_zhurnala_naznach({}, {'Z2': '2026-12-24T00:10:00+00:00'}, h.d)
    assert hod['Z2'] == '2026-12-24T00:10:00+00:00'                                                         # обычная очередь — как было


# ── п. 4: «без проверки» ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_p4_zakrytye_zhurnalom(h):
    W = h.v_hod('Z1', T0, 'common/рабочий 1')
    h.rab('sdal', W, T0, sha='a' * 40)
    h.D('zakryt', 'Z1', T0, sha='a' * 40, proverka='CI: зелёный · живое: проверено вручную')
    h.v_hod('Z2', T0, 'common/рабочий 2')                                                                   # Z2 в ходе — не закрыта
    assert sv.zakrytye_zhurnalom(h.d) == {'Z1'}
    assert sv.zakrytye_zhurnalom(h.d + '-net-takoj-papki') == set()                                         # журнала нет — пусто, не падаем


def zadacha(z, **kw):
    return dict(id=z, razdel='', sut='кровать подушками не к стене', pr=100, kto='', gde='', chto='', prinyata=False, prin=None, **kw)


def test_p4_zakryta_v_zhurnale_ne_bez_proverki():
    zz = [zadacha('Z92', zakryta_zhurnal=True), zadacha('Z93', zakryta_zhurnal=False)]
    t = sv.kratkaya(zz, None, {}, NOW, soobshch=set())
    z92 = next(x for x in t if 'Z92' in x)
    z93 = next(x for x in t if 'Z93' in x)
    assert z92.endswith('принято (журнал задач)') and 'без проверки' not in z92
    assert z93.endswith('100 % без проверки')                                                                # без закрытия в журнале и без приёмки — по-прежнему честно «без проверки»


def test_p1_p4_boevaya_provodka_kratkaya_iz_bazy(tmp_path, monkeypatch):
    """Приёмка r9 (CHANGES): `kratkaya_iz_bazy` должна САМА прочитать журнал и ведомость окон и передать дальше — а не только `kratkaya`/`stroki_rabotnikov` по отдельности.
    Подставной журнал: Z2 закрыта с --proverka → «принято (журнал задач)»; окна Z1+Z2 заняты → «Работников: N (в ходе 2)». Убери `z['zakryta_zhurnal'] = …` или `v_hode=…` — красный."""
    import hod_zadachi as hz
    from test_ad2_dostavka import OKNA, aktivnaya, at
    import nablyudeniya as nab
    import store as s
    import zhurnal_zadach as ZZ
    akt, dom = aktivnaya(tmp_path, pokazano='')
    import dostavka as dv
    with s.tx(akt, True) as c:
        tok = dv.token(c, 'dir-A')
    nab.sobrat(akt, at('09:02'), okna=OKNA, koren=dom, token=tok)                           # свежий цикл наблюдений, как перед выпуском (dostavka.vydat)
    (tmp_path / 'zhurnal').mkdir()
    hh = H(tmp_path / 'zhurnal')
    W = hh.v_hod('Z2', T0, 'common/рабочий 1')
    hh.rab('sdal', W, T0, sha='a' * 40)
    hh.D('zakryt', 'Z2', T0, sha='a' * 40, proverka='CI: зелёный · живое: проверено вручную')
    monkeypatch.setattr(ZZ, 'DIR', hh.d)                                                   # боевая проводка читает журнал по умолчанию — подставляем каталог
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)                                       # без этого журнал не читается; сеть/git подставные:
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: {})
    monkeypatch.setattr(sv, 'stroka_vykladki', lambda now: None)
    monkeypatch.setattr(sv, 'shablon_okna', lambda c, now: dict(hod={}, zanyaty={'Z1', 'Z2'}))
    with s.tx(akt, True) as c:
        kor = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:02'), md=False)]
        shab = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:02'), md=False, shablon=True)]
    z2 = next((x for x in kor if x.startswith('✅ Z2')), None)
    assert z2 and z2.endswith('принято (журнал задач)') and 'без проверки' not in z2, kor
    assert any(x.startswith('Работников: ') and x.endswith('(в ходе 2)') for x in shab), shab


# ── п. 5: выкладка при выключенном автодеплое ──────────────────────────────────────────────────────────────────────────────────────────────

def run(imya, konec, status='completed', concl='success'):
    t = NOW - timedelta(minutes=konec)
    return dict(name=imya, head_sha=M, status=status, conclusion=concl, created_at=(t - timedelta(minutes=2)).isoformat(),
                run_started_at=(t - timedelta(minutes=2)).isoformat(), updated_at=t.isoformat())


def test_p5_deploy_ne_nachat_pri_vyklyuchennom_avtodeploe_ne_trevoga():
    assert vk.AVTODEPLOJ_VYKLYUCHEN is True
    z, t = vk.etap(1, POZADI, M, [run('CI gate', 36)], NOW)
    assert z == 'idyot' and 'ждёт кнопки владельца' in t and 'Deploy не начат' not in t
    assert not vk.stroka(dict(znak=z, tekst=t)).startswith('❗')


def test_p5_krasnoe_ostayotsya_krasnym(monkeypatch):
    assert vk.etap(1, POZADI, M, [run('CI gate', 5, concl='failure')], NOW)[0] == 'krasn'                  # красный CI — по-прежнему ❗
    assert vk.etap(1, POZADI, M, [run('CI gate', 50), run('Deploy prod', 20, concl='failure')], NOW)[0] == 'krasn'
    assert vk.etap(1, POZADI, M, [run('CI gate', 50), run('Deploy prod', 30)], NOW)[0] == 'krasn'          # Deploy прошёл, а прод позади — это ошибка выкладки
    monkeypatch.setattr(vk, 'AVTODEPLOJ_VYKLYUCHEN', False)                                                 # включат автодеплой обратно — прежняя тревога
    assert vk.etap(1, POZADI, M, [run('CI gate', 36)], NOW)[0] == 'krasn'
