"""Git host adapter implementations.

Each impl handles its provider's URL conventions, web links, search
backend, and PR/MR creation. Concrete classes are imported lazily by
the factory to avoid pulling provider CLIs (``gh`` / ``glab`` / ``bb``)
into the import path when they're unused.
"""
