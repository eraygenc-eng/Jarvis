"""Compatibility for applications using the original Jarvis agent directly.

The multi-workflow CLI starts in main.py and uses core.router instead.
"""
from core.flight.agent import JarvisAgent

__all__ = ["JarvisAgent"]
