"""What each tool accepts, and when it refuses.

Kept apart from the tool on purpose: a rule and the thing it guards in one file cannot be changed
independently, and editing one has twice broken the other today. A rule file decides the arguments; the
tool file decides what to do with them.
"""
