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
