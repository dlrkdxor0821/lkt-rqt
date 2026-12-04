# 경사 차등속도 제거 전 백업 (2026-12-05)

사용자 요청으로 오르막/내리막 차등 제거(평지와 동일). 복원 시 아래 원값 참고.

## governor yaml 원값 (navigation_safety_governor.yaml — release/src/build 공통)
```yaml
enable_slope_policy: true     # -> false 로 변경함
uphill_speed: 1.1             # (값은 유지, slope_policy off 라 미사용)
downhill_speed: 0.7
slope_threshold_deg: 15.0
slope_hysteresis_exit_deg: 13.5
```

## 프리셋 원값 (전 프리셋 공통이었음)
```yaml
uphill_speed: 1.1
downhill_speed: 0.7
```
→ 각 프리셋의 max_speed 와 동일값으로 변경함 (default 0.833333 / crosswalk 1.25 / max-speed·back·reverse-only 1.8333).

## 복원 방법
1. governor yaml: `enable_slope_policy: false` → `true`
2. 프리셋들 uphill/downhill 을 위 원값(1.1/0.7)으로
3. 재시작 (enable_slope_policy 는 init-only) 또는 rqt 지형패널에서 uphill/downhill 라이브 수정
