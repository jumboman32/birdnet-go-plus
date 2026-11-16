"""Tests for preserving Frigate's detection format and CPU failover behavior."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
import numpy as np
from ruamel.yaml import YAML

def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

BRIDGE = load_module('gpu_bridge', 'bridge.py')
SUPERVISOR = load_module('gpu_supervisor', 'supervisor.py')

class CompatibilityTest(unittest.TestCase):
    def test_empty_predictions_return_expected_wire_shape(self):
        result = BRIDGE.post_process(np.zeros((1, 84, 2100), np.float32))
        self.assertEqual(result.shape, (20, 6))
        self.assertEqual(result.dtype, np.float32)
        self.assertFalse(result.any())

    def test_class_mapping_box_coordinates_and_lenient_bird_cutoff(self):
        prediction = np.zeros((1, 84, 2100), np.float32)
        prediction[0, :4, 0] = [160, 160, 80, 40]
        prediction[0, 4 + 14, 0] = 0.9
        prediction[0, :4, 1] = [20, 20, 10, 10]
        prediction[0, 4 + 14, 1] = 0.4
        result = BRIDGE.post_process(prediction)
        np.testing.assert_allclose(result[0], [14, 0.9, 140/320, 120/320, 180/320, 200/320], atol=1e-6)
        self.assertEqual(np.count_nonzero(result[:, 1]), 2)

    def test_only_bird_candidates_get_the_lower_cutoff(self):
        prediction = np.zeros((1, 84, 2100), np.float32)
        for index, (class_id, score) in enumerate([(14, 0.21), (14, 0.19), (15, 0.30), (15, 0.60)]):
            prediction[0, :4, index] = [40 + index * 60, 100, 20, 20]
            prediction[0, 4 + class_id, index] = score
        result = BRIDGE.post_process(prediction)
        detections = result[result[:, 1] > 0]
        np.testing.assert_array_equal(detections[:, 0], [15, 14])
        np.testing.assert_allclose(detections[:, 1], [0.60, 0.21])

    def test_low_confidence_birds_still_undergo_non_maximum_suppression(self):
        prediction = np.zeros((1, 84, 2100), np.float32)
        prediction[0, :4, :2] = np.array([[160, 160], [160, 160], [80, 80], [40, 40]])
        prediction[0, 4 + 14, :2] = [0.35, 0.25]
        result = BRIDGE.post_process(prediction)
        self.assertEqual(np.count_nonzero(result[:, 1]), 1)
        self.assertAlmostEqual(float(result[0, 1]), 0.35, places=6)

    def test_lossless_transport_preserves_float32_normalization(self):
        image = np.arange(256, dtype=np.uint8)
        reference = image.astype(np.float32)
        reference /= 255
        received = np.frombuffer(image.tobytes(), dtype=np.uint8).astype(np.float32) / 255
        np.testing.assert_array_equal(reference, received)

    def test_each_frame_is_rebound_after_normalization(self):
        session = Mock()
        session.get_inputs.return_value = [Mock(name='input')]
        session.get_inputs.return_value[0].name = 'images'
        session.get_outputs.return_value = [Mock()]
        session.get_outputs.return_value[0].name = 'output'
        session.get_outputs.return_value[0].shape = [1, 84, 2100]
        binding = session.io_binding.return_value
        received = []
        binding.bind_cpu_input.side_effect = lambda name, value: received.append(value.copy())
        runner = BRIDGE.InferenceRunner(session)
        session.run_with_iobinding.side_effect = lambda _: runner.output_buffer.fill(float(received[-1].mean()))
        first = runner.run(np.zeros(BRIDGE.INPUT_SHAPE, np.uint8))
        self.assertEqual(float(first.flat[0]), 0)
        second = runner.run(np.full(BRIDGE.INPUT_SHAPE, 255, np.uint8))
        self.assertEqual(float(second.flat[0]), 1)
        third = runner.run(np.full(BRIDGE.INPUT_SHAPE, 0.25, np.float32))
        self.assertEqual(float(third.flat[0]), 0.25)
        self.assertIs(first, second)
        self.assertIs(second, third)
        self.assertEqual(len(received), 3)

    def test_reusable_runner_rejects_wrong_shape_and_dtype(self):
        session = Mock()
        session.get_inputs.return_value = [Mock()]
        session.get_outputs.return_value = [Mock()]
        session.get_outputs.return_value[0].shape = [1, 84, 2100]
        runner = BRIDGE.InferenceRunner(session)
        with self.assertRaises(ValueError):
            runner.run(np.zeros((1, 3, 160, 160), np.uint8))
        with self.assertRaises(ValueError):
            runner.run(np.zeros(BRIDGE.INPUT_SHAPE, np.float64))
        session.run_with_iobinding.assert_not_called()

    def test_failover_preserves_later_camera_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.yml'
            path.write_text('detectors:\n  radeon:\n    type: zmq\n    endpoint: tcp://host.docker.internal:5555\ncameras:\n  feeder:\n    detect:\n      fps: 5\n    new_user_setting: preserve-me\n')
            state = {'configPath': str(path), 'frigateEndpoint': 'tcp://host.docker.internal:5555', 'fallbackDetectors': {'openvino': {'type': 'openvino', 'device': 'CPU'}}, 'dockerPath': 'docker', 'composePath': 'compose.yaml'}
            with patch.object(SUPERVISOR.subprocess, 'run'):
                self.assertTrue(SUPERVISOR.restore_cpu(state))
            config = YAML().load(path.read_text())
            self.assertEqual(config['cameras']['feeder']['new_user_setting'], 'preserve-me')
            self.assertEqual(config['detectors'], state['fallbackDetectors'])
            self.assertEqual(config['model']['input_dtype'], 'float')

    def test_failover_does_not_replace_an_unrelated_detector(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.yml'
            text = 'detectors:\n  other:\n    type: openvino\n    device: CPU\n'
            path.write_text(text)
            state = {'configPath': str(path), 'frigateEndpoint': 'tcp://host.docker.internal:5555'}
            self.assertFalse(SUPERVISOR.restore_cpu(state))
            self.assertEqual(path.read_text(), text)

if __name__ == '__main__':
    unittest.main()
