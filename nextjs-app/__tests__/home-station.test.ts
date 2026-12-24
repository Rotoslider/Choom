/**
 * 2026-12-24: the weather in front of every turn was OpenWeather's model, so most weather answers
 * came from it, not the house's own station (Ambient WS-5000, in Home Assistant as
 * sensor.stonedesert_*). The block now comes from the station, live, with fallbacks.
 */
jest.mock('@/lib/bridge-config-store', () => ({ loadConfig: async () => ({}) }));

import { parseStationStates, formatStationReading, stationEntityIds, homeStationWeather, STALE_AFTER_MIN } from '@/lib/home-station';
import { HomeAssistantService, type HAEntity } from '@/lib/homeassistant-service';
import { normalizeSensorPrefix, DEFAULT_PLACES, type NamedPlace } from '@/lib/weather-places';
import type { WeatherSettings } from '@/lib/types';

const P = 'sensor.stonedesert_';
const NOW = Date.parse('2026-12-24T18:46:00Z'); // 11:46 AM MST
const at = (min: number) => new Date(NOW - min * 60000).toISOString();

// Captured from Home Assistant, 2026-12-24 11:45 MST.
const CAPTURED: Record<string, [string, number?]> = {
  temperature: ['39.4', 0.5], feels_like: ['37.04', 0.5], humidity: ['20', 3], dew_point: ['1.71', 0.5],
  wind_speed: ['3.58', 0.5], wind_gust: ['3.58', 0.5], wind_direction: ['356', 0.5],
  wind_average_10_minutes: ['3.8', 0.5], wind_direction_average_10_minutes: ['292', 6], max_gust: ['12.53', 130],
  daily_rain: ['0', 1700], weekly_rain: ['0.11', 3000], monthly_rain: ['0.91', 3000], precipitation_intensity: ['0', 3000],
  last_rain: ['2026-12-22T14:57:00+00:00', 3000], relative_pressure: ['30.407', 0.5], uv_index: ['5', 27], irradiance: ['558.8', 0.5],
};
const states = (over: Record<string, [string, number?]> = {}) => {
  const m = new Map<string, HAEntity>();
  for (const [k, [state, ago]] of Object.entries({ ...CAPTURED, ...over })) {
    m.set(`${P}${k}`, { entity_id: `${P}${k}`, state, attributes: {}, last_changed: at(ago ?? 0), last_updated: at(ago ?? 0) });
  }
  return m;
};

describe('parseStationStates', () => {
  it('reads the captured station', () => {
    const r = parseStationStates(states(), P, NOW)!;
    expect(r.values.temperature).toBe(39.4);
    expect(r.values.max_gust).toBe(12.53);
    expect(r.lastRain).toBe('2026-12-22T14:57:00+00:00');
  });

  it('is null when the temperature is unavailable or stale', () => {
    expect(parseStationStates(states({ temperature: ['unavailable', 0] }), P, NOW)).toBeNull();
    expect(parseStationStates(states({ temperature: ['39.4', STALE_AFTER_MIN + 5] }), P, NOW)).toBeNull();
    expect(parseStationStates(new Map(), P, NOW)).toBeNull();
  });

  it('goes by last_reported: a steady temperature still counts as live', () => {
    const m = states({ temperature: ['39.4', 90] });
    (m.get(`${P}temperature`) as HAEntity & { last_reported: string }).last_reported = at(1);
    expect(parseStationStates(m, P, NOW)).not.toBeNull();
  });

  it('skips an unavailable sensor and keeps the rest', () => {
    const r = parseStationStates(states({ wind_gust: ['unavailable', 0], last_rain: ['unknown', 0] }), P, NOW)!;
    expect(r.values.wind_gust).toBeUndefined();
    expect(r.lastRain).toBeUndefined();
    expect(r.values.wind_speed).toBe(3.58);
  });
});

describe('formatStationReading', () => {
  const text = formatStationReading(parseStationStates(states(), P, NOW)!, 'Home, Rodeo, NM (Stone Desert station)', 'clear sky');

  it('says it is the house station, live, with the time read', () => {
    expect(text).toContain("measured by the house's own weather station (Home, Rodeo, NM (Stone Desert station)), live from Home Assistant, read 11:45 AM");
  });

  it('carries the numbers', () => {
    expect(text).toContain('- Temperature: 39.4°F (feels like 37°F), humidity 20%, dew point 1.7°F');
    expect(text).toContain('- Wind: 3.6 mph from the N, gusting 3.6 (10-min average 3.8 mph from the WNW); top gust today 12.5 mph');
    expect(text).toContain('- Rain: none today, 0.11" this week, 0.91" this month, last rain Dec 22, 7:57 AM');
    expect(text).toContain('- Pressure 30.41 inHg, UV 5, sunlight 559 W/m²');
    expect(text).toContain("- Sky: clear sky (OpenWeather's estimate");
    expect(text).toContain('go by them over any model or forecast');
  });

  it('shouts rain that is falling now', () => {
    const t = formatStationReading(parseStationStates(states({ precipitation_intensity: ['0.12', 0], daily_rain: ['0.05', 0] }), P, NOW)!, 'Home');
    expect(t).toContain('- Rain: RAINING NOW 0.12"/hr, 0.05" today');
    expect(t).not.toContain('Sky:');
  });
});

describe('homeStationWeather', () => {
  const ws: WeatherSettings = { apiKey: '', provider: 'openweathermap', location: '', units: 'imperial', cacheMinutes: 30 };
  const home: NamedPlace = { name: 'Home', aliases: ['home'], lat: 31.979, lon: -109.028, haSensorPrefix: P };
  const ha = { baseUrl: 'http://ha.test:8123', accessToken: 'x', injectIntoPrompt: false, cacheSeconds: 30 };
  afterEach(() => jest.restoreAllMocks());

  it('asks Home Assistant for the station sensors and returns the block', async () => {
    const live = states();
    for (const e of live.values()) { e.last_updated = new Date().toISOString(); }
    const spy = jest.spyOn(HomeAssistantService.prototype, 'statesOf').mockResolvedValue(live);
    const r = await homeStationWeather({ weatherSettings: ws, haSettings: ha, home });
    expect(spy).toHaveBeenCalledWith(stationEntityIds(P));
    expect(r?.source).toBe('home-assistant');
    expect(r?.data.temperature).toBe(39.4);
    expect(r?.text).toContain('Temperature: 39.4°F');
  });

  it('is null (caller uses OpenWeather) when the station is silent and there is no fallback', async () => {
    jest.spyOn(HomeAssistantService.prototype, 'statesOf').mockResolvedValue(new Map());
    expect(await homeStationWeather({ weatherSettings: ws, haSettings: ha, home })).toBeNull();
  });

  it('is null without Home Assistant settings or a home sensor prefix', async () => {
    const spy = jest.spyOn(HomeAssistantService.prototype, 'statesOf');
    expect(await homeStationWeather({ weatherSettings: ws, home })).toBeNull();
    expect(await homeStationWeather({ weatherSettings: ws, haSettings: ha, home: { ...home, haSensorPrefix: undefined } })).toBeNull();
    expect(spy).not.toHaveBeenCalled();
  });

  it('never throws when Home Assistant fails', async () => {
    jest.spyOn(HomeAssistantService.prototype, 'statesOf').mockRejectedValue(new Error('ECONNREFUSED'));
    jest.spyOn(console, 'warn').mockImplementation(() => {});
    expect(await homeStationWeather({ weatherSettings: ws, haSettings: ha, home })).toBeNull();
  });
});

describe('the home place names its Home Assistant sensors', () => {
  it('in the built-in places', () => {
    expect(DEFAULT_PLACES.find(p => p.pwsStationId === 'KNMRODEO33')?.haSensorPrefix).toBe(P);
  });

  it.each([['stonedesert', P], ['sensor.stonedesert', P], [' Sensor.StoneDesert_ ', P], ['', undefined], ['bad prefix!', undefined], [7, undefined]])(
    'normalizes %p', (raw, want) => {
      expect(normalizeSensorPrefix(raw)).toBe(want);
    });
});
