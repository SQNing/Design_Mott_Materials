"""Charge-ergodic symmetric proposals for finite physical spin multiplets.

This module is imported only inside the optional NetKet environment. A
connected chain of proposal edges is independent of the physical bonds;
uniform redistribution at fixed pair sum reaches every fixed-Sz product
state, including changes of the level populations for spin greater than 1/2.
"""
import jax
import jax.numpy as jnp
from netket.sampler.rules import MetropolisRule


class SpinRedistributionRule(MetropolisRule):
    local_dimension: int

    def __init__(self,local_dimension):
        self.local_dimension=int(local_dimension)

    def transition(self,sampler,machine,parameters,state,key,sigma):
        batch,n=sigma.shape
        if n==1:
            return sigma,None
        edge_key,value_key=jax.random.split(key)
        i=jax.random.randint(edge_key,(batch,),0,n-1)
        j=i+1
        rows=jnp.arange(batch)
        d=self.local_dimension
        total=((sigma[rows,i]+sigma[rows,j]+2*(d-1))/2).astype(jnp.int32)
        low=jnp.maximum(0,total-(d-1))
        high=jnp.minimum(d-1,total)
        left=jax.random.randint(value_key,(batch,),low,high+1)
        right=total-left
        proposal=sigma.at[rows,i].set((2*left-(d-1)).astype(sigma.dtype))
        proposal=proposal.at[rows,j].set((2*right-(d-1)).astype(sigma.dtype))
        # Both directions have exactly the same allowed pair-sum outcomes.
        return proposal,None
