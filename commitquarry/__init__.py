"""CommitQuarry — a zero-dependency CLI for mining a Git repository's history."""

__version__ = "1.0.0"

from .gitlog import Commit, FileChange, GitError, HistoryFilters, load_history
from .metrics import build_report, file_stats, couplings, suggest_reviewers

__all__ = [
    "__version__", "Commit", "FileChange", "GitError", "HistoryFilters",
    "load_history", "build_report", "file_stats", "couplings", "suggest_reviewers",
]
