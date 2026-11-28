import { Column, Entity, PrimaryColumn } from "typeorm";

@Entity({ name: "settings" })
export class Setting {
  @PrimaryColumn({ type: "varchar" })
  key!: string;

  @Column({ type: "varchar" })
  value!: string;
}
