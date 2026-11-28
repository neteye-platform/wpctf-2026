import { Router, Request, Response } from "express";
import { EmployeeDirectory, FILTERABLE_FIELDS, Filters } from "../directory";

export function createEmployeesRouter(directory: EmployeeDirectory): Router {
  const router = Router();

  // GET /employees                     -> full roster
  // GET /employees?<column>=<prefix>   -> rows whose <column> starts with <prefix>
  // Any combination of filterable columns may be combined (AND). No match
  // (including an unfiltered empty roster, which can't happen here) -> 404.
  // That 200/404 split is deliberate: it's what the SSRF-via-webhook oracle
  // this service feeds reads to tell guesses apart.
  router.all("/employees", async (req: Request, res: Response) => {
    const filters: Filters = {};
    for (const field of FILTERABLE_FIELDS) {
      const value = req.query[field];
      if (value === undefined) continue;
      if (typeof value !== "string") {
        return res
          .status(400)
          .json({ error: `${field} must be a single string value` });
      }
      filters[field] = value;
    }

    const employees = await directory.find(filters);
    if (employees.length === 0) {
      return res.status(404).json({ employees: [] });
    }
    return res.status(200).json({ employees });
  });

  router.get("/employees/:id", async (req: Request, res: Response) => {
    const rawId = req.params.id;
    if (typeof rawId !== "string" || !/^\d+$/.test(rawId)) {
      return res.status(400).json({ error: "id must be a positive integer" });
    }

    const employee = await directory.findById(Number(rawId));
    if (!employee) {
      return res.status(404).json({ error: "employee not found" });
    }

    return res.status(200).json({ employee });
  });

  return router;
}
