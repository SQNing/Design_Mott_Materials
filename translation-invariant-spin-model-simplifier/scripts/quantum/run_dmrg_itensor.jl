# DMRG driver (ITensor) for spinforge-opsum/v1 payloads.
#
# Usage: julia run_dmrg_itensor.jl payload.json
# Stdout: one JSON document (results). Progress goes to stderr.

using ITensors
using ITensorMPS
using JSON3
using LinearAlgebra
using Printf
using Random
include("local_matrix_products.jl")
include("charge_mps.jl")

# ---------------------------------------------------------------------------
# Generic spin-S site type with optional Sz conservation (QN("Sz", 2m)).

function ITensors.space(::SiteType"SpinS"; dim::Int, conserve_qns::Bool=false)
    if conserve_qns
        return [QN("Sz", q) => 1 for q in (dim - 1):-2:-(dim - 1)]
    end
    return dim
end

# Operator matrices in the descending-m basis matching ITensors.space above.
# Defined with the (OpName, SiteType, Index) signature: this is the first
# dispatch form tried by ITensors.SiteTypes (the (; dim) keyword form is
# never called with dim bound, verified against ITensors v0.9).

function _sz_matrix(dim::Int)
    s = (dim - 1) / 2
    return diagm(collect(s:-1.0:-s))
end

function _sp_matrix(dim::Int)
    s = (dim - 1) / 2
    mat = zeros(dim, dim)
    for m in (-s):(s - 1)
        # |m+1><m|: row = index of m+1, col = index of m
        mat[round(Int, s - m), round(Int, s - m + 1)] = sqrt(s * (s + 1) - m * (m + 1))
    end
    return mat
end

function _sm_matrix(dim::Int)
    s = (dim - 1) / 2
    mat = zeros(dim, dim)
    for m in (-s + 1):s
        mat[round(Int, s - m + 2), round(Int, s - m + 1)] = sqrt(s * (s + 1) - m * (m - 1))
    end
    return mat
end

ITensors.op(::OpName"Sz", ::SiteType"SpinS", s::Index) = op(_sz_matrix(dim(s)), s)
ITensors.op(::OpName"S+", ::SiteType"SpinS", s::Index) = op(_sp_matrix(dim(s)), s)
ITensors.op(::OpName"S-", ::SiteType"SpinS", s::Index) = op(_sm_matrix(dim(s)), s)
ITensors.op(::OpName"Sx", t::SiteType"SpinS", s::Index) =
    (op(OpName"S+"(), t, s) + op(OpName"S-"(), t, s)) / 2
ITensors.op(::OpName"Sy", t::SiteType"SpinS", s::Index) =
    (op(OpName"S+"(), t, s) - op(OpName"S-"(), t, s)) / 2im

# Retained local states have no implicit angular momentum or charge labels.
ITensors.space(::SiteType"Retained"; dim::Int) = dim
const RETAINED_OPERATORS = Dict{String,Matrix{ComplexF64}}()
function ITensors.op(::OpName{name}, ::SiteType"Retained", s::Index) where {name}
    key = String(name)
    haskey(RETAINED_OPERATORS, key) || return nothing
    return op(RETAINED_OPERATORS[key], s)
end

function decode_matrix(record)
    n, m = length(record.real), length(record.real[1])
    return ComplexF64[record.real[i][j] + im * record.imag[i][j] for i in 1:n, j in 1:m]
end

function retained_opsum(payload, d)
    empty!(RETAINED_OPERATORS)
    for a in 1:d, b in 1:d
        e = zeros(ComplexF64, d, d)
        e[a,b] = 1
        RETAINED_OPERATORS["E_$(a)_$(b)"] = e
    end
    matrices = Dict(String(name) => decode_matrix(record) for (name, record) in pairs(payload.operator_matrices))
    os = OpSum()
    count = 0
    for term in payload.terms
        name = String(term.operator_ref)
        matrix = matrices[name]
        indices = Int.(term.sites).+1
        local_matrix_products(matrix, fill(d, length(indices))) do factors
            count += 1
            product = Any[1.0]
            for (k, factor) in enumerate(factors)
                key = "Product_$(count)_$(k)"
                RETAINED_OPERATORS[key] = factor
                append!(product, [key, indices[k]])
            end
            os += Tuple(product)
        end
    end
    if count == 0
        return nothing
    end
    return os
end

function local_density_matrices(psi, d, nsite, charge=nothing)
    matrices = [zeros(ComplexF64, d, d) for _ in 1:nsite]
    for a in 1:d, b in 1:d
        # rho_ab = < |b><a| > in exactly the input retained basis.
        allowed = isnothing(charge) ? collect(1:nsite) :
            [i for i in 1:nsite if charge.site_charges[i][a]==charge.site_charges[i][b]]
        isempty(allowed) && continue
        values = expect(psi, "E_$(b)_$(a)"; sites=allowed)
        for (k,i) in enumerate(allowed)
            matrices[i][a,b] = values[k]
        end
    end
    return [Dict("real" => [[real(m[a,b]) for b in 1:d] for a in 1:d],
                 "imag" => [[imag(m[a,b]) for b in 1:d] for a in 1:d]) for m in matrices]
end

mutable struct SweepTruncationObserver <: AbstractObserver
    max_error::Float64
end
function ITensorMPS.measure!(observer::SweepTruncationObserver; spec, kwargs...)
    observer.max_error = max(observer.max_error, truncerror(spec))
    return nothing
end

include(joinpath(@__DIR__, "mps_dynamics.jl"))

# ---------------------------------------------------------------------------

function bond_entropy!(psi, b, nsite)
    if b < 1 || b >= nsite
        return 0.0
    end
    orthogonalize!(psi, b)
    li = linkind(psi, b - 1)
    si = siteind(psi, b)
    inds_l = isnothing(li) ? (si,) : (li, si)
    _, S, _ = svd(psi[b], inds_l)
    entropy = 0.0
    for n in 1:ITensors.dim(S, 1)
        p = S[n, n]^2
        p > 1e-15 && (entropy -= p * log(p))
    end
    return entropy
end

function main()
    payload = JSON3.read(read(ARGS[1], String))
    nsite = payload.site_count
    dim = payload.local_dim
    retained = get(payload, :format, "") == "spinforge-local-operators/v1"
    conserve = get(payload, :conserve_sz, false)
    charge = get(payload, :charge_symmetry, nothing)

    params = payload.parameters
    nsweeps = Int(get(params, :nsweeps, 12))
    maxdim_final = Int(get(params, :maxdim, 200))
    cutoff = Float64(get(params, :cutoff, 1e-12))
    # Optional density-matrix noise helps escape a restricted variational
    # subspace. Complete charge-homogeneous retained operators support it;
    # the schedule below turns it off for the final three sweeps.
    noise = Float64(get(params, :noise, 0.0))
    e_tol = Float64(get(params, :energy_tol, 1e-10))
    var_tol = Float64(get(params, :variance_tol, 1e-8))
    trunc_tol = Float64(get(params, :truncation_tol, 1e-10))
    want_obs = get(params, :observables, true)
    Random.seed!(Int(get(params, :seed, 0)))

    sites = !isnothing(charge) ? charge_sites(charge,fill(dim,nsite),"Retained") :
            retained ? siteinds("Retained", nsite; dim=dim) :
                       siteinds("SpinS", nsite; dim=dim, conserve_qns=conserve)
    os = retained ? retained_opsum(payload, dim) : OpSum()
    if !retained
        for bond in payload.bonds
            i = Int(bond.source) + 1
            j = Int(bond.target) + 1
            for term in bond.terms
                op_a, op_b, coefficient = term
                os += Float64(coefficient), String(op_a), i, String(op_b), j
            end
        end
    end
    # Hamiltonian construction never truncates weak couplings. State/MPS
    # truncation remains an explicit variational control during sweeps.
    H = isnothing(os) ? zero_mpo(sites) : MPO(os, sites; cutoff=0.0)

    if !isnothing(charge)
        # Spread weight over several compatible bond sectors before sweeping.
        # A single product can otherwise retain long charge-domain excitations.
        initial_bond = Int(min(4,maxdim_final,parse(BigInt,String(charge.sector_dimension))))
        psi = random_mps(ComplexF64,sites,Int.(charge.initial_digits).+1;linkdims=initial_bond)
    elseif conserve
        # The Python compiler validates the requested total Sz and converts
        # it to digits in this descending-m basis. No implicit Neel sector.
        states = [Int(digit)+1 for digit in payload.initial_spin_digits]
        psi = MPS(sites, states)
    else
        psi = randomMPS(ComplexF64, sites, min(4, maxdim_final))
    end

    # maxdim ramp: geometric growth to maxdim_final (guarded for tiny maxdim
    # and single-sweep starved runs: log(10) > log(maxdim) is invalid).
    ramp_start = min(10, maxdim_final)
    ramp = unique(round.(Int, exp.(range(log(ramp_start), log(maxdim_final),
                                         length=min(nsweeps, 6)))))
    noise_sched = [k <= nsweeps - 3 ? noise : 0.0 for k in 1:nsweeps]

    energies = Float64[]
    maxdims = Int[]
    truncation_errors = Float64[]
    energy = NaN
    for k in 1:nsweeps
        sw = Sweeps(1)
        setmaxdim!(sw, ramp[min(k, length(ramp))])
        setcutoff!(sw, cutoff)
        setnoise!(sw, noise_sched[k])
        observer = SweepTruncationObserver(0.0)
        _, psi = dmrg(H, psi, sw; outputlevel=0, observer=observer)
        # dmrg's returned eigenvalue precedes the final bond truncation. All
        # reported energies and variances must refer to the returned MPS.
        normalize!(psi)
        energy = real(inner(psi', H, psi))
        push!(energies, energy)
        push!(maxdims, maxlinkdim(psi))
        push!(truncation_errors, observer.max_error)
        @printf(stderr, "sweep %d: E = %.12f  maxlinkdim = %d\n", k, energy, maxdims[end])
    end

    # JSON3 cannot serialize NaN/Inf: starved runs (single sweep) legitimately
    # produce Inf deltas and possibly NaN variance; map to null (parsed as
    # None by the Python driver, which treats missing criteria as not
    # converged).
    _json_safe(x::Real) = isfinite(x) ? x : nothing
    _json_safe(x::AbstractVector) = [_json_safe(v) for v in x]
    _json_safe(x) = x

    variance = real(inner(H, psi, H, psi)) - energy^2
    delta_e = length(energies) > 1 ? abs(energies[end] - energies[end - 1]) : Inf
    trunc_discard = truncation_errors[end]
    # Extensive diagnostics are compared per site: an absolute total
    # variance/|ΔE| tolerance is unreachable for large N even when E/N is
    # already converged (N=40 chain: total variance 1.6e-6 with accurate E/N).
    variance_per_site = variance / nsite
    delta_e_per_site = delta_e / nsite
    converged = isfinite(variance_per_site) && (abs(variance_per_site) < var_tol) &&
                (delta_e_per_site < e_tol) && (abs(trunc_discard) < trunc_tol)

    entropies = Float64[]
    sz_sz = nothing
    dot = nothing
    densities = nothing
    if want_obs
        entropies = [bond_entropy!(copy(psi), b, nsite) for b in 1:(nsite - 1)]
        if retained
            densities = local_density_matrices(psi, dim, nsite, charge)
        else
            sz = correlation_matrix(psi, "Sz", "Sz")
            pm = correlation_matrix(psi, "S+", "S-")
            mp = correlation_matrix(psi, "S-", "S+")
            full = real.(sz) .+ 0.5 .* real.(pm .+ mp)
            sz_sz = vec(real.(sz))
            dot = vec(full)
        end
    end

    physical_values = []
    physical_plan = get(payload, :physical_measurement, nothing)
    if !isnothing(physical_plan)
        for query in physical_plan.queries
            measurement = (operator_matrices=Dict("Physical" => query.matrix),
                           terms=[(operator_ref="Physical", sites=query.sites)])
            measured_os = retained_opsum(measurement, dim)
            observable = isnothing(measured_os) ? zero_mpo(sites) : MPO(measured_os, sites; cutoff=0.0)
            value = inner(psi', observable, psi)
            push!(physical_values, Dict("real" => real(value), "imag" => imag(value)))
        end
    end
    dynamics_plan = get(payload, :dynamics, nothing)
    response = isnothing(dynamics_plan) ? nothing : run_mps_dynamics(dynamics_plan, payload, psi, H, sites, energy, dim)
    result = Dict(
        "status" => "ok",
        "energy" => _json_safe(energy),
        "energy_per_site" => _json_safe(energy / nsite),
        "converged" => converged,
        "tensor_storage" => tensor_storage(psi,H),
        "diagnostics" => Dict(
            "sweep_energies" => _json_safe(energies),
            "sweep_maxlinkdim" => maxdims,
            "sweep_max_truncation_error" => truncation_errors,
            "variance" => _json_safe(variance),
            "variance_per_site" => _json_safe(variance_per_site),
            "delta_e_last_sweep" => _json_safe(delta_e),
            "delta_e_per_site" => _json_safe(delta_e_per_site),
            "truncation_discard" => _json_safe(trunc_discard),
            "criteria" => Dict("energy_tol_per_site" => e_tol,
                               "variance_tol_per_site" => var_tol,
                               "truncation_tol" => trunc_tol,
                               "truncation_definition" => "maximum discarded weight on a bond in the last sweep"),
        ),
        "entanglement" => Dict("bond_entropies" => entropies),
        "local_density_matrices" => densities,
        "physical_values" => physical_values,
        "dynamical_response" => response,
        "correlations" => Dict("sz_sz" => sz_sz, "dot" => dot,
                               "layout" => "row-major site x site in MPS order"),
    )
    println(stdout, JSON3.write(result))
end

main()
