import type { Employee, Filters } from "./types";

/** GET /employees, optionally filtered. A 404 (no rows matched) is treated
 * as a normal empty-list result for the UI, not an error. */
export async function fetchEmployees(filters: Filters = {}): Promise<Employee[]> {
  const params = new URLSearchParams(
    Object.entries(filters).filter(([, value]) => value !== undefined && value !== ""),
  );
  const query = params.toString();
  const res = await fetch(`/employees${query ? `?${query}` : ""}`);

  if (res.status === 404) return [];
  if (!res.ok) throw new Error(`failed to fetch employees: ${res.status}`);

  const body = (await res.json()) as { employees: Employee[] };
  return body.employees;
}

export async function fetchEmployeeById(id: number): Promise<Employee | null> {
  const res = await fetch(`/employees/${id}`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`failed to fetch employee ${id}: ${res.status}`);

  const body = (await res.json()) as { employee: Employee };
  return body.employee;
}
