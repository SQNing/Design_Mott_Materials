"""Full reachable operator actions and properties of selected ED states."""
from dataclasses import dataclass,replace
import math
import numpy as np
from scipy import sparse
from quantum.ed_sectors import state_powers
from quantum.finite_groups import check_memory
from quantum.eigenstate_analysis import StateOperator
from research.contracts import restore_complex,json_safe


@dataclass
class ReachableAction:
    codes: np.ndarray
    matrix: object
    source_codes: np.ndarray
    estimated_bytes: int

    def __post_init__(self):
        positions=np.searchsorted(self.source_codes,self.codes)
        valid=positions<len(self.source_codes)
        positions=np.minimum(positions,len(self.source_codes)-1)
        valid &= self.source_codes[positions]==self.codes
        self.inside=np.flatnonzero(valid);self.outside=np.flatnonzero(~valid)
        self.positions=positions[valid]

    def projected(self,vector):
        acted=self.matrix@vector
        result=np.zeros((len(self.source_codes),)+vector.shape[1:],complex)
        result[self.positions]=acted[self.inside]
        return result

    def outside_norm(self,vector):
        return float(np.linalg.norm((self.matrix@vector)[self.outside]))


def reachable_action(terms,states,codes,d,memory_mb):
    """O P as a rectangular sparse matrix, including every destination state."""
    size,n=states.shape
    nonzeros=sum(int(np.max(np.count_nonzero(matrix,axis=0),initial=0))*size for _,matrix in terms)
    code_bytes=64+4*((int(math.ceil(n*math.log2(d)))+29)//30)
    estimate=int((256+4*code_bytes)*nonzeros+(256+8*n)*size+sum(m.nbytes for _,m in terms))
    check_memory(estimate,memory_mb,"reachable operator action")
    powers=state_powers(n,d);destinations=[];columns=[];values=[]
    for sites,matrix in terms:
        local=np.zeros(size,int)
        for site in sites:local=local*d+states[:,site]
        for r,c in zip(*np.nonzero(matrix)):
            selected=np.flatnonzero(local==c)
            if not len(selected):continue
            delta=0;a=int(r);b=int(c)
            for site in reversed(sites):
                delta+=(a%d-b%d)*int(powers[site]);a//=d;b//=d
            destinations.append(codes[selected]+delta);columns.append(selected)
            values.append(np.full(len(selected),matrix[r,c],complex))
    if destinations:
        dest=np.concatenate(destinations);unique=np.unique(dest)
        rows=np.searchsorted(unique,dest)
        matrix=sparse.csr_matrix((np.concatenate(values),(rows,np.concatenate(columns))),shape=(len(unique),size))
        matrix.sum_duplicates();matrix.eliminate_zeros()
        active=np.flatnonzero(np.diff(matrix.indptr))
        unique=unique[active];matrix=matrix[active]
    else:
        unique=np.array([],dtype=codes.dtype);matrix=sparse.csr_matrix((0,size),dtype=complex)
    return ReachableAction(unique,matrix,codes,estimate)


def permutation_action(states,codes,d,sites,memory_mb):
    n=states.shape[1];size=len(states)
    estimate=(512+32*n)*size
    check_memory(estimate,memory_mb,"reachable permutation action")
    destinations=states[:,np.argsort(sites)]@state_powers(n,d)
    unique=np.unique(destinations)
    matrix=sparse.csr_matrix((np.ones(size),(np.searchsorted(unique,destinations),np.arange(size))),shape=(len(unique),size))
    return ReachableAction(unique,matrix,codes,estimate)


def selected_entanglement(states,vector,cut,d,memory_mb):
    n=states.shape[1]
    if (not isinstance(cut,(list,tuple)) or not cut or len(cut)>=n or
        any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<n for i in cut) or len(set(cut))!=len(cut)):
        raise ValueError("entanglement_cut must be a nonempty proper subset of sites")
    check_memory(512*len(states)*n,memory_mb,"selected Schmidt index workspace")
    complement=[i for i in range(n) if i not in cut]
    left,a=np.unique(states[:,cut],axis=0,return_inverse=True)
    right,b=np.unique(states[:,complement],axis=0,return_inverse=True)
    check_memory(128*len(left)*len(right)+512*len(states)*n,memory_mb,"selected Schmidt matrix workspace")
    amplitude=np.zeros((len(left),len(right)),complex);amplitude[a,b]=vector
    singular=np.linalg.svd(amplitude,compute_uv=False);p=abs(singular)**2
    nz=p>0
    return {'cut':list(cut),'complement':complement,'von_neumann_entropy':float(-np.sum(p[nz]*np.log2(p[nz]))),
        'schmidt_probabilities':p.tolist(),'entropy_base':2,
        'definition':'bipartite entropy of the returned pure eigenstate, using its full selected-basis amplitudes'}


def prepare_sector_operators(model,operators,states,codes,options,memory_mb,*,spin_context=None):
    from quantum.eigenstate_operators import retained_state_operators,retained_charge_workspace
    charge_workspace=retained_charge_workspace(model,options,operators.site_count,
        operators.local_dimension,operators.basis_count)
    check_memory(charge_workspace,memory_mb,'dressed eigenstate charge workspace')
    actions=[];remaining=memory_mb-charge_workspace/1024**2
    def local_factory(terms):
        nonlocal remaining
        action=reachable_action(terms,states,codes,operators.local_dimension,remaining)
        remaining-=action.estimated_bytes/1024**2;actions.append(action)
        return action.projected,action.outside_norm
    def permutation_factory(sites):
        nonlocal remaining
        action=permutation_action(states,codes,operators.local_dimension,sites,remaining)
        remaining-=action.estimated_bytes/1024**2;actions.append(action)
        return action.projected,action.outside_norm
    result=retained_state_operators(model,operators,options,
        local_action_factory=local_factory,permutation_action_factory=permutation_factory)
    if spin_context is not None:
        from quantum.ed_sectors import spin_digit_data
        from quantum.eigenstate_analysis import canonical_local_supports,normalized_support_norm
        _,spin=spin_context;n=operators.site_count;d,m,up,_=spin_digit_data(spin)
        plus=np.diag(up[:-1],-1);axes=[(plus+plus.T)/2,(plus-plus.T)/(2j),np.diag(m)]
        diagnostic=canonical_local_supports(operators.terms,d);hnorm=normalized_support_norm(diagnostic,d)
        errors=[]
        for axis in axes:
            commutators=[]
            for sites,h in diagnostic:
                charge=axis if len(sites)==1 else np.kron(axis,np.eye(d))+np.kron(np.eye(d),axis)
                commutators.append((sites,h@charge-charge@h))
            errors.append(normalized_support_norm(commutators,d)/max(hnorm*n*spin,np.finfo(float).tiny))
        tol=options['tolerance']
        common={'scope':'full_cluster','method':'complete-local-support-spin-component-commutators','tolerance':tol}
        sz_terms=[((i,),axes[2]) for i in range(n)]
        apply,outside=local_factory(sz_terms)
        sz=StateOperator('total_sz','hermitian',apply,n*spin,
            {**common,'status':'conserved' if errors[2]<=tol else 'not_conserved','relative_error':errors[2]},
            {'definition':'sum of explicitly specified physical Sz','units':'hbar'},outside_norm=outside)
        check_memory(128*n*n*d**4,remaining,'total spin squared local terms')
        dot=2*sum(np.kron(axis,axis) for axis in axes)
        terms=[((0,),n*spin*(spin+1)*np.eye(d))]+[((i,j),dot) for i in range(n) for j in range(i+1,n)]
        apply,outside=local_factory(terms)
        s2=StateOperator('total_spin_squared','hermitian',apply,n*spin*(n*spin+1),
            {**common,'status':'conserved' if max(errors)<=tol else 'not_verified','relative_component_errors':errors},
            {'definition':'total spin squared including full outside-sector action','units':'hbar^2','spin_casimir':True},outside_norm=outside)
        result=[s2,sz]+result
    return result,charge_workspace+sum(a.estimated_bytes for a in actions),max((len(a.codes) for a in actions),default=len(codes))


def project_state_operators(operators,q):
    """Restrict return coordinates while retaining charge and irrep leakage."""
    result=[]
    for operator in operators:
        def apply(vector,op=operator):return np.asarray(q.conj().T@op.apply(q@vector))
        def outside(vector,op=operator):
            lifted=q@vector;acted=op.apply(lifted)
            residual=acted-q@(q.conj().T@acted)
            external=op.outside_norm(lifted) if op.outside_norm else 0.
            return float(np.hypot(np.linalg.norm(residual),external))
        result.append(replace(operator,apply=apply,outside_norm=outside))
    return result


def measure_selected_physical(plan,states,codes,vector,d,memory_mb):
    if plan is None:return None
    from common.physical_observables import query_matrix,summarize_physical_measurements
    values=[]
    for query in plan['queries']:
        action=reachable_action([(tuple(query['sites']),query_matrix(query))],states,codes,d,memory_mb)
        values.append(np.vdot(vector,action.projected(vector)))
    return summarize_physical_measurements(plan,values,state='returned pure eigenstate; full operator action across sectors')


def transition_options(raw,operators,memory_mb):
    if raw is None:return None
    if not isinstance(raw,dict) or set(raw)-{'operators','targets','source_states'}:
        raise ValueError('eigenstate_transitions requires operators, targets and optional source_states')
    n,d=operators.site_count,operators.local_dimension
    names=set();parsed=[];resident=0
    records=raw.get('operators')
    if not isinstance(records,list) or not records:raise ValueError('transition operators must be a nonempty list')
    for record in records:
        if not isinstance(record,dict) or set(record)!={'name','terms'} or not isinstance(record['name'],str) or not record['name'] or record['name'] in names:
            raise ValueError('transition operators require unique name and terms')
        names.add(record['name']);terms=[]
        if not isinstance(record['terms'],list) or not record['terms']:raise ValueError('transition operator terms must be nonempty')
        for term in record['terms']:
            if not isinstance(term,dict) or set(term)!={'sites','matrix'}:raise ValueError('transition term requires sites and matrix')
            sites=term['sites']
            if not isinstance(sites,(list,tuple)) or not sites or len(set(sites))!=len(sites) or any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<n for i in sites):
                raise ValueError('transition sites must be distinct valid cluster site indices')
            dim=d**len(sites);resident+=128*dim**2
            check_memory(resident,memory_mb,'transition input matrices')
            matrix=np.asarray(restore_complex(term['matrix']),complex)
            if matrix.shape!=(dim,dim) or not np.all(np.isfinite(matrix)):raise ValueError('transition matrix shape or entries invalid')
            terms.append((tuple(sites),matrix))
        parsed.append({'name':record['name'],'terms':terms})
    if not parsed:raise ValueError('eigenstate_transitions requires nonempty operators')
    targets=raw.get('targets');names=set()
    if not isinstance(targets,list) or not targets:raise ValueError('eigenstate_transitions requires nonempty targets')
    for target in targets:
        if not isinstance(target,dict) or set(target)-{'name','charge_sectors','symmetry_sector','eigenvalues','max_dimension'}:
            raise ValueError('transition targets require name and charge/symmetry/eigenvalue settings')
        name=target.get('name')
        if not isinstance(name,str) or not name or name in names:raise ValueError('transition target names must be nonempty and unique')
        names.add(name)
    selected=raw.get('source_states')
    if selected is not None and (not isinstance(selected,list) or not selected or len(set(selected))!=len(selected) or any(isinstance(i,bool) or not isinstance(i,int) or i<0 for i in selected)):
        raise ValueError('transition source_states must be unique nonnegative eigenstate indices')
    return {'operators':parsed,'targets':targets,'source_states':selected,'estimated_bytes':resident}


def evaluate_transitions(model,request,operators,prepared,records,memory_mb,*,source_converged=True):
    """Lehmann matrix elements into explicitly requested target spaces."""
    from quantum.product_sectors import solve_product_ed
    plan=prepared['transitions'];indices=plan['source_states']
    if not source_converged or not records:
        return {'schema_version':'eigenstate-transitions/v1','status':'inconclusive',
            'source_state_indices':indices,'operators':[],
            'blocker':'source eigensolver did not converge to the requested states; see source blocks and numerical_issue'}
    indices=list(range(len(records))) if indices is None else indices
    if any(i>=len(records) for i in indices):raise ValueError('transition source state index exceeds returned spectrum')
    codes=prepared['codes'];states=prepared['states'];d=operators.local_dimension
    source=np.column_stack([records[i]['_vector'] for i in indices])
    source_energies=np.asarray([records[i]['energy'] for i in indices])
    sources_centered=np.asarray([records[i]['centered_energy'] for i in indices])
    source_offset=prepared['energy_offset']
    output=[];targets=[];ok=True
    for target in plan['targets']:
        settings={k:v for k,v in request.items() if k in {'supercell_shape','boundary','tolerance','maxiter','seed'}}
        settings.update({k:v for k,v in target.items() if k!='name'})
        settings.setdefault('eigenvalues','all');settings['max_memory_mb']=memory_mb
        calculated=solve_product_ed(model,settings,operators=operators,_return_state_data=True,
            spin_context=prepared.get('spin_context'))
        data=calculated.pop('_state_data');ok &= calculated['converged']
        targets.append((target['name'],calculated,data))
        memory_mb-=data['estimated_retained_bytes']/1024**2
        check_memory(1,memory_mb,'resident transition target vectors')
    for record in plan['operators']:
        action=reachable_action(record['terms'],states,codes,d,memory_mb)
        check_memory(action.estimated_bytes+128*(len(action.codes)+len(codes))*len(indices),memory_mb,'transition acted vectors')
        acted=np.asarray(action.matrix@source)
        total=np.sum(abs(acted)**2,axis=0).real
        scales=np.max(abs(acted),axis=0,initial=0.)
        scales=np.where(scales>0,scales,1.)
        scaled_total=np.sum(abs(acted/scales)**2,axis=0)
        rows=[]
        for name,result,data in targets:
            target_codes=data['codes'];vectors=data['vectors']
            output_bytes=1024*vectors.shape[1]*len(indices)+16384*vectors.shape[1]
            work_bytes=128*(len(target_codes)+len(action.codes)+vectors.shape[1])*len(indices)
            check_memory(action.estimated_bytes+work_bytes+output_bytes,memory_mb,'transition matrix elements and output')
            positions=np.searchsorted(target_codes,action.codes);valid=positions<len(target_codes)
            positions=np.minimum(positions,len(target_codes)-1);valid &= target_codes[positions]==action.codes
            # Each full reachable row is retained, even when the requested target
            # has no overlap with it. Missing weight is an explicit norm residual.
            embedded=np.zeros((len(target_codes),len(indices)),complex)
            embedded[positions[valid]]=acted[valid]
            amplitudes=vectors.conj().T@embedded
            projection=vectors@amplitudes
            residual=embedded-projection
            unresolved=np.sum(abs(residual)**2,axis=0)+np.sum(abs(acted[~valid])**2,axis=0)
            scaled_unresolved=np.sum(abs(residual/scales)**2,axis=0)+np.sum(abs(acted[~valid]/scales)**2,axis=0)
            relative_unresolved=np.sqrt(scaled_unresolved/np.where(scaled_total>0,scaled_total,1.))
            weights=abs(amplitudes)**2;resolved=weights.sum(axis=0)
            target_centered=np.asarray(data['centered_energies'])
            gaps=target_centered[:,None]-sources_centered[None,:]+(data['energy_offset']-source_offset)
            rows.append({'target':name,'target_state_labels':result['state_labels'],
                'target_spectrum_complete':result['spectrum_complete'],'target_spectrum_scope':result['spectrum_scope'],
                'matrix_elements':json_safe(amplitudes),'weights':weights.tolist(),'energy_differences':gaps.tolist(),
                'resolved_strength':resolved.tolist(),'unresolved_strength':unresolved.tolist(),
                'relative_unresolved_norm':relative_unresolved.tolist(),'relative_norm_tolerance':1e-8,
                'full_operator_weight_resolved':bool(result['converged'] and np.max(relative_unresolved,initial=0)<=1e-8)})
            memory_mb-=output_bytes/1024**2
        output.append({'name':record['name'],'total_strength':total.tolist(),'targets':rows})
    return {'schema_version':'eigenstate-transitions/v1','status':'ok' if ok else 'inconclusive',
        'source_state_indices':indices,'source_energies':source_energies.tolist(),'operators':output,
        'layout':'target eigenstate, source eigenstate','definition':'<target|O|source>; weights are absolute squares',
        'limitations':['Each target is reported separately; overlapping target spaces must not have their weights added.',
            'Unresolved strength includes other sectors and omitted target eigenstates; it is not set to zero by projection.',
            'Matrix elements depend on eigenstate phases and degenerate-space basis; summed weights over a complete degenerate subspace are invariant.']}
