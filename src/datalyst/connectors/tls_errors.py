UNTRUSTED = "certificate verify failed"


def explain_tls_problem(text: str) -> str | None:
    """A plain explanation of a driver's TLS error, or None if it isn't one."""
    lowered = text.lower()
    if UNTRUSTED in lowered:
        return _explain_untrusted(text[lowered.index(UNTRUSTED) :])
    if "does not match host name" in lowered or "doesn't match" in lowered:
        return (
            f"The server's TLS certificate is not for this host name: {text}. "
            "Connect using the host name in the certificate, or use verify-ca."
        )
    if (
        "server does not support ssl" in lowered
        or "ssl is required but the server doesn't support it" in lowered
    ):
        return (
            "The server does not offer TLS, but this connection requires it. Turn "
            "TLS on at the server, or choose the prefer or disable mode."
        )
    if 'weak sslmode "verify-ca"' in lowered:
        return (
            "The verify-ca mode needs the CA certificate that signed the server's: "
            "upload it, or use verify-full, which also trusts the system's CAs."
        )
    if "root certificate file" in lowered and "does not exist" in lowered:
        return (
            "No CA certificate to check the server with: upload one, or choose the "
            "require mode."
        )
    return None


def _explain_untrusted(problem: str) -> str:
    """``problem`` is such as "certificate verify failed: self-signed certificate"."""
    detail = problem.split(":", 1)[-1].strip(" )'\"") or "not trusted"
    if "mismatch" in detail or "hostname" in detail.replace(" ", ""):
        return (
            f"The server's TLS certificate is not for this host name ({detail}). "
            "Connect using the host name the certificate was issued for, or "
            "use the verify-ca mode, which checks the certificate but not the name."
        )
    return (
        f"The server's TLS certificate is not trusted ({detail}). Upload the CA "
        "certificate that signed it (your cloud provider publishes one, for "
        "example the Amazon RDS CA bundle)."
    )
