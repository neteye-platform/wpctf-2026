# doc-sign — Walkthrough

A step-by-step solution. Each step says what we do, why it works, and which
vulnerability it abuses.

---

## The setup

Three services run behind the portal:

- **doc-sign** — the portal you log into (API + web UI), reachable on `:8080`.
- **idp** — the OAuth login server (proxied under `/idp/`).
- **employee-directory** — an internal service on `https://localhost:9000`
  that is **never exposed** to the outside. Its `/employees` endpoint can be
  filtered by phone number, and the flag is stored as one employee's phone.

We start with employee credentials: `daniel.keller` / `daniel-pass`.

Roles and what they can do:

- `employee` (daniel): view, download, **manage push subscriptions**.
- `team_leader` (clara): everything above **+ upload documents**.
- `hr_manager` (fatima): everything + sign.

Notice the split: only an **employee** can create push subscriptions, and only
a **team_leader** can upload. We will need both.

---

## Step 1 — Log in as the employee

We drive the normal OAuth login with daniel's credentials and get a session.
Nothing malicious yet — this just proves the foothold works.

---

## Step 2 — Become the team_leader (privilege escalation)

> ### Vulnerability #1: Broken session binding (authentication confusion)

When OAuth finishes, the server sets a `login_ok` cookie that only proves
"*some* login happened". The session is then created by this call:

```
POST /api/session   { "email": "<whatever you want>" }
```

The server checks the `login_ok` cookie is valid — but then **trusts the email
in the request body** and hands you a session for that account. It never checks
that the email matches the person who actually logged in.

So we:

1. Log in through OAuth as `daniel.keller` (a real login → valid `login_ok`).
2. POST `{"email": "clara.nowak@acme.example"}` to `/api/session`.

The server happily gives us a **team_leader** session for Clara.

We now hold **two sessions**:

- daniel (employee) → can create push subscriptions.
- clara (team_leader) → can upload documents.

---

## Step 3 — Point a push subscription at the internal service (SSRF)

> ### Vulnerability #2: Attacker-controlled push endpoint (SSRF)

A push subscription includes an `endpoint` URL. The server only checks that it
is an `https://` URL — it does **not** restrict where it points. So we can aim
it at the internal directory service that is otherwise unreachable:

```
https://localhost:9000/employees?phone=WPCTF{
```

Using **daniel** (employee), we register this as a subscription.

One catch: the push library encrypts the notification before sending it, and
that needs a **real P-256 public key**. A random string makes it crash before
any request goes out, so we generate a valid key.

---

## Step 4 — Trigger the request and read the result (blind oracle)

> ### Vulnerability #3: Response status leaks a secret (blind oracle)

Now we switch to **clara** (team_leader) and upload a document addressed to
daniel. Uploading to a recipient makes the server **immediately send a push
notification** to that recipient's subscription endpoint — i.e. it makes the
internal request to `https://localhost:9000/employees?phone=...` for us.

The directory answers:

- **200** if some employee's phone **starts with** our guessed prefix.
- **404** if nothing matches.

The push library treats `200` as success and `404` as failure, and the upload
response reflects that back to us:

| Directory reply | Push result | Upload HTTP status |
|-----------------|-------------|--------------------|
| 200 (prefix matches) | success | **201** |
| 404 (no match)       | failure | **502** |

So the **upload status code is a yes/no oracle** telling us whether our guessed
prefix is correct. The matching is case-sensitive and uses a plain
"starts-with" check, which is perfect for guessing one character at a time.

---

## Step 5 — Extract the flag one character at a time

We already know the flag starts with `WPCTF{`. We then loop:

1. Take the known prefix (start: `WPCTF{`).
2. For each candidate character `c`, subscribe to
   `.../employees?phone=<prefix><c>` and upload.
3. If the upload returns **201**, `c` is correct → append it to the prefix and
   print it.
4. Repeat until the prefix ends with `}`.

Small practical detail: a `404` makes the push library delete the subscription,
so we re-subscribe before every guess and clean up afterwards to stay under the
per-user subscription limit.

Character by character, the full flag falls out:

```
WPCTF{...}
```

---

## Why the chain works (recap)

1. **Session binding is broken** → an employee login becomes a team_leader
   session (privilege escalation).
2. **The push endpoint is attacker-controlled** → we reach an internal service
   that was never meant to be exposed (SSRF).
3. **The upload status reflects the internal response** → 201 vs 502 becomes a
   boolean oracle that leaks the flag one character at a time.

No single bug is enough. Chaining all three turns "a phished low-privilege
account" into "full read of an internal secret".

---

## Running the exploit

```
python3 solve.py https://<target>:8080
```

`solve.py` performs all five steps automatically and prints each flag character
as it is discovered. For an `https://` target with a self-signed certificate,
certificate verification is skipped automatically (or pass `-k`).
