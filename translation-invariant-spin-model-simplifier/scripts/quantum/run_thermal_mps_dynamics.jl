# Finite-temperature real-time response from a purification MPS.
#
# The purification is |psi(beta)> = sum_n exp(-beta E_n/2) |n>|n> / sqrt(Z) and
# lives on "ThermalPurified" sites of dimension d^2 (physical-major,
# ancilla-minor).  The finite-temperature correlation
#
#     C_q(t) = <O_q^dag(t) O_q> = Tr(e^{-beta H} O_q^dag(t) O_q) / Z
#
# is obtained by evolving with the *doubled* Hamiltonian H_phys - H_anc
# (physical forward, ancilla backward):
#
#     C_q(t) = <psi| O_q exp(-i (H_phys - H_anc) t) O_q |psi>
#
# so the ancilla is not a spectator.  Skipping the ancilla backward evolution
# would instead build sum_{n,m} p_n |O_mn|^2 exp(-i E_m t), which is not the
# thermal response.  Every gate below is therefore
# exp(-i coeff (h_phys - h_anc)) built directly from the local term matrix; no
# eigenvalue anchor is subtracted, so no spurious global phase is introduced
# and the accumulated gate scalar is exactly zero.
include(joinpath(@__DIR__, "run_thermal_mps.jl"))

function cool_to_beta!(psi, terms, sites, dims, beta, step, chi, cutoff)
    remaining = beta
    while remaining > 1e-12
        delta = min(step, remaining)
        plan = build_step_plan(terms, sites, dims, delta, nothing)
        evolve_step!(psi, plan, chi, cutoff)
        remaining -= delta
    end
    return psi
end

function _digits(x::Int, k::Int, d::Int)
    return [(x ÷ d^(k - i)) % d for i in 1:k]
end

function doubled_term_matrix(h::Matrix, d::Int, k::Int)
    # h is the d^k x d^k physical operator on k sites.  The returned matrix
    # acts on the MPS basis |p_1,a_1,...>,|p_k,a_k> as h_phys - h_anc.
    #
    # Two details matter for complex/antisymmetric terms:
    #  * the ancilla copy carries the conjugate amplitudes, so its operator is
    #    conj(h) (equal to the transpose for a Hermitian h); using h itself
    #    would be wrong for DMI/chiral bonds;
    #  * ITensor's array constructor treats the first index as the fastest
    #    varying axis (Julia column-major), so the local indices are encoded
    #    little-endian (site 1 fastest) to keep the site order, which matters
    #    for site-exchange-asymmetric pair matrices.
    physical = d^k
    total = physical * physical
    matrix = zeros(ComplexF64, total, total)
    for p in 0:(physical - 1), q in 0:(physical - 1),
        a in 0:(physical - 1), b in 0:(physical - 1)
        pd, qd = _digits(p, k, d), _digits(q, k, d)
        ad, bd = _digits(a, k, d), _digits(b, k, d)
        row = 0
        col = 0
        for i in 1:k
            row += (pd[i] * d + ad[i]) * (d * d)^(i - 1)
            col += (qd[i] * d + bd[i]) * (d * d)^(i - 1)
        end
        matrix[row + 1, col + 1] +=
            h[p + 1, q + 1] * (a == b ? 1.0 : 0.0) -
            (p == q ? 1.0 : 0.0) * conj(h[a + 1, b + 1])
    end
    return matrix
end

function term_gate(term, sites, dims, coeff)
    indices = Int.(term.sites) .+ 1
    k = length(indices)
    local_dims = unique(dims[indices])
    length(local_dims) == 1 || error("mixed local dimensions in one term are unsupported")
    d = local_dims[1]
    h = decode_matrix(term.matrix)
    matrix = doubled_term_matrix(h, d, k)
    unitary = exp(-im * coeff * matrix)
    row_indices = [prime(sites[i]) for i in indices]
    column_indices = [sites[i] for i in indices]
    tensor = ITensor(unitary, row_indices..., column_indices...)
    return (gate = tensor, indices = sort(indices), log_scale = 0.0 + 0.0im)
end

function apply_doubled_gate!(psi, term, sites, dims, coeff, chi, cutoff)
    gate = term_gate(term, sites, dims, coeff)
    if length(gate.indices) == 1
        return apply_contiguous_gate!(psi, gate, gate.indices, chi, cutoff)
    end
    return apply_long_gate!(psi, gate, chi, cutoff)
end

function build_doubled_gates(terms, sites, dims, dt)
    return [term_gate(term, sites, dims, dt / 2) for term in terms]
end

function apply_prebuilt_gate!(psi, gate, chi, cutoff)
    if length(gate.indices) == 1
        return apply_contiguous_gate!(psi, gate, gate.indices, chi, cutoff)
    end
    return apply_long_gate!(psi, gate, chi, cutoff)
end

function real_time_step!(psi, gates, chi, cutoff)
    # Symmetric (second order) product formula: half the terms forward, then the
    # same half steps in reverse order.  The gate tensors are precomputed once
    # per dt so the matrix exponentials are not rebuilt on every step.
    for gate in gates
        apply_prebuilt_gate!(psi, gate, chi, cutoff)
    end
    for gate in reverse(gates)
        apply_prebuilt_gate!(psi, gate, chi, cutoff)
    end
    normalize!(psi)
    return nothing
end

function observable_mpo(record, sites, dims, tag)
    empty!(THERMAL_OPERATORS)
    os = OpSum(); count = 0
    for term in record.terms
        indices = Int.(term.sites) .+ 1
        matrix = decode_matrix(term.matrix)
        local_matrix_products(matrix, dims[indices]) do factors
            count += 1
            product = Any[1.0]
            for (j, factor) in enumerate(factors)
                name = "Response_$(tag)_$(count)_$(j)"
                dim = dims[indices[j]]
                THERMAL_OPERATORS[name] = kron(factor, Matrix{eltype(matrix)}(I, dim, dim))
                append!(product, [name, indices[j]])
            end
            os += Tuple(product)
        end
    end
    mpo = count == 0 ? zero_mpo(sites) : MPO(os, sites; cutoff = 0.0)
    empty!(THERMAL_OPERATORS)
    return mpo
end

function run_purification_dynamics(payload)
    dims = Int.(payload.local_dimensions)
    n = length(dims)
    sites = [Index(d * d, "Site,ThermalPurified,n=$(i)") for (i, d) in enumerate(dims)]
    terms = payload.terms
    params = payload.parameters
    beta = Float64(get(params, :beta, 1.0))
    beta_step = Float64(get(params, :beta_step, 0.05))
    dt = Float64(params.time_step)
    steps = Int(params.time_steps)
    chi = Int(params.maxdim)
    cutoff = Float64(params.cutoff)

    psi = bell_product(sites, dims)
    psi = cool_to_beta!(psi, terms, sites, dims, beta, beta_step, chi, cutoff)
    hamiltonian = build_mpo(terms, sites, dims)

    results = Any[]
    for (q_index, q) in enumerate(payload.q_points)
        record = payload.fourier_operators[q_index]
        observable = observable_mpo(record, sites, dims, q_index)
        applied = apply(observable, psi; cutoff = 0.0)
        expectation = inner(psi', observable, psi)
        seed = add(applied, -expectation * psi; cutoff = 0.0)
        weight = norm(seed)^2
        normalize!(seed)
        state = copy(seed)
        correlation = ComplexF64[weight * inner(seed, state)]
        norm_steps = Float64[]
        gates = build_doubled_gates(terms, sites, dims, dt)
        for _ in 1:steps
            real_time_step!(state, gates, chi, cutoff)
            push!(norm_steps, abs(norm(state) - 1.0))
            push!(correlation, weight * inner(seed, state))
        end
        push!(results, Dict("q" => q, "weight" => weight,
                            "correlation" => [complex_record(z) for z in correlation],
                            "time_step" => dt, "time_steps" => steps,
                            "phase_steps" => Float64[],
                            "anchor_phase_total" => 0.0,
                            "norm_steps" => norm_steps,
                            "beta" => beta, "bond_dimension" => maxlinkdim(state)))
    end
    return Dict("status" => "ok", "site_count" => n, "local_dimensions" => dims,
                "beta" => beta, "energy" => real(inner(psi', hamiltonian, psi)),
                "q_points" => results)
end

payload = JSON3.read(read(ARGS[1], String))
println(JSON3.write(run_purification_dynamics(payload)))
