"""The primitives against the published test vectors of their own documents."""

import hashlib
import struct
import unittest

import codec
import ecdsa
import ed25519
import hpke
import keys
import sfv
import strictjson
import symmetric
from rules import Reject

H = bytes.fromhex


class Hashes(unittest.TestCase):
    def test_keccak_256(self):
        known = {
            b"": "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
            b"abc": "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45",
        }
        for message, digest in known.items():
            self.assertEqual(symmetric.keccak256(message).hex(), digest)

    def test_permutation_against_sha3(self):
        for size in (0, 1, 135, 136, 137, 500):
            message = bytes(i & 255 for i in range(size))
            self.assertEqual(symmetric.keccak256(message, 0x06), hashlib.sha3_256(message).digest())

    def test_hkdf_rfc5869_a1(self):
        prk = symmetric.hkdf_extract(H("000102030405060708090a0b0c"), b"\x0b" * 22)
        self.assertEqual(prk.hex(), "077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5")
        okm = symmetric.hkdf_expand(prk, H("f0f1f2f3f4f5f6f7f8f9"), 42)
        self.assertEqual(okm.hex(), "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf"
                                    "34007208d5b887185865")


class Ed25519(unittest.TestCase):
    RFC8032 = (
        ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
         "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
         "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
         "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
        ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
         "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
         "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
         "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
        ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
         "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
         "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
         "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
    )

    def test_rfc8032_section_7_1(self):
        for seed, public, message, signature in self.RFC8032:
            self.assertEqual(ed25519.public(H(seed)).hex(), public)
            self.assertEqual(ed25519.sign(H(seed), H(message)).hex(), signature)
            ed25519.verify(H(public), H(message), H(signature))

    def test_changed_signature_is_refused(self):
        _, public, message, signature = self.RFC8032[1]
        for index, rule in ((0, "01.ed25519.r-point"), (40, "01.ed25519.equation")):
            changed = bytearray(H(signature))
            changed[index] ^= 1
            with self.assertRaises(Reject) as caught:
                ed25519.verify(H(public), H(message), bytes(changed))
            self.assertEqual(caught.exception.rule, rule)

    def test_small_order_points(self):
        # The identity, the point of order two, one of order four, two of order eight.
        points = ("01" + "00" * 31, "ec" + "ff" * 30 + "7f", "00" * 32,
                  "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
                  "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a")
        for point in points:
            with self.assertRaises(Reject) as caught:
                ed25519.check_key(H(point))
            self.assertEqual(caught.exception.rule, "01.ed25519.key-small-order")


class Ecdsa(unittest.TestCase):
    PRIVATE = 0xC9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721
    RFC6979 = {
        b"sample": (0xEFD48B2AACB6A8FD1140DD9CD45E81D69D2C877B56AAF991C34D0EA84EAF3716,
                    0xF7CB1C942D657C41D436C7A1B6E29F65F3E900DBB9AFF4064DC4AB2F843ACDA8),
        b"test": (0xF1ABB023518351CD71D881567B1EA663ED3EFCF6C5132B354F28D3B0B7D38367,
                  0x019F4113742A2B14BD25926B49C649155F267E60D3814B4C0CC84250E46F0083),
    }

    def test_p256_rfc6979_a_2_5(self):
        curve = ecdsa.P256
        x, y = ecdsa.mul(curve, self.PRIVATE, curve.g)
        self.assertEqual(x, 0x60FED4BA255A9D31C961EB74C6356D68C049B8923B61FA6CE669622E60F29FB6)
        self.assertEqual(y, 0x7903FE1008B8BC99A41AE9E95628BC64F2F1B20C2D7E9F5177A3C294D4462299)
        for message, (r, s) in self.RFC6979.items():
            found = ecdsa.sha256_sign(curve, self.PRIVATE, message)
            self.assertEqual(found[:2], (r, min(s, curve.n - s)))
            digest = hashlib.sha256(message).digest()
            self.assertTrue(ecdsa.verify(curve, (x, y), digest, r, s))
            self.assertFalse(ecdsa.verify(curve, (x, y), digest, r, s ^ 1))
            self.assertEqual(ecdsa.recover(curve, digest, *found), (x, y))

    def test_secp256k1_known_signature(self):
        # Widely published vector: private key 1, SHA-256("Satoshi Nakamoto").
        r, s, v = ecdsa.sha256_sign(ecdsa.SECP256K1, 1, b"Satoshi Nakamoto")
        self.assertEqual(f"{r:064x}", "934b1ea10a4b3c1757e2b0c017d0b6143ce3c9a7e6a4a49860d7a6ab210ee3d8")
        self.assertEqual(f"{s:064x}", "2442ce9d2b916064108014783e923ec36b49743e2ffa1c4496f01a512aafd9e5")
        digest = hashlib.sha256(b"Satoshi Nakamoto").digest()
        self.assertEqual(ecdsa.recover(ecdsa.SECP256K1, digest, r, s, v), ecdsa.SECP256K1.g)

    def test_ethereum_address(self):
        private = 0x4C0883A69102937D6231471B5DBB6204FE5129617082792AE468D01A3F362318
        public = keys.uncompressed(ecdsa.mul(ecdsa.SECP256K1, private, ecdsa.SECP256K1.g))
        self.assertEqual(keys.ethereum_address(public), "0x2c7536e3605d9c16a7a3d7b1898e529396a65c23")

    def test_point_encodings(self):
        point = ecdsa.SECP256K1.g
        full = keys.uncompressed(point)
        for data in (full, full[1:], keys.compressed(point)):
            self.assertEqual(keys.decode_point("secp256k1", data), point)
        for data in (b"", full[:-1], b"\x05" + full[1:]):
            self.assertRaises(Reject, keys.decode_point, "secp256k1", data)
        self.assertRaises(Reject, keys.decode_point, "p256", keys.compressed(ecdsa.P256.g))


class Agreement(unittest.TestCase):
    def test_x25519_rfc7748_section_5_2(self):
        scalar = H("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4")
        u = H("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c")
        self.assertEqual(symmetric.x25519(scalar, u).hex(),
                         "c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")

    def test_x25519_rfc7748_section_6_1(self):
        alice = H("77076d0a7318a57d3c16c17251b26645" "df4c2f87ebc0992ab177fba51db92c2a")
        bob = H("5dab087e624a8a4b79e17f8b83800ee6" "6f3bb1292618b6fd1c2f8b27ff88e0eb")
        shared = "4a5d9d5ba4ce2de1728e3bf480350f25" "e07e21c947d19e3376f09b3c1e161742"
        self.assertEqual(symmetric.x25519(alice, symmetric.x25519_public(bob)).hex(), shared)
        self.assertEqual(symmetric.x25519(bob, symmetric.x25519_public(alice)).hex(), shared)

    def test_hpke_rfc9180_a_2_1(self):
        ephemeral = H("f4ec9b33b792c372c1d2c2063507b684ef925b8c75a42dbcbf57d63ccd381600")
        private = H("8057991eef8f1f1af18f4a9491d16a1ce333f695d4db8e38da75975c4478e0fb")
        public = H("4310ee97d88cc1f088a5576c77ab0cf5c3ac797f3d95139c6c84b5429c59662a")
        info = H("4f6465206f6e2061204772656369616e2055726e")
        enc, secret = hpke.encapsulate(ephemeral, public)
        self.assertEqual(enc.hex(), "1afa08d3dec047a643885163f1180476fa7ddb54c6a8029ea33f95796bf2ac4a")
        self.assertEqual(secret.hex(), "0bbe78490412b4bbea4812666f7916932b828bba79942424abb65244930d69a7")
        self.assertEqual(hpke.decapsulate(enc, private), secret)
        self.assertEqual(hpke.key_schedule(secret, info, b"key", 32).hex(),
                         "ad2744de8e17f4ebba575b3f5f5a8fa1f69c2a07f6e7500bc60ca6e3e3ec1c91")
        self.assertEqual(hpke.export(secret, info, b"").hex(),
                         "4bbd6243b8bb54cec311fac9df81841b6fd61f56538a775e7c80a9f40160606e")
        self.assertEqual(hpke.export(secret, info, b"TestContext").hex(),
                         "5acb09211139c43b3090489a9da433e8a30ee7188ba8b0a9a1ccf0c229283e53")


class Aead(unittest.TestCase):
    def test_rfc8439_section_2_8_2(self):
        key = bytes(range(0x80, 0xA0))
        nonce, aad = H("070000004041424344454647"), H("50515253c0c1c2c3c4c5c6c7")
        text = (b"Ladies and Gentlemen of the class of '99: If I could offer you "
                b"only one tip for the future, sunscreen would be it.")
        sealed = symmetric.aead_seal(key, nonce, text, aad)
        self.assertEqual(sealed[:16].hex(), "d31a8d34648e60db7b86afbc53ef7ec2")
        self.assertEqual(sealed[-16:].hex(), "1ae10b594f09e26a7e902ecbd0600691")
        self.assertEqual(symmetric.aead_open(key, nonce, sealed, aad), text)
        self.assertIsNone(symmetric.aead_open(key, nonce, sealed, aad + b"x"))


class Json(unittest.TestCase):
    def test_rfc8785_appendix_b_numbers(self):
        known = {
            "0000000000000000": "0", "8000000000000000": "0", "0000000000000001": "5e-324",
            "7fefffffffffffff": "1.7976931348623157e+308", "4340000000000000": "9007199254740992",
            "4430000000000000": "295147905179352830000", "44b52d02c7e14af6": "1e+23",
            "444b1ae4d6e2ef4e": "999999999999999700000", "444b1ae4d6e2ef50": "1e+21",
            "3eb0c6f7a0b5ed8c": "9.999999999999997e-7", "3eb0c6f7a0b5ed8d": "0.000001",
            "41b3de4355555555": "333333333.3333333", "41b3de4355555557": "333333333.33333343",
            "becbf647612f3696": "-0.0000033333333333333333", "43143ff3c1cb0959": "1424953923781206.2",
        }
        for bits, text in known.items():
            value = struct.unpack(">d", H(bits))[0]
            self.assertEqual(strictjson.format_number(value), text)

    def test_strict_reading(self):
        refused = {
            b'{"a":"1","a":"2"}': "02.duplicate", b'{"a":"1","A":"2"}': "02.case-variant",
            b'{"a":"\\ud800"}': "02.surrogate", b'{"a":"\\ud800\\u0041"}': "02.surrogate",
            b'{"a":"\\udc00"}': "02.surrogate", b'{"a":"\xff"}': "02.utf8",
            b"\xef\xbb\xbf{}": "02.bom", b"{} {}": "02.trailing", b'{"a":1}': "02.number",
            b"[" * 17 + b"]" * 17: "02.depth", b'{"a":"\x01"}': "02.syntax", b'{"a":}': "02.syntax",
            b'{"a":"b",}': "02.syntax", b"": "02.syntax", b"[]": "02.syntax",
        }
        for text, rule in refused.items():
            with self.assertRaises(Reject, msg=text) as caught:
                strictjson.read_signed(text)
            self.assertEqual(caught.exception.rule, rule, text)
        nested = b'{"a":' + b"[" * 15 + b"]" * 15 + b"}"
        self.assertTrue(strictjson.read_signed(nested))
        self.assertEqual(strictjson.read_signed(b' {"a":"\\ud83d\\ude02"}\n'), {"a": "\U0001f602"})


class Fields(unittest.TestCase):
    def test_rfc8941_round_trip(self):
        text = 'sig1=("a" "b";req);keyid="x\\"y";created=5;ok, sig2=:AQI=:'
        members = sfv.parse_dictionary(text)
        self.assertEqual([m[0] for m in members], ["sig1", "sig2"])
        self.assertEqual(members[1][1], ("bytes", b"\x01\x02"))
        self.assertEqual(sfv.write_dictionary(members), text)

    def test_rfc8941_faults(self):
        for text in ('a=("x""y")', "a=(", "a=:AQI:", "A=1", "a=1,", "a=1 b=2", 'a="\\x"'):
            self.assertRaises(sfv.SyntaxFault, sfv.parse_dictionary, text)

    def test_rfc9421_b_2_6(self):
        seed = codec.unb64url("n4Ni-HpISpVObnQMW0wOhCKROaIKqKtW_2ZYb2p9KcU")
        base = (
            '"date": Tue, 20 Apr 2021 02:07:55 GMT\n"@method": POST\n"@path": /foo\n'
            '"@authority": example.com\n"content-type": application/json\n"content-length": 18\n'
            '"@signature-params": ("date" "@method" "@path" "@authority" "content-type" '
            '"content-length");created=1618884473;keyid="test-key-ed25519"'
        )
        self.assertEqual(codec.b64(ed25519.sign(seed, base.encode())),
                         "wqcAqbmYJ2ji2glfAMaRy4gruYYnx2nEFN2HN6jrnDnQCK1u02Gb04v9EDgwUPiu"
                         "4A0w6vuQv5lIp5WPpBKRCw==")

    def test_base58_and_base64(self):
        self.assertEqual(codec.b58(b"Hello World!"), "2NEpo7TZRRrLZSi2U")
        self.assertEqual(codec.unb58("2NEpo7TZRRrLZSi2U"), b"Hello World!")
        self.assertEqual(codec.unb58(codec.b58(b"\0\0\x01")), b"\0\0\x01")
        for text in ("AQI", "AQJ=", "AQ I=", "AQI=\n", "_w=="):
            self.assertRaises(ValueError, codec.unb64, text)
        for text in ("AQI=", "AQJ", "A", "+w"):
            self.assertRaises(ValueError, codec.unb64url, text)


if __name__ == "__main__":
    unittest.main()
