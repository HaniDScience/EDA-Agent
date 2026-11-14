"""Version of the saved-analysis format.

Bump ANALYSIS_VERSION whenever the pipeline output (the dashboard bundle) changes shape or meaning. A saved project
written by an older version is not trusted: its dataset is kept, but the analysis is recomputed from it on open.
"""
ANALYSIS_VERSION = 1
