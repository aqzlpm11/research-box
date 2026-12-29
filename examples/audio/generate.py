"""Run with an empty output folder to create two synthetic, quiet PCM tones."""
import math
from pathlib import Path
import struct
import sys
import wave


def generate(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for hz in (440, 660):
        path = folder / f"{hz}.wav"
        with path.open("xb") as stream, wave.open(stream, "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", ""))
            out.writeframes(b"".join(struct.pack("<h", round(500 * math.sin(math.tau * hz * t / 16000)))
                                     for t in range(64000)))


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
