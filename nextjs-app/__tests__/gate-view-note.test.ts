/**
 * 2026-11-29, Donny: the vision model gets the gate's open/closed wrong (three
 * gates in the shot, an open main gate seen end-on), and the Chooms "spend a
 * lot of time trying to figure out if the gate is open or closed even when I
 * say don't." His note rides with every gate camera snapshot, and the vision
 * model gets the layout with any question about a gate picture.
 */
jest.mock('@/lib/db', () => ({ __esModule: true, default: {} }));
jest.mock('@/lib/captured-images', () => ({ cameraSnapshotFolder: () => 'x', pruneExpiredCaptures: jest.fn(), CAPTURE_RETENTION_HOURS: 72 }));
jest.mock('@/lib/glass-camera', () => ({ askGlassCamera: jest.fn(), isGlassCameraName: () => false }));
jest.mock('@/skills/core/image-analysis/handler', () => ({ __esModule: true, default: class {} }));

import { houseNotesFor } from '@/skills/core/home-assistant/handler';
import { GATE_HOUSE_NOTE, GATE_LAYOUT_FOR_VISION, isGatePicture, rememberGatePicture, withGateLayout } from '@/lib/gate-view';

const snapshot = { success: true, entity_id: 'camera.outside_gate_clear', path: 'selfies_eve/camera/outside_gate_clear_2026-11-29_09-04.jpg' };

describe("Donny's gate note", () => {
  test('comes with a gate camera snapshot', () => {
    expect(houseNotesFor(snapshot, 'ha_get_camera_snapshot')).toEqual([GATE_HOUSE_NOTE]);
    expect(GATE_HOUSE_NOTE).toMatch(/BLM's, not ours/);
    expect(GATE_HOUSE_NOTE).toMatch(/don't re-check/);
  });

  test('not with an entity list that merely names the camera, nor another camera', () => {
    expect(houseNotesFor({ entities: [{ entity_id: 'camera.outside_gate_clear' }] }, 'ha_list_entities')).toEqual([]);
    expect(houseNotesFor({ entity_id: 'camera.outside_gate_clear' })).toEqual([]);
    expect(houseNotesFor({ success: true, entity_id: 'camera.tower_camera_live_feed', preset: 'gate' }, 'ha_get_camera_snapshot')).toEqual([]);
  });

  test('the east screen door note still comes with any tool', () => {
    expect(houseNotesFor({ entity_id: 'binary_sensor.kitchen1_home_east_screen_door_east_screen_door', state: 'on' })).toHaveLength(1);
    expect(houseNotesFor({ entity_id: 'binary_sensor.kitchen1_home_east_screen_door_east_screen_door' }, 'ha_get_state')).toHaveLength(1);
  });
});

describe('the vision model gets the layout for gate pictures', () => {
  test('a default snapshot path names the gate camera', () => {
    const p = withGateLayout('Is the gate closed?', snapshot.path)!;
    expect(p.startsWith(GATE_LAYOUT_FOR_VISION)).toBe(true);
    expect(p.endsWith('Is the gate closed?')).toBe(true);
  });

  test('a picture saved under her own name is known once the snapshot tool saved it', () => {
    expect(isGatePicture('choom_commons/rooms/x/eve_gate_attempt.jpg')).toBe(false);
    rememberGatePicture('choom_commons/rooms/x/eve_gate_attempt.jpg');
    expect(isGatePicture('./choom_commons/rooms/x/eve_gate_attempt.jpg')).toBe(true);
    expect(withGateLayout(undefined, 'choom_commons/rooms/x/eve_gate_attempt.jpg')).toMatch(/Describe what you see\.$/);
  });

  test('any other picture is left alone', () => {
    expect(withGateLayout('Who is this?', 'selfies_genesis/images/shop_bench.jpg')).toBe('Who is this?');
    expect(withGateLayout(undefined, undefined)).toBeUndefined();
  });
});
