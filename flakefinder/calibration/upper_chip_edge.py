"""Locate the upper-surface focus strip beside the physical chip edge."""
import cv2
import numpy as np


def substrate_roi(image, matrix, tangent_xy, inside_xy):
    """Port the 1 December red-minus-blue substrate/holder transition detector."""
    center = (np.array(image.shape[1::-1])-1)/2
    tangent = np.linalg.solve(matrix, tangent_xy)
    tang = int(np.argmax(np.abs(tangent)))
    normal = 1-tang
    inside = np.linalg.solve(matrix, inside_xy)
    sign = int(np.sign(inside[normal]))
    if not sign:
        raise ValueError("The reviewed site does not define an inward direction")
    view = image if normal == 0 else image.transpose((1,0,2))
    length,width = view.shape[:2]
    samples = []
    slope = tangent[normal]/tangent[tang]
    for y in np.linspace(length*.27,length*.73,15).astype(int):
        scan = view[y-14:y+14]
        profile = np.median(scan[:,:,0].astype(np.float32)-scan[:,:,2],axis=0)
        profile = cv2.GaussianBlur(profile[:,None],(1,0),sigmaX=0,sigmaY=6).ravel()
        response = -sign*(profile[30:]-profile[:-30])
        x = 108+int(np.argmax(response[108:width-116]))+15
        contrast = -sign*(np.mean(profile[x+65:x+100])-np.mean(profile[x-100:x-65]))
        if contrast > 24:
            samples.append((y,x,contrast,x-slope*(y-center[tang])))
    if len(samples) < 6:
        raise ValueError("No visible 50x substrate-holder boundary with the qualified color signature")
    samples = np.asarray(samples)
    distances = abs(samples[:,3,None]-samples[None,:,3])
    support = (distances<90).sum(axis=1)
    keep = samples[distances[np.argmax(support)]<90]
    if len(keep) < 6:
        raise ValueError("No coherent boundary to place a substrate strip")
    y = keep[:,0]-center[tang]
    k,b = np.polyfit(y,keep[:,1],1)
    residual = abs(keep[:,1]-(b+k*y))
    if np.median(residual)>30 or np.ptp(y)<350:
        raise ValueError("Boundary is irregular or only supported over a short portion of the field")
    y0 = max(0,round(center[tang])-250)
    y1 = min(length,y0+500)
    edge_band = b+k*(np.array([y0,y1])-center[tang])
    # Also clear the most inward observed rim within the scored strip.
    seen = (keep[:,0]>=y0)&(keep[:,0]<=y1)
    rim = sign*np.max(sign*np.r_[edge_band,keep[seen,1]])
    start,stop = sorted((rim+sign*55,rim+sign*455))
    x0,x1 = max(0,int(np.ceil(start))),min(width,int(np.floor(stop)))
    if x1-x0 < 150:
        raise ValueError("Too little chip surface in view for focus strip")
    roi = [x0,y0,x1-x0,y1-y0] if normal == 0 else [y0,x0,y1-y0,x1-x0]
    edge = center.copy()
    edge[normal] = b
    return roi,dict(pixel=[roi[0]+roi[2]/2,roi[1]+roi[3]/2],edge_pixel=edge.tolist(),
                    median_boundary_contrast_dn=float(np.median(keep[:,2])),
                    support=len(keep),method="upper-chip substrate strip",roi_xywh=roi,
                    median_rim_residual_px=float(np.median(residual)))
