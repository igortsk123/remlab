"""Z113, шаг 0 совета (25.12): запись «снять права» и счётчик срабатываний, увиденные в режиме чтения или пробы, НЕ действуют в боевом режиме.
Раньше при переключении в boevoj сторож по старой записи снимал Contributor у контроллера (remlab_guard.py: rol_snyata и счётчик общие на все режимы)."""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
import test_azure_storozh as TS  # noqa: E402
from test_azure_storozh import G, T0, g, vm, zak  # noqa: E402,F401  (фикстура g — из стенда)


def _tri_srabatyvaniya(g, rezhim, now):
    a = vm('a', nach=T0 - timedelta(hours=7))                                         # старше 6 ч
    b = vm('b', sku='Standard_NC48ads_A100_v4', nach=T0 + timedelta(minutes=1))       # вторая A100
    c = vm('c', sku='Standard_NV36ads_A10_v5', teg_job='chuzhoj', nach=T0 - timedelta(minutes=30))
    resursy = [a, b, c]
    return G.tik(g.c, now, dict(azure_ok=True, resursy=resursy), TS.CENY, TS.POROGI, zak(T0, 'z113-a', 'z113-b'), g.puls, g.zh, rezhim)


def test_chtenie_tri_srabatyvaniya_pishet_zapis_no_boevoj_eyo_ne_vidit(g):
    r = _tri_srabatyvaniya(g, 'chitat', T0 + timedelta(minutes=2))
    assert r['schetchik'] >= 3 and r['rol_snyata']                                    # в чтении «сняла бы» видно, как и раньше
    assert G.sost(g.c, 'rol_snyata') is None and G.sost(g.c, 'rol_snyata_ch')         # но под отдельным ключом: боевой его не читает
    r2 = G.tik(g.c, T0 + timedelta(minutes=5), dict(azure_ok=True, resursy=[]), TS.CENY, TS.POROGI, zak(T0), g.puls, g.zh, 'boevoj')
    assert r2['schetchik'] == 0 and not r2['rol_snyata'] and not r2['rol']            # переключение в боевой — чистое: ни счётчика, ни роли
    assert not any('снять Contributor' in s for s in r2['stroki'])


def test_proba_tozhe_ne_perehodit_v_boevoj(g):
    _tri_srabatyvaniya(g, 'proba', T0 + timedelta(minutes=2))
    r2 = G.tik(g.c, T0 + timedelta(minutes=5), dict(azure_ok=True, resursy=[]), TS.CENY, TS.POROGI, zak(T0), g.puls, g.zh, 'boevoj')
    assert r2['schetchik'] == 0 and not r2['rol']


def test_boevoj_srabatyvaniya_po_prezhnemu_snimayut_rol(g):
    r = _tri_srabatyvaniya(g, 'boevoj', T0 + timedelta(minutes=2))
    assert r['schetchik'] >= 3 and r['rol_snyata'] and G.sost(g.c, 'rol_snyata')       # в боевом защита работает как раньше


def test_vernut_rol_chistit_i_zapis_chteniya(g, tmp_path):
    _tri_srabatyvaniya(g, 'chitat', T0 + timedelta(minutes=2))
    assert G.sost(g.c, 'rol_snyata_ch')
    (tmp_path / 'p.json').write_text(__import__('json').dumps(TS.POROGI))
    assert G.main(['--baza', str(tmp_path / 'g.sqlite'), '--porogi', str(tmp_path / 'p.json'), '--puls', g.puls, '--zhurnal', g.zh,
                   '--sejchas', (T0 + timedelta(minutes=6)).isoformat(), 'vernut-rol']) == 0
    assert G.sost(g.c, 'rol_snyata_ch') is None
