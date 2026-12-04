"""Read outdoor speed presets in ROS parameter YAML format."""
from pathlib import Path

import yaml

from speed_fields import (ALLOW_PATH_REVERSE, CONTROLLER, LINEAR_SPEED_GROUPS, REVERSE_ONLY,
                          VX_MIN, YAW_SAMPLING, PATH_ALIGN_WEIGHT, PATH_ANGLE_WEIGHT)


PRESET_DIR = Path(__file__).resolve().parent / 'param'
OPTIONAL_CONTROLLER_FIELDS = {field.name: field for field in
                              (ALLOW_PATH_REVERSE, REVERSE_ONLY, VX_MIN, YAW_SAMPLING,
                               PATH_ALIGN_WEIGHT, PATH_ANGLE_WEIGHT)}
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


def list_presets(directory=None):
    folder = PRESET_DIR if directory is None else Path(directory)
    return sorted(path.name for path in folder.glob('*.yaml') if path.is_file())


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


def load_preset(name, directory=None):
    folder = PRESET_DIR if directory is None else Path(directory)
    if not isinstance(name, str) or Path(name).name != name or Path(name).suffix != '.yaml':
        raise ValueError('프리셋 목록에서 YAML 파일 이름을 선택하세요.')
    path = folder / name
    try:
        with path.open(encoding='utf-8') as stream:
            document = yaml.load(stream, Loader=_PresetLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f'{name}의 YAML 형식이 잘못되었습니다. {exc}') from exc
    _check_keys(document, PRESET_FIELDS, name)
    values = {}
    for node, fields in PRESET_FIELDS.items():
        _check_keys(document[node], {'ros__parameters'}, node)
        params = document[node]['ros__parameters']
        if node == CONTROLLER and isinstance(params, dict):
            fields = fields | {key: spec for key, spec in OPTIONAL_CONTROLLER_FIELDS.items() if key in params}
        _check_keys(params, fields, node)
        values[node] = {key: _field_value(field, params[key]) for key, field in fields.items()}
    return values
