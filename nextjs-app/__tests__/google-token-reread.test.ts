/**
 * Dec 17: Donny's Google password change revoked the sign-in. He re-authorized
 * (new token.json) and the bridge was restarted, but the app's Google client had
 * read token.json once at start-up and kept refreshing with the revoked token, so
 * every Choom Google tool failed with invalid_grant. When Google refuses the held
 * token, the client now rereads token.json once and retries with a newer sign-in.
 */
const mockReadFile = jest.fn();
const mockWriteFile = jest.fn();
// stable handles: jest.resetModules() gives each test a fresh client (and a fresh mock module); names start with "mock" for jest.mock hoisting
jest.mock('fs/promises', () => ({
  readFile: (...a: unknown[]) => mockReadFile(...a),
  writeFile: (...a: unknown[]) => mockWriteFile(...a),
}));

const tokenFile = (refresh: string) => JSON.stringify({
  token: `at-${refresh}`,
  refresh_token: refresh,
  client_id: 'client',
  client_secret: 'secret',
  scopes: [],
  expiry: new Date(Date.now() - 1000).toISOString(), // expired: first use refreshes
});

let file: string;
let revoked: Set<string>;
let refreshesTried: string[];

beforeEach(() => {
  jest.resetModules();
  jest.spyOn(console, 'log').mockImplementation(() => {});
  jest.spyOn(console, 'error').mockImplementation(() => {});
  file = tokenFile('old-sign-in');
  revoked = new Set();
  refreshesTried = [];
  mockReadFile.mockImplementation(async () => file);
  mockWriteFile.mockReset();
  global.fetch = jest.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith('/token')) { // Google's token endpoint
      const rt = new URLSearchParams(String(init!.body)).get('refresh_token')!;
      refreshesTried.push(rt);
      if (revoked.has(rt)) {
        return { ok: false, status: 400, text: async () => '{"error":"invalid_grant","error_description":"Token has been expired or revoked."}' } as unknown as Response;
      }
      return { ok: true, status: 200, json: async () => ({ access_token: `at-${rt}`, expires_in: 3600 }) } as unknown as Response;
    }
    const auth = (init!.headers as Record<string, string>).Authorization;
    if (revoked.has(auth.replace('Bearer at-', ''))) {
      return { ok: false, status: 401, text: async () => 'unauthorized' } as unknown as Response;
    }
    return { ok: true, status: 200, json: async () => ({ items: [{ id: '1', title: 'Groceries' }] }) } as unknown as Response;
  }) as typeof fetch;
});

afterEach(() => jest.restoreAllMocks());

const client = () => require('../lib/google-client').getGoogleClient();

test('a re-authorization in token.json is picked up without restarting the app', async () => {
  const google = client();
  await expect(google.getTaskLists()).resolves.toHaveLength(1); // running on the old sign-in

  revoked.add('old-sign-in');       // password changed
  file = tokenFile('new-sign-in');  // Donny re-authorized

  await expect(google.getTaskLists()).resolves.toEqual([{ id: '1', title: 'Groceries' }]);
  expect(refreshesTried).toEqual(['old-sign-in', 'old-sign-in', 'new-sign-in']);
  const written = JSON.parse(mockWriteFile.mock.calls.at(-1)[1]);
  expect(written.refresh_token).toBe('new-sign-in');
  expect(written.token).toBe('at-new-sign-in');
});

test('with no newer sign-in on disk it reports the refusal and tries only once', async () => {
  revoked.add('old-sign-in');
  await expect(client().getTaskLists()).rejects.toThrow(/Token refresh failed \(400\).*invalid_grant/);
  expect(refreshesTried).toEqual(['old-sign-in']);
  expect(mockWriteFile).not.toHaveBeenCalled();
});

test('an unreadable token.json on the reread still reports the original refusal', async () => {
  const google = client();
  await google.getTaskLists();
  revoked.add('old-sign-in');
  mockReadFile.mockRejectedValue(new Error('EACCES'));
  await expect(google.getTaskLists()).rejects.toThrow(/Token refresh failed \(400\)/);
  expect(refreshesTried).toEqual(['old-sign-in', 'old-sign-in']);
});
