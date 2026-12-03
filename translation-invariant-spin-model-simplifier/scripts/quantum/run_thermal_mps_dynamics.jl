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

function apply_site_gates!(psi, terms, sites, dims, coeff, chi, cutoff)
    # Symmetric second-order product formula about the midpoint: every term is
    # applied forward and then in reverse order with the same coefficient, so
    # one call advances by 2*coeff.  Each gate carries the scalar anchor of its
    # exponential; the accumulated log_scale is returned so the caller can
    # remove the phase (real time) or log weight (imaginary time).
    log_scale = 0.0
    for pass in 1:2
        order = pass == 1 ? terms : Iterators.reverse(terms)
        for term in order
            indices = sort(Int.(term.sites) .+ 1)
            built = make_gate(term, sites, dims, coeff, nothing)
            log_scale += built.log_scale
            if length(indices) == 1
                site = indices[1]
                tensor = noprime(psi[site] * built.gate)
                psi[site] = tensor
                normalize!(psi)
            else
                psi = apply_contiguous_gate!(psi, built, indices, chi, cutoff)
            end
        end
    end
    return psi, log_scale
end

function cool_to_beta!(psi, terms, sites, dims, beta, step, chi, cutoff)
    remaining = beta
    while remaining > 1e-12
        delta = min(step, remaining)
        psi, log_scale = apply_site_gates!(psi, terms, sites, dims, delta / 2, chi, cutoff)
        # Both passes together advance by delta; the anchor scalar is exact.
        psi = psi / exp(-log_scale)
        remaining -= delta
    end
    return psi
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

    results = Any[]
    for (q_index, q) in enumerate(payload.q_points)
        record = payload.fourier_operators[q_index]
        observable = observable_mpo(record, sites, dims, q_index)
        applied = apply(observable, psi; cutoff = 0.0)
        expectation = inner(psi', observable, psi)
        seed = add(applied, -expectation * psi; cutoff = 0.0)
        weight = norm(seed)^2
        reference = apply(observable, psi; cutoff = 0.0)
        normalize!(seed)
        state = copy(seed)
        correlation = ComplexF64[]
        push!(correlation, inner(reference, seed))
        phase = 0.0
        for k in 1:steps
            state, log_scale = apply_site_gates!(state, terms, sites, dims, im * dt / 2, chi, cutoff)
            phase += log_scale
            push!(correlation, exp(phase) * inner(reference, state))
        end
        push!(results, Dict("q" => q, "weight" => weight,
                            "correlation" => [complex_record(z) for z in correlation],
                            "time_step" => dt, "time_steps" => steps,
                            "beta" => beta, "bond_dimension" => maxlinkdim(state)))
    end
    return Dict("status" => "ok", "site_count" => n, "local_dimensions" => dims,
                "beta" => beta, "q_points" => results)
end

payload = JSON3.read(read(ARGS[1], String))
println(JSON3.write(run_purification_dynamics(payload)))
