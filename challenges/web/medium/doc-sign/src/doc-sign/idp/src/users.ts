import crypto from "node:crypto";

export type Role = "employee" | "team_leader" | "hr_manager";

export interface User {
  sub: string;
  name: string;
  email: string;
  role: Role;
  salt: Buffer;
  hash: Buffer;
}

function hashPassword(password: string, salt: Buffer): Buffer {
  return crypto.scryptSync(password, salt, 32);
}

function makeUser(sub: string, name: string, role: Role, password: string): User {
  const salt = crypto.randomBytes(16);
  return {
    sub,
    name,
    email: `${sub}@acme.example`,
    role,
    salt,
    hash: hashPassword(password, salt),
  };
}

const randomPassword = (): string => crypto.randomBytes(24).toString("base64url");

const SEED: Array<[sub: string, name: string, role: Role, password: () => string]> = [
  ["daniel.keller", "Daniel Keller", "employee", () => "daniel-pass"],
  ["clara.nowak", "Clara Nowak", "team_leader", randomPassword],
  ["fatima.al-sayed", "Fatima Al-Sayed", "hr_manager", randomPassword],
];

const users = new Map<string, User>(
  SEED.map(([sub, name, role, password]) => {
    const envKey = `IDP_PASSWORD_${sub.replace(/[.-]/g, "_").toUpperCase()}`;
    return [sub, makeUser(sub, name, role, process.env[envKey] ?? password())];
  }),
);

export function findUser(sub: string): User | undefined {
  return users.get(sub);
}

export function verifyLogin(sub: string, password: string): User | null {
  const user = users.get(sub);
  const candidate = hashPassword(password, user?.salt ?? Buffer.alloc(16));
  if (!user) return null;
  return crypto.timingSafeEqual(candidate, user.hash) ? user : null;
}
