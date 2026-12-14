"""Шаг-проба для `test_zashchita_progona.py`: пишет pid своего процесса; у номера на «1» снимает сам себя SIGKILL — как earlyoom."""
import os
import signal
import subprocess
import sys
import time

from tools.scout.konveyer import kontrakt as K


def run(tovar, kontekst):
    if tovar.nomer.endswith('1') and os.environ.get('PROBA_SNIMAT'):
        os.kill(os.getpid(), signal.SIGKILL)
    if tovar.nomer.endswith('1') and os.environ.get('PROBA_VISNET'):
        if os.environ.get('PROBA_VNUK'):                  # свой подпроцесс шага (как Blender) — тоже должен быть снят
            vnuk = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])
            with open(os.environ['PROBA_VNUK'], 'w', encoding='utf-8') as f:
                f.write(str(vnuk.pid))
        time.sleep(600)
    put = tovar.novyj_put('rgba')
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(f'{os.getpid()} {os.environ.get("TMPDIR", "")}')
    return K.Rezultat('proshla', vyhod={'rgba': put})
