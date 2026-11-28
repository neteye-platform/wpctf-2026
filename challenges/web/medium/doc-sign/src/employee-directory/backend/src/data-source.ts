import "reflect-metadata";
import { DataSource, DataSourceOptions } from "typeorm";
import { Employee } from "./entities/employee";

/**
 * Production: points at the pre-seeded, read-only directory.db baked into
 * the image at build time (see ../init.sql + ../scripts/build-db.js).
 * synchronize is always false here -- the schema is created once, by the
 * sqlite3 CLI during the Docker build, not by TypeORM.
 */
export function createDataSource(dbPath: string): DataSource {
  return new DataSource({
    type: "better-sqlite3",
    database: dbPath,
    entities: [Employee],
    synchronize: false,
    logging: false,
  } satisfies DataSourceOptions);
}

/** Tests only: a fresh in-memory database with the schema created from the
 * entity definitions, so fixtures don't have to hand-maintain SQL. */
export function createInMemoryDataSource(): DataSource {
  return new DataSource({
    type: "better-sqlite3",
    database: ":memory:",
    entities: [Employee],
    synchronize: true,
    logging: false,
  } satisfies DataSourceOptions);
}
