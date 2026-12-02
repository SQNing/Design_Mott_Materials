"""Audit-only compile of the benchmark's exact CLI input, without sampling."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys


class Prepared(Exception):
    def __init__(self, plan, request):
        self.plan, self.request = plan, request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('benchmark_args', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    argv = args.benchmark_args
    if argv and argv[0] == '--':
        argv = argv[1:]
    # Match argparse's method abbreviations and reject every non-SSE value,
    # including duplicates, before importing or invoking a backend.
    guard = argparse.ArgumentParser(add_help=False)
    guard.add_argument('--method', choices=('sse',), default='sse')
    guard.parse_known_args(argv)
    sys.path.insert(0, str(args.source_root / 'scripts'))
    import quantum.sse_driver as driver
    benchmark = args.source_root / 'scripts/quantum/benchmarks/multilevel_sse_scaling.py'
    namespace = runpy.run_path(str(benchmark), run_name='audit_preflight')

    def compile_only(model, request):
        raise Prepared(driver.compile_sse(model, request), request)

    driver.solve_sse = compile_only
    sys.argv = [str(benchmark), *argv, '--output', str(args.output) + '.unused-solver-output']
    record = {'scope': 'Compile only; the solver callback stops before sampling or checkpoint I/O.',
        'benchmark_args': argv, 'source_root': str(args.source_root),
        'benchmark_sha256': hashlib.sha256(benchmark.read_bytes()).hexdigest()}
    try:
        namespace['main']()
        raise RuntimeError('benchmark unexpectedly bypassed the compile-only callback')
    except Prepared as prepared:
        plan = prepared.plan
        record.update(status='prepared', request=prepared.request, plan={k: plan[k] for k in
            ('site_count', 'local_dimension', 'supercell_shape', 'algorithm', 'string_length',
             'estimated_workspace_bytes', 'scattering_cache_budget_bytes', 'sampling', 'runtime')})
        record['kernel_count'] = len(plan['kernels'])
    except ValueError as error:
        record.update(status='rejected', error=str(error))
    args.output.write_text(json.dumps(record, indent=2, allow_nan=False) + '\n')
    print(json.dumps(record, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
