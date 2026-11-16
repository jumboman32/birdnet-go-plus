"""Compare installed Frigate detector plugins on identical bird photographs.

This is a class-mapping and latency smoke test, not feeder-visit recall.
It never posts events or changes the Frigate database.
"""
import json
from pathlib import Path
import statistics
import time
import resource
import cv2
import numpy as np
from frigate.detectors.detector_config import ModelConfig
from frigate.detectors.plugins.cpu_tfl import CpuDetectorConfig
from frigate.detectors.plugins.openvino import OvDetectorConfig
from frigate.object_detection.base import LocalObjectDetector

ROOT = Path('/tmp/yolov9-benchmark')
MODEL_CACHE = Path('/config/model_cache')
WARMUP_ITERATIONS = 5
BENCHMARK_ITERATIONS = 70
SCORE_THRESHOLD = 0.30
IMAGE_SIZE = 320

def benchmark(name, config, labels, images):
    detector = LocalObjectDetector(config, labels=labels)
    for i in range(WARMUP_ITERATIONS):
        detector.detect(images[i % len(images)][1], threshold=SCORE_THRESHOLD)
    times = []
    started = time.perf_counter()
    cpu_started = resource.getrusage(resource.RUSAGE_SELF).ru_utime
    for i in range(BENCHMARK_ITERATIONS):
        begin = time.perf_counter()
        detector.detect(images[i % len(images)][1], threshold=SCORE_THRESHOLD)
        times.append((time.perf_counter() - begin) * 1000)
    wall = time.perf_counter() - started
    cpu = resource.getrusage(resource.RUSAGE_SELF).ru_utime - cpu_started
    photos = []
    for filename, image in images:
        detections = detector.detect(image, threshold=SCORE_THRESHOLD)
        scores = [float(item[1]) for item in detections if item[0] == 'bird']
        photos.append({'photo': filename, 'birdDetected': bool(scores), 'birdScore': max(scores, default=0)})
    result = {'model': name, 'iterations': len(times), 'meanMs': statistics.mean(times),
        'medianMs': statistics.median(times), 'p95Ms': float(np.percentile(times, 95)),
        'processCPUPercent': cpu / wall * 100, 'birdPhotos': photos}
    print(json.dumps(result), flush=True)
    return result

def main():
    images = []
    for path in sorted((ROOT / 'fixtures').glob('*.jpg')):
        image = cv2.imread(str(path))
        assert image is not None, path.name
        rgb = cv2.cvtColor(cv2.resize(image, (IMAGE_SIZE, IMAGE_SIZE)), cv2.COLOR_BGR2RGB)
        images.append((path.name, np.expand_dims(rgb, axis=0)))
    assert images
    old = CpuDetectorConfig(type='cpu', num_threads=2, model=ModelConfig(path='/cpu_model.tflite', width=IMAGE_SIZE, height=IMAGE_SIZE))
    results = [benchmark('previous-ssd-cpu', old, '/labelmap.txt', images)]
    for size in ('s', 't'):
        model = ModelConfig(path=str(MODEL_CACHE / f'yolov9-{size}-320.onnx'), model_type='yolo-generic',
            width=IMAGE_SIZE, height=IMAGE_SIZE, input_tensor='nchw', input_dtype='float',
            input_pixel_format='rgb', labelmap_path='/labelmap/coco-80.txt')
        config = OvDetectorConfig(type='openvino', device='CPU', model=model)
        results.append(benchmark(f'yolov9-{size}-openvino-cpu', config, '/labelmap/coco-80.txt', images))
    (ROOT / 'results.json').write_text(json.dumps({'scope': 'photo and inference smoke test; no real feeder visits', 'results': results}, indent=2) + '\n')

if __name__ == '__main__':
    main()
