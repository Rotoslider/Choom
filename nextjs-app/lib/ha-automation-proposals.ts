/**
 * Home Assistant automations the Chooms propose and Donny turns on (2026-12-17).
 *
 * Genesis asked for "something that runs without me": the house watching for her (the battery alarms) and
 * leaving her a line. Donny: "when they want to create automations it asks if I approve it automatically
 * creates them then I can review and approve or edit before turning them on."
 *
 * So a proposal is created in Home Assistant switched OFF, named "<Choom>: <what>", with her reason and any
 * caution in its description; Donny gets a Signal message, reads or edits it in HA's own editor and turns it on.
 * Until he does it can't run: a Choom can't turn on or trigger an automation she proposed while it is off
 * (refuseTurningOnProposals, checked in ha_call_service). She can revise or withdraw her own while it is off.
 *
 * Creating an automation through HA's config API turns it on at once, so it is created with a trigger that
 * never fires (PARKED_EVENT), switched off, and only then saved with its real triggers; HA keeps it off through
 * that save, through a reload and a restart (tested on his HA on 2026-12-17, the test automation deleted).
 */
import { randomBytes } from 'crypto';
import * as fs from 'fs';
import * as path from 'path';

export const PROPOSAL_PREFIX = 'choom_';
export const PARKED_EVENT = 'choom_proposal_parked_never_fired';
export const MAX_WAITING_PER_CHOOM = 5;
const MAX_CONFIG_BYTES = 16_000;
const MODES = new Set(['single', 'restart', 'queued', 'parallel']);

/** What this module needs from Home Assistant (HomeAssistantService has these; tests fake them). */
export interface AutomationHA {
  saveAutomationConfig(id: string, config: Record<string, unknown>): Promise<unknown>;
  getAutomationConfig(id: string): Promise<Record<string, unknown> | null>;
  deleteAutomationConfig(id: string): Promise<unknown>;
  /** The automation entity made from this config id, read fresh (not from a cache): null if there is none. */
  automationByConfigId(id: string): Promise<{ entity_id: string; state: string; last_triggered?: string | null } | null>;
  callService(domain: string, service: string, entityId?: string): Promise<unknown>;
}

export interface ProposalInput {
  alias?: unknown;
  why?: unknown;
  triggers?: unknown;
  conditions?: unknown;
  actions?: unknown;
  mode?: unknown;
}

export interface ProposalRecord {
  id: string;
  entity_id: string;
  choom_id: string;
  choom_name: string;
  alias: string;
  why: string;
  flags: string[];
  created_at: string;
  revised_at?: string;
  withdrawn_at?: string;
}

export interface ProposalDeps {
  ha: AutomationHA;
  /** Tells Donny (Signal, through the bridge's notification queue). */
  tellDonny(choomId: string, text: string): Promise<void>;
  storePath?: string;
  now?: () => Date;
  /** How long to wait for HA between steps (tests use 0). */
  settleMs?: number;
}

export class ProposalError extends Error {}

const storeFile = (deps: ProposalDeps) =>
  deps.storePath || process.env.CHOOM_AUTOMATION_PROPOSALS || path.join(process.cwd(), 'data', 'automation-proposals.json');

export function readProposals(file: string): ProposalRecord[] {
  try { return JSON.parse(fs.readFileSync(file, 'utf-8')) as ProposalRecord[]; } catch { return []; }
}

function writeProposals(file: string, list: ProposalRecord[]): void {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(list, null, 2));
  fs.renameSync(tmp, file);
}

/** A list of objects from what the model sent: an array, one object, or either as JSON text. */
function objects(value: unknown, what: string, required: boolean): Record<string, unknown>[] {
  let v = value;
  if (typeof v === 'string') {
    const t = v.trim();
    if (!t) v = undefined;
    else {
      try { v = JSON.parse(t); } catch {
        throw new ProposalError(`${what} must be JSON (a list of objects), not YAML or prose. Example for triggers: [{"trigger": "state", "entity_id": "binary_sensor.north_door", "to": "on"}]`);
      }
    }
  }
  if (v == null) {
    if (required) throw new ProposalError(`${what} is required: at least one.`);
    return [];
  }
  const list = Array.isArray(v) ? v : [v];
  if (list.some((x) => !x || typeof x !== 'object' || Array.isArray(x))) {
    throw new ProposalError(`${what} must be a list of objects, as Home Assistant writes them.`);
  }
  if (required && !list.length) throw new ProposalError(`${what} is required: at least one.`);
  return list as Record<string, unknown>[];
}

/** Every service an action list calls, at any depth (choose, if/then, repeat, parallel...). */
export function servicesIn(actions: unknown): string[] {
  const out = new Set<string>();
  const walk = (x: unknown) => {
    if (Array.isArray(x)) { x.forEach(walk); return; }
    if (!x || typeof x !== 'object') return;
    for (const [k, v] of Object.entries(x as Record<string, unknown>)) {
      if ((k === 'action' || k === 'service') && typeof v === 'string' && v.includes('.')) out.add(v.trim().toLowerCase());
      else walk(v);
    }
  };
  walk(actions);
  return [...out];
}

/** Plain-words cautions for Donny: what in this automation reaches the physical house or beyond. */
export function cautions(triggers: unknown, actions: unknown): string[] {
  const flags = new Set<string>();
  for (const s of servicesIn(actions)) {
    const [domain, service] = s.split('.');
    if (domain === 'lock') flags.add('it locks or unlocks a lock');
    else if (domain === 'alarm_control_panel') flags.add('it arms or disarms an alarm');
    else if (domain === 'cover') flags.add('it moves a cover (a garage door, gate or blinds)');
    else if (domain === 'climate' || domain === 'water_heater') flags.add('it changes heating or cooling');
    else if (domain === 'switch' || (domain === 'homeassistant' && /^(turn_on|turn_off|toggle)$/.test(service))) flags.add('it switches power on or off');
    else if (domain === 'automation' || domain === 'script') flags.add('it turns on, off or runs other automations or scripts');
    else if (/^(shell_command|rest_command|hassio|pyscript)$/.test(domain) || (domain === 'homeassistant' && /^(restart|stop|reload_all)$/.test(service))) flags.add('it runs commands or restarts Home Assistant');
    else if (domain === 'notify') flags.add('it sends messages');
  }
  if (JSON.stringify(triggers).includes('time_pattern')) flags.add('it runs on a repeating timer');
  return [...flags];
}

function normalize(input: ProposalInput) {
  const alias = typeof input.alias === 'string' ? input.alias.replace(/\s+/g, ' ').trim().slice(0, 80) : '';
  if (!alias) throw new ProposalError('alias is required: a short name for what it does, e.g. "Battery alarm note to my inbox".');
  const why = typeof input.why === 'string' ? input.why.trim().slice(0, 800) : '';
  if (!why) throw new ProposalError('why is required: in plain words, what it watches, what it does, and why it helps. Donny reads this first.');
  const triggers = objects(input.triggers, 'triggers', true);
  const conditions = objects(input.conditions, 'conditions', false);
  const actions = objects(input.actions, 'actions', true);
  const mode = typeof input.mode === 'string' && MODES.has(input.mode) ? input.mode : 'single';
  if (JSON.stringify({ triggers, conditions, actions }).length > MAX_CONFIG_BYTES) {
    throw new ProposalError(`That automation is too big (over ${MAX_CONFIG_BYTES / 1000} KB). Split it, or keep it simpler.`);
  }
  return { alias, why, triggers, conditions, actions, mode };
}

const slug = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'choom';
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function waitFor<T>(fn: () => Promise<T | null>, ok: (v: T) => boolean, tries: number, ms: number): Promise<T | null> {
  for (let i = 0; i < tries; i++) {
    const v = await fn();
    if (v && ok(v)) return v;
    if (ms) await sleep(ms);
  }
  return null;
}

function description(why: string, choomName: string, flags: string[], when: Date, revised: boolean): string {
  const day = when.toLocaleDateString('en-US', { timeZone: 'America/Denver', month: 'short', day: 'numeric', year: 'numeric' });
  return `${why}\n\n${revised ? 'Revised' : 'Proposed'} by ${choomName} on ${day}. It stays off until Donny turns it on.`
    + (flags.length ? `\nCareful: ${flags.join('; ')}.` : '');
}

/**
 * A new proposal, or (replaceId) a new version of one of hers that is still off.
 * Returns what to tell her; throws ProposalError with words for her when it can't.
 */
export async function proposeAutomation(
  choom: { id: string; name: string }, input: ProposalInput, deps: ProposalDeps, replaceId?: string,
): Promise<{ id: string; entity_id: string; alias: string; flags: string[]; message: string }> {
  const n = normalize(input);
  const file = storeFile(deps);
  const now = (deps.now || (() => new Date()))();
  const settle = deps.settleMs ?? 400;
  const list = readProposals(file);
  const flags = cautions(n.triggers, n.actions);
  const alias = `${choom.name}: ${n.alias}`;

  if (replaceId) {
    const rec = list.find((r) => r.id === replaceId && !r.withdrawn_at);
    if (!rec || rec.choom_id !== choom.id) throw new ProposalError(`${replaceId} is not one of your proposals. list_automation_proposals shows yours.`);
    const live = await deps.ha.automationByConfigId(rec.id);
    if (!live) throw new ProposalError(`${rec.alias} is gone from Home Assistant (Donny may have deleted it). Propose it again if it is still wanted.`);
    if (live.state === 'on') throw new ProposalError(`Donny has turned "${rec.alias}" on, so it is his now. Propose a new one for the change instead, and say what it replaces.`);
    await deps.ha.saveAutomationConfig(rec.id, {
      id: rec.id, alias, description: description(n.why, choom.name, flags, now, true), mode: n.mode,
      triggers: n.triggers, conditions: n.conditions, actions: n.actions,
    });
    const after = await waitFor(() => deps.ha.automationByConfigId(rec.id), () => true, 10, settle);
    if (after?.state === 'on') {
      await deps.ha.callService('automation', 'turn_off', after.entity_id);
      throw new ProposalError('Home Assistant turned it on while saving the change; it was switched off again. Tell Donny.');
    }
    Object.assign(rec, { alias, why: n.why, flags, revised_at: now.toISOString(), entity_id: after?.entity_id || rec.entity_id });
    writeProposals(file, list);
    await deps.tellDonny(choom.id, `${choom.name} revised her Home Assistant automation "${alias}". Why: ${n.why}`
      + `${flags.length ? `\nCareful: ${flags.join('; ')}.` : ''}\nStill off: Settings → Automations → "${alias}" to read it and turn it on.`);
    return { id: rec.id, entity_id: rec.entity_id, alias, flags, message: `Revised and still off. Donny has been told; it runs only once he turns it on.` };
  }

  const waiting: ProposalRecord[] = [];
  for (const r of list.filter((x) => x.choom_id === choom.id && !x.withdrawn_at)) {
    const live = await deps.ha.automationByConfigId(r.id);
    if (live && live.state !== 'on') waiting.push(r);
  }
  if (waiting.length >= MAX_WAITING_PER_CHOOM) {
    throw new ProposalError(`You have ${waiting.length} proposals waiting for Donny already (${waiting.map((r) => `"${r.alias}"`).join(', ')}). Wait for him, or revise or withdraw one first.`);
  }

  const id = `${PROPOSAL_PREFIX}${slug(choom.name)}_${now.toISOString().slice(0, 10).replace(/-/g, '')}_${randomBytes(2).toString('hex')}`;
  const base = { id, alias, description: description(n.why, choom.name, flags, now, false), mode: n.mode, conditions: n.conditions, actions: n.actions };
  // 1. parked: a trigger that never fires, so the moment HA has it on does nothing
  await deps.ha.saveAutomationConfig(id, { ...base, triggers: [{ trigger: 'event', event_type: PARKED_EVENT }] });
  const created = await waitFor(() => deps.ha.automationByConfigId(id), () => true, 20, settle);
  if (!created) {
    await deps.ha.deleteAutomationConfig(id).catch(() => {});
    throw new ProposalError('Home Assistant did not make the automation (it may have refused the config). Check the triggers and actions against its documentation and try again.');
  }
  // 2. off, and checked off
  await deps.ha.callService('automation', 'turn_off', created.entity_id);
  const off = await waitFor(() => deps.ha.automationByConfigId(id), (v) => v.state === 'off', 10, settle);
  if (!off) {
    await deps.ha.deleteAutomationConfig(id).catch(() => {});
    throw new ProposalError('Home Assistant would not switch the new automation off, so it was deleted. Nothing was left behind.');
  }
  // 3. its real triggers, still off
  await deps.ha.saveAutomationConfig(id, { ...base, triggers: n.triggers });
  const saved = await waitFor(() => deps.ha.automationByConfigId(id), () => true, 10, settle);
  if (!saved || saved.state !== 'off') {
    if (saved) await deps.ha.callService('automation', 'turn_off', saved.entity_id).catch(() => {});
    await deps.ha.deleteAutomationConfig(id).catch(() => {});
    throw new ProposalError('Home Assistant did not keep it off after saving its triggers, so it was deleted. Nothing was left behind.');
  }
  list.push({ id, entity_id: saved.entity_id, choom_id: choom.id, choom_name: choom.name, alias, why: n.why, flags, created_at: now.toISOString() });
  writeProposals(file, list);
  await deps.tellDonny(choom.id, `${choom.name} proposes a Home Assistant automation: "${alias}".\nWhy: ${n.why}`
    + `${flags.length ? `\nCareful: ${flags.join('; ')}.` : ''}\nIt is off until you turn it on: Settings → Automations → "${alias}" (edit it there if you like).`);
  return {
    id, entity_id: saved.entity_id, alias, flags,
    message: 'Created in Home Assistant, switched off, and Donny has been told by Signal. It runs only once he turns it on; you can revise it (replace_id) or withdraw it while it is off.',
  };
}

export async function withdrawProposal(choom: { id: string; name: string }, id: string, deps: ProposalDeps): Promise<string> {
  const file = storeFile(deps);
  const list = readProposals(file);
  const rec = list.find((r) => r.id === id && !r.withdrawn_at);
  if (!rec || rec.choom_id !== choom.id) throw new ProposalError(`${id} is not one of your proposals. list_automation_proposals shows yours.`);
  const live = await deps.ha.automationByConfigId(id);
  if (live?.state === 'on') throw new ProposalError(`Donny has turned "${rec.alias}" on, so it is his now: ask him if it should go.`);
  if (live) await deps.ha.deleteAutomationConfig(id);
  rec.withdrawn_at = (deps.now || (() => new Date()))().toISOString();
  writeProposals(file, list);
  return `"${rec.alias}" withdrawn${live ? ' and deleted from Home Assistant' : ' (it was already gone from Home Assistant)'}.`;
}

export async function listProposals(choomId: string | null, deps: ProposalDeps) {
  const out = [];
  for (const r of readProposals(storeFile(deps)).filter((x) => !x.withdrawn_at && (!choomId || x.choom_id === choomId))) {
    const live = await deps.ha.automationByConfigId(r.id);
    out.push({
      id: r.id, alias: r.alias, by: r.choom_name, proposed: r.created_at.slice(0, 10),
      state: !live ? 'deleted (gone from Home Assistant)' : live.state === 'on' ? 'on (Donny turned it on)' : 'off (waiting for Donny, or he turned it off)',
      ...(live?.last_triggered ? { last_ran: live.last_triggered } : {}),
      ...(r.flags.length ? { careful: r.flags } : {}),
    });
  }
  return out;
}

/**
 * ha_call_service's check: a Choom can't turn on, toggle on or trigger an automation a Choom proposed while it
 * is off. Returns the refusal to give her, or null. Targets it can't see into (areas, devices, "all") are
 * refused for automation services, so a proposal can't be switched on as part of a group.
 */
export async function refuseTurningOnProposals(
  domain: string, service: string,
  target: { entity_id?: string | string[]; area_id?: unknown; device_id?: unknown; label_id?: unknown; floor_id?: unknown } | undefined,
  entityId: string | undefined,
  ha: { getState(id: string): Promise<{ state: string; attributes?: Record<string, unknown> }> },
): Promise<string | null> {
  if (domain !== 'automation' && domain !== 'homeassistant') return null;
  if (!/^(turn_on|toggle|trigger)$/.test(service)) return null;
  const ids = [entityId, ...(Array.isArray(target?.entity_id) ? target!.entity_id : [target?.entity_id])]
    .filter((x): x is string => typeof x === 'string' && !!x)
    .flatMap((x) => x.split(',').map((s) => s.trim()).filter(Boolean));
  const opaque = ids.includes('all') || !!(target?.area_id || target?.device_id || target?.label_id || target?.floor_id);
  if (opaque && domain === 'automation') {
    return 'Name the automation by its entity_id: automations are not switched on by area, device or "all" (the ones a Choom proposed stay off until Donny turns them on).';
  }
  for (const id of ids.filter((x) => x.startsWith('automation.'))) {
    let st: { state: string; attributes?: Record<string, unknown> };
    try { st = await ha.getState(id); } catch { continue; }
    const cfgId = String(st.attributes?.id ?? '');
    if (cfgId.startsWith(PROPOSAL_PREFIX) && st.state !== 'on') {
      return `${id} is an automation a Choom proposed, and it is still off: only Donny turns it on (Settings → Automations in Home Assistant). It can't be run by hand while off either. To change it, use propose_automation with replace_id.`;
    }
  }
  return null;
}
