"""Charge-ergodic symmetric proposals and general charge constraints for NetKet.

This module is imported only inside the optional NetKet environment.
"""
import jax
import jax.numpy as jnp
from netket.hilbert.constraint import DiscreteHilbertConstraint
from netket.hilbert.homogeneous import HomogeneousHilbert
from netket.sampler.rules import MetropolisRule
from netket.utils import dispatch, struct


class SpinRedistributionRule(MetropolisRule):
    local_dimension: int

    def __init__(self, local_dimension):
        self.local_dimension = int(local_dimension)

    def transition(self, sampler, machine, parameters, state, key, sigma):
        batch, n = sigma.shape
        if n == 1:
            return sigma, None
        edge_key, value_key = jax.random.split(key)
        i = jax.random.randint(edge_key, (batch,), 0, n - 1)
        j = i + 1
        rows = jnp.arange(batch)
        d = self.local_dimension
        total = ((sigma[rows, i] + sigma[rows, j] + 2 * (d - 1)) / 2).astype(jnp.int32)
        low = jnp.maximum(0, total - (d - 1))
        high = jnp.minimum(d - 1, total)
        left = jax.random.randint(value_key, (batch,), low, high + 1)
        right = total - left
        proposal = sigma.at[rows, i].set((2 * left - (d - 1)).astype(sigma.dtype))
        proposal = proposal.at[rows, j].set((2 * right - (d - 1)).astype(sigma.dtype))
        # Both directions have exactly the same allowed pair-sum outcomes.
        return proposal, None


class GeneralChargeConstraint(DiscreteHilbertConstraint):
    """Exact multi-charge integer conservation constraint on discrete sites."""

    charge_tables: tuple = struct.field(pytree_node=False)
    totals: tuple = struct.field(pytree_node=False)
    initial_states: tuple = struct.field(pytree_node=False)

    def __init__(self, charge_tables, totals, initial_states=()):
        # charge_tables: nested tuple of shape (K, N, d) with integer values
        # totals: tuple of length K
        self.charge_tables = tuple(
            tuple(tuple(int(v) for v in site_row) for site_row in table)
            for table in charge_tables
        )
        self.totals = tuple(int(t) for t in totals)
        self.initial_states = tuple(tuple(int(v) for v in row) for row in initial_states)

    def __call__(self, x):
        idx = jnp.asarray(x, dtype=jnp.int32)
        ok = jnp.ones(idx.shape[:-1], dtype=bool)
        site_arange = jnp.arange(idx.shape[-1], dtype=jnp.int32)
        for table, target in zip(self.charge_tables, self.totals):
            arr = jnp.asarray(table, dtype=jnp.int32)  # (N, d)
            vals = arr[site_arange, idx]
            ok = ok & (jnp.sum(vals, axis=-1) == target)
        return ok


@dispatch.dispatch
def random_state(
    hilb: HomogeneousHilbert,
    constraint: GeneralChargeConstraint,
    key,
    batches: int,
    *,
    dtype=None,
):
    out_dtype = dtype if dtype is not None else hilb.dtype
    if constraint.initial_states:
        pool = jnp.asarray(constraint.initial_states, dtype=out_dtype)
        idx = jax.random.randint(key, (batches,), 0, len(constraint.initial_states))
        return pool[idx]
    return hilb.random_state(key, size=batches, dtype=out_dtype)


class GeneralChargeExchangeRule(MetropolisRule):
    """Symmetric two-site charge-conserving redistribution for general integer charges.

    Proposes a random pair of distinct sites (i, j) and samples uniformly from
    all local state pairs (a, b) in {0..d-1}^2 that preserve every conserved
    charge sum q_k(i, a) + q_k(j, b) == q_k(i, s_i) + q_k(j, s_j). Because the
    candidate set depends only on the pair's conserved sum, forward and reverse
    proposal probabilities are identically 1/|S|, preserving detailed balance.
    """

    local_dimension: int = struct.field(pytree_node=False)
    charge_tables: tuple = struct.field(pytree_node=False)
    initial_states: tuple = struct.field(pytree_node=False)

    def __init__(self, local_dimension, charge_tables, initial_states=()):
        self.local_dimension = int(local_dimension)
        self.charge_tables = tuple(
            tuple(tuple(int(v) for v in site_row) for site_row in table)
            for table in charge_tables
        )
        self.initial_states = tuple(tuple(int(v) for v in row) for row in initial_states)

    def random_state(self, sampler, machine, parameters, state, key):
        if self.initial_states:
            pool = jnp.asarray(self.initial_states, dtype=sampler.dtype)
            idx = jax.random.randint(key, (sampler.n_batches,), 0, len(self.initial_states))
            return pool[idx]
        return sampler.hilbert.random_state(key, size=sampler.n_batches, dtype=sampler.dtype)

    def transition(self, sampler, machine, parameters, state, key, sigma):
        batch, n = sigma.shape
        if n < 2:
            return sigma, None
        d = self.local_dimension
        k1, k2, k3 = jax.random.split(key, 3)
        i = jax.random.randint(k1, (batch,), 0, n)
        offset = jax.random.randint(k2, (batch,), 1, n)
        j = (i + offset) % n
        rows = jnp.arange(batch)

        si = jnp.asarray(sigma[rows, i], dtype=jnp.int32)
        sj = jnp.asarray(sigma[rows, j], dtype=jnp.int32)
        grid_a = jnp.arange(d, dtype=jnp.int32)[:, None]  # (d, 1)
        grid_b = jnp.arange(d, dtype=jnp.int32)[None, :]  # (1, d)

        valid = jnp.ones((batch, d, d), dtype=bool)
        for table in self.charge_tables:
            arr = jnp.asarray(table, dtype=jnp.int32)  # (N, d)
            qi_cur = arr[i, si]  # (batch,)
            qj_cur = arr[j, sj]  # (batch,)
            target = (qi_cur + qj_cur)[:, None, None]
            qi_all = arr[i][:, :, None]  # (batch, d, 1)
            qj_all = arr[j][:, None, :]  # (batch, 1, d)
            valid = valid & ((qi_all + qj_all) == target)

        flat_valid = valid.reshape(batch, d * d)
        probs = flat_valid.astype(jnp.float64)
        probs = probs / jnp.maximum(jnp.sum(probs, axis=-1, keepdims=True), 1.0)
        cdf = jnp.cumsum(probs, axis=-1)
        u = jax.random.uniform(k3, (batch, 1), dtype=jnp.float64)
        chosen = jnp.sum(cdf < u, axis=-1)
        chosen = jnp.clip(chosen, 0, d * d - 1)
        new_a = (chosen // d).astype(sigma.dtype)
        new_b = (chosen % d).astype(sigma.dtype)
        proposal = sigma.at[rows, i].set(new_a).at[rows, j].set(new_b)
        return proposal, None
