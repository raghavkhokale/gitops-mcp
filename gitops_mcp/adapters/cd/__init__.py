"""CD-system adapter implementations (read-only, by design).

Cluster mutations are forbidden permanently — the only sanctioned
write path is via the git-host adapter (commit a change to the config
repo and let the CD system reconcile). These impls therefore expose
``get_application``, ``get_sync_status``, and ``list_resources`` only.
"""
