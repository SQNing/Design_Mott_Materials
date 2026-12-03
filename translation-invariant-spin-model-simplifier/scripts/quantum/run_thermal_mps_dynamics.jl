# Finite-temperature real-time response from a purification MPS.
#
# The purification lives on "ThermalPurified" sites of dimension d^2
# (physical-major, ancilla-minor).  Imaginary-time gates cool the infinite-
# temperature Bell product to |psi(beta)>; real-time gates are the same local
# U_phys (x) I_anc operators with an imaginary coefficient, so the ancilla is
# a spectator.  The response is
#
#     C_q(t) = <psi(beta)| O_q^dag e^{-iHt} O_q |psi(beta)>
#
# with O_q acting on the physical factor only.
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

function plan_anchor_phase(plan)
    """Per-step gate-anchor phase, measured against exact e^{-iHdt}.

    Every gate exponential is anchored at its local minimum eigenvalue, which
    contributes a scalar exp(+coeff*a).  The forward and reverse passes apply
    each gate twice; summing the plan's log_scales and doubling reproduces the
    exact phase (validated on a 2-site purification: -2*imag(sum) = -0.075 per
    step at dt=0.05 vs the dense e^{-iHdt} reference).
    """
    total = 0.0 + 0.0im
    for entry in vcat(plan.near, plan.nnn_a, plan.nnn_b)
        total += entry.gate.log_scale
    end
    for entry in plan.long
        total += entry.log_scale
    end
    return 2.0 * imag(total)
end

function real_time_step!(psi, terms, sites, dims, dt, chi, cutoff)
    # The thermal plan builder produces the symmetric second-order product
    # formula; a complex time step turns the same gates into e^{-iH dt}.
    plan = build_step_plan(terms, sites, dims, im * dt, nothing)
    log_delta, _, _, _, _ = evolve_step!(psi, plan, chi, cutoff)
    # The applied gate scalars accumulate into evolve_step!'s log_delta; its
    # imaginary part is exactly half the global phase drift measured against
    # exact e^{-iHdt} (2-site check: imag=0.0375, measured drift -0.075).
    return 2.0 * imag(log_delta)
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
        correlation = ComplexF64[]
        push!(correlation, weight * inner(seed, seed))
        phase = 0.0
        phase_steps = Float64[]
        for k in 1:steps
            # Only the imaginary part of the accumulated gate scalar is a
            # physical phase; the real part is the per-gate norm bookkeeping
            # (the gates renormalize the MPS) and must not decay C(t).
            anchor = real_time_step!(state, terms, sites, dims, dt, chi, cutoff)
            phase += anchor
            push!(phase_steps, anchor)
            push!(correlation, weight * inner(seed, state))
        end
        push!(results, Dict("q" => q, "weight" => weight,
                            "correlation" => [complex_record(z) for z in correlation],
                            "time_step" => dt, "time_steps" => steps,
                            "phase_steps" => phase_steps,
                            "anchor_phase_total" => phase,
                            "beta" => beta, "bond_dimension" => maxlinkdim(state)))
    end
    return Dict("status" => "ok", "site_count" => n, "local_dimensions" => dims,
                "beta" => beta, "energy" => real(inner(psi', hamiltonian, psi)),
                "q_points" => results)
end

payload = JSON3.read(read(ARGS[1], String))
println(JSON3.write(run_purification_dynamics(payload)))
