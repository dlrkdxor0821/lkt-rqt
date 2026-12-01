#!/usr/bin/env python3
"""idle_anchor_hold (/tron_idle_anchor_hold) 전용 튜닝 미니 GUI.

표 + yaw 보상 파라미터만 노출. 값 편집 → 노란색(미적용). [적용] 누르면 ros2 param set 후
읽어서 대조 → 초록(적용 확인) / 빨강(실패). 즉 "적용됐는지" 눈으로 확인 가능.
odom_anchor_fallback_enabled 만 콜백 미처리라 param 은 바뀌어도 재기동 후 거동 반영(※표기).

주의: 런타임 param 만 바뀐다(bringup 재기동 시 yaml 값으로 원복). 영속은 yaml 편집+재기동.
"""
import math
import subprocess
import threading

from PyQt5 import QtCore, QtWidgets

NODE = "tron_idle_anchor_hold"

# 그룹 → knob 리스트.
#   double: ("d", label, [param...동일값], lo, hi, step, decimals, is_yaw, live)
#   bool  : ("b", label, param, live)
GROUPS = [
    ("활성", [
        ("b", "enabled", "enabled", True),
        ("b", "yaw_hold_enabled", "yaw_hold_enabled", True),
        ("b", "heading_align_enabled", "heading_align_enabled", True),
        ("b", "odom_anchor_fallback_enabled", "odom_anchor_fallback_enabled", False),
    ]),
    ("위치", [
        ("d", "anchor_engage_m  보상시작[m]",       ["anchor_engage_m"],      0.02, 0.40, 0.01, 2, False, True),
        ("d", "anchor_settle_m  보상완료[m]",       ["anchor_settle_m"],      0.01, 0.20, 0.01, 2, False, True),
        ("d", "max_lateral_error_m  옆오차한계[m]", ["max_lateral_error_m"],  0.0,  0.50, 0.01, 2, False, True),
        ("d", "kp_x  전후 위치 P",                  ["kp_x"],                 0.0,  3.0,  0.05, 2, False, True),
        ("d", "min_hold_speed_forward [m/s]",       ["min_hold_speed_forward"], 0.0, 0.5, 0.01, 2, False, True),
        ("d", "min_hold_speed_reverse [m/s]",       ["min_hold_speed_reverse"], 0.0, 0.5, 0.01, 2, False, True),
        ("d", "max_hold_speed_forward/reverse [m/s]", ["max_hold_speed_forward", "max_hold_speed_reverse"], 0.1, 0.8, 0.01, 2, False, True),
    ]),
    ("yaw 보상", [
        ("d", "yaw_engage_rad  보상시작[rad]",       ["yaw_engage_rad"],       0.01, 0.50, 0.005, 3, True, True),
        ("d", "yaw_settle_rad  보상완료[rad]",       ["yaw_settle_rad"],       0.005, 0.30, 0.005, 3, True, True),
        ("d", "kp_yaw  yaw P게인",                   ["kp_yaw"],               0.0,  2.0,  0.05, 2, False, True),
        ("d", "min_hold_yaw_rate  최소각속도[rad/s]", ["min_hold_yaw_rate"],   0.0,  1.0,  0.05, 2, False, True),
        ("d", "max_hold_yaw_rate  최대각속도[rad/s]", ["max_hold_yaw_rate"],   0.0,  1.5,  0.05, 2, False, True),
        ("d", "yaw_release_rad  보정포기[rad]",      ["yaw_release_rad"],      0.1,  1.5,  0.01, 3, True,  True),
        ("d", "post_yaw_cooldown_sec  재진입금지[s]", ["post_yaw_cooldown_sec"], 0.0, 3.0, 0.1,  2, False, True),
    ]),
    ("odom", [
        ("d", "odom_timeout_sec  [s]",              ["odom_timeout_sec"],     0.1,  3.0,  0.1,  2, False, True),
    ]),
]

STYLE = {
    "clean": "",
    "dirty": "background:#fff3b0;",   # 노랑 = 편집됨, 미적용
    "ok": "background:#c8f0c8;",       # 초록 = 적용·확인됨
    "fail": "background:#f3c6c6;",     # 빨강 = 실패
}


def _run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def param_get(param):
    ok, out = _run(["ros2", "param", "get", f"/{NODE}", param])
    if ok and "value is:" in out:
        tail = out.split("value is:")[-1].strip()
        if tail in ("True", "False"):
            return tail == "True"
        try:
            return float(tail)
        except ValueError:
            return None
    return None


def param_set(param, val):
    sval = ("true" if val else "false") if isinstance(val, bool) else f"{val}"
    return _run(["ros2", "param", "set", f"/{NODE}", param, sval])


def _eq(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    try:
        return abs(float(a) - float(b)) <= 1e-6
    except (TypeError, ValueError):
        return False


class Knob(QtCore.QObject):
    edited = QtCore.pyqtSignal(int)  # idx — 사용자 편집(미적용)

    def __init__(self, idx, kind, params, is_yaw=False, live=True,
                 lo=0.0, hi=1.0, step=0.01, decimals=2):
        super().__init__()
        self.idx = idx
        self.kind = kind
        self.params = params if isinstance(params, list) else [params]
        self.is_yaw = is_yaw
        self.live = live
        self._loading = False
        if kind == "d":
            self.w = QtWidgets.QDoubleSpinBox()
            self.w.setRange(lo, hi)
            self.w.setSingleStep(step)
            self.w.setDecimals(decimals)
            self.w.setMinimumWidth(110)
            self.w.setEnabled(live)
            self.w.valueChanged.connect(self._on_changed)
            self.deg = QtWidgets.QLabel("")
            self.deg.setMinimumWidth(55)
            self.deg.setStyleSheet("color:#888;")
        else:
            self.w = QtWidgets.QCheckBox()
            self.w.stateChanged.connect(self._on_changed)
            self.deg = QtWidgets.QLabel("" if live else "재기동")
            self.deg.setStyleSheet("" if live else "color:#c80;")

    def value(self):
        return self.w.value() if self.kind == "d" else self.w.isChecked()

    def _on_changed(self, _v):
        if self.kind == "d" and self.is_yaw:
            self.deg.setText(f"{math.degrees(self.w.value()):.1f}°")
        if not self._loading:
            self.set_state("dirty")
            self.edited.emit(self.idx)

    def set_value_quiet(self, v):
        self._loading = True
        if self.kind == "d":
            self.w.setValue(float(v))
            if self.is_yaw:
                self.deg.setText(f"{math.degrees(self.w.value()):.1f}°")
        else:
            self.w.setChecked(bool(v))
        self._loading = False
        self.set_state("clean")

    def set_state(self, state):
        self.w.setStyleSheet(STYLE.get(state, ""))


class Win(QtWidgets.QWidget):
    _status = QtCore.pyqtSignal(str, str)        # msg, color
    _loaded = QtCore.pyqtSignal(int, object)      # idx, value
    _applied = QtCore.pyqtSignal(int, str)        # idx, state(ok/fail)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"idle_anchor_hold 튜너  (/{NODE})")
        self.knobs = []
        root = QtWidgets.QVBoxLayout(self)

        top = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("편집→노랑 · [적용]→set+확인→초록/빨강")
        title.setStyleSheet("font-weight:bold;")
        self.btn_reload = QtWidgets.QPushButton("로봇값 불러오기")
        self.btn_apply = QtWidgets.QPushButton("적용")
        self.btn_apply.setStyleSheet("font-weight:bold; padding:4px 14px;")
        self.btn_reload.clicked.connect(self.reload_all)
        self.btn_apply.clicked.connect(self.apply_dirty)
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.btn_reload)
        top.addWidget(self.btn_apply)
        root.addLayout(top)

        idx = 0
        for gname, items in GROUPS:
            box = QtWidgets.QGroupBox(gname)
            grid = QtWidgets.QGridLayout(box)
            for r, knob_def in enumerate(items):
                if knob_def[0] == "b":
                    _, label, param, live = knob_def
                    k = Knob(idx, "b", param, live=live)
                else:
                    _, label, params, lo, hi, step, dec, is_yaw, live = knob_def
                    k = Knob(idx, "d", params, is_yaw=is_yaw, live=live,
                             lo=lo, hi=hi, step=step, decimals=dec)
                k.edited.connect(self._on_edit)
                self.knobs.append(k)
                lbl = QtWidgets.QLabel(label)
                lbl.setMinimumWidth(230)
                grid.addWidget(lbl, r, 0)
                grid.addWidget(k.w, r, 1)
                grid.addWidget(k.deg, r, 2)
                idx += 1
            root.addWidget(box)

        self.lbl = QtWidgets.QLabel("준비됨")
        root.addWidget(self.lbl)
        self._status.connect(self._show_status)
        self._loaded.connect(lambda i, v: self.knobs[i].set_value_quiet(v))
        self._applied.connect(lambda i, s: self.knobs[i].set_state(s))
        self.reload_all()

    def _show_status(self, msg, color):
        self.lbl.setStyleSheet(f"color:{color};")
        self.lbl.setText(msg)

    def _on_edit(self, _idx):
        n = sum(1 for k in self.knobs if k.w.styleSheet() == STYLE["dirty"])
        self._show_status(f"미적용 {n}개 — [적용] 누르세요", "#c80")

    def reload_all(self):
        self._show_status("불러오는 중…", "#888")

        def work():
            got = 0
            for k in self.knobs:
                v = param_get(k.params[0])
                if v is not None:
                    self._loaded.emit(k.idx, v)
                    got += 1
            self._status.emit(f"로봇값 {got}/{len(self.knobs)} 불러옴", "#2a2")

        threading.Thread(target=work, daemon=True).start()

    def apply_dirty(self):
        # 메인 스레드서 dirty knob 스냅샷
        pending = [(k.idx, list(k.params), k.value())
                   for k in self.knobs if k.w.styleSheet() == STYLE["dirty"]]
        if not pending:
            self._show_status("변경된 값 없음", "#888")
            return
        self._show_status(f"적용 중… ({len(pending)}개)", "#888")

        def work():
            ok_n = fail_n = 0
            fails = []
            for idx, params, val in pending:
                good = True
                for p in params:
                    sok, _ = param_set(p, val)
                    if not sok:
                        good = False
                        break
                if good:  # set 후 읽어서 대조(=적용 확인)
                    good = all(_eq(param_get(p), val) for p in params)
                self._applied.emit(idx, "ok" if good else "fail")
                if good:
                    ok_n += 1
                else:
                    fail_n += 1
                    fails.append(params[0])
            if fail_n == 0:
                self._status.emit(f"적용·확인 완료 {ok_n}개 (초록)", "#2a2")
            else:
                self._status.emit(f"적용 {ok_n} / 실패 {fail_n}: {', '.join(fails)}", "#c22")

        threading.Thread(target=work, daemon=True).start()


def main():
    app = QtWidgets.QApplication([])
    w = Win()
    w.resize(560, 640)
    w.show()
    app.exec_()


if __name__ == "__main__":
    main()
