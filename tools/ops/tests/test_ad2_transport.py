"""AD2 · квитанция из ответа транспорта (transport.py, dostavka.kvitanciya; аудит 16 п. 5).
Запись разговора подставная, в том же виде, что пишет сессия: вызов отправки и ответ «sent (id: N)». Номер берётся из ответа бота, номер
из команды только сверяется; чужой чат, старая отправка и другой текст квитанцией не становятся; сеть оборвалась — unknown, повторного
выпуска нет; Telegram отклонил или не отправляли — не доставлено; поправка 8082→8083 — событием, строка доставки цела."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, otvet  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
import d_repeticiya as rep  # noqa: E402
import dostavka as dv  # noqa: E402
import store as s  # noqa: E402
import transport as tr  # noqa: E402

SENT = 'sent (id: 8083)'


class Razgovor:
    """Запись разговора сессии директора на диске."""

    def __init__(self, tmp_path, monkeypatch):
        self.f, self.n = tmp_path / 'zapis' / '4017205c-x.jsonl', 0
        self.f.parent.mkdir()
        self.f.write_text('')
        monkeypatch.setenv('AD2_TRANSPORT', str(self.f.parent / '*.jsonl'))

    def stroka(self, tip, content, kogda=None):
        with open(self.f, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(dict(type=tip, timestamp=(kogda or datetime.now(timezone.utc)).isoformat().replace('+00:00', 'Z'),
                                     message=dict(content=content)), ensure_ascii=False, separators=(',', ':')) + '\n')

    def vypusk(self, rid):
        self.stroka('user', [dict(type='tool_result', tool_use_id='b', content=json.dumps(dict(vypusk=rid)))])

    def otpravka(self, tekst, otvet_bota=SENT, chat='1', oshibka=False, kogda=None):
        self.n += 1
        i = f'toolu_{self.n}'
        self.stroka('assistant', [dict(type='tool_use', id=i, name='mcp__plugin_telegram_telegram__reply',
                                       input=dict(chat_id=chat, text=tekst, format='markdownv2'))], kogda)
        if otvet_bota:
            self.stroka('user', [dict(type='tool_result', tool_use_id=i, is_error=oshibka, content=[dict(type='text', text=otvet_bota)])], kogda)


@pytest.fixture
def mir(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path)
    raz = Razgovor(tmp_path, monkeypatch)

    def vydat(hhmm):
        r = dv.vydat(akt, 'dir-A', at(hhmm), tmp_path / 'vyp', okna=OKNA, koren=dom)
        if r['vypusk']:
            raz.vypusk(r['vypusk'])
            r['tekst'] = open(r['fayl'], encoding='utf-8').read()
        return r
    return akt, raz, vydat


def sost(db, rid):
    with s.tx(db, True) as c:
        return c.execute('SELECT state,receipt FROM deliveries WHERE report=?', (rid,)).fetchone(), \
            [(k, json.loads(x)) for k, x in c.execute("SELECT kind,details FROM history WHERE subject=? AND kind LIKE 'ad2.%' ORDER BY seq", (rid,))]


def test_nomer_iz_otveta_bota(mir):
    akt, raz, vydat = mir
    raz.otpravka('старое', 'sent (id: 8001)')
    r = vydat('09:02')
    raz.otpravka(r['tekst'], 'sent (id: 8050)', chat='2')                                        # другой чат
    raz.otpravka(r['tekst'], 'sent (id: 8051)', kogda=datetime.now(timezone.utc) - timedelta(hours=1))   # до выдачи
    raz.otpravka('Понял, делаю', 'sent (id: 8082)')                                             # ответ владельцу — не сводка
    raz.otpravka(r['tekst'])
    k = dv.kvitanciya(akt, r['vypusk'], '8082')                                                 # ровно ошибка 18.12 19:53
    assert (k['state'], k['nomer'], k['peredan']) == ('confirmed', '8083', '8082')
    (st, rc), sob = sost(akt, r['vypusk'])
    assert st == 'confirmed' and json.loads(rc) == ['tg-test/1', '8083']
    assert sob[0][0] == 'ad2.transport' and sob[0][1]['popytka'] == 'toolu_5' and sob[0][1]['sessiya'] == '4017205c' and sob[0][1]['mashina']
    r2 = vydat('09:17')
    raz.otpravka(r2['tekst'])                                                                   # тот же номер второй раз — не бывает
    with pytest.raises(s.Conflict, match='уже у другого выпуска'):
        dv.kvitanciya(akt, r2['vypusk'])


def test_net_otveta_i_obryv(mir):
    akt, raz, vydat = mir
    r = vydat('09:02')
    raz.otpravka(r['tekst'], "reply failed after 0 of 1 chunk(s) sent: Network request for 'sendMessage' failed!", oshibka=True)
    assert dv.kvitanciya(akt, r['vypusk'], '8082')['state'] == 'unknown'                        # номер из рук не помогает
    n = vydat('09:17')
    assert n['vypusk'] is None and 'не подтверждён (unknown)' in n['pochemu']
    raz.otpravka(r['tekst'], 'sent (id: 8090)')                                                 # нашёлся ответ с тем же текстом
    n = vydat('09:32')
    assert n['proshlyj']['stalo'] == 'confirmed' and n['vypusk'] and sost(akt, r['vypusk'])[0][0] == 'confirmed'
    raz.otpravka(n['tekst'], None)                                                              # вызов без ответа: оборвалась сессия
    assert dv.kvitanciya(akt, n['vypusk'])['state'] == 'unknown'
    with pytest.raises(s.Conflict, match='основание'):
        dv.ne_doshlo(akt, n['vypusk'], ' ')
    dv.ne_doshlo(akt, n['vypusk'], 'владелец: сообщения не было')
    (st, rc), sob = sost(akt, n['vypusk'])
    assert (st, rc) == ('failed', None) and sob[-1][0] == 'ad2.zakryt_nepodtverzhdennym' and vydat('09:47')['vypusk']


def test_otkaz_ne_otpravlen_drugoj(mir, monkeypatch):
    akt, raz, vydat = mir
    r = vydat('09:02')
    raz.otpravka(r['tekst'], "reply failed after 0 of 1 chunk(s) sent: Call to 'sendMessage' failed! (400: Bad Request: can't parse entities)", oshibka=True)
    assert (lambda k: (k['state'], k['ishod']))(dv.kvitanciya(akt, r['vypusk'])) == ('inflight', 'otkaz')   # можно отправить тот же текст снова
    raz.otpravka(r['tekst'], 'sent (id: 8101)')
    raz.otpravka(r['tekst'], 'sent (id: 8102)')
    k = dv.kvitanciya(akt, r['vypusk'])
    assert k['nomer'] == '8101' and k['povtory'] == ['8102'] and sost(akt, r['vypusk'])[1][-1] == ('ad2.povtor_otpravki', {'nomera': ['8102']})
    r = vydat('09:17')
    assert dv.kvitanciya(akt, r['vypusk'], '8102')['state'] == 'inflight'                       # отправки нет — и квитанции нет
    n = vydat('09:32')
    assert n['proshlyj'] == dict(vypusk=r['vypusk'], ishod='ne_otpravlen', stalo='failed') and n['vypusk']
    raz.otpravka(n['tekst'] + '⚡ добавил строку', 'sent (id: 8110)')
    assert dv.kvitanciya(akt, n['vypusk'])['sovpalo'] == 'dobavleno'
    r = vydat('09:47')
    raz.otpravka('*Обход 09:47 — свой текст*\nвсё иначе', 'sent (id: 8128)')
    k = dv.kvitanciya(akt, r['vypusk'])
    assert (k['state'], k['ishod'], k['nomer']) == ('failed', 'drugoj', '8128') and sost(akt, r['vypusk'])[0] == ('failed', None)
    r = vydat('10:02')
    monkeypatch.setenv('AD2_TRANSPORT', '/net-takoj-papki/*.jsonl')                             # директор на другой машине
    k = dv.kvitanciya(akt, r['vypusk'], '8200')
    assert (k['state'], k['ishod']) == ('unknown', 'net_dannyh')
    assert dv.kvitanciya(akt, r['vypusk'], None, [otvet(akt, r['vypusk'], ['8200'])])['state'] == 'confirmed'   # --transport с его машины


def test_fajly_do_vydachi(mir, tmp_path, monkeypatch):
    akt, raz, vydat = mir
    do = None

    def net_mesta(self, *a, **kw):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(dv.Path, 'write_text', net_mesta)
    with pytest.raises(OSError):
        vydat('09:02')
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM deliveries').fetchone()[0] == 0                  # не «отправляется» без файла
    monkeypatch.undo()
    assert do is None


def test_popravka_sobytiem(mir):
    akt, raz, vydat = mir
    r = vydat('09:02')
    with s.tx(akt) as c:
        dv.d.receipt(c, r['vypusk'], dv.d.TARGET, '8082')                                       # как записал прежний код
    raz.otpravka(r['tekst'])
    stroka = sost(akt, r['vypusk'])[0]
    assert dv.popravka(akt, r['vypusk']) == dict(bylo='8082', fakt='8083')
    do = rep.dump(akt)
    dv.popravka(akt, r['vypusk'])                                                               # второй раз — ничего
    assert rep.dump(akt) == do and sost(akt, r['vypusk'])[0] == stroka
    with s.tx(akt, True) as c:
        assert dv.tr_nomer(c, r['vypusk'], stroka[1]) == '8083'


def test_komanda_i_bolshoj_fajl(mir, tmp_path):
    akt, raz, vydat = mir
    with open(raz.f, 'a', encoding='utf-8') as fh:                                              # 40 МБ старого — читаем только хвост
        staroe = json.dumps(dict(timestamp='2026-12-01T00:00:00Z', message=dict(content='x' * 100000)), separators=(',', ':')) + '\n'
        fh.write(staroe * 400)
    r = vydat('09:02')
    raz.otpravka(r['tekst'])
    with open(raz.f, 'rb') as fh:
        assert tr.nachalo(fh, os.path.getsize(raz.f), datetime.now(timezone.utc) - timedelta(minutes=5)) > 20 << 20
    sh = [os.path.join(ROOT, 'tools', 'direktor', 'ad2', 'ad2-obhod.sh'), 'kvitanciya', str(akt), r['vypusk'], '8082', 'tg-test/1']
    p = subprocess.run(sh, capture_output=True, text=True, env=dict(os.environ, AD2_PY=sys.executable))
    assert p.returncode == 0 and json.loads(p.stdout)['nomer'] == '8083' and 'записан номер бота' in p.stderr
    r = vydat('09:17')
    p = subprocess.run(sh[:3] + [r['vypusk'], '-', 'tg-test/1'], capture_output=True, text=True, env=dict(os.environ, AD2_PY=sys.executable))
    assert p.returncode == 4 and 'НЕ подтверждено' in p.stderr


def _dva_vypuska(mir):
    akt, raz, vydat = mir
    r1 = vydat('09:02')
    raz.otpravka(r1['tekst'])
    return akt, raz, vydat, r1


def test_tot_zhe_nomer_u_vypuska_drugoj_mashiny_ne_konflikt(mir, monkeypatch):
    """26.12: номер 5799 держал выпуск 20.12 бота другой машины — у каждого бота свои номера в одном чате; обход вставал «уже у другого выпуска»."""
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-A')
    akt, raz, vydat, r1 = _dva_vypuska(mir)
    assert dv.kvitanciya(akt, r1['vypusk'])['state'] == 'confirmed'
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-B')
    r2 = vydat('09:17')
    raz.otpravka(r2['tekst'])                                                                   # тот же «sent (id: 8083)» другого бота
    assert dv.kvitanciya(akt, r2['vypusk'])['state'] == 'confirmed'
    (st1, rc1), _ = sost(akt, r1['vypusk'])
    (st2, rc2), sob = sost(akt, r2['vypusk'])
    assert json.loads(rc1) == ['tg-test/1', '8083'] and json.loads(rc2) == ['tg-test/1', '8083', 'mashina-B']   # прежний ключ цел; читатели берут [1]
    assert [e for e in sob if e[0] == 'ad2.transport'][0][1]['mashina'] == 'mashina-B'


def test_tot_zhe_nomer_u_toj_zhe_mashiny_po_prezhnemu_konflikt(mir, monkeypatch):
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-A')
    akt, raz, vydat, r1 = _dva_vypuska(mir)
    dv.kvitanciya(akt, r1['vypusk'])
    r2 = vydat('09:17')
    raz.otpravka(r2['tekst'])
    with pytest.raises(s.Conflict, match='уже у другого выпуска'):
        dv.kvitanciya(akt, r2['vypusk'])
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-B')                       # новый выпуск сверяет незакрытый r2 уже как выпуск машины B: ключ B свободен
    r3 = vydat('09:32')
    assert json.loads(sost(akt, r2['vypusk'])[0][1]) == ['tg-test/1', '8083', 'mashina-B']
    raz.otpravka(r3['tekst'])                                                                   # тот же номер у B второй раз — конфликт, как прежде
    with pytest.raises(s.Conflict, match='уже у другого выпуска'):
        dv.kvitanciya(akt, r3['vypusk'])


def test_staraya_zapis_bez_mashiny_ne_blokiruet_novuyu_mashinu(mir, monkeypatch):
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: '')                                   # прежняя запись: машина в событии не названа
    akt, raz, vydat, r1 = _dva_vypuska(mir)
    dv.kvitanciya(akt, r1['vypusk'])
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-B')
    r2 = vydat('09:17')
    raz.otpravka(r2['tekst'])
    assert dv.kvitanciya(akt, r2['vypusk'])['state'] == 'confirmed'
    assert json.loads(sost(akt, r2['vypusk'])[0][1]) == ['tg-test/1', '8083', 'mashina-B']


def _staraya_kvitanciya(akt, rid, nomer, sobytie=None):
    """Выпуск, подтверждённый ДО появления машины в записи: квитанция есть, события транспорта нет (так у 5799 от 20.12) или оно без поля `mashina`."""
    with s.tx(akt) as c:
        dv.d.receipt(c, rid, dv.d.TARGET, nomer)
        if sobytie is not None:
            s.audit(c, 'ad2.transport', rid, **sobytie)


def test_staryj_vypusk_bez_sobytiya_transporta_ne_blokiruet_novuyu_mashinu(mir, monkeypatch):
    """r5 K3: настоящие старые выпуски не несут события `ad2.transport` вообще (как 5799 от 20.12) — их ключ [получатель, номер] новую машину не блокирует."""
    akt, raz, vydat = mir
    raz.otpravka('старое', 'sent (id: 8001)')
    r1 = vydat('09:02')
    _staraya_kvitanciya(akt, r1['vypusk'], '8083')
    assert sost(akt, r1['vypusk'])[1] == []                                                     # события транспорта нет
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-B')
    r2 = vydat('09:17')
    raz.otpravka(r2['tekst'])
    assert dv.kvitanciya(akt, r2['vypusk'])['state'] == 'confirmed'
    assert json.loads(sost(akt, r2['vypusk'])[0][1]) == ['tg-test/1', '8083', 'mashina-B']
    assert json.loads(sost(akt, r1['vypusk'])[0][1]) == ['tg-test/1', '8083']                  # старый ключ не тронут


def test_staroe_sobytie_transporta_bez_polya_mashina_ne_blokiruet_novuyu_mashinu(mir, monkeypatch):
    """r5 K3, второй вид: событие есть, но ключа `mashina` в нём нет (раньше писали только номера)."""
    akt, raz, vydat = mir
    r1 = vydat('09:02')
    _staraya_kvitanciya(akt, r1['vypusk'], '8083', sobytie=dict(ishod='confirmed', nomera=['8083']))
    ev = [e for e in sost(akt, r1['vypusk'])[1] if e[0] == 'ad2.transport']
    assert len(ev) == 1 and 'mashina' not in ev[0][1]
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-B')
    r2 = vydat('09:17')
    raz.otpravka(r2['tekst'])
    assert dv.kvitanciya(akt, r2['vypusk'])['state'] == 'confirmed'
    assert json.loads(sost(akt, r2['vypusk'])[0][1]) == ['tg-test/1', '8083', 'mashina-B']


def test_vtoraya_vetka_klyucha_s_mashinoj_proveryaet_poluchatelya(mir, monkeypatch):
    """r5 K7: ключ [получатель, номер, машина] ставится теми же проверками, что d.receipt: выпуск ДРУГОГО получателя с занятым номером — отказ, ключ не пишется."""
    akt, raz, vydat = mir
    r1 = vydat('09:02')
    with s.tx(akt) as c:                                                                        # номер у другого выпуска уже занят — ключ получателя «tg-test/2»
        s.ack(c, r1['vypusk'], s.encode(['tg-test/2', '8083']))
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-B')
    r2 = vydat('09:17')                                                                         # выпуск получателя tg-test/1
    monkeypatch.setattr(dv.d, 'TARGET', 'tg-test/2')                                            # а квитанцию пытаются записать как для tg-test/2
    zapis = dict(nomera=['8083'], mashina='mashina-B', popytka='t', sessiya='s')
    v = dict(ishod='confirmed', sovpalo=True, povtory=None, zapis=zapis)
    with pytest.raises(s.Conflict):
        with s.tx(akt) as c:
            dv.zapisat(c, r2['vypusk'], v)
    monkeypatch.setattr(dv.d, 'TARGET', 'tg-test/1')
    assert sost(akt, r2['vypusk'])[0][1] is None                                                # квитанция не записана


def test_bez_mashiny_u_novogo_zanyatyj_nomer_konflikt(mir, monkeypatch):
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: 'mashina-A')
    akt, raz, vydat, r1 = _dva_vypuska(mir)
    dv.kvitanciya(akt, r1['vypusk'])
    monkeypatch.setattr(tr.socket, 'gethostname', lambda: '')
    r2 = vydat('09:17')
    raz.otpravka(r2['tekst'])
    with pytest.raises(s.Conflict, match='уже у другого выпуска'):
        dv.kvitanciya(akt, r2['vypusk'])
