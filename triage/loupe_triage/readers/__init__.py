"""Source readers: one per kind of collection. READERS.md describes the interface."""
from .base import Reader, _extra, reader_for, register

__all__ = ["Reader", "reader_for", "register"]
