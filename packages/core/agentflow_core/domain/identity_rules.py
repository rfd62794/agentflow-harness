"""Whether a message comes from who it says it does; the caller supplies the cryptography."""

from __future__ import annotations

from collections.abc import Callable, Collection


def canonical(msg: dict) -> bytes:
    to = f"agent:{msg['forwarded_from']}" if msg.get("forwarded_from") else msg.get("to", "")
    fields = [msg.get("at", ""), msg.get("from", ""), to, msg.get("text", "")]
    kind = str(msg.get("kind") or "").strip().lower()
    if kind and kind != "fyi":
        fields.append(kind)
    return "\n".join(str(v) for v in fields).encode("utf-8")


def speaks_for(install: str, agent: str, declared: Callable[[str], Collection[str]]) -> bool:
    if not install or not agent:
        return False
    return agent in declared(install)


def verdict(msg: dict, known: dict[str, list[bytes]],
            verify_fn: Callable[[bytes, str, bytes], bool],
            speaks_for_fn: Callable[[str, str], bool]) -> bool | str:
    sig, signer = msg.get("sig"), msg.get("sigkey")
    if not sig or not signer or signer not in known:
        return "unsigned"
    if not any(verify_fn(canonical(msg), sig, key) for key in known[signer]):
        return False
    return speaks_for_fn(signer, str(msg.get("from", "")))


def known_peer(agent: str, known: dict[str, list[bytes]],
               speaks_for_fn: Callable[[str, str], bool]) -> bool:
    return any(speaks_for_fn(install, agent) for install in known)
