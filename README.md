<!-- markdownlint-disable-next-line MD041 -->
[![WP CTF 2026 banner](assets/banner.svg)](https://wpctf.it)

{ WP CTF 2026 } event for young cybersecurity enthusiasts in South Tyrol is back!
The fifth edition of WP Capture the Flag took place on November 28th, 2026
@ Würth IT Italy in Bolzano.

---

# Challenges

This repository contains all the challenges from the competition, including
source code, solutions, and walkthroughs.

| Category | Name | Objective | Difficulty [⭐⭐⭐] |
| --- | --- | --- | --- |
| Crypto | [It's just appearance](challenges/crypto/easy/its-just-appearance) | Extract the real payload from an image with steganography and break Vigenère with a known-plaintext crib | ⭐ |
| Crypto | [Second Hand Secrets](challenges/crypto/medium/second-hand-secrets) | Recover the secret from captured encrypted telemetry traffic of a field gateway | ⭐⭐ |
| Crypto | [Sharing is Caring](challenges/crypto/hard/sharing-is-caring) | Abuse a leaked validator key in a two-party signing protocol to forge entries on the winners blockchain | ⭐⭐⭐ |
| Misc | [Art Gallery](challenges/misc/medium/art-gallery) | Abuse the art generation tool and the admin bot to steal other users' information | ⭐⭐ |
| Misc | [Single Point of Failure](challenges/misc/medium/single-point-of-failure) | Poison a guarded SVM with a single sample, then find the real layers of a Keras model full of decoys | ⭐⭐ |
| Misc | [Config Confidential](challenges/misc/hard/config-confidential) | Escalate from a guest account on a charger management portal to read every hidden setting | ⭐⭐⭐ |
| OSINT | [GG EZ](challenges/osint/hard/gg-ez) | Follow the trail of a scammer through the gaming world | ⭐⭐⭐ |
| PWN | [CellarKeeper](challenges/pwn/medium/cellarkeeper) | Exploit a winery cellar ledger through its heap to read the flag with an open/read/write chain | ⭐⭐ |
| PWN | [Copy Carbon](challenges/pwn/hard/copy-carbon) | Exploit a snapshot service with an open/read/write ROP chain under a seccomp filter | ⭐⭐⭐ |
| Reversing | [Karnaugh Lock](challenges/reversing/easy/karnaugh-lock) | Reverse a digital logic lock and find the only combination that opens it | ⭐ |
| Reversing | [Unshift Happens](challenges/reversing/medium/unshift-happens) | Work backwards through a controller cycle recording to recover the lost maintenance code | ⭐⭐ |
| Reversing | [MorphVM](challenges/reversing/hard/morphvm) | Find the only input accepted by a VM whose opcodes change meaning as it runs | ⭐⭐⭐ |
| Web | [Reading Room](challenges/web/easy/reading-room) | Reach a loopback-only service hidden inside the agency's servers | ⭐ |
| Web | [doc-sign](challenges/web/medium/doc-sign) | Use phished employee credentials on the internal document signing portal to reach the hidden employee directory | ⭐⭐ |
| Web | [On-Call Confessions](challenges/web/medium/on-call-confessions) | Smuggle a request past the chat gateway to read a conversation that is not yours | ⭐⭐ |
| Web | [QuackRates](challenges/web/medium/quackrates) | Desync QuackBank's settlement to get your hands on the private reserve currency | ⭐⭐ |
| Web | [Git Attribute](challenges/web/hard/gitattribute) | Exploit `git archive` in a GitHub-only repository importer | ⭐⭐⭐ |
| Web | [Not SQL Injection](challenges/web/hard/not-sqlinjection) | Read a root-only flag file through the SQL gateway | ⭐⭐⭐ |
