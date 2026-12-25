"""Z113, К6 (совет 25.12): внешний страж пульса сторожа Azure и его бота — тишина, пока всё хорошо; нет пульса дольше 10 мин — одно сообщение."""
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'storozh'))
import strazh_puls as S  # noqa: E402

T0 = 1_800_000_000.0


def _puls(tmp_path, vozrast_s, rezhim='chitat'):
    p = tmp_path / 'heartbeat'
    p.write_text(json.dumps(dict(ts=datetime.fromtimestamp(T0 - vozrast_s, timezone.utc).isoformat(), rezhim=rezhim)))
    return str(p)


def test_svezhij_puls_i_bot_zhivoj_tishina(tmp_path):
    sost, texty = S.reshit({}, T0, 60, True)
    assert texty == [] and sost == {'bad': {}, 'govorili': {}}


def test_net_pulsa_10_minut_odno_soobshchenie_povtor_raz_v_6_chasov_potom_zakryto(tmp_path):
    sost, t = S.reshit({}, T0, 11 * 60, True)                         # пульс уже старый при первом взгляде
    assert len(t) == 1 and 'не даёт пульс' in t[0] and '11 мин' in t[0]
    sost, t = S.reshit(sost, T0 + 300, 16 * 60, True)                 # через 5 минут — не повторяем
    assert t == []
    sost, t = S.reshit(sost, T0 + 6 * 3600 + 1, 6 * 3600, True)       # через 6 часов — повтор
    assert len(t) == 1
    sost, t = S.reshit(sost, T0 + 6 * 3600 + 400, 30, True)           # починилось — одно «снова даёт»
    assert len(t) == 1 and t[0].startswith('✅') and 'снова даёт пульс' in t[0]
    sost, t = S.reshit(sost, T0 + 6 * 3600 + 700, 30, True)
    assert t == [] and sost == {'bad': {}, 'govorili': {}}


def test_pulsa_net_vovse_i_ne_sluchilos_ranshe_10_minut(tmp_path):
    sost, t = S.reshit({}, T0, None, True)                            # файла нет: считаем с первого взгляда
    assert t == []
    sost, t = S.reshit(sost, T0 + 9 * 60, None, True)
    assert t == []
    sost, t = S.reshit(sost, T0 + 10 * 60, None, True)
    assert len(t) == 1 and 'не даёт пульс' in t[0]


def test_bot_ne_active_10_minut_tozhe_soobshchenie(tmp_path):
    sost, t = S.reshit({}, T0, 30, False)
    assert t == []
    sost, t = S.reshit(sost, T0 + 600, 30, False)
    assert len(t) == 1 and 'Бот @RemLab_Azure_bot не работает' in t[0]
    sost, t = S.reshit(sost, T0 + 900, 30, True)
    assert len(t) == 1 and 'снова работает' in t[0]


def test_chitat_puls_chitaet_vozrast_i_rezhim_a_musor_eto_net_pulsa(tmp_path):
    assert S.chitat_puls(_puls(tmp_path, 125), T0) == (125, 'chitat')
    assert S.chitat_puls(str(tmp_path / 'net'), T0) == (None, None)
    (tmp_path / 'plokho').write_text('не json')
    assert S.chitat_puls(str(tmp_path / 'plokho'), T0) == (None, None)


def test_main_proba_nichego_ne_otpravlyaet_i_ne_pishet_sostoyanie(tmp_path, capsys):
    sost = tmp_path / 'sost.json'
    rc = S.main(['--proba', '--sost', str(sost), '--puls', _puls(tmp_path, 3000)], sejchas=T0, bot_ok=True, otpr=lambda s: pytest_fail())
    assert rc == 0 and not sost.exists() and 'ПРОБА: владельцу написал бы: ❗' in capsys.readouterr().out


def pytest_fail():
    raise AssertionError('в пробе отправлять нельзя')


def test_main_ne_ushlo_povtor_v_sleduyushchij_raz(tmp_path):
    sost = tmp_path / 'sost.json'
    args = ['--sost', str(sost), '--puls', _puls(tmp_path, 3000)]
    S.main(args, sejchas=T0, bot_ok=True, otpr=lambda s: False)       # Telegram не принял
    assert json.load(open(sost))['govorili'] == {}
    poslano = []
    S.main(args, sejchas=T0 + 300, bot_ok=True, otpr=lambda s: poslano.append(s) or True)
    assert len(poslano) == 1 and json.load(open(sost))['govorili']['puls'] == T0 + 300


def test_token_ne_pechataetsya_i_chitaetsya_iz_env(tmp_path, capsys):
    e = tmp_path / '.env'
    e.write_text('FOO=1\nTELEGRAM_BOT_TOKEN="123:ABC"\n')
    assert S.token(str(e)) == '123:ABC' and S.token(str(tmp_path / 'net')) == ''
    S.main(['--proba', '--sost', str(tmp_path / 's.json'), '--puls', _puls(tmp_path, 3000)], sejchas=T0, bot_ok=True)
    assert '123:ABC' not in capsys.readouterr().out
