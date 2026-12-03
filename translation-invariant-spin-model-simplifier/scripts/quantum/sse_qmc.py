"""Sign-free stochastic series expansion with linked-vertex loop/cluster updates.

The sampled configurations are actual operator strings and worldline states,
not an ED or classical surrogate. Physical matrices are checked by the public
compiler before choosing the supported XXZ or transverse-Ising vertex rules.
"""
import math

import numpy as np


def vertex_weights(matrix, arity):
    matrix = np.asarray(matrix, float)
    weights = np.zeros(16)
    for code in range(16):
        bits = [(code >> leg) & 1 for leg in range(4)]
        if arity == 1:
            if not bits[1] and not bits[3]:
                weights[code] = matrix[bits[2], bits[0]]
        else:
            weights[code] = matrix[2*bits[2]+bits[3], 2*bits[0]+bits[1]]
    return weights


def directed_loop_table(matrix, arity):
    """Heat-bath solution of directed-loop detailed balance, including bounce.

    All reverse processes share the same intermediate vertex with one flipped
    leg, hence the same denominator. W_old P_forward = W_new P_reverse.
    """
    weights = vertex_weights(matrix, arity)
    valid = (0, 2) if arity == 1 else (0, 1, 2, 3)
    probabilities = np.zeros((16, 4, 4))
    for code in range(16):
        for entrance in valid:
            intermediate = code ^ (1 << entrance)
            exits = np.array([weights[intermediate ^ (1 << leave)] if leave in valid else 0.
                              for leave in range(4)])
            if exits.sum():
                probabilities[code, entrance] = exits/exits.sum()
    return probabilities


def _local_index(spins, sites):
    return int(spins[sites[0]]) if len(sites) == 1 else 2*int(spins[sites[0]])+int(spins[sites[1]])


def _set_output(spins, sites, output):
    if len(sites) == 1:
        spins[sites[0]] = output
    else:
        spins[sites[0]], spins[sites[1]] = output//2, output%2


def _linked_vertices(spins, string, outputs, kernels):
    positions = np.flatnonzero(string >= 0)
    codes, links = np.zeros(len(positions), np.int64), np.full(4*len(positions), -1, np.int64)
    first, last = np.full(len(spins), -1, np.int64), np.full(len(spins), -1, np.int64)
    state = spins.copy()
    active = []
    for vertex, position in enumerate(positions):
        sites = kernels[string[position]]["sites"]
        for leg, site in enumerate(sites):
            codes[vertex] |= int(state[site]) << leg
            incoming, outgoing = 4*vertex+leg, 4*vertex+2+leg
            active.extend((incoming, outgoing))
            if last[site] >= 0:
                links[last[site]], links[incoming] = incoming, last[site]
            else:
                first[site] = incoming
            last[site] = outgoing
        _set_output(state, sites, int(outputs[position]))
        for leg, site in enumerate(sites):
            codes[vertex] |= int(state[site]) << (2+leg)
    if not np.array_equal(state, spins):
        raise RuntimeError("SSE worldline lost its periodic imaginary-time boundary")
    for site in range(len(spins)):
        if first[site] >= 0:
            links[first[site]], links[last[site]] = last[site], first[site]
    return positions, codes, links, first, np.array(active, np.int64)


def _loop_update(codes, links, active, bond_ids, cumulative, rng, count):
    visits = bounces = 0
    for _ in range(count):
        start = int(active[rng.integers(len(active))])
        entrance = start
        loop_length = 0
        while True:
            vertex, leg = divmod(entrance, 4)
            leave = int(np.searchsorted(cumulative[bond_ids[vertex]][codes[vertex], leg], rng.random(), side="right"))
            if leave > 3:
                raise RuntimeError("invalid directed-loop scattering probabilities")
            codes[vertex] ^= (1 << leg) ^ (1 << leave)
            visits += 1
            bounces += leave == leg
            loop_length += 1
            exit_leg = 4*vertex + leave
            if exit_leg == start:
                break
            entrance = int(links[exit_leg])
            if entrance == start:
                break
            if loop_length > max(10000, 1000*len(codes)):
                # No incomplete loop is ever measured as a valid configuration.
                raise RuntimeError("SSE directed loop did not close; no samples accepted from this run")
    return visits, bounces


def _ising_clusters(codes, links, active, bond_ids, kernels, rng):
    visited = np.zeros(len(links), bool)
    clusters = 0
    for start in active:
        if visited[start]:
            continue
        clusters += 1
        flip = bool(rng.integers(2))
        stack = [int(start)]
        while stack:
            leg = stack.pop()
            if visited[leg]:
                continue
            visited[leg] = True
            vertex, local = divmod(leg, 4)
            if flip:
                codes[vertex] ^= 1 << local
            stack.append(int(links[leg]))
            # All four legs of a diagonal Ising bond are one cluster. A
            # transverse one-site vertex terminates that branch; toggling a
            # single leg interchanges h*I and h*X with equal matrix element.
            if len(kernels[bond_ids[vertex]]["sites"]) == 2:
                stack.extend(4*vertex+k for k in range(4) if not visited[4*vertex+k])
    return clusters


def _measurement(spins, positions, codes, bond_ids, kernels, plan):
    n = len(positions)
    offsets, slopes = plan["moment_offsets"], plan["moment_slopes"]
    local = offsets + slopes*(1-2*spins)
    coefficients = np.asarray(plan.get("order_phases", np.ones(len(spins))), complex)
    bond_terms = plan.get("bond_corrections") or []
    # A known identity component cancels exactly in connected response. Keep
    # it out of both uniform Kubo terms to avoid catastrophic cancellation;
    # the physical mean is restored in the driver. Order/correlations retain
    # their explicitly requested unconnected physical operators.
    moment = float(np.sum(slopes*(1-2*spins)))
    if bond_terms:
        state = spins.copy()
        by_site = [[] for _ in range(len(spins))]
        compiled_bonds = []
        for idx, rec in enumerate(bond_terms):
            anchor = int(rec["anchor"])
            sites = tuple(int(s) for s in rec["sites"])
            diag = np.asarray(rec["diag"], float)
            compiled_bonds.append((anchor, sites, diag))
            for s in sites:
                by_site[s].append(idx)
            val = float(diag[state[sites[0]]] if len(sites) == 1 else diag[state[sites[0]], state[sites[1]]])
            local[anchor] += val
            moment += val
        ordered = coefficients @ local
        sums = np.zeros(6)
        for vertex in range(max(1, n)):
            sums += [moment, moment**2, moment**4, abs(moment), abs(ordered)**2, abs(ordered)**4]
            if n:
                changed = []
                affected = set()
                for leg, site in enumerate(kernels[bond_ids[vertex]]["sites"]):
                    old = (int(codes[vertex]) >> leg) & 1
                    new = (int(codes[vertex]) >> (2+leg)) & 1
                    if old != new:
                        changed.append((site, old, new))
                        affected.update(by_site[site])
                for bidx in affected:
                    anchor, bs, diag = compiled_bonds[bidx]
                    old_v = float(diag[state[bs[0]]] if len(bs) == 1 else diag[state[bs[0]], state[bs[1]]])
                    moment -= old_v
                    ordered -= coefficients[anchor] * old_v
                for site, old, new in changed:
                    state[site] = new
                    change = 2*slopes[site]*(old-new)
                    moment += change
                    ordered += coefficients[site]*change
                for bidx in affected:
                    anchor, bs, diag = compiled_bonds[bidx]
                    new_v = float(diag[state[bs[0]]] if len(bs) == 1 else diag[state[bs[0]], state[bs[1]]])
                    moment += new_v
                    ordered += coefficients[anchor] * new_v
    else:
        ordered = coefficients @ local
        sums = np.zeros(6)
        for vertex in range(max(1, n)):
            sums += [moment, moment**2, moment**4, abs(moment), abs(ordered)**2, abs(ordered)**4]
            if n:
                for leg, site in enumerate(kernels[bond_ids[vertex]]["sites"]):
                    old = (int(codes[vertex]) >> leg) & 1
                    new = (int(codes[vertex]) >> (2+leg)) & 1
                    change = 2*slopes[site]*(old-new)
                    moment += change
                    ordered += coefficients[site]*change
    mean, square, fourth, absolute, order2, order4 = sums/max(1, n)
    beta = plan["beta"]
    # Imaginary-time Kubo integral for diagonal M, including nonconserved M.
    kubo = beta*(sums[0]**2+sums[1])/(n*(n+1)) if n else beta*square
    correlations = [local[i]*local[j] for i, j in plan.get("correlation_pairs", [])]
    return [n, n*n, mean, square, fourth, absolute, kubo, order2, order4, *correlations]


def sample_sse_chain(plan, beta, *, burn_in, sweeps, interval, seed, checkpoint=None):
    """One independent chain; returns sufficient-statistic samples and diagnostics."""
    rng = np.random.default_rng(seed)
    kernels = [{**record, "matrix": np.asarray(record["matrix"], float)} for record in plan["kernels"]]
    nsites, capacity, nbonds = plan["site_count"], plan["string_length"], len(kernels)
    spins = rng.integers(2, size=nsites, dtype=np.int64)
    string, outputs = np.full(capacity, -1, np.int64), np.zeros(capacity, np.int64)
    tables = [np.cumsum(directed_loop_table(k["matrix"], len(k["sites"])), axis=2) for k in kernels]
    weights = [vertex_weights(k["matrix"], len(k["sites"])) for k in kernels]
    samples = []
    expansion_order = visits = bounces = offdiagonal = max_order = clusters = 0
    measured_plan = {**plan, "beta": beta}
    start=0
    saved=checkpoint.load() if checkpoint else None
    if saved is not None:
        from quantum.sse_runtime import validate_chain_state
        validate_chain_state(saved,plan,burn_in,sweeps,interval,9+len(plan.get('correlation_pairs',[])))
        spins,string,outputs=saved['spins'],saved['string'],saved['outputs']
        samples=saved['samples'].tolist();rng.bit_generator.state=saved['rng'];start=saved['next_sweep']
        expansion_order=saved['expansion_order'];visits=saved['visits'];bounces=saved['bounces']
        offdiagonal=saved['offdiagonal'];max_order=saved['max_order'];clusters=saved['clusters']
    for sweep in range(start,burn_in + sweeps):
        state = spins.copy()
        for position in range(capacity):
            bond = int(string[position])
            if bond < 0:
                if not nbonds:
                    continue
                proposed = int(rng.integers(nbonds))
                sites = kernels[proposed]["sites"]
                initial = _local_index(state, sites)
                diagonal = kernels[proposed]["matrix"][initial, initial]
                if rng.random()*(capacity-expansion_order) < beta*nbonds*diagonal:
                    string[position], outputs[position] = proposed, initial
                    expansion_order += 1
            else:
                sites = kernels[bond]["sites"]
                initial = _local_index(state, sites)
                if initial == outputs[position]:
                    diagonal = kernels[bond]["matrix"][initial, initial]
                    if rng.random()*beta*nbonds*diagonal < capacity-expansion_order+1:
                        string[position] = -1
                        expansion_order -= 1
                else:
                    _set_output(state, sites, int(outputs[position]))
                    offdiagonal += 1
        if not np.array_equal(state, spins):
            raise RuntimeError("SSE diagonal update broke the periodic trace")
        positions, codes, links, first, active = _linked_vertices(spins, string, outputs, kernels)
        bond_ids = string[positions]
        if len(active):
            if plan["algorithm"] == "directed_loop":
                new_visits, new_bounces = _loop_update(codes, links, active, bond_ids, tables, rng, plan["loop_updates"])
                visits += new_visits
                bounces += new_bounces
            else:
                clusters += _ising_clusters(codes, links, active, bond_ids, kernels, rng)
        for site in range(nsites):
            if first[site] < 0:
                spins[site] = rng.integers(2)
            else:
                vertex, leg = divmod(int(first[site]), 4)
                spins[site] = (codes[vertex] >> leg) & 1
        for vertex, position in enumerate(positions):
            bond = bond_ids[vertex]
            if weights[bond][codes[vertex]] <= 0:
                raise RuntimeError("SSE update generated a forbidden local vertex")
            outputs[position] = ((codes[vertex] >> 2) & 1) if len(kernels[bond]["sites"]) == 1 else (
                2*((codes[vertex] >> 2) & 1) + ((codes[vertex] >> 3) & 1))
        for leg in active:
            partner = int(links[leg])
            if ((codes[leg//4] >> (leg%4)) & 1) != ((codes[partner//4] >> (partner%4)) & 1):
                raise RuntimeError("SSE loop left an open worldline defect")
        max_order = max(max_order, expansion_order)
        if sweep >= burn_in and (sweep-burn_in) % interval == 0:
            samples.append(_measurement(spins, positions, codes, bond_ids, kernels, measured_plan))
        if checkpoint and ((sweep+1)%checkpoint.interval==0 or sweep+1==burn_in+sweeps):
            checkpoint.save({'next_sweep':sweep+1,'rng':rng.bit_generator.state,
                'spins':spins,'string':string,'outputs':outputs,
                'samples':np.asarray(samples,float).reshape(-1,9+len(plan.get('correlation_pairs',[]))),
                'expansion_order':expansion_order,'visits':visits,'bounces':bounces,
                'offdiagonal':offdiagonal,'max_order':max_order,'clusters':clusters})
    return np.asarray(samples, float), {"seed": seed, "maximum_expansion_order": max_order,
        "string_length": capacity, "offdiagonal_visits": offdiagonal, "loop_vertex_visits": visits,
        "loop_bounces": bounces, "clusters": clusters, "trace_verified": True}
