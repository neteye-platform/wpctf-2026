import { Column, Entity, Index, PrimaryColumn } from "typeorm";

@Entity({ name: "sessions" })
export class Session {
  @PrimaryColumn({ type: "varchar" })
  id!: string;

  @Index()
  @Column({ name: "user_sub", type: "varchar" })
  userSub!: string;

  @Column({ name: "expires_at", type: "integer" })
  expiresAt!: number;
}
