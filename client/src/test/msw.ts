import { setupServer } from "msw/node";

/** Shared MSW server. Add handlers per test with server.use(...); they reset after each test. */
export const server = setupServer();
