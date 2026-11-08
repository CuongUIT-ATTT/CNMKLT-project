"""Deterministic, P4Info-driven G1b controller components.

Live P4Runtime access is deliberately isolated behind ``P4RuntimeTransport``.
Importing this package never opens a network connection or mutates a switch.
"""
