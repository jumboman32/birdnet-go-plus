# YOLOv9 feeder detector upgrade

The initial upgrade configured Frigate 0.18.2 with the free, official **YOLOv9-Small, 320 x 320, COCO ONNX** model using **OpenVINO on CPU**. No Frigate image upgrade or Compose change was required. BirdNET-Go+ application source is unchanged by this deployment.

The later [Radeon GPU optimization](../frigate-gpu/README.md) replaces this CPU inference backend while keeping the same Small model. This document records the original CPU deployment. Restore the CPU backend before using its Tiny-model switching instructions; the GPU worker is pinned to Small.

## Verified environment and changes

- Windows CPU: Intel Core i5-9600K, six cores. Windows GPU: AMD Radeon RX 7600.
- Docker: Linux x86-64, six CPUs, about 7.7 GiB RAM. OpenVINO 2025.4.1 exposes only `CPU`; no `/dev/dri`, `/dev/dxg`, or GPU device requests are present.
- Frigate image stays `ghcr.io/blakeblackshear/frigate:0.18.2`, installed version `0.18.2-cfa08c5`.
- Previous detector: `cpu: {type: cpu, num_threads: 2}`. No custom model block; the image's `/cpu_model.tflite` was used.
- Current detector: `openvino: {type: openvino, device: CPU}`. The model is `/config/model_cache/yolov9-s-320.onnx`.
- Input: float32 RGB, NCHW `[1, 3, 320, 320]`; output `[1, 84, 2100]`. COCO-80 class **14** maps to `bird`.
- Detection stays enabled at **5 FPS**. Effective detection canvas stays **1280 x 720**. The native Tapo stream resolution has not been measured while the stream is offline.
- Camera motion threshold is **20**, contour area **10**. Camera bird `min_score` is **0.30**, confirmation `threshold` **0.50**.
- Original FFmpeg input, go2rtc stream, recording and snapshot retention, MQTT, classification, authentication, zones, and existing acceleration settings were preserved and compared before deployment. No motion masks were added.
- Frigate's built-in bird classifier remains disabled with its existing threshold of 0.60. External YA-WAMF species identification is separate from these object thresholds.

The live configuration is under `$env:USERPROFILE\Documents\feedercam\birdcam\config\config.yml`. It contains private camera settings and is deliberately not copied into this repository. [model-and-camera.yaml](model-and-camera.yaml) shows the public changes; **merge it**, do not replace an existing full configuration with it. [prepare_config.py](prepare_config.py) performs the actual merge and validates it with the installed Frigate schema.

## Lenient feeder profile

The running Radeon deployment now uses [lenient-profile.yaml](lenient-profile.yaml)
while bird visits are being evaluated. Merge this into the existing camera rather
than replacing its full configuration. The detector model remains YOLOv9-Small
320; its COCO `bird` label is object detection, while YA-WAMF supplies species names.

| Setting                            | Previous | Lenient |
| ---------------------------------- | -------: | ------: |
| GPU bridge bird candidate cutoff   |     0.40 |    0.20 |
| Frigate bird minimum score         |     0.30 |    0.20 |
| Frigate bird tracking confirmation |     0.50 |    0.35 |
| Motion pixel threshold             |       20 |      15 |
| Motion contour area                |       10 |       5 |
| Snapshot JPEG quality              |       60 |      90 |
| YA-WAMF species threshold          |     0.70 |    0.35 |
| YA-WAMF minimum species confidence |     0.40 |    0.20 |

The bridge previously discarded bird candidates below 0.40 before Frigate could
apply its lower filter. It now passes bird candidates above 0.20 to tracking,
retains the 0.40 cutoff for other COCO classes, and still performs NMS. Change
Frigate's filters to tighten detection later; changing only Frigate cannot lower
the bridge's candidate floor. Confidence scores are preserved. This lenient
profile accepts more tentative detections and species identifications; it is not
a calibrated accuracy claim.

YA-WAMF's saved species thresholds are changed through its own configuration,
not invented environment variables. The supported deadline overrides are in
[the Compose overlay](../yawamf/compose.override.yaml): 150 seconds for the
classification stage, 120 seconds for worker readiness, the live worker hard
deadline, and the live-event freshness window. The previous live classifier
attempt had expired at 30 seconds; a validation image required 30.57 seconds
on a cold worker and the next image took 0.65 seconds. Snapshot quality is higher
to retain detail for species classification; full-frame snapshots and the
existing crop pipeline are retained.

Validation after applying the profile:

- Nine bridge tests passed, including weak birds, unchanged non-bird filtering,
  overlapping boxes, buffer freshness, and CPU failover behavior.
- Frigate's installed schema and YA-WAMF Compose validation passed. Both services
  returned healthy, and the live bridge reported a 0.20 bird cutoff, DirectML,
  and no inference errors.
- The same seven cached bird photos were detected using actual Radeon kernels;
  the isolated probe averaged 6.95 ms, P95 9.91 ms. This is a smoke test, not
  feeder recall or a before/after performance comparison.
- YA-WAMF's non-recording test endpoint identified _Cardinalis cardinalis_ at
  0.89338 and _Cyanocitta cristata_ at 0.929352. No synthetic bird events were
  published and no historical classifications were rewritten.

Private backups are retained as `/config/config.before-lenient.yml` in Frigate,
`/config/config.before-lenient.json` in YA-WAMF, and a timestamped
`bridge.before-lenient-*.py` beside the installed Windows worker. Restore a full
backup only when no subsequent settings edits would be lost; otherwise revert
the listed fields individually. Restart the affected service after a deployment
configuration change. BirdNET-Go+'s visual import threshold was already zero and
needed no change.

## Model provenance

The export follows the [official Frigate YOLOv9 procedure](https://docs.frigate.video/configuration/object_detectors/) using converted weights from the [official YOLOv9 project](https://github.com/WongKinYiu/yolov9). Exporter commit: `5b1ea9a8b3f0ffe4fe0e203ec6232d788bb3fcff`. The exporter explicitly loads only the trusted official converted checkpoint and includes the documented newer-PyTorch loading compatibility adjustment.

- [Small converted checkpoint](https://github.com/WongKinYiu/yolov9/releases/download/v0.1/yolov9-s-converted.pt)
- [Tiny converted checkpoint](https://github.com/WongKinYiu/yolov9/releases/download/v0.1/yolov9-t-converted.pt)
- [Exported model hashes and tensor contracts](model-manifest.json)

Both exported ONNX files and `yolov9-export-manifest.json` are in the existing persistent `config/model_cache/` bind mount. Tiny is available at `/config/model_cache/yolov9-t-320.onnx` as a measured fallback; it is not a competing active detector. No paid Frigate+ model is used.

## Commands used

Run in PowerShell from the BirdNET-Go+ repository, with Docker Desktop running Linux containers. The exporter is isolated from Frigate, YA-WAMF, and their volumes.

```powershell
$BirdcamRoot = Join-Path $env:USERPROFILE 'Documents\feedercam\birdcam'
$BackupRoot = Join-Path $BirdcamRoot 'backups\before-yolov9-20261114T172206Z'
$ModelOutput = (Resolve-Path '.cache\yolov9-upgrade\models').Path

docker compose -f "$BirdcamRoot\compose.yaml" config --quiet
docker build -f deployment/frigate-yolov9/export.Dockerfile -t birdnet-yolov9-export:local deployment/frigate-yolov9
docker run --rm --name birdnet-yolov9-export-20261114 --cpus 3 --memory 3g --mount "type=bind,source=$ModelOutput,target=/output" birdnet-yolov9-export:local

docker cp .cache/yolov9-upgrade/models/yolov9-s-320.onnx birdcam-frigate-1:/config/model_cache/yolov9-s-320.onnx
docker cp .cache/yolov9-upgrade/models/yolov9-t-320.onnx birdcam-frigate-1:/config/model_cache/yolov9-t-320.onnx
docker cp .cache/yolov9-upgrade/models/manifest.json birdcam-frigate-1:/config/model_cache/yolov9-export-manifest.json
docker cp deployment/frigate-yolov9/prepare_config.py birdcam-frigate-1:/tmp/yolov9-prepare.py
docker exec -e PYTHONPATH=/opt/frigate birdcam-frigate-1 python3 /tmp/yolov9-prepare.py

python deployment/frigate-yolov9/deploy.py --root "$BirdcamRoot" --backup "$BackupRoot"
```

These document the completed deployment; they are not a request to reapply it. `deploy.py` refuses to overwrite a configuration changed since validation, verifies model checksums, restarts only Frigate, and checks its API, detector process, model path, and Docker health. It restores the old configuration if startup fails. A concurrent UI edit prevents automatic overwrite and requires manual reconciliation.

For a new export directory, create `.cache/yolov9-upgrade/models` before resolving it. For another installation or deployment date, first create a fresh private backup of its configuration, Compose file, environment, original model, and a consistent SQLite database snapshot, then supply that backup path. Do not reuse this installation's timestamp for another installation.

## Backup and rollback

The private backup directory above contains the original `config.yml`, `compose.yaml`, `environment.private`, `cpu_model.tflite`, and a consistent `frigate.db` snapshot. A second database snapshot is retained under `config/backups/` with the same timestamp. Recordings, snapshots, bind mounts, and Docker-managed volumes were not removed or recreated.

Restore the original detector and camera settings:

```powershell
$BirdcamRoot = Join-Path $env:USERPROFILE 'Documents\feedercam\birdcam'
$BackupRoot = Join-Path $BirdcamRoot 'backups\before-yolov9-20261114T172206Z'
python deployment/frigate-yolov9/deploy.py --root "$BirdcamRoot" --backup "$BackupRoot" --rollback
```

Rollback restores **only the configuration** and restarts Frigate. It does not restore the database snapshot, remove model files, or erase events created after the upgrade. The database copy is a recovery backup, not part of normal model rollback. Keep `environment.private` and the startup log private.

To try Tiny later, change only the model path in Frigate's configuration editor to `/config/model_cache/yolov9-t-320.onnx`, validate, and apply. Its dimensions, tensor format, and labels are identical. Small passed the current latency checks, so no fallback was needed.

## Verification on November 14, 2026

- Installed Frigate schema accepted the merged configuration; Compose validation passed. ONNX validation and checksum checks passed for both models.
- Frigate became healthy with the Small model and OpenVINO detector process. Startup logs show the model loading on CPU and no detector-initialization errors.
- MQTT's retained `frigate/available` message is `online`. The existing broker and YA-WAMF containers stayed healthy and were not restarted.
- BirdNET-Go+ reports Frigate connected with no last error. Audio detections continued accumulating; analytics responded successfully; its configuration bytes are unchanged.
- Frigate had zero event, recording, and review rows before this upgrade and still has zero. No synthetic events were published or imported. Consequently, no historical media was available for a visit-recall baseline.
- Rollback safety tests passed: changed configurations are not overwritten, failed startup restores the original configuration, and edits during failed startup are preserved. The working production service was not deliberately broken to exercise rollback.

### Inference smoke benchmark

[Full results](benchmark-results.json) use the installed Frigate detector implementations, the same seven cached bird photographs, five warmup calls, and 70 measured calls per detector. These are class-mapping and latency checks, **not a real feeder accuracy study**.

| Detector                       | Mean inference | P95 inference | Bird class on photos |
| ------------------------------ | -------------: | ------------: | -------------------: |
| Previous SSD, CPU, two threads |       22.52 ms |      27.83 ms |                7 / 7 |
| YOLOv9-Small, OpenVINO CPU     |       22.06 ms |      35.97 ms |                7 / 7 |
| YOLOv9-Tiny, OpenVINO CPU      |       16.94 ms |      31.07 ms |                7 / 7 |

The saturated benchmark used about five CPU cores for Small and four for Tiny, compared with two for SSD. This is processing load during back-to-back inference, not average NVR CPU utilization. After deployment while the camera was offline, Frigate used about 0.6% CPU and 807 MiB RAM. Idle Frigate's reported 10 ms inference value is an initialization placeholder, not a live measurement. GPU inference was not available.

Higher photo confidence scores do not establish improved recall. Neither real-visit misses nor false positives were measured.

## Live feeder checks still required

The user chose to test live birds later. `feeder` currently reports **0 FPS** and uses the existing **MediaMTX RTSP relay**. A working Tapo publisher/direct RTSP connection has not been verified. Camera credentials and relay configuration were preserved rather than replaced with an assumed Tapo URL.

When the stream is running:

1. Check Frigate Debug view for a stable stream, expected resolution, motion boxes at both feeders, and `bird` boxes on small/partly obscured birds. Use the motion tuner in sun and shade. Keep feeder ports and landing areas unmasked.
2. Watch processing/skipped FPS, reconnects, inference latency, CPU, and memory while leaves move. Confirm briefly visiting birds create tracks.
3. Confirm actual bird events appear in Explore with accessible snapshots/recordings, publish to MQTT, receive YA-WAMF species sublabels, and become one updated BirdNET-Go+ visual observation rather than duplicate records.
4. Record at least 20-30 manually verified visits. Compare models on the same footage where available. Record detected/missed visits and false positives separately. Report recall as `detected real visits / total observed real visits`.

Keep 20 / 10 motion and 0.30 / 0.50 object scores as **testing settings** until those observations exist. Permanent settings are not yet established. If reviewed false positives are excessive, increase confirmation threshold gradually while retaining lower-scoring candidates for tracking. Mask only demonstrated irrelevant foliage outside bird areas. Test Tiny if live detector queues cannot keep up before reverting to SSD. Avoid a resolution change until the working detector has a comparable baseline.
