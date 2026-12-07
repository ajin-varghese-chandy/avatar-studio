# Root-level Dockerfile so RunPod's GitHub source can find it.
# The worker image is normally built with: docker build -f worker/Dockerfile ./worker
FROM nvidia/cuda:12.8.1-cudnn-runtime-ubuntu24.04
ARG FACEFUSION_TAG=3.4.0
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_BREAK_SYSTEM_PACKAGES=1
RUN apt-get update && apt-get install -y python3 python3-pip git ffmpeg libgl1 libglib2.0-0 ca-certificates && rm -rf /var/lib/apt/lists/*
RUN ln -sf /usr/bin/pip3 /usr/local/bin/pip
RUN git clone --depth 1 --branch ${FACEFUSION_TAG} https://github.com/facefusion/facefusion.git /opt/facefusion
WORKDIR /opt/facefusion
RUN python3 install.py --onnxruntime cuda --skip-conda
RUN pip install --no-cache-dir runpod requests opencv-contrib-python-headless==4.12.0.88
COPY worker/handler.py /opt/facefusion/handler.py
CMD ["python3","-u","handler.py"]
