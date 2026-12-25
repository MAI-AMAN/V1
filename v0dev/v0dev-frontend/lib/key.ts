/** The person's Gemini key. It stays in this browser and is sent only with requests that need Gemini. */
const NAME = "v0dev-gemini-key";
const listeners = new Set<() => void>();
// Used when the browser blocks storage, such as in some private windows. Lasts until the tab closes.
let temporary: string | null = null;

export function readKey(): string | null {
  try {
    return window.localStorage.getItem(NAME) ?? temporary;
  } catch {
    return temporary;
  }
}

export function saveKey(key: string | null) {
  temporary = key;
  try {
    if (key) window.localStorage.setItem(NAME, key);
    else window.localStorage.removeItem(NAME);
  } catch {
    // The temporary copy above is enough for this visit.
  }
  listeners.forEach((listener) => listener());
}

export function watchKey(listener: () => void) {
  // Another tab changed the key, so the copy kept here is out of date.
  const changed = (event: StorageEvent) => {
    if (event.key !== null && event.key !== NAME) return;
    temporary = null;
    listener();
  };
  listeners.add(listener);
  window.addEventListener("storage", changed);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", changed);
  };
}
