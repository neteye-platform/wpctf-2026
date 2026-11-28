"""Phase-3 DPoP unit tests — self-contained, no live services.

Loads the resource-server modules by file path (unique module names) so no
FastAPI app import or `app`-package sys.path games are needed. Access tokens
are minted with a local RSA key whose JWKS is injected into TokenVerifier
via its `fetcher` seam; DPoP proofs are minted with local EC P-256 keys.

Every negative test exercises a REAL failure mode — run:
    pytest src/tests/test_dpop.py -v
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import sys
import time
import uuid
from pathlib import Path

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

# ---------------------------------------------------------------------------
# standalone module loading (no package imports, no FastAPI dependency)
# ---------------------------------------------------------------------------
_RS_APP = Path(__file__).resolve().parents[1] / "resource_server" / "app"


def _load(alias: str, rel_path: str):
    path = _RS_APP / rel_path
    spec = importlib.util.spec_from_file_location(alias, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    return module


dpop = _load("rs_auth", "auth.py")
nonce_mod = _load("rs_nonce", "nonce.py")
urls = _load("rs_urls", "urls.py")
token_mod = _load("rs_token", "token.py")

# values frozen by the contract / realm
ISSUER = "https://app.ctf.quack/realms/ctf"
AUD = "ctf-api"
SUB = "11111111-1111-4111-8111-111111111111"
RATES_URL = "https://app.ctf.quack/rates"


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


# ---------------------------------------------------------------------------
# local authority: RSA signing key + injectable JWKS
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def authority():
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rogue_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = signing_key.public_key().public_numbers()
    jwks = {"keys": [{
        "kty": "RSA", "kid": "test-key-1", "use": "sig", "alg": "RS256",
        "n": b64u(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": b64u(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    }]}

    def mint(jkt=None, *, sub=SUB, aud=AUD, iss=ISSUER, key=None,
             exp_offset=3600, iat_offset=0):
        claims = {
            "iss": iss, "sub": sub, "aud": aud,
            "iat": int(time.time()) + iat_offset,
            "exp": int(time.time()) + exp_offset,
            "typ": "Bearer", "azp": "quackrates",
        }
        if jkt:
            claims["cnf"] = {"jkt": jkt}
        return pyjwt.encode(claims, key or signing_key, algorithm="RS256",
                            headers={"kid": "test-key-1"})

    return signing_key, rogue_key, jwks, mint


@pytest.fixture()
def verifier(authority):
    _, _, jwks, _ = authority
    return token_mod.TokenVerifier(
        jwks_url=f"{ISSUER}/protocol/openid-connect/certs",
        issuer=ISSUER,
        fetcher=lambda: jwks,      # <-- injection seam: no live Keycloak
    )


# ---------------------------------------------------------------------------
# DPoP keys + proof minting
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def dpop_key():
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture(scope="module")
def dpop_key2():
    return ec.generate_private_key(ec.SECP256R1())


def ec_public_jwk(key: ec.EllipticCurvePrivateKey) -> dict:
    nums = key.public_key().public_numbers()
    return {
        "kty": "EC", "crv": "P-256",
        "x": b64u(nums.x.to_bytes(32, "big")),
        "y": b64u(nums.y.to_bytes(32, "big")),
    }


def ec_private_d_member(key: ec.EllipticCurvePrivateKey) -> str:
    return b64u(key.private_numbers().private_value.to_bytes(32, "big"))


def ath_of(token: str) -> str:
    return b64u(hashlib.sha256(token.encode("ascii")).digest())


def make_proof(private_key, jwk, *, ath, htm="GET", htu=RATES_URL,
               nonce=None, jti=None, iat=None, typ="dpop+jwt",
               alg="ES256", extra_jwk_members=None, omit=()):
    header_jwk = dict(jwk)
    if extra_jwk_members:
        header_jwk.update(extra_jwk_members)
    header = {"typ": typ, "jwk": header_jwk}
    claims = {
        "jti": jti or str(uuid.uuid4()),
        "htm": htm,
        "htu": htu,
        "iat": int(time.time()) if iat is None else iat,
        "ath": ath,
    }
    if nonce is not None:
        claims["nonce"] = nonce
    for name in omit:
        claims.pop(name, None)
    return pyjwt.encode(claims, private_key, algorithm=alg, headers=header)


@pytest.fixture()
def env(authority, dpop_key):
    """(verifier, access_token, claims, nonce_mgr, replay) — happy baseline."""
    _, _, _, mint = authority
    verifier = token_mod.TokenVerifier(ISSUER + "/certs", issuer=ISSUER,
                                       fetcher=lambda: authority[2])
    jkt = dpop.jwk_thumbprint(ec_public_jwk(dpop_key))
    at = mint(jkt)
    claims = verifier.verify(at)
    assert claims["cnf"]["jkt"] == jkt
    nonces = nonce_mod.NonceManager(b"unit-test-nonce-secret-0123456789abcdef")
    replay = dpop.ReplayCache()
    return verifier, at, claims, nonces, replay


def valid_proof(env, dpop_key, **overrides):
    _, at, _, nonces, _ = env
    jwk = ec_public_jwk(dpop_key)
    jkt = dpop.jwk_thumbprint(jwk)
    kwargs = {"ath": ath_of(at), "nonce": nonces.issue(jkt)}
    kwargs.update(overrides)
    return make_proof(dpop_key, jwk, **kwargs)


def tamper_header(proof: str, **changes) -> str:
    """Rewrite header members WITHOUT re-signing: only a pre-signature header
    check (as the RFC mandates) can catch this class of forgery."""
    head, payload, signature = proof.split(".")
    header = json.loads(base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)))
    header.update(changes)
    new_head = base64.urlsafe_b64encode(
        json.dumps(header, separators=(",", ":")).encode()).rstrip(b"=").decode()
    return f"{new_head}.{payload}.{signature}"


def check_valid(env, proof, dpop_key=dpop_key, *, method="GET", url=RATES_URL):
    _, at, claims, nonces, replay = env
    return dpop.authorize(proof, access_token=at, method=method,
                               public_url=url, at_claims=claims,
                               nonce_mgr=nonces, replay=replay)


# ===========================================================================
# RFC 7638 JWK thumbprint
# ===========================================================================
RFC7638_N = ("0vx7agoebGcQSuuPiLJXZptN9nndrQmbXEps2aiAFbWhM78LhWx4cbbfAAtVT8"
             "6zwu1RK7aPFFxuhDR1L6tSoc_BJECPebWKRXjBZCiFV4n3oknjhMstn64tZ_2W"
             "-5JsGY4Hc5n9yBXArwl93lqt7_RN5w6Cf0h4QyQ5v-65YGjQR0_FDW2QvzqY36"
             "8QQMicAtaSqzs8KJZgnYb9c7d0zgdAZHzu6qMQvRL5hajrn1n91CbOpbISD08q"
             "NLyrdkt-bFTWhAI4vMQFh6WeZu0fM4lFd2NcRwr3XPksINHaQ-G_xBniIqbw0L"
             "s1jF44-csFCur-kEgU8awapJzKnqDKgw")
RFC7638_THUMBPRINT = "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"


class TestThumbprint:
    def test_rfc7638_known_vector(self):
        jwk = {"kty": "RSA", "n": RFC7638_N, "e": "AQAB",
               "alg": "RS256", "kid": "2011-04-29"}  # extras are ignored
        assert dpop.jwk_thumbprint(jwk) == RFC7638_THUMBPRINT

    def test_ec_canonical_form_and_member_order_independence(self, dpop_key):
        jwk = ec_public_jwk(dpop_key)
        # independently constructed canonical JSON (RFC 7638 §3.3.4)
        canon = ('{"crv":"P-256","kty":"EC","x":"%s","y":"%s"}' % (jwk["x"], jwk["y"]))
        expected = b64u(hashlib.sha256(canon.encode("ascii")).digest())
        assert dpop.jwk_thumbprint(jwk) == expected
        reordered = {"y": jwk["y"], "x": jwk["x"], "kty": jwk["kty"], "crv": jwk["crv"]}
        assert dpop.jwk_thumbprint(reordered) == expected

    def test_missing_member_rejected(self, dpop_key):
        jwk = ec_public_jwk(dpop_key)
        del jwk["y"]
        with pytest.raises(dpop.AuthError):
            dpop.jwk_thumbprint(jwk)


# ===========================================================================
# access-token verification (JWKS injected)
# ===========================================================================
class TestTokenVerifier:
    def test_happy_path_exposes_claims(self, verifier, authority):
        _, _, _, mint = authority
        at = mint("aaa")
        claims = verifier.verify(at, audience=AUD)
        assert claims["sub"] == SUB and claims["cnf"]["jkt"] == "aaa"

    def test_forged_signature_rejected(self, verifier, authority):
        _, rogue, _, _ = authority
        forged = authority[3]("bbb", key=rogue)  # signed by a non-JWKS key
        with pytest.raises(token_mod.TokenVerificationError):
            verifier.verify(forged)

    def test_wrong_issuer_rejected(self, verifier, authority):
        at = authority[3]("bbb", iss="https://evil.test/realms/ctf")
        with pytest.raises(token_mod.TokenVerificationError):
            verifier.verify(at)

    def test_expired_rejected(self, verifier, authority):
        at = authority[3]("bbb", exp_offset=-10)
        with pytest.raises(token_mod.TokenVerificationError):
            verifier.verify(at)

    def test_audience_enforced_when_requested(self, verifier, authority):
        at = authority[3]("bbb")
        assert verifier.verify(at, audience=AUD)["aud"]
        with pytest.raises(token_mod.TokenVerificationError):
            verifier.verify(at, audience="some-other-api")
        # token without the expected audience fails the flag-style check
        wrong_aud = authority[3]("bbb", aud="elsewhere")
        with pytest.raises(token_mod.TokenVerificationError):
            verifier.verify(wrong_aud, audience=AUD)


# ===========================================================================
# DPoP proof validation — the full RFC 9449 checklist
# ===========================================================================
class TestDpopProof:
    def test_valid_proof_passes(self, env, dpop_key):
        proof = valid_proof(env, dpop_key)
        claims = check_valid(env, proof)
        assert claims["htm"] == "GET" and claims["htu"] == RATES_URL

    def test_wrong_htm_fails(self, env, dpop_key):
        proof = valid_proof(env, dpop_key, htm="POST")
        with pytest.raises(dpop.AuthError, match="htm"):
            check_valid(env, proof)

    def test_wrong_htu_fails(self, env, dpop_key):
        proof = valid_proof(env, dpop_key, htu="https://app.ctf.quack/flag")
        with pytest.raises(dpop.AuthError, match="htu"):
            check_valid(env, proof)

    def test_htu_must_be_public_url_not_backend_url(self, env, dpop_key):
        # ADR-0005: a proof signed for the backend-local URL must fail.
        proof = valid_proof(env, dpop_key, htu="http://resource_server:8002/rates")
        with pytest.raises(dpop.AuthError, match="htu"):
            check_valid(env, proof)

    def test_stale_iat_fails(self, env, dpop_key):
        proof = valid_proof(env, dpop_key, iat=int(time.time()) - 3600)
        with pytest.raises(dpop.AuthError, match="stale"):
            check_valid(env, proof)

    def test_far_future_iat_fails(self, env, dpop_key):
        proof = valid_proof(env, dpop_key, iat=int(time.time()) + 600)
        with pytest.raises(dpop.AuthError, match="future"):
            check_valid(env, proof)

    def test_missing_ath_fails(self, env, dpop_key):
        proof = valid_proof(env, dpop_key, omit=("ath",))
        with pytest.raises(dpop.AuthError, match="ath"):
            check_valid(env, proof)

    def test_ath_mismatch_fails(self, env, dpop_key):
        other_token = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJvdGhlciJ9.sig"
        proof = valid_proof(env, dpop_key, ath=ath_of(other_token))
        with pytest.raises(dpop.AuthError, match="ath"):
            check_valid(env, proof)

    def test_jwk_with_private_member_d_fails(self, env, dpop_key):
        # proof is honestly re-signed, so only the private-member check can catch it
        proof = valid_proof(env, dpop_key,
                            extra_jwk_members={"d": ec_private_d_member(dpop_key)})
        with pytest.raises(dpop.AuthError, match="private member"):
            check_valid(env, proof)

    def test_wrong_alg_fails(self, env, dpop_key):
        # alg downgraded in the header after signing: rejected pre-signature
        proof = tamper_header(valid_proof(env, dpop_key), alg="ES512")
        with pytest.raises(dpop.AuthError, match="alg"):
            check_valid(env, proof)

    def test_none_alg_fails(self, env, dpop_key):
        proof = tamper_header(valid_proof(env, dpop_key), alg="none")
        with pytest.raises(dpop.AuthError, match="alg"):
            check_valid(env, proof)

    def test_wrong_typ_fails(self, env, dpop_key):
        proof = tamper_header(valid_proof(env, dpop_key), typ="JWT")
        with pytest.raises(dpop.AuthError, match="typ"):
            check_valid(env, proof)

    def test_jku_header_rejected(self, env, dpop_key):
        proof = tamper_header(valid_proof(env, dpop_key),
                              jku="https://evil.test/jwks.json")
        with pytest.raises(dpop.AuthError, match="jku"):
            check_valid(env, proof)

    def test_forged_signature_fails(self, env, dpop_key, dpop_key2):
        # proof header advertises key1's jwk but is signed with key2's secret
        _, at, _, nonces, _ = env
        jwk1 = ec_public_jwk(dpop_key)
        proof = make_proof(dpop_key2, jwk1, ath=ath_of(at),
                           nonce=nonces.issue(dpop.jwk_thumbprint(jwk1)))
        with pytest.raises(dpop.AuthError, match="signature"):
            check_valid(env, proof)

    def test_unbound_access_token_fails(self, authority, env, dpop_key):
        _, _, _, nonces, replay = env
        _, rogue_key, jwks, mint = authority
        del rogue_key
        at = mint(None)  # no cnf claim at all
        verifier = token_mod.TokenVerifier("unused", issuer=ISSUER, fetcher=lambda: jwks)
        claims = verifier.verify(at)
        proof = make_proof(dpop_key, ec_public_jwk(dpop_key), ath=ath_of(at),
                           nonce=nonces.issue("irrelevant"))
        with pytest.raises(dpop.AuthError, match="key-bound"):
            dpop.authorize(proof, access_token=at, method="GET",
                                public_url=RATES_URL, at_claims=claims,
                                nonce_mgr=nonces, replay=replay)

    def test_thumbprint_mismatch_vs_cnf_jkt_fails(self, authority, env,
                                                  dpop_key, dpop_key2):
        _, _, _, nonces, replay = env
        _, _, jwks, mint = authority
        # token bound to key2; proof made with key1 (valid proof!): must fail
        jwk2 = ec_public_jwk(dpop_key2)
        at = mint(dpop.jwk_thumbprint(jwk2))
        verifier = token_mod.TokenVerifier("unused", issuer=ISSUER, fetcher=lambda: jwks)
        claims = verifier.verify(at)
        proof = make_proof(dpop_key, ec_public_jwk(dpop_key), ath=ath_of(at),
                           nonce=nonces.issue(dpop.jwk_thumbprint(ec_public_jwk(dpop_key))))
        with pytest.raises(dpop.AuthError, match="cnf.jkt"):
            dpop.authorize(proof, access_token=at, method="GET",
                                public_url=RATES_URL, at_claims=claims,
                                nonce_mgr=nonces, replay=replay)

    def test_replayed_jti_fails(self, env, dpop_key):
        proof = valid_proof(env, dpop_key)
        check_valid(env, proof)                      # first sight: ok
        with pytest.raises(dpop.AuthError, match="replay"):
            check_valid(env, proof)                  # replay: rejected

    def test_missing_nonce_challenges_with_fresh_nonce(self, env, dpop_key):
        proof = valid_proof(env, dpop_key, nonce=None, omit=("nonce",))
        with pytest.raises(dpop.AuthError) as excinfo:
            check_valid(env, proof)
        err = excinfo.value
        assert err.error == "use_dpop_nonce"
        assert err.nonce                             # challenge nonce handed back
        # the handshake completes: the fresh nonce validates for this key
        jkt = dpop.jwk_thumbprint(ec_public_jwk(dpop_key))
        ok, reason = env[3].validate(err.nonce, jkt)
        assert ok, reason

    def test_wrong_nonce_fails(self, env, dpop_key):
        proof = valid_proof(env, dpop_key, nonce="not-a-real-nonce")
        with pytest.raises(dpop.AuthError) as excinfo:
            check_valid(env, proof)
        assert excinfo.value.error == "use_dpop_nonce"

    def test_bearer_presented_cnf_token_rejected(self, env):
        at = env[1]                                  # has cnf.jkt
        with pytest.raises(dpop.AuthError, match="Bearer"):
            dpop.extract_access_token("Bearer " + at)

    def test_bearer_plain_token_also_rejected(self):
        with pytest.raises(dpop.AuthError):
            dpop.extract_access_token("Bearer totally.opaque")

    def test_dpop_scheme_extracts_token(self, env):
        at = env[1]
        assert dpop.extract_access_token("DPoP " + at) == at

    def test_unbound_token_via_bearer_message(self):
        unbound = pyjwt.encode({"sub": "x"},
                               rsa.generate_private_key(65537, 2048),
                               algorithm="RS256")
        with pytest.raises(dpop.AuthError, match="DPoP"):
            dpop.extract_access_token("Bearer " + unbound)


# ===========================================================================
# public-URL reconstruction (X-Forwarded-*)
# ===========================================================================
class TestPublicUrl:
    def test_forwards_used_and_query_fragment_stripped(self):
        headers = {"x-forwarded-proto": "https", "x-forwarded-host": "app.ctf.quack"}
        assert urls.public_url(headers, "/rates?team=1#frag") == RATES_URL

    def test_host_fallback_and_path_passthrough(self):
        headers = {"host": "flag.ctf.quack"}
        assert urls.public_url(headers, "/flag") == "https://flag.ctf.quack/flag"

    def test_scheme_from_forwarded_proto(self):
        headers = {"x-forwarded-proto": "http", "x-forwarded-host": "x.test"}
        assert urls.public_url(headers, "/rates") == "http://x.test/rates"

    def test_default_ports_stripped_otherwise_kept(self):
        h1 = {"x-forwarded-proto": "https", "x-forwarded-host": "app.ctf.quack:443"}
        assert urls.public_url(h1, "/rates") == RATES_URL
        h2 = {"x-forwarded-proto": "https", "x-forwarded-host": "app.ctf.quack:8443"}
        assert urls.public_url(h2, "/rates") == "https://app.ctf.quack:8443/rates"

    def test_proxy_chain_first_value_wins(self):
        headers = {"x-forwarded-proto": "https, http",
                   "x-forwarded-host": "app.ctf.quack, internal"}
        assert urls.public_url(headers, "/rates") == RATES_URL

    def test_routing_host_strips_port(self):
        assert urls.routing_host({"host": "FLAG.ctf.quack:443"}) == "flag.ctf.quack"

    def test_normalize_origin(self):
        assert urls.normalize_origin("https://app.ctf.quack") == "app.ctf.quack"
        assert urls.normalize_origin("APP.ctf.quack") == "app.ctf.quack"


# ===========================================================================
# stateless RS nonce
# ===========================================================================
class TestNonce:
    SECRET = b"nonce-secret-for-tests"
    JKT_A = "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"
    JKT_B = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGH012"

    def mgr(self, max_age=300):
        return nonce_mod.NonceManager(self.SECRET, max_age=max_age)

    def test_issue_validate_roundtrip(self):
        mgr = self.mgr()
        nonce = mgr.issue(self.JKT_A)
        ok, reason = mgr.validate(nonce, self.JKT_A)
        assert ok and reason == ""

    def test_key_binding(self):
        mgr = self.mgr()
        nonce = mgr.issue(self.JKT_A)
        ok, reason = mgr.validate(nonce, self.JKT_B)
        assert not ok and reason == "key_mismatch"

    def test_age_expiry(self):
        mgr = self.mgr(max_age=300)
        nonce = mgr.issue(self.JKT_A, now=time.time() - 400)
        ok, reason = mgr.validate(nonce, self.JKT_A)
        assert not ok and reason == "stale"
        # still inside the window: fresh issue validates
        assert mgr.validate(mgr.issue(self.JKT_A), self.JKT_A)[0]

    def test_forged_and_tampered_nonces_rejected(self):
        mgr = self.mgr()
        assert mgr.validate(self.JKT_A + "|" + "9" * 10, self.JKT_A)[0] is False
        real = mgr.issue(self.JKT_A)
        raw = base64.urlsafe_b64decode(real + "=" * (-len(real) % 4))
        tampered = raw[:-1] + bytes([raw[-1] ^ 0x01])
        tampered_b64 = base64.urlsafe_b64encode(tampered).rstrip(b"=").decode()
        ok, reason = mgr.validate(tampered_b64, self.JKT_A)
        assert not ok and reason == "bad_signature"
        assert mgr.validate("", self.JKT_A)[0] is False
        assert mgr.validate(None, self.JKT_A)[1] == "missing"

    def test_other_secret_cannot_validate(self):
        issuer = self.mgr()
        stranger = nonce_mod.NonceManager(b"different-secret-entirely")
        nonce = issuer.issue(self.JKT_A)
        ok, reason = stranger.validate(nonce, self.JKT_A)
        assert not ok and reason == "bad_signature"

    def test_json_roundtrip_safe(self):
        # nonces must survive JSON transport (they are plain ASCII)
        mgr = self.mgr()
        nonce = mgr.issue(self.JKT_A)
        assert json.loads(json.dumps({"n": nonce}))["n"] == nonce


# ===========================================================================
# replay cache TTL semantics (unit)
# ===========================================================================
class TestReplayCache:
    def test_first_sight_then_replay_then_expiry(self):
        cache = dpop.ReplayCache(ttl=10)
        now = time.time()
        assert cache.seen_before("jti-1", now=now) is False
        assert cache.seen_before("jti-1", now=now + 1) is True
        # after the TTL the same jti may recur (a new proof has a new iat window)
        assert cache.seen_before("jti-1", now=now + 11) is False

    def test_stores_hash_not_raw_jti(self):
        cache = dpop.ReplayCache(ttl=60)
        cache.seen_before("sensitive-jti")
        stored = next(iter(cache._seen))
        assert stored == hashlib.sha256(b"sensitive-jti").hexdigest()

    def test_flood_does_not_evict_live_jti(self):
        # Regression guard (cf. Spring CVE-2026-41707): flooding the cache past
        # its prune threshold must NOT drop a still-unexpired jti and reopen a
        # replay window. Only EXPIRED entries may be pruned.
        cache = dpop.ReplayCache(ttl=100)
        now = 1_000.0
        assert cache.seen_before("victim-jti", now=now) is False
        for i in range(5000):                       # > the 4096 prune threshold
            assert cache.seen_before(f"flood-{i}", now=now) is False
        # the victim is still within its TTL => replay must be detected
        assert cache.seen_before("victim-jti", now=now) is True

    def test_prune_only_removes_expired_entries(self):
        cache = dpop.ReplayCache(ttl=10)
        now = 1_000.0
        cache.seen_before("old", now=now)           # expires at now+10
        # flood AFTER the old entry has expired; the opportunistic prune should
        # reclaim it while every live flood entry stays remembered.
        later = now + 11
        for i in range(5000):
            assert cache.seen_before(f"flood-{i}", now=later) is False
        assert hashlib.sha256(b"old").hexdigest() not in cache._seen
        assert cache.seen_before("flood-0", now=later) is True
