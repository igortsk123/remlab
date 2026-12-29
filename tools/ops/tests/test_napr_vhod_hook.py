"""Z180-n13г: хук UserPromptSubmit napr-vhod-hook — слово владельца из темы группы (<channel … message_thread_id=…>) одной командой napr-vhod уходит ведущему;
General, личный чат, голос, вложения, код 3/17/сбой, несколько тегов, мусор на входе. Сам napr-vhod — подставной (пишет аргументы, возвращает заданный код)."""
import json
import os
import stat
import subprocess
import sys

import pytest

KOD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'napravleniya')
HOOK = os.path.join(KOD, 'napr-vhod-hook')
STUB = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ['STUB_LOG'], 'a').write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\\n')
print(os.environ.get('STUB_OUT', 'доставлено: 🚀 Выкладка №1'))
if os.environ.get('STUB_ERR'):
    print(os.environ['STUB_ERR'], file=sys.stderr)
sys.exit(int(os.environ.get('STUB_RC', '0')))
'''
CHAT = '-1005835219050'


def teg(thread='8', msg='501', tekst='покажи итоги', chat=CHAT, user='igor', **extra):
    at = f'source="telegram" chat_id="{chat}" message_id="{msg}" user="{user}" ts="2026-12-29T08:00:00Z"'
    if thread is not None:
        at += f' message_thread_id="{thread}"'
    for k, v in extra.items():
        at += f' {k}="{v}"'
    return f'<channel {at}>{tekst}</channel>'


@pytest.fixture()
def mir(tmp_path):
    stub = tmp_path / 'napr-vhod-stub'
    stub.write_text(STUB, encoding='utf-8')
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, NAPR_VHOD_PUT=str(stub), STUB_LOG=str(tmp_path / 'stub.log'), NAPR_VHOD_HOOK_LOG=str(tmp_path / 'hook.log'), HOME=str(tmp_path))
    for k in ('NAPR_ACK_WAIT', 'TELEGRAM_BOT_TOKEN', 'TELEGRAM_STATE_DIR', 'CLAUDE_CONFIG_DIR', 'NAPR_TG_API', 'NAPR_STT'):
        env.pop(k, None)
    return dict(env=env, tmp=tmp_path)


def zapustit(mir, prompt, syroj=None, **env):
    """prompt — текст промпта (оборачивается в JSON хука); syroj — отдать на стандартный ввод как есть (мусор)."""
    vhod = syroj if syroj is not None else json.dumps({'prompt': prompt}, ensure_ascii=False)
    return subprocess.run([sys.executable, '-I', HOOK], input=vhod, capture_output=True, text=True, env=dict(mir['env'], **env))


def vyzovy(mir):
    put = mir['tmp'] / 'stub.log'
    return [json.loads(ln) for ln in put.read_text(encoding='utf-8').splitlines()] if put.exists() else []


def test_tekst_iz_temy_uhodit_v_napr_vhod(mir):
    p = zapustit(mir, teg())
    assert p.returncode == 0, p.stderr
    (a,) = vyzovy(mir)
    assert a[a.index('--thread') + 1] == '8' and a[a.index('--msg') + 1] == '501' and a[a.index('--tekst') + 1] == 'покажи итоги'
    assert a[a.index('--ot') + 1] == 'igor' and a[a.index('--chat') + 1] == CHAT and '--queue' in a
    assert 'ПЕРЕДАНО ВЕДУЩЕМУ' in p.stdout and 'НЕ отвечай' in p.stdout


def test_general_i_lichnyj_chat_ne_trogaem(mir):
    p = zapustit(mir, teg(thread=None) + '\n' + teg(thread=None, chat='95903801'))
    assert p.returncode == 0 and p.stdout == '' and vyzovy(mir) == []


def test_kod_3_molchit_slovo_direktora(mir):
    p = zapustit(mir, teg(), STUB_RC='3')
    assert p.returncode == 0 and p.stdout == ''
    assert len(vyzovy(mir)) == 1


def test_kod_17_peredano_s_pometkoj(mir):
    p = zapustit(mir, teg(), STUB_RC='17')
    assert 'ПЕРЕДАНО ВЕДУЩЕМУ' in p.stdout and 'НЕ ПЕРЕДАНО' not in p.stdout and 'код 17' in p.stdout


def test_sboj_napr_vhod_govorit_ne_peredano(mir):
    p = zapustit(mir, teg(), STUB_RC='2')
    assert p.returncode == 0 and 'НЕ ПЕРЕДАНО' in p.stdout and 'код 2' in p.stdout


def test_net_programmy_napr_vhod_hook_ne_padaet(mir):
    p = zapustit(mir, teg(), NAPR_VHOD_PUT='/net/takogo/napr-vhod')
    assert p.returncode == 0 and 'НЕ ПЕРЕДАНО' in p.stdout


def test_foto_peredaetsya_sam_podpis_plagina_ne_tekst(mir):
    zapustit(mir, teg(tekst='(photo)', image_path='/tmp/inbox/f1.jpg'))
    (a,) = vyzovy(mir)
    assert a[a.index('--foto') + 1] == '/tmp/inbox/f1.jpg' and '--tekst' not in a


def test_foto_s_podpisyu_oba(mir):
    zapustit(mir, teg(tekst='вот диван', image_path='/tmp/inbox/f2.jpg'))
    (a,) = vyzovy(mir)
    assert a[a.index('--tekst') + 1] == 'вот диван' and a[a.index('--foto') + 1] == '/tmp/inbox/f2.jpg'


def test_golos_tolko_napominanie_ne_zvonit(mir):
    p = zapustit(mir, teg(tekst='(voice message)', attachment_kind='voice', attachment_file_id='AwACxyz'))
    assert vyzovy(mir) == [] and 'ГОЛОС' in p.stdout and 'AwACxyz' in p.stdout and '--golos' in p.stdout


def test_dokument_tolko_napominanie(mir):
    p = zapustit(mir, teg(tekst='(document: a.pdf)', attachment_kind='document', attachment_file_id='BQAC1', attachment_name='a.pdf'))
    assert vyzovy(mir) == [] and 'ВЛОЖЕНИЕ (document)' in p.stdout and 'BQAC1' in p.stdout


def test_dva_slova_v_odnom_prompte_dva_vyzova(mir):
    p = zapustit(mir, teg(thread='6', msg='601', tekst='раз') + '\n' + teg(thread='10', msg='602', tekst='два'))
    a = vyzovy(mir)
    assert [x[x.index('--thread') + 1] for x in a] == ['6', '10'] and p.stdout.count('ПЕРЕДАНО ВЕДУЩЕМУ') == 2


def test_pustoj_tekst_bez_foto_ne_zvonit(mir):
    zapustit(mir, teg(tekst='   '))
    assert vyzovy(mir) == []


def test_musor_na_vhode(mir):
    for vhod in ('не json', '{}', '{"prompt": null}', '{"prompt": "[обход директора день]"}', ''):
        p = zapustit(mir, None, syroj=vhod)
        assert p.returncode == 0 and p.stdout == ''
    assert vyzovy(mir) == []


def test_zhurnal_pishetsya_dazhe_kogda_slov_net(mir):
    zapustit(mir, 'просто текст без тегов')
    assert 'net-slov' in (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')
    zapustit(mir, teg())
    assert 'thread=8' in (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')


def test_ack_wait_po_umolchaniyu_15_s_ne_180(mir):
    mir['env']['STUB_LOG'] = str(mir['tmp'] / 'stub.log')
    stub2 = mir['tmp'] / 'napr-vhod-env'
    stub2.write_text('#!/usr/bin/env python3\nimport os\nopen(os.environ["STUB_LOG"], "a").write(os.environ.get("NAPR_ACK_WAIT", "нет") + "\\n")\n', encoding='utf-8')
    stub2.chmod(stub2.stat().st_mode | stat.S_IEXEC)
    zapustit(mir, teg(), NAPR_VHOD_PUT=str(stub2))
    assert (mir['tmp'] / 'stub.log').read_text(encoding='utf-8').strip() == '15'
    zapustit(mir, teg(), NAPR_VHOD_PUT=str(stub2), NAPR_ACK_WAIT='40')
    assert (mir['tmp'] / 'stub.log').read_text(encoding='utf-8').splitlines()[-1] == '40'


def test_general_ne_obryvaet_sleduyushchij_teg(mir):
    p = zapustit(mir, teg(thread=None, msg='700', tekst='общее') + '\n' + teg(thread='7', msg='701', tekst='в тему три'))
    (a,) = vyzovy(mir)
    assert a[a.index('--msg') + 1] == '701' and p.stdout.count('ПЕРЕДАНО ВЕДУЩЕМУ') == 1


# ---- голос: хук сам скачивает файл Bot API, распознаёт stt и передаёт ведущему текстом (Z180-n13г3, владелец 29.12 TG 245) ----
import http.server
import threading

TOKEN = 'SEKRET-9876:abcdefTOKEN'
STT = '''#!/usr/bin/env python3
import os, sys
open(os.environ['STT_LOG'], 'a').write(sys.argv[1] + '\\n')
sys.stdout.write(os.environ.get('STT_OUT', 'Покажи итоги по выкладке'))
sys.exit(int(os.environ.get('STT_RC', '0')))
'''


@pytest.fixture()
def tg(mir, tmp_path):
    """Подставной Telegram API на локальном порту + stt-заглушка + .env с токеном в папке состояния."""
    zaprosy = []
    rezhim = {'getfile': 200, 'file': 200}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            zaprosy.append(self.path)
            if self.path.startswith(f'/bot{TOKEN}/getFile'):
                kod, telo = rezhim['getfile'], json.dumps({'ok': True, 'result': {'file_path': 'voice/f1.oga'}}).encode()
            elif self.path == f'/file/bot{TOKEN}/voice/f1.oga':
                kod, telo = rezhim['file'], b'OggS-golos'
            else:
                kod, telo = 404, b'{}'
            self.send_response(kod)
            self.end_headers()
            self.wfile.write(telo)

    srv = http.server.HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    papka = tmp_path / 'sost'
    papka.mkdir()
    (papka / '.env').write_text(f'TELEGRAM_BOT_TOKEN={TOKEN}\n', encoding='utf-8')
    stt = tmp_path / 'stt-stub'
    stt.write_text(STT, encoding='utf-8')
    stt.chmod(stt.stat().st_mode | stat.S_IEXEC)
    mir['env'].update(NAPR_TG_API=f'http://127.0.0.1:{srv.server_port}', TELEGRAM_STATE_DIR=str(papka), NAPR_STT=str(stt), STT_LOG=str(tmp_path / 'stt.log'))
    yield dict(zaprosy=zaprosy, rezhim=rezhim)
    srv.shutdown()


def golos_teg(**kw):
    return teg(tekst='(voice message)', attachment_kind='voice', attachment_file_id='AwACxyz', msg='777', **kw)


def test_golos_skachan_raspoznan_i_ushel_tekstom(mir, tg):
    p = zapustit(mir, golos_teg())
    (a,) = vyzovy(mir)
    assert 'Покажи итоги по выкладке' in a[a.index('--tekst') + 1] and a[a.index('--tekst') + 1].startswith('🎤')
    assert a[a.index('--msg') + 1] == '777' and '--golos' not in a
    assert 'ПЕРЕДАНО ВЕДУЩЕМУ' in p.stdout and 'ГОЛОС из темы' not in p.stdout
    assert any(z.startswith(f'/bot{TOKEN}/getFile') and 'AwACxyz' in z for z in tg['zaprosy'])
    skachan = mir['tmp'] / '.local/state/remlab/golos-vhod/777.oga'
    assert skachan.read_bytes() == b'OggS-golos' and (mir['tmp'] / 'stt.log').read_text().strip() == str(skachan)
    assert 'golos=raspoznan' in (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')


def test_token_ne_popadaet_ni_v_vyvod_ni_v_zhurnal_ni_v_vyzov(mir, tg):
    tg['rezhim']['file'] = 500
    p = zapustit(mir, golos_teg())
    vse = p.stdout + p.stderr + (mir['tmp'] / 'hook.log').read_text(encoding='utf-8') + json.dumps(vyzovy(mir))
    assert TOKEN not in vse and 'SEKRET' not in vse


def test_ne_skachalos_ostaetsya_napominanie_i_prichina_v_zhurnale(mir, tg):
    tg['rezhim']['getfile'] = 400
    p = zapustit(mir, golos_teg())
    assert vyzovy(mir) == [] and 'ГОЛОС' in p.stdout and 'AwACxyz' in p.stdout
    assert 'golos-ne-vyshel' in (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')


def test_stt_pustoj_otvet_napominanie(mir, tg):
    p = zapustit(mir, golos_teg(), STT_OUT='')
    assert vyzovy(mir) == [] and 'ГОЛОС' in p.stdout


def test_stt_oshibka_napominanie(mir, tg):
    p = zapustit(mir, golos_teg(), STT_RC='3')
    assert vyzovy(mir) == [] and 'ГОЛОС' in p.stdout and 'stt код 3' in (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')


def test_net_tokena_napominanie_bez_padeniya(mir, tg):
    (mir['tmp'] / 'sost' / '.env').unlink()
    p = zapustit(mir, golos_teg())
    assert p.returncode == 0 and vyzovy(mir) == [] and 'ГОЛОС' in p.stdout and tg['zaprosy'] == []


def test_token_iz_okruzheniya_sessii(mir, tg):
    (mir['tmp'] / 'sost' / '.env').unlink()
    zapustit(mir, golos_teg(), TELEGRAM_BOT_TOKEN=TOKEN)
    assert len(vyzovy(mir)) == 1


def test_golos_s_podpisju_podpis_ne_teryaetsya(mir, tg):
    zapustit(mir, teg(tekst='срочно', attachment_kind='voice', attachment_file_id='AwACxyz', msg='778'))
    (a,) = vyzovy(mir)
    assert 'Покажи итоги' in a[a.index('--tekst') + 1] and 'срочно' in a[a.index('--tekst') + 1]


def test_dokument_ne_golos_ne_skachivaetsya(mir, tg):
    p = zapustit(mir, teg(tekst='(document: a.pdf)', attachment_kind='document', attachment_file_id='AwDoc', msg='779'))
    assert vyzovy(mir) == [] and tg['zaprosy'] == [] and 'ВЛОЖЕНИЕ' in p.stdout


def test_token_ne_utekaet_cherez_tekst_isklyucheniya(mir, tg):
    """InvalidURL в тексте несёт весь адрес вместе с токеном — он должен быть вырезан."""
    p = zapustit(mir, golos_teg(), NAPR_TG_API="http://127.0.0.1:9/a b")
    zhurnal = (mir["tmp"] / "hook.log").read_text(encoding="utf-8")
    assert "golos-ne-vyshel" in zhurnal and "InvalidURL" in zhurnal and "***" in zhurnal
    assert TOKEN not in zhurnal + p.stdout + p.stderr and "SEKRET" not in zhurnal


# ───────────── метка фото в журнале хука (Z180-n16б: первое живое фото должно быть видно) ─────────────
def zhurnal_hooka(mir):
    return (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')


def test_foto_metka_foto_1_v_zhurnale(mir):
    zapustit(mir, teg(tekst='(photo)', image_path='/tmp/inbox/f1.jpg', msg='901'))
    (ln,) = [x for x in zhurnal_hooka(mir).splitlines() if 'msg=901' in x]
    assert 'rc=0' in ln and ln.endswith('\tfoto=1')


def test_tekst_bez_foto_metki_foto_net(mir):
    zapustit(mir, teg(tekst='просто слова', msg='902'))
    assert 'rc=0' in zhurnal_hooka(mir) and 'foto=' not in zhurnal_hooka(mir)


def test_foto_ne_doshlo_metka_i_preduprezhdenie_direktoru(mir):
    p = zapustit(mir, teg(tekst='(photo)', image_path='/tmp/inbox/f2.jpg', msg='903'), STUB_ERR='⚠ вложение f2.jpg до тебя не дошло')
    ln = [x for x in zhurnal_hooka(mir).splitlines() if 'msg=903' in x][0]
    assert ln.endswith('\tfoto=ne-doshlo') and 'foto=1' not in ln
    assert 'ПЕРЕДАНО ВЕДУЩЕМУ' in p.stdout and 'ФОТО до ведущего НЕ ДОШЛО' in p.stdout


def test_foto_ne_doshlo_metka_ishchetsya_v_polnom_vyvode(mir):
    dlinno = 'строка вывода napr-vhod ' * 40                                              # >300 знаков ПОСЛЕ метки: в хвост «ПЕРЕДАНО» она не попадёт
    p = zapustit(mir, teg(tekst='(photo)', image_path='/tmp/inbox/f3.jpg', msg='904'), STUB_OUT='⚠ вложение f3.jpg до тебя не дошло. ' + dlinno)
    assert 'foto=ne-doshlo' in zhurnal_hooka(mir) and 'ФОТО до ведущего НЕ ДОШЛО' in p.stdout


def test_ne_doshlo_bez_foto_metki_net(mir):
    p = zapustit(mir, teg(tekst='слова', msg='905'), STUB_ERR='до тебя не дошло')            # текст без файла: фото-метки быть не должно
    assert 'foto=' not in zhurnal_hooka(mir) and 'ФОТО' not in p.stdout


def test_foto_v_ne_napravlenii_kod_3_metka_vse_ravno_stoit(mir):
    p = zapustit(mir, teg(tekst='(photo)', image_path='/tmp/inbox/f4.jpg', msg='906'), STUB_RC='3')
    assert p.stdout == '' and 'rc=3' in zhurnal_hooka(mir) and 'foto=1' in zhurnal_hooka(mir)
