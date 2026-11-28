import { DataSource, Repository } from "typeorm";
import { Employee } from "./entities/employee";

/** Every column is filterable the same way, including phone -- so phone
 * search isn't a special, obviously-named endpoint, just one of several
 * generic column filters a directory listing would plausibly have. */
export const FILTERABLE_FIELDS = [
  "id",
  "name",
  "title",
  "department",
  "managerId",
  "phone",
] as const;
export type FilterableField = (typeof FILTERABLE_FIELDS)[number];
export type Filters = Partial<Record<FilterableField, string>>;

export type EmployeeSummary = Omit<Employee, "phone">;

function toSummary(employee: Employee): EmployeeSummary {
  const { phone, ...summary } = employee;
  return summary;
}

export class EmployeeDirectory {
  private readonly repo: Repository<Employee>;

  constructor(dataSource: DataSource) {
    this.repo = dataSource.getRepository(Employee);
  }

  /**
   * Generic, uniform "starts with" filter across every column, applied in
   * application code rather than as SQL `LIKE`/`GLOB`:
   *  - SQL `LIKE` is case-insensitive for ASCII in SQLite by default, and
   *    treats `%`/`_` in the pattern as wildcards.
   *  - `GLOB` is case-sensitive but treats `*`/`?`/`[...]` as wildcards.
   * Either would need the caller's input escaped before use, and a filter
   * value shaped like a flag (`WPCTF{...}` with underscores) is exactly the
   * kind of input that would trip over unescaped wildcard characters.
   * Plain `String#startsWith` has no wildcard semantics and is always
   * case-sensitive, so every column -- including phone -- behaves
   * identically and predictably.
   *
   * The employee roster is tiny, so fetching every row and filtering in
   * memory is simpler and safer than hand-rolling parameterized SQL per
   * column, with no meaningful performance cost.
   *
   * Returns [] when nothing matches; callers map that to a 404.
   */
  async find(filters: Filters): Promise<EmployeeSummary[]> {
    const all = await this.repo.find({ order: { id: "ASC" } });
    const matched = all.filter((employee) =>
      FILTERABLE_FIELDS.every((field) => {
        const want = filters[field];
        if (want === undefined) return true;
        const have = employee[field];
        return have !== null && String(have).startsWith(want);
      }),
    );
    return matched.map(toSummary);
  }

  async findById(id: number): Promise<EmployeeSummary | null> {
    const employee = await this.repo.findOneBy({ id });
    return employee ? toSummary(employee) : null;
  }
}
