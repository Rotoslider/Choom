// Home Assistant REST API Service
// Provides typed access to HA states, services, and history

import { OWNER_TIMEZONE } from '@/lib/time-context';

export interface HomeAssistantSettings {
  baseUrl: string;           // e.g. "http://your-ha-host:8123"
  accessToken: string;       // Long-lived access token
  entityFilter?: string;     // Comma-separated domain prefixes (e.g. "sensor.,light.,switch.")
  injectIntoPrompt: boolean; // Auto-inject sensor summary into system prompt
  promptEntities?: string;   // Comma-separated entity IDs for prompt injection
  cacheSeconds: number;      // Cache TTL (default 30)
  assistExposedOnly?: boolean; // Only entities HA exposes to Assist (plus promptEntities)
}

export interface HAEntity {
  entity_id: string;
  state: string;
  attributes: Record<string, unknown>;
  last_changed: string;
  last_updated: string;
}

export interface HAHistorySummary {
  entity_id: string;
  friendly_name: string;
  min: number | null;
  max: number | null;
  avg: number | null;
  trend: 'rising' | 'falling' | 'stable' | 'unknown';
  samples: number;
  unit: string;
  first: string;
  last: string;
  changes?: Array<{ time: string; state: string }>;
  /** How many runs the whole period had: changes keeps only the last 100. */
  runs?: number;
  // Numeric sensors: when the lowest and highest readings were, and the
  // readings over the period as averages per step (see getHistory).
  minAt?: string;
  maxAt?: string;
  curve?: string[];
  curveStep?: string;
}

// Step sizes for a history curve, in minutes; the smallest that keeps the curve
// within the points asked for is used.
const CURVE_STEPS_MIN = [5, 10, 15, 30, 60, 120, 180, 360, 720, 1440];

function stepLabel(min: number): string {
  if (min < 60) return `${min} minutes`;
  const h = min / 60;
  return h === 1 ? '1 hour' : `${h} hours`;
}

/** "Wed 6:00 PM" in Donny's zone: short enough for a curve of a week. */
function curveTime(ms: number): string {
  return new Date(ms).toLocaleString('en-US', {
    timeZone: OWNER_TIMEZONE, weekday: 'short', hour: 'numeric', minute: '2-digit',
  });
}

// In-memory cache
const stateCache: Map<string, { data: HAEntity; expiresAt: number }> = new Map();
const allStatesCache: { data: HAEntity[]; expiresAt: number } | null = { data: [], expiresAt: 0 };
let allStatesCacheRef = allStatesCache;
let servicesCatalogCache: { data: Record<string, Record<string, unknown>>; expiresAt: number } | null = null;

// The Assist-exposed entity list, per base URL. HA has no REST endpoint for
// it; the websocket command `homeassistant/expose_entity/list` returns it.
// Cached for a few minutes — it changes only when the user edits exposure.
const exposedCache = new Map<string, { ids: Set<string>; expiresAt: number }>();
const EXPOSED_TTL_MS = 5 * 60 * 1000;

export async function fetchAssistExposedIds(baseUrl: string, accessToken: string, timeoutMs: number = 6000): Promise<Set<string>> {
  const cached = exposedCache.get(baseUrl);
  if (cached && cached.expiresAt > Date.now()) return cached.ids;
  const wsUrl = baseUrl.replace(/^http/i, 'ws').replace(/\/+$/, '') + '/api/websocket';
  const ids = await new Promise<Set<string>>((resolve, reject) => {
    const WS = (globalThis as { WebSocket?: typeof WebSocket }).WebSocket;
    if (!WS) { reject(new Error('WebSocket not available in this runtime')); return; }
    const ws = new WS(wsUrl);
    const timer = setTimeout(() => { try { ws.close(); } catch { /* ignore */ } reject(new Error('expose_entity/list timed out')); }, timeoutMs);
    const done = (fn: () => void) => { clearTimeout(timer); try { ws.close(); } catch { /* ignore */ } fn(); };
    ws.onerror = () => done(() => reject(new Error('websocket error')));
    ws.onmessage = (ev: MessageEvent) => {
      let m: { type?: string; success?: boolean; result?: { exposed_entities?: Record<string, { conversation?: boolean }> }; error?: { message?: string } };
      try { m = JSON.parse(String(ev.data)); } catch { return; }
      if (m.type === 'auth_required') ws.send(JSON.stringify({ type: 'auth', access_token: accessToken }));
      else if (m.type === 'auth_ok') ws.send(JSON.stringify({ id: 1, type: 'homeassistant/expose_entity/list' }));
      else if (m.type === 'auth_invalid') done(() => reject(new Error('Home Assistant rejected the access token')));
      else if (m.type === 'result') {
        if (!m.success) { done(() => reject(new Error(m.error?.message || 'expose_entity/list failed'))); return; }
        const ex = m.result?.exposed_entities || {};
        done(() => resolve(new Set(Object.entries(ex).filter(([, v]) => v && v.conversation).map(([k]) => k))));
      }
    };
  });
  exposedCache.set(baseUrl, { ids, expiresAt: Date.now() + EXPOSED_TTL_MS });
  return ids;
}

export function clearAssistExposedCache(): void { exposedCache.clear(); }

export class HomeAssistantService {
  /** Resolver for the Assist-exposed list; tests swap it. */
  static exposedResolver: (baseUrl: string, token: string) => Promise<Set<string>> = fetchAssistExposedIds;
  private settings: HomeAssistantSettings;
  private cacheTTL: number;

  constructor(settings: HomeAssistantSettings) {
    this.settings = settings;
    this.cacheTTL = (settings.cacheSeconds || 30) * 1000;
  }

  private get baseUrl(): string {
    return this.settings.baseUrl.replace(/\/+$/, '');
  }

  private async apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
    if (!this.settings.accessToken) {
      throw new Error('Home Assistant access token not configured');
    }

    const url = `${this.baseUrl}${path}`;
    const resp = await fetch(url, {
      ...options,
      headers: {
        Authorization: `Bearer ${this.settings.accessToken}`,
        'Content-Type': 'application/json',
        ...options?.headers,
      },
    });

    if (!resp.ok) {
      const text = await resp.text().catch(() => '');
      // HA sometimes returns a JSON body with a message field, sometimes bare text,
      // sometimes just the HTTP status line. Prefer the JSON message when available
      // so callers see "Entity not found" instead of "400: Bad Request".
      let detail = text || resp.statusText;
      try {
        const parsed = JSON.parse(text);
        if (parsed && typeof parsed === 'object' && 'message' in parsed) {
          detail = String((parsed as { message: unknown }).message);
        }
      } catch { /* not JSON, keep raw */ }
      throw new Error(`HA API ${resp.status}: ${detail}`);
    }

    return resp.json() as Promise<T>;
  }

  /**
   * Test connection to Home Assistant — GET /api/
   */
  async testConnection(): Promise<{ message: string; version?: string }> {
    const result = await this.apiFetch<{ message: string }>('/api/');
    // HA returns {"message": "API running."} and version via /api/config
    try {
      const config = await this.apiFetch<{ version: string }>('/api/config');
      return { message: result.message, version: config.version };
    } catch {
      return result;
    }
  }

  /**
   * Get a single entity's state — GET /api/states/{entity_id}
   */
  async getState(entityId: string): Promise<HAEntity> {
    const cached = stateCache.get(entityId);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.data;
    }

    const entity = await this.apiFetch<HAEntity>(`/api/states/${entityId}`);
    stateCache.set(entityId, { data: entity, expiresAt: Date.now() + this.cacheTTL });
    return entity;
  }

  /**
   * List all entity states, optionally filtered by domain or area name.
   */
  /** Every entity Home Assistant has, before the Assist / entity filters (cached). */
  private async allStates(): Promise<HAEntity[]> {
    if (allStatesCacheRef && allStatesCacheRef.expiresAt > Date.now()) return allStatesCacheRef.data;
    const entities = await this.apiFetch<HAEntity[]>('/api/states');
    allStatesCacheRef = { data: entities, expiresAt: Date.now() + this.cacheTTL };
    return entities;
  }

  /** These entities' live states, from the cached full list (before the Assist / entity filters). */
  async statesOf(ids: string[]): Promise<Map<string, HAEntity>> {
    const wanted = new Set(ids);
    return new Map((await this.allStates()).filter(e => wanted.has(e.entity_id)).map(e => [e.entity_id, e]));
  }

  /**
   * Minutes when Home Assistant gave a crowd of entities the same last_changed
   * at once, newest first. A restart does that to every entity it restores
   * (Nov 24 2026 06:38: 152 of 1,170), and an integration reloading does it to
   * its own; a last_changed at one of these minutes means "unchanged since
   * then", not "changed then". The Chooms read the east screen door's
   * "on since Tue 06:38" as a sensor stuck for two days and spent the
   * Thanksgiving room on it. The last half hour is left out: busy sensors
   * share the current minutes.
   */
  async massResetTimes(): Promise<Array<{ at: string; entities: number }>> {
    const all = await this.allStates();
    const recent = Date.now() - 30 * 60 * 1000;
    const perMinute = new Map<number, number>();
    for (const e of all) {
      const t = Date.parse(e.last_changed);
      if (!Number.isFinite(t) || t > recent) continue;
      const minute = Math.floor(t / 60000) * 60000;
      perMinute.set(minute, (perMinute.get(minute) || 0) + 1);
    }
    const crowd = Math.max(30, Math.round(all.length * 0.04));
    return [...perMinute]
      .filter(([, n]) => n >= crowd)
      .sort((a, b) => b[0] - a[0])
      .map(([minute, n]) => ({ at: new Date(minute).toISOString(), entities: n }));
  }

  /** The mass reset (above) this change time belongs to, if any. */
  async massResetAt(lastChanged: string): Promise<{ at: string; entities: number } | null> {
    const t = Date.parse(lastChanged);
    if (!Number.isFinite(t)) return null;
    const minute = new Date(Math.floor(t / 60000) * 60000).toISOString();
    return (await this.massResetTimes()).find(r => r.at === minute) || null;
  }

  async listStates(domain?: string, area?: string): Promise<HAEntity[]> {
    let entities = await this.allStates();

    // Only what Home Assistant exposes to Assist (plus the prompt entities the
    // user pinned). Falls back to the full list if the websocket call fails.
    if (this.settings.assistExposedOnly) {
      try {
        const exposed = await HomeAssistantService.exposedResolver(this.settings.baseUrl, this.settings.accessToken);
        const pinned = new Set((this.settings.promptEntities || '').split(',').map(x => x.trim()).filter(Boolean));
        entities = entities.filter(e => exposed.has(e.entity_id) || pinned.has(e.entity_id));
      } catch (err) {
        console.warn(`   ⚠️  Home Assistant exposed-entity list unavailable (${err instanceof Error ? err.message : err}) — using the full list`);
      }
    }

    // Apply entity filter from settings
    if (this.settings.entityFilter) {
      const prefixes = this.settings.entityFilter.split(',').map(p => p.trim()).filter(Boolean);
      if (prefixes.length > 0) {
        entities = entities.filter(e =>
          prefixes.some(p => e.entity_id.startsWith(p))
        );
      }
    }

    // Filter by domain if specified
    if (domain) {
      const domainPrefix = domain.endsWith('.') ? domain : domain + '.';
      entities = entities.filter(e => e.entity_id.startsWith(domainPrefix));
    }

    // Filter by area. Prefer HA's area registry (via template helper area_entities())
    // which respects device→area inheritance. Fall back to friendly-name substring
    // matching if the area isn't in the registry or the template call fails.
    if (area) {
      const registryIds = await this.resolveAreaEntities(area);
      if (registryIds && registryIds.length > 0) {
        const idSet = new Set(registryIds);
        entities = entities.filter(e => idSet.has(e.entity_id));
      } else {
        const areaLower = area.toLowerCase();
        entities = entities.filter(e => {
          const attrs = e.attributes;
          const friendlyName = String(attrs.friendly_name || '').toLowerCase();
          const entityArea = String(attrs.area || '').toLowerCase();
          return entityArea.includes(areaLower) || friendlyName.includes(areaLower);
        });
      }
    }

    return entities;
  }

  /**
   * Call a HA service — POST /api/services/{domain}/{service}
   *
   * HA's REST service endpoint takes a FLAT body (not the WebSocket {target, data}
   * shape). target.entity_id / area_id / device_id all go at the top level alongside
   * the service data fields. Examples:
   *   {"entity_id": "light.kitchen", "brightness": 128}
   *   {"area_id": "kitchen"}
   *   {"entity_id": "select.tower_ptz_preset", "option": "Driveway"}
   *
   * Accepts either an explicit entityId parameter or a target object (or both);
   * flattens everything onto a single body so callers can pass whichever form the
   * model produced.
   */
  async callService(
    domain: string,
    service: string,
    entityId?: string,
    serviceData?: Record<string, unknown>,
    target?: { entity_id?: string | string[]; area_id?: string | string[]; device_id?: string | string[] }
  ): Promise<HAEntity[]> {
    const body: Record<string, unknown> = {};

    // Flatten target → top-level. REST API understands area_id / device_id at top level
    // (same as the WebSocket target form, just not wrapped).
    if (target) {
      if (target.entity_id !== undefined) body.entity_id = target.entity_id;
      if (target.area_id !== undefined) body.area_id = target.area_id;
      if (target.device_id !== undefined) body.device_id = target.device_id;
    }
    // Explicit entityId param overrides any target.entity_id.
    if (entityId) body.entity_id = entityId;
    // Merge service data fields last so they override any same-name target keys
    // (shouldn't happen, but defensive).
    if (serviceData) Object.assign(body, serviceData);

    const result = await this.apiFetch<HAEntity[]>(
      `/api/services/${domain}/${service}`,
      { method: 'POST', body: JSON.stringify(body) }
    );

    // Invalidate cache.
    if (entityId) stateCache.delete(entityId);
    if (typeof body.entity_id === 'string') stateCache.delete(body.entity_id);
    allStatesCacheRef = { data: [], expiresAt: 0 };

    return result;
  }


  // ===========================================================================
  // Automation configs (the Chooms' proposals, lib/ha-automation-proposals.ts, 2026-12-17)
  // ===========================================================================

  /** One automation's stored config (HA's config API), or null if there is none. */
  async getAutomationConfig(id: string): Promise<Record<string, unknown> | null> {
    try {
      return await this.apiFetch<Record<string, unknown>>(`/api/config/automation/config/${encodeURIComponent(id)}`);
    } catch (e) {
      if (/HA API 404/.test((e as Error).message)) return null;
      throw e;
    }
  }

  /** Creates or replaces an automation's config; HA reloads its automations. */
  async saveAutomationConfig(id: string, config: Record<string, unknown>): Promise<unknown> {
    allStatesCacheRef = { data: [], expiresAt: 0 };
    return this.apiFetch(`/api/config/automation/config/${encodeURIComponent(id)}`, { method: 'POST', body: JSON.stringify(config) });
  }

  async deleteAutomationConfig(id: string): Promise<unknown> {
    allStatesCacheRef = { data: [], expiresAt: 0 };
    return this.apiFetch(`/api/config/automation/config/${encodeURIComponent(id)}`, { method: 'DELETE' });
  }

  /** The automation entity made from a config id, read fresh (no cache): null if HA has none. */
  async automationByConfigId(id: string): Promise<{ entity_id: string; state: string; last_triggered?: string | null } | null> {
    const all = await this.apiFetch<HAEntity[]>('/api/states');
    const hit = all.find((e) => e.entity_id.startsWith('automation.') && (e.attributes as Record<string, unknown>)?.id === id);
    return hit ? { entity_id: hit.entity_id, state: hit.state, last_triggered: (hit.attributes as Record<string, unknown>)?.last_triggered as string | null } : null;
  }

  /**
   * Look up whether a given domain.service exists. Uses a short-lived per-process
   * cache of the services catalog. Returns the list of real services in that
   * domain if the requested one doesn't exist, or null if the domain itself is
   * unknown. Returns `true` if the service exists.
   */
  async verifyServiceExists(domain: string, service: string): Promise<true | { siblings: string[] } | null> {
    try {
      const catalog = await this.listServicesCached();
      const svcMap = catalog[domain];
      if (!svcMap) return null;
      if (svcMap[service]) return true;
      return { siblings: Object.keys(svcMap) };
    } catch {
      // On network error, don't block the call — let HA respond authoritatively.
      return true;
    }
  }

  private async listServicesCached(): Promise<Record<string, Record<string, unknown>>> {
    const now = Date.now();
    const cacheTTL = 60_000;
    if (servicesCatalogCache && servicesCatalogCache.expiresAt > now) {
      return servicesCatalogCache.data;
    }
    const data = await this.listServices();
    servicesCatalogCache = { data, expiresAt: now + cacheTTL };
    return data;
  }

  /**
   * List all available services on this HA instance — GET /api/services
   * Returns the service catalog grouped by domain. Useful for discovering real
   * service names before calling (Chooms often hallucinate service names like
   * `camera.available_ptz_presets` that don't exist).
   */
  async listServices(domain?: string): Promise<Record<string, Record<string, unknown>>> {
    const data = await this.apiFetch<Array<{ domain: string; services: Record<string, unknown> }>>('/api/services');
    const grouped: Record<string, Record<string, unknown>> = {};
    for (const entry of data) {
      if (domain && entry.domain !== domain) continue;
      grouped[entry.domain] = entry.services;
    }
    return grouped;
  }

  /**
   * Fire a custom event — POST /api/events/{event_type}
   * Useful for triggering automations that listen on `event:` triggers.
   */
  async fireEvent(eventType: string, eventData?: Record<string, unknown>): Promise<{ message: string }> {
    return this.apiFetch<{ message: string }>(
      `/api/events/${eventType}`,
      {
        method: 'POST',
        body: JSON.stringify(eventData || {}),
      }
    );
  }

  /**
   * Render a Jinja2 template against live HA state — POST /api/template
   * HA exposes helpers like area_entities('kitchen'), is_state('...'), states.*, etc.
   * Returns the rendered string (always a string from HA; caller parses JSON if needed).
   */
  async renderTemplate(template: string, variables?: Record<string, unknown>): Promise<string> {
    if (!this.settings.accessToken) {
      throw new Error('Home Assistant access token not configured');
    }
    const url = `${this.baseUrl}/api/template`;
    const resp = await fetch(url, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${this.settings.accessToken}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ template, ...(variables && { variables }) }),
    });
    if (!resp.ok) {
      const text = await resp.text().catch(() => '');
      throw new Error(`HA template ${resp.status}: ${text || resp.statusText}`);
    }
    return resp.text();
  }

  /**
   * Resolve an area name (case-insensitive) to the list of entity_ids assigned to it
   * in HA's area registry (includes entities whose device is in that area). Uses the
   * template endpoint so it works with long-lived access tokens over REST.
   *
   * Returns null if the template fails (area doesn't exist or rendering error) —
   * caller can fall back to friendly-name matching.
   */
  async resolveAreaEntities(areaName: string): Promise<string[] | null> {
    const safeName = areaName.replace(/'/g, "\\'");
    const tmpl = `{{ area_entities('${safeName}') | list | tojson }}`;
    try {
      const rendered = await this.renderTemplate(tmpl);
      const parsed = JSON.parse(rendered);
      if (!Array.isArray(parsed) || parsed.length === 0) return null;
      return parsed.filter((s): s is string => typeof s === 'string');
    } catch {
      return null;
    }
  }

  /**
   * Get history for an entity — GET /api/history/period/{start}
   * Returns a summarized view (min/max/avg/trend) instead of raw data points.
   */
  /**
   * History of one entity. Numeric sensors: min / max (and when) / avg /
   * trend, and with curvePoints > 0 the readings over the period as averages
   * per step, at most that many points. Before Nov 2026 there was no curve:
   * Eve wanted the temperature through the night, found HA's key in the
   * bridge's settings file and fetched the raw history herself (Nov 22).
   */
  async getHistory(entityId: string, hours: number = 24, curvePoints: number = 0): Promise<HAHistorySummary> {
    const endMs = Date.now();
    const startMs = endMs - hours * 3600 * 1000;
    const start = new Date(startMs).toISOString();
    // Without end_time HA returns one day from the start. Until Nov 26 2026
    // every ha_get_history past 24 hours got only the first day of its window:
    // a week of the east screen door "ended" six days ago.
    const data = await this.apiFetch<HAEntity[][]>(
      `/api/history/period/${start}?filter_entity_id=${entityId}&end_time=${new Date(endMs).toISOString()}&minimal_response&no_attributes`
    );

    if (!data || data.length === 0 || data[0].length === 0) {
      // Return empty summary instead of throwing — "no data" is informational,
      // not a failure. Throwing caused brokenTools blocking after 2 entities
      // had no history, preventing queries for remaining entities.
      return {
        entity_id: entityId,
        friendly_name: entityId,
        min: null,
        max: null,
        avg: null,
        trend: 'unknown' as const,
        samples: 0,
        unit: '',
        first: 'no data',
        last: 'no data',
      };
    }

    const entries = data[0];
    const entity = entries[0];
    const friendlyName = String(entity.attributes?.friendly_name || entityId);

    // Extract numeric values (and when each was read: minimal_response rows
    // carry only state + last_changed after the first)
    const numericValues: number[] = [];
    const readAt: number[] = [];
    for (const e of entries) {
      const v = parseFloat(e.state);
      if (!isNaN(v) && e.state !== 'unavailable' && e.state !== 'unknown') {
        numericValues.push(v);
        const t = Date.parse(e.last_changed || e.last_updated);
        readAt.push(Number.isFinite(t) ? Math.max(t, startMs) : startMs);
      }
    }

    if (numericValues.length === 0) {
      // Non-numeric entity (e.g. binary_sensor, switch, geocoded_location)
      // Include individual state changes so the LLM can see the full timeline
      const changes: Array<{ time: string; state: string }> = [];
      let prevState = '';
      for (const e of entries) {
        if (e.state !== 'unavailable' && e.state !== 'unknown' && e.state !== prevState) {
          changes.push({ time: e.last_changed || e.last_updated, state: e.state });
          prevState = e.state;
        }
      }
      return {
        entity_id: entityId,
        friendly_name: friendlyName,
        min: null,
        max: null,
        avg: null,
        trend: 'unknown',
        samples: entries.length,
        unit: '',
        first: entries[0].state,
        last: entries[entries.length - 1].state,
        changes: changes.slice(-100),
        runs: changes.length,
      };
    }

    const min = Math.min(...numericValues);
    const max = Math.max(...numericValues);
    const avg = numericValues.reduce((a, b) => a + b, 0) / numericValues.length;

    // Determine trend from last ~25% of readings
    let trend: 'rising' | 'falling' | 'stable' | 'unknown' = 'stable';
    if (numericValues.length >= 4) {
      const quarterIdx = Math.floor(numericValues.length * 0.75);
      const recentAvg = numericValues.slice(quarterIdx).reduce((a, b) => a + b, 0) / (numericValues.length - quarterIdx);
      const earlyAvg = numericValues.slice(0, quarterIdx).reduce((a, b) => a + b, 0) / quarterIdx;
      const diff = recentAvg - earlyAvg;
      const range = max - min || 1;
      if (diff / range > 0.1) trend = 'rising';
      else if (diff / range < -0.1) trend = 'falling';
    }

    // Try to get the unit from the full entity state
    let unit = '';
    try {
      const fullEntity = await this.getState(entityId);
      unit = String(fullEntity.attributes.unit_of_measurement || '');
    } catch { /* ignore */ }

    const round1 = (v: number) => Math.round(v * 10) / 10;
    // Readings as a person says them: 73.22 not 73.2200012207031, and a
    // 0.253 kWh day stays 0.253 (one decimal would make it 0.3).
    const tidy = (v: number) => (Math.abs(v) >= 100 ? round1(v) : Number(v.toPrecision(4)));
    const minAt = new Date(readAt[numericValues.indexOf(min)]).toISOString();
    const maxAt = new Date(readAt[numericValues.indexOf(max)]).toISOString();

    // The curve: one average per step. A sensor that reports only when it
    // changes holds its value until the next reading, so a step with no
    // reading of its own carries the last one on.
    let curve: string[] | undefined;
    let curveStep: string | undefined;
    if (curvePoints > 0) {
      const spanMin = hours * 60;
      const stepMin = CURVE_STEPS_MIN.find(s => spanMin / s <= curvePoints) ?? CURVE_STEPS_MIN[CURVE_STEPS_MIN.length - 1];
      const stepMs = stepMin * 60000;
      const firstStep = Math.floor(startMs / stepMs) * stepMs;
      curve = [];
      let i = 0;
      let carried: number | null = null;
      for (let s = firstStep; s < endMs; s += stepMs) {
        let sum = 0;
        let n = 0;
        while (i < numericValues.length && readAt[i] < s + stepMs) {
          sum += numericValues[i];
          n++;
          carried = numericValues[i];
          i++;
        }
        const v = n > 0 ? sum / n : carried;
        if (v !== null) curve.push(`${curveTime(s)} ${tidy(v)}`);
      }
      curveStep = `${stepLabel(stepMin)} averages, each labeled with the time its step starts${unit ? `, in ${unit}` : ''}`;
    }

    return {
      entity_id: entityId,
      friendly_name: friendlyName,
      min: round1(min),
      max: round1(max),
      avg: round1(avg),
      trend,
      samples: numericValues.length,
      unit,
      first: String(tidy(numericValues[0])),
      last: String(tidy(numericValues[numericValues.length - 1])),
      minAt,
      maxAt,
      ...(curve && { curve, curveStep }),
    };
  }

  async getLogbook(entityId: string, hours: number = 24): Promise<Array<{ when: string; state: string; message: string }>> {
    const start = new Date(Date.now() - hours * 3600 * 1000).toISOString();
    const end = new Date().toISOString();
    const data = await this.apiFetch<Array<{ when: string; state?: string; message?: string; entity_id?: string }>>(
      `/api/logbook/${start}?entity=${entityId}&end_time=${end}`
    );
    if (!data || data.length === 0) return [];
    return data
      .filter(e => e.entity_id === entityId)
      .map(e => ({
        when: e.when,
        state: e.state || '',
        message: e.message || '',
      }));
  }

  /**
   * Get a home status snapshot grouped by domain.
   */
  async getHomeSummary(includeOff: boolean = false): Promise<Record<string, Array<{ id: string; name: string; state: string; unit?: string; extras?: string }>>> {
    const entities = await this.listStates();
    const groups: Record<string, Array<{ id: string; name: string; state: string; unit?: string; extras?: string }>> = {};

    for (const e of entities) {
      // Skip unavailable/unknown
      if (e.state === 'unavailable' || e.state === 'unknown') continue;

      // Skip "off" entities unless includeOff
      if (!includeOff && e.state === 'off') continue;

      const domain = e.entity_id.split('.')[0];
      const friendlyName = String(e.attributes.friendly_name || e.entity_id);
      const unit = String(e.attributes.unit_of_measurement || '');

      // Build extras for specific domains
      let extras = '';
      if (domain === 'light' && e.state === 'on' && e.attributes.brightness) {
        const pct = Math.round((Number(e.attributes.brightness) / 255) * 100);
        extras = `brightness: ${pct}%`;
      }
      if (domain === 'climate') {
        const temp = e.attributes.temperature;
        const mode = e.attributes.hvac_action || e.attributes.hvac_mode;
        if (temp) extras = `target: ${temp}°`;
        if (mode) extras += (extras ? ', ' : '') + `mode: ${mode}`;
      }

      if (!groups[domain]) groups[domain] = [];
      groups[domain].push({
        id: e.entity_id,
        name: friendlyName,
        state: unit ? `${e.state} ${unit}` : e.state,
        ...(unit && { unit }),
        ...(extras && { extras }),
      });
    }

    return groups;
  }

  /**
   * Compact "glance at the house" (Phase 1, 2026-09-12). The full summary of
   * this homestead is ~1,000 entities / 51k chars and was the largest tool
   * result in the system, called on almost every grounding turn. This returns
   * what a person glancing around would notice — who's home, what's on, what's
   * open or wrong, low batteries, climate, and the key power / solar / battery /
   * temperature readings — in a few thousand chars. Everything else is one
   * `focus`, `domain` or `detail` call away (see the ha_get_home_status tool).
   */
  async getCompactHomeStatus(): Promise<Record<string, unknown>> {
    const entities = await this.listStates();
    const live = entities.filter(e => e.state !== 'unavailable' && e.state !== 'unknown');
    const name = (e: HAEntity) => String(e.attributes.friendly_name || e.entity_id);
    const domainOf = (e: HAEntity) => e.entity_id.split('.')[0];
    const cls = (e: HAEntity) => String(e.attributes.device_class || '');
    const unit = (e: HAEntity) => String(e.attributes.unit_of_measurement || '');
    const reading = (e: HAEntity) => {
      const u = unit(e);
      const v = Number(e.state);
      const val = Number.isFinite(v) ? String(Math.round(v * 10) / 10) : e.state;
      return `${name(e)}: ${val}${u ? ' ' + u : ''}`;
    };
    // Prefer the readings a person actually asks about; cap each block so a
    // house with 60 per-plug power meters still reads in one glance.
    const pick = (list: HAEntity[], prefer: RegExp, cap: number) => {
      const preferred = list.filter(e => prefer.test(name(e)) || prefer.test(e.entity_id));
      const rest = list.filter(e => !preferred.includes(e));
      return [...preferred, ...rest].slice(0, cap);
    };

    const people = live.filter(e => domainOf(e) === 'person').map(e => `${name(e)}: ${e.state}`);
    const lightsOn = live.filter(e => domainOf(e) === 'light' && e.state === 'on').map(e => {
      const b = Number(e.attributes.brightness);
      return Number.isFinite(b) && b > 0 ? `${name(e)} (${Math.round((b / 255) * 100)}%)` : name(e);
    });
    const switchesOn = live.filter(e => domainOf(e) === 'switch' && e.state === 'on').map(name);
    const ALERT_CLASSES = new Set(['motion', 'occupancy', 'door', 'window', 'opening', 'garage_door', 'problem', 'smoke', 'gas', 'carbon_monoxide', 'moisture', 'safety', 'tamper', 'vibration', 'sound']);
    const alerts = live
      .filter(e => domainOf(e) === 'binary_sensor' && e.state === 'on' && ALERT_CLASSES.has(cls(e)))
      .map(e => `${name(e)}: ${cls(e) === 'problem' ? 'problem' : cls(e) === 'motion' || cls(e) === 'occupancy' ? 'motion' : 'open'}`);
    const locks = live.filter(e => domainOf(e) === 'lock').map(e => `${name(e)}: ${e.state}`);
    const alarms = live.filter(e => domainOf(e) === 'alarm_control_panel').map(e => `${name(e)}: ${e.state}`);
    const climate = live.filter(e => domainOf(e) === 'climate').map(e => {
      const t = e.attributes.temperature; const cur = e.attributes.current_temperature;
      const mode = e.attributes.hvac_action || e.attributes.hvac_mode || e.state;
      return `${name(e)}: ${mode}${cur !== undefined ? `, now ${cur}°` : ''}${t !== undefined ? `, target ${t}°` : ''}`;
    });
    const lowBattery = live.filter(e => {
      if (domainOf(e) === 'binary_sensor') return cls(e) === 'battery' && e.state === 'on';
      if (domainOf(e) !== 'sensor' || cls(e) !== 'battery') return false;
      const v = Number(e.state); return Number.isFinite(v) && v < 20;
    }).map(reading);
    const offline = live.filter(e => domainOf(e) === 'binary_sensor' && cls(e) === 'connectivity' && e.state === 'off').map(name);
    const updates = live.filter(e => domainOf(e) === 'update' && e.state === 'on').map(name);
    const cameras = live.filter(e => domainOf(e) === 'camera').map(name);

    const sensors = live.filter(e => domainOf(e) === 'sensor');
    const ENERGY_WORDS = /solar|pv|inverter|battery|soc|grid|load|consum|house|home|total|charge|generat/i;
    const energy = pick(
      sensors.filter(e => ['power', 'energy', 'battery', 'current', 'voltage'].includes(cls(e)) && Number.isFinite(Number(e.state))),
      ENERGY_WORDS, 12,
    ).map(reading);
    const ENV_WORDS = /outdoor|outside|indoor|inside|living|bedroom|kitchen|office|shop|garage|greenhouse|barn|coop|porch|basement|attic/i;
    const environment = pick(
      sensors.filter(e => ['temperature', 'humidity'].includes(cls(e)) && Number.isFinite(Number(e.state))),
      ENV_WORDS, 12,
    ).map(reading);

    const domainCounts: Record<string, number> = {};
    for (const e of live) domainCounts[domainOf(e)] = (domainCounts[domainOf(e)] || 0) + 1;

    const parts = [
      `${live.length} live entities`,
      people.length ? `${people.length} people tracked` : '',
      `${lightsOn.length} lights on`,
      `${switchesOn.length} switches on`,
      alerts.length ? `${alerts.length} open/motion/problem` : 'nothing open, no motion, no problems',
      lowBattery.length ? `${lowBattery.length} low batteries` : '',
      offline.length ? `${offline.length} devices offline` : '',
      updates.length ? `${updates.length} updates available` : '',
    ].filter(Boolean);

    const cap = <T>(list: T[], n: number) => list.length > n
      ? { shown: list.slice(0, n), more: list.length - n }
      : list;

    return {
      summary: parts.join('; '),
      ...(people.length && { people }),
      ...(alerts.length && { alerts }),
      ...(locks.length && { locks }),
      ...(alarms.length && { alarms }),
      ...(lightsOn.length && { lights_on: cap(lightsOn, 15) }),
      ...(switchesOn.length && { switches_on: cap(switchesOn, 15) }),
      ...(climate.length && { climate }),
      ...(energy.length && { energy }),
      ...(environment.length && { environment }),
      ...(lowBattery.length && { low_batteries: lowBattery }),
      ...(offline.length && { offline_devices: cap(offline, 10) }),
      ...(updates.length && { updates_available: cap(updates, 8) }),
      ...(cameras.length && { cameras }),
      domains: domainCounts,
      hint: 'This is the compact glance. For more: focus="<keyword>" (e.g. "solar", "garage") lists every matching entity, domain="sensor" lists one domain, detail=true is the full dump.',
    };
  }

  /**
   * Format a concise sensor summary for system prompt injection (~200 token budget).
   * Only includes entities listed in promptEntities setting.
   */
  async formatSummaryForPrompt(): Promise<string> {
    if (!this.settings.promptEntities) return '';

    const entityIds = this.settings.promptEntities.split(',').map(id => id.trim()).filter(Boolean);
    if (entityIds.length === 0) return '';

    const lines: string[] = ['## HOME ENVIRONMENT'];

    for (const entityId of entityIds) {
      try {
        const entity = await this.getState(entityId);
        if (entity.state === 'unavailable' || entity.state === 'unknown') continue;

        const name = String(entity.attributes.friendly_name || entityId);
        const unit = String(entity.attributes.unit_of_measurement || '');
        const stateStr = unit ? `${entity.state}${unit}` : entity.state;

        lines.push(`- ${name} (${entityId}): ${stateStr}`);
      } catch {
        // Skip entities that fail to load
      }
    }

    // Only return if we have at least one entity
    return lines.length > 1 ? lines.join('\n') : '';
  }

  /**
   * Clear all caches.
   */
  clearCache(): void {
    stateCache.clear();
    allStatesCacheRef = { data: [], expiresAt: 0 };
  }
}
