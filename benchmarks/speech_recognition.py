"""Compare installed Vosk and whisper.cpp on local WAV fixtures with known text."""

import argparse
import json
import re
import statistics
import subprocess
import tempfile
import time
import wave
from array import array
from pathlib import Path
from threading import Event

from app.voice.model_setup import MODELS, NAME
from app.voice.providers import VoskSpeechToText


RATE = 16000


def mono_pcm(path):
    with wave.open(str(path), "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise ValueError("Use 16-bit mono WAV files.")
        samples = array("h", wav.readframes(wav.getnframes()))
        rate = wav.getframerate()
    if rate != RATE:
        step = rate / RATE
        resampled = array("h")
        for target in range(int((len(samples) - 1) / step)):
            index = int(target * step)
            weight = target * step - index
            resampled.append(round(samples[index] * (1 - weight) + samples[index + 1] * weight))
        samples = resampled
    return samples.tobytes()


def word_errors(reference, transcript):
    expected = re.findall(r"[a-z0-9']+", reference.casefold())
    observed = re.findall(r"[a-z0-9']+", transcript.casefold())
    row = list(range(len(observed) + 1))
    for index, word in enumerate(expected, 1):
        next_row = [index]
        for offset, spoken in enumerate(observed, 1):
            next_row.append(min(next_row[-1] + 1, row[offset] + 1, row[offset - 1] + (word != spoken)))
        row = next_row
    return row[-1], len(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True, help="JSON array of {file, group, transcript} records")
    parser.add_argument("--whisper", type=Path, required=True)
    parser.add_argument("--whisper-model", type=Path, required=True)
    parser.add_argument("--vosk-model", type=Path, default=MODELS / NAME)
    args = parser.parse_args()

    vosk = VoskSpeechToText(args.vosk_model)
    scores = {}
    with tempfile.TemporaryDirectory(prefix="sirius-asr-benchmark-") as folder:
        converted = Path(folder) / "sample.wav"
        for entry in json.loads(args.cases.read_text(encoding="utf-8")):
            pcm = mono_pcm(args.cases.parent / entry["file"])
            with wave.open(str(converted), "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                wav.writeframes(pcm)
            start = time.perf_counter()
            decoded = vosk.transcribe(pcm, 30, Event())
            vosk_time = time.perf_counter() - start
            start = time.perf_counter()
            result = subprocess.run(
                [str(args.whisper.resolve()), "-m", str(args.whisper_model.resolve()), "-f", str(converted),
                 "-l", "en", "-t", "2", "-ng", "-nt", "-np"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, check=True,
            )
            whisper_time = time.perf_counter() - start
            for name, hypothesis, elapsed in (("Vosk", decoded, vosk_time),
                                               ("Whisper", result.stdout.strip(), whisper_time)):
                errors, words = word_errors(entry["transcript"], hypothesis)
                key = entry["group"], name
                scores.setdefault(key, []).append((errors, words, elapsed))
                print(f"{entry['file']} {name}: {errors}/{words} word errors in {elapsed:.3f}s", flush=True)

    for (group, name), trials in sorted(scores.items()):
        errors, words, elapsed = zip(*trials)
        print(f"{group} {name}: {sum(errors)}/{sum(words)} word errors, {statistics.median(elapsed):.3f}s median")


if __name__ == "__main__":
    main()
