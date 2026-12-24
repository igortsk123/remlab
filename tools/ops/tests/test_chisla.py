"""Сверка чисел директора с источником (`tools/direktor/chisla.py`, очередь 3 плана Astra-2, 9.1): «6 заявок Azure» при факте 0 → ❗; «0 заявок» → проходит.
Запуск: `python -m pytest tools/ops/tests/test_chisla.py -q -p no:cacheprovider`."""
import io
import json
import os
import sqlite3
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2')]
import chisla as CH  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402

NOW = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)


def azure_baza(tmp_path, vse=0, boevye=0):
    p = tmp_path / 'kontroller-proba.sqlite'
    c = sqlite3.connect(str(p))
    c.execute('CREATE TABLE zayavki(id INTEGER PRIMARY KEY, imitaciya INTEGER NOT NULL)')
    for i in range(vse):
        c.execute('INSERT INTO zayavki(imitaciya) VALUES(?)', (0 if i < boevye else 1,))
    c.commit()
    c.close()
    return str(p)


def F(**kw):
    return {k: dict(znach=v if v is None or isinstance(v, set) else {v}, istochnik='тест', svezho=v is not None) for k, v in kw.items()}


def test_6_заявок_Azure_при_факте_0_расхождение_а_0_заявок_проходит(tmp_path):
    fk = CH.fakty(NOW, ad2=str(tmp_path / 'нет.sqlite'), azure=str(tmp_path / 'нет-базы.sqlite'), zhurnal_dir=str(tmp_path / 'zz'))
    r = CH.sverit('Азур: 6 заявок Azure, всё идёт', fk)
    assert len(r['rashozhdeniya']) == 1 and '«6 заявок»' in r['rashozhdeniya'][0] and '0' in r['rashozhdeniya'][0] and r['ok'] == 0
    r = CH.sverit('Azure: 0 заявок', fk)
    assert r['rashozhdeniya'] == [] and r['ok'] == 1


def test_заявки_из_базы_контроллера_все_или_боевые_и_формы_записи(tmp_path):
    fk = CH.fakty(NOW, ad2=str(tmp_path / 'нет'), azure=azure_baza(tmp_path, vse=3, boevye=1), zhurnal_dir=str(tmp_path / 'zz'))
    assert fk['zayavok_azure']['znach'] == {1} and fk['zayavok_azure_imit']['znach'] == {2}                    # боевые отдельно от имитаций (Astra, п.6)
    assert CH.sverit('Azure: 1 заявка', fk)['rashozhdeniya'] == [] and CH.sverit('Azure: 2 имитации', fk)['rashozhdeniya'] == []
    r = CH.sverit('Azure: 3 заявки', fk)
    assert len(r['rashozhdeniya']) == 1 and 'боевых заявок 1' in r['rashozhdeniya'][0] and 'всего с имитацией 3' in r['rashozhdeniya'][0]      # общее число боевыми не считается
    assert len(CH.sverit('Заявок Azure: 5', fk)['rashozhdeniya']) == 1
    r = CH.sverit('Подали 6 заявок на ремонт', fk)
    assert r['rashozhdeniya'] == [] and r['bez_istochnika'] == [] and r['ok'] == 0                           # без слова Azure число не трогаем


def test_источник_не_читается_не_расхождение_а_сверить_нечем(tmp_path):
    bad = tmp_path / 'испорчена.sqlite'
    bad.write_text('не база', encoding='utf-8')
    fk = CH.fakty(NOW, ad2=str(tmp_path / 'нет'), azure=str(bad), zhurnal_dir=str(tmp_path / 'zz'))
    r = CH.sverit('Azure: 6 заявок', fk)
    assert r['rashozhdeniya'] == [] and len(r['bez_istochnika']) == 1 and 'сверить нечем' in r['bez_istochnika'][0]


def test_работники_всего_по_машине_и_устаревший_цикл():
    fk = F(rabotnikov=10, **{'rabotnikov:common': 4, 'rabotnikov:algor': None})
    assert CH.sverit('Работников: 10', fk)['ok'] == 1
    r = CH.sverit('Работников: 8\n👷 common — 5', fk)
    assert len(r['rashozhdeniya']) == 2
    assert CH.sverit('👷 common — 4\n2 работника на common', fk)['rashozhdeniya'][0].startswith('❗ «2 работника на common»')
    r = CH.sverit('👷 algor — 3', fk)
    assert r['rashozhdeniya'] == [] and len(r['bez_istochnika']) == 1                                  # нет свежих данных — не обвиняем


def test_работники_из_ad2_через_ту_же_функцию_что_сводка(tmp_path, monkeypatch):
    fake = types.SimpleNamespace(tsikl=lambda c, now: ({}, True), rabotniki=lambda c, now: {'pakardev': 1, 'common': 4, 'algor': 0, 'router': 5})
    monkeypatch.setitem(sys.modules, 'svodka_shablon', fake)
    p = tmp_path / 'ad2.sqlite'
    c0 = sqlite3.connect(str(p))
    c0.execute('CREATE TABLE t(x)')
    c0.commit()
    c0.close()
    fk = CH.fakty(NOW, ad2=str(p), azure=str(tmp_path / 'нет'), zhurnal_dir=str(tmp_path / 'zz'))
    assert fk['rabotnikov']['znach'] == {10} and fk['rabotnikov:router']['znach'] == {5}
    fake.rabotniki = lambda c, now: {'pakardev': 1, 'common': None, 'algor': 0, 'router': 5}
    fk = CH.fakty(NOW, ad2=str(p), azure=str(tmp_path / 'нет'), zhurnal_dir=str(tmp_path / 'zz'))
    assert fk['rabotnikov']['znach'] is None and fk['rabotnikov:router']['znach'] == {5}               # общую сумму при дырах не выдумываем


def test_задач_в_работе_из_журнала(tmp_path):
    d = str(tmp_path / 'zz')
    dt = 'K'
    ZZ.vypolnit('nachat', dict(dt=dt, novyj=dt, id='n'), d, NOW)
    for i, z in enumerate(('Z1', 'Z2')):
        b = tmp_path / f'b{i}.md'
        b.write_text(f'[р] {z}', encoding='utf-8')
        ZZ.vypolnit('novaya', dict(Z=z, id=f'nv{i}', dt=dt, ver=0, tekst='проба задачи'), d, NOW)
        o = ZZ.vypolnit('naznacheno', dict(Z=z, id=f'nz{i}', dt=dt, ver=1, okno=f'common/рабочий {i + 1}', brief=str(b)), d, NOW)
        ZZ.vypolnit('prinyal', dict(Z=z, nz=o['nz'], poruchenie=o['poruchenie'], otpechatok=o['otpechatok'][:12], kto='р', id=f'p{i}'), d, NOW)
    fk = CH.fakty(NOW, ad2=str(tmp_path / 'нет'), azure=str(tmp_path / 'нет'), zhurnal_dir=d)
    assert fk['zadach_v_rabote']['znach'] == {2}
    assert CH.sverit('2 задачи в работе', fk)['ok'] == 1 and len(CH.sverit('5 задач в работе', fk)['rashozhdeniya']) == 1


def test_крюк_пометка_блок_и_журнал_проверок(tmp_path, monkeypatch):
    monkeypatch.setenv('CHISLA_ZHURNAL', str(tmp_path / 'ж.jsonl'))
    fk = F(zayavok_azure=0)
    hook = json.dumps(dict(tool_input=dict(chat_id='1', text='Azure: 6 заявок')))
    out, err = io.StringIO(), io.StringIO()
    assert CH.main(['--hook'], stdin=io.StringIO(hook), out=out, err=err, fk=fk) == 0                  # пометка: сообщение не блокируется
    j = json.loads(out.getvalue())['hookSpecificOutput']
    assert j['hookEventName'] == 'PreToolUse' and '«6 заявок»' in j['additionalContext'] and err.getvalue() == ''
    out, err = io.StringIO(), io.StringIO()
    assert CH.main(['--hook', '--blok'], stdin=io.StringIO(hook), out=out, err=err, fk=fk) == 2          # блок: код 2 и причина в stderr
    assert 'не отправлено' in err.getvalue() and out.getvalue() == ''
    out = io.StringIO()
    assert CH.main(['--hook', '--blok'], stdin=io.StringIO(json.dumps(dict(tool_input=dict(text='Azure: 0 заявок')))), out=out, err=io.StringIO(), fk=fk) == 0 and out.getvalue() == ''
    assert CH.main(['--hook'], stdin=io.StringIO('не json'), out=io.StringIO(), err=io.StringIO(), fk=fk) == 0     # битый вход крюк не роняет
    i = CH.itog()
    assert i['provereno'] == 4 and i['s_rashozhdeniem'] == 2


def test_итог_только_за_48_часов(tmp_path):
    p = tmp_path / 'ж.jsonl'
    stare = (NOW - timedelta(hours=60)).isoformat(timespec='seconds')
    svezho = (NOW - timedelta(hours=1)).isoformat(timespec='seconds')
    p.write_text('\n'.join(json.dumps(dict(ts=t, rezhim='pometka', ok=0, rashozhdeniya=r, bez_istochnika=0)) for t, r in ((stare, ['❗ x']), (svezho, []), (svezho, ['❗ y']))) + '\n', encoding='utf-8')
    assert CH.itog(put=str(p), now=NOW) == dict(provereno=2, s_rashozhdeniem=1, bez_istochnika=0, ne_razobrano=0, utverzhdenij=0, chisel_v_tekstah=0, ohvat_pct=None, chasov=48)


def test_устаревший_факт_не_сверяется_даже_если_значение_есть():
    fk = {'rabotnikov': dict(znach={5}, istochnik='тест', svezho=False)}
    r = CH.sverit('Работников: 9', fk)
    assert r['rashozhdeniya'] == [] and len(r['bez_istochnika']) == 1


def test_6_заявок_при_боевых_0_и_всего_6_с_имитацией_расхождение_правильный_ноль_проходит(tmp_path):
    """Промах 23.12: «6 заявок Azure», а боевых 0. Раньше проходило, если ВСЕГО (с имитацией) тоже 6."""
    fk = CH.fakty(NOW, ad2=str(tmp_path / 'нет'), azure=azure_baza(tmp_path, vse=6, boevye=0), zhurnal_dir=str(tmp_path / 'zz'))
    r = CH.sverit('Azure: 6 заявок', fk)
    assert len(r['rashozhdeniya']) == 1 and r['ok'] == 0
    r = CH.sverit('Azure: 0 заявок, 6 имитаций', fk)
    assert r['rashozhdeniya'] == [] and r['ok'] == 2                              # «0 заявок» верно; «6 имитаций» — в той же строке считается имитациями
    assert CH.sverit('Azure: 0 боевых заявок', fk)['rashozhdeniya'] == []


def test_источник_не_читается_пометка_пишет_не_сверено_а_блок_не_пропускает(tmp_path, monkeypatch):
    monkeypatch.setenv('CHISLA_ZHURNAL', str(tmp_path / 'ж.jsonl'))
    bad = tmp_path / 'испорчена.sqlite'
    bad.write_text('не база', encoding='utf-8')
    fk = CH.fakty(NOW, ad2=str(tmp_path / 'нет'), azure=str(bad), zhurnal_dir=str(tmp_path / 'zz'))
    hook = json.dumps(dict(tool_input=dict(chat_id='1', text='Azure: 6 заявок')))
    out, err = io.StringIO(), io.StringIO()
    assert CH.main(['--hook'], stdin=io.StringIO(hook), out=out, err=err, fk=fk) == 0
    assert '⚠ не сверено' in json.loads(out.getvalue())['hookSpecificOutput']['additionalContext']                   # пометка видна директору
    out, err = io.StringIO(), io.StringIO()
    assert CH.main(['--hook', '--blok'], stdin=io.StringIO(hook), out=out, err=err, fk=fk) == 2 and 'не отправлено' in err.getvalue()
    assert CH.main(['--hook', '--blok'], stdin=io.StringIO(json.dumps(dict(tool_input=dict(text='Просто привет')))), out=io.StringIO(), err=io.StringIO(), fk=fk) == 0     # без чисел — не мешаем


def test_крюк_незнакомое_поле_и_битый_json_не_разрешают_молча(tmp_path, monkeypatch):
    monkeypatch.setenv('CHISLA_ZHURNAL', str(tmp_path / 'ж.jsonl'))
    fk = F(zayavok_azure=0)
    for syroe in (json.dumps(dict(tool_input=dict(chat_id='1', soobschenie='Azure: 6 заявок'))), 'не json', json.dumps(dict(bez_tool_input=1))):
        out, err = io.StringIO(), io.StringIO()
        assert CH.main(['--hook', '--blok'], stdin=io.StringIO(syroe), out=out, err=err, fk=fk) == 2, syroe
        assert 'не прочитала вызов' in err.getvalue()
        out = io.StringIO()
        assert CH.main(['--hook'], stdin=io.StringIO(syroe), out=out, err=io.StringIO(), fk=fk) == 0
        assert 'не прочитала вызов' in json.loads(out.getvalue())['hookSpecificOutput']['additionalContext']
    for tool_input in (dict(chat_id='1', message='Azure: 0 заявок'), dict(chat_id='1', files=['/x.png']), dict(chat_id='1', caption='Azure: 0 заявок', files=['/x.png'])):
        assert CH.main(['--hook', '--blok'], stdin=io.StringIO(json.dumps(dict(tool_input=tool_input))), out=io.StringIO(), err=io.StringIO(), fk=fk) == 0, tool_input     # известные формы и ответ только с файлом


def test_итог_считает_не_разобранные_и_охват(tmp_path, monkeypatch):
    monkeypatch.setenv('CHISLA_ZHURNAL', str(tmp_path / 'ж.jsonl'))
    fk = F(zayavok_azure=0)
    CH.main(['--hook'], stdin=io.StringIO(json.dumps(dict(tool_input=dict(text='Azure: 0 заявок, 17 задач, 3 окна')))), out=io.StringIO(), err=io.StringIO(), fk=fk)
    CH.main(['--hook'], stdin=io.StringIO('не json'), out=io.StringIO(), err=io.StringIO(), fk=fk)
    i = CH.itog()
    assert i['provereno'] == 2 and i['ne_razobrano'] == 1 and i['utverzhdenij'] == 1 and i['chisel_v_tekstah'] == 3 and i['ohvat_pct'] == 33
