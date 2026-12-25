"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogDescription, DialogPopup, DialogTitle } from "@/components/ui/dialog";
import { checkKey } from "@/lib/api";
import { readKey, saveKey, watchKey } from "@/lib/key";

interface KeyControls {
  hasKey: boolean;
  /** Opens the key dialog. Resolves to true once a key is saved, or false if it is closed. */
  askForKey: () => Promise<boolean>;
  /** Asks only when there is no key yet. */
  ensureKey: () => Promise<boolean>;
}

const KeyContext = createContext<KeyControls | null>(null);

export function useKey() {
  const controls = useContext(KeyContext);
  if (!controls) throw new Error("useKey needs a KeyProvider");
  return controls;
}

export function KeyProvider({ children }: { children: React.ReactNode }) {
  const hasKey = useSyncExternalStore(watchKey, () => Boolean(readKey()), () => false);
  const [open, setOpen] = useState(false);
  const answer = useRef<((saved: boolean) => void) | null>(null);

  const finish = useCallback((saved: boolean) => {
    setOpen(false);
    answer.current?.(saved);
    answer.current = null;
  }, []);

  const askForKey = useCallback(() => {
    answer.current?.(false);
    setOpen(true);
    return new Promise<boolean>((resolve) => {
      answer.current = resolve;
    });
  }, []);

  const ensureKey = useCallback(() => (readKey() ? Promise.resolve(true) : askForKey()), [askForKey]);

  return (
    <KeyContext.Provider value={{ hasKey, askForKey, ensureKey }}>
      {children}
      <Dialog open={open} onOpenChange={(next) => (next ? setOpen(true) : finish(false))}>
        <DialogPopup>
          <KeyForm hasKey={hasKey} onDone={finish} />
        </DialogPopup>
      </Dialog>
    </KeyContext.Provider>
  );
}

function KeyForm({ hasKey, onDone }: { hasKey: boolean; onDone: (saved: boolean) => void }) {
  const [value, setValue] = useState("");
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Closing the dialog cancels a check that is still running, so it can't save a key later.
  const closed = useRef(false);
  useEffect(() => {
    closed.current = false;
    return () => {
      closed.current = true;
    };
  }, []);

  const save = async () => {
    const key = value.trim();
    setChecking(true);
    setError(null);
    try {
      await checkKey(key);
      if (closed.current) return;
      saveKey(key);
      onDone(true);
    } catch (problem) {
      setError((problem as Error).message);
      setChecking(false);
    }
  };

  return (
    <form
      autoComplete="off"
      onSubmit={(event) => {
        event.preventDefault();
        if (value.trim() && !checking) void save();
      }}
    >
      <DialogTitle>{hasKey ? "Change your Gemini key" : "Add your Gemini key"}</DialogTitle>
      <DialogDescription className="mt-1 pr-6">
        v0dev builds with your own key. It&apos;s saved only in this browser.
      </DialogDescription>
      <input
        type="password"
        name="gemini-key"
        autoFocus
        autoComplete="off"
        spellCheck={false}
        aria-label="Gemini key"
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? "key-error" : undefined}
        placeholder={hasKey ? "Paste a new key" : "Paste your key"}
        value={value}
        maxLength={200}
        onChange={(event) => {
          setValue(event.target.value);
          setError(null);
        }}
        className="mt-5 h-10 w-full rounded-xl bg-input px-3.5 text-base outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring aria-invalid:ring-2 aria-invalid:ring-danger sm:text-sm"
      />
      {error ? <p id="key-error" role="alert" className="mt-2 text-danger">{error}</p> : null}
      <div className="mt-5 flex items-center justify-between gap-3">
        {hasKey ? (
          <Button
            variant="ghost"
            className="-ml-3 text-danger"
            disabled={checking}
            onClick={() => {
              saveKey(null);
              onDone(false);
            }}
          >
            Remove key
          </Button>
        ) : (
          <Button variant="ghost" className="-ml-3" render={<a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer" />}>
            Get a free key
          </Button>
        )}
        <Button type="submit" loading={checking} disabled={!value.trim()}>Save</Button>
      </div>
    </form>
  );
}
