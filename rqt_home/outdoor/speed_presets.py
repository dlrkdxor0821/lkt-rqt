"""Read outdoor speed presets in ROS parameter YAML format."""
from pathlib import Path

import yaml

from speed_fields import (ALLOW_PATH_REVERSE, CONTROLLER, LINEAR_SPEED_GROUPS, REVERSE_ONLY, SPEED_GROUPS,
                          VX_MIN, YAW_SAMPLING, PATH_ALIGN_WEIGHT, PATH_ANGLE_WEIGHT)


PRESET_DIR = Path(__file__).resolve().parent / 'param'
DEFAULT_PRESET = 'default-preset.yaml'
PRESET_SUBDIRECTORIES = ('tests', 'experimental')
OPTIONAL_CONTROLLER_FIELDS = {field.name: field for field in
                              (ALLOW_PATH_REVERSE, REVERSE_ONLY, VX_MIN, YAW_SAMPLING,
                               PATH_ALIGN_WEIGHT, PATH_ANGLE_WEIGHT)}
OPTIONAL_CONTROLLER_FIELDS.update(
    (field.name, field) for _, _, node, fields in SPEED_GROUPS if node == CONTROLLER
    for field in fields if field.name.startswith('FollowPath.CostCritic.')
)
OPTIONAL_GOVERNOR_FIELDS = {
    field.name: field for section, _, node, fields in SPEED_GROUPS
    if section == '횡단보도' and node == '/navigation_safety_governor' for field in fields
}
PRESET_FIELDS = {}
for section, _, node, fields in LINEAR_SPEED_GROUPS:
    if section == '속도':
        for field in fields:
            PRESET_FIELDS.setdefault(node, {})[field.name] = field


class _PresetLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        # PyYAML normally discards earlier entries with the same key.
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag != 'tag:yaml.org,2002:str':
                raise ValueError(f'{key_node.start_mark.line + 1}행의 키가 문자열이 아닙니다.')
            key = key_node.value
            if key in seen:
                raise ValueError(f'{key_node.start_mark.line + 1}행에 중복 키가 있습니다: {key}')
            seen.add(key)
        return super().construct_mapping(node, deep)


def _preset_name(name):
    if not isinstance(name, str) or '\\' in name or '\0' in name:
        return False
    parts = name.split('/')
    return ((len(parts) == 1 or (len(parts) == 2 and parts[0] in PRESET_SUBDIRECTORIES))
            and Path(parts[-1]).suffix == '.yaml')


def list_presets(directory=None):
    """List regular YAML files by name relative to the preset root."""
    folder = (PRESET_DIR if directory is None else Path(directory)).resolve()
    names = []
    for location in (folder, *(folder / name for name in PRESET_SUBDIRECTORIES)):
        if location.is_symlink() or not location.is_dir():
            continue
        for path in location.glob('*.yaml'):
            name = path.relative_to(folder).as_posix()
            if _preset_name(name) and not path.is_symlink() and path.is_file():
                names.append(name)
    return sorted(names)


def _check_keys(mapping, expected, context):
    if not isinstance(mapping, dict):
        raise ValueError(f'{context}: YAML 매핑이 필요합니다.')
    missing = set(expected) - mapping.keys()
    extra = mapping.keys() - set(expected)
    if missing or extra:
        details = []
        if missing:
            details.append('누락: ' + ', '.join(sorted(missing)))
        if extra:
            details.append('알 수 없는 키: ' + ', '.join(sorted(map(str, extra))))
        raise ValueError(f'{context}: {" / ".join(details)}')


def _field_value(field, value):
    if field.kind is float and type(value) is int:
        # Accept whole-number speed entries, but always write a ROS double.
        try:
            value = float(value)
        except OverflowError as exc:
            raise ValueError(f'{field.name}: 숫자가 너무 큽니다.') from exc
    if type(value) is not field.kind:
        raise ValueError(f'{field.name}: {field.kind.__name__} 값이 필요합니다.')
    if field.kind is bool:
        return value
    limit = 2147483647 if field.kind is int else 1e12
    low = -limit if field.low is None else field.low
    high = limit if field.high is None else field.high
    if not low <= value <= high:
        raise ValueError(f'{field.name}: {low:g} ~ {high:g} 범위의 값이 필요합니다.')
    if field.kind is float and round(value, field.decimals) != value:
        raise ValueError(f'{field.name}: 소수점 {field.decimals}자리까지 입력할 수 있습니다.')
    return value


def _read_preset(name, directory):
    folder = (PRESET_DIR if directory is None else Path(directory)).resolve()
    if not _preset_name(name):
        raise ValueError('프리셋 목록에서 YAML 파일 이름을 선택하세요.')
    path = folder / name
    if path.parent.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError('프리셋 폴더의 일반 YAML 파일을 선택하세요.')
    try:
        with path.open(encoding='utf-8') as stream:
            document = yaml.load(stream, Loader=_PresetLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f'{name}의 YAML 형식이 잘못되었습니다. {exc}') from exc
    if not isinstance(document, dict) or not document:
        raise ValueError(f'{name}: ROS 노드별 파라미터 매핑이 필요합니다.')
    _check_keys(document, PRESET_FIELDS.keys() & document.keys(), name)
    values = {}
    for node, fields in PRESET_FIELDS.items():
        if node not in document:
            continue
        entry = document[node]
        _check_keys(entry, {'ros__parameters'}, node)
        if node == CONTROLLER:
            fields = fields | OPTIONAL_CONTROLLER_FIELDS
        elif node == '/navigation_safety_governor':
            fields = fields | OPTIONAL_GOVERNOR_FIELDS
        values[node] = _read_parameters(entry['ros__parameters'], fields, node)
    return values


def _read_parameters(params, fields, node):
    values = {}

    def visit(group, prefix=''):
        if not isinstance(group, dict) or not group:
            raise ValueError(f'{node} · {prefix or "ros__parameters"}: 비어 있지 않은 YAML 매핑이 필요합니다.')
        for key, value in group.items():
            name = prefix + key
            if isinstance(value, dict) and any(allowed.startswith(name + '.') for allowed in fields):
                visit(value, name + '.')
            elif not key or name not in fields:
                raise ValueError(f'{node}: 알 수 없는 키: {name}')
            elif name in values:
                raise ValueError(f'{node}: 중복 파라미터: {name}')
            else:
                values[name] = _field_value(fields[name], value)

    visit(params)
    return {name: values[name] for name in fields if name in values}


def _complete(values):
    return all(fields.keys() <= values.get(node, {}).keys() for node, fields in PRESET_FIELDS.items())


def _load_default(directory=None):
    values = _read_preset(DEFAULT_PRESET, directory)
    for node, fields in PRESET_FIELDS.items():
        params = values.get(node, {})
        _check_keys(params, fields.keys() | params.keys(), f'{DEFAULT_PRESET} · {node}')
    return values


def load_preset(name, directory=None, *, inherit_default=True):
    """Load effective preset values, or only explicit values for live staging."""
    if name == DEFAULT_PRESET:
        return _load_default(directory)
    values = _read_preset(name, directory)
    if not inherit_default or _complete(values):
        return values
    return {node: params | values.get(node, {}) for node, params in _load_default().items()}


def diff_preset(name, directory=None):
    """Return changed values as {node: {parameter: (default, effective)}}."""
    baseline = _load_default()
    effective = load_preset(name, directory)
    differences = {}
    for node, params in effective.items():
        default = baseline[node]
        changes = {key: (default.get(key), params.get(key))
                   for key in sorted(default.keys() | params.keys())
                   if default.get(key) != params.get(key)}
        if changes:
            differences[node] = changes
    return differences
