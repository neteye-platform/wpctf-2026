import { Column, Entity, PrimaryColumn } from "typeorm";
import type { Role } from "../roles";

@Entity({ name: "users" })
export class User {
  @PrimaryColumn({ type: "varchar" })
  sub!: string;

  @Column({ type: "varchar" })
  name!: string;

  @Column({ type: "varchar" })
  email!: string;

  @Column({ type: "varchar" })
  role!: Role;
}
