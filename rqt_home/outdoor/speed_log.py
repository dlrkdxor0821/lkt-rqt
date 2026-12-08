"""Write synchronized speed samples to three CSV files."""

import csv
import math
import os
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


RATE_HZ = 15
STALE_S = 0.5
KST = ZoneInfo("Asia/Seoul")
KINDS = ("avg2s", "latest", "avg1s")
FILE_LABELS = {"latest": "평균", "avg1s": "1초평균", "avg2s": "2초평균"}
HEADER = ("timestamp_kst", "event", "status", "speed_mps", "speed_kmh")


class SpeedLogRecorder:
    def __init__(self, directory, owner=None):
        self.directory = Path(directory)
        self.owner = owner
        self.files = {}
        self.writers = {}
        self.paths = {}
        self.session_dir = None
        self.samples = deque()
        self.latest = None
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.sampler = None
        self.error = None

    @property
    def recording(self):
        return bool(self.files)

    def _timestamp(self):
        return datetime.now(KST).isoformat(timespec="milliseconds")

    def _write(self, event, status="", values=None):
        stamp = self._timestamp()
        values = values or {}
        for kind in KINDS:
            speed = values.get(kind)
            self.writers[kind].writerow((
                stamp, event, status,
                "" if speed is None else f"{speed:.6f}",
                "" if speed is None else f"{speed * 3.6:.6f}",
            ))
            self.files[kind].flush()

    def start(self):
        if self.recording:
            raise RuntimeError("already recording")
        self.directory.mkdir(parents=True, exist_ok=True)
        session = datetime.now(KST).strftime("%Y%m%d-%H%M%S")
        self.paths = {}
        self.session_dir = self.directory / session
        created_session_dir = False
        self.error = None
        with self.lock:
            self.samples.clear()
            self.latest = None
        try:
            self.session_dir.mkdir()
            created_session_dir = True
            for kind in KINDS:
                path = self.session_dir / f"{session}-{FILE_LABELS[kind]}.csv"
                file = path.open("x", newline="", encoding="utf-8")
                self.files[kind] = file
                self.paths[kind] = path
                writer = csv.writer(file)
                self.writers[kind] = writer
                writer.writerow(HEADER)
            self._write("START")
            if self.owner is not None:
                for path in self.paths.values():
                    os.chown(path, *self.owner)
                os.chown(self.session_dir, *self.owner)
        except Exception:
            for file in self.files.values():
                file.close()
            for path in self.paths.values():
                path.unlink(missing_ok=True)
            if created_session_dir:
                self.session_dir.rmdir()
            self.files.clear()
            self.writers.clear()
            self.paths.clear()
            self.session_dir = None
            raise
        return dict(self.paths)

    def start_sampling(self):
        if not self.recording or self.sampler is not None:
            raise RuntimeError("recording is not ready")
        self.stop_event.clear()
        self.sampler = threading.Thread(target=self._sample_loop, daemon=True)
        self.sampler.start()

    def _sample_loop(self):
        next_tick = time.monotonic() + 1.0 / RATE_HZ
        while not self.stop_event.wait(max(0.0, next_tick - time.monotonic())):
            try:
                self.sample(time.monotonic())
            except Exception as exc:
                self.error = exc
                self.stop_event.set()
                break
            next_tick += 1.0 / RATE_HZ
            if next_tick <= time.monotonic():
                next_tick = time.monotonic() + 1.0 / RATE_HZ

    def feed(self, received_at, speed):
        if not self.recording:
            return
        with self.lock:
            self.latest = (received_at, speed)
            if math.isfinite(speed):
                self.samples.append((received_at, speed))

    def sample(self, now):
        if not self.recording:
            return
        with self.lock:
            while self.samples and self.samples[0][0] < now - 2.0:
                self.samples.popleft()
            latest = self.latest
            one_second = [value for stamp, value in self.samples if stamp >= now - 1.0]
            two_seconds = [value for _, value in self.samples]
        if latest is None:
            self._write("SAMPLE", "NO_DATA")
            return
        received_at, speed = latest
        if now - received_at > STALE_S:
            self._write("SAMPLE", "STALE")
            return
        if not math.isfinite(speed):
            self._write("SAMPLE", "INVALID")
            return
        self._write("SAMPLE", "OK", {
            "latest": speed,
            "avg1s": sum(one_second) / len(one_second),
            "avg2s": sum(two_seconds) / len(two_seconds),
        })

    def stop(self):
        if not self.recording:
            return
        self.stop_event.set()
        if self.sampler is not None:
            self.sampler.join()
            self.sampler = None
        try:
            self._write("STOP")
        finally:
            for file in self.files.values():
                file.close()
            self.files.clear()
            self.writers.clear()
            with self.lock:
                self.samples.clear()
                self.latest = None
