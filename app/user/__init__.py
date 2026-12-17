"""Everything the normal user's app talks to.

The developer console lives in app/api/developer/. Nothing here imports it, and it imports nothing
here - tests/test_import_boundaries.py fails if either line is crossed.
"""
