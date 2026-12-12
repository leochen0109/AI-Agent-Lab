"""Process-wide pacing for image/video submissions. Polling does not consume tokens."""
import threading
import time

_lock = threading.Lock()
_next = {}


def acquire(model, settings):
    rpm = float((settings.get("model_rpm") or {}).get(model, 0))
    if rpm <= 0:
        return
    # Capacity one prevents a burst after idle time.
    while True:
        with _lock:
            now = time.monotonic()
            wait = _next.get(model, 0) - now
            if wait <= 0:
                _next[model] = now + 60 / rpm
                return
        time.sleep(wait)


def feedback(model, response):
    if response.status_code == 429:
        try:
            seconds = float(getattr(response,"headers",{}).get("Retry-After", 15))
        except (TypeError, ValueError):
            seconds = 15
        with _lock:
            _next[model] = max(_next.get(model,0), time.monotonic()+seconds)
