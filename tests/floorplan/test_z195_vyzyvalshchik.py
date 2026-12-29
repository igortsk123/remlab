"""Z195-Э1 (план vyzyvalshchik-01, владелец TG 540): вызывальщик чтения — сроки online/queue на искусственном времени.

Сети нет, платных вызовов нет: шлюз Vercel и опрос учёток — поддельные, время — параметром `now` или возрастом задания (`TRIAL_JOB_CREATED = сейчас − возраст`).
Таблица проверок: online без учёток → API на 2-й минуте; queue без учёток до 23 ч → платного нет, с 23-го часа — одна попытка на фазу; 24 ч — API нет (возврат делает сервер);
потолок «≤2 перехода» действует и на переход на старте фазы; 429 шлюза — не лимит подписки; сроки здесь и на сервере (lib/trial/config.ts) — одни и те же числа."""
import io
import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
FP = ROOT / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
import api_opus as A  # noqa: E402
import opus_agent as AG  # noqa: E402
import try_etazhi as te  # noqa: E402
import uchetki as U  # noqa: E402
import vyzyvalshchik as V  # noqa: E402

M, H = 60, 3600
NET = U.OTVET_NET_ZAPASA + ' (pakardev — 5 ч 100 %)'


def job(speed, age, now=10_000_000.0):
    return {'partner_speed': speed, 'created_at': now - age}


def r(speed, age, net=True, **kw):
    return V.reshit(job(speed, age), net, 10_000_000.0, **kw)


# ── чистое решение ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('speed', ['online', None, 'human', ''])
def test_online_i_chelovek_zhdut_podpisku_1_plus_1_minuta_potom_api(speed):
    assert r(speed, 0)['put'] == 'zhdat' and r(speed, 0)['zhdat_s'] == 60
    assert (r(speed, 59)['put'], r(speed, 59)['zhdat_s']) == ('zhdat', 60)
    assert (r(speed, 60)['put'], r(speed, 60)['zhdat_s']) == ('zhdat', 60)       # вторая минута
    assert (r(speed, 119)['put'], r(speed, 119)['zhdat_s']) == ('zhdat', 1)      # проверка ровно на границе, не позже
    assert r(speed, 120)['put'] == 'api' and r(speed, 3000)['put'] == 'api'


def test_uchetka_est_podpiska_v_lyuboj_srok():
    for speed, age in (('online', 0), ('online', 500), ('queue', 5 * H), ('queue', 23 * H + 5), ('queue', 23 * H + 3000)):
        assert r(speed, age, net=False)['put'] == 'podpiska'


def test_queue_do_23_chasa_tolko_podpiska_potom_odna_popytka():
    for age in (0, 5 * M, 10 * H, 22 * H + 59 * M):
        x = r('queue', age)
        assert x['put'] == 'zhdat' and 1 <= x['zhdat_s'] <= 1800, age
    assert r('queue', 22 * H + 59 * M + 50)['zhdat_s'] == 10                        # не перешагнуть границу 23 ч
    assert r('queue', 23 * H)['put'] == 'api'
    assert r('queue', 23 * H + 30 * M)['put'] == 'api'
    # на эту фазу попытка уже была → дальше только подписка; граница теперь одна — 24 ч
    again = r('queue', 23 * H + 30 * M, faza='komnaty', fazy=('komnaty',), perehodov=1)
    assert again['put'] == 'zhdat' and again['zhdat_s'] == 1800
    assert r('queue', 23 * H + 50 * M, faza='komnaty', fazy=('komnaty',), perehodov=1)['zhdat_s'] == 10 * M
    assert r('queue', 23 * H + 30 * M, faza='build', fazy=('komnaty',), perehodov=1)['put'] == 'api'   # другая фаза — своя попытка


def test_queue_24_chasa_api_net_otkaz_po_sroku():
    x = r('queue', 24 * H)
    assert (x['put'], x['kod']) == ('otkaz', 'srok')
    assert r('queue', 24 * H, net=False)['kod'] == 'srok'                            # срок задания — раньше, чем «есть учётка»: сервер всё равно вернёт резерв
    assert r('online', 24 * H)['put'] == 'api'                                       # у online срока 24 ч в вызывальщике нет (его закрывают потолок ожидания и уборка)


def test_potolok_dvuh_perehodov_na_vse_perehody():
    assert V.rules()['perehodov_na_zadanie'] == 2 == json.loads((FP / 'rules' / 'api-opus.json').read_text(encoding='utf-8'))['perehodov_na_zadanie']
    assert r('online', 500, perehodov=1)['put'] == 'api'
    x = r('online', 500, perehodov=2)
    assert (x['put'], x['kod']) == ('otkaz', 'potolok')
    x = r('queue', 23 * H + 10 * M, perehodov=2, faza='build', fazy=('komnaty',))
    assert (x['put'], x['kod']) == ('otkaz', 'potolok')
    assert r('online', 0, perehodov=2)['put'] == 'zhdat'                             # рано: сперва ждём подписку, потолок — когда дошло бы до платного


def test_dom_ne_otvechaet_online_srazu_api_queue_po_svoemu_pravilu():
    assert r('online', 5, dom_molchit=True)['put'] == 'api'
    assert r('human', 5, dom_molchit=True)['put'] == 'api'
    assert r('queue', 5 * H, dom_molchit=True)['put'] == 'zhdat'                     # queue до 23 ч платного нет и без дома
    assert r('queue', 23 * H + 1, dom_molchit=True)['put'] == 'api'
    assert r('online', 5, dom_molchit=True, perehodov=2)['kod'] == 'potolok'          # «сразу» — всё равно по потолку


def test_net_vozrasta_schitaetsya_nulevym():
    assert V.reshit({'partner_speed': 'online'}, True, 5.0)['put'] == 'zhdat'


# ── окружение чтения из ответа claim ───────────────────────────────────────────────────────────────────────

def test_okruzhenie_iz_otveta_claim_bez_sdviga_chasov():
    assert V.okruzhenie(None) == {} and V.okruzhenie({}) == {} and V.okruzhenie({'speed': ''}) == {}      # API выключен — блока нет — чтение по-старому
    e = V.okruzhenie({'speed': 'queue', 'ageSec': 90, 'startedAgoSec': 30}, now=1000.0)
    assert e == {'TRIAL_JOB_SPEED': 'queue', 'TRIAL_JOB_CREATED': '910.0', 'TRIAL_JOB_STARTED': '970.0'}
    assert V.zadanie_iz_okruzheniya(e) == {'partner_speed': 'queue', 'created_at': 910.0, 'started_at': 970.0}
    assert V.zadanie_iz_okruzheniya({}) is None
    assert V.okruzhenie({'speed': 'human', 'ageSec': 5, 'startedAgoSec': None}, now=100.0) == {'TRIAL_JOB_SPEED': 'human', 'TRIAL_JOB_CREATED': '95.0'}


def test_sroki_zdes_i_na_servere_odni_i_te_zhe_chisla():
    cfg = V.rules()
    ts = (ROOT / 'lib' / 'trial' / 'config.ts').read_text(encoding='utf-8')
    assert int(re.search(r'TRIAL_ONLINE_API_AFTER_SEC = (\d+);', ts).group(1)) == cfg['online_do_api_s']
    assert eval(re.search(r'TRIAL_QUEUE_API_FROM_SEC = ([\d *]+);', ts).group(1)) == cfg['queue_api_s']       # noqa: S307 — «23 * 3600» из нашего же файла
    wait_min = eval(re.search(r'TRIAL_WAIT_CAP_QUEUE_MIN = ([\d *]+);', ts).group(1))                          # noqa: S307
    assert wait_min * 60 == cfg['queue_otkaz_s']


def test_povtor_s_ne_pereshagivaet_granicy(tmp_path):
    base = {'TRIAL_API_DIR': str(tmp_path / 'traty')}
    assert V.povtor_s(base) == 1800                                                  # режима нет — как было
    now = float(int(time.time()))
    on = dict(base, TRIAL_JOB_SPEED='online', TRIAL_JOB_CREATED='%.1f' % (now - 30))
    assert V.povtor_s(on, now) == 60
    assert V.povtor_s(dict(on, TRIAL_JOB_CREATED='%.1f' % (now - 100)), now) == 20
    q = dict(base, TRIAL_JOB_SPEED='queue', TRIAL_JOB_CREATED='%.1f' % (now - (22 * H + 59 * M + 30)))
    assert V.povtor_s(q, now) == 30


# ── через `otmetit_zadanie` и настоящий `uchetki.main_claude`: платных вызовов нет, шлюз — счётчик ──────────

@pytest.fixture
def stend(monkeypatch, tmp_path):
    monkeypatch.setenv('UCHETKI_LOG', str(tmp_path / 'uchetki.jsonl'))
    monkeypatch.setattr(A, 'net_uchetok', lambda: NET)                                # учёток нет
    monkeypatch.setattr(A, 'soobshchit_perehod', lambda why, env=None: 'ok')
    got = []
    monkeypatch.setattr(A, 'vyzov', lambda a, d, *x, **k: got.append(k.get('perehod')) or (0, 'API-OTVET\n', ''))
    net = json.dumps({'type': 'result', 'is_error': True, 'result': NET}) + '\n'
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (1, net, 'x'))
    s = SimpleNamespace(got=got, tmp=tmp_path)

    def faza(speed, age, nomer='J195', fazanazv='komnaty', **extra):
        env = {'TRIAL_API_DIR': str(tmp_path / 'traty'), 'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put'), 'TRIAL_OPUS_ZADANIE': nomer,
               'TRIAL_JOB_SPEED': speed, 'TRIAL_JOB_CREATED': '%.1f' % (time.time() - age), **extra}
        put = A.otmetit_zadanie(env, nomer, fazanazv)
        for k, v in env.items():                                                      # дочерний процесс наследует окружение; здесь — наш процесс (monkeypatch вернёт)
            monkeypatch.setenv(k, v)
        for k in ('TRIAL_OPUS_ZHDAT', 'TRIAL_OPUS_OTKAZ', 'TRIAL_OPUS_AVTO'):
            if k not in env:
                monkeypatch.delenv(k, raising=False)
        return put, env

    def chitat(argv_extra=()):
        a = AG.build_cmd('/x/claude', 'medium')[1:]
        monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO((json.dumps(AG.build_message_text('лист'), ensure_ascii=False) + '\n').encode())))
        return U.main_claude(a)
    s.faza, s.chitat = faza, chitat
    return s


def test_online_bez_uchetok_api_na_vtoroj_minute(stend, capsys):
    put, env = stend.faza('online', 30)
    assert put == 'podpiska' and env['TRIAL_OPUS_ZHDAT'] == '60'                     # 1-я минута: ждём, платного нет
    assert stend.chitat() == 1 and stend.got == []                                   # вызов по подписке вернул «нет запаса»; шлюз не зван
    put, env = stend.faza('online', 90)
    assert put == 'podpiska' and int(env['TRIAL_OPUS_ZHDAT']) in (29, 30, 31)                     # 2-я минута: ещё ждём, повтор — ровно к границе
    assert stend.chitat() == 1 and stend.got == []
    put, env = stend.faza('online', 121)
    assert put == 'api' and env['TRIAL_OPUS_AVTO'] == '1' and 'TRIAL_OPUS_ZHDAT' not in env
    assert A.perehodov_zadaniya('J195', env) == 1                                    # переход на старте фазы теперь в счёте потолка
    capsys.readouterr()


def test_queue_bez_uchetok_do_23_chasov_platnogo_net_na_23m_odna_popytka(stend):
    for age in (60, 10 * H, 22 * H + 59 * M):
        put, env = stend.faza('queue', age)
        assert put == 'podpiska' and int(env['TRIAL_OPUS_ZHDAT']) >= 1, age
        assert stend.chitat() == 1
    assert stend.got == [] and A.perehodov_zadaniya('J195', {'TRIAL_API_DIR': str(stend.tmp / 'traty')}) == 0
    put, env = stend.faza('queue', 23 * H + 5 * M)
    assert put == 'api' and A.perehodov_zadaniya('J195', env) == 1
    put, env = stend.faza('queue', 23 * H + 20 * M)                                  # вторая попытка на ту же фазу — нельзя
    assert put == 'podpiska' and 'TRIAL_OPUS_AVTO' not in env
    assert stend.chitat() == 1 and stend.got == []
    put, env = stend.faza('queue', 23 * H + 40 * M, fazanazv='build')                # другая фаза — своя попытка, это второй переход из двух
    assert put == 'api' and A.perehodov_zadaniya('J195', env) == 2
    put, env = stend.faza('queue', 23 * H + 50 * M, fazanazv='build')
    assert put == 'podpiska'
    put, env = stend.faza('queue', 24 * H + 1)                                       # 24 ч: API нет вовсе (сервер вернёт резерв)
    assert put == 'podpiska' and A.mozhno_bez_uchetok(AG.build_cmd('/x/claude', 'medium')[1:], env) is False


def test_potolok_dvuh_perehodov_na_starte_fazy_chestnyj_otkaz_bez_platnogo(stend, capsys):
    stend.faza('online', 500, fazanazv='komnaty')
    stend.faza('online', 500, fazanazv='build')
    put, env = stend.faza('online', 500, fazanazv='reserve')                           # третий переход — потолок
    assert put == 'api' and env['TRIAL_OPUS_AVTO'] == '1' and 'потолок' in env['TRIAL_OPUS_OTKAZ']
    assert A.perehodov_zadaniya('J195', env) == 2                                    # третий в счёт не пошёл
    stend.got.clear()
    a = AG.build_cmd('/x/claude', 'medium')[1:]
    sys_stdin = SimpleNamespace(buffer=io.BytesIO((json.dumps(AG.build_message_text('лист'), ensure_ascii=False) + '\n').encode()))
    import pytest as _p
    with _p.MonkeyPatch.context() as mp:
        mp.setattr(sys, 'stdin', sys_stdin)
        assert A.main_claude(a) == 1                                                   # путь API: отказ с причиной
    assert stend.got == [] and 'потолок' in capsys.readouterr().out


def test_vyzovy_vnutri_faza_odin_perehod_ne_po_vyzovu(stend):
    put, env = stend.faza('online', 500)
    assert put == 'api'
    for _ in range(3):                                                               # много чтений в одной фазе по API — переход один
        a = AG.build_cmd('/x/claude', 'medium')[1:]
        import pytest as _p
        with _p.MonkeyPatch.context() as mp:
            mp.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO((json.dumps(AG.build_message_text('лист'), ensure_ascii=False) + '\n').encode())))
            assert A.main_claude(a) == 0
    assert len(stend.got) == 3 and A.perehodov_zadaniya('J195', env) == 1


def test_bez_rezhima_zadaniya_kak_bylo_srazu_api(stend, monkeypatch):
    env = {'TRIAL_API_DIR': str(stend.tmp / 'traty'), 'TRIAL_OPUS_PUT_FILE': str(stend.tmp / 'put'), 'TRIAL_OPUS_ZADANIE': 'J-old'}
    assert A.otmetit_zadanie(env, 'J-old') == 'api' and env['TRIAL_OPUS_AVTO'] == '1'
    monkeypatch.setenv('TRIAL_OPUS_ZADANIE', 'J-old')
    monkeypatch.delenv('TRIAL_JOB_SPEED', raising=False)
    assert A.mozhno_bez_uchetok(AG.build_cmd('/x/claude', 'medium')[1:]) is True


def test_429_shlyuza_ne_limit_podpiski():
    assert te.SHLYUZ_RX.search('API Vercel: rate limit, HTTP 429')
    assert not te.SHLYUZ_RX.search('лимит подписки: 5-hour limit reached')
    assert not te.SHLYUZ_RX.search(U.OTVET_NET_ZAPASA + ' (x)')
    assert te.prichina_ozhidaniya('API Vercel: rate limit, HTTP 429') == 'api_limit'      # Z195-Э2: причина названа кодом шлюза, не подпиской (collect ждёт 300 с)
