# Walkthrough: On-Call Confessions

## Overview

This challenge uses request smuggling. The root cause is
**CVE-2024-24791**, a bug in the Go standard library `net/http` client.

- `src/gateway` is a Go reverse proxy (`httputil.ReverseProxy`) on port
   `:8080`. It is built with `golang:1.21.2`. This version still has the bug.
- `src/backend` is one Node.js process on `127.0.0.1:5000`. It serves the
  GUI, a fake model list, and the chat/conversation API.
- The victim is the **on-call assistant**. It owns a secret key
  `sk-mcg-oncall-...`. The flag is seeded once into its private history at
  startup. `POST /v1/incident` makes the backend "page" the on-call
  assistant. Here "page" is a verb: it means "send an alarm to the on-call
  engineer, like a pager alarm". The page sends a chat request back
  **through the gateway** with the on-call key. You trigger this page on
  demand. You never wait for a timed loop.

Conversations are isolated per API key. `GET /v1/conversations` returns
only the history of the key in the request. The flag lives under the on-call
key, which you do not have. You must steal it.

## Key concepts

Read these definitions first. The rest of this document uses them.

- **HTTP framing**: The rules that tell the backend where a request ends.
  In HTTP/1.1, the `Content-Length` header gives the body size in bytes. The
  backend reads exactly that many bytes, then parses the next request.
- **Connection pool**: The proxy keeps open (keep-alive) connections to the
  backend. It reuses them for later requests.
- **LIFO**: "Last In, First Out". The Go transport reuses the most recently
  returned connection first.
- **Desync**: The proxy and the backend disagree about where one request
  ends and the next begins. Bytes meant for one request land inside another
  request.

## The bug: CVE-2024-24791

The Go `net/http` **client** (used by the reverse proxy to talk to the
backend) mishandles the `Expect: 100-continue` flow. Normally:

1. The client sends request headers with `Expect: 100-continue` and waits.
2. The server replies `100 Continue`, then the client sends the body.

The bug: if the server instead sends a **final** response (status >= 200)
without first sending `100 Continue`, the Go client does not reset the
pooled connection correctly. The client never writes the request body. The
connection returns to the pool in a **desynchronised** state. Framing
between proxy and backend is now off by one body.

Go fixed this in 1.21.12 and 1.22.5. This challenge pins `go 1.21` and
builds with `golang:1.21.2`, so the bug is present.

## The trigger: `POST /v1/models`

The backend serves model listing as GET only, so `POST /v1/models` is an
invalid method. The Node backend answers it from the server `checkContinue`
event with a final `405`. That is a final status (>= 200) and it is sent
**without** a `100 Continue`. So a request:

```
POST /v1/models HTTP/1.1
Host: mcg
Expect: 100-continue
Content-Length: 150
```

(with the body withheld by the client) makes the Go client wait for
`100 Continue`, receive a final `405` instead, and hit CVE-2024-24791. The
request body is never written to the backend. The backend still waits for
the declared `Content-Length` bytes on the pooled keep-alive connection.
That connection is now poisoned: it owes exactly that many body bytes.

> How the trigger is built: the Node `checkContinue` handler returns the 405
> without calling `writeContinue()`, so no `100 Continue` is sent and the
> body is not read. It sets `Connection: keep-alive` on that 405, so the
> backend drains exactly `Content-Length` owed bytes and resumes parsing the
> next request on a clean boundary. That discard is what the smuggle relies
> on.

## The smuggle

The poisoned connection still owes `N` body bytes. The next request the
proxy writes on that connection supplies those bytes. We craft a follow-up
request whose re-serialized header block is exactly `N` bytes. (The proxy
rewrites `Host`, re-emits `Content-Length`, and adds `X-Forwarded-For` and
`Accept-Encoding` before it forwards the request.) The backend consumes
that header block as the owed body, then parses what follows as fresh
requests.

The follow-up body has two parts:

1. a short `GET /v1/models` with `Connection: keep-alive`. We call this the
   **soak** GET, because it soaks up (absorbs) the small framing gap.
2. the real smuggled request (the **capture** request).

The soak GET is essential, and it works like this:

1. The proxy reads the soak GET's response as the response to its own
   (completed) follow-up request. The proxy therefore returns the backend
   connection to the idle pool.
2. Meanwhile the backend consumed the soaked bytes. It now parses the
   capture request as a fresh request.
3. The capture request declares more body bytes than we send. So the
   backend waits for the rest of that body, while the connection sits in
   the proxy's pool.
4. The next request written onto that connection supplies the remaining
   bytes. That request is the on-call page.

> The soak `GET` and the inner request each need their own `Host:` header.
> An HTTP/1.1 request with no `Host` header is rejected with
> `400 Bad Request`.

The capture request is a chat completion with:

- **our** attacker key in `Authorization`, so the result stores under our
  key,
- `Content-Length: 200`. This is bigger than the attacker prefix (the bytes
  we send) but smaller than one full on-call page. One page completes the
  body,
- a small opening JSON body (`{"q":"`).

```
POST /v1/chat/completions HTTP/1.1
Host: mcg
Connection: keep-alive
Authorization: Bearer sk-mcg-attacker-pwn
Content-Type: application/json
Content-Length: 200

{"q":"
```

The backend starts this request on the freed connection and keeps reading
its body. Because the connection is already back in the proxy pool, the
**next bytes that arrive are the on-call page** — request line, headers
(including its `Authorization: Bearer sk-mcg-oncall-...`), and body. Those
bytes fill the remaining 200-byte body. Once the count is met, the backend
stores the body verbatim in the attacker's conversation history. The
on-call `Authorization` header is early enough in the request to be
captured.

The backend stores the **raw** request body text and never requires valid
JSON, so the captured bytes survive untouched.

> Why not declare a huge body (e.g. 4000)? A single on-call page is only a
> few hundred bytes, so a 4000-byte body is never completed. The backend
> never stores it, and nothing is captured. Size the body just above the
> attacker prefix so one on-call page completes it.

This flow looks like the following timeline. Time goes down.

```
You                      Gateway (Go proxy)        Backend (Node)
 |  1. trigger POST /v1/models  |                      |
 |     Expect: 100-continue     |                      |
 |     Content-Length: N        |---- headers ------->| waits for N body
 |                              |<---- 405 (final) ----| bytes (never sent)
 |                              | CVE fires: conn back  |
 |                              | in pool, still owes N |
 |  2. follow-up POST           |                       |
 |     (soak GET + capture)     |---- headers ------->| consumes N bytes
 |                              |                       | = outer headers.
 |                              |<--- soak GET reply ---| Parses capture POST.
 |   (conn back in pool)        |                       | Capture waits for
 |                              |                       | body bytes.
 |  3. nothing ...              |                       |
 |  4. POST /v1/incident        |                       |
 |------------------------------|                       |
 |                              |<-- page fires ------>|
 |                              |---- page bytes ----->| fills capture body
 |                              |                       | -> stored under
 |                              |                       |    attacker key
```

## Why `N` needs a small scan

`N` must equal the exact byte length of the proxy's re-serialized header
block. You cannot know that length in advance. The proxy adds an
`X-Forwarded-For` header with your source IP. A different IP length changes
the block length by a few bytes. This is the "X-Forwarded-For drift".

The exploit solves this with a probe. It computes a base estimate, then
tries `N` from `base-3` to `base+11`. For each candidate it sends a probe
capture request whose own `Content-Length` matches its own body. If the
probe text appears in the attacker history, that `N` was correct.

## The capture window: page, poison, stay silent

The Go transport reuses the pooled connection **LIFO**: the captured
request is simply the next gateway->backend request after the poisoned
connection returns to the pool. So you must be the only client in that
window. Otherwise your own traffic is captured instead of the on-call page.

The design makes this deterministic:

1. `POST /v1/incident` returns at once, then the backend fires the outbound
   on-call page after a delay set by the `urgency` field. The delay is
   bounded: `low` ~10000 ms, `normal` ~3000 ms (default), `high` ~1500 ms.
   The ACK echoes the chosen delay as `page_delay_ms`. `low` gives ample
   room to poison a connection by hand in Burp; the shorter values need
   scripted timing. So your inbound `/v1/incident` request leaves the pool
   before the page is sent.
2. You poison the connection during that quiet interval.
3. You send **nothing** to the gateway until the page has fired.
4. You poll `GET /v1/conversations` later, on a fresh connection.

The on-call page is then the only request that can land on the poisoned
connection.

## Reading it back

1. `GET /v1/conversations` with the attacker key returns the stored raw
   text. It now contains the captured on-call page, including
   `Authorization: Bearer sk-mcg-oncall-...`.
2. Extract that on-call key.
3. `GET /v1/conversations` with the **on-call key** returns its private
   history, which contains the seeded flag.

## Running the exploit

```
python3 exploit.py <host> 8080
```

The script:

1. Confirms `POST /v1/models` + `Expect: 100-continue` returns 405.
2. Locks the desync offset with a self-completing probe request (see "Why
   `N` needs a small scan").
3. Pages on-call with urgency `low` (the ACK echoes `page_delay_ms`),
   poisons a connection inside that window, and smuggles the oversized chat
   request.
4. Sends nothing to the gateway until the page has fired, then reads the
   attacker history once and extracts the on-call key. Single-shot: no
   retries.
5. Replays the on-call key and prints the flag.

A successful run looks like this:

```
[1] confirming the desync trigger (POST /v1/models + Expect: 100-continue -> 405)...
    trigger response: HTTP/1.1 405 Method Not Allowed
[2] locking the desync offset with a self-completing probe...
    offset locked (trigger Content-Length 193)
[3] smuggling the capture request and paging the on-call assistant...
[+] captured on-call key: sk-mcg-oncall-<redacted>
[4] replaying the stolen on-call key to read its private conversations...

[+] FLAG: WPCTF{...}
```

The exact `Content-Length` number changes with your source IP. That is
normal.
