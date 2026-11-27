"""Parallel, row-buffer variant of Learning/cross_test.py's focus_score_LoG."""

import numpy as np
from numba import njit, prange


@njit(cache=True, parallel=True, nogil=True, fastmath=True)
def interior_energy(image, g, g2, max_threads):
    height, width = image.shape
    radius = len(g)//2
    rows = height-2*radius
    threads = min(rows, max_threads)
    totals = np.zeros(threads, dtype=np.float64)
    for chunk in prange(threads):
        vertical_derivative = np.empty(width, dtype=np.float32)
        vertical_smooth = np.empty(width, dtype=np.float32)
        response = np.empty(width-2*radius, dtype=np.float32)
        subtotal = 0.
        start = radius+rows*chunk//threads
        stop = radius+rows*(chunk+1)//threads
        for row in range(start, stop):
            for column in range(width):
                value = image[row, column]
                vertical_derivative[column] = value*g2[radius]
                vertical_smooth[column] = value*g[radius]
            for offset in range(1, radius+1):
                for column in range(width):
                    pair = image[row-offset, column]+image[row+offset, column]
                    vertical_derivative[column] += pair*g2[radius-offset]
                    vertical_smooth[column] += pair*g[radius-offset]
            for column in range(width-2*radius):
                response[column] = vertical_derivative[column]*g[0]+vertical_smooth[column]*g2[0]
            for tap in range(1, len(g)):
                for column in range(width-2*radius):
                    response[column] += vertical_derivative[column+tap]*g[tap]+vertical_smooth[column+tap]*g2[tap]
            for column in range(width-2*radius):
                value = np.float64(response[column])
                subtotal += value*value
        totals[chunk] = subtotal
    return totals.sum()/(rows*(width-2*radius))
