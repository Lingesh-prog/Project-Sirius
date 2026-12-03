"""Run in the separately installed Piper environment and return bounded PCM."""

import json
import struct
import sys
from pathlib import Path


MAX_PCM = 2_700_000


def main(path):
    from onnxruntime import InferenceSession, SessionOptions
    from piper import PiperVoice
    from piper.config import PiperConfig, SynthesisConfig

    options = SessionOptions()
    options.intra_op_num_threads = 2
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    metadata = json.loads(path.with_suffix(".onnx.json").read_text(encoding="utf-8"))
    session = InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    voice = PiperVoice(session, PiperConfig.from_dict(metadata), use_tashkeel=False)
    for request in sys.stdin.buffer:
        pcm = bytearray()
        try:
            text, speaker, speed, volume = json.loads(request)
            settings = SynthesisConfig(speaker_id=speaker, length_scale=1 / speed, volume=volume)
            for chunk in voice.synthesize(text, settings):
                if chunk.sample_rate != 22050 or chunk.sample_width != 2 or chunk.sample_channels != 1:
                    raise ValueError("Unsupported voice format.")
                pcm.extend(chunk.audio_int16_bytes)
                if len(pcm) > MAX_PCM:
                    raise ValueError("Audio exceeded the output limit.")
        except Exception:
            pcm.clear()
        sys.stdout.buffer.write(struct.pack("<I", len(pcm)))
        sys.stdout.buffer.write(pcm)
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    # The parent starts the base interpreter directly so stopping it also stops inference.
    # Only the separately installed Piper packages are added to its isolated import path.
    sys.path.append(sys.argv[2])
    main(Path(sys.argv[1]))
