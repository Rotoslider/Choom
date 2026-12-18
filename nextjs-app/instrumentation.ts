/**
 * Runs once when the server starts (Next.js instrumentation hook).
 * Starts the Home Assistant note listener (lib/ha-event-listener.ts, 2026-12-17), so automations can leave
 * the Chooms notes. A failure here is logged and never stops the app.
 */
export async function register() {
  if (process.env.NEXT_RUNTIME !== 'nodejs') return;
  try {
    const { ensureHaEventListener } = await import('./lib/ha-event-listener');
    ensureHaEventListener();
  } catch (e) {
    console.warn('Home Assistant note listener did not start:', e);
  }
}
