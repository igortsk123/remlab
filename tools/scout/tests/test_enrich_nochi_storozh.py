#!/usr/bin/env python3
"""Z511: сторож ночного обогащения (enrich_nochi_storozh.py) — три случая лога (норма / ноль обогащено / шаг не запускался),
выключенный рубильник, код возврата CLI. Без базы, сети и платного; alert.sh не вызывается (без --alert)."""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_enrich_nochi_storozh')
import enrich_nochi_storozh as S  # noqa: E402

ENR = 'STEPTIME name=enrich start=a end=b sec=%d rc=0 res=ok cpu=8.0'


def _log(*mid, end=True, stop=False):
    out = ['=== 2026-12-30 10:40:01 старт ===', 'STEPTIME name=load3 start=a end=b sec=32 rc=0 res=warn cpu=1.0']
    if stop:
        out += ['WARN:shrink: магазин пропущен', 'загрузка упала — дальше по цепочке не идём']
    out += list(mid)
    return out + (['=== 2026-12-30 18:00:00 готово (фиды ok=9) ==='] if end else [])


def test_norma():
    assert S.analiz(_log('обогащено 172/172 за 141 с; среднее качество 0.79', ENR % 141)) is None


def test_nol_obogasheno():
    a = S.analiz(_log('обогащено 0/177 за 257 с; среднее качество 0.00', ENR % 257))
    assert a[0] == 'malo' and '0 из 177' in a[1] and 'res=ok' in a[1]


def test_shag_ne_zapuskalsya():
    a = S.analiz(_log(stop=True))
    assert a[0] == 'ne_shel' and 'после «load3»' in a[1] and 'магазин пропущен' in a[1] and '1 шагов' in a[1]


ENR0 = 'STEPTIME name=enrich start=a end=b sec=%d rc=%d res=%s cpu=1.0'
CAP = 'OpenAI дневной лимит $5.00: потрачено $4.90, партия enrich sync (176 запр., gpt-5-mini) ≈ $0.55 — ОТПРАВКА ОТМЕНЕНА'


def test_avariya_ochered_est_obogasheno_nol():
    """Очередь была (к обогащению: 176), порция ушла, ответов 0 → тревога «malo» с числами, шаг res=ok (как 19.12)."""
    a = S.analiz(_log('к обогащению: 176', 'обогащено 0/176 за 90 с; среднее качество 0.00', ENR % 90))
    assert a[0] == 'malo' and '0 из 176' in a[1]


def test_ostatok_nol_molchit():
    """Штатная пустая ночь после добивки: «к обогащению: 0» — строки «обогащено» нет, шаг ok → тишина; «обогащено 0/0» тоже."""
    assert S.analiz(_log('пропускаю 29003 — уже обогащены этой версией', 'к обогащению: 0', ENR0 % (3, 0, 'ok'))) is None
    assert S.analiz(_log('к обогащению: 0', ENR0 % (3, 0, 'ok'))) is None
    assert S.analiz(_log('обогащено 0/0 за 0 с', ENR % 0)) is None                # раньше X=0 давал ложную тревогу


def test_potolok_dnya_svoya_prichina():
    """Лимит дня исчерпан: порцию не отправили (строка «ОТПРАВКА ОТМЕНЕНА» по enrich) — тревога с причиной «потолок дня», не «malo» и не «ne_shel»."""
    a = S.analiz(_log('к обогащению: 176', CAP, ENR0 % (2, 0, 'ok')))
    assert a[0] == 'potolok' and 'потолок дня' in a[1] and 'дневной лимит $5.00' in a[1] and 'в очереди было 176' in a[1]
    other = S.analiz(_log('к обогащению: 176', 'платный шаг «enrich» (176 запр., gpt-5-mini): повтор того же ключа — уже слали — ОТПРАВКА ОТМЕНЕНА', ENR0 % (2, 0, 'ok')))
    assert other[0] == 'otmena' and 'повтор' in other[1]                          # другая причина отмены — не «потолок»
    judge = 'платный шаг «judge» (10 запр., gpt-5-mini): потолок — ОТПРАВКА ОТМЕНЕНА'
    assert S.analiz(_log('к обогащению: 0', judge, ENR0 % (2, 0, 'ok'))) is None   # отмена чужого шага не наша


def test_openai_off_i_upal():
    a = S.analiz(_log('openai.off: платный шаг «enrich» пропущен'))
    assert a[0] == 'vykl' and 'openai.off' in a[1]
    b = S.analiz(_log('к обогащению: 176', 'enrich FAIL (rc=1)', ENR0 % (5, 1, 'FAIL')))
    assert b[0] == 'upal' and 'rc=1' in b[1] and 'в очереди было 176' in b[1]


def test_porog_doli_i_idushchij_progon():
    assert S.analiz(_log('обогащено 80/177 за 9 с', ENR % 9))[0] == 'malo'        # 45 % < 50 %
    assert S.analiz(_log('обогащено 100/177 за 9 с', ENR % 9)) is None            # 56 %
    assert S.analiz(_log(end=False, stop=True)) is None                           # прогон ещё идёт
    assert S.analiz(['мусор']) is None


def test_rubilnik_vykl_i_cli():
    cfg = json.load(open(os.path.join(os.path.dirname(HERE), 'rules', 'enrich-nochi-storozh.json'), encoding='utf-8'))
    assert cfg['enabled'] is False                                                # в ветке — ВЫКЛ
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'refresh.log')
        open(p, 'w', encoding='utf-8').write('\n'.join(_log('обогащено 0/177 за 257 с', ENR % 257)) + '\n')
        run = lambda env: subprocess.run([sys.executable, '-B', os.path.join(os.path.dirname(HERE), 'enrich_nochi_storozh.py'), '--log', p],  # noqa: E731
                                         capture_output=True, text=True, env={**os.environ, **env})
        off = run({'ENRICH_NOCHI_STOROZH': '0'})
        assert off.returncode == 0 and off.stdout == ''                           # выключен — молчит
        on = run({'ENRICH_NOCHI_STOROZH': '1'})
        assert on.returncode == 1 and '0 из 177' in on.stdout                     # включён env — тревога с числами
        open(p, 'w', encoding='utf-8').write('\n'.join(_log('обогащено 172/172 за 1 с', ENR % 1)) + '\n')
        assert run({'ENRICH_NOCHI_STOROZH': '1'}).returncode == 0                 # норма — тишина
        assert run({'ENRICH_NOCHI_STOROZH': '1', 'PATH': os.environ['PATH']}).returncode == 0


REFRESH = os.path.join(os.path.dirname(HERE), 'refresh_daily.sh')
SCRIPT = os.path.join(os.path.dirname(HERE), 'enrich_nochi_storozh.py')
CALL = 'python3 -B enrich_nochi_storozh.py --log "$LOG" --alert >> "$LOG" 2>&1 || true'


def _finish_body():
    src = open(REFRESH, encoding='utf-8').read()
    i = src.index('\nfinish() {')
    return src[i:src.index('\n}\n', i)]


def test_vyzov_v_refresh_daily():
    """Z4677: страж вызывается ровно один раз — из finish(), ПОСЛЕ строки «готово» (иначе прогон «не завершён» и страж молчит) и дайджеста,
    до rm; на журнал этого прогона, с --alert, сбой не роняет прогон (|| true)."""
    src = open(REFRESH, encoding='utf-8').read()
    assert src.count('enrich_nochi_storozh.py') == 1                               # нигде больше
    body = _finish_body()
    assert body.count(CALL) == 1
    assert body.index("готово (фиды ok=") < body.index('bash alert.sh "$digest_text"') < body.index(CALL) < body.index('rm -f "$STEP_TMP"')


def test_po_umolchaniyu_molchit_i_nichego_ne_pishet():
    """Рубильник в ветке ВЫКЛ, env не задан: даже на журнале «обогащено 0/177» и с --alert — тишина, код 0."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'refresh.log')
        open(p, 'w', encoding='utf-8').write('\n'.join(_log('обогащено 0/177 за 257 с', ENR % 257)) + '\n')
        env = {k: v for k, v in os.environ.items() if k != 'ENRICH_NOCHI_STOROZH'}
        r = subprocess.run([sys.executable, '-B', SCRIPT, '--log', p, '--alert'], capture_output=True, text=True, env=env)
        assert r.returncode == 0 and r.stdout == '' and r.stderr == ''


def test_alert_raz_v_sutki_direktoru():
    """Включённый сторож с --alert шлёт в DIR (ALERT_TO=director) один раз за «день» журнала; повтор в тот же день не шлёт; другой день — шлёт.
    Копия скрипта + свой alert.sh в одноразовой папке — настоящий alert.sh и Telegram не трогаются."""
    import shutil
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'rules'))
        shutil.copy(SCRIPT, d)
        open(os.path.join(d, 'rules', 'enrich-nochi-storozh.json'), 'w', encoding='utf-8').write('{"enabled": true, "porog_doli": 0.5}')
        out = os.path.join(d, 'sent.txt')
        open(os.path.join(d, 'alert.sh'), 'w', encoding='utf-8').write('printf "%s|%s\\n" "$ALERT_TO" "$1" >> ' + out + '\n')
        p = os.path.join(d, 'refresh.log')
        env = {k: v for k, v in os.environ.items() if k != 'ENRICH_NOCHI_STOROZH'}

        def go(day):
            lines = _log('обогащено 0/177 за 257 с', ENR % 257)
            lines[0] = lines[0].replace('2026-12-30', day)
            open(p, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
            return subprocess.run([sys.executable, '-B', os.path.join(d, 'enrich_nochi_storozh.py'), '--log', p, '--alert'],
                                  capture_output=True, text=True, env=env)
        r1 = go('2026-12-30')
        assert r1.returncode == 1 and '0 из 177' in r1.stdout
        sent = open(out, encoding='utf-8').read().splitlines()
        assert len(sent) == 1 and sent[0].startswith('director|remlab: ') and '0 из 177' in sent[0]
        go('2026-12-30')
        assert len(open(out, encoding='utf-8').read().splitlines()) == 1           # в тот же день — не повторяет
        go('2026-12-31')
        assert len(open(out, encoding='utf-8').read().splitlines()) == 2           # новый день — шлёт


def test_selftest():
    assert S.selftest() == 0


if __name__ == '__main__':
    fails = 0
    for n, f in sorted(globals().items()):
        if n.startswith('test_') and callable(f):
            try:
                f()
                print('ok  ', n)
            except AssertionError as e:
                fails += 1
                print('FAIL', n, e)
    sys.exit(1 if fails else 0)
