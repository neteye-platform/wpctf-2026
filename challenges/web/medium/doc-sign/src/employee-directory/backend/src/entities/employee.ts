import { Column, Entity, PrimaryGeneratedColumn } from "typeorm";

@Entity({ name: "employees" })
export class Employee {
  @PrimaryGeneratedColumn()
  id!: number;

  // Column types are given explicitly throughout (rather than relying on
  // emitDecoratorMetadata to infer them from the TS types) so this entity
  // doesn't depend on a real tsc pass -- vitest transpiles via esbuild,
  // which doesn't emit decorator metadata, and ts-node/tsx setups vary too.

  @Column({ type: "varchar" })
  name!: string;

  @Column({ type: "varchar" })
  title!: string;

  @Column({ type: "varchar" })
  department!: string;

  @Column({ name: "manager_id", type: "integer", nullable: true })
  managerId!: number | null;

  // Never serialized into an API response (see directory.ts toSummary) --
  // this column exists only so the search filter below can compare against
  // it server-side.
  @Column({ type: "varchar" })
  phone!: string;
}
