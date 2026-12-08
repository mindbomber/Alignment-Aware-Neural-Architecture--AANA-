import AanaACTrajectory
import Mathlib.Analysis.SpecialFunctions.Integrals.Basic
import Mathlib.MeasureTheory.Integral.IntervalIntegral.Periodic

open Filter MeasureTheory Real

namespace AANA.Dynamics

private noncomputable def oscillatingSurplus (n : ℕ) (t : ℝ) : ℝ :=
  π * sin ((↑(n + 1) : ℝ) * π * t)

private theorem oscillatingSurplus_integrable (n : ℕ) :
    IntegrableOn (oscillatingSurplus n) (Set.Icc 0 1) := by
  have hc : Continuous (oscillatingSurplus n) := by unfold oscillatingSurplus; fun_prop
  exact hc.integrableOn_Icc

private noncomputable def oscillatingData (n : ℕ) : SolutionData 0 1 :=
  WithLp.toLp 1 (0, (oscillatingSurplus_integrable n).toL1 _)

/-- The solution starting at zero with sinusoidal surplus of angular frequency `(n + 1) * π`. -/
noncomputable def oscillatingTrajectory (n : ℕ) : ACTrajectory (zero_le_one : (0 : ℝ) ≤ 1) :=
  solutionIsometryEquiv zero_le_one (oscillatingData n)

private theorem integral_rescale (n : ℕ) (t : ℝ) (f : ℝ → ℝ) :
    (∫ u in 0..t, π * f ((↑(n + 1) : ℝ) * π * u)) =
      (∫ v in 0..(↑(n + 1) : ℝ) * π * t, f v) / ↑(n + 1) := by
  have hk : 0 < (↑(n + 1) : ℝ) := by positivity
  rw [intervalIntegral.integral_const_mul, intervalIntegral.integral_comp_mul_left f (mul_pos hk pi_pos).ne',
    mul_zero, smul_eq_mul]
  field_simp

theorem oscillatingTrajectory_apply (n : ℕ) (t : Set.Icc (0 : ℝ) 1) :
    oscillatingTrajectory n t = (1 - cos ((↑(n + 1) : ℝ) * π * t)) / ↑(n + 1) := by
  rw [oscillatingTrajectory, solutionIsometryEquiv_apply, solutionMap_apply]
  change 0 + (∫ u in 0..(t : ℝ), ((oscillatingSurplus_integrable n).toL1 _) u) = _
  rw [zero_add, integral_to_time_congr t (oscillatingSurplus_integrable n).coeFn_toL1]
  change (∫ u in 0..(t : ℝ), π * sin ((↑(n + 1) : ℝ) * π * u)) = _
  rw [integral_rescale, integral_sin, cos_zero]

/-- The amplitude is at most `2 / (n + 1)` at every time. -/
theorem oscillatingTrajectory_tendstoUniformly :
    TendstoUniformly (fun n t => oscillatingTrajectory n t) 0 atTop := by
  have hlim : Tendsto (fun n : ℕ => (2 : ℝ) / ↑(n + 1)) atTop (nhds 0) :=
    (tendsto_add_atTop_iff_nat 1).mpr (tendsto_const_div_atTop_nhds_zero_nat 2)
  apply Metric.tendstoUniformly_iff.mpr
  intro ε hε
  filter_upwards [hlim.eventually_lt_const hε] with n hn
  intro t
  rw [Pi.zero_apply, Real.dist_eq, zero_sub, abs_neg, oscillatingTrajectory_apply, abs_div,
    abs_of_nonneg (sub_nonneg.mpr (cos_le_one _)), abs_of_pos (by positivity : 0 < (↑(n + 1) : ℝ))]
  exact lt_of_le_of_lt (div_le_div_of_nonneg_right (by linarith [neg_one_le_cos ((↑(n + 1) : ℝ) * π * t)])
    (by positivity)) hn

private theorem integral_abs_sin_half_waves (k : ℕ) :
    (∫ u in 0..(k : ℝ) * π, |sin u|) = (k : ℝ) * 2 := by
  have periodic : Function.Periodic (fun u : ℝ => |sin u|) π := fun u => by simp
  have halfWave : (∫ u in 0..π, |sin u|) = 2 := calc
    _ = ∫ u in 0..π, sin u := intervalIntegral.integral_congr fun u hu =>
      abs_of_nonneg (sin_nonneg_of_mem_Icc (Set.uIcc_of_le pi_pos.le ▸ hu))
    _ = 2 := by rw [integral_sin, cos_zero, cos_pi]; norm_num
  simpa only [zero_add, zsmul_eq_mul, Int.cast_natCast, halfWave] using
    periodic.intervalIntegral_add_zsmul_eq (k : ℤ) 0 (fun a b => continuous_sin.abs.intervalIntegrable a b)

theorem oscillatingTrajectory_derivative_ae (n : ℕ) :
    ⇑(oscillatingTrajectory n).derivative =ᵐ[volume.restrict (Set.Icc 0 1)]
      fun t => π * sin ((↑(n + 1) : ℝ) * π * t) := by
  rw [oscillatingTrajectory, solutionIsometryEquiv_derivative]
  exact (oscillatingSurplus_integrable n).coeFn_toL1

/-- The L¹ norm of the derivative is exactly two for every trajectory in the sequence. -/
theorem oscillatingTrajectory_derivative_norm (n : ℕ) : ‖(oscillatingTrajectory n).derivative‖ = 2 := by
  rw [oscillatingTrajectory, solutionIsometryEquiv_derivative]
  change ‖(oscillatingSurplus_integrable n).toL1 _‖ = 2
  rw [L1.norm_of_fun_eq_integral_norm, integral_Icc_eq_integral_Ioc,
    ← intervalIntegral.integral_of_le (zero_le_one : (0 : ℝ) ≤ 1)]
  simp only [Real.norm_eq_abs, oscillatingSurplus, abs_mul, abs_of_pos pi_pos]
  rw [integral_rescale n 1 (fun u => |sin u|), mul_one, integral_abs_sin_half_waves]
  field_simp

theorem oscillatingTrajectory_norm (n : ℕ) : ‖oscillatingTrajectory n‖ = 2 := by
  rw [ACTrajectory.norm_eq, oscillatingTrajectory_derivative_norm, oscillatingTrajectory_apply]
  simp

theorem oscillatingTrajectory_not_tendsto (A : ACTrajectory (zero_le_one : (0 : ℝ) ≤ 1)) :
    ¬ Tendsto oscillatingTrajectory atTop (nhds A) := by
  intro h
  have hA : A = 0 := ACTrajectory.ext fun t => tendsto_nhds_unique
    ((ACTrajectory.tendstoUniformly_of_tendsto h).tendsto_at t) (oscillatingTrajectory_tendstoUniformly.tendsto_at t)
  subst A
  have hlim : Tendsto (fun _ : ℕ => (2 : ℝ)) atTop (nhds 0) := by
    simpa only [oscillatingTrajectory_norm, norm_zero] using h.norm
  have heq : (2 : ℝ) = 0 := tendsto_nhds_unique tendsto_const_nhds hlim
  norm_num at heq

open ACTrajectory

/-- As continuous functions on the unit interval, the oscillating trajectories tend to zero. -/
theorem oscillatingTrajectory_inclusion_tendsto :
    Tendsto (fun n => inclusion zero_le_one (oscillatingTrajectory n)) atTop (nhds 0) := by
  apply ContinuousMap.tendsto_iff_tendstoUniformly.mpr
  simpa only [inclusion_apply, ContinuousMap.coe_zero] using oscillatingTrajectory_tendstoUniformly

/-- No constant controls the trajectory norm by the sup norm on the unit interval. -/
theorem not_exists_trajectory_norm_le_sup_norm :
    ¬ ∃ K : ℝ, ∀ A : ACTrajectory (zero_le_one : (0 : ℝ) ≤ 1), ‖A‖ ≤ K * ‖inclusion zero_le_one A‖ := by
  rintro ⟨K, hK⟩
  have hlim : Tendsto (fun n => K * ‖inclusion zero_le_one (oscillatingTrajectory n)‖) atTop (nhds 0) := by
    simpa only [norm_zero, mul_zero] using oscillatingTrajectory_inclusion_tendsto.norm.const_mul K
  have impossible : (2 : ℝ) ≤ 0 := ge_of_tendsto' hlim fun n => by
    simpa only [oscillatingTrajectory_norm] using hK (oscillatingTrajectory n)
  norm_num at impossible

/-- Translating the oscillating sequence to any point of the range witnesses
    discontinuity of the inverse there, for the inherited sup norm. -/
theorem inclusionEquivRange_symm_not_continuousAt
    (g : LinearMap.range (inclusion (zero_le_one : (0 : ℝ) ≤ 1)).toLinearMap) :
    ¬ ContinuousAt (inclusionEquivRange zero_le_one).symm g := by
  let e := inclusionEquivRange (zero_le_one : (0 : ℝ) ≤ 1)
  change ¬ ContinuousAt e.symm g
  intro h
  have hzero : Tendsto (fun n => e (oscillatingTrajectory n)) atTop (nhds 0) :=
    tendsto_subtype_rng.mpr oscillatingTrajectory_inclusion_tendsto
  have hg : Tendsto (fun n => e (oscillatingTrajectory n) + g) atTop (nhds g) := by
    simpa only [zero_add] using hzero.add_const g
  apply oscillatingTrajectory_not_tendsto 0
  simpa only [Function.comp_apply, map_add, e.symm_apply_apply, add_sub_cancel_right, sub_self] using
    (h.tendsto.comp hg).sub_const (e.symm g)

theorem inclusionEquivRange_symm_not_continuous :
    ¬ Continuous (inclusionEquivRange (zero_le_one : (0 : ℝ) ≤ 1)).symm :=
  fun h => inclusionEquivRange_symm_not_continuousAt 0 h.continuousAt

end AANA.Dynamics
