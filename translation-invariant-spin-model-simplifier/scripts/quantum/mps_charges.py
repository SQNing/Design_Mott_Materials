"""Explicit integer charges, complete local conservation and canonical Bell data.

No Hilbert-space basis is enumerated. Exact forbidden-transition cancellation
is checked on one-/two-site supports before any QN projection is used.
"""
import itertools
import math
from numbers import Integral, Real
import numpy as np
from common.accurate_sums import complex_fsum
from quantum.finite_groups import check_memory
from quantum.retained_operators import integer, positive


def _signed(value):
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError('charge labels and totals must be integers')
    if not isinstance(value, Integral) and (not math.isfinite(value) or int(value) != value):
        raise ValueError('charge labels and totals must be integers; rescale fractional charges explicitly')
    return int(value)


def _json_integer(value):
    return value if abs(value) <= 2**63-1 else str(value)


def _local_totals(sites, values):
    return [tuple(sum(values[site][digit][a] for site, digit in zip(sites, digits))
                  for a in range(len(values[0][0])))
            for digits in itertools.product(*(range(len(values[i])) for i in sites))]


def neutral_matrix(sites, matrix, charge):
    """Expectation-only neutral part; products must already have been formed."""
    labels = _local_totals(sites, charge['site_charges'])
    output = np.array(matrix, complex, copy=True)
    if output.shape != (len(labels), len(labels)):
        raise ValueError('observable charge factors disagree with its matrix')
    for row, a in enumerate(labels):
        for col, b in enumerate(labels):
            if a != b:
                output[row, col] = 0.
    return output


def _certify(terms, dimensions, values, memory_mb, resident):
    """A forbidden one-site transition is a sum of neighbour-state functions.

    Such a sum vanishes identically iff each neighbour function is constant and
    all constants plus onsite contributions sum to zero. Two-site transitions
    must cancel on that exact support. No norm tolerance or partial trace is
    involved, so unrelated strong entries cannot hide a weak broken charge.
    """
    onsite = {}; neighbours = {}; pairs = {}; projected = []
    removed = 0; estimate = resident
    for sites, raw in terms:
        sites = tuple(integer(site, 'Hamiltonian site') for site in sites)
        if len(sites) not in (1, 2) or len(set(sites)) != len(sites) or any(i >= len(dimensions) for i in sites):
            raise ValueError('charge certification needs onsite/pair terms on distinct valid sites')
        dims = [dimensions[i] for i in sites]; size = math.prod(dims)
        estimate += 1024*size*size + 4096
        check_memory(estimate, memory_mb, 'complete charge-certificate workspace')
        if np.shape(raw) != (size, size):
            raise ValueError('Hamiltonian matrix shape disagrees with its charge factors')
        matrix = np.array(raw, complex, copy=True)
        if not np.all(np.isfinite(matrix)):
            raise ValueError('charge certification needs finite matrices')
        labels = _local_totals(sites, values)
        digits = list(itertools.product(*(range(d) for d in dims)))
        for row, col in zip(*np.nonzero(matrix)):
            if labels[row] == labels[col]:
                continue
            value = complex(matrix[row, col]); matrix[row, col] = 0.; removed += 1
            changed = [i for i in range(len(sites)) if digits[row][i] != digits[col][i]]
            if len(changed) == 2:
                ordered = sorted(zip(sites, digits[row], digits[col]))
                key = tuple(ordered)
                pairs.setdefault(key, []).append(value)
            else:
                k = changed[0]; key = (sites[k], digits[row][k], digits[col][k])
                if len(sites) == 1:
                    onsite.setdefault(key, []).append(value)
                else:
                    j = 1-k; neighbour_key = key + (sites[j],)
                    functions = neighbours.setdefault(neighbour_key, [[] for _ in range(dims[j])])
                    functions[digits[row][j]].append(value)
        projected.append((sites, matrix))
    for coefficients in pairs.values():
        if complex_fsum(coefficients) != 0:
            raise ValueError('complete Hamiltonian does not conserve the supplied charges (two-site transition)')
    for key, functions in neighbours.items():
        baseline = functions[0]
        for coefficients in functions[1:]:
            if complex_fsum(itertools.chain(coefficients, (-v for v in baseline))) != 0:
                raise ValueError('complete Hamiltonian does not conserve the supplied charges (neighbour-dependent transition)')
        onsite.setdefault(key[:3], []).extend(baseline)
    for coefficients in onsite.values():
        if complex_fsum(coefficients) != 0:
            raise ValueError('complete Hamiltonian does not conserve the supplied charges (onsite transition)')
    return projected, {'status': 'conserved', 'scope': 'complete finite onsite/pair Hamiltonian',
        'method': 'exact forbidden-transition sums and neighbour functions',
        'removed_term_entries': removed,
        'projection_scope': 'removed terms sum to the zero operator on the full tensor space'}, estimate


def _suffix_counts(values, target, memory_mb, resident, dimensions):
    n = len(values); k = len(target); zero = (0,)*k
    lower = [zero]; upper = [zero]
    for labels in values:
        lower.append(tuple(lower[-1][a]+min(q[a] for q in labels) for a in range(k)))
        upper.append(tuple(upper[-1][a]+max(q[a] for q in labels) for a in range(k)))
    # Python integers hold exact counts; include their maximum possible size.
    entry_bytes = 320 + 64*k + math.ceil(sum(math.log2(d) for d in dimensions)/8)
    tables = [None]*(n+1); tables[n] = {zero: 1}; entries = 1
    for i in range(n-1, -1, -1):
        current = {}
        for remaining, count in tables[i+1].items():
            for label in values[i]:
                q = tuple(remaining[a]+label[a] for a in range(k))
                if all(lower[i][a] <= target[a]-q[a] <= upper[i][a] for a in range(k)):
                    if q not in current:
                        entries += 1
                        check_memory(resident+entries*entry_bytes, memory_mb, 'canonical charge counting workspace')
                    current[q] = current.get(q, 0)+count
        tables[i] = current
    dimension = tables[0].get(target, 0)
    if not dimension:
        raise ValueError('selected charge sector is empty')
    return tables, dimension, resident+entries*entry_bytes


def _canonical_data(values, target, tables, memory_mb, resident):
    k = len(target); bonds = [[(0,)*k]]; tensors = []
    estimate = resident
    for i, labels in enumerate(values):
        reachable = set()
        for prefix in bonds[-1]:
            for label in labels:
                new = tuple(prefix[a]+label[a] for a in range(k))
                remaining = tuple(target[a]-new[a] for a in range(k))
                if remaining in tables[i+1]:
                    if new not in reachable:
                        estimate += 512+64*k
                        check_memory(estimate, memory_mb, 'canonical Bell bond workspace')
                    reachable.add(new)
        following = sorted(reachable); lookup = {q: j for j, q in enumerate(following)}
        entries = []
        for left, prefix in enumerate(bonds[-1]):
            denominator = tables[i][tuple(target[a]-prefix[a] for a in range(k))]
            for digit, label in enumerate(labels):
                new = tuple(prefix[a]+label[a] for a in range(k))
                remaining = tuple(target[a]-new[a] for a in range(k))
                numerator = tables[i+1].get(remaining, 0)
                if numerator:
                    estimate += 1024
                    check_memory(estimate, memory_mb, 'canonical Bell tensor workspace')
                    entries.append({'left': left, 'right': lookup[new], 'digit': digit,
                                    'amplitude': math.sqrt(numerator/denominator)})
        tensors.append(entries); bonds.append(following)
    return {'bond_charges': [[list(q) for q in bond] for bond in bonds], 'tensors': tensors,
            'maximum_bond_dimension': max(map(len, bonds)),
            'definition': 'uniform normalized sum of |physical,identical ancilla> in the requested sector'}, estimate


def prepare_mps_charges(dimensions, terms, records, *, fixed, canonical=False,
                        memory_mb=512., basis_count=None, order=None, seed=0, integer_limit=2**63-1):
    """Return (JSON charge specification, equivalent input-order Hamiltonian).

    Site charges, initial digits and canonical Bell tensors use MPS ``order``;
    the returned Hamiltonian terms retain the original input site indices.
    """
    memory_mb = positive(memory_mb, 'max_memory_mb')
    if not isinstance(dimensions, (list, tuple)) or not dimensions:
        raise ValueError('local dimensions must be a nonempty list')
    dimensions = [integer(d, 'local dimension', 1) for d in dimensions]
    n = len(dimensions)
    if not isinstance(records, list) or not records:
        raise ValueError('MPS charges must be a nonempty list of explicit definitions')
    if len(records) > 4:
        raise ValueError('installed ITensor QN storage supports at most four simultaneous named charges')
    estimate = 4096*n + 256*sum(dimensions)*len(records)
    check_memory(estimate, memory_mb, 'MPS charge metadata workspace')
    order = list(range(n)) if order is None else list(order)
    if (len(order) != n or any(isinstance(i, bool) or not isinstance(i, Integral) for i in order)
            or sorted(order) != list(range(n))):
        raise ValueError('MPS charge order must bijectively map all sites')
    if canonical and not fixed:
        raise ValueError('canonical purification requires explicit charge totals')
    names = []; all_values = []; totals = []; original_totals = []; normalizations = []
    for record in records:
        if not isinstance(record, dict) or set(record)-{'name','local_values','values_by_site','values_by_basis','total'}:
            raise ValueError('MPS charge definition requires explicit name, local integer values and optional total')
        name = record.get('name')
        if not isinstance(name, str) or not name or name in names:
            raise ValueError('MPS charge names must be nonempty and unique')
        names.append(name)
        keys = set(record) & {'local_values','values_by_site','values_by_basis'}
        if len(keys) != 1:
            raise ValueError('supply exactly one local charge value layout')
        if fixed != ('total' in record):
            raise ValueError('fixed charge sectors require totals; full Gibbs conserved_charges must omit totals')
        key = next(iter(keys)); raw = record[key]
        if key == 'local_values':
            rows = [raw]*n
        elif key == 'values_by_basis':
            if not isinstance(raw,(list,tuple)) or not basis_count or n % basis_count or len(raw) != basis_count:
                raise ValueError('values_by_basis requires the explicit periodic basis-site count')
            rows = [raw[i % basis_count] for i in range(n)]
        else:
            rows = raw
        if not isinstance(rows, (list, tuple)) or len(rows) != n:
            raise ValueError('charge values must cover every site')
        values = []
        for row, d in zip(rows, dimensions):
            if not isinstance(row, (list, tuple, np.ndarray)) or len(row) != d:
                raise ValueError('charge values must label every local state')
            values.append([_signed(value) for value in row])
        origins = [row[0] for row in values]
        divisor = math.gcd(*(abs(value-origin) for row, origin in zip(values, origins) for value in row)) or 1
        normalized = [[(value-origin)//divisor for value in row] for row, origin in zip(values, origins)]
        extent = sum(max(row)-min(row) for row in normalized)
        if integer_limit is not None and max(extent, abs(sum(min(row) for row in normalized)),
                                            abs(sum(max(row) for row in normalized))) > integer_limit:
            raise ValueError('normalized MPS charges exceed the installed backend integer range')
        all_values.append(normalized)
        normalizations.append({'name': name, 'site_origins': [_json_integer(v) for v in origins],
                               'divisor': _json_integer(divisor)})
        if fixed:
            original = _signed(record['total']); shifted = original-sum(origins)
            if shifted % divisor:
                raise ValueError('selected charge sector is empty')
            original_totals.append(_json_integer(original)); totals.append(shifted//divisor)
    input_values = [[list(q) for q in zip(*(charge[i] for charge in all_values))] for i in range(n)]
    projected, certificate, estimate = _certify(terms, dimensions, input_values, memory_mb, estimate)
    ordered = [input_values[i] for i in order]
    spec = {'names': names, 'backend_names': ['q'+str(i+1) for i in range(len(names))],
        'site_charges': ordered, 'totals': totals if fixed else None,
        'original_totals': original_totals if fixed else None, 'normalization': normalizations,
        'ensemble': 'fixed_charge' if fixed else 'full_gibbs', 'certificate': certificate,
        'sector_dimension': None, 'log_sector_dimension': None, 'initial_digits': None,
        'canonical_bell': None}
    if fixed:
        target = tuple(totals)
        tables, dimension, estimate = _suffix_counts(ordered, target, memory_mb, estimate, dimensions)
        spec['sector_dimension'] = str(dimension); spec['log_sector_dimension'] = math.log(dimension)
        remaining = target; digits = []; rng = np.random.default_rng(integer(seed, 'seed'))
        for i, labels in enumerate(ordered):
            possible = [digit for digit, label in enumerate(labels)
                        if tuple(remaining[a]-label[a] for a in range(len(names))) in tables[i+1]]
            # Keep prefix charges close to their extensive target. Random
            # feasible digits can seed macroscopic charge domains whose motion
            # takes many two-site sweeps, even for a simple gapped Hamiltonian.
            # This is an initialization choice, not a physical restriction.
            costs={digit:sum((n*(target[a]-remaining[a]+labels[digit][a])-(i+1)*target[a])**2
                            for a in range(len(names))) for digit in possible}
            best=min(costs.values());possible=[digit for digit in possible if costs[digit]==best]
            digit = possible[int(rng.integers(len(possible)))]; digits.append(digit)
            remaining = tuple(remaining[a]-labels[digit][a] for a in range(len(names)))
        spec['initial_digits'] = digits
        spec['initialization'] = ('exact canonical Bell state' if canonical else
            'feasible product with balanced prefix charges, then backend charge-preserving randomization')
        if canonical:
            spec['canonical_bell'], estimate = _canonical_data(ordered, target, tables, memory_mb, estimate)
    spec['estimated_workspace_bytes'] = int(estimate)
    return spec, projected
