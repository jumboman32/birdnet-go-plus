"""Apply a validated local Frigate candidate, with rollback if startup fails.

Only the configuration file and Frigate service are touched. History, media,
models, MQTT, and Docker volumes are not restored or recreated by rollback.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

CONTAINER = 'birdcam-frigate-1'
POLL_INTERVAL_SECONDS = 3
STARTUP_ATTEMPTS = 30
CANDIDATE_NAME = 'config.yolov9-candidate.yml'
VALIDATION_NAME = 'config.yolov9-validation.json'
PROBE = """import json,urllib.request
with urllib.request.urlopen('http://127.0.0.1:5000/api/stats',timeout=5) as r:s=json.load(r)
with urllib.request.urlopen('http://127.0.0.1:5000/api/config',timeout=5) as r:c=json.load(r)
print(json.dumps({'modelPath':c['model']['path'],'detectors':{k:{'pid':v.get('pid'),'inferenceMs':v.get('inference_speed')} for k,v in s['detectors'].items()},'cameraFPS':s['cameras']['feeder']['camera_fps']}))
"""

def command(args):
    return subprocess.run(['docker', *args], capture_output=True, text=True, check=True, timeout=90)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def replace_config(target, data):
    temporary = target.with_name('config.yolov9-swap.tmp')
    temporary.write_bytes(data)
    temporary.replace(target)

def restart(root):
    command(['compose', '-f', str(root / 'compose.yaml'), 'restart', 'frigate'])

def wait_ready(expected_model):
    for _ in range(STARTUP_ATTEMPTS):
        try:
            result = command(['exec', CONTAINER, 'python3', '-c', PROBE])
            status = json.loads(result.stdout)
            if status['modelPath'] == expected_model and any(v.get('pid', 0) for v in status['detectors'].values()):
                health = command(['inspect', CONTAINER, '--format', '{{.State.Health.Status}}']).stdout.strip()
                if health == 'healthy':
                    return status
        except (subprocess.SubprocessError, ValueError, KeyError):
            pass
        time.sleep(POLL_INTERVAL_SECONDS)
    raise RuntimeError('Frigate did not become healthy with the expected detector')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--backup', type=Path, required=True)
    parser.add_argument('--rollback', action='store_true')
    args = parser.parse_args()
    root, backup = args.root.resolve(), args.backup.resolve()
    config = root / 'config/config.yml'
    original = (backup / 'config.yml').read_bytes()
    validation = json.loads((root / 'config' / VALIDATION_NAME).read_text())
    command(['compose', '-f', str(root / 'compose.yaml'), 'config', '--quiet'])
    if args.rollback:
        replace_config(config, original)
        restart(root)
        status = wait_ready(None)
        print(json.dumps({'rolledBack': True, 'status': status}))
        return
    candidate = (root / 'config' / CANDIDATE_NAME).read_bytes()
    if digest(config.read_bytes()) != validation['originalSHA256'] or digest(original) != validation['originalSHA256']:
        raise RuntimeError('The active or backup configuration changed; refusing to overwrite it')
    if digest(candidate) != validation['candidateSHA256']:
        raise RuntimeError('Candidate changed after validation')
    manifest = json.loads((root / 'config/model_cache/yolov9-export-manifest.json').read_text())
    for model in manifest['models'].values():
        model_path = root / 'config/model_cache' / model['file']
        if digest(model_path.read_bytes()) != model['onnxSHA256']:
            raise RuntimeError('Model checksum mismatch')
    expected = '/config/model_cache/yolov9-s-320.onnx'
    replace_config(config, candidate)
    try:
        restart(root)
        status = wait_ready(expected)
    except (RuntimeError, subprocess.SubprocessError):
        if digest(config.read_bytes()) != validation['candidateSHA256']:
            raise RuntimeError('Configuration changed during deployment; manual rollback is required') from None
        replace_config(config, original)
        restart(root)
        wait_ready(None)
        raise RuntimeError('New detector failed; previous configuration was restored') from None
    (backup / 'yolov9-deployment-result.json').write_text(json.dumps(status, indent=2) + '\n')
    print(json.dumps({'deployed': True, 'status': status, 'backupDirectory': str(backup)}))

if __name__ == '__main__':
    main()
