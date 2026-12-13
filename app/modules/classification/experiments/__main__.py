"""CLI entrypoint for `python -m app.modules.classification.experiments`."""

from app.modules.classification.experiments.evaluation import main

if __name__ == "__main__":
    raise SystemExit(main())
