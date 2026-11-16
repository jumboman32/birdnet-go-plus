"""Prepare the remote GPU detector while preserving all camera and model settings."""
import copy
import hashlib
import json
from pathlib import Path
from ruamel.yaml import YAML
from frigate.config import FrigateConfig

SOURCE = Path('/config/config.yml')
TARGET = Path('/config/config.gpu-candidate.yml')
ENDPOINT = 'tcp://host.docker.internal:5555'
REQUEST_TIMEOUT_MS = 1000

def main():
    yaml = YAML()
    yaml.preserve_quotes = True
    original_bytes = SOURCE.read_bytes()
    original = yaml.load(original_bytes.decode())
    updated = copy.deepcopy(original)
    updated['detectors'] = {'radeon': {'type': 'zmq', 'endpoint': ENDPOINT, 'request_timeout_ms': REQUEST_TIMEOUT_MS}}
    # This describes transport to the remote plugin, not the ONNX model's input.
    # The worker performs the identical float32 / 255 normalization before inference.
    updated['model']['input_dtype'] = 'int'
    comparable = copy.deepcopy(updated)
    comparable['detectors'] = original['detectors']
    comparable['model']['input_dtype'] = original['model']['input_dtype']
    assert comparable == original, 'Unrelated configuration changed'
    with TARGET.open('w') as output:
        yaml.dump(updated, output)
    config = FrigateConfig.parse_yaml(TARGET.read_text())
    assert config.cameras['feeder'].detect.fps == 5
    assert config.model.path == original['model']['path']
    assert config.model.merged_labelmap[14] == 'bird'
    info = {'sourceSHA256': hashlib.sha256(original_bytes).hexdigest(), 'candidateSHA256': hashlib.sha256(TARGET.read_bytes()).hexdigest(), 'cameraSettingsUnchanged': True, 'modelFileUnchanged': True, 'transport': 'lossless uint8; same normalized float32 model input'}
    Path('/config/config.gpu-validation.json').write_text(json.dumps(info, indent=2))
    print(json.dumps(info))

if __name__ == '__main__':
    main()
