"""Retrieval recall without the LLM: for each case, are the tables the reference
SQL uses among the candidates the retriever offers for the bare question?

The rewrite step's search terms are left out, so this is a lower bound on what
the full agent sees, but it costs nothing and runs in seconds.

    uv run python -m evals.retrieval erp
    uv run python -m evals.retrieval bird --bird-dir PATH
"""

import sys
from collections import defaultdict
from pathlib import Path

from datalyst.bootstrap import build_catalog, build_retriever, open_datasource
from datalyst.services import ConfigService
from evals import datasets
from evals.__main__ import _metastore
from evals.runner import table_names


def main(dataset: str, bird_dir: Path | None = None) -> None:
    if dataset == "erp":
        cases = datasets.erp_cases()
    else:
        assert bird_dir, "pass the BIRD folder"
        cases = datasets.bird_cases(bird_dir)
    with _metastore() as metastore:
        settings = ConfigService(metastore).current()
        hits: dict[str, list[bool]] = defaultdict(list)
        top10 = sizes = 0
        misses = []
        cache = {}
        for case in cases:
            if case.db not in cache:
                source = metastore.sources.get_by_name(case.db)
                datasource = open_datasource(settings, metastore, source)
                catalog = build_catalog(settings, metastore, source, datasource)
                cache[case.db] = (
                    catalog.get(),
                    build_retriever(settings, metastore, source),
                )
            schema, retriever = cache[case.db]
            found = retriever.candidates(schema, case.prompt(with_evidence=True))
            shown = {name.rsplit(".", 1)[-1] for name in found.tables}
            needed = set(table_names(case.sql))
            ok = needed <= shown
            top10 += needed <= {n.rsplit(".", 1)[-1] for n in found.tables[:10]}
            sizes += len(found.tables)
            hits[case.db].append(ok)
            if not ok:
                misses.append((case.id, sorted(needed - shown), case.question))
    total = sum(len(v) for v in hits.values())
    found_all = sum(sum(v) for v in hits.values())
    print(
        f"Recall: {found_all}/{total} = {found_all / total:.1%} "
        f"(in the top 10: {top10 / total:.1%}; "
        f"average {sizes / total:.1f} candidates)"
    )
    for db, values in sorted(hits.items()):
        print(f"  {db}: {sum(values)}/{len(values)}")
    for case_id, missing, question in misses[:40]:
        print(f"  miss {case_id}: {missing} <- {question}")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]) if len(sys.argv) > 2 else None)
