# Radeon GPU inference for Frigate on Windows

Frigate 0.18.2 now sends its YOLOv9-Small inference requests to a local Windows worker using **ONNX Runtime DirectML on the AMD Radeon RX 7600**. The Frigate container remains on Docker Desktop/WSL2. Its video decoding, recording, MQTT, and camera processing remain in the existing container.

There is no general GPU switch for VmmemWSL. [Docker Desktop's documented GPU passthrough](https://docs.docker.com/desktop/features/gpu/) is NVIDIA-specific. The installed Frigate container exposes only OpenVINO `CPU`, with no `/dev/dri` or `/dev/dxg`. The [DirectML execution provider](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html) supplies the compatible Windows GPU path. Frigate's installed `zmq_ipc` detector provides the remote inference interface; see [Frigate detector documentation](https://docs.frigate.video/configuration/object_detectors/).

## Findings

- Windows: Intel i5-9600K, six cores; AMD Radeon RX 7600, existing driver `32.0.32015.7029`.
- Docker Desktop `4.99.0.245822`, Docker Engine `29.9.3`, WSL `3.0.5.0`, Linux kernel `6.18.58.1-1`. Docker exposes six CPUs and about 7.7 GiB RAM. Ubuntu was stopped; Docker's WSL distribution was running.
- The previous OpenVINO CPU detector was the largest consumer: approximately 4.3 cores during the baseline. FFmpeg averaged about 0.16 core. YA-WAMF, MQTT, and MediaMTX each used less than 1% of one core in the initial sample.
- The actual stream is **H.264, 2560 x 1440**, with **PCMA audio at 8000 Hz**. FFmpeg decoding remains on CPU. No unsupported hardware-decoding preset was applied.
- Frequent frame skips and reconnect/stall counters existed before this change. GPU inference reduced frame skips substantially, but did not eliminate them.
- No global `.wslconfig` file was present. No WSL shutdown, CPU cap, Docker resource reduction, GPU driver installation, firewall rule, or global virtualization change was made.

## Changes

Only Frigate's inference backend and transport changed:

```yaml
detectors:
  radeon:
    type: zmq
    endpoint: tcp://host.docker.internal:5555
    request_timeout_ms: 1000
model:
  # All other existing model fields stay unchanged.
  input_dtype: int
```

The model is still the identical `/config/model_cache/yolov9-s-320.onnx`, with SHA256 `9040417dbec0f9999f2c76b38e6f2d696f2cb4dbb05c163d38d80dc88a20d1a3`. It still receives **float32 RGB NCHW at 320 x 320**. `input_dtype: int` above describes the raw-pixel transport to the remote plugin: original uint8 pixels cross the WSL boundary, then the Windows worker performs the same float32 conversion and division by 255. This is lossless transport, not model quantization or video compression. It reduces each request from about 1.2 MB to about 0.3 MB.

The worker preserves Frigate's existing postprocessing, including COCO class 14 (`bird`), bounding-box normalization, score cutoff, and nonmaximum suppression. Neither camera confidence filters nor motion settings were changed. Detection remains enabled at 5 FPS with the existing 1280 x 720 detection canvas. Recording/live stream quality, RTSP URLs and credentials, go2rtc configuration, snapshots, MQTT, classification, and audio were preserved.

The previous CPU backend and float transport setting are retained for failover. [prepare_config.py](prepare_config.py) checks that all unrelated configuration is unchanged; [deploy_gpu.py](deploy_gpu.py) validates hashes and rolls configuration back if the GPU deployment cannot become healthy.

## Measurements

[Machine-readable results](measurements.json) contain two approximately one-minute live windows, with 12 samples each. The scene was not an identical replay; these values demonstrate operating performance, not a controlled bird-accuracy study.

| Metric                                           |    Before: OpenVINO CPU | After: Radeon GPU worker |
| ------------------------------------------------ | ----------------------: | -----------------------: |
| Frigate container CPU, where 100% means one core |                  529.1% |                    61.3% |
| Detector process CPU, same convention            |                  432.6% |                    11.4% |
| Reported detector inference time                 |                 64.5 ms |                  16.5 ms |
| FFmpeg process CPU                               |                   16.3% |                    13.1% |
| Camera input FPS                                 |                    5.05 |                     5.03 |
| Camera processing FPS                            |                    1.98 |                     4.08 |
| Skipped frames per second                        |                    3.14 |                     1.03 |
| Inference requests per second                    |                   15.17 |                    50.88 |
| Frigate RAM, end of window                       |               1.192 GiB |                990.7 MiB |
| Windows Task Manager VmmemWSL CPU                | Not measured comparably |  Not measured comparably |
| Real bird-visit recall / false-positive rate     |            Not measured |             Not measured |

Frigate's reported container CPU fell about **88.4%**, while processing more frames and substantially more inference regions. These Docker/process percentages are not Windows Task Manager percentages. Brief ordinary Windows VmmemWSL process counters were collected at different times, but are not substituted for sustained guest-wide CPU or presented as proof of a Task Manager CPU reduction.

Account for the worker outside WSL too: a separate eight-second sample measured approximately **38.6% of one Windows CPU core** and **184 MiB working set**. Its Windows GPU engine counter was approximately **21%** in a brief sample. These short samples are not directly comparable to the longer container averages, and total system memory savings are not claimed.

Actual GPU execution was verified, not just provider registration: an ONNX Runtime profile recorded 62 `DmlExecutionProvider` kernel events. The isolated same-model photo test averaged 8.94 ms locally, P95 15.09 ms. All seven bird photographs were still detected, with scores matching the CPU reference to rounding precision. The installed Frigate ZMQ detector also passed those photo tests across the Docker-to-Windows connection. A float32 transport trial was too slow, so the lossless uint8 transport was tested before deployment.

## Additional buffer optimization

The worker now reuses fixed-shape input/output buffers through ONNX Runtime I/O binding. Every image is rebound after filling the input buffer so DirectML cannot replay stale pixels. Uint8 pixels receive the same float32 division by 255; float32 requests are not normalized a second time. The model, NMS, class mapping, camera resolution, motion settings, and confidence thresholds are unchanged.

[Paired benchmark results](buffer-benchmark.json), with alternating old/new calls on the same seven images:

| Path                                   | Previous mean | Optimized mean | Previous P95 | Optimized P95 |
| -------------------------------------- | ------------: | -------------: | -----------: | ------------: |
| Local GPU inference and postprocessing |       6.69 ms |        5.83 ms |      9.39 ms |       9.01 ms |
| Frigate ZMQ round trip                 |      20.47 ms |       18.51 ms |     36.67 ms |      30.88 ms |

This is about 10% lower average RPC latency and 16% lower P95. Raw local outputs and complete Frigate detections were bit-identical on all seven images. There were 200 measurements per local variant and 100 per RPC variant. The live worker remained active during the comparison, so these figures should not be compared directly with the earlier live API averages above.

The previous installed `bridge.py` was backed up as `bridge.before-buffers-<timestamp>.py` in the worker directory. Its exact path is recorded in `.cache/frigate-gpu-tuning/deployment.json`. Only the worker was restarted; Frigate's recording/video processes and configuration were left untouched. Seven unit tests now cover fresh-frame binding, uint8/float normalization, invalid input rejection, postprocessing compatibility, and safe failover. Live inference resumed with zero worker errors. The full CPU rollback command below still applies.

## Worker installation and supervision

The portable worker is installed outside the repository at:

```powershell
$GpuHome = Join-Path $env:LOCALAPPDATA 'BirdNET-Go-Plus\frigate-gpu-worker'
```

It contains portable Python 3.13.12, the pinned packages in [requirements.txt](requirements.txt), the unchanged model, [bridge.py](bridge.py), [supervisor.py](supervisor.py), [rollback.py](rollback.py), and private `state.json`. Runtime logs and worker PIDs are under that directory. Repository branch changes or cache cleanups therefore do not remove the active worker.

A per-user **BirdNET Frigate GPU Worker** Startup shortcut launches the hidden supervisor at Windows sign-in. The supervisor checks health, restarts a failed worker, and after repeated failures restores the OpenVINO CPU detector **and float32 preprocessing**, then restarts only Frigate. Later camera edits are retained. It will not overwrite an unrelated detector configuration. No Docker socket is exposed to a new container.

This is a per-user background worker, not a Windows system service. **Keep the Windows user signed in for GPU operation.** Cold boot and sign-out behavior were not exercised during live monitoring. The sign-in shortcut and installed paths were verified. CPU failover logic passed isolated tests; the active production worker was not deliberately crashed to test it.

## Commands used and checks

The portable interpreter came from [Python's official embeddable distribution](https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip); pip was bootstrapped from `https://bootstrap.pypa.io/get-pip.py`. Dependencies were installed into that isolated interpreter, not the system Python. The runtime was copied into `$GpuHome`; no GPU drivers were installed. Source compatibility and model execution were verified before the Frigate switch.

The deployment is already applied. These commands document its checks and application from the repository root; do not reapply over later configuration changes:

```powershell
$Repo = (Get-Location).Path
$GpuHome = Join-Path $env:LOCALAPPDATA 'BirdNET-Go-Plus\frigate-gpu-worker'
$BirdcamRoot = Join-Path $env:USERPROFILE 'Documents\feedercam\birdcam'

docker stats --no-stream
docker compose -f "$BirdcamRoot\compose.yaml" config --quiet

docker cp deployment/frigate-gpu/prepare_config.py birdcam-frigate-1:/tmp/frigate-gpu-prepare.py
docker exec -e PYTHONPATH=/opt/frigate birdcam-frigate-1 python3 /tmp/frigate-gpu-prepare.py
python deployment/frigate-gpu/deploy_gpu.py

& "$GpuHome\python\python.exe" -m unittest discover -s deployment/frigate-gpu -p test_bridge.py
Get-Content "$GpuHome\worker-status.json"
Get-Content "$GpuHome\logs\worker.log" -Tail 5
```

Initial safety/compatibility tests passed: response shape, class/box/cutoff compatibility, identical normalization, preservation of later camera edits during CPU failover, and refusal to replace unrelated detectors. The installed Frigate schema accepted the candidate. Live detector requests reached the DirectML worker successfully; GPU engine activity and zero worker errors were observed.

BirdNET-Go+ and its Frigate integration remained healthy/connected. YA-WAMF and MQTT remained healthy. RTSP audio is still present. No fabricated bird events were published, no database migration occurred, and no history or recording volumes were deleted. New real-event classification, sublabel updates, snapshot/recording retrieval, and deduplication still require an observed bird event; service health alone does not prove those steps.

## Backup and rollback

The pre-GPU configuration and Compose file are backed up under:

```powershell
$BirdcamRoot = Join-Path $env:USERPROFILE 'Documents\feedercam\birdcam'
$BackupRoot = Join-Path $BirdcamRoot 'backups\before-gpu-20261114T200131Z'
```

Prefer the following rollback, which preserves later camera edits, restores the CPU detector and float preprocessing, stops only verified worker executable PIDs, and removes only the unchanged shortcut created by this installation:

```powershell
$GpuHome = Join-Path $env:LOCALAPPDATA 'BirdNET-Go-Plus\frigate-gpu-worker'
& "$GpuHome\python\python.exe" "$GpuHome\rollback.py" --state "$GpuHome\state.json"
```

Model files, media, databases, and Docker volumes remain untouched. Portable worker files are retained so recovery does not require deleting anything. For emergency manual recovery, restore the private backed-up `config.yml` and restart Frigate, but first reconcile any camera edits made since that backup. The manual whole-file restore can otherwise undo later edits.

## Remaining limits

- Approximately one frame per second was still skipped during the GPU window. The sensitive scene generates many detection regions; no masks, threshold increases, FPS reductions, or lower-resolution stream switches were used to hide this.
- Video decoding remains software-based because the Linux container lacks a usable GPU decoding device. It was a much smaller consumer than inference.
- The live 2K camera stream, leaf motion, and network conditions still need longer observation. Restarted counters cannot establish a long-term reduction in reconnects or stalls.
- The same model and tested outputs are preserved, but bird-visit recall and false positives still need at least 20-30 manually reviewed visits or comparable recorded footage. No accuracy improvement is claimed from lower CPU usage.
