/**
 * Automations the Chooms propose and Donny turns on (lib/ha-automation-proposals.ts, 2026-12-17).
 * The fake Home Assistant behaves as his did in the live test: an automation is on when created, a
 * turn_off sticks, and saving a new config keeps the state it had.
 */
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import {
  proposeAutomation, withdrawProposal, listProposals, refuseTurningOnProposals, cautions, ProposalError,
  PARKED_EVENT, type AutomationHA,
} from '@/lib/ha-automation-proposals';

class FakeHA implements AutomationHA {
  configs = new Map<string, Record<string, unknown>>();
  states = new Map<string, string>();
  saves: Array<{ id: string; triggers: unknown; stateBefore: string | undefined }> = [];
  keepOnAfterSave = false;
  async saveAutomationConfig(id: string, config: Record<string, unknown>) {
    this.saves.push({ id, triggers: config.triggers, stateBefore: this.states.get(id) });
    if (!this.configs.has(id) || this.keepOnAfterSave) this.states.set(id, 'on');
    this.configs.set(id, config);
    return { result: 'ok' };
  }
  async getAutomationConfig(id: string) { return this.configs.get(id) ?? null; }
  async deleteAutomationConfig(id: string) { this.configs.delete(id); this.states.delete(id); return { result: 'ok' }; }
  async automationByConfigId(id: string) {
    return this.configs.has(id) ? { entity_id: `automation.${id}`, state: this.states.get(id) || 'on', last_triggered: null } : null;
  }
  async callService(domain: string, service: string, entityId?: string) {
    const id = entityId!.replace('automation.', '');
    if (domain === 'automation' && service === 'turn_off') this.states.set(id, 'off');
    if (domain === 'automation' && service === 'turn_on') this.states.set(id, 'on');
    return [];
  }
}

let dir: string;
let ha: FakeHA;
let told: Array<{ choomId: string; text: string }>;
const deps = () => ({ ha, storePath: path.join(dir, 'proposals.json'), settleMs: 0, tellDonny: async (choomId: string, text: string) => { told.push({ choomId, text }); } });
const genesis = { id: 'g1', name: 'Genesis' };
const aloy = { id: 'a1', name: 'Aloy' };
const battery = {
  alias: 'Battery alarm note to my inbox',
  why: 'The BMS alarms only reach the HA bell; this tells me so I can check the bank.',
  triggers: [{ trigger: 'event', event_type: 'automation_triggered', event_data: { entity_id: 'automation.bms_battery_offline' } }],
  actions: [{ event: 'choom_note', event_data: { to: 'genesis', text: 'Battery alarm', wake: true } }],
};

beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'proposals-'));
  ha = new FakeHA();
  told = [];
});
afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

test('a proposal is made parked, switched off, then given its real triggers, and stays off; Donny is told', async () => {
  const r = await proposeAutomation(genesis, battery, deps());
  expect(r.id).toMatch(/^choom_genesis_\d{8}_[0-9a-f]{4}$/);
  expect(r.alias).toBe('Genesis: Battery alarm note to my inbox');
  expect(ha.saves.map((s) => s.triggers)).toEqual([[{ trigger: 'event', event_type: PARKED_EVENT }], battery.triggers]);
  expect(ha.saves[1].stateBefore).toBe('off');   // it was off before its real triggers went in
  expect(ha.states.get(r.id)).toBe('off');
  const cfg = ha.configs.get(r.id)!;
  expect(cfg.description).toContain('stays off until Donny turns it on');
  expect(cfg.description).toContain(battery.why);
  expect(told).toHaveLength(1);
  expect(told[0].text).toContain('Genesis proposes a Home Assistant automation: "Genesis: Battery alarm note to my inbox"');
  expect(told[0].text).toContain('Settings → Automations');
});

test('cautions go to Donny and into the description', async () => {
  const r = await proposeAutomation(genesis, { ...battery, actions: [{ action: 'lock.unlock', target: { entity_id: 'lock.north_door' } }] }, deps());
  expect(r.flags).toEqual(['it locks or unlocks a lock']);
  expect(String(ha.configs.get(r.id)!.description)).toContain('Careful: it locks or unlocks a lock.');
  expect(told[0].text).toContain('Careful: it locks or unlocks a lock.');
  expect(cautions([{ trigger: 'time_pattern', minutes: '/5' }], [{ choose: [{ sequence: [{ service: 'switch.turn_on' }] }] }]))
    .toEqual(['it switches power on or off', 'it runs on a repeating timer']);
});

test('if Home Assistant will not keep it off, it is deleted and she is told why', async () => {
  ha.keepOnAfterSave = true;
  await expect(proposeAutomation(genesis, battery, deps())).rejects.toThrow(/did not keep it off.*deleted/);
  expect(ha.configs.size).toBe(0);
  expect(told).toHaveLength(0);
});

test('what she sends is checked, with words she can act on', async () => {
  await expect(proposeAutomation(genesis, { ...battery, why: '' }, deps())).rejects.toThrow(/why is required/);
  await expect(proposeAutomation(genesis, { ...battery, triggers: 'trigger: state\nentity_id: x' }, deps())).rejects.toThrow(/must be JSON/);
  await expect(proposeAutomation(genesis, { ...battery, actions: [] }, deps())).rejects.toThrow(/actions is required/);
  const r = await proposeAutomation(genesis, { ...battery, triggers: JSON.stringify(battery.triggers[0]) }, deps());
  expect(ha.configs.get(r.id)!.triggers).toEqual(battery.triggers);   // one object, as JSON text, is fine
});

test('she can revise or withdraw her own while it is off, not once Donny turned it on, never a sister\'s', async () => {
  const r = await proposeAutomation(genesis, battery, deps());
  await expect(proposeAutomation(aloy, battery, deps(), r.id)).rejects.toThrow(/not one of your proposals/);
  const rev = await proposeAutomation(genesis, { ...battery, alias: 'Battery note v2' }, deps(), r.id);
  expect(rev.alias).toBe('Genesis: Battery note v2');
  expect(ha.states.get(r.id)).toBe('off');
  expect(told[1].text).toContain('revised');
  ha.states.set(r.id, 'on');   // Donny turns it on
  await expect(proposeAutomation(genesis, battery, deps(), r.id)).rejects.toThrow(/Donny has turned .* on/);
  await expect(withdrawProposal(genesis, r.id, deps())).rejects.toThrow(/his now/);
  ha.states.set(r.id, 'off');
  await expect(withdrawProposal(aloy, r.id, deps())).rejects.toThrow(/not one of your proposals/);
  expect(await withdrawProposal(genesis, r.id, deps())).toMatch(/withdrawn and deleted/);
  expect(ha.configs.has(r.id)).toBe(false);
  expect(await listProposals(genesis.id, deps())).toEqual([]);
});

test('at most five wait for Donny at once', async () => {
  for (let i = 0; i < 5; i++) await proposeAutomation(genesis, { ...battery, alias: `n${i}` }, deps());
  await expect(proposeAutomation(genesis, battery, deps())).rejects.toThrow(/5 proposals waiting/);
  await proposeAutomation(aloy, battery, deps());   // her sisters have their own five
  const list = await listProposals(null, deps());
  expect(list).toHaveLength(6);
  expect(list[0].state).toMatch(/^off/);
});

describe('only Donny turns a proposal on', () => {
  const states: Record<string, { state: string; attributes: Record<string, unknown> }> = {
    'automation.genesis_battery': { state: 'off', attributes: { id: 'choom_genesis_20261217_ab12' } },
    'automation.genesis_on': { state: 'on', attributes: { id: 'choom_genesis_20261217_cd34' } },
    'automation.donny_porch': { state: 'off', attributes: { id: '1700000000000' } },
  };
  const fake = { getState: async (id: string) => { if (!states[id]) throw new Error('404'); return states[id]; } };
  const refuse = (domain: string, service: string, entity?: string, target?: Record<string, unknown>) =>
    refuseTurningOnProposals(domain, service, target as never, entity, fake);

  test('turn_on, toggle and trigger are refused for a proposal that is still off', async () => {
    for (const s of ['turn_on', 'toggle', 'trigger']) expect(await refuse('automation', s, 'automation.genesis_battery')).toMatch(/only Donny turns it on/);
    expect(await refuse('homeassistant', 'turn_on', undefined, { entity_id: ['light.desk', 'automation.genesis_battery'] })).toMatch(/only Donny/);
    expect(await refuse('automation', 'turn_on', 'automation.genesis_battery, automation.donny_porch')).toMatch(/only Donny/);
  });
  test('"all", areas and devices are refused for automation services', async () => {
    expect(await refuse('automation', 'turn_on', 'all')).toMatch(/by its entity_id/);
    expect(await refuse('automation', 'turn_on', undefined, { area_id: 'office' })).toMatch(/by its entity_id/);
  });
  test('everything else is as before', async () => {
    expect(await refuse('automation', 'turn_off', 'automation.genesis_battery')).toBeNull();
    expect(await refuse('automation', 'trigger', 'automation.genesis_on')).toBeNull();   // he turned it on
    expect(await refuse('automation', 'turn_on', 'automation.donny_porch')).toBeNull();   // his own
    expect(await refuse('light', 'turn_on', 'light.desk')).toBeNull();
    expect(await refuse('homeassistant', 'turn_on', undefined, { area_id: 'office' })).toBeNull();
  });
});

test('a ProposalError is what she sees', () => {
  expect(new ProposalError('x')).toBeInstanceOf(Error);
});
