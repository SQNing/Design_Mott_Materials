"""Charge-certified multivalued directed worms on complete SSE vertices.

This is a positive-weight operator-string sampler, not a Hilbert-space trace.
The loop construction requires a nondegenerate additive integer local charge;
unsupported vertex classes must use another explicitly selected thermal route.
"""
import itertools
import math
import numpy as np
from common.accurate_sums import complex_fsum,local_operator_sum
from quantum.finite_groups import check_memory
from quantum.mps_charges import prepare_mps_charges


def _sign_gauge(terms,n,d,memory):
    """Solve every offdiagonal sign equation over local real basis phases."""
    variables=n*(d-1);estimate=(192+(variables+7)//8)*variables
    check_memory(estimate,memory/1024**2,'local sign-gauge elimination workspace')
    rows={}
    for sites,h in terms:
        for row,col in zip(*np.nonzero(np.triu(h,1))):
            output=np.unravel_index(row,(d,)*len(sites));incoming=np.unravel_index(col,(d,)*len(sites))
            bits=0
            for site,a,b in zip(sites,output,incoming):
                for digit in (a,b):
                    if digit:bits^=1<<(site*(d-1)+int(digit)-1)
            rhs=int(h[row,col]>0)
            while bits:
                pivot=bits.bit_length()-1
                if pivot not in rows:
                    rows[pivot]=(bits,rhs);break
                other,value=rows[pivot];bits^=other;rhs^=value
            if not bits and rhs:
                raise ValueError('SSE sign problem: no consistent local real basis-phase gauge for the complete terms')
    solution=0
    for pivot,(bits,rhs) in sorted(rows.items()):
        if rhs^((bits&solution).bit_count()%2):solution|=1<<pivot
    gauge=[[1]+[-1 if (solution>>(site*(d-1)+digit-1))&1 else 1 for digit in range(1,d)]
           for site in range(n)]
    return gauge,estimate


def prepare_multilevel_operators(operators,request,memory):
    n=operators.site_count;d=operators.local_dimension
    # Empty Hamiltonians need no matrix allocation. Check metadata before
    # constructing even the default label list or the per-site dimensions.
    check_memory(4096*n+256*n*d,memory/1024**2,'SSE charge metadata workspace')
    records=(request['sse_charges'] if 'sse_charges' in request else
             [{'name':'certified_basis_digit','local_values':list(range(d))}])
    if not isinstance(records,list) or len(records)!=1:
        raise ValueError('multilevel SSE needs one explicit nondegenerate additive charge')
    charge,projected=prepare_mps_charges([d]*n,operators.terms,records,fixed=False,
        basis_count=operators.basis_count,memory_mb=memory/1024**2,integer_limit=None)
    values=[[q[0] for q in labels] for labels in charge['site_charges']]
    if any(len(set(row))!=d for row in values):
        raise ValueError('multilevel SSE charge labels must be distinct (nondegenerate) on each site')
    terms,scalar=local_operator_sum(projected,d)
    if scalar.imag:raise ValueError('SSE complex scalar energy is unsupported')
    real=[]
    for sites,matrix in terms:
        if np.any(matrix.imag):raise ValueError('SSE complex matrix elements are unsupported')
        if not np.array_equal(matrix,matrix.conj().T):raise ValueError('SSE requires symmetric real matrices')
        real.append((sites,matrix.real))
    gauge,gauge_bytes=_sign_gauge(real,n,d,memory-charge['estimated_workspace_bytes'])
    kernels=[];offsets=[scalar.real];bounds=[]
    for sites,original in real:
        phases=np.asarray(gauge[sites[0]])
        for site in sites[1:]:phases=np.kron(phases,gauge[site])
        h=phases[:,None]*original*phases[None,:]
        off=h.copy();np.fill_diagonal(off,0.)
        if np.any(off>0):raise ValueError('SSE sign-gauge verification failed')
        spectrum=np.linalg.eigvalsh(h)
        shift=float(spectrum[-1]+.25*(spectrum[-1]-spectrum[0]))
        k=shift*np.eye(len(h))-h
        if not math.isfinite(shift) or not np.all(np.isfinite(k)) or np.any(k<0):
            raise ValueError('SSE nonnegative kernel is outside numerical energy range')
        # A large shift must not silently erase a separately represented small
        # diagonal energy. Test componentwise, without a global norm tolerance.
        rebuilt=shift-k.diagonal();diagonal=h.diagonal()
        if np.any(abs(rebuilt-diagonal)>8*np.finfo(float).eps*abs(diagonal)):
            raise ValueError('SSE shift loses diagonal energy resolution; use centered exact/TPQ/MPS')
        offsets.append(shift)
        if np.any(k):
            kernels.append({'sites':list(sites),'matrix':k,'dimensions':[d]*len(sites),
                            'charges':[values[i] for i in sites]})
            bounds.append(float(np.linalg.eigvalsh(k)[-1]))
    return {'kernels':kernels,'gauge':gauge,'constant_offset':math.fsum(offsets),
        'norm_bound':math.fsum(bounds),'charge_certificate':charge['certificate'],
        'loop_charge':{'names':charge['names'],'normalized_local_values':values,
            'normalization':charge['normalization'],'source':'explicit' if 'sse_charges' in request else 'verified basis-digit symmetry',
            'ensemble':'full Gibbs; no physical total fixed'},
        'estimated_workspace_bytes':charge['estimated_workspace_bytes']+gauge_bytes}


def _index(digits,dimensions):
    result=0
    for digit,d in zip(digits,dimensions):result=result*d+int(digit)
    return result


def _digits(index,dimensions):
    output=[0]*len(dimensions)
    for i in reversed(range(len(dimensions))):output[i]=int(index%dimensions[i]);index//=dimensions[i]
    return output


def vertex_weight(kernel,digits):
    arity=len(kernel['sites']);dims=kernel['dimensions']
    return float(kernel['matrix'][_index(digits[2:2+arity],dims),_index(digits[:arity],dims)])


def scattering_options(kernel,intermediate):
    """Heat bath on all legal repairs of one common intermediate vertex.

    Reverse scattering starts from the new vertex, undoes the chosen exit,
    and sees exactly this intermediate. Thus W_old P_forward=W_new P_reverse.
    """
    arity=len(kernel['sites']);q=kernel['charges']
    defect=sum(q[i][intermediate[2+i]]-q[i][intermediate[i]] for i in range(arity))
    if not defect:raise ValueError('worm intermediate must carry a nonzero charge defect')
    result=[]
    for leg in (*range(arity),*(2+i for i in range(arity))):
        axis=leg%2;sign=-1 if leg<2 else 1
        target=q[axis][intermediate[leg]]-sign*defect
        try:digit=q[axis].index(target)
        except ValueError:continue
        candidate=list(intermediate);candidate[leg]=digit
        weight=vertex_weight(kernel,candidate)
        if weight>0:result.append({'leg':leg,'digit':digit,'weight':weight})
    total=math.fsum(row['weight'] for row in result)
    if not total or not math.isfinite(total):raise RuntimeError('directed worm has no finite legal repair')
    for row in result:row['probability']=row['weight']/total
    return result


def _linked(spins,string,outputs,kernels):
    positions=np.flatnonzero(string>=0);codes=np.zeros((len(positions),4),np.int64)
    links=np.full(4*len(positions),-1,np.int64);first=np.full(len(spins),-1,np.int64);last=first.copy()
    state=spins.copy();active=[]
    for vertex,position in enumerate(positions):
        kernel=kernels[string[position]];sites=kernel['sites']
        for leg,site in enumerate(sites):
            incoming,outgoing=4*vertex+leg,4*vertex+2+leg
            codes[vertex,leg]=state[site];active.extend((incoming,outgoing))
            if last[site]>=0:links[last[site]]=incoming;links[incoming]=last[site]
            else:first[site]=incoming
            last[site]=outgoing
        outgoing=_digits(outputs[position],kernel['dimensions'])
        for leg,site in enumerate(sites):state[site]=outgoing[leg];codes[vertex,2+leg]=outgoing[leg]
    if not np.array_equal(state,spins):raise RuntimeError('multilevel SSE lost its periodic trace')
    for site in range(len(spins)):
        if first[site]>=0:links[first[site]]=last[site];links[last[site]]=first[site]
    return positions,codes,links,first,np.asarray(active,np.int64)


def _add_partial(partials,value):
    """Keep a nonoverlapping float expansion across incremental updates.

    Do not round an entire local sum before later subtracting a large term;
    its low component may become the whole observable after cancellation.
    """
    value=float(value);i=0
    for other in partials:
        if abs(value)<abs(other):value,other=other,value
        high=value+other;low=other-(high-value)
        if low:partials[i]=low;i+=1
        value=high
    partials[i:]=[value]


def _add_positive(scaled,value):
    """Accumulate nonnegative powers without an overflowing sum or tiny /N."""
    scale,parts=scaled
    if value>scale:
        ratio=scale/value
        parts[:]=[part*ratio for part in parts]
        scale=value;scaled[0]=scale
    if scale:_add_partial(parts,value/scale)


def _measurement(spins,codes,bond_ids,kernels,plan):
    count=len(codes);values=plan['moment_values'];offsets=plan['moment_offsets']
    coefficients=np.asarray(plan.get('order_phases',np.ones(len(spins))),complex)
    local=values[np.arange(len(spins)),spins]+offsets
    bond_terms=plan.get('bond_corrections') or []
    moment_parts=[];ordered_real=[];ordered_imag=[];integral=[]
    for site,digit in enumerate(spins):
        _add_partial(moment_parts,values[site,digit])
        for value in (offsets[site],values[site,digit]):
            z=coefficients[site]*value
            _add_partial(ordered_real,z.real);_add_partial(ordered_imag,z.imag)
    if bond_terms:
        state=spins.copy()
        by_site=[[] for _ in range(len(spins))]
        compiled_bonds=[]
        for idx,rec in enumerate(bond_terms):
            anchor=int(rec['anchor']);bs=tuple(int(s) for s in rec['sites'])
            diag=np.asarray(rec['diag'],float)
            compiled_bonds.append((anchor,bs,diag))
            for s in bs:by_site[s].append(idx)
            val=float(diag[state[bs[0]]] if len(bs)==1 else diag[state[bs[0]],state[bs[1]]])
            local[anchor]+=val
            _add_partial(moment_parts,val);z=coefficients[anchor]*val
            _add_partial(ordered_real,z.real);_add_partial(ordered_imag,z.imag)
    divisor=max(1,count);averages=[[0.,[]] for _ in range(5)]
    for vertex in range(divisor):
        moment=math.fsum(moment_parts)
        ordered=complex(math.fsum(ordered_real),math.fsum(ordered_imag))
        # Carry the low residual into the imaginary-time sum too. Rounding
        # each vertex's total first would make this depend on the trace cut.
        for part in moment_parts:_add_partial(integral,part)
        for accumulator,value in zip(averages,(moment**2,moment**4,abs(moment),abs(ordered)**2,abs(ordered)**4)):
            _add_positive(accumulator,value)
        if count:
            if bond_terms:
                changed=[];affected=set()
                for leg,site in enumerate(kernels[bond_ids[vertex]]['sites']):
                    old=int(codes[vertex,leg]);new=int(codes[vertex,2+leg])
                    if old!=new:
                        changed.append((site,old,new));affected.update(by_site[site])
                for bidx in affected:
                    anchor,bs,diag=compiled_bonds[bidx]
                    old_v=float(diag[state[bs[0]]] if len(bs)==1 else diag[state[bs[0]],state[bs[1]]])
                    _add_partial(moment_parts,-old_v);z=coefficients[anchor]*(-old_v)
                    _add_partial(ordered_real,z.real);_add_partial(ordered_imag,z.imag)
                for site,old,new in changed:
                    state[site]=new
                    for value in (-values[site,old],values[site,new]):
                        _add_partial(moment_parts,value);z=coefficients[site]*value
                        _add_partial(ordered_real,z.real);_add_partial(ordered_imag,z.imag)
                for bidx in affected:
                    anchor,bs,diag=compiled_bonds[bidx]
                    new_v=float(diag[state[bs[0]]] if len(bs)==1 else diag[state[bs[0]],state[bs[1]]])
                    _add_partial(moment_parts,new_v);z=coefficients[anchor]*new_v
                    _add_partial(ordered_real,z.real);_add_partial(ordered_imag,z.imag)
            else:
                for leg,site in enumerate(kernels[bond_ids[vertex]]['sites']):
                    # Add new and -old separately: their rounded difference may
                    # already have lost a physically represented small term.
                    for value in (-values[site,codes[vertex,leg]],values[site,codes[vertex,2+leg]]):
                        _add_partial(moment_parts,value);z=coefficients[site]*value
                        _add_partial(ordered_real,z.real);_add_partial(ordered_imag,z.imag)
    mean=math.fsum(integral)/divisor
    square,fourth,absolute,order2,order4=(scale*(math.fsum(parts)/divisor) for scale,parts in averages)
    beta=plan['beta'];kubo=beta*((count/(count+1))*mean**2+square/(count+1)) if count else beta*square
    return [count,count*count,mean,square,fourth,absolute,kubo,order2,order4,
            *[local[i]*local[j] for i,j in plan.get('correlation_pairs',[])]]


def constant_columns(plan):
    """Prove constants from local spectra, never from a frozen sampled chain."""
    values=np.asarray(plan['moment_values']);offsets=np.asarray(plan['moment_offsets'])
    physical=values+offsets[:,None];active=np.flatnonzero(np.any(values!=values[:,:1],axis=1))
    constant={0,1} if not plan['kernels'] else set()
    if len(active)==0:constant.update(range(2,9))
    conserved=True
    for kernel in plan['kernels']:
        dims=kernel['dimensions'];sites=kernel['sites']
        moments=[math.fsum(values[i,digit] for i,digit in zip(sites,state))
                 for state in itertools.product(*(range(d) for d in dims))]
        for row,col in zip(*np.nonzero(kernel['matrix'])):
            if moments[row]!=moments[col]:conserved=False;break
    if len(active)==1:
        site=int(active[0]);other=math.fsum(values[i,0] for i in range(len(values)) if i!=site)
        possible=values[site]+other
        if np.all(abs(possible)==abs(possible[0])):
            constant.update((3,4,5))
            if conserved:constant.add(6)
        phases=plan['order_phases']
        base=complex_fsum(itertools.chain(phases*offsets,
            (phases[i]*values[i,0] for i in range(len(values)) if i!=site)))
        magnitude=abs(base+phases[site]*values[site])
        if np.all(magnitude==magnitude[0]):constant.update((7,8))
    for column,(i,j) in enumerate(plan['correlation_pairs'],9):
        possible=physical[i]**2 if i==j else physical[i][:,None]*physical[j][None,:]
        if np.all(possible==possible.flat[0]):constant.add(column)
    return constant


def sample_multilevel_chain(plan,beta,*,burn_in,sweeps,interval,seed,checkpoint=None):
    rng=np.random.default_rng(seed);n=plan['site_count'];d=plan['local_dimension']
    kernels=plan['kernels'];capacity=plan['string_length'];nbonds=len(kernels)
    if any(k['dimensions']!=[d]*len(k['sites']) for k in kernels):
        raise ValueError('this SSE sampler requires one uniform explicit local dimension')
    spins=rng.integers(d,size=n,dtype=np.int64)
    string=np.full(capacity,-1,np.int64);outputs=np.zeros(capacity,np.int64)
    # Reuse identical local scattering tables across translated bonds. Cache
    # exhaustion only disables memoization; it never truncates the Markov chain.
    signatures={};ids=[]
    for k in kernels:
        key=(tuple(k['dimensions']),tuple(tuple(row) for row in k['charges']),np.asarray(k['matrix']).tobytes())
        if key not in signatures:signatures[key]=len(signatures)
        ids.append(signatures[key])
    cache={};max_entries=int(plan.get('scattering_cache_budget_bytes',0))//4096
    samples=[];order=0;max_order=0;visits=0;bounces=0;offdiagonal=0;digit_visits=np.zeros(d,np.int64)
    measured_plan={**plan,'beta':beta}
    start=0
    saved=checkpoint.load() if checkpoint else None
    if saved is not None:
        from quantum.sse_runtime import validate_chain_state
        validate_chain_state(saved,plan,burn_in,sweeps,interval,9+len(plan.get('correlation_pairs',[])))
        spins,string,outputs=saved['spins'],saved['string'],saved['outputs']
        samples=saved['samples'].tolist();rng.bit_generator.state=saved['rng'];start=saved['next_sweep']
        order=saved['expansion_order'];max_order=saved['max_order'];visits=saved['visits']
        bounces=saved['bounces'];offdiagonal=saved['offdiagonal'];digit_visits=saved['digit_visits']
        for kind,intermediate in saved['cache_keys']:
            cache[(kind,tuple(intermediate))]=scattering_options(kernels[ids.index(kind)],intermediate)
    for sweep in range(start,burn_in+sweeps):
        state=spins.copy()
        for position in range(capacity):
            bond=int(string[position])
            if bond<0:
                if not nbonds:continue
                candidate=int(rng.integers(nbonds));kernel=kernels[candidate]
                initial=_index([state[i] for i in kernel['sites']],kernel['dimensions'])
                diagonal=kernel['matrix'][initial,initial]
                if rng.random()*(capacity-order)<beta*nbonds*diagonal:
                    string[position]=candidate;outputs[position]=initial;order+=1
            else:
                kernel=kernels[bond];initial=_index([state[i] for i in kernel['sites']],kernel['dimensions'])
                if initial==outputs[position]:
                    diagonal=kernel['matrix'][initial,initial]
                    if rng.random()*beta*nbonds*diagonal<capacity-order+1:string[position]=-1;order-=1
                else:
                    for site,digit in zip(kernel['sites'],_digits(outputs[position],kernel['dimensions'])):state[site]=digit
                    offdiagonal+=1
        if not np.array_equal(state,spins):raise RuntimeError('multilevel diagonal update broke the trace')
        positions,codes,links,first,active=_linked(spins,string,outputs,kernels)
        bond_ids=string[positions]
        if len(active) and d>1:
            for _ in range(plan['loop_updates']):
                start=int(active[rng.integers(len(active))]);entrance=start
                initial_digit=int(codes[start//4,start%4]);new=int(rng.integers(d-1))
                if new>=initial_digit:new+=1
                while True:
                    vertex,leg=divmod(entrance,4);intermediate=codes[vertex].tolist()
                    if intermediate[leg]==new:raise RuntimeError('worm carried an empty defect')
                    intermediate[leg]=new;bond=int(bond_ids[vertex]);key=(ids[bond],tuple(intermediate))
                    options=cache.get(key)
                    if options is None:
                        options=scattering_options(kernels[bond],intermediate)
                        if len(cache)<max_entries:cache[key]=options
                    threshold=rng.random();cumulative=0.;choice=options[-1]
                    for option in options:
                        cumulative+=option['probability']
                        if threshold<cumulative:choice=option;break
                    codes[vertex]=intermediate;codes[vertex,choice['leg']]=choice['digit']
                    visits+=1;bounces+=choice['leg']==leg
                    exit_leg=4*vertex+choice['leg'];new=choice['digit']
                    if exit_leg==start:
                        if new!=initial_digit:raise RuntimeError('worm did not restore its source charge')
                        break
                    entrance=int(links[exit_leg])
                    if entrance==start:
                        if new!=codes[start//4,start%4]:raise RuntimeError('worm closed with incompatible source digit')
                        break
        for site in range(n):
            spins[site]=rng.integers(d) if first[site]<0 else codes[first[site]//4,first[site]%4]
        for vertex,position in enumerate(positions):
            kernel=kernels[bond_ids[vertex]]
            if vertex_weight(kernel,codes[vertex])<=0:raise RuntimeError('multilevel worm generated a forbidden vertex')
            outputs[position]=_index(codes[vertex,2:2+len(kernel['sites'])],kernel['dimensions'])
        for leg in active:
            partner=links[leg]
            if codes[leg//4,leg%4]!=codes[partner//4,partner%4]:raise RuntimeError('multilevel worm left an open defect')
        max_order=max(max_order,order)
        if sweep>=burn_in and (sweep-burn_in)%interval==0:
            samples.append(_measurement(spins,codes,bond_ids,kernels,measured_plan))
            digit_visits+=np.bincount(spins,minlength=d)
        if checkpoint and ((sweep+1)%checkpoint.interval==0 or sweep+1==burn_in+sweeps):
            checkpoint.save({'next_sweep':sweep+1,'rng':rng.bit_generator.state,
                'spins':spins,'string':string,'outputs':outputs,
                'samples':np.asarray(samples,float).reshape(-1,9+len(plan.get('correlation_pairs',[]))),
                'expansion_order':order,'max_order':max_order,'visits':visits,'bounces':bounces,
                'offdiagonal':offdiagonal,'digit_visits':digit_visits,
                'cache_keys':[[key[0],list(key[1])] for key in cache]})
    return np.asarray(samples,float),{'seed':seed,'maximum_expansion_order':max_order,'string_length':capacity,
        'offdiagonal_visits':offdiagonal,'loop_vertex_visits':visits,'loop_bounces':bounces,'clusters':0,
        'trace_verified':True,'local_digit_visits':digit_visits.tolist(),'scattering_cache_entries':len(cache),
        'scattering_cache_budget_bytes':max_entries*4096}
