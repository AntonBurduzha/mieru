import { setupServer } from 'msw/node'

/**
 * The network edge of every component test. It starts with no handlers: each test adds the
 * answers it needs with `server.use(...)`, and any other request fails the test.
 */
export const server = setupServer()
