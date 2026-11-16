"""Windows DirectML bridge for Frigate 0.18's documented ZeroMQ detector protocol.

YOLO boxes and NMS follow frigate.util.model.__post_process_nms_yolo (Frigate,
MIT license), with a lower bird candidate cutoff for the lenient feeder profile.
Models are fixed local files; remote uploads are never executed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time

import cv2
import numpy as np
import onnxruntime as ort
import zmq

IMAGE_SIZE = 320
CLASS_COUNT = 80
PREDICTION_COUNT = 2100
MAX_DETECTIONS = 20
DETECTION_COLUMNS = 6
SCORE_THRESHOLD = 0.4
BIRD_CLASS_ID = 14
BIRD_SCORE_THRESHOLD = 0.20
NMS_THRESHOLD = 0.4
INPUT_SHAPE = (1, 3, IMAGE_SIZE, IMAGE_SIZE)
UINT8_BYTES = int(np.prod(INPUT_SHAPE))
INPUT_BYTES = UINT8_BYTES * np.dtype(np.float32).itemsize
MAX_HEADER_BYTES = 4096
MODEL_NAME = 'yolov9-s-320.onnx'
MODEL_SHA256 = '9040417dbec0f9999f2c76b38e6f2d696f2cb4dbb05c163d38d80dc88a20d1a3'
PROBE_ITERATIONS = 50
WARMUP_ITERATIONS = 5
MAX_CONSECUTIVE_ERRORS = 3
STATUS_INTERVAL_SECONDS = 60
PIXEL_MAX = 255


def post_process(predictions):
    """Keep weak bird candidates for Frigate's configured tracking filters."""
    values = np.squeeze(predictions)
    if values.shape[0] < values.shape[1]:
        values = values.T
    scores = np.max(values[:, 4:], axis=1)
    class_ids = np.argmax(values[:, 4:], axis=1)
    cutoffs = np.where(class_ids == BIRD_CLASS_ID, BIRD_SCORE_THRESHOLD, SCORE_THRESHOLD)
    keep = scores > cutoffs
    values = values[keep, :]
    scores = scores[keep]
    result = np.zeros((MAX_DETECTIONS, DETECTION_COLUMNS), np.float32)
    if not len(values):
        return result
    class_ids = np.argmax(values[:, 4:], axis=1)
    boxes = values[:, :4]
    xyxy = np.ones_like(boxes)
    xyxy[:, 0] = boxes[:, 0] - boxes[:, 2] / 2
    xyxy[:, 1] = boxes[:, 1] - boxes[:, 3] / 2
    xyxy[:, 2] = boxes[:, 0] + boxes[:, 2] / 2
    xyxy[:, 3] = boxes[:, 1] + boxes[:, 3] / 2
    nms_boxes = xyxy.copy()
    nms_boxes[:, 2:] -= nms_boxes[:, :2]
    indices = cv2.dnn.NMSBoxes(nms_boxes.tolist(), scores.tolist(), BIRD_SCORE_THRESHOLD, NMS_THRESHOLD)
    for index, selected in enumerate(np.asarray(indices).reshape(-1)[:MAX_DETECTIONS]):
        box = xyxy[int(selected)]
        result[index] = [class_ids[int(selected)], scores[int(selected)], box[1] / IMAGE_SIZE, box[0] / IMAGE_SIZE, box[3] / IMAGE_SIZE, box[2] / IMAGE_SIZE]
    return result


def create_session(model_path, profile_prefix=None):
    if hashlib.sha256(model_path.read_bytes()).hexdigest() != MODEL_SHA256:
        raise ValueError('Model checksum mismatch')
    if 'DmlExecutionProvider' not in ort.get_available_providers():
        raise RuntimeError('DirectML execution provider is unavailable')
    options = ort.SessionOptions()
    options.enable_mem_pattern = False
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    if profile_prefix:
        options.enable_profiling = True
        options.profile_file_prefix = str(profile_prefix)
    session = ort.InferenceSession(str(model_path), sess_options=options,
        providers=[('DmlExecutionProvider', {'device_id': 0}), 'CPUExecutionProvider'])
    assert session.get_inputs()[0].shape == list(INPUT_SHAPE)
    assert session.get_outputs()[0].shape == [1, CLASS_COUNT + 4, PREDICTION_COUNT]
    for _ in range(WARMUP_ITERATIONS):
        session.run(None, {session.get_inputs()[0].name: np.zeros(INPUT_SHAPE, np.float32)})
    return session



class InferenceRunner:
    """Reuse fixed-shape buffers without caching a previous frame's GPU input."""

    def __init__(self, session):
        self.session = session
        self.input_name = session.get_inputs()[0].name
        self.input_buffer = np.empty(INPUT_SHAPE, np.float32)
        self.output_buffer = np.empty(session.get_outputs()[0].shape, np.float32)
        self.binding = session.io_binding()
        self.binding.bind_output(session.get_outputs()[0].name, 'cpu', 0,
            np.float32, self.output_buffer.shape, self.output_buffer.ctypes.data)

    def run(self, tensor):
        if tensor.shape != INPUT_SHAPE or tensor.dtype not in (np.uint8, np.float32):
            raise ValueError('Invalid inference tensor')
        np.copyto(self.input_buffer, tensor, casting='unsafe')
        if tensor.dtype == np.uint8:
            np.divide(self.input_buffer, PIXEL_MAX, out=self.input_buffer)
        # DirectML may copy CPU input when bound. Rebind AFTER filling every frame;
        # reusing the original binding could silently replay stale pixels.
        self.binding.bind_cpu_input(self.input_name, self.input_buffer)
        self.session.run_with_iobinding(self.binding)
        return self.output_buffer


def probe(args):
    session = create_session(args.model, args.output / 'directml-profile')
    runner = InferenceRunner(session)
    times = []
    photos = []
    images = []
    for file in sorted(args.fixtures.glob('*.jpg')):
        image = cv2.imread(str(file))
        assert image is not None
        rgb = cv2.cvtColor(cv2.resize(image, (IMAGE_SIZE, IMAGE_SIZE)), cv2.COLOR_BGR2RGB)
        tensor = rgb.transpose(2, 0, 1)[None].astype(np.float32) / PIXEL_MAX
        images.append(tensor)
        output = runner.run(tensor)
        detections = post_process(output)
        scores = detections[(detections[:, 0] == BIRD_CLASS_ID) & (detections[:, 1] > BIRD_SCORE_THRESHOLD), 1]
        photos.append({'photo': file.name, 'birdDetected': bool(len(scores)), 'birdScore': float(max(scores, default=0))})
    for index in range(PROBE_ITERATIONS):
        tensor = images[index % len(images)]
        started = time.perf_counter()
        post_process(runner.run(tensor))
        times.append((time.perf_counter() - started) * 1000)
    profile_path = session.end_profiling()
    events = json.loads(Path(profile_path).read_text())
    providers = {}
    for event in events:
        provider = event.get('args', {}).get('provider')
        if provider:
            providers[provider] = providers.get(provider, 0) + 1
    assert providers.get('DmlExecutionProvider', 0) > 0, 'No actual GPU execution in profile'
    result = {'providers': session.get_providers(), 'profileKernelEvents': providers,
        'meanMs': float(np.mean(times)), 'p95Ms': float(np.percentile(times, 95)), 'birdPhotos': photos}
    (args.output / 'gpu-probe.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result), flush=True)


def serve(args):
    session = create_session(args.model)
    runner = InferenceRunner(session)
    context = zmq.Context()
    socket = context.socket(zmq.REP)
    socket.setsockopt(zmq.MAXMSGSIZE, INPUT_BYTES + MAX_HEADER_BYTES)
    socket.setsockopt(zmq.LINGER, 0)
    socket.bind(args.endpoint)
    print(json.dumps({'ready': True, 'provider': session.get_providers()[0], 'endpoint': args.endpoint}), flush=True)
    requests = 0
    errors = 0
    consecutive_errors = 0
    last_status = time.monotonic()
    while True:
        frames = socket.recv_multipart()
        try:
            if not frames or len(frames[0]) > MAX_HEADER_BYTES:
                raise ValueError('Invalid header')
            header = json.loads(frames[0])
            if header.get('health'):
                socket.send_json({'healthy': consecutive_errors < MAX_CONSECUTIVE_ERRORS, 'provider': session.get_providers()[0], 'requests': requests, 'errors': errors, 'birdScoreThreshold': BIRD_SCORE_THRESHOLD})
                continue
            if header.get('model_request'):
                available = header.get('model_name') == MODEL_NAME
                socket.send_json({'model_available': available, 'model_loaded': available})
                continue
            if header.get('model_data'):
                socket.send_json({'model_saved': False, 'model_loaded': False})
                continue
            dtype = header.get('dtype')
            expected_bytes = INPUT_BYTES if dtype == 'float32' else UINT8_BYTES
            if len(frames) != 2 or header.get('shape') != list(INPUT_SHAPE) or dtype not in ('float32', 'uint8') or len(frames[1]) != expected_bytes:
                raise ValueError('Invalid input tensor')
            tensor = np.frombuffer(frames[1], dtype=np.float32 if dtype == 'float32' else np.uint8).reshape(INPUT_SHAPE)
            detections = post_process(runner.run(tensor))
            socket.send_multipart([json.dumps({'shape': [MAX_DETECTIONS, DETECTION_COLUMNS], 'dtype': 'float32'}).encode(), detections.tobytes()])
            requests += 1
            consecutive_errors = 0
        except Exception:
            errors += 1
            consecutive_errors += 1
            socket.send_json({'error': 'Inference request failed'})
        if time.monotonic() - last_status >= STATUS_INTERVAL_SECONDS:
            print(json.dumps({'requests': requests, 'errors': errors}), flush=True)
            last_status = time.monotonic()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--endpoint', default='tcp://127.0.0.1:5555')
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--fixtures', type=Path)
    parser.add_argument('--output', type=Path, default=Path('.cache/frigate-gpu-bridge'))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    probe(args) if args.probe else serve(args)

if __name__ == '__main__':
    main()
