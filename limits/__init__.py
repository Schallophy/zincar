"""The frozen Python-side entry point for the capacity constants -- reads seed/limits.zcr.

This layer is the new bottom of the stack (see ARCHITECTURE.md §2 M1, "the limits waist"):
everyone may depend on it, and it depends on no one.
"""
