import Database from "better-sqlite3";

export function signAll(db: Database.Database, signer: string, now = new Date()): number {
  return db
    .prepare("UPDATE documents SET signed = 1, signed_by = ?, signed_at = ? WHERE signed = 0")
    .run(signer, now.toISOString()).changes;
}

function main(): void {
  const dbPath = process.env.DB_PATH ?? "../backend/data/app.db";
  const signer = process.env.BOT_SUB ?? "hr-bot";
  const intervalMs = Number(process.env.SIGN_INTERVAL_MS ?? 60_000);

  const tick = (): void => {
    let db: Database.Database | undefined;
    try {
      db = new Database(dbPath, { fileMustExist: true, timeout: 5000 });
      const n = signAll(db, signer);
      console.log(`hr-bot: signed ${n} document(s)`);
    } catch (err) {
      console.error(`hr-bot: tick failed (${(err as Error).message}); will retry`);
    } finally {
      db?.close();
    }
  };

  console.log(`hr-bot: signing every ${intervalMs}ms as "${signer}" (db: ${dbPath})`);
  tick();
  setInterval(tick, intervalMs);
}

if (require.main === module) main();
