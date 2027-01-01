import { createContext, useContext, useEffect, useState, type PropsWithChildren } from 'react';
import { Client, message, type Profile } from './api';
import type { Source } from './domain';

type SessionContext = { client: Client; profile: Profile; source: Source; setSource: (source: Source) => void;
  can: (permission: string) => boolean; open: (page: string) => void };
const Context = createContext<SessionContext | null>(null);

export function Workspace({ value, children }: PropsWithChildren<{ value: SessionContext }>) {
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useWorkspace() {
  const value = useContext(Context);
  if (!value) throw new Error('Session requise.');
  return value;
}

type Resource<T> = { value?: T; error?: string; loading: boolean; reload: () => void };
export function useResource<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>): Resource<T> {
  const [revision, update] = useState(0);
  const [result, setResult] = useState<{ key: string; revision: number; value?: T; error?: string }>();
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    load(controller.signal).then((value) => {
      if (!controller.signal.aborted) setResult({ key, revision, value });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setResult({ key, revision, error: message(error) });
    });
    return () => controller.abort();
  // The key identifies the resource and all its filters.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, revision]);
  const current = result?.key === key ? result : undefined;
  return { value: current?.value, error: current?.error, loading: !!key && current?.revision !== revision,
    reload: () => update((number) => number + 1) };
}
