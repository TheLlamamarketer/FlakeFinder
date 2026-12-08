"""Signed camera-normal components and joint through-focus interpolation."""

import numpy as np
from scipy.interpolate import PchipInterpolator,interp1d

from flakefinder.optics.defocus_estimation import EmpiricalModel,match_curve


NAMES = ("+X", "-X", "+Y", "-Y")
COMPONENTS = ("I0", "U", "V", "Q")
CARDINAL = np.array([[1.,0.],[-1.,0.],[0.,1.],[0.,-1.]])


def direction_bins(normals):
    """Camera X increases right and camera Y increases down."""
    normals = np.asarray(normals,float)
    if normals.ndim != 2 or normals.shape[1] != 2 or not np.isfinite(normals).all() or np.any(
            np.linalg.norm(normals,axis=1)==0):
        raise ValueError("Supply finite nonzero 2D outward normals")
    return np.argmax(normals@CARDINAL.T,axis=1)


def camera_normal_geometry(matrix,normals):
    """Return physical edge normals and physical distance per camera normal pixel."""
    directions = np.asarray(normals,float)
    directions = directions/np.linalg.norm(directions,axis=1,keepdims=True)
    covectors = np.linalg.solve(np.asarray(matrix,float).T,directions.T).T
    inverse_pitch = np.linalg.norm(covectors,axis=1)
    return covectors/inverse_pitch[:,None],1/inverse_pitch


def components(profiles, bins):
    """Convert (Z, edge, distance, channel) intensities to I0, U, V, Q."""
    if set(bins)!=set(range(4)):
        raise ValueError("All four signed orientations are needed")
    xp,xn,yp,yn = [np.mean(profiles[:,bins==i],axis=1) for i in range(4)]
    return np.stack(((xp+xn+yp+yn)/4,(xp-xn)/2,(yp-yn)/2,(xp+xn-yp-yn)/4),axis=1)


def angular_weights(alpha):
    a = np.asarray(alpha,float)
    return np.stack((np.ones_like(a),np.cos(a),np.sin(a),np.cos(2*a)),axis=-1)


class DirectionalModel:
    """Interpolate angular components with one shared physical Z coordinate."""
    def __init__(self,x,z,profiles,bins):
        z = np.asarray(z,float)
        if len(z)<3 or np.any(np.diff(z)<=0):
            raise ValueError("Use at least three increasing measured heights")
        self._initialize(x, z, components(np.asarray(profiles), np.asarray(bins)), "cardinal")

    def _initialize(self, x, z, coefficients, basis):
        self.x = np.asarray(x, float)
        self.z = z
        self.basis = basis
        self.curve = PchipInterpolator(z, coefficients, axis=0, extrapolate=False)

    @classmethod
    def from_angles(cls, x, z, profiles, angles, *, basis):
        """Fit camera-normal angles measured from the registered image geometry."""
        z = np.asarray(z, float)
        profiles = np.asarray(profiles, float)
        design = angular_design(angles, basis)
        if (len(z) < 3 or profiles.ndim != 4 or profiles.shape[:3] != (len(z), len(design), len(x))
                or not np.isfinite(profiles).all()):
            raise ValueError("Require calibrated (Z, edge, distance, channel) samples")
        coefficients, _, rank, _ = np.linalg.lstsq(
            design, profiles.transpose(1, 0, 2, 3).reshape(len(design), -1), rcond=None)
        if rank != design.shape[1]:
            raise ValueError("The camera normals cannot constrain the selected basis")
        result = cls.__new__(cls)
        fitted = coefficients.reshape((design.shape[1], len(z), *profiles.shape[2:])).swapaxes(0, 1)
        result._initialize(x, z, fitted, basis)
        return result

    def predict(self,z,alpha,*,directional=True):
        weights = angular_design(alpha, self.basis)
        if not directional:
            weights[...,1:] = 0.
        return np.einsum("...kxc,ek->...exc",self.curve(z),weights)

    def estimate(self,observed,alpha,*,directional=True,noise=None):
        # All edges contribute to one loss over Z. Registration is applied
        # upstream to the whole frame. The matcher cannot re-center fringes.
        library = EmpiricalModel(self.x,self.z,self.predict(self.z,alpha,directional=directional))
        return library.estimate(observed,shift_limit_px=0,noise_dn=noise)

    def joint_matcher(self,alpha,pitch,*,directional=True,limit_px=.45,step_um=.04):
        """Build a bounded search over one image XY translation and one Z."""
        angles = np.asarray(alpha,float)
        pitch = np.asarray(pitch,float)
        if (pitch.shape!=angles.shape or np.any(pitch<=0) or not np.isfinite(pitch).all()
                or not np.isfinite(angles).all() or step_um<=0 or limit_px<=0):
            raise ValueError("Require one angle and positive normal pitch for each edge")
        z = np.linspace(self.z[0],self.z[-1],int(np.ceil(np.ptp(self.z)/step_um))+1)
        t = np.array([0.,-limit_px,limit_px])
        shifts = np.stack(np.meshgrid(t,t),axis=-1).reshape(-1,2)
        normal = np.stack((np.cos(angles),np.sin(angles)),axis=1)*pitch[:,None]
        offsets = shifts@normal.T
        margin = abs(offsets).max()
        interior = (self.x>=self.x[0]+margin)&(self.x<=self.x[-1]-margin)
        x = self.x[interior]
        if len(x)<5:
            raise ValueError("Too little support for the requested image translation")
        predicted = self.predict(z,angles,directional=directional)
        searches = [interp1d(self.x,predicted[:,e],axis=1,assume_sorted=True) for e in range(len(angles))]
        library = np.array([np.stack([f(x-d) for f,d in zip(searches,row,strict=True)],axis=1)
                            for row in offsets],dtype=np.float32)

        def estimate(observed,noise=None):
            query = np.asarray(observed,np.float32)
            if query.shape!=predicted.shape[1:] or not np.isfinite(query).all():
                raise ValueError("The query must match the common edge, distance and channel grid")
            delta = library-query[:,interior,:]
            losses = np.mean(delta**2,axis=(2,3,4))
            choice = np.argmin(losses,axis=0)
            i,result = match_curve(z,losses[choice,np.arange(len(z))],noise)
            return dict(result,xy_correction_px=shifts[choice[i]].tolist())

        return estimate


def angular_design(alpha, model):
    """Camera-frame angular basis with an off-axis quadrature when constrained."""
    alpha = np.asarray(alpha,float)
    if model == "pooled":
        return np.ones((len(alpha),1))
    basis = angular_weights(alpha)
    if model == "first-harmonic":
        return basis[:,:3]
    if model == "quadrature":
        return np.column_stack((basis,np.sin(2*alpha)))
    if model != "cardinal":
        raise ValueError(f"Unknown angular basis: {model}")
    return basis


def angular_holdout(alpha, values, groups):
    """Compare shape fits on complete held-out orientations, including all their edges."""
    alpha, values, groups = np.asarray(alpha,float), np.asarray(values,float), np.asarray(groups)
    labels = np.unique(groups)
    if len(labels)<5 or len(alpha)!=len(values) or len(alpha)!=len(groups):
        raise ValueError("Need five measured orientations and aligned profiles")
    results = {}
    for model in ("pooled","cardinal","quadrature"):
        design = angular_design(alpha,model)
        predictions = np.empty_like(values)
        for label in labels:
            test = groups == label
            fitted, _, rank, _ = np.linalg.lstsq(design[~test],values[~test],rcond=None)
            if rank != design.shape[1]:
                raise ValueError("Held-out angular fit is rank deficient")
            predictions[test] = design[test] @ fitted
        errors = [float(np.sqrt(np.mean((predictions[groups==label]-values[groups==label])**2)))
                  for label in labels]
        results[model] = dict(group_rms=dict(zip(map(str,labels),errors)),
                              rms=float(np.sqrt(np.mean(np.square(errors)))))
    return results
