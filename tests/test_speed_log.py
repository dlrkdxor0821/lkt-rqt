import csv
import re
import sys
from datetime import datetime
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rqt_home" / "outdoor"))
from speed_log import SpeedLogRecorder  # noqa: E402


def test_three_synchronized_speed_files_with_start_stop_and_stale_gap(tmp_path):
    recorder = SpeedLogRecorder(tmp_path)
    paths = recorder.start()
    assert set(paths) == {"latest", "avg1s", "avg2s"}
    sessions = list(tmp_path.iterdir())
    assert len(sessions) == 1
    session = sessions[0]
    assert re.fullmatch(r"\d{8}-\d{6}", session.name)
    assert {path.name for path in paths.values()} == {
        f"{session.name}-평균.csv",
        f"{session.name}-1초평균.csv",
        f"{session.name}-2초평균.csv",
    }
    assert all(path.parent == session for path in paths.values())

    recorder.sample(0.0)
    recorder.feed(0.0, 1.0)
    recorder.feed(0.5, 3.0)
    recorder.feed(1.2, 5.0)
    recorder.sample(1.2)
    recorder.sample(2.0)
    recorder.stop()

    rows = {kind: list(csv.DictReader(path.open(encoding="utf-8")))
            for kind, path in paths.items()}
    assert len({tuple(row["timestamp_kst"] for row in series)
                for series in rows.values()}) == 1
    for series in rows.values():
        assert [row["event"] for row in series] == ["START", "SAMPLE", "SAMPLE", "SAMPLE", "STOP"]
        assert [row["status"] for row in series] == ["", "NO_DATA", "OK", "STALE", ""]
        assert all(datetime.fromisoformat(row["timestamp_kst"]).utcoffset().total_seconds() == 9 * 3600
                   for row in series)
        assert series[1]["speed_mps"] == ""
        assert series[3]["speed_mps"] == ""

    assert rows["latest"][2]["speed_mps"] == "5.000000"
    assert rows["avg1s"][2]["speed_mps"] == "4.000000"
    assert rows["avg2s"][2]["speed_mps"] == "3.000000"
    assert rows["latest"][2]["speed_kmh"] == "18.000000"
    assert rows["avg1s"][2]["speed_kmh"] == "14.400000"
    assert rows["avg2s"][2]["speed_kmh"] == "10.800000"
