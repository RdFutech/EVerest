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

    # -- V2G root (TLS server verification) -------------------------------
    @property
    def v2g_root_pem(self) -> str:
        return str(self.certs_dir / "ca" / "v2g" / "V2G_ROOT_CA.pem")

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
