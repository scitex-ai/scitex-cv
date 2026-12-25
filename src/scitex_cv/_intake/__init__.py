#!/usr/bin/env python3
"""Unattended intake of scanned documents: fetch, stage, read, propose, publish.

    source folders --fetch--> raw/<source>/ --hash--> staging/ --OCR--> sidecars
                                                         |
                             proposals.jsonl <-- rules --+--> published/ --> host

A caller of :func:`scitex_cv.read_document`, not a part of it: everything that
depends on one installation (hosts, folders, filing rules) is read from the
``intake`` section of ``config.yaml``. One responsibility per module:

* ``_config``  -- the settings, checked before anything runs
* ``_files``   -- atomic writes and tolerant reads
* ``_sources`` -- list and fetch from each source folder, read-only
* ``_stage``   -- canonical names, one per content hash
* ``_bands``   -- second look at pages the render ladder could not read
* ``_worker``  -- the OCR queue under a wall-clock budget
* ``_propose`` -- where a document probably belongs, never moving it
* ``_publish`` -- one folder of text and page PDFs per document
* ``_run``     -- one run from end to end, and what is recorded about it
* ``_status``  -- counts, and whether the intake stands still
* ``_timer``   -- the systemd user timer
"""

# EOF
