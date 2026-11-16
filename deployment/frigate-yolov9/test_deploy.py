"""Test deployment guards and rollback without starting Docker or touching live data."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('yolov9_deploy', Path(__file__).with_name('deploy.py'))
DEPLOY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DEPLOY)

class DeploymentSafetyTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.config = self.root / 'config/config.yml'
        self.config.parent.mkdir()
        self.backup = self.root / 'backup'
        self.backup.mkdir()
        self.original = b'original configuration\n'
        self.candidate = b'new configuration\n'
        self.config.write_bytes(self.original)
        (self.backup / 'config.yml').write_bytes(self.original)
        (self.config.parent / DEPLOY.CANDIDATE_NAME).write_bytes(self.candidate)
        (self.config.parent / DEPLOY.VALIDATION_NAME).write_text(json.dumps({'originalSHA256': DEPLOY.digest(self.original), 'candidateSHA256': DEPLOY.digest(self.candidate)}))
        cache = self.config.parent / 'model_cache'
        cache.mkdir()
        model = b'test model bytes'
        (cache / 'yolov9-s-320.onnx').write_bytes(model)
        (cache / 'yolov9-export-manifest.json').write_text(json.dumps({'models': {'s': {'file': 'yolov9-s-320.onnx', 'onnxSHA256': DEPLOY.digest(model)}}}))
        self.arguments = ['deploy.py', '--root', str(self.root), '--backup', str(self.backup)]

    def test_refuses_to_overwrite_concurrent_configuration_changes(self):
        self.config.write_bytes(b'user changed configuration')
        with patch('sys.argv', self.arguments), patch.object(DEPLOY, 'command'), patch.object(DEPLOY, 'restart') as restart:
            with self.assertRaisesRegex(RuntimeError, 'changed'):
                DEPLOY.main()
        self.assertEqual(self.config.read_bytes(), b'user changed configuration')
        restart.assert_not_called()

    def test_restores_original_configuration_when_new_detector_fails(self):
        with patch('sys.argv', self.arguments), patch.object(DEPLOY, 'command'), patch.object(DEPLOY, 'restart') as restart, patch.object(DEPLOY, 'wait_ready', side_effect=[RuntimeError('failed'), {}]):
            with self.assertRaisesRegex(RuntimeError, 'previous configuration was restored'):
                DEPLOY.main()
        self.assertEqual(self.config.read_bytes(), self.original)
        self.assertEqual(restart.call_count, 2)

    def test_does_not_overwrite_edits_made_during_failed_startup(self):
        def fail_after_edit(_expected):
            self.config.write_bytes(b'concurrent UI edit')
            raise RuntimeError('failed')
        with patch('sys.argv', self.arguments), patch.object(DEPLOY, 'command'), patch.object(DEPLOY, 'restart'), patch.object(DEPLOY, 'wait_ready', side_effect=fail_after_edit):
            with self.assertRaisesRegex(RuntimeError, 'manual rollback'):
                DEPLOY.main()
        self.assertEqual(self.config.read_bytes(), b'concurrent UI edit')

if __name__ == '__main__':
    unittest.main()
