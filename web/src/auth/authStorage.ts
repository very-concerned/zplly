const STORAGE_KEY = "zplly.ui.apiKey.v1";

export class SessionKeyStore {
  #value: string | null;

  constructor(initial: string | null) {
    this.#value = initial;
  }

  get(): string | null {
    return this.#value;
  }

  set(value: string | null): void {
    this.#value = value;
  }
}

export function loadStoredApiKey(): string | null {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    return value !== null && value.trim() !== "" ? value : null;
  } catch {
    // Storage can be unavailable (privacy mode, blocked storage); use memory only.
    return null;
  }
}

export function storeApiKey(apiKey: string): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, apiKey);
  } catch {
    // Ignore storage failures: the verified key still works for this session.
  }
}

export function clearStoredApiKey(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Ignore storage failures.
  }
}
