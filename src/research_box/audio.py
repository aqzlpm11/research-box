"""Identify supported containers without decoding, converting or playing recordings."""
import io
from pathlib import Path
import wave

MIME = {".wav":"audio/wav", ".mp3":"audio/mpeg", ".flac":"audio/flac",
        ".ogg":"audio/ogg", ".opus":"audio/ogg"}


def suffix(name):
    return Path(name).suffix.lower() in MIME


def mp3_frame(data, pos):
    h = data[pos:pos+4]
    if len(h) != 4 or h[0] != 255 or h[1] & 0xe6 != 0xe2:
        return 0
    version, index, rate = (h[1] >> 3) & 3, h[2] >> 4, (h[2] >> 2) & 3
    if version == 1 or index in (0, 15) or rate == 3:
        return 0
    rates = ((0,32,40,48,56,64,80,96,112,128,160,192,224,256,320) if version == 3
             else (0,8,16,24,32,40,48,56,64,80,96,112,128,144,160))
    hz = (44100,48000,32000)[rate] >> (0 if version == 3 else 1 if version == 2 else 2)
    return (144000 if version == 3 else 72000) * rates[index] // hz + ((h[2] >> 1) & 1)


def matches(ext, data):
    if ext == ".wav":
        try:
            if int.from_bytes(data[4:8], "little") + 8 > len(data):
                return False
            with wave.open(io.BytesIO(data)) as wav:
                n = wav.getnframes()
                return (n > 0 and wav.getframerate() > 0 and
                        len(wav.readframes(n)) == n * wav.getsampwidth() * wav.getnchannels())
        except (wave.Error, EOFError, ValueError, OSError):
            return False
    if ext in (".ogg", ".opus"):
        if not data.startswith(b"OggS\x00\x02") or len(data) < 28 or not data[26]:
            return False
        start = 27 + data[26]
        end = start + sum(data[27:start])
        head = data[start:end]
        opus = head.startswith(b"OpusHead") and len(head) >= 19 and head[9] > 0
        vorbis = head.startswith(b"\x01vorbis") and len(head) >= 30 and head[11] > 0
        if not (opus or (ext == ".ogg" and vorbis)):
            return False
        while end + 27 <= len(data) and data.startswith(b"OggS\x00", end):
            last = data[end+5] & 4
            segments = end + 27
            payload = segments + data[end+26]
            end = payload + sum(data[segments:payload])
            if last:
                return end <= len(data)
        return False
    pos = 0
    if data.startswith(b"ID3") and len(data) >= 10:
        for byte in data[6:10]:
            if byte > 127:
                return False
            pos = pos * 128 + byte
        pos += 10
    if ext == ".mp3":
        length = mp3_frame(data, pos)
        second = mp3_frame(data, pos + length)
        return length and second and pos + length + second <= len(data)
    if ext == ".flac" and data.startswith(b"fLaC", pos):
        pos += 4
        if len(data) < pos + 38 or data[pos] & 127 or data[pos+1:pos+4] != b"\0\0\x22":
            return False
        if not int.from_bytes(data[pos+14:pos+17], "big") >> 4:
            return False
        while pos + 4 <= len(data):
            last = data[pos] & 128
            pos += 4 + int.from_bytes(data[pos+1:pos+4], "big")
            if last:
                return pos + 6 < len(data) and data[pos] == 255 and data[pos+1] & 254 == 248
    return False


def identify(name, data):
    ext = Path(name).suffix.lower()
    return MIME[ext] if ext in MIME and matches(ext, data) else None
