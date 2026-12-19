// OWNER: M4. Offline queue. Every item carries client_event_id (idempotency key; M1 dedupes on it).
import Dexie, { type Table } from "dexie";
export interface QueuedEvent { id?: number; client_event_id: string; endpoint: "/v1/ingest/report" | "/v1/ingest/confirmation" | "/v1/reach/signal-samples"; body: unknown; created_at: number; attempts: number }
class Db extends Dexie { events!: Table<QueuedEvent, number>; constructor() { super("ct-queue"); this.version(1).stores({ events: "++id, client_event_id, created_at" }); } }
export const db = new Db();
export async function enqueue(endpoint: QueuedEvent["endpoint"], body: { client_event_id: string }) {
  await db.events.add({ client_event_id: body.client_event_id, endpoint, body, created_at: Date.now(), attempts: 0 });
}
// TODO(M4): flush() with exponential backoff; Background Sync where supported, 'online' event + manual retry elsewhere.
