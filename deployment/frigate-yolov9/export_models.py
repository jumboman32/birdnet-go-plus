"""Export official converted YOLOv9 Small and Tiny checkpoints at 320 pixels."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import urllib.request

MODEL_SIZES = ('s', 't')
IMAGE_SIZE = 320
OUTPUT = Path('/output')
RELEASE_BASE = 'https://github.com/WongKinYiu/yolov9/releases/download/v0.1'
UPSTREAM_COMMIT = '5b1ea9a8b3f0ffe4fe0e203ec6232d788bb3fcff'
TIMEOUT_SECONDS = 120

def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    manifest = {'upstreamCommit': UPSTREAM_COMMIT, 'inputSize': IMAGE_SIZE, 'models': {}}
    for size in MODEL_SIZES:
        weights = Path(f'yolov9-{size}.pt')
        source = f'{RELEASE_BASE}/yolov9-{size}-converted.pt'
        request = urllib.request.Request(source, headers={'User-Agent': 'BirdNETGoPlus-YOLOv9-Export/1.0'})
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            weights.write_bytes(response.read())
        subprocess.run([sys.executable, 'export.py', '--weights', str(weights), '--imgsz', str(IMAGE_SIZE), '--simplify', '--include', 'onnx'], check=True)
        target = OUTPUT / f'yolov9-{size}-{IMAGE_SIZE}.onnx'
        target.write_bytes(weights.with_suffix('.onnx').read_bytes())
        import onnx
        model = onnx.load(target)
        onnx.checker.check_model(model)
        assert len(model.graph.input) == 1
        shape = [dim.dim_value for dim in model.graph.input[0].type.tensor_type.shape.dim]
        assert shape == [1, 3, IMAGE_SIZE, IMAGE_SIZE], shape
        assert model.graph.input[0].type.tensor_type.elem_type == onnx.TensorProto.FLOAT
        output_shapes = [[dim.dim_value for dim in output.type.tensor_type.shape.dim] for output in model.graph.output]
        assert output_shapes == [[1, 84, 2100]], output_shapes
        manifest['models'][size] = {'file': target.name, 'source': source, 'weightsSHA256': hashlib.sha256(weights.read_bytes()).hexdigest(), 'onnxSHA256': hashlib.sha256(target.read_bytes()).hexdigest(), 'input': shape, 'output': output_shapes, 'datatype': 'float32'}
        print(json.dumps(manifest['models'][size]), flush=True)
    (OUTPUT / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')

if __name__ == '__main__':
    main()
