"""Vista's core: the record, the addresses, and the folds over them.

Imported as ``vista.core.*``. The order here is the order of the design -- an
address names a thing, the record states facts about addresses, the projections
fold the record, and the resolver answers one address from the projections.
Nothing lower may import anything higher.
"""
