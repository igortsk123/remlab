"""AD2 · свободные рабочие без задачи (Z137 · (б)+(в), `tools/direktor/ad2/svobodnye.py`; план Astra plan-astra-2.md §(б)(в)).

Порча по плану: воспроизвести c6 и rab2, очистить очередь, потерять событие освобождения, перезапустить AD2 — периодическая сверка обязана найти обоих;
таймер простоя после перезапуска не обнуляется; отключить выдачу тревог — независимая сверка обнаруживает; назначили одному — исчезает только его тревога."""
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_z76_rabochie import ek, okno, otvet, zap  # noqa: E402,F401
from test_ad2_z76_rabochie import rezh  # noqa: E402,F401  (фикстура режима workers_v2)
from test_ad2_dostavka import at  # noqa: E402
import rabochie as R  # noqa: E402
import svobodnye as SV  # noqa: E402


def idle(panel, imya, sess, **k):
    return okno(panel, imya, status='idle', sessiya=sess, **k)


def busy(panel, imya, sess):
    return okno(panel, imya, status='busy', sessiya=sess, ekran=ek(esc=True))


def prohod(tmp_path, now, okna, f=None, **kw):
    f = f or str(tmp_path / 'r.sqlite')
    return R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet(okna)}, rabochie=f, **kw), f


def svobodnye_stroki(r):
    return [x for x in r['stroki'] if x.startswith(('🔴', '❗'))]


def test_c6_i_rab2_свободны_красная_строка_с_пятой_минуты_даже_при_пустой_очереди(tmp_path, rezh):
    now = at('12:00')
    c6, rab2 = idle('%1', 'c6', 's1'), idle('%2', 'rab2', 's2')
    r, f = prohod(tmp_path, now, [c6, rab2])
    assert svobodnye_stroki(r) == []                                   # первый взгляд — 0 мин
    r, _ = prohod(tmp_path, now + timedelta(minutes=4), [c6, rab2], f=f)
    assert svobodnye_stroki(r) == []
    r, _ = prohod(tmp_path, now + timedelta(minutes=5), [c6, rab2], f=f)
    s = svobodnye_stroki(r)
    assert len(s) == 2 and all('свободен без задачи 5 мин' in x and 'порог 5 мин' in x and x.endswith('[тень: не отправлено]') for x in s)
    assert any('router · c6' in x for x in s) and any('router · rab2' in x for x in s)
    assert 'очередь код не смотрел' in s[0]                            # очередь не передана — не говорим «пуста»
    r, _ = prohod(tmp_path, now + timedelta(minutes=6), [c6, rab2], f=f)
    assert svobodnye_stroki(r) == []                                   # одна строка на порог, не каждую минуту


def test_с_десятой_минуты_повтор_и_советник_один_раз(tmp_path, rezh):
    now = at('12:00')
    w = idle('%1', 'c6', 's1')
    got = []
    f = str(tmp_path / 'r.sqlite')
    rezh('vkl')
    for mn in (0, 5):
        prohod(tmp_path, now + timedelta(minutes=mn), [w], f=f)
    SV_ = SV.stroki
    # в обход sovetniku подставляем через вызов модуля напрямую после обычных проходов
    c = R.otkryt(f)
    with c:
        out = SV_(c, R.vedomost(c), now + timedelta(minutes=10), 'vkl', '', sovetniku=lambda t: got.append(t) or True)
        again = SV_(c, R.vedomost(c), now + timedelta(minutes=11), 'vkl', '', sovetniku=lambda t: got.append(t) or True)
    assert len([x for x in out if 'повторно директору' in x]) == 1 and 'советнику передано' in out[0] and len(got) == 1 and 'c6' in got[0]
    assert again == [] and len(got) == 1


def test_советник_не_вызывается_в_тени_и_сбой_доставки_не_роняет(tmp_path, rezh):
    now = at('12:00')
    w = idle('%1', 'c6', 's1')
    f = str(tmp_path / 'r.sqlite')
    prohod(tmp_path, now, [w], f=f)
    got = []
    c = R.otkryt(f)
    with c:
        out = SV.stroki(c, R.vedomost(c), now + timedelta(minutes=10), 'ten', ' [тень]', sovetniku=lambda t: got.append(t))
    assert got == [] and 'не передано (тень)' in out[0]
    f2 = str(tmp_path / 'r2.sqlite')
    prohod(tmp_path, now, [w], f=f2)
    c = R.otkryt(f2)

    def падает(t):
        raise OSError('ssh')
    with c:
        out = SV.stroki(c, R.vedomost(c), now + timedelta(minutes=10), 'vkl', '', sovetniku=падает)
    assert 'не передано' in out[0] and 'повторно директору' in out[0]


def test_перезапуск_и_потеря_таблицы_начало_простоя_не_обнуляется(tmp_path, rezh):
    now = at('12:00')
    w = idle('%1', 'c6', 's1')
    r, f = prohod(tmp_path, now, [w])
    for mn in (1, 2, 3):
        prohod(tmp_path, now + timedelta(minutes=mn), [w], f=f)
    c = R.otkryt(f)
    with c:
        c.execute('DELETE FROM svobodnye')                                # «потеряли событие освобождения» / перезапуск с пустой таблицей
    r, _ = prohod(tmp_path, now + timedelta(minutes=7), [w], f=f)         # новая «служба» видит окно: простой считается по снимкам с 12:00, не с 12:07
    s = svobodnye_stroki(r)
    assert len(s) == 1 and 'свободен без задачи 7 мин (с 12:00 UTC)' in s[0] and 'порог 5 мин' in s[0]


def test_назначили_одному_пропадает_только_его_тревога(tmp_path, rezh):
    now = at('12:00')
    a, b = idle('%1', 'c6', 's1'), idle('%2', 'rab2', 's2')
    r, f = prohod(tmp_path, now, [a, b])
    prohod(tmp_path, now + timedelta(minutes=5), [a, b], f=f)
    a2 = busy('%1', 'c6', 's1')
    r, _ = prohod(tmp_path, now + timedelta(minutes=6), [a2, b], f=f)
    c = R.otkryt(f)
    with c:
        sp = SV.spisok(c, now + timedelta(minutes=6))
        line = SV.svodka_stroka(sp)
    assert [(e['rabochij'], e['otkryt'], e['naznacheno']) for e in sp] == [('router · c6', False, 'naznacheno'), ('router · rab2', True, 'нет')]
    assert line.startswith('🔴 Свободно 1 без задачи — rab2 6 мин. Директору сказано, назначения нет')
    r, _ = prohod(tmp_path, now + timedelta(minutes=10), [a2, b], f=f)
    s = svobodnye_stroki(r)
    assert len(s) == 1 and 'rab2' in s[0] and 'c6' not in s[0]
    # освободился снова — новый эпизод со своим началом
    r, _ = prohod(tmp_path, now + timedelta(minutes=20), [a, b], f=f)
    c = R.otkryt(f)
    with c:
        assert len([e for e in SV.spisok(c, now + timedelta(minutes=20)) if e['rabochij'].endswith('c6')]) == 2


def test_окно_пропало_эпизод_закрыт_а_машина_не_видна_не_закрывает(tmp_path, rezh):
    now = at('12:00')
    w = idle('%1', 'c6', 's1')
    r, f = prohod(tmp_path, now, [w])
    r, _ = prohod(tmp_path, now + timedelta(minutes=1), [], f=f)
    c = R.otkryt(f)
    with c:
        assert [e['naznacheno'] for e in SV.spisok(c, now)] == ['okno_propalo']
    f2 = str(tmp_path / 'r3.sqlite')
    prohod(tmp_path, now, [w], f=f2)
    c = R.otkryt(f2)
    with c:
        uzel = [dict(mashina='router', panel='%1', okno='c6', sostoyanie='uzel', zadacha=None, osnovanie=None, zhdyot_s=None, ts=now.isoformat(), sessiya='s1')]
        SV.stroki(c, uzel, now + timedelta(minutes=1), 'ten', '')
        assert [e['otkryt'] for e in SV.spisok(c, now)] == [True]                  # машина не прочитана — это не «окна нет», эпизод жив


def test_явное_освобождение_до_срока_тревог_нет_после_срока_есть(tmp_path, rezh):
    now = at('12:00')
    w = idle('%1', 'c6', 's1')
    r, f = prohod(tmp_path, now, [w])
    c = R.otkryt(f)
    with c:
        assert SV.osvobodit(c, 'router', 'c6', (now + timedelta(minutes=30)).isoformat(timespec='seconds'), 'жду слова владельца') == 1
        with pytest.raises(ValueError):
            SV.osvobodit(c, 'router', 'c6', now.isoformat(), '  ')
    r, _ = prohod(tmp_path, now + timedelta(minutes=12), [w], f=f)
    assert svobodnye_stroki(r) == []
    r, _ = prohod(tmp_path, now + timedelta(minutes=31), [w], f=f)
    assert any('свободен без задачи' in x for x in svobodnye_stroki(r))


def test_свободен_только_без_открытой_задачи_и_без_фона_и_не_ждущий_директора(tmp_path, rezh):
    now = at('12:00')
    iso = lambda mn: (now - timedelta(minutes=mn)).isoformat()  # noqa: E731
    f = str(tmp_path / 'r.sqlite')
    zad = idle('%1', 'c6', 's1', zapis=zap(poruch=[(iso(30), 'brif', 'Z77', [])], vvod_ts=iso(30)))          # сдал, ждёт приёмки: задача открыта
    sv = idle('%2', 'rab2', 's2')
    prohod(tmp_path, now, [zad, sv], f=f)
    c = R.otkryt(f)
    with c:
        ved = {v['okno']: v for v in R.vedomost(c)}
        assert ved['c6']['zadacha'] == 'Z77' and ved['rab2']['zadacha'] in (None, '')
        assert SV.svoboden(c, ved['c6'], now, otkrytye={'Z77'})[0] is False                 # задача открыта
        assert SV.svoboden(c, ved['c6'], now, otkrytye={'Z1'})[0] is True                   # задача закрыта — свободен
        assert SV.svoboden(c, ved['c6'], now, otkrytye=None)[0] is False                    # открытость неизвестна — не будим зря
        assert SV.svoboden(c, ved['rab2'], now)[0] is True
        v = dict(ved['rab2'], zhdyot_s='2026-12-26T11:50:00')
        assert SV.svoboden(c, v, now)[0] is False                                           # ждёт ответа директора — это другая тревога
        c.execute('INSERT OR REPLACE INTO metki(mashina, sessiya, fon_ts) VALUES(?,?,?)', ('router', 's2', (now - timedelta(minutes=3)).isoformat()))
        assert SV.svoboden(c, ved['rab2'], now)[0] is False                                 # ждёт свою фоновую команду
        d = dict(ved['rab2'], sostoyanie='zanyat')
        assert SV.svoboden(c, d, now)[0] is False


def test_сверка_находит_свободного_у_которого_тревога_не_записана(tmp_path, rezh):
    now = at('12:00')
    w = idle('%1', 'c6', 's1')
    r, f = prohod(tmp_path, now, [w])
    for mn in (1, 2, 3, 4):
        prohod(tmp_path, now + timedelta(minutes=mn), [w], f=f)
    c = R.otkryt(f)
    with c:
        c.execute("INSERT OR REPLACE INTO svobodnye SELECT * FROM svobodnye")     # без изменений
        ved = R.vedomost(c)
        # «отключили выдачу тревог»: сверка видит свободного 8 мин без записи тревоги
        out = SV.sverka(c, ved, now + timedelta(minutes=8), 'ten', ' [тень]')
        assert len(out) == 1 and 'неисправность будильника' in out[0] and 'c6' in out[0] and 'свободен 8 мин' in out[0]
        assert SV.sverka(c, ved, now + timedelta(minutes=9), 'ten', ' [тень]') == []     # раз на эпизод
        # тревога была записана — сверка молчит
        c.execute('DELETE FROM trevogi')
        R.trevoga(c, 'svoboden', c.execute('SELECT epizod FROM svobodnye').fetchone()[0], 5, now, 'ten')
        c.execute("DELETE FROM trevogi WHERE vid='svoboden_sboj'")
        assert SV.sverka(c, ved, now + timedelta(minutes=10), 'ten', ' [тень]') == []


def test_сводка_без_свободных_молчит_и_формат_строки():
    assert SV.svodka_stroka([]) is None
    sp = [dict(rabochij='pakardev · c6', svoboden_s='2026-12-26T08:00:00', minut=12, predlozheno='—', reakciya='повтор директору', naznacheno='нет', do=None, otkryt=True),
          dict(rabochij='pakardev · rab2', svoboden_s='2026-12-26T08:04:00', minut=8, predlozheno='—', reakciya='директору сказано', naznacheno='нет', do=None, otkryt=True),
          dict(rabochij='pakardev · r5', svoboden_s='2026-12-26T07:00:00', minut=20, predlozheno='—', reakciya='—', naznacheno='naznacheno', do=None, otkryt=False)]
    assert SV.svodka_stroka(sp) == '🔴 Свободно 2 без задачи — c6 12 мин, rab2 8 мин. Директору сказано, назначения нет.'


def test_режим_off_ничего_не_пишет(tmp_path, rezh):
    rezh('off')
    r, f = prohod(tmp_path, at('12:00'), [idle('%1', 'c6', 's1')])
    assert r['stroki'] == [] and not os.path.exists(f)


def test_доставка_советнику_идёт_в_окно_советника_через_общую_вставку(monkeypatch):
    import puls
    calls = []

    class Р:
        returncode = 0
        stdout = stderr = ''

    def run(cmd, **k):
        calls.append((cmd, k.get('input')))
        return Р()
    assert SV.dostavit_sovetniku('текст', run=run) is True
    assert 'sovetnik-remlab' in calls[0][0][-1] and calls[0][1] == 'текст'
    Р.returncode = 3
    assert SV.dostavit_sovetniku('текст', run=run) is False
    assert puls.komanda  # общая вставка существует


def test_обход_сам_зовёт_сверку_когда_выдача_тревог_отключена(tmp_path, rezh, monkeypatch):
    now = at("12:00")
    w = idle("%1", "c6", "s1")
    r, f = prohod(tmp_path, now, [w])
    monkeypatch.setattr(R, "eskalaciya", lambda *a, **k: None)         # «отключили выдачу тревог»: строк нет и записей тревог нет
    r, _ = prohod(tmp_path, now + timedelta(minutes=7), [w], f=f)
    assert [x for x in r["stroki"] if "свободен без задачи" in x] == []
    assert any("неисправность будильника" in x and "c6" in x for x in r["stroki"])


def test_в_боевом_режиме_обход_доставляет_советнику_ровно_раз(tmp_path, rezh, monkeypatch):
    rezh("vkl")
    got = []
    monkeypatch.setattr(SV, "dostavit_sovetniku", lambda t: got.append(t) or True)
    now = at("12:00")
    w = idle("%1", "c6", "s1")
    r, f = prohod(tmp_path, now, [w])
    for mn in (5, 10, 11, 12):
        r, _ = prohod(tmp_path, now + timedelta(minutes=mn), [w], f=f)
    assert len(got) == 1 and "c6" in got[0]


def test_очищенное_окно_pusto_тоже_свободно(tmp_path, rezh):
    now = at("12:00")
    w = okno("%1", "c6", status="idle", sessiya="s1", ekran=ek(pusto=True))
    r, f = prohod(tmp_path, now, [w])
    r, _ = prohod(tmp_path, now + timedelta(minutes=5), [w], f=f)
    assert any("свободен без задачи 5 мин" in x for x in svobodnye_stroki(r))


def test_результат_обхода_несёт_список_и_строку_сводки(tmp_path, rezh):
    now = at("12:00")
    w = idle("%1", "c6", "s1")
    r, f = prohod(tmp_path, now, [w])
    r, _ = prohod(tmp_path, now + timedelta(minutes=6), [w], f=f)
    assert [(e["rabochij"], e["minut"]) for e in r["svobodnye"]] == [("router · c6", 6)]
    assert r["svobodnye_svodka"] == "🔴 Свободно 1 без задачи — c6 6 мин. Директору сказано, назначения нет."


# ── правки по приёмке r7 (CHANGES REQUIRED, цикл 1): п. 1 пустой список, п. 2 сводка, п. 5 now обхода ──

def _zad_z77(now, minut=30):
    return idle('%1', 'c6', 's1', zapis=zap(poruch=[((now - timedelta(minutes=minut)).isoformat(), 'brif', 'Z77', [])], vvod_ts=(now - timedelta(minutes=minut)).isoformat()))


def test_все_задачи_закрыты_а_окно_ещё_держит_номер_тревога_есть(tmp_path, rezh, monkeypatch):
    """r7 п. 1: реестр прочитан, открытых нет вовсе (Z77 = 100 %) — это «очередь пуста», а не «не знаем»: c6 свободен, строка с 5-й минуты (порча: `or None` вернуть — красный)."""
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [dict(id='Z77', gde='', pr=100)])
    now = at('12:00')
    w = _zad_z77(now)
    r, f = prohod(tmp_path, now, [w])
    r, _ = prohod(tmp_path, now + timedelta(minutes=5), [w], f=f)
    assert any('router · c6' in x and 'свободен без задачи 5 мин' in x for x in svobodnye_stroki(r)), r['stroki']


def test_реестр_не_прочитался_свободных_не_объявляем(tmp_path, rezh, monkeypatch):
    """r7 п. 1, обратная сторона: реестр не прочитался ([]) — открытость неизвестна, номер у окна = занято (не гадаем и не поднимаем ложную тревогу)."""
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [])
    now = at('12:00')
    w = _zad_z77(now)
    r, f = prohod(tmp_path, now, [w])
    r, _ = prohod(tmp_path, now + timedelta(minutes=7), [w], f=f)
    assert svobodnye_stroki(r) == []


def test_срок_освобождения_сверяется_с_now_обхода_а_не_с_часами():
    """r7 п. 5: строка сводки считает срок освобождения от переданного `now` (в тесте — 2026 год, часы машины другие)."""
    now = at('12:00')
    sp = [dict(rabochij='router · c6', minut=9, otkryt=True, reakciya='директору сказано', do=(now + timedelta(minutes=30)).isoformat())]
    assert SV.svodka_stroka(sp, now) is None                                   # освобождён до 12:30 — в сводку не идёт
    assert SV.svodka_stroka(sp, now + timedelta(minutes=31)) is not None       # срок прошёл по времени обхода — идёт


def test_сводка_владельцу_и_директору_несёт_имена_и_минуты(tmp_path, rezh, monkeypatch):
    """r7 п. 2: при workers_v2=vkl полный выпуск (kratkaya_iz_bazy) содержит строку «🔴 Свободно N без задачи — c6 6 мин…» из окон рабочих.
    Порча: убрать `svobodnye_stroka=…` в вызове шаблона или `svobodnye_svodka` из `dlya_svodki` — красный."""
    import dostavka as dv
    import nablyudeniya as nab
    import store as s
    import svodka_iz_bazy as sv
    from test_ad2_dostavka import OKNA, aktivnaya
    rezh('vkl')
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [dict(id='Z5', gde='', pr=40)])
    now = at('09:02')
    w = idle('%1', 'c6', 's1')
    r, f = prohod(tmp_path, now - timedelta(minutes=7), [w])
    r, _ = prohod(tmp_path, now - timedelta(minutes=1), [w], f=f)                # эпизод идёт 6 минут
    akt, dom = aktivnaya(tmp_path, pokazano='')
    with s.tx(akt, True) as c:
        tok = dv.token(c, 'dir-A')
    nab.sobrat(akt, now, okna=OKNA, koren=dom, token=tok)
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    monkeypatch.setattr(sv, 'stroka_vykladki', lambda n: None)
    monkeypatch.setenv('AD2_RABOCHIE', f)                                         # файл рабочих — тот, что писал обход выше
    d = R.dlya_svodki(str(tmp_path / 'a.sqlite'), now)
    assert d and d['svobodnye_svodka'] and 'c6 7 мин' in d['svobodnye_svodka'], d
    with s.tx(akt, True) as c:
        shab = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, now, md=False, shablon=True)]
    assert any(x.startswith('🔴 Свободно 1 без задачи — c6') for x in shab), shab
    assert any('c6 7 мин' in x for x in shab)


def test_в_тени_сводка_владельцу_прежняя(tmp_path, rezh, monkeypatch):
    """workers_v2=ten: окна рабочих в выпуск не идут — строки «Свободно N» владельцу нет (текст прежний до решения директора)."""
    now = at('09:02')
    w = idle('%1', 'c6', 's1')
    r, f = prohod(tmp_path, now - timedelta(minutes=7), [w])
    r, _ = prohod(tmp_path, now - timedelta(minutes=1), [w], f=f)
    assert R.dlya_svodki(str(tmp_path / 'a.sqlite'), now, env={'AD2_RABOCHIE': f}) is None


def test_журнал_прочитан_и_пуст_это_открытых_нет_а_не_неизвестно(tmp_path, rezh, monkeypatch):
    """r7 п. 1, путь через журнал задач (budilnik_v1=vkl): журнал вернул [] — «открытых нет», c6 с закрытой Z77 свободен."""
    monkeypatch.setattr(R, 'budilnik_vkl', lambda: True)
    monkeypatch.setattr(R, 'zz_iz_zhurnala', lambda d=None: [])
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [])
    now = at('12:00')
    w = _zad_z77(now)
    r, f = prohod(tmp_path, now, [w])
    r, _ = prohod(tmp_path, now + timedelta(minutes=5), [w], f=f)
    assert any('router · c6' in x and 'свободен без задачи 5 мин' in x for x in svobodnye_stroki(r)), r['stroki']


def test_обход_кладёт_в_сводку_срок_освобождения_по_своему_now(tmp_path, rezh):
    """r7 п. 5 через `obhod`: now обхода — 2020 год, срок освобождения 12:30 того же дня; по часам машины (2026) он «прошёл» бы и строка вернулась бы."""
    from datetime import datetime, timezone
    t0 = datetime(2020, 1, 1, 12, 0, tzinfo=timezone.utc)
    w = idle('%1', 'c6', 's1')
    r, f = prohod(tmp_path, t0, [w])
    c = R.otkryt(f)
    with c:
        assert SV.osvobodit(c, 'router', 'c6', (t0 + timedelta(minutes=30)).isoformat(timespec='seconds'), 'ждёт ответа владельца по плану') == 1
    r, _ = prohod(tmp_path, t0 + timedelta(minutes=8), [w], f=f)
    assert r['svobodnye_svodka'] is None
    r, _ = prohod(tmp_path, t0 + timedelta(minutes=31), [w], f=f)
    assert r['svobodnye_svodka'] and 'c6' in r['svobodnye_svodka']
