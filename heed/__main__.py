"""Command-line entry point, installed as ``heed-feedback``.

``heed-feedback review ...`` publishes media review pages and reads their comment
threads back (see :mod:`heed.review`); ``heed-feedback scores DIR`` prints feedback as
score lines (see :mod:`heed.scores`); ``heed-feedback`` alone reports the version and
where the plan lives.
"""

import sys

from heed import __version__


def main(argv=None):
    """Dispatch ``heed <command>``; with no command, print heed's status."""
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "review":
        from heed.review import main as review_main

        return review_main(argv[1:])
    if argv and argv[0] == "scores":
        from heed.scores import main as scores_main

        return scores_main(argv[1:])
    print(f"heed {__version__} — embeddable end-user feedback")
    print("Commands, after heed-feedback:")
    print("  review {publish,comments,ls,delete-comment,page-shell,serve}")
    print("  scores REPORT_DIR  (feedback as score lines, JSON lines)")
    print("Plan & docs: https://github.com/i2mint/heed  |  see misc/docs/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
