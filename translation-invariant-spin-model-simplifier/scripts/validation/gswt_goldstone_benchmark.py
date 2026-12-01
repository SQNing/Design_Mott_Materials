#!/usr/bin/env python3
"""Audit generic GSWT against square/cubic Heisenberg spin-wave formulas.

This is validation infrastructure. Only the model and numerical request enter
the public solver; the analytic oracle is evaluated independently afterward.
"""
import argparse
import hashlib
import importlib.metadata
import json
import platform
import sys
import time
from pathlib import Path

import numpy as np

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from quantum.tests.helpers import spin_bond_model
from three_dimensional.workflow import run_three_dimensional_workflow


def model_for_dimension(dimension):
    return spin_bond_model(np.eye(3), [[0, 0, 0]], [
        (0, 0, delta, np.eye(3)) for delta in np.eye(3, dtype=int)[:dimension]])


def omega(q, dimension, spin=.5):
    gamma = np.mean(np.cos(2 * np.pi * np.asarray(q)[..., :dimension]), axis=-1)
    return 2 * dimension * spin * np.sqrt(np.maximum(0., 1 - gamma**2))


def reference_offset(dimension, mesh):
    # Independent primitive BZ; each magnetic-BZ point accounts for 2**D folds.
    primitive_shape = [2 * mesh] * dimension + [1] * (3 - dimension)
    q = (np.array(list(np.ndindex(*primitive_shape))) + .5) / primitive_shape
    return float(.5 * np.mean(omega(q, dimension) - dimension))


def run_case(dimension):
    model = model_for_dimension(dimension)
    shape = [2] * dimension + [1] * (3 - dimension)
    q = np.array([[0., 0., 0.], [.03, .07, .11], [.13, .21, .08],
                  [.25, 0., 0.], [.5, .5, .5]])
    q[:, dimension:] = 0.
    folds = np.array(list(np.ndindex(*shape))) / shape
    expected = np.sort(omega(q[:, None, :] + folds, dimension), axis=1)
    base = {'task': 'spin_wave_spectrum', 'spin': .5, 'supercell_shape': shape,
            'reduced_momenta': q.tolist()}
    rotations = []
    for axis in ([0., 0., 1.], [1., 0., 0.], [.23, .67, .71]):
        direction = np.asarray(axis) / np.linalg.norm(axis)
        request = {**base, 'reference_spins': [
            (.5 * (-1)**sum(cell) * direction).tolist() for cell in np.ndindex(*shape)]}
        result = run_three_dimensional_workflow(model, request)
        assert result['status'] == 'ok', result
        actual = np.sort([row['bands'] for row in result['calculation']['dispersion']], axis=1)
        rotations.append({'request': request, 'result': result,
                          'maximum_frequency_error': float(np.max(abs(actual - expected)))})
    request = rotations[-1]['request']
    quadrature = []
    for mesh in (4, 8, 16):
        settings = {**request, 'zero_point_mesh': [mesh] * dimension + [1] * (3 - dimension)}
        result = run_three_dimensional_workflow(model, settings)
        assert result['status'] == 'ok', result
        actual = result['calculation']['zero_point']['energy_per_primitive_cell']
        reference = reference_offset(dimension, mesh)
        quadrature.append({'mesh_per_active_axis': mesh, 'request': settings, 'result': result,
                           'independent_primitive_bz_reference': reference, 'error': abs(actual - reference)})
    weights_request = {**request, 'reduced_momenta': q[1:-1].tolist(), 'spectral_weights': True}
    weighted = run_three_dimensional_workflow(model, weights_request)
    assert weighted['status'] == 'ok', weighted
    weights = weighted['calculation']['observables']['dynamic']['spectral_weights']
    assert weights['status'] == 'ok', weights
    weight_errors = []
    weighted_energy_errors = []
    for point in weights['q_points']:
        gamma = float(np.mean(np.cos(2 * np.pi * np.array(point['q'])[:dimension])))
        reference = .5 * (1 - gamma) / np.sqrt(1 - gamma**2)
        total = sum(band['weight'] for band in point['bands'])
        first_moment = sum(band['omega'] * band['weight'] for band in point['bands'])
        weight_errors.append(abs(total - reference))
        weighted_energy_errors.append(abs(first_moment - reference * omega(point['q'], dimension)))
    wrong = run_three_dimensional_workflow(model, {**request, 'reference_spins': [[0., 0., .5]] * int(np.prod(shape))})
    assert wrong['status'] == 'inconclusive', wrong
    singular = run_three_dimensional_workflow(model, {**request, 'reduced_momenta': [[0., 0., 0.]], 'spectral_weights': True})
    assert singular['status'] == 'inconclusive', singular
    assert singular['calculation']['observables']['dynamic']['spectral_weights']['status'] == 'unsupported', singular
    result = {'name': 'square' if dimension == 2 else 'simple cubic', 'dimension': dimension,
              'hamiltonian': 'H=J sum_<ij> Si.Sj; J=1, S=1/2; each nearest-neighbor bond once',
              'model': model, 'analytic_folded_bands': expected.tolist(), 'rotations': rotations,
              'zero_point_quadrature': quadrature, 'weights_request': weights_request,
              'weighted_result': weighted, 'unstable_reference_result': wrong,
              'singular_weight_result': singular,
              'errors': {'maximum_frequency': max(row['maximum_frequency_error'] for row in rotations),
                         'maximum_zero_point_same_mesh': max(row['error'] for row in quadrature),
                         'maximum_transverse_weight': max(weight_errors),
                         'maximum_weighted_first_moment': max(weighted_energy_errors)}}
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    start = time.perf_counter()
    results = []
    for dimension in (2, 3):
        result = run_case(dimension)
        results.append(result)
        print(json.dumps({'model': result['name'], 'errors': result['errors'],
                          'zero_point_energy': [r['result']['calculation']['zero_point']['energy_per_primitive_cell']
                                                for r in result['zero_point_quadrature']]}), flush=True)
    report = {'host': platform.node(), 'python': sys.version, 'results': results,
              'seconds': time.perf_counter() - start,
              'reference_scope': 'Harmonic spin-wave formulas, not exact interacting many-body energies; same-mesh quadrature comparison and explicit mesh scan.',
              'references': [
                  {'url': 'https://journals.aps.org/pr/abstract/10.1103/PhysRev.86.694',
                   'role': 'Anderson 1952 antiferromagnetic spin-wave ground-state framework'},
                  {'url': 'https://doi.org/10.1016/0378-4371(78)90160-7',
                   'role': 'Colpa 1978 quadratic boson diagonalization'},
                  {'url': 'https://doi.org/10.1016/0378-4371(86)90057-9',
                   'role': 'Colpa 1986 quadratic bosons with zero modes'}],
              'packages': {name: importlib.metadata.version(name) for name in ('numpy', 'scipy')},
              'source_sha256': {str(p.relative_to(SCRIPTS)): hashlib.sha256(p.read_bytes()).hexdigest()
                               for folder in ('common', 'quantum', 'research', 'three_dimensional', 'lswt')
                               for p in sorted((SCRIPTS / folder).iterdir()) if p.suffix in ('.py', '.jl')}}
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    assert all(max(result['errors'].values()) < 1e-10 for result in results)
