import AanaOscillatingTrajectory
import Mathlib.Analysis.Calculus.ContDiff.Polynomial
import Mathlib.Analysis.Calculus.ContDiff.RCLike
import Mathlib.Analysis.Normed.Operator.Banach
import Mathlib.Topology.ContinuousMap.Weierstrass

namespace AANA.Dynamics.ACTrajectory

variable {t₀ T : ℝ}

/-- Every polynomial restricts to an absolutely continuous trajectory on a closed interval. -/
theorem polynomial_mem_range_inclusion (hT : t₀ ≤ T) (p : Polynomial ℝ) :
    p.toContinuousMapOn (Set.Icc t₀ T) ∈ Set.range (inclusion hT) := by
  have smooth : ContDiff ℝ 1 (fun t : ℝ => p.eval t) := by
    simpa only [Polynomial.coe_aeval_eq_eval] using p.contDiff_aeval (𝕜 := ℝ) 1
  obtain ⟨K, hK⟩ := smooth.contDiffOn.exists_lipschitzOnWith one_ne_zero
    (convex_uIcc (𝕜 := ℝ) t₀ T) isCompact_uIcc
  refine ⟨restrict hT _ hK.absolutelyContinuousOnInterval, ?_⟩
  ext t
  rw [inclusion_apply]
  rfl

/-- Weierstrass approximation gives sup-norm density of the trajectory image. -/
theorem denseRange_inclusion (hT : t₀ ≤ T) : DenseRange (inclusion hT) := by
  apply Metric.denseRange_iff.mpr
  intro f ε hε
  obtain ⟨p, hp⟩ := exists_polynomial_near_continuousMap t₀ T f ε hε
  obtain ⟨A, hA⟩ := polynomial_mem_range_inclusion hT p
  refine ⟨A, ?_⟩
  rwa [hA, dist_comm, dist_eq_norm]

/-- On the unit interval the trajectory image is dense and nonclosed. A closed range
    would make the inverse inclusion continuous by the Banach inverse mapping theorem. -/
theorem range_inclusion_dense_not_closed :
    Dense (Set.range (inclusion (zero_le_one : (0 : ℝ) ≤ 1))) ∧
      ¬ IsClosed (Set.range (inclusion (zero_le_one : (0 : ℝ) ≤ 1))) := by
  refine ⟨denseRange_inclusion _, fun hclosed => ?_⟩
  exact inclusionEquivRange_symm_not_continuous
    ((inclusion zero_le_one).equivRange (inclusion_injective _) hclosed).symm.continuous

end AANA.Dynamics.ACTrajectory
