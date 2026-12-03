"""Lightweight endpointing on short mono PCM blocks."""

from array import array
from math import sqrt


class SpeechEndpoint:
    def __init__(self, sample_rate, *, silence=0.65, threshold=320):
        self.sample_rate = sample_rate
        self.silence = silence
        self.threshold = threshold
        self.level = 0.0
        self.voiced = 0.0
        self.quiet = 0.0

    def accept(self, pcm):
        samples = array("h", pcm)
        if not samples:
            return False
        duration = len(samples) / self.sample_rate
        rms = sqrt(sum(sample * sample for sample in samples) / len(samples))
        self.level = min(1.0, rms / 3600)
        if rms >= self.threshold:
            self.voiced += duration
            self.quiet = 0.0
        else:
            self.quiet += duration
        return self.voiced >= 0.15 and self.quiet >= self.silence
