import { createMemoryHistory } from '@tanstack/react-router';
import { vi } from 'vitest';

export interface StartConfig {
  url?: string;
  app?: { name?: string; version?: string; environment?: string };
  user?: unknown;
  instrumentations?: unknown[];
  sessionTracking?: { persistent?: boolean };
  trackGeolocation?: boolean;
  ignoreErrors?: (string | RegExp)[];
  beforeSend?: (item: unknown) => unknown;
}

// What `mockFaroSdk` puts in place of @grafana/faro-web-sdk
export const sdk = {
  api: {
    pushError: vi.fn<(error: Error) => void>(),
    pushEvent: vi.fn<(name: string, attributes?: Record<string, string>) => void>(),
    setView: vi.fn<(view: { name: string }) => void>(),
    setUser: vi.fn<(user: unknown) => void>(),
  },
  initializeFaro: vi.fn<(config: StartConfig) => unknown>(),
  getWebInstrumentations: vi.fn<(options?: { captureConsole?: boolean }) => unknown[]>(),
};

export const WEB_INSTRUMENTATIONS = { instrumentations: 'web' };
export const COLLECTOR = 'https://faro-collector.test/collect/0123456789abcdef';

/**
 * For a `beforeEach`: the mocks cleared, the modules reset and the SDK mocked. The started
 * Faro is module state, so each test then imports a fresh faro.ts.
 */
export function mockFaroSdk(): void {
  vi.clearAllMocks();
  sdk.initializeFaro.mockImplementation(() => ({ api: sdk.api }));
  sdk.getWebInstrumentations.mockImplementation(() => [WEB_INSTRUMENTATIONS]);
  vi.resetModules();
  vi.doMock('@grafana/faro-web-sdk', () => ({
    initializeFaro: sdk.initializeFaro,
    getWebInstrumentations: sdk.getWebInstrumentations,
    faro: { api: sdk.api },
  }));
}

/** The app's router on /login, imported after the reset, so it uses the fresh modules. */
export async function createTestRouter() {
  const { createAppRouter } = await import('@/app/router');
  const { createTestQueryClient } = await import('@/test/render');
  return createAppRouter({
    queryClient: createTestQueryClient(),
    history: createMemoryHistory({ initialEntries: ['/login'] }),
  });
}

export function pushedEvents() {
  return sdk.api.pushEvent.mock.calls.map(([name, attributes]) => ({ name, attributes }));
}
