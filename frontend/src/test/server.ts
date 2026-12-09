import { setupServer } from 'msw/node';

/** MSW server for tests only. Each test registers its handlers with server.use(...). */
export const server = setupServer();

export const API = 'http://localhost/api/v1';
