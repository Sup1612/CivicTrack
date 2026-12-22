// OWNER: M4. Offline queue. Every item carries client_event_id (idempotency key; M1 dedupes on it).
import Dexie, { type Table } from "dexie";

import { authHeader } from "./api";

// Same-origin: the dev server / host proxies /v1 to the API.
const API_BASE = "";

export interface QueuedEvent {
  id?: number;
  client_event_id: string;
  endpoint:
    | "/v1/ingest/report"
    | "/v1/ingest/confirmation"
    | "/v1/reach/signal-samples";
  body: unknown;
  created_at: number;
  attempts: number;
  last_error?: string;
}

class Db extends Dexie {
  events!: Table<QueuedEvent, number>;
  constructor() {
    super("ct-queue");
    this.version(1).stores({ events: "++id, client_event_id, created_at" });
  }
}

export const db = new Db();

export async function enqueue(
  endpoint: QueuedEvent["endpoint"],
  body: { client_event_id: string }
) {
  await db.events.add({
    client_event_id: body.client_event_id,
    endpoint,
    body,
    created_at: Date.now(),
    attempts: 0,
  });
}

function backoffMs(attempts: number): number {
  // 1s, 2s, 4s, 8s, 16s, cap 60s
  return Math.min(60_000, 1000 * 2 ** Math.min(attempts, 6));
}

/** Flush queued events. Safe to call repeatedly; respects exponential backoff. */
export async function flush(): Promise<{ sent: number; remaining: number }> {
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    const remaining = await db.events.count();
    return { sent: 0, remaining };
  }

  const items = await db.events.orderBy("created_at").toArray();
  let sent = 0;

  for (const item of items) {
    if (!item.id) continue;
    const wait = backoffMs(item.attempts);
    if (Date.now() - item.created_at < wait && item.attempts > 0) continue;

    try {
      const res = await fetch(`${API_BASE}${item.endpoint}`, {
        method: "POST",
        headers: {
          ...(await authHeader()),
          "Content-Type": "application/json",
          "X-Client-Event-Id": item.client_event_id,
        },
        body: JSON.stringify(item.body),
      });
      // 2xx or 409 (idempotent duplicate) = success
      if (res.status === 401) localStorage.removeItem("ct-device-token");
      if (res.ok || res.status === 409) {
        await db.events.delete(item.id);
        sent += 1;
      } else {
        await db.events.update(item.id, {
          attempts: item.attempts + 1,
          last_error: `HTTP ${res.status}`,
        });
      }
    } catch (err) {
      await db.events.update(item.id, {
        attempts: item.attempts + 1,
        last_error: err instanceof Error ? err.message : "network",
      });
    }
  }

  const remaining = await db.events.count();
  return { sent, remaining };
}

/** Wire online + visibility listeners once. */
let wired = false;
export function startQueueWorker() {
  if (wired || typeof window === "undefined") return;
  wired = true;

  const tick = () => {
    void flush();
  };

  window.addEventListener("online", tick);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") tick();
  });

  // Periodic retry while online
  setInterval(() => {
    if (navigator.onLine) tick();
  }, 15_000);

  tick();
}

export async function pendingCount(): Promise<number> {
  return db.events.count();
}
