1. QoI, required uncertainty, and the standard that applies (ASTM/ISO number, or "none").
2. Similarity: list the dimensionless groups; say which are matched and the effect of those that are not.
3. Specimen: geometry, material batch, orientation, conditioning, count.
4. Load path and fixture: compliance, misalignment, end effects. Place sensors where the gradient is low unless the gradient is the QoI.
5. Uncertainty budget: u_c²=Σ(∂f/∂x_i · u_i)²; expanded U=k·u_c, k=2. Improve the largest contributor first.
6. Sampling rate >2x (practically 5-10x) the highest frequency; anti-alias filter.
7. Randomized run order, replicates, repeatability check at start and end.
8. Acceptance rule and outlier rule fixed before testing.
Output: test matrix, uncertainty table, stop criteria.
