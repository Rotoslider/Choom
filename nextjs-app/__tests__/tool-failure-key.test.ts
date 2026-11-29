/**
 * 2026-11-29: two 500s from the sleeping gate camera switched the snapshot
 * tool off for Genesis's whole turn, tower camera included. Snapshot
 * failures now count per camera.
 */
import { failureKey, targetOfFailureKey, toolOfFailureKey } from '@/lib/tool-failure-key';

test('snapshot failures count per camera', () => {
  const gate = failureKey('ha_get_camera_snapshot', { entity_id: 'camera.outside_gate_clear' });
  const tower = failureKey('ha_get_camera_snapshot', { entity_id: 'camera.tower_camera_live_feed', preset: 'gate' });
  expect(gate).not.toBe(tower);
  expect(toolOfFailureKey(gate)).toBe('ha_get_camera_snapshot');
  expect(targetOfFailureKey(gate)).toBe('camera.outside_gate_clear');
  expect(failureKey('ha_get_camera_snapshot', { camera: 'Gate' })).toBe('ha_get_camera_snapshot|gate');
});

test('other tools, or a snapshot with no camera, count as the tool', () => {
  expect(failureKey('ha_call_service', { entity_id: 'select.tower_camera_ptz_preset' })).toBe('ha_call_service');
  expect(failureKey('ha_get_camera_snapshot', {})).toBe('ha_get_camera_snapshot');
  expect(failureKey('web_search', undefined)).toBe('web_search');
  expect(toolOfFailureKey('web_search')).toBe('web_search');
  expect(targetOfFailureKey('web_search')).toBeNull();
});
