# Root entrypoint for RunPod's GitHub deploy pre-check.
# The real worker lives in worker/handler.py (copied by the Dockerfile).
# This shim only makes runpod.serverless.start() discoverable at the repo
# root and is not used by the image.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'worker'))

import runpod
import handler as worker

if __name__ == '__main__':
    runpod.serverless.start({'handler': worker.handler})
