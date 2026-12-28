"""Persistent, validated timestamp checkpoints for faster repeated VCD windows.

The sidecar is a disposable cache. It never changes the source VCD and is
ignored whenever its source fingerprint or schema does not match.
"""
import hashlib
import json
import os
import tempfile

INDEX_VERSION = 1
FINGERPRINT_BYTES = 4096


def _fingerprint(path):
    stat = os.stat(path)
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        digest.update(stream.read(FINGERPRINT_BYTES))
        if stat.st_size > FINGERPRINT_BYTES:
            stream.seek(max(0, stat.st_size - FINGERPRINT_BYTES))
            digest.update(stream.read(FINGERPRINT_BYTES))
    return {
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "edge_sha256": digest.hexdigest(),
    }


def capture_checkpoint(time, offset, line, prior_time, signals):
    """Capture the state immediately before the timestamp at *offset*."""
    states = {}
    for code, signal in signals.items():
        stats = signal["stats"]
        value = stats["previous_value"]
        if value is not None:
            states[code] = [value, stats["previous_time"]]
    return {
        "time": time,
        "offset": offset,
        "line": line,
        "prior_time": prior_time,
        "states": states,
    }


def load_index(source_path, index_path):
    """Return a valid sidecar or None; malformed caches are safe cache misses."""
    try:
        with open(index_path, "r", encoding="utf-8") as stream:
            data = json.load(stream)
        # JSON permits scalar and array roots; only object-shaped sidecars\n        # can contain the version/source/checkpoint fields expected below.\n        if not isinstance(data, dict):\n            return None\n        if data.get("version") != INDEX_VERSION:
            return None
        if data.get("source") != _fingerprint(source_path):
            return None
        checkpoints = data.get("checkpoints")
        if not isinstance(checkpoints, list):
            return None
        previous = -1
        source_size = data["source"]["size"]
        for item in checkpoints:
            if (not isinstance(item, dict) or
                    not isinstance(item.get("time"), int) or
                    not isinstance(item.get("offset"), int) or
                    not isinstance(item.get("line"), int) or
                    not isinstance(item.get("prior_time"), int) or
                    not isinstance(item.get("states"), dict)):
                return None
            if item["time"] < previous or not 0 <= item["offset"] < source_size:
                return None
            previous = item["time"]
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_index(source_path, index_path, checkpoints, interval):
    """Atomically write a sidecar so interrupted writes never poison reuse."""
    payload = {
        "version": INDEX_VERSION,
        "source": _fingerprint(source_path),
        "checkpoint_interval": interval,
        "checkpoints": checkpoints,
    }
    directory = os.path.dirname(os.path.abspath(index_path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".vcdidx-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, index_path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def nearest_checkpoint(index_data, start_time):
    """Find the latest checkpoint not after the requested window start."""
    checkpoints = index_data["checkpoints"]
    low, high = 0, len(checkpoints)
    while low < high:
        middle = (low + high) // 2
        if checkpoints[middle]["time"] < start_time:
            low = middle + 1
        else:
            high = middle
    return checkpoints[low - 1] if low else None
