// Mirrors backend/src/directory.ts's EmployeeSummary -- deliberately has no
// `phone` field, since the backend never serializes it into any response.
export interface Employee {
  id: number;
  name: string;
  title: string;
  department: string;
  managerId: number | null;
}

// Keep in sync with backend/src/directory.ts FILTERABLE_FIELDS.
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
