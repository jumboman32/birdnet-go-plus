"""Prepare and validate a merged Frigate candidate without exposing stream credentials."""
import copy
import hashlib
import json
from pathlib import Path
from ruamel.yaml import YAML
from frigate.config import FrigateConfig

CONFIG = Path('/config/config.yml')
CANDIDATE = Path('/config/config.yolov9-candidate.yml')
MODEL_PATH = '/config/model_cache/yolov9-s-320.onnx'
DETECTION_FPS = 5
MOTION_THRESHOLD = 20
MOTION_CONTOUR_AREA = 10
BIRD_MIN_SCORE = 0.30
BIRD_THRESHOLD = 0.50
PROTECTED_KEYS = ('ffmpeg', 'go2rtc', 'record', 'snapshots', 'mqtt', 'classification', 'audio', 'semantic_search', 'auth', 'tls')

def main():
    yaml = YAML()
    yaml.preserve_quotes = True
    original_bytes = CONFIG.read_bytes()
    original = yaml.load(original_bytes.decode())
    candidate = copy.deepcopy(original)
    candidate['detectors'] = {'openvino': {'type': 'openvino', 'device': 'CPU'}}
    candidate['model'] = {'model_type': 'yolo-generic', 'width': 320, 'height': 320,
        'input_tensor': 'nchw', 'input_dtype': 'float', 'input_pixel_format': 'rgb',
        'path': MODEL_PATH, 'labelmap_path': '/labelmap/coco-80.txt'}
    camera = candidate['cameras']['feeder']
    camera.setdefault('detect', {}).update(enabled=True, fps=DETECTION_FPS)
    camera.setdefault('motion', {}).update(threshold=MOTION_THRESHOLD, contour_area=MOTION_CONTOUR_AREA)
    objects = camera.setdefault('objects', {})
    track = objects.setdefault('track', copy.deepcopy(original.get('objects', {}).get('track', [])))
    if 'bird' not in track:
        track.append('bird')
    objects.setdefault('filters', {}).setdefault('bird', {}).update(min_score=BIRD_MIN_SCORE, threshold=BIRD_THRESHOLD)
    for key in PROTECTED_KEYS:
        assert candidate.get(key) == original.get(key), f'Protected global field changed: {key}'
        assert camera.get(key) == original['cameras']['feeder'].get(key), f'Protected camera field changed: {key}'
    assert camera.get('zones') == original['cameras']['feeder'].get('zones')
    with CANDIDATE.open('w') as output:
        yaml.dump(candidate, output)
    # Frigate's own schema and inheritance validator, from the installed image.
    validated = FrigateConfig.parse_yaml(CANDIDATE.read_text())
    assert validated.model.width == 320 and validated.model.height == 320
    assert validated.cameras['feeder'].detect.fps == DETECTION_FPS
    assert validated.cameras['feeder'].detect.width == 1280
    assert validated.cameras['feeder'].detect.height == 720
    assert validated.cameras['feeder'].snapshots.enabled
    assert validated.cameras['feeder'].record.enabled
    assert validated.mqtt.enabled
    assert validated.model.merged_labelmap[14] == 'bird'
    metadata = {'originalSHA256': hashlib.sha256(original_bytes).hexdigest(), 'candidateSHA256': hashlib.sha256(CANDIDATE.read_bytes()).hexdigest(),
        'oldDetectors': dict(original.get('detectors', {})), 'oldModel': original.get('model'),
        'cameraResolution': [validated.cameras['feeder'].detect.width, validated.cameras['feeder'].detect.height],
        'protectedSettingsUnchanged': True, 'birdClassID': 14, 'candidate': str(CANDIDATE)}
    Path('/config/config.yolov9-validation.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(json.dumps(metadata))

if __name__ == '__main__':
    main()
