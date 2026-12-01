#!/usr/bin/env python3
"""netket VMC worker for spinforge-opsum/v1 payloads (stage E).

Executed by the dedicated netket interpreter (``.venv-netket``), never by the
project python: JAX/netket live only in that venv. Reads the OpSum JSON,
builds the spin Hamiltonian exactly (no lattice shortcuts), optimizes a
Jastrow or RBM ansatz with stochastic reconfiguration, and prints one JSON
result document to stdout. Progress goes to stderr.

Usage: python run_vmc_netket.py payload.json
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _spin_matrices(spin):
    d = int(round(2 * spin + 1))
    m = np.arange(d) - spin
    sz = np.diag(m)
    sp = np.zeros((d, d))
    for i in range(d - 1):
        mi = m[i]
        sp[i + 1, i] = np.sqrt(spin * (spin + 1) - mi * (mi + 1))
    sm = sp.T
    # NetKet's explicitly selected modern Spin ordering is descending m.
    # Reverse both tensor axes of our ladder construction to match it.
    return {name:matrix[::-1,::-1] for name,matrix in
            {"Sx": (sp + sm) / 2.0, "Sy": (sp - sm) / 2.0j, "Sz": sz}.items()}


def build_hamiltonian(nk, spec):
    if spec["format"] == "spinforge-local-operators/v1":
        # State labels are retained-basis indices, not magnetic quantum numbers.
        hilbert = nk.hilbert.HomogeneousHilbert(
            nk.utils.StaticRange(0, 1, spec["local_dim"]), N=spec["site_count"])
        matrices = {key: np.asarray(value["real"]) + 1j * np.asarray(value["imag"])
                    for key, value in spec["operator_matrices"].items()}
        ha = nk.operator.LocalOperator(hilbert, dtype=complex, mel_cutoff=0.0)
        for term in spec["terms"]:
            ha += nk.operator.LocalOperator(hilbert, matrices[term["operator_ref"]],
                                            term["sites"], dtype=complex, mel_cutoff=0.0)
        return hilbert, ha, complex
    hilbert = nk.hilbert.Spin(s=spec["spin"] - 0.0, N=spec["site_count"],
                              total_sz=spec.get("sz_total"),inverted_ordering=False)
    mats = _spin_matrices(spec["spin"])
    # Unique edges with one bond-operator per edge (per-color GraphOperator).
    edges = []
    bond_ops = []
    seen = set()
    for bond in spec["bonds"]:
        i, j = bond["source"], bond["target"]
        if (i, j) in seen:
            raise ValueError("duplicate bond in opsum spec")
        seen.add((i, j))
        op = None
        for op_a, op_b, coefficient in bond["terms"]:
            term = coefficient * np.kron(mats[op_a], mats[op_b])
            op = term if op is None else op + term
        edges.append([i, j])
        bond_ops.append(np.asarray(op, dtype=complex))
    # Sy.Sy-like terms are real in the Sz basis; drop the imaginary dtype when
    # nothing actually uses it so real ansatze (Jastrow/RBM float) apply.
    is_real = all(np.count_nonzero(op.imag) == 0 for op in bond_ops)
    dtype = float if is_real else complex
    if is_real:
        bond_ops = [op.real for op in bond_ops]
    # LocalOperator sum: GraphOperator coloring silently mis-assigns bond
    # operators when edges share the default color 0 (verified against dense
    # references), so we never use it for the Hamiltonian.
    ha = nk.operator.LocalOperator(hilbert, dtype=dtype, mel_cutoff=0.0)
    for (i, j), op in zip(edges, bond_ops):
        ha += nk.operator.LocalOperator(hilbert, op, [i, j], mel_cutoff=0.0)
    return hilbert, ha, dtype


def retained_density_matrices(nk, vstate, hilbert, n, d):
    """Measure Hermitian matrix units; rho[a,b] = <|b><a|> in input basis."""
    matrices = []
    for site in range(n):
        rho = np.zeros((d, d), dtype=complex)
        for a in range(d):
            for b in range(a, d):
                unit = np.zeros((d, d), dtype=complex)
                unit[b, a] = 1
                real = (unit + unit.conj().T) / 2
                imag = (unit - unit.conj().T) / (2j)
                value = complex(np.real(vstate.expect(nk.operator.LocalOperator(
                    hilbert, real, [site], dtype=complex, mel_cutoff=0.0)).mean))
                if a != b:
                    value += 1j * float(np.real(vstate.expect(nk.operator.LocalOperator(
                        hilbert, imag, [site], dtype=complex, mel_cutoff=0.0)).mean))
                rho[a, b], rho[b, a] = value, value.conjugate()
        matrices.append({"site": site, "matrix": {"real": rho.real.tolist(), "imag": rho.imag.tolist()}})
    return {"basis": "input retained basis", "local_density_matrices": matrices,
            "interpretation": "Exact ansatz expectation for full_sum; local estimators otherwise."}


def sampling_diagnostics(method, samples, chains, r_hat=None, tau_corr=None):
    """Sampling checks are separate from the variational energy variance."""
    if method == "full_sum":
        return {"verified": True, "effective_samples": None,
                "criteria": {}, "scope": "Exact sum over the ansatz, without sampling."}
    independent = method == "exact"
    finite_tau = tau_corr is not None and np.isfinite(tau_corr)
    effective = (float(samples) if independent else
                 samples / (1 + 2 * max(0., tau_corr)) if finite_tau else 0.)
    criteria = {
        "effective_samples": effective >= 128,
        "chain_agreement": bool(independent or (chains >= 2 and r_hat is not None
                                                 and np.isfinite(r_hat) and r_hat <= 1.1)),
        "chain_length": bool(independent or samples / max(chains, 1) >= 16),
    }
    return {"verified": all(criteria.values()), "effective_samples": effective,
            "criteria": criteria, "minimum_effective_samples": 128, "maximum_r_hat": 1.1,
            "tau_convention": "NetKet tau_corr excludes the independent-sample 1/2 contribution",
            "scope": "Energy-chain diagnostics; not a proof of ergodicity for all observables."}


def physical_measurements(nk, state, hilbert, plan, method):
    from common.physical_observables import query_matrix
    values, errors, checks = [], [], []
    full_state = (np.asarray(state.to_array()).reshape((plan["local_dimension"],) * plan["site_count"])
                  if isinstance(state, nk.vqs.FullSumState) else None)
    for query in plan["queries"]:
        matrix = query_matrix(query)
        if full_state is not None:
            local = np.moveaxis(full_state, query["sites"], range(len(query["sites"]))).reshape(len(matrix), -1)
            value = np.vdot(local, matrix @ local)
            values.append({"real": float(value.real), "imag": float(value.imag)})
            errors.append(0.)
            checks.append({"verified": True, "scope": "exact ansatz expectation"})
            continue
        real = (matrix + matrix.conj().T) / 2
        imag = (matrix - matrix.conj().T) / (2j)
        value, error, parts = 0j, 0., []
        for name, factor, operator in (("real", 1., real), ("imag", 1j, imag)):
            if np.array_equal(operator, operator[0, 0] * np.eye(len(operator))):
                value += factor * operator[0, 0]
                parts.append({"component": name, "verified": True, "scope": "scalar identity operator"})
                continue
            stats = state.expect(nk.operator.LocalOperator(hilbert, operator, query["sites"],
                                                           dtype=complex, mel_cutoff=0.0))
            value += factor * float(np.real(stats.mean))
            stderr = float(np.real(stats.error_of_mean))
            error += stderr ** 2
            r_hat, tau = float(np.real(stats.R_hat)), float(np.real(stats.tau_corr))
            diagnostic = sampling_diagnostics(method, int(state.n_samples), int(state.sampler.n_chains), r_hat, tau)
            diagnostic["verified"] = bool(diagnostic["verified"] and np.isfinite(stderr))
            parts.append({**diagnostic, "component": name,
                          "r_hat": r_hat if np.isfinite(r_hat) else None,
                          "tau_corr": tau if np.isfinite(tau) else None})
        values.append({"real": value.real, "imag": value.imag})
        errors.append(float(np.sqrt(error)))
        checks.append({"verified": all(part["verified"] for part in parts), "estimators": parts})
    return values, errors, checks


def main():
    with open(sys.argv[1], encoding="utf-8") as handle:
        spec = json.load(handle)
    params = spec["parameters"]
    import netket as nk

    hilbert, ha, dtype = build_hamiltonian(nk, spec)
    n = spec["site_count"]

    # Complex parameters are mandatory: antiferromagnetic sign structure
    # (Marshall) is learnable with complex weights, while a positive ansatz
    # falls into zero-variance excited-state traps (verified on the N=8
    # chain: real Jastrow/RBM pin to E=-1.0, an eigenvalue, instead of
    # E0=-3.651). Complex costs ~2x parameters and is harmless for
    # stoquastic models, so we use it unconditionally.
    ansatz = params.get("ansatz", "rbm")
    if ansatz == "jastrow":
        model = nk.models.Jastrow(param_dtype=complex)
    elif ansatz == "rbm":
        model = nk.models.RBM(alpha=int(params.get("rbm_alpha", 2)),
                              param_dtype=complex)
    elif ansatz == "rbm_multival":
        model = nk.models.RBMMultiVal(n_classes=spec["local_dim"],
                                     alpha=int(params.get("rbm_alpha", 2)), param_dtype=complex)
    else:
        raise ValueError("unknown ansatz: %s" % ansatz)

    # FullSumState optimizes exact ansatz expectations; ExactSampler instead
    # draws independent samples from an enumerated distribution. Neither
    # computes the ground state by diagonalizing the Hamiltonian.
    sampler_choice = params.get("sampler", "auto")
    exact_threshold = int(params.get("exact_threshold", 20000))
    use_exact = (sampler_choice == "exact"
                 or (sampler_choice == "auto"
                     and hilbert.is_indexable and hilbert.n_states <= exact_threshold))
    full_sum = sampler_choice == "full_sum"
    if full_sum:
        vstate = nk.vqs.FullSumState(hilbert, model, seed=int(params.get("seed", 0)), chunk_size=128)
    elif use_exact:
        sampler = nk.sampler.ExactSampler(hilbert)
    elif spec.get("conserve_sz"):
        from quantum.netket_sampling import SpinRedistributionRule
        sampler = nk.sampler.MetropolisSampler(hilbert,rule=SpinRedistributionRule(spec["local_dim"]),
            n_chains=int(params.get("n_chains",16)))
    else:
        sampler = nk.sampler.MetropolisLocal(hilbert,
                                             n_chains=int(params.get("n_chains", 16)))
    if not full_sum:
        vstate = nk.vqs.MCState(sampler, model, chunk_size=128,
                                n_samples=int(params.get("n_samples", 2048)),
                                seed=int(params.get("seed", 0)))

    optimizer = nk.optimizer.Sgd(learning_rate=float(params.get("learning_rate", 0.02)))
    sr = nk.optimizer.SR(qgt=nk.optimizer.qgt.QGTOnTheFly, holomorphic=True,
                         diag_shift=float(params.get("sr_diag_shift", 0.01)))
    driver = nk.driver.VMC(ha, optimizer, variational_state=vstate,
                           preconditioner=sr)

    n_iter = int(params.get("n_iter", 300))
    energies = []

    def log_energy(step, logged, driver):
        if step % max(1, n_iter // 30) == 0 or step == n_iter - 1:
            stats = None
            if isinstance(logged, dict):
                stats = logged.get("energy") or logged.get("Energy")
            if stats is None:
                stats = getattr(driver, "energy", None)
            if stats is None:
                stats = vstate.expect(ha)
            energies.append(float(np.real(stats.mean)))
            print("iter %d: E = %.10f" % (step, energies[-1]), file=sys.stderr)
        return True

    driver.run(n_iter, callback=log_energy)

    if not full_sum:
        vstate.n_samples = int(params.get("final_samples", 8192))
        vstate.reset()  # draw a fresh measurement batch after the final update
    final = vstate.expect(ha)
    final_energy = float(np.real(final.mean))
    final_variance = float(np.real(final.variance))
    energy_err = float(np.real(final.error_of_mean))

    var_tol = float(params.get("variance_tol", 1e-6 * n))
    method = "full_sum" if full_sum else "exact" if use_exact else "metropolis"
    r_hat = None if full_sum else float(np.real(final.R_hat))
    tau_corr = None if full_sum else float(np.real(final.tau_corr))
    sampling_check = sampling_diagnostics(method, 0 if full_sum else int(vstate.n_samples),
        0 if full_sum else int(vstate.sampler.n_chains), r_hat, tau_corr)
    optimized = bool(np.isfinite(final_energy) and np.isfinite(final_variance)
                     and np.isfinite(energy_err) and final_variance < var_tol)
    converged = optimized and sampling_check["verified"]

    observables = None
    if params.get("observables", True) and spec["format"] == "spinforge-local-operators/v1":
        observables = retained_density_matrices(nk, vstate, hilbert, n, spec["local_dim"])
    elif params.get("observables", True):
        mats = _spin_matrices(spec["spin"])
        pair = sum(np.kron(mats[a], mats[a]) for a in ("Sx", "Sy", "Sz"))
        onsite = sum(mats[a] @ mats[a] for a in ("Sx", "Sy", "Sz"))
        corr = np.zeros((n, n))
        for i in range(n):
            for j in range(i, n):
                single = nk.operator.LocalOperator(
                    hilbert, onsite if i == j else pair, [i] if i == j else [i, j],
                    dtype=complex, mel_cutoff=0.0)
                value = float(np.real(vstate.expect(single).mean))
                corr[i, j] = corr[j, i] = value
        inverse = np.argsort(spec["mps_order"])
        observables = {"correlation_dot_flat": corr[np.ix_(inverse, inverse)].ravel().tolist(),
                       "correlation_layout": "row-major site x site (system order)"}

    physical_values, physical_errors, physical_checks = [], None, []
    if spec.get("physical_measurement"):
        physical_values, physical_errors, physical_checks = physical_measurements(
            nk, vstate, hilbert, spec["physical_measurement"], method)
    physical_verified = all(check["verified"] for check in physical_checks)
    converged = converged and physical_verified
    result = {
        "status": "ok",
        "energy": final_energy,
        "energy_per_site": final_energy / n,
        "energy_stderr": energy_err,
        "variance": final_variance,
        "energy_trajectory": energies,
        "converged": converged,
        "optimization_converged": optimized,
        "ansatz": ansatz,
        "sampler": method,
        "n_parameters": int(vstate.n_parameters),
        "sampling": {
            "method": method,
            "samples": 0 if full_sum else int(vstate.n_samples),
            "enumerated_states": int(hilbert.n_states) if full_sum or use_exact else None,
            "chains": 0 if full_sum else int(vstate.sampler.n_chains),
            "seed": int(params.get("seed", 0)),
            "energy_stderr": energy_err,
            "r_hat": r_hat if r_hat is not None and np.isfinite(r_hat) else None,
            "tau_corr": tau_corr if tau_corr is not None and np.isfinite(tau_corr) else None,
            "convergence": sampling_check,
            "error_scope": "Sampling uncertainty only; excludes ansatz and optimization bias.",
            "transition_rule":("pair-sum-redistribution-on-connected-proposal-chain" if
                not full_sum and not use_exact and spec.get("conserve_sz") else
                "local-state-update" if not full_sum and not use_exact else "explicit-state-enumeration"),
        },
        "observables": observables,
        "physical_values": physical_values,
        "physical_standard_errors": physical_errors,
        "physical_sampling_checks": physical_checks,
        "physical_sampling_verified": physical_verified,
    }
    print(json.dumps(result))


if __name__ == "__main__":
    main()
