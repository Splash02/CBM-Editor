import json
import math
import os
import sys
import threading
from pathlib import Path

class AudioError(RuntimeError):
    pass

class PlaybackClock:
    def __init__(self):
        self.reset(0.0, 0.0)

    def reset(self, position_ms, now):
        self.position_ms = float(position_ms)
        self.last_tick = float(now)
        self.last_raw_ms = float(position_ms)
        self.last_raw_tick = float(now)

    def advance(self, raw_position_ms, now, speed):
        elapsed_ms = max(0.0, (now - self.last_tick) * 1000.0)
        advance_ms = elapsed_ms * speed
        position_ms = self.position_ms + advance_ms
        if raw_position_ms != self.last_raw_ms:
            observation_ms = max(0.0, (now - self.last_raw_tick) * 1000.0)
            weight = -math.expm1(-observation_ms / 200.0)
            correction_ms = (raw_position_ms - position_ms) * weight
            limit_ms = advance_ms * 0.1
            position_ms += max(-limit_ms, min(limit_ms, correction_ms))
            self.last_raw_ms = raw_position_ms
            self.last_raw_tick = now
        position_ms = min(position_ms, raw_position_ms + 50.0 * speed)
        self.position_ms = max(self.position_ms, position_ms)
        self.last_tick = now
        return self.position_ms

def audio_config_path():
    if sys.platform.startswith("win"):
        roaming = os.environ.get("APPDATA")
        root = Path(roaming).parent / "LocalLow" if roaming else Path.home() / "AppData/LocalLow"
    else:
        configured = Path(os.environ.get("XDG_CONFIG_HOME", "")).expanduser()
        root = configured if configured.is_absolute() else Path.home() / ".config"
    return root / "CBM_Editor/ChartEditorResources/editor_config.json"

def saved_audio_backend():
    default_backend = "BASS"
    try:
        data = json.loads(audio_config_path().read_text(encoding="utf-8"))
        backend = data.get("settings", {}).get("audio_backend", default_backend)
    except (OSError, ValueError, AttributeError):
        return default_backend
    return backend if backend in ("BASS", "FMOD") else default_backend

_engine = None
_engine_lock = threading.Lock()

def get_audio_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            backend = saved_audio_backend()
            if backend == "FMOD":
                from .fmod_audio import FmodAudioEngine
                candidate = FmodAudioEngine()
            else:
                from .bass_audio import BassAudioEngine
                candidate = BassAudioEngine()
            try:
                candidate.initialize()
            except Exception:
                candidate.shutdown()
                raise
            _engine = candidate
        return _engine

def shutdown_audio_engine():
    global _engine
    with _engine_lock:
        if _engine is not None:
            _engine.shutdown()
            _engine = None
