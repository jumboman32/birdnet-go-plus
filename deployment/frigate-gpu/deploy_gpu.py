"""Deploy the validated GPU candidate with automatic configuration rollback."""
import hashlib
import json
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / '.cache/frigate-gpu-bridge/state.json'
POLL_SECONDS = 3
ATTEMPTS = 30

PROBE = """import json,urllib.request,zmq
with urllib.request.urlopen('http://127.0.0.1:5000/api/stats',timeout=5) as r:s=json.load(r)
with urllib.request.urlopen('http://127.0.0.1:5000/api/config',timeout=5) as r:c=json.load(r)
context=zmq.Context();z=context.socket(zmq.REQ);z.setsockopt(zmq.RCVTIMEO,3000);z.setsockopt(zmq.LINGER,0);z.connect('tcp://host.docker.internal:5555');z.send_json({'health':True});h=z.recv_json();z.close();context.term()
assert h['healthy'] and h['provider']=='DmlExecutionProvider'
assert c['detectors']['radeon']['type']=='zmq'
assert s['detectors']['radeon']['pid']>0
print(json.dumps({'camera':{k:s['cameras']['feeder'][k] for k in ['camera_fps','process_fps','skipped_fps','detection_fps']},'detector':s['detectors']['radeon'],'worker':h}))
"""

def main():
    state = json.loads(STATE.read_text(encoding='utf-8-sig'))
    config = Path(state['configPath'])
    candidate = config.with_name('config.gpu-candidate.yml').read_bytes()
    validation = json.loads(config.with_name('config.gpu-validation.json').read_text())
    original = config.read_bytes()
    assert hashlib.sha256(original).hexdigest() == validation['sourceSHA256']
    assert hashlib.sha256(candidate).hexdigest() == validation['candidateSHA256']
    assert original == (Path(state['backupDirectory']) / 'config.yml').read_bytes()
    def command(args):
        return subprocess.run([state['dockerPath'], *args],check=True,capture_output=True,text=True,timeout=90)
    def replace(data):
        temporary=config.with_name('config.gpu-swap.tmp');temporary.write_bytes(data);temporary.replace(config)
    command(['compose','-f',state['composePath'],'config','--quiet'])
    replace(candidate)
    try:
        command(['compose','-f',state['composePath'],'restart','frigate'])
        for _ in range(ATTEMPTS):
            try:
                result=command(['exec','birdcam-frigate-1','python3','-c',PROBE])
                status=json.loads(result.stdout)
                health=command(['inspect','birdcam-frigate-1','--format','{{.State.Health.Status}}']).stdout.strip()
                if health=='healthy':
                    (ROOT/'.cache/frigate-cpu-study/gpu-deployment.json').write_text(json.dumps(status,indent=2));print(json.dumps({'deployed':True,'status':status}));return
            except (subprocess.SubprocessError,ValueError):pass
            time.sleep(POLL_SECONDS)
        raise RuntimeError('GPU detector did not become healthy')
    except (RuntimeError,subprocess.SubprocessError):
        if config.read_bytes()!=candidate:raise RuntimeError('Concurrent configuration edit; automatic rollback skipped') from None
        replace(original);command(['compose','-f',state['composePath'],'restart','frigate'])
        raise RuntimeError('GPU deployment failed; previous CPU configuration restored') from None

if __name__=='__main__':main()
