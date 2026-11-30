import "server-only";
import { copyFile, mkdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import { randomBytes } from "node:crypto";
import type { MoneyMove } from "./balanceDays";

/**
 * Money the owner records as paid into an account or taken out of it (/admin/vivek/[id]). It is kept
 * apart from profit: Groww's API reports the balance but never says that money came in or went out,
 * so without this a withdrawal would read as a loss, and a deposit as profit we take 40% of.
 */

interface Store {
  moves: MoneyMove[];
}

const FILE = process.env.MONEY_MOVES_FILE ?? path.join(process.cwd(), "data", "money-moves.json");

const g = globalThis as { __mnhaMoves?: { queue: Promise<unknown> } };
g.__mnhaMoves ??= { queue: Promise.resolve() };
function enqueue<T>(job: () => Promise<T>): Promise<T> {
  const run = g.__mnhaMoves!.queue.then(job, job);
  g.__mnhaMoves!.queue = run.catch(() => undefined);
  return run;
}

async function read(): Promise<Store> {
  let raw: string;
  try {
    raw = await readFile(FILE, "utf8");
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code === "ENOENT") return { moves: [] };
    throw e;
  }
  const parsed = JSON.parse(raw) as Store;
  if (!Array.isArray(parsed.moves)) throw new Error("money moves: malformed store");
  return parsed;
}

async function write(store: Store): Promise<void> {
  await mkdir(path.dirname(FILE), { recursive: true });
  try {
    await copyFile(FILE, `${FILE}.bak`);
  } catch {
    /* first write */
  }
  const tmp = `${FILE}.tmp`;
  await writeFile(tmp, JSON.stringify(store, null, 2), { encoding: "utf8", mode: 0o600 });
  await rename(tmp, FILE);
}

/** Every move, or one account's, oldest first. Throws when the record cannot be read. */
export async function listMoves(userId?: string): Promise<MoneyMove[]> {
  return (await read()).moves.filter((m) => !userId || m.userId === userId).sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : a.addedAt - b.addedAt));
}

export async function addMove(input: Omit<MoneyMove, "id" | "addedAt">): Promise<MoneyMove> {
  return enqueue(async () => {
    const store = await read();
    const move: MoneyMove = { ...input, id: `mv-${Date.now().toString(36)}-${randomBytes(3).toString("hex")}`, addedAt: Date.now() };
    store.moves.push(move);
    await write(store);
    return move;
  });
}

export async function removeMove(id: string): Promise<boolean> {
  return enqueue(async () => {
    const store = await read();
    const before = store.moves.length;
    store.moves = store.moves.filter((m) => m.id !== id);
    if (store.moves.length === before) return false;
    await write(store);
    return true;
  });
}

/** Erase one account's moves: on full account deletion. */
export async function deleteMoves(userId: string): Promise<void> {
  return enqueue(async () => {
    const store = await read();
    const before = store.moves.length;
    store.moves = store.moves.filter((m) => m.userId !== userId);
    if (store.moves.length !== before) await write(store);
  });
}
