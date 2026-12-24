from pathlib import Path
import sys

import pytest
import yaml


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rqt_home' / 'outdoor'))
from speed_presets import (CONTROLLER, DEFAULT_PRESET, PRESET_DIR, diff_preset,
                           list_presets, load_preset)


def write_preset(directory, yaml_text):
    path = directory / 'example.yaml'
    path.write_text(yaml_text, encoding='utf-8')
    return path.name


def test_legacy_snapshots_keep_all_explicit_values():
    for filename in list_presets():
        if '/' in filename:
            continue
        document = yaml.safe_load((PRESET_DIR / filename).read_bytes())
        expected = {
            node: entry['ros__parameters'] for node, entry in document.items()
        }
        assert load_preset(filename) == expected
        assert load_preset(filename, inherit_default=False) == expected


def test_nested_overlay_inherits_only_the_bundled_default(tmp_path):
    baseline_bytes = (PRESET_DIR / DEFAULT_PRESET).read_bytes()
    baseline = load_preset(DEFAULT_PRESET)
    (tmp_path / DEFAULT_PRESET).write_text('{}', encoding='utf-8')
    name = write_preset(tmp_path, """
/controller_server:
  ros__parameters:
    FollowPath:
      vx_max: 1
      PathAngleCritic:
        cost_weight: 2
""")
    changes = {
        'FollowPath.vx_max': 1.0,
        'FollowPath.PathAngleCritic.cost_weight': 2.0,
    }
    effective = load_preset(name, tmp_path)
    assert effective == baseline | {CONTROLLER: baseline[CONTROLLER] | changes}
    assert type(effective[CONTROLLER]['FollowPath.vx_max']) is float
    assert diff_preset(name, tmp_path) == {CONTROLLER: {
        key: (baseline[CONTROLLER].get(key), value) for key, value in changes.items()
    }}
    effective[CONTROLLER]['FollowPath.vx_max'] = 3
    assert load_preset(name, tmp_path)[CONTROLLER]['FollowPath.vx_max'] == 1.0
    assert (PRESET_DIR / DEFAULT_PRESET).read_bytes() == baseline_bytes
    with pytest.raises(ValueError):
        load_preset(DEFAULT_PRESET, tmp_path)


@pytest.mark.parametrize('params', [
    'FollowPath.vx_max: 1\n    FollowPath.vx_max: 2',
    'FollowPath.vx_max: 1\n    FollowPath: {vx_max: 2}',
    'FollowPath: &path {FollowPath: *path}',
    'FollowPath: {vx_max: true}',
    'FollowPath: {vx_max: .nan}',
    'FollowPath: {vx_max: -1}',
    'FollowPath: {vx_max: 0.1234567}',
    'FollowPath: {unknown: 1}',
    'FollowPath: {vx_max: {value: 1}}',
    'FollowPath: {}',
    '1: 2',
])
def test_malformed_overlay_rejected(tmp_path, params):
    name = write_preset(tmp_path, '/controller_server:\n  ros__parameters:\n    ' + params)
    with pytest.raises(ValueError):
        load_preset(name, tmp_path)


@pytest.mark.parametrize('document', [
    '', '{}', '/missing_node: {ros__parameters: {x: 1}}',
    '/controller_server: {not_ros__parameters: {FollowPath.vx_max: 1}}',
    '/controller_server: {ros__parameters: []}',
])
def test_malformed_documents_rejected(tmp_path, document):
    name = write_preset(tmp_path, document)
    with pytest.raises(ValueError):
        load_preset(name, tmp_path)


def test_only_regular_presets_are_listed_and_loadable(tmp_path):
    alias = tmp_path / 'alias.yaml'
    alias.symlink_to(PRESET_DIR / DEFAULT_PRESET)
    (tmp_path / 'directory.yaml').mkdir()
    (tmp_path / 'not\\a-filename.yaml').touch()
    valid = write_preset(tmp_path, '/controller_server: {ros__parameters: {FollowPath.vx_max: 1}}')
    assert list_presets(tmp_path) == [valid]
    for name in ('../example.yaml', './example.yaml', str(alias), 'not\\a-filename.yaml',
                 alias.name, 'directory.yaml', 'nul\0.yaml'):
        with pytest.raises(ValueError):
            load_preset(name, tmp_path)


def test_grouped_presets_have_relative_names_and_use_bundled_default(tmp_path):
    document = '/controller_server: {ros__parameters: {FollowPath.vx_max: 1}}'
    for directory in ('tests', 'experimental', 'other'):
        group = tmp_path / directory
        group.mkdir()
        write_preset(group, document)
    name = write_preset(tmp_path, document)
    assert list_presets(tmp_path) == ['example.yaml', 'experimental/example.yaml', 'tests/example.yaml']
    expected = load_preset(name, tmp_path)
    assert load_preset('tests/example.yaml', tmp_path) == expected
    assert load_preset('experimental/example.yaml', tmp_path) == expected
    for name in ('other/example.yaml', 'tests/../example.yaml', 'tests/./example.yaml',
                 'tests//example.yaml', 'tests/experimental/example.yaml'):
        with pytest.raises(ValueError):
            load_preset(name, tmp_path)


def test_grouped_presets_reject_symlink_directories_and_files(tmp_path):
    outside = tmp_path / 'outside'
    outside.mkdir()
    target = outside / 'example.yaml'
    target.write_bytes((PRESET_DIR / DEFAULT_PRESET).read_bytes())
    root = tmp_path / 'presets'
    root.mkdir()
    (root / 'tests').symlink_to(outside, target_is_directory=True)
    (root / 'experimental').mkdir()
    (root / 'experimental/example.yaml').symlink_to(target)
    assert list_presets(root) == []
    for name in ('tests/example.yaml', 'experimental/example.yaml'):
        with pytest.raises(ValueError):
            load_preset(name, root)


def test_obstacle_candidate_live_staging_excludes_inherited_values():
    name = 'tests/obstacle-avoidance-preset.yaml'
    assert name in list_presets()
    expected = {
        'FollowPath.CostCritic.enabled': True,
        'FollowPath.CostCritic.cost_weight': 5.0,
        'FollowPath.PathAlignCritic.cost_weight': 1.5,
        'FollowPath.CruiseVelocityCritic.cost_weight': 4.0,
    }
    assert load_preset(name, inherit_default=False) == {CONTROLLER: expected}
    baseline = load_preset(DEFAULT_PRESET)
    assert load_preset(name) == baseline | {CONTROLLER: baseline[CONTROLLER] | expected}
    assert diff_preset(name) == {CONTROLLER: {
        key: (baseline[CONTROLLER].get(key), value) for key, value in expected.items()
    }}


def test_crosswalk_preset_targets_active_crossing_speed():
    crosswalk = load_preset('crosswalk-preset.yaml', inherit_default=False)
    baseline = load_preset(DEFAULT_PRESET)
    governor = crosswalk['/navigation_safety_governor']
    for key in ('crosswalk_cruise_target_velocity', 'crosswalk_FollowPath.vx_max'):
        assert governor[key] * 3.6 == pytest.approx(5.3, abs=0.001)
    for key in ('max_speed', 'uphill_speed', 'downhill_speed'):
        assert governor[key] * 3.6 == pytest.approx(5.0, abs=0.001)
    for key in ('cruise_target_velocity', 'default_speed'):
        assert governor[key] == baseline['/navigation_safety_governor'][key]
    assert crosswalk[CONTROLLER]['FollowPath.vx_max'] == 1.3889
    target = 'FollowPath.CruiseVelocityCritic.target_velocity'
    assert crosswalk[CONTROLLER][target] == baseline[CONTROLLER][target]
