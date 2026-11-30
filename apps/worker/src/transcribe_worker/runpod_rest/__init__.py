"""What every Runpod REST v2 reader of the worker shares: paths, list rules and lenient response models.

Used by the external reaper (`reaper`) and the owner's cancel (`pipeline/competitors.py`), so
neither imports the other. The calls themselves go through the entry's `ApiSession`.
"""
