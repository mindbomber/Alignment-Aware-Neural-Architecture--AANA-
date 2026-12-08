import AanaFeedback
import Mathlib.Analysis.SpecialFunctions.ExpDeriv

open MeasureTheory
open scoped NNReal

namespace AANA.Dynamics.Feedback

noncomputable section

variable (c : Feedback) {t₀ T : ℝ}

private def tilt (r : ℝ) (A : C(Set.Icc t₀ T, ℝ)) : C(Set.Icc t₀ T, ℝ) where
  toFun t := Real.exp (r * ((t : ℝ) - t₀)) * A t
  continuous_toFun := by fun_prop

private theorem exp_inverse (r s : ℝ) : Real.exp (r * s) * Real.exp (-r * s) = 1 := by
  rw [← Real.exp_add, show r * s + -r * s = 0 by ring, Real.exp_zero]

private theorem tilt_cancel (r : ℝ) (A : C(Set.Icc t₀ T, ℝ)) : tilt r (tilt (-r) A) = A := by
  ext t
  change Real.exp (r * ((t : ℝ) - t₀)) * (Real.exp (-r * ((t : ℝ) - t₀)) * A t) = A t
  rw [← mul_assoc, exp_inverse, one_mul]

private theorem dist_tilt_apply (r : ℝ) (A B : C(Set.Icc t₀ T, ℝ)) (t : Set.Icc t₀ T) :
    dist (tilt r A t) (tilt r B t) = Real.exp (r * ((t : ℝ) - t₀)) * dist (A t) (B t) := by
  simp only [Real.dist_eq, tilt, ContinuousMap.coe_mk, ← mul_sub, abs_mul,
    abs_of_nonneg (Real.exp_pos _).le]

private theorem step_dist_le_exp (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule)
    (A B : C(Set.Icc t₀ T, ℝ)) {r q M : ℝ}
    (hr : 0 ≤ r) (hrq : (c.gain : ℝ) = r * q) (hM : 0 ≤ M)
    (hAB : ∀ u : Set.Icc t₀ T, dist (A u) (B u) ≤ M * Real.exp (r * ((u : ℝ) - t₀)))
    (t : Set.Icc t₀ T) :
    dist (c.stepWithSchedule hT initial hn A schedule t) (c.stepWithSchedule hT initial hn B schedule t) ≤
      q * M * (Real.exp (r * ((t : ℝ) - t₀)) - 1) := by
  let f := fun u : ℝ => r * (q * M * Real.exp (r * (u - t₀)))
  have hf : Continuous f := by unfold f; fun_prop
  have hstep := c.step_dist_le_integral hT initial hn schedule A B t (hf.intervalIntegrable _ _) (by
    intro u hu
    have htime := schedule.sampleTime_le hT (Set.Icc_subset_Icc le_rfl t.property.2 hu)
    calc
      _ ≤ (c.gain : ℝ) * (M * Real.exp (r * (u - t₀))) := by
        apply mul_le_mul_of_nonneg_left _ c.gain.coe_nonneg
        exact (hAB _).trans (mul_le_mul_of_nonneg_left
          (Real.exp_le_exp.mpr (mul_le_mul_of_nonneg_left (sub_le_sub_right htime _) hr)) hM)
      _ = f u := by rw [hrq]; unfold f; ring)
  have hderiv (u : ℝ) : HasDerivAt (fun s => q * M * Real.exp (r * (s - t₀))) (f u) u := by
    convert (((hasDerivAt_id u).sub_const t₀).const_mul r).exp.const_mul (q * M) using 1
    simp only [f, mul_one, id_eq]
    ring
  rw [intervalIntegral.integral_eq_sub_of_hasDerivAt (fun u _ => hderiv u)
    (hf.intervalIntegrable _ _)] at hstep
  simpa only [sub_self, mul_zero, Real.exp_zero, mul_one, mul_sub] using hstep

private def weightedStep (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule)
    (A : C(Set.Icc t₀ T, ℝ)) : C(Set.Icc t₀ T, ℝ) :=
  let r : ℝ := c.gain + 1
  tilt (-r) (c.stepWithSchedule hT initial hn (tilt r A) schedule)

private theorem contracting_weightedStep (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) :
    ContractingWith (((c.gain : ℝ) / ((c.gain : ℝ) + 1)).toNNReal) (c.weightedStep hT initial hn schedule) := by
  let r : ℝ := c.gain + 1
  let q : ℝ := (c.gain : ℝ) / r
  have hr : 0 < r := by dsimp [r]; positivity
  have hq : 0 ≤ q := div_nonneg c.gain.coe_nonneg hr.le
  have hq₁ : q < 1 := (div_lt_one hr).mpr (lt_add_one _)
  have hcoe : (q.toNNReal : ℝ) = q := Real.coe_toNNReal q hq
  change ContractingWith q.toNNReal _
  refine ⟨?_, LipschitzWith.of_dist_le_mul ?_⟩
  · exact_mod_cast hcoe.symm ▸ hq₁
  intro A B
  rw [hcoe]
  apply (ContinuousMap.dist_le (mul_nonneg hq dist_nonneg)).mpr
  intro t
  have hrq : (c.gain : ℝ) = r * q := by dsimp [q]; field_simp
  have hstep := c.step_dist_le_exp hT initial hn schedule (tilt r A) (tilt r B)
    hr.le hrq dist_nonneg (by
      intro u
      rw [dist_tilt_apply, mul_comm (dist A B)]
      exact mul_le_mul_of_nonneg_left
        ((ContinuousMap.dist_le dist_nonneg).mp le_rfl u) (Real.exp_pos _).le) t
  unfold weightedStep
  rw [dist_tilt_apply]
  change Real.exp (-r * ((t : ℝ) - t₀)) * _ ≤ _
  calc
    _ ≤ Real.exp (-r * ((t : ℝ) - t₀)) * (q * dist A B * (Real.exp (r * ((t : ℝ) - t₀)) - 1)) :=
      mul_le_mul_of_nonneg_left hstep (Real.exp_pos _).le
    _ ≤ Real.exp (-r * ((t : ℝ) - t₀)) * (q * dist A B * Real.exp (r * ((t : ℝ) - t₀))) :=
      mul_le_mul_of_nonneg_left (mul_le_mul_of_nonneg_left (sub_le_self _ zero_le_one)
        (mul_nonneg hq dist_nonneg)) (Real.exp_pos _).le
    _ = q * dist A B := by
      rw [show Real.exp (-r * ((t : ℝ) - t₀)) * (q * dist A B * Real.exp (r * ((t : ℝ) - t₀))) =
        (Real.exp (r * ((t : ℝ) - t₀)) * Real.exp (-r * ((t : ℝ) - t₀))) * (q * dist A B) by ring,
        exp_inverse, one_mul]

/-- The closed-loop trajectory on any finite interval, constructed using an exponentially weighted
    contraction. The gain may be arbitrarily large. -/
def globalTrajectoryWithSchedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) : C(Set.Icc t₀ T, ℝ) :=
  tilt ((c.gain : ℝ) + 1) ((c.contracting_weightedStep hT initial hn schedule).fixedPoint _)

theorem globalTrajectoryWithSchedule_fixed (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) :
    c.stepWithSchedule hT initial hn (c.globalTrajectoryWithSchedule hT initial hn schedule) schedule =
      c.globalTrajectoryWithSchedule hT initial hn schedule := by
  let P := (c.contracting_weightedStep hT initial hn schedule).fixedPoint _
  have hf : c.weightedStep hT initial hn schedule P = P :=
    (c.contracting_weightedStep hT initial hn schedule).fixedPoint_isFixedPt
  have h := congrArg (tilt ((c.gain : ℝ) + 1)) hf
  unfold weightedStep at h
  simpa only [tilt_cancel] using h

theorem globalTrajectoryWithSchedule_integral (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) (t : Set.Icc t₀ T) :
    c.globalTrajectoryWithSchedule hT initial hn schedule t =
      initial + ∫ u in t₀..(t : ℝ), c.surplusWithSchedule hT noise
        (c.globalTrajectoryWithSchedule hT initial hn schedule) u schedule := by
  rw [← c.stepWithSchedule_apply hT initial hn _ t schedule, c.globalTrajectoryWithSchedule_fixed]

theorem globalTrajectoryWithSchedule_unique (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) {A : C(Set.Icc t₀ T, ℝ)}
    (hA : c.stepWithSchedule hT initial hn A schedule = A) :
    A = c.globalTrajectoryWithSchedule hT initial hn schedule := by
  let r : ℝ := c.gain + 1
  have hf : Function.IsFixedPt (c.weightedStep hT initial hn schedule) (tilt (-r) A) := by
    change tilt (-r) (c.stepWithSchedule hT initial hn (tilt r (tilt (-r) A)) schedule) = _
    rw [tilt_cancel, hA]
  have hu := (c.contracting_weightedStep hT initial hn schedule).fixedPoint_unique hf
  simpa only [tilt_cancel] using congrArg (tilt r) hu

theorem globalTrajectory_agrees_with_short_interval (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule)
    (hgain : (c.gain : ℝ) * (T - t₀) < 1) :
    c.trajectoryWithSchedule hT initial hn hgain schedule =
      c.globalTrajectoryWithSchedule hT initial hn schedule :=
  c.globalTrajectoryWithSchedule_unique hT initial hn schedule
    (c.contracting_step_with_schedule hT initial hn hgain schedule).fixedPoint_isFixedPt

/-- A uniform tracking bound with no short-horizon restriction. -/
theorem global_tracking_bound (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) :
    dist (c.referencePath t₀ T) (c.globalTrajectoryWithSchedule hT initial hn schedule) ≤
      (|initial - c.referenceInitial| + (c.gain : ℝ) *
        (∫ u in Set.Icc t₀ T, |c.referenceErrorWithSchedule hT noise u schedule|)) *
          Real.exp ((c.gain : ℝ) * (T - t₀)) := by
  let k : ℝ := c.gain
  let R := c.referencePath t₀ T
  let A := c.globalTrajectoryWithSchedule hT initial hn schedule
  let D := |initial - c.referenceInitial| + k *
    (∫ u in Set.Icc t₀ T, |c.referenceErrorWithSchedule hT noise u schedule|)
  let E := tilt (-k) (R - A)
  let M := ‖E‖
  have hres : dist R (c.stepWithSchedule hT initial hn R schedule) ≤ D :=
    c.step_reference_dist_le hT initial hn schedule
  have hfixed : c.stepWithSchedule hT initial hn A schedule = A :=
    c.globalTrajectoryWithSchedule_fixed hT initial hn schedule
  have hk : 0 ≤ k := c.gain.coe_nonneg
  have hM : 0 ≤ M := norm_nonneg _
  have hnorm (u : Set.Icc t₀ T) :
      ‖E u‖ = Real.exp (-k * ((u : ℝ) - t₀)) * dist (R u) (A u) := by
    simp only [E, tilt, ContinuousMap.coe_mk, ContinuousMap.sub_apply, Real.norm_eq_abs,
      Real.dist_eq, abs_mul, abs_of_nonneg (Real.exp_pos _).le]
  have hweighted (u : Set.Icc t₀ T) : dist (R u) (A u) ≤ M * Real.exp (k * ((u : ℝ) - t₀)) := by
    have hm := E.norm_coe_le_norm u
    rw [hnorm] at hm
    have h := mul_le_mul_of_nonneg_left hm (Real.exp_pos (k * ((u : ℝ) - t₀))).le
    rwa [← mul_assoc, exp_inverse, one_mul, mul_comm _ M] at h
  have htotal (u : Set.Icc t₀ T) :
      dist (R u) (A u) ≤ D + M * (Real.exp (k * ((u : ℝ) - t₀)) - 1) := by
    refine (dist_triangle (R u) (c.stepWithSchedule hT initial hn R schedule u) (A u)).trans ?_
    apply add_le_add ((ContinuousMap.dist_le (dist_nonneg.trans hres)).mp hres u)
    have h := c.step_dist_le_exp hT initial hn schedule R A hk (q := 1)
      (by change k = k * 1; rw [mul_one]) hM hweighted u
    simpa only [hfixed, one_mul] using h
  have huniv : (Set.univ : Set (Set.Icc t₀ T)).Nonempty :=
    ⟨⟨t₀, Set.left_mem_Icc.mpr hT⟩, Set.mem_univ _⟩
  obtain ⟨u, _, hu⟩ := isCompact_univ.exists_isMaxOn huniv E.continuous.norm.continuousOn
  have hmax : ‖E u‖ = M := le_antisymm (E.norm_coe_le_norm u)
    ((ContinuousMap.norm_le _ (norm_nonneg _)).mpr fun t => hu (Set.mem_univ t))
  have hMD : M ≤ D := by
    have heq : dist (R u) (A u) = M * Real.exp (k * ((u : ℝ) - t₀)) := by
      symm
      calc
        M * Real.exp (k * ((u : ℝ) - t₀)) =
          Real.exp (k * ((u : ℝ) - t₀)) * (Real.exp (-k * ((u : ℝ) - t₀)) * dist (R u) (A u)) := by
          rw [← hmax, hnorm]
          exact mul_comm _ _
        _ = _ := by rw [← mul_assoc, exp_inverse, one_mul]
    have h := htotal u
    rw [heq] at h
    linarith
  apply (ContinuousMap.dist_le (mul_nonneg (hM.trans hMD) (Real.exp_pos _).le)).mpr
  intro t
  exact (hweighted t).trans (mul_le_mul hMD
    (Real.exp_le_exp.mpr (mul_le_mul_of_nonneg_left (sub_le_sub_right t.property.2 _) hk))
    (Real.exp_pos _).le (hM.trans hMD))

/-- A reference margin at least as large as the global tracking bound preserves the target. -/
theorem target_le_globalTrajectory (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) {margin target : ℝ}
    (href : ∀ t : Set.Icc t₀ T, target + margin ≤ c.referencePath t₀ T t)
    (hbudget : (|initial - c.referenceInitial| + (c.gain : ℝ) *
      (∫ u in Set.Icc t₀ T, |c.referenceErrorWithSchedule hT noise u schedule|)) *
        Real.exp ((c.gain : ℝ) * (T - t₀)) ≤ margin)
    (t : Set.Icc t₀ T) : target ≤ c.globalTrajectoryWithSchedule hT initial hn schedule t := by
  have hdist := (c.global_tracking_bound hT initial hn schedule).trans hbudget
  have ht := (ContinuousMap.dist_le (dist_nonneg.trans hdist)).mp hdist t
  rw [Real.dist_eq] at ht
  linarith [le_abs_self
    (c.referencePath t₀ T t - c.globalTrajectoryWithSchedule hT initial hn schedule t), href t]

end
end AANA.Dynamics.Feedback
