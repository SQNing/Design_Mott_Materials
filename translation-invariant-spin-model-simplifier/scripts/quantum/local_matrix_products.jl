# Exact ordered tensor-factor expansion, with no coefficient/rank truncation.
# Used for onsite/pair Hamiltonians and arbitrary finite-support observables.
function local_matrix_products(consume, matrix, dims)
    T=eltype(matrix)
    size(matrix) == (prod(dims), prod(dims)) || error("local matrix dimensions disagree with tensor factors")
    isempty(dims) && error("local matrix needs at least one tensor factor")
    function visit(block, depth, prefix)
        all(iszero, block) && return
        if depth == length(dims)
            consume(vcat(prefix, [Matrix{T}(block)]))
            return
        end
        d = dims[depth]; tail = prod(dims[(depth+1):end])
        for a in 1:d, c in 1:d
            part = @view block[((a-1)*tail+1):(a*tail), ((c-1)*tail+1):(c*tail)]
            all(iszero, part) && continue
            e = zeros(T, d, d); e[a,c] = 1
            visit(part, depth+1, vcat(prefix, [e]))
        end
    end
    visit(matrix, 1, Matrix{T}[])
end
