/**
 * The user's own weather station, read live, for the weather block in front of
 * every turn (and the bridge's morning briefing through /api/weather).
 *
 * That block used to be OpenWeather's model at the home coordinates. It was in
 * front of the Chooms every turn and the station took a tool call, so most
 * weather answers came from the model, which is often well off for a valley
 * floor at 4,000 ft; Genesis kept reaching for sensor.stonedesert_* by hand
 * (131 ha_get_state calls in two weeks, Dec 2026). Now, in order:
 *   1. the station in Home Assistant (the home place's haSensorPrefix): local,
 *      updated about every minute;
 *   2. the same station on Weather Underground (the home place's pwsStationId);
 *   3. null, and the caller falls back to OpenWeather as before.
 * OpenWeather still supplies the sky ("clear sky"), which a station can't see.
 *
 * Sensor names are the Ambient Weather integration's (sensor.<name>_temperature,
 * _feels_like, _wind_gust, _daily_rain, ...). Every field is optional.
 */
import { HomeAssistantService, type HAEntity, type HomeAssistantSettings } from '@/lib/homeassistant-service';
import { WeatherService } from '@/lib/weather-service';
import { homePlace } from '@/lib/pws-roundup';
import type { NamedPlace } from '@/lib/weather-places';
import type { WeatherData, WeatherSettings } from '@/lib/types';

const TZ = 'America/Denver';
/** A station reading older than this is a station that stopped reporting. */
export const STALE_AFTER_MIN = 60;

const SUFFIXES = [
  'temperature', 'feels_like', 'humidity', 'dew_point',
  'wind_speed', 'wind_gust', 'wind_direction', 'wind_average_10_minutes', 'wind_direction_average_10_minutes', 'max_gust',
  'daily_rain', 'weekly_rain', 'monthly_rain', 'precipitation_intensity', 'last_rain',
  'relative_pressure', 'uv_index', 'irradiance',
] as const;
type Suffix = typeof SUFFIXES[number];

export interface StationReading {
  /** When the temperature was last reported (ISO). */
  readAt: string;
  values: Partial<Record<Exclude<Suffix, 'last_rain'>, number>>;
  lastRain?: string;
}

export interface HomeStationResult {
  /** The prompt block, without leading blank lines. */
  text: string;
  /** Current conditions in WeatherData shape (for /api/weather callers). */
  data: Partial<WeatherData>;
  source: 'home-assistant' | 'weather-underground';
}

export const stationEntityIds = (prefix: string) => SUFFIXES.map(s => `${prefix}${s}`);

const COMPASS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
const compass = (deg: number) => COMPASS[Math.round(deg / 22.5) % 16];
const r1 = (n: number) => Math.round(n * 10) / 10;
const inch = (n: number) => `${n.toFixed(2)}"`;

const reportedAt = (e: HAEntity) => String((e as HAEntity & { last_reported?: string }).last_reported || e.last_updated || '');

/** The station's sensors out of Home Assistant states. Null without a live temperature. */
export function parseStationStates(states: Map<string, HAEntity>, prefix: string, now = Date.now()): StationReading | null {
  const temp = states.get(`${prefix}temperature`);
  const t = temp ? parseFloat(temp.state) : NaN;
  if (!temp || !Number.isFinite(t)) return null;
  const readAt = reportedAt(temp);
  const ageMin = (now - new Date(readAt).getTime()) / 60000;
  if (!Number.isFinite(ageMin) || ageMin > STALE_AFTER_MIN) return null;
  const values: StationReading['values'] = {};
  let lastRain: string | undefined;
  for (const s of SUFFIXES) {
    const e = states.get(`${prefix}${s}`);
    if (!e) continue;
    if (s === 'last_rain') {
      if (e.state && !/^(unknown|unavailable)$/.test(e.state) && Number.isFinite(new Date(e.state).getTime())) lastRain = e.state;
      continue;
    }
    const v = parseFloat(e.state);
    if (Number.isFinite(v)) values[s] = v;
  }
  return { readAt, values, ...(lastRain && { lastRain }) };
}

const clock = (iso: string) => new Date(iso).toLocaleTimeString('en-US', { timeZone: TZ, hour: 'numeric', minute: '2-digit' });
const dayAndClock = (iso: string) => new Date(iso).toLocaleString('en-US', { timeZone: TZ, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

/** The prompt block for a Home Assistant station reading (°F / mph / inches, as the Ambient integration reports). */
export function formatStationReading(r: StationReading, placeName: string, sky?: string): string {
  const v = r.values;
  const lines = [`Current weather at home — measured by the house's own weather station (${placeName}), live from Home Assistant, read ${clock(r.readAt)}:`];
  const temp = [`- Temperature: ${r1(v.temperature!)}°F`];
  if (v.feels_like !== undefined) temp.push(` (feels like ${r1(v.feels_like)}°F)`);
  if (v.humidity !== undefined) temp.push(`, humidity ${Math.round(v.humidity)}%`);
  if (v.dew_point !== undefined) temp.push(`, dew point ${r1(v.dew_point)}°F`);
  lines.push(temp.join(''));
  if (v.wind_speed !== undefined) {
    let w = `- Wind: ${r1(v.wind_speed)} mph${v.wind_direction !== undefined ? ` from the ${compass(v.wind_direction)}` : ''}`;
    if (v.wind_gust !== undefined) w += `, gusting ${r1(v.wind_gust)}`;
    if (v.wind_average_10_minutes !== undefined) w += ` (10-min average ${r1(v.wind_average_10_minutes)} mph${v.wind_direction_average_10_minutes !== undefined ? ` from the ${compass(v.wind_direction_average_10_minutes)}` : ''})`;
    if (v.max_gust !== undefined) w += `; top gust today ${r1(v.max_gust)} mph`;
    lines.push(w);
  }
  const rain: string[] = [];
  if (v.precipitation_intensity) rain.push(`RAINING NOW ${v.precipitation_intensity.toFixed(2)}"/hr`);
  if (v.daily_rain !== undefined) rain.push(v.daily_rain > 0 ? `${inch(v.daily_rain)} today` : 'none today');
  if (v.weekly_rain !== undefined) rain.push(`${inch(v.weekly_rain)} this week`);
  if (v.monthly_rain !== undefined) rain.push(`${inch(v.monthly_rain)} this month`);
  if (r.lastRain) rain.push(`last rain ${dayAndClock(r.lastRain)}`);
  if (rain.length) lines.push(`- Rain: ${rain.join(', ')}`);
  const more: string[] = [];
  if (v.relative_pressure !== undefined) more.push(`pressure ${v.relative_pressure.toFixed(2)} inHg`);
  if (v.uv_index !== undefined) more.push(`UV ${v.uv_index}`);
  if (v.irradiance !== undefined) more.push(`sunlight ${Math.round(v.irradiance)} W/m²`);
  if (more.length) lines.push(`- ${more.join(', ').replace(/^./, c => c.toUpperCase())}`);
  if (sky) lines.push(`- Sky: ${sky} (OpenWeather's estimate; the station can't see clouds)`);
  lines.push('These are measured at the house: go by them over any model or forecast. More of the station: ha_get_state / ha_get_history on its sensors. Other places or the forecast: get_weather / get_weather_forecast.');
  return lines.join('\n');
}

async function withTimeout<T>(p: Promise<T>, ms: number): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([p, new Promise<null>(res => { timer = setTimeout(() => res(null), ms); })]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function haSettingsFor(passed: unknown): Promise<HomeAssistantSettings | null> {
  const p = passed as Partial<HomeAssistantSettings> | undefined;
  if (p?.baseUrl && p?.accessToken) return { cacheSeconds: 30, ...p, injectIntoPrompt: false } as HomeAssistantSettings;
  try {
    const { loadConfig } = await import('@/lib/bridge-config-store');
    const ha = ((await loadConfig()) as Record<string, unknown>)?.homeAssistant as Partial<HomeAssistantSettings> | undefined;
    if (ha?.baseUrl && ha?.accessToken) return { baseUrl: ha.baseUrl, accessToken: ha.accessToken, injectIntoPrompt: false, cacheSeconds: 30 };
  } catch { /* no bridge config */ }
  return null;
}

/**
 * The home station's live reading as a prompt block, or null (no home place,
 * no station, nothing reporting) so the caller uses OpenWeather. Never throws.
 */
export async function homeStationWeather(opts: {
  weatherSettings: WeatherSettings;
  haSettings?: unknown;
  home?: NamedPlace;
}): Promise<HomeStationResult | null> {
  const home = opts.home ?? homePlace();
  if (!home) return null;
  const service = opts.weatherSettings.apiKey ? new WeatherService(opts.weatherSettings) : null;
  const skyP: Promise<string | undefined> = service
    ? service.getWeather().then(w => w.description, () => undefined)
    : Promise.resolve(undefined);

  if (home.haSensorPrefix) {
    try {
      const ha = await haSettingsFor(opts.haSettings);
      if (ha) {
        const states = await withTimeout(new HomeAssistantService(ha).statesOf(stationEntityIds(home.haSensorPrefix)), 6000);
        const reading = states && parseStationStates(states, home.haSensorPrefix);
        if (reading) {
          const sky = await withTimeout(skyP, 4000) ?? undefined;
          const v = reading.values;
          return {
            text: formatStationReading(reading, home.name, sky),
            source: 'home-assistant',
            data: {
              location: home.name,
              temperature: v.temperature!,
              feelsLike: v.feels_like ?? v.temperature!,
              ...(v.humidity !== undefined && { humidity: v.humidity }),
              ...(v.wind_speed !== undefined && { windSpeed: v.wind_speed }),
              ...(v.wind_direction !== undefined && { windDirection: compass(v.wind_direction) }),
              ...(sky && { description: sky }),
              updatedAt: reading.readAt,
            },
          };
        }
      }
    } catch (e) {
      console.warn(`   🌡️  Home station in Home Assistant unavailable: ${e instanceof Error ? e.message : e}`);
    }
  }

  if (home.pwsStationId && service) {
    try {
      const w = await service.getWeatherAt(home);
      if (w.station) return { text: service.formatStationForPrompt(w), data: w, source: 'weather-underground' };
    } catch (e) {
      console.warn(`   🌡️  Home station on Weather Underground unavailable: ${e instanceof Error ? e.message : e}`);
    }
  }
  return null;
}
