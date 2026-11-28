# Second Hand Secrets

## Description

During a review of a field gateway incident, investigators recovered a packet capture from the
gateway and its telemetry collector. The gateway uses `telemetryd` to send encrypted operational
metrics to a local collector. We believe sensitive provisioning data may have been included in
those metrics. We also found these release notes for `telemetryd`.

Recover the secret from the captured traffic.

## Solution

The player gets a zip file, containing the a pcapng file, as well as some release notes of the
service.

Loading the pcapng file with wireshark, the first thing the player will find interesting is a http
request that was performed at the beginning of the captured traffic. It is a simple health check
that returns the following json object:

```json
{
  "status": "ok",
  "service": "telemetryd",
  "version": "2.4.7",
  "uptime_s": 10816,
  "pid": 1847,
  "region": "",
  "queue_depth": 3,
  "build": "2026.09.18-rc3"
}
```

The first clue here is obvious, we know from which version the dump was captured. So we know the
issue was likely patched later than that. Looking through the release notes, every player should
take note of the following release note:

> Fixed RNG seeding on startup with `fast-boot` always defaulting to time in milli-seconds.

A weak rng is often a clear attack vector for cryptographic protocols. Looking for `fast-boot` in
the release notes, the players can also find the fix

> **health:** Fixed region not being initialized correctly on `fast-boot`. (PR #1930)

Seeing that our json in fact does contain an empty region, we can assume that the service was
in fact started with fast-boot. With the `uptime_s` of the health request and the metadata in
wireshark about when the package was captured, we can limit the actual seed for the rng to a few
seconds. 

Next up, we need to know how the RNG is actually used in the application. In the release notes of
version `2.0.4` we find a mention of a "X25519 public key" and version `2.4.2` mentions a
xorshift64 step.

The release notes also tell us that all protocol messages on the port 7000 start with four bytes
of length, followed by a message type and then the actual data.

``` python
from scapy.all import PcapNgReader, TCP

with PcapNgReader("evidence.pcapng") as packets:
    for packet in packets:
        payload = bytes(packet[TCP].payload).hex()
        if len(payload) == 0:
            continue
        
        if packet[TCP].sport == 7000:
            print("<<<", payload[:8], payload[8:10], payload[10:])
        if packet[TCP].dport == 7000:
            print(">>>", payload[:8], payload[8:10], payload[10:])
```

Here we can see all the packages that were exchanged. First the `HELLO` message, with the client
public key, then the `WELCOME` message, with the servers 16 byte session id and then the server
public key.

Combining this with the data from before, we can brute-force the actual key:

``` python
from scapy.all import PcapNgReader, TCP

PACKAGE_CAPTURE = 1791211400
UPTIME = 10816
# Give the server a second of grace period.
START_TIME_MS = (PACKAGE_CAPTURE - UPTIME - 1) * 1000
TEST_FRAME = 3000

with PcapNgReader("evidence.pcapng") as packets:
    for packet in packets:
        payload = bytes(packet[TCP].payload)
        if len(payload) == 0:
            continue
       
        if payload[4] == 0x02:
            # 4 byte length, 1 byte type, 16 bytes session_id 
            session_id = payload[5:21]
            public_key = payload[21:]
            break
    else:
        print("Could not find the WELCOME message :(")
        exit(1)

assert public_key is not None, "public key not found!"
print("captured public key:", public_key.hex())

class Xorshift64:
    mask = (1 << 64) - 1
    state = 0

    def __init__(self, state: int):
        self.state = state

    def next(self):
        x = self.state
        x ^= x >> 12
        x ^= (x << 25) & self.mask 
        x ^= x >> 27
        self.state = x & self.mask 
        return (self.state * 2685821657736338717) & self.mask 


from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

for i in range(TEST_FRAME):
    seed = START_TIME_MS + i
    xorshift64 = Xorshift64(seed)
    private_key_bytes = b"".join(xorshift64.next().to_bytes(8, "little") for _ in range(4))
    
    private_key = X25519PrivateKey.from_private_bytes(private_key_bytes)
    public_key_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )

    if public_key_bytes == public_key:
        print(f"Found matching public key at startup time {seed}")
        break
else:
    print("No matching key found :(")
    exit(1)

print("Private key:", private_key_bytes.hex())
```

With that private key, we can now derive the actual key:


``` python
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

with PcapNgReader("evidence.pcapng") as packets:
    for packet in packets:
        payload = bytes(packet[TCP].payload)
        if len(payload) == 0:
            continue
       
        if payload[4] == 0x01:
            # as bytes: 4 byte length, 1 byte type
            client_public_key = payload[5:]
            break
    else:
        print("Could not find the WELCOME message :(")
        exit(1)

shared_secret = private_key.exchange(
    X25519PublicKey.from_public_bytes(client_public_key)
)
session_key = HKDF(
    algorithm=hashes.SHA256(),
    length=32,
    salt=session_id,
    info=b"telemetryd/v1/metrics",
).derive(shared_secret)

print("Session key:", session_key.hex())
```

Now all that's left to do is decrypt the actual traffic:

``` python
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from scapy.all import PcapNgReader, TCP

cipher = ChaCha20Poly1305(session_key)

with PcapNgReader("evidence.pcapng") as packets:
    for packet in packets:
        if TCP not in packet or packet[TCP].dport != 7000:
            continue

        payload = bytes(packet[TCP].payload)
        if len(payload) < 41 or payload[4] != 0x03:  # DATA
            continue

        frame_length = int.from_bytes(payload[0:4], "big")
        sequence_bytes = payload[5:9]
        nonce = payload[9:21]
        ciphertext_length = int.from_bytes(payload[21:25], "big")

        if len(payload) != 4 + frame_length:
            raise ValueError("TCP payload does not contain exactly one frame")
        if len(payload) != 25 + ciphertext_length + 16:
            raise ValueError("Invalid DATA frame length")

        ciphertext_and_tag = payload[25:]
        aad = b"TEL1" + session_id + sequence_bytes

        plaintext = cipher.decrypt(nonce, ciphertext_and_tag, aad)
        sequence = int.from_bytes(sequence_bytes, "big")
        print(sequence, plaintext.decode("utf-8"), end="")
```

Revealing the traffic:

```
0 system,host=field-gateway-17,region=lab-west cpu_pct=17.2,memory_pct=63.8,queue_depth=3i 1791211397411123428
1 network,host=field-gateway-17,iface=eth0 rx_bytes=8312291i,tx_bytes=1229910i 1791211398411123428
2 storage,host=field-gateway-17,mount=/data used_pct=44.8,free_bytes=8052090880i 1791211399411123428
3 system,host=field-gateway-17,region=lab-west cpu_pct=16.8,memory_pct=63.9,queue_depth=0i 1791211400412081912
4 network,host=field-gateway-17,iface=eth0 rx_bytes=8313452i,tx_bytes=1230157i 1791211400417404849
5 provisioning,host=field-gateway-17,stage=finalize provisioning_token="WPCTF{m1ll1s3c0nds_m4k3_gr34t_s3cr3ts}" 1791211400422544910
```
