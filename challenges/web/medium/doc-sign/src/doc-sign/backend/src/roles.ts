export const ROLES = ["employee", "team_leader", "hr_manager"] as const;
export type Role = (typeof ROLES)[number];

export const isRole = (v: unknown): v is Role => ROLES.includes(v as Role);

export type Permission = "view" | "download" | "upload" | "sign" | "subscribe";

const PERMISSIONS: Record<Role, Permission[]> = {
  employee: ["view", "download", "subscribe"],
  team_leader: ["view", "download", "upload", "subscribe"],
  hr_manager: ["view", "download", "upload", "sign", "subscribe"],
};

export const can = (role: Role, p: Permission): boolean => PERMISSIONS[role].includes(p);
