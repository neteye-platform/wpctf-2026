-- Seed data for the internal employee-directory service.
-- __FLAG__ is substituted at image-build time (see backend/scripts/build-db.js)
-- with either --build-arg FLAG=... or the "WPCTF{redacted}" default.

PRAGMA foreign_keys = ON;

CREATE TABLE employees (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL,
  title       TEXT NOT NULL,
  department  TEXT NOT NULL,
  manager_id  INTEGER REFERENCES employees(id),
  phone       TEXT NOT NULL
);

-- Executive
INSERT INTO employees (id, name, title, department, manager_id, phone) VALUES
  (1, 'Alice Weber',    'Chief Executive Officer', 'Executive', NULL, '+1-555-0100');

-- Engineering
INSERT INTO employees (id, name, title, department, manager_id, phone) VALUES
  (2, 'Ben Hartmann',   'Chief Technology Officer', 'Engineering', 1,   '+1-555-0101'),
  (3, 'Clara Nowak',    'Team Leader, Platform',    'Engineering', 2,   '+1-555-0102'),
  (4, 'Daniel Keller',  'Software Engineer',        'Engineering', 3,   '+1-555-0103'),
  (5, 'Elena Rossi',    'Software Engineer',        'Engineering', 3,   '+1-555-0104');

-- Human Resources (the HR bot signs documents under this department's name)
INSERT INTO employees (id, name, title, department, manager_id, phone) VALUES
  (6, 'Fatima Al-Sayed','HR Director',   'Human Resources', 1, '+1-555-0105'),
  (7, 'Grace Kim',      'HR Specialist', 'Human Resources', 6, '__FLAG__');

-- Sales
INSERT INTO employees (id, name, title, department, manager_id, phone) VALUES
  (8,  'Hugo Lindqvist', 'VP Sales',          'Sales', 1, '+1-555-0106'),
  (9,  'Irene Dubois',   'Account Executive', 'Sales', 8, '+1-555-0107'),
  (10, 'Jonas Berg',     'Account Executive', 'Sales', 8, '+1-555-0108');
