import "reflect-metadata";
import { DataSource } from "typeorm";
import { Document } from "./entities/document";
import { PushSubscription } from "./entities/push-subscription";
import { Session } from "./entities/session";
import { Setting } from "./entities/setting";
import { User } from "./entities/user";

export function createDataSource(dbPath: string): DataSource {
  return new DataSource({
    type: "better-sqlite3",
    database: dbPath,
    entities: [User, Session, Document, PushSubscription, Setting],
    synchronize: true,
    logging: false,
  });
}

const SEED: Array<[filename: string, text: string, signed: boolean, uploadedBy: string, createdAt: string]> = [
  ["employment-contract.txt", "Employment contract — Daniel Keller\n", true, "fatima.al-sayed", "2026-01-12T09:00:00.000Z"],
  ["nda-project-phoenix.txt", "Non-disclosure agreement — Project Phoenix\n", false, "clara.nowak", "2026-03-02T10:30:00.000Z"],
  ["expense-policy.txt", "Expense policy 2026\n", false, "clara.nowak", "2026-04-18T14:15:00.000Z"],
];

export async function seedDocuments(ds: DataSource): Promise<void> {
  const repo = ds.getRepository(Document);
  if ((await repo.count()) > 0) return;
  await repo.save(
    SEED.map(([filename, text, signed, uploadedBy, createdAt]) => {
      const content = Buffer.from(text);
      return repo.create({
        filename,
        content,
        size: content.length,
        signed,
        notified: signed,
        recipientSub: null,
        signedBy: signed ? "fatima.al-sayed" : null,
        signedAt: signed ? createdAt : null,
        uploadedBy,
        createdAt,
      });
    }),
  );
}

export async function seedUsers(ds: DataSource): Promise<void> {
  const repo = ds.getRepository(User);
  const known: User[] = [
    { sub: "daniel.keller", name: "Daniel Keller", email: "daniel.keller@acme.example", role: "employee" },
    { sub: "clara.nowak", name: "Clara Nowak", email: "clara.nowak@acme.example", role: "team_leader" },
    { sub: "fatima.al-sayed", name: "Fatima Al-Sayed", email: "fatima.al-sayed@acme.example", role: "hr_manager" },
  ];
  for (const u of known) if (!(await repo.existsBy({ sub: u.sub }))) await repo.save(u);
}
