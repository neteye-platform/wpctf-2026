import { Column, Entity, Index, PrimaryGeneratedColumn } from "typeorm";

@Entity({ name: "push_subscriptions" })
export class PushSubscription {
  @PrimaryGeneratedColumn()
  id!: number;

  @Index()
  @Column({ name: "user_sub", type: "varchar" })
  userSub!: string;

  @Index({ unique: true })
  @Column({ type: "varchar" })
  endpoint!: string;

  @Column({ type: "varchar" })
  p256dh!: string;

  @Column({ type: "varchar" })
  auth!: string;

  @Column({ name: "created_at", type: "varchar" })
  createdAt!: string;
}
