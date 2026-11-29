/**
 * 2026-11-29: the gate camera (a battery Reolink on the hub) answers Home
 * Assistant's camera_proxy with 500 when asleep: its full-size picture takes
 * longer than HA's fixed 10 s. Its Fluent feed answered every time (5 s from
 * asleep, 1 s awake), and right after that the full-size one came in 3.7 s.
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import type { HAEntity } from '@/lib/homeassistant-service';

const ent = (entity_id: string, friendly_name: string): HAEntity =>
  ({ entity_id, state: 'idle', attributes: { friendly_name }, last_changed: '', last_updated: '' });
const STATES: HAEntity[] = [
  ent('camera.outside_gate_clear', 'Gate Clear'),
  ent('camera.outside_gate_fluent', 'Gate Fluent'),
  ent('camera.outside_gate_snapshots_clear', 'Gate Snapshots clear'),
  ent('camera.outside_gate_snapshots_fluent', 'Gate Snapshots fluent'),
  ent('camera.tower_camera_live_feed', 'Tower Camera Live Feed'),
];
jest.mock('@/lib/homeassistant-service', () => ({
  HomeAssistantService: class {
    async listStates(domain?: string) { return domain ? STATES.filter(e => e.entity_id.startsWith(`${domain}.`)) : STATES; }
    async getState(id: string) {
      const e = STATES.find(s => s.entity_id === id);
      if (!e) throw new Error('HA API 404: Entity not found');
      return e;
    }
    async callService() { return []; }
    async verifyServiceExists() { return true; }
    async renderTemplate() { return 'unknown'; }
    async getLogbook() { return []; }
  },
}));
jest.mock('@/skills/core/image-analysis/handler', () => ({ __esModule: true, default: class { execute() { return { result: null }; } } }));
jest.mock('@/lib/db', () => ({ __esModule: true, default: { generatedImage: { create: jest.fn(async () => ({ id: 'img1' })) } } }));
jest.mock('@/lib/captured-images', () => ({
  cameraSnapshotFolder: (slug: string) => `selfies_${slug}/camera`,
  pruneExpiredCaptures: jest.fn(async () => undefined),
  CAPTURE_RETENTION_HOURS: 72,
}));
jest.mock('@/lib/glass-camera', () => ({ askGlassCamera: jest.fn(), isGlassCameraName: () => false }));
let root: string;
jest.mock('@/lib/config', () => ({ ...jest.requireActual('@/lib/config'), get WORKSPACE_ROOT() { return root; } }));

import HomeAssistantHandler, { smallerFeedsOf } from '@/skills/core/home-assistant/handler';

/**
 * What Next.js does to every fetch response on the server (clone-response.js):
 * tee the body and hand back one branch. Cancelling that branch then waits for
 * the other one, which nobody reads: Aloy's 08:39 snapshot hung there for good.
 */
const untouched: ReadableStream[] = [];
function likeNext(r: Response): Response {
  if (!r.body) return r;
  const [kept, given] = r.body.tee();
  untouched.push(kept);
  return new Response(given, { status: r.status, headers: r.headers });
}

const BIG = new Uint8Array(200_000).fill(0xaa);
const SMALL = new Uint8Array(60_000).fill(0xbb);
const asked: string[] = [];
/** answers[entity] = statuses in order (200 = picture); unknown ids 404. */
function haAnswers(answers: Record<string, number[]>) {
  asked.length = 0;
  global.fetch = jest.fn(async (url: string | URL) => {
    const id = String(url).split('/api/camera_proxy/')[1];
    asked.push(id);
    const next = answers[id]?.shift();
    if (next === undefined) return likeNext(new Response('404: Not Found', { status: 404 }));
    if (next !== 200) return likeNext(new Response('500: Internal Server Error', { status: 500 }));
    return likeNext(new Response(id.includes('fluent') ? SMALL : BIG, { status: 200, headers: { 'Content-Type': 'image/jpeg' } }));
  }) as unknown as typeof fetch;
}

beforeEach(() => { root = fs.mkdtempSync(path.join(os.tmpdir(), 'ha-sleepy-')); });
afterEach(() => fs.rmSync(root, { recursive: true, force: true }));

const handler = new HomeAssistantHandler();
const ctx = () => ({
  choom: { name: 'Genesis' }, choomId: 'c1', send: jest.fn(),
  sessionFileCount: { created: 0, maxAllowed: 50 },
  settings: { homeAssistant: { baseUrl: 'http://ha.test:8123', accessToken: 't', injectIntoPrompt: false, cacheSeconds: 30 } },
}) as never;
const snap = (entity_id: string) => handler.execute({ id: 't1', name: 'ha_get_camera_snapshot', arguments: { entity_id } }, ctx());
const out = (r: { result: unknown }) => r.result as Record<string, unknown>;
const savedBytes = (r: { result: unknown }) => fs.statSync(path.join(root, String(out(r).path))).size;

test('smallerFeedsOf: Reolink full-size feeds only', () => {
  expect(smallerFeedsOf('camera.outside_gate_clear')).toEqual(['camera.outside_gate_fluent', 'camera.outside_gate_snapshots_fluent']);
  expect(smallerFeedsOf('camera.outside_gate_snapshots_clear')).toEqual(['camera.outside_gate_snapshots_fluent', 'camera.outside_gate_fluent']);
  expect(smallerFeedsOf('camera.outside_gate_balanced')).toEqual(['camera.outside_gate_fluent', 'camera.outside_gate_snapshots_fluent']);
  expect(smallerFeedsOf('camera.outside_gate_fluent')).toEqual([]);
  expect(smallerFeedsOf('camera.tower_camera_live_feed')).toEqual([]);
});

test('asleep: the small picture wakes it, and the full-size one then comes on the second try', async () => {
  haAnswers({ 'camera.outside_gate_clear': [500, 200], 'camera.outside_gate_fluent': [200] });
  const r = await snap('camera.outside_gate_clear');
  expect(r.error).toBeUndefined();
  expect(asked).toEqual(['camera.outside_gate_clear', 'camera.outside_gate_fluent', 'camera.outside_gate_clear']);
  expect(out(r).smaller_picture).toBeUndefined();
  expect(savedBytes(r)).toBe(BIG.length);
  expect(String(out(r).message)).toMatch(/second try worked/);
});

test('still too slow: keeps the small picture and says so', async () => {
  haAnswers({ 'camera.outside_gate_clear': [500, 500], 'camera.outside_gate_fluent': [200] });
  const r = await snap('camera.outside_gate_clear');
  expect(r.error).toBeUndefined();
  expect(out(r).entity_id).toBe('camera.outside_gate_clear');
  expect(out(r).feed).toBe('camera.outside_gate_fluent');
  expect(out(r).smaller_picture).toBe(true);
  expect(savedBytes(r)).toBe(SMALL.length);
  expect(String(out(r).message)).toMatch(/smaller picture from camera\.outside_gate_fluent.*real, current frame/);
});

test('a missing small feed is skipped for the next one', async () => {
  haAnswers({ 'camera.outside_gate_snapshots_clear': [500, 500], 'camera.outside_gate_fluent': [200] });
  const r = await snap('camera.outside_gate_snapshots_clear');
  expect(asked).toEqual(['camera.outside_gate_snapshots_clear', 'camera.outside_gate_snapshots_fluent', 'camera.outside_gate_fluent', 'camera.outside_gate_snapshots_clear']);
  expect(out(r).feed).toBe('camera.outside_gate_fluent');
});

test('everything fails: one error that says not to retry straight away', async () => {
  haAnswers({ 'camera.outside_gate_clear': [500], 'camera.outside_gate_fluent': [500], 'camera.outside_gate_snapshots_fluent': [500] });
  const r = await snap('camera.outside_gate_clear');
  expect(r.error).toMatch(/camera_proxy 500/);
  expect(r.error).toMatch(/smaller feed .* did not answer either/);
  expect(r.error).toMatch(/few minutes/);
});

test('a camera without a smaller feed behaves as before', async () => {
  haAnswers({ 'camera.tower_camera_live_feed': [500] });
  const r = await snap('camera.tower_camera_live_feed');
  expect(asked).toEqual(['camera.tower_camera_live_feed']);
  expect(r.error).toMatch(/camera_proxy 500/);
  expect(r.error).not.toMatch(/smaller feed/);
});
