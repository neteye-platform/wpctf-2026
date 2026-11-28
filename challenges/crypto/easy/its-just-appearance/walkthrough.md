# Walkthrough — it's just appearance (crypto / easy)

You get one JPEG. The solution is three short steps: grab a string from
the metadata, use it as a `steghide` passphrase, then break one Vigenère
layer using known plaintext.

## Step 1 — Retrieve the "flag" in the image metadata

When given an image, one of the first things to do is to inspect its metadata
for hidden comments or other useful information.

`strings` shows a comment embedded in the JPEG that looks like a
flag:

```bash
$ strings its-just-appearance.jpg | grep -i flag
the flag for this challenge is {4_v3ry_34sy_ch4ll3ng3}
```

Submitting `{4_v3ry_34sy_ch4ll3ng3}` or `WPCTF{4_v3ry_34sy_ch4ll3ng3}`
won't work.

## Step 2 — Extract the hidden message

The metadata did not contain the real flag, so look for information hidden
inside the image itself. `steghide` can extract data embedded in JPEG image
data, but it requires a passphrase. Try to use the fake flag found before!

```bash
$ steghide extract -sf its-just-appearance.jpg -p '{4_v3ry_34sy_ch4ll3ng3}' -xf message.txt
$ cat message.txt
uoi gobn jpu uomt fihpmhoni jv xwgui{t07h7o7ks7qo2_2v_o7x_duzwx1jsbti1}
```

This is a crypto challenge, so this is *surely* an encrypted message. The next
step is to identify the cipher and decrypt it.

## Step 3 — Known-plaintext Vigenère

The message is encrypted with a Vigenère cipher over the
36-symbol alphabet `abcdefghijklmnopqrstuvwxyz0123456789`. Characters
outside that alphabet (spaces, `{`, `}`, `_`) pass through unshifted and
**do not consume a key character** — which is why you can already see the
`...{..._..._...}` flag skeleton in the ciphertext.

The known plaintext is easy to guess: the message almost certainly starts
with the same sentence the metadata advertised — `the flag for this challenge is `.
Align that text against the ciphertext,
and compute `shift = cipher_pos - plain_pos mod 36`, mapping each shift
back to a letter:

```
plain : t  h  e  f  l  a  g  ...
cipher: u  o  i  g  o  b  n  ...
shift : 1  7  4  1  3  1  7  ...
key   : b  h  e  b  d  b  h  ...
```

The first four shifts are `b h e b` — perfectly consistent with
a period-3 key `bhe` (the 4th shift equals the 1st, looking like the key
wrapping around). But a true `bhe` key would need the **5th** shift to be
`h`, and it's `d`. The repeat at position 4 was a coincidence. Keep
extending the crib to the full sentence and the shifts cycle with the
real period 5: **key = `bhebd`**.

Decrypting the whole payload with `bhebd` gives:

```
the flag for this challenge is WPCTF{st3g4n0gr4phy_1s_n0t_crypt0gr4phy}
```
