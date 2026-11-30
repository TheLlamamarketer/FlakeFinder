import numpy as np
from scipy.ndimage import correlate1d
from numba import set_num_threads,get_num_threads
from autofocus import *

def main():
    set_num_threads(min(4,get_num_threads()))
    rng=np.random.default_rng(42); image=rng.normal(size=(67,133)).astype(np.float32)
    g,g2=generate_LoG_kernel(4)
    ref=correlate1d(correlate1d(image,g2,axis=0,mode='mirror'),g,axis=1,mode='mirror')+correlate1d(correlate1d(image,g,axis=0,mode='mirror'),g2,axis=1,mode='mirror')
    response=convolve_LoG(image,g,g2)
    np.testing.assert_allclose(response,ref,atol=2e-7,rtol=2e-5)
    np.testing.assert_allclose(focus_score_LoG(image,g,g2),np.mean(response.astype(float)**2),rtol=1e-6)
    z=np.array([610.,613.,617.,618.,620.,621.,624.,630.]); b=blur_function(2.5,z,619.3,.09)
    np.testing.assert_allclose(fit_optical_blur(z,b),[2.5,.09,619.3],rtol=1e-10)
    x=np.arange(60); p=2+10*edge_response(x,29.3,2.5)
    np.testing.assert_allclose(fit_edge_profile(x,p)[:4],[29.3,2.5,2,10],atol=1e-6)
    w=5.; scores=2+10*physical_focus(z,619.3,w)
    peak,B,A,u,res=fit_focus(z,scores,w); np.testing.assert_allclose([peak,B,A],[619.3,2,10],atol=1e-4)
    assert np.isfinite(focus_uncertainty(z,scores,peak,w,np.ones_like(z)))
    print('All numerical smoke tests passed.')
if __name__=='__main__': main()
