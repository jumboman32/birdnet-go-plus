FROM python:3.11-slim-bookworm
ARG YOLOV9_COMMIT=5b1ea9a8b3f0ffe4fe0e203ec6232d788bb3fcff
RUN apt-get update && apt-get install -y --no-install-recommends git libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir torch==2.5.1 torchvision==0.20.1 --index-url https://download.pytorch.org/whl/cpu
WORKDIR /opt/yolov9
RUN git clone https://github.com/WongKinYiu/yolov9.git . && git checkout ${YOLOV9_COMMIT}
RUN pip install --no-cache-dir -r requirements.txt numpy==1.26.4 opencv-python==4.10.0.84 onnx==1.18.0 onnxruntime==1.20.1 onnx-simplifier==0.4.36 onnxscript
# The upstream converted checkpoints contain a model object. Only load the official release weights.
RUN python -c "from pathlib import Path; p=Path('models/experimental.py'); s=p.read_text(); old=\"torch.load(attempt_download(w), map_location='cpu')\"; assert old in s; p.write_text(s.replace(old, \"torch.load(attempt_download(w), map_location='cpu', weights_only=False)\"))"
COPY export_models.py /opt/export_models.py
ENTRYPOINT ["python", "/opt/export_models.py"]
