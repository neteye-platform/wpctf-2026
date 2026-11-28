export type Role = "employee" | "team_leader" | "hr_manager";

export interface User {
  sub: string;
  name: string;
  email: string;
  role: Role;
}

export interface SignDocument {
  id: number;
  filename: string;
  size: number;
  signed: boolean;
  signedBy: string | null;
  signedAt: string | null;
  recipientSub: string | null;
  uploadedBy: string;
  createdAt: string;
}

export const canSubscribe = (role: Role): boolean => role === "employee";
export const canUpload = (role: Role): boolean => role === "team_leader";
export const canSign = (role: Role): boolean => role === "hr_manager";
export interface Employee {
  sub: string;
  name: string;
}
