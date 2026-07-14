# SPDX-License-Identifier: Apache-2.0
# Copyright Pionix GmbH and Contributors to EVerest
"""
PKI material resolution for the ISO 15118-2 Plug-and-Charge (PnC) conformance
tests.

The happy-path PnC flow needs, on the EV side:
  - the MO contract leaf certificate (DER) + its private key (+ password) to
    build the ContractSignatureCertChain and sign the AuthorizationReq;
  - the MO sub-CA certificates (DER) for the ContractSignatureCertChain
    SubCertificates (leaf-nearest first: SUB_CA2 then SUB_CA1);
  - the eMAID (== the leaf certificate's CommonName), which the SECC matches
    against the leaf CN;
  - the V2G root CA (PEM) to verify the SECC's TLS server certificate.

These are the same certs the SUT (EvseSecurity) is configured with; we resolve
them from the everest prefix's installed certs dir (etc/everest/certs), falling
back to the in-tree build/dist copy and finally the repo config/certs. No cert
minting is needed for the happy path (see the branch scouting notes).
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# eMAID default == CommonName of config/certs/client/mo/MO_LEAF.pem. Resolved
# dynamically from the leaf when possible (see ContractChain.emaid).
DEFAULT_EMAID = "UKSWI123456791A"
DEFAULT_KEY_PASSWORD = "123456"


def resolve_certs_dir(everest_prefix=None):
    """Locate the installed certs directory (the one EvseSecurity uses).

    Order: <everest_prefix>/etc/everest/certs, then the in-tree
    build/dist/etc/everest/certs, then the repo config/certs. Returns a Path or
    None if none contains the MO leaf certificate.
    """
    candidates = []
    if everest_prefix:
        candidates.append(Path(everest_prefix) / "etc" / "everest" / "certs")
    repo_root = Path(__file__).resolve().parents[3]
    candidates.append(repo_root / "build" / "dist" / "etc" / "everest" / "certs")
    candidates.append(repo_root / "config" / "certs")
    for cand in candidates:
        if (cand / "client" / "mo" / "MO_LEAF.der").is_file():
            return cand
    return None


def _cn_from_cert(pem_path: Path):
    """Best-effort CommonName extraction from a PEM cert (stdlib only)."""
    try:
        import ssl
        info = ssl._ssl._test_decode_cert(str(pem_path))  # noqa: SLF001
        for rdn in info.get("subject", ()):
            for key, value in rdn:
                if key in ("commonName", "CN"):
                    return value
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("CN extraction from %s failed: %s", pem_path, exc)
    return None


class ContractChain:
    """Accessors for the MO contract PKI material used by the PnC flow."""

    def __init__(self, certs_dir):
        self.certs_dir = Path(certs_dir)

    # -- contract leaf ----------------------------------------------------
    @property
    def leaf_der(self) -> bytes:
        return (self.certs_dir / "client" / "mo" / "MO_LEAF.der").read_bytes()

    @property
    def leaf_der_hex(self) -> str:
        return self.leaf_der.hex()

    @property
    def leaf_key_path(self) -> str:
        return str(self.certs_dir / "client" / "mo" / "MO_LEAF.key")

    @property
    def leaf_key_password(self) -> str:
        pw = self.certs_dir / "client" / "mo" / "MO_LEAF_PASSWORD.txt"
        if pw.is_file():
            return pw.read_text().strip()
        return DEFAULT_KEY_PASSWORD

    @property
    def emaid(self) -> str:
        cn = _cn_from_cert(self.certs_dir / "client" / "mo" / "MO_LEAF.pem")
        return cn or DEFAULT_EMAID

    # -- sub-CA chain (leaf-nearest first) --------------------------------
    @property
    def sub_ca_der_hex(self) -> list:
        subs = []
        for name in ("MO_SUB_CA2.der", "MO_SUB_CA1.der"):
            p = self.certs_dir / "ca" / "mo" / name
            if p.is_file():
                subs.append(p.read_bytes().hex())
        return subs

    # -- expired-cert variants (negative PaymentDetails cases 007/009/010) -
    # These TCs need a contract chain in which exactly ONE element is expired
    # (notAfter in the past) while everything else still verifies. We re-mint
    # the target certificate from the shipped (valid) one, preserving its
    # subject/issuer/serial/public key/extensions and re-signing it with the
    # SAME issuing key, but with a validity window entirely in the past. Because
    # the issuing key and the certified public key are unchanged, the rest of
    # the chain still verifies against the re-minted cert -- only its validity
    # check fails, so the SUT must reject on expiry (not on a chain/signature
    # error). The chain is (leaf-nearest first): LEAF <- MO_SUB_CA2 <- MO_SUB_CA1
    # <- MO_ROOT_CA. Keys live under client/mo/ (root + sub-CAs + leaf).
    _MO_KEY_PASSWORD = b"123456"
    # Deterministic past validity window (both bounds in the past -> expired).
    _EXPIRED_NOT_BEFORE = (2023, 1, 1)
    _EXPIRED_NOT_AFTER = (2024, 1, 1)

    def _mo_key_path(self, name: str) -> Path:
        return self.certs_dir / "client" / "mo" / name

    def _mint_expired_der(self, cert_der: bytes, issuer_key_path: Path) -> bytes:
        """Re-mint ``cert_der`` (a valid cert) as an expired one: same subject/
        issuer/serial/public key/extensions, validity window in the past, signed
        with the issuer's private key. Returns DER. Cached per (serial, issuer)."""
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import (
            Encoding, load_pem_private_key)

        cache = getattr(self, "_expired_cache", None)
        if cache is None:
            cache = self._expired_cache = {}
        cert = x509.load_der_x509_certificate(cert_der)
        key = str(issuer_key_path)
        ck = (cert.serial_number, key)
        if ck in cache:
            return cache[ck]
        issuer_key = load_pem_private_key(
            Path(issuer_key_path).read_bytes(), self._MO_KEY_PASSWORD)
        tz = datetime.timezone.utc
        not_before = datetime.datetime(*self._EXPIRED_NOT_BEFORE, tzinfo=tz)
        not_after = datetime.datetime(*self._EXPIRED_NOT_AFTER, tzinfo=tz)
        builder = (
            x509.CertificateBuilder()
            .subject_name(cert.subject)
            .issuer_name(cert.issuer)
            .public_key(cert.public_key())
            .serial_number(cert.serial_number)
            .not_valid_before(not_before)
            .not_valid_after(not_after))
        for ext in cert.extensions:
            builder = builder.add_extension(ext.value, ext.critical)
        expired = builder.sign(issuer_key, cert.signature_hash_algorithm)
        der = expired.public_bytes(Encoding.DER)
        cache[ck] = der
        return der

    @property
    def expired_leaf_der(self) -> bytes:
        """MO contract LEAF re-minted with a past validity window (issued by the
        unchanged, still-valid MO Sub-CA 2). For TC 007."""
        return self._mint_expired_der(self.leaf_der, self._mo_key_path("MO_SUB_CA2.key"))

    @property
    def expired_leaf_der_hex(self) -> str:
        return self.expired_leaf_der.hex()

    @property
    def sub_ca_der_hex_expired_sub_ca1(self) -> list:
        """Contract sub-CA chain (leaf-nearest first) with MO Sub-CA 1 expired
        and MO Sub-CA 2 unchanged (valid). For TC 009. Pair with the valid
        ``leaf_der_hex``."""
        sub2 = (self.certs_dir / "ca" / "mo" / "MO_SUB_CA2.der").read_bytes()
        sub1 = (self.certs_dir / "ca" / "mo" / "MO_SUB_CA1.der").read_bytes()
        expired_sub1 = self._mint_expired_der(sub1, self._mo_key_path("MO_ROOT_CA.key"))
        return [sub2.hex(), expired_sub1.hex()]

    @property
    def sub_ca_der_hex_expired_sub_ca2(self) -> list:
        """Contract sub-CA chain (leaf-nearest first) with MO Sub-CA 2 expired
        and MO Sub-CA 1 unchanged (valid). For TC 010. Pair with the valid
        ``leaf_der_hex``."""
        sub2 = (self.certs_dir / "ca" / "mo" / "MO_SUB_CA2.der").read_bytes()
        sub1 = (self.certs_dir / "ca" / "mo" / "MO_SUB_CA1.der").read_bytes()
        expired_sub2 = self._mint_expired_der(sub2, self._mo_key_path("MO_SUB_CA1.key"))
        return [expired_sub2.hex(), sub1.hex()]

    # -- V2G root (TLS server verification) -------------------------------
    @property
    def v2g_root_pem(self) -> str:
        return str(self.certs_dir / "ca" / "v2g" / "V2G_ROOT_CA.pem")

    # -- OEM provisioning material (CertificateInstallationReq) -----------
    # The EV signs the CertificateInstallationReq with its OEM provisioning leaf
    # key and presents the OEM provisioning leaf certificate (OEMProvisioningCert).
    @property
    def oem_leaf_der_hex(self) -> str:
        return (self.certs_dir / "client" / "oem" / "OEM_LEAF.der").read_bytes().hex()

    @property
    def oem_leaf_key_path(self) -> str:
        return str(self.certs_dir / "client" / "oem" / "OEM_LEAF.key")

    @property
    def oem_leaf_key_password(self) -> str:
        pw = self.certs_dir / "client" / "oem" / "OEM_LEAF_PASSWORD.txt"
        if pw.is_file():
            return pw.read_text().strip()
        return DEFAULT_KEY_PASSWORD

    @property
    def root_certificate_ids(self) -> list:
        """ListOfRootCertificateIDs for the CertificateInstallationReq (the roots
        the EV trusts for the SA provisioning chain). The SECC relays the request
        verbatim to its provisioning backend, so a single representative entry
        suffices for the SIL flow."""
        return [{"X509IssuerName": "CN=V2G Root CA, DC=iso15118, DC=V2G",
                 "X509SerialNumber": 12345}]

    # -- CPS / SA provisioning material (CertificateInstallationRes) ------
    # The SIL provisioning responder (standing in for the CSMS/CPS) returns the
    # SAProvisioningCertificateChain (CPS leaf + CPS sub-CAs) and signs the
    # CertificateInstallationRes with the CPS leaf key.
    @property
    def cps_leaf_der_hex(self) -> str:
        return (self.certs_dir / "client" / "cps" / "CPS_LEAF.der").read_bytes().hex()

    @property
    def cps_leaf_key_path(self) -> str:
        return str(self.certs_dir / "client" / "cps" / "CPS_LEAF.key")

    @property
    def cps_leaf_key_password(self) -> str:
        pw = self.certs_dir / "client" / "cps" / "CPS_LEAF_PASSWORD.txt"
        if pw.is_file():
            return pw.read_text().strip()
        return DEFAULT_KEY_PASSWORD

    @property
    def cps_sub_ca_der_hex(self) -> list:
        subs = []
        for name in ("CPS_SUB_CA2.der", "CPS_SUB_CA1.der"):
            p = self.certs_dir / "ca" / "cps" / name
            if p.is_file():
                subs.append(p.read_bytes().hex())
        return subs

    def certificate_installation_response(self, *, sign=True) -> dict:
        """Build the CertificateInstallationRes Body dict the SIL provisioning
        responder relays back through the SECC. Uses the CPS chain for the SA
        provisioning chain and the MO contract chain as the "installed" contract
        (the same chain the EV then presents in PaymentDetails). The encrypted
        private key and DH public key are opaque placeholders (the SECC relays the
        stream verbatim and the test EV does not decrypt them). When ``sign`` the
        response is signed with the CPS leaf key."""
        import os
        res = {
            "ResponseCode": "OK",
            "SAProvisioningCertificateChain": {
                "Certificate": self.cps_leaf_der_hex,
                "SubCertificates": self.cps_sub_ca_der_hex,
            },
            "ContractSignatureCertChain": {
                "Id": "contractcert",
                "Certificate": self.leaf_der_hex,
                "SubCertificates": self.sub_ca_der_hex,
            },
            "ContractSignatureEncryptedPrivateKey": {
                "Id": "contractkey",
                "CONTENT": os.urandom(48).hex(),
            },
            "DHpublickey": {
                "Id": "dhpublickey",
                "CONTENT": "04" + os.urandom(64).hex(),
            },
            "eMAID": {"Id": "emaid", "CONTENT": self.emaid},
        }
        if sign:
            res["Sign"] = {"key_path": self.cps_leaf_key_path,
                           "key_password": self.cps_leaf_key_password}
        return {"CertificateInstallationRes": res}

    def certificate_update_response(self, *, sign=True, retry_counter=None) -> dict:
        """Build the CertificateUpdateRes Body dict the SIL provisioning responder
        relays back through the SECC. Same shape as certificate_installation_response
        (renewed contract chain, opaque encrypted key + DH key, eMAID), plus an
        optional RetryCounter. Signed with the CPS leaf key when ``sign``."""
        import os
        res = {
            "ResponseCode": "OK",
            "SAProvisioningCertificateChain": {
                "Certificate": self.cps_leaf_der_hex,
                "SubCertificates": self.cps_sub_ca_der_hex,
            },
            "ContractSignatureCertChain": {
                "Id": "contractcert",
                "Certificate": self.leaf_der_hex,
                "SubCertificates": self.sub_ca_der_hex,
            },
            "ContractSignatureEncryptedPrivateKey": {
                "Id": "contractkey",
                "CONTENT": os.urandom(48).hex(),
            },
            "DHpublickey": {
                "Id": "dhpublickey",
                "CONTENT": "04" + os.urandom(64).hex(),
            },
            "eMAID": {"Id": "emaid", "CONTENT": self.emaid},
        }
        if retry_counter is not None:
            res["RetryCounter"] = int(retry_counter)
        if sign:
            res["Sign"] = {"key_path": self.cps_leaf_key_path,
                           "key_password": self.cps_leaf_key_password}
        return {"CertificateUpdateRes": res}

    # -- throwaway wrong key (invalid-signature negatives) ----------------
    @property
    def wrong_leaf_key_path(self) -> str:
        """Path to a freshly minted P-256 private key that does NOT match the
        contract leaf. Used to sign an AuthorizationReq with the wrong key so the
        SECC's signature verification (against the contract leaf public key from
        the in-band chain) fails -> FAILED_SignatureError. Minted once (cached);
        unencrypted, so sign_password="" at the bridge."""
        if getattr(self, "_wrong_key", None) is None:
            import subprocess
            import tempfile
            fd = tempfile.NamedTemporaryFile(
                prefix="mo_wrong_leaf_", suffix=".key", delete=False)
            fd.close()
            subprocess.run(
                ["openssl", "genpkey", "-algorithm", "EC",
                 "-pkeyopt", "ec_paramgen_curve:P-256", "-out", fd.name],
                check=True, capture_output=True)
            self._wrong_key = fd.name
        return self._wrong_key
