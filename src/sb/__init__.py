import os

# onnxruntime, which faster-whisper uses to find speech, reports usage to Microsoft unless it is told not to
# before it loads. tests/network.sh is what caught it.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ.setdefault("HF_HUB_VERBOSITY", "error")  # `sb init` needs no Hugging Face account
