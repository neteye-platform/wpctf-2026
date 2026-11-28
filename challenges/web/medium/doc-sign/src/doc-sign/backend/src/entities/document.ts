import { Column, Entity, PrimaryGeneratedColumn } from "typeorm";

@Entity({ name: "documents" })
export class Document {
  @PrimaryGeneratedColumn()
  id!: number;

  @Column({ type: "varchar" })
  filename!: string;

  @Column({ type: "integer" })
  size!: number;

  @Column({ type: "blob", select: false })
  content!: Buffer;

  @Column({ type: "boolean", default: false })
  signed!: boolean;

  @Column({ name: "signed_by", type: "varchar", nullable: true })
  signedBy!: string | null;

  @Column({ name: "signed_at", type: "varchar", nullable: true })
  signedAt!: string | null;

  @Column({ type: "boolean", default: false })
  notified!: boolean;

  @Column({ name: "recipient_sub", type: "varchar", nullable: true })
  recipientSub!: string | null;

  @Column({ name: "uploaded_by", type: "varchar" })
  uploadedBy!: string;

  @Column({ name: "created_at", type: "varchar" })
  createdAt!: string;
}
