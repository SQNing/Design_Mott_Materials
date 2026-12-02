# Second-order product-formula evolution of full local matrices on an MPS.
# Nonadjacent gates use ITensorMPS's site moves and restore original ordering.
_complex_record(z) = Dict("real" => real(z), "imag" => imag(z))

function local_evolution_gates(payload, sites, d, step)
    matrices = Dict(String(name) => decode_matrix(record) for (name, record) in pairs(payload.operator_matrices))
    gates = ITensor[]
    for term in payload.terms
        indices = [Int(i)+1 for i in term.sites]
        count = length(indices)
        matrix = exp(-im*step/2*matrices[String(term.operator_ref)])
        tensor_indices = vcat([prime(sites[i]) for i in indices], [dag(sites[i]) for i in indices])
        gate = ITensor(ComplexF64, tensor_indices...)
        # The model's first site is the most significant tensor factor.
        # Assign named indices explicitly instead of relying on Julia reshape order.
        for coordinates in CartesianIndices(ntuple(_ -> d, 2*count))
            digits = Tuple(coordinates)
            row = 1 + sum((digits[k]-1)*d^(count-k) for k in 1:count)
            col = 1 + sum((digits[count+k]-1)*d^(count-k) for k in 1:count)
            gate[(tensor_indices[k] => digits[k] for k in 1:(2*count))...] = matrix[row, col]
        end
        push!(gates, gate)
    end
    return vcat(gates, reverse(gates))
end

function run_mps_dynamics(plan, payload, psi, H, sites, energy, d)
    params = plan.parameters
    dt, steps = Float64(params.time_step), Int(params.time_steps)
    results = []
    coarse_gates = local_evolution_gates(payload, sites, d, dt)
    fine_gates = local_evolution_gates(payload, sites, d, dt/2)
    for (q_index,q) in enumerate(plan.momenta)
        os = OpSum();products=0
        # Python combines Fourier-weighted terms sharing a support with
        # compensated sums; matrix tensor-factor order remains explicit.
        for record in plan.fourier_operators[q_index].terms
            indices=Int.(record.sites).+1
            local_matrix_products(decode_matrix(record.matrix),fill(d,length(indices))) do factors
                products+=1;product=Any[1.0]
                for (k,factor) in enumerate(factors)
                    name="Response_$(q_index)_$(products)_$(k)"
                    RETAINED_OPERATORS[name]=factor
                    append!(product,[name,indices[k]])
                end
                os+=Tuple(product)
            end
        end
        observable = products==0 ? zero_mpo(sites) : MPO(os, sites; cutoff=0.0)
        mean = inner(psi', observable, psi)
        second_moment = real(inner(observable, psi, observable, psi))
        applied = apply(observable, psi; cutoff=0.0)
        seed = add(applied, -mean*psi; cutoff=0.0)
        weight = norm(seed)^2
        independent_weight = max(0., second_moment-abs2(mean))
        if weight == 0
            push!(results, Dict("equal_time_connected" => 0., "expectation" => _complex_record(mean),
                "fine_correlation" => [_complex_record(0im) for _ in 0:(2*steps)],
                "coarse_correlation" => [_complex_record(0im) for _ in 0:steps],
                "diagnostics" => Dict("maximum_norm_drift" => 0., "maximum_energy_drift" => 0.,
                    "maximum_truncation_error" => 0., "cumulative_discarded_norm" => 0.,
                    "independent_equal_time_connected" => independent_weight,
                    "seed_sum_rule_error" => independent_weight, "maximum_bond_dimension" => 0)))
            continue
        end
        normalize!(seed)
        seed_energy = real(inner(seed', H, seed))
        max_norm_drift, max_energy_drift, max_dimension = 0., 0., maxlinkdim(seed)
        max_discarded, cumulative_discarded = 0., 0.
        function evolve(step, count, gates)
            state = copy(seed)
            correlation = ComplexF64[weight]
            for k in 1:count
                for gate in gates
                    before_norm = norm(state)^2
                    state = apply(gate, state; cutoff=Float64(params.cutoff), maxdim=Int(params.maxdim),
                                  move_sites_back=true)
                    after_norm = norm(state)^2
                    discarded = max(0., before_norm-after_norm)
                    max_discarded = max(max_discarded, discarded/max(before_norm, eps(Float64)))
                    cumulative_discarded += discarded
                end
                norm_squared = norm(state)^2
                current_energy = real(inner(state', H, state))/norm_squared
                max_norm_drift = max(max_norm_drift, abs(norm_squared-1))
                max_energy_drift = max(max_energy_drift, abs(current_energy-seed_energy))
                max_dimension = max(max_dimension, maxlinkdim(state))
                push!(correlation, weight*exp(im*energy*k*step)*inner(seed, state))
            end
            return correlation
        end
        coarse = evolve(dt, steps, coarse_gates)
        fine = evolve(dt/2, 2*steps, fine_gates)
        push!(results, Dict("equal_time_connected" => weight, "expectation" => _complex_record(mean),
            "fine_correlation" => _complex_record.(fine), "coarse_correlation" => _complex_record.(coarse),
            "diagnostics" => Dict("maximum_norm_drift" => max_norm_drift,
                "maximum_energy_drift" => max_energy_drift,
                "maximum_truncation_error" => max_discarded,
                "cumulative_discarded_norm" => cumulative_discarded,
                "truncation_definition" => "maximum relative norm squared lost during a full gate including nonadjacent site moves",
                "independent_equal_time_connected" => independent_weight,
                "seed_sum_rule_error" => abs(weight-independent_weight),
                "maximum_bond_dimension" => max_dimension)))
    end
    return results
end
