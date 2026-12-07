"""Speed preset selection and read-only monitoring of the three parameter servers."""

from python_qt_binding.QtCore import QSignalBlocker, Signal
from python_qt_binding.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget
from rcl_interfaces.srv import GetParameters
from rclpy.parameter import parameter_value_to_python

from speed_fields import CONTROLLER
from speed_presets import OPTIONAL_CONTROLLER_FIELDS, OPTIONAL_GOVERNOR_FIELDS, PRESET_FIELDS, list_presets, load_preset


class SpeedPresetPanel(QWidget):
    staging = Signal()

    def __init__(self, targets, changed):
        super().__init__()
        self.targets = targets
        self.changed = changed
        self.files = {}
        self.combo = QComboBox()
        self.combo.setObjectName('speedPresetSelector')
        self.combo.addItem('프리셋 선택')
        self.combo.setToolTip('프리셋에 지정된 값만 편집합니다. 저장은 노드별 런타임 변경이며 재시작 시 유지되지 않습니다.')
        self.combo.model().item(0).setEnabled(False)
        for name in list_presets():
            try:
                # Stage and match only the listed fields. Inherited defaults are for offline diffs.
                self.files[name] = load_preset(name, inherit_default=False)
            except (OSError, ValueError) as error:
                self.combo.addItem(name)
                item = self.combo.model().item(self.combo.count() - 1)
                item.setEnabled(False)
                item.setToolTip(str(error))
            else:
                self.combo.addItem(name, name)
        self.read_groups = [(node, fields) for node, fields in PRESET_FIELDS.items()]
        # Query optional keys separately: an undeclared key can empty a Humble response.
        self.optional_fields = {CONTROLLER: OPTIONAL_CONTROLLER_FIELDS,
                                '/navigation_safety_governor': OPTIONAL_GOVERNOR_FIELDS}
        for node, fields in self.optional_fields.items():
            for key in fields:
                if any(key in values.get(node, {}) for values in self.files.values()):
                    self.read_groups.append((node, (key,)))
        self.status = QLabel('현재 적용 · 확인 대기')
        self.status.setObjectName('activeSpeedPreset')
        self.status.setWordWrap(True)
        self.status.setToolTip('로봇의 프리셋 파일에 지정된 값을 비교합니다. 값이 같은 파일은 이 창에서 저장을 확인한 경우에만 하나로 표시합니다.')
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(QLabel('속도 프리셋'))
        line.addWidget(self.combo)
        line.addWidget(self.status, 1)
        self.selected = None
        self.pending_rows = []
        self.applying = False
        self.confirming = None
        self.confirmed = None
        self.requests = {}
        self.next_check = 0
        self.combo.currentIndexChanged.connect(self.select)

    @property
    def selected_values(self):
        return self.files.get(self.selected, {})

    def select(self, index):
        previous = self.selected_values
        self.selected = self.combo.itemData(index)
        for node, values in previous.items():
            for name in values.keys() - self.selected_values.get(node, {}).keys():
                row = self.targets[node].rows[name]
                if row.dirty and row.value() == values[name]:
                    row.display(row.loaded)
        self.pending_rows.clear()
        if self.selected:
            self.staging.emit()
            for node, values in self.files[self.selected].items():
                for name, value in values.items():
                    row = self.targets[node].rows[name]
                    row.display(value)
                    if row.loaded is None:
                        self.pending_rows.append((row, value))
        self.changed()

    def ready(self):
        return all(self.targets[node].reader.service_is_ready()
                   and self.targets[node].writer.service_is_ready()
                   and all(self.targets[node].rows[key].loaded is not None for key in fields)
                   for node, fields in self.selected_values.items())

    def reset_selection(self):
        self.selected = None
        self.pending_rows.clear()
        with QSignalBlocker(self.combo):
            self.combo.setCurrentIndex(0)

    def refresh(self):
        self.combo.setEnabled(not self.applying and
                              all(self.targets[n].job is None for n in PRESET_FIELDS))
        for row, value in self.pending_rows[:]:
            if row.loaded is not None:
                row.display(value)
                self.pending_rows.remove((row, value))

    def finish_save(self):
        nodes = self.selected_values
        if self.applying and all(self.targets[n].job is None for n in nodes):
            self.applying = False
            if all(not self.targets[n].failed for n in nodes):
                self.confirming = self.selected
                self.reset_selection()
            self.cancel_requests()
            self.next_check = 0

    def cancel_requests(self):
        for future in self.requests.values():
            if not future.done():
                future.cancel()
        self.requests.clear()

    def poll(self, now):
        if not self.requests:
            if now < self.next_check or self.applying:
                return
            self.next_check = now + 2.5
            try:
                for name, fields in self.read_groups:
                    reader = self.targets[name].reader
                    if not reader.service_is_ready():
                        raise RuntimeError
                    self.requests[name, tuple(fields)] = reader.call_async(GetParameters.Request(names=list(fields)))
            except Exception:
                self.cancel_requests()
                self.status.setText('현재 적용 · 확인 대기')
                return
            self.deadline = now + 2
        if not all(f.done() for f in self.requests.values()):
            if now < self.deadline:
                return
            self.cancel_requests()
            self.status.setText('현재 적용 · 확인 대기')
            return
        observed = {}
        try:
            for (node, fields), future in self.requests.items():
                values = [parameter_value_to_python(v) for v in future.result().values]
                if len(fields) == 1 and fields[0] in self.optional_fields.get(node, {}):
                    if len(values) == 1 and type(values[0]) is self.optional_fields[node][fields[0]].kind:
                        observed.setdefault(node, {}).update(zip(fields, values))
                    continue
                if len(values) != len(fields) or any(type(v) is not PRESET_FIELDS[node][key].kind
                                                     for key, v in zip(fields, values)):
                    raise ValueError
                observed[node] = dict(zip(fields, values))
        except Exception:
            self.status.setText('현재 적용 · 확인 대기')
        else:
            matches = [name for name, values in self.files.items()
                       if all(params.items() <= observed[node].items() for node, params in values.items())]
            if self.confirming in matches:
                self.confirmed = self.confirming
            self.confirming = None
            if self.confirmed not in matches:
                self.confirmed = None
            if self.confirmed:
                description = self.confirmed
            elif len(matches) > 1:
                description = '동일값 · ' + ', '.join(matches)
            else:
                description = matches[0] if matches else '직접 설정'
            self.status.setText('현재 적용 · ' + description)
        self.cancel_requests()
