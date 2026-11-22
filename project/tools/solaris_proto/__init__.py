"""Python mirror of the Solaris Protocol v1 frame codec."""

from .frame import ProtocolError, decode, encode

__all__ = ["ProtocolError", "decode", "encode"]
