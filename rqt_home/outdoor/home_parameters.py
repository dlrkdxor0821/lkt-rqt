"""Save and restore fullstack editor drafts as ROS parameter YAML in the host home."""
import os
from pathlib import Path
import tempfile

import yaml
from python_qt_binding.QtCore import Qt
from python_qt_binding.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget,
)

from speed_presets import _field_value, _PresetLoader


class HomeParameters(QWidget):
    def __init__(self, targets, clear_preset, changed, selected_values=None):
        super().__init__()
        self.targets = targets
        self.clear_preset = clear_preset
        self.changed = changed
        self.selected_values = selected_values or (lambda: {})
        self.directory = Path(os.environ.get('LKT_PARAMETER_HOME') or Path.home() / 'lkt-rqt/params')
        self.host_directory = os.environ.get('LKT_HOST_PARAMETER_HOME') or str(self.directory)
        self.rows = {
            (node, name): row for node, target in targets.items()
            for name, row in target.rows.items() if row.spec.editable
        }
        self.pending = {}
        self.save_button = QPushButton('홈에 저장')
        self.save_button.setObjectName('saveHomeButton')
        self.save_button.setToolTip(f'편집값을 로컬 YAML 파일로 저장합니다.\n{self.host_directory}')
        self.load_button = QPushButton('홈에서 불러오기')
        self.load_button.setObjectName('loadHomeButton')
        self.load_button.setToolTip(f'YAML 값을 화면에 불러옵니다. 로봇 적용은 저장을 누르세요.\n{self.host_directory}')
        self.status = QLabel()
        self.status.setObjectName('homeParametersStatus')
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.save_button)
        line.addWidget(self.load_button)
        line.addWidget(self.status, 1)
        self.save_button.clicked.connect(self.choose_save)
        self.load_button.clicked.connect(self.choose_load)
        self.refresh()

    def clear_pending(self, keys_by_node=None):
        previous = len(self.pending)
        for key in list(self.pending):
            if keys_by_node is not None and key[1] not in keys_by_node.get(key[0], {}):
                continue
            del self.pending[key]
            row = self.rows[key]
            if row.loaded is None:
                row.indicator.setText('미수신')
        if previous != len(self.pending):
            self.cancelled_pending += previous - len(self.pending)
            self._load_status()

    def refresh(self):
        for key, value in list(self.pending.items()):
            row = self.rows[key]
            if self.targets[key[0]].job is None and row.loaded is not None:
                row.display(value)
                del self.pending[key]
                self._load_status()
        available = bool(self.pending or self.selected_values()) or any(
            row.loaded is not None for row in self.rows.values())
        self.save_button.setEnabled(available)

    def _path(self, path):
        directory = self.directory.expanduser().resolve()
        path = (directory / path).resolve()
        if not path.is_relative_to(directory) or path.suffix.lower() not in ('.yaml', '.yml'):
            raise ValueError(f'{self.host_directory} 안의 YAML 파일을 선택하세요.')
        return path

    def _report(self, message, omitted):
        self.status.setText(message)
        self.status.setToolTip('\n'.join(f'{node} · {name}' for node, name in sorted(omitted)))

    def save_to(self, path, *, overwrite=False):
        path = self._path(path)
        selected = self.selected_values()
        document = {}
        omitted = []
        for key, row in self.rows.items():
            node, name = key
            if key in self.pending:
                value = self.pending[key]
            elif row.loaded is not None:
                value = row.value()
            elif name in selected.get(node, {}):
                value = selected[node][name]
            else:
                omitted.append(key)
                continue
            params = document.setdefault(node, {'ros__parameters': {}})['ros__parameters']
            params[name] = _field_value(row.spec, value)
        if not document:
            raise ValueError('저장할 파라미터 값을 아직 받지 못했습니다.')
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.fullstack-', delete=False) as stream:
            temporary = Path(stream.name)
            try:
                yaml.safe_dump(document, stream, allow_unicode=True, sort_keys=False)
                stream.flush()
                if os.geteuid() == 0:
                    owner = path.parent.stat()
                    os.fchown(stream.fileno(), owner.st_uid, owner.st_gid)
                os.fsync(stream.fileno())
                if overwrite:
                    os.replace(temporary, path)
                else:
                    os.link(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        count = len(self.rows) - len(omitted)
        self._report(f'{path.name} · 파일 저장 {count}/{len(self.rows)}개 · 제외 {len(omitted)}개', omitted)
        return count

    def load_from(self, path):
        path = self._path(path)
        try:
            with path.open(encoding='utf-8') as stream:
                document = yaml.load(stream, Loader=_PresetLoader)
        except yaml.YAMLError as error:
            raise ValueError(f'YAML 형식 오류 · {error}') from error
        if not isinstance(document, dict) or not document:
            raise ValueError('ROS 노드별 파라미터 매핑이 필요합니다.')
        values = {}
        for node, entry in document.items():
            if node not in self.targets:
                raise ValueError(f'알 수 없는 노드 · {node}')
            if not isinstance(entry, dict) or set(entry) != {'ros__parameters'}:
                raise ValueError(f'{node}의 ros__parameters 매핑을 확인하세요.')
            params = entry['ros__parameters']
            if not isinstance(params, dict) or not params:
                raise ValueError(f'{node}의 파라미터가 비어 있거나 형식이 잘못되었습니다.')
            for name, value in params.items():
                key = (node, name)
                if key not in self.rows:
                    raise ValueError(f'지원하지 않는 파라미터 · {node} · {name}')
                values[key] = _field_value(self.rows[key].spec, value)

        selected = self.selected_values()
        if any(name in selected.get(node, {}) for node, name in values):
            # Replacing a speed preset also removes untouched staged values
            # that the incoming partial file does not specify.
            for node, params in selected.items():
                for name, old_draft in params.items():
                    row = self.rows[node, name]
                    if (node, name) not in values and row.dirty and row.value() == old_draft:
                        row.display(row.loaded)
            self.clear_preset()
        omitted_pending = len(self.pending.keys() - values.keys())
        self.clear_pending()
        self.cancelled_pending = omitted_pending
        self.loaded_name = path.name
        self.omitted = self.rows.keys() - values.keys()
        for key, value in values.items():
            row = self.rows[key]
            row.display(value)
            if row.loaded is None or self.targets[key[0]].job is not None:
                self.pending[key] = value
                if row.loaded is None:
                    row.indicator.setText('홈 파일 · 수신 대기')
        self._load_status()
        self.changed()
        return len(values)

    def _load_status(self):
        message = (f'{self.loaded_name} · 화면에 불러옴 {len(self.rows) - len(self.omitted)}/{len(self.rows)}개'
                   f' · 파일에 없는 항목 {len(self.omitted)}개 · 수신 대기 {len(self.pending)}개')
        if self.cancelled_pending:
            message += f' · 파일 대기값 {self.cancelled_pending}개 취소'
        self._report(message, self.omitted)

    def choose_save(self):
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            name, _ = QFileDialog.getSaveFileName(
                self, '홈에 파라미터 저장', str(self.directory / 'fullstack.yaml'),
                'YAML (*.yaml *.yml)', options=QFileDialog.DontConfirmOverwrite)
            if not name:
                return
            path = Path(name)
            if not path.suffix:
                path = path.with_suffix('.yaml')
            path = self._path(path)
            overwrite = path.exists()
            if overwrite and QMessageBox.question(self, '파일 덮어쓰기', f'{path.name}을 덮어쓸까요?',
                                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            self.save_to(path, overwrite=overwrite)
        except (OSError, ValueError) as error:
            self._report(f'홈에 저장 실패 · {error}', ())

    def choose_load(self):
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            name, _ = QFileDialog.getOpenFileName(
                self, '홈에서 파라미터 불러오기', str(self.directory), 'YAML (*.yaml *.yml)')
            if name:
                self.load_from(name)
        except (OSError, ValueError) as error:
            self._report(f'홈에서 불러오기 실패 · {error}', ())
