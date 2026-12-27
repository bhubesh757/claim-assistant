import { httpApi } from "./http";
import { mockApi } from "./mock";
import type { Api } from "./types";

export const MOCK = import.meta.env.VITE_MOCK === "1" || import.meta.env.VITE_MOCK === "true";

// The only switch between the real API and the in-browser fake.
export const api: Api = MOCK ? mockApi : httpApi;
export { API_URL } from "./http";
