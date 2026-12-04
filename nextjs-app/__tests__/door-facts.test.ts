import { doorFacts } from '../skills/core/home-assistant/handler';

const e = (entity_id: string, state: string, last_changed = '2026-12-03T23:20:00+00:00') =>
  ({ entity_id, state, attributes: {}, last_changed, last_updated: last_changed }) as never;

describe('doorFacts (the doors in the house glance)', () => {
  const doors = [
    { name: 'east door', door: 'binary_sensor.east', screen: 'binary_sensor.east_screen', leads: 'outside' },
    { name: 'shop door', door: 'binary_sensor.shop' },
    { name: 'no sensor' },
  ];
  const live = new Map<string, never>([
    ['binary_sensor.east', e('binary_sensor.east', 'off')],
    ['binary_sensor.east_screen', e('binary_sensor.east_screen', 'on', '2026-12-01T10:00:00+00:00')],
  ]);

  it('gives each door its exact id, open or closed, and when it changed', () => {
    const out = doorFacts(doors, live);
    expect(out).toHaveLength(2);
    expect(out[0]).toEqual({
      name: 'east door',
      door: { id: 'binary_sensor.east', state: 'closed', changed: '2026-12-03T23:20:00+00:00' },
      screen: { id: 'binary_sensor.east_screen', state: 'open', changed: '2026-12-01T10:00:00+00:00' },
      leads: 'outside',
    });
  });

  it('says so when a door sensor gives nothing, and passes an odd state through', () => {
    expect(doorFacts(doors, live)[1]).toEqual({ name: 'shop door', door: { id: 'binary_sensor.shop', state: 'no reading' } });
    const odd = new Map<string, never>([['binary_sensor.shop', e('binary_sensor.shop', 'unavailable')]]);
    expect((doorFacts([doors[1]], odd)[0].door as { state: string }).state).toBe('unavailable');
  });
});
