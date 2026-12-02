# Explicit integer charges. All labels and tensors have already been validated
# by mps_charges.py; no spin quantum numbers are inferred from local dimension.
function zero_mpo(sites)
    # An identically empty QN operator has no flux for OpSum to inspect.
    # Retain the identity block structure, then scale its first tensor to zero.
    result=MPO(sites,"Id")
    result[1]*=0.
    return result
end

function explicit_qn(names, values)
    return QN(((String(name), Int(value)) for (name,value) in zip(names,values))...)
end

function charge_sites(charge, dims, kind; purified=false)
    names=charge.backend_names
    result=Index[]
    for (i,d) in enumerate(dims)
        labels=charge.site_charges[i]
        if purified
            values=[charge.ensemble=="fixed_charge" ? Int.(labels[p]) : Int.(labels[p]).-Int.(labels[a])
                    for p in 1:d for a in 1:d]
        else
            values=labels
        end
        # Keep the input digit ordering, including repeated/noncontiguous QNs.
        push!(result,Index([explicit_qn(names,q)=>1 for q in values];tags="Site,$kind,n=$i"))
    end
    return result
end

function canonical_bell(charge,sites,dims; element_type=ComplexF64)
    data=charge.canonical_bell;n=length(sites)
    links=[Index([explicit_qn(charge.backend_names,-Int.(q))=>1 for q in data.bond_charges[i+1]];
                 tags="Link,Canonical,l=$i") for i in 1:(n-1)]
    tensors=ITensor[]
    for i in 1:n
        indices=Index[sites[i]]
        i>1 && push!(indices,dag(links[i-1]))
        i<n && push!(indices,links[i])
        tensor=ITensor(element_type,indices...)
        for entry in data.tensors[i]
            digit=Int(entry.digit)+1
            coordinates=[sites[i]=>((digit-1)*dims[i]+digit)]
            i>1 && push!(coordinates,dag(links[i-1])=>(Int(entry.left)+1))
            i<n && push!(coordinates,links[i]=>(Int(entry.right)+1))
            tensor[coordinates...]=Float64(entry.amplitude)
        end
        push!(tensors,tensor)
    end
    psi=MPS(tensors)
    normalize!(psi)
    return psi
end

function tensor_storage(psi,H)
    return Dict("has_qns"=>hasqns(psi),"state_tensor_bytes"=>sum(Base.summarysize(t) for t in psi),
        "hamiltonian_tensor_bytes"=>sum(Base.summarysize(t) for t in H),
        "state_nonzero_blocks"=>[hasqns(t) ? nnzblocks(t) : 1 for t in psi],
        "maximum_bond_dimension"=>maxlinkdim(psi),
        "total_backend_charge"=>hasqns(psi) ? string(flux(psi)) : nothing,
        "definition"=>"Julia summarysize of stored tensors, including index/storage metadata; excludes solver temporaries and process runtime")
end
