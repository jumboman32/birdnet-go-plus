"""Supervise the Windows GPU worker and restore CPU inference after repeated failures."""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from ruamel.yaml import YAML
import zmq

HEALTH_INTERVAL_SECONDS = 10
HEALTH_TIMEOUT_MS = 3000
MAX_FAILURES = 3
STARTUP_WAIT_SECONDS = 20
FALLBACK_INPUT_DTYPE = 'float'


def health(endpoint):
    context = zmq.Context()
    socket = context.socket(zmq.REQ)
    socket.setsockopt(zmq.RCVTIMEO, HEALTH_TIMEOUT_MS)
    socket.setsockopt(zmq.SNDTIMEO, HEALTH_TIMEOUT_MS)
    socket.setsockopt(zmq.LINGER, 0)
    socket.connect(endpoint)
    try:
        socket.send_json({'health': True})
        response = socket.recv_json()
        return response.get('healthy') and response.get('provider') == 'DmlExecutionProvider'
    except (zmq.ZMQError, ValueError):
        return False
    finally:
        socket.close()
        context.term()


def restore_cpu(state):
    """Change only this bridge's detector section; preserve later camera edits."""
    yaml = YAML()
    yaml.preserve_quotes = True
    path = Path(state['configPath'])
    current = yaml.load(path.read_text(encoding='utf-8-sig'))
    detectors = current.get('detectors', {})
    owned = len(detectors) == 1 and any(d.get('type') == 'zmq' and d.get('endpoint') == state['frigateEndpoint'] for d in detectors.values())
    if not owned:
        return False
    current['detectors'] = copy.deepcopy(state['fallbackDetectors'])
    current.setdefault('model', {})['input_dtype'] = state.get('fallbackInputDtype', FALLBACK_INPUT_DTYPE)
    temporary = path.with_name('config.gpu-fallback.tmp')
    with temporary.open('w', encoding='utf-8') as output:
        yaml.dump(current, output)
    temporary.replace(path)
    subprocess.run([state['dockerPath'], 'compose', '-f', state['composePath'], 'restart', 'frigate'], check=True, capture_output=True, timeout=90)
    return True


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, required=True)
    args = parser.parse_args()
    state = json.loads(args.state.read_text(encoding='utf-8-sig'))
    failures = 0
    while failures < MAX_FAILURES:
        with Path(state['workerLog']).open('a', encoding='utf-8') as output:
            child = subprocess.Popen([sys.executable, state['bridgePath'], '--model', state['modelPath'], '--endpoint', state['listenEndpoint']],
                cwd=state['workingDirectory'], stdout=output, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            Path(state['workerStatus']).write_text(json.dumps({'pid': child.pid, 'supervisorPID': os.getpid()}))
            started = time.monotonic()
            while child.poll() is None and time.monotonic() - started < STARTUP_WAIT_SECONDS:
                if health(state['listenEndpoint']):
                    break
                time.sleep(1)
            while child.poll() is None and health(state['listenEndpoint']):
                time.sleep(HEALTH_INTERVAL_SECONDS)
            stop(child)
        failures += 1
        time.sleep(HEALTH_INTERVAL_SECONDS)
    restored = restore_cpu(state)
    print(json.dumps({'workerFailed': True, 'cpuFallbackRestored': restored}), flush=True)

if __name__ == '__main__':
    main()
